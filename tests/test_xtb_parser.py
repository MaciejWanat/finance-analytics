"""XTB parser on the synthetic export (same layout as the real one)."""

from __future__ import annotations

import re
import shutil
import zipfile

import pytest
from openpyxl import Workbook, load_workbook

from finance_analytics.mock.xtb_export import write_mock_export
from finance_analytics.sources.xtb import schema
from finance_analytics.sources.xtb.parser import XtbFormatError, parse_file, parse_file_name


@pytest.fixture(scope="module")
def export(tmp_path_factory):
    root = tmp_path_factory.mktemp("export")
    return {p.name.split("_")[0]: p for p in write_mock_export(root)}


def _rows(path, layout):
    ws = load_workbook(path, read_only=True)[layout.name]
    return list(ws.iter_rows(min_row=layout.header_row + 1, values_only=True))


def test_file_name():
    prefix, number, start, end = parse_file_name("IKZE_20000004_2024-11-01_2026-11-13.xlsx")
    assert (prefix, number, start.isoformat(), end.isoformat()) == ("IKZE", "20000004", "2024-11-01", "2026-11-13")
    assert parse_file_name("USD_1000001_2024-11-01_2026-11-13__ab12cd34.xlsx")[1] == "1000001"
    with pytest.raises(XtbFormatError):
        parse_file_name("report.xlsx")


@pytest.mark.parametrize("prefix", ["USD", "PLN", "EUR", "IKE", "IKZE"])
def test_parses_every_row(export, prefix):
    path = export[prefix]
    parsed = parse_file(path)
    cash_rows = _rows(path, schema.CASH_OPERATIONS)[:-1]
    open_rows = [r for r in _rows(path, schema.OPEN_POSITIONS) if r[4] == "BUY"]
    closed_rows = _rows(path, schema.CLOSED_POSITIONS)[:-1]

    assert parsed.prefix == prefix and not parsed.empty
    assert parsed.currency == ("PLN" if prefix in ("IKE", "IKZE") else prefix)
    assert parsed.tax_wrapper == (prefix if prefix in ("IKE", "IKZE") else None)
    assert len(parsed.cash) == len(cash_rows)
    assert len(parsed.open_positions) == len(open_rows)
    assert len(parsed.closed_positions) == len(closed_rows)
    assert round(sum(op.amount for op in parsed.cash), 2) == pytest.approx(
        _rows(path, schema.CASH_OPERATIONS)[-1][5], abs=0.01
    )
    assert all(isinstance(op.operation_id, str) for op in parsed.cash)
    assert {i.category for i in parsed.instruments.values()} <= {"ETF", "ETC", "STOCK"}
    # Only the assumed-format notices; no structural warnings on a consistent export.
    assert all("assumed" in w for w in parsed.warnings), parsed.warnings


def test_empty_account_file(tmp_path):
    wb = Workbook()
    wb.active.title = schema.SHEETS[0].name
    for layout in schema.SHEETS[1:]:
        wb.create_sheet(layout.name)
    path = tmp_path / "PLN_1234567_2026-10-01_2026-11-01.xlsx"
    wb.save(path)
    parsed = parse_file(path)
    assert parsed.empty and parsed.account_number == "1234567" and not parsed.cash


def _modified_copy(export, tmp_path, edit):
    target = tmp_path / export["USD"].name
    shutil.copy(export["USD"], target)
    wb = load_workbook(target)
    edit(wb)
    wb.save(target)
    return target


def _stale_dimensions_copy(export, tmp_path):
    """Simulate an xlsx with a wrong used-range declaration in every sheet XML."""
    target = tmp_path / export["USD"].name
    with zipfile.ZipFile(export["USD"]) as source, zipfile.ZipFile(target, "w") as output:
        for info in source.infolist():
            content = source.read(info.filename)
            if info.filename.startswith("xl/worksheets/") and info.filename.endswith(".xml"):
                content = re.sub(rb'<dimension ref="[^"]+"/>', b'<dimension ref="A1:A1"/>', content, count=1)
            output.writestr(info, content)
    return target


def test_reads_an_export_with_stale_worksheet_dimensions(export, tmp_path):
    parsed = parse_file(_stale_dimensions_copy(export, tmp_path))
    assert parsed.cash and parsed.open_positions and parsed.closed_positions


def test_rejects_changed_header(export, tmp_path):
    def rename(wb):
        wb[schema.CASH_OPERATIONS.name].cell(row=schema.CASH_OPERATIONS.header_row, column=6).value = "Kwota"

    with pytest.raises(XtbFormatError, match=r"missing \['Amount'\], unexpected \['Kwota'\]"):
        parse_file(_modified_copy(export, tmp_path, rename))


