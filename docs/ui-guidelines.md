# UI guidelines

The design system of the Streamlit UI. It covers how pages are laid out, which building
blocks to use, how charts and numbers look, and what to check before a UI change is
done. Decisions behind it: D-005 (Polish UI), D-011 (privacy), D-012 (UI layer).

The UI is a data tool for one person's money. **Clarity and trust beat novelty:**
- every number must be readable, labelled and consistent across the app;
- no decoration that competes with the data;
- nothing loaded from the internet.

---

## 1. Principles

1. **Data is the loudest thing on the page.** Chrome (borders, gridlines, labels) stays quiet; colour is spent on data.
2. **One headline per view.** A page leads with its KPI row and one main chart; details come after.
3. **A control sits right above what it changes.**
   - A filter that scopes the whole page goes at the top (e.g. *Okres*).
   - A filter for one block goes directly above that block (e.g. *Podział*).
   - Never put a control where its effect is off-screen.
4. **Same thing, same look.** One builder per chart form, one table helper, one formatter per kind of value. Pages never style things by hand.
5. **Honest numbers.** No percentage that misleads (a +9 000% from a tiny base becomes an amount). Simplified metrics say so in their `help`. Missing data is shown as "–" and explained, never as 0.
6. **Private by construction.**
   - No external fonts, CDNs, images or analytics.
   - Error displays carry no external links.
   - Charts go through `show()`: its config turns off plotly.js's "Share chart..." upload (D-136).
   - Account numbers are shown masked (`…123`).
7. **A finger scrolls the page.** On a touch screen a chart takes only taps (`ui/touch.py`, D-137); zooming belongs in the
   enlarged chart.

## 2. Page anatomy

Every page in `src/finance_analytics/app/views/` follows this order (skip what does not apply):

