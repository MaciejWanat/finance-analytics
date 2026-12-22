"""Formulas rewritten to be faster (D-111) against the plain ones they replaced, kept here as the reference. Synthetic
data only."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from test_live_redraw import inputs, quotes  # noqa: F401  (a fixture)

from finance_analytics.market.hours import last_opened_session, previous_trading_day, session_of
from finance_analytics.portfolio import bonds as bond_math
from finance_analytics.portfolio import insights, slicing
from finance_analytics.portfolio.intraday import FX_TICKER, moment_days, span_totals, span_values, span_window
from finance_analytics.portfolio.returns import chained_returns, change_since, daily_returns
from finance_analytics.portfolio.slicing import QTY_NOISE, Slice, _position_flows, slice_live, slice_valuation
from finance_analytics.portfolio.today import today_result
from finance_analytics.portfolio.valuation import CASH_SYMBOL, apply_live, market_days, value_portfolio


@pytest.fixture(scope="module")
def v(inputs):  # noqa: F811
    return value_portfolio(*inputs)


def plain_position_flows(v, calendar) -> pd.DataFrame:
    pos = v.daily[v.daily["kind"] == "position"]
    keys = ["account_id", "symbol"]
    qty = pos.pivot_table(index="date", columns=keys, values="qty", aggfunc="sum").reindex(calendar).fillna(0.0)
    unit = pos.assign(unit=pos["value_pln"] / pos["qty"]).pivot_table(
        index="date", columns=keys, values="unit", aggfunc="mean").reindex(index=calendar, columns=qty.columns)
    tickers = v.lots.drop_duplicates("symbol").set_index("symbol")["ticker"]
    currencies = pos.drop_duplicates(keys, keep="last").set_index(keys)["currency"]
    for column in qty.columns:
        ticker, currency = tickers.get(column[1]), currencies.get(column)
        if ticker in v.prices.columns and currency in v.fx.columns:
            unit[column] = unit[column].fillna((v.prices[ticker] * v.fx[currency]).reindex(calendar))
    unit = unit.ffill()
    change = qty.diff()
    change.iloc[0] = qty.iloc[0]
    change = change.where(change.abs() > QTY_NOISE, 0.0)
    amounts = (change * unit).where(change != 0)
    amounts.index.name = "date"
    long = amounts.stack(keys, future_stack=True).rename("amount_pln").reset_index()
    return long[long["amount_pln"].notna() & (long["amount_pln"] != 0)]


def test_position_flows(v):
    order = ["date", "account_id", "symbol"]
    got = _position_flows(v, v.total.index).sort_values(order, ignore_index=True)
    want = plain_position_flows(v, v.total.index)[[*order, "amount_pln"]].sort_values(order, ignore_index=True)
    assert len(want) > 20 and (want["amount_pln"] < 0).any()  # sales too
    pd.testing.assert_frame_equal(got, want, check_dtype=False, rtol=1e-12)


def plain_purchases(v, start, end) -> dict[tuple, tuple]:
    """(account, position) -> (cost, value), one table per position."""
    bought = v.lots[(v.lots["open_date"] >= start) & (v.lots["open_date"] <= end)]
    bought = bought[~(bought["close_date"].notna() & (bought["close_date"] <= end) & insights._technical(bought))]
    base = bought["position_id"].astype(str).str.split("/").str[0]
    out = {}
    for key, group in bought.groupby([bought["account_id"], base]):
        value = 0.0
        for lot in group.itertuples(index=False):
            currency = v.currencies.get(lot.ticker, "PLN") if isinstance(lot.ticker, str) else None
            if pd.notna(lot.close_date) and lot.close_date <= end:
                value += insights._proceeds(lot, v.fx, currency)
            else:
                price, rate = insights._price_today(v, lot.ticker, end)
                value += float(lot.volume_adj) * price * rate
        if not math.isnan(value) and not group["cost_pln"].isna().any():
            out[key] = (float(group["cost_pln"].sum()), value)
    return out


@pytest.mark.parametrize("before_end", [0, 60])
def test_purchases(v, before_end):
    start, end = v.total.index[0], v.total.index[-1] - pd.Timedelta(days=before_end)
    got = insights.purchases(v, start, end, from_first_day=True)
    want = plain_purchases(v, start, end)
    assert len(got) == len(want) > 5
    assert np.allclose(sorted(zip(got["cost"], got["value"], strict=True)), sorted(want.values()), rtol=1e-12)
    assert got["result"].is_monotonic_decreasing


def test_bond_values_every_day(inputs):  # noqa: F811
    """Each day's value is `gross_value` of that day, for every kind of bond, with lots bought on the same day."""
    bonds = inputs[0].bonds
    params, market, end = bonds.params(), bonds.market(), date(2026, 11, 20)
    lots, kinds = [], set()
    for code, p in sorted(params.items()):
        year, month = bond_math.series_maturity_month(code)
        sale = bond_math.add_months(date(year, month, 1), -p.kind.term_months)
        if p.type in kinds or not date(2019, 1, 1) <= sale <= end - timedelta(days=400):
            continue
        kinds.add(p.type)
        lots += [("a", code, pd.Timestamp(sale.replace(day=day)), n) for day, n in ((3, 7), (3, 5), (19, 2))]
    assert len(kinds) >= 5
    frame = pd.DataFrame(lots, columns=["account_id", "series", "purchase_date", "quantity"])
    got = bond_math.value_lots(frame, params, market, end).daily.set_index(["series", "date"])
    for code in frame["series"].unique():
        expected: dict[pd.Timestamp, tuple[int, float]] = {}
        for lot in frame[frame["series"] == code].itertuples(index=False):
            bought = lot.purchase_date.date()
            periods = bond_math.schedule(params[code], bought, market, until=end)
            for n in range((end - bought).days + 1):
                day = bought + timedelta(days=n)
                value = bond_math.gross_value(params[code], periods, day)
                if value is not None:
                    quantity, total = expected.get(pd.Timestamp(day), (0, 0.0))
                    expected[pd.Timestamp(day)] = quantity + lot.quantity, total + float(value * lot.quantity)
        mine = got.loc[code]
        assert len(mine) == len(expected)
        assert np.allclose(mine["value"], [expected[day][1] for day in mine.index], rtol=1e-12), code
        assert mine["qty"].tolist() == [expected[day][0] for day in mine.index]


