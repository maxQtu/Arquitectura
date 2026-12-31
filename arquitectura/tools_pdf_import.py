# SPDX-License-Identifier: GPL-3.0-or-later
"""«Insertar PDF vectorial»: líneas, rellenos y textos editables del PDF.

El PDF entra como un bloque (para moverlo y escalarlo junto), o
descompuesto en entidades sueltas si se marca la casilla, a la escala
elegida antes de insertar o en metros de papel (un A3 ocupa
0,420 × 0,297) para escalarlo después por referencia —dos puntos de
una cota conocida y su distancia real— o con un factor directo. Las
capas del PDF (OCG) se respetan como ``ARQ-PDF-<capa>``; sin capas,
el color y el grosor mandan: ``ARQ-PDF-C<color>-W<grosor mm>``.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from core.commands import Command
from tools.base import Tool

from .pdf_import import PdfError, open_pdf, read_pdf_page
from .textos import _t
from .tools import _document, _report

PT_TO_M = 25.4 / 72.0 / 1000.0   # punto PDF -> metros de papel
COMMAND_NAME = "ARCHIMPORTPDF"

# Formatos de papel (lado corto × lado largo, en mm). La tolerancia
# admite los márgenes o sangrados que algunos PDF de CAD añaden a la
# página sin dejar de ser, a efectos prácticos, ese formato.
_PAPER_FORMATS = (
    ("A6", 105.0, 148.0),
    ("A5", 148.0, 210.0),
    ("A4", 210.0, 297.0),
    ("A3", 297.0, 420.0),
    ("A2", 420.0, 594.0),
    ("A1", 594.0, 841.0),
    ("A0", 841.0, 1189.0),
    ("B5", 176.0, 250.0),
    ("B4", 250.0, 353.0),
    ("Carta", 215.9, 279.4),
    ("Oficio", 215.9, 355.6),
    ("Tabloide", 279.4, 431.8),
)
_PAPER_TOLERANCE_MM = 10.0


def _format_mm(value):
    rounded = round(value)
    if abs(value - rounded) < 0.05:
        return str(int(rounded))
    return f"{value:.1f}".replace(".", ",")


def detect_paper_format(width_pt, height_pt):
    """(nombre o None, orientación, ancho mm, alto mm) de la página."""
    width_mm = abs(float(width_pt)) * 25.4 / 72.0
    height_mm = abs(float(height_pt)) * 25.4 / 72.0
    if width_mm > height_mm:
        orientation = "horizontal"
    elif height_mm > width_mm:
        orientation = "vertical"
    else:
        orientation = "cuadrado"
    short, long = sorted((width_mm, height_mm))
    best = None
    for name, std_short, std_long in _PAPER_FORMATS:
        diff = max(abs(short - std_short), abs(long - std_long))
        if diff <= _PAPER_TOLERANCE_MM and \
                (best is None or diff < best[0]):
            best = (diff, name)
    return (best[1] if best else None, orientation, width_mm, height_mm)


def paper_format_label(page):
    """«A2 horizontal» o «no estándar horizontal», sin medidas."""
    name, orientation, _w, _h = detect_paper_format(
        page.width, page.height)
    if name is None:
        return _t("no estándar {a0}", a0=_t(orientation))
    return _t("{a0} {a1}", a0=_t(name), a1=_t(orientation))


def paper_format_text(page):
    """Aviso en llano del formato detectado, antes de insertar."""
    _name, _orientation, width_mm, height_mm = detect_paper_format(
        page.width, page.height)
    return _t(
        "Formato detectado: {a0} ({a1} × {a2} mm)",
        a0=paper_format_label(page), a1=_format_mm(width_mm),
        a2=_format_mm(height_mm))


def parse_scale_denominator(text):
    """«75», «1:75» o «1/75» -> 75.0; None si no se entiende."""
    cleaned = str(text or "").strip().replace(",", ".")
    match = re.fullmatch(r"(?:1\s*[:/]\s*)?(\d+(?:\.\d+)?)", cleaned)
    if not match:
        return None
    value = float(match.group(1))
    return value if math.isfinite(value) and value > 0 else None


# Escalas ofrecidas antes de insertar, en el orden de uso del despacho.
_SCALE_CHOICES = (50.0, 100.0, 200.0, 20.0, 25.0)


# ---------------------------------------------------------------------------
# Color ACI más cercano
# ---------------------------------------------------------------------------

_ACI_RGB = None
_ACI_CACHE = {}


def aci_color(rgb):
    global _ACI_RGB
    if _ACI_RGB is None:
        from ezdxf.colors import aci2rgb
        _ACI_RGB = [(aci, aci2rgb(aci)) for aci in range(1, 256)]
    if max(float(v) for v in rgb) < 0.05 or \
            min(float(v) for v in rgb) > 0.95:
        return 7
    key = tuple(round(float(v), 3) for v in rgb)
    if key in _ACI_CACHE:
        return _ACI_CACHE[key]
    target = tuple(max(0.0, min(1.0, float(v))) * 255 for v in rgb)
    # Las masas pastel (verde o amarillo claros de un plano) están
    # más cerca, en RGB a secas, del gris 254 que de cualquier
    # tinte ACI, porque los tintes ACI son muy saturados: entraban
    # grises aunque en la miniatura se veían de color. Si el color
    # tiene tono de verdad, los grises no compiten y el ACI elegido
    # conserva el tono; el color exacto viaja además como
    # true_color en la entidad (ver _true_color).
    chromatic = (max(target) - min(target)) >= 18
    best, best_dist = 7, None
    for aci, (r, g, b) in _ACI_RGB:
        if chromatic and r == g == b:
            continue
        dist = (r - target[0]) ** 2 + (g - target[1]) ** 2 + \
            (b - target[2]) ** 2
        if best_dist is None or dist < best_dist:
            best, best_dist = aci, dist
    _ACI_CACHE[key] = best
    return best


def _true_color(rgb):
    """Color exacto del PDF como true_color DXF, o None.

    El ACI es una paleta cerrada y las masas pastel no tienen un
    ACI que se les parezca; con el true_color la entidad se ve
    como en la miniatura y el ACI queda de respaldo (capas, CTB).
    Negro y blanco no lo llevan: son el color 7, que en CAD se
    adapta al fondo.
    """
    if rgb is None or max(float(v) for v in rgb) < 0.05 or \
            min(float(v) for v in rgb) > 0.95:
        return None
    r, g, b = (round(max(0.0, min(1.0, float(v))) * 255) for v in rgb)
    return (r << 16) | (g << 8) | b


def _near_white(rgb):
    return rgb is not None and min(float(v) for v in rgb) > 0.95


def _near_black(rgb):
    return rgb is not None and max(float(v) for v in rgb) < 0.05


def _points_bbox(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _path_bbox(path):
    points = []
    for segments in path.subpaths:
        for seg in segments:
            points.extend(seg[1:])
    return _points_bbox(points) if points else None


def _polygon_area(points):
    total = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        total += x1 * y2 - x2 * y1
    return abs(total) / 2.0


def _subpath_areas_bboxes(path):
    """[(área, caja)] de cada subcamino, aplanando las curvas."""
    out = []
    for segments, closed in zip(path.subpaths, path.closed):
        points = _subpath_points(segments, closed)
        if len(points) >= 3:
            out.append((_polygon_area(points), _points_bbox(points)))
    return out


def _bbox_contains(outer, inner, tolerance=1.0):
    return (inner[0] >= outer[0] - tolerance and
            inner[1] >= outer[1] - tolerance and
            inner[2] <= outer[2] + tolerance and
            inner[3] <= outer[3] + tolerance)


def _net_fill_area(path):
    """Área realmente pintada: los subcaminos dentro de otro son
    huecos (regla par-impar) y restan; los sueltos suman.

    Un marco de formato grueso es un anillo relleno: su caja casi
    cubre la página, pero el área pintada es solo la banda del
    marco. Sin esto se confundía con un fondo negro y se borraba.
    """
    parts = _subpath_areas_bboxes(path)
    net = 0.0
    for index, (area, bbox) in enumerate(parts):
        depth = sum(1 for other, (_a, other_bbox) in enumerate(parts)
                    if other != index and
                    _bbox_contains(other_bbox, bbox) and
                    other_bbox != bbox)
        net += -area if depth % 2 else area
    return max(net, 0.0)


def _is_background_fill(page_width, page_height, path):
    """Fondo de página: no debe entrar como sombreado.

    El rectángulo blanco de fondo que traen muchos PDF de CAD
    entraría como color 7 (negro) y taparía el plano entero con
    una trama negra; igual un fondo negro sólido a página completa.
    Los rellenos blancos pequeños son máscaras: en CAD el blanco
    es el color 7 y se imprimiría negro, así que tampoco entran.
    Un anillo negro grande (el marco del formato) no es fondo:
    su área pintada es solo la banda, no la caja entera.
    """
    if _near_white(path.fill):
        return True
    page_area = abs(float(page_width) * float(page_height))
    bbox = _path_bbox(path)
    if page_area <= 0 or bbox is None or not _near_black(path.fill):
        return False
    bbox_area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
    return (bbox_area >= 0.85 * page_area and
            _net_fill_area(path) >= 0.7 * bbox_area)


def _frame_ring(page):
    """(trazado negro, caja interior) si el marco viene como fondo
    negro sólido con una máscara blanca interior encima.

    Esa pareja pinta en el PDF el rectángulo del formato; omitir
    las dos cosas borraba el marco, y dejar el negro tapaba el
    plano con una trama. Se importa como anillo: caja exterior
    del negro con el hueco de la máscara blanca.
    """
    for path in page.paths:
        if path.fill is None or _near_white(path.fill) or \
                not _is_background_fill(page.width, page.height, path):
            continue
        outer = _path_bbox(path)
        outer_area = (outer[2] - outer[0]) * (outer[3] - outer[1])
        best = None
        for other in page.paths:
            if other is path or not _near_white(other.fill):
                continue
            inner = _path_bbox(other)
            if inner is None or not _bbox_contains(outer, inner):
                continue
            inner_area = (inner[2] - inner[0]) * (inner[3] - inner[1])
            if inner_area < 0.6 * outer_area:
                continue
            if (inner[2] - inner[0] < 0.75 * (outer[2] - outer[0]) or
                    inner[3] - inner[1] < 0.75 * (outer[3] - outer[1])):
                continue
            if best is None or inner_area > best[0]:
                best = (inner_area, inner)
        if best is not None:
            return path, best[1]
    return None


def _safe_layer_part(text):
    reserved = '<>/\\":;?*|='
    safe = "".join("_" if ch in reserved else ch for ch in str(text))
    return safe.strip()[:200] or "SIN-NOMBRE"


def layer_name_for(layer, aci, width_mm):
    if layer:
        return f"ARQ-PDF-{_safe_layer_part(layer)}"
    return f"ARQ-PDF-C{aci}-W{width_mm:.2f}"


# ---------------------------------------------------------------------------
# Geometría: aplanar curvas, círculos y recorte rectangular
# ---------------------------------------------------------------------------

def _flatten_curve(p0, p1, p2, p3, tolerance=0.25, depth=0):
    def mid(a, b):
        return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)

    def flatness():
        # Distancia de los puntos de control a la cuerda.
        dx, dy = p3[0] - p0[0], p3[1] - p0[1]
        length = math.hypot(dx, dy)
        if length < 1e-9:
            return max(math.dist(p0, p1), math.dist(p0, p2))
        return max(abs((p1[0] - p0[0]) * dy - (p1[1] - p0[1]) * dx),
                   abs((p2[0] - p0[0]) * dy - (p2[1] - p0[1]) * dx)) / length

    if depth >= 16 or flatness() <= tolerance:
        return [p3]
    p01, p12, p23 = mid(p0, p1), mid(p1, p2), mid(p2, p3)
    p012, p123 = mid(p01, p12), mid(p12, p23)
    p0123 = mid(p012, p123)
    return (_flatten_curve(p0, p01, p012, p0123, tolerance, depth + 1) +
            _flatten_curve(p0123, p123, p23, p3, tolerance, depth + 1))


def _subpath_points(segments, closed):
    points = []
    for seg in segments:
        if not points:
            points.append(seg[1])
        if seg[0] == "l":
            points.append(seg[2])
        else:
            points.extend(_flatten_curve(seg[1], seg[2], seg[3], seg[4]))
    cleaned = []
    for point in points:
        if not cleaned or math.dist(cleaned[-1], point) > 1e-7:
            cleaned.append(point)
    if closed and len(cleaned) > 1 and \
            math.dist(cleaned[0], cleaned[-1]) <= 1e-7:
        cleaned.pop()
    return cleaned


def _circle_of(segments, closed):
    """Círculo/elipse si el subcamino son 4 Bézier de cuadrante."""
    if not closed or len(segments) != 4 or \
            any(seg[0] != "c" for seg in segments):
        return None
    points = [segments[0][1]] + [seg[4] for seg in segments]
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    rx, ry = (max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2
    if rx <= 0 or ry <= 0:
        return None
    # Los extremos deben estar sobre los ejes de la elipse.
    for x, y in points:
        value = ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2
        if abs(value - 1.0) > 0.02:
            return None
    return (cx, cy), rx, ry


# Tolerancia del recorte, en puntos PDF. El cuadro del formato va
# justo sobre el rectángulo de recorte de la página y el redondeo al
# escribir el PDF (Qt, en los planos de IngeCAD) deja algún lado unas
# millonésimas de punto fuera: sin tolerancia ese lado entero se
# descartaba y el cuadro salía sin una o dos partes.
_CLIP_TOLERANCE = 0.01


def _clip_segment(p1, p2, clip):
    """Liang-Barsky contra el rectángulo de recorte."""
    if clip is None:
        return p1, p2
    x_min, y_min, x_max, y_max = clip
    x_min -= _CLIP_TOLERANCE
    y_min -= _CLIP_TOLERANCE
    x_max += _CLIP_TOLERANCE
    y_max += _CLIP_TOLERANCE
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, p1[0] - x_min), (dx, x_max - p1[0]),
                 (-dy, p1[1] - y_min), (dy, y_max - p1[1])):
        if abs(p) < 1e-12:
            if q < 0:
                return None
        else:
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return None
    return ((p1[0] + t0 * dx, p1[1] + t0 * dy),
            (p1[0] + t1 * dx, p1[1] + t1 * dy))


def _clip_polygon(points, clip):
    if clip is None:
        return points
    x_min, y_min, x_max, y_max = clip
    x_min -= _CLIP_TOLERANCE
    y_min -= _CLIP_TOLERANCE
    x_max += _CLIP_TOLERANCE
    y_max += _CLIP_TOLERANCE

    def clip_edge(poly, inside, intersect):
        if not poly:
            return poly
        out = []
        prev = poly[-1]
        for current in poly:
            if inside(current):
                if not inside(prev):
                    out.append(intersect(prev, current))
                out.append(current)
            elif inside(prev):
                out.append(intersect(prev, current))
            prev = current
        return out

    def at_x(x):
        return lambda a, b: (x, a[1] + (b[1] - a[1]) *
                             ((x - a[0]) / (b[0] - a[0]) if b[0] != a[0] else 0))

    def at_y(y):
        return lambda a, b: (a[0] + (b[0] - a[0]) *
                             ((y - a[1]) / (b[1] - a[1]) if b[1] != a[1] else 0), y)

    poly = clip_edge(points, lambda p: p[0] >= x_min, at_x(x_min))
    poly = clip_edge(poly, lambda p: p[0] <= x_max, at_x(x_max))
    poly = clip_edge(poly, lambda p: p[1] >= y_min, at_y(y_min))
    poly = clip_edge(poly, lambda p: p[1] <= y_max, at_y(y_max))
    return poly


def _scaled(point, origin=(0.0, 0.0), factor=1.0):
    return (origin[0] + point[0] * PT_TO_M * factor,
            origin[1] + point[1] * PT_TO_M * factor)


# ---------------------------------------------------------------------------
# Construcción del bloque
# ---------------------------------------------------------------------------

class _BlockBuilder:
    """Construye en un bloque o, descompuesto, directo en el espacio.

    Con ``origin`` y ``factor`` la geometría sale ya colocada y a
    escala (entidades sueltas); sin ellos, en metros de papel dentro
    del bloque y la escala la pone la inserción.
    """

    def __init__(self, doc, page, origin=(0.0, 0.0), factor=1.0):
        self.doc = doc
        self.page = page
        self.origin = (float(origin[0]), float(origin[1]))
        self.factor = float(factor)
        self.created_layers = []
        self.created_linetypes = []
        # Para recrearlas al rehacer tras deshacer (entidades sueltas).
        self.layer_defs = {}
        self.linetype_defs = {}
        self._layer_colors = {}
        self._dash_names = {}
        self.counts = {"lines": 0, "polylines": 0, "circles": 0,
                       "hatches": 0, "texts": 0, "background": 0}

    def scaled(self, point):
        return _scaled(point, self.origin, self.factor)

    def layer(self, name, aci, lineweight=None, true_color=None):
        if name not in self.doc.layers:
            attribs = {}
            if lineweight:
                attribs["lineweight"] = lineweight
            if true_color is not None:
                attribs["true_color"] = true_color
            self.doc.layers.add(name, color=aci, dxfattribs=attribs)
            self.created_layers.append(name)
            self.layer_defs[name] = (aci, dict(attribs))
            self._layer_colors[name] = aci
        return name

    def linetype(self, dash):
        if not dash:
            return None
        pattern, _phase = dash
        key = tuple(round(v, 3) for v in pattern)
        if key in self._dash_names:
            return self._dash_names[key]
        name = f"ARQ-PDF-DASH-{len(self._dash_names) + 1}"
        if self.factor != 1.0:
            # Descompuesto a escala: el trazo discontinuo crece con
            # el dibujo, como lo haría dentro del bloque escalado.
            name += f"-X{self.factor:g}"
        lengths = [max(v * PT_TO_M * self.factor, 1e-6) for v in pattern]
        if len(lengths) % 2:
            lengths = lengths * 2
        dxf_pattern = [sum(lengths)]
        for index, length in enumerate(lengths):
            dxf_pattern.append(length if index % 2 == 0 else -length)
        if name not in self.doc.linetypes:
            self.doc.linetypes.add(
                name, pattern=dxf_pattern,
                description=_t("Discontinua del PDF importado"))
            self.created_linetypes.append(name)
            self.linetype_defs[name] = dxf_pattern
        self._dash_names[key] = name
        return name

    @staticmethod
    def lineweight(width_pt):
        """Grosor PDF en centésimas de milímetro DXF (valores estándar)."""
        mm = width_pt * 25.4 / 72.0
        standard = [0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60,
                    70, 80, 90, 100, 106, 120, 140, 158, 200, 211]
        return min(standard, key=lambda v: abs(v - mm * 100))

    def build(self, block):
        # Rellenos primero, de mayor a menor: una trama grande de fondo
        # nunca tapa las líneas ni los textos que van encima.
        fills = [path for path in self.page.paths
                 if path.fill is not None]
        frame = _frame_ring(self.page)
        for path in sorted(fills, key=self._fill_area, reverse=True):
            if frame is not None and path is frame[0]:
                # Marco como fondo negro + máscara blanca: entra
                # como anillo, entero y sin tapar el plano.
                outer = _path_bbox(path)
                inner = frame[1]
                self._add_fill(block, path, boundaries_pt=[
                    [(outer[0], outer[1]), (outer[2], outer[1]),
                     (outer[2], outer[3]), (outer[0], outer[3])],
                    [(inner[0], inner[1]), (inner[2], inner[1]),
                     (inner[2], inner[3]), (inner[0], inner[3])],
                ])
                continue
            if self._is_background(path):
                self.counts["background"] += 1
                continue
            self._add_fill(block, path)
        for path in self.page.paths:
            if path.stroke is None:
                continue
            if _near_white(path.stroke) and not self._is_frame_stroke(path):
                continue
            self._add_stroke(block, path)
        for text in self.page.texts:
            self._add_text(block, text)
        return self.counts

    def _fill_area(self, path):
        """Área aproximada (caja envolvente) de los subcaminos."""
        xs, ys = [], []
        for segments in path.subpaths:
            for seg in segments:
                for point in seg[1:]:
                    xs.append(point[0]); ys.append(point[1])
        if not xs:
            return 0.0
        return (max(xs) - min(xs)) * (max(ys) - min(ys))

    def _is_background(self, path):
        return _is_background_fill(self.page.width, self.page.height,
                                   path)

    def _is_frame_stroke(self, path):
        """Trazado blanco grande: el rectángulo del formato en
        color 7, que algunos PDF escriben blanco. Entra como
        color 7, que en CAD se ve negro sobre fondo claro; los
        trazados blancos pequeños son máscaras y no entran."""
        bbox = _path_bbox(path)
        if bbox is None:
            return False
        return (bbox[2] - bbox[0] >= 0.5 * abs(float(self.page.width)) and
                bbox[3] - bbox[1] >= 0.5 * abs(float(self.page.height)))

    def _add_fill(self, block, path, boundaries_pt=None):
        aci = aci_color(path.fill)
        true_color = _true_color(path.fill)
        width_mm = path.width * 25.4 / 72.0
        name = layer_name_for(path.layer, aci, width_mm)
        self.layer(name, aci, true_color=true_color)
        boundaries = []
        if boundaries_pt is not None:
            boundaries = [[self.scaled(p) for p in points]
                          for points in boundaries_pt]
        else:
            for segments, closed in zip(path.subpaths, path.closed):
                points = _subpath_points(segments, closed)
                points = _clip_polygon(points, path.clip)
                if len(points) >= 3:
                    boundaries.append([self.scaled(p) for p in points])
        if not boundaries:
            return
        attribs = {"layer": name}
        if true_color is not None:
            attribs["true_color"] = true_color
        hatch = block.add_hatch(color=aci, dxfattribs=attribs)
        hatch.set_solid_fill(color=aci)
        if len(boundaries) > 1:
            # Estilo normal (paridad): el contorno interior es un
            # hueco, como el interior del marco del formato.
            hatch.dxf.hatch_style = 0
        for boundary in boundaries:
            hatch.paths.add_polyline_path(boundary, is_closed=True, flags=1)
        self.counts["hatches"] += 1

    def _add_stroke(self, block, path):
        aci = aci_color(path.stroke)
        true_color = _true_color(path.stroke)
        width_mm = path.width * 25.4 / 72.0
        name = layer_name_for(path.layer, aci, width_mm)
        weight = self.lineweight(path.width)
        self.layer(name, aci, lineweight=weight, true_color=true_color)
        attribs = {"layer": name, "lineweight": weight}
        if self._layer_colors.get(name, aci) != aci:
            attribs["color"] = aci
        if true_color is not None:
            attribs["true_color"] = true_color
        linetype = self.linetype(path.dash)
        if linetype:
            attribs["linetype"] = linetype
        for segments, closed in zip(path.subpaths, path.closed):
            circle = _circle_of(segments, closed)
            if circle is not None:
                center, rx, ry = circle
                if abs(rx - ry) <= 0.01 * max(rx, ry):
                    block.add_circle(self.scaled(center), rx * PT_TO_M * self.factor,
                                     dxfattribs=dict(attribs))
                else:
                    block.add_ellipse(
                        self.scaled(center), (rx * PT_TO_M * self.factor, 0.0),
                        ratio=ry / rx, dxfattribs=dict(attribs))
                self.counts["circles"] += 1
                continue
            points = _subpath_points(segments, closed)
            if len(points) < 2:
                continue
            if path.clip is not None:
                self._add_clipped(block, points, closed, attribs, path.clip)
            elif len(points) == 2 and not closed:
                block.add_line(self.scaled(points[0]), self.scaled(points[1]),
                               dxfattribs=dict(attribs))
                self.counts["lines"] += 1
            else:
                block.add_lwpolyline(
                    [self.scaled(p) for p in points], close=closed,
                    dxfattribs=dict(attribs))
                self.counts["polylines"] += 1

    def _add_clipped(self, block, points, closed, attribs, clip):
        pairs = list(zip(points, points[1:]))
        if closed and len(points) > 2:
            pairs.append((points[-1], points[0]))
        run = []
        for p1, p2 in pairs:
            clipped = _clip_segment(p1, p2, clip)
            if clipped is None:
                self._flush_run(block, run, attribs)
                run = []
                continue
            start, end = clipped
            if run and math.dist(run[-1], start) > 1e-7:
                self._flush_run(block, run, attribs)
                run = []
            if not run:
                run.append(start)
            run.append(end)
        self._flush_run(block, run, attribs)

    def _flush_run(self, block, run, attribs):
        if len(run) < 2:
            return
        if len(run) == 2:
            block.add_line(self.scaled(run[0]), self.scaled(run[1]),
                           dxfattribs=dict(attribs))
            self.counts["lines"] += 1
        else:
            block.add_lwpolyline([self.scaled(p) for p in run],
                                 dxfattribs=dict(attribs))
            self.counts["polylines"] += 1

    def _add_text(self, block, text):
        if text.clip is not None:
            x_min, y_min, x_max, y_max = text.clip
            if not (x_min - 1 <= text.pos[0] <= x_max + 1 and
                    y_min - 1 <= text.pos[1] <= y_max + 1):
                return
        aci = aci_color(text.color)
        true_color = _true_color(text.color)
        name = (f"ARQ-PDF-{_safe_layer_part(text.layer)}" if text.layer
                else "ARQ-PDF-TEXTO")
        self.layer(name, aci, true_color=true_color)
        attribs = {"layer": name,
                   "height": max(text.height * PT_TO_M * self.factor, 1e-6),
                   "rotation": text.rotation,
                   "width": max(0.1, min(10.0, text.width_factor))}
        if self._layer_colors.get(name, aci) != aci:
            attribs["color"] = aci
        if true_color is not None:
            attribs["true_color"] = true_color
        entity = block.add_text(text.text, dxfattribs=attribs)
        entity.set_placement(self.scaled(text.pos))
        self.counts["texts"] += 1


# ---------------------------------------------------------------------------
# Comando deshacible
# ---------------------------------------------------------------------------

def block_name_for(doc, stem, page_number):
    base = f"ARQ-PDF-{_safe_layer_part(stem)}-P{page_number}"
    name, suffix = base, 2
    while name in doc.blocks:
        name = f"{base}-{suffix}"
        suffix += 1
    return name


class ImportPdfCommand(Command):
    """Inserta la página como bloque o descompuesta; un solo deshacer."""

    name = "Insertar PDF vectorial"
    needs_regen = True
    touches_blocks = True

    def __init__(self, page, block_name, insertion=(0.0, 0.0), scale=1.0,
                 explode=False):
        self.page = page
        self.block_name = block_name
        self.insertion = (float(insertion[0]), float(insertion[1]))
        self.scale = float(scale)
        self.explode = bool(explode)
        self.entity = None        # INSERT, si entra como bloque
        self.entities = []        # entidades sueltas, si descompuesto
        self.counts = {}
        self._created_layers = []
        self._created_linetypes = []
        self._layer_defs = {}
        self._linetype_defs = {}

    def _space(self, document):
        return document.current_space() \
            if hasattr(document, "current_space") \
            else document.doc.modelspace()

    def do(self, document):
        doc = document.doc
        space = self._space(document)
        if self.explode:
            self._do_exploded(document, space)
        else:
            builder = _BlockBuilder(doc, self.page)
            if self.block_name in doc.blocks:
                block = doc.blocks.get(self.block_name)
                for entity in list(block):
                    block.delete_entity(entity)
            else:
                block = doc.blocks.new(self.block_name)
            self.counts = builder.build(block)
            self._remember(builder)
            if self.entity is not None and self.entity.is_alive and \
                    self.entity.dxf.get("owner") is None:
                space.add_entity(self.entity)
            else:
                self.entity = space.add_blockref(
                    self.block_name, self.insertion,
                    dxfattribs={"xscale": self.scale,
                                "yscale": self.scale, "layer": "0"})
        document.dirty = True

    def _remember(self, builder):
        self._created_layers = builder.created_layers
        self._created_linetypes = builder.created_linetypes
        self._layer_defs = builder.layer_defs
        self._linetype_defs = builder.linetype_defs

    def _do_exploded(self, document, space):
        doc = document.doc
        if self.entities and all(
                entity.is_alive and entity.dxf.get("owner") is None
                for entity in self.entities):
            # Rehacer: vuelven las mismas entidades (y sus capas).
            for name, (aci, attribs) in self._layer_defs.items():
                if name not in doc.layers:
                    doc.layers.add(name, color=aci,
                                   dxfattribs=dict(attribs))
            for name, pattern in self._linetype_defs.items():
                if name not in doc.linetypes:
                    doc.linetypes.add(
                        name, pattern=pattern,
                        description=_t("Discontinua del PDF importado"))
            for entity in self.entities:
                space.add_entity(entity)
            return
        builder = _BlockBuilder(doc, self.page, origin=self.insertion,
                                factor=self.scale)
        before = {entity.dxf.handle for entity in space}
        self.counts = builder.build(space)
        self._remember(builder)
        self.entities = [entity for entity in space
                         if entity.dxf.handle not in before]

    def undo(self, document):
        doc = document.doc
        space = self._space(document)
        loose = self.entities if self.explode else (
            [self.entity] if self.entity is not None else [])
        for entity in loose:
            if entity is not None and entity.is_alive:
                try:
                    space.unlink_entity(entity)
                except Exception:  # noqa: BLE001 - ya retirado
                    pass
        if not self.explode and self.block_name in doc.blocks:
            try:
                doc.blocks.delete_block(self.block_name, safe=False)
            except Exception:  # noqa: BLE001 - queda la definición vacía
                pass
        for name in self._created_layers:
            if name in doc.layers:
                try:
                    doc.layers.remove(name)
                except Exception:  # noqa: BLE001 - capa en uso
                    pass
        for name in self._created_linetypes:
            if name in doc.linetypes:
                try:
                    doc.linetypes.remove(name)
                except Exception:  # noqa: BLE001 - tipo en uso
                    pass
        document.dirty = True


class ScaleInsertCommand(Command):
    """Escala lo importado (referencia o factor), bloque o suelto."""

    name = "Escalar PDF importado"
    needs_regen = True

    def __init__(self, entity, factor, base=(0.0, 0.0)):
        # entity: el INSERT, o la lista de entidades descompuestas.
        self.entity = entity
        self.factor = float(factor)
        self.base = (float(base[0]), float(base[1]))
        self._old = None

    @property
    def _loose(self):
        return isinstance(self.entity, (list, tuple))

    def _transform(self, factor):
        from ezdxf.math import Matrix44
        matrix = (Matrix44.translate(-self.base[0], -self.base[1], 0)
                  @ Matrix44.scale(factor, factor, 1)
                  @ Matrix44.translate(self.base[0], self.base[1], 0))
        for entity in self.entity:
            if entity is not None and entity.is_alive:
                entity.transform(matrix)

    def do(self, document):
        if self._loose:
            self._transform(self.factor)
        else:
            self._old = (float(self.entity.dxf.xscale),
                         float(self.entity.dxf.yscale))
            self.entity.dxf.xscale = self._old[0] * self.factor
            self.entity.dxf.yscale = self._old[1] * self.factor
        document.dirty = True

    def undo(self, document):
        if self._loose:
            if self.factor:
                self._transform(1.0 / self.factor)
        elif self._old is not None:
            self.entity.dxf.xscale, self.entity.dxf.yscale = self._old
        document.dirty = True


# ---------------------------------------------------------------------------
# Herramienta
# ---------------------------------------------------------------------------

def _window(ctx):
    services = getattr(ctx, "services", None)
    window = getattr(services, "window", None)
    if window is not None:
        return window
    try:
        from PySide6.QtWidgets import QApplication
        return QApplication.activeWindow()
    except Exception:  # noqa: BLE001 - sin interfaz
        return None


def _choose_pdf(ctx, start_dir):
    from PySide6.QtWidgets import QFileDialog
    name, _ = QFileDialog.getOpenFileName(
        _window(ctx), _t("Insertar PDF vectorial"), str(start_dir),
        _t("Archivos PDF (*.pdf *.PDF)"))
    return Path(name) if name else None


# ---------------------------------------------------------------------------
# Miniaturas de página para elegir sin adivinar el número
# ---------------------------------------------------------------------------

def _thumbnail_items(page, width_px=240):
    """(ancho, alto, elementos) de la miniatura, sin depender de Qt.

    Cada elemento: ("fill"|"stroke", rgb, [(x, y), ...] en píxeles)
    o ("text", rgb, (x, y), texto, tamaño px). El fondo blanco no va.
    """
    page_w = max(abs(float(page.width)), 1.0)
    page_h = max(abs(float(page.height)), 1.0)
    height_px = max(40, int(round(width_px * page_h / page_w)))
    scale = min((width_px - 2) / page_w, (height_px - 2) / page_h)

    def tx(point):
        return (1 + point[0] * scale, height_px - 1 - point[1] * scale)

    items = []
    frame = _frame_ring(page)
    for path in page.paths[:6000]:
        if path.fill is None or _near_white(path.fill):
            continue
        if frame is not None and path is frame[0]:
            # Marco fondo negro + máscara: anillo, no mancha negra.
            outer, inner = _path_bbox(path), frame[1]
            for rgb, box in ((path.fill, outer), ((1.0, 1.0, 1.0), inner)):
                rect = [(box[0], box[1]), (box[2], box[1]),
                        (box[2], box[3]), (box[0], box[3])]
                items.append(("fill", rgb, [tx(p) for p in rect]))
            continue
        if _is_background_fill(page.width, page.height, path):
            continue
        # De mayor a menor; un subcamino dentro de otro es un hueco
        # (el interior del marco) y se pinta blanco encima.
        parts = []
        for segments, closed in zip(path.subpaths, path.closed):
            points = _subpath_points(segments, closed)
            if len(points) >= 3:
                parts.append((points, _points_bbox(points)))
        parts.sort(key=lambda part: _polygon_area(part[0]), reverse=True)
        for index, (points, bbox) in enumerate(parts):
            depth = sum(1 for other, (_p, other_bbox) in enumerate(parts)
                        if other != index and
                        _bbox_contains(other_bbox, bbox) and
                        other_bbox != bbox)
            rgb = (1.0, 1.0, 1.0) if depth % 2 else path.fill
            items.append(("fill", rgb, [tx(p) for p in points]))
    for path in page.paths[:6000]:
        if path.stroke is None:
            continue
        rgb = path.stroke
        if _near_white(rgb):
            bbox = _path_bbox(path)
            if bbox is None or \
                    bbox[2] - bbox[0] < 0.5 * page_w or \
                    bbox[3] - bbox[1] < 0.5 * page_h:
                continue
            # Marco en color 7 escrito blanco: se ve en gris oscuro.
            rgb = (0.2, 0.2, 0.2)
        for segments, closed in zip(path.subpaths, path.closed):
            points = _subpath_points(segments, closed)
            if len(points) >= 2:
                pixels = [tx(p) for p in points]
                if closed:
                    pixels.append(pixels[0])
                items.append(("stroke", rgb, pixels))
    for text in page.texts[:400]:
        size = max(4.0, min(14.0, text.height * scale))
        items.append(("text", text.color, tx(text.pos), text.text, size))
    return width_px, height_px, items


def render_page_thumbnail(page, width_px=240):
    """QImage pequeña de la página, dibujada desde sus vectores.

    Sin librería de render PDF: se pintan los mismos trazados y textos
    que se importarían, sobre fondo blanco. Una página escaneada (sin
    vectores) sale en blanco con su marco.
    """
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import (QColor, QImage, QPainter, QPen,
                               QPolygonF)
    width_px, height_px, items = _thumbnail_items(page, width_px)
    image = QImage(width_px, height_px, QImage.Format.Format_RGB32)
    image.fill(QColor(255, 255, 255))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    def qcolor(rgb):
        return QColor.fromRgbF(*(max(0.0, min(1.0, float(v)))
                                 for v in rgb))

    for item in items:
        kind, rgb = item[0], item[1]
        if kind == "fill":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(qcolor(rgb))
            painter.drawPolygon(QPolygonF(
                [QPointF(x, y) for x, y in item[2]]))
        elif kind == "stroke":
            painter.setPen(QPen(qcolor(rgb), 0.8))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolyline(QPolygonF(
                [QPointF(x, y) for x, y in item[2]]))
        else:
            font = painter.font()
            font.setPixelSize(int(item[4]))
            painter.setFont(font)
            painter.setPen(qcolor(rgb))
            painter.drawText(QPointF(*item[2]), item[3])
    painter.setPen(QPen(QColor(160, 160, 160)))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(0, 0, width_px - 1, height_px - 1)
    painter.end()
    return image


def _load_thumbnails(pdf, report=None):
    """Lee las páginas y dibuja sus miniaturas, avisando del avance.

    ``report(hechas, total)`` se llama antes de cada página y al
    terminar, para que la barra de progreso se mueva mientras se
    cargan. Devuelve [(página, QImage), ...].
    """
    count = pdf.page_count()
    loaded = []
    for index in range(count):
        if report is not None:
            report(index, count)
        page = read_pdf_page(pdf, index)
        loaded.append((page, render_page_thumbnail(page)))
    if report is not None:
        report(count, count)
    return loaded


def _choose_page(ctx, pdf):
    """Selector con miniaturas: devuelve (índice, página) o (None, None)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QIcon, QPixmap
    from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel,
                                   QListWidget, QListWidgetItem,
                                   QVBoxLayout)
    from .progress_dialog import Progress
    count = pdf.page_count()

    def report(done, total):
        progress.phase(
            _t("Cargando miniaturas… página {a0} de {a1}",
               a0=min(done + 1, total), a1=total),
            done / total if total else 1.0)

    with Progress(_window(ctx), _t("Insertar PDF vectorial"),
                  total=count) as progress:
        loaded = _load_thumbnails(pdf, report)
    pages = [page for page, _image in loaded]
    dialog = QDialog(_window(ctx))
    dialog.setWindowTitle(_t("Insertar PDF vectorial"))
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(_t(
        "El PDF tiene {a0} páginas. Elige la que quieres insertar:",
        a0=count)))
    listing = QListWidget(dialog)
    listing.setViewMode(QListWidget.ViewMode.IconMode)
    listing.setIconSize(QPixmap(240, 170).size())
    listing.setResizeMode(QListWidget.ResizeMode.Adjust)
    listing.setMovement(QListWidget.Movement.Static)
    listing.setSpacing(8)
    for index, (page, image) in enumerate(loaded):
        label = _t("Página {a0} · {a1}", a0=index + 1,
                   a1=paper_format_label(page))
        if not page.has_vectors:
            label += _t(" · sin vectores")
        item = QListWidgetItem(QIcon(QPixmap.fromImage(image)), label)
        item.setData(Qt.ItemDataRole.UserRole, index)
        item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
        listing.addItem(item)
    listing.setCurrentRow(0)
    listing.itemDoubleClicked.connect(lambda _item: dialog.accept())
    layout.addWidget(listing)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok
        | QDialogButtonBox.StandardButton.Cancel, dialog)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(760, 560)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None, None
    item = listing.currentItem()
    if item is None:
        return None, None
    index = int(item.data(Qt.ItemDataRole.UserRole))
    return index, pages[index]


