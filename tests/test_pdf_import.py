# SPDX-License-Identifier: GPL-3.0-or-later
"""Insertar PDF vectorial: lector propio, bloque editable y escalado."""
from types import SimpleNamespace
import zlib

import ezdxf
import pytest

from arquitectura.pdf_import import PdfDocument, PdfError, read_pdf_page
from arquitectura import tools_pdf_import as tpi


def _build_pdf(objects, root=1):
    """PDF mínimo con tabla xref clásica a partir de {num: bytes}."""
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for num in sorted(objects):
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode() + objects[num] + b"\nendobj\n"
    xref = len(out)
    size = max(objects) + 1
    out += f"xref\n0 {size}\n".encode()
    out += b"0000000000 65535 f \n"
    for num in range(1, size):
        out += f"{offsets.get(num, 0):010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {size} /Root {root} 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    return bytes(out)


def _stream(body, extra=b""):
    if isinstance(body, str):
        body = body.encode("latin-1")
    compressed = zlib.compress(body)
    return (b"<< /Length " + str(len(compressed)).encode() +
            b" /Filter /FlateDecode " + extra + b" >>\nstream\n" +
            compressed + b"\nendstream")


def _vector_pdf():
    content = (
        # Línea roja de 2 pt
        "1 0 0 RG 2 w 72 720 m 288 720 l S\n"
        # Rectángulo azul relleno
        "0 0 1 rg 72 600 144 72 re f\n"
        # Círculo negro con 4 Bézier (centro 360,650 radio 36)
        "0 0 0 RG 1 w 396 650 m 396 669.9 379.9 686 360 686 c "
        "340.1 686 324 669.9 324 650 c 324 630.1 340.1 614 360 614 c "
        "379.9 614 396 630.1 396 650 c h S\n"
        # Texto editable
        "0 0 0 rg BT /F1 14 Tf 72 560 Td (Planta baja) Tj ET\n"
        # Línea verde discontinua en capa OCG «Muros»
        "/OC /OC1 BDC 0 0.6 0 RG [6 3] 0 d 72 520 m 288 520 l S EMC\n"
        # Formulario XObject trasladado
        "q 1 0 0 1 72 400 cm /Fm1 Do Q\n"
    )
    form = "0 0 0 RG 1 w 0 0 m 100 0 l 100 50 l S"
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R "
           b"/OCProperties << /OCGs [8 0 R] /D << /OFF [] >> >> >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
           b"/Resources << /Font << /F1 4 0 R >> "
           b"/Properties << /OC1 8 0 R >> "
           b"/XObject << /Fm1 9 0 R >> >> /Contents 5 0 R >>",
        4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
           b"/Encoding /WinAnsiEncoding >>",
        5: _stream(content),
        8: b"<< /Type /OCG /Name (Muros) >>",
        9: _stream(form, b"/Type /XObject /Subtype /Form "
                          b"/BBox [0 0 100 50] /Resources << >>"),
    }
    return _build_pdf(objects)


def _scanned_pdf():
    content = "q 595 0 0 842 0 0 cm /Im1 Do Q"
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
           b"/Resources << /XObject << /Im1 6 0 R >> >> "
           b"/Contents 5 0 R >>",
        5: _stream(content),
        6: _stream(b"\xff\x00\x00\xff",
                   b"/Type /XObject /Subtype /Image /Width 2 /Height 2 "
                   b"/ColorSpace /DeviceRGB /BitsPerComponent 8"),
    }
    return _build_pdf(objects)


def test_lector_reconoce_lineas_relleno_circulo_texto_y_capa():
    doc = PdfDocument(_vector_pdf())
    assert doc.page_count() == 1
    page = read_pdf_page(doc, 0)
    assert page.has_vectors
    assert page.images == 0
    assert len(page.paths) == 5  # línea, rect, círculo, OCG, formulario
    assert [t.text for t in page.texts] == ["Planta baja"]
    assert page.texts[0].height == pytest.approx(14)
    layers = {p.layer for p in page.paths}
    assert "Muros" in layers
    dashed = next(p for p in page.paths if p.layer == "Muros")
    assert dashed.dash is not None
    red = page.paths[0]
    assert red.stroke == (1.0, 0.0, 0.0) and red.width == 2