def test_costs_flows_and_income_at_the_rate_of_their_day(v, inputs):  # noqa: F811
    accounts = inputs[0].accounts.set_index("account_id")["currency"]
    for lot in v.lots.itertuples(index=False):
        rate = v.fx[lot.account_currency].asof(lot.open_date)
        assert lot.cost_pln == pytest.approx(lot.purchase_value * rate, nan_ok=True)
    ledger = inputs[0].ledger
    paid = ledger[ledger["type"].isin(["DIVIDEND", "WHT"])].dropna(subset=["symbol"])
    want = sum(row.amount * v.fx[accounts[row.account_id]].asof(row.date) for row in paid.itertuples(index=False))
    assert len(paid) and v.income["amount_pln"].sum() == pytest.approx(want)


def test_market_days(v):
    """Day by day: something held into the day, or bought on it, has a new price or rate (D-129)."""
    rows = v.daily[(v.daily["kind"] != "bond") & (v.daily["qty"] != 0)]
    tickers = v.lots.drop_duplicates("symbol").set_index("symbol")["ticker"]
    names = {day: set(group["symbol"].map(tickers).dropna()) | set(group["currency"]) - {"PLN"}
             for day, group in rows.groupby("date")}
    wide = pd.concat([v.prices, v.fx.drop(columns="PLN")], axis=1)
    moved = wide.diff().abs() > 0
    want = [day for day in wide.index
            if moved.loc[day, sorted(names.get(day, set()) | names.get(day - timedelta(days=1), set()))].any()]
    assert 0 < len(want) < int(moved.any(axis=1).sum())  # the days before the first position do not count
    pd.testing.assert_index_equal(market_days(v), pd.DatetimeIndex(want), check_names=False, exact=False)


def test_bond_inputs_still_offer_every_series(inputs):  # noqa: F811
    """The valuation reads only the series held; the pages that offer others still get them all."""
    assert len(inputs[0].bonds.params()) == len(inputs[0].bonds.series) > 100


# ---------------------------------------------------------------- a filtered part on every new price (`slice_live`)


