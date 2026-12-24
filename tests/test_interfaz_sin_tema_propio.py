# SPDX-License-Identifier: GPL-3.0-or-later
"""Interfaz sin tema, tamaño ni estilo propios: manda IngeCAD (dev.102)."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "arquitectura"


def test_interfaz_solo_gestor_alias_atajos():
    settings = (PLUGIN / "interface_settings.py").read_text(encoding="utf-8")
    for gone in ("Tema", "Claro", "Oscuro", "Estilo de iconos", "Monocromo",
                 "Tamaño de los iconos", "QComboBox"):
        assert gone not in settings, gone
    for kept in ("Gestor de iconos", "Alias", "Atajos"):
        assert kept in settings, kept


def test_sin_comandos_de_tema_ni_estilo():
    init = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    for command in ("ARCHTHEMELIGHT", "ARCHTHEMEDARK",
                    "ARCHICONSORIGINAL", "ARCHICONSMONO"):
        assert command not in init, command


def test_tema_y_estilo_guardados_no_se_aplican():
    theme = (PLUGIN / "interface_theme.py").read_text(encoding="utf-8")
    assert "def light_theme_command" not in theme
    assert "def dark_theme_command" not in theme
    restore = theme[theme.index("def restore_saved_interface_theme"):]
    assert "settings.remove(_SETTING)" in restore
    assert "icon_style" in restore
    assert "set_interface_theme('claro')" not in restore
    styles = (PLUGIN / "icon_styles.py").read_text(encoding="utf-8")
    assert "monochrome_icons_command" not in styles
    assert "return 'original'" in styles
