# SPDX-License-Identifier: GPL-3.0-or-later
"""Pre-save .bak backup: the interim guard for the non-atomic host save."""
from arquitectura.dxf_save_default import make_backup


def test_backup_copies_existing_drawing(tmp_path):
    target = tmp_path / "plano.dxf"
    target.write_bytes(b"original")
    backup = make_backup(target)
    assert backup == tmp_path / "plano.dxf.bak"
    assert backup.read_bytes() == b"original"
    target.write_bytes(b"nuevo")
    make_backup(target)
    assert backup.read_bytes() == b"nuevo"
    assert not list(tmp_path.glob("*.tmp"))


def test_no_backup_for_new_or_foreign_files(tmp_path):
    assert make_backup(tmp_path / "nuevo.dxf") is None
    other = tmp_path / "notas.txt"
    other.write_text("hola")
    assert make_backup(other) is None
    assert not (tmp_path / "notas.txt.bak").exists()


def _fake_host(monkeypatch, active=True, chosen=("plano", "DXF (*.dxf)")):
    """Host mínimo con los módulos que install_dxf_save_default importa."""
    import sys
    import types
    from types import SimpleNamespace

    from arquitectura.dxf_save_default import install_dxf_save_default

    i18n = types.ModuleType("core.i18n")
    i18n.tr = lambda text, **kwargs: text.format(**kwargs) if kwargs else text
    views = types.ModuleType("views")
    views.__path__ = []
    dialogs = types.ModuleType("views.file_dialogs")
    calls = {}

    def get_save_file(parent, title, suggestion, filters, preferred=None):
        calls.update(title=title, suggestion=suggestion, filters=filters)
        return chosen

    dialogs.get_save_file = get_save_file
    monkeypatch.setitem(sys.modules, "core.i18n", i18n)
    monkeypatch.setitem(sys.modules, "views", views)
    monkeypatch.setitem(sys.modules, "views.file_dialogs", dialogs)

    class Host:
        def __init__(self):
            self.document = SimpleNamespace(name="plano.dxf", path="/tmp/plano.dxf")
            self.plugins = SimpleNamespace(
                is_active=lambda name: active)
            self.command_line = SimpleNamespace(echo=lambda text: None)
            self.written = []
            self.native_dialog = 0

        def _save_filters(self):
            return "DWG (*.dwg);;DXF (*.dxf)"  # orden nativo simulado

        def _save_as_dialog(self):
            self.native_dialog += 1
            return True

        def _write_document(self, path, version="r2000"):
            self.written.append((str(path), version))
            return True

    host = Host()
    install_dxf_save_default(host)
    return host, calls


def test_guardar_como_propone_dxf_por_defecto(monkeypatch):
    host, calls = _fake_host(monkeypatch)
    assert host._save_filters().startswith("DXF (*.dxf)")
    assert host._save_as_dialog() is True
    # Aunque el dibujo abierto sea DXF, se propone DXF.
    assert calls["suggestion"] == "plano.dxf"
    assert calls["filters"].startswith("DXF (*.dxf)")
    # Sin extensión tecleada, manda el filtro elegido (DXF).
    assert host.written == [("plano.dxf", "r2000")]


def test_guardar_como_dwg_sigue_disponible(monkeypatch):
    host, _calls = _fake_host(monkeypatch, chosen=("plano", "DWG (*.dwg)"))
    assert "DWG (*.dwg)" in host._save_filters()
    assert host._save_as_dialog() is True
    assert host.written == [("plano.dwg", "r2000")]


def test_plugin_desactivado_guardar_como_nativo(monkeypatch):
    host, calls = _fake_host(monkeypatch, active=False)
    assert host._save_filters() == "DWG (*.dwg);;DXF (*.dxf)"
    assert host._save_as_dialog() is True
    assert host.native_dialog == 1
    assert not calls and not host.written


class _FakeSettings:
    def __init__(self):
        self.values = {}
        self.synced = False

    def value(self, key, default=None, type=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value

    def sync(self):
        self.synced = True


def test_aviso_dxf_solo_primera_vez():
    from arquitectura.dxf_save_default import (
        DXF_NOTICE_SETTING, show_dxf_notice_once)
    settings = _FakeSettings()
    shown = []
    assert show_dxf_notice_once(
        settings=settings, show=lambda t, x: shown.append((t, x))) is True
    title, text = shown[0]
    assert "DXF" in title
    assert "formato abierto" in text
    assert "alzados" in text and "secciones automáticas" in text
    assert "DWG" in text and "cuando te lo pidan" in text
    assert settings.values[DXF_NOTICE_SETTING] is True
    assert settings.synced
    # Segunda vez ya no molesta.
    assert show_dxf_notice_once(
        settings=settings, show=lambda t, x: shown.append((t, x))) is False
    assert len(shown) == 1


def _fake_host_083(monkeypatch, tmp_path):
    """Host fiel a IngeCAD 0.8.3: save_and_go_on guarda en segundo plano."""
    import sys
    import types
    from types import SimpleNamespace

    from arquitectura.dxf_save_default import install_dxf_save_default

    i18n = types.ModuleType("core.i18n")
    i18n.tr = lambda text, **kwargs: text.format(**kwargs) if kwargs else text
    views = types.ModuleType("views")
    views.__path__ = []
    dialogs = types.ModuleType("views.file_dialogs")
    dialogs.get_save_file = lambda *a, **k: ("", "")
    monkeypatch.setitem(sys.modules, "core.i18n", i18n)
    monkeypatch.setitem(sys.modules, "views", views)
    monkeypatch.setitem(sys.modules, "views.file_dialogs", dialogs)

    target = tmp_path / "plano.dxf"
    target.write_bytes(b"original")

    class Host:
        def __init__(self):
            self.document = SimpleNamespace(name="plano.dxf", path=target)
            self.plugins = SimpleNamespace(is_active=lambda name: True)
            self.command_line = SimpleNamespace(echo=lambda text: None)
            self.written = []

        def _save_filters(self):
            return "DWG (*.dwg);;DXF (*.dxf)"

        def _save_as_dialog(self):
            return True

        def _write_document(self, path, version="r2000", dxf_2000=None,
                            background=False):
            # La .bak debe existir ya, con el contenido anterior.
            backup = tmp_path / "plano.dxf.bak"
            self.written.append({
                "path": str(path), "version": version,
                "dxf_2000": dxf_2000, "background": background,
                "backup_antes": backup.read_bytes() if backup.exists() else None,
            })
            return True

        def save_and_go_on(self):
            # Ctrl+S / botón / QSAVE en 0.8.3.
            self._write_document(self.document.path, background=True)

    host = Host()
    install_dxf_save_default(host)
    return host, target


def test_guardado_segundo_plano_ingecad_083(monkeypatch, tmp_path):
    host, target = _fake_host_083(monkeypatch, tmp_path)
    host.save_and_go_on()
    assert host.written == [{
        "path": str(target), "version": "r2000", "dxf_2000": None,
        "background": True, "backup_antes": b"original",
    }]


def test_guardado_sin_background_como_0821(monkeypatch, tmp_path):
    host, target = _fake_host_083(monkeypatch, tmp_path)
    assert host._write_document(target) is True
    assert host.written[0]["background"] is False
    assert host.written[0]["backup_antes"] == b"original"