| # | Block | How |
|---|---|---|
| 1 | Title + one-line purpose | `page_header(title, caption)` |
| 2 | Guard states (no DB, no data, missing prerequisite) | `empty_state(...)` + `st.page_link` to the page that fixes it, then `st.stop()` |
| 3 | Page-wide filter | `st.segmented_control`, one row, label in Polish |
| 4 | KPI row (≤ 5 tiles; Portfel, the daily check, has 8 in two rows of four (D-092, D-095); `kpi_row(..., columns=4)` keeps a shorter row's tile width; keep deltas short so they do not wrap; values shrink to fit a narrow tile) | `kpi_row([Kpi(...)])`; every tile has a `trend` so heights match |
| 5 | Main chart | `section(...)` + one builder from `ui/charts.py` |
| 6 | Block filter + detail charts | control directly above `st.columns([3, 2])` |
| 7 | Table | `table(...)`, sorted by the most important column |
| 8 | Notes / warnings | `st.expander(":material/warning: …")` at the bottom |

Use `layout="wide"` (set once in `main.py`). Sections are separated by `section()` headings, not by dividers.

## 3. Building blocks (`src/finance_analytics/app/ui/`)

| Need | Use | Never |
|---|---|---|
| Money, numbers, %, dates | `ui/fmt.py`: `fmt_money`, `fmt_money_compact`, `fmt_number`, `fmt_pct`, `fmt_date` | f-strings with `:,.2f`, English separators |
| KPI tiles | `kpi_row`, `Kpi(label, value, delta, help, trend, trend_kind, series)`; with `series` (daily history) the tile gets a "Pełny wykres" button that opens a zoomable chart in a dialog (`detail_chart`, range buttons and slider); the sparkline is our own Plotly chart with a Polish hover (`trend_kind="money"` → `12 345,67 zł`, `"pct"` → `+3,4%`) | bare `st.metric`; its built-in `chart_data` sparkline (raw numbers in the hover) |
| Tables | `table(df, numbers=, percents=, signed=, datetimes=, trends=, labels=, search=)`; `search="key"` adds a live filter field (D-057); `height="content"` shows every row instead of ten (D-082) | bare `st.dataframe`; `column_config` number formats |
| An amount typed by the user | `money_input` from `ui/money.py`: shows `1 234 567,89`, returns a `Decimal` or None (`money_error(key)` says why); outside `st.form`, so put the form in `@st.fragment` or a dialog (D-156) | `st.number_input` for money: it cannot group thousands |
| A window of a page's own | `st.dialog` with what it shows under `PAGE_DIALOG` and `DIALOG_OPEN` set while it is drawn, as in `ui/wealth_add.py` and `ui/wealth_update.py` (D-156, D-158): it survives a full run and closes with the page | a dialog opened only by its button: any full run closes it and loses what was typed |
| Every row of a CSV file, to edit | `saved_rows_editor` from `ui/saved_rows.py`, with rows read from the file, the columns `write` keeps (`file_columns`, D-154) and `sync_edited_files` at the top of the page (D-152) | `st.data_editor` on rows from the database: saving replaces the file, so a row not synced yet is lost |
| Charts | `area_total`, `line_chart`, `stacked_bars`, then `show(fig, key=)`; part-to-whole today: `allocation` (components) | `px.*` defaults, `st.plotly_chart` directly, `theme="streamlit"` |
| Colours | `ui/theme.py`: `TOKENS[mode]`, `color_map(keys, mode)` | hex codes in pages |
| Empty / guard states | `empty_state(title, body, icon=, steps=)` | `st.info` walls of text |
| Explaining terms | `help=G[...]` from `ui/glossary.py` on KPIs, `section(..., help=)`, filters, and `table(..., helps=)` for column headers | ad-hoc tooltip texts written in a page |
| Long actions | button with a spinner state (see §6) | plain `st.spinner` under a button |
| Messages shown once (after a save, an import) | `with message_slot():` around the `st.success`/`st.warning` (D-140) | a conditional message straight on the page above controls: when it goes, they show twice during a slow run |

If a page needs something these do not cover, **add it to `src/finance_analytics/app/ui/` first** (with a test in `tests/test_ui_layer.py`) and then use it. Do not inline it in the page.

## 4. Charts

Load the `dataviz` skill before designing a new chart form.

- **Pick the form by the job:**

  | Job | Form |
  |---|---|
  | one series over time | `area_total` |
  | several series to compare | `line_chart` |
  | composition over time | `stacked_bars` (weekly ≤ 100 days, monthly otherwise) |
  | part-to-whole today | `allocation`: a thin bar over each part's swatch, name, share and amount (D-096; no donuts, no tall bar across a page) |
  | value per part today, compared | `category_bars` (one column per part, share above it) |
- **Colour follows the entity, never its rank.**
  - Assign slots with `color_map` over a stable (alphabetical) key order.
  - More than 8 parts: keep the 7 largest and fold the rest into `OTHER_LABEL` ("Inne").
- **Legend for 2+ series; none for one** (the section title names it). **Never two y-axes.**
- **Axes and labels:** Polish separators (the template sets `separators=", "`); numeric dates (`07.2026`); hover values in `zł` or the instrument currency; hover dates `dd.mm.yyyy`.
- **Text never wears a series colour.** Labels and values use ink tokens; the coloured mark next to them carries identity.
- **Light and dark:** pass `current_mode()` to every builder; the palette is validated for both.

## 5. Numbers and text (Polish)

- Amounts `12 345,67 zł`; compact in tiles `463,5 tys. zł`, `1,24 mln zł`; other currencies keep their ISO code (`99,00 USD`).
- Percentages from fractions: `+3,4%`. A sign only where direction matters (results, changes), not for shares.
- Gains are green and losses red, via `signed=` in `table` and `delta` in `Kpi`. Colour is never the only signal: the sign or arrow is always there too.
- Money the user spent is not a gain: no "+", and `Tokens.spent` instead of green (`Part(spent=True)` in `change_parts`, D-171).
- Dates `16.11.2026`; timestamps in tables `2026-11-16 14:30` (sortable); say when a time is UTC.
- Copy:
  - write in sentence case and as short statements;
  - address the user as "Ty" only when giving an instruction ("Zaimportuj folder…");
  - keep the precise definition of a metric in its `help` tooltip, not on the page;
  - **every term that may not be obvious gets a "?" tooltip.** This covers TWR, XIRR, drawdown, NBP rate, cost, IKE/IKZE, ticker, split, the "other" part of returns, and similar terms.
  - The text comes from `ui/glossary.py`, so a word is always explained the same way.
  - Add new terms there first; a test checks that every `G["…"]` used by a page exists.
  - Explain in plain Polish, one or two sentences, and say what the number means for the user, not just how it is computed.
- Material icons (`:material/name:`) for headings of cards, empty states and buttons. Emoji are not used.
- A plus only on a button that opens something new to add. A button that ends a form which adds has no icon and stands on the right (D-171).

## 6. States

| State | Pattern |
|---|---|
| No database / no data / missing prices | `empty_state` with the reason, numbered steps and a `page_link` to the fixing page |
| Loading on page open | `st.cache_data(show_spinner="…")` on the computation, keyed by `data_version` |
| Long user action | two-run button: the click sets a flag; the next run redraws the button disabled with `icon="spinner"`, does the work, clears the flag in `finally`, then `st.rerun()`; the result shows below as `st.success`/`st.warning` |
| Switch or filter that reruns the page | nothing may appear or disappear with it: notes that depend on it go into its help or into always-present text of fixed length, so the page never jumps; the app-wide "Przeliczam…" pill (D-060) covers the wait |
| Recoverable problem | `st.warning` with what to do; detailed lists in an expander |
| Error that blocks a feature | `st.error` naming the file or item and the fix |
| Offline mode (D-021) | features that need the network are disabled, with an `st.info` explaining why and a `page_link` to *Ustawienia*; everything else keeps working on cached data |

## 7. Performance

- Pages read through `finance_analytics.reports` or `portfolio.*`, never with ad-hoc SQL beyond trivial guard checks.
- Heavy computations go through `st.cache_data`, keyed by the data fingerprint, never by time.
- Any table that can exceed a few hundred rows gets a filter (e.g. by type) above it.
- Live fragments redraw everything they show, so keep each run cheap: compute what does not depend on live quotes once
  per data version, and lay the quotes over the last day (`valuation.apply_live`, D-071). Use `ui.data.live_every`
  for `run_every`, never a fixed interval.
- A chart inside a live fragment uses `show(fig, key=..., live=True, view=...)` (sparklines and the KPI dialog do it
  already): `st.plotly_chart` would be removed and drawn anew on every redraw, a visible blink (D-072). `view` names
  what the chart shows (period, unit), so zoom survives redraws but not a change of period.
- KPI values roll their changed digits by themselves (`ui.ticker`, D-074): keep tile values as text in `Kpi.value`;
  do not animate numbers in a page with your own CSS or script.
- `docs/panels.md` describes, per page, what triggers a rerun, what it reads, what is cached and what is recomputed
  on every redraw. A change to a page, its fragments or what it computes updates that page's section.

## 8. Checklist before a UI change is done

- [ ] Built only from `src/finance_analytics/app/ui/` blocks; no hex codes, no bare `st.dataframe`/`st.plotly_chart`/`st.metric`.
- [ ] Page anatomy order kept; every control is right above what it changes.
- [ ] Checked in the browser on demo data (`fa demo`), in **light and dark** mode, at about 1280 px and at a narrow width.
- [ ] Numbers formatted in Polish; no `None`/`NaN` visible; tiles in a row are the same height.
- [ ] Every non-obvious term (KPI, section, filter, column) has a tooltip from `ui/glossary.py`.
- [ ] New strings are Polish; new code and comments English.
- [ ] Empty and loading states work (try a fresh `FA_DATA_DIR`).
- [ ] The page's section in `docs/panels.md` matches the change (refresh, inputs, cached, per redraw, sent).
- [ ] `pytest` and `ruff check .` pass.