def scale_choice_labels():
    """Solo la escala, sin coletillas: «1:50», «1:100», …"""
    labels = [_t("1:{a0:g}", a0=denominator)
              for denominator in _SCALE_CHOICES]
    labels.append(_t("Otra escala…"))
    labels.append(_t(
        "Metros de papel (escalar después por referencia o factor)"))
    return labels


def _other_scale(ctx):
    """Denominador tecleado a mano, o None si cancela."""
    ask_text = getattr(ctx, "ask_text", None)
    while True:
        if callable(ask_text):
            answer = ask_text(_t("Escala del plano (1:…):"), "50")
        else:
            from PySide6.QtWidgets import QInputDialog
            answer, accepted = QInputDialog.getText(
                _window(ctx), _t("Insertar PDF vectorial"),
                _t("Escala del plano (1:…):"), text="50")
            if not accepted:
                answer = None
        if answer is None:
            return None
        denominator = parse_scale_denominator(answer)
        if denominator is not None:
            return denominator
        ctx.echo(_t("Escribe la escala como 75 o 1:75."))


def _scale_from_choice(ctx, choice, labels):
    """Denominador de la opción elegida; 1.0 papel, None cancela."""
    if choice is None:
        return None
    if choice == labels[-1]:
        return 1.0
    if choice in labels[:len(_SCALE_CHOICES)]:
        return _SCALE_CHOICES[labels.index(choice)]
    return _other_scale(ctx)