def test_escaneado_sin_vectores():
    page = read_pdf_page(PdfDocument(_scanned_pdf()), 0)
    assert not page.has_vectors
    assert page.images == 1


def test_no_es_pdf():
    with pytest.raises(PdfError):
        PdfDocument(b"esto no es un pdf")


def _document():
    doc = ezdxf.new("R2018")
    doc.units = 6
    return SimpleNamespace(
        doc=doc, dirty=False, path=None,
        current_space=lambda: doc.modelspace())


def test_bloque_editable_capas_y_deshacer():
    page = read_pdf_page(PdfDocument(_vector_pdf()), 0)
    document = _document()
    command = tpi.ImportPdfCommand(page, "ARQ-PDF-PRUEBA-P1",
                                   insertion=(1.0, 2.0))
    command.do(document)
    doc = document.doc
    block = doc.blocks.get("ARQ-PDF-PRUEBA-P1")
    types = [e.dxftype() for e in block]
    assert types.count("LINE") >= 2
    assert "HATCH" in types
    assert "CIRCLE" in types
    assert "TEXT" in types
    assert "LWPOLYLINE" in types  # formulario de dos segmentos
    text = next(e for e in block if e.dxftype() == "TEXT")
    assert text.dxf.text == "Planta baja"
    assert text.dxf.layer == "ARQ-PDF-TEXTO"
    assert "ARQ-PDF-Muros" in doc.layers
    assert any(layer.dxf.name.startswith("ARQ-PDF-C1-W") for layer in doc.layers)
    insert = command.entity
    assert insert.dxftype() == "INSERT"
    assert insert.dxf.insert.x == 1.0 and insert.dxf.insert.y == 2.0
    # Deshacer retira inserción, bloque y capas creadas; rehacer lo trae.
    command.undo(document)
    assert "ARQ-PDF-PRUEBA-P1" not in doc.blocks
    assert "ARQ-PDF-Muros" not in doc.layers
    assert not list(doc.modelspace().query("INSERT"))
    command.do(document)
    assert "ARQ-PDF-PRUEBA-P1" in doc.blocks
    assert list(doc.modelspace().query("INSERT"))


def test_escala_por_referencia_y_factor():
    page = read_pdf_page(PdfDocument(_vector_pdf()), 0)
    document = _document()
    command = tpi.ImportPdfCommand(page, "ARQ-PDF-X-P1")
    command.do(document)
    scale = tpi.ScaleInsertCommand(command.entity, 50.0)
    scale.do(document)
    assert command.entity.dxf.xscale == 50.0
    scale.undo(document)
    assert command.entity.dxf.xscale == 1.0


def test_herramienta_flujo_completo(monkeypatch, tmp_path):
    pdf_path = tmp_path / "plano.pdf"
    pdf_path.write_bytes(_vector_pdf())
    monkeypatch.setattr(tpi, "_choose_pdf", lambda ctx, start: pdf_path)
    document = _document()
    executed, prompts, echoed, finished = [], [], [], []

    def execute(command):
        command.do(document)
        executed.append(command)

    ctx = SimpleNamespace(
        services=SimpleNamespace(window=None, document=document),
        execute=execute, prompt=prompts.append, echo=echoed.append,
        finish=lambda: finished.append(True))
    tool = tpi.ImportPdfTool.__new__(tpi.ImportPdfTool)
    tool.ctx = ctx
    tool.prompt = prompts.append
    tool.option = lambda text: ""
    tool.start()
    assert prompts and "insertion" in prompts[-1]
    tool.on_point((0.0, 0.0))
    assert len(executed) == 1
    assert tool._stage == "scale"
    assert tool.on_option("R") is True
    tool.on_point((0.0, 0.0))
    tool.on_point((0.0762, 0.0))  # 216 pt en metros de papel
    assert tool.on_option("10,8") is True  # 216 pt a 1:50 = 10,8 m
    assert executed[-1].factor == pytest.approx(10.8 / 0.0762)
    assert finished


