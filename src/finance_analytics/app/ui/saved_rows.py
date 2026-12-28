"""The editable table of a CSV file kept by hand: the balances of "Gotówka", the values of "Majątek" (D-053, D-152).

Saving replaces the whole file. So the table is built from the file itself, never from the database: a row that the
file has and the table does not would be lost.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd
import streamlit as st

from finance_analytics.config import Settings
from finance_analytics.sources.manual_csv import extra_columns, lock_problem
from finance_analytics.sources.sync import sync
from ui.fmt import plural

Row = tuple[str, date, Decimal, str]  # id, day, amount, note
COLUMNS = ["item", "day", "value", "notes"]


def sync_edited_files(settings: Settings, edited: bool) -> None:
    """Sync before the page is drawn when its files were `edited` by hand, or a row's day has come: the table reads the
    file, so the figures must come from it too."""
    if not edited:
        return
    try:
        sync(settings)
    except (ValueError, OSError, sqlite3.Error) as exc:
        st.warning(f"Nie udało się wczytać zmian z plików, więc liczby są sprzed nich: {exc}",
                   icon=":material/warning:")


def unique_labels(labels: dict[str, str]) -> dict[str, str]:
    """Id -> its label, with the id when two entries written by hand share one: a cell holds only the label."""
    count = Counter(labels.values())
    return {key: label if count[label] == 1 else f"{label} ({key})" for key, label in labels.items()}


def saved_rows_editor(
    path: Path, rows: Sequence[Row], problems: Sequence[str], labels: dict[str, str], *, state: str,
    what: tuple[str, str], columns: dict[str, object], file_columns: Sequence[str],
    check: Callable[[list[tuple]], tuple[list[Row], list[str]]], write: Callable[[Path, list[Row]], None],
    saved: Callable[[str], None], only: str | None = None,
) -> None:
    """Every row of `path` as an editable table with "Zapisz zmiany" and "Cofnij zmiany".

    `rows` and `problems` must be what the file holds now, read with today's date: a row the reader skips (one dated in
    the future too) is not in the table, so any problem locks it. `labels` names the ids, each differently; `state`
    prefixes the session state; `what` names the rows ("salda", "saldami"); `columns` configures item, day and value.
    `check` validates the edited table, `write` replaces the file and `saved` gets the message to show afterwards.
    `file_columns` are the only ones `write` keeps, so a file with more of them locks the table too (D-154).
    `only`: the one id all rows belong to; its column is then left out and new rows get it (D-158).
    """
    extra = [] if problems else extra_columns(path, file_columns)
    locked = bool(problems or extra)
    ids = {label: key for key, label in labels.items()}
    original = pd.DataFrame(
        [(labels[key], day, float(amount), note)
         for key, day, amount, note in sorted(rows, key=lambda row: (row[1], labels[row[0]]))],
        columns=COLUMNS,
    ).astype({"value": float})
    round_key, seen_key = f"{state}_edit_round", f"{state}_edited"
    edit_round = st.session_state.get(round_key, 0)
    # A file changed meanwhile gives a new table, never edits applied to other rows.
    content = hashlib.sha256(path.read_bytes() if path.exists() else b"").hexdigest()[:12]
    edited = st.data_editor(
        original, key=f"{state}_editor_{edit_round}_{content}", num_rows="dynamic", hide_index=True, width="stretch",
        disabled=locked,
        column_config={**columns, **({"item": None} if only else {}),
                       "notes": st.column_config.TextColumn("Notatka", max_chars=120)},
    )
    changed = not edited.reset_index(drop=True).equals(original)
    before = st.session_state.get(seen_key)  # what the last run showed: the round, the file, unsaved edits
    st.session_state[seen_key] = (edit_round, content, changed)
    if before and before[0] == edit_round and before[1] != content and before[2]:
        st.warning(f"Plik z {what[1]} zmienił się, zanim zapisano zmiany w tabeli, więc wczytano go na nowo. Wprowadź "
                   "je jeszcze raz.", icon=":material/warning:")
    if problems:
        st.warning(f"Plik z {what[1]} ma błędne wiersze (szczegóły na dole strony). Popraw je w pliku CSV albo wgraj "
                   "plik na stronie Importy; do tego czasu edycja w tabeli jest wyłączona, żeby ich nie skasować.",
                   icon=":material/warning:")
    elif extra:
        st.warning(f"Plik z {what[1]} ma dane, których ta tabela nie pokazuje: {', '.join(extra)}. Zapis z tabeli by "
                   "je skasował, więc edycja jest tu wyłączona. Nowy wpis dodasz formularzem, a resztę "
                   "zmienisz w pliku CSV.", icon=":material/warning:")
    can_save = changed and not locked
    with st.container(horizontal=True):  # buttons sized to their labels, side by side
        save = st.button("Zapisz zmiany", type="primary", icon=":material/save:", disabled=not can_save)
        undo = st.button("Cofnij zmiany", icon=":material/undo:", disabled=not changed)
    if save and can_save:  # the file may have changed between drawing the button and the click
        clean, errors = check([
            (only or ids.get(row.item), row.day if pd.notna(row.day) else None, row.value,
             row.notes if isinstance(row.notes, str) else "") for row in edited.itertuples(index=False)])
        if not errors and (problem := lock_problem(path)):
            errors = [problem]
        for message in errors:
            st.error(message, icon=":material/error:")
        if not errors:
            write(path, clean)
            st.session_state[round_key] = edit_round + 1
            saved(f"Zapisano {what[0]}: {plural(len(clean), 'wiersz', 'wiersze', 'wierszy')}.")
    if undo:
        st.session_state[round_key] = edit_round + 1
        st.rerun()
    st.caption(f"Plik `{path}`.")
