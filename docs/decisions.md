# Decision log

The single place for requirements, architecture decisions and open questions.
Append-only: new entries get the next free ID; a decision that changes is not edited
or deleted but marked `Superseded by D-xxx` and a new entry is added.

- **R-xxx**: requirement (what the tool must do or respect)
- **D-xxx**: decision (date, status, context, decision, consequences)
- **Q-xxx**: open question (resolved questions point to the decision that closed them)
- **I-xxx**: idea for later; not planned yet, revisit once the prototype works

Statuses: `Proposed`, `Accepted`, `Superseded by D-xxx`, `Rejected`.

---

## Requirements

| ID | Requirement | Added |
|---|---|---|
| R-001 | Daily historical value of the whole portfolio in PLN, split by account and by asset class. | 2026-11-16 |
| R-002 | Return split into the instrument's own return (in its currency) and the FX part: `(1 + r_PLN) = (1 + r_local) × (1 + r_FX)`. | 2026-11-16 |
| R-003 | Dividends: gross, withholding tax, net; over time and per company. | 2026-11-16 |
| R-004 | Nominal and real return (after inflation, using historical CPI from GUS). | 2026-11-16 |
| R-005 | Metrics: TWR, XIRR, drawdown. | 2026-11-16 |
| R-006 | XTB accounts (PLN, EUR, USD, IKE, IKZE) are loaded from the manual xlsx export of xStation's account history. XTB has no public API. | 2026-11-16 |
| R-007 | Cash at banks is entered by hand as a balance on a date; statement importers may follow (see *Integrations*). | 2026-11-16 |
| R-008 | Polish retail treasury bonds (EDO, COI, …) are entered by hand as series, purchase date and quantity. The tool values them itself, including inflation indexation. | 2026-11-16 |
| R-009 | Privacy: the user's data never leaves the machine. The only outbound traffic is public market-data requests (prices, FX rates, CPI, bond parameters). | 2026-11-16 |
| R-010 | Browser UI on localhost. A polished look and good charts are a requirement, not an extra. | 2026-11-16 |
| R-011 | Manual entries through UI forms or CSV/YAML files. | 2026-11-16 |
| R-012 | Market data is cached locally so APIs are not queried on every start. | 2026-11-16 |
| R-013 | Real financial data is never committed to the repository; only synthetic mock data. | 2026-11-16 |
| R-014 | Some XTB holdings are priced in USD and EUR (also on the PLN account), so FX rates are needed for valuation. | 2026-11-16 |
| R-015 | **Privacy-first is the product's main promise.** The app must be able to run 100% locally: no server-side processing, no telemetry, no outbound calls at all when the user chooses so. Any network use is limited to public market data, is visible to the user and can be switched off. | 2026-11-16 |
| R-016 | Online/offline mode, switchable in the app settings. **Online:** live prices, FX rates and all other external data kept up to date automatically. **Offline:** the app works only on already fetched data and makes no network calls. | 2026-11-16 |
| R-017 | Compare the portfolio's allocation with model portfolios published by a Polish personal-finance author (e.g. conservative, balanced, aggressive): which one it matches or is closest to, and how much is missing to reach each. Details open in Q-008. | 2026-12-14 |
| R-018 | Answer interesting questions about the portfolio on one page: what the same money would have made elsewhere (S&P 500, MSCI World, WIG, gold, treasury bonds, bank deposits, cash under the mattress); the user's own decisions (sales, best and worst purchases, timing of deposits); costs and taxes (what was paid, what IKE/IKZE saved); curiosities (average earnings, the first 1 000 zł, best and worst days and months, inflation, when a target is reached). Details in D-098 to D-101. | 2026-12-14 |
| R-019 | Near the end of the year, show what is worth selling to pay less capital-gains tax under Polish rules (PIT-38), and until when. | 2026-12-16 |
| R-020 | The app runs well on a small computer (Raspberry Pi 3 Model B, 1 GB of memory): short loads and little CPU while a page stays open, with the same numbers, at the redraw pace the user sets and with every setting, the price stream every second included. | 2026-12-16 |
| R-021 | Turn the gap to a model portfolio (D-116) into a plan the user can carry out: which instrument to buy or sell, on which account, for how much and about how many shares, for a transfer, buying only, or a deposit. Offline, from the data the app already has (R-015). | 2026-12-22 |
| R-022 | Show everything the user owns on one page, minus debts: the portfolio, property first of all, land, cars and other assets. Every kind of property, land and car can be valued by hand or automatically from public prices, updated about once a month, and every automatic value says how far it can be trusted. Details in D-143 to D-147. | 2026-12-23 |

---

## Decisions

### D-001 Tech stack
- **Date:** 2026-11-16 · **Status:** Accepted
- **Context:** single-user tool, local only, data-analysis heavy.
- **Decision:** Python ≥ 3.11, pandas, SQLite (one local file), Streamlit + Plotly for the UI. Market data comes from yfinance (prices, dividends, splits), the NBP API table A (FX) and GUS (CPI).
- **Consequences:** one language end to end, no server to run besides `streamlit`.

### D-002 Files are the source of truth; SQLite is a projection plus a market cache
- **Date:** 2026-11-16 · **Status:** Accepted
- **Context:** parsers will change as we learn the export formats, and manual entries should be easy to back up and diff.
- **Decision:** raw broker exports are archived under `data/raw/` (XTB: `data/raw/xtb/<account_no>/`). Manual entries live in `data/manual/*.csv` and configuration in `data/config/*.yaml`. Database tables are of two kinds:
  - *projection* tables, rebuilt from those files;
  - *market cache* tables (prices, FX, CPI), which are persistent and never dropped by a rebuild.
- **Consequences:** a parser fix is one `fa rebuild`. Performance stays good because `fa sync` re-parses only files whose sha256 or parser version changed (tracked in `source_files`). Views read only from SQLite.

### D-003 Plain sqlite3 with numbered SQL migrations
- **Date:** 2026-11-16 · **Status:** Accepted
- **Decision:** standard-library `sqlite3`, migrations as `src/finance_analytics/db/migrations/NNNN_name.sql`, version tracked in `PRAGMA user_version`. No ORM. Analytics read through `pandas.read_sql`.
- **Consequences:** a transparent schema and few dependencies. Projection tables are cheap to reshape because they are rebuilt anyway.

### D-004 Valuation computed on the fly
- **Date:** 2026-11-16 · **Status:** Accepted
- **Decision:** the daily valuation is computed in pandas from trades, prices and FX when a view opens, cached with `st.cache_data` keyed by a data version. It is not materialized in the database.
- **Consequences:** no invalidation logic. Revisit only if views become slow.

### D-005 Language
- **Date:** 2026-11-16 · **Status:** Accepted
- **Decision:** code, comments and documentation in English; the UI in Polish.

### D-006 XTB parser built from the real export structure
- **Date:** 2026-11-16 · **Status:** Accepted
- **Context:** sheet and column names must not be guessed. The export contains personal data and must not leave the machine.
- **Decision:** `scripts/inspect_xtb_export.py` runs locally on a real export and writes a masked structure report (sheets, header rows, columns, types, enumerations, masked patterns). The parser and synthetic test fixtures are built from that report. Fixtures are generated in code.
- **Consequences:** no real data in the repository or in conversations about the code.

### D-007 Scope v1: stocks and ETFs
- **Date:** 2026-11-16 · **Status:** Accepted
- **Decision:** v1 supports cash stocks and ETFs, including instruments priced in USD and EUR. CFD rows are rejected loudly, not silently skipped.

### D-008 FX rates: NBP table A
- **Date:** 2026-11-16 · **Status:** Accepted
- **Decision:** valuation uses the last NBP mid rate published on or before the valuation date. Tax-related conversions (dividends, withholding tax) use the rate from the last business day before the event (D-1), as Polish income tax rules require.

### D-009 Prices: yfinance with `auto_adjust=False`
- **Date:** 2026-11-16 · **Status:** Accepted
- **Context:** `auto_adjust=True` (the yfinance default) folds dividends into prices, which would double count them, because dividends are booked as cash from broker data.
- **Decision:** fetch with `auto_adjust=False`. `Close` is then split-adjusted but not dividend-adjusted, so historical quantities are adjusted for splits.
- **Consequences:** splits must be handled explicitly (see Q-001). London quotes in GBp are divided by 100.

### D-010 No bank aggregators
- **Date:** 2026-11-16 · **Status:** Accepted
- **Context:** an individual cannot use banks' PSD2 interfaces directly; only licensed third parties can.
- **Decision:** no PSD2 aggregators (GoCardless Bank Account Data, Salt Edge, Tink, Enable Banking, Kontomatik), because account data would pass through a third party. Bank integrations are file importers of statement exports only.

### D-011 Privacy guarantees in code
- **Date:** 2026-11-16 · **Status:** Accepted; "binds to `localhost` only" is the default since D-107, which allows another address on request
- **Decision:**
  - Network access is allowed only in `src/finance_analytics/market/`; a test enforces it.
  - Streamlit telemetry is off (`browser.gatherUsageStats = false`) and the server binds to `localhost` only.
  - The server runs headless, so there is no first-run e-mail prompt.
  - Error displays show no "Ask Google / Ask ChatGPT" links (`client.showErrorLinks = false`), because tracebacks may contain data.
  - No external fonts or CDNs in the UI.

### D-012 UI quality through a dedicated UI layer
- **Date:** 2026-11-16 · **Status:** Accepted
- **Decision:** `app/ui/` holds:
  - a custom Plotly template: a CVD-validated categorical palette in fixed order, light and dark variants, transparent background, Polish separators, quiet gridlines, a trimmed modebar;
  - components: KPI tiles, page header, empty state;
  - Polish formatting (`12 345,67 zł`, `+3,4%`).

  Pages build charts only through this layer. A colour follows its entity (account, instrument), never its rank. Composition over time is shown as stacked bars or a single total area, and part-to-whole as a segmented bar rather than a donut.
- **Consequences:** a consistent look. Business logic stays in `src/`, so the UI could be replaced later without touching calculations.

### D-013 XTB import unit is the whole export folder
- **Date:** 2026-11-16 · **Status:** Superseded by D-015
- **Context:** the xStation export is a folder with one subfolder per XTB account number. Inside, xlsx files are named starting with the currency (`PLN`, `EUR`, `USD`) or the tax wrapper (`IKE`, `IKZE`).
- **Decision:** `fa import xtb <folder>` takes the whole folder. The account is identified by the subfolder name, and the type of account by the file prefix. Account numbers stay local; the UI shows aliases from `accounts.yaml`.

### D-014 Real financial data never enters the repository
- **Date:** 2026-11-16 · **Status:** Accepted
- **Decision:** three layers of protection.
  1. `.gitignore` acts as a deny-list: `data/`, spreadsheets, statements, documents, databases and secrets. Exceptions are only public data and `*.example.*` files with fake values.
  2. A pre-commit hook (`.githooks/pre-commit`, enabled by `fa init` via `core.hooksPath`) runs `scripts/check_no_private_data.py`. The script blocks staged files from `data/`, blocked file types, YAML outside the allowlist, and content that looks like an IBAN/NRB (checksum validated) or a card number (Luhn validated).
  3. A rule in CLAUDE.md: before every commit, review the staged file list and diff and run the check.
- **Consequences:** test fixtures are generated in code. The hook is never bypassed with `--no-verify`.

### D-015 XTB account identity comes from the file, not the folder
- **Date:** 2026-11-16 · **Status:** Accepted (supersedes D-013)
- **Context:** the inspector report of a real export showed that one export subfolder can hold several account files (e.g. `PLN`, `IKE` and `IKZE`), each with its own account number in the file name (7 or 8 digits). Accounts with no activity still produce a file, but with three completely empty sheets. Format details: `docs/xtb-export-format.md`.
- **Decision:**
  - `fa import xtb <folder>` still takes the whole export folder and walks all subfolders.
  - Each xlsx file is one account. Its number comes from the file name (`<PREFIX>_<number>_<from>_<to>.xlsx`) and is cross-checked with the `Account number` cell (B1). The account type comes from the prefix.
  - Subfolder names are ignored.
  - Files with empty sheets are valid; they register the account without data.
- **Consequences:**
  - Sheet and column names live in one module, `sources/xtb/schema.py`.
  - `fa mock-xtb` writes a synthetic export with this exact layout, for tests and the demo.

### D-016 XTB data model: positions as lots plus a cash ledger
- **Date:** 2026-11-16 · **Status:** Accepted
- **Context:**
  - The Open Positions sheet lists every open position with its open time and price, regardless of the export's date range.
  - Cash Operations only covers the exported range.
- **Decision:**
  - `positions` holds one row per broker position (lot). It is opened once (from Open or Closed Positions) and optionally closed once.
  - `cash_ledger` holds every cash operation in the account currency, with a normalised type: DEPOSIT, BUY, SELL, DIVIDEND, WHT, INTEREST, INTEREST_TAX, …
  - Overlapping exports are merged:
    - operations are de-duplicated by their ID;
    - a closed record of a position wins over an open one;
    - otherwise the export with the latest end date wins.
  - Reconciliation warnings, never silent fixes, cover three cases: a purchase without a position, a sale without a closed position, and a position open in an older export but missing from the newest.
  - Formats not yet seen in a real export (`Stock sale`, Closed Positions values) are accepted with a warning so the demo works. Unknown types still fail the file.
- **Consequences:**
  - Daily holdings come from lots, independent of the cash range.
  - The cash balance comes from the ledger, so it needs exports covering the whole history.

### D-017 Market data cache and incremental updates
- **Date:** 2026-11-16 · **Status:** Accepted; days Yahoo leaves out added by D-130
- **Decision:**
  - Market data lives in persistent tables (`prices`, `corporate_actions`, `ticker_info`, `fx_rates`, `fetch_log`) that `fa sync`/`fa rebuild` never drop.
  - `fa update-market` (or the button on "Dane rynkowe") fetches only what is missing:
    - **what is needed:** each ticker from 7 days before its first trade or cash event; each currency from the first operation in that currency (account currency or instrument price currency);
    - **which days are final:** today is never marked final, so the next run asks for it again;
    - **Yahoo corrections:** the last 5 days are re-read every time to pick up late fixes;
    - **NBP:** at most 93 days per request; 404 means no quotes in the range.
  - Network access only in `market/`. Requests carry tickers, currency codes and dates, and a generic User-Agent.
  - XTB → Yahoo ticker rules: `.US` → no suffix, `.UK` → `.L`. Anything else stays unresolved (warning) until a rule is added.
  - Quotes in minor units (GBp/GBX) are converted.
  - `fa demo` rebuilds its files but keeps its database, so the market cache is not downloaded again.
- **Consequences:**
  - Re-running the update takes seconds.
  - Tests use fake clients and never touch the network.

### D-018 Developer auto-rerun
- **Date:** 2026-11-16 · **Status:** Accepted
- **Decision:** `fa ui --dev` and `fa demo` start Streamlit with `server.runOnSave = true` (with `watchdog` in the dev extras). Saving a source file reruns the open page automatically; session state survives. Plain `fa ui` does not watch files.

### D-019 Daily valuation rules
- **Date:** 2026-11-16 · **Status:** Accepted
- **Decision:** `portfolio/valuation.py` values every calendar day from the first event to today.
  - **Quantity:** +volume on the day a lot opens, −volume on the day it closes. A lot closed on day d is not held at the end of d.
  - **Price:** Yahoo close (split-adjusted), carried forward over days without trading.
  - **FX:** the last NBP rate published on or before the day; PLN = 1.
  - **Cash:** running sum of the cash ledger per account, converted at the same rate.
  - **Instruments without prices** are valued at purchase cost and flagged (`priced = False`, warning).
  - **Splits (Q-001):** when a split happened after a lot was opened, the lot volume is multiplied by the ratio only if its open price is within 25% of ratio × the adjusted close on the opening day. That case means the broker kept the pre-split volume. Every such case is reported.
  - **Cost in PLN** uses the rate of the opening day. External flows (deposits, withdrawals) use the rate of their day.
  - **"Wynik w okresie"** on the Portfel page is a simple approximation: value change minus net flows, divided by the start value plus inflows. TWR and XIRR come with the returns step.
- **Consequences:**
  - Valuation is a pure function of the inputs, tested on hand-computed examples.
  - The UI caches it per data version (`data_version`).
  - About 0.5 s for the demo portfolio (5 accounts, 2 years).

### D-020 UI guidelines as a document plus a skill
- **Date:** 2026-11-16 · **Status:** Accepted
- **Context:** Anthropic recommends packaging design guidance as a skill that loads only for UI work, rather than growing CLAUDE.md. Its generic frontend-aesthetics advice (distinctive web fonts, gradients, load animations) targets marketing pages. It conflicts with D-011 (no external fonts) and with a data-dense dashboard.
- **Decision:**
  - `docs/ui-guidelines.md` is the design system: principles, page anatomy, building blocks, charts, Polish copy, states, checklist.
  - `.claude/skills/ui-page/SKILL.md` is a short skill that loads it for UI tasks and requires a browser check.
  - CLAUDE.md keeps a one-line pointer.

### D-021 Online/offline mode (R-015, R-016)
- **Date:** 2026-11-16 · **Status:** Accepted; offline semantics refined by D-031; live prices (polling in the sidebar, `refresh_minutes`, no stream) superseded by D-069
- **Decision:**
  - **Setting:** `data/config/settings.yaml` holds `network: offline | online` and `refresh_minutes`. It can be changed on the "Ustawienia" page or with `fa settings`.
  - **Default is offline**: a fresh install makes no network calls until the user switches online, after a clear explanation of what is sent.
  - **Offline:** every network entry point (`market.update.update_market`, `market.live.update_live`, the auto-refresh) checks the setting first through `market.network.require_online` and refuses with `OfflineError`. The app works only on cached data. Tests check that no socket is opened in offline mode.
  - **Online, prices:** while the app is open, polling every `refresh_minutes` (default 5, weekdays only) fetches the latest quote of every held ticker in one pass and stores it in `live_quotes`. A Streamlit fragment polls and reruns the page only when something changed. This was chosen over Yahoo's streaming WebSocket: simpler and robust to rate limits, and seconds do not matter for long-term savings.
  - **Online, FX:**
    - History, cost and tax use NBP table A (D-008). Today's NBP table is fetched by a daily refresh after 12:15 on business days.
    - Today's live value uses the market rate from Yahoo (`USDPLN=X`, …), polled together with prices.
    - Today's NBP rate is never overwritten in the database; the live rate only feeds the valuation of the current day.
  - **Online, daily data:** the incremental market update (D-017) runs automatically at most every 6 hours, and again after the NBP publication window.
- **Consequences:**
  - Offline is a hard guarantee in code, not a convention.
  - Live values are labelled with the time of the quote.

### D-022 Return metrics: TWR, XIRR, drawdown
- **Date:** 2026-11-16 · **Status:** Accepted (R-005); the timing of withdrawals in TWR superseded by D-122; the start of a period from the first day refined by D-126
- **Decision:** `portfolio/returns.py`, all in PLN.
  - **External flows** are deposits (+) and withdrawals (−) only; buys, sells, dividends and taxes are internal. Each account uses its own deposits and withdrawals.
  - **TWR:**
    - Daily sub-periods `r_t = V_t / (V_{t-1} + F_t) − 1`, with flows at the start of the day, chained into an index. Days with no capital yet count as 0.
    - The return of a window runs from the close of its first day; for "Maks." it starts at 1.0.
    - It is annualized only for windows of a year or more.
  - **XIRR:**
    - The annual rate that zeroes the cash flows: start value (money in), deposits (in), withdrawals (out), end value (out).
    - Solved with Newton's method, falling back to bisection on (−99.99%, 1000%).
    - Shown only for windows of a year or more, because an annual rate over weeks is meaningless.
  - **Drawdown:** measured on the TWR index of the window, so deposits cannot hide a fall. It reports the depth, the peak and trough dates, the recovery date and the current distance from the peak.
  - **Monthly grid:** TWR per calendar month and year, over the whole history.
  - **UI:**
    - The "Zwroty" page shows KPIs, cumulative TWR (portfolio and each account), an underwater chart, a per-account table and a monthly heatmap with a diverging blue/red scale capped at ±8%.
    - "Wynik w okresie" on Portfel now shows TWR instead of the simplified rate from D-019.
- **Consequences:** tested on hand-computed cases, including the Excel XIRR example and a case where TWR < 0 < XIRR.
  - In the demo, buys at mock prices are valued at real Yahoo prices the same day. That creates artificial jumps, so demo returns are illustrative only.

### D-023 Splitting the PLN return into prices, currencies and the rest
- **Date:** 2026-11-16 · **Status:** Accepted (R-002); positions without a market price added by D-128
- **Decision:** `portfolio/attribution.py`.
  - **Daily gains per instrument**, with the quantity held overnight q, price P in the instrument's currency and NBP rate X:
    - price effect `q·(P_t − P_{t−1})·X_{t−1}`;
    - currency effect `q·P_t·(X_t − X_{t−1})`.

    The two add up exactly to the PLN gain. Foreign cash adds only a currency effect.
  - **"Other"** is the residual: dividends, interest, taxes, fees, and the gap between a purchase price and that day's close.
  - **Daily returns:**
    - `r_price = price gains / base`;
    - `(1 + r_fx) = (1 + r_price + fx gains / base) / (1 + r_price)`;
    - `r_other` closes the identity `(1 + r_PLN) = (1 + r_price)(1 + r_fx)(1 + r_other)`, using the same base as TWR (D-022).

    Chained over a window, the three cumulative parts multiply exactly into the window's TWR. Without "other" this is the requested `(1 + r_PLN) = (1 + r_local)(1 + r_FX)`.
  - **Per-instrument table:** gains in zł from price and from currency, plus the price and NBP rate change over the part of the window the instrument was held.
  - **Per-currency table:** currency gains on positions and cash.
  - **UI:** section "Akcje czy waluty?" on "Zwroty", with the identity written out, a cumulative chart of the three parts plus TWR, and both tables.
- **Consequences:**
  - A currency's gain can have the opposite sign to its rate change over the window, because it depends on how much was held when the rate moved. The UI explains this.
  - The valuation now exposes its price and rate tables (`Valuation.prices`, `.fx`). The UI cache is keyed by `MODEL_VERSION`.

### D-024 Dividends and the PIT-38 estimate
- **Date:** 2026-11-16 · **Status:** Accepted (R-003)
- **Decision:** `portfolio/dividends.py`.
  - **Source:** the broker's cash operations. DIVIDEND and WHT rows are grouped into one payment per (account, instrument, day), with gross, withheld tax and net in the account currency.
  - **PLN conversion:** the NBP mid rate of the last business day before the payment day (D-1, D-008), as the Polish tax rules require. PLN accounts are taken as credited (rate 1).
  - **Estimated tax due in Poland:** `max(0, 19% × gross PLN − WHT PLN)` on regular accounts and 0 on IKE/IKZE. It is labelled as an estimate, not tax advice.
  - **"Dywidendy" page:**
    - KPIs: net, withholding tax with its rate, tax due, and the last 12 months with the yield on today's portfolio value;
    - monthly net dividends stacked by company;
    - a per-company table and a per-tax-year table;
    - a list of all payments with the D-1 rate used.
- **Consequences:**
  - On PLN accounts the amount was converted by the broker at its own rate, not NBP D-1. Exact tax figures for those payments should be checked against the broker's yearly statement.
  - yfinance dividends (in the market cache) are not used for received amounts.

### D-025 Inflation-adjusted returns from GUS CPI
- **Date:** 2026-11-16 · **Status:** Accepted (R-004); the rule for unpublished months superseded by D-041
- **Decision:**
  - **Source:** `market/gus.py` scrapes the GUS page "Miesięczne wskaźniki cen towarów i usług konsumpcyjnych od 1982 roku" for the `.csv` link (the file name changes with every release) and downloads it. Checked against the real file (2026-11):
    - `;` separator, decimal comma, **cp1250** (UTF-8 is tried first), a trailing `;;` on every line;
    - columns `Nazwa zmiennej;Jednostka terytorialna;Sposób prezentacji;Rok;Miesiąc;Wartość;Flaga`;
    - a single variable (the all-items CPI) and a single territory (Polska), in five presentations; we keep "Poprzedni miesiąc = 100" (m/m) and "Analogiczny miesiąc poprzedniego roku = 100" (y/y);
    - months not published yet are present with an empty value and are skipped.
  - **Storage:** `cpi_monthly(year, month, mom, yoy)` (migration 0005), index points as published. It is market cache: persistent, not a projection table.
  - **Network:** the fetch sits behind `require_online` inside `update_market`, so the "Pobierz brakujące dane" button, `fa update-market` and the online auto-refresh all pick it up. It runs at most once a day (`fetch_log`, source `gus`, key `CPI`); a failure is recorded, reported as `GUS CPI` and retried on the next update.
  - **Maths** (`portfolio/inflation.py`):
    - price level chained from m/m, 100 at the first month (a gap in the months would break the chain, so only the latest unbroken run is used);
    - the level is a monthly step: all days of a month share its level;
    - months after the last published one carry the last known level, which means zero inflation is assumed for them, and are flagged as estimated;
    - window inflation `π = level(end) / level(start) − 1`, real return `(1 + nominal) / (1 + π) − 1`, annualized (only from a year, like TWR);
    - value in today's złoty `value_t × level_latest / level_t`.
  - **UI:** "Po inflacji" on "Zwroty" (inflation, nominal and real TWR, and a chart of the three cumulative curves); a toggle "W dzisiejszych złotych" on "Portfel"; CPI coverage on "Dane rynkowe". Without CPI the pages say so and link to the settings (offline) or to the market data page (online).
- **Consequences:**
  - Chaining m/m values rounded to 0.1 point drifts slightly from the published y/y index (about 0.05 point over a year), and more over decades. Windows of a few years, the normal case here, are unaffected in practice.
  - GUS publishes a month around the 15th of the next one, so the newest weeks are always estimated; the UI says so.
  - The flash estimate and the revisions of earlier months are picked up by the daily refetch (`INSERT OR REPLACE`).
  - Bonds (R-008) will reuse this table for their indexation (y/y).

### D-026 Polish retail treasury bonds (R-008)
- **Date:** 2026-11-16 · **Status:** Accepted (resolves Q-002)
- **Context:** the user enters only the series, purchase date and quantity (R-011); the app must value the bonds itself, including inflation indexation, without network access.
- **Decision:**
  - **Input:** `data/manual/bonds.csv` (`account_id,series,purchase_date,quantity,note`), edited by hand or through the form on the "Obligacje" page, which appends a row and runs the sync; a mistaken row can be deleted there (with a confirmation). Dates `RRRR-MM-DD` (also `DD.MM.RRRR`), `,` or `;` separators. Every row is validated: known series, positive whole quantity, no future date, and the series code must match purchase date + term (EDO0736 bought in July 2026). Bad rows become `import_issues` errors, never a crash.
  - **Accounts:** an `account_id` missing from `accounts.yaml` is added automatically (`institution: pko`, `kind: bonds`, PLN, alias "Obligacje skarbowe", `tax_wrapper: null`). Setting `tax_wrapper: IKE`/`IKZE` by hand removes the tax. A row pointing to a non-bonds account is rejected.
  - **Public data shipped in `src/finance_analytics/resources/`** (public, committed, allowlisted):
    - `bond_series.csv`: series, type, sale window, first-period rate, margin, early-redemption fee, OTS interest at maturity, issue-letter number. 633 series: every OTS, ROR, DOR, TOS, COI, EDO, ROS and ROD series sold from 01.2019 to 11.2026. Since 0.15.0 also those of 12.2026 (641 series), from their issue letters 115-122/2026 of 2026-11-18 (the offer page gives OTS0327 0,50 zł of interest, the letter 0,49 zł; the letter wins). Since 0.19.0 also those of 01.2027 (649 series), from their issue letters 144/2026 and 146-151/2026 of 2026-12-18. The letter of ROR0128 was not available: on 2026-12-29 obligacjeskarbowe.pl gave the file of another letter (35/2018) for it. Its rate, margin and sale dates are from the Ministry's announcement of 2026-12-23 on gov.pl, its fee is the 0,50 zł of every ROR series so far, and its letter number is left empty.
    - `bond_rates.csv`: the official rate of every later interest period already set (2 650 rates).
    - `nbp_reference_rate.csv`: NBP reference rate from 2015-03-05 on.
  - **Sources and how they were checked (2026-11-16):**
    - Ministry of Finance file "Dane dotyczące obligacji detalicznych" (xls on gov.pl/web/finanse/obligacje-detaliczne1): sale dates, first rate, margin, the rate of every elapsed period and the interest paid.
    - The issue letter of every series (obligacjeskarbowe.pl, "Listy emisyjne" and "Archiwum"), 633 PDFs parsed: first rate and margin agree with the MF file for every series; the fee, the fee cap and the OTS interest come from the letters. (The letter of EDO0134 has a typo, "wynos 6,90%"; checked by hand.)
    - NBP XML `static.nbp.pl/dane/stopy/stopy_procentowe_archiwum.xml`.
    - Left out because their issue letters are not published on obligacjeskarbowe.pl: **COI0923** and **EDO0829**. Not covered: DOS and TOZ (sold until mid-2022; TOZ needs WIBOR 6M), POS, KOS, and series sold before 2019. Any of them can be added in `data/config/bond_series.yaml`.
  - **User overrides:** `data/config/bond_series.yaml`, `series: {CODE: {first_rate, margin, early_fee, maturity_interest, rates: {period: rate}}}`, merged over the shipped file (a new series or a newly announced rate). Errors there are reported and the entry is skipped.
  - **Rules** (`portfolio/bonds.py`, pure, `Decimal` arithmetic), per the issue letters:
    - Nominal 100 zł. The code holds the redemption month and year; maturity = purchase + term (OTS 3 months, ROR 1 year, DOR 2, TOS 3, COI 4, ROS 6, EDO 10, ROD 12 years).
    - Periods are anchored on the purchase date: period k starts on purchase + (k-1) years (months for ROR/DOR), clamped to a shorter month's end (30.11 → 28.02 → 30.03), as in the ROR/DOR letters' period tables.
    - Accrual is actual/actual within the period: `base × r × (months/12) × a / D`, `a` = days from the period start (inclusive) to the day (exclusive), `D` = period length. Rounded to the grosz per bond (half up). The value on day d is the one in the official interest table for d.
    - EDO, ROS, ROD, TOS capitalise yearly without intermediate rounding: `100 × Π(1 + r_j) × (1 + r_k × a/D)`. Paid at maturity.
    - COI pays `round(100 × r, 2)` every year; ROR and DOR pay `round(100 × r / 12, 2)` every month, on the last day of the period.
    - OTS pays the interest amount fixed in its letter (e.g. 0,37 zł for OTS0419 at 1.50%, not 0,375 → 0,38); it is accrued evenly for the daily value.
    - EDO, COI, ROS, ROD from period 2: CPI y/y announced by GUS in the month before the period starts (the figure for two months earlier), floored at 0, plus the margin.
    - ROR, DOR from period 2: NBP reference rate in force on the 10th working day (Saturdays, Sundays and Polish public holidays excluded) before the first day of the month in which the period starts, floored at 0, plus the margin.
    - Rate precedence: the official rate (shipped or the user's YAML) wins; otherwise it is computed from the CPI cache (`cpi_monthly`, D-025) or the shipped NBP history and labelled "wyliczona". If the CPI needed is missing, only the margin is used (the guaranteed minimum; inflation is never invented) and the period is flagged "tylko marża".
    - Early redemption: value minus the fee per bond. EDO, ROS, ROD, TOS: the fee never exceeds the accrued interest (value ≥ 100). COI, ROR, DOR: capped only in period 1, the full fee afterwards. OTS: nominal only, no interest. 19% tax on the interest left after the fee (none on IKE/IKZE), per lot, to the grosz.
  - **Verification:**
    - Every value in six official interest tables (EDO0129 period 8, TOS0127 period 3, COI0328 period 3, ROS0130 period 3, ROR0127 and DOR0127 period 1; 1 525 days) is reproduced to the grosz.
    - Every elapsed rate in the MF file is reproduced by the rules: all 1 602 ROR/DOR monthly rates from the NBP history; all CPI-indexed rates except those of periods starting in March (99 cases), because GUS revises the January CPI after the bond rate is set. That is why official rates are shipped and win.
    - Every coupon and redemption amount in the MF file (OTS, TOS, COI, ROR, DOR, ROS) is reproduced.
    - The PKO example on the EDO page (EDO0524: 4,16 zł interest − 2 zł fee − 0,41 zł tax = 101,75 zł) is reproduced.
  - **Differences between older and newer series:** the fees rose for series sold from September 2024: EDO 2,00 → 3,00 zł, COI 0,70 → 2,00 zł, ROS 0,70 → 2,00 zł, ROD 2,00 → 3,00 zł, TOS 0,70 → 1,00 zł; ROR (0,50 zł) and DOR (0,70 zł) unchanged. The fee rules, rate rules and formulas are the same in every 2019–2026 letter. ROR and DOR exist from June 2022 and TOS from August 2022. The TOS letters define the base of later periods as rounded to the grosz, but the official interest tables use the unrounded base; the app follows the tables (differences of 1 grosz).
  - **Storage:** projection tables `bond_series`, `bond_rates`, `bond_reference_rate`, `bond_lots` (migrations 0006, 0007), rebuilt by `fa sync`. `bonds.csv`, `bond_series.yaml` and the three shipped files are in the sync fingerprint, so an edit or an app update triggers a rebuild.
  - **Valuation (D-019):** `Inputs.bonds` carries the lots, parameters, rates, CPI and reference rate; `value_portfolio` stays pure and adds one row per (account, series) per day: `kind = bond`, `asset_class = bond`, PLN, `value_pln` = gross value (nominal + accrued and capitalised interest). A lot is held from its purchase day to the day before redemption. `MODEL_VERSION` = 3.
  - **Flows (D-022, resolves Q-002):** a purchase is an external deposit into the bonds account (100 zł × quantity). Coupons (COI, ROR, DOR) and redemption proceeds are external withdrawals, net of the 19% tax (gross on IKE/IKZE), because PKO pays them to a bank account outside the tracked portfolio.
  - **UI:** page "Obligacje" (group "Analiza", after "Dywidendy"): KPIs (gross value, accrued interest, payout today after fee and tax, average current rate), the value over time, one row per purchase (series, type, quantity, purchase date, maturity, current rate and its source, end of the interest period, gross value, interest, payout), the parameters of the series held, the form "Dodaj zakup obligacji", the list of saved purchases with deletion, and notes. Every term has a glossary tooltip. Bonds also appear in "Portfel", "Zwroty", the attribution and the inflation views.
  - **Demo:** `fa demo` writes mock purchases (EDO, COI, ROR from 2024–2025) to `data-demo/manual/bonds.csv`.
- **Consequences:**
  - Bonds are valued fully offline; no network code was added.
  - Bond interest lands in the "other" part of the return split (D-023), as do dividends.
  - On a coupon or redemption day the 19% tax shows as a small loss, because the value drops by the gross amount while only the net amount is withdrawn. TWR and XIRR are therefore after tax at source.
  - "Do wypłaty" is an estimate: the bank accrues interest for five more working days after the order, and the tax is computed per order.
  - Purchases through a swap ("zamiana", price 99,90 zł) are counted at 100 zł.
  - Coupons on an IKE are counted as withdrawals too, although they stay on the IKE register (see Q-003).
  - The shipped files need refreshing with each app release (new series, new official rates). Until then, newer periods are computed and labelled "wyliczona", and a new series needs a YAML entry.

### D-027 Cash at banks, entered by hand (R-007, R-011)
- **Date:** 2026-11-16 · **Status:** Accepted
- **Context:** bank cash must count in the portfolio value, but there is no bank API (D-010) and no confirmed statement format yet. The user enters balances; all manual data (bonds too) must also be editable as CSV (R-011).
- **Decision:**
  - **Accounts:** bank accounts are entries in `data/config/accounts.yaml` with `kind: bank` (fields as for any account). The "Gotówka" page adds one (name, currency from PLN/EUR/USD/GBP/CHF, optional institution). The id is `bank-<slug of the alias>` (Polish letters folded, made unique with a number), the alias must be unique, existing entries are left as they are.
  - **Balances (source of truth, D-002):** `data/manual/cash_balances.csv`, columns `account_id,date,balance,note`; the balance is in the account's currency and may be negative. Dates `RRRR-MM-DD` (also `DD.MM.RRRR`), `,` or `;` separators, decimal comma accepted. Every row is validated: the account exists and is a bank account, the date is real and not in the future, the balance is a finite number, and there is one balance per account and day (a later duplicate is rejected). Bad rows become `import_issues` errors, never a crash. The form on the page appends a row and runs the sync; a row can be deleted there (with a confirmation).
  - **Storage:** projection table `cash_snapshots` (migration 0008), rebuilt by `fa sync`; the file is in the sync fingerprint (`source_files.kind = manual_cash`).
  - **Valuation (D-019):** `Inputs.cash_snapshots`; `value_portfolio` stays pure. A balance is a step function: a snapshot holds until the next one, and before the first snapshot the account does not exist (no rows). Every calendar day up to `end` gets a row `kind = cash`, `asset_class = cash`, `symbol = Gotówka`, account = alias, `value_pln` = balance × NBP rate (PLN = 1; carried over days without a rate, live rate on the last day in online mode like XTB cash). Snapshots after `end` are ignored. `MODEL_VERSION` = 4.
  - **Flows (D-022):** every change of a bank balance, the first snapshot included, is an external flow (`type = BANK`): positive when money enters, negative when it leaves (salary in, spending out), converted at the NBP rate of the snapshot day. Bank cash therefore never shows a return from deposits or spending, and TWR/XIRR measure only the invested part.
  - **UI:** page "Gotówka" (group "Analiza", after "Obligacje"): KPIs (cash total in PLN, number of accounts, last update), the value over time, a table per account (balance, value in PLN, balance date, status "nieaktualne" when the last balance is older than 30 days, with a warning), forms "Dodaj konto bankowe" and "Zapisz saldo", the list of saved balances with deletion. Glossary tooltips for saldo, konto bankowe, snapshot salda. Bank cash appears in "Portfel" automatically (asset class "Gotówka").
  - **CSV import/export of all manual data:** a section on "Importy" (`ui/manual_data.py`) for `cash_balances.csv` and `bonds.csv`: download of the current file, download of an empty template (header only), and upload. An uploaded file is validated and previewed first: valid rows are listed, rejected rows are shown with their row number and reason; only after a click are the valid rows appended to the existing file. Nothing is overwritten: a balance for an account and day that already exists and a bond purchase identical to a saved one are skipped and reported, so uploading a file twice changes nothing. Downloads are served by the local app; no network.
  - **Demo:** `fa demo` adds the accounts "Bank PLN" (PLN) and "Konto EUR" (EUR) with a few balances from 2024–2026 to `data-demo/` only.
- **Consequences:**
  - Interest on a savings account is not counted as a return: it is a change of balance, hence a flow. Likewise a salary or spending is a flow, not a gain or a loss.
  - A transfer from a bank account to XTB cancels out (the bank side is a withdrawal, the XTB deposit a deposit), so TWR is unaffected. Until the next balance is entered the bank value stays flat, so the total value counts that money twice for a while; entering the balance soon after a transfer keeps this short.
  - Foreign-currency bank balances do show a return: the FX part (R-002), because only the balance, not the rate, is entered. It lands in the "currencies" part of the split (D-023).
  - Accuracy depends on how often balances are entered: between two snapshots the value is flat, and a salary or an expense is dated to the snapshot day.
  - A balance in a currency without NBP rates in the cache cannot be valued; the page says so.
  - No bank importer was written, and no bank export format was assumed (see the research notes).


### D-028 XTB inbox folder: automatic import of new exports
- **Date:** 2026-11-16 · **Status:** Accepted
- **Context:** the only manual step left in the XTB flow is exporting from xStation. Importing each file by hand (D-013) is easy to forget.
- **Decision:**
  - **Setting:** `inbox_dir` in `data/config/settings.yaml` (absolute path, default none = off), set on "Ustawienia" with a check that the folder exists. Old settings files load unchanged.
  - **Behaviour:** `check_inbox` (`sources/inbox.py`) runs the same import as `fa import xtb`: new `.xlsx` files are copied into `data/raw/xtb`, files already imported are skipped, and `sync` runs only when something was copied. The source folder is only read.
  - **Triggers:** the sidebar fragment checks the folder at most once a minute and not on the first run of a session. It runs before the online/offline branch, so it works offline. Each import shows a toast and reruns the app. Also `fa import inbox` (one check, prints the result) and "Sprawdź folder teraz" on "Importy".
  - **Errors:** a missing folder or an unreadable file becomes a message, never a crash.
  - **Privacy:** local only, no network code. The folder path stays in the git-ignored `data/`.
- **Consequences:**
  - A file that is still open in Excel may fail to copy; it is picked up on a later check.
  - The whole folder is read on every check (about once a minute): fine for an export folder, not for a very large one.

### D-029 Release review
- **Date:** 2026-11-16 · **Status:** Accepted
- **Context:** the features were built one after another; a final pass checked the money maths, data flow, edge cases (empty database, only bonds, only bank cash, a currency without NBP rates, a single day) and page consistency. No new features.
- **Decision:** fixed, each with a regression test:
  - **Valuation:** nothing that could be valued up to the end day (e.g. only a bank balance in a currency without NBP rates, or only unknown bond series) returned a crash instead of an empty valuation; deposits and withdrawals dated after the end day were kept in the flows. The empty valuation now has all columns, and the pages say why nothing is valued (missing NBP rates) instead of failing. `MODEL_VERSION` = 5.
  - **Market data:** the currencies of bank accounts (D-027) were not in the list of NBP rates to fetch, so a EUR bank account without a EUR broker account could never be valued. "Dane rynkowe" asked for a broker export first, so with only bonds or only bank cash the update (CPI, FX) could not be started from the UI.
  - **Attribution:** a currency with prices but no NBP rates raised in the per-currency table; its rate change is now shown as missing.
  - **Tables:** a numeric column with only empty values (e.g. XIRR for a window under a year on every row) crashed the table helper; numeric columns keep their gaps, shown as "–".
  - **Upgrades:** `fa ui` applies migrations and, when any ran, syncs right away. Migration 0007 empties `bond_series`, so an upgraded database used to show bonds without parameters until the next sync.
  - **Consistency:** one shared `require_database` guard (`ui/data.py`) instead of three copies; valuation warnings in Polish like the bond ones; Polish plurals for inbox imports; the sync warning for an unmapped ticker no longer points to a nonexistent `instruments.yaml`; the settings page, `fa settings` and the preferences header now mention GUS among online sources.
  - **Docs:** README rewritten for a finished app; CLAUDE.md commands and architecture brought up to date.
- **Consequences:** import and sync messages from the XTB parser and reconciliation are still in English on the "Importy" page; translating them is left for a later change.

### D-030 Licence: MIT
- **Date:** 2026-11-16 · **Status:** Accepted (resolves Q-005)
- **Decision:** the project is released under the MIT licence (`LICENSE`, `pyproject.toml`).
- **Consequences:** anyone may use, modify and redistribute the code, including in closed forks, as long as the copyright notice is kept. The shipped public reference data (bond series, NBP reference rates) comes from official public sources.

### D-031 Offline means "never on its own"; manual fetch is always allowed
- **Date:** 2026-11-16 · **Status:** Accepted (refines D-021)
- **Context:** with a hard offline gate, a fresh install (offline by default) could never get its first prices, FX rates or CPI, so it could not value anything.
- **Decision:**
  - Offline mode stops every **automatic** network call: the live-quote polling, the daily auto-update and anything started without the user asking.
  - An **explicit request** works in both modes and fetches only the public market data (tickers, currency codes, dates):
    - the "Pobierz brakujące dane" button on *Dane rynkowe*;
    - `fa update-market`.

    In code, `update_market(..., manual=True)` skips `require_online`; automatic callers keep the gate.
- **Consequences:**
  - The app can start from scratch while offline.
  - The privacy promise is unchanged: nothing leaves the machine unless the user clicks or types it, and never anything about the accounts.
  - The UI explains that an offline fetch is a one-off.

### D-032 Robust timestamps and pairing of purchases with positions
- **Date:** 2026-11-16 · **Status:** Accepted
- **Context:** a real export showed two things:
  - timestamps with milliseconds next to whole seconds, which crashed date parsing;
  - purchases in Cash Operations whose position ID differs from the one in the position sheets, so their cost was missing.
- **Decision:**
  - Timestamps are stored without fractions of a second and read with an ISO 8601 parser that accepts both forms.
  - Purchases and sales are paired with positions first by ID and then by account, ticker, volume (from the `OPEN BUY` comment) and the nearest time within 10 minutes.
  - Only unpaired ones are reported.
  - `PARSER_VERSION` is now 2, so the next sync rebuilds the projection.

### D-033 Sub-accounts: the file name identifies the account, B1 names the main account
- **Date:** 2026-11-16 · **Status:** Accepted (refines D-015)
- **Context:** in a real export, IKE and IKZE (and the PLN account of the same login) are sub-accounts.
  - Their files sit in the folder of the main account and carry their own number in the file name.
  - Cell B1 holds the main account's number.
  - The parser rejected these files because B1 did not match the file name.
- **Decision:**
  - The number in the file name is the account (as in D-015). Each sub-account stays a separate account with its own tax wrapper.
  - A different number in B1 is not an error. It is stored as `parent_no` in accounts.yaml.
  - A1 must still read "Account number".
  - `PARSER_VERSION` 3 re-parses previously rejected files.
- **Also:** after "Importuj" the upload picker is emptied. Files that failed stay listed as errors with their reason, so they can be picked again.

### D-034 A sheet with only its header block means "nothing of this kind"
- **Date:** 2026-11-16 · **Status:** Accepted
- **Context:** a real export contained a sheet with the header block (account number, title) but no table. It belongs to a sub-account with no operations in the exported range, and the parser rejected the whole file.
- **Decision:**
  - A sheet that does not reach its header row, or whose header row is empty, is skipped as "no data of this kind". The other sheets of the file are still read.
  - A Cash Operations table with a header but no rows needs no "Total" row.
  - A header that is present but different still fails the file (D-006).
  - `PARSER_VERSION` 4.

### D-035 XTB export variants: worksheet dimensions, product summaries and traded categories
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** a fresh masked inspector report of five real exports showed that some files declare an empty worksheet range even though Excel displays data. It also confirmed that the Open Positions summary has a variable number of rows, and that current holdings include categories `ETC` and `ETN` and ticker suffixes `.DE` and `.PL`.
- **Decision:**
  - The XTB parser and masked inspector reset a worksheet's declared dimensions before reading it, so they scan actual cells rather than stale XLSX metadata.
  - Open Positions finds its table by the complete header, after the variable-length product summary. `Product` remains informational; its value is not restricted.
  - `ETC` and `ETN` are accepted and use the existing `other` asset class (shown as "Inne") until a future dedicated classification is requested.
  - XTB `.DE` maps to Yahoo `.DE`; XTB `.PL` maps to Yahoo `.WA`. Existing `.US` and `.UK` mappings remain unchanged.
  - `PARSER_VERSION` 8 rebuilds projections on the next sync.
- **Consequences:** accounts containing ETC or ETN positions are imported instead of being rejected as a whole. They appear in the portfolio and receive market-price updates where Yahoo recognises the mapped ticker; an unmapped or unavailable quote remains visible as an import/valuation warning rather than silently using a fabricated price.

### D-036 Blank Cash Operations total means no cash activity
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** a fresh masked inspector report showed accounts whose Cash Operations sheet contains only the `Total` row, with an empty amount.
- **Decision:** treat that exact shape as an empty cash-operations table. A blank amount remains invalid when actual operations precede the total. `PARSER_VERSION` 9 re-parses exports on the next sync.
- **Consequences:** an account that only has open positions is imported instead of being rejected because it has no cash history in the selected export range.

### D-037 Unknown purchase cost is visible, never estimated
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** an export range can contain an open position but not its `Stock purchase` cash operation. The Open Positions sheet exposes the opening price and volume, but not a verified total cost in the account currency after conversion and fees.
- **Decision:** preserve the missing purchase value rather than infer it. The importer emits a warning for every open position without a matching purchase value, explaining that an export covering its purchase is needed. The UI renders the cost as `unknown` rather than `None`.
- **Consequences:** portfolio value can still use market prices, while cost, unrealised profit and return based on that cost remain unavailable until the earlier history is imported.

### D-038 Resetting data from the app
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** the user asked for a button that resets the database by deleting all source files, for example to start over after a test import.
- **Decision:**
  - A "Resetowanie danych" section on Ustawienia and `fa reset` delete chosen groups of source files: archived exports (`raw/`), manual entries (`manual/bonds.csv`, `manual/cash_balances.csv`) and account configuration (`config/accounts.yaml`, `config/bond_series.yaml`). The cached public market data is cleared only when asked.
  - Only known files inside the data directory are deleted. `settings.yaml` and the inbox folder are never touched.
  - The page offers a zip backup of exports, manual files and configuration first, and the delete button stays disabled until the user types `USUŃ`. The CLI asks for confirmation unless `--yes` is given and writes a backup with `--backup`.
  - After deleting, the projection is rebuilt from the remaining files (D-002), so the database never shows data whose source is gone.
- **Consequences:** the user can start over without hunting for files; nothing outside the data directory can be removed.

### D-039 Yahoo ticker exceptions and "no quotes" warning
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** some XTB symbols map by the suffix rule to a Yahoo ticker that Yahoo does not carry (for example an ETP Yahoo only lists on another exchange). The fetch failed with a raw yfinance message and was retried on every update.
- **Decision:**
  - `.DE` maps to `.DE` in `YAHOO_SUFFIX`. Exceptions are not built in: a list of symbols in a public repository would reveal which instruments the author holds.
  - The user maps such symbols in `config/yahoo_tickers.yaml` (`XTB_SYMBOL: YAHOO_TICKER`). It wins over the suffix rule and is part of the sync fingerprint. A broken file is ignored.
  - A ticker Yahoo does not know gives a Polish warning ("Brak notowań w Yahoo dla X — ..."). It is stored in `fetch_log.last_error` and the ticker is not requested again for 7 days (`NO_QUOTES_RETRY_DAYS`), unless it already has cached prices.
- **Consequence:** the price currency comes from Yahoo (`ticker_info`), so a USD or CHF listing is converted at NBP rates like any other foreign price.

### D-040 Precious metals asset class and per-symbol overrides
- **Date:** 2026-11-17 · **Status:** Accepted (refines D-035; crypto amended by D-118)
- **Context:** the user wants gold, silver and other precious metals as their own asset class. Until now every `ETC` and `ETN` fell into `other` ("Inne"), together with crypto and oil notes (for example a bitcoin ETP), and nothing in the UI said which instruments that class held. For the user what matters is the metal that drives the price, so a fund holding gold counts as gold whatever its wrapper.
- **Decision:**
  - New asset class `precious_metals` ("Metale szlachetne"). Migration `0009_precious_metals.sql` recreates the `instruments` projection table with the wider CHECK (SQLite cannot alter it in place), empties `positions` and `cash_ledger` that reference it, and forgets the shipped files' fingerprint so the next sync rebuilds (as in 0007). `PARSER_VERSION` = 11.
  - Rule (`sources/instruments.py`): an instrument of XTB category `ETC`, `ETN` or `ETF` whose name contains a precious metal as a whole word (gold, silver, platinum, palladium, precious, bullion, XAU, XAG, złoto, srebro, platyna, pallad) is `precious_metals`, unless the name says it is a fund of mining companies (miner, mining, producer, explorer, górnicz…), which stays `etf`. Single stocks are never classified by name. Everything else keeps the category mapping of D-035 (`ETC`/`ETN` without a metal name stay `other`).
  - Overrides: optional `data/config/instruments.yaml` (private), `instruments: {SYMBOL: {asset_class: stock | etf | precious_metals | other}}`. An override wins over the rule. The file is part of the sync fingerprint, so editing it rebuilds; a malformed file is reported as an import error and ignored, the rest of the import still works.
  - UI: the class colour follows a fixed class order (Akcje, ETF, Obligacje, Metale szlachetne, Gotówka → palette slots 1–5; "Inne" keeps the neutral colour), so adding a class never repaints the others. "Bieżące pozycje" on Portfel gains a "Klasa" column, and a tooltip (`G["asset_class"]`) explains what each class holds, what "Inne" means and where to override it.
  - The synthetic XTB export holds a gold ETC (`SGLN.UK`, "Physical Gold ETC") on the PLN account.
- **Consequences:** gold and silver ETCs and gold ETFs show as their own slice of the portfolio; crypto and commodity notes still show as "Inne" and are now listed with their class in the holdings table. A wrong guess is fixed by one line in `instruments.yaml`; editing it from the UI is I-002.

### D-041 Profit after inflation ("na czysto") next to the nominal figures
- **Date:** 2026-11-17 · **Status:** Accepted (extends D-025 and supersedes its rule for unpublished months)
- **Context:** the user wants to know how much they earned "na czysto", after inflation. D-025 already gave the real TWR on "Zwroty" and a "today's złoty" toggle for the value chart on "Portfel", but no amount in złoty and nothing money-weighted.
- **Decision:**
  - **Definition:** real profit = value at the end − every deposit and withdrawal restated in the złoty of the end day (`amount × level(end) / level(day of the flow)`). Example: 10 000 zł paid in when prices were 8% lower is 10 800 zł today; at a value of 11 500 zł the nominal profit is 1 500 zł and the real profit 700 zł. Bank cash is included like everywhere else (D-027), so idle cash shows its real loss.
  - **Maths** (`portfolio/inflation.py`, pure, tested on synthetic data): `real_profit` (whole history, or a D-022 window where the start value counts as money put in), `real_xirr` (XIRR of the cash flows and values restated in end-day złoty; shown, like XIRR, for windows of a year or more), `real_return_with_payouts` (holdings that pay out, for bonds), `in_todays_zloty`, `daily_from_cpi`. `portfolio/bonds.paid_out` lists the payments already made on a lot.
  - **Unpublished CPI months (supersedes the D-025 rule):** instead of carrying the last level (zero inflation), the last published y/y index is spread evenly over months, `(yoy/100)^(1/12)`, and the months are still flagged as estimated. This applies everywhere the price level is used (Portfel, Zwroty, Obligacje).
  - **UI: real figures always next to the nominal ones; no new global or per-page toggle.** The existing "W dzisiejszych złotych" chart toggle on "Portfel" stays.
    - "Portfel": the "Zysk całkowity" tile keeps the nominal amount and shows "realnie ±X zł" as its delta (a fifth tile would break the four-tile rule); the tooltip explains it and gives the percentage of deposits in today's złoty.
    - "Zwroty", section "Po inflacji": real profit in złoty for the window (all deposits for "Maks.", so it matches the tile) and the real XIRR next to the nominal one; a "TWR realnie" column in the per-account table, using the inflation from the later of the window start and the account's first day with money.
    - "Obligacje": a "Realnie od zakupu" column per purchase, `(gross value + coupons paid) / purchase − 1` in today's złoty (before tax and the early-redemption fee), and a nominal-weighted average above the table.
    - Glossary: `real_profit`, `real_xirr`, `twr_real`, `bond_real`; `cpi_estimated` updated.
  - Not built: dividends in today's złoty (small amounts spread over time, and PIT-38 is nominal anyway).
- **Consequences:**
  - Without saved CPI the tile says "realnie: brak CPI", the bond column is hidden with a hint, and "Zwroty" keeps its existing empty state. Everything works offline on the saved CPI (R-015).
  - The extrapolation is a forecast for the newest one or two months; it changes slightly when GUS publishes the month. The UI still says the result is approximate.
  - The average on "Obligacje" weights lots by nominal, not by money in today's złoty, so it is exact only for lots bought in the same month.

### D-042 Faster market updates: closed tickers stop, a rate limit stops the run, progress is shown
- **Date:** 2026-11-17 · **Status:** Accepted (extends D-017)
- **Context:** measured on the demo portfolio (12 tickers, 2 currencies, about 2 years): the first update took 7 s (Yahoo 2.3 s, NBP 3.7 s in 20 requests of ≤93 days, GUS 0.9 s), each later one 2.5 s (one Yahoo request per ticker for the last 5 days, about 1 s of it the yfinance cold start, plus one NBP request per currency for today). Three things grew with a real portfolio:
  - every ticker ever held was asked for again on each run, including sold ones; a ticker Yahoo does not know ("possibly delisted") costs about 1 s per run;
  - after a Yahoo rate limit each remaining ticker backed off again (5 + 10 + 20 s) before failing;
  - the button gave no sign of progress.
- **Decision:**
  - A ticker with no open position is needed only up to its last close or cash event (a dividend after the sale counts). Once that range is cached, no request is sent for it. The 5-day correction window applies only while the range still grows.
  - When Yahoo gives up on a ticker with a rate limit, the remaining tickers of that run are skipped with an error ("try again later") instead of each waiting 35 s.
  - `update_market` takes a `progress` callback; the button on "Dane rynkowe" shows a progress bar (Yahoo ticker by ticker, then NBP, then GUS).
  - Not done: parallel Yahoo requests and the NBP whole-table endpoint. Tables are 0.3 s and 130 kB each against 0.17 s per currency, so they pay off only from three currencies, and only on the first fetch.
- **Consequences:** a later update costs about 1 s plus 0.1-0.2 s per ticker still held, plus 0.2 s per currency (GUS once a day). Prices of a sold instrument are not refreshed after the sale, so a later split of it is not re-read; nothing values it after the sale.

### D-043 Sales, withdrawals and sub-account transfers in Cash Operations
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** importing a real EUR export failed: `unknown cash operation types ['Stock sell', 'Subaccount transfer', 'Withdrawal']`. The file was rejected as a whole.
- **Decision:**
  - `Stock sell` is a sale (`SELL`), paired with closed positions by the same rules as purchases (D-032). The mock export now uses this label instead of the guessed `Stock sale`, so `CASH_TYPES_ASSUMED` is empty.
  - `Withdrawal` is an external outflow (`WITHDRAWAL`).
  - `Subaccount transfer` moves money between the user's own XTB accounts. It becomes `DEPOSIT` or `WITHDRAWAL` by its sign, so every account keeps correct flows for its own TWR. At portfolio level both sides cancel once both accounts are imported; the remainder is the currency conversion. The export's own label stays in `broker_type`.
  - `PARSER_VERSION` 12.
- **Consequences:** the comment formats of these types are still unconfirmed (Q-006). If only one side of a transfer is imported, the portfolio sees it as a real deposit or withdrawal until the other account is imported.

### D-044 Import a folder or the zip xStation saves
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** the user wants to point at a folder, or better at the zip xStation produces, instead of picking files one by one.
- **Decision:**
  - `import_xtb` accepts a folder, a `.zip` or a single `.xlsx`; a folder may contain zips. The zip is read in memory and never extracted to disk; `__MACOSX`, `._*` and `~$*` entries are ignored, and an entry over 100 MB is refused.
  - "Importy": two pickers side by side at the top, feeding one "Importuj" button: "Folder eksportu" (the default, a folder picker: `.xlsx` and `.zip` inside it, subfolders included) and "Pojedyncze pliki" (`.zip` or `.xlsx`). A browser's file dialog picks either a folder or files, never both at once, hence two pickers. `fa import xtb` takes a folder, a zip or a file path. The inbox folder (D-028) picks up zips too.
  - A broken zip is reported and skipped; the other files are still imported.
- **Consequences:** the inbox reads every zip in the folder once a minute; exports are small, so this stays cheap.

### D-045 Transfers, IKE/IKZE deposits and the SEC fee
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** the next real exports failed on `Transfer`, `IKE deposit`, `IKZE deposit` and `SEC fee`.
- **Decision:**
  - `Transfer`, `IKE deposit` and `IKZE deposit` follow the D-043 rule for `Subaccount transfer`: `DEPOSIT` when positive, `WITHDRAWAL` when negative. A payment into IKE/IKZE is then a deposit of that account, and if the same money leaves another imported XTB account, the two cancel at portfolio level.
  - `SEC fee` (the US regulatory fee on sales of US shares) is a `FEE`: it lowers cash and returns, it is not an external flow.
  - `PARSER_VERSION` 13. Unknown types still reject the file (D-007).
- **Consequences:** an `IKE deposit` funded from a bank account outside XTB is a real deposit, as it should be.

### D-046 A symbol Yahoo has no history for is reported once, in Polish
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** a share sold years ago has no Yahoo history for its holding period (the company left the exchange and the symbol now belongs to another one). The update showed a raw English message (`no prices between …`) and asked Yahoo again on every run. Two Warsaw-listed ETFs had XTB symbols that Yahoo knows under different names.
- **Decision:**
  - An empty Yahoo answer for a ticker with no cached prices gives a Polish message that names the period, says the position is valued at purchase cost on those days (the existing fallback in `valuation.py`), and points to `config/yahoo_tickers.yaml`. It starts with the D-039 prefix, so the ticker is not asked again for 7 days.
  - Symbols that differ between XTB and Yahoo stay in the user's own `config/yahoo_tickers.yaml` (D-039), not in the code.
- **Consequences:** a delisted holding shows flat at cost between purchase and sale; its result appears on the sale day.

### D-047 "Maks. pod wodą" on Portfel; asset class first
- **Date:** 2026-11-17 · **Status:** Accepted; the tile's measure superseded by D-049
- **Context:** the user wants the portfolio's deepest fall on the start page, and the asset-class breakdown first and selected by default.
- **Decision:**
  - A fifth KPI tile "Maks. pod wodą": the maximum drawdown in the selected period, on the TWR index (as on "Zwroty", D-022), so deposits do not hide a fall. The delta shows the peak and trough months; the help adds the exact dates, whether it was recovered and today's distance from the peak. "Pełny wykres" opens the daily drawdown curve.
  - Five tiles fit at common desktop widths once the value tile's delta drops "w okresie" (the help already says it is for the period). The KPI row may hold up to five tiles.
  - The breakdown control lists "Klasa aktywów" first, and it is the default.
- **Consequences:** the tile and "Największy spadek" on "Zwroty" agree for the same period.

### D-048 Orders filled in parts: a position's cost is the sum of its purchases
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** an account showed an absurd position result (hundreds of thousands of percent) and a strongly negative TWR on its first day. A masked diagnosis (counts and ratios only) showed more purchases than positions: XTB fills an order for fractional shares in parts (the whole shares and the fraction), with comments `OPEN BUY <part>/<order> @ <price>` and no ticker. The parts may share the position's ID or carry another one. The sync paired one purchase per position, so a position's cost was often just its fraction; with no price on a day, the value at cost was too low as well.
- **Decision:**
  - The comment format is `OPEN BUY [<ticker>] <volume>[/<order volume>] @ <price>`; the ticker is optional.
  - Purchases and sales are grouped per position: all operations with the position's ID, then each remaining part by account, ticker, order volume equal to the position's volume and time within 10 minutes, while the parts' volumes still fit the position. The purchase value is the sum of the parts.
  - A position whose paired parts do not add up to its volume gets an import warning.
  - `PARSER_VERSION` 14: `fa rebuild` recomputes all positions.
- **Consequences:** position results, cost-based values and the account's TWR use the full cost. Q-006 (c) gains a confirmed purchase comment format.

### D-049 "Maks. pod wodą" means below the money put in
- **Date:** 2026-11-17 · **Status:** Accepted (supersedes the tile's measure in D-047)
- **Context:** the user meant "pod wodą" as being below the deposits, not a fall from a peak: "if I deposited 1000 PLN, have 1200 today and had 800 at the lowest, I want to see -20 %". The peak-to-trough drawdown (D-022) stays on "Zwroty" as "Największy spadek".
- **Decision:**
  - `portfolio.returns.underwater(values, contributed, start)`: daily `(value - deposits) / deposits`, with deposits = running deposits minus withdrawals in PLN (the same as "Wpłacony kapitał"), and its minimum from the period's start. Days before the first deposit are left out.
  - The tile shows that minimum; the delta gives the amount below the deposits and the month, or "nigdy poniżej wpłat" when the minimum is positive. The help adds the date and today's ratio. "Pełny wykres" opens the daily ratio.
- **Consequences:** a new deposit raises the bar at once, so the ratio drops on the deposit day only if the value does not follow; with deposits counted at face value, inflation is not included (D-041 has the real view).

### D-050 "Zysk względem wpłat" tile; Portfel KPIs in two rows of three
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** the user wants today's `(value - deposits) / deposits` (the "Dziś" figure from the "Maks. pod wodą" help) as a tile of its own. Six tiles do not fit one row.
- **Decision:**
  - New tile "Zysk względem wpłat": today's ratio from `underwater()` (D-049); the delta is the same after inflation (`real_profit().pct`, D-041). "Pełny wykres" opens the daily ratio.
  - The Portfel KPIs are two rows of three: value, period result, deposits; then total profit, profit vs deposits, maximum under water. The UI guideline allows up to five tiles per row; two rows are the way to show more.
- **Consequences:** "Maks. pod wodą" and the new tile share one series, so the lowest point and today's value are read off the same curve.

### D-051 A close made only for a stock split runs on until the real sale
- **Date:** 2026-11-17 · **Status:** Accepted; applies only when the reopened position is missing (D-056)
- **Context:** a masked diagnosis of a stock split showed how XTB books it: the old position is closed on the split day at its own open price, with no sale in Cash Operations, and the shares are reopened as a new position. When the reopened position is missing from the exports (here it was sold later), the shares vanished from the valuation until the sale (the holding's value collapsed overnight), and their later sale had no position to pair with.
- **Decision:**
  - In the sync, a closed position with close price equal to its open price, sale value equal to its purchase value (or none) and no paired sale is a technical split close.
  - It is moved to the first later day with sales of the same ticker on the same account that no position claims; those sales are its sale value and their comment gives the close price. The valuation keeps the old lot, split-adjusted (Q-001 rule), until then.
  - Without such sales the close stays and an import warning says the reopened position is missing.
  - A sale at exactly the purchase price that has its own cash operation is not touched. `PARSER_VERSION` 15.
- **Consequences:** the portfolio value, TWR and "Maks. pod wodą" no longer drop at a split. If the reopened position is in the exports, nothing changes: its own sale pairs with it.

### D-052 Days without a market price use the user's own trade prices
- **Date:** 2026-11-17 · **Status:** Accepted (refines the cost fallback of D-019 and D-046)
- **Context:** Yahoo has no history for a delisted share whose symbol now belongs to another company, so the position sat at purchase cost until the sale day.
- **Decision:** on days without a market price, a lot is priced from its own trades: the open price on the opening day, the close price on the closing day (both per today's share), a straight line between them and the last one carried on, in the instrument currency at that day's NBP rate. The currency comes from Yahoo or, for an unknown ticker, from the XTB suffix (`.US` USD, `.DE` EUR, `.PL` PLN, ...). Only when that is impossible the old fallback (purchase cost in the account currency) applies. The warning on "Portfel" says which method was used.
- **Consequences:** a delisted holding moves gradually from its buy to its sale price instead of jumping on the sale day. The path in between is an estimate; the real one (e.g. a short spike) is not known without market data.

### D-053 Saved balances are edited in the table; sparklines are never grey
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** the user wants to edit bank balances like a spreadsheet (click a cell, type, save) instead of picking a row and filling a form. Grey sparklines on neutral KPI tiles looked dull.
- **Decision:**
  - "Gotówka" shows the saved balances as `st.data_editor`: account (from the bank accounts), date, balance and note are editable in place; rows can be added and deleted. "Zapisz zmiany" checks the whole table (`cash.check_table`: account, date not in the future, a number, one balance per account and day) and, only if every row is fine, rewrites `cash_balances.csv` (`cash.write_snapshots`, oldest first, the file's separator kept). "Cofnij zmiany" restores the table.
  - When the file has rows that do not parse, the table is read-only, so saving cannot drop them silently.
  - Sparklines of neutral tiles use the first palette colour instead of grey. "Maks. pod wodą" fills from the zero line: red below it, green above it.
- **Consequences:** the add form stays for a quick new balance; the row-by-row edit form is gone.

### D-054 The positions table's 90-day sparkline shows the result
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** the "90 dni" sparkline in "Bieżące pozycje" showed the position's value, so every purchase bent it upwards.
- **Decision:** it shows the result instead: daily value minus the cost of the lots held that day (cost added on the opening day, removed on the closing day, in PLN at the opening day's rate as in the "Koszt" column). A lot without a known cost counts as zero cost.
- **Consequences:** buying more no longer moves the line; selling at a profit lowers it by the realised part, which leaves the position.

### D-055 One tile for profit vs deposits, with its lowest point
- **Date:** 2026-11-17 · **Status:** Accepted (supersedes the separate "Maks. pod wodą" tile of D-049 and the two-row layout of D-050)
- **Context:** "Zysk względem wpłat" and "Maks. pod wodą" were two points (today and the lowest) of one curve, `(value - deposits) / deposits`, with the same full chart.
- **Decision:** a single tile "Zysk do wpłat": today's ratio as the value, "min. X% (MM.YYYY)" as the delta, the inflation-adjusted ratio and the exact lowest date in the help, the zero-line (water) sparkline, and the daily curve under "Pełny wykres". The Portfel KPIs are back to one row of five.
- **Consequences:** `underwater()` (D-049) is unchanged; the peak-to-trough drawdown stays on "Zwroty".

### D-056 A position listed open after its close is still open
- **Date:** 2026-11-17 · **Status:** Accepted (narrows D-051)
- **Context:** an export lists a position opened before a stock split under Open Positions, while the app showed it closed. XTB keeps a position's ID across a stock split: the same ID is in Closed Positions (the technical close on the split day) and in Open Positions (the shares in post-split units, still dated 2022). The sync always let the closed record win, so the shares disappeared. D-051 then wrongly assumed the reopened position was missing from the exports.
- **Decision:**
  - Open and closed records are merged per position ID after all files are read (`_merge_open_and_closed`). The newest export listing it open wins among open records.
  - If an export that ends on or after the close date still lists the position open, it is open: a technical (split) close is dropped; after any other close (a partial sale) the closed record stays as the sold part and the open record becomes a separate lot `<ID>/rest`.
  - An open record from an export that ended before the close is out of date and ignored.
  - D-051 still applies to a technical close with no open record. `PARSER_VERSION` 16.
- **Consequences:** split positions keep their history from the original purchase date. Online refresh: a fetch during a full app run (e.g. a click) no longer triggers a second rerun; only the fragment's own timer run reloads the page (`app/main.py`).

### D-057 Tables filter while you type
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** the user wants a table search that keeps only matching rows as they type ("am" -> AMD). Streamlit's own table search only highlights, and `st.text_input` sends its value on Enter or blur.
- **Decision:**
  - `table(..., search=key)` adds a search field above the table; rows stay when any text column contains the text, ignoring case (`filter_rows`). Used on "Bieżące pozycje" and on the three tables of "Importy".
  - The field is a small inline Streamlit v2 component (`app/ui/live_search.py`): plain HTML, CSS and JS in the app, styled with the theme's CSS variables, sending the text 250 ms after the last keystroke. No package, no CDN, no network (D-011).
- **Consequences:** each pause in typing reruns the page once; the field keeps its focus and text across reruns.

### D-058 One "Po inflacji" switch for the whole Portfel page; no "Zysk całkowity" tile
- **Date:** 2026-11-17 · **Status:** Accepted (supersedes the Portfel parts of D-041: the "realnie" delta on "Zysk całkowity" and the chart's own "W dzisiejszych złotych" switch)
- **Context:** with the "Maks." period, "Wynik w okresie" and "Zysk całkowity" show the same number by definition. The user does not need the latter and wants one switch that shows everything it can after inflation.
- **Decision:**
  - The "Zysk całkowity" tile is gone; Portfel has four tiles.
  - A "Po inflacji" switch next to "Okres" restates every amount on the page in the złoty of the last day: daily values, deposits and withdrawals, and each lot's cost, each times `level(last day) / level(its day)` from the GUS CPI (D-025, unpublished months extrapolated as in D-041). The page's formulas stay as they are; only their inputs change, so the result, TWR (then real TWR), deposits, profit vs deposits with its lowest point, the value and composition charts and the positions' cost and result are all real.
  - Without saved CPI the switch is disabled with a hint to "Dane rynkowe".
- **Consequences:** today's value and the allocation do not change (today's złoty are today's złoty). Other pages keep their own real figures ("Zwroty", "Obligacje").

### D-059 "Wynik na walutach" tile: what foreign holdings earned or lost on exchange rates
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** the user holds positions in foreign currencies and wants to know whether, overall, the exchange rates put them ahead or behind, using the daily rate and the rate of the purchase day.
- **Decision:**
  - `attribution.fx_pnl(v)`: the daily currency gain in PLN per currency, from the D-023 attribution: what was held overnight, valued in its own currency, times the change of the NBP rate; shares, ETFs and foreign cash (broker and bank) together. Summed from a purchase to today it equals "today's rate vs the purchase day's rate"; after a sale the realised part stays.
  - Portfel tile "Wynik na walutach" (after "Wynik w okresie"): the sum over the selected period; the delta names the currency that mattered most, the help lists every currency; the water sparkline and "Pełny wykres" show the running total. With "Po inflacji" each day's amount is restated in today's złoty like everything else (D-058).
- **Consequences:** five tiles in the row again. The share of the period result due to prices vs currencies stays on "Zwroty" (D-023).

### D-060 Switches never move the page; a floating "Przeliczam…" pill while it recalculates
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** flipping "Po inflacji" made the page jump. The recalculation itself takes a fraction of a second; the jump came from a note line that appeared only with the switch on (and later a caption that wrapped to a second line), plus Streamlit fading the page during the rerun.
- **Decision:**
  - Nothing appears or disappears with a switch: notes that depend on it go into its help ("?") or into text that is always there and keeps its length.
  - App-wide CSS (`ui/components.py`): while Streamlit runs the script (`data-test-script-state="running"`), a small dark pill with a spinner and "Przeliczam…" floats at the top centre, over the content. It fades in only after 0.4 s, so quick reruns (live search, the 30-second background check) do not flash it.
- **Consequences:** checked in the browser: section headings keep the same position with the switch off and on.

### D-061 Cost of the rest after a partial sale; two coloured currency badges
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** a position showed "+∞" in "Wynik %". A masked check (yes/no facts only) showed the open lot was the rest after a partial sale (D-056): XTB keeps the ID, so the purchase paired with the sold part and the rest had no cost; pandas then summed the unknown cost as 0.
- **Decision:**
  - The rest's cost is all purchases of the position minus the sold part's purchase value (Closed Positions); without it, the purchases are split by volume. `PARSER_VERSION` 17.
  - In "Bieżące pozycje" an all-unknown cost stays unknown (`sum(min_count=1)`), and a cost of zero or less shows the result % as "–", never ±∞.
  - KPI tiles can carry several small badges instead of the one delta (`Kpi.badges`), each green or red by its own sign; "Wynik na walutach" shows its two biggest currencies this way.
- **Consequences:** none for positions without partial sales.

### D-062 Capital below a grosz is rounding noise
- **Date:** 2026-11-17 · **Status:** Accepted
- **Context:** with "Po inflacji" the TWR showed −100 % and profit vs deposits a minimum of −100 %. A masked re-run of the page maths found it on the first day: value 0 and same-day flows that cancel exactly; nominally they summed to 0 (or a hair below), so the day was skipped, but times the inflation factor the rounding left a positive 1e-13, and a zero value on that "capital" gave a −100 % day that zeroed the whole index.
- **Decision:** `daily_returns` treats capital at risk below 0.01 PLN as none (no return that day), and `underwater` ignores days with deposits below 1 PLN.
- **Consequences:** real and nominal TWR agree in shape; amounts that small never come from real money.

### D-063 "Dzisiaj" tile: the result since the previous session's close
- **Date:** 2026-11-17 · **Status:** Accepted; the grey date badge removed by D-067, which also adds counting by US sessions as an option (midnight stays the default); the sparkline is the day every 5 minutes since D-117; which moves make a market day refined by D-129
- **Context:** the user wants today's gain or loss on Portfel, both as a percentage and as an amount: the percentage as the tile's number, the amount on a badge.
- **Decision:**
  - The day is the last market day: `valuation.market_days(v)` lists the days on which some price or exchange rate moved (sessions, and today with live quotes). Weekends, holidays and days whose quotes are not fetched yet carry the previous values and are skipped, so the tile shows the last session instead of a false +0,00 %; a grey badge "sesja dd.mm" names it when it is not today. A portfolio without prices or foreign currencies uses the last day.
  - `returns.change_since(values, flows, base)`: from the close of the day before that session to now. The amount is the value change minus deposits plus withdrawals (as "Wynik w okresie"); the percentage chains the daily TWR, so a deposit is not a gain.
  - Tile "Dzisiaj" (second, after "Wartość portfela"): the percentage with two decimals, the amount as a green or red badge (D-061); the water sparkline shows each session's return over the last month, "Pełny wykres" all sessions. It does not follow the period filter. With "Po inflacji" the amount is in today's złoty.
  - Six tiles in the row. Each tile is a CSS size container and its value shrinks with the tile (never below 1 rem) instead of losing digits to an ellipsis; at about 1280 px with the sidebar open the values are smaller, from about 1600 px they are full size.
- **Consequences:** none for other pages beyond the shrinking values, which only apply to tiles too narrow for them.

### D-064 Versioning and releases; first release 0.9.0
- **Date:** 2026-11-18 · **Status:** Accepted; "no wheel attached" superseded by D-065
- **Context:** the core scope works end to end and the user wants a first GitHub release, numbered 0.9 rather than 1.0.
- **Decision:**
  - Versions follow Semantic Versioning. The only place the version is written is `__version__` in `src/finance_analytics/__init__.py`; `pyproject.toml` reads it (`dynamic = ["version"]`), and `fa --version` shows it.
  - A release is an annotated tag `vX.Y.Z` on `main` and a GitHub release of that tag. Its notes are the version's section of `CHANGELOG.md` (Keep a Changelog), plus install instructions.
  - No wheel or other build is attached: the UI runs from the checkout (`app/` is not part of the package), so the app is installed from source with `pip install -e .`. GitHub's source archives are the only assets.
  - Before tagging: `pytest`, `ruff check .`, `python scripts/check_no_private_data.py --all`, the shipped bond data checked for new series and official rates (D-026), the README and `CHANGELOG.md` updated.
  - 0.9.0 (2026-11-18) is the first release. It is not marked as a pre-release: the 0.x number already says the app may still change.
- **Consequences:** changes from now on are noted in `CHANGELOG.md` under an `Unreleased` heading until the next release.

### D-065 An installable package: the UI ships inside it, data in a per-user folder
- **Date:** 2026-11-18 · **Status:** Accepted (supersedes the "no wheel" point of D-064); "the repository is private" superseded by D-138
- **Context:** 0.9.0 ran only from a checkout. The UI (`app/`) sat outside the package, `fa ui` started Streamlit in the repository root to pick up `.streamlit/config.toml`, and the data folder was `./data` relative to the working directory. The user wants anyone to install a chosen version without git, and asked for the option of a wheel installed with uv over a Windows `.exe` installer (bundled Python of several hundred MB, unsigned-binary warnings, a Windows build per release).
- **Decision:**
  - **UI inside the package:** `app/` moves to `src/finance_analytics/app/`, with its `.streamlit/config.toml`. It stays a folder of Streamlit scripts whose modules import each other as `ui.*`, so its files are listed in `[tool.setuptools.package-data]`; `tests/test_packaging.py` fails if a file is not covered. Streamlit may be imported only inside `app/` (a test), so the business logic stays free of UI code (D-012).
  - **`fa ui`** runs Streamlit with the app folder as the working directory, so its config (theme, the privacy settings of D-011) applies wherever the package is installed; the privacy flags stay on the command line as well.
  - **Data directory** (`config.py`), in order:
    1. `FA_DATA_DIR`;
    2. in a source checkout (`src/` layout with `pyproject.toml` next to it): `data/` in the repository, now fixed to the repository root instead of the working directory, and `data-demo/` for the demo;
    3. otherwise a per-user folder: `%LOCALAPPDATA%\finance-analytics\data` on Windows, `~/Library/Application Support/finance-analytics/data` on macOS, `$XDG_DATA_HOME` (if absolute) or `~/.local/share` + `finance-analytics/data` elsewhere, with `demo` next to `data`.

    Not Documents: on Windows it is often synced to OneDrive, which would copy financial data to the cloud (R-015). `fa init` and `fa ui` print the folder in use.
  - `fa init` enables the git hook only in a source checkout.
  - **Releases:** the wheel (`python -m pip wheel . --no-deps -w dist`) is attached to the GitHub release. Users install it with `uv tool install <wheel>`, which fetches a suitable Python if none is installed; installing a newer wheel the same way replaces the old version. `uv tool install "git+https://github.com/MaciejWanat/finance-analytics@vX.Y.Z"` is the alternative for users with git. Not published on PyPI: the repository is private, and publishing would be its own decision.
  - Released as 0.10.0.
- **Consequences:**
  - An installed release and a source checkout use different data folders by default; `FA_DATA_DIR` points both at one.
  - A running `fa ui` from a checkout must be restarted after this change, because the UI files moved.
  - Checked by hand before the release, in a clean temporary environment: the wheel contains all 20 UI files; `uv tool install` of the wheel works; `fa init` and `fa demo` write only to the per-user folder, never to the working directory; `fa ui` serves every page with the packaged theme; installing 0.10.0 over an older wheel replaces it.

### D-066 Time to the US market open in the sidebar
- **Date:** 2026-11-18 · **Status:** Accepted; the single US line and its "only with US holdings" rule superseded by D-068
- **Context:** the user wants to see how long it is until the US stock market opens. A seventh tile on Portfel was considered and rejected: the row already holds six portfolio results, a clock is not one of them, and the page redraws only on a click or new data, so a countdown on it would stand still (always offline).
- **Decision:**
  - One caption line in the sidebar, under the Online/Offline badge, on every page. Its own fragment reruns every 30 s, so the minutes stay current without reloading the page.
  - Text: "Giełda USA: otwarcie za 2 h 14 min" when the open is later today (local date); "otwarcie jutro 15:30" or "otwarcie pon. 15:30" when it is on a later day; "sesja trwa, koniec za 3 h 5 min" during the session. Durations are rounded up to a whole minute. The "?" tooltip (`G["us_session"]`) gives the hours in New York and in Poland.
  - Shown only when an open position is in a US-listed instrument (XTB symbol `*.US`, `reports.holds_us_listed`).
  - `market/hours.py` computes the session from rules, with no data and no network, so it works offline (R-015): 9:30-16:00 in `America/New_York`; the NYSE holidays (Saturday holidays on the Friday before, Sunday ones on the Monday after, except New Year's Day on a Saturday); early close at 13:00 on 3 July (Monday to Thursday), the day after Thanksgiving and 24 December. Zoneinfo covers the weeks when US and European daylight-saving time differ, when the open is at 14:30 in Poland. The Easter helper of the bonds module (`easter_sunday`) is shared for Good Friday.
- **Consequences:** unscheduled closures (a national day of mourning, a storm) are not known in advance, so on such a day the clock counts down to an open that does not happen. No new dependency: `tzdata`, which Windows needs for zoneinfo, comes with pandas.

### D-067 "Dzisiaj" can count US sessions; a setting, midnight by default
- **Date:** 2026-11-18 · **Status:** Accepted (extends D-063); the sparkline is the session every 5 minutes since D-117
- **Context:** the biggest moves of the user's portfolio happen between the US open and close. Counted from midnight (D-063), the tile drops the evening's session result at 0:00 and spends the morning on small currency moves. The user asked for a tile that resets with the session, with the old way kept as an option; after trying both, they chose midnight as the default.
- **Decision:**
  - Preference `today_tile` in `settings.yaml`: `calendar_day` (default, D-063) or `us_session`; on Ustawienia, section "Kafelek „Dzisiaj”", options "Od północy" and "Sesjami giełdy w USA", saved with the other settings.
  - **US session:** every calendar day counts towards the US trading day on or after it (`hours.session_of`), so moves between two sessions (currencies, European exchanges, a weekend or a US holiday) go to the next session. The tile shows the session that opened last (`hours.last_opened_session`): from the open (usually 15:30) it is today's; before the open it is the previous one, whose result therefore stays after the close until the next open. Its result runs from the close of the previous trading day to the close of that session, or to now (`returns.change_since` with an `end`). As before, a session without any moved quote is skipped.
  - The sparkline and "Pełny wykres" show the chained TWR of each session (`returns.chained_returns`); the tooltip and the chart note say which way the day is counted.
  - US sessions apply only when an open position is in a US-listed instrument (`reports.holds_us_listed`, as the clock of D-066); otherwise the tile counts from midnight whatever the setting.
  - The logic lives in `portfolio/today.py` (`today_result`), a pure function of the values, flows, market days and the time.
  - No grey date badge "sesja dd.mm" (D-063) any more, in either mode: the user found it noisy. When the tile shows an earlier day than today, its tooltip says which ("Teraz widać sesję z 17.11.2026.").
  - In online mode the daily market update also runs 15 minutes after each US close (`auto.daily_update_due`), so the session's final closing prices are saved and the tile shows the right result after midnight, when the session is no longer "today" and is valued from daily closes rather than live quotes.
- **Consequences:**
  - The page recalculates only when it reruns: online, the live refresh after the open does that; offline, the tile switches to the new session on the next click or reload.
  - One more automatic update per US trading day in online mode; offline nothing changes (R-016).

### D-068 Four exchanges in the sidebar, with US pre-market and post-market
- **Date:** 2026-11-18 · **Status:** Accepted (supersedes the single US line of D-066)
- **Context:** the user wants London, Germany and Warsaw next to the US in the sidebar clock, and the US pre-market and post-market shown too.
- **Decision:**
  - The sidebar block "Giełdy" lists, in this order, USA, Londyn, Niemcy, Warszawa, always (no longer only with US holdings). Its title is a caption on its own line, so the "?" tooltip (`G["markets"]`, the hours in Polish time) sits right beside it; below, a grid in four aligned columns (`components.status_list`): a status lamp, the name, a muted italic label and the time right-aligned with tabular digits.
    - The lamp shows the current state by colour and by shape, so colour is never the only signal: full green (open), empty grey ring (closed), amber with the left half filled (pre-market, before the open) or the right half (post-market, after the close).
    - The label and the time count to the regular session only: "do zamknięcia" while open (the regular close), otherwise "do otwarcia" (the next regular open), also during the US pre-market and post-market. Those extended sessions show only in the lamp and the hover. The user wants the real open, not the start of the pre-market.
    - The time is always a countdown: "45 min", "5 h 05 min" (two-digit minutes keep the column aligned), and "2 d 15 h" from a day on (a weekend). Hovering a row names the state and the exact moments: "Zamknięta · pre-market dziś 10:00 · otwarcie dziś 15:30", "Pre-market · otwarcie dziś 15:30", "Post-market do 02:00 · otwarcie dziś 15:30".
  - `market/hours.py`: an `Exchange` (time zone, open, closing time per day, holiday calendar, optional extended hours) with `status(now)` returning the phase, the next regular open and the end of the current phase; `EXCHANGES` holds the four.
    - USA: 9:30-16:00 New York, pre-market from 4:00, post-market until 20:00 (until 17:00 on early-close days); NYSE holidays as in D-066.
    - London (LSE): 8:00-16:30 London, 12:30 on 24 and 31 December; bank holidays of England, a weekend one moved to the next weekday.
    - Germany: Xetra (Frankfurt), 9:00-17:30 Berlin, the main German market and the one Yahoo's `.DE` prices come from; closed on 1 January, Good Friday, Easter Monday, 1 May, 24-26 and 31 December. The user said "Berlin"; Börse Berlin is a small regional exchange (open 8:00-22:00), so Xetra is the useful clock.
    - Warsaw (GPW): 9:00-17:00 (continuous trading until 16:50, then the closing auction); closed on Polish public holidays (`bonds.polish_holidays`), Good Friday, 24 and 31 December.
  - Pre-market and post-market only for the US: the European exchanges have only opening and closing auctions of a few minutes, not extended sessions.
- **Consequences:** special one-off closures and changed hours (a royal funeral, a jubilee holiday) are not in the rules.

### D-069 Live prices every few seconds: polling or a stream, in a background feed
- **Date:** 2026-11-18 · **Status:** Accepted (supersedes the live-price part of D-021); which of the day's prices counts refined by D-114; US prices after midnight in Warsaw by D-133; currencies the stream does not send by D-134
- **Context:** the user wants prices to move like in a stock app, e.g. every 5 seconds, and to choose in the settings between polling at an interval and a streaming connection, with a slowly blinking lamp showing that the app is live. US pre-market and post-market prices should count too. D-021 polled every 1-60 minutes from a sidebar fragment, one request per ticker in turn, and reran the whole app on new data; it rejected the stream as unnecessary.
- **Decision:**
  - **Preferences:** `live_source: poll | stream` (default `poll`) and one interval per source, each with its own range: `poll_seconds` (120-3600, default 300: never more often than every 2 minutes, so Yahoo does not refuse) and `stream_seconds` (5-60, default 5: how often Portfel redraws with the streamed prices). They replace `refresh_minutes`; an older file's `refresh_minutes` (or the short-lived `refresh_seconds`) becomes `poll_seconds`, raised to 2 minutes if lower. `fa settings --live poll|stream --refresh 2m|5s` sets the interval of the chosen source and checks its range (a bare number still means minutes). On Ustawienia, section "Ceny na żywo": "Odpytywanie" with "Co ile pobierać ceny" (2 min to 1 h) or "Strumień" with "Co ile odświeżać stronę" (5 to 60 s).
  - **Background feed** (`market/feed.py`, one per data directory and process): its own thread, so the network never delays a page; it writes `live_quotes`, pages only read. It runs only online (checked on every wake-up and before every connection) and only while a page is viewed: the sidebar calls `touch()` every 5 s, and after 2 minutes without it the thread ends and closes the connection.
    - **Polling:** every `poll_seconds` while some exchange is in session (US pre-market and post-market included, `hours.EXCHANGES`), at most every 5 minutes while only currencies trade (Sunday 22:00 to Friday 22:00 UTC), not at all otherwise. One request per ticker, four in parallel: the last hour of minute bars with `prepost=True`, so its last trade is the price, extended hours included. After a Yahoo rate limit it waits 2 minutes.
    - **Stream:** Yahoo's streaming service through yfinance's `WebSocket`, subscribed to the held tickers and FX pairs (`USDPLN=X`); ticks are saved at most once a second. After a drop it reconnects after 5 s, then 10, 20, 40 and 60 s. Every 5 minutes it follows the holdings (new subscriptions) and polls the tickers the stream has said nothing about for 5 minutes while some market trades. A streamed price without a currency is checked against the last close: London quotes may come in pence without "GBp", so a price about 100 times above it is divided.
  - **Today's quotes only:** a live quote counts only on the local date it arrived (`live.read_live`), instead of for 12 hours. Yesterday evening's post-market prices do not move the new day, which starts from the daily closes; the user accepted that a session's result can jump at midnight when the post-market prices give way to the official close.
  - **Pages:** on Portfel, the KPI tiles with the value chart and the positions table are live fragments (`st.fragment(run_every=...)`, online only: every `stream_seconds` with the stream, every 30 s while polling, so a new poll shows within half a minute): they redraw with the newest quotes without rerunning the rest of the page. A fragment that finds a new day reruns the whole page. Zwroty and Dywidendy rerun at most once a minute for new quotes; other pages do not. The valuation cache keeps the 6 latest entries, since live quotes change its key every few seconds. Charts keep their zoom across redraws (`uirevision`), and an open "Pełny wykres" dialog is drawn again with the new data instead of closing.
  - **"Przeliczam…" pill (D-060):** only in a full run, so it does not flash with every live redraw. The CSS keys on a marker drawn last in every full run (`components.run_end_marker`), which stays stale until the whole script has run.
  - **Sidebar line:** a lamp by "Online": green and slowly pulsing while the stream is connected (2.4 s; the phase follows the clock so redraws do not restart it; no animation with `prefers-reduced-motion`), steady green when polling, an amber ring while connecting, red on an error (it retries), a grey ring when every market is closed. With the stream the text is only the state ("na żywo"), without the time of the last price, which would change every second; the user asked for it to go. Polling shows the time of the last prices ("ceny z 12:34"). The hover explains the lamp and gives the last error. Likewise on Portfel the stream says "na żywo" without a time.
- **Consequences:**
  - More requests in online mode, but polling stays at every 2 minutes or less often, so Yahoo's limits are not reached; for prices every few seconds the stream is the way. Still only tickers and currency codes are sent (R-009).
  - Offline nothing changes: the feed never starts and no socket opens (tested).

### D-070 "1D" range: the day of the "Dzisiaj" tile, every 5 minutes
- **Date:** 2026-11-18 · **Status:** Accepted; the retention of `intraday_quotes` and the hourly 1T and 1M amended by D-097; the last day of 1D by US sessions settled by D-124; the price at the moment of the US close set by D-131; US prices after midnight in Warsaw by D-133
- **Context:** the user wants a one-day period on every chart, like the "1D" of a stock app: today's movement within the day, live. Until now every chart had daily data only (session closes); composition and sparklines were weekly or monthly.
- **Decision:**
  - **Data:** migration 0010, table `intraday_quotes (ticker, ts, price)`, part of the market cache (cleared by `fa reset --market`, kept 10 days). Two sources: 5-minute bars from Yahoo for the held tickers and FX pairs over the last 5 days, pre-market and post-market included (`market/intraday.py`; the last bar of the previous session gives the price before an open), and every live quote (`live.store_quotes`), at most one per ticker and minute, so the line reaches "now". Online, the live feed (D-069) fetches the bars when it starts and every 15 minutes while some market or currencies trade. Offline, nothing is fetched on its own: the 1D view on Portfel offers "Pobierz notowania z dziś", an explicit request (D-031).
  - **Valuation** (`portfolio/intraday.py`, pure): the day's rows of the daily valuation, each moved by its instrument's price and its currency's rate relative to the end of the window: `value(t) = value at the end x price(t) / price(end) x rate(t) / rate(end)`. So the last point is the daily valuation, and the "Dzisiaj" tile, to the grosz. Before an exchange opens its instruments stay at the last price before; bonds and PLN cash stay flat; foreign cash moves with the rate. An instrument without intraday quotes stays flat and is named in the chart's caption. Simplification: the holdings at the end of the day apply all day, so a trade during the day makes no jump.
  - **Window:** the day of the "Dzisiaj" tile (`ui.data.one_day`): from midnight to midnight, or with "Sesjami giełdy w USA" (D-067) from the previous session's close to the end of the session's calendar day. The x-axis runs over the whole window, so the line grows to the right while the day lasts.
  - **"1D" in the period filter** (`RANGES`) of Portfel, Zwroty and Dywidendy. The daily figures (KPI values, TWR, attribution numbers, tables) are measured from the tile's base close (`period_start(..., day_base=)`), so they agree with "Dzisiaj"; the curves come from the 5-minute values:
    - Portfel: "Wartość portfela" as `charts.intraday_chart` (2px line, 10% wash down to the lowest point instead of zero, a dashed line at the previous close named in ink, hours on the axis, hover with the change since that close); sparklines every 15 minutes; "Wynik na walutach" from the rates alone at market rates; "Skład portfela" as hourly bars; "Pełny wykres" with hours and without the slider and range buttons.
    - Zwroty: TWR of the portfolio and of each account over its base close, the largest fall and the fall from the peak within the day (with hours), and the price / currency split since the start of the day at market rates (the numbers above it stay from the base close at NBP rates; the caption says so). "Po inflacji" shows a one-line note instead: a day's inflation is negligible.
    - Dywidendy: payments on that day; a period without any payment shows a note instead of the chart (this also fixes 1M without payments).
- **Consequences:**
  - About one request per held ticker every 15 minutes more in online mode; still only tickers (R-009).
  - The first point of the day can differ from the dashed previous close: the close is valued at NBP rates, the day at market rates, and overnight moves (post-market, currencies) count from midnight.

### D-071 Live redraws: the history valued once per data version, live quotes laid over the last day
- **Date:** 2026-11-18 · **Status:** Accepted (refines D-069)
- **Context:** the user asked whether the page reloads as a whole every 5 seconds and whether each panel should refresh on its own, perhaps as a single-page app. It does not reload: Streamlit keeps a WebSocket and Portfel reruns only two fragments (KPI tiles with the value chart, and the positions table). But every redraw valued the whole history again, because the live quotes were part of the valuation's cache key, and rebuilt every chart. The user's condition: every redraw keeps refreshing all data and charts, not only "today", done as efficiently as possible, measured before and after.
- **Decision:**
  - **Stay with Streamlit fragments; no single-page app.** Fragments already redraw panel by panel and send only their own elements. A separate frontend with its own API would add a second technology stack and its own packaging without CDNs (D-011) for little more.
  - **History once, quotes on the last day:** `ui.data._history` values the history without live quotes, cached per data version and day (`st.cache_resource`, not copied per redraw). `valuation.apply_live` lays the live prices and rates over the last day's rows only. A test checks the result equals `value_portfolio` with the quotes, number for number. Where it could differ (a live rate for a currency without NBP rates, a live price for a holding valued without a market price that day), it returns None and the whole history is valued with the quotes, as before.
  - **Cheaper per-redraw work:** `Valuation.total` computed once per valuation; the Plotly template built once per mode; a sparkline built in one constructor call (the same figure as before); `intraday_values` vectorised; the positions' 90-day trends in one as-of join (`returns.position_result_trends`).
  - **Pace follows the markets** (`ui.data.live_every`): the user's redraw interval while any tracked exchange is in session (pre- and post-market included), 60 s while only currencies trade, 5 minutes while nothing trades, nothing offline. When an exchange opens or the last one closes, the next fragment run reruns the page once so the new interval applies (not while a chart dialog is open). A fragment cannot skip a redraw when nothing changed: Streamlit removes whatever a fragment run does not draw.
  - **Zwroty and Dywidendy keep the full rerun** at most once a minute on new quotes (D-069): about 170 ms and 70 ms per run after this change, too little to justify fragments there.
  - **`docs/panels.md`:** per page, what triggers a rerun, what it reads, what is cached per data version, what is recomputed on every redraw, what goes to the browser. Updated together with any change to a page (CLAUDE.md, ui-guidelines §7–§8, `/ui-page`); a test checks every page has a complete section.
- **Measurements** (demo data: 1039 days, 26 positions, 13 tickers; stream every 5 s; period "Maks."):
  - valuation per redraw: 219 → 27 ms (profiled); `headline()` 207 → 108 ms (Maks.), 306 → 179 ms (1D); `positions()` 90 → 63 ms;
  - whole Streamlit process with Portfel open, CPU over one minute: 9.9 % → 5.8 % of a core; of that, 2.5 % is the feed and the sidebar (Ustawienia open), so Portfel itself went from about 7.4 % to 3.3 %;
  - browser: about 750 DOM changes a second and no long tasks, before and after: the browser was never the bottleneck;
  - every element of Portfel, Zwroty and Dywidendy (12 variants of period and "Po inflacji", 598 elements) is identical before and after at the same quotes, except the clock time in the 1D charts.
- **Consequences:**
  - The first fast redraw after an exchange opens can come up to a minute late (the quiet interval).
  - The live overlay assumes live quotes change only the last day, which is how D-021/D-069 already defined them; a future change to that rule must change `apply_live` too (the equivalence test will catch it).

### D-072 Live charts update in place: a Plotly component instead of `st.plotly_chart`
- **Date:** 2026-11-18 · **Status:** Accepted
- **Context:** after D-071 the user saw the tiles and the "Wartość portfela" chart blink on every live redraw: the chart disappeared for a moment and came back. Measured in the browser: on each redraw Streamlit dimmed the fragment's elements to 33 % opacity while it ran, and replaced every Plotly chart whose data changed. `st.plotly_chart` (Streamlit 1.67) computes the element ID from the whole figure, and its frontend reads the figure only on mount (`useState` per ID), so new data means a new chart drawn from scratch: about 25 ms (one or two frames) of an empty area. Keeping the ID stable (tried) made the chart stop updating at all. The replaced charts were also kept hidden in the page for a while (`data-retained`, up to ~100 before Streamlit cleaned them up).
- **Decision:**
  - **`ui/live_chart.py`:** a small Streamlit component (components v2, in the page, no iframe) that keeps one `div` per key and hands it each new figure with `Plotly.react`. Used by `show(..., live=True)` (the value chart on Portfel), `show_spark` (all KPI sparklines) and `show_detail` (the "Pełny wykres" dialog). Charts outside live fragments stay on `st.plotly_chart`.
  - **plotly.js stays local (D-011, R-015):** copied once per version from the installed `plotly` package into the app's `static/` folder (git-ignored, not shipped in the wheel) and served by Streamlit (`server.enableStaticServing`, also passed by `fa ui`). The component always uses its own copy, kept apart from the global `Plotly` that Streamlit's charts set (another version), so one chart is never drawn by one version and updated by another. If the copy fails or static serving is off, charts fall back to `st.plotly_chart`.
  - **Zoom:** `view=` (the period and "Po inflacji" on Portfel; the period start and daily or intraday in the dialog) becomes the figure's `uirevision`: the viewer's zoom survives live redraws of the same view and resets on another. Without it Plotly carried a zoom on "Maks." over to "1D" (the axis showed 2000–2001).
  - **No dimming on a live redraw:** CSS keeps elements at full opacity while a fragment runs. A full run still dims and shows "Przeliczam…" (D-060).
- **Verified in the browser** (demo data, stream every 5 s): over 20 s the value chart updated 4 times with no replaced node and no empty frame; sparklines and the open dialog update in place; zoom kept across redraws and reset on 1D → Maks. → 1R; light and dark mode unchanged.
- **Consequences:** about 4.7 MB of plotly.js is loaded once per browser session from this machine. The component relies on Streamlit's components v2 API; a Streamlit upgrade should be checked in the browser (the fallback keeps pages working).

### D-073 Resource use on Ustawienia, colour-coded, with a sidebar warning when high
- **Date:** 2026-11-18 · **Status:** Accepted; the CPU of the whole computer added by D-142
- **Context:** the user asked for a short diagnostic of how much CPU and memory the app takes, colour-coded, so they know when to switch the live prices from the stream to polling.
- **Decision:**
  - **psutil** (new dependency, chosen by the user over hand-written per-OS code): reads this process only, locally; nothing is sent (R-015).
  - **A background sampler** (`diagnostics.ResourceMonitor`, thread `resource-monitor`): every 5 s, 15 minutes of history, started from the sidebar on every page. Ustawienia does not run Portfel's live fragments, so the page shows averages over 1 and 5 minutes, which include the page the user has just left.
  - **CPU in % of one core**, with the share of the whole machine as a second line: the app runs mostly on one core (the GIL), so a share of all cores would stay small on a many-core computer however busy it is. The live feed's part is the CPU time of the `live-feed` and `live-stream` threads.
  - **Levels:** CPU (1-minute average) amber from 25 %, red from 50 % of a core; memory (resident size) amber from 600 MB, red from 1,2 GB. For scale, D-071 measured about 6 % of a core with Portfel open and the stream every 5 s. The level is shown by colour and by a word ("w normie", "podwyższone", "wysokie"), with one always-present line of advice under the tiles.
  - **Sidebar:** a red "Wysokie zużycie zasobów" link to Ustawienia only while the level is high; nothing otherwise.
  - **Start-up is not measured** (asked by the user the same day): the first 60 s after the monitor starts (the app's first page view: imports, first valuation, caches) are left out of every average and never raise a warning; Ustawienia counts down to the first measurement.
- **Consequences:** only the app's server process is measured, not the browser tab; several open tabs show up as one higher number.

### D-074 Rolling digits in the KPI tiles
- **Date:** 2026-11-18 · **Status:** Accepted
- **Context:** with the blinking gone (D-072) the user asked for the tile numbers to change with an animation, like in banking and broker apps, instead of the digits just being swapped.
- **Decision:**
  - **What moves:** only the characters that changed. They roll to the new ones (up when the number grows, down when it falls, about 0.5 s) and flash in the palette's good or bad colour, fading out in about a second. Unchanged characters stay still. The strings are aligned from the right, so units ("zł", "%") and the last digits line up. Digits use tabular figures, so a change does not shift the rest. With "reduce motion" in the system, digits change without rolling.
  - **How, without fighting React** (`ui/ticker.py`): an invisible components-v2 script, mounted once per full run by `apply_global_styles`, watches every `stMetricValue` with a MutationObserver. Over each it draws an overlay in the same font; the original text stays in place, transparent, so the layout never moves. The original is hidden by a `data-` attribute, not a class: React rewrites the element's classes (e.g. on a theme change) but not attributes it does not manage. The overlay's position is measured on every pass and on resize (container queries shrink the font). If anything fails, the overlay is dropped and the original text shows.
  - Every page with KPI tiles gets it: Portfel on live redraws, Zwroty and Dywidendy on their reruns.
- **Verified in the browser:** e.g. "+0,27%" → "+0,26%": the digit rolled down and flashed red, back to the normal colour after about 2 s; overlays exactly over the original text in light and dark mode, also after switching the theme without reloading; the tiles on Zwroty as well.
- **Consequences:** the tiles depend on one more piece of page script; the fallback keeps them readable.

### D-075 A stream that sends nothing is replaced by polling
- **Date:** 2026-11-18 · **Status:** Accepted (refines D-069); currencies the stream does not send by D-134
- **Context:** the user saw nothing move on Portfel. The page redrew every 5 s, but no new price had arrived for close to an hour. Reproduced on demo data: Yahoo's stream accepted the connection and the subscription and then sent no message at all (25 s with SPY and AAPL during the US session, tested directly with yfinance), without closing. The feed counted a connected stream as working, so the sidebar said "na żywo"; the fallback for silent tickers (D-069) polled only after 5 minutes and then every 5 minutes, and nothing at all in the first 5 minutes after start.
- **Decision:**
  - While an exchange is in session, a stream that has not sent a single price for 60 s (`STREAM_MUTE_AFTER`) is treated as broken: the feed closes it, polls every held ticker right away and then every 2 minutes (`MUTE_POLL_EVERY`, the polling floor of D-069), and tries the stream again after 5 minutes (`MUTE_RETRY_STREAM`). The first price from a stream ends this.
  - While only currencies trade, a quiet stream is not treated as broken.
  - The feed's state is then "muted"; the sidebar says "strumień milczy · ceny z HH:MM" with a steady (not pulsing) green lamp, and the hover explains it. A rate limit or a network failure during these polls shows as an error, as elsewhere.
- **Verified** on a copy of the demo data with the real (silent) stream: after a minute the sidebar switched to "strumień milczy", the tiles changed, and quotes came every 2 minutes.
- **Consequences:** while Yahoo's stream is silent, prices move every 2 minutes, not every few seconds. Requests stay within the polling limit of D-069.

### D-076 "1D" and "1T" in the enlarged KPI chart
- **Date:** 2026-11-18 · **Status:** Accepted
- **Context:** the user wanted a day and a week among the range buttons of "Pełny wykres" (it had 1M, 6M, YTD, 1R, 3L, Maks.). On daily data a "1D" button would show two points.
- **Decision:**
  - Buttons 1D, 1T, 1M, 6M, YTD, 1R, 3L, Maks. "1T" is the last 7 days of the daily history; "1D" runs from midnight (as the "Dzisiaj" tile by calendar day).
  - For "1D" to show the day, the chart appends today every 5 minutes to the daily history, in place of today's daily point and joined to the last one: the same curves as the 1D period (D-070): portfolio value, result in the period, currency result (the daily one up to yesterday plus today's at market rates), money paid in, and profit to deposits. "Dzisiaj" (bars per session) stays daily. The 5-minute part is computed only while the chart is open (`Kpi.series_today`, a callable), so live redraws do not pay for it, and only when today's 5-minute quotes are saved.
  - The y-axis follows the visible part after every change of the x-range (range buttons, slider, wheel zoom; `ui.live_chart`, `layout.meta.fa_fit_y`), so a day's or a week's move is not a flat line on an axis made for years. A box zoom keeps the viewer's y-range, also across live redraws. A series that never goes below zero keeps zero as its floor while it is in sight.
  - Date axes zoomed within a day show hours (`%H:%M`) instead of the date repeated.
- **Verified in the browser** on demo data: "1D" from 00:00 with 215 five-minute points and the y-axis fitted to the day; "1T" fitted to the week; "Maks." from zero; the range kept across live redraws.

### D-077 The stream may redraw Portfel every second
- **Date:** 2026-11-18 · **Status:** Accepted (refines D-069)
- **Context:** the user asked for redraws as often as every second with the stream (the range was 5–60 s).
- **Decision:** `stream_seconds` is 1–60 (`STREAM_SECONDS`), with 1 and 2 s added to the slider on Ustawienia and to `fa settings --refresh`. The default stays 5 s. Polling keeps its 2-minute floor (D-069), and quiet markets still slow the page down (D-071), so 1 s applies only while an exchange is in session.
- **Measured** on the demo data (stream mode, Portfel open, period "Maks."): the Streamlit process used 21 % of one core at 1 s against 5.8 % at 5 s (D-071). The help text on Ustawienia says that 1–2 s costs noticeably more processor time.
- **Consequences:** a redraw every second recomputes the tiles, the value chart and the positions table each time, even when no new price came (e.g. while the stream is silent, D-075).

### D-078 "1T" (a week) in the period filter
- **Date:** 2026-11-18 · **Status:** Accepted; the sparkline of "Dzisiaj" changed by D-117, the points of the other sparklines by D-139
- **Context:** after "1T" in the enlarged chart (D-076) the user wanted a week in the "Okres" filter too.
- **Decision:** "1T" between "1D" and "1M" on Portfel, Zwroty and Dywidendy (`ui.data.RANGES`): the last 7 days, measured from the close seven days before the last day, like the other periods. A period of up to 14 days (`DAILY_POINTS_DAYS`) gets daily points instead of weekly ones: the tile sparklines on Portfel and Zwroty and the composition bars ("Wartość na koniec każdego dnia"). "Dzisiaj" keeps its last month of sessions.
- **Verified in the browser** on demo data: Portfel 11.11–18.11 with daily sparklines and daily composition bars; Zwroty with daily sparklines; smoke tests of all three pages with "1T".

### D-079 A position sold in several parts keeps every part
- **Date:** 2026-11-18 · **Status:** Accepted (extends D-056, D-061)
- **Context:** "Wynik %" in "Bieżące pozycje" showed a loss on some positions where the broker shows a large gain. Selling one XTB position in several steps leaves one Closed Positions row per step, all with the same Position ID. The sync kept closed records in a map by ID, so only the last part survived: the rest's cost (D-061) was all purchases minus that one part, i.e. too high, and the earlier sold parts disappeared from the history.
- **Decision:**
  - Closed records are kept per ID as a list of parts, deduplicated by (close time, volume) across overlapping exports.
  - The first part keeps the ID; later ones become `<ID>/part2`, `<ID>/part3`, ... by close time. A technical (split) close is still dropped when the position is open.
  - The rest costs all purchases minus the purchase value of every sold part; when one is unknown, the purchases are split by volume. `PARSER_VERSION` 18.
- **Consequences:** the quantity history before a partial sale is complete again, so earlier charts and TWR can change slightly for such positions.

### D-080 "Czy pobiłeś giełdę?" tile: the portfolio against the S&P 500 (resolves Q-004)
- **Date:** 2026-11-19 · **Status:** Accepted; the end at the index's last close Superseded by D-167; the start on the first day of the history refined by D-126, the hourly comparison after inflation by D-127
- **Context:** the user wanted a tile on Portfel answering yes or no whether the portfolio returned more than the S&P 500 in the selected period, with the amount it is ahead or behind and a chart of how that gap moved.
- **Decision:**
  - Benchmark: the S&P 500 Total Return index (`^SP500TR` on Yahoo, dividends reinvested), in PLN at NBP USD mid rates, so it is measured like the portfolio: with dividends and with the currency. `market.update` adds it to the Yahoo tickers from the portfolio's first day (first operation, bank balance or bond purchase); USD rates follow from its price currency. It is fetched like any price: automatically only online, on request offline (D-031).
  - Comparison: a shadow portfolio (`portfolio/benchmark.py`). On the period's first day it holds the index worth the portfolio's value; every later deposit buys the index on its day, every withdrawal sells it. Gap = portfolio − shadow; "Tak" when the gap on the last day is above zero. A money comparison, not TWR against the index return, so the answer and the amount always agree; both percentages (TWR and the index change) are in the tooltip.
  - The comparison ends on the last day the index has a close: a day it has not closed yet would set the portfolio's live move against a level that stood still. The tooltip names that day when it is before the last day.
  - With "Po inflacji" the gap is computed nominally and then put in today's złoty (the index is nominal).
  - The tile is the seventh on Portfel, with a sparkline and "Pełny wykres" of the gap over time. Without index quotes it shows "–" and says to download market data.
- **Consequences:** one more Yahoo ticker per market update. The index is not an instrument, so it is not listed in "Dane rynkowe" coverage; a download error shows with the others.

### D-081 Portfel tiles in two rows: 4 + 3
- **Date:** 2026-11-19 · **Status:** Accepted (changes the one-row layout of D-063 and D-080); the empty place is superseded by D-083; the layout superseded by D-092
- **Context:** with "Czy pobiłeś giełdę?" (D-080) Portfel had seven tiles in one row; at about 1366 px their labels were cut off ("Czy pob…").
- **Decision:** two rows of four places: "Wartość portfela", "Dzisiaj", "Wynik w okresie", "Wynik na walutach"; then "Wpłacony kapitał", "Zysk do wpłat", "Czy pobiłeś giełdę?" and one empty place, so every tile has the same width. `kpi_row(kpis, columns=)` leaves the places after the last tile empty.

### D-082 "Bieżące pozycje" shows every row
- **Date:** 2026-11-19 · **Status:** Accepted
- **Context:** the positions table on Portfel showed ten rows and scrolled inside itself; the user wants every position visible at once.
- **Decision:** `table(..., height="content")` draws the table as tall as its rows (Streamlit's `height="content"`, capped at 10 000 px); "Bieżące pozycje" uses it. Other tables keep the default of ten rows. The "Szukaj" field still narrows the table.

### D-083 "Roczny zwrot (XIRR)" tile: two full rows of four on Portfel
- **Date:** 2026-11-19 · **Status:** Accepted (fills the empty place of D-081); "only for a year or more" and the curve's start superseded by D-084; the tile removed from Portfel by D-092
- **Context:** the second row of Portfel tiles had an empty place; of the proposed tiles the user picked the annual money-weighted return.
- **Decision:**
  - "Roczny zwrot (XIRR)" in the second row, before "Czy pobiłeś giełdę?": `period_xirr` of the selected period, shown only for periods of a year or more (D-022); shorter ones show "–" and "dla okresów od roku".
  - The delta is the same rate the other way round: "realnie" from the GUS CPI in the nominal view, "nominalnie" with "Po inflacji" (where the tile itself is real). Without CPI there is no delta.
  - Sparkline and "Pełny wykres": XIRR from the period start to the end of every week (monthly over three years), from a year after the start (`returns.xirr_curve`). The curve up to the day before the last is cached (`st.cache_data`), so a live redraw solves XIRR only for the last day.
  - The CPI factor is computed whenever CPI is saved (`cpi_factor`), not only with "Po inflacji".

### D-084 The XIRR tile shows an annual rate for every period
- **Date:** 2026-11-19 · **Status:** Superseded by D-092 (the tile left Portfel; Zwroty keeps D-022)
- **Context:** "Roczny zwrot (XIRR)" showed "–" for periods under a year and no curve at "1R" (one point). The user: "daj zawsze roczny XIRR. Użytkownik powinien zawsze dostać o co prosi."
- **Decision:**
  - The tile shows the annual XIRR of any period, "1D" included. Short periods are put on a yearly basis too, so the numbers can be very large (a month at +4% is about +60% a year, a day at +1% thousands of percent); the tooltip says so with those examples.
  - The curve starts on the first day after the period start: daily points up to 92 days, weekly up to three years, monthly beyond. Its first points swing hard, which the chart note says.
  - `returns.xirr` searches a wider bracket, from just above −100% to +100 000 000% (`XIRR_LOW`, `XIRR_HIGH`), and treats an overflow as "no answer". Results that were found before do not change.
  - "–" with "brak wyniku" only when there is no solution (e.g. nothing at the start and no deposits).

### D-085 Portfolio filter: asset classes and instruments on every analysis page; the S&P 500 line on Portfel
- **Date:** 2026-11-19 · **Status:** Accepted; where the filter lives superseded by D-087; the S&P 500 switch above the value chart superseded by D-092; the value of a trade's flow superseded by D-121
- **Context:** the user wanted every view filtered by asset class or ticker, the two combinable, with charts showing only what the filter keeps; and the S&P 500 as a reference on the portfolio view. Agreed in an interview: two dimensions (asset class, instrument), returns of a part measured like a portfolio, the filter in the sidebar for the session, charts of the part only.
- **Decision:**
  - **Where:** "Filtr portfela" in the sidebar, on the five analysis pages (Portfel, Zwroty, Dywidendy, Obligacje, Gotówka): "Klasa aktywów" and "Instrument" multiselects. OR within a field, AND between them; empty means everything. The instruments offered narrow to the chosen classes (`reports.filter_options`: instruments ever held, bond series bought, cash). Kept in the session across pages (`filter_classes`, `filter_symbols`; a widget copy because Streamlit forgets the state of a widget a page does not draw), not saved to disk. A filtered page says so under its header.
  - **How:** `load_valuation` returns the valuation of the part (`portfolio/slicing.py`, `slice_valuation`, cached per filter): the daily rows the filter keeps and the part's own flows, so every page and chart works on it unchanged. Flows per (account, symbol): a purchase is a deposit into the position and a sale a withdrawal, at the change of quantity × that day's unit value (the trade day's result is the market's move); a dividend (net, NBP rate of the day, `Valuation.income`) leaves the position; bond series keep their own purchases, coupons and redemptions (bond flows now carry the series); broker cash gets the account's deposits and withdrawals minus what its positions took plus what they gave back; bank cash its balance changes. These sum to the portfolio's external flows, so a filter keeping everything gives the same TWR. Flows carry a `symbol`; `Valuation.last_day` keeps a part's total running to the portfolio's last day (at zero once sold).
  - Dywidendy lists only the companies kept; Obligacje analyses the kept series (the list of purchases stays whole, for editing); Gotówka says when the filter leaves cash out. A filter matching nothing stops the page with a note.
  - **S&P 500 line:** a "S&P 500 dla porównania" switch above the Portfel value chart adds the shadow portfolio of "Czy pobiłeś giełdę?" (D-080) as a dotted line in the second series colour, with a legend. With a filter it is the same flows of the part put into the index. Not in 1D (no daily index close within the day); the switch stays visible, disabled, so the chart does not move (D-060).
- **Consequences:** the trade price differs from that day's close by a little; that difference lands in the account's cash, not in the position (visible only when cash is in the filter). A dividend paid after a position was sold out is a withdrawal from nothing, so it does not count in the part's TWR (XIRR still sees it). `MODEL_VERSION` 9.

### D-086 "Porównanie" page: instruments, asset classes and references side by side on one chart
- **Date:** 2026-11-20 · **Status:** Accepted; the default series amended by D-121 (no cash)
- **Context:** the user wants a chart to which they can add instruments or asset classes of the portfolio and see them next to each other. Agreed in an interview; every series reuses the part of the portfolio of D-085.
- **Decision:**
  - **Where:** a new page "Porównanie" in the Analiza group, after Zwroty. It has its own series picker and period; the sidebar "Filtr portfela" does not apply to it (the picker is the filter).
  - **Series:** one item of a list per line: an instrument (all accounts together), an asset class, "Cały portfel" or the S&P 500. Each portfolio series is a `Slice` (D-085) with its own flows. No user-defined groups in this step.
  - **Measure:** cumulative TWR in % from 0% at the start of the period, by default; a "Wartość w zł" switch shows each series' value in PLN instead. Always in PLN, so series compare; the currency part stays in "Akcje czy waluty?" on Zwroty.
  - **Days without a holding:** a series is drawn only on days it holds something. After a full sale the line breaks; after a repurchase it continues from the same level (TWR chained across the gap). In the zł mode the value in a gap is 0.
  - **References:** "Cały portfel" (the slice without a filter) and the S&P 500 (total return in PLN, `benchmark.index_in_pln`). The S&P 500 is shown in the TWR mode only and not in 1D; there a short note replaces the line.
  - **Colours:** at most 8 series (the palette). "Cały portfel" is always series colour 1 and the S&P 500 colour 2, as on Portfel; any other series takes the first free colour when added and keeps it until removed. The picker blocks a ninth with a hint.
  - **Default:** "Cały portfel" and every asset class held today (capped at 8). The choice lives in the session only, like the filter; nothing is saved to disk.
  - **Periods:** every range, 1D included: in 1D each slice goes through `portfolio/intraday.intraday_values` (D-070); bonds and PLN cash stay flat. Live quotes come in like on Zwroty: the sidebar reruns the page at most once a minute when new ones arrived (`main.LIVE_PAGES`, D-071); no live fragment, since eight parts per redraw would cost more than the page is worth.
  - **Table under the chart:** one row per series with a dot in its colour: TWR, result in zł, largest fall from the peak, value at the end of the period. A series with no holding in the period stays in the table with "—" and "brak pozycji w okresie", without a line.
- **Testing:** a synthetic portfolio with a hand-computed case (purchase, full sale, repurchase): TWR continuous across the gap; "Cały portfel" equals the TWR on Zwroty.
- **Not in scope:** user-defined groups, price change regardless of holding, TWR without currencies, saving the choice to disk.

### D-087 The portfolio filter only on Portfel, next to "Okres"
- **Date:** 2026-11-20 · **Status:** Accepted
- **Context:** the user found the sidebar filter of D-085 on every analysis page confusing: it belongs to Portfel only.
- **Decision:** "Filtr" is a popover in the control row of Portfel, between "Okres" and "Po inflacji" (`ui.data.portfolio_filter`); a narrow button: while the filter is on it turns primary, shows the number of chosen items ("Filtr (2)") and names them in its tooltip. Same two multiselects and rules as D-085 (OR within a field, AND between; kept in the session). Zwroty, Dywidendy, Obligacje and Gotówka always show the whole portfolio; `load_valuation` takes the part explicitly (`part=`), no page reads the filter by itself. Parts side by side stay on Porównanie (D-086). The note under the header of a filtered page is gone: the button says it.
- **Consequences:** the valuation of a part (`slicing.slice_valuation`) is unchanged.

---

### D-088 "Dzisiaj" tooltip: where today's result came from, first without currencies
- **Date:** 2026-11-20 · **Status:** Accepted
- **Context:** the user wants the "Dzisiaj" tile, on hover, to show what today's result is made of (stocks, ETFs and metals together / bonds / currencies); most of all how much they earned today without the currency move.
- **Decision:** the tile's tooltip starts with "Bez walut: ±X zł (±Y %)" (the tile's amount minus the currency part; the percent is the day's TWR with the currency part taken out, (1 + r) / (1 + fx / value at the base close) − 1), then a list in PLN: "Akcje, ETF i metale" (the price effect of every position, in its own currency at the previous day's NBP rate, as in D-023), "Obligacje" (the change of the bonds' value minus purchases and redemptions), "Waluty" (the currency effect of positions and foreign cash, D-059) and "Inne (dywidendy, odsetki, opłaty)" for the rest, shown only when at least 0,50 zł. The parts are summed over the same days as the tile (`Today.until`, `today.day_breakdown`) and add up to the tile's amount. In the tooltip only; the tile itself is unchanged.
- **Consequences:** `attribution.daily_sources` gives the daily parts; with "Po inflacji" they are put in today's złoty like the currency tile.

### D-089 Value charts fit the y-axis to the values, not to zero
- **Date:** 2026-12-11 · **Status:** Accepted (extends D-076 to `area_total`)
- **Context:** with the "1T" period the "Wartość portfela" chart had an axis from zero (the wash `fill="tozeroy"`), so a week's move of a portfolio worth hundreds of thousands was a flat line. D-076 had solved this only in the enlarged KPI chart, and D-070 only for "1D".
- **Decision:** `charts.area_total` sets the y-range from the lowest to the highest value of both lines (portfolio and the S&P 500 reference) with 8% padding, the rule of `live_chart.fitY` (D-076): zero stays the floor when the values never go below it and the padding would reach it (e.g. "Maks." from the first deposit). The 10% wash still fills to zero, so it runs down to the bottom edge of the plot, as in "1D". It applies to every period and to every page using `area_total` (Portfel, Obligacje, Gotówka).
  - Hour ticks (`%H:%M`) only up to a 12-hour tick step: plotly's `dtickrange` bounds are inclusive, so the old stop ending at one day also caught the daily ticks of "1T" and printed 00:00 under every day.
- **Verified in the browser** on demo data: "1T" from about 456 to 470 thousand zł with dates under the axis, the S&P 500 line inside the range; "Maks." from zero (light and dark mode).
- **Consequences:** a day's or a week's move is visible in every period; the axis no longer starts at zero on short periods, which the readable tick labels make clear.

### D-090 "Czy pobiłeś giełdę?" without the currency luck; a "Wynik w okresie" chart on Portfel
- **Date:** 2026-12-11 · **Status:** The answer, the amount and the chart line without currencies Superseded by D-166, and back since D-169, with the amounts of D-166; the chart under "Wartość portfela" and its own switch superseded by D-092 (one chart, one switch); bank accounts left out of the shadow by D-102
- **Context:** the tile compared the portfolio with the S&P 500 in PLN at NBP rates, so a portfolio of European stocks "beat the market" whenever the euro gained on the dollar. The user wants the tile to answer whether their investments grew more than the S&P 500, as if the same money had been put into the index in exactly the currency mix of their portfolio. They also want a full-size chart of the result in the period under "Wartość portfela", with the S&P 500 for comparison.
- **Decision:**
  - The shadow portfolio takes on the portfolio's currency mix: each day it grows by the index's own return in dollars (total return, `^SP500TR`) times the portfolio's currency return that day, `fx / value the day before`, where `fx` is the currency effect of positions and foreign cash (`attribution.daily_sources`, the same as "Wynik na walutach"). Deposits still buy the shadow at that day's close (`benchmark.compare(..., fx_daily=)`). The same currency moves hit both sides, so the gap is the choice of investments alone.
  - The tooltip gives the portfolio's return without currency moves and the index's return in dollars; "Tak" needs a gap above half a grosz (rounding noise).
  - The same shadow is the "S&P 500 dla porównania" line on the value chart and on the new result chart, so the tile and the lines always agree. With the page's filter the currency mix is the filtered part's (D-085).
  - "Wynik w okresie" chart (`charts.result_chart`): under "Wartość portfela", 300 px, the tile's series (value less start and flows), green wash above zero and red below as in the tile, a zero line, the y-axis fitted to the values with zero in sight, its own "S&P 500 dla porównania" switch (the shadow's value less its start and the same deposits). In 1D it shows the day every 5 minutes, without the switch.
  - "Porównanie" keeps the S&P 500 in PLN (D-086): its lines are TWR in PLN, currencies included on every line.
- **Verified in the browser** on demo data: "1T" and "Maks." with both switches, "1D", light and dark mode.
- **Consequences:** the tile can say "Nie" where it said "Tak" before (and back) for a portfolio held in other currencies than the dollar; the old PLN comparison is no longer shown on Portfel.

### D-091 1D: the currency tile at market rates; the S&P 500 every 5 minutes
- **Date:** 2026-12-11 · **Status:** Accepted (refines D-070, D-080 and D-090: the S&P 500 switches and the tile now work in 1D); the gap of 1D was from the close before in D-166 and D-168, and is from the start of the day again since D-169
- **Context:** in 1D the "Wynik na walutach" tile showed a gain while its chart ended at a loss: the amount was NBP today against NBP yesterday (fixed around noon), the chart the market rates since the start of the day, so a move of the dollar yesterday afternoon counted in one and not in the other. The user also wants the S&P 500 comparison in 1D.
- **Decision:**
  - In 1D the currency tile's amount and its per-currency badges come from the same 5-minute values as its chart: the foreign holdings at the market rate, from the start of the day (midnight, or the previous US close) to now (`Intraday.rows["fx_pln"]`). Other periods keep the NBP rates. The "Dzisiaj" breakdown (D-088) stays daily, on NBP rates.
  - The S&P 500 is followed with the holdings: `^GSPC` is the last of `live.live_symbols`, so the feed fetches its 5-minute bars and live quotes into `intraday_quotes`; `read_live` leaves it out, so it never values anything. Only when something else is followed. The price index, since Yahoo has no 5-minute bars of the total-return one; a day's dividends are negligible.
  - The day's shadow (`benchmark.compare_day`) starts with the portfolio's first 5-minute point, not with yesterday's close: that point already holds the rates and prices of the window start, and the gap from yesterday's NBP valuation to it is currency luck the comparison leaves out. It moves by the index's own return since the window start times the portfolio's currency return at market rates (`fx_part / first point`).
  - In 1D the "Czy pobiłeś giełdę?" tile shows that gap every 5 minutes (portfolio value − shadow value) instead of waiting for the US close; the tooltip gives today's return without currencies and the S&P 500's in dollars. Without the index's quotes it falls back to the daily comparison and its "czeka na zamknięcie".
  - Both "S&P 500 dla porównania" switches work in 1D: the value chart (`intraday_chart(reference=)`, the portfolio first in the legend) and the result chart, where the shadow's result is measured like the portfolio's (value − yesterday's close − the day's deposits).
- **Verified in the browser** on demo data: 1D with both switches, the currency tile equal to the end of its chart, both lines starting at the same point; light and dark mode.
- **Consequences:** one more symbol polled and streamed while something is followed; `intraday_quotes` holds the S&P 500 too.

### D-092 Portfel is the daily check: three questions, one chart, today's allocation
- **Date:** 2026-12-14 · **Status:** Accepted (supersedes the tile layout of D-081, the Portfel XIRR tile of D-083 and D-084, the two charts of D-090 and the S&P 500 switch above the value chart of D-085); the tile list amended by D-095, the form of "Alokacja dziś" by D-096; the result tiles and the chart's "Wynik" on the investments by D-103
- **Context:** the user mainly looks at Portfel over a day, a week or a month to see how the portfolio performs, whether it does better or worse than the S&P 500, and what share of the money is in what. The page felt chaotic: with no deposits in the period, "Wartość portfela" and "Wynik w okresie" are the same curve shifted, shown up to four times (two charts and two sparklines); the XIRR tile turned a day into an annual rate of thousands of percent (D-084); analysis (deposits, XIRR, composition history) sat next to the daily figures. Agreed in an interview (`/grill-me`).
- **Decision:**
  - **Role:** Portfel answers three questions only: how am I doing in the period, am I beating the S&P 500, what is my money in today. Analysis lives on Zwroty and Porównanie.
  - **Tiles, two rows of four places:** "Wartość portfela", "Dzisiaj", "Dzisiaj (model USA)" (D-094), "Wynik w okresie" (amount, TWR % as the delta); then "Czy pobiłeś giełdę?", "Wynik na walutach", "Zysk do wpłat". All keep their sparklines and "Pełny wykres".
    - "Roczny zwrot (XIRR)" leaves Portfel; XIRR stays on Zwroty, for periods of a year or more (D-022).
    - "Wpłacony kapitał" leaves Portfel; the amount paid in goes to the tooltip of "Zysk do wpłat".
    - In 1D "Wynik w okresie" and "Dzisiaj" show the same result (the period is that day); accepted, so the layout does not change with the period (D-060).
  - **One main chart, "Wynik w okresie", in zł** (the chart of D-090): a "Wynik | Wartość" control above it switches to the portfolio value (with deposits, the wealth view of "Maks."; in 1D the intraday chart of D-070). One "S&P 500 dla porównania" switch, off by default, draws the shadow portfolio of D-080/D-090 on either measure, so the chart and "Czy pobiłeś giełdę?" always agree. The hover adds the TWR % of the portfolio and of the shadow since the period start.
  - **"Alokacja dziś" at full width** with the "Podział" control (asset class, account, instrument, currency): the share bar and the table. It shows today and does not follow "Okres".
  - **The composition history** (stacked bars per day, week or month) moves to Zwroty, with its own "Podział" and Zwroty's period.
  - **Order:** header and controls ("Okres", "Filtr", "Po inflacji"), tiles, the main chart, "Alokacja dziś", "Bieżące pozycje", one below the other.
- **Consequences:** a shorter page with one curve per question. `docs/panels.md` changes for Portfel and Zwroty. Implemented before D-094: until then, and whenever no held ETF has a twin, the six tiles keep their order in places of four (4 + 2).

### D-093 Portfel opens on the last chosen period
- **Date:** 2026-12-14 · **Status:** Accepted
- **Context:** Portfel opened on "Maks.", while the user mostly looks at 1D, 1T or 1M. Within one browser session the choice is kept already.
- **Decision:** the period chosen on Portfel is saved as preference `period` in `config/settings.yaml` when it changes and is the default on the next start. Until a period has been chosen, and for an unknown value, it is "Maks." as before. Other pages keep their own defaults.
- **Consequences:** one more key in `settings.yaml`, written locally; nothing leaves the machine (R-015).

### D-094 "Dzisiaj (model USA)" tile: European ETFs moved by their US twins
- **Date:** 2026-12-14 · **Status:** Superseded by D-113 before it was built (a switch for the whole page instead of a ninth tile)
- **Context:** much of the user's portfolio is in ETFs listed in Europe (Xetra, London) on US or global indices. Their price stands still from the European close (17:30) while the US market moves until 22:00, and catches up at the next European open. So "Dzisiaj" jumps at 9:00 with yesterday's US move, although the money was made or lost during the US session. The real valuation must stay equal to xStation's (European prices); the user wants a modelled result next to it.
- **Decision:**
  - **Tile** "Dzisiaj (model USA)" right after "Dzisiaj", in the same form (percentage, amount badge, sparkline of the last month's results, "Pełny wykres" of every day). It is shown only while some held ETF has a twin.
  - **Twins:** an ETF listed on a European exchange whose name contains a known index gets the first US ETF on that index from a short list in code, e.g. S&P 500 → VOO, Nasdaq 100 → QQQ, MSCI World → URTH, FTSE All-World → VT, MSCI ACWI → ACWI. As with the asset class (D-040), `data/config/instruments.yaml` overrides it: `twin: SPY`, or `twin: none` for no twin. The tooltip lists held European ETFs without a twin.
  - **Model:** the same window as "Dzisiaj" (from midnight or by US sessions, D-067), the same holdings and the same values, except that each ETF with a twin changes by `value at the window's base × ((1 + twin's return since its last close before the window start) × (USD/PLN now / USD/PLN at the base) − 1)` instead of by its own price and currency. The twin's return includes its dividend on the ex-date, so a distributing twin's drop is not a loss. Percentage and amount are measured as in "Dzisiaj" (D-063); with "Po inflacji" and the page filter it behaves like "Dzisiaj".
  - **Quotes:** twins are Yahoo tickers fetched like the S&P 500 (D-080, D-091): daily history from the first day the ETF is held, 5-minute bars and live quotes with the holdings; they never value anything. Online automatically, offline only on an explicit request (D-031); only tickers are sent (R-009). Without a twin's quotes the ETF keeps its real price in the model and the tooltip says so.
  - The real valuation, every other tile and every chart stay unchanged.
- **Testing:** a hand-computed case: an ETF worth 10 000 zł at the base, its twin +1,0 % since its last close, USD/PLN +0,2 %: the model gives +120,20 zł for it, while "Dzisiaj" gives 0 zł for it before the European open.
- **Consequences:** a few more Yahoo tickers per update and in the live feed. On a US holiday with Europe open the model holds the ETF flat; on a European holiday with the US open it moves while the real price stands still.

### D-095 Portfel fills its second row: "Wpłacony kapitał" back, the annual rate from the first day
- **Date:** 2026-12-14 · **Status:** Accepted (amends the tile list of D-092); "Wpłacony kapitał" and "Zysk do wpłat" without bank accounts by D-102, "Rocznie od początku" by D-103; the first month of its curve left out by D-139
- **Context:** after D-092 the second row of tiles had two empty places (4 + 2). Seeing the page, the user asked to fill them for now, until the tiles can be chosen (I-003).
- **Decision:**
  - **Tiles, two rows of four:** "Wartość portfela", "Dzisiaj", "Wynik w okresie", "Czy pobiłeś giełdę?"; then "Wynik na walutach", "Wpłacony kapitał", "Zysk do wpłat", "Rocznie od początku".
  - **"Wpłacony kapitał"** returns as it was before D-092: deposits minus withdrawals, "+X w okresie" as the delta, its cumulative sparkline. The tooltip of "Zysk do wpłat" no longer repeats the amount.
  - **"Rocznie od początku"**: XIRR from the first day of the history (of the filtered part with "Filtr", in today's złoty with "Po inflacji") to today, the same number in every period, so a day or a month is never put on a yearly basis (the problem of D-084). The delta gives the other one, real or nominal. The sparkline shows that rate at the end of each step of the chosen period; in 1D the last month, day by day. The rate of the period itself stays on Zwroty (D-022). The label is short so it fits a tile at 1280 px; the tooltip says it is XIRR.
- **Testing:** the tile shows the same value for "1T" and "Maks."; the curve from the first day, seen from a later day, equals the whole curve cut at that day.
- **Consequences:** eight tiles. With "Dzisiaj (model USA)" (D-094) there will be nine; which tile gives way, or whether I-003 comes first, is decided with D-094. The rate's history is cached per data version; a live redraw solves one XIRR more.

### D-096 "Alokacja dziś": a thin bar over each part's figures
- **Date:** 2026-12-14 · **Status:** Accepted (amends the form of "Alokacja dziś" in D-092)
- **Context:** across the whole width (D-092) the tall segmented bar became a large block of one colour and the three-column shares table stretched over the page; the user found both ugly. The chart rules allow a tall segmented bar of at most 28 px, alone in a card; beside a list of figures they call for a thin bar without text.
- **Decision:**
  - A **thin segmented bar** (8 px, a 2 px gap between the parts, rounded, no text) across the width: the proportions at a glance. Hovering a part gives its name, amount and share.
  - Under it a **grid of the parts**, largest first and the folded "Inne" last: a swatch in the part's colour (the legend), the name, the share in large type and the amount in zł. Up to six parts in one row, more in two balanced rows; two columns on a narrow screen.
  - No shares table any more: the grid gives every figure it had. The "Podział" control and the colours (they follow the part, D-092) stay.
  - Built as `components.allocation`, plain HTML in the light or dark tokens; the Plotly `segmented_bar` is removed.
- **Consequences:** a shorter section that fills the width evenly. The tooltip of the section explains the asset classes, as the table header did.

### D-097 "1T" and "1M" every hour: hourly bars, each day anchored to its valuation
- **Date:** 2026-12-14 · **Status:** Accepted (extends D-070 to several days; amends its "kept 10 days")
- **Context:** the user found the 1T charts very angular (eight daily points) and 1M a bit coarse, while 1D (every 5 minutes) looks good and 3M is fine. Chosen in a short interview: hourly bars from Yahoo, weekends hidden on the axis, and not only the main chart but the tiles and Zwroty too.
- **Decision:**
  - **Data:** Yahoo's 1-hour bars (`interval="1h"`, 40 days back, pre- and post-market) for the held tickers, their currencies' FX pairs and the S&P 500, stored in `intraday_quotes` at each bar's end (`market.intraday.bar_ends`: the next bar's start, at most an hour later, never after now). They never replace a 5-minute row (`INSERT OR IGNORE`). Retention: 40 days; rows older than 10 days only on the full and half hour (`:00`, `:30`), so a 1M read stays small. Migration 0010's comment ("kept for the last 10 days") is history; this entry rules.
  - **Fetching:** online, the live feed (D-069) fetches the hourly bars when it starts and every 6 hours, next to the 5-minute ones. Offline, nothing is fetched on its own: 1T and 1M on Portfel offer "Pobierz notowania godzinowe", an explicit request (D-031). Without the bars the charts stay daily, with a caption that says why.
  - **Valuation** (`portfolio.intraday.span_values`, pure): every hour from the midnight after the period's base day to now, plus both ends. Each moment belongs to a day (midnight closes the day before it, `moment_days`), whose holdings apply. Each holding (account, kind, symbol, currency) is anchored at its last day in the period: `value(t) = daily value of t's day × (price_anchor / price_day) × P(t) / P(anchor end) × (rate_anchor / rate_day) × R(t) / R(anchor end)`, with P and R the market quotes. So the curve is continuous over midnight, ends at the last day's daily valuation (the tiles' figures) and in between moves with the market. A holding without quotes keeps its daily values. Each moment's price and currency moves (`px_move`, `fx_move`) hold the other factor at the anchor's level; their remainder is "other".
  - **Pinned start:** market prices and rates differ from the closes and NBP rates of the daily valuation by a few tenths of a percent (on the demo −0,7 % at the start of 1T, mostly USD/PLN at the market rate against NBP's). `portfolio.intraday.pinned` adds a correction that fades out linearly over the period, so the curve starts at the base close's value and ends at the tiles' figure. Rejected: starting at the market value as in 1D, where the first point may differ from the dashed previous close; over a week or a month that gap would read as a result.
  - **Flows:** a day's deposits and withdrawals enter at its first moment (`moment_flows`); the TWR over moments (`moment_index`) is pinned to the period's TWR at the end.
  - **Charts:** a series of moments with steps of half an hour or more (`charts.is_hourly`) gets dates on the axis, the hour in the hover and no weekends (Plotly `rangebreaks` from Saturday to Monday). The weekend points are left out (`charts._weekdays`), or the line would break at the hidden gap.
  - **Portfel, 1T and 1M:** the main chart ("Wynik" and "Wartość"), the tiles' sparklines (every 2 hours in 1T, 6 in 1M) and the period in their "Pełny wykres". "Wynik na walutach" keeps its figure at NBP rates (D-059); its chart is the hourly currency part pinned to that figure. "Czy pobiłeś giełdę?" and the S&P 500 line: the shadow portfolio (D-090) on the hourly market values with the market rates' steps; the drawn shadow gets the portfolio's pin correction, so the drawn gap is the market gap.
  - **Zwroty, 1T and 1M:** TWR of the portfolio and of each account, the drawdown chart and tiles (with hours), and the price / currency split every hour, each part pinned to its figure above it (NBP rates), with a caption that says so.
  - **Per redraw:** quotes before the current hour are cached per `market.intraday.version` (row count and newest moment), the current hour is read fresh. Measured on the demo: about 35 ms (1T) and 50 ms (1M) per live redraw.
- **Testing:** a hand-computed span over a holding and its cash: continuous over midnight, the last point equal to the daily valuation, the rate scaled to NBP's at the end; deposits alone give no return; an hourly bar never replaces a 5-minute one.
- **Consequences:** one more Yahoo request per ticker every 6 hours online; still only tickers (R-009). 3M and longer stay daily. Porównanie keeps daily points in 1T and 1M.

### D-098 "Co by było, gdyby…" page: answers to questions in four sections (R-018)
- **Date:** 2026-12-14 · **Status:** Accepted; the data sources of D-099 settled by D-104; built as described in D-105
- **Context:** the user wants a page that answers interesting questions about the portfolio, e.g. how much they would have gained or lost by investing only in the S&P 500, only in treasury bonds, or only in deposits and savings accounts. Agreed in an interview (`/grill-me`). All four groups of questions are built in one step, at the user's choice.
- **Decision:**
  - **Where:** a new page "Co by było, gdyby…" in the Analiza group, after Porównanie.
  - **The investments only:** every answer on the page is about the investments of D-102 (the portfolio without the accounts of kind `bank`), like the result tiles of Portfel (D-103). Bank cash is in no section; why is in D-099.
  - **Controls for the whole page, in one row:**
    - "Okres": 1M, 3M, YTD, 1R, 3L, Maks.; "Maks." by default, because the questions read "since I started". No 1D or 1T: deposits and bonds move monthly. In a shorter period every alternative starts with the value on the period's first day (as D-080), and the period picks the sales and purchases of section B.
    - "Podatki": "Rzeczywistość" (default) or "Na rękę" (D-100). It applies to section A and the IKE/IKZE card; sections B and D are before capital-gains tax, like the rest of the app.
    - "Po inflacji": every amount in today's złoty, as on Portfel (D-058, D-025); disabled with an explanation without CPI.
  - **Layout:** sections one below the other.
    - A "Gdybym zrobił inaczej": the main chart and a ranking table (D-099).
    - B "Moje decyzje", C "Koszty i podatki", D "Ciekawostki": grids of answer cards (D-101). A card holds the question, the answer in large type, one sentence of explanation and the method in its tooltip. Details (a table, a short list) open under the card.
    - The answer card is a new building block in `ui/components.py`, with a test in `tests/test_ui_layer.py` (ui-guidelines §3).
  - **Not live:** the page is computed on the last daily valuation, cached per data version; it is not redrawn by live quotes. `docs/panels.md` gets its section.
- **Not in scope:** bank cash in the scenarios (D-099), scenarios in dollars or euro, "everything on the first day", an estimate of the 0,5 % XTB currency conversion cost, the PIT relief for IKZE deposits.
- **Consequences:** a large step: a new page, a tax module (D-100), new market data (D-099) and the commission columns of the XTB export (D-101).

### D-099 Section A: the same money in other investments
- **Date:** 2026-12-14 · **Status:** Accepted (R-018); the sources of MSCI World, WIG, gold and deposit rates are checked first (Q-009); the series of MSCI World, the Polish market and gold, and the deposits line, amended by D-104; the start on the first day of the history refined by D-126; a third measure of the chart, "Zwrot %", added by D-141; the difference to "Czy pobiłeś giełdę?" in currencies was gone with D-166 and is back since D-168
- **Context:** the questions "how much would I have if I had invested only in X". The model of "Czy pobiłeś giełdę?" (D-080) already answers this for the S&P 500.
- **Decision:**
  - **Model:** one shadow portfolio per alternative, as in D-080. On the period's first day it holds the alternative worth the portfolio's value; every later deposit buys it on its day, every withdrawal sells it. The answer is its value today and the difference to the portfolio.
  - **Which money: the investments of D-102** (`slicing.without_accounts`): the XTB accounts, their cash included, and the treasury bonds. Bank accounts are left out of the flows and of the "Twój portfel" line, and unlike the S&P 500 line on Portfel (D-102) no shadow holds the bank balances.
    - Why, for this page: the user first wanted the bank account as the most conservative alternative. But every change of a bank balance is a flow (D-027), so interest on a savings account counts as a deposit and the bank's own return would be 0 %: "Lokaty" would beat a savings account paying the same rate. Telling interest from a salary would need the user to enter it, which they do not want.
  - **Currency:** in PLN at NBP mid rates, the currency move included: what the user would really have had. This differs from "Czy pobiłeś giełdę?" (D-090, on the investments since D-102), which takes the currency out and answers another question. The tooltip gives the part of the result that came from the exchange rate.
  - **Eight lines** (the palette's size). Each keeps its colour; "Twój portfel" is series colour 1 and the S&P 500 colour 2, as on Portfel and Porównanie (D-086).
    - **Twój portfel:** the portfolio without bank accounts.
    - **S&P 500:** `^SP500TR` (D-080), dividends reinvested gross.
    - **MSCI World:** a total-return series from Yahoo (an accumulating ETF or a total-return index); the ticker is chosen after checking (Q-009).
    - **WIG:** the Polish market with dividends, from Yahoo. If no reliable series exists on Yahoo or at NBP, the line is dropped rather than a new data provider added (Q-009).
    - **Złoto:** the NBP gold price in PLN (the source of the FX rates), from 2013 (Q-009).
    - **Obligacje skarbowe:** the type is picked in a control above the chart, EDO by default; any type with shipped series.
    - **Lokaty:** the average NBP (MIR) rate on new household deposits, month by month (Q-009). Shipped in `resources/` like the bond rates, refreshed with each release, overridable in YAML. Interest capitalised monthly, 19 % tax on every interest payment, withdrawals without a penalty (as from a savings account).
    - **Skarpeta:** 0 %: the net deposits.
  - **Bond rules** (valued as D-026):
    - each deposit buys the series on sale in its month, in fractions of a bond (a real purchase is in whole 100 zł bonds; the difference is the interest on less than 100 zł);
    - a withdrawal redeems the oldest lots early (FIFO), with the fee and tax of D-026;
    - coupons and redemptions at maturity, net of tax, buy the current series of the same type at 100 zł at once (the swap price of 99,90 zł is ignored, as in D-026);
    - before the first series in the data (01.2019; ROR and DOR from 06.2022, TOS from 08.2022) the line starts in the first month with data, with the portfolio's value that day, and a note says from when;
    - rates of future periods as D-026: official, otherwise "wyliczona" or "tylko marża".
  - **Below zero:** a withdrawal larger than the shadow's value sells all of it and leaves the rest as a debt at 0 %; later deposits repay the debt first. The line may go below zero; a note under the chart explains it ("brakowałoby Ci X zł do tej wypłaty"). The difference to the portfolio stays exact.
  - **Chart:** "Wynik" by default: value less the start and the net flows. The flows are the same for every line, so "Skarpeta" is the zero line (below it with "Po inflacji": the inflation loss). A "Wynik | Wartość" control as on Portfel (D-092). All eight lines are shown; a click on the legend hides one.
  - **Ranking table:** one row per line with a dot in its colour: value at the end of the period, result, difference to the portfolio, annual rate (XIRR) of the period. A line without data stays with "–" and the reason.
  - **Taxes:** "Rzeczywistość" and "Na rękę" as D-100.
  - **Network:** the new tickers and the gold price are fetched in `market.update` from the portfolio's first day, like `^SP500TR`: automatically only online, on an explicit request offline (D-031). Only tickers and dates leave the machine (R-009).
- **Testing:** hand-computed cases:
  - a shadow that goes into debt and repays it;
  - one bond deposit equal to an official interest table;
  - a deposit month with the 19 % tax;
  - "Skarpeta" equal to the net deposits;
  - the result of "Twój portfel" equal to Portfel's "Wynik w okresie" for the same period (both on the investments, D-103).
- **Consequences:** more Yahoo tickers per update, one more NBP endpoint (gold), one more shipped resource (deposit rates).

### D-100 Taxes "Na rękę": an estimate of PIT-38 and the IKE/IKZE rules
- **Date:** 2026-12-14 · **Status:** Accepted (R-018); the tax year of a sale superseded by D-110
- **Context:** the app values everything before the capital-gains tax the investor pays in PIT-38, but after the tax withheld at source (dividends D-024, bond coupons and redemptions D-026). The user wants the comparisons of D-099 both ways, behind a switch.
- **Decision:**
  - **"Rzeczywistość"** (default): as the app values today. Tax withheld at source counts: 19 % on deposit interest, the fee and tax of an early bond redemption. No tax on realised or unrealised capital gains, on any line.
  - **"Na rękę":** every line, the portfolio included, as if everything were sold today.
    - Regular accounts: 19 % of the net gain, gains and losses netted as in one PIT-38; losses from earlier years are not deducted.
    - Cost and revenue in PLN at the NBP mid rate of the last business day before the trade day (D-1); commissions are part of the cost.
    - IKE: no tax. IKZE: 10 % of the whole value (a withdrawal after age 65); an earlier return, taxed at the scale, is not modelled.
    - Gold: no tax 6 months after the end of the month of purchase, as a sale of physical gold.
    - Bonds: the early-redemption payout, after the fee and tax. Deposits and "Skarpeta": nothing more.
  - **Tax wrapper in the alternatives:** shadows are computed per account and summed, so money paid into an IKE is untaxed in every alternative too.
  - **Module** `portfolio/tax.py`, pure functions: the cost of each XTB lot (one position, D-016, D-048, D-079), realised gains per tax year, the tax of a sale today. Used by "Na rękę", the costs card and the IKE/IKZE card (D-101).
  - Labelled as an estimate, not tax advice (as D-024): the trade day, not the settlement day, sets the D-1 rate.
- **Testing:** hand-computed cases: a USD purchase and sale with D-1 rates; a gain and a loss netted on one account and across two; an IKZE worth 50 000 zł giving 45 000 zł; gold sold before and after the 6 months.
- **Consequences:** the commissions are read from the export (D-101).

### D-101 Sections B, C and D: decisions, costs and curiosities
- **Date:** 2026-12-14 · **Status:** Accepted (R-018); the average deposit of a history shorter than a year refined by D-129
- **Decision:**
  - **B "Moje decyzje":**
    - **"Gdybym niczego nie sprzedawał"**: every sale in the period, full or partial (D-079); a technical close for a split is not a sale (D-051). The quantity sold is valued today at price and NBP rate, plus the dividends it would have received: Yahoo dividends from the market cache × quantity, at the withholding rate seen on that instrument's own dividends (gross when there are none). That is set against the sale proceeds in PLN grown by the portfolio's TWR from the sale day, so a sale is not blamed for a rising market. The card gives the sum; a table of sales opens under it.
    - **"Najlepszy i najgorszy zakup"**: one purchase is one XTB position (orders filled in parts are one, D-048), bought in the period. Its result runs to today or to its sale: value or proceeds less cost, in PLN with the currency. Ranked in zł, the percentage beside. Without dividends, which cannot be reliably assigned to a lot; the card says so. The best and worst few open under the card.
    - **"Czy wyczucie czasu wpłat Ci pomogło?"**: the same investments (the TWR of the investments, D-102) with the period's deposits spread into equal amounts on the 1st of each of its months; withdrawals stay on their days; below zero as in D-099. The answer is the difference to the real result.
  - **C "Koszty i podatki":**
    - **"Ile oddałem w podatkach i opłatach?"**: what was withheld and is in the data:
      - withholding tax on dividends;
      - the tax on XTB free-funds interest (`Free funds interest tax`);
      - bond tax and early-redemption fees;
      - the SEC fee;
      - commissions, from the `Commission` and `Open Commission` columns, which the schema lists but the parser does not read yet.

      Plus the PIT-38 estimate on realised gains per tax year (D-100), marked as an estimate. Split by kind and by year. Not counted: the Polish top-up on dividends (19 % − withholding), the 0,5 % currency conversion.
    - **"Ile zaoszczędziłem dzięki IKE/IKZE?"**: the tax not paid because the money was on IKE/IKZE: 19 % of realised gains and the dividend top-up on those accounts; with "Na rękę" also of unrealised gains, less the 10 % IKZE tax at withdrawal. Without the PIT relief for IKZE deposits, which is outside the portfolio and would need the user's income. This card counts the avoided dividend top-up, although the costs card does not count the one paid: they answer different questions.
  - **D "Ciekawostki":**
    - **"Ile średnio zarabiam?"**: the result of the period per calendar day and per month.
    - **"Ile jest dziś warte moje pierwsze 1 000 zł?"**: 1 000 zł × (1 + TWR of the period).
    - **"Najlepszy i najgorszy dzień i miesiąc"**: the day's result in zł and its TWR; months from the monthly grid (D-022); the longest run of days with a positive result.
    - **"Ile zjadła inflacja?"**: the nominal result less the result in today's złoty (D-025), whatever the switch.
    - **"Kiedy dojdę do X zł?"**: a projection, the only card about the future.
      - Target: a value of the investments, the next round amount (the next 100 000 zł) by default.
      - Assumptions: the monthly deposit is the average net deposit into the investments over the last 12 months ("Wpłacony kapitał", D-102); the annual return is XIRR from their first deposit ("Rocznie od początku", D-095, on the investments by D-103), the real one with "Po inflacji".
      - The target and both assumptions can be changed under the card and are saved locally in `config/settings.yaml`.
      - The answer is a month and how far away it is, described as arithmetic on assumptions, not advice.
- **Testing:** hand-computed cases: a sale against the TWR-grown proceeds; a partial sale; equal monthly installments against two real deposits; the PIT-38 year total; the projection's month for a fixed rate and deposit.
- **Consequences:** `PARSER_VERSION` goes up for the commission columns; new preference keys for the target.

### D-102 The money put in means the investments: bank accounts out of "Wpłacony kapitał", "Zysk do wpłat" and the S&P 500 comparison
- **Date:** 2026-12-14 · **Status:** Accepted (amends D-095 and D-090; the flows of D-027 stay as they are); the other result tiles follow by D-103
- **Context:** in 1T "Wpłacony kapitał" showed "−500 zł w okresie" with nothing taken out of XTB: a bank balance had fallen (spending), and every change of a bank balance is an external flow (D-027). The user: buying something is not a change of the investments; the money put in should mean stocks, ETFs and bonds, not the bank. Chosen in a short interview: deposits into the investments (XTB accounts with their cash, bond purchases less coupons and redemptions), and the S&P 500 comparison without bank accounts too.
- **Decision:**
  - **Investments** = the portfolio without the accounts of kind `bank` (`slicing.without_accounts`: their rows, flows and income left out). Bank cash flows equal its balance changes, so the investments keep their own deposits, value and result. With the page's filter on, the same is taken from the filtered part.
  - **"Wpłacony kapitał"**: deposits minus withdrawals of the investments: XTB deposits, withdrawals and sub-account transfers (D-043), bond purchases less the coupons and redemptions paid out (D-026). A transfer from XTB to a bank is a withdrawal. "w okresie", the sparkline and "Pełny wykres" follow.
  - **"Zysk do wpłat"**: `(value of the investments − their deposits) / their deposits` (`underwater`, D-049), daily, every 5 minutes in 1D and every hour in 1T and 1M. Bank cash is neither a deposit nor a profit.
  - **"Czy pobiłeś giełdę?"** and the "S&P 500 dla porównania" line: the shadow is built on the investments only (value, flows, currency effect `daily_sources` of the investments; in 1D and every hour their 5-minute and hourly rows), so a salary or spending neither buys nor sells the index. The shadow holds the same bank balances as the portfolio: the line drawn is the shadow plus the bank value, so it compares with the whole portfolio on both "Wynik" and "Wartość", and the gap is the investments' alone. With only bank accounts in the filter the tile shows "–" and "brak inwestycji".
  - Unchanged: "Wartość portfela", "Wynik w okresie" and its TWR, "Dzisiaj", "Wynik na walutach" and "Rocznie od początku" stay on the whole portfolio, bank accounts included; Zwroty is unchanged.
- **Testing:** a bank balance falling by 500 zł is a flow of the whole portfolio and not of the investments, the investments plus the bank give the whole value, and both earn the same; Portfel with such a bank account shows the deposits without it in 1D, 1T and Maks.
- **Consequences:** one more `daily_sources` per redraw of the headline when bank accounts exist (~17 ms on the demo). Bank interest is still not a return (D-027). "Rocznie od początku" keeps the bank accounts, whose balance changes act as deposits earning nothing; whether it should follow is open.

### D-103 Portfel's result tiles are the investments'; the value and the allocation keep the bank cash
- **Date:** 2026-12-14 · **Status:** Accepted (extends D-102 to the other tiles; amends D-095 and D-092)
- **Context:** after D-102 "Rocznie od początku" still counted the bank accounts, whose balance changes act as deposits earning nothing and pull the rate down. The user: every tile should be about the investments, while "Wartość portfela" and "Alokacja dziś" keep the cash at banks.
- **Decision:**
  - **Investments** (D-102: the portfolio without the accounts of kind `bank`) for "Dzisiaj" (with its breakdown by source), "Wynik w okresie" (amount and TWR), "Czy pobiłeś giełdę?", "Wynik na walutach", "Wpłacony kapitał", "Zysk do wpłat" and "Rocznie od początku" (XIRR from the first deposit into them). Their sparklines, "Pełny wykres" and its "1D" follow, in 1D every 5 minutes and in 1T and 1M every hour from the rows of the investments.
  - **The whole portfolio, bank cash included:** "Wartość portfela" (its value, the change in the period and the sparkline) and "Alokacja dziś".
  - **Main chart:** "Wynik" is the investments' result, with the S&P 500 shadow's result; "Wartość" is the whole value, the shadow drawn with the same bank balances (D-102). The hover's return in % is the investments' TWR on both.
  - With nothing but bank accounts, the whole portfolio stands in for the investments, and "Czy pobiłeś giełdę?" says "brak inwestycji".
  - The tooltips say which tiles leave the banks out. Zwroty, Porównanie and the other pages are unchanged.
- **Testing:** with a bank balance that fell by 500 zł, Portfel shows the value with the bank, the deposits without it and the annual rate of the investments, which differs from the rate with the bank.
- **Consequences:** the page computes the valuation of the investments once per redraw instead of the whole portfolio's for the result tiles, so the cost is about the same as after D-102. On a portfolio with a foreign-currency bank account, "Wartość portfela" moves with that currency while "Wynik na walutach" no longer shows it.

### D-104 Section A's series after checking the sources: IWDA for MSCI World, WIG20TR for the Polish market, deposits later
- **Date:** 2026-12-14 · **Status:** Accepted (amends the lines of D-099; resolves Q-009 (b) to (d))
- **Context:** D-099 left the MSCI World, WIG, gold and deposit series to be checked (Q-009). Checked on 2026-12-14; the findings are under *Integrations research*.
- **Decision:**
  - **MSCI World:** `IWDA.L`, the accumulating iShares Core MSCI World UCITS ETF, in USD on London, from 2009-09-25, converted at NBP USD rates like `^SP500TR`. Yahoo's MSCI indices are price indices (`^990100-USD-STRD`, no dividends), and its net and gross return variants have one day of history.
  - **Polish market:** "WIG20TR" instead of "WIG": `ETFBW20TR.WA`, the Beta ETF WIG20TR certificates in PLN, dividends reinvested, from 2019-01-07. Yahoo has no history of WIG (`WIG.WA` has two rows). Before the first quote the line starts at it, with the portfolio's value that day and a note, as the bonds do (D-099).
  - **Gold:** the NBP API `api.nbp.pl/api/cenyzlota/{start}/{end}/?format=json`, the price of 1 g of gold in PLN, from 2013-01-02, at most 367 days per request; fetched in `market/nbp.py` next to the FX rates.
  - **"Lokaty" later:** NBP publishes the MIR statistics (xlsx from 01.2005) only on nbp.pl, which gives automated clients an empty page or an access error (curl, the in-app browser and a fetch from another network); api.nbp.pl does not carry them. The page is built without the line. It returns when the user downloads the file by hand and its layout is checked. The NBP reference rate less a margin was not taken: an assumed margin, not a market average.
  - Section A has seven lines: Twój portfel, S&P 500, MSCI World, WIG20TR, Złoto, Obligacje skarbowe, Skarpeta.
- **Consequences:** `^SP500TR` is a gross index, while `IWDA.L` and `ETFBW20TR.WA` are funds after their costs, so the S&P 500 line is favoured by a few tenths of a percent a year; each line's tooltip names its series. In "Na rękę" MSCI World and WIG20TR are taxed like any ETF (D-100).

### D-105 "Co by było, gdyby…" as built: the details D-098 to D-104 left open
- **Date:** 2026-12-14 · **Status:** Accepted (implements R-018 with D-098 to D-104)
- **Context:** building the page raised questions the interview did not settle. Decided while implementing; each is an estimate the page explains in its tooltips.
- **Decision:**
  - **Data:**
    - The page works on the daily valuation without live quotes (`load_valuation(live=False)`), cached per data version; nothing on it moves with live prices.
    - Commissions: the parser reads `Commission` (closed positions) and `Open Commission` (open positions) into `positions.commission` (migration 0011, `PARSER_VERSION` 19, `MODEL_VERSION` 10). Stored as a positive amount (`abs`), as the sign in the export is unconfirmed; an empty cell stays NULL (unknown).
    - Gold is stored as the price series `XAU.NBP` in `prices` (PLN per gram), fetched by `market/nbp.py` (`update_gold`, its own `fetch_log` source) from the portfolio's first day; MSCI World and WIG20TR are fetched with the S&P 500.
  - **Section A:**
    - A line whose series starts after the period's start begins on its first quote with the investments' value that day; its "Wynik" uses the same start value and flows as every other line, so it leaves the portfolio's curve there. The ranking notes "od dd.mm.yyyy" and a caption says why.
    - A shadow's cost for tax is the złoty put in, not a D-1 conversion: it bought the alternative with złoty.
    - The bond line buys the series of the deposit's month. After the last series in the shipped data it buys that last series; before the first, the line starts with it.
    - "Na rękę": the chart stays before tax; the table's end values are after selling everything today, with the tax in its own column. Sales made during the period to pay withdrawals are not taxed in the shadows (an estimate of what is left today, not a replay of past tax returns).
    - Gold sold within 6 months of the end of its purchase month is taxed at 12 %, the first rate of the scale, as an estimate (the scale depends on the user's other income).
    - XIRR is shown only for periods of at least a year ("okres krótszy niż rok"). The currency part is shown for the portfolio (`attribution.fx_pnl`) and the two dollar lines; for the lines in złoty it is empty.
  - **Sections B to D:**
    - A sale is any closed position in the period except the technical close of a split (close price equals open price and the sale value equals the purchase value or is missing). Its shares' dividends since the sale come from Yahoo, after the withholding rate the user's own dividends from that company carried.
    - One purchase is one XTB position (the part before "/" in the position ID), so an order filled in parts and a partly sold position count once.
    - PIT-38 estimate: netted over the whole tax year on the regular accounts; a period that cuts a year in two takes that year's tax in proportion to its own gain (none for a loss, at most the whole year's tax).
    - With "Po inflacji", costs and purchase costs are each moved to today's złoty from their own day.
    - "Kiedy dojdę do X zł?": `goal_target`, `goal_monthly` and `goal_rate` in `config/settings.yaml`; empty means worked out from the data: the next full 100 000 zł, the average net deposit of the last 12 months, and the XIRR since the first deposit (real with "Po inflacji"). Monthly compounding; "nie w tym stuleciu" past 100 years.
  - **Layout:** the details of the answer cards (tables, the goal fields) open in full-width expanders under each row of cards, named after their card; a table in a third of the page was too narrow to read.
- **Testing:** hand-computed cases in `tests/test_scenarios.py` (debt and repayment, late start, the currency part, netting, FIFO, IKZE, gold, D-1 rates with the commission, bond coupons and early redemption, a tax year cut by the period) and `tests/test_insights.py`; the page renders every period and tax mode, its "Twój portfel" result equals the investments' result and the sock's is zero (below zero after inflation).
- **Consequences:** the 12 % gold rate and the untaxed past sales make "Na rękę" an estimate, said so in its tooltip. A user whose IWDA, WIG20TR or gold series is missing sees "brak notowań" until the market data is updated.

### D-106 A section A line that starts late because of missing quotes says so
- **Date:** 2026-12-14 · **Status:** Accepted (amends D-099 and D-105)
- **Context:** the MSCI World line can start long after the portfolio with the note "pierwszego notowania", though IWDA is listed since 2009. That happens when the local cache holds IWDA.L only from about its first purchase: the market update fetched a held ticker from its first trade, and the earlier history (D-104) comes only with the next update, which offline is on request (D-031). The demo showed it (prices from 28.10.2024, a week before its first IWDA purchase, while the portfolio starts in January 2024).
- **Decision:**
  - `scenarios.LISTED` holds each series' first day at its source: `^SP500TR` 04.01.1988, `IWDA.L` 25.09.2009, `ETFBW20TR.WA` 07.01.2019, NBP gold 02.01.2013.
  - A line whose first local quote is more than 7 days after the later of the period's start and that day lacks older quotes (`Shadow.history_missing`). The ranking notes "od dd.mm.yyyy (brak starszych)" and a caption sends the user to "Dane rynkowe". A line that starts late because its series does starts with the note of D-099.
  - The line still starts on its first local quote, as before.
- **Testing:** a fund listed in 2009 whose prices begin twelve days into the period lacks history; the same prices with the listing on that day start later; a first quote within a week of the start is no gap.

### D-107 The UI may listen on the home network, on request
- **Date:** 2026-12-14 · **Status:** Accepted (amends the "binds to `localhost` only" point of D-011)
- **Context:** the user wants the app running all the time on another computer at home and opened from a browser on their PC, with no tunnel and no console. It must not be reachable from the internet. Anyone on the home network seeing it is acceptable to them; a password or firewall rules to maintain is not wanted.
- **Decision:**
  - `fa ui --address <addr>` passes the address to Streamlit's `server.address`. The default stays `localhost`, in `.streamlit/config.toml` and on the command line, so nothing changes unless the user asks.
  - For the home network the address is `0.0.0.0`: every IPv4 interface, localhost included. Not `::`, because on IPv6 a device at home can have a global address, and whether the router blocks it is the router's business.
  - Any address other than `localhost`, `127.0.0.1` or `::1` prints a warning: other devices on the network can open the UI, without a password.
  - The app gets no login, TLS or firewall of its own. Keeping it off the internet is the router's job: no port forwarding and no DMZ pointing at that computer. Streamlit does not open ports through UPnP.
- **Consequences:**
  - Anyone who knows the Wi-Fi password can open the app and see the data; a separate guest network keeps visitors out.
  - Traffic on the home network is plain HTTP.
  - `fa demo` keeps listening on localhost only.

### D-108 A headless `fa ui` becomes Streamlit
- **Date:** 2026-12-15 · **Status:** Accepted
- **Context:** `fa ui` applies the migrations and, after any, syncs the files, which loads pandas, openpyxl and the parsers. It then started Streamlit as a child process and waited for it, keeping everything it had loaded (about 130 MB) for as long as the UI ran, though it never used any of it again. On a small computer that runs the UI all the time (D-107), that is a large share of the memory. Its own lines also reached a log after Streamlit's, because Python buffers its output when it is not a console.
- **Decision:**
  - With `--no-open` on POSIX (Linux, macOS), `fa ui` replaces itself with Streamlit (`os.execve`): the same process ID, so a service manager keeps tracking it, and the app folder as the working directory, as before.
  - Opening a browser needs fa's timer after Streamlit starts, and Windows has no real exec (its `os.exec*` starts a new process and ends the old one, so a console sees the command end). Both keep Streamlit as a child process, as before.
  - `fa ui` flushes its output before Streamlit starts.
- **Consequences:** a headless UI is one Python process, not two, and a stop signal reaches Streamlit directly. `fa demo --no-open` behaves the same.
- **Testing:** with exec possible and `--no-open`, the command goes to `os.execve` with the app folder as the working directory, after the warning is printed; with a browser to open, Streamlit stays a child and the timer is set.

### D-109 "Optymalizacja podatkowa" page: what to sell before the year ends (R-019)
- **Date:** 2026-12-16 · **Status:** Accepted (R-019); selling chosen positions only whole superseded by D-112
- **Context:** D-100 estimates PIT-38 but does not say what to do about it. At the end of a year a loss on paper can lower the tax on gains already taken, and a loss from five years ago is lost unless gains use it. The user chose: both ways of selling behind a switch, losses of earlier years worked out from the data with a manual correction, a field for other brokers, and a proposal that can be changed.
- **Decision:**
  - **Where:** a new page in the Analiza group, after "Co by było, gdyby…". Regular accounts only: a loss on IKE or IKZE is worth nothing in PIT-38.
  - **The year's result:** the net gain of the sales that settle in the year (D-110) plus the typed-in result at other brokers. Losses of the five years before it reduce a positive result, the oldest first.
  - **What to look for:**
    - tax is due: losing positions until the taxable gain is gone;
    - no tax is due and the oldest loss expires this year: winning positions up to that loss (this year's own loss is covered first), never above;
    - otherwise nothing: a loss of this year waits for the next five.
  - **Which ones:** the highest loss per złoty sold first; when that one would close the gap, the cheapest one that closes it; a pick made needless by a later one is dropped. So as little as possible is sold.
  - **Two ways to sell:** "Wskazane pozycje" (default): whole positions, as XTB's mobile app has allowed since 29.05.2026. "Od najstarszej (FIFO)": per instrument and account, up to the oldest shares after which the summed loss is largest, or sooner when it is enough.
  - **The cost of buying back:** two currency conversions of 0,5 % when the account's currency is not the instrument's. A sale that saves less than that is not proposed (a loss under about 5,3 % of the value).
  - **Losses of earlier years:** worked out from the imported sales, assuming every later gain was reduced by the oldest loss as far as possible. Each of the five years can be corrected. The corrections and the result at other brokers are saved per tax year in `settings.yaml` (`tax_losses`, `tax_other`), so nothing typed for one year carries over to the next.
  - **The page says** that a sale followed by a repurchase mostly postpones the tax, that XTB's way around FIFO rests on its own tax advice (Q-010), and that this is an estimate, not tax advice.
  - **Not live:** live prices are read, but the page redraws only on a click, so the proposal does not change while it is being read.
  - **Module** `portfolio/tax_plan.py`, pure functions on top of `tax.lot_gains`.
- **Not in scope:** the 50 % a year limit on a loss (a loss up to 5 mln zł may be deducted at once), the solidarity levy, treasury bonds (taxed at source), cryptocurrencies, XTB's 0,2 % commission above 100 000 EUR of monthly turnover, the PIT relief for IKZE, the new OKI accounts (from 1.01.2027), a reminder on Portfel.
- **Testing:** hand-computed cases in `tests/test_tax_plan.py` (10 000 zł of gains with losses of 2 000 and 3 000 zł: tax from 1 900 to 950 zł; a loss not worth its conversion; FIFO over an older gain; an expiring loss not exceeded; a market past its last day) and page tests in `tests/test_analysis_pages.py`.

### D-110 A sale belongs to the tax year in which it settles
- **Date:** 2026-12-16 · **Status:** Accepted (changes the tax year of D-100)
- **Context:** the income from selling shares arises when their ownership passes to the buyer (art. 17 ust. 1ab of the PIT act), so at settlement, not on the trade day. D-100 took the trade day for both the year and the exchange rate. For a page that gives a last day to sell, the year must be right.
- **Decision:**
  - `market/settlement.py`, rules only, no network: T+1 in the US (since 28.05.2024), T+2 in Warsaw, London and Germany, and T+1 there from 11.10.2027. Each market settles on its own days: KDPW not on 31 December; London and the euro system do. An unknown suffix counts as a euro market.
  - The last sessions of 2026: Warsaw 28.12, London and Germany 29.12, USA 30.12.
  - `tax.lot_gains` gets `tax_year`, and `realised_by_year` groups by it, so "Co by było, gdyby…" shows the same years.
  - The exchange rate stays at D-1 of the trade day (D-100): the difference is one or two days of the NBP rate.
- **Sources (checked 2026-12-16):** the KDPW_CCP settlement calendar lists 31 December 2026 as a day without settlement; a tax calendar for investors gives the same four dates.
- **Consequences:** a sale in the last days of December moves to the next year's PIT-38 estimate.

### D-111 Compute only what changed
- **Date:** 2026-12-16 · **Status:** Accepted (R-020; builds on D-071); the filter, 1T and 1M, Zwroty and "Co by było, gdyby…" by D-135
- **Context:** on a Raspberry Pi 3 pages load slowly and an open Portfel keeps the CPU busy. Every redraw computed every tile, chart and row again, with or without a new price. The user keeps the pace they set (no automatic slowing down) and asked that the app stays right with every setting.
- **Decision:**
  - **No new price, no computing.** The figures of Portfel moved from the page to `app/ui/portfolio_view.py` and are kept under a key of everything they depend on. The fragments still draw all of it on every run (D-071). While polling, that is most redraws.
  - **A new price changes only the last day.** With the stream almost every redraw has one. The currency gains, the sources of "Dzisiaj", the costs and the 90-day trends are computed once per data version from the history without live quotes, and only their last day is finished with the newest ones. Where `apply_live` refuses, everything is computed in full, as before.
  - **The clock.** The charts of 1D, 1T and 1M end "now". Without a new price that end moves every 5 minutes, not on every redraw.
  - **Views hold no valuation**, and only the last few are kept, so a key that changes every second does not fill the memory.
  - **Charts** get naive local times (Plotly writes time-zone-aware ones one by one, 30 times slower, and the browser ignores the zone), and sparklines are plain dicts.
  - **Background work:** source files are watched only with `--dev`; `settings.yaml` is parsed only after a change; an up-to-date database reads no migration file; old quotes are pruned with a fetch, not with every live price; migration 0012 adds an index by time and a counter of fetches, so a corrected price is noticed too.
  - **The daily market update runs in its own thread**, once for every tab, and a failed one waits 2 minutes before the next try. `require_online` stays the only gate (D-031). While it saves ticker by ticker, pages keep the market data version they had, and reload once it is whole.
  - **`PRAGMA synchronous = NORMAL`** with WAL: a power cut may lose the last moments' writes, never damage the file. They are market data that is fetched again, or rows rebuilt from files (D-002). Every live price no longer waits for the SD card.
  - **Heavy libraries** (`openpyxl`, `requests`, `yfinance`) load when first needed, and the price feed starts 5 seconds after the first page.
- **Not done:** slowing redraws down on a slow computer (the user's choice); a faster JSON library (a new dependency for little); a single-page app (D-071).
- **Result** (demo data, a PC, `scripts/bench_pages.py`): one redraw of Portfel from 135–216 ms to 64–113 ms with a new price, and to about 20 ms without one; opening Portfel again from 196 to 45 ms. The whole app with 1D open and a fake stream every second: from about 35 % to 21 % of a core. On a Raspberry Pi 3 a stream every second may still be slower than a second: the page then redraws as fast as it can, with the right numbers, and Streamlit keeps at most one redraw waiting. Not measured on a Raspberry Pi.
- **Testing:** `tests/test_portfolio_view.py` (every new price against a full valuation, in every period, with the filter, "Po inflacji" and both kinds of "Dzisiaj"; each part of the key alone; memory), `tests/test_live_redraw.py` and `tests/test_same_results.py` (the old formulas kept as the reference), `tests/test_background_work.py`. Once, by hand: everything Portfel draws in 72 states of the settings at two times of day, the old code against the new, identical (but for bonds with "Po inflacji", where the old one failed); and the app in a browser on demo data with a fake stream every second, then polling, offline and back, without a restart.

### D-112 Sell only as many shares as the tax needs, where XTB can do it
- **Date:** 2026-12-16 · **Status:** Accepted (changes "Two ways to sell" and "Which ones" of D-109)
- **Context:** with "Wskazane pozycje" the page always proposed whole positions, even when a few shares were enough. The user pointed out that XTB sells parts of a position too and asked to check that and rebuild the page on it.
- **What XTB allows (checked 2026-12-16):**
  - An order for a number of shares may close a part of a position; it always takes the oldest shares of the instrument on the account (XTB's help centre, updated 30.10.2026).
  - A position pointed at in the mobile app closes only whole and at the market price: so writes the investors' association SII after the launch of May 2026, and a forum user describes the same. The SII page refuses automated access, so this rests on a search excerpt; XTB's own pages do not say. To be confirmed in the app (Q-011).
  - Parts of a share: XTB offers them for many shares and ETFs, not for every instrument. The smallest step, 0,0001, is the one announced in the press and the one seen in the exports; XTB keeps it in its specification tables.
- **Decision:**
  - **"Wskazane pozycje":** a position can be sold in part when every older position of the same instrument on that account is sold too. Any other goes whole. So there is at most one part per instrument and account, and every proposal can be carried out: first close the whole ones by pointing at them, then order the number of shares.
  - **How much:** a sale stops at the first share that takes the tax to zero, or at the last one whose gain still fits in the expiring loss. Whole shares, unless the instrument was bought in parts of a share: then to 0,0001.
  - **Which ones:** still the highest loss per złoty first; the last one is the one that closes the gap with the least selling, in part where possible. When a whole position closes it with room to spare, an earlier one is cut instead.
  - **The page:** the column "Sztuk" says "4 z 5" for a part, a line under the table says how to place the sales in XTB, and the assumptions explain the limit.
  - **The oldest position** of one day is the one opened first: the inputs are ordered by the opening time.
- **Not done:** typing in the number of shares by hand; the smallest order value at XTB; a guaranteed minimum of selling. Against an exhaustive search on 400 small random portfolios the tax was always as low as possible, and 19 proposals sold more than the minimum (6 % more at the median, 40 % at most).
- **Testing:** hand-computed cases in `tests/test_tax_plan.py` and random portfolios that check every proposal against the rules above; a page test in `tests/test_analysis_pages.py`.

### D-113 "Estymacja z USA": a switch that moves European ETFs by their US twins after Europe closes
- **Date:** 2026-12-16 · **Status:** Accepted (supersedes D-094, which was never built); the switch is remembered across sessions since D-115; which US prices belong to today refined by D-125; early closes in Europe and funds of one industry by D-132
- **Context:** on a day when the S&P 500 rose strongly, "Dzisiaj" barely moved: ETFs on US indices bought in London or on Xetra stop trading at 17:30, and the rest of the US session reaches them at the next morning's open. D-094 planned a ninth tile for it. The user wants no more tiles, but a switch like "Po inflacji": either the US twins are taken into account, or the page shows reality.
- **Decision:**
  - **Switch** "Estymacja z USA" on Portfel, next to "Po inflacji", off by default and kept for the session like it. It changes the whole page: tiles, main chart, "Alokacja dziś" and "Bieżące pozycje". Other pages always show reality. Its tooltip names each held ETF's twin and the ETFs without one. Disabled, with the reason, when no held ETF has a twin or the twins have no quotes yet.
  - **Model:** while the ETF's own exchange is open, its real price. From the close of the session its last price comes from: `last price × twin now / twin at the close × (USD/PLN now / at the close) / (the ETF's currency in PLN now / at the close)`. The currency part is left out for an ETF hedged to its currency (by its name or symbol) and for one priced in dollars. So the estimate and reality meet again at every open, and errors do not add up.
  - **Past days** are corrected the same way, up to the US close of that day, so "Dzisiaj" is the whole US day and is not given yesterday evening's move a second time. It needs the twin's quote at the European close, which the app keeps for 40 days (D-097); older days stay real. A period that starts earlier compares a real start with an estimated end, one evening's move apart.
  - **Today** the twin counts like a held US instrument (D-069): its quotes of today, pre-market and post-market included; before the first one, its last regular close. With the exchange closed, the ETF's own price is the newest saved one of today.
  - **Twins:** an ETF listed in Europe whose name contains a known index gets a US ETF on it, or close to it, from a short list in `sources/instruments.py` (S&P 500 → VOO, Nasdaq 100 → QQQ, MSCI World → URTH, FTSE All-World → VT, MSCI ACWI → ACWI, emerging markets → IEMG or VWO and a few more). Sectors, styles, small caps, leveraged and inverse funds get none: a wrong twin is worse than no twin. The Warsaw funds ETFBNDXPL (Nasdaq-100, QQQ) and ETFBSPXPL (S&P 500, VOO), both hedged to the złoty, are known by their symbol, as the export's name may leave out the index or the hedge. `data/config/instruments.yaml` overrides it for any instrument not listed in the US: `twin: GLD`, or `twin: none`. Stored at sync in `instruments.twin` (migration 0013), like the asset class (D-040).
  - **Quotes:** the twins join the live feed (live quotes, 5-minute and hourly bars) and USD/PLN is always followed with them. They value nothing by themselves. Offline they come with "Pobierz brakujące dane" and `fa update-market` (D-031). Only tickers are sent (R-009).
- **Why not D-094's formula** (twin's return since its last close before the window, with the ETF's own price ignored): it only fits one tile. A corrected price per day flows through the whole page, and during European hours the real price is better than any model.
- **Implementation:** `portfolio/estimate.py` (pure functions). The estimate is one more layer on the valuation, like the live quotes (D-071): past days get a factor per ETF, today's price is handed over as a live price, and the quotes of the 1D, 1T and 1M curves are corrected by the same rule. It is part of `LiveKey`, so kept figures (D-111) never mix the two.
- **Simplifications:** auctions of a few minutes after the close are left out; a twin's dividend falls within the correction only when Europe is closed on its ex-date; Euronext and other euro markets use Xetra's hours and holidays.
- **Testing:** hand-computed cases in `tests/test_estimate.py`: an ETF in euro with the twin +1,0 % and USD/PLN +0,2 % after the close; a hedged one; holidays on one side only; the open; a page run with the switch on and off.

### D-114 Today's price is the newest saved one, not always the last live quote
- **Date:** 2026-12-16 · **Status:** Accepted (refines D-069); US prices after midnight in Warsaw by D-133
- **Context:** found while building D-113. With the app open in the morning, closed, and open again in the evening, ETFs listed in Europe kept the morning's price until midnight. A poll asks for the last hour only, so after the close it brings nothing for them, and the quote of the morning still counted because it came today. It won even over the day's final close from the daily update, so "Dzisiaj" and the value missed the afternoon.
- **Decision:** `live.read_live` takes, for each ticker with a live quote of today, the newer of that quote and the saved bars (`intraday_quotes`). The feed fetches the bars when it starts (D-070), so nothing more is requested. A ticker without a live quote today still starts from its daily close: a US post-market bar from just after midnight must not move the new day (D-069).
- **Consequences:** the value, "Dzisiaj" and the end of the 1D curve use the same price. If Yahoo returns no bars for a ticker, the old quote stays until they come. The 5-minute bars end a moment before the closing auction, so the evening's price can differ slightly from the official close, as it does when the app stays open.
- **Testing:** `test_a_newer_saved_bar_replaces_the_mornings_live_quote`, and the scenario replayed on a copy of the demo data with a fake client.

### D-115 Portfel remembers "Estymacja z USA"
- **Date:** 2026-12-17 · **Status:** Accepted (changes D-113's "kept for the session")
- **Context:** the user turns the estimate on and wants it to stay on: a page reload started a new session with it off.
- **Decision:** like the period (D-093), the switch is saved as preference `us_estimate` in `config/settings.yaml` when it changes, and Portfel opens with it as it was left, also after a restart. Off until it has been switched on. While it cannot work (no held ETF with a twin, or no quotes of the twins yet) it shows off and disabled, under a widget key of its own, so the saved choice is kept and comes back with the quotes. "Po inflacji" stays per session.
- **Consequences:** one more key in `settings.yaml`, written locally; nothing leaves the machine (R-015). Leaving Portfel for another page and coming back keeps the switch too.
- **Testing:** `test_the_switch_is_remembered`; `test_without_twins_or_their_quotes_the_switch_says_why` with the choice saved on.

### D-116 "Portfele modelowe": today's allocation against published model portfolios (R-017)
- **Date:** 2026-12-17 · **Status:** Accepted (resolves Q-008); the split of a deposit superseded by D-123
- **Context:** R-017. The research (*Integrations research*, "Model portfolios") found the source: Marcin Iwuć's portfolio calculator publishes nine ready-made portfolios in three risk profiles, built from 15 asset classes. His blog publishes only his own portfolio, the same as the calculator's "Emerytura Marcina". The user accepted the recommended answers to Q-008.
- **Decision:**
  - **Model classes:** every holding gets one of the calculator's 15 classes, `model_class`, in four groups:
    - akcje: globalne, rynków rozwiniętych, rynków wschodzących, USA, polskie;
    - obligacje: globalne, USA, skarbowe USA 20+, skarbowe USA 7–10 lat, polskie, EDO;
    - złoto i surowce: złoto, surowce;
    - gotówka: depozyt, bony skarbowe USA.

    A holding no rule places has no class ("Bez klasy", e.g. crypto or a leveraged fund) and always counts as a difference. Crypto has had a class and a group of its own since D-118.
  - **Rules** (`sources/instruments.py`; the first match wins, so an index in the name beats the exchange):
    - ETFs and ETCs by the index or market in the name, starting from the twins' table (D-113). S&P 500, Nasdaq 100 and other US indices, sectors included → USA; MSCI World, European and other developed indices → rynki rozwinięte; MSCI ACWI and FTSE All-World → globalne; emerging markets and single emerging countries → rynki wschodzące; WIG indices → polskie. US Treasury 20+ → USA 20+, 7–10 → USA 7–10, T-bills up to a year → bony USA, other US bonds → obligacje USA, global aggregate and any other bonds → obligacje globalne, Polish treasury indices → obligacje polskie; money-market and overnight-rate funds → depozyt. A fund whose name names no market gets the class of its US twin, if it has one (the Warsaw funds known by symbol, or the user's `twin:`). Leveraged and inverse funds get no class.
    - Single stocks by the XTB suffix: `.US` → USA; `.PL` → polskie (an emerging market by MSCI); developed exchanges (`.DE`, `.UK`, `.FR`, …) → rynki rozwinięte; any other suffix: no class.
    - Retail treasury bonds by series: EDO, COI, ROS, ROD → EDO (indexed to inflation; the calculator itself counts the years before EDO on older four-year indexed bonds); OTS, TOS, DOR, ROR → obligacje polskie.
    - Precious metals (D-040): gold → złoto; silver, platinum, palladium and commodity ETCs (oil, gas, grains, broad commodities) → surowce. Funds of miners stay equities of their market.
    - Cash at the broker and at banks → depozyt, named "Gotówka" in the UI (the user's word for it; the source says depozyt).
    - `data/config/instruments.yaml` overrides: `model_class: <key>`, or `model_class: none`. Stored at sync in `instruments.model_class` (migration 0014), like the twin (D-113).
  - **Models:** `resources/model_portfolios.yaml` ships the calculator's nine portfolios with its names, weights and profiles (the table in the research section), each with `source` and `as_of: 2026-12-17`. The user's own models, or a changed shipped one under the same key, go in `data/config/model_portfolios.yaml`. A model with an unknown class or weights not summing to 100 % is reported and skipped. Models are never downloaded (R-015): a shipped model changes with a release, and a newer one can be typed in by the user.
  - **A holding against a model's classes.** The classes overlap: USA ⊂ rozwinięte ⊂ globalne; polskie ⊂ wschodzące ⊂ globalne; USA 20+ and 7–10 ⊂ obligacje USA ⊂ obligacje globalne; polskie and EDO ⊂ obligacje globalne. A holding goes, in this order, to:
    1. the nearest class of the model that contains the holding's class, its own included;
    2. for akcje globalne against a model with rynki rozwinięte and wschodzące: 90 % and 10 %, about MSCI ACWI;
    3. otherwise the model's classes of the same group, in the model's own proportions, marked as approximate (EDO against "Klasyk 60/40" counts as obligacje USA);
    4. a group the model does not have: "Poza modelem". The page shows it by the class held, "Gotówka (poza modelem)", "Złoto (poza modelem)" (`expand_outside`, the user's request on 2026-12-17: cash against 60/40 must not look unclassed); the maths keeps one bucket, which splits exactly since the model holds none of it.
  - **Closest model:** distance = half the sum of absolute differences of shares over the four groups and "Bez klasy", i.e. the part of the portfolio that would have to move. Models are ranked by it; the closest one and its profile answer "which one it matches". The table of the chosen model uses the same distance over its classes.
  - **"Ile brakuje"** for the chosen model, per class:
    - **przesunięcie:** (model share − share) × value; sales and purchases sum to zero;
    - **tylko dokupienie:** the smallest total of the model's classes at which nothing must be sold, T = max(value / model share), but at least what they hold plus the cash counted outside the model (cash is spent, not sold); buy model share × T − value. Classes outside the model stay as they are and are named. That cash pays for the purchases first, and "nowe pieniądze" is the rest;
    - **wpłata X zł:** split in proportion to what each class lacks at the new total of the model's classes, so no class goes past its share. What the classes lack at that total adds up to at least X, so nothing is left over;
    - a sale outside IKE/IKZE carries a note on PIT-38 and a link to "Optymalizacja podatkowa".
  - **Base:** everything the app values: XTB accounts with their cash, treasury bonds, and bank cash as depozyt. The switch "Z gotówką w banku" is on by default (the user's choice, 2026-12-17); off, the page compares only the investments, as in D-102, for a bank balance that is an emergency fund, which the models leave out. Today's real values ("Estymacja z USA" stays on Portfel).
  - **Page "Portfele modelowe"** in Analiza, after Porównanie:
    - controls: model (grouped by profile, cautious first), "Z gotówką w banku" (on), deposit amount;
    - the model opens on the closest one; under it the source, its date and "examples, not advice";
    - tiles: the closest model (name, profile, distance), "Różnica z wybranym" (over its classes, the group distance
      under it), "Do przesunięcia", "Do dokupienia" (the new money under it);
    - a chart of the portfolio and the chosen model side by side per class: horizontal grouped bars, so the long
      class names read (series colours 1 and 2, a legend; `charts.paired_bars`). On 2026-12-17 a bullet chart (a bar
      and a target tick) and two segmented bars one above the other were tried; the user found the grouped bars the
      clearest. What the model lacks (classes held "poza modelem", "Bez klasy") goes last, in a shaded group under a
      bold heading row "Poza modelem" with a short note; the model has no bar there and the portfolio's bar sits in the
      middle of its row, so a lone bar does not read as missing data (2026-12-18; a thin line with a small label, a
      text "brak w modelu (0%)" under each bar and a stub of the model's colour were tried first and dropped). Each
      bar carries its share as a label just past its end, the portfolio's with its amount in zł, so nothing needs a
      hover; the axis runs from 0 to the longest bar (100 % at most), with room on the right for its label (a fixed
      0–100 % axis was tried and left too much empty space). A
      class holding something counted only approximately is marked "≈";
    - a table per class: share today, model share, difference in pp, value, przesunięcie, dokupienie, wpłata, and
      which of the user's classes count in it. Differences carry a sign but not the green and red of a gain: being
      over or under a model is neither (`table(plus=...)`);
    - the ranking of all models with profile and distance, by profile (cautious first, the user's own last) and by
      distance within each (the user's choice, 2026-12-17);
    - an expander with the instruments of each class and whether a rule or an override placed them;
    - not a live page (not in `main.LIVE_PAGES`): the allocation moves little within a day, and a rerun refreshes it.
  - **Names and source:** the shipped models keep the calculator's names, "Emerytura Marcina – część rynkowa" included. The UI (a tooltip per model) and the docs name the source, its author and the date. Like the source's legal note, the page says the models are examples, not advice.
- **Not in scope:** a model's history (I-004); bands and alerts on drift; comparing single accounts (e.g. only IKE).
- **Testing:** a hand-computed case, 100 000 zł in 40 % an S&P 500 ETF, 10 % an MSCI EM ETF and 50 % EDO. Against "Zrównoważony globalny" the distance is 0. Against "Emerytura Marcina" it is 15 % (akcje 50 against 35, złoto 0 against 15); przesunięcie: −10 000 rozwinięte, −5 000 wschodzące, +15 000 złoto; tylko dokupienie: T = 200 000, so +20 000 rozwinięte, 0 wschodzące, +30 000 złoto, +50 000 EDO; a deposit of 10 000 goes to złoto and EDO in the ratio 16 500 : 5 000 they lack at 110 000. The rules on a list of public fund names (`tests/test_instruments.py`), the maths in `tests/test_model_portfolios.py`, a page test in `tests/test_analysis_pages.py`.
- **Consequences:** `PARSER_VERSION` 20 and migration 0014, so the next sync rebuilds; one more shipped resource file (package data); no network.

### D-117 The "Dzisiaj" sparkline is the course of its day, every 5 minutes
- **Date:** 2026-12-17 · **Status:** Accepted (changes the sparkline of D-063, D-067 and D-078)
- **Context:** the user wants the tile's sparkline to show how the portfolio moves today, at the finest grain there is. It showed each session's result over the last month: for today that is the tile's own number, and the whole series stays in "Pełny wykres".
- **Decision:**
  - In every period the sparkline is the tile's day (or US session, D-067) every 5 minutes: the curve of 1D (D-070) with the same window, quotes and holdings, of the investments (D-102), with "Estymacja z USA" (D-113) and "Po inflacji" as on the tile. In 1D it is the curve the page has already; in the other periods `intraday.day_total`, the same sum without laying out every row at every moment.
  - Each moment as the tile's result: (value − base close − flows) / (base close + flows), with the flows after the base close up to that day (`today.day_moves`). The last point is the tile's percentage: exactly for a calendar day, and for a US session over several days while no money came in between them. The water fill stays: green above zero, red below. The first point is not exactly zero (market prices and rates against the base's closes and NBP rates), as on 1D.
  - Not resampled: a point every 5 minutes and one for "now", up to 289 a day. A US session counted from Friday's close leaves Saturday and Sunday out (`portfolio_view.without_weekend`), so a Monday's sparkline is not mostly flat; what moved over the weekend shows as a step.
  - Without 5-minute quotes in the day's window (the test of 1D's "Brak notowań z tego dnia", `intraday.coverage`) or without a base close, it is the last month of sessions as before. The tooltip and the chart note say which one the tile shows.
  - "Pełny wykres" stays the result of every session, without a 1D from the day (`Kpi.series_today`): a day's course does not continue a series of daily results.
  - The figures' key (`portfolio_view._view_key`) takes the fetches of bars (`market.intraday.version`) in every period, not only in 1D, 1T and 1M.
  - `market.intraday.read_intraday` uses `pivot` instead of `pivot_table`: the primary key gives one row per ticker and minute, and the pivot was most of the read of the current hour that every live redraw does.
- **Consequences:** outside 1D a new price costs the headline about 15 ms more (measured apart on the demo), 1D nothing more; a redraw without a new price makes one more small query (the version). The tile sends up to ~14 KB per redraw late in the day instead of ~3.5 KB. The sparkline's hover keeps one decimal (`charts.SPARK_HOVER`), like the other percentage sparklines.
- **Testing:** `test_the_today_sparkline_is_its_day_every_five_minutes` (1D, 1T, Maks. and a US session: the 1D values worked out from the rows, ending at the tile's percentage), `test_without_quotes_of_the_day_the_sparkline_keeps_the_sessions`, `test_a_session_after_a_weekend_leaves_the_weekend_out`, `test_fetched_bars_show_at_once` also in Maks., `test_the_day_total_alone_is_the_sum_of_the_rows`.

### D-118 Crypto, an asset class and a model class of its own
- **Date:** 2026-12-18 · **Status:** Accepted (amends D-040 and D-116 for crypto)
- **Context:** the user holds a bitcoin note (`BITC.DE`) and wants crypto as a class of its own, seen in every
  calculation. It was "Inne" among the asset classes (D-040) and "Bez klasy" on "Portfele modelowe" (D-116).
- **Decision:**
  - **Rule** (`sources/instruments.is_crypto`): an `ETC`, `ETN` or `ETF` with a coin in its name (bitcoin, BTC,
    ethereum, ether, ETH, crypto…, solana, XRP, cardano) is crypto, unless the name says it is a fund of companies of
    the trade (miners, mining, blockchain, innovators, companies, equity, industry, economy), which stays a fund like
    the miners of D-040. Three European notes on bitcoin are crypto by their symbol, whatever name the export gives
    them: `BITC.DE` (CoinShares Physical Bitcoin), `BTCE.DE` (BTCetc) and `VBTC.DE` (VanEck Bitcoin ETN). A single
    stock (an exchange, a miner) is never crypto. Checked before the precious metals.
  - **Asset class** `crypto` ("Krypto"): on Portfel (allocation, the holdings' "Klasa"), in the filter by class of
    Zwroty and Portfel (D-085) and as a class on Porównanie. Each class now has a fixed palette slot
    (`theme.ASSET_CLASS_SLOTS`), so no other class is repainted (the rule of D-040). Crypto takes slot 7 (violet), not
    6: by the palette validator, the green of slot 6 is too close to the bonds' teal in dark mode (ΔE 9.8, normal
    vision) and to the ETFs' orange and the metals' amber for red-green colour blindness; the violet parts from every
    class but Akcje, which is seldom next to a small crypto part, and the allocation names each part under the bar
    anyway. Migration `0015_crypto.sql` recreates `instruments`
    with the wider CHECK, as 0009 and 0014; `PARSER_VERSION` 21. `asset_class: crypto` is a valid override.
  - **Model class** `crypto` ("Krypto"), in a fifth group of its own (`GROUP`, `GROUPS`): none of the calculator's
    nine models holds it, so against each of them it counts as a difference of its own group in the ranking,
    "Krypto (poza modelem)" in the chart and the table, sold whole by the shift. The user's own model may hold it
    (`crypto: 5` in `config/model_portfolios.yaml`). A leveraged note on crypto has no model class, like any
    leveraged fund; `model_class: crypto` is a valid override.
- **Consequences:** the next sync rebuilds the instruments (migration and parser version). Nothing changes for an
  instrument that is not crypto; a crypto fund of companies that matched the crypto words and was "Bez klasy" now
  goes by the market in its name. A wrong guess is fixed in `config/instruments.yaml`.
- **Testing:** `test_classify_by_category_and_name` (coins, miners, blockchain, a stock),
  `test_a_note_on_bitcoin_known_by_its_symbol_whatever_its_name`, `test_metals_crypto_and_commodity_notes`,
  `test_sync_stores_crypto_and_migration_0015_refills_it`, `test_crypto_is_a_group_of_its_own_outside_every_shipped_model`
  and the colour order in `test_composition_folds_past_eight_parts_and_keeps_colours_by_part`.

---

## Open questions

| ID | Question | Status |
|---|---|---|
| Q-001 | How does XTB record stock splits in position history (adjusted volumes and prices, or a separate operation)? | Open: check against real data |
| Q-002 | Where do COI coupons go? If to a bank account outside the tracked portfolio, they count as a withdrawal. | Resolved 2026-11-16 by D-026: coupons and redemptions are withdrawals (net of tax) |
| Q-003 | IKE and IKZE accounts exist at XTB. Effects to model: no capital-gains tax on dividends and sales (withholding tax still applies), maybe a view of yearly contribution limits. Can bonds be held in IKE too? | Open. Bonds: yes, the issue letters allow IKE and IKZE at PKO BP; D-026 drops the tax for bonds on an account with `tax_wrapper` IKE/IKZE, but still counts their coupons as withdrawals although they stay on the IKE register. |
| Q-004 | Benchmark for comparisons (e.g. WIG, MSCI ACWI in PLN): whether and when? | Resolved 2026-11-19 by D-080: the S&P 500 (total return, in PLN) on Portfel |
| Q-005 | Open-source licence (e.g. MIT, Apache-2.0, AGPL-3.0). | Resolved 2026-11-16 by D-030 |
| Q-007 | Online mode: how to keep prices live, where the setting lives, how offline is enforced. | Resolved 2026-11-16 by D-021 |
| Q-006 | XTB export details not yet confirmed: ~~(a) the text-only row in an empty *Closed Positions* sheet~~ resolved 2026-11-16: a `Profit/loss` total row; ~~(b) summary row before positions~~ resolved 2026-11-16: yes; (c) ~~cash operation types for sales and withdrawals~~ resolved 2026-11-17 by D-043 (`Stock sell`, `Withdrawal`, `Subaccount transfer`); still open: their comment formats, types for fees and FX conversion, and the *Closed Positions* value types, none of which appear in the sample; (d) on PLN/EUR accounts holding USD instruments, which currency `Amount`, `Value` and the profits are in. The mock assumes the account currency. | Open: needs a larger export or the user's answer |
| Q-008 | Model portfolios (R-017): which published portfolios and their exact shares (categories, ranges or fixed weights, where published, how current); how the app's classes map onto them (treasury bonds, bank cash, an emergency fund, precious metals, broker cash); whether "how much is missing" is an amount to buy or a shift between classes; whether the source author may be named in the UI and the docs. | Resolved 2026-12-17 by D-116: the nine portfolios of Marcin Iwuć's portfolio calculator, in its 15 asset classes; the source and its author are named |
| Q-009 | Data sources for "Co by było, gdyby…" (D-099, D-101), to check before building: (a) NBP MIR statistics: which series of new household deposits (term, PLN), file format, history from when; (b) a total-return MSCI World series on Yahoo (accumulating ETF or index, currency, history); (c) WIG with dividends on Yahoo, otherwise the line is dropped; (d) the NBP gold price API: still published, from 2013; (e) commissions: the columns are in the schema, but the sample shows only zeros; confirm on a masked inspector report with a non-zero commission. | Partly resolved 2026-12-14 by D-104: (b) `IWDA.L`, (c) WIG20TR from `ETFBW20TR.WA` instead of WIG, (d) yes. Open: (a) nbp.pl refuses automated access, so the deposits line waits for a file downloaded by hand; (e) the user checks a masked inspector report. |
| Q-010 | Closing a chosen XTB position instead of the oldest (D-109): XTB says its PIT-8C will follow the choice and relies on outside tax advice; no ruling of the tax authority (KIS) was found. Does the PIT-8C for 2026 show it? | Open: check the PIT-8C for 2026 (February 2027) |
| Q-011 | Can a position pointed at in XTB's mobile app be closed in part (D-112)? SII says only whole (2026); XTB's pages do not say. | Open: the user looks at the closing screen of a newer position in the app. If it can, every position becomes divisible in `tax_plan.units`. |
| Q-012 | "The account holding most of an instrument" (D-123): by value or by number of shares, when it lies on several accounts with different currencies? | Open: decided on the first run on the demo data. |
| Q-013 | Can XTB place an order on an instrument in a currency other than the account's from a PLN account without an extra step (D-123 notes the conversion cost)? | Open: the user looks at the order screen in xStation. |
| Q-014 | Do Otomoto's terms allow a private user's app to read a public list of offers about once a month (D-146)? robots.txt allows the list pages and disallows `/api/` and `/ajax/`; the terms page on pomoc.otomoto.pl did not load for the check. | Resolved 2026-12-23: no. The terms in force since 2026-02-01 (section on the use of the service, points 15 and 16) ask for the consent of Grupa OLX for downloading any materials, and allow taking a small part of the database only when it is not repeated and systematic. A monthly download is both, so nothing is downloaded: a car gets a ready link to the offers and a value typed in by hand (the alternative named in D-146), or the Eurostat index. **Revisited the same day:** the "no" holds for a repeated download only. One page read on the user's click is a small part of the list, which point 16 allows (D-155). |
| Q-015 | GUS BDL medians per county (`P3793` quarterly, `P3787` yearly): the variable ids for the secondary market and the area brackets, and how late a quarter appears. | Resolved 2026-12-23: `variables/search?subject-id=P3793` lists them (`variables?subject-id=` is the one that refuses). Secondary market by quarter: 633957, 633972, 633987, 634002 for all sizes, and the next four ids of each for up to 40, 40–60, 60–80 and over 80 m². All years of a county come in one request. In December 2026 the newest quarter is 2025-Q4, so the medians are about a year late: good for history and as a fallback, not for today. |
| Q-016 | Farmland prices by voivodeship and soil class (D-146): where is the official GUS or ARiMR table, in what format and how often? | Resolved 2026-12-23: GUS BDL subject `P1460`, average prices of arable land per hectare by voivodeship, yearly from 1999 to 2025, variables 4899 (all), 4902 (good), 4905 (medium), 4908 (poor soil). 0 means no data (good soil in lubuskie). |

---

## Ideas for later

Not part of the current plan. Pick them up after a working prototype exists, with a
`/grill-me` session and a proper decision entry.

| ID | Idea | Notes | Added |
|---|---|---|---|
| I-001 | **Customisable home page from modules.** The user builds their own start page from tiles placed on a grid, e.g. KPI, value chart, allocation, dividends or holdings, and arranges them as they like. The result is a personal dashboard with exactly what they want to see. | Every existing view would need to be packaged as a self-contained module with its own settings. The layout would be stored locally (e.g. `data/config/dashboard.yaml`), in line with D-002 and R-015. Streamlit has no built-in drag-and-drop grid: a vetted component or a custom one would be needed, and it must not load anything from the internet (D-011). | 2026-11-16 |
| I-002 | **Edit the asset class of an instrument in the UI.** A select box per ticker (e.g. on Importy or in the holdings table) that writes `data/config/instruments.yaml` (D-040). | Today the overrides file is edited by hand. Maybe also more classes then, e.g. crypto or commodities for the other ETC/ETN. | 2026-11-17 |
| I-003 | **Customisable KPI tiles on Portfel.** The user switches tiles on and off and reorders them by drag and drop. | A smaller relative of I-001, wanted by the user in the long run (2026-12-14). The choice would be saved locally (e.g. `settings.yaml`); drag and drop needs a local component, nothing from the internet (D-011). | 2026-12-14 |
| I-004 | **History of a model portfolio.** The chosen model of "Portfele modelowe" (D-116) with the portfolio's own flows and a yearly rebalancing, as a line next to the portfolio, the way the source calculator backtests it. | Needs a Yahoo series for each of the 15 classes; IWDA (D-104), the NBP gold price and the EDO shadow of "Co by było, gdyby…" exist already. The calculator's data are its own and licensed, so they cannot be reused. | 2026-12-17 |

---

## Integrations research (2026-11)

Can banks, brokers and the bond registry be connected without sending data through a third party?

| Source | API for an individual | Plan |
|---|---|---|
| Revolut | None. The API is for Business plans and licensed third parties only. | Importer for the per-currency statement export (CSV). It has a running *Balance* column, so it gives balances on dates; keep only `COMPLETED` rows. |
| Trade Republic | No official API | Importer for the official CSV transaction export (in the app since April 2026). The unofficial `pytr` talks to TR directly but needs phone + PIN and can break; optional, later. |
| Erste Bank Polska (formerly Santander Bank Polska) | None | Importer for the account history CSV export. |
| Wise | Personal API tokens cannot read statements for EU customers | Importer for the CSV statement. |
| PSD2 aggregators | An individual has no direct PSD2 access | Rejected (D-010). |
| Statement importers (Revolut, Erste, Trade Republic, Wise) | See above | **Deferred (2026-11-16, D-027).** Cash is entered by hand until the user provides masked inspector reports of real exports. No importer is written and no export format guessed before then; the formats above come from public descriptions only. |
| Treasury bonds (PKO BP registry) | No API; no CSV/XLS export found | Manual entry (3 fields) with automatic valuation. Series parameters come from the public issue letters ("list emisyjny") and the Ministry of Finance rate file. |

Public data sources:

- **FX:** `https://api.nbp.pl/api/exchangerates/rates/a/{code}/{from}/{to}/?format=json`. At most 93 days per request; 404 means no quotes in the range. Data from 2002.
- **CPI:** the GUS CSV "Miesięczne wskaźniki cen towarów i usług konsumpcyjnych od 1982 roku".
  - The file name changes with each release, so read the link from the page.
  - `;` separator, decimal comma, likely cp1250.
  - Index types: previous month = 100, same month a year earlier = 100, December = 100.
  - The flash estimate comes out at month end, final data around the 15th of the next month.
- **Bonds (EDO, COI):** from the second period the rate is the y/y CPI announced in the month before the period starts (in practice the figure for two months earlier), floored at 0, plus the series margin. EDO capitalises interest yearly; COI pays a yearly coupon. Early-redemption fees differ per series, so they are stored per series.
- **Bonds, checked 2026-11-16 (D-026):**
  - Ministry of Finance xls "Dane dotyczące obligacji detalicznych" on gov.pl/web/finanse/obligacje-detaliczne1: one sheet per type (OTS, ROR, DOR, TOS, COI, EDO, ROS, ROD, plus older types), with sale dates, first rate, margin, the rate of every elapsed period and the interest paid. It is the best single source of official rates.
  - Issue letters: obligacjeskarbowe.pl/listy-emisyjne/?id=<series> (active series) and /archiwum-listow-emisyjnych/?id=<series> (matured), each linking one PDF. PDF text extraction sometimes splits Polish words at diacritics, so parse with whitespace removed.
  - Interest tables ("tabela odsetkowa"): obligacjeskarbowe.pl/tabela-odsetkowa/?table_id=<id>, one PDF per series and period, with the interest per bond for every day for a purchase on the first day of sale.
  - NBP reference rate history: static.nbp.pl/dane/stopy/stopy_procentowe_archiwum.xml (`obowiazuje_od`, `id="ref"`).
  - GUS revises the January CPI in March; bond rates keep the figure first announced, so a rate computed from today's GUS file can be off for periods starting in March.
- **Prices:** yfinance (unofficial; rate-limited by Yahoo). Cache everything, fetch incrementally, back off on `YFRateLimitError`. Ticker suffixes: `.WA` Warsaw, `.L` London, `.DE` Xetra, `.AS` Amsterdam.
- **Sources for "Co by było, gdyby…", checked 2026-12-14 (Q-009, D-104):**
  - NBP gold: `api.nbp.pl/api/cenyzlota/{from}/{to}/?format=json` gives `[{"data": "2013-01-02", "cena": 165.83}, …]`, PLN per 1 g, business days, current to today. Data from 2013-01-02 (404 for December 2012). A range over 367 days is refused with 400.
  - MSCI World on Yahoo:
    - `^990100-USD-STRD` ("MSCI WORLD", from 2005, no currency in the metadata) is a price index: +130 % from 2019-01-08 to 2025-12-30, the same as the distributing `URTH` without its dividends. `^990100-USD-NETR` and `-GRTR` have only the last day.
    - Accumulating ETFs from 2009-09-25: `IWDA.L` (USD), `IWDA.AS` and `EUNL.DE` (EUR), `SWDA.L` (GBp); `XDWD.DE` (EUR) from 2014-08-15. `IWDA.L` gives +160 % over the same span, `^SP500TR` +200 %.
  - Polish indices on Yahoo: no history of WIG (`WIG.WA`: two rows), WIG20 or WIG20TR (`WIG20.WA`, `WIG20TR.WA`: only the 1d/5d ranges or one row; `^WIG`, `^WIG20` nothing). Beta ETF certificates in PLN, accumulating: `ETFBW20TR.WA` (WIG20TR, from 2019-01-07, about 250 quotes a year), `ETFBM40TR.WA` (mWIG40TR, from 2019-09-05), `ETFBS80TR.WA` (sWIG80TR, from 2021-12-14). `ETFW20L.WA`: nothing.
  - NBP MIR (average interest rates of banks): by the search listing of the page "Statystyka stóp procentowych", an xlsx from 01.2005 with rates on new and renegotiated zloty contracts and on new zloty contracts; the manual (`instrukcja_mir.pdf`) says the data come from a sample of banks and that households include sole traders and farmers. nbp.pl, its pages and its `wp-content/uploads` files alike, gives curl a 212-byte bot-check page, the in-app browser an access error ("Wystąpił problem z dostępem do strony z tego komputera lub sieci") and an external fetch an empty page. api.nbp.pl has no MIR. A manual download in a browser is the only way found.
  - yfinance `period="max"` returns nothing for some indices (`^SP500TR`); explicit `start` and `end`, as `market/yahoo.py` uses, work.
- **Model portfolios, checked 2026-12-17 (Q-008, D-116):**
  - Marcin Iwuć's portfolio calculator, `kalkulatory.marciniwuc.com/kalkulator-portfela`: a backtest in PLN from January 1995, month by month, rebalanced once a year in December, before tax and costs; foreign prices at the NBP mid rate of each month's end; data as of 30.11.2026. It shows asset classes, not funds: a fund on the whole world counts as akcje globalne, one on US companies as akcje USA. Its legal note calls the ready-made portfolios examples, not a proposal, and says it does not encourage copying its portfolios. The weights of "Emerytura Marcina" follow his quarterly posts.
  - Its 15 classes:
    - akcje: globalne, rynków rozwiniętych, rynków wschodzących, USA, polskie;
    - obligacje: globalne (data from 2013), USA, skarbowe USA 20+, skarbowe USA 7–10 lat, polskie, EDO;
    - złoto i surowce: złoto, surowce;
    - gotówka: depozyt, bony skarbowe USA.
  - Its nine portfolios, grouped by profile as it groups them:

    | Profile | Portfolio | Weights |
    |---|---|---|
    | Ostrożne | All Weather | 30 % akcje USA, 40 % obligacje skarbowe USA 20+, 15 % obligacje skarbowe USA 7–10 lat, 7,5 % złoto, 7,5 % surowce |
    | Ostrożne | Emerytura Marcina – część rynkowa | 30 % akcje rynków rozwiniętych, 5 % akcje rynków wschodzących, 15 % złoto, 50 % EDO |
    | Ostrożne | Portfel permanentny | 25 % akcje USA, 25 % obligacje skarbowe USA 20+, 25 % złoto, 25 % bony skarbowe USA |
    | Umiarkowane | Zrównoważony globalny | 50 % akcje globalne, 50 % EDO |
    | Umiarkowane | Klasyk 60/40 | 60 % akcje USA, 40 % obligacje USA |
    | Umiarkowane | Zrównoważony polski | 50 % akcje polskie, 50 % EDO |
    | Agresywne | 80/20 | 80 % akcje globalne, 20 % EDO |
    | Agresywne | Buffett 90/10 | 90 % akcje USA, 10 % bony skarbowe USA |
    | Agresywne | 100% Akcje globalne | 100 % akcje globalne |

  - His blog, marciniwuc.com, the quarterly series "Finansowa Forteca w praktyce" (FFP):
    - FFP32 (2026-10-21): the target of the market part of his retirement portfolio is 50 % inflation-indexed retail bonds, 30 % developed markets, 5 % emerging markets and 15 % gold, as in "Emerytura Marcina". The emergency fund and the rented flats are outside it.
    - FFP07 (2021-04-12): 50 / 15 / 20 / 15, with developed 15 % and emerging 20 %.
    - "W co zainwestować 100 000 zł, a w co 10 000 zł?" (2026-12-14): global equities and EDO, mixed by the fall one can bear; no fixed profiles.

- **Property, land and car prices, checked 2026-12-23 (R-022, D-145, D-146):**
  - **RCN** (Rejestr Cen Nieruchomości, the public register of prices from notarial deeds, free since 2026-02-13): WFS 2.0 at `mapy.geoportal.gov.pl/wss/service/rcn`, no key, layers `ms:lokale`, `ms:budynki`, `ms:dzialki`, `ms:powiaty`. Filter on `TERYT` (county) and `DOK_DATA` (date of the deed), paging with `count` and `startIndex`. 5 000 flats are about 13 MB of GML in 2 s.
    - A flat has price, usable area, rooms, floor, primary or secondary market, share, kind of sale and a point (EPSG:2180). There is **no standard of finish and no year of construction**.
    - `LOK_ID_LOKALU` starts with the cadastral unit and area (`126104_9.0030`). `uldk.gugik.gov.pl` gives their names: readable ones in most cities checked, only codes in Warszawa, Kraków and Łódź, whose units are the districts (18, 4 and 5).
    - It also holds the notary's name and often the address. Neither is needed.
    - The server filters by more than the county and the date (kind of sale, share, market, function, `NIER_RODZAJ`): flats of the secondary market in Warszawa are under 2 MB a month, undeveloped plots and houses of a large county 2–4 MB a year. `propertyName` does not make the answer smaller.
    - Traps: `LOK_CENA_BRUTTO` empty for about half of the flats in one city and all of them in another (then `NIER_CENA_BRUTTO`); dates up to the year 9200; the last one to three months incomplete; the market not marked before 2025 in one city; whole years missing in others; one city of eight (Gdańsk) returned nothing; the area of a plot in hectares in some counties and in m² in others; the usable area of a house filled for 0–6 %.
    - **Checked again 2026-12-24 (D-160): the WFS withholds every row without a point on the map**, although `resultType=hits` counts them: whole years of most cities. The same register is published as files for a voivodeship, `opendata.geoportal.gov.pl/InneDane/latest_exports/rcn_transakcje_ceny/PARQUET/{two digits}_transakcje_ceny_{lokale|budynki|dzialki}.parquet`, all rows, remade every day or so, 4 to 171 MB, with support for `Range`. The address comes from GUGiK's own open-source plugin for QGIS.
  - **GUS BDL** (`bdl.stat.gov.pl/api/v1`): quarterly median per m² of market sales by county from 2010, subject `P3793`, about a year late (Q-015); prices of arable land by voivodeship, yearly, `P1460` (Q-016). At most 1 000 requests in 12 hours without a key.
  - **Eurostat** (`ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/`), no key: `prc_hicp_minr`, `coicop18=CP07112`, used cars in Poland, monthly from 2014-12 to 2026-11 (−10 % since 2025-12); `prc_hpi_q`, `purchase=DW_EXST`, existing dwellings in Poland, quarterly from 2010 to 2026-Q2.
  - **Not used:** developers' price lists on dane.gov.pl (about 15 800 datasets in json, xlsx and xml; only new flats, only asking prices); nbp.pl (refuses automated access, as in Q-009); property portals (no official API found); OLX (its terms, section 2, forbid any use of the content of ads without written consent and have no exception for a small part; its API manages only one's own ads); AutoScout24 and Autoplac (robots.txt disallows their search results or offers); CEPiK (make, model and year, but no prices). The government's Portal DOM had no confirmed start; look again later.
  - **Measured errors.** For a sold property, the median of the others against its price: half of the errors are below "typical", one in five is above the last column. "Known value" was checked on properties sold twice in 2018–2026, the first price moved by the county's median of flats.

    | What | Method | Typical | One in five above | Sample |
    |---|---|---|---|---|
    | Flat | median, whole city | 16 % | 32 % | one city, 300 of 4 700 sales in a year |
    | Flat | median, same area and size ±25 % | 14 % | 28 % | same |
    | Flat | known value | 20–23 % | 32–40 % | two cities, about 9 000 pairs; many renovated in between, the second price mostly above the forecast |
    | Garage | median price | 22–26 % | 55–56 % | two cities, 42 and 111 sales |
    | Place in a garage hall (checked 2026-12-30, D-170) | median price | 25–32 % | 50–68 % | seven cities, 7 159 sales |
    | Storage room (checked 2026-12-30, D-170; not used) | median price | 46–80 % | 94–416 % | the same cities, 1 to 143 sales in each |
    | Commercial premises | median per m² | 19–25 % | 47–61 % | two cities, 58 and 65 sales |
    | House | known value | 24 % | 48 % | one city, 154 pairs, buildings of every kind |
    | Building plot | median per m² | 36–59 % | 72–208 % | four counties |
    | Building plot | known value | 24–31 % | 54–64 % | two cities, plots of every kind |
    | Farmland from 1 ha | median per ha | 26–34 % | 55–69 % | three farming counties |
    | Farmland from 1 ha | median per ha | 64–86 % | 85 % and more | three counties near a large city or in the mountains |

  - **Noise of a monthly median:** flats of 40–65 m² in one cadastral area moved by 7–15 % a month with one month of sales, by 2–5 % with three; the whole city with three months by about 1 %.

### D-119 `Stocks/ETF sale` and `Custody fee` cash operations
- **Date:** 2026-12-19 · **Status:** Accepted (Q-006 progress)
- **Context:** user feedback screenshots: real exports failed on `Stocks/ETF sale` and `Custody fee`. Added from those
  reports, not from an inspector report; the rows' shape is as the users described it.
- **Decision:** `Stocks/ETF sale` is a `SELL`, exactly like `Stock sell` (newer XTB label; the old one still works;
  comments like `CLOSE BUY 38.3678/381.7509 @ 6.6590` match the existing close-price pattern). `Custody fee` is a `FEE`
  like `SEC fee`: negative, no instrument or position, lowers cash and returns, not an external flow.


### D-120 Parts of a limit order filled later still join their position
- **Date:** 2026-12-19 · **Status:** Accepted (extends D-048)
- **Context:** user report: a GPW limit order for 10 units filled as `OPEN BUY 2/10`, `1/10`, `1/10`, `1/10`, `5/10`,
  all at the same price, each part with its own Position ID in Cash Operations, while Open Positions has one row of
  10. Only the part with the position's ID and one part within 10 minutes were paired ("3 of 10 units"); the later
  parts were reported as purchases with no position. An order valid until cancelled can fill over several days.
- **Decision:** after the pairing of D-048, the parts still left over whose comment names a larger order volume
  (`<part>/<order>`, part < order) are paired the same way (account, ticker, position volume equal to the order
  volume, room left in the position, nearest time) within 7 days of the position's open time. Whole orders and
  operations with no order volume keep the 10-minute window. `PARSER_VERSION` 22.
- **Consequences:** such positions get their full cost and no false import warnings. Two open orders of the same
  ticker and volume within a week could swap parts; the cost per position is then only shifted, not lost.

### D-121 A part's trades at what the cash paid; no cash among Porównanie's default lines
- **Date:** 2026-12-19 · **Status:** Accepted (supersedes the trade flow value of D-085, amends the default series of
  D-086)
- **Context:** user report: on Porównanie "Gotówka (klasa)" jumped to +40% and then fell to −80% and −100%, where it
  stayed. A part's purchase was a deposit into the position worth the change of quantity × the day's close (D-085),
  while the account's cash lost the trade price plus costs; the gap was the cash's "result". Broker cash is mostly
  near zero, so a few złoty on a purchase of thousands made ±tens of percent a day, and one day at −100% kept the
  chained TWR at zero for good. On the mock export one day was +2391%.
- **Decision:**
  - A trade day's flow of a position is the lots' purchase value (opened that day) minus their sale value (closed
    that day), in the account's currency at the rate the cash is valued at (`slicing._at_trade_amounts`). The gap
    from the trade price to the close is the position's result; the broker cash earns only currency moves and
    interest, PLN cash about 0%. Where a lot's value is not known (a purchase outside the exported range) the day
    keeps the close-price flow of D-085. A day trade has no flow, so its result stays in the cash.
  - The flows still sum to the portfolio's external flows (a filter keeping everything gives the same TWR).
  - Porównanie's first visit shows "Cały portfel" and every class held today but cash; cash can still be picked
    (its TWR answers what holding cash in a currency cost, its value in zł how much there is). `MODEL_VERSION` 11.
- **Consequences:** a position's TWR on its purchase day includes the spread and costs of the trade, as an investor
  would expect; bank cash is unchanged (its flows are its balance changes, D-027, so its TWR stays 0% and bank
  interest is not visible).

### D-122 TWR: a withdrawal leaves at the end of its day
- **Date:** 2026-12-19 · **Status:** Accepted (supersedes the flow timing of D-022 for withdrawals)
- **Context:** found while fixing D-121: with every flow at the start of the day, selling a part in full (D-085) left
  nothing at the close, so the day's return was `0 / (V_{t-1} − proceeds) − 1 = −100%` unless the sale got exactly the
  previous close; the chained TWR then stayed at zero, and a repurchase continued a line flat at −100% on Porównanie
  (in the demo AMZN and TSLA before D-121, GOOGL, META and TSLA after it). Agreed with the user.
- **Decision:** the day's net external flow is a deposit at the start of the day or a withdrawal at its end:
  `r_t = (V_t + W_t) / (V_{t-1} + D_t) − 1` (`returns.at_risk`, `daily_returns`). The money taken out was at risk all
  day, so a full sale earns the move from the previous close to the sale price. The same capital at risk divides the
  daily attribution (`attribution.attribute`) and the 1T / 1M moment split (`intraday`), so the parts still multiply
  to the total. Days with no capital at risk still count as 0.
- **Consequences:** the whole portfolio's TWR changes only on withdrawal days, by the day's move on the amount taken
  out over the capital (tiny for a partial withdrawal). Nets per day, so a filter keeping everything still equals the
  whole portfolio. The S&P 500 comparison (D-080, D-090) keeps its own rule.

### D-123 "Plan transakcji": the gap to a model as orders on instruments (R-021)
- **Date:** 2026-12-22 · **Status:** Accepted (extends D-116; supersedes its `wpłata X zł` split; settles the "bands and alerts on drift" part of D-116's *Not in scope* as a status only)
- **Context:** D-116 ends at the class: "+20 000 zł rynki rozwinięte" does not say what to click in xStation. An open-source tracker of the same kind (checked 2026-12-21) turns the gap into purchases, with a minimum trade size and a 5/25 band. A hand-computed case also showed that the proportional split of a deposit in D-116 is not the closest to the model when a class is already over its share (classes A 20 % held 10, B 50 % held 5, C 30 % held 0, deposit 5: D-116 gives B 2,27 and C 2,73; levelling gives B 1,25 and C 3,75, both at 12,5 times their share). Settled in an interview on 2026-12-22.
- **Decision:**
  - **Level:** a section "Plan transakcji" under the class table of "Portfele modelowe", with the same controls (model, "Z gotówką w banku", deposit) plus the mode (przesunięcie, tylko dokupienie, wpłata) and the minimum trade. No new page. Columns: instrument, account, amount in zł, approximate shares, notes. Under it "zostaje X zł".
  - **Which instrument:** the largest holding of the class (a sold-out one too); one line in `config/instruments.yaml` (`rebalance_buy: true`) picks another. A class the user has never held shows its amount and "wybierz instrument". The app suggests no products: no shipped list, no advice, nothing to go stale.
  - **Which account:** the one holding most of the instrument (Q-012). The maths stays on the whole portfolio, as in D-116. When the account's cash is below the purchase the row says "brakuje X zł na koncie"; nothing moves between accounts.
  - **Selling inside a class over its share:** in proportion to value over the class's instruments, those on IKE and IKZE first (no tax). A sale outside them keeps D-116's note on PIT-38 and the link to "Optymalizacja podatkowa"; choosing lots, FIFO and netting stay with D-109 and D-112.
  - **Shares:** the latest valuation price and the NBP rate, as on Portfel, labelled "orientacyjnie, cena z <data>"; no XTB commission or currency spread (the note says a currency other than the account's is converted at a cost). Whole shares, or steps of 0,0001 when the instrument was ever bought in parts (the rule of D-112). Always rounded down, so more than the money is never spent; the remainders are shown as "zostaje X zł" and not moved to other classes, so the result does not depend on an order.
  - **Minimum trade:** a field next to the deposit, 100 zł by default, kept in `config/settings.yaml` like `period`; 0 switches it off. A trade below it is dropped and its money goes to the other classes: the smallest is dropped first and the rest recomputed until every trade passes. It applies to all three modes.
  - **Bands (5/25):** a class is "poza pasmem" when its share differs from the model's by 5 pp or by 25 % of the model's share, whichever is smaller. Only a status column and a tile ("2 z 6 klas poza pasmem") that answers whether to act; amounts are still computed to the full model. The difference carries no gain or loss colour (D-116). "Poza modelem" and "Bez klasy" have no status.
  - **Deposit:** levelling replaces the proportional split of D-116. For an amount X find the level L with the sum over the classes of max(0, model share × L − held) = X (bisection) and buy those differences; every class bought ends at the same share-to-model ratio and a class over its share gets nothing. "Tylko dokupienie" (T = the largest value over model share) is the limit of the same rule. Without an over-share class both give the same split.
  - **Bonds and bank cash:** bonds are bought in whole 100 zł (rounded down), on the series bought last, at "obligacjeskarbowe.pl"; a sale or early redemption is never proposed (it costs interest, D-026). A bond class over its share shows "za dużo o X zł, nie sprzedawaj przed wykupem" and the interest an early redemption would lose. Bank cash gets no trades; it only pays for purchases first, as the idle cash in D-116.
  - **Przesunięcie with unsold bonds:** bonds and the bank cash stay as they are, and the model is scaled to the rest of the portfolio, the way D-116 treats "Poza modelem" in "tylko dokupienie". The sales and purchases then sum to zero over what can be sold. Example: 100 000 zł, model 40 % akcje, 30 % EDO, 30 % złoto; held 20 000 akcje, 50 000 EDO, 30 000 złoto: the 50 000 outside the bonds are split 40:30, the EDO is shown as 20 000 over and not sold.
  - **Privacy:** nothing new is fetched or sent (R-015); prices and rates come from the cache.
- **Not in scope:** XTB commission and currency spread; a list of suggested instruments; lots and FIFO within this plan; moving cash between accounts; a model's history (I-004); alerts on drift; buying on a page of its own.
- **Testing:** hand-computed cases in `tests/test_model_portfolios.py`: the case of the context (levelling gives 1,25 and 3,75; the old split 2,27 and 2,73) and one with no class over its share where both agree; the example above (akcje and złoto share 50 000 zł as 40:30, EDO not sold); 41,67 shares rounded to 41 and a part-bought instrument to 0,0001; a minimum trade of 100 zł dropping a 43 zł row and moving the money; IKE sold before an account with tax; the band at 40 % (5 pp) and at 10 % (2,5 pp); EDO in whole 100 zł. A page test in `tests/test_analysis_pages.py`; the page's section in `docs/panels.md`.
- **Consequences:** `portfolio/model_portfolios.py` gets an order layer over `gaps` (class values to instruments, accounts and shares) and the levelling; a `rebalance_buy` key in `instruments.yaml` and a minimum trade in `settings.yaml`; the three modes of D-116 keep their names. D-116's "Not in scope" line on bands now means alerts only. Q-012 and Q-013 are open.

### D-124 "1D" ends with the day of "Dzisiaj", also between two US sessions
- **Date:** 2026-12-22 · **Status:** Accepted (refines D-067, D-070, D-092)
- **Context:** a review of the calculations. With "Dzisiaj" by US sessions the tile shows the last session until the next open, but the result, TWR and attribution of 1D ran to the last day of the data. In the morning they added the moves of a day that belongs to the next session, so "Wynik w okresie" in 1D differed from "Dzisiaj" and from the end of its own chart.
- **Decision:** `intraday.DayWindow.last` is the last daily close in the day's result: the session's day by US sessions, none (now) by the calendar. `ui.data.period_end` gives the end of a period and every page with 1D uses it: Portfel, Zwroty, Porównanie, Dywidendy. The value of the portfolio and the positions table stay as of now. The TWR next to the 1D result is the tile's own.
- **Consequences:** the "1D" of an enlarged chart (D-076) takes off only the deposits up to the day it shows, and its currency line starts from that day's base.
- **Testing:** `test_between_two_us_sessions_1d_is_the_tiles_session`, `test_the_enlarged_charts_end_at_the_shown_day`.

### D-125 US prices after midnight in Warsaw belong to the day before (estimate)
- **Date:** 2026-12-22 · **Status:** Accepted (refines D-113); the live quotes it left as they were changed by D-133
- **Context:** the US post-market lasts until 2:00 in Warsaw. `estimate.prices_now` took any price of a twin saved after midnight as today's. The past day is corrected to the regular close (22:00), so the post-market move landed on the new day: a Saturday became a market day and "Dzisiaj" showed it instead of Friday.
- **Decision:** a twin's price counts as today's when it is from today in New York (`hours.us_day`); before that the last regular close counts, as for past days.
- **Not changed:** a live quote of a US instrument held directly still counts on the local date it arrived (D-069), so with the app open after midnight its post-market can still move the new day.
- **Testing:** `test_the_nights_post_market_does_not_move_the_new_day`.

### D-126 A period from the first day starts with the first deposit, not with that day's close
- **Date:** 2026-12-22 · **Status:** Accepted (refines D-022, D-080, D-099; restores D-058)
- **Context:** the result in PLN was measured from the close of the period's first day. With "Maks." that left out the first day's own result, the gap between the purchase price and the close, while the TWR next to it and the profit on all deposits (D-058) had it. The filter on Portfel shows it most: a part's first day is a purchase.
- **Decision:** `returns.opening_capital` is what a result is measured from: the close of the start, or on the first day of the history the money put in that day (its close when there was no deposit). Used by the result, `period_xirr`, `inflation.real_xirr`, the S&P 500 shadow (`benchmark.compare(opening=...)`) and the alternatives of "Co by było, gdyby…" (`scenarios._start_values`, per account), so every line starts with the same money and "Skarpeta" has no result. 1D is always measured from its base close.
- **Testing:** `test_the_result_since_the_start_is_the_whole_profit`, `test_the_index_starts_with_the_first_deposit` and a case by hand in each module's tests.

### D-127 The hourly S&P 500 comparison is made in nominal złoty
- **Date:** 2026-12-22 · **Status:** Accepted (refines D-097, D-080)
- **Context:** in 1T and 1M with "Po inflacji" the hourly portfolio was in today's złoty and the index nominal, so inflation counted against the portfolio only. On daily data the comparison was nominal already.
- **Decision:** the hourly values, flows and currency moves are taken back to nominal złoty, compared, and the gap, the shadow and its growth restated afterwards, each moment by the factor of its day. The returns in the tooltip stay nominal.
- **Testing:** `test_beating_the_market_every_hour_is_the_same_after_inflation`.

### D-128 Positions without market quotes keep their price and currency effects
- **Date:** 2026-12-22 · **Status:** Accepted (refines D-023, D-059, D-088)
- **Context:** the split into prices and currencies skipped a position without a market price, although it is valued every day at the user's own trades or at cost (D-052) times the NBP rate. Its currency gain landed in "Inne".
- **Decision:** `attribution._prices_used`: the market price, and on days without one the price the position is valued at, carried into the day it is sold. `Gains` keeps the prices of the last two days, so a live redraw gives the same numbers (D-111). `MODEL_VERSION` 12.
- **Testing:** the section "positions without market quotes" in `tests/test_attribution.py`.

### D-129 Only what is held makes a session; the average deposit of a short history
- **Date:** 2026-12-22 · **Status:** Accepted (refines D-063, D-101)
- **Context:** `market_days` looked at every downloaded series, so on a GPW holiday a portfolio of Polish shares had a "session" because the S&P 500 moved. The default monthly deposit in "Kiedy dojdę do X zł?" divided by 12 also after three months.
- **Decision:**
  - A market day is one on which the price or rate of something held into the day, or bought on it, moved. Cash at zero is not held.
  - The average net deposit is over the last 12 months, or since the first deposit when that is later (at least one month).
- **Testing:** `test_market_days_count_only_what_is_held`, `test_market_days` (against a day-by-day reference), `test_the_average_deposit_of_a_short_history_is_per_month_of_it`.

### D-130 A day Yahoo leaves out ends with its last quote
- **Date:** 2026-12-22 · **Status:** Accepted (extends D-009, D-017)
- **Context:** found while checking "Estymacja z USA". On 22 December 2026 Yahoo's daily prices had no 18 and 21 December for any of the ten ETFs and ETCs checked in London, on Xetra and in Amsterdam; shares and Warsaw's ETFs were complete, and so were the quotes within those days. The demo had fetched Friday's price at noon, which then stayed as its close, and Monday carried it on. "Dzisiaj" showed +0,42 % instead of −0,70 %.
- **Decision:**
  - Migration 0016, table `unconfirmed_closes`: the days of a ticker whose saved price is not Yahoo's final close. `market/closes.py` notes them from every answer: a price fetched earlier than 30 minutes after the session's end, and a finished trading day the answer leaves out.
  - A day left out gets the last quote of its session from `intraday_quotes`, after every fetch of prices or of bars. In the US the session ends at the close, before the post-market.
  - Updates ask again from the first unconfirmed day (at most 40 days back) instead of the usual five; Yahoo's close replaces the quote once it comes. A close that was final stays when Yahoo loses it later.
  - The migration marks the prices of the last 10 days, as it is not known which came from the middle of a session, and makes the next update due at once.
  - "Pobierz brakujące dane" and `fa update-market` fetch the quotes also without a US twin when such a day is open.
- **Rejected:** a column in `prices` (an `ALTER` cannot run twice, as in 0011); filling the gaps only when valuing (quotes are kept for 40 days, so the gap would come back).
- **Consequences:** the last quote can miss the closing auction by a few minutes: on 40 days of the demo it was 0,06 % off the official close on average, 0,25 % at most. Without quotes for the day the day before is carried on, as before. `data_version` includes the table, since a price can change in place.
- **Testing:** the section "the days Yahoo leaves out" in `tests/test_market.py`; a real update on a copy of the demo data.

### D-131 The moment of the US close holds the closing price
- **Date:** 2026-12-22 · **Status:** Accepted (refines D-070, D-113)
- **Context:** 5-minute bars are saved at their start (D-070), so the row at 22:00 is the first bar of the post-market. The estimate took it for the US close, usually within 0,02 to 0,04 %, once 0,38 % off (VT, 18 December 2026); past 10 days it is the only row left of that moment (D-097).
- **Decision:** `intraday.with_us_close` puts the last bar of each finished US session at the moment of its close (13:00 in New York on early-close days). Europe has no post-market; indices and currencies stay as they are.
- **Consequences:** the first five minutes of the post-market are not on the 1D curve. Rows saved before are corrected for the last 5 days by the next fetch.
- **Testing:** `test_the_moment_of_the_us_close_holds_the_closing_price`; on real quotes of 16 to 21 December the twins' price at the close is within 0,05 % of the official one.

### D-132 "Estymacja z USA": early closes in Europe, and funds of one industry
- **Date:** 2026-12-22 · **Status:** Accepted (refines D-113)
- **Context:** London closes at 13:30 in Warsaw on 24 and 31 December, two hours before the US opens. URTH hardly trades in the pre-market, so there was no price of it at that moment and the estimate of MSCI World ETFs stayed off until London's next session, on the 29th. Also "S&P 500 Banks" or "MSCI World Real Estate" got the twin of the whole index, against D-113.
- **Decision:**
  - When the US is closed at the European close and the twin has no quote from the 90 minutes before it, the twin is followed from its first price of the next US session, if that comes within 90 minutes of the open. What futures did before the open is left out. Later than that means the quotes were not saved: the real price stays.
  - More industry words in `NOT_THE_INDEX_RE` (banks, real estate, defence, biotech, infrastructure, water and others). `PARSER_VERSION` 23, so the next sync applies them; `twin:` in `config/instruments.yaml` still wins.
- **Testing:** `test_after_an_early_close_the_twin_is_followed_from_the_us_open`, `test_the_curve_after_an_early_close_follows_the_same_rule`, and more names in `tests/test_instruments.py`.

### D-133 US prices after midnight in Warsaw belong to the day before (shares held directly, and the curves)
- **Date:** 2026-12-22 · **Status:** Accepted (refines D-069, D-070, D-114; completes D-125)
- **Context:** D-069 says that the evening's post-market must not move the new day, but `live.read_live` checked only the local date a quote arrived. With the app open between 0:00 and 2:00 the post-market of US shares moved the new day until the next pre-market (NVDA stood 1,98 % below its close at 2:00 on 18 December 2026), and on a Saturday "Dzisiaj" showed a session of a day without one. The curves had the other half of the problem: they are scaled to the last quote before midnight, a post-market one, while a finished day is valued at the close, so a move after the close shifted the whole day.
- **Decision:**
  - `live.read_live`: the price of a US share or ETF counts when it is from today in New York (`hours.us_day`), as for the twins in D-125. Before that the daily close stands. Currencies and European instruments keep the local date.
  - `portfolio.intraday.by_us_day`, on every read of quotes for 1D, 1T and 1M (`ui.data._saved_quotes`): at midnight a US instrument goes back to its price at the last close, and the post-market after midnight is left out. The estimated curves of D-113 are built from the same quotes, so they end at the tile's price too.
- **Consequences:** a move after the close is on the curve until midnight, then the line returns to the close and moves again from the pre-market (10:00). About 3 ms more per redraw.
- **Testing:** `test_the_us_post_market_after_midnight_is_still_yesterdays`, `test_a_finished_day_ends_at_the_us_close_on_its_curve`, `test_us_prices_count_on_their_new_york_day`, `test_the_curves_follow_the_same_night_rule`; five moments of 18, 19 and 22 December replayed on a copy of the demo data.

### D-134 Currencies the stream leaves out are polled at once
- **Date:** 2026-12-22 · **Status:** Accepted (refines D-069, D-075)
- **Context:** Yahoo's stream sent EUR/PLN and GBP/PLN every few seconds and USD/PLN never (over 40 minutes on 22 December 2026). A ticker the stream is silent about was polled after 5 minutes, and only while an exchange is in session. On the first start of a day everything in dollars was therefore valued at the NBP rate for 5 minutes; on the demo "Dzisiaj" went from −0,72 % to about −0,35 % when the live rate came. At night the rate stood still.
- **Decision:** `LiveFeed._poll_silent_rates`: a currency pair the stream has not sent yet, or not for 2 minutes, is polled in the first step after connecting and then every 2 minutes (the floor of D-069); every 5 minutes while only currencies trade, as in the polling mode. A reconnect does not bring it forward. Shares keep the 5 minutes: until then they stand at their last daily close.
- **Consequences:** at most one small request per silent currency every 2 minutes.
- **Testing:** `test_a_currency_the_stream_leaves_out_is_polled_at_once`, `test_a_reconnecting_stream_does_not_poll_the_currencies_each_time`, `test_a_quiet_stream_at_night_is_fine`; with the real stream on a copy of the demo data the first USD/PLN came 9 s after the start.

### D-135 Compute less on the filter, 1T and 1M, Zwroty and "Co by było, gdyby…"
- **Date:** 2026-12-22 · **Status:** Accepted (R-020; builds on D-111)
- **Context:** a review of what each page still worked out again although nothing it depends on had changed. The figures must stay the same.
- **Decision:**
  - **Filter on Portfel:** a live price changes a part only on its last day, so the quotes are put on the part kept from the history (`slicing.slice_live`). Its flows follow the quotes only when something was bought or sold that day (`traded_on_last_day`); then, and where `apply_live` refuses, the part is computed in full. Dividends, interest and deposits of the day are worth the NBP rate, so they do not need it.
  - **1T and 1M:** a new price rescales every hour of the days an instrument was held, so there are no older hours to keep. They are summed as arrays instead (`intraday.span_totals`), to the same last bit.
  - **"Dzisiaj" by US session:** the session of each day is kept (`today._sessions`).
  - **Zwroty:** the figures are worked out apart from drawing them and kept under a key of everything they depend on (`VIEW_KEY`), as on Portfel. Without a new price the end of the 1D, 1T and 1M curves moves every 5 minutes.
  - **History of XIRR:** all days are solved at once with the same Newton steps (`returns._period_xirrs`). A day that needs the bisection, or a rate above 10 000 %, goes to the plain solver.
  - **"Co by było, gdyby…":** what no control changes (bond series and rates, investments without bank accounts, gains of the lots, currency gains, CPI per day, dividends) is prepared once per data version and shared read-only (`scenarios.Inputs`). The bond parameters used to be read once per bond type.
- **Consequences:** on the demo, before and after: `headline` with a new price and the filter 62 → 44 ms, 1T 75 → 61, 1M 92 → 62; Zwroty without a new price 164 → 86 ms, with one no gain; "Co by było, gdyby…" 145 → 95 ms per rerun and 280 → 110 ms for a new period; the XIRR history of "Maks." 7.6 → 1.7 ms. On a day with a trade the filter costs what it did.
- **Testing:** the fast paths against the plain ones: `test_a_part_with_live_quotes`, `test_money_paid_today_in_dollars_is_a_flow_at_the_nbp_rate`, `test_the_hours_of_a_span`, `test_today_by_us_sessions`, `test_xirr_curve_is_the_plain_solver_for_every_day`, `test_shared_inputs_give_the_lines_of_fresh_ones`; the keys: `tests/test_returns_page.py`, `test_the_page_prepares_its_data_once_until_they_change`.

### D-136 No upload button on charts; menu and chart toolbar on a phone
- **Date:** 2026-12-22 · **Status:** Accepted (R-015; extends D-011, D-072); zoom on a phone narrowed by D-137
- **Context:** a check at 375 px on the demo. The menu opened over the page on the first visit. plotly.js keeps a chart's toolbar always visible on a touch screen, where there is no hover: it covered the legend, and the range buttons of the enlarged chart could not be tapped. The toolbar also had a "Share chart..." button: newer plotly.js shows it by default, and after a confirmation it uploads the chart with its data to `cloud.plotly.com`. Streamlit switches it off in its own charts, but our live charts (D-072) hand the config straight to plotly.js.
- **Decision:**
  - `theme.PLOTLY_CONFIG` turns the button off (`showSendToCloud`) and leaves no address to send to (`plotlyServerURL` empty). Every chart config is built from it.
  - `initial_sidebar_state="auto"`: the menu starts open on a computer and closed on a phone.
  - With `(hover: none)`, the condition plotly.js uses itself, the toolbar is hidden on every chart. A double tap resets the zoom. A laptop with a touch screen and a mouse keeps the toolbar on hover.
- **Consequences:** no PNG export and no full-screen button of a chart on a phone.
- **Testing:** `test_no_chart_offers_to_upload_its_data`; Portfel, Zwroty and the enlarged chart in the browser at 375 px and on a wide screen.

### D-137 On a touch screen the page scrolls over charts; range buttons fit a phone
- **Date:** 2026-12-22 · **Status:** Accepted (extends D-136)
- **Context:** plotly.js takes every touch that starts on a chart for its own zoom and cancels scrolling. On a phone charts are as wide as the page, so a finger mostly zoomed a chart instead of scrolling. "Maks." in the enlarged chart was cut off at 375 px.
- **Decision:**
  - `ui/touch.py`, an invisible script like the one of the rolling digits (D-074), keeps touches on a chart from plotly.js when `(hover: none)`. The browser scrolls, and a tap reaches the chart as mouse events: values and the legend work. One listener on the document covers our live charts and Streamlit's own, which take no code of ours.
  - The enlarged chart (in a dialog) keeps zooming with a finger; there scrolling starts outside the chart.
  - In a chart narrower than 400 px the range buttons are smaller and end at the right edge (`live_chart.fitRangeButtons`); below 290 px (a 360 px phone) "6M" is left out, as the only one that is not a period of the pages.
- **Alternatives:** `dragmode: false` in the figure: the server does not know whether the screen is a touch one, and it would take the zoom from the mouse too. `pointer-events: none`: no values on a tap.
- **Consequences:** an ordinary chart cannot be zoomed on a phone.
- **Testing:** in the browser on the demo at 375 and 360 px with synthetic touch events, and with a mouse on a wide screen; not on a real phone. `test_global_styles_install_the_page_scripts_once_per_run`.

### D-138 The repository is public
- **Date:** 2026-12-22 · **Status:** Accepted (supersedes "the repository is private" of D-065)
- **Context:** while releasing 0.18.3 the repository turned out to be public on GitHub, though the README and D-065 called it private. The user confirmed that it should be.
- **Decision:** the README installs a release with one command, `uv tool install <address of the wheel>`, without signing in to GitHub. The privacy rules stay as they are (D-014): whatever is pushed can be read by anyone at once and may be copied, so the check before a commit matters all the more.
- **Consequences:** publishing on PyPI is still a decision of its own.

### D-139 Tile sparklines: every weekday up to a year, and as wide as their tile
- **Date:** 2026-12-23 · **Status:** Accepted (changes the points of D-078; refines D-095, D-072)
- **Context:** the user found the sparklines of "Wynik w okresie" and "Czy pobiłeś giełdę?" in 3M crude. On Portfel a period over two weeks had a point a week and one over 180 days a point a month: 14 points in 3M, 13 in YTD and 1R, 36 in 3L, on a tile about 200 px wide, next to 85 in 1M and up to 289 in "Dzisiaj". Highs and lows between the points were missing too. Separately, a sparkline kept the width it was first drawn at: after the menu was closed it filled only a part of its tile.
- **Decision:**
  - `ui.data.daily_trend`, shared by Portfel and Zwroty: a period up to a year (366 days) has a point every weekday, a longer one a point a week. Weekends are left out, as in 1T and 1M; the first and the last day always stay. 3M has 66 points, a year about 260, three years about 155. 1T and 1M use it only without hourly quotes.
  - "Rocznie od początku" takes the same steps, in its "Pełny wykres" too, but leaves out the first month after the first deposit: with denser points a few days' result on a yearly basis would flatten the rest of the curve. The chart's note says so. A history under two months shows its last month.
  - `live_chart.followWidth` watches the width of the chart's own place and has plotly.js redraw it to that width. Plotly's `responsive` option hears only the window, not the menu. The viewer's zoom stays.
- **Alternatives:** every second or third day in a year, for less data: it misses highs and lows, and the saving is small. Every day in three years too: over a thousand points on 200 px.
- **Consequences:** a tile sends about 6 KB of data in a year instead of under 1 KB. A redraw with a new price takes as long as before, within the noise of the measurement: 84 → 78 ms in 3M, 83 → 83 in 1R, 88 → 95 in "Maks." (demo data, a PC). The bars of "Skład portfela w czasie" keep their steps.
- **Testing:** `test_a_daily_sparkline_has_every_weekday_and_a_long_one_every_week`, `test_the_sparklines_of_longer_periods_are_not_a_few_corners`, `test_the_annual_rate_leaves_out_the_first_month`; in the browser on the demo: every period, the menu opened and closed, the window resized, the enlarged chart with a zoom, both themes.

### D-140 Messages shown once have a fixed place
- **Date:** 2026-12-23 · **Status:** Accepted (refines D-044, D-060)
- **Context:** the user clicked "Przebuduj bazę z plików" and saw a second, greyed-out row of buttons under the first. Streamlit matches elements between runs by their position. The result of the last import was drawn straight on the page above the buttons; the next run no longer had it, so the buttons moved one place up, and the old row stayed below until the rebuild ended. Gotówka, Obligacje, the CSV section and the reset on Ustawienia drew their messages the same way.
- **Decision:** `ui.components.message_slot()`, a container that keeps its position with or without a message, holds every message shown once above controls. "Przebuduj bazę z plików" also becomes a two-run button with a spinner, as the guidelines ask of long actions; it and "Importuj" are disabled while either works.
- **Consequences:** during a slow run the old message stays, dimmed, instead of the old controls.
- **Testing:** `test_a_message_shown_once_does_not_move_the_controls_below_it`, `test_rebuild_run_draws_a_spinner_button_then_resets`; in the browser on the demo: an import, then a rebuild.

### D-141 "Gdybym zrobił inaczej" in per cent
- **Date:** 2026-12-23 · **Status:** Accepted (extends D-099)
- **Context:** the chart showed only złoty ("Wynik" and "Wartość"). The user asked for the return in % on its axis too.
- **Decision:** a third choice of "Pokaż", "Zwrot %": the cumulative TWR of every line since the start of the period, as "Zwrot" means elsewhere in the app (D-092, Porównanie).
  - **Twój portfel:** the TWR of the page (`twr_index`), so it ends at the figure of "Ile jest dziś wart mój pierwszy tysiąc złotych?".
  - **Alternatives:** `Shadow.growth`, what one złoty put in on the first day is worth. For a price series it is the change of the price in PLN; for "Skarpeta" always 1; for bonds the daily change of the bonds held without the day's flows, the fee and the tax of an early redemption counted as a loss. A debt (D-099) does not touch it.
  - **A line that starts later** leaves the portfolio's line at that day's return, as it does in złoty.
  - **"Po inflacji":** each line over the inflation since its first day, so "Skarpeta" shows the loss of purchasing power. **"Na rękę":** the chart stays before tax (D-105).
- **Alternatives:** the result over the money paid in: the same curves as "Wynik" with another scale, and a meaningless per cent once withdrawals leave little of the money paid in.
- **Consequences:** the order of the lines can differ from the one in złoty, which also depends on how much money was at work and when; the tooltip of "Pokaż" says so. The ranking table is unchanged.
- **Testing:** hand-computed cases in `tests/test_scenarios.py` (money and debt, a late start, inflation, bonds with a deposit and an early redemption); on the page the lines end at the portfolio's TWR, 0 % for the sock and the change of the gold price.

### D-142 The CPU of the whole computer next to the app's own
- **Date:** 2026-12-23 · **Status:** Accepted (extends D-073)
- **Context:** the user runs the app on a Raspberry Pi next to other programs and could not tell which of them was busy. They asked for a tile with the app's own CPU. The tile "Procesor (1 rdzeń)" already showed exactly that, but its label did not say so and it read as the whole computer; the computer's own load was shown nowhere.
- **Decision:** two tiles side by side.
  - **"Procesor: aplikacja":** the old tile, renamed; the same measure and levels (% of one core).
  - **"Procesor: komputer":** every program together, in % of all cores (`psutil.cpu_percent`), read in the same sample as the app's time, 1-minute average. Under it the split "aplikacja · inne programy" in the same unit, so the two parts can be compared although the app's own tile counts one core.
  - **Levels of the computer:** amber from 60 %, red from 85 %: one busy core of a Raspberry Pi's four (25 %) still leaves room for the app.
  - **Five tiles in one row** from 1280 px: at least 9 rem wide instead of 11. The level ("w normie") stands by the value, and under it in a narrow tile, no longer by the label, so labels and values stay in line across the row.
  - **The line under the tiles** says that other programs load the computer when the app itself is fine. The sidebar warning stays about the app only: its advice (live prices, open tabs) does not help against another program.
- **Alternatives:** the app's tile in % of all cores too: directly comparable, but it would stay small however busy the app is (D-073). A list of the busiest programs: `top` does it better, and it would show other programs' names in a finance app. The number of threads moved under "Wątek cen na żywo", to keep four tiles: tried, but the user wanted the tile kept and all of them narrower.
- **Consequences:** psutil now also reads the system's CPU counters, still only locally (R-015). In a container the figure is normally the host's, which is what the question is about. Waiting for the disk (iowait) is not counted as CPU.
- **Testing:** the split, its levels and the unchanged level of the app in `tests/test_diagnostics.py`; the tiles and the line under them in `tests/test_ui_layer.py`; in the browser on the demo.

### D-143 "Majątek": net worth on its own page
- **Date:** 2026-12-23 · **Status:** Accepted (R-022); built in four steps (D-148, D-149, D-150); the forms that add refined by D-156, a second chart added by D-162; the split of the change superseded by D-163; the tile "Zmiana w okresie" by D-171
- **Context:** the user wants one page with everything they own, property above all. Agreed in an interview (`/grill-me`). A flat worth many times the portfolio would hide every investment result if it entered the existing pages.
- **Decision:**
  - **Net worth** = the value of the whole portfolio (XTB, bonds, bank cash) + property, land, cars, physical gold, PPK/PPE/OFE and "Inne" − debts. Every item and every debt has the user's share in %, 100 by default, and only that share counts.
  - **Only on this page.** Portfel, Zwroty, the S&P 500 comparison, the model portfolios and the rest compute exactly as before. The page comes right after Portfel in "Analiza".
  - **Layout:** tiles "Majątek netto" (with the part that is estimated), "Aktywa", "Długi", "Zmiana w okresie"; the chart over time ("Netto" as a line, "Skład" as stacked bars with debts below zero); the share bar; the table of items with value, range, confidence and source; the forms.
  - **"Okres"** works as on Portfel and drives every tile and the chart. It offers 1M to "Maks." (no 1D and 1T, because most items change once a month) and opens on "Maks.".
  - **"Zmiana w okresie" is split** into four parts that add up to it exactly: the result of the investments (as on Portfel, D-103); the change of valuations (property, land, cars, gold, currencies of bank accounts and debts); debt repaid; and the rest, money saved or spent. New borrowing counts in the rest, against what it paid for.
- **Testing:** by hand: a flat for 800 000 zł bought with 300 000 zł from the bank and a loan of 500 000 zł changes nothing on that day, in the sum and in each part; a repayment of 2 500 zł with 1 000 zł of capital gives +1 000 zł "debt repaid" and −2 500 zł in the rest.
- **Not in scope:** tax on a sale, a loan schedule, rent and running costs, returns (TWR, XIRR) on property.
- **Order of building:** (1) the page with values by hand, debts and history; (2) flats with their measured error; (3) garages, premises, houses, land, gold and cars on the Eurostat index; (4) Otomoto, if Q-014 allows. Each step leaves the app runnable.

### D-144 Items, values and debts of "Majątek" in files
- **Date:** 2026-12-23 · **Status:** Accepted (R-011, R-022; follows D-002 and D-027); built (D-148, D-149, D-150)
- **Decision:**
  - **Items** in `data/config/assets.yaml`: id, name, kind, share, "mam od", "sprzedane", the method of valuation, and what the kind needs (county, district, area, weight, make, model, year). **Dated amounts** in `data/manual/asset_values.csv`: known values of assets and balances of debts, with a note. Both are projected by `fa sync`, in its fingerprint, and offered with the other manual files on "Importy". Bad rows become import issues, never a crash.
  - **Kinds:** flat, house, garage, commercial premises, building plot, farmland, car, physical gold, PPK/PPE/OFE, other. PPK/PPE/OFE and other have values by hand only; so do forests and other land, entered as "Inne".
  - **By hand:** a value holds until the next one, like a bank balance (D-027).
  - **Debts:** a balance holds until the next one; PLN, EUR, USD, GBP or CHF at the NBP rate of the day. A debt can be linked to an item. There is no schedule: rates, overpayments and variable interest would be a project of their own.
  - **History:** an item is on the chart from "mam od" to "sprzedane", its value carried back by the market. When a linked debt has no balance that early, the page says that the net worth of that time is overstated.
  - **Reminders** when a value or a balance by hand has grown old.
- **Consequences:** the files hold private data and stay in the git-ignored `data/` (D-014). `fa demo` gets synthetic items.

### D-145 Flats valued from the public register of prices
- **Date:** 2026-12-23 · **Status:** Accepted (R-022); built, with its rules settled in D-149
- **Context:** the user wanted the median of similar flats by city, district, size, new building and standard. No open source knows the standard or the year of construction, and the district improves the estimate only a little (16 % → 14 %, see *Integrations research*).
- **Decision:**
  - **Source:** sales from the RCN, medians computed locally. Where the RCN has too few, the county median of GUS; as a last resort the Eurostat index for Poland. The page names the source and its month.
  - **Compared with** free-market sales of whole flats on the **secondary market**, always, for new buildings too: that is where the owner would sell.
  - **Level:** the median per m² of flats within ±25 % of the size over the last 12 complete months, in the chosen "Dzielnica lub okolica" when it has at least 15 of them, otherwise in the whole city. County and size are required, the district is optional, the address is never asked for.
  - **Change over time:** once a month, by the median of the whole city over 3 complete months. Quarterly GUS medians carry it further back, where the RCN has gaps.
  - **Known value** (optional: the purchase price, a valuation, one's own opinion, with its date) replaces the level and moves with the same index. It is how the standard and the age of the building enter. With several, the newest one before the day counts.
- **Alternatives:** the district's own median over 3 months: jumps of 2–5 % a month by the mix of flats sold. A percentage for the standard: no honest source. The primary market for new flats: a drop on the day of switching, about a quarter in one city checked.
- **Privacy (R-009, R-015):** the app always downloads the whole county, so only its code leaves the machine. Of each sale it keeps price, size, date, market and cadastral area; no names of notaries, no addresses. Online mode refreshes about once a month, offline only on request (D-031). Network code stays in `market/`.
- **Consequences:** a new market cache table; the first download of a large city is some tens of MB, later only recent months, read again because deeds arrive late. It has to be read in pieces for a small computer (R-020).

### D-146 Automatic values of the other items
- **Date:** 2026-12-23 · **Status:** Accepted (R-022); built, with its rules settled in D-150. The monthly median of Otomoto offers is Superseded by D-155
- **Context:** the user asked for both ways, by hand and automatic, for everything. Medians are useless for some kinds: the register has no size of houses, and building plots miss by 36–59 %.
- **Decision:**

  | Kind | Starts from | Moves with |
  |---|---|---|
  | Garage | county median price, or a known value | flats in the county |
  | Commercial premises | county median per m², or a known value | flats in the county |
  | House, building plot | a known value, required | flats in the county |
  | Farmland | a known value; without one, the county median per ha, only where its measured typical error is at most about 35 % | farmland prices of the voivodeship, by soil class when given |
  | Car | the median of Otomoto offers for make, model and year | the same, once a month |
  | Physical gold | weight of pure gold × the NBP price (D-104) | the same |

  - **Car without Otomoto** (terms not confirmed, no answer, too few offers): a known value × the Eurostat index of used cars × (1 − 12 %) a year for age, the 12 % editable per car. Published estimates of 48–60 % lost in five years mean 12–17 % a year. Example: 80 000 zł, a year later with the index at −10 %: 63 360 zł.
  - **Otomoto** means asking prices, usually above the selling price; the page says so. Only ordinary list pages that robots.txt allows, at most once a month per car. Choosing this method sends make, model and year; the form says it before the first request.
- **Alternatives:** a ready link to the offers and a value typed in by hand: the way out if Q-014 ends with "no". Farmland moved like building land: another market.
- **Consequences:** a change of Otomoto's pages breaks that source; the car then falls back and the page says so.

### D-147 Every automatic value shows how far to trust it
- **Date:** 2026-12-23 · **Status:** Accepted (R-022); built, its limits settled in D-149
- **Context:** the user wants people to know which figure can be trusted and by how much.
- **Decision:**
  - Each automatic value comes with a **range** and a **confidence** in words, e.g. "640 000 zł, zwykle 545–735 tys., pewność: średnia" for a typical error of 15 %.
  - **The app measures the error itself**, on the sales it has downloaded for the user's county: the median of the others against each price in a sample, and for known values the properties sold twice. It is refreshed with the data. Fixed figures from a few cities would not fit other places and would grow old.
  - **Where it cannot be measured** the page says so and gives the lowest confidence: a car on the Eurostat fallback, a county with too few sales. A car from Otomoto shows the spread of the offers, which is not an error against selling prices.
  - Next to the total stands the part of the net worth that is estimated.
- **Open details for the build:** the limits between the levels of confidence, and the wording of the tooltip, which has to say that half of the errors are larger than the range.
- **Testing:** synthetic sales with a known spread give the expected error; too few sales give "nie da się zmierzyć".

### D-148 "Majątek" step 1: the rules of values by hand
- **Date:** 2026-12-23 · **Status:** Accepted (R-022; settles details of D-143 and D-144)
- **Context:** step 1 of D-143 is built: `sources/assets.py`, `portfolio/net_worth.py`, migration 0017 and `views/net_worth.py`. The build met cases the interview had not.
- **Decision:**
  - **Before the first amount** the first one is carried back, for assets to "mam od" and for a linked debt to the first day of its asset. The page names those items, and for a debt says that the net worth of that time is overstated. A debt without a link starts with its first balance.
  - **Sale:** an item is not held on the day "sprzedane", like a closed lot (D-019). An amount dated on that day is the price it was sold for and counts on the last day held, so a gap to the last value is a change of valuation, not money saved. Later amounts are ignored.
  - **Repaid debt** is a balance of 0; the debt does not end with its asset. A flat sold for 800 000 zł, of which 300 000 zł repays the loan, gives +300 000 zł "debt repaid" and −300 000 zł in the rest.
  - **Result of the investments** is measured as on Portfel, without bank accounts and from the first deposit (D-126). When the period starts on that very day, "Zmiana w okresie" counts from the deposit too, so it can differ from the chart by that day's result.
  - **An item that cannot be counted** (no amount, no NBP rate, no day held) is left out with a warning, never counted as 0. A debt whose asset is missing in the file stays, without the link: dropping it would overstate the net worth.
  - **`assets.yaml` with any error is never rewritten** by the app: a save would drop the entries it could not read.
  - **Reminders:** a value older than 365 days, a balance older than 90.
  - **NBP rates** are fetched from the first day an item is held; index prices are not, so an old flat does not download decades of them.
- **Consequences:** paying into a PPK or buying more gold raises the item's value, so it shows as a change of valuation; the tooltip says so. Separate payments would need a cash flow per item, which step 1 does not have.
- **Testing:** the cases of D-143 and each rule above by hand (`tests/test_net_worth.py`), and the four parts against the total over random periods.

### D-149 "Majątek" step 2: the rules of flats valued from public prices
- **Date:** 2026-12-23 · **Status:** Accepted (R-022; settles details of D-145 and D-147); when the names of areas are downloaded refined by D-157; "Downloads" and what tells a flat sold twice Superseded by D-160
- **Context:** step 2 of D-143 is built: `market/property.py`, `portfolio/appraisal.py`, `sources/places.py` and migration 0018. The register turned out to have gaps, late deeds and counties with two sales a month.
- **Decision:**
  - **Index of the county:** the median per m² over a window that ends with each month: 3 or 6 months when it holds 200 sales, 12 months when it holds 60. A shorter window with fewer sales jumps by 3 % a month from noise alone. Only the register's last unbroken run of months counts; GUS and then Eurostat add the months before and after it, averaged over the same window and scaled to meet it. An index that has no month in common adds nothing.
  - **Complete months:** the newest one with at least half of the usual number of sales, because deeds reach the register up to three months late.
  - **Level:** the sales of the last 12 months, each brought to the prices of today by the index before the median is taken. The smallest place with 15 similar ones: cadastral area, commune or district, county; then the GUS median of the size, from its last four quarters.
  - **Known value older than the prices:** one from more than 12 months before the first price cannot be moved by them: a purchase price of 2003 held still until 2010 would make half of today's value. It holds on its own day, a straight line leads to the first month of prices, and from there the median counts, or a later known value. The page says so.
  - **Error:** the median of the misses, next to the one that one in five exceeds. For a median: up to 400 of the similar sales, each against the others, never against another sale of the same flat, at least 10. For a known value: flats sold twice at least half a year apart, of the same size, as far apart in time as the known value is old (up to 2 years, 2 to 4, longer), at least 30 pairs.
  - **Confidence:** high up to 10 %, medium up to 25 %, low above or when it cannot be measured.
  - **An item that cannot be valued** keeps the amounts typed in and a sentence that says why; it does not disappear from the net worth.
  - **Downloads:** history from 2018, a quarter of a year per request, newest first, each quarter saved as it arrives, so an interrupted download goes on. Then every 30 days the last 12 months again, in one transaction. After the sale of the last flat in a county, once more up to that day. A failed source is an error on "Dane rynkowe" and never stops the share prices.
  - **A flat sold twice** is recognised by a hash of its id in the register; the id itself, which leads to a land register, is not stored.
  - **Names of counties and communes** ship with the app (`resources/places.csv`, built from the GUS list of units), so the form works offline. Names of cadastral areas come from GUGiK, only for areas with 15 sales a year; where a city has districts, the districts are offered instead, because its areas have only numbers.
- **Checked on the public register, 2026-12-23:** made-up flats in three counties. Kraków: 38 578 sales in 29 s, about 14 600 zł/m² (GUS: 14 278 a year earlier), typical error 13–16 % from the median and 10 % from a known value of 2021. Powiat tatrzański: 818 sales, error 15–26 %. Powiat grójecki: 588 sales, one size without 15 similar sales uses GUS, and a known value has no measured error.
- **Consequences:** the first download of a county takes about 20 to 40 s. A flat in a county missing from the register (Gdańsk) uses GUS, about a year late, carried on by the index for Poland. For a value known more than about 8 years ago the measured error is probably too small: the register has no pairs that far apart.
- **Testing:** hand-computed cases, a synthetic county with a known trend and spread, and random broken data (`tests/test_appraisal.py`); fake servers for the downloads (`tests/test_property_market.py`).

### D-150 "Majątek" steps 3 and 4: the rules of the other kinds, and a link to car offers
- **Date:** 2026-12-23 · **Status:** Accepted (R-022; settles details of D-146, follows D-149); "Link to offers" and "never requests the page" are Superseded by D-155; the source of the sales by D-160
- **Context:** steps 3 and 4 of D-143 are built. Q-014 ended with "no": Otomoto's terms do not allow a program to read its pages.
- **Decision:**
  - **One set of rules** for index, level, error, windows, old known values and sales (D-149); `appraisal.KINDS` lists only what differs by kind.
  - **Garage:** the median price of a whole garage; its size in the register is sometimes that of the whole hall, so it is never used. **Commercial premises:** shops and offices within ±50 % of the size. **House and plot:** only from a known value. All of them move with the flats of the county, so its flats are downloaded too.
  - **Farmland:** parcels used as arable land, of 1 ha or more and not meant for building, over 36 months; the median counts only when its typical error is at most 35 %. It moves with the yearly GUS price of the voivodeship by soil class, from 1999; years a class lacks come from all land.
  - **Size of parcels:** the register has hectares in most counties and m² in some. The unit is decided once per download, on everything read (a median above 20 means m²). With fewer than 10 parcels it cannot be told, so nothing new is stored and what is there stays.
  - **Gold:** grams of pure gold times the last NBP price, a market price with high confidence and no range. Amounts typed in do not count, except the price of a sale. The explanation says that a dealer pays less.
  - **Car:** a known value moved by the Eurostat index of used cars, which starts in 12.2014, and lowered by its age each month (12 % a year, editable). Before the index only the age counts. Its error cannot be measured, so confidence is low.
  - **Link to offers:** built from make, model and year, opened only by a click. The app never requests the page; the text next to the link says what the click sends and that these are asking prices.
  - **"Pobierz ceny"** shows only when something was never downloaded, or gold is held from before the first stored price. A county that was read and has no such sales asks for a known value instead of another download.
  - **Migration 0019** makes the two wealth tables anew instead of altering them: they are a projection of files, so the next sync fills them.
- **Checked on the public register, 2026-12-23,** with made-up items. Kraków: garage 101 000 zł (226 sales, typical error 28 %), premises 15 200 zł/m² (35 sales, 21 %), house and plot from a value of 2021 with errors of 22 % and 34 %. Powiat grójecki: farmland 94 000 zł/ha (256 sales, 30 %; GUS gives 74 000 for the voivodeship); no garages sold, so a known value is asked for.
- **Consequences:** the prices of houses and plots are moved by flats, which can drift apart from them over the years. Farmland prices are a year's average placed at its end, so they lag by about half a year. A house or plot bought before 2009 has no prices to move it that far back and says so.
- **Testing:** each kind by hand (80 000 zł, a year later, index −10 %: 63 360 zł), random broken data for every kind, and a test that the app never requests the offers page.

### D-151 "Majątek": files edited by hand, zeros, and downloads that fail (fixes from a review)
- **Date:** 2026-12-23 · **Status:** Accepted (R-022; adds to D-144, D-149 and D-150); more of the same in D-165
- **Context:** an independent review of the whole feature, before it is merged, found states in which a row of the user's file could be lost, the page could crash or prices could disappear.
- **Decision:**
  - **Files edited by hand:** "Majątek" syncs when it opens and `assets.yaml` or `asset_values.csv` differs from the last sync. The table of saved values is built from the file, not from the database, because saving replaces the whole file; a file with a bad row (a future date among them) locks it. A file changed while the table is open is read again and the edits are asked for once more.
  - **Adding a row to a CSV** puts each value under its own column, whatever their order (also for balances and bonds). A values file that is not UTF-8 or lacks a column stops the forms before anything is saved, so no item is left without its value.
  - **0 for a thing valued automatically** is no price to start from. The form refuses it and points to "Sprzedane"; written by hand it is reported in "Uwagi do majątku".
  - **Dates and shares that only the file can hold** (a sale agreed for next month) fit the form instead of breaking it.
  - **An empty answer** of the register about a range with 10 or more stored sales, or of GUS about a series already stored, is an error: the prices stay and the next update asks again.
  - **Share prices do not wait for property prices:** the daily update makes prices, rates and the CPI visible before it starts the register, which can take minutes for a large county.
  - **The daily update** counts its own last run in this process too. With only "Majątek" and no portfolio nothing newer is written to `fetch_log`, and it would start again every few seconds.
  - **"Pobierz ceny"** stays after a failed first download, and also fetches the prices of gold already sold.
- **Testing:** one test for each of these.

### D-152 "Gotówka": saving the table of balances loses no row of the file
- **Date:** 2026-12-23 · **Status:** Accepted (R-007; adds to D-053, follows D-151)
- **Context:** the table of "Zapisane salda" was filled from the database, and saving it replaces `cash_balances.csv`. So a save silently deleted the rows the database did not have: one dated in the future, which the sync skips, and one added to the file by hand since the last sync. The review of D-151 found the same on "Majątek".
- **Decision:**
  - The table is built from the file, read with today's date. A row dated in the future is therefore a bad row, and any bad row locks the table, as in D-053.
  - "Gotówka" syncs when it opens and `cash_balances.csv` or `accounts.yaml` differs from the last sync (`sync.cash_changed`). The accounts count too: a balance added by hand may belong to an account added by hand.
  - A file changed while the table is open is read again and the edits are asked for once more. The click on "Zapisz zmiany" that comes after such a change saves nothing.
  - Two accounts with the same name and currency, possible only in a file edited by hand, are shown with their ids.
  - Both pages use one table, `ui/saved_rows.py`.
- **Consequences:** while the file has a row dated in the future, balances are changed only with the form or in the file.
- **Testing:** both lost rows, a file changed before the click, and accounts with one name, on the page with a stand-in for typing into the table; each test fails on the old page.

### D-153 "Obligacje": deleting a purchase never removes another one
- **Date:** 2026-12-23 · **Status:** Accepted (R-008, R-011; adds to D-026, follows D-152)
- **Context:** the list of "Zapisane zakupy" and its row numbers came from the database, but "Tak, usuń" counted rows in `bonds.csv`. After a row was inserted, moved or removed by hand, another purchase was deleted, while the message named the chosen one.
- **Decision:**
  - The page syncs when it opens and `bonds.csv`, `bond_series.yaml` or `accounts.yaml` differs from the last sync (`sync.bonds_changed`), as "Gotówka" does.
  - What the user picks and confirms is kept as the whole purchase, not as a row number. `bonds.delete_lot` deletes only when that row of the file still holds this very purchase: account, series, date, quantity and note.
  - When the file changes between the choice and the confirmation, nothing is deleted, the choice is cleared and the page says why.
  - The purchase is named with its account: the same purchase can be on two accounts.
- **Consequences:** the purchase is not looked for in other rows of the file, so after such a change the user chooses again.
- **Testing:** the file changed before the page opens, before "Usuń" and before "Tak, usuń", every row removed, and files that cannot be synced; each test fails on the old page.

### D-154 CSV files edited by hand: future rows, other encodings, columns of the user's own
- **Date:** 2026-12-23 · **Status:** Accepted (R-007, R-008, R-022; adds to D-027, D-151 and D-152)
- **Context:** three gaps in reading `cash_balances.csv`, `bonds.csv` and `asset_values.csv`, found while D-152 was built. A row dated in the future was skipped and stayed skipped after its day, because the sync compares only the files. A balances or bonds file saved in cp1250 raised an error that stopped the whole sync and the page. "Zapisz zmiany" wrote only the app's own columns, so one added by the user was lost without a word.
- **Decision:**
  - **Rows dated in the future:** the sync notes the earliest such day of each file (`future_rows`, migration 0020). From that day on the next `sync` rebuilds, although no file changed. Every page that shows figures asks about it when it opens (`sync.rows_due` in `require_database`), so the row also reaches Portfel without a visit to Gotówka.
  - **A file not in UTF-8** is a problem reported for that file, as for `asset_values.csv` (D-151); the other files are read. The app does not guess the encoding: a wrong guess would change the user's letters at the next save. While a balances or bonds file is not UTF-8 or lacks a column (`manual_csv.file_problem`), its page shows only the reason, so no form can write to it.
  - **Columns of the user's own lock the table** on "Gotówka" and "Majątek", which names them. So do filled cells under no header, such as the rest of a note with an unquoted comma. Empty columns left by a spreadsheet do not. Keeping the columns through a save was rejected: the table does not show them, so a changed or deleted row would silently keep or lose a cell the user cannot see. The form still adds rows and leaves the columns in place (D-151). `bonds.csv` has no such table; its rows are added and deleted one by one, which keeps every column.
- **Consequences:** while a balances or bonds file cannot be read, its rows are missing from every figure, where before the old figures stayed and the sync failed. The parser versions go up by one, so the first sync after the update rebuilds the database and picks up rows whose day has already passed.
- **Testing:** `tests/test_manual_files.py` for all three files, with the sync run "yesterday" on a row dated today, on Gotówka and Portfel too; a file saved as cp1250 between filling in a form and the click; the locked table on both pages. All fail on the old code, except the encoding of `asset_values.csv`, which D-151 had settled.

### D-155 "Majątek": the price of a car from offers, read on a click
- **Date:** 2026-12-23 · **Status:** Accepted by the user (R-022; supersedes the car row of D-146 and the link of D-150, revisits Q-014); where the forms stand refined by D-156.
- **Context:** the user pointed out that Otomoto's terms allow reading offers with a program. Point 16 (in force since 2026-02-01) allows taking and reusing "an insubstantial part" of the list, but not repeated and systematic downloads; point 15 asks for consent for downloading materials. Art. 7 of the act on the protection of databases (Dz.U. 2024 poz. 1769) says that the owner of a public database cannot forbid taking an insubstantial part, and that a contract saying otherwise is void in this. This is our reading, not legal advice.
- **Decision:**
  - **Only a click asks** ("Sprawdź ceny ofert"): never a page that opens, the daily update, "Pobierz ceny" or a command. As an explicit request it works in offline mode too (D-031).
  - **One ordinary list page**, allowed by `robots.txt`: the newest 32 undamaged cars of that make, model and year. The same car is asked about once a day while the app runs. A plain client name, no cookies kept, no second try; a refusal is shown and nothing tries to get around it.
  - **What leaves the computer:** make, model and year. **What is kept:** the median, the middle half and the number of offers, in the note of the amount. No offer is stored, shown or logged.
  - **The user decides.** The median is a suggestion in an editable field; "Zapisz wartość auta" writes it to `asset_values.csv` as a value the owner knows, so D-150 moves it on with the index and the age. No new table and no change in the model: the history of values stays in the user's file (D-002).
  - **No price rather than a wrong one:** the service drops a model it does not know in silence and lists the whole make, so the page's own list of filters must name the model, and each offer counts only with that make, model and year, in PLN. Fewer than 5 offers give no price.
  - **Honest about its worth:** the page says that these are asking prices, usually above the selling price, and that mileage and condition do not count. The confidence of a car stays low. A car whose newest value is older than 180 days gets a reminder.
  - **Where:** a block of its own for cars valued automatically, and in the forms that ask for a known value of a car.
- **Alternatives:** a monthly download (repeated and systematic, so against point 16); a table of medians in the market cache (a second place for values, out of the user's hands); OLX (forbidden without written consent; 21 of 52 cars on its first page were links to Otomoto).
- **Checked 2026-12-23:** a made-up Škoda Octavia of 2019: 32 offers of 192, median 48 300 zł, the middle half 39 800–59 200 zł. The 32 offers in the default order, with paid ones first, gave 49 800 zł. A price given without VAT is shown with the tax added, and so it is read.
- **Consequences:** a change of the page breaks the reading; the app then says so and leaves the link to the same list.
- **Testing:** made-up pages, answers with random parts broken, and a test that nothing but the forms calls the download (`tests/test_offers.py`); the clicks on the page (`tests/test_net_worth_page.py`).

### D-156 "Majątek": a window that adds, with a form for each type, and an amount field with grouped thousands
- **Date:** 2026-12-24 · **Status:** Accepted by the user (R-022; refines the layout of D-143 and where the forms of D-155 stand; the forms left on the page moved to a window, and the button below the figures, by D-158); the button that saves changed by D-171
- **Context:** the user did not notice that the form for a flat could also add a car: the kind was hidden in a list. Amounts showed as "1234567,89", which is hard to read.
- **Decision:**
  - **One button "Dodaj"** at the top of the page, also when the page is empty, opens a window. It first shows the ten kinds and "Kredyt lub pożyczka" as buttons, then only the fields of the chosen one; "Zmień typ" goes back. The two blocks that added items and debts leave the page. Defaults, checks, notes about what is sent and the order of writing the files stay as they were.
  - **The window outlives a run of the whole page.** What it shows is kept in the session (`PAGE_DIALOG`), so "Sprawdź ceny ofert" and a refresh of the data draw it again with everything typed. Closing it, saving, or going to another page ends it. While it is open, `main.py` starts no rerun of its own (`DIALOG_OPEN`), new files from the inbox included.
  - **The window has one title for both steps**, and a heading inside names the type ("Dodaj samochód"). Streamlit takes a dialog with another title for another dialog, and changing it would need a run of the whole page.
  - **Amounts** are typed in `ui/money.py`: a text field that rewrites the amount as "1 234 567,89" when the user leaves it, and counts in `Decimal`. It never guesses: "700.000" could be seven hundred or seven hundred thousand, so it is refused with a hint, and a wrong amount stops the save.
  - **Forms as fragments:** the amount field cannot stand in `st.form`, so the forms on the page are fragments, and typing does not compute the page again. As such a form does not see the rest of the page, every save checks `asset_values.csv` once more (D-151, D-154).
- **Alternatives:** the kind as large buttons on the page: every form would still push the figures away. `st.number_input` with a format: it cannot group thousands.
- **Consequences:** Enter in a field no longer saves; the button does. Going back to the types empties the form.
- **Testing:** the fields of every type, going back, closing, another page, a wrong amount, offers inside the window (`tests/test_net_worth_page.py`); the amounts (`tests/test_money_input.py`).

### D-157 "Majątek": neighbourhoods are read while the form is filled in
- **Date:** 2026-12-24 · **Status:** Accepted by the user (R-022; refines D-149, follows D-031); "about the last year" and "The history follows with the item" are Superseded by D-160
- **Context:** "Dzielnica lub okolica" filled only after the item was saved and the prices downloaded, so the user had to come back and change the flat.
- **Decision:**
  - **When a county is chosen for a flat**, in the window or in the change form, the app reads its flat sales of about the last year and the names of its busy areas (`market.update.update_county_areas`): 5 or 6 requests and the names. A city with districts needs nothing, because its districts ship with the app.
  - **Online at once, offline on a click** ("Pobierz okolice"), as D-031 says. Only the county's code, codes of areas and dates leave the computer, and the form says so. Opening the page on a saved flat downloads nothing by itself.
  - **One automatic try per county and session.** After a failure the form shows the reason and a button to try again. While another update runs, the form does not wait for it. "Całe miasto lub powiat" can always be saved.
  - **`fetch_log` gets the source `uldk`**, key the county: it marks a county the form asked about, whose sales may reach back only a year, and holds the day its areas were last named. The list counts as complete for 30 days.
  - **The history follows with the item.** A flat in such a county counts as waiting for prices until its sales from 2018 are there, so "Pobierz ceny" (or the daily update online) reads only the older quarters and does not repeat the last year.
- **Alternatives:** the whole history at once: 20 to 40 s in the middle of a form. Names of all areas shipped with the app: most have too few sales to be of use.
- **Consequences:** the form waits a few seconds under a spinner; what is typed meanwhile is kept and handled after it. The download shows no steps, because drawing them would stop it at the next key typed.
- **Testing:** fake servers (`tests/test_property_market.py`); the form online, offline, after a failure and during another update (`tests/test_net_worth_page.py`).

### D-158 "Majątek": a second window, "Zaktualizuj", for everything about an item already there
- **Date:** 2026-12-24 · **Status:** Accepted by the user (R-022; refines the layout of D-143 and D-156, and where the forms of D-155 stand); a tab for flats added by D-171
- **Context:** below the figures stood four blocks: "Zapisz nową wartość", "Ceny ofert auta", "Zapisane wartości" and "Zmień lub usuń składnik". The user could not tell what "Zapisz nową wartość" was for, since it listed only things already entered, nor which block to use for what.
- **Decision:**
  - **A button "Zaktualizuj" next to "Dodaj"**, shown once there is an item or a debt, opens a window. The user chooses the item first, then sees four tabs about it alone: "Nowa wartość" ("Nowe saldo" for a debt), "Historia kwot", "Dane" and "Usuń". The page keeps only figures.
  - **Car offers belong to the new value**: the median goes straight into the amount field, with the day of the offers, instead of a form of its own.
  - **The history shows the amounts of one item.** The file holds those of all items, so a save puts the others back as they were; a row that cannot be read, of any item, still locks the table (D-152, D-154). All amounts at once stay available as a CSV on "Importy".
  - **Every tab is drawn on each run**, so what was typed in one is kept while the user looks at another.
  - **Both buttons stand under the table "Składniki i długi"**, not at the top as D-156 had it: the user mostly comes to look and seldom adds. The table and its reminders of old amounts are where the need shows. The message after a save stands with the buttons. On an empty page they follow the introduction, and only there "Dodaj" is a primary button.
  - Both windows share `PAGE_DIALOG` and the closing of D-156 (`wealth_forms.close_window`).
- **Alternatives:** clearer names for the four blocks: the page would still be long and the choice of an item repeated in each. Clicking a row of the table: a hidden way in, and the table also lists the portfolio and bank accounts.
- **Consequences:** changing the amounts of several items at once takes the CSV or one window per item.
- **Testing:** the tabs of an item and a debt, a new balance, the history that keeps the others, locked files, offers inside the window (`tests/test_net_worth_page.py`).

### D-159 "Majątek": a new flat is asked about its market and whether it is finished
- **Date:** 2026-12-24 · **Status:** Requested by the user (R-022; refines the form of a flat of D-156); what finishing cost is shown since D-164; the second amount is the price with the works, counted from the purchase, since D-174
- **Context:** a flat bought from a developer has two values: the price in the shell state and, later, the value once finished. The form had one optional amount and the second had to be added afterwards, so the user did not know which one to enter. Some flats are still unfinished.
- **Decision:**
  - **"Rynek" in the form of a flat**, both ways of valuing: secondary (the default) keeps the single amount. Primary asks for the developer's price, required, and for "Stan mieszkania": finished asks also for the value of the whole flat and its day; "Stan deweloperski" asks for nothing more.
  - **Both amounts go to `asset_values.csv`** with the notes "stan deweloperski" and "z wykończeniem". Nothing about the market is stored in `assets.yaml`: the valuation already moves from the newest known value (D-146) and needs no more. The change on the day of finishing shows as a step.
  - **The developer's price may have a day of its own**, as it is often agreed long before "Mam od"; empty means "Mam od".
  - **The form refuses** a finished value below the developer's price (most likely the cost of the works alone) and a finishing day not after the day of that price. It says that the works need not raise the value by what they cost, and suggests no figure.
- **Alternatives:** adding the cost of the works to the price: it is what was spent, not what the flat is worth. A suggested uplift: measured only in one city, where the register does not tell the standard of a flat.
- **Consequences:** the market is asked only for flats; a house from a developer takes its later value in "Zaktualizuj".
- **Testing:** both ways of valuing, an unfinished flat, wrong or missing amounts and days (`tests/test_net_worth_page.py`).

### D-160 "Majątek": sale prices come from the state's files for whole voivodeships
- **Date:** 2026-12-24 · **Status:** Requested by the user (R-022; supersedes "Downloads" of D-149, the source of the sales in D-150 and the split of the history in D-157); what the form of a flat leaves to download refined by D-165
- **Context:** flats in many big cities got no measured error and low confidence, although thousands are sold there every year. The map service of the register (WFS) hands over only rows with a point on the map: for example 51 of Poznań's 32 677 second-hand flats since 2018. The user asked for something that works in every city, not a list of sources per city.
- **Decision:**
  - **One source for all of Poland:** GUGiK's Parquet files of the register, one for a voivodeship and kind of property (`market/register.py`). The county decides which file; nothing is configured. They are the same register, so no city needs a source of its own.
  - **Only the needed columns are downloaded**, by ranges of bytes: the index at the end of the file first, then the columns, in parts of 2 MB over 4 connections, all in memory. Addresses, notaries and points on the map stay on the server. A file replaced half way is an error, not a mix of two.
  - **The whole history since 2018 is replaced at once**, every 30 days while something is held there. A file read for one county or kind is read for every other that needs it. Houses and parcels are other files, read only for somebody who has one.
  - **An answer with fewer than half of the stored sales** (10 or more) is an error and the stored ones stay. The first file of a county is not measured against what an older source left, or it could be refused for ever; only an empty answer is.
  - **No market in the register** (Poznań: nearly all flats): a sale by a private person counts as second-hand. Only where the marked sales of private sellers in the county, 30 or more, are second-hand in at least 80 %; elsewhere only marked sales count.
  - **No price of the flat itself:** the price of the deed, when the deed is about that one unit. A place in a garage in the same deed rules it out.
  - **The same flat sold twice** is known by the id of its building, size, floor and number of rooms, because the id of a unit in the register names only the building. An id without a cadastral area tells nothing.
  - **The form of a flat** (D-157) downloads the same file, so a flat saved after it has its prices at once.
  - **Migration 0021** forgets when the register was read, not the sales: they stay in use until the files replace them.
  - `pyarrow` becomes a declared dependency; it was installed already, as a part of Streamlit.
- **Measured** on 77 counties (Wielkopolska and Mazowsze), second-hand flats since 2018:
  - sales 91 448 → 227 504; counties with an index of their own 35 → 55, with one that reaches 2018–2019 0 → 42; with 20 or more flats sold twice at least two years apart 3 → 34.
  - Poznań: index from 2018-03, typical error of a known value 11 %, one in five above 27 %.
  - The rule of the private seller, checked on sales with a marked market: right in 94 % when counties are weighted by where it is used, 96 % in Poznań, but 39 to 72 % in five counties around Warszawa and Płock. Hence the check of each county. A new flat sold by a person costs about 13 % less per m² than a second-hand one.
  - The price of a deed about one unit equals the unit's own price in 88 % of the rows that have both and is more than 5 % higher in 7 %.
- **Checked in the app, 2026-12-24,** with made-up items on a copy of the demo data. The form: Radom 30 s, Poznań 20 s, both with their areas by name. A flat in Poznań with a value of 2021: checked on 483 flats sold twice, typical error 11 %, one in five above 23 %. Łódź: 15 % and 33 %; plots there 57 %, so low confidence. Houses and parcels of świętokrzyskie: 4 MB in 6 s and 12 MB in 13 s. The memory of the download and reading of Warszawa's flats peaks at about 300 MB.
- **Alternatives:** the city's own files (Poznań has them): another format for every city and none for most. GeoPackage files per county: up to 533 MB, with the maps. The WFS with a second question for the rest: it does not hand the rest over.
- **Consequences:** a download of 2 to 56 MB for each voivodeship and kind, about 5 to 60 s, once a month. Holes in the register itself stay and GUS covers them: Warszawa has few sales in 2021–2022, Łódź hardly any in 2020, 2022–2023 and most of 2025. Counties with hardly any sales keep the medians of GUS, and the page says that the error cannot be measured.
- **Testing:** files made in the tests and a fake server of ranges (`tests/test_register.py`); planning, refreshing and the migration (`tests/test_property_market.py`, `tests/test_property_kinds.py`).

### D-161 "Majątek": the error of a value is explained in złoty
- **Date:** 2026-12-24 · **Status:** Requested by the user (R-022; refines the wording of D-147, not how the error is measured)
- **Context:** the page said "w połowie przypadków błąd był większy niż 11%". The user asked twice what that means and how it was defined.
- **Decision:**
  - **Each value** says how far real prices were from the calculated ones for half of the checked sales and for one in five, and what range of the whole item that gives, in thousands of złoty.
  - **One paragraph under all of them** says how it is checked, with an example in made-up numbers for a value of the user's own, and a sentence for a median. It says that the error has no direction and that the register does not know about renovations.
  - The tooltips of "Zwykle między" and "Pewność" use the same words: "typowa pomyłka", half smaller and half larger.
- **Alternatives:** only a tooltip: the sentence itself would stay unclear.
- **Testing:** both ranges and the paragraph on the page, and an error above 100 % (`tests/test_net_worth_page.py`).

### D-162 "Majątek": a large chart of the things typed in, without the portfolio
- **Date:** 2026-12-24 · **Status:** Requested by the user (R-022; extends the layout of D-143); the sentence above the chart superseded by D-163
- **Context:** the user wants to see how the value of the things they typed in on this page changed over time, without the portfolio. The chart of the whole net worth mixes both.
- **Decision:**
  - **A chart of its own**, "Majątek bez portfela w czasie", above the chart of the whole and taller (480 px against 360).
  - **What counts:** the assets typed in on this page, each at its share. The whole portfolio is out: XTB, treasury bonds and bank accounts, which have their own pages.
  - **"Razem"**: the value day by day; with a debt, a second, dotted line shows the value after debts. **"Skład"**: the kinds of things as stacked bars, debts below zero.
  - **The sentence above it** gives today's value and splits its change: what the things held gained or lost, and things bought minus things sold. A purchase lifts the line by its whole value, so the line alone would look like a gain.
  - It obeys "Okres" and starts no earlier than the first thing. Without a portfolio it is left out: the chart of the whole shows the same.
- **Alternatives:** a third view in the existing chart: hidden behind a click, and the user asked for a large chart; a line for each item: lines of very different sizes, and more than eight items need folding.
- **Testing:** the sum and both parts of the change by hand, for every pair of days; the page with a portfolio, without one and without debts (`tests/test_net_worth.py`, `tests/test_net_worth_page.py`).

### D-163 "Majątek": "Skąd ta zmiana" counts only what was typed in on the page
- **Date:** 2026-12-24 · **Status:** Requested by the user (R-022; supersedes the four parts of D-143 and the split in the sentence of D-162); a part for finishing a flat added by D-164; the colour of what was bought and sold changed by D-171
- **Context:** the four parts explained the change of the whole net worth: the result of the investments, valuations, debt repaid, and money saved or spent. The last one mixed a flat that appeared with deposits and bank balances, so its amount matched nothing the user knew. The user wants only the things from this page there, no cash and no investments.
- **Decision:**
  - **The change of the things typed in, after the debts typed in**, split into "Zmiana wycen", "Kupione i sprzedane" (at the whole value), "Spłacone długi" and "Nowe długi". Without any debt only the first two are shown. They add up exactly.
  - **A period that reaches the first thing measures from the day before it**, so that thing counts as bought and the sum is what the things are worth today. Measured from its first day, a flat would have been "0 zł bought".
  - It stands under the chart of the same things (D-162), whose caption no longer splits the change. It is left out when nothing was typed in.
  - **The tiles, the chart "Majątek w czasie" and the shares still count everything**, the portfolio included. The result of the investments is on Portfel.
- **Alternatives:** the old split with the last part broken down further: more numbers about cash, which the user did not want; a switch "z portfelem" for the whole page: a larger change than asked for.
- **Testing:** each part by hand (a loan, a car bought and sold, shares, a debt in euro, a balance carried back), random periods that add up, and the page with a bank account that must not count (`tests/test_net_worth.py`, `tests/test_net_worth_page.py`).

### D-164 "Majątek": what finishing a flat cost
- **Date:** 2026-12-24 · **Status:** Requested by the user (R-022; builds on the two amounts of D-159, adds a part to D-163); the colour of its card changed by D-171; what the second amount means and the day the cost counts changed by D-174
- **Context:** the user enters the developer's price and the value with the finish, and wants to see how much went into finishing. Until now that money raised "Zmiana wycen", as if the flat had gained it.
- **Decision:**
  - **The cost** = the value once finished − the developer's price, both from `asset_values.csv`, told by the beginning of their notes ("stan deweloperski", "z wykończeniem"). The last such price and the first such value after it count; one of them alone, or a value below the price, gives nothing.
  - **A card of its own, "Wykończenie"**, in "Skąd ta zmiana", on the day the flat was finished; "Zmiana wycen" keeps only the rest. So bought + finished + valuations is what the flat is worth, and valuations are the gain over all the money put in. A flat held only since it was finished was bought at its whole value.
  - **A sentence under the cards** gives both amounts and their days, whatever the period is. The form shows the cost while both amounts are typed.
  - **A flat finished later:** "Zaktualizuj" offers "To wartość po wykończeniu" for a flat with the developer's price alone, and writes the note.
  - Five cards go in two rows: things first, debts below. The order is now bought, finished, valuations, debts.
- **Consequences:** it is what was spent only when the second amount is the price with the cost of the works; the tooltip says so, and the form now suggests that sum. An appraiser's value gives the gain in value instead.
- **Alternatives:** a separate field for the cost of the works: a third number to type that follows from the two; a column in the table: empty for nearly everything.
- **Testing:** by hand with a share, in euro, with prices moving before the works ended and at both ends of a period; notes missing, out of order or corrected; the form, the page and the window "Zaktualizuj" (`tests/test_net_worth.py`, `tests/test_net_worth_page.py`).

### D-165 "Majątek": saves that leave half of the data, amounts that do not count (fixes from a second review)
- **Date:** 2026-12-28 · **Status:** Requested by the user (R-022; adds to D-151 and D-154, refines D-160)
- **Context:** a review of the whole branch before it is merged found seven errors. Each was reproduced on synthetic data.
- **Decision:**
  - **A file that cannot be written** stops a save before anything is written. A spreadsheet on Windows lets others read a CSV it has open, not write to it, so an item went into `assets.yaml` and its amount nowhere. Each save of the two windows, and "Zapisz zmiany" under a table, first opens the files for writing (`manual_csv.lock_problem`). Only at a save: checked while the page is drawn, the buttons would stay off after the file is closed.
  - **An amount dated after the day of the sale** does not count, so the form refuses it, and for a sold thing suggests the day of the sale instead of today. When the day of the sale is moved before saved amounts, the page names them; they stay in the file and are listed in "Uwagi do majątku".
  - **A known value on the day of an amount already saved** (a 0 from before) is refused, as in the form of a new value.
  - **A note for a file without the column `note`** adds the column to the header. Under no header it was read by nobody and locked the table of D-154.
  - **"Importy" adds no rows to a saved file that lacks a column**, as the forms do not.
  - **A known value older than all prices, with no prices at all,** waits for them like any other; the page stopped with an error.
  - **Prices of GUS and Eurostat** count as missing for an item that the register does not value, or not for all the time. The form of a flat reads only the register, so "Pobierz ceny" was not offered although GUS had the medians. A flat fully valued by the register still needs no other download.
- **Alternatives:** undoing the first file when the second fails: more code, and the undo can fail too. Replacing the saved 0 without asking: it is the user's row.
- **Consequences:** the parser version of `asset_values.csv` goes up by one, so the first sync after the update rebuilds the database and lists amounts dated after a sale.
- **Testing:** at least one test for each, all failing on the old code (`tests/test_net_worth_page.py`, `tests/test_manual_files.py`, `tests/test_assets.py`, `tests/test_property_market.py`, `tests/test_appraisal.py`).

### D-166 "Czy pobiłeś giełdę?" in złoty, split into the choice of investments and currencies
- **Date:** 2026-12-28 · **Status:** Superseded by D-168 (the dollar in the S&P 500, the meaning of the two badges, following USD/PLN); the amounts in złoty, the tooltip that adds up and the chart line as the portfolio less the gap stay; the end of the longer periods at the last close Superseded by D-167
- **Context:** the user wants two answers: would the same deposits always put into the S&P 500 have given more, and how much more. Without currencies (D-090) the tile answered whether the investments were chosen well, which can have the opposite sign: on the demo data over a year "Tak, +1,9 tys. zł" while the index would have left 8,1 tys. zł more. It also did not add up with "Wynik w okresie", which includes currencies. The user does not trade currencies on purpose, but wants to see what they gave or took.
- **Decision:**
  - **The answer and the amount are in złoty**, the dollar included: the portfolio less a shadow that holds the index in dollars, valued in PLN. An investor in Poland who buys the S&P 500 owns dollars too, so the dollar is a part of that alternative.
  - **Two badges split the gap, and add up to it:**
    - "wybór" (choice): the gap to the shadow of D-090, with the portfolio's own currency mix;
    - "waluty" (currencies): the rest, what the portfolio's currencies gave more or less than the dollar. It is close to zero for a portfolio in dollars. It is not the whole currency result, which stays on "Wynik na walutach".
  - **The tooltip starts with the sum:** the user's result, the S&P 500's, the gap and its parts, rounded so that they add up on screen.
  - **One dollar for both sides:** the rate the holdings are valued at (`Valuation.fx`): NBP, live on the last day.
  - **1D, 1T and 1M:** the shadow buys the index at the close the period is measured from, so it carries the dollar's move from that NBP rate to the market rate, as the holdings carry theirs. The dollar then moves with `USDPLN=X` and ends at the rate of the valuation. In 1T and 1M the gap starts at zero, like the portfolio's own curve (D-097); in 1D it is not corrected, as that curve is not.
  - **USD/PLN is followed whenever the S&P 500 is**, also when nothing is held in dollars. Before, a portfolio without dollars had no such quotes. Until they come, 1D shows the daily comparison, and 1T and 1M the daily points.
  - **The line "S&P 500 dla porównania"** is the portfolio less the tile's gap, on both measures, so the two always agree.
  - "Wynik w okresie" says that it includes currencies: in its tooltip, under the chart and in "Pełny wykres".
- **Alternatives:** keep the answer without currencies and only add the amount in złoty: "Tak" could still stand over less money. A switch between the two: another control for a question that one tile answers.
- **Consequences:**
  - The answer can change for the same data, most often for portfolios with much outside the dollar.
  - The S&P 500 of Portfel now has the same meaning as on "Co by było, gdyby…" (D-099) and "Porównanie" (D-086). From 3M up the comparison still ends at the index's last close. On a trading day the user's result in the tooltip is then the one of that close, not the live one of "Wynik w okresie", and the tooltip names the day right under the amounts.
- **Testing:** each part by hand, with opposite signs, a deposit, a portfolio in dollars, over hours and within a day (`tests/test_benchmark.py`); the tile, its tooltip and the chart add up in every period, and the S&P 500's result worked out from the deposits, closes and rates in the database (`tests/test_portfolio_view.py`); the dollar is followed without holdings in it (`tests/test_online_offline.py`).

### D-167 "Czy pobiłeś giełdę?" follows the S&P 500 up to now in every period
- **Date:** 2026-12-28 · **Status:** Requested by the user (completes D-166; supersedes the end of the comparison in D-080)
- **Context:** from 3M up the comparison ended at the last close of the total-return index, while "Wynik w okresie" next to it counts live prices. On a trading day the user's result in the tooltip differed from that tile by the whole day's move.
- **Decision:**
  - **From its last final close the index moves by the price index:** level = last total-return close × `^GSPC` now / `^GSPC` at that close (`benchmark.index_to_now`). Its quotes are saved with those of the holdings already (D-091), so nothing more is fetched. The dividends of those few days are left out; the tooltip says so.
  - **Only when the holdings are valued at live prices.** Offline they stand at their saved prices, so the index stays at its saved closes too, even with today's quotes saved (fetched on request, or left from earlier that day). In 1T and 1M, whose curves are built from quotes and scaled to the valuation, quotes after its last day are left out for both sides: the index moved on without the holdings there, and the holdings' own later quotes shifted the split.
  - **Which quotes count:** of a finished session only one from its last 10 minutes or later, as it stands for the close; of today's session any received today, the rule for the live prices of the holdings (D-069).
  - **A close fetched during the session** (`unconfirmed_closes`, D-130) gives way to the quotes. Without them it stands, like the prices fetched with it.
  - **Between sessions the last level holds**, over the night, a weekend or a holiday, until the next one opens: the index does stand still then.
  - **The first session known neither from a close nor from such quotes ends the comparison**, as before, and the tooltip names the day under the amounts. That is the usual case offline once a session has opened since the last update.
- **Alternatives:** holding the last close during a session too: the portfolio's live moves would count against an index that stood still, the reason for the rule of D-080. Ending "Wynik w okresie" at the index's close as well: the main result would no longer be live.
- **Consequences:** a new quote of the S&P 500 alone now redraws the tiles in every period; a few index lookups per redraw. Against the official closes of the last month the level from quotes was 0,007 % off after one session (median; 0,09 % at most) and 0,018 % after three. The S&P 500 on "Porównanie" still ends at its last close, and on "Co by było, gdyby…" it holds it, so during a session those two pages can differ from Portfel by the day's move.
- **Testing:** a day with a session open, before the open, a weekend, a close not given yet, a session known only in part and a close fetched too early (`tests/test_benchmark.py`); in every longer period the amounts start from the number on "Wynik w okresie" and follow a new quote; offline a new quote of the index changes nothing in 1T, 1M and 1R (`tests/test_portfolio_view.py`).

### D-168 "Czy pobiłeś giełdę?" against the S&P 500 without the dollar; "bez walut" and "waluty"
- **Date:** 2026-12-29 · **Status:** Superseded by D-169 (the answer without currencies, no badges, the chart line); USD/PLN not followed for the index alone stays
- **Context:** in 1M the tile showed a loss under "waluty" next to a gain on "Wynik na walutach". Both were right: the badge compared the user's currencies with a portfolio all in dollars, the tile with rates that stand still. The user meant something else: the difference without currencies, as if the S&P 500 had been bought in exactly the currency mix of their investments, and the result with currencies over the bare growth of the index, whatever its currency.
- **Decision:**
  - **The answer and the amount:** the result in złoty, currencies included, less the same deposits growing by the S&P 500's own move in dollars. No exchange rate touches the index.
  - **"bez walut"**: the gap to the shadow with the portfolio's currency mix (D-090), unchanged from "wybór" of D-166.
  - **"waluty"**: the rest, what the portfolio's currencies added to the index held in them. It has the sign of the user's own currency luck.
  - Both badges end with "zł" (e.g. "bez walut −25 zł"): a bare small number did not read as money.
  - **The line on the chart** is still the portfolio less the gap, so it is the index without the dollar, and its name says so: "S&P 500 bez kursu dolara".
  - **USD/PLN** is followed only for what is held and for the US twins (D-113), as before D-166.
- **Alternatives:**
  - "waluty" as exactly the amount of "Wynik na walutach", with "bez walut" as the rest: then a portfolio that is the S&P 500 in dollars would not show zero without currencies, as the order of the price and rate moves would leak into it.
  - The two results "Ty" and "S&P 500" as badges, with the dollar in the index: it answers another question, the one of "Co by było, gdyby…".
- **Consequences:**
  - "Tak" does not mean more money than from a fund on the S&P 500 bought for złoty: that one carries the dollar too. The tooltip points to "Co by było, gdyby…" for it. "Porównanie" and that page keep the dollar in the index.
  - "waluty" is measured on the money in the index, "Wynik na walutach" on the holdings, so the two differ, more in longer periods: on the demo 7,2 against 7,0 tys. zł in 1M and 35 against 41 tys. zł since the start.
  - A fund's currency is the one it is quoted in (D-059). An unhedged fund on US shares quoted in euro gains from the dollar through its price, so that gain counts in "bez walut". The total does not depend on it.
  - In 1D "waluty" starts at yesterday's NBP rate, like "Wynik w okresie", while "Wynik na walutach" starts with the day (D-091); the tooltip says so.
- **Testing:** by hand: a currency gain alone, opposite signs, the index itself held in dollars, a portfolio in złoty, over hours and within a day (`tests/test_benchmark.py`); the S&P 500's result from the deposits and closes alone, and a move of the dollar that changes the gap as much as "Wynik na walutach" (`tests/test_portfolio_view.py`); no dollar followed for the index alone (`tests/test_online_offline.py`).

### D-169 "Czy pobiłeś giełdę?" is one number, without currencies
- **Date:** 2026-12-30 · **Status:** Requested by the user (supersedes D-168 in the answer, the badges and the chart line; brings back the comparison of D-090)
- **Context:** the user found the tile overcomplicated after D-166 and D-168. It is not there to judge currencies, and two badges with a definition of their own needed an explanation each time. The currency result has its own tile, "Wynik na walutach".
- **Decision:**
  - **One question:** did the investments do better than the S&P 500 bought with the same deposits, on the same days, in exactly the currencies of the investments. The answer, the amount, the sparkline and "Pełny wykres" all show that gap, the "bez walut" of D-168.
  - **No badges** on this tile.
  - **The tooltip** starts with three amounts that add up: the user's result (the one of "Wynik w okresie"), the S&P 500's in the user's currencies, and the difference. It says that currencies work the same on both sides, and where to look for them.
  - **The line on the chart** stays the portfolio less the gap, so it is the index in the portfolio's currencies: "S&P 500 w Twoich walutach".
  - **1D, 1T and 1M:** the move from the NBP rate of the close before to the market rate is on both sides too, so the gap starts at zero.
- **Kept:** the amounts in złoty and the tooltip that adds up (D-166), the index up to now (D-167), USD/PLN followed only for what is held and for the US twins (D-168).
- **Alternatives:** the gap with currencies as the main number and "bez walut" as the only badge: still two answers on one tile.
- **Consequences:**
  - "Tak" can stand over less money than a fund on the S&P 500 bought for złoty would have left, and "Nie" over more: that comparison, with the dollar, is on "Co by było, gdyby…" and "Porównanie".
  - A fund's currency is the one it is quoted in (D-059), so an unhedged fund on US shares quoted in euro gains from a dearer dollar here through its price.
- **Testing:** by hand: a currency gain alone, a result ahead of the index only by the rate, the index itself with a deposit and a move of the dollar, over hours and within a day (`tests/test_benchmark.py`); the S&P 500's result worked out day by day from the deposits, closes and the currency return, a move of the dollar that leaves the gap in place, and amounts that add up in every period, with no badges (`tests/test_portfolio_view.py`).

### D-170 "Majątek": the parking place and the storage room of a flat
- **Date:** 2026-12-30 · **Status:** Requested by the user (R-022; adds to the flats of D-144, D-145 and D-156); the fields in "Zaktualizuj" moved to a tab of their own by D-171; the size of a storage room added by D-172; how the parking place is asked about superseded by D-173
- **Context:** a flat is often owned together with a place in the garage hall and a storage room. The value of a flat from public prices leaves both out: a place sold in the same deed rules that deed out (D-160). The user asked for fields for both, valued by the app if it can do it, and constant otherwise.
- **Decision:**
  - **A flat can have a parking place and a storage room**, in "Dodaj" and on "Dane" of "Zaktualizuj". They are a part of the flat, not items of their own: one row, one share, one day of purchase and sale.
  - **The parking place can be valued**, for a flat valued automatically: "Mam, wyceń z cen sprzedaży" and how many (1 to 10). A place in a garage hall is sold as a share of the hall, so the app takes second-hand sales of garages in shares of at most 1/5, at 1 000 to 500 000 zł: the median of the last 12 months in the flat's area or district when it has 15 sales, else in the county. Over time it moves with the county's index of flats.
  - **Or typed in**: "Mam, wpiszę wartość", and the only way for a flat valued by hand. A typed amount is constant until the user changes it.
  - **The storage room is only typed in** and constant. It cannot be valued: see the measurements below.
  - **Amounts in `asset_values.csv` are of the flat alone** (a known value, the price, a sale). The two extras are added to every day on which the flat is worth something. The forms say so, and to leave the fields empty when the amount already covers them.
  - **In `assets.yaml`:** `parking_places` (a number, only with `method: auto`) or `parking` (an amount), and `storage` (an amount), in the currency of the flat. Not both of the first two.
  - **The page** names the two amounts under the table and explains them in "Jak powstały wyceny". The usual range adds the range of the parking place to the one of the flat, as both can miss the same way; typed amounts have none. "Pewność" is the one of the flat, by far the larger part. Typed amounts do not count as "oszacowane z publicznych cen".
  - **Without enough sales** the parking place is not added, and the page says so and asks for an amount.
- **Measured** on second-hand sales of 12 months (to 2026-10-01) in the public register, read 2026-12-30:

  | City | Places sold | Median | Typical error | One in five above |
  |---|---|---|---|---|
  | Warszawa | 3 505 | 48 000 zł | 27 % | 58 % |
  | Wrocław | 1 111 | 38 000 zł | 32 % | 61 % |
  | Kraków | 1 097 | 53 500 zł | 31 % | 68 % |
  | Poznań | 974 | 37 000 zł | 32 % | 62 % |
  | Gdańsk and Gdynia | 308 | 40 700 zł | 26 % | 63 % |
  | Łódź | 164 | 40 000 zł | 25 % | 50 % |

  - **Storage rooms:** units under 15 m² of the function "inna" had 1 to 143 sales a year in a city, a typical error of 46 to 80 % and one in five beyond 94 to 416 %. Flats with an attached room of 1 to 10 m² were not dearer per m² (−10 to +3 %), so their prices do not tell the value of the room either.
- **Checked on the real register, 2026-12-30,** with a made-up flat with two places, in a data folder of its own: one place 39 100 zł in Łódź (155 sales, typical error 25 %), 55 200 zł in Kraków (1 047, 28 %), 38 000 zł in Poznań (962, 32 %). The download with the flats took 30 to 42 s.
- **Alternatives:**
  - Items of their own: possible before, with the kind "Garaż" or "Inne", and still possible. But "Garaż" is the median of whole garages, 1.4 to 2.4 times the price of a place in a hall.
  - Only shares written as 1/N: a slightly smaller error, 20 to 29 %, but far fewer counties with 15 sales (2 instead of 7 in dolnośląskie, 2 instead of 6 in śląskie). Shares of 1/2 to 1/4 are garages of two to four owners.
  - A share of the flat's value, or a price per m² of the storage room: nothing in the register supports a figure.
- **Consequences:**
  - A single place can differ from the median by a third. The register does not tell a place on a car lift, or one behind another car, from an ordinary one.
  - A flat that starts to have its parking place valued needs "Pobierz ceny" once, as the register was read without places. Nothing new is sent: they are in the same file as the flats.
  - Migration 0022 recreates the two tables of items and amounts, which are rebuilt from the files.
- **Testing:** the file (`tests/test_assets.py`); shares, prices and a county without garages (`tests/test_register.py`); planning and what waits for prices (`tests/test_property_kinds.py`); the median, the number of places, ranges and days (`tests/test_appraisal.py`); both windows, the texts, a wrong amount and a parking place still without prices (`tests/test_net_worth_page.py`). In the browser on demo data, light and dark, wide and narrow.

### D-171 "Majątek": money spent does not look like a gain, and a tile with the gain alone
- **Date:** 2026-12-30 · **Status:** Requested by the user (R-022; supersedes the tile "Zmiana w okresie" of D-143, the colours of two cards of D-163 and D-164, the button of the forms of D-156, and where D-170 put the fields in "Zaktualizuj"); its tab split in two by D-173
- **Context:** four remarks from use. The plus on "Dodaj składnik" read as "add one more field", not as "save". An amount with a "+" in green on "Kupione i sprzedane" looked like a profit, although it is money spent. "Zmiana w okresie" mixed the portfolio, savings and purchases, so it answered no question the user has. The parking place and the storage room of a flat already there were hard to find among its other data.
- **Decision:**
  - **The button of the forms that add** says "Dodaj", without an icon, on the right. For a car "Sprawdź ceny ofert" stays on the left of the same row. The button on the page that opens the window keeps its plus: there it does mean adding.
  - **"Kupione i sprzedane" and "Wykończenie"** have no "+" and a colour of their own, a cream yellow (`Tokens.spent`; a dark ochre in light mode, to be readable). A minus stays, when more was sold than bought. "Zmiana wycen" and the two cards of debts keep green and red; for the debts the user was asked and chose so.
  - **The tile "Wartość majątku"** replaces "Zmiana w okresie": the gain or loss of the things typed in on the page over "Okres", without the portfolio and without the money spent on buying and finishing, with its line day by day. It is the amount of "Zmiana wycen", in every period. Without such things there are three tiles.
  - **One computation for both** (`net_worth.gains`): how the values moved day by day while the things were held, and what the rates did to debts in other currencies, less the cost of finishing on its day. `explain_change` takes the difference of two days from it.
  - **"Parking i komórka"** is a tab of its own in "Zaktualizuj", only for a flat, with its own button. "Dane" no longer has these fields; it says so when switching to values by hand would drop a parking place valued from sales.
- **Alternatives:** the tile with today's value and the gain as its badge: the user asked for the gain alone, and today's value is in the sentence under the tiles. The change of the value with purchases in it: the step of a purchase would hide every gain, as in the chart below.
- **Consequences:** the percentage of the old tile is gone; the change of the whole in złoty is still under "Majątek netto". Payments into PPK and gold bought later count as a gain, as in "Zmiana wycen": the page knows only what a thing is worth.
- **Testing:** the gain day by day by hand, and against the card over random periods (`tests/test_net_worth.py`); the tile, the cards, the buttons and the new tab (`tests/test_net_worth_page.py`); the colour, its contrast in both modes and the missing plus (`tests/test_ui_layer.py`). In the browser on demo data, light and dark, wide and narrow.

### D-172 "Majątek": the size of a storage room
- **Date:** 2026-12-30 · **Status:** Requested by the user (R-022; adds to D-170)
- **Context:** a storage room has a size, and the user wants to note it. A size could also have made a value possible, so it was measured again, this time per m².
- **Decision:**
  - **An optional field "Metraż komórki (m²)"** next to its value, in "Dodaj" and on "Parking i komórka". It is shown with the value, under the table and in "Jak powstały wyceny", there with the price per m².
  - **It changes no figure**, so it stays in `assets.yaml` (`storage_area`) and is not in the database. It needs a value: a size alone would add nothing, and the form says so.
  - **The value stays typed in and constant.** Second-hand rooms of 1 to 15 m² in the register extracts of D-170, each against the median per m² of the others: half miss by more than 38 to 54 % and one in five by more than 72 to 272 % over 12 months, 28 to 152 sales in each of five extracts (one more has a single sale). Better than the median of whole rooms (55 to 87 %), still far from a parking place (25 to 32 %).
- **Alternatives:** the value worked out from the size and a price per m² that the user types: two numbers to look up instead of one.
- **Testing:** the file and its limits (`tests/test_assets.py`), both windows, the texts and emptying the field (`tests/test_net_worth_page.py`).

### D-173 "Majątek": a parking place and a storage room apart, with the amount asked for at once
- **Date:** 2026-12-30 · **Status:** Requested by the user (R-022; supersedes how D-170 asks about a parking place and the one tab of D-171)
- **Context:** it was not clear where to type in the price paid for a parking place, or what to do with only one of the two. The tab "Parking i komórka" suggested that the two go together. Of a flat valued from sales the field of the amount showed up only after "Mam, wpiszę wartość" was chosen in a list that said "Nie mam".
- **Decision:**
  - **Two tabs in "Zaktualizuj"**, "Parking" and "Komórka", each with its own button. In "Dodaj" each has a heading of its own.
  - **The field of the amount is there from the start**: "Cena lub wartość miejsca parkingowego". The list of three choices is gone: an empty field means that there is no place, and the text above says so.
  - **Valuing from sales is the exception**, a checkbox under the field: "Nie znam kwoty, wyceń z cen sprzedaży". Ticked, it asks how many places in place of the amount. As before, only for a flat valued from sales.
  - **The labels say "cena lub wartość"**, because the price paid is what most owners know. It is constant, as in D-170. The files do not change.
- **Alternatives:** one tab with two headings and one button: one save for both, but still a tab whose name says two things to someone who has one.
- **Consequences:** with both, there are two saves, and each closes the window.
- **Testing:** the price of a place alone, for a flat valued by hand and from sales, both saves, a wrong amount, an emptied field and the checkbox (`tests/test_net_worth_page.py`). In the browser on demo data: "Zaktualizuj" light and wide, "Dodaj" dark and narrow.

### D-174 "Majątek": a flat from a developer counts as bought finished
- **Date:** 2026-12-30 · **Status:** Requested by the user (R-022; changes how D-146 and D-159 value a finished flat, when the cost of D-164 counts, and what the second amount of both means)
- **Context:** the day a flat was finished broke both lines of "Majątek". The line of the things rose by the cost of the works in one day, which says nothing about their value. The line of "Wartość majątku" fell to zero: an automatic value moved the developer's price with the prices of the county up to that day, and then started again from the second amount, the price with the works, which has none of that growth. So the growth vanished from the value and the net worth for good.
- **Decision:**
  - **The flat is valued as if it had been bought finished**, for the developer's price with the cost of the works, on the day it was bought (`net_worth.bought_finished`). An automatic value moves all of that price from that day. The day of finishing changes nothing on the charts and tiles.
  - **The cost of the works** is still the amount marked "z wykończeniem" less the one marked "stan deweloperski" (D-164). It is money spent, shown as "Wykończenie", now in the period with the purchase.
  - **The day of finishing is optional** in "Dodaj", as it changes nothing. An amount needs a day in the file, and only one of them has it, so without a day the amount is saved on the day after the developer's price with the note "z wykończeniem, bez daty" (`UNDATED_NOTE`), and the sentence about the cost names no day.
  - **Other amounts:** one typed in before the works ended gets their cost added, a later one counts as it is.
  - **A flat sold before it was finished** was sold unfinished, so nothing changes for it.
  - **The marked amount has one meaning**, the price with the cost of the works. The form used to allow a valuation there too. A valuation is typed in "Nowa wartość" with its own, later day and without the mark.
  - **The labels say so:** "Cena z wykończeniem (całość)" in "Dodaj", "To cena od dewelopera razem z wykończeniem" in "Zaktualizuj". "Jak powstały wyceny" says from which day the price counts. "Historia kwot" keeps both amounts with their days.
  - It holds for flats valued by hand and automatically, on the whole page, so its charts, tiles and tables agree.
- **Example, made up:** 500 000 zł and 200 000 zł of works two years later, prices +30 % before the works ended and +10 % after. Before: 770 000 zł today and a gain of 70 000 zł. Now: 1 001 000 zł and 301 000 zł.
- **Alternatives:**
  - Adding the cost on the day of finishing and keeping the growth from before: closer to what happened, built first, but the line of the things still has a step. The user preferred it without.
  - Hiding the step only on the two charts: they would then disagree with the net worth and the tables next to them.
- **Consequences:**
  - Values and net worth of such flats go up, in the past too. No file changes and nothing has to be typed in again.
  - Between the purchase and the end of the works the net worth is too high by their cost, if the money for them was then on an account the app knows. The works also gain with the prices from before they were done.
  - Someone who typed a valuation in as the amount with the works gets too much. They correct the amount and add the valuation with a later day.
- **Testing:** the values, the gain and the parts of the change by hand, in PLN, in euro and for a share, a value from before the works ended, a flat sold before that day, a day nobody gave, and the notes in the version of the data (`tests/test_net_worth.py`); an automatic value (`tests/test_appraisal.py`); the form, the sentence and the cards (`tests/test_net_worth_page.py`).