def with_trades(inputs, case: str):  # noqa: F811
    """(the inputs with a trade on the last day, the symbol traded), on the account in dollars: every amount of it
    follows the rate."""
    data, end = inputs[0], pd.Timestamp(inputs[1])
    lots = data.lots.copy()
    dollars = data.accounts[data.accounts["currency"] == "USD"]["account_id"].iloc[0]
    held = lots["close_date"].isna() & (lots["account_id"] == dollars)
    symbol = lots[held & (lots["asset_class"] == "stock")]["symbol"].iloc[0]
    held &= lots["symbol"] == symbol
    new = lots[held].iloc[[0]].assign(position_id="new", open_date=end, volume=3.0, purchase_value=555.0)
    if case in ("bought", "bought at an unknown amount", "day trade"):
        if case == "bought at an unknown amount":
            new["purchase_value"] = np.nan
        elif case == "day trade":
            new = new.assign(close_date=end, close_price=100.0, sale_value=560.0)
        lots = pd.concat([lots, new], ignore_index=True)
    elif case in ("sold out", "sold out at an unknown amount"):
        lots.loc[held, ["close_date", "close_price"]] = [end, 100.0]
        lots.loc[held, "sale_value"] = 432.0 if case == "sold out" else np.nan
    elif case == "partly sold at an unknown amount":
        extra = new.assign(open_date=end - pd.Timedelta(days=30), close_date=end, close_price=100.0, sale_value=np.nan)
        lots = pd.concat([lots, extra], ignore_index=True)
    return replace(data, lots=lots), symbol


def assert_same_valuation(got, want) -> None:
    for name in ("daily", "flows", "lots", "income", "prices", "fx"):
        pd.testing.assert_frame_equal(getattr(got, name), getattr(want, name), rtol=1e-12, obj=name)
    pd.testing.assert_series_equal(got.total, want.total, rtol=1e-12)
    assert got.last_day == want.last_day


TRADES = ["no trade", "bought", "bought at an unknown amount", "sold out", "sold out at an unknown amount",
          "partly sold at an unknown amount", "day trade"]


@pytest.mark.parametrize("case", TRADES)
def test_a_part_with_live_quotes(inputs, case):  # noqa: F811
    """The quotes put on the kept part (`slice_live`) against the same part of a full valuation with them, also when a
    trade of the last day is worth its price and rate."""
    data, symbol = with_trades(inputs, case)
    end = inputs[1]
    base = value_portfolio(data, end)
    assert slicing.traded_on_last_day(base) == (case != "no trade")
    parts = {"stocks": Slice(frozenset({"stock"})), "cash": Slice(frozenset({"cash"})),
             "the instrument": Slice(symbols=frozenset({symbol})),
             "all but stocks": Slice(frozenset(base.daily["asset_class"]) - {"stock"}),
             "nothing": Slice(frozenset({"stock"}), frozenset({CASH_SYMBOL}))}
    for name, part in parts.items():
        kept = slice_valuation(base, part)
        before = kept.daily.copy()
        for seed in range(2):
            prices, rates = quotes(base, seed)
            live = apply_live(base, prices, rates)
            want = slice_valuation(value_portfolio(data, end, live_prices=prices, live_fx=rates), part)
            assert_same_valuation(slice_live(live, part, base, kept, prices, rates), want)
            if name in ("the instrument", "cash") and case not in ("no trade", "day trade"):
                assert not want.flows["amount_pln"].equals(kept.flows["amount_pln"])  # they do follow the quotes
        assert_same_valuation(slice_live(base, part, base, kept, {}, {}), kept)  # no quotes at all
        pd.testing.assert_frame_equal(kept.daily, before)  # shared: never changed in place


def test_money_paid_today_in_dollars_is_a_flow_at_the_nbp_rate(inputs):  # noqa: F811
    """A dividend, interest and a deposit of the last day are flows of the parts too. They are worth the NBP rate, not
    the live one, so the kept flows still hold and need no trade to be right."""
    data, end = inputs[0], pd.Timestamp(inputs[1])
    dollars = data.accounts[data.accounts["currency"] == "USD"]["account_id"].iloc[0]
    held = data.lots[data.lots["close_date"].isna() & (data.lots["account_id"] == dollars)
                     & (data.lots["asset_class"] == "stock")].iloc[0]
    paid = pd.DataFrame([{"account_id": dollars, "type": kind, "date": end, "amount": amount, "symbol": symbol}
                         for kind, amount, symbol in (("DIVIDEND", 40.0, held["symbol"]), ("WHT", -6.0, held["symbol"]),
                                                      ("INTEREST", 3.0, None), ("DEPOSIT", 500.0, None))])
    data = replace(data, ledger=pd.concat([data.ledger, paid.reindex(columns=data.ledger.columns)], ignore_index=True))
    base, (prices, rates) = value_portfolio(data, end.date()), quotes(value_portfolio(data, end.date()), 4)
    assert not slicing.traded_on_last_day(base) and rates["USD"] != base.fx["USD"].iloc[-1]
    live, full = apply_live(base, prices, rates), value_portfolio(data, end.date(), live_prices=prices, live_fx=rates)
    for part in (Slice(frozenset({"stock"})), Slice(frozenset({"cash"})), Slice(symbols=frozenset({held["symbol"]}))):
        kept = slice_valuation(base, part)
        assert (kept.flows["date"] == end).any()
        assert_same_valuation(slice_live(live, part, base, kept, prices, rates), slice_valuation(full, part))