def _pt(mm):
    return mm * 72.0 / 25.4


def test_formato_detectado_a3_a2_y_no_estandar():
    # A3 horizontal y A2 horizontal, como salen de un CAD.
    assert tpi.detect_paper_format(_pt(420), _pt(297))[:2] == \
        ("A3", "horizontal")
    assert tpi.detect_paper_format(_pt(594), _pt(420))[:2] == \
        ("A2", "horizontal")
    # Con unos mm de margen/sangrado sigue siendo ese formato.
    assert tpi.detect_paper_format(_pt(600), _pt(426))[0] == "A2"
    # A4 vertical y carta vertical.
    assert tpi.detect_paper_format(595, 842)[:2] == ("A4", "vertical")
    assert tpi.detect_paper_format(_pt(215.9), _pt(279.4))[0] == "Carta"
    # Fuera de estándar: sin nombre, con sus medidas exactas.
    name, orientation, width, height = tpi.detect_paper_format(
        _pt(500), _pt(350))
    assert name is None and orientation == "horizontal"
    assert width == pytest.approx(500) and height == pytest.approx(350)
    page = SimpleNamespace(width=_pt(594), height=_pt(420))
    assert tpi.paper_format_text(page) == \
        "Formato detectado: A2 horizontal (594 × 420 mm)"
    page = SimpleNamespace(width=_pt(500), height=_pt(350))
    assert tpi.paper_format_text(page) == \
        "Formato detectado: no estándar horizontal (500 × 350 mm)"


def test_escala_elegida_antes_de_insertar():
    # Solo la escala, sin la coletilla de cuánto entrará midiendo.
    labels = tpi.scale_choice_labels()
    assert labels[:5] == ["1:50", "1:100", "1:200", "1:20", "1:25"]
    assert not any("entrará" in label for label in labels)
    assert tpi.parse_scale_denominator("75") == 75.0
    assert tpi.parse_scale_denominator("1:75") == 75.0
    assert tpi.parse_scale_denominator("1/20") == 20.0
    assert tpi.parse_scale_denominator("abc") is None
    assert tpi.parse_scale_denominator("0") is None


def _tool_con_escala(monkeypatch, tmp_path, choose):
    pdf_path = tmp_path / "plano.pdf"
    pdf_path.write_bytes(_vector_pdf())  # A4 vertical
    monkeypatch.setattr(tpi, "_choose_pdf", lambda ctx, start: pdf_path)
    document = _document()
    executed, prompts, echoed, finished = [], [], [], []

    def execute(command):
        command.do(document)
        executed.append(command)

    ctx = SimpleNamespace(
        services=SimpleNamespace(window=None, document=document),
        execute=execute, prompt=prompts.append, echo=echoed.append,
        finish=lambda: finished.append(True),
        ask_choice=lambda prompt, choices, default: choose(choices),
        ask_text=lambda prompt, default="": "1:75")
    tool = tpi.ImportPdfTool.__new__(tpi.ImportPdfTool)
    tool.ctx = ctx
    tool.prompt = prompts.append
    tool.option = lambda text: ""
    tool.start()
    return tool, executed, echoed, finished


