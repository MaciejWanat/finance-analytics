# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). Decision IDs (`D-xxx`) point to `docs/decisions.md`.

## [Unreleased]

## [0.20.2] - 2026-12-30

### Fixed

- "Majątek": a flat from a developer counts as if it had been bought finished, for its price with the cost of the works.
  The day it was finished no longer makes a step on the charts, and typing it in is optional. Until now an automatic
  value also lost on that day all the growth of prices since the purchase, so the flat and the net worth were too low and
  the line of "Wartość majątku" fell to zero. The amount with the finish is now always the developer's price with the
  cost of the works. If you typed in a valuation there, correct it and add the valuation as a new value with a later day
  (D-174).

## [0.20.1] - 2026-12-30

### Changed

- "Majątek": the parking place and the storage room of a flat are asked about apart, each in a tab of its own in
  "Zaktualizuj" and under a heading of its own in "Dodaj". The field for the price you paid is there at once; leave it
  empty when you have none. "Nie znam kwoty, wyceń z cen sprzedaży" values a parking place from sales (D-173).

## [0.20.0] - 2026-12-30

### Added

- "Majątek": a flat can have a parking place and a storage room, added to its value. The app can value the parking place
  itself, by the median of second-hand places in garage halls nearby, or you type the amount in. The storage room is a
  constant amount that you type in, with its size if you like: too few are sold on their own to value it. The fields
  are in "Dodaj" and, for a flat you already have, in "Zaktualizuj" on the tab "Parking i komórka". Click "Pobierz ceny"
  once after choosing to value the parking place (D-170, D-171, D-172).
- "Majątek": the tile "Wartość majątku" shows what your things gained or lost in the chosen period and how that changed
  day by day, without the portfolio and without the money you spent on buying and finishing them. It replaces "Zmiana w
  okresie" (D-171).

### Changed

- "Majątek": "Kupione i sprzedane" and "Wykończenie" have no "+" and are no longer green: it is money spent, not a gain
  (D-171).
- "Majątek": the button that saves in the window "Dodaj" says just "Dodaj", without a plus, and stands on the right
  (D-171).

## [0.19.1] - 2026-12-30

### Changed

- "Czy pobiłeś giełdę?" is one number again, without currencies: how much more or less your investments gave than the
  S&P 500 bought with the same deposits in exactly the currencies you invest in. The badges "wybór" and "waluty" are
  gone; what the rates gave or took is on "Wynik na walutach". The tooltip is shorter, and the S&P 500 line on the chart
  follows and is called "S&P 500 w Twoich walutach". What the index would have given with the dollar stays on "Co by
  było, gdyby…" (D-169).
- USD/PLN is again followed only when something you hold needs it (D-168).

## [0.19.0] - 2026-12-29

### Added

- "Majątek" (a new page after Portfel): everything you own minus your debts on one page: the portfolio, a flat, land,
  cars, physical gold, PPK and other items, minus mortgages and loans. A value or balance entered by hand holds until
  the next, and an old one gets a reminder. The net worth over time, and where the change of the things you typed in
  came from: valuations, things bought and sold, debt repaid and new debts, without investments and cash (R-022, D-143,
  D-144, D-163).
- "Majątek" can value most things automatically. Flats, garages and commercial premises from notarial deeds in the public
  register of prices, by county and size (flats by district too), or from a value you know (such as the purchase price)
  moved with the prices of the county. Houses and building plots from a value you know, farmland from one or from the
  county's median per hectare, gold by its weight at the NBP price, a car from its known value, the index of used cars
  and its age. Each valuation says where it comes from, its usual range and how far to trust it, measured on real sales.
  Only the county's code, the kind of property and dates are sent (D-145, D-146, D-147, D-149, D-150).
- "Majątek" can tell what sellers ask for a car like yours: "Sprawdź ceny ofert" reads one page of the newest offers on
  Otomoto and shows the median and the middle half. You correct the amount if needed and save it. It happens only when you
  click, and sends the make, model and year, nothing else (D-155).
- "Majątek": the button "Dodaj" under the table of items opens a window where you first choose what to add (a flat, a car,
  gold, a loan and so on) and then fill in a form made for it (D-156).
- "Majątek": when you add a flat, you say whether you bought it from a developer or second-hand. From a developer you
  give its price and, if it is finished, the value with the finish; an unfinished flat needs the price alone (D-159).
- "Majątek": for a flat from a developer the page tells how much went into finishing it, the value with the finish less
  the developer's price, apart from the change of valuations. For a flat finished later, mark the new value in
  "Zaktualizuj" (D-164).
- "Majątek": the button "Zaktualizuj" opens a window with everything about one item or debt: a new value or balance, the
  amounts entered so far, its data and removing it. The long forms at the bottom of the page are gone (D-158).
- "Majątek": sale prices come from the state's files of the whole register instead of its map service, which left out most
  sales in many cities (Poznań: 51 of 32 677 flats since 2018). More places have their own price index and a measured
  error, and a county takes one download instead of dozens. The next update replaces the prices already there (D-160).
- "Majątek": "Jak powstały wyceny" says in złoty how far off a value can be, for half of the checked sales and for one in
  five, and explains with an example how that is measured (D-161).
