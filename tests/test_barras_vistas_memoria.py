# SPDX-License-Identifier: GPL-3.0-or-later
"""Memoria de carpintería en Mediciones y nombres de vistas (dev.132)."""
import json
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
        bars[bar_id] = (title, re.findall(
            r'ToolbarItem\("([^"]+)", "([^"]+)"', body))
    return bars


def test_memoria_en_mediciones_no_en_vistas():
    bars = _bars()
    mediciones = [c for _l, c in bars["mediciones"][1]]
    vistas = [c for _l, c in bars["vistas_automaticas"][1]]
    assert mediciones.count("ARCHCARPENTRYMEMORY") == 1
    assert "ARCHCARPENTRYMEMORY" not in vistas
    init = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    assert init.count('ToolbarItem("Memoria de Carpintería", '
                      '"ARCHCARPENTRYMEMORY"') == 1
    # Menú coherente: Memoria dentro de Mediciones y cuadros.
    menu = init.split('Submenu("Mediciones y cuadros"')[1].split(")),")[0]
    assert '"ARCHCARPENTRYMEMORY"' in menu


def test_nombres_vistas_en_barra_y_menu():
    bars = _bars()
    items = dict((c, l) for l, c in bars["vistas_automaticas"][1])
    assert items["ARCHAUTOVIEWS"] == "Vistas en dibujos aparte"
    assert items["ARCHGENERATEINMASTER"] == "Vistas en este dibujo"
    init = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    assert 'MenuItem("Vistas en dibujos aparte…", "ARCHAUTOVIEWS"' in init
    assert 'MenuItem("Vistas en este dibujo…", "ARCHGENERATEINMASTER"' in init
    assert '"Generar vistas' not in init
    assert '"Generar en el maestro' not in init
    assert '"Generar", "ARCHGENERATEINMASTER"' not in init
    # Comandos y alias sin cambiar.
    assert '"ARQVISTAS": "ARCHAUTOVIEWS"' in init
    assert '"ARQGENERAR": "ARCHGENERATEINMASTER"' in init


def test_nombres_vistas_en_dialogo_y_traduccion():
    dialog = (PLUGIN / "tools_auto_views.py").read_text(encoding="utf-8")
    assert "ok_text='Vistas en este dibujo' if self.in_master " \
           "else 'Vistas en dibujos aparte…'" in dialog
    assert "Generar en el maestro" not in dialog
    ui = json.loads((PLUGIN / "i18n" / "en" / "ui.json")
                    .read_text(encoding="utf-8"))
    assert ui["Vistas en este dibujo"] == "Views in this drawing"
    assert ui["Vistas en dibujos aparte"] == "Views in separate drawings"
