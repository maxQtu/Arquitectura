# SPDX-License-Identifier: GPL-3.0-or-later
"""Named model-space sheet frames and a shared-scene vector PDF export."""
from ..textos import _t
from dataclasses import dataclass, replace
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from ezdxf import bbox

from ..roomdetect import _visible

FRAME_LAYER = 'ARQ-FORMATO'
PAPER_MM = {
    'FOR_A0': (1189, 841),
    'FOR_A1': (841, 594),
    'FOR_A1A': (841 - 210, 594),
    'FOR_A1B': (841 + 210, 594),
    'FOR_A2': (594, 420),
    'FOR_A3': (420, 297),
    'FOR_A4': (297, 210),
}
NON_BOUNDARY = {'TEXT', 'MTEXT', 'ATTDEF', 'ATTRIB', 'POINT', 'XLINE', 'RAY'}
LIBRARY_FORMAT = re.compile(r'BLIB_(FOR_A[0-4][AB]?)_[0-9A-F]{10}')


@dataclass(frozen=True)
class Frame:
    name: str
    handle: str
    paper_mm: tuple
    # Rectangle in drawing coordinates rotated by -angle around the origin.
    rect: tuple
    bounds: tuple
    angle: float

    @property
    def size(self):
        x,y,X,Y = self.rect
        return X-x,Y-y

    @property
    def fit_mm_per_unit(self):
        return min(paper/drawn for paper,drawn in zip(self.paper_mm,self.size))


def _frame(insert, format_name, box, handle):
    paper = PAPER_MM[format_name]
    a,b = box.extmin,box.extmax
    coords = tuple(insert.matrix44().transform(p)
                   for p in ((a.x,a.y,a.z),(b.x,a.y,a.z),(b.x,b.y,a.z),(a.x,b.y,a.z)))
    if not all(math.isfinite(v) for p in coords for v in p):
        raise ValueError('coordenadas no válidas')
    u,v = coords[1]-coords[0],coords[3]-coords[0]
    if min(u.magnitude,v.magnitude)<=0 or max(abs(u.z)/u.magnitude,abs(v.z)/v.magnitude)>1e-8:
        raise ValueError('el marco debe estar en el plano XY')
    if a.z!=b.z and abs(insert.dxf.extrusion.z)<1.-1e-8:
        raise ValueError('el marco debe estar en el plano XY')
    angle = math.atan2(u.y,u.x)
    # Keep portrait/landscape as laid out in the drawing and straighten
    # sheets that were placed at a non-orthogonal angle.
    angle -= round(angle/(math.pi/2))*(math.pi/2)
    if abs(angle)<1e-10:
        angle = 0.
    c,s = math.cos(angle),math.sin(angle)
    x,y = zip(*((p.x*c+p.y*s,-p.x*s+p.y*c) for p in coords))
    rect = (min(x),min(y),max(x),max(y))
    if rect[2]-rect[0]<rect[3]-rect[1]:
        paper = paper[::-1]
    bounds = (min(p.x for p in coords),min(p.y for p in coords),
              max(p.x for p in coords),max(p.y for p in coords))
    return Frame(format_name,handle,paper,rect,bounds,angle)


def find_frames(document):
    """Recognize visible format INSERTs; ignore annotation outside the sheet."""
    drawing = document.doc
    frames = []
    issues = []
    extents = {}
    for insert in drawing.modelspace().query('INSERT'):
        name = insert.dxf.name.upper()
        library = LIBRARY_FORMAT.fullmatch(name)
        format_name = library[1] if library else name
        # Library INSERTs use the current layer. The imported block name
        # identifies the format even when the reference itself is on layer 0.
        if (format_name not in PAPER_MM or (library is None and insert.dxf.layer.upper()!=FRAME_LAYER)
                or not _visible(drawing,insert)):
            continue
        handle = str(insert.dxf.handle)
        try:
            if name not in extents:
                block = drawing.blocks.get(insert.dxf.name)
                extents[name] = bbox.extents(e for e in block or () if e.dxftype() not in NON_BOUNDARY)
            box = extents[name]
            if not box.has_data or box.size.x<=0. or box.size.y<=0.:
                raise ValueError('el bloque no contiene un marco con ancho y alto')
            copies = insert.multi_insert() if insert.mcount>1 else (insert,)
            for i,copy in enumerate(copies,1):
                key = f'{handle}.{i}' if insert.mcount>1 else handle
                frames.append(_frame(copy,format_name,box,key))
        except (ValueError,TypeError,ArithmeticError) as exc:
            issues.append(f'{name} [{handle}]: {exc}')
    frames.sort(key=lambda f:(-f.bounds[3],f.bounds[0],f.handle))
    # Group nearly aligned top edges into rows before ordering left to right.
    ordered = []
    row = []
    tolerance = .025*min((f.bounds[3]-f.bounds[1] for f in frames),default=0.)
    for frame in frames:
        if row and row[0].bounds[3]-frame.bounds[3]>tolerance:
            ordered.extend(sorted(row,key=lambda f:f.bounds[0]))
            row = []
        row.append(frame)
    ordered.extend(sorted(row,key=lambda f:f.bounds[0]))
    return tuple(ordered),tuple(issues)