- "Majątek": a large chart of how the value of the things you typed in changed over time, without the portfolio, before
  and after debts or split into kinds (D-162).
- "Majątek": the list "Dzielnica lub okolica" fills in right after you choose the county of a flat, before anything is
  saved. Offline it waits for a click on "Pobierz okolice" (D-157).
- "Majątek": amounts are shown with grouped thousands while you fill in a form, such as `1 234 567,89`, and the column
  "Nazwa" is as wide as the longest name (D-156).
- "Co by było, gdyby…": the chart of "Gdybym zrobił inaczej" can show each line's return in per cent ("Zwrot %", TWR
  since the start of the period), next to the result and the value in złoty (D-141).
- Ustawienia, "Zużycie zasobów": a tile with the CPU of the whole computer, split into this app and other programs, so
  on a shared machine (a Raspberry Pi) you can see which one is busy. The tile with the app's own CPU, "Procesor
  (1 rdzeń)", is now called "Procesor: aplikacja" (D-142).
- `start.bat` and `start-demo.bat` for Windows: a double click starts the app on your own data (port 8501) or on the
  synthetic demo data (port 8502). When it already runs, they only open the page.
- The menu always shows every page. "Importy", "Dane rynkowe" and "Ustawienia" are no longer hidden behind "View 3 more".
- The treasury bond series sold in January 2027, from OTS0427 to ROD0139 (D-026).

### Changed

- "Czy pobiłeś giełdę?" answers in złoty, with the dollar included: how much more or less you have than if the same
  deposits had always gone into the S&P 500. Two badges split the difference into "wybór" (your choice of investments)
  and "waluty" (not holding everything in dollars), and the tooltip shows your result next to the S&P 500's, so it adds
  up with "Wynik w okresie". Before, currencies were left out, and the tile could say "Tak" when the index would have
  left you with more money. The S&P 500 line on the chart follows (D-166).
- "Czy pobiłeś giełdę?" follows the S&P 500 up to now also from 3M up, where it ended at the index's last close, so your
  result in its tooltip is the one of "Wynik w okresie". Offline it still ends at the last close saved, as your
  investments do, and says so. In 1T and 1M offline, quotes newer than the saved prices no longer move the index alone
  (D-167).
- USD/PLN is followed together with the S&P 500 also when you hold nothing in dollars (D-166).
- Portfel: "Wynik w okresie" says that it includes the result on currencies, in its tooltip, under the main chart and in
  "Pełny wykres".

### Fixed

- Obligacje: deleting a saved purchase no longer removes another one when `bonds.csv` was edited by hand. The page reads
  such an edit before it shows the list, and when the file changes before you confirm, nothing is deleted and the page
  says so. The purchase to delete is named with its account too (D-153).
- Gotówka: "Zapisz zmiany" under "Zapisane salda" no longer deletes balances that are in `cash_balances.csv` but were not
  read in yet: a row dated in the future now locks the table and says why, and a row added to the file by hand is read
  when the page opens (D-152).
- A row dated in the future in `cash_balances.csv`, `bonds.csv` or `asset_values.csv` is counted from its day. Before, it
  stayed left out, with the note "data jest w przyszłości", until the file changed or the database was rebuilt (D-154).
- A `cash_balances.csv` or `bonds.csv` not saved as UTF-8 (a plain CSV from a Polish Excel) no longer stops the whole sync
  and the page with an error. "Gotówka" and "Obligacje" say what is wrong and do not write to such a file; until it is
  saved again as UTF-8, its rows are not counted (D-154).
- "Zapisz zmiany" on "Gotówka" and "Majątek" no longer deletes columns you added to the CSV file yourself: the table is
  locked and names them. Adding a balance or a value with the form still works and keeps them (D-154).
- Adding a balance or a bond purchase to a CSV file whose columns are in another order puts each value under its own
  column, instead of writing a row that is then rejected (D-151).
- A note typed with a balance or a bond purchase is no longer lost when the CSV file has no `note` column: the column is
  added to the file (D-165).
- Importy: a CSV file is not added to a saved file that lacks a column, which gave broken rows. The page names the column
  (D-165).
- Gotówka: "Zapisz zmiany" says so when `cash_balances.csv` is open in a spreadsheet and cannot be written, instead of
  stopping with an error (D-165).
- "Przebuduj bazę z plików" clicked right after an import no longer shows a second, greyed-out row of buttons while it
  works; the same went for the forms on Gotówka and Obligacje saved twice in a row (D-140).
- "Przebuduj bazę z plików" shows a spinner and cannot be clicked again until the rebuild ends, like "Importuj" (D-140).
- Obligacje: "Dodaj zakup obligacji" accepts a purchase when you already hold a bond. It refused every series as unknown,
  so only the first purchase could be added in the app (R-008).

## [0.18.4] - 2026-12-23

### Changed

- The small charts in the tiles of Portfel and Zwroty have a point every weekday in 3M, YTD and 1R, and every week in 3L
  and "Maks.". They had one a week or a month, so 3M was drawn from 14 points and a year from 13 (D-139).