def test_herramienta_entra_ya_a_escala_1_50(monkeypatch, tmp_path):
    tool, executed, echoed, finished = _tool_con_escala(
        monkeypatch, tmp_path, lambda choices: choices[0])  # 1:50
    assert echoed[0] == "Formato detectado: A4 vertical (209,9 × 297 mm)"
    assert not any("entrará" in e for e in echoed)
    tool.on_point((0.0, 0.0))
    assert executed[0].entity.dxf.xscale == 50.0
    assert any("ya a 1:50 en metros reales" in e for e in echoed)
    # Intro termina; la corrección por referencia/factor sigue ofrecida.
    assert tool._stage == "scale"
    tool.on_enter()
    assert finished


def test_herramienta_otra_escala_y_papel(monkeypatch, tmp_path):
    tool, executed, echoed, _f = _tool_con_escala(
        monkeypatch, tmp_path,
        lambda choices: next(c for c in choices if c.startswith("Otra")))
    tool.on_point((0.0, 0.0))
    assert executed[0].entity.dxf.xscale == 75.0

    tool, executed, echoed, _f = _tool_con_escala(
        monkeypatch, tmp_path,
        lambda choices: next(
            c for c in choices if c.startswith("Metros de papel")))
    tool.on_point((0.0, 0.0))
    assert executed[0].entity.dxf.xscale == 1.0
    assert any("en metros de papel" in e for e in echoed)
    # Y después sigue pudiendo escalar por referencia, como antes.
    assert tool.on_option("R") is True


def _plano_con_fondo_pdf():
    """Plano típico de CAD: fondo blanco a página completa, trama
    grande gris, líneas y texto encima."""
    content = (
        # Fondo blanco de la página entera
        "1 1 1 rg 0 0 595 842 re f\n"
        # Trama grande gris (zona pavimentada)
        "0.8 0.8 0.8 rg 72 400 400 300 re f\n"
        # Muros y texto encima de la trama
        "0 0 0 RG 2 w 72 400 m 472 400 l 472 700 l 72 700 l h S\n"
        "0 0 0 rg BT /F1 14 Tf 72 720 Td (Planta baja) Tj ET\n"
        # Máscara blanca pequeña
        "1 1 1 rg 100 100 50 20 re f\n"
    )
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
           b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
           b"/Encoding /WinAnsiEncoding >>",
        5: _stream(content),
    }
    return _build_pdf(objects)


def test_fondo_blanco_no_entra_como_trama_negra():
    page = read_pdf_page(PdfDocument(_plano_con_fondo_pdf()), 0)
    document = _document()
    command = tpi.ImportPdfCommand(page, "ARQ-PDF-FONDO-P1")
    command.do(document)
    block = document.doc.blocks.get("ARQ-PDF-FONDO-P1")
    hatches = [e for e in block if e.dxftype() == "HATCH"]
    # Solo la trama gris; ni el fondo blanco ni la máscara blanca.
    assert len(hatches) == 1
    assert hatches[0].dxf.color != 7
    assert command.counts["background"] == 2
    # La trama va antes que las líneas y el texto: no los tapa.
    types = [e.dxftype() for e in block]
    assert types.index("HATCH") < types.index("LWPOLYLINE")
    assert types.index("HATCH") < types.index("TEXT")


def test_fondo_negro_a_pagina_completa_tampoco_entra():
    content = ("0 0 0 rg 0 0 595 842 re f\n"
               "1 0 0 RG 1 w 72 72 m 300 72 l S\n")
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
           b"/Resources << >> /Contents 5 0 R >>",
        5: _stream(content),
    }
    page = read_pdf_page(PdfDocument(_build_pdf(objects)), 0)
    document = _document()
    command = tpi.ImportPdfCommand(page, "ARQ-PDF-NEGRO-P1")
    command.do(document)
    block = document.doc.blocks.get("ARQ-PDF-NEGRO-P1")
    assert not [e for e in block if e.dxftype() == "HATCH"]
    assert command.counts["background"] == 1
    assert [e for e in block if e.dxftype() == "LINE"]


