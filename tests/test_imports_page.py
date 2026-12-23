"""Import button on "Importy": spinner state while the import runs (Streamlit AppTest, offline)."""

from __future__ import annotations

from contextlib import closing

import pytest
from streamlit.testing.v1 import AppTest

from finance_analytics.config import APP_DIR, DATA_DIR_ENV, Settings
from finance_analytics.db import connect, migrate

PAGE = str(APP_DIR / "views" / "imports.py")


@pytest.fixture
def settings(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "data")
    monkeypatch.setenv(DATA_DIR_ENV, str(settings.data_dir))
    settings.config_dir.mkdir(parents=True)
    with closing(connect(settings.db_path)) as conn:
        migrate(conn)
    return settings


def _import_button(at):
    return next(b for b in at.button if b.key == "xtb_import")


def test_import_button_is_idle_and_disabled_without_files(settings):
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not at.exception
    button = _import_button(at)
    assert button.label == "Importuj" and button.disabled


def test_import_run_draws_a_spinner_button_then_resets(settings):
    # The click only sets this flag; the run it triggers draws the button as a disabled spinner,
    # imports, clears the flag and reruns (so the final state is idle again).
    at = AppTest.from_file(PAGE, default_timeout=60)
    at.session_state["xtb_importing"] = True
    at.run()
    assert not at.exception
    assert at.session_state["xtb_importing"] is False
    assert _import_button(at).label == "Importuj"
    assert at.session_state["xtb_upload_round"] == 1


def _rebuild_button(at):
    return next(b for b in at.button if b.key == "xtb_rebuild")


def test_rebuild_run_draws_a_spinner_button_then_resets(settings, monkeypatch):
    # Same two runs as the import: while the rebuild runs, both buttons are disabled (D-140).
    from finance_analytics.sources import sync as sync_module

    calls, real_sync = [], sync_module.sync
    monkeypatch.setattr(sync_module, "sync", lambda *a, **kw: calls.append(kw) or real_sync(*a, **kw))
    at = AppTest.from_file(PAGE, default_timeout=60).run()
    assert _rebuild_button(at).label == "Przebuduj bazę z plików" and not _rebuild_button(at).disabled
    _rebuild_button(at).click().run()
    assert not at.exception
    assert calls == [{"force": True}]
    assert at.session_state["xtb_rebuilding"] is False
    assert _rebuild_button(at).label == "Przebuduj bazę z plików" and not _rebuild_button(at).disabled
    assert [t.value for t in at.toast] == ["Baza przebudowana z plików."]


def _places(node, path=()):
    """Every element of the page with its position, which is how Streamlit matches elements between two runs."""
    for index, child in node.children.items():
        what = getattr(child.proto, "id", "") or getattr(child.proto, "body", "")  # a widget or a text
        yield (*path, index), child.type, str(what)
        if hasattr(child, "children"):
            yield from _places(child, (*path, index))


@pytest.mark.parametrize(("page", "state"), [
    ("imports.py", {"xtb_upload_summary": "Nowe: 1 plik.", "xtb_upload_failed": ["a.xlsx: zły plik."]}),
    ("imports.py", {"manual_message": ("Dopisano 1 wiersz.", ["błąd"])}),
    ("cash.py", {"cash_message": ("Zapisano saldo.", ["błąd"])}),
    ("bonds.py", {"bonds_message": ("Dodano 1 sztukę.", ["błąd"])}),
    ("settings.py", {"reset_done": "Usunięto 1 plik."}),
])
def test_a_message_shown_once_does_not_move_the_controls_below_it(settings, page, state):
    # Moved controls stay on the page twice, the old ones greyed out, until a slow run ends (D-140).
    at = AppTest.from_file(str(APP_DIR / "views" / page), default_timeout=60)
    for key, value in state.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception and at.success
    with_message = set(_places(at.main))
    at.run()
    assert not at.exception and not at.success
    assert set(_places(at.main)) <= with_message