- "Rocznie od początku": its curve starts a month after the first deposit, as the result of the first days on a yearly
  basis says nothing yet and flattened the rest (D-139).

### Fixed

- Charts on Portfel follow the width of their place when the menu is opened or closed or the window is resized; they
  kept the width they were first drawn at (D-139).

## [0.18.3] - 2026-12-22

### Changed

- Less work on every redraw, with the same figures (D-135). On the demo data: Portfel with a new price and the filter on
  about 44 ms instead of 62, "1T" 61 instead of 75 and "1M" 62 instead of 92; Zwroty without a new price 86 ms instead
  of 164; "Co by było, gdyby…" about 95 ms instead of 145, and 110 instead of 280 for a period opened the first time.

### Fixed

- With "Dzisiaj" counted by US sessions, the 1D period on Portfel, Zwroty, Porównanie and Dywidendy now ends with the
  session the tile shows. Before the US open it also took in this morning's prices, so "Wynik w okresie" and its TWR
  could differ from "Dzisiaj" and from their own chart (D-124).
- "Estymacja z USA": US post-market prices from midnight to 2:00 no longer move the new day. On a Saturday they made a
  session of a day without one, and "Dzisiaj" showed it instead of Friday (D-125).
- "Wynik w okresie" on "Maks." is the whole profit again, the first day's result included; it was left out when the
  first purchase was made at a price other than that day's close, mostly with the filter on. The same for XIRR from
  the first day, the S&P 500 comparison and "Co by było, gdyby…" (D-126).
- "Czy pobiłeś giełdę?" in 1T and 1M with "Po inflacji" compared a real portfolio with a nominal index; the gap and
  both returns now match the ones without the switch (D-127).
- The currency gain of positions without market quotes is counted as currency, not as "Inne", in "Wynik na walutach",
  the "Dzisiaj" breakdown and the split on Zwroty, where such positions are now listed too (D-128).
- A day on which only the S&P 500, a currency you do not hold or an instrument already sold moved no longer counts as
  a session for "Dzisiaj" (D-129).
- "Co by było, gdyby…": the tax saved on IKE/IKZE nets sales by the year they settle in, like the PIT-38 estimate
  (D-110); the default monthly deposit of a history shorter than a year is averaged over its own months (D-129).
- "Dzisiaj" and every other result no longer start from a wrong price when Yahoo leaves past days out of its daily
  prices, as it did with European ETFs for 18 and 21 December 2026. Such a day ends with the last quote saved within
  it until Yahoo gives its close; before, a price from the middle of the session could stay as the close (D-130).
- "Estymacja z USA": the price at the US close is the closing one, not that of the first minutes of the post-market
  (D-131); after an early close in London (24 and 31 December) ETFs whose US twin does not trade before the US open are
  estimated from that open, instead of not at all until London's next session; funds of one industry ("S&P 500 Banks",
  "MSCI World Real Estate") no longer follow the whole index (D-132).
- US post-market prices from midnight to 2:00 no longer move the new day for US shares held directly either. "Dzisiaj"
  showed them until the next pre-market, and on a weekend as a session of Saturday instead of Friday's. The 1D, 1T
  and 1M curves of a finished day end at the US close, as its value does, not at the last post-market price (D-133).
- With live prices from the stream, USD/PLN comes seconds after the start instead of after 5 minutes. Yahoo's stream
  does not send it at the moment, so until the first poll everything in dollars was valued at the NBP rate and "Dzisiaj"
  then jumped; at night, when only currencies trade, the rate did not move at all (D-134).
- Zwroty no longer stops with an error at "Rachunki" when there is no CPI data, or when it starts later than the chosen
  period.
- Tables show "–" instead of "None" in a column without a single value, e.g. "XIRR" and "TWR rocznie" on Zwroty for a
  week. The axis of "Spadki od szczytu" shows fractions of a percent for a shallow drawdown, not "0%" several times.
- The charts on Portfel and the enlarged tile charts no longer have Plotly's "Share chart..." button. Newer versions of
  plotly.js show it by default; after a confirmation it would have uploaded the chart with its figures to Plotly's
  server. Nothing was sent without that confirmation (D-136).
- On a phone the menu no longer opens over the page, and the chart toolbar no longer covers the legend or the range
  buttons of "Pełny wykres" (D-136).
- On a phone the page scrolls also when the finger starts on a chart; before, that zoomed the chart instead. A tap shows
  the values. Zooming with a finger stays in "Pełny wykres", where a double tap resets it and "Maks." now fits on the
  screen; on the narrowest phones "6M" gives way (D-137).

## [0.18.2] - 2026-12-19

### Fixed

- XTB import: the parts of a limit order filled over hours or days (`OPEN BUY 1/10`, `5/10`, ..., each with its own
  position ID) now all count towards their position's cost, instead of "no matching position" and "3 of 10 units"
  warnings (D-120).
- Porównanie and the Portfel filter: the cash class no longer jumps by tens of percent and then sticks at −100%. A
  purchase or sale now counts at what it really cost or brought, so the gap between the trade price and the day's
  close is the instrument's result, not the cash's; the cash earns only currency moves and interest (D-121).