def test_miniatura_de_pagina_se_dibuja():
    # La geometría de la miniatura no depende de Qt (el entorno de
    # tests no tiene libEGL); QPainter solo la pinta en IngeCAD.
    page = read_pdf_page(PdfDocument(_plano_con_fondo_pdf()), 0)
    width, height, items = tpi._thumbnail_items(page, width_px=240)
    assert width == 240 and height > 240  # A4 vertical
    kinds = [item[0] for item in items]
    assert kinds.count("fill") == 1       # la trama gris, sin fondo
    assert "stroke" in kinds and "text" in kinds
    for item in items:
        points = item[2] if item[0] != "text" else [item[2]]
        for x, y in points:
            assert -1 <= x <= width + 1 and -1 <= y <= height + 1


def test_boton_imprimir_nativo_sin_conexion():
    # Marco: el botón Trazar de IngeCAD sigue siendo PLOT; Imprimir+
    # tiene su propio botón, menú y alias IP.
    import pathlib
    root = pathlib.Path(tpi.__file__).parent
    assert not (root / "plot_toolbar.py").exists()
    init = (root / "__init__.py").read_text(encoding="utf-8")
    assert "plot_toolbar" not in init
    assert '"IMPRIMIRPLUS": open_advanced_print_command' in init
    assert '"IP": "IMPRIMIRPLUS"' in init


def test_descompuesto_entra_suelto_a_escala_y_deshace():
    page = read_pdf_page(PdfDocument(_vector_pdf()), 0)
    document = _document()
    command = tpi.ImportPdfCommand(
        page, "ARQ-PDF-SUELTO-P1", insertion=(10.0, 20.0),
        scale=50.0, explode=True)
    command.do(document)
    doc = document.doc
    # Sin bloque ni INSERT: entidades sueltas en el espacio.
    assert "ARQ-PDF-SUELTO-P1" not in doc.blocks
    assert not list(doc.modelspace().query("INSERT"))
    types = [e.dxftype() for e in command.entities]
    assert "LINE" in types and "HATCH" in types and "TEXT" in types
    # Ya a 1:50 y en su sitio: la línea roja de 72 a 288 pt a
    # 720 pt entra de x=10+72pt*50 a x=10+288pt*50 en metros.
    red = next(e for e in command.entities
               if e.dxftype() == "LINE"
               and e.dxf.layer.startswith("ARQ-PDF-C1-"))
    pt_m = 25.4 / 72.0 / 1000.0
    assert red.dxf.start.x == pytest.approx(10 + 72 * pt_m * 50)
    assert red.dxf.end.x == pytest.approx(10 + 288 * pt_m * 50)
    assert red.dxf.start.y == pytest.approx(20 + 720 * pt_m * 50)
    text = next(e for e in command.entities if e.dxftype() == "TEXT")
    assert text.dxf.height == pytest.approx(14 * pt_m * 50)
    # Escalar después por factor mueve también lo suelto, desde el
    # punto de inserción, y deshacer lo devuelve.
    scale = tpi.ScaleInsertCommand(command.entities, 2.0,
                                   base=(10.0, 20.0))
    scale.do(document)
    assert red.dxf.start.x == pytest.approx(10 + 72 * pt_m * 100)
    scale.undo(document)
    assert red.dxf.start.x == pytest.approx(10 + 72 * pt_m * 50)
    # Deshacer la importación retira entidades y capas; rehacer
    # trae las mismas entidades con sus capas.
    command.undo(document)
    assert not list(doc.modelspace())
    assert "ARQ-PDF-Muros" not in doc.layers
    command.do(document)
    assert len(list(doc.modelspace())) == len(command.entities)
    assert "ARQ-PDF-Muros" in doc.layers


