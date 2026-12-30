# Panels: what each one recomputes and when

One section per page of the UI (`src/finance_analytics/app/views/`) and one for the sidebar. Each section answers:
what makes the panel run again, what it reads, what is computed once per data version, what is computed on every
redraw, and what goes to the browser. **Update a page's section in the same change that alters the page, its
fragments, or what it computes** (CLAUDE.md, `docs/ui-guidelines.md` §7 and §8). `tests/test_panels_doc.py` checks that every page
has a section with all five fields.

## How redrawing works (D-069, D-071)

- The browser keeps one WebSocket to Streamlit. There is no page reload: a *full run* reruns the page script after a
  click, a page change or `st.rerun()`. A *fragment* (`@st.fragment(run_every=…)`) reruns only its own function on
  a timer, and only its elements go to the browser.
- `st.plotly_chart` gives a chart a new element ID whenever its figure changes, and its frontend reads the figure only
  on mount: a live redraw removed the chart and drew it from scratch, empty for a frame or two (a blink). Charts in
  live fragments therefore use `ui.live_chart` (`show(..., live=True)`, `show_spark`, `show_detail`): one chart per
  key, updated in place with `Plotly.react`, plotly.js served locally from the app's `static/` folder (D-072). It
  follows the width of its place in the browser alone, without a rerun (`followWidth`, D-139).
  While a fragment runs, its elements are not dimmed (CSS in `ui.components`); a full run still dims and shows
  "Przeliczam…".
- A fragment must draw all of its elements on every run; what it does not draw disappears. So "redraw only when
  something changed" is not possible inside a fragment. But it need not *compute* them again: Portfel's figures live in
  `ui/portfolio_view.py`, kept under a key of everything they depend on (D-111, below), and the fragments only draw
  them. Live fragments also slow down while markets are quiet (`ui.data.live_every`, D-071):
  - the user's pace (`Preferences.redraw_seconds`: the stream setting, 1–60 s (D-077), or 30 s while polling) while any
    tracked exchange is in session, US pre-market and post-market included;
  - 60 s while only currencies trade (weekday nights), 5 min while nothing trades (weekends);
  - an exchange opening or the last one closing reruns the page once, so the new pace applies (not while a chart
    dialog is open).
- Live quotes change only the last day. The valuation of the whole history is cached once per data version and day
  (`ui.data._history`, without live quotes). Every redraw lays the newest quotes over its last day
  (`valuation.apply_live`), number for number what a full valuation with them gives (tested). The whole history is
  valued again only when `data_version` changes (an import, a market update, a manual entry), at midnight, or where
  the shortcut could differ (`apply_live` returns None).
- With a new price, only what it changes is worked out: whatever needs every day of the history but changes only on the
  last one is computed once from `_history` and finished with the newest quotes (`attribution.Gains.with_last_day`,
  `returns.ResultTrends.with_today`, D-111). That holds only while `ui.data.on_history(key)`; otherwise it is computed
  in full.
- While a market update saves prices (ticker by ticker, in its own thread), `data_version` keeps the market parts it
  had at the start (`valuation.market_update`), so pages value the history again once, when the update is whole.
- A row dated in the future in a CSV file kept by hand is skipped when the file is read, and its day is noted
  (`future_rows`). On every full run, each page that shows figures asks whether that day has come (`sync.rows_due` in
  `require_database`, one small query) and if so syncs before it is drawn, once per such day (D-154).