- TWR counts a withdrawal at the end of its day, so an instrument or class sold in full no longer drops to −100% on
  the day of the sale and stays there on Porównanie; the sale day shows the move to the sale price (D-122).

### Changed

- Porównanie no longer adds the cash class to the default lines; it can still be picked (D-121).

## [0.18.1] - 2026-12-19

### Fixed

- XTB import learns two more cash operation types: `Stocks/ETF sale` (a sale, like `Stock sell`) and `Custody fee`
  (a fee, like `SEC fee`) (D-119).
- Porównanie no longer crashes with a division by zero when a part (e.g. an asset class that was sold out or never
  held) has no flows or no value on some days: those days count as no return (D-022).
- Obligacje show the interest rate with two decimals (e.g. 5,65% instead of 5,7%), in the holdings table and in the
  "Parametry Twoich serii" table.

## [0.18.0] - 2026-12-18

### Added

- **"Portfele modelowe" page**, after Porównanie. It sets today's allocation beside the nine ready-made portfolios of
  Marcin Iwuć's portfolio calculator (cautious, moderate, aggressive): which one is closest, the shares per class side
  by side, and what is missing three ways: what to move between classes, what to buy without selling, and how to split
  a new deposit. Bank cash counts with the investments; switch "Z gotówką w banku" off to leave out an emergency fund,
  which the models do not cover. What a model lacks is named by its class, e.g. "Gotówka (poza modelem)" against
  60/40. Every instrument gets a class of the models by rules (stocks by exchange, funds by the index in their name,
  bonds by type); `model_class:` in `config/instruments.yaml` corrects one, and `config/model_portfolios.yaml` adds
  your own models or newer weights of the built-in ones (D-116).
- **"Krypto", a class of its own.** Notes and funds on bitcoin and other coins (e.g. `BITC.DE`) were "Inne" on Portfel
  and "Bez klasy" on "Portfele modelowe". They now show as "Krypto" in the allocation, the holdings, the filters by
  class and on Porównanie, and as a group of their own against the model portfolios ("Krypto (poza modelem)"; your
  own model may hold `crypto`). Funds of crypto companies (miners, blockchain) stay ETFs. The next start rebuilds the
  instruments (D-118).

### Fixed

- A tile value that grew longer on a rerun (e.g. "31 242 zł" to "274,1 tys. zł") is no longer cut at the tile's
  edge after its digits roll (D-074).

### Changed

- Portfel remembers "Estymacja z USA": switched on, it stays on after a page reload and a restart of the app, like the
  period (D-115).
- The sparkline of "Dzisiaj" on Portfel shows how the day it describes went, every 5 minutes, in every period: the
  same course as 1D, as the result since the previous close (or session), ending at the tile's percentage. Without
  5-minute quotes of that day (offline before a fetch) it keeps the last month of sessions. On a Monday counted by US
  sessions the weekend is left out (D-117).

## [0.17.0] - 2026-12-17

### Added

- **"Estymacja z USA" switch on Portfel**, next to "Po inflacji" and off by default. ETFs bought in Europe stop trading
  at 17:30 while the US session runs until 22:00, so "Dzisiaj" could stay almost flat on a day when the S&P 500 rose.
  With the switch on they go on moving like a US ETF on the same index (S&P 500 → VOO, MSCI World → URTH, …), together
  with the dollar; while Europe trades, the real price counts. It covers the whole page and the last 40 days. Its
  tooltip lists your ETFs and their twins; `twin:` in `config/instruments.yaml` adds or changes one (D-113).

### Fixed

- With the app opened in the morning, closed, and opened again in the evening, ETFs listed in Europe kept the morning's
  price for the rest of the day, so "Dzisiaj" missed their afternoon. The newest saved price of the day counts now (D-114).

## [0.16.0] - 2026-12-16

### Added

- The version of the running app shows at the bottom of the sidebar on every page, and on Ustawienia.

### Changed

- **Optymalizacja podatkowa** proposes only as many shares as the tax needs ("4 z 5"), not always the whole position.
  It follows what XTB can do: an order for a number of shares takes the oldest ones, so a newer position is still sold
  whole unless the older ones go too. Each sale says how to place it in XTB (D-112).

## [0.15.0] - 2026-12-16

### Added

- **Optymalizacja podatkowa page:** what is worth selling before the year ends to pay less PIT-38, and the last day to
  do it on each exchange. It nets this year's sales with losses of the five years before (worked out from your history,
  correctable) and your result at other brokers, then proposes the smallest sale that takes the tax to zero, or that uses
  a loss about to expire. Choose between closing chosen positions and oldest first (FIFO), change the list and see the
  tax at once. Positions whose repurchase would cost more than they save are left out. An estimate, not tax advice
  (D-109).
- Treasury bond series sold in December 2026 (OTS0327, ROR1227, DOR1228, TOS1229, COI1230, EDO1236, ROS1232, ROD1238),
  so they no longer need an entry in `bond_series.yaml` (D-026).

### Changed

- The PIT-38 estimate counts a sale in the year it settles, not the year it was made: one in the last days of December
  belongs to the next year (D-110).
