# SPDX-License-Identifier: GPL-3.0-or-later
"""Cuadro de superficies de parcela e iconos de Interfaz."""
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


def _ejemplo_alfonso(document):
    """Selecciones con las superficies de ejemplo de Alfonso."""
    return {
        "qualifications": (("RL", _rect(document, 0, 0, 40, 25)),      # 1000
                           ("SH", _rect(document, 50, 0, 20, 10))),    # 200
        "cesion": _rect(document, 80, 0, 25, 5),                       # 125
        "ocupacion": _rect(document, 0, 30, 20, 10),                   # 200
        "tratamiento": True,
        "acceso_peatonal": _rect(document, 30, 30, 5, 2),              # 10
        "acceso_vehiculos": _rect(document, 40, 30, 10, 4),            # 40
        "terrazas": _rect(document, 60, 30, 10, 5),                    # 50
    }


def test_cuadro_ejemplo_alfonso_exacto():
    document = _doc()
    data = pat.collect_data(document, _ejemplo_alfonso(document))
    assert pat.table_lines(data) == [
        "CUADRO DE SUPERFICIES EN PARCELA",
        "",
        'SUPERFICIE DE PARCELA EN "RL" = 1000.00 m²',
        'SUPERFICIE DE PARCELA EN "SH" = 200.00 m²',
        "",
        "OCUPACION DE LA VIVIENDA EN PARCELA = 200.00 m²",
        "",
        "",
        'SUPERFICIE DE PARCELA DESCONTADA LA OCUPADA EN "RL" = 800.00 m² (100%)',
        "",
        "",
        'SUPERFICIE DESTINADA A HUERTA EN ZONA "RL" = 750.00 m² (93.75%)',
        "",
        "",
        "TRATAMIENTO DE PARCELA",
        "ACCESO PEATONAL = 10.00 m²",
        "ACCESO VEHICULOS = 40.00 m²",
        "TERRAZAS = 50.00 m²",
        "TOTAL TRATAMIENTO DE PARCELA = 100.00 m²",
        "",
        "SUPERFICIE DE CESION = 125.00 m²",
        "PARCELA NETA = 1200.00 m²",
    ]


def test_sin_cesion_ni_tratamiento_se_omiten_lineas():
    document = _doc()
    data = pat.collect_data(document, {
        "qualifications": (("RL", _rect(document, 0, 0, 40, 25)),),
        "ocupacion": _rect(document, 0, 30, 20, 10),
        "tratamiento": False,
    })
    text = pat.table_text(data).replace("\\P", "\n")
    assert "CESION" not in text
    assert "TRATAMIENTO" not in text
    assert 'HUERTA EN ZONA "RL" = 800.00 m² (100%)' in text
    assert "PARCELA NETA = 1000.00 m²" in text


def test_poligono_abierto_repetido_y_ocupacion_mayor_se_rechazan():
    document = _doc()
    abierto = document.doc.modelspace().add_lwpolyline([(0, 0), (5, 0), (5, 5)])
    parcela = _rect(document, 0, 0, 10, 10)
    ocupacion = _rect(document, 20, 0, 5, 5)
    with pytest.raises(ValueError):
        pat.collect_data(document, {
            "qualifications": (("RL", abierto),), "ocupacion": ocupacion})
    with pytest.raises(ValueError):
        pat.collect_data(document, {
            "qualifications": (("RL", parcela),), "ocupacion": parcela})
    with pytest.raises(ValueError):
        pat.collect_data(document, {
            "qualifications": (("RL", ocupacion),), "ocupacion": parcela})
    with pytest.raises(ValueError):
        pat.collect_data(document, {"ocupacion": ocupacion})


def test_cuadro_se_inserta_y_deshace_con_receta():
    document = _doc()
    command = pat.AddParcelAreaTableCommand(
        document, _ejemplo_alfonso(document), (0, 50))
    command.do(document)
    mtexts = [e for e in document.doc.modelspace() if e.dxftype() == "MTEXT"]
    assert len(mtexts) == 1
    assert "PARCELA NETA = 1200.00 m²" in mtexts[0].text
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


def test_piscina_y_ocupacion_varias_polilineas():
    document = _doc()
    selections = _ejemplo_alfonso(document)
    # Ocupación 200 = 120 + 80 en dos polilíneas; piscina 30 en tratamiento.
    selections["ocupacion"] = (_rect(document, 0, 60, 12, 10),
                               _rect(document, 20, 60, 8, 10))
    selections["piscina"] = _rect(document, 80, 30, 10, 3)
    data = pat.collect_data(document, selections)
    lines = pat.table_lines(data)
    assert "OCUPACION DE LA VIVIENDA EN PARCELA = 200.00 m²" in lines
    assert "PISCINA = 30.00 m²" in lines
    assert "TOTAL TRATAMIENTO DE PARCELA = 130.00 m²" in lines
    assert 'SUPERFICIE DESTINADA A HUERTA EN ZONA "RL" = 750.00 m² (93.75%)' in lines