def test_the_flows_of_a_part_are_worked_out_once(inputs, monkeypatch):  # noqa: F811
    base, part = value_portfolio(*inputs), Slice(frozenset({"stock"}))
    kept, (prices, rates) = slice_valuation(base, part), quotes(base, 3)
    live = apply_live(base, prices, rates)
    monkeypatch.setattr(slicing, "part_flows", lambda _: pytest.fail("the whole history again"))
    assert slice_live(live, part, base, kept, prices, rates).total.iloc[-1] != kept.total.iloc[-1]


def test_a_part_of_a_new_valuation_is_worked_out_in_full(inputs):  # noqa: F811
    """`apply_live` refuses a live price for a holding valued without one, so `v` is not the history with quotes."""
    data, end = inputs
    held = data.lots[data.lots["close_date"].isna() & (data.lots["asset_class"] == "stock")]["ticker"].iloc[0]
    data = replace(data, prices=data.prices[data.prices["ticker"] != held])
    base = value_portfolio(data, end)
    prices, rates = quotes(base, 5)
    prices[held] = 123.0
    assert apply_live(base, prices, rates) is None
    v = value_portfolio(data, end, live_prices=prices, live_fx=rates)
    for part in (Slice(frozenset({"stock"})), Slice(frozenset({"etf"})), Slice(frozenset({"cash"}))):
        assert_same_valuation(slice_live(v, part, base, slice_valuation(base, part), prices, rates),
                              slice_valuation(v, part))


# ------------------------------------------------------------------------------------- 1T and 1M every hour (D-097)