- **Clearer Polish across the app:** page descriptions, tooltips, tile captions and messages were reviewed and the
  awkward, ungrammatical or outdated ones rewritten. Counts now use the right form ("1 dzień temu", "2 wiersze").
- **Much lighter on a small computer such as a Raspberry Pi:** an open Portfel computes something only when a price
  changes, and then only the last day; in between it just redraws. On a PC a redraw takes about half the time with a
  new price and a seventh without one. Other pages load faster too, "Co by było, gdyby…" and Obligacje the most. The
  numbers and the redraw pace you set stay the same (D-111).
- Without a new price, the right end of the 1D, 1T and 1M charts moves every 5 minutes instead of on every redraw.
- The daily market update runs in the background instead of stopping the page; new data shows once it is complete. After
  a failure it waits 2 minutes before trying again.
- The database writes to disk less often. After a sudden power cut the last moments' prices may be missing; they are
  downloaded again.

### Fixed

- Portfel no longer fails with "Po inflacji" on and the filter set to only bonds or only cash.
- "Wynik %" of a position bought today uses the NBP rate for its cost, like every other purchase, not the live one.
- Quotes corrected by Yahoo without adding new ones now show at once on the 1D, 1T and 1M charts.

## [0.14.1] - 2026-12-15

### Changed

- **`fa ui --no-open` uses less memory on Linux and macOS:** once the database is ready, it turns into the
  Streamlit process instead of waiting beside it, which frees what reading your files had loaded, about 130 MB (D-108).

### Fixed

- `fa ui`'s own lines (the data folder, the address, the sync result) come before Streamlit's when the output goes
  to a log rather than a console.

## [0.14.0] - 2026-12-15

### Added

- **Breakdown of "Dzisiaj":** hovering over the tile's "?" shows today's result without currencies first,
  then what it came from in zł: stocks, ETFs and metals (in their own currency), bonds, currencies and the rest.
- **Portfolio filter on Portfel:** a "Filtr" button next to "Okres" limits the page to chosen asset
  classes and/or instruments; other pages always show the whole portfolio. Every number and chart then covers only that part, measured like a portfolio of its
  own: buying an instrument is a deposit into the part, selling it or a dividend a withdrawal, so TWR, XIRR and the
  result show what the chosen holdings earned. Kept while the browser tab is open.
- **"S&P 500 dla porównania" on the Portfel chart:** a dotted line of the same deposits and withdrawals put
  into the S&P 500 (with dividends), for the whole portfolio or the filtered part.
- **S&P 500 in 1D:** the "S&P 500 dla porównania" line and the "Czy pobiłeś giełdę?" tile now work within the
  day too, from S&P 500 quotes every 5 minutes, which are fetched together with your instruments.
- **Portfel opens on the last period you chose,** also after restarting the app (saved in `settings.yaml`).
- **Porównanie page:** up to 8 lines on one chart: the whole portfolio, asset classes, single instruments and the
  S&P 500. Each part is measured like a portfolio of its own, so the lines compare the cumulative TWR of what you
  actually held (or, with "Wartość w zł", its value). A line breaks while nothing is held and continues after a
  repurchase. Every period, 1D included; a table under the chart gives each line's TWR, result in zł, largest fall
  and end value.
- **"Co by było, gdyby…" page:** answers to questions about your investments (the XTB accounts and bonds, without
  bank accounts), for a chosen period, before or after tax ("Na rękę") and optionally after inflation:
  - **the same money elsewhere:** your deposits and withdrawals put into the S&P 500, MSCI World, WIG20TR, gold,
    treasury bonds of a chosen type, or kept in a sock, on one chart with a ranking (value, result, difference,
    XIRR, the currency part);
  - **your decisions:** what selling cost or gave compared with holding on, the best and worst purchase, and whether
    your timing beat equal monthly deposits;
  - **costs and taxes:** taxes, fees and commissions paid plus a PIT-38 estimate, and what IKE and IKZE saved;
  - **curiosities:** the average per day and month, what the first 1 000 zł is worth, the best and worst day and
    month, what inflation ate, and when you reach a target (saved in `settings.yaml`).
- **Gold price from NBP** and the MSCI World (IWDA) and WIG20TR (Beta ETF) series are fetched with the market data.
  When a line starts later only because older quotes are not downloaded yet, the page says so and points to
  "Dane rynkowe".
- **Commissions from the XTB export** are now read (open and closed positions) and counted as a cost.
- **`fa ui --address`:** run the app on another computer at home and open it from your PC's browser.
  `--address 0.0.0.0` opens it to the home network, without a password, and `fa ui` then prints a warning saying so.
  Without the option the app still listens on this computer only.

### Changed

- **Portfel's result tiles count only the investments:** "Dzisiaj", "Wynik w okresie", "Czy pobiłeś giełdę?",
  "Wynik na walutach", "Wpłacony kapitał", "Zysk do wpłat", "Rocznie od początku" and the "Wynik" chart leave the bank
  accounts out. A bank balance that falls because you spent money is no longer shown as a withdrawal, the S&P 500
  shadow portfolio no longer buys the index with your salary, and the annual rate is no longer pulled down by cash
  that earns nothing. "Wartość portfela", the "Wartość" chart and "Alokacja dziś" still include the cash at banks.