- Keys used below: *data version* = `valuation.data_version(db)` + today's date + `MODEL_VERSION`; *live key* =
  the live prices and rates from `live_quotes` (today's only; a newer saved bar of the day replaces one, D-114).

Measured on the demo data on a PC (2026-12-16, `scripts/bench_pages.py`, ms, medians, no network), before and after
D-111. One redraw of Portfel is `headline()` + `positions()`. On a Raspberry Pi 3 every figure is many times larger.

| Portfel, one redraw | 1D | 1T | 1M | 1R | Maks. |
|---|---|---|---|---|---|
| with a new price, before → after | 192 → 84 | 173 → 94 | 216 → 113 | 135 → 64 | 138 → 65 |
| without one, before → after | 192 → 19 | 174 → 21 | 215 → 20 | 134 → 18 | 137 → 19 |

Earlier measurement, on the demo data (1039 days, 26 positions, 13 tickers), stream every 5 s, period "Maks.", on 2026-11-18.
Profiled times are about 1.5–2× the real ones.

| | before D-071 | after D-071 |
|---|---|---|
| valuation per redraw (profiled) | 219 ms (whole history) | 27 ms (`apply_live`) |
| `headline()` per redraw, Maks. / 1D (profiled) | 207 / 306 ms | 108 / 179 ms |
| `positions()` per redraw (profiled) | 90 ms | 63 ms |
| Streamlit process on Portfel, 1 min (whole process) | 9.9 % of a core | 5.8 % of a core |
| the same on Ustawienia (feed and sidebar only; code not changed) | – | 2.5 % of a core |

## Portfel (`views/portfolio.py`)

- **Refresh:** full run on load and on any filter change (Okres, Filtr, Estymacja z USA, Po inflacji, Podział). A change of Okres
  or of Estymacja z USA also saves it to `config/settings.yaml` (D-093, D-115). The main chart's "Pokaż" (Wynik / Wartość) and
  "S&P 500 dla porównania" rerun only `headline()` (D-092). Two live fragments in
  online mode, `headline()` and `positions()`, every `live_every(preferences)`. Offline: no timer. A fragment run
  that finds a new day, or a change of market pace, reruns the whole page.
- **Inputs:** `ui.data.load_valuation` (positions, cash ledger, prices, NBP rates, bonds, bank balances,
  `live_quotes`, or a newer bar of the day from `intraday_quotes`, D-114, US prices only from today in New York, D-133; the filtered part when the page's "Filtr" is on, D-085, D-087), `reports.filter_options` (the filter's choices), `cpi_monthly` (Po inflacji), `intraday_quotes` (1D every 5 minutes; 1T and 1M every hour, D-097; US prices put on their New York day on every read, `by_us_day`, D-133, a few ms), `config/settings.yaml` (also the period it opens on and the state of Estymacja z USA).
- **"Estymacja z USA"** (D-113), off by default, then as last left (D-115): one more layer on the valuation, part of `LiveKey` (`estimate`), so
  every figure kept under that key is either real or estimated, never mixed. A full run reads the portfolio's ETFs, their
  twins and recent closes once per data version (`ui.data.portfolio_twins`) and checks that some twin has a quote. With
  the switch on: the factors of the past 40 days (`estimate.past_factors`, about 200 index lookups) once per fetch of
  bars, hour and data version (`_past_estimate`); the corrected history (`_estimated_history`, 1 entry) once per new set
  of factors; on every redraw today's estimated prices (`estimate.prices_now`, a few index lookups per ETF), which go
  in with the live prices; in 1D, 1T and 1M the ETFs' quotes corrected before the curves (`estimate.estimated_quotes`,
  vector maths over the saved moments). Switched off it costs nothing but the two checks of the full run.
- **Computed once per data version:** the valuation of the whole history (`_history`); the CPI factor
  (`portfolio_view.price_level`); the closes of the S&P 500 for "Czy pobiłeś giełdę?"
  (`ui.data._index_closes`, D-169: in dollars, no rate is applied); per filter, the filtered part of the history with its flows
  (`ui.data._sliced_history`, 2 entries, D-135); the US session of every day (`today._sessions`); per filter, the currency gains and daily sources of every day but
  the last (`portfolio_view.gains_history`), and per filter and "Po inflacji" the cost, the cost in the instrument's
  currency and the 90-day trends of the holdings (`portfolio_view.positions_history`), D-111. "Alokacja dziś"
  (`ui.data.composition(only_today=True)`, drawn by `components.allocation`: a thin bar and each part's figures,
  plain HTML, D-096), which is outside the fragments and so
  changes only on a full run.
