"""Small helpers shared by the hand-maintained CSV files in data/manual/ (R-011, D-002, D-026, D-027).

The files are plain CSV that the user may also edit in a spreadsheet: `,` or `;` as the separator,
a UTF-8 BOM tolerated. Rows are numbered from 1 after the header, empty lines skipped, exactly as
`csv.DictReader` yields them, so the number identifies a row for deletion.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from pathlib import Path

NOT_UTF8 = "{name}: plik nie jest zapisany w UTF-8. Zapisz go jako CSV UTF-8."


def dialect(text: str) -> str:
    """The separator of a CSV text, from its header line."""
    header = text.splitlines()[0] if text else ""
    return ";" if header.count(";") > header.count(",") else ","


def template(columns: Sequence[str]) -> str:
    """An empty file: the header only."""
    return ",".join(columns) + "\n"


def file_problem(path: Path, columns: Sequence[str]) -> str | None:
    """Why no row can be added to the file, or None: it is not UTF-8 or lacks a column (`note` is optional)."""
    if not path.exists():
        return None
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return NOT_UTF8.format(name=path.name)
    if not text.strip():
        return None
    header = next(csv.reader(io.StringIO(text), delimiter=dialect(text)))
    missing = [c for c in columns if c != "note" and c not in header]
    return f"{path.name}: brak kolumn {missing}; oczekiwane: {','.join(columns)}" if missing else None


def lock_problem(path: Path) -> str | None:
    """Why the file cannot be written now, or None. On Windows a spreadsheet lets others read the CSV it has open, but
    not write to it. Ask before a save that writes more than one file, or only the first one is written (D-165)."""
    if not path.exists():
        return None
    try:
        with path.open("r+b"):  # changes nothing
            return None
    except OSError:
        return (f"Pliku {path.name} nie można teraz zapisać. Jeśli jest otwarty w innym programie, np. w "
                "arkuszu, zamknij go tam i spróbuj ponownie.")


def append_row(path: Path, columns: Sequence[str], values: Sequence[object]) -> None:
    """Add one row at the end of the file (created with a header when missing or empty).

    A file edited by hand may have its columns in another order, or more of them: each value goes under its own column.
    A value whose column is missing (a note) adds that column to the header, or it would be read by nobody (D-165).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or not path.read_text(encoding="utf-8-sig").strip()
    if not new:
        text = path.read_text(encoding="utf-8-sig")
        delimiter = dialect(text)
        prefix = "" if text.endswith("\n") else "\n"
        header = next(csv.reader(io.StringIO(text), delimiter=delimiter))
        named = dict(zip(columns, values, strict=True))
        if missing := [column for column, value in named.items() if column not in header and value != ""]:
            header += missing
            rows, _, _ = _rows(path)
            _write(path, [header, *rows[1:], [named.pop(column, "") for column in header]], delimiter)
            return
        values = [named.pop(column, "") for column in header]
    else:
        delimiter, prefix = ",", ""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator="\n")
    if new:
        writer.writerow(columns)
    writer.writerow(values)
    with path.open("w" if new else "a", encoding="utf-8", newline="") as handle:
        handle.write(prefix + buffer.getvalue())


def _rows(path: Path) -> tuple[list[list[str]], str, dict[int, int]]:
    """All CSV rows, the separator, and data row number -> index in the rows list."""
    text = path.read_text(encoding="utf-8-sig")
    delimiter = dialect(text)
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    data_index = [i for i, r in enumerate(rows) if i > 0 and r]
    return rows, delimiter, {n: i for n, i in enumerate(data_index, start=1)}


def extra_columns(path: Path, columns: Sequence[str]) -> list[str]:
    """What a file rewritten with `columns` alone would lose, as shown to the user: columns added by hand, and cells
    under no header (a comma typed inside a note makes one)."""
    if not path.exists():
        return []
    rows, _, _ = _rows(path)
    header = rows[0] if rows else []
    extra = []
    for index in range(max(map(len, rows), default=0)):
        name = header[index] if index < len(header) else ""
        if name in columns and name not in header[index + 1:]:  # of two columns with one name the last is read
            continue
        if name.strip():
            extra.append(f"„{name.strip()}”")
        elif any(len(row) > index and row[index].strip() for row in rows[1:]):
            extra.append(f"{index + 1}. kolumna (bez nazwy)")
    return extra


def _write(path: Path, rows: list[list[str]], delimiter: str) -> None:
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=delimiter, lineterminator="\n").writerows(rows)
    path.write_text(buffer.getvalue(), encoding="utf-8")


def replace_row(path: Path, row: int, values: Sequence[object]) -> bool:
    """Overwrite data row `row` in place (same numbering as delete_row). Returns whether it existed.

    Values follow the file's columns; extra columns a user added by hand keep their content.
    """
    if not path.exists():
        return False
    rows, delimiter, numbered = _rows(path)
    if row not in numbered:
        return False
    old = rows[numbered[row]]
    new = [str(v) for v in values]
    rows[numbered[row]] = new + old[len(new):]
    _write(path, rows, delimiter)
    return True


def delete_row(path: Path, row: int) -> bool:
    """Remove data row `row` (numbered as read_* functions do). Returns whether it existed."""
    if not path.exists():
        return False
    text = path.read_text(encoding="utf-8-sig")
    delimiter = dialect(text)
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    if not rows or row < 1 or row >= len(rows):
        return False
    data_index = [i for i, r in enumerate(rows) if i > 0 and r]
    numbered = {n: i for n, i in enumerate(data_index, start=1)}
    if row not in numbered:
        return False
    del rows[numbered[row]]
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=delimiter, lineterminator="\n").writerows(rows)
    path.write_text(buffer.getvalue(), encoding="utf-8")
    return True