- **"1T" and "1M" every hour:** the charts of a week or a month are no longer a few straight segments. The main
  chart on Portfel, the tiles' small charts and their "Pełny wykres", and on Zwroty the TWR, the falls from the peak
  and the split into prices and currencies are drawn every hour from Yahoo's hourly prices, with weekends left out
  of the axis. Each line still starts at the period's starting value and ends at the figures above it. Online the
  hourly prices are fetched on their own; offline a "Pobierz notowania godzinowe" button fetches them when you ask.
- **Portfel is a daily check:** it answers how you are doing in the period, whether you beat the S&P 500 and what
  your money is in today. Eight tiles in two rows: "Wartość portfela", "Dzisiaj", "Wynik w okresie", "Czy pobiłeś
  giełdę?"; then "Wynik na walutach", "Wpłacony kapitał", "Zysk do wpłat" and "Rocznie od początku". One main chart, the result in the period in zł (green above zero, red
  below), with a "Wynik | Wartość" switch for the value with deposits; the hover adds the return in % (TWR) of the
  portfolio and of the S&P 500 line. Below it "Alokacja dziś" across the whole width, then the positions.
  - "Alokacja dziś" is a thin bar with each part's share and amount under it, largest first and "Inne" last,
    instead of a tall bar and a table stretched over the page.
  - "Roczny zwrot (XIRR)" of the period is replaced by "Rocznie od początku": XIRR from your first deposit to
    today, the same in every period. A day or a month put on a yearly basis gave meaningless numbers; the rate of a
    period stays on Zwroty, for periods of a year or more.
  - The composition over time ("Skład portfela w czasie") moved to Zwroty.
- **"Czy pobiłeś giełdę?" ignores exchange rates:** the S&P 500 shadow portfolio now holds the same currencies as
  your portfolio, so a stronger euro or a weaker dollar no longer decides whether you beat the index. The tooltip
  gives your return without currencies and the S&P 500's return in dollars. The "S&P 500 dla porównania" line uses
  the same shadow.

### Fixed

- **Tables with a label for missing values** ("unknown", "–") no longer make Streamlit log an Arrow
  conversion traceback on every redraw; the labelled cells are sent as text.
- **No more stream tracebacks in the console:** with live prices from Yahoo's stream, every dropped connection
  or moment without network printed a long error from yfinance. The feed already reconnects on its own and shows
  the problem in its status, so these messages are no longer printed.
- **"Wynik na walutach" in 1D matches its chart:** the amount was counted from NBP rates (fixed around noon) while
  the chart showed market rates since the start of the day, so the two could even differ in sign. In 1D both now
  use the market rates.
- **Readable "Wartość portfela" chart on short periods:** the y-axis now follows the values instead of starting
  at zero, so a week's move ("1T", "1M") is no longer a flat line. Histories that start near zero ("Maks.") keep
  zero as the floor. The same applies to the value charts on Obligacje and Gotówka. Charts of one week also show
  dates under the axis again instead of "00:00" under every day.

## [0.13.0] - 2026-11-19

### Added

- **"Dzisiaj %" for every position on Portfel:** today's result of each holding, from the same close as the
  "Dzisiaj" tile: the change of one unit's price in the instrument's own currency, so a purchase or sale that day
  is not a gain or a loss.

### Changed

- **"Wynik %" of a position on Portfel leaves the currency out:** the instrument's move in its own currency, with
  the cost at the NBP rate of the purchase day. "Wynik (zł)" and every tile still count in PLN, currencies included.

## [0.12.0] - 2026-11-19

### Added

- **"Czy pobiłeś giełdę?" on Portfel:** "Tak" or "Nie" for the selected period, with the amount the portfolio is
  ahead of or behind the S&P 500, and a chart of that gap over time. The comparison is a shadow portfolio that put
  the same money into the S&P 500 (with dividends, in PLN) on the same days; the tooltip explains it and gives both
  returns. The index is downloaded with the other market data (D-080). The Portfel tiles are now in two rows,
  4 + 3, so their labels fit (D-081).
- **"Roczny zwrot (XIRR)" on Portfel:** the average annual return of the selected period, with deposits and
  withdrawals counted on their dates, and the same rate after inflation (or nominal, with "Po inflacji") below it.
  "Pełny wykres" shows how it developed. Shown for every period; a shorter one is put on a yearly basis too, so
  the numbers can be large. It fills the second row of tiles (D-083, D-084).
- **"1T" (a week) in "Okres"** on Portfel, Zwroty and Dywidendy, with daily points in the tile sparklines and
  the composition bars (D-078).
- **Zużycie zasobów on Ustawienia:** how much processor and memory the app uses, averaged over the last minute
  and five minutes, with the live price thread's part. Green, amber or red, with a hint what to change (e.g.
  switch the stream to polling or redraw less often); while it is red, a warning link also shows in the sidebar.
  Measured locally with the new `psutil` dependency; the first minute after start-up is left out (D-073).