def plain_span_rows(v, span, quotes) -> tuple[pd.DataFrame, list[str]]:  # noqa: F811
    """`span_values` with tables: every row joined with the moments of its day."""
    local = span.start.tzinfo
    start, end = pd.Timestamp(span.start).tz_convert("UTC"), pd.Timestamp(span.end).tz_convert("UTC")
    times = pd.date_range(start, end, freq="1h").union(pd.DatetimeIndex([start, end])).unique()
    days = moment_days(times.tz_convert(local))
    rows = v.daily[(v.daily["date"] >= span.first) & (v.daily["date"] <= days.max())].copy()
    tickers = v.lots.drop_duplicates("symbol").set_index("symbol")["ticker"]
    rows["ticker"] = rows["symbol"].map(tickers).where(rows["kind"] == "position")
    currencies = {c: FX_TICKER.format(currency=c) for c in rows["currency"].dropna().unique() if c != "PLN"}
    rows["fx_ticker"] = rows["currency"].map(currencies)
    key = ["account_id", "kind", "symbol", "currency"]
    rows["anchor"] = rows.groupby(key, dropna=False)["date"].transform("max")
    anchors = rows[rows["date"] == rows["anchor"]].drop_duplicates(key)[key + ["price", "fx"]]
    rows = rows.merge(anchors.rename(columns={"price": "price_a", "fx": "fx_a"}), on=key, how="left")
    anchor_days = pd.DatetimeIndex(rows["anchor"].unique())
    ends = pd.DatetimeIndex([min(moment, end) for moment in
                             (anchor_days + pd.Timedelta(days=1)).tz_localize(local).tz_convert("UTC")])
    rows["m_a"] = rows["anchor"].map(dict(zip(anchor_days, times.get_indexer(ends), strict=True)))
    columns = sorted({t for t in rows["ticker"].dropna()} | {t for t in rows["fx_ticker"].dropna()})
    have = [c for c in columns if c in quotes.columns and quotes[c].notna().any()]
    asof = quotes[have].reindex(quotes.index.union(times)).sort_index().ffill().reindex(times).bfill()
    long = rows.merge(pd.DataFrame({"m": np.arange(len(times)), "date": days}), on="date")
    m, m_a, value = long["m"].to_numpy(), long["m_a"].to_numpy(), long["value_pln"].to_numpy(dtype=float)

    def factor(column: str, own: str, anchor: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        out = np.ones((3, len(long)))
        for name, at in long.groupby(column).indices.items():
            if name in have:
                price = asof[name].to_numpy(dtype=float)
                scale = (long[anchor] / long[own]).to_numpy(dtype=float)[at]
                ref = price[m_a[at]]
                ok = np.isfinite(scale) & (scale > 0) & np.isfinite(ref) & (ref > 0)
                at, scale, ref = at[ok], scale[ok], ref[ok]
                out[:, at] = scale / ref * price[m[at]], scale / ref * price[np.maximum(m[at] - 1, 0)], scale
        return tuple(out)

    p, p_before, p_anchor = factor("ticker", "price", "price_a")
    r, r_before, r_anchor = factor("fx_ticker", "fx", "fx_a")
    foreign, later = (long["currency"] != "PLN").to_numpy(), m > 0
    frame = pd.DataFrame({"ts": times.tz_convert(local)[m]} | {
        c: long[c].to_numpy() for c in ("account", "kind", "symbol", "asset_class", "currency")} | {
        "value_pln": value * p * r, "fx_pln": np.where(foreign, value * r, 0.0), "px_pln": value * p,
        "rate_pln": value * r, "fx_move": np.where(foreign & later, value * p_anchor * (r - r_before), 0.0),
        "px_move": np.where(later, value * r_anchor * (p - p_before), 0.0)})
    missing = sorted(set(rows.loc[rows["ticker"].notna() & ~rows["ticker"].isin(have), "symbol"]))
    return frame, missing


@pytest.fixture(scope="module")
def traded_month(inputs):  # noqa: F811
    """The portfolio with a month of trades: an instrument sold out, one bought back after a gap, a new one, and one
    without a ticker (valued at its trade price)."""
    data, end = inputs[0], pd.Timestamp(inputs[1])
    lots, day = data.lots.copy(), lambda n: end - pd.Timedelta(days=n)
    first, second, third = lots[lots["close_date"].isna()].drop_duplicates("symbol")["symbol"].iloc[:3]
    for symbol, closed in ((first, day(5)), (second, day(20))):
        lots.loc[lots["close_date"].isna() & (lots["symbol"] == symbol), ["close_date", "close_price"]] = [closed, 90.0]
    again = lots[lots["symbol"] == second].iloc[[0]].assign(
        position_id="again", open_date=day(3), close_date=pd.NaT, volume=2.0)
    fresh = lots[lots["symbol"] == third].iloc[[0]].assign(
        position_id="fresh", instrument_id=9999, symbol="NEW.US", name="New", ticker=None, open_date=day(4),
        open_price=50.0, close_date=pd.NaT, volume=7.0)
    lots = pd.concat([lots, again, fresh], ignore_index=True)
    return replace(data, lots=lots), inputs[1]


def hourly_quotes(v, end: pd.Timestamp, seed: int = 0) -> pd.DataFrame:
    """Prices every hour of 35 days: with gaps, one ticker unknown, one all empty and one known only lately."""
    rnd = np.random.default_rng(seed)
    moments = pd.date_range(end - pd.Timedelta(days=35), periods=36 * 24, freq="h", tz="UTC", name="ts")
    names = sorted(v.lots["ticker"].dropna().unique()) + [f"{c}PLN=X" for c in v.fx.columns if c != "PLN"]
    walk = 100 * np.exp(np.cumsum(rnd.normal(0, 0.004, (len(moments), len(names))), axis=0))
    frame = pd.DataFrame(np.where(rnd.random(walk.shape) < 0.6, walk, np.nan), index=moments, columns=names)
    held = sorted(set(v.lots[v.lots["close_date"].isna()]["ticker"].dropna()))
    frame[held[0]] = np.nan
    frame.loc[: moments[-60], held[1]] = np.nan
    return frame.drop(columns=held[2])


@pytest.mark.parametrize("days", [7, 30])
def test_the_hours_of_a_span(traded_month, days):
    """Rows, sums and what has no quotes, for the whole portfolio, its parts, and without some accounts."""
    data, today = traded_month
    base, end = value_portfolio(data, today), pd.Timestamp(today)
    now = datetime(today.year, today.month, today.day, 15, 20, tzinfo=UTC)
    span = span_window(end - pd.Timedelta(days=days), end, now)
    bars = hourly_quotes(base, end)
    live = apply_live(base, *quotes(base, 1))
    sold = base.lots[base.lots["close_date"] == end - pd.Timedelta(days=5)]["symbol"].iloc[0]
    back = base.lots[base.lots["position_id"] == "again"]["symbol"].iloc[0]
    parts = [Slice(), Slice(frozenset({"stock"})), Slice(frozenset({"cash"})), Slice(symbols=frozenset({sold})),
             Slice(symbols=frozenset({back})), Slice(symbols=frozenset({"NEW.US"}))]
    for v in [base, *(slice_valuation(live, part) for part in parts)]:
        for known in (bars[bars.index <= now], pd.DataFrame()):
            want, missing = plain_span_rows(v, span, known if len(known) else bars.iloc[:0, :0])
            got = span_values(v, span, known)
            pd.testing.assert_frame_equal(got.rows, want, check_dtype=False, rtol=1e-12)
            assert got.missing == missing
            accounts = sorted(want["account"].unique())
            for leave_out in (frozenset(), frozenset(accounts[:1]), frozenset(accounts)):
                sums = span_totals(v, span, known, leave_out=leave_out)
                rest = want[~want["account"].isin(leave_out)].groupby("ts")
                for series, expected in ((sums.total, want.groupby("ts")["value_pln"].sum()),
                                         (sums.invested, rest["value_pln"].sum()),
                                         (sums.fx_move, rest["fx_move"].sum()),
                                         (sums.fx_part, rest["fx_move"].sum().cumsum())):
                    pd.testing.assert_series_equal(series, expected, check_names=False, check_freq=False,
                                                   check_exact=True)
    gap = span_totals(slice_valuation(base, Slice(symbols=frozenset({back}))), span, bars).total
    assert len(gap) < len(span_totals(base, span, bars).total)  # no moments while it was not held
    before = span_window(end, end - pd.Timedelta(days=1), now)  # nothing to show
    assert span_values(base, before, bars).rows.empty and span_totals(base, before, bars).total.empty


def test_hours_after_inflation(v, inputs):  # noqa: F811
    end = pd.Timestamp(inputs[1])
    span = span_window(end - pd.Timedelta(days=7), end, datetime(end.year, end.month, end.day, 12, tzinfo=UTC))
    bars = hourly_quotes(v, end)
    factor = pd.Series(np.linspace(1.3, 1.0, len(v.total)), index=v.total.index)
    rows = span_values(v, span, bars).rows
    by_row = factor.reindex(moment_days(pd.DatetimeIndex(rows["ts"]))).to_numpy()
    real = span_totals(v, span, bars).restated(factor)
    for series, column in ((real.total, "value_pln"), (real.fx_move, "fx_move")):
        want = (rows[column] * by_row).groupby(rows["ts"]).sum()
        pd.testing.assert_series_equal(series, want, check_names=False, check_freq=False, rtol=1e-11,
                                       atol=1e-8)


# ----------------------------------------------------------------------------------------- "Dzisiaj" by US sessions


@pytest.mark.parametrize("cut", [0, 1, 2, 5, 60])
def test_today_by_us_sessions(v, cut):
    """Every day's session worked out again, as before they were kept."""
    values = v.total.iloc[: len(v.total) - cut]
    flows, moved = v.flows.set_index("date")["amount_pln"].sort_index(), market_days(v)
    end, returns = values.index[-1], daily_returns(values, flows)
    session = pd.Series([pd.Timestamp(session_of(d.date())) for d in values.index], index=values.index)
    for hour in (3, 20):  # before the open and after it
        now = datetime(end.year, end.month, end.day, hour, tzinfo=UTC)
        for days in (moved, moved[:0]):
            opened = pd.Timestamp(last_opened_session(now))
            shown = sorted(s for s in set(session[session.index.isin(days)]) if s <= opened)
            day = shown[-1] if shown else end
            base = pd.Timestamp(previous_trading_day(day.date()))
            tile = today_result(values, flows, days, by_us_session=True, now=now)
            assert (tile.day, tile.base, tile.until) == (day, base, min(day, end))
            assert tile.change == change_since(values, flows, base, min(day, end))
            chained = chained_returns(returns, session)
            pd.testing.assert_series_equal(tile.per_day, chained[chained.index.isin(shown)])