def _choose_scale(ctx, page):
    """Denominador elegido (50 para 1:50), 1.0 papel, None cancela.

    Ventanita con la lista de escalas y la casilla «Descomponer
    bloque»; sin ventana (tests), la pregunta de siempre por la
    línea de comandos y entra como bloque.
    Devuelve (denominador, descomponer).
    """
    labels = scale_choice_labels()
    window = _window(ctx)
    if window is None:
        ask_choice = getattr(ctx, "ask_choice", None)
        if not callable(ask_choice):
            return 1.0, False
        choice = ask_choice(
            _t("Escala del plano en el PDF ({a0}):",
               a0=paper_format_label(page)),
            labels, labels[0])
        return _scale_from_choice(ctx, choice, labels), False
    from PySide6.QtWidgets import (QCheckBox, QDialog,
                                   QDialogButtonBox, QLabel,
                                   QListWidget, QVBoxLayout)
    dialog = QDialog(window)
    dialog.setWindowTitle(_t("Insertar PDF vectorial"))
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(_t(
        "Escala del plano en el PDF ({a0}):",
        a0=paper_format_label(page))))
    listing = QListWidget(dialog)
    listing.addItems(labels)
    listing.setCurrentRow(0)
    listing.itemDoubleClicked.connect(lambda _item: dialog.accept())
    layout.addWidget(listing)
    explode = QCheckBox(_t("Descomponer bloque"), dialog)
    explode.setToolTip(_t(
        "Marcada, lo importado entra como entidades sueltas en vez "
        "de como un bloque."))
    layout.addWidget(explode)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok
        | QDialogButtonBox.StandardButton.Cancel, dialog)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None, False
    item = listing.currentItem()
    choice = item.text() if item is not None else labels[0]
    return (_scale_from_choice(ctx, choice, labels),
            explode.isChecked())