def test_rejects_unknown_cash_type(export, tmp_path):
    def unknown(wb):
        wb[schema.CASH_OPERATIONS.name].cell(row=schema.CASH_OPERATIONS.header_row + 1, column=1).value = "Swap"

    with pytest.raises(XtbFormatError, match="unknown cash operation types"):
        parse_file(_modified_copy(export, tmp_path, unknown))


def test_sales_withdrawals_and_subaccount_transfers(export, tmp_path):
    """Types seen in real exports (D-043, D-045): transfers count as a deposit or a withdrawal by their sign."""
    layout = schema.CASH_OPERATIONS
    amount_col = layout.columns.index("Amount") + 1
    changed = {}

    def edit(wb):
        ws = wb[layout.name]
        rows = range(layout.header_row + 1, ws.max_row)  # without the Total row
        positive = [r for r in rows if (ws.cell(row=r, column=amount_col).value or 0) > 0]
        negative = [r for r in rows if (ws.cell(row=r, column=amount_col).value or 0) < 0]
        plan = {positive[0]: "Subaccount transfer", negative[0]: "Subaccount transfer", negative[1]: "Withdrawal",
                negative[2]: "Stock sell", positive[1]: "IKE deposit", negative[3]: "IKZE deposit",
                positive[2]: "Transfer", negative[4]: "SEC fee"}
        for row, kind in plan.items():
            ws.cell(row=row, column=1).value = kind
            changed[ws.cell(row=row, column=layout.columns.index("ID") + 1).value] = kind

    parsed = parse_file(_modified_copy(export, tmp_path, edit))
    got = {op.operation_id: (op.broker_type, op.ledger_type, op.amount > 0) for op in parsed.cash
           if op.operation_id in {str(k) for k in changed}}
    assert sorted(got.values()) == sorted([
        ("Subaccount transfer", "DEPOSIT", True), ("Subaccount transfer", "WITHDRAWAL", False),
        ("Withdrawal", "WITHDRAWAL", False), ("Stock sell", "SELL", False),
        ("IKE deposit", "DEPOSIT", True), ("IKZE deposit", "WITHDRAWAL", False),  # D-045: by sign, like transfers
        ("Transfer", "DEPOSIT", True), ("SEC fee", "FEE", False),
    ])
    assert not any("assumed" in w for w in parsed.warnings if "cash operation types" in w)


def test_stocks_etf_sale_and_custody_fee(export, tmp_path):
    """D-119 (user feedback): `Stocks/ETF sale` is a SELL, `Custody fee` a FEE without instrument or position."""
    layout = schema.CASH_OPERATIONS
    col = {name: layout.columns.index(name) + 1 for name in layout.columns}
    ids = {}

    def edit(wb):
        ws = wb[layout.name]
        rows = range(layout.header_row + 1, ws.max_row)
        negative = [r for r in rows if (ws.cell(row=r, column=col["Amount"]).value or 0) < 0]
        sale, fee = negative[0], negative[1]
        ws.cell(row=sale, column=col["Type"]).value = "Stocks/ETF sale"
        ws.cell(row=sale, column=col["Comment"]).value = "CLOSE BUY FLOA.UK 38.3678/381.7509 @ 6.6590"
        ws.cell(row=sale, column=col["Amount"]).value = 255.49
        for name in ("Instrument", "Ticker", "Category", "Position ID"):
            ws.cell(row=fee, column=col[name]).value = None
        ws.cell(row=fee, column=col["Type"]).value = "Custody fee"
        ws.cell(row=fee, column=col["Amount"]).value = -0.01
        ws.cell(row=fee, column=col["Comment"]).value = "Custody Fee 11.2026"
        ids["sale"] = str(ws.cell(row=sale, column=col["ID"]).value)
        ids["fee"] = str(ws.cell(row=fee, column=col["ID"]).value)

    parsed = parse_file(_modified_copy(export, tmp_path, edit))
    by_id = {op.operation_id: op for op in parsed.cash}
    assert (by_id[ids["sale"]].ledger_type, by_id[ids["sale"]].amount) == ("SELL", 255.49)
    fee = by_id[ids["fee"]]
    assert (fee.ledger_type, fee.amount, fee.symbol, fee.position_id) == ("FEE", -0.01, None, None)


def test_rejects_cfd_category(export, tmp_path):
    def cfd(wb):
        wb[schema.OPEN_POSITIONS.name].cell(row=schema.OPEN_POSITIONS.header_row + 1, column=4).value = "CFD"

    with pytest.raises(XtbFormatError, match="unsupported instrument category 'CFD'"):
        parse_file(_modified_copy(export, tmp_path, cfd))


@pytest.mark.parametrize("category", ["ETC", "ETN"])
def test_supports_observed_exchange_traded_categories(export, tmp_path, category):
    def change_category(wb):
        ws = wb[schema.OPEN_POSITIONS.name]
        ws.cell(row=schema.OPEN_POSITIONS.header_row + 1, column=4).value = category

    parsed = parse_file(_modified_copy(export, tmp_path, change_category))
    assert category in {instrument.category for instrument in parsed.instruments.values()}