- **Rolling digits in the tiles:** when a tile's number changes, only the digits that changed roll to the new
  ones, up or down with the change, with a short green or red flash. Nothing moves on the page around them, and
  with "reduce motion" set in the system the digits change without rolling (D-074).
- **"1D" and "1T" in "Pełny wykres":** the enlarged chart of a tile now also shows today every 5 minutes (from
  midnight) and the last week, and its vertical axis fits whatever range is in view, so a day's move is visible
  instead of a flat line (D-076).
- **Redraw every second with the stream:** Ustawienia → "Co ile odświeżać stronę" now goes down to 1 s (it was
  5 s). It costs more processor time: on the demo data about a fifth of one core instead of about 6 % (D-077).

### Changed

- **"Bieżące pozycje" shows every position** on Portfel, without scrolling inside the table (D-082).
- **Lighter live prices on Portfel:** a live redraw no longer values the whole history again. It is valued once
  and today's prices are laid over the last day, with exactly the same numbers. With the stream every 5 seconds
  the Portfel page itself now uses less than half the processor time it did (about 3 % instead of 7 % of
  one core on the demo data). While markets are closed the page redraws less
  often: every minute while only currencies trade, every 5 minutes at weekends (D-071).

### Fixed

- **"Wynik %" of a position sold in several parts** showed a loss instead of the real gain:
  only the last sale was kept, so the rest's cost was too high. Every sold part now counts (D-079).
- **Tiles line up again:** the sparkline and "Pełny wykres" sit at the bottom of every tile, so a tile with badges
  (e.g. two currencies) or a flat line no longer leaves the buttons at different heights.
- **No more blinking on live redraws:** the "Wartość portfela" chart, the tile sparklines and an open "Pełny
  wykres" now change in place instead of disappearing and being drawn again every few seconds, and the tiles no
  longer fade while they refresh. Zoom on the value chart stays while prices update and resets when you pick
  another period (D-072).
- **Prices stood still with the stream on:** Yahoo's stream can stay connected without sending any price, and
  the app still said "na żywo". Now, after a minute without a single price while markets trade, it fetches prices
  every 2 minutes instead, says "strumień milczy" in the sidebar, and tries the stream again every 5 minutes
  (D-075).
- **Quieter console in online mode:** a ticker with no fresh minute bars (its market is closed, or Yahoo answers
  empty for a moment) no longer prints "possibly delisted; no price data found" on every poll. Its last price
  stays in use as before.

## [0.11.0] - 2026-11-18

Prices that move by themselves: live every few seconds through a stream, and a "1D" period that
shows today every 5 minutes.

### Added

- **Open and closed exchanges** in the sidebar: USA, London, Germany (Xetra) and Warsaw, each
  with a lamp for its state (open, closed, pre-market, post-market) and the time to the regular
  open, or to the close while it is open. It accounts for each
  exchange's holidays and shortened sessions and for the weeks when daylight-saving time in the
  US and Europe differs, and it works offline (D-066, D-068).
- **Setting for the "Dzisiaj" tile** on Ustawienia: from midnight (default, as before) or by US
  sessions, for a portfolio with US-listed instruments: a new day starts at the US open, the result
  stays after the close until the next open, and moves between sessions (currencies, other
  exchanges, weekends) count towards the next one (D-067).
- **Live prices every few seconds** in online mode: choose on Ustawienia between polling (every
  2 min to 1 h, so Yahoo does not refuse) and a streaming connection to Yahoo, where prices arrive by
  themselves and Portfel redraws every 5 to 60 s. US
  pre-market and post-market prices count too. On Portfel the tiles, the value chart and the
  positions table redraw on their own, without reloading the page; a pulsing lamp in the sidebar
  shows the stream is live (D-069).
- **"1D" period** on Portfel, Zwroty and Dywidendy: the day of the "Dzisiaj" tile every 5 minutes,
  live, against the previous close; hourly composition bars and the day's TWR, falls and
  price / currency split. Online, 5-minute quotes from Yahoo arrive in the background; offline
  one button fetches them (D-070).

### Changed

- The "Dzisiaj" tile no longer shows the grey "sesja dd.mm" badge; when it shows an earlier
  session than today, its tooltip names the date (D-067).
- The "Wynik w okresie" tile's sparkline is red below zero and green above it, like the other
  result tiles.
- In online mode market data is also updated shortly after each US close, so the session's
  closing prices are final (D-067).
- Live prices are fetched in the background, so the network never delays a page; they count only
  on the day they arrive. The interval is set per source (`poll_seconds`, `stream_seconds`); an older
  `refresh_minutes` setting becomes the polling interval, at least 2 minutes (D-069).
- The "Przeliczam…" pill shows only when the whole page recalculates, not on live redraws (D-069).

### Fixed

- Dywidendy no longer fails for a period without any payment (e.g. 1M); it says there were none.

## [0.10.0] - 2026-11-18

Install a chosen version without git or a prepared Python: each release now has the app attached
as a wheel, installed with one `uv tool install` command (D-065).

### Added

- **Release wheel:** `uv tool install finance_analytics-<version>-py3-none-any.whl` installs the
  app with its own Python environment (uv downloads Python if needed); installing a newer wheel
  the same way upgrades it, and `uv tool uninstall finance-analytics` removes it.