def shift_scene(scene, ox, oy):
    """Bake a drawing-origin shift into every scene item's geometry.

    UTM coordinates (~500000, ~4200000) survive double precision, but the
    Qt PDF engine writes the painter matrix with limited digits: the huge
    translation that cancels the UTM offset loses sub-millimetre detail
    and lines/text/blocks plot twisted (grid spacing jittered by ~1 pt).
    Shifting the geometry itself to a local origin keeps every matrix
    small, so the PDF stays exact.
    """
    if not ox and not oy:
        return
    try:
        from PySide6.QtWidgets import QGraphicsScene
        scene.setItemIndexMethod(QGraphicsScene.ItemIndexMethod.NoIndex)
    except Exception:
        pass
    items = list(scene.items())
    # Keep the Python wrappers alive: several backend items are Python
    # subclasses and vanish with their wrapper if nothing references them.
    scene._arquitectura_items = items
    for item in items:
        if item.parentItem() is not None:
            continue
        location = getattr(item, 'location', None)
        if location is not None and hasattr(item, 'setPen'):
            try:
                item.location = location.__class__(location.x()-ox, location.y()-oy)
                item.prepareGeometryChange()
                continue
            except Exception:
                pass
        shifted = False
        for getter, setter in (('path','setPath'), ('line','setLine'),
                               ('rect','setRect'), ('polygon','setPolygon')):
            if hasattr(item, getter) and hasattr(item, setter):
                try:
                    item.prepareGeometryChange()
                    getattr(item, setter)(getattr(item, getter)().translated(-ox, -oy))
                    shifted = True
                    break
                except Exception:
                    pass
        if not shifted and not item.childItems():
            pos = item.pos()
            item.setPos(pos.x()-ox, pos.y()-oy)
    # The BSP index cached the UTM bounding rects; without this the
    # shifted items vanish from render queries.
    scene.invalidate()


def _shifted_frame(frame, ox, oy):
    c, s = math.cos(frame.angle), math.sin(frame.angle)
    rx, ry = ox*c+oy*s, -ox*s+oy*c
    x, y, X, Y = frame.rect
    a, b, A, B = frame.bounds
    return replace(frame, rect=(x-rx, y-ry, X-rx, Y-ry),
                   bounds=(a-ox, b-oy, A-ox, B-oy))


def plot_model_area(document, printer, area, mm_per_unit, *, ctb='', lineweights=True):
    """Imprimir+ model-space plot with the scene shifted to a local origin.

    Same contract as core pdf_out.plot for model space, but UTM drawings
    keep full precision (see shift_scene).
    """
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QPainter
    from formats import pdf_out

    from .dialog import _ensure_plot_backend_compat
    _ensure_plot_backend_compat()
    scene = pdf_out.build_graphics_scene(document, 'model', ctb)
    if area is None:
        r = pdf_out.scene_extents(scene)
        area = (r.left(), r.top(), r.right(), r.bottom())
    x0, y0, x1, y1 = area
    aw, ah = max(x1-x0, 1e-9), max(y1-y0, 1e-9)
    ox, oy = (x0+x1)/2, (y0+y1)/2
    shift_scene(scene, ox, oy)
    page = printer.pageRect(printer.Unit.DevicePixel)
    px_per_mm = printer.resolution()/25.4
    if mm_per_unit is None:
        px_per_unit = min(page.width()/aw, page.height()/ah)
    else:
        px_per_unit = mm_per_unit*px_per_mm
    pdf_out._use_physical_pens(scene, px_per_unit/px_per_mm, lineweights)
    painter = QPainter(printer)
    try:
        painter.translate(page.x()+page.width()/2, page.y()+page.height()/2)
        painter.scale(px_per_unit, -px_per_unit)
        target = QRectF(-aw/2, -ah/2, aw, ah)
        painter.setClipRect(target, Qt.ClipOperation.IntersectClip)
        scene.render(painter, target, target)
    finally:
        painter.end()