- **Computed on every redraw:** only the key of the figures (`portfolio_view._view_key`: the newest quotes with the
  live S&P 500, two small queries) when nothing in it changed; then the kept tiles, chart and table are drawn again
  (D-111, at most 8 headlines and 4 tables kept, shared by every tab, none holding a valuation). **The key must name
  everything the figures depend on:** the data version, the live quotes, the estimate, the day, the filter, "Po inflacji",
  "Dzisiaj" by US session and the last one opened, the clock in steps of 5 minutes (the hourly axes end "now"), and for
  `headline()` also the period, the theme, the fetches of bars (`market.intraday.version`, in every period since the
  sparkline of "Dzisiaj" is its day every 5 minutes, D-117), the live S&P 500 and, while polling, the minute of the last
  price. When something did change:
  - `headline()` (`portfolio_view.compute_headline`): live valuation (`apply_live`, cached per live key, 2 entries);
    `total`, flows, TWR, underwater and "Dzisiaj" over the whole history, the last day of the currency gains and of the
    breakdown by source (`Gains.with_last_day`, D-088); the S&P 500 up to now
    (`ui.data.load_index_to_now`, D-167: its closes, then a few single quotes from `intraday_quotes`) and the shadow
    portfolio of the period in it (`benchmark.against_index`, D-169: `compare` once, vector maths) with the portfolio's
    currency mix (`fx_daily` from the same `daily_sources`, D-090). Every tile but "Wartość portfela", and the "Wynik" chart, use the
    investments (D-102, D-103): `slicing.without_accounts` drops the bank accounts (a filter of a few thousand rows)
    and TWR, XIRR, the currency gains, the sources and "Dzisiaj" run on them instead of on the whole; the whole valuation's
    total stays for "Wartość portfela" and the "Wartość" chart; the result is measured from
    `returns.opening_capital` (D-126) and ends at `ui.data.period_end` (1D: with the tile's day, D-124); the 5-minute and hourly rows are split by account
    (one `isin` each); in 1D instead its 5-minute version (`benchmark.day_against_index`, from the
    saved quotes of the S&P 500, in the same read of `intraday_quotes` as the portfolio's, D-091) and the currency
    tile from the 5-minute rows (one group-by); "Rocznie od początku" (D-095): one XIRR from the first day to
    today (two with the CPI factor), its earlier points cached per data version (`xirr_history`: every day of
    a period up to a year, else every week, without the first month, D-139; solved together, up to ~8 ms on the demo,
    D-135); eight sparklines (`ui.data.daily_trend`: every weekday up to a year, else every week, D-139; plain
    dicts, drawn on every run); one main chart, written to JSON once per view (`live_chart.ReadyFigure`)
    (D-092): "Wynik" (`charts.result_chart`) or "Wartość" (`charts.area_total`, in 1D `charts.intraday_chart`), with
    the S&P 500 line when its switch is on (the portfolio less the tile's gap, D-169), and each line's return since the period start in the hover (the
    TWR index already computed for the tile, the shadow's `growth`). With the
    page's filter on, the part's valuation is cached per live key and filter (`_sliced`, 2 entries): the live quotes put
    on the kept part of the history (`slicing.slice_live`, ~5 ms, D-135). Only on a day with a trade, whose flows follow
    the quotes, or where `apply_live` refuses, the part is worked out in full (`slicing.slice_valuation`: quantities and
    unit values per position over the whole calendar, ~23 ms). With 1D also `day_of` and `load_intraday`
    (`intraday_values`, every row × every 5 minutes, vectorised) on the day's quotes (`load_day_quotes`: those before
    the current hour cached like in 1T and 1M). With 1T and 1M (D-097) `load_span_totals`: the quotes
    before the current hour cached per `market.intraday.version` (the number of fetches, one query), the current hour read fresh,
    offline without those after the last day the holdings are valued for (D-167),
    then `intraday.span_totals` (every daily row × its day's hours summed as arrays, without laying out the ~26 000 rows
    of 1M; ~5 ms in 1T, ~6.5 ms in 1M, D-135; a new price rescales every hour of the days an instrument was held, so
    there are no older hours to keep), the pin to the period's figures, `moment_index`, and the hourly shadow S&P 500 (`benchmark.against_index` once more on the hourly values, in nominal
    złoty also with "Po inflacji", D-127).
    Measured on the demo: ~18 ms on top of the daily work. In every period the sparkline of
    "Dzisiaj" (D-117): the tile's day every 5 minutes, the same curve as 1D's (in 1D that curve itself). Elsewhere
    one `coverage` query, `load_day_quotes` (the same cache as 1D's; `read_intraday` pivots the current hour's rows
    with a plain `pivot`, the primary key being one row per ticker and minute) and `intraday.day_total` (the rows ×
    moments as numpy sums, without laying out the long frame of `intraday_values`), then `today.day_moves` (the
    result since the base close over that close and the day's flows) and `without_weekend`. Without 5-minute quotes
    of that day: the last month of sessions, as before. Measured apart on the demo: ~15 ms per new price (the quotes
    ~7, the sum ~6), against ~25 ms with `intraday_values`.
  - `positions()` (`portfolio_view.compute_positions`): holdings on the last day, the last point of the 90-day result
    trends, "Wynik %" in the instrument's currency (the kept cost against today's value), "Dzisiaj %" per position
    (`today_result` for the day and its base close, then `today.position_day_returns`, two group-bys). The table and
    its search are drawn on every run.
- **Sent to the browser:** per `headline()` run: eight KPI tiles in two rows of four (D-092, D-095), with sparklines
  (~3.5 KB each and up to ~6 KB more in YTD and 1R, D-139; "Dzisiaj" up to ~14 KB late in the day, a point every
  5 minutes, D-117) and the main chart (~44 KB
  on Maks.). Per `positions()` run: the holdings table (~55 KB with 26 positions), every row shown (D-082). Whole page ~142 KB
  (Maks.), ~117 KB (1D), measured before D-092 (one chart fewer since, and the allocation is plain HTML instead of a chart, D-096). The main chart, the
  sparklines and the "Pełny wykres" dialog are live charts
  (`ui.live_chart`, D-072): the same chart takes each new figure with `Plotly.react`, so it never disappears. Zoom
  survives redraws of the same view (`view=` period and unit) and resets on a new one. An open KPI dialog stays
  open. The allocation outside the fragments is plain HTML (`components.allocation`, D-096). The KPI values roll
  their changed digits (`ui.ticker`, D-074): a page script over the tiles, nothing extra from the server. While
  "Pełny wykres" is open, `headline()` also computes today every 5 minutes for that tile (`Kpi.series_today`,
  D-076), only then.

## Majątek (`views/net_worth.py`)

- **Refresh:** full run on load, on "Okres" and either "Widok", when the window "Dodaj" or "Zaktualizuj" opens or closes, and after saving in it
  (then `sync` and `st.rerun()`). A field of a window reruns only that window (D-156, D-158). "Pobierz ceny" takes
  two runs, as on "Dane rynkowe", then `st.rerun()`; so does "Sprawdź ceny ofert" (D-155). Each full run hashes the
  two files of the page and syncs first when they were edited by hand since the last sync (`wealth_changed`, D-151). Each
  save checks the values file again, and that both files can be written now (`save_problem`, D-165). Both buttons stand under the table of items; the window is drawn before the figures
  (`edit_window`), so it does not wait for them. The buttons are disabled while `asset_values.csv` is not UTF-8 or lacks a column (`values_problem`), and the
  table "Historia kwot" is locked while the file has a bad row or columns of the user's own (`extra_columns`, D-154).
- **Inputs:** `load_net_worth` (the valuation with live quotes, `net_worth.load_wealth` and the downloaded public
  prices), `wealth_items`, `wealth_amounts`, `wealth_issues`, `property_areas` and `county_areas_ready`
  (the county of a flat in the windows and the explanations); the session: `PAGE_DIALOG` (what the window
  shows: the types, a kind, the debt or the window "Zaktualizuj"), which `main.py` clears when another page opens; the files `config/assets.yaml` and `manual/asset_values.csv` for the forms
  (`ui/wealth_add.py`, `ui/wealth_update.py`, `ui/wealth_forms.py`) and the editable table (`ui/saved_rows.py`); `resources/places.csv` for counties and communes.
- **Computed once per data version:** the valued history (`_history`); the estimates of automatic items (`_appraisals`),
  keyed by the downloaded prices (`appraisal_version`, the gold price among them), the items and amounts
  (`wealth_version`) and the day, with the parking places of flats that are valued from sales (D-170); the net worth
  day by day (`_net_worth`), whose key has all of these and the live quotes.
- **Computed on every redraw:** the parts of the change of the things and debts typed in over "Okres"
  (`explain_change`, D-163) with the cost of finishing flats (counted from the purchase, D-164, D-174), their gain day by day for the
  tile "Wartość majątku" (`gains`, D-171), the parts per day (`by_group`), tiles, both charts (the things without the portfolio only
  when there is a portfolio too, D-162), tables, the captions about parking places and storage rooms (`extras_note`, D-170)
  and the sentences of "Jak powstały wyceny". One small query tells which items wait for prices
  (`wealth_without_prices`), a flat also for those of its parking place; those of GUS and Eurostat count for flats, and for what flats move,
  only when the estimate has no value or misses something (D-165).
- **Sent to the browser:** the whole page on each run.
- **Sent out:** on "Pobierz ceny" (in both network modes, D-031): `market.update.update_property_prices`, which asks the
  public sources by voivodeship and kind of property (the register's files, D-160), by county (GUS) or for the whole
  country, never by item. When the user chooses a county for a flat (D-157): `market.update.update_county_areas` sends
  the voivodeship's code and codes of areas; online at once, one time per county and session, offline or after a failure
  only on "Pobierz okolice" or "Spróbuj ponownie". The form waits under a spinner, up to about a minute. On "Sprawdź ceny ofert" (also in both modes, D-155) `market.offers.car_offers` sends the make,
  model and year of one car to Otomoto and reads one page, once a day for a car while the app runs. Nothing else calls
  it. The answer stays in the session until the user saves the amount.

## Zwroty (`views/returns.py`)

- **Refresh:** full run on load and on filter changes. No fragments. In online mode the sidebar reruns the whole
  app at most once a minute when new live quotes arrived (`main.LIVE_PAGES`). Kept that way after measuring
  (D-071): 160–205 ms per run with a new price, ~85 ms without one (D-135).
- **Inputs:** `load_valuation` (the whole portfolio; the filter is on Portfel only, D-087), `cpi_monthly`,
  `intraday_quotes` (1D; 1T and 1M every hour, D-097). 1D ends with the day of "Dzisiaj" (`ui.data.period_end`, D-124),
  except the monthly returns, always of the whole history.
- **Computed once per data version:** the valuation of the history (`_history`).
- **Computed on every redraw:** only the key of the figures (`VIEW_KEY`) and the drawing when nothing in it changed
  (`_figures`, 8 entries shared by every tab, none holding a valuation, D-135). **The key must name everything the
  figures depend on:** the live key (data version with the CPI, live quotes, day), the period with its start and end,
  in 1D the day's window, and in 1D, 1T and 1M the saved quotes (`market.intraday.version`) and the clock in steps of 5
  minutes. The composition's bars are kept per key, "Podział" and theme (`_composition_bars`). The tiles' sparklines
  have the points of Portfel's (`ui.data.daily_trend`, D-139).
  When something did change: live valuation (`apply_live`), TWR and XIRR for the portfolio and each account,
  drawdowns, monthly returns heatmap, attribution (prices × currencies × other), the composition over time
  ("Skład portfela w czasie", `ui.data.composition` of every day, then bars per day, week or month; moved from
  Portfel, D-092); 1D: `load_intraday`, and the composition's hourly bars from its rows (`Composition.fold`);
  1T and 1M: `load_span` as on Portfel (older quotes cached), then the hourly TWR per account, the drawdown and
  the chained price / currency split (`Intraday.split(flows)`), each pinned to its daily figure.
- **Sent to the browser:** the whole page on each run: KPI row, TWR line chart, drawdown chart, heatmap, tables,
  the composition bars.

## Porównanie (`views/compare.py`)

- **Refresh:** full run on load and on any change of Okres, the series picker or Miara. No fragments. In online mode
  the sidebar reruns the whole app at most once a minute when new live quotes arrived (`main.LIVE_PAGES`), like
  Zwroty. The series picker is this page's filter (D-086). On the first visit it holds "Cały portfel" and every class
  held today but cash (D-121).
- **Inputs:** `load_valuation` (the whole portfolio), `reports.filter_options` (the
  series offered), the S&P 500 in PLN (`load_benchmark`, when chosen), `intraday_quotes` (1D, which ends with the day
  of "Dzisiaj", D-124).
- **Computed once per data version:** the valuation of the history (`_history`); the S&P 500 in PLN.
- **Computed on every redraw:** live valuation (`apply_live`); `compare.compare_parts`, kept while the quotes, the
  period and the chosen series stay the same (`_lines`, D-111): the parts' flows (`slicing.part_flows`, trades at the
  lots' purchase and sale values, D-121) once, then per
  chosen series (at most 8) its daily value, TWR index, result and drawdown; the S&P 500 line; 1D: `load_intraday` once for the whole portfolio, then the 5-minute values grouped per series.
- **Sent to the browser:** the whole page on each run: period control, series picker, one line chart, one table.

## Portfele modelowe (`views/model_portfolios.py`)

- **Refresh:** full run on load and on any change of Model, Z gotówką w banku or Wpłata do podziału. Live quotes are
  read but do not rerun it: not in `main.LIVE_PAGES` and no fragments (D-116).
- **Inputs:** `load_valuation` (with live quotes online), only its last day; `reports.model_classes` (the class of
  every instrument, set at sync), `reports.bank_accounts`; `config/model_portfolios.yaml` with the shipped
  `resources/model_portfolios.yaml` (`sources.model_portfolios.load_models`); `config/instruments.yaml` (which classes
  the user set, for the list at the bottom).
- **Computed once per data version:** only the valuation.
- **Computed on every redraw:** the class of each of today's rows (`classify_rows`), the distance from every model
  (`ranking`: nine models, a few milliseconds), the chosen model's mapping and its gaps (`map_to_model`, `gaps`).
- **Sent to the browser:** the whole page on each run: four tiles without charts, one bar chart of at most 20 pairs of
  bars (the model's classes, what it lacks by class held, "Bez klasy"), the table per class, the ranking of the models
  and the list of holdings in an expander.

## Co by było, gdyby… (`views/what_if.py`)

- **Refresh:** full run on load and on any change of Okres, Podatki, Po inflacji, Pokaż, Typ obligacji or the goal
  fields. Not live: not in `main.LIVE_PAGES` and no fragments; the sidebar reruns it only when the daily market update
  brought data (D-098).
- **Inputs:** `load_valuation(live=False)` (the daily valuation without live quotes) narrowed to the investments
  (`slicing.without_accounts`, D-102); `reports.bank_accounts`, `tax_wrappers`, `charges`, `dividend_actions`,
  `cpi_monthly`; `valuation.load_bond_inputs` (bond lots, series and rates); `dividends.load_events`;
  `config/settings.yaml` (the goal).
- **Computed once per data version:** keyed by (database, data version, today, `MODEL_VERSION`, the bank accounts left
  out), D-135: the investments with the bond series, rates and tax wrappers (`investments`, one shared read-only
  `scenarios.Inputs`), and in it, on first use, the values per account, the currency gains and the gain of every lot
  (`tax.lot_gains`); the CPI level of every day and the market days (`days_of`); the dividends paid (`dividends_paid`).
  From these, section A per period, bond type and tax mode (`scenarios.lines`: seven shadows, under 0.1 s on the demo
  for Maks.); sections B and C per period (`insights.unsold`, `purchases`, `timing`, `costs`).
- **Computed on every redraw:** the CPI factor from the kept level, the curves of the chart (`Wynik`, `Wartość` or `Zwrot %`, the
  last from the kept growth of each shadow and the portfolio's TWR index, D-141), the ranking table with XIRR (`period_xirr`, two points and the flows), the cards' sentences, "Po inflacji" scaling of the costs and
  purchases, section D (daily results, the longest run, monthly TWR, the real profit, the goal projection).
- **Sent to the browser:** the whole page on each run: one line chart of up to seven lines (one point per day), one
  table of seven rows, 10 answer cards and their expanders (the sales table, at most 10 purchases, the costs by year).

## Optymalizacja podatkowa (`views/tax_plan.py`)

- **Refresh:** full run on load and on any change of Sposób sprzedaży, Dane do PIT-38 or the list of positions. Live
  quotes are read but do not rerun it: not in `main.LIVE_PAGES` and no fragments, so the proposal stays still (D-109).
- **Inputs:** `load_valuation` (with live quotes online), `reports.tax_wrappers`, the calendars of
  `market.settlement`, `config/settings.yaml` (`tax_losses`, `tax_other`), the clock (which markets can still settle
  this year).
- **Computed once per data version:** only the valuation.
- **Computed on every redraw:** the gain of every lot (`tax.lot_gains`, about 20 ms for 300 lots), the losses carried
  from earlier years, what can be sold, the proposal and the year's tax before and after (`portfolio.tax_plan`).
- **Sent to the browser:** the whole page on each run: four tiles without charts, the list with one option per position
  (or per instrument and account with FIFO), the table of sales (how many shares of each, D-112), the table of the
  other positions and the year's bill.

## Dywidendy (`views/dividends.py`)

- **Refresh:** full run on load and on filter changes; like Zwroty, at most once a minute in online mode when
  new live quotes arrived (`main.LIVE_PAGES`), ~70 ms per run.
- **Inputs:** `load_valuation` (portfolio value for the yield, and the day 1D shows, D-124), dividend and withholding-tax events with NBP rates
  (`dividends.load_events`).
- **Computed once per data version:** `dividend_payments` (`st.cache_data` keyed by the data version) and the
  valued history.
- **Computed on every redraw:** live valuation (`apply_live`), the period window, sums per month, company and tax
  year, PIT-38 estimate.
- **Sent to the browser:** the whole page: KPI row, monthly stacked bars, tables.

## Obligacje (`views/bonds.py`)

- **Refresh:** full run on load, on filter changes and after an edit of `manual/bonds.csv` (form, deletion or upload,
  then `sync` and `st.rerun()`). No timer: bonds do not use live quotes. Each run hashes `bonds.csv`, `bond_series.yaml`
  and `accounts.yaml` and syncs first when they were edited by hand since the last sync (`bonds_changed`, D-153).
- **Inputs:** `bond_lots`, `bond_series`, `bond_accounts`, `bond_issues`, the shipped series and rate files,
  `cpi_monthly`; the file `manual/bonds.csv`, looked at on each run: while it is not UTF-8 or lacks a column, the page
  shows only the reason (`file_problem`, D-154). When a purchase is deleted, its row is compared with the confirmed
  purchase (`bonds.delete_lot`).
- **Computed once per data version:** `bond_inputs` and `bond_history` (`bonds.value_lots`), both `st.cache_data`
  keyed by the data version.
- **Computed on every redraw:** tables, KPI tiles and the value chart from the cached history.
- **Sent to the browser:** the whole page on each run.

## Gotówka (`views/cash.py`)

- **Refresh:** full run on load and after an edit of `manual/cash_balances.csv` (form, table or upload, then `sync` and
  `st.rerun()`). No timer. Each run hashes `cash_balances.csv` and `accounts.yaml` and syncs first when they were edited
  by hand since the last sync (`cash_changed`, D-152). While `cash_balances.csv` is not UTF-8 or lacks a column, the page
  shows only the reason (`file_problem`, D-154).
- **Inputs:** `bank_accounts`, `cash_snapshots`, `cash_issues`, `account_kinds`, `load_valuation` (bank rows of the
  valuation, live rates on the last day in online mode); the file `manual/cash_balances.csv` for the editable table
  (`ui/saved_rows.py`), which is locked while the file has a bad row or columns of the user's own (`extra_columns`,
  D-154).
- **Computed once per data version:** the valued history (`_history`).
- **Computed on every redraw:** live valuation (`apply_live`, only on a full run here), balances per account and
  currency, charts.
- **Sent to the browser:** the whole page on each run.

## Importy (`views/imports.py`)

- **Refresh:** full run on load and after an import (upload or inbox) or "Przebuduj bazę z plików", then `st.rerun()`.
  Both buttons are disabled while either works (D-140). No timer; the inbox is checked by the sidebar.
- **Inputs:** `source_files`, `accounts`, `cash_ledger`, `positions`, `issues` (via `reports`), the manual CSV
  files.
- **Computed once per data version:** nothing cached; every query is a small read of SQLite.
- **Computed on every redraw:** account overview, operations and positions of the chosen account, issues.
- **Sent to the browser:** the whole page on each run (tables can be large for a long history).

## Dane rynkowe (`views/market.py`)

- **Refresh:** full run on load and after "Pobierz brakujące dane" (`update_market`, then `market.live.update_twins` for
  "Estymacja z USA", D-113, then `st.rerun()`). No timer.
- **Inputs:** `prices` (a day Yahoo left out holds its last quote, D-130), `fx_rates`, `cpi_monthly`, `fetch_log` (via
  `reports`); for "Majątek" `property_sales` and `price_series` (`reports.property_coverage` and
  `reports.property_series_coverage`, D-145). The update ends with those prices when
  they are due.
- **Computed once per data version:** nothing cached.
- **Computed on every redraw:** coverage tables and the price or rate chart of the chosen ticker or currency.
- **Sent to the browser:** the whole page on each run.

## Ustawienia (`views/settings.py`)

- **Refresh:** full run on load and after saving a setting or a reset (`st.rerun()`). A reset also clears
  `st.cache_data` and `st.cache_resource`. The fragment `resource_usage()` ("Zużycie zasobów", D-073, D-142)
  redraws every 5 s.
- **Inputs:** `config/settings.yaml`, the list of files in the data directory (reset), the resource monitor's
  samples (`diagnostics.get_monitor`, sampled in its own thread every 5 s, from one minute after start-up).
- **Computed once per data version:** nothing.
- **Computed on every redraw:** the form state, the settings file path and the app version (a constant); in the fragment
  only the 1- and 5-minute averages of at most 60 samples (the app's process, and the CPU of the whole computer) and
  five small tiles.
- **Sent to the browser:** the whole page on each run (small).

## Sidebar (`main.py`)

- **Refresh:** two fragments on every page: `network_status()` every 5 s, `market_clock()` every 30 s. Online,
  `network_status()` reruns the whole app when the daily market update has finished, or (on Zwroty, Porównanie and Dywidendy)
  at most once a minute when new live quotes arrived; never while a dialog is open. The inbox check imports new
  exports at most once a minute and reruns the app if it did; with a dialog open, the run that closes it shows the data.
- **Inputs:** `config/settings.yaml`, the feed status (`market.feed`), `live_quotes` (time of the last price), the
  inbox folder, market hours (rules only, no network), the resource monitor (D-073): a red "Wysokie zużycie
  zasobów" link to Ustawienia only while the app's own 1-minute CPU or memory is high.
- **Computed once per data version:** nothing.
- **Drawn outside the fragments, on a full run only:** the privacy line and the version of the running app. A full run
  that opens another page also closes the window of the page left behind (`PAGE_DIALOG`, D-156).
- **Computed on every redraw:** the mode badge, the live lamp and text, the list of exchanges with the time to
  their next change. The feed and the daily market update (`market.auto.DailyUpdate`, one for every tab, D-111) run in
  their own threads: from the second run on, the feed is only `touch()`ed here and the update only checked (one query).
  `settings.yaml` is parsed only when the file changed. With the stream on, a stream
  that sends nothing for a minute while markets trade is replaced by polling every 2 minutes ("strumień milczy",
  D-075).
- **On a phone** it starts closed, since it covers the page there; on a computer it starts open. The browser remembers
  the viewer's choice (D-136).
- **Sent to the browser:** a few small elements per run. With the stream on and the Ustawienia page open (no live
  page fragments), the whole Streamlit process used 2.5 % of a core (feed and sidebar).