def test_sub_account_keeps_its_file_name_number_and_records_the_main_account(export, tmp_path):
    """IKE/IKZE are sub-accounts: B1 holds the main account, the file name the sub-account (D-033)."""
    def main_account_in_b1(wb):
        for ws in wb.worksheets:
            ws["B1"] = "7777777"

    parsed = parse_file(_modified_copy(export, tmp_path, main_account_in_b1))
    assert parsed.account_number == "1000001" and parsed.parent_number == "7777777"
    assert parsed.cash and not [w for w in parsed.warnings if "main account" in w]


def test_rejects_a_sheet_without_the_account_label(export, tmp_path):
    def broken_label(wb):
        wb[schema.CASH_OPERATIONS.name]["A1"] = "Something else"

    with pytest.raises(XtbFormatError, match="Account number"):
        parse_file(_modified_copy(export, tmp_path, broken_label))


def test_sheets_with_only_the_header_block_mean_no_operations(export, tmp_path):
    """A sub-account without activity in the range: the sheet has A1-A4 but no table."""
    def strip_tables(wb):
        for layout in schema.SHEETS:
            ws = wb[layout.name]
            ws.delete_rows(3, ws.max_row)  # keep "Account number" and the title only

    parsed = parse_file(_modified_copy(export, tmp_path, strip_tables))
    assert not parsed.empty and not parsed.cash and not parsed.open_positions and not parsed.closed_positions


def test_header_without_operations_and_without_total_is_fine(export, tmp_path):
    def only_header(wb):
        ws = wb[schema.CASH_OPERATIONS.name]
        ws.delete_rows(schema.CASH_OPERATIONS.header_row + 1, ws.max_row)

    parsed = parse_file(_modified_copy(export, tmp_path, only_header))
    assert not parsed.cash and parsed.open_positions  # the other sheets are still read


def test_blank_cash_total_means_no_operations(export, tmp_path):
    def blank_total(wb):
        ws = wb[schema.CASH_OPERATIONS.name]
        ws.delete_rows(schema.CASH_OPERATIONS.header_row + 1, ws.max_row)
        ws.append([schema.CASH_TOTAL_ROW])

    parsed = parse_file(_modified_copy(export, tmp_path, blank_total))
    assert not parsed.cash and parsed.open_positions


def test_open_positions_header_follows_a_variable_length_summary_table(export, tmp_path):
    """Some accounts add summary rows before the position table (e.g. Investment Plan)."""

    def add_summary_rows(wb):
        ws = wb[schema.OPEN_POSITIONS.name]
        ws.insert_rows(schema.OPEN_POSITIONS.header_row, amount=2)
        ws.cell(row=schema.OPEN_POSITIONS.header_row, column=1).value = "Investment Plans"
        ws.cell(row=schema.OPEN_POSITIONS.header_row, column=2).value = "Open position value"
        ws.cell(row=schema.OPEN_POSITIONS.header_row, column=3).value = 123.45
        ws.cell(row=schema.OPEN_POSITIONS.header_row, column=4).value = "EUR"
        ws.cell(row=schema.OPEN_POSITIONS.header_row + 1, column=1).value = "Investment Plans"
        ws.cell(row=schema.OPEN_POSITIONS.header_row + 1, column=2).value = "Open position profit"
        ws.cell(row=schema.OPEN_POSITIONS.header_row + 1, column=3).value = 12.34
        ws.cell(row=schema.OPEN_POSITIONS.header_row + 1, column=4).value = "EUR"

    path = _modified_copy(export, tmp_path, add_summary_rows)
    parsed = parse_file(path)
    assert parsed.open_positions


def test_commissions_are_read_as_a_positive_cost(export, tmp_path):
    """D-101, D-105: "Commission" of Closed Positions and "Open Commission" of Open Positions, in the account currency;
    the sign in the export is unconfirmed, so it is stored as a positive amount. Empty stays unknown."""
    closed_column = schema.CLOSED_POSITIONS.columns.index("Commission") + 1
    open_column = schema.OPEN_POSITIONS.columns.index("Open Commission") + 1

    def commissions(wb):
        wb[schema.CLOSED_POSITIONS.name].cell(row=schema.CLOSED_POSITIONS.header_row + 1,
                                              column=closed_column).value = -1.5
        ws = wb[schema.OPEN_POSITIONS.name]
        for row in range(schema.OPEN_POSITIONS.header_row + 1, ws.max_row + 1):
            if ws.cell(row=row, column=5).value == "BUY":
                ws.cell(row=row, column=open_column).value = 2.25
                break

    parsed = parse_file(_modified_copy(export, tmp_path, commissions))
    assert parsed.closed_positions[0].commission == 1.5
    assert parsed.open_positions[0].commission == 2.25
    assert all(p.commission is None for p in parsed.open_positions[1:])  # left empty in the mock