def _plot_page(scene,painter,printer,frame,mm_per_unit):
    from PySide6.QtCore import QRectF, Qt

    x,y,X,Y = frame.rect
    page = printer.pageRect(printer.Unit.DevicePixel)
    scale = mm_per_unit*printer.resolution()/25.4
    a,b,A,B = frame.bounds
    source = QRectF(a,b,A-a,B-b)

    painter.save()
    try:
        # The render backend's geometry is y-up. Work in sheet coordinates
        # first so the clip is the actual frame even for rotated blocks.
        painter.translate(page.x()+page.width()/2,page.y()+page.height()/2)
        painter.scale(scale,-scale)
        painter.translate(-(x+X)/2,-(y+Y)/2)
        painter.setClipRect(QRectF(x,y,X-x,Y-y),Qt.ClipOperation.IntersectClip)
        painter.rotate(-math.degrees(frame.angle))
        scene.render(painter,source,source)
    finally:
        painter.restore()


def publish_frames(document, pages, path, *, ctb='', lineweights=True, dpi=1200):
    """Write all frames to one PDF, preserving each page's paper and scale."""
    from PySide6.QtCore import QSizeF, Qt
    from PySide6.QtGui import QPageSize, QPainter
    from formats import pdf_out

    from .dialog import _ensure_plot_backend_compat
    from .xref_ctb import install_xref_ctb_patch

    pages = tuple(pages)
    if not pages:
        raise ValueError('Marca al menos un formato para publicar.')
    for frame,scale in pages:
        if not math.isfinite(scale) or scale<=0. or scale>frame.fit_mm_per_unit*(1.+1e-9):
            raise ValueError(_t('La escala de {a0} [{a1}] desborda el papel.', a0=frame.name, a1=frame.handle))

    _ensure_plot_backend_compat()
    restore_xref = install_xref_ctb_patch(document,ctb)
    try:
        # Lowercase asks the native backend for the explicit Model layout,
        # even when the file was saved with a paper-space tab active.
        scene = pdf_out.build_graphics_scene(document,'model',ctb)
    finally:
        restore_xref()

    ox,oy = ((pages[0][0].bounds[0]+pages[0][0].bounds[2])/2,
              (pages[0][0].bounds[1]+pages[0][0].bounds[3])/2)
    shift_scene(scene,ox,oy)
    pages = tuple((_shifted_frame(frame,ox,oy),scale) for frame,scale in pages)
    pdf_out._use_physical_pens(scene,1.,lineweights)
    pens = tuple((item,item.pen().widthF()) for item in scene.items()
                 if hasattr(item,'pen') and item.pen().style()!=Qt.PenStyle.NoPen)
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent,suffix='.pdf',delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        printer = pdf_out.make_pdf_printer_mm(str(temporary),*pages[0][0].paper_mm)
        printer.setResolution(dpi)
        painter = QPainter()
        if not painter.begin(printer):
            raise OSError('No se pudo iniciar la impresión PDF.')
        previous_scale = 1.
        try:
            for i,(frame,scale) in enumerate(pages):
                if i:
                    size = QPageSize(QSizeF(*frame.paper_mm),QPageSize.Unit.Millimeter)
                    if not printer.setPageSize(size) or not printer.newPage():
                        raise OSError(_t('No se pudo iniciar la hoja {a0}.', a0=i + 1))
                if scale!=previous_scale:
                    for item,width in pens:
                        pen = item.pen()
                        pen.setWidthF(width/scale)
                        item.setPen(pen)
                    previous_scale = scale
                _plot_page(scene,painter,printer,frame,scale)
        finally:
            finalized = painter.end()
        if not finalized or temporary.stat().st_size==0:
            raise OSError('El motor de impresión no finalizó el PDF.')
        printer = None
        os.replace(temporary,path)
    finally:
        printer = None
        temporary.unlink(missing_ok=True)
    return len(pages)