def test_cuadro_se_actualiza_al_cambiar_polilinea_y_escala():
    from arquitectura import annotations
    document = _doc()
    document.doc.header["$DIMSCALE"] = 100
    parcela = _rect(document, 0, 0, 40, 25)
    ocupacion = _rect(document, 0, 30, 20, 10)
    command = pat.AddParcelAreaTableCommand(document, {
        "qualifications": (("RL", parcela),), "ocupacion": (ocupacion,),
        "tratamiento": False}, (0, 50))
    command.do(document)
    mtext = command.entity
    assert mtext.has_xdata(annotations.APPID)
    height_100 = mtext.dxf.char_height
    # La ocupación crece de 200 a 300: el cuadro se ajusta solo.
    ocupacion.set_points([(0, 30), (30, 30), (30, 40), (0, 40)])
    plan = pat.refresh_parcel_tables(document)
    assert plan.changes
    assert "OCUPACION DE LA VIVIENDA EN PARCELA = 300.00 m²" in mtext.text
    assert 'DESCONTADA LA OCUPADA EN "RL" = 700.00 m²' in mtext.text
    # Cambio de escala 1:100 -> 1:50: el texto se adapta.
    document.doc.header["$DIMSCALE"] = 50
    pat.refresh_parcel_tables(document)
    assert mtext.dxf.char_height == pytest.approx(height_100 / 2)
    # Y el vigilante de textos anotativos también lo mantiene.
    document.doc.header["$DIMSCALE"] = 200
    annotations.refresh_texts(document)
    assert mtext.dxf.char_height == pytest.approx(height_100 * 2)


def test_titulo_cuadro_mas_grande_y_proporcional_a_la_escala():
    document = _doc()
    document.doc.header["$DIMSCALE"] = 100
    command = pat.AddParcelAreaTableCommand(
        document, _ejemplo_alfonso(document), (0, 50))
    command.do(document)
    mtext = command.entity
    # Título en factor relativo MTEXT (5 mm sobre cuerpo de 3 mm).
    assert mtext.text.startswith(
        r"{\H1.6667x;CUADRO DE SUPERFICIES EN PARCELA}\P")
    assert pat.TITLE_HEIGHT_FACTOR == pytest.approx(5 / 3)
    # El texto plano sigue siendo el cuadro de Alfonso, sin códigos.
    assert mtext.plain_text().splitlines()[0] == pat.TITLE
    height_100 = mtext.dxf.char_height
    # Al cambiar la escala, la base cambia y el título conserva proporción.
    document.doc.header["$DIMSCALE"] = 50
    pat.refresh_parcel_tables(document)
    assert mtext.dxf.char_height == pytest.approx(height_100 / 2)
    assert mtext.text.startswith(r"{\H1.6667x;CUADRO DE SUPERFICIES EN PARCELA}")


def test_acera_perimetral_varias_polilineas_suma_tratamiento():
    document = _doc()
    selections = _ejemplo_alfonso(document)
    # Acera 60 = 25 + 35 en dos polilíneas; suma en tratamiento, huerta igual.
    selections["acera_perimetral"] = (_rect(document, 0, 80, 25, 1),
                                      _rect(document, 30, 80, 35, 1))
    data = pat.collect_data(document, selections)
    lines = pat.table_lines(data)
    assert "ACERA PERIMETRAL = 60.00 m²" in lines
    assert "TOTAL TRATAMIENTO DE PARCELA = 160.00 m²" in lines
    assert 'SUPERFICIE DESTINADA A HUERTA EN ZONA "RL" = 750.00 m² (93.75%)' in lines
    # Receta: al cambiar una polilínea de la acera el cuadro se ajusta.
    command = pat.AddParcelAreaTableCommand(document, data, (0, 100))
    command.do(document)
    selections["acera_perimetral"][0].set_points(
        [(0, 80), (45, 80), (45, 81), (0, 81)])
    pat.refresh_parcel_tables(document)
    assert "ACERA PERIMETRAL = 80.00 m²" in command.entity.text
    assert "TOTAL TRATAMIENTO DE PARCELA = 180.00 m²" in command.entity.text