def test_miniaturas_avisan_del_progreso(monkeypatch):
    # La barra se mueve página a página mientras se cargan.
    pages = [SimpleNamespace(has_vectors=True) for _ in range(3)]
    monkeypatch.setattr(tpi, "read_pdf_page",
                        lambda pdf, index: pages[index])
    monkeypatch.setattr(tpi, "render_page_thumbnail",
                        lambda page: "miniatura")
    pdf = SimpleNamespace(page_count=lambda: 3)
    avisos = []
    loaded = tpi._load_thumbnails(
        pdf, report=lambda done, total: avisos.append((done, total)))
    assert [page for page, _img in loaded] == pages
    assert avisos == [(0, 3), (1, 3), (2, 3), (3, 3)]


def _plano_con_marco_pdf(marco):
    """A3 horizontal con marco de formato completo y cajetín.

    ``marco`` es el contenido que dibuja el rectángulo del formato:
    anillo relleno negro, fondo negro con máscara blanca interior o
    trazado blanco grande (color 7 escrito blanco)."""
    content = (
        "1 1 1 rg 0 0 1191 842 re f\n"
        + marco +
        # Cajetín abajo derecha y dibujo interior
        "0 0 0 RG 1.5 w 763 34 394 90 re S 763 79 m 1157 79 l S\n"
        "0 0 0 rg BT /F1 14 Tf 780 95 Td (PLANO DE PRUEBA) Tj ET\n"
        "0 0 0 RG 2 w 200 200 m 600 200 l 600 500 l 200 500 l h S\n"
    )
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1191 842] "
           b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        4: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
           b"/Encoding /WinAnsiEncoding >>",
        5: _stream(content),
    }
    return _build_pdf(objects)


def _importar(pdf_bytes):
    page = read_pdf_page(PdfDocument(pdf_bytes), 0)
    document = _document()
    command = tpi.ImportPdfCommand(page, "ARQ-PDF-MARCO-P1")
    command.do(document)
    return page, command, document.doc.blocks.get("ARQ-PDF-MARCO-P1")


def test_marco_anillo_relleno_no_se_confunde_con_fondo():
    # Polilínea ancha de CAD: anillo negro cuya caja casi cubre la
    # página. Antes se omitía como fondo negro y el formato salía
    # sin rectángulo, quedando solo el cajetín.
    marco = "0 0 0 rg 28 28 1135 786 re 34 34 1123 774 re f*\n"
    _page, command, block = _importar(_plano_con_marco_pdf(marco))
    hatches = [e for e in block if e.dxftype() == "HATCH"]
    assert len(hatches) == 1
    # Anillo con hueco: dos contornos y estilo normal (paridad).
    assert len(list(hatches[0].paths)) == 2
    assert hatches[0].dxf.hatch_style == 0
    # Solo se omite el fondo blanco; el cajetín sigue entero.
    assert command.counts["background"] == 1
    assert command.counts["texts"] == 1
    assert len([e for e in block if e.dxftype() == "LWPOLYLINE"]) >= 2


def test_marco_fondo_negro_con_mascara_blanca_entra_como_anillo():
    marco = ("0 0 0 rg 28 28 1135 786 re f\n"
             "1 1 1 rg 34 34 1123 774 re f\n")
    _page, command, block = _importar(_plano_con_marco_pdf(marco))
    hatches = [e for e in block if e.dxftype() == "HATCH"]
    assert len(hatches) == 1
    assert len(list(hatches[0].paths)) == 2
    assert hatches[0].dxf.hatch_style == 0
    # Fondos omitidos: el blanco de página y la máscara interior.
    assert command.counts["background"] == 2


def test_marco_trazado_blanco_grande_entra_como_color_7():
    marco = ("1 1 1 RG 3 w 28 28 1135 786 re S\n"
             # Trazado blanco pequeño: máscara, no entra.
             "1 1 1 RG 1 w 100 100 m 200 100 l S\n")
    _page, command, block = _importar(_plano_con_marco_pdf(marco))
    polylines = [e for e in block if e.dxftype() == "LWPOLYLINE"]
    # Marco + cajetín + dibujo interior; la máscara blanca no va.
    assert len(polylines) == 3
    assert command.counts["background"] == 1


