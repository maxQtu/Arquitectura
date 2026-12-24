# SPDX-License-Identifier: GPL-3.0-or-later
"""Barra Consulta, Librería e Impresión avanzada en Utilidades (dev.99)."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "arquitectura"


def _bars():
    init = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    bars = {}
    for match in re.finditer(
            r'ToolbarSpec\("([^"]+)", "([^"]+)", \((.*?)\)\)', init, re.S):
        bar_id, title, body = match.groups()
        items = re.findall(
            r'ToolbarItem\("([^"]+)", "([^"]+)", icon=ICON_DIR / "([^"]+)"\)',
            body)
        bars[bar_id] = (title, items)
    return bars


def test_barra_consulta_con_sus_cuatro_herramientas():
    title, items = _bars()["consulta"]
    assert title == "Arquitectura - Consulta"
    assert [(label, command) for label, command, _icon in items] == [
        ("Medida", "ARCHMEASURE"),
        ("Longitud", "ARCHLENGTH"),
        ("Medidas acumuladas", "ARCHMEASURESUM"),
        ("Área incluida", "ARCHAREAINCLUDED"),
    ]
    for _label, _command, icon in items:
        assert (PLUGIN / "icons" / icon).is_file(), icon
        assert (PLUGIN / "icons" / "monocromo" / icon).is_file(), icon


def test_consulta_no_se_duplica_en_otras_barras():
    bars = _bars()
    for bar_id in ("utilidades", "estancias"):
        commands = [command for _l, command, _i in bars[bar_id][1]]
        for command in ("ARCHMEASURE", "ARCHLENGTH", "ARCHMEASURESUM",
                        "ARCHAREAINCLUDED"):
            assert command not in commands, (bar_id, command)


def test_objeto_pasa_a_libreria():
    init = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    assert 'MenuItem("Librería", "ARCHBLOCKLIB"' in init
    assert 'ToolbarItem("Librería", "ARCHBLOCKLIB"' in init
    assert '"Objeto", "ARCHBLOCKLIB"' not in init
    panel = (PLUGIN / "block_library" / "panel.py").read_text(encoding="utf-8")
    assert "super().__init__('Librería', ctx.host)" in panel


def test_impresion_avanzada_en_utilidades():
    bars = _bars()
    assert "IMPRIMIRPLUS" not in [c for _l, c, _i in bars["archivos"][1]]
    utilidades = bars["utilidades"][1]
    assert ("Impresión avanzada", "IMPRIMIRPLUS", "imprimir_plus.svg") in utilidades


def test_perfiles_compacto_y_primera_instalacion_siguen_las_barras():
    from arquitectura import compact_toolbar, startup_profile

    assert compact_toolbar.KEEP["consulta"] == frozenset(
        {"ARCHMEASURE", "ARCHLENGTH", "ARCHMEASURESUM", "ARCHAREAINCLUDED"})
    assert "IMPRIMIRPLUS" in compact_toolbar.KEEP["utilidades"]
    assert "IMPRIMIRPLUS" not in compact_toolbar.KEEP["archivos"]
    assert "ARCHMEASURE" not in compact_toolbar.KEEP["utilidades"]
    assert startup_profile.plugin_bar("consulta") in startup_profile.TOP_ROWS[1]
    assert "utilidades/IMPRIMIRPLUS" in startup_profile.DEFAULT_HIDDEN
    assert "archivos/IMPRIMIRPLUS" not in startup_profile.DEFAULT_HIDDEN
    assert "consulta/ARCHAREAINCLUDED" in startup_profile.DEFAULT_HIDDEN
    assert "estancias/ARCHAREAINCLUDED" not in startup_profile.DEFAULT_HIDDEN


def test_medidas_acumuladas_en_menu_y_ventanita():
    import json

    init = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    assert 'MenuItem("Accumulated measurements", "ARCHMEASURESUM"' in init
    assert '"Medida sumar", "ARCHMEASURESUM"' not in init
    ui = json.loads((PLUGIN / "i18n" / "es" / "ui.json").read_text(encoding="utf-8"))
    assert ui["Accumulated measurements"] == "Medidas acumuladas"
    dialog = (PLUGIN / "measurement_dialog.py").read_text(encoding="utf-8")
    assert 'setWindowTitle(_t("Medidas acumuladas"))' in dialog
    assert "Medida Sumar" not in dialog
