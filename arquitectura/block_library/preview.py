"""Lightweight Qt thumbnail render. Supports LINE, polylines, arcs, curves,
INSERT nesting, using ezdxf path flattening where possible. No matplotlib.
Unsupported elements are skipped in thumbnail but remain in the inserted DXF.
"""
from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QImage, QPainter, QPen
import math

MAX_VERTICES = 60000


class PreviewCancelled(Exception):
    pass


def _check_cancel(cancelled):
    if cancelled is not None and cancelled():
        raise PreviewCancelled()


def _paths(doc, cancelled=None):
    from ezdxf import path as epath
    from ezdxf.disassemble import recursive_decompose
    paths = []
    remaining = MAX_VERTICES
    for i, ent in enumerate(recursive_decompose(doc.modelspace())):
        _check_cancel(cancelled)
        if i >= 15000 or remaining <= 1:
            break
        if ent.dxftype() in ('TEXT', 'MTEXT', 'ATTRIB', 'ATTDEF'):
            continue
        try:
            p = epath.make_path(ent)
            pts = []
            for v in p.flattening(distance=0.25, segments=12):
                if len(pts) >= remaining:
                    break
                if len(pts) % 512 == 0:
                    _check_cancel(cancelled)
                x, y = float(v.x), float(v.y)
                if not (math.isfinite(x) and math.isfinite(y)):
                    pts = []
                    break
                pts.append((x, y))
            if len(pts) >= 2:
                paths.append(pts)
                remaining -= len(pts)
        except PreviewCancelled:
            raise
        except Exception:
            # Some entities (POINT, IMAGE, OLE, complex HATCH) cannot be drawn
            # by this thumbnail renderer; do not alter the actual DXF content.
            continue
    return paths


def render_file(filename, size=(256, 180), cancelled=None):
    import ezdxf
    w, h = size
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor('#ffffff'))
    _check_cancel(cancelled)
    doc = ezdxf.readfile(str(filename))
    _check_cancel(cancelled)
    paths = _paths(doc, cancelled)
    if not paths:
        return img
    minx = min(x for path in paths for x, y in path)
    miny = min(y for path in paths for x, y in path)
    maxx = max(x for path in paths for x, y in path)
    maxy = max(y for path in paths for x, y in path)
    scale = min((w-24)/max(maxx-minx, 0.001), (h-24)/max(maxy-miny, 0.001))
    painter = QPainter(img)
    try:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor('#24364b'), 1.3))
        for path in paths:
            _check_cancel(cancelled)
            for i, ((x1,y1),(x2,y2)) in enumerate(zip(path, path[1:])):
                if i % 512 == 0:
                    _check_cancel(cancelled)
                p1 = QPointF(w/2+(x1-(minx+maxx)/2)*scale,
                             h/2-(y1-(miny+maxy)/2)*scale)
                p2 = QPointF(w/2+(x2-(minx+maxx)/2)*scale,
                             h/2-(y2-(miny+maxy)/2)*scale)
                painter.drawLine(p1,p2)
    finally:
        painter.end()
    return img