def test_miniatura_marco_anillo_sin_mancha_negra():
    marco = "0 0 0 rg 28 28 1135 786 re 34 34 1123 774 re f*\n"
    page = read_pdf_page(PdfDocument(_plano_con_marco_pdf(marco)), 0)
    _w, _h, items = tpi._thumbnail_items(page, width_px=240)
    fills = [item for item in items if item[0] == "fill"]
    # Anillo negro con el interior blanco encima; sin fondo sólido.
    assert [item[1] for item in fills] == [(0.0, 0.0, 0.0),
                                            (1.0, 1.0, 1.0)]


def test_cuadro_sobre_el_recorte_entra_entero():
    # Plano real de IngeCAD (Qt): el cuadro del formato va justo
    # sobre el rectángulo de recorte de la página y el redondeo al
    # escribir el PDF deja algún lado unas millonésimas de punto
    # fuera. Sin tolerancia en el recorte ese lado entero se
    # descartaba: el cuadro salía sin la parte derecha y, según la
    # página, también sin la inferior o la izquierda.
    content = (
        # Fondo blanco y recorte de la página, como los escribe Qt
        "1 1 1 rg 28.570866 25.642044 1133.858267 1632.755908 re f\n"
        "28.570866 25.642048 1133.858262 1632.755905 re W n\n"
        "0 0 0 RG 0.368585 w\n"
        # Los cuatro lados del cuadro, sobre el borde del recorte
        "1162.429133 1658.397948 m 28.570866 1658.397948 l S\n"
        "1162.429133 25.642044 m 1162.429133 1658.397948 l S\n"
        "28.570866 25.642044 m 1162.429133 25.642044 l S\n"
        "28.570865 25.642044 m 28.570865 1658.397948 l S\n"
        # Una línea de verdad fuera del recorte: no debe entrar
        "1200 100 m 1200 1500 l S\n"
    )
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1191 1684] "
           b"/Resources << >> /Contents 5 0 R >>",
        5: _stream(content),
    }
    page = read_pdf_page(PdfDocument(_build_pdf(objects)), 0)
    document = _document()
    command = tpi.ImportPdfCommand(page, "ARQ-PDF-CUADRO-P1")
    command.do(document)
    block = document.doc.blocks.get("ARQ-PDF-CUADRO-P1")
    lines = [e for e in block if e.dxftype() == "LINE"]
    # Los cuatro lados, ni uno más: la de fuera sigue fuera y el
    # fondo blanco no entra como trama.
    assert len(lines) == 4
    assert command.counts["background"] == 1
    assert not [e for e in block if e.dxftype() == "HATCH"]
    pt_m = 25.4 / 72.0 / 1000.0
    verticales = sorted(
        round(e.dxf.start.x / pt_m, 3) for e in lines
        if abs(e.dxf.start.x - e.dxf.end.x) < 1e-9)
    horizontales = sorted(
        round(e.dxf.start.y / pt_m, 3) for e in lines
        if abs(e.dxf.start.y - e.dxf.end.y) < 1e-9)
    assert verticales == [28.571, 1162.429]
    assert horizontales == [25.642, 1658.398]
    # Y el recorte sigue recortando lo que cruza el borde.
    assert tpi._clip_segment(
        (0.0, 50.0), (200.0, 50.0),
        (28.57, 25.64, 1162.43, 1658.40))[0][0] == pytest.approx(28.56, abs=0.02)


