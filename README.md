# finance-analytics

Self-hosted, privacy-first portfolio analytics for a Polish investor, valued in PLN.

It brings together XTB brokerage accounts, cash at banks and Polish retail treasury bonds,
values all of it day by day in złoty and shows where the return came from: the instruments
themselves or currency moves, dividends after tax, and performance after inflation.
Everything runs on your own computer, and it works fully offline.

![The Portfel page: portfolio value, today's result, period result, currency result, contributed capital and profit vs deposits, above the value of the portfolio over time](docs/images/portfel-demo.webp)

*The Portfel page in dark mode, on the synthetic data of `fa demo`.*

- [What it does](#what-it-does)
- [Core principles](#core-principles)
- [Install](#install)
- [First steps](#first-steps)
- [Everyday use](#everyday-use)
- [Troubleshooting](#troubleshooting)
- [Command reference](#command-reference)
- [Your data files](#your-data-files)
- [Development](#development)
- [Limitations and roadmap](#limitations-and-roadmap)

## What it does

You give it three kinds of input:

- **XTB accounts** (PLN, EUR, USD, IKE, IKZE): the account history export from xStation
  (xlsx files, or the zip xStation saves). XTB has no public API, so the export is the source.
- **Polish retail treasury bonds** (OTS, ROR, DOR, TOS, COI, EDO, ROS, ROD): only the series,
  purchase date and quantity. The app values them itself, interest and inflation indexation included.
- **Cash at banks**: a balance on a date, entered by hand. A balance holds until the next one.

It adds public market data (prices from Yahoo, NBP exchange rates, GUS inflation, sale prices of property), keeps
everything in one local SQLite file and shows it in a browser UI on `localhost`, in Polish:

| Page | What it shows |
|---|---|
| **Portfel** | A daily check of the period: the result in zł over time (or the value with deposits), within today every 5 minutes (1D) and every hour for a week or a month; live in online mode. A dotted "S&P 500 dla porównania" line of the same deposits in the index. Tiles for the value, today's result, the result in the period (TWR), "Czy pobiłeś giełdę?", the result on currencies, contributed capital, profit vs deposits and the annual return since the start (XIRR). The result tiles count the investments, without bank accounts. A "Filtr" that limits the page to chosen asset classes or instruments; today's allocation; current holdings with cost (NBP rate of the purchase day), result in PLN, result % and today's % in the instrument's own currency, and a 90-day sparkline; a "Po inflacji" switch that shows everything in today's złoty; an "Estymacja z USA" switch that keeps European ETFs moving with their US counterparts after Europe closes. |
| **Majątek** | Everything you own minus your debts, on one page: the portfolio, property, land, cars, physical gold, PPK and other items, minus mortgages and loans. Property, land, gold and cars can be valued from public prices, with a measured error where there are sales to check it on; anything can be typed in by hand. The net worth over time, the value of these items without the portfolio, and where its change came from. |
| **Porównanie** | Up to 8 lines on one chart (the whole portfolio, asset classes, single instruments, the S&P 500), each measured like a portfolio of its own, with a table of TWR, result, largest fall and end value. |
| **Co by było, gdyby…** | The same deposits put into the S&P 500, MSCI World, WIG20TR, gold, treasury bonds or a sock; what your sales, purchases and timing gave; taxes, fees and what IKE/IKZE saved; curiosities and when you reach a target. Before or after tax, optionally after inflation. |
| **Optymalizacja podatkowa** | What to sell before the year ends to pay less capital-gains tax (PIT-38) and until when on each exchange: losses against this year's gains, or gains against a loss about to expire; only as many shares as needed, by chosen positions or FIFO, with the cost of buying back. An estimate, not tax advice. |
| **Zwroty** | TWR, XIRR, maximum and current drawdown for 1D / 1T / 1M / 3M / YTD / 1R / 3L / Maks.; cumulative TWR for the portfolio and each account; nominal vs real (after CPI) return; the split of the PLN return into prices × currencies × other, per instrument and per currency; underwater chart; the composition over time; per-account table; monthly returns heatmap. |
| **Dywidendy** | Gross, withholding tax and net dividends in PLN at the NBP rate of the day before payment (D-1), monthly, per company and per tax year, with an estimate of the Polish tax still due (PIT-38; none on IKE/IKZE). |
| **Obligacje** | Treasury bonds valued from the issue-letter rules: gross value, accrued interest, current rate and where it comes from, payout today after the early-redemption fee and tax; a form to add or delete purchases. |
| **Gotówka** | Bank balances valued in PLN; stale balances are flagged; forms to add bank accounts and balances. |
| **Importy** | Upload xStation exports, rebuild the database, check the inbox folder; download, template and validated upload of the manual CSV files; accounts, cash operations, positions and import warnings. |
| **Dane rynkowe** | What is cached locally: prices per instrument, NBP rates, GUS CPI, sales of property per county; a button to fetch what is missing. |
| **Ustawienia** | Offline / online mode, live prices (polling every 2 min to 1 h, or a stream with the page redrawn every 5 to 60 s), the XTB inbox folder, resetting your data. |

Under the hood:

- XTB exports are parsed into lots and a cash ledger; overlapping exports are merged and cross-checked.
- Prices come from Yahoo (split-adjusted, not dividend-adjusted), FX from NBP table A, CPI from GUS, sale prices of property from the public register of GUGiK (with GUS and Eurostat where it has gaps and for farmland and cars); all of it is cached in SQLite and fetched incrementally.
- Bonds are valued to the grosz without any network access: the parameters and official rates of every series sold since 2019 ship with the app.
- Every number has a tooltip that explains it in plain Polish.

## Core principles

1. **Privacy first: it runs 100% on your machine.** No account, no server, no cloud processing,
   no telemetry. The only outbound requests are for public market data, and they carry only
   tickers, currency codes, county codes and dates, plus the make, model and year of a car when you
   click to check its price. Never balances, quantities, amounts or account numbers.
   Network code lives in one package (`market/`), and a test enforces it.
2. **Offline by default.** A fresh install never goes online on its own: no background refresh,
   no automatic updates. You fetch market data on purpose (a button or `fa update-market`).
   Online mode, which keeps prices live, is an explicit opt-in on *Ustawienia*.
3. **Your files are the source of truth.** Exports, CSV files and YAML settings live in one data
   folder that you can back up, read and edit. The database is a projection rebuilt from those
   files, plus a cache of public market data. A parser fix is one `fa rebuild`.
4. **Polish rules, PLN everywhere.** Valuation uses the NBP mid rate (table A); dividends and tax
   use the rate of the business day before the event, as Polish tax rules require; no Polish
   capital-gains tax is estimated on IKE and IKZE; bond rules follow the issue letters.
5. **Nothing is guessed silently.** A cost the export does not prove is shown as unknown, an
   assumed export format is reported as a warning, a missing inflation figure is never invented.
6. **Your data never enters the repository.** The data folder is git-ignored, and a pre-commit
   hook blocks exports, databases and anything that looks like an account or card number.

## Install

There are two ways in: install a **release** to use the app, or install **from source** to work on it.

### Install a release (recommended)

Each [GitHub release](https://github.com/MaciejWanat/finance-analytics/releases) has the app
attached as one file, a wheel named like `finance_analytics-0.20.1-py3-none-any.whl`. You install
it with [uv](https://docs.astral.sh/uv/), a free, open-source installer for Python programs:
it puts the app in its own isolated environment, adds the `fa` command, and downloads a suitable
Python by itself if your computer has none. You need neither git nor Python beforehand.

1. **Install uv** (once). On Windows:

   ```powershell
   winget install astral-sh.uv
   ```

   On macOS `brew install uv`; on any system with Python `pip install uv`. Other ways are listed in
   the [uv installation guide](https://docs.astral.sh/uv/getting-started/installation/).

2. **Install the app** straight from the release; no GitHub account is needed:

   ```bash
   uv tool install https://github.com/MaciejWanat/finance-analytics/releases/download/v0.20.1/finance_analytics-0.20.1-py3-none-any.whl
   ```

   Or download the wheel in the browser from the release page, under *Assets*, and give
   `uv tool install` the path of the file. To update later, stop the app and run the same command
   with the newer version; your data stays where it is.

   If the terminal then does not recognise `fa`, run `uv tool update-shell` once and open a new
   terminal.

3. **Initialise and start:**

   ```bash
   fa init        # your data folder and the database
   fa demo        # optional: look around on synthetic data first
   fa ui          # the app, on http://localhost:8501
   ```

If you have git, step 2 can also build the release straight from its tag:
`uv tool install "git+https://github.com/MaciejWanat/finance-analytics@v0.20.1"`.

### Install from source (development)

Requires Python 3.11 or newer and git.

```bash
git clone https://github.com/MaciejWanat/finance-analytics.git
cd finance-analytics
```

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
fa init
```

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
fa init
```

- `-e` (editable) makes your code changes take effect without reinstalling; `[dev]` adds the
  tests, `ruff` and fast auto-rerun.
- If PowerShell refuses to run `Activate.ps1`, allow scripts for this window only with
  `Set-ExecutionPolicy -Scope Process RemoteSigned`, or call `.venv\Scripts\fa.exe` directly.
- From source, `fa init` also enables the privacy pre-commit hook
  (`git config core.hooksPath .githooks`), and the data folder is `data/` in the repository.
- `main` holds the latest code; `git checkout v0.20.1` gives a released version. What changed in
  each release is in [CHANGELOG.md](CHANGELOG.md).

## First steps

### Try the demo

```bash
fa demo
```

It builds a separate demo folder from a synthetic XTB export, mock bond purchases and mock bank
balances, then opens the UI at http://localhost:8501. Your own data is not touched.

- The demo prints warnings about an assumed export format; they are expected.
- The demo starts without market data. To see prices and currency values, open *Dane rynkowe*
  and click **Pobierz brakujące dane** (it downloads public data only).
- The demo runs in developer mode, so it also shows a *Deweloper* page with the style preview.
- Stop it with `Ctrl+C`. `fa demo --no-ui` only prepares the files.

### Load your own data

**XTB.** In xStation, export the account history to xlsx. Choose the whole period since the
account was opened: the cash balance and the cost of each position come from that history, and
a position bought before the export range has an unknown cost. Then import the zip xStation
saved, its folder, or a single `.xlsx`:

```bash
fa import xtb "C:\Users\me\Downloads\export.zip"
```

or use **Importuj** on the *Importy* page. The source is only read: the files are copied into
`raw/xtb/` in the data folder, and files already imported are skipped. New accounts appear in
`config/accounts.yaml` as "XTB PLN", "XTB IKE" and so on; change `alias` there to rename them.

**Treasury bonds.** On *Obligacje*, add each purchase with the form (series such as `EDO0736`,
purchase date, number of bonds). You can also edit `manual/bonds.csv` or upload a CSV on
*Importy*.

**Cash at banks.** On *Gotówka*, add a bank account, then save its balance whenever you like.
The file behind it is `manual/cash_balances.csv`.

**Market data.** Fetch prices, NBP rates and CPI once:

```bash
fa update-market
```

or click **Pobierz brakujące dane** on *Dane rynkowe*. Only missing days are downloaded, so the
next runs take seconds. If you want prices kept up to date while the app is open, switch to
online mode on *Ustawienia* or with `fa settings --online`.

### Start the app

```bash
fa ui
```

The UI opens at http://localhost:8501 and listens on this computer only. The terminal shows which
data folder it uses. Stop it with `Ctrl+C`.

**Opening it from another device at home.** If the app runs on another computer at home, for
example one that is always on, start it with `fa ui --no-open --address 0.0.0.0`. Then open
`http://<that computer's address>:8501` in a browser on your PC. Anyone on your home network can
open it then, **without a password**. Don't use it on a network you don't trust, and never forward
the port from your router to the internet. The app itself has no login (D-107).

## Everyday use

- **New XTB export:** import it as above. Overlapping exports are fine: operations are
  de-duplicated and the newest export wins. Easier still, set an inbox folder on *Ustawienia*
  (the folder where you save xStation exports): while the app is open, new files there are
  imported by themselves about once a minute. `fa import inbox` checks it once from the terminal.
- **Prices:** in offline mode, click **Pobierz brakujące dane** (or run `fa update-market`)
  when you want fresh prices. In online mode they refresh on their own.
- **Updating the app:** for a release, download the new wheel and install it the same way
  (`uv tool install finance_analytics-<new version>-py3-none-any.whl`); uv replaces the old
  version. From source, `git pull` and `pip install -e ".[dev]"`. Either way, the next `fa ui`
  applies new database migrations and rebuilds the tables from your files.
- **Backup:** copy the whole data folder. Everything that matters is there; the market cache can
  always be downloaded again. *Ustawienia* also offers a zip of your files.
- **Starting over:** *Resetowanie danych* on *Ustawienia*, or `fa reset --backup backup.zip`,
  deletes your source files and empties the database. Preferences and the inbox folder are kept.
- **Uninstalling:** `uv tool uninstall finance-analytics`. Your data folder stays; delete it
  yourself if you want it gone.

### Where your data lives

| How you run the app | Data folder |
|---|---|
| Installed release, Windows | `%LOCALAPPDATA%\finance-analytics\data`, e.g. `C:\Users\<you>\AppData\Local\finance-analytics\data` |
| Installed release, macOS | `~/Library/Application Support/finance-analytics/data` |
| Installed release, Linux | `~/.local/share/finance-analytics/data` (or under `$XDG_DATA_HOME`) |
| From source | `data/` in the repository |

The demo uses a `demo` folder next to it (`data-demo/` from source). `fa init` and `fa ui` print
the folder they use. It is deliberately not in Documents: on Windows, Documents is often synced to
OneDrive, which would copy your financial data to the cloud.

To keep the data somewhere else (for example on an encrypted drive), set `FA_DATA_DIR` to an
absolute path before running `fa`:

```powershell
$env:FA_DATA_DIR = "D:\Finanse\data"     # Windows PowerShell, this window only
```

```bash
export FA_DATA_DIR="$HOME/finanse/data"  # macOS / Linux, this shell only
```

## Troubleshooting

| Problem | What to do |
|---|---|
| `fa` is not recognised | Release: run `uv tool update-shell` and open a new terminal. From source: activate the virtual environment, or call `.venv\Scripts\fa.exe` (Windows) / `.venv/bin/fa`. |
| The app shows no data, or different data | An installed release and a source checkout use different data folders. Check the folder `fa ui` prints, and set `FA_DATA_DIR` if you want one shared folder. |
| Port 8501 is already in use | Another instance is running (for example the demo). Stop it, or use `fa ui --port 8502`. |
| "Brak notowań w Yahoo dla …" | Yahoo knows that instrument under another ticker. Map it in `config/yahoo_tickers.yaml` (`XTB_SYMBOL: YAHOO_TICKER`), then fetch again. Until then the position is valued at your own trade prices. |
| A position's cost is shown as unknown | The export does not include its purchase. Import an export that starts before it, ideally from the account opening date. |
| Yahoo stops answering (rate limit) | Wait a few minutes and fetch again; already downloaded data is kept. |
| An instrument is in the wrong asset class | Override it in `config/instruments.yaml`, e.g. `instruments: {SGLN.UK: {asset_class: precious_metals}}`. |
| Something looks wrong after an update | `fa rebuild` rebuilds the database from your files; nothing in the data folder is lost. |

## Command reference

| Command | What it does |
|---|---|
| `fa init` | Data folder, database, privacy git hook. |
| `fa ui [--port N] [--address A] [--no-open] [--dev]` | Start the UI on `localhost`; `--address 0.0.0.0` opens it to the home network without a password; `--dev` adds auto-rerun on save and developer pages. |
| `fa demo [--no-ui] [--port N]` | Build the demo folder from synthetic data and open the UI on it. |
| `fa import xtb <folder\|zip\|xlsx>` | Archive an xStation export into the data folder and sync. |
| `fa import inbox` | Check the inbox folder set on *Ustawienia* once. |
| `fa update-market` | Download missing prices (Yahoo), FX rates (NBP), CPI (GUS) and the prices *Majątek* needs; works in offline mode too, because you asked. |
| `fa settings [--online\|--offline] [--live poll\|stream] [--refresh 5s]` | Show or change the network mode and live prices: polling (`--refresh 2m` to `60m`) or a stream (`--refresh 5s` to `60s`, how often Portfel redraws); a bare number means minutes. |
| `fa sync` / `fa rebuild` | Rebuild the database when a file changed / always. |
| `fa reset [--keep-exports] [--keep-manual] [--keep-accounts] [--market] [--backup ZIP] [--yes]` | Delete source files in the data folder and rebuild. |
| `fa mock-xtb [OUT_DIR]` | Write a synthetic xStation export. |

## Your data files

Files in the data folder are the source of truth; the database is rebuilt from them. All of them
can be edited by hand or through the UI. Save the CSV files as UTF-8 ("CSV UTF-8" in Excel). A row dated in the future
is counted from its day. Columns of your own are allowed; the table of saved rows in the app is then read-only.

| File | Content |
|---|---|
| `raw/xtb/<account>/*.xlsx` | Archived xStation exports (copied by `fa import xtb`, the inbox or the *Importy* page). |
| `manual/bonds.csv` | Bond purchases: `account_id,series,purchase_date,quantity,note`. Series like `EDO0736`; date `YYYY-MM-DD` (or `DD.MM.YYYY`); whole bonds of 100 zł. |
| `manual/asset_values.csv` | Dated values of items and balances of debts of *Majątek*: `item_id,date,amount,note`. A value holds until the next one; it is for the whole item, in its currency. |
| `config/assets.yaml` | Items of *Majątek*: assets and debts, with `id, name, kind, currency, share, since, until` (debts: `asset_id`); for an automatic value also `method` and, by kind, `county, place, area, soil, grams, make, model, year, yearly_loss`. A flat can also have `parking` and `storage`, constant amounts added to its value, or `parking_places`, how many to value from sales (only with `method: auto`); `storage_area` (m²) is only shown. |
| `manual/cash_balances.csv` | Bank balances: `account_id,date,balance,note`. The balance is in the account's currency and holds until the next row for that account; decimal comma accepted. |
| `config/accounts.yaml` | Accounts: `id, institution, kind (broker / bank / bonds), currency, alias, external_no, tax_wrapper (null / IKE / IKZE)`. XTB and bond accounts are added automatically, bank accounts on *Gotówka*; change `alias` to rename. |
| `config/settings.yaml` | Preferences: `network (offline / online)`, `live_source (poll / stream)`, `poll_seconds (120–3600)`, `stream_seconds (1–60)`, `inbox_dir`, `today_tile`. |
| `config/yahoo_tickers.yaml` | Optional: `XTB_SYMBOL: YAHOO_TICKER` for instruments the suffix rule maps wrongly. |
| `config/instruments.yaml` | Optional: `instruments: {SYMBOL: {asset_class: stock / etf / precious_metals / other, twin: VOO}}`. `twin` is the US ETF that "Estymacja z USA" follows, or `none`. |
| `config/bond_series.yaml` | Optional: a series or an official rate newer than the app, as `series: {CODE: {first_rate, margin, early_fee, maturity_interest, rates: {period: rate}}}`. |

The CSV files accept `,` or `;` as the separator. Every row is validated; a bad row is reported on
the page and skipped, never a crash.

## Development

```bash
pip install -e ".[dev]"
pytest                                          # never touches the network or real data
ruff check .
python scripts/check_no_private_data.py --all   # also runs as the pre-commit hook on staged files
fa ui --dev                                     # auto-rerun on save, plus a style preview page
python -m pip wheel . --no-deps -w dist         # the release wheel; try it with `uv tool install dist/<wheel>`
```

Project layout:

```
src/finance_analytics/   the package: all logic, plus the UI in app/
  app/                   Streamlit UI: pages in views/, design layer in ui/, theme in .streamlit/
  sources/               files -> SQLite: XTB parser, accounts, bonds, bank balances, inbox, sync
  market/                the only network code: Yahoo, NBP, GUS, property prices, car offers, cache, online/offline gate, live quotes
  portfolio/             pandas maths: valuation, returns, attribution, dividends, inflation, bonds, property
  db/migrations/         numbered SQL migrations
  resources/             public data shipped with the app: bonds, model portfolios, counties
  mock/                  synthetic data generators for tests and the demo
scripts/                 XTB export inspector (masked report), privacy check
docs/                    decision log, UI guidelines, XTB export format
tests/                   pytest; synthetic data only, no network
```

Read `docs/decisions.md` (requirements, decisions, open questions) before proposing a change, and
`docs/ui-guidelines.md` before changing a page. Never commit real financial data: test fixtures
are generated in code, and the hook must never be bypassed.

## Limitations and roadmap

- **XTB only** among brokers. Bank statement importers (Revolut, Erste, Trade Republic, Wise) are planned but wait for a masked inspection of real exports; until then bank cash is entered by hand.
- **XTB format details not yet seen in a real export** (Closed Positions values, fees, FX conversion, the currency of USD instruments held on a PLN account) are handled by assumptions that the import reports as warnings. Stock splits are detected heuristically.
- Tickers are mapped to Yahoo by suffix (`.US`, `.UK`, `.DE`, `.PL`); anything else needs a line in `config/yahoo_tickers.yaml`.
- The shipped bond data must be refreshed with each release; newer interest periods are computed from CPI or the NBP rate and labelled as such.
- Tax figures are estimates, not tax advice.
- Ideas for later: a customisable home page built from modules, editing asset classes in the UI, more benchmarks than the S&P 500.
- **Licence:** MIT, see [LICENSE](LICENSE).