def _ask_scanned(ctx):
    """True si quiere dejarlo como imagen de fondo (PDFATTACH)."""
    from PySide6.QtWidgets import QMessageBox
    answer = QMessageBox.question(
        _window(ctx), _t("Insertar PDF vectorial"),
        _t("Este PDF no tiene líneas ni textos que reconocer: parece "
           "escaneado. ¿Lo dejo como imagen de fondo para calcar "
           "encima?"))
    return answer == QMessageBox.StandardButton.Yes


class ImportPdfTool(Tool):
    """ARCHIMPORTPDF: PDF vectorial como bloque editable y escalable."""

    wants_selection = False

    def start(self):
        self.name = COMMAND_NAME
        self._stage = "insert"
        self._command = None
        self._first = None
        try:
            self._doc = _document(self.ctx)
            start_dir = Path(self._doc.path).parent \
                if getattr(self._doc, "path", None) else Path.home()
            path = _choose_pdf(self.ctx, start_dir)
            if path is None:
                self.ctx.finish()
                return
            pdf = open_pdf(path)
            page_index, page = 0, None
            if pdf.page_count() > 1:
                page_index, page = _choose_page(self.ctx, pdf)
                if page_index is None:
                    self.ctx.finish()
                    return
            self._page = page if page is not None else \
                read_pdf_page(pdf, page_index)
            self._path = path
            self._page_number = page_index + 1
        except (PdfError, OSError, ValueError) as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        except Exception as exc:  # noqa: BLE001 - diálogo no disponible
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.ctx.echo(paper_format_text(self._page))
        if not self._page.has_vectors:
            self._scanned()
            return
        self._insert_scale, self._explode = _choose_scale(
            self.ctx, self._page)
        if self._insert_scale is None:
            self.ctx.finish()
            return
        for warning in self._page.warnings:
            self.ctx.echo(_t("PDF: {a0}", a0=warning))
        if self._page.images:
            self.ctx.echo(_t(
                "PDF: {a0} imagen(es) no importadas; solo líneas, "
                "rellenos y textos.", a0=self._page.images))
        self.prompt("Specify insertion point for the imported PDF:")

    def _scanned(self):
        try:
            wants_image = _ask_scanned(self.ctx)
        except Exception:  # noqa: BLE001 - sin interfaz
            wants_image = False
        if wants_image:
            services = getattr(self.ctx, "services", None)
            start_tool = getattr(services, "start_tool", None)
            if callable(start_tool):
                self.ctx.finish()
                start_tool("PDFATTACH")
                return
            self.ctx.echo(_t(
                "Usa Insertar > PDF como imagen ráster (PDFATTACH) "
                "para dejarlo de fondo."))
        else:
            self.ctx.echo(_t(
                "Sin líneas ni textos que reconocer; no se ha "
                "insertado nada."))
        self.ctx.finish()

    def on_point(self, point):
        try:
            if self._stage == "insert":
                insertion = (float(point[0]), float(point[1]))
                name = block_name_for(self._doc.doc, self._path.stem,
                                      self._page_number)
                self._insertion = insertion
                self._command = ImportPdfCommand(
                    self._page, name, insertion=insertion,
                    scale=getattr(self, "_insert_scale", 1.0),
                    explode=getattr(self, "_explode", False))
                self.ctx.execute(self._command)
                counts = self._command.counts
                if self._command.explode:
                    self.ctx.echo(_t(
                        "PDF insertado descompuesto: {a0} líneas, "
                        "{a1} polilíneas, {a2} círculos, {a3} rellenos "
                        "y {a4} textos como entidades sueltas.",
                        a0=counts.get("lines", 0),
                        a1=counts.get("polylines", 0),
                        a2=counts.get("circles", 0),
                        a3=counts.get("hatches", 0),
                        a4=counts.get("texts", 0)))
                elif self._command.scale != 1.0:
                    self.ctx.echo(_t(
                        "PDF insertado como bloque {a0}: {a1} líneas, "
                        "{a2} polilíneas, {a3} círculos, {a4} rellenos "
                        "y {a5} textos, ya a 1:{a6:g} en metros reales.",
                        a0=name, a1=counts.get("lines", 0),
                        a2=counts.get("polylines", 0),
                        a3=counts.get("circles", 0),
                        a4=counts.get("hatches", 0),
                        a5=counts.get("texts", 0),
                        a6=self._command.scale))
                else:
                    self.ctx.echo(_t(
                        "PDF insertado como bloque {a0}: {a1} líneas, "
                        "{a2} polilíneas, {a3} círculos, {a4} rellenos y "
                        "{a5} textos, en metros de papel.",
                        a0=name, a1=counts.get("lines", 0),
                        a2=counts.get("polylines", 0),
                        a3=counts.get("circles", 0),
                        a4=counts.get("hatches", 0),
                        a5=counts.get("texts", 0)))
                if counts.get("background"):
                    self.ctx.echo(_t(
                        "Fondo de página omitido: no entra como trama."))
                self._stage = "scale"
                self.prompt(
                    "Scale the imported PDF [Reference/Factor] "
                    "(Enter to finish):")
            elif self._stage == "ref_first":
                self._first = (float(point[0]), float(point[1]))
                self._stage = "ref_second"
                self.prompt("Specify second reference point:")
            elif self._stage == "ref_second":
                second = (float(point[0]), float(point[1]))
                distance = math.dist(self._first, second)
                if distance <= 0:
                    raise ValueError(_t(
                        "Los dos puntos de referencia coinciden."))
                self._ref_distance = distance
                self._stage = "ref_value"
                self.prompt("Real distance between the points (m):")
        except (TypeError, ValueError, IndexError) as exc:
            _report(self.ctx, exc)
            if self._stage in ("ref_first", "ref_second", "ref_value"):
                self._stage = "scale"
                self.prompt(
                    "Scale the imported PDF [Reference/Factor] "
                    "(Enter to finish):")

    def on_option(self, text):
        option = self.option(text) if hasattr(self, "option") else ""
        token = (option or str(text)).strip().upper()
        try:
            if self._stage == "scale":
                if token in ("R", "REFERENCE", "REFERENCIA"):
                    self._stage = "ref_first"
                    self.prompt("Specify first reference point:")
                    return True
                if token in ("F", "FACTOR"):
                    self._stage = "factor"
                    self.prompt("Scale factor:")
                    return True
                return False
            if self._stage in ("ref_value", "factor"):
                value = float(str(text).replace(",", "."))
                if not math.isfinite(value) or value <= 0:
                    raise ValueError(_t("Escribe un número mayor que cero."))
                factor = value / self._ref_distance \
                    if self._stage == "ref_value" else value
                target = self._command.entities \
                    if self._command.explode else self._command.entity
                self.ctx.execute(ScaleInsertCommand(
                    target, factor,
                    base=getattr(self, "_insertion", (0.0, 0.0))))
                self.ctx.echo(_t(
                    "PDF escalado ×{a0:g}; ya está a escala en metros.",
                    a0=factor))
                self.ctx.finish()
                return True
        except (TypeError, ValueError) as exc:
            _report(self.ctx, exc)
            self._stage = "scale"
            self.prompt(
                "Scale the imported PDF [Reference/Factor] "
                "(Enter to finish):")
            return True
        return False

    def on_enter(self):
        self.ctx.finish()
