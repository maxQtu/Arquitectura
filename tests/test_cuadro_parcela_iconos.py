# SPDX-License-Identifier: GPL-3.0-or-later
"""Cuadro superficies en parcela (esqueleto) e iconos de Interfaz."""
import pathlib
import re
from types import SimpleNamespace

import ezdxf
import pytest

from arquitectura import parcel_area_table as pat

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "arquitectura"


def _doc():
    doc = ezdxf.new("R2018")
    doc.header["$INSUNITS"] = 6  # metros
    return SimpleNamespace(doc=doc, dirty=False)


def _rect(document, x, y, w, h):
    return document.doc.modelspace().add_lwpolyline(
        [(x, y), (x + w, y), (x + w, y + h), (x, y + h)], close=True)


def test_guia_pasos_y_operaciones_provisionales():
    document = _doc()
    parcela = _rect(document, 0, 0, 20, 10)       # 200 m²
    sumar = _rect(document, 1, 1, 5, 4)           # 20 m²
    restar = _rect(document, 10, 1, 5, 2)         # 10 m²
    info = _rect(document, 1, 6, 4, 2)            # 8 m²
    entries = pat.collect_entries(document, {
        "parcela": (parcela,), "sumar": (sumar,),
        "restar": (restar,), "informativas": (info,)})
    summary = pat.summarise(entries)
    assert summary["totals"] == {"parcela": 200.0, "sumar": 20.0,
                                 "restar": 10.0, "informativas": 8.0}
    assert summary["result"] == 210.0
    text = pat.table_text(entries)
    assert "CUADRO DE SUPERFICIES EN PARCELA" in text
    assert "200,00 m²" in text and "105,00 %" in text


def test_poligono_abierto_y_repetido_se_rechazan():
    document = _doc()
    abierto = document.doc.modelspace().add_lwpolyline([(0, 0), (5, 0), (5, 5)])
    with pytest.raises(ValueError):
        pat.collect_entries(document, {"parcela": (abierto,)})
    parcela = _rect(document, 0, 0, 10, 10)
    with pytest.raises(ValueError):
        pat.collect_entries(document, {"parcela": (parcela,), "sumar": (parcela,)})
    with pytest.raises(ValueError):
        pat.collect_entries(document, {"sumar": (parcela,)})


def test_cuadro_se_inserta_y_deshace_con_receta():
    document = _doc()
    parcela = _rect(document, 0, 0, 20, 10)
    command = pat.AddParcelAreaTableCommand(
        document, {"parcela": (parcela,)}, (25, 10))
    command.do(document)
    mtexts = [e for e in document.doc.modelspace() if e.dxftype() == "MTEXT"]
    assert len(mtexts) == 1
    assert "200,00" in mtexts[0].text
    assert mtexts[0].has_xdata(pat.APPID)
    command.undo(document)
    assert not [e for e in document.doc.modelspace() if e.dxftype() == "MTEXT"]


def test_todas_las_entradas_de_menu_y_barras_llevan_icono_existente():
    init = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    entries = re.findall(r'(?:MenuItem|ToolbarItem)\((.*?)\)\s*[,)]', init, re.S)
    assert entries
    missing = [e for e in entries if "icon=" not in e]
    assert not missing, missing
    for name in re.findall(r'ICON_DIR / "([^"]+)"', init):
        assert (PLUGIN / "icons" / name).is_file(), name
        assert (PLUGIN / "icons" / "monocromo" / name).is_file(), name


def test_iconos_interfaz_y_cuadro_parcela():
    for name in ("interface.svg", "icon_manager.svg", "alias.svg",
                 "shortcuts.svg", "parcel_area_table.svg"):
        assert (PLUGIN / "icons" / name).is_file()
        assert (PLUGIN / "icons" / "monocromo" / name).is_file()
    settings = (PLUGIN / "interface_settings.py").read_text(encoding="utf-8")
    for name in ("interface.svg", "icon_manager.svg", "alias.svg", "shortcuts.svg"):
        assert name in settings
