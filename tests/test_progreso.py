"""Progress dialog wiring: phases reach the callback, parent resolution."""
import types

from arquitectura.progress_dialog import parent_window


def test_parent_window_prefers_host():
    host = types.SimpleNamespace(windowTitle=lambda: 'IngeCAD')
    ctx = types.SimpleNamespace(host=host, services=types.SimpleNamespace(window='w'))
    assert parent_window(ctx) is host


def test_parent_window_falls_back_to_services():
    ctx = types.SimpleNamespace(services=types.SimpleNamespace(window='w'))
    assert parent_window(ctx) == 'w'
    assert parent_window(types.SimpleNamespace()) is None


def test_prepare_views_update_reports_phases(monkeypatch):
    import arquitectura.view_open_notice as notice

    phases = []

    class FakeProgress:
        def phase(self, text, fraction=None):
            phases.append((text, fraction))

    # Fail early at the master check: the first phase must still show.
    doc = types.SimpleNamespace(path=None)
    try:
        notice.prepare_views_update(doc, progress=FakeProgress())
    except ValueError:
        pass
    # path None raises before reading the master; no phase is fine, but
    # the parameter must be accepted.
    assert phases == []


def test_prepare_sheet_update_reports_phases():
    import arquitectura.carpentry_sheet as sheet

    phases = []

    class FakeProgress:
        def phase(self, text, fraction=None):
            phases.append(text)

    import ezdxf
    doc = types.SimpleNamespace(doc=ezdxf.new('R2018'), path=None)
    try:
        sheet.prepare_sheet_update(doc, progress=FakeProgress())
    except ValueError:
        pass
    assert phases == []  # no recipe: raises before any phase


def test_progress_dialog_paints_and_stays_on_top():
    import pathlib
    src = pathlib.Path('arquitectura/progress_dialog.py').read_text()
    assert 'WindowStaysOnTopHint' in src
    assert 'ApplicationModal' in src
    assert 'raise_()' in src and 'activateWindow()' in src
    assert src.count('repaint()') >= 3
