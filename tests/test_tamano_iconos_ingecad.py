# SPDX-License-Identifier: GPL-3.0-or-later
"""El tamaño de los iconos de barra lo manda IngeCAD (dev.101)."""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "arquitectura"


def test_arquitectura_no_fuerza_el_tamano_de_iconos():
    theme = (PLUGIN / "interface_theme.py").read_text(encoding="utf-8")
    assert "toolbar.setIconSize" not in theme
    assert "window.setIconSize" not in theme
    assert "_DEFAULT_ICON_SIZE" not in theme
    assert "toolbar_icon_size" not in theme
    # Los botones de tipo widget siguen el tamaño actual de su barra.
    assert "size = toolbar.iconSize()" in theme
    assert "button.setIconSize(size)" in theme
    # QMenu no tiene iconSize() en PySide6: los desplegables usan el de la barra.
    assert "menu.iconSize" not in theme


def test_sin_selector_ni_comandos_de_tamano_propio():
    settings = (PLUGIN / "interface_settings.py").read_text(encoding="utf-8")
    assert "Tamaño de los iconos" not in settings
    init = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    for command in ("ARCHICONS18", "ARCHICONS24", "ARCHICONS32"):
        assert command not in init
    assert 'version="0.41.1-dev.103"' in init


def test_configuracion_antigua_se_importa_ignorando_el_tamano(tmp_path):
    from arquitectura.toolbar_icons import _read_config

    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({
        "format": "arquitectura-toolbar-icons", "version": 1,
        "hidden": ["consulta/ARCHMEASURE"], "order": {},
        "size": 32, "style": "monocromo",
    }), encoding="utf-8")
    assert _read_config(legacy) == ({"consulta/ARCHMEASURE"}, {}, "original")

    current = tmp_path / "current.json"
    current.write_text(json.dumps({
        "format": "arquitectura-toolbar-icons", "version": 1,
        "hidden": [], "order": {}, "style": "original",
    }), encoding="utf-8")
    assert _read_config(current) == (set(), {}, "original")