def test_masas_pastel_entran_de_color_no_grises():
    # Plano real de Alfonso: masa verde pastel (0.769, 0.878, 0.698)
    # y masa amarilla pastel (0.98, 0.941, 0.745). En RGB a secas
    # caían en el gris 254 y entraban grises, aunque en la
    # miniatura se veían de color. El ACI debe conservar el tono y
    # la entidad llevar el color exacto como true_color.
    verde = (0.769, 0.878, 0.698)
    amarillo = (0.98, 0.941, 0.745)
    assert tpi.aci_color(verde) not in (7, 8, 9, 250, 251, 252, 253,
                                        254, 255)
    assert tpi.aci_color(amarillo) not in (7, 8, 9, 250, 251, 252,
                                           253, 254, 255)
    # Un gris de verdad sigue siendo gris, y el negro, color 7.
    assert tpi.aci_color((0.8, 0.8, 0.8)) == 254
    assert tpi.aci_color((0.0, 0.0, 0.0)) == 7
    assert tpi._true_color((0.0, 0.0, 0.0)) is None

    content = (
        "0.769 0.878 0.698 rg 72 400 400 300 re f\n"
        "0.98 0.941 0.745 rg 72 100 400 200 re f\n"
        "0.8 0.8 0.8 rg 500 100 60 200 re f\n"
    )
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
           b"/Resources << >> /Contents 5 0 R >>",
        5: _stream(content),
    }
    page = read_pdf_page(PdfDocument(_build_pdf(objects)), 0)
    document = _document()
    command = tpi.ImportPdfCommand(page, "ARQ-PDF-COLOR-P1")
    command.do(document)
    block = document.doc.blocks.get("ARQ-PDF-COLOR-P1")
    hatches = [e for e in block if e.dxftype() == "HATCH"]
    assert len(hatches) == 3
    by_true = {e.dxf.get("true_color"): e for e in hatches}
    # Color exacto del PDF en la entidad (verde y amarillo pastel).
    assert by_true[tpi._true_color(verde)].dxf.color == \
        tpi.aci_color(verde)
    assert by_true[tpi._true_color(amarillo)].dxf.color == \
        tpi.aci_color(amarillo)
    # La trama gris entra como gris 254 con su color exacto.
    assert by_true[tpi._true_color((0.8, 0.8, 0.8))].dxf.color == 254
    # Y la capa de cada masa lleva también el color exacto.
    for rgb in (verde, amarillo):
        layer = document.doc.layers.get(
            by_true[tpi._true_color(rgb)].dxf.layer)
        assert layer.dxf.true_color == tpi._true_color(rgb)


def test_masa_transparente_entra_mezclada_no_negra():
    # Una masa negra con transparencia (ca 0,25) se ve gris claro
    # sobre el papel blanco; la opacidad se leía pero no se aplicaba
    # y entraba negra en la miniatura y en el plano.
    content = (
        "/GS1 gs 0 0 0 rg 72 400 400 300 re f\n"
        "0 0 0 RG 72 100 m 472 100 l S\n"
    )
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
           b"/Resources << /ExtGState << /GS1 6 0 R >> >> "
           b"/Contents 5 0 R >>",
        5: _stream(content),
        6: b"<< /Type /ExtGState /ca 0.25 /CA 0.5 >>",
    }
    page = read_pdf_page(PdfDocument(_build_pdf(objects)), 0)
    fills = [p.fill for p in page.paths if p.fill is not None]
    strokes = [p.stroke for p in page.paths if p.stroke is not None]
    assert fills == [(0.75, 0.75, 0.75)]
    assert strokes == [(0.5, 0.5, 0.5)]
    # La miniatura pinta el mismo gris mezclado, no negro.
    _w, _h, items = tpi._thumbnail_items(page, width_px=240)
    assert ("fill", (0.75, 0.75, 0.75)) in [
        (kind, rgb) for kind, rgb, _pts in items]
    # Y al insertar entra como gris con su color exacto.
    document = _document()
    command = tpi.ImportPdfCommand(page, "ARQ-PDF-ALFA-P1")
    command.do(document)
    block = document.doc.blocks.get("ARQ-PDF-ALFA-P1")
    hatches = [e for e in block if e.dxftype() == "HATCH"]
    assert len(hatches) == 1
    assert hatches[0].dxf.true_color == tpi._true_color((0.75, 0.75, 0.75))
    assert hatches[0].dxf.color != 7