- **Per-user data folder** for an installed app: `%LOCALAPPDATA%\finance-analytics\data` on
  Windows, `~/Library/Application Support/finance-analytics/data` on macOS,
  `~/.local/share/finance-analytics/data` on Linux, with `demo` next to it. Deliberately not
  Documents, which is often synced to OneDrive. `FA_DATA_DIR` still overrides it.
- `fa init` and `fa ui` print the data folder in use.

### Changed

- The UI moved into the package, to `src/finance_analytics/app/`, together with its
  `.streamlit/config.toml`; `fa ui` runs it from there. **Restart a running `fa ui` after updating
  a source checkout.**
- From source, the data folder is always `data/` in the repository (and `data-demo/` for the
  demo), no longer relative to the folder `fa` is run from.
- `fa mock-xtb` writes to the demo folder by default.
- README: installing a release with uv comes first; installing from source is for development.

## [0.9.0] - 2026-11-18

First release. The core scope works end to end: XTB accounts, treasury bonds and bank cash,
valued daily in PLN, fully offline. Version 0.9 rather than 1.0 because some details of the
XTB export are still assumptions (see *Known limitations*), so expect fixes before 1.0.

### Added

- **XTB import** of the xStation account history export: a folder, the zip xStation saves or a
  single `.xlsx`; PLN, EUR, USD accounts and IKE / IKZE sub-accounts; overlapping exports merged
  and cross-checked; partial fills, partial sales and stock splits handled (D-015, D-016, D-033,
  D-044, D-048, D-051). An inbox folder imports new exports by themselves (D-028).
- **Daily valuation in PLN** of positions, broker cash, bonds and bank cash, at NBP table A rates
  (D-008, D-019). Days without a market price use the user's own trade prices (D-052).
- **Returns:** TWR, XIRR, maximum and current drawdown, monthly returns (D-022), and the split of
  the PLN return into prices × currencies × other (D-023).
- **Dividends:** gross, withholding tax and net in PLN at the NBP rate of D-1, with a PIT-38
  estimate; none on IKE / IKZE (D-024).
- **Inflation:** GUS CPI, real returns, values in today's złoty and a "Po inflacji" switch on
  Portfel (D-025, D-041, D-058).
- **Polish retail treasury bonds** (OTS, ROR, DOR, TOS, COI, EDO, ROS, ROD) valued to the grosz
  from the issue-letter rules, with the parameters and official rates of every series sold from
  01.2019 to 11.2026 shipped with the app (data as of 2026-11-16) (D-026).
- **Cash at banks** entered by hand as balances on a date; CSV download, template and validated
  upload for all manual data (D-027).
- **Asset classes** including precious metals, with per-symbol overrides in `instruments.yaml`
  (D-040); Yahoo ticker overrides in `yahoo_tickers.yaml` (D-039).
- **Pages** (UI in Polish): Portfel with tiles for today's result, the period result, the result
  on currencies and profit vs deposits; Zwroty, Dywidendy, Obligacje, Gotówka, Importy,
  Dane rynkowe, Ustawienia. Tooltips explain every number (D-012).
- **Privacy:** offline by default; market data is fetched only on request, or automatically in
  online mode, and requests carry only tickers, currency codes and dates (D-021, D-031). Network
  code is confined to `market/`, Streamlit telemetry is off and the server binds to `localhost`
  (D-011). A pre-commit hook keeps real data out of the repository (D-014).
- **CLI** `fa`: `init`, `ui`, `demo`, `import xtb`, `import inbox`, `update-market`, `settings`,
  `sync`, `rebuild`, `reset`, `mock-xtb`. `fa demo` runs the app on synthetic data.

### Known limitations

- XTB is the only broker. Bank cash is entered by hand; statement importers wait for real exports.
- Some XTB export details have not been seen in a real export yet (Closed Positions values, fees,
  FX conversion, the currency of USD instruments on a PLN account). They are handled by
  assumptions that the import reports as warnings (Q-006). Stock splits are detected heuristically.
- Tickers map to Yahoo by suffix (`.US`, `.UK`, `.DE`, `.PL`); others need `yahoo_tickers.yaml`.
- Bond series and rates newer than the shipped data are computed and labelled, or need
  `bond_series.yaml` for a new series.
- Tax figures are estimates, not tax advice.

[0.20.2]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.20.2
[0.20.1]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.20.1
[0.20.0]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.20.0
[0.19.1]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.19.1
[0.19.0]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.19.0
[0.18.4]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.18.4
[0.18.3]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.18.3
[0.18.2]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.18.2
[0.18.1]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.18.1
[0.18.0]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.18.0
[0.17.0]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.17.0
[0.16.0]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.16.0
[0.15.0]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.15.0
[0.14.1]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.14.1
[0.14.0]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.14.0
[0.13.0]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.13.0
[0.12.0]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.12.0
[0.11.0]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.11.0
[0.10.0]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.10.0
[0.9.0]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.9.0
[0.18.1]: https://github.com/MaciejWanat/finance-analytics/releases/tag/v0.18.1
