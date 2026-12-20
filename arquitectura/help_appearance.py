# SPDX-License-Identifier: GPL-3.0-or-later
"""Screen-only construction guide styling for the IngeCAD 0.8.0 viewport.

Never changes DXF attributes, geometry, snap/pick, plotting or cached source
scenes. A display-only copy masks the native guide vertices. A bounded,
view-clipped QPainter layer renders pixel-space strokes and is cached across
pointer-only redraws. Paper space, block editors and unsupported hosts keep
native rendering. Qt is imported lazily so the geometry is testable headless.
"""
from __future__ import annotations
from .textos import _t

from copy import copy
from dataclasses import dataclass
import logging
import math
from types import MethodType

from .helplines import (HELP_LAYER, is_help_layer, canonical_help_layer,
                        visible_help_layers, existing_help_layers, circle_geometry, is_help_entity)

LOG = logging.getLogger(__name__)
SETTING = "Arquitectura/lineas_ayuda/"
_PATTERNS = {"dash": (7.0, 4.0), "dot": (1.0, 4.0),
             "axis": (10.0, 4.0, 1.0, 4.0), "solid": (), "native": ()}
_MAX_CACHE_PIXELS = 16_000_000
_MIN_CACHE_LINES = 32
_GROUP_ACCENTS = {
    HELP_LAYER + " - ESTRUCTURA": ((54, 112, 134), (104, 190, 210)),
    HELP_LAYER + " - DISTRIBUCION": ((70, 116, 82), (135, 192, 147)),
    HELP_LAYER + " - FACHADAS": ((157, 104, 51), (224, 179, 110)),
    HELP_LAYER + " - REPLANTEO": ((123, 80, 148), (188, 147, 222)),
}


@dataclass(frozen=True)
class Appearance:
    pattern: str = "dash"
    color: str = "auto"
    opacity: int = 65
    width: float = 1.0
    highlight: bool = True

    @classmethod
    def from_settings(cls, settings):
        def read(key, default):
            return settings.value(SETTING + key, default)
        pattern = str(read("pattern", "dash"))
        color = str(read("color", "auto"))
        if pattern not in _PATTERNS:
            pattern = "dash"
        if color not in ("auto", "layer", "cyan", "gray", "pink", "violet"):
            color = "auto"
        try:
            opacity = min(100, max(20, int(read("opacity", 65))))
        except (ValueError, TypeError, OverflowError):
            opacity = 65
        try:
            width = float(read("width", 1.0))
            width = width if width in (1.0, 1.5, 2.0) else 1.0
        except (ValueError, TypeError, OverflowError):
            width = 1.0
        highlight = str(read("highlight", True)).lower() in ("true", "1", "yes")
        return cls(pattern, color, opacity, width, highlight)

    def save(self, settings):
        for name in ("pattern", "color", "opacity", "width", "highlight"):
            settings.setValue(SETTING + name, getattr(self, name))

    def rgb(self, light, native):
        # Distinct darker colors on white and lighter colors on dark canvas.
        palette = {
            "auto": ((66, 103, 128), (145, 176, 199)),
            "cyan": ((0, 108, 132), (91, 207, 220)),
            "gray": ((95, 95, 95), (181, 181, 181)),
            "pink": ((166, 52, 110), (244, 139, 188)),
            "violet": ((112, 75, 156), (193, 159, 235)),
        }
        if self.color == "layer":
            return native[:3]
        return palette.get(self.color, palette["auto"])[0 if light else 1]


@dataclass(frozen=True)
class Guide:
    handle: str
    anchor: tuple[float, float]
    direction: tuple[float, float]
    length: float | None  # None = infinite XLINE; LINE keeps its real ends
    rgba: tuple[int, int, int, int]
    layer: str = HELP_LAYER
    radius: float | None = None  # finite circular guide, in drawing units


def _guide(entity, rgba):
    if entity.dxftype() == "CIRCLE":
        try:
            center, radius = circle_geometry(entity)
        except (ValueError, TypeError, AttributeError):
            return None  # unsupported/invalid OCS stays native
        return Guide(entity.dxf.handle, center, (0.0, 0.0), None, rgba,
                     canonical_help_layer(entity.dxf.layer) or HELP_LAYER, radius)
    start = entity.dxf.start
    ax, ay = float(start.x), float(start.y)
    if entity.dxftype() == "XLINE":
        v = entity.dxf.unit_vector
        dx, dy = float(v.x), float(v.y)
        length = None
    elif entity.dxftype() == "LINE":
        end = entity.dxf.end
        dx, dy = float(end.x) - ax, float(end.y) - ay
        length = math.hypot(dx, dy)
    else:
        return None
    norm = math.hypot(dx, dy)
    if not all(math.isfinite(v) for v in (ax, ay, norm)) or norm <= 0.0:
        return None
    return Guide(entity.dxf.handle, (ax, ay), (dx / norm, dy / norm), length, rgba, canonical_help_layer(entity.dxf.layer) or HELP_LAYER)


def styled_scene(scene, document):
    """Return an isolated display scene and its top-level model guide list.

    Use the renderer's *visible* handle runs as authority, not a document
    query that could resurrect frozen/isolated/clipped entities. Only copy
    affected vertex arrays once per scene adoption; nothing is copied on
    cursor motion. Unrelated or unsupported primitives are never masked.
    """
    if scene is None or document is None or scene.paper is not None or scene.layout_name is not None:
        return scene, ()
    if getattr(document, "edit_block", None):
        return scene, ()
    names = ("lines", "thick", "points")
    # No help layer in this scene: don't even walk the handle map.
    if not any(is_help_layer(r.layer) for name in names
               for r in getattr(scene, name).ranges):
        return scene, ()
    db = document.doc.entitydb
    owner = document.doc.modelspace().block_record_handle
    guides, masks = [], {}
    for handle, runs in scene.handle_ranges.items():
        entity = db.get(handle)
        if (not is_help_entity(entity) or entity.dxf.get("owner") != owner):
            continue
        # All parts must be simple stroke primitives. If the host tessellates
        # a custom entity differently, leave it entirely native.
        if not runs or any(name not in names for name, _, _ in runs):
            continue
        rgba = None
        for name, first, count in runs:
            data = getattr(scene, name).data["rgba"][first:first + count]
            if len(data) and data[0, 3] != 0:
                rgba = tuple(int(v) for v in data[0])
                break
        if rgba is None:
            continue  # native surgical hide already removed it
        guide = _guide(entity, rgba)
        if guide is None:
            continue
        guides.append(guide)
        for name, first, count in runs:
            masks.setdefault(name, []).append((first, count))
    if not guides:
        return scene, ()
    display = copy(scene)
    for name, spans in masks.items():
        batch = copy(getattr(scene, name))
        batch.data = batch.data.copy()
        for first, count in spans:
            batch.data["rgba"][first:first + count, 3] = 0
        setattr(display, name, batch)
    handles = {g.handle for g in guides}
    # The native viewport extends XLINEs beyond the baked segment separately.
    # Masking just the vertices would leave solid ends at extreme zoom.
    display.construction = [c for c in scene.construction if c.handle not in handles]
    return display, tuple(guides)


def screen_segment(guide, view, width, height, margin=2.0):
    """Clip directly in logical pixels; no world-length dash tessellation."""
    if guide.radius is not None:
        return None
    ax, ay = view.world_to_screen(*guide.anchor)
    dx, dy = guide.direction[0], -guide.direction[1]
    if not all(math.isfinite(v) for v in (ax, ay, dx, dy, view.scale)) or view.scale <= 0:
        return None
    # Shift the origin along the line toward the screen centre. This avoids
    # huge endpoint subtraction for XLINEs anchored far along the guide.
    shift = (width / 2.0 - ax) * dx + (height / 2.0 - ay) * dy
    ax, ay = ax + shift * dx, ay + shift * dy
    if guide.length is None:
        lo, hi = -math.inf, math.inf
    else:
        lo, hi = -shift, guide.length * view.scale - shift
    for a, d, lower, upper in ((ax, dx, -margin, width + margin),
                                (ay, dy, -margin, height + margin)):
        if abs(d) <= 1e-15:
            if a < lower or a > upper:
                return None
            continue
        t0, t1 = sorted(((lower - a) / d, (upper - a) / d))
        lo, hi = max(lo, t0), min(hi, t1)
        if lo >= hi:
            return None
    if not math.isfinite(lo) or not math.isfinite(hi):
        return None
    return (ax + lo * dx, ay + lo * dy, ax + hi * dx, ay + hi * dy)


def screen_circle(center, radius, view, width, height, margin=4.0):
    """Project a finite circle and reject outlines missing the screen."""
    x, y = view.world_to_screen(*center)
    r = radius * view.scale
    if not all(math.isfinite(v) for v in (x, y, r)) or r <= 0.0:
        return None
    dx = max(-margin - x, 0.0, x - width - margin)
    dy = max(-margin - y, 0.0, y - height - margin)
    far = math.hypot(max(abs(x + margin), abs(x - width - margin)),
                     max(abs(y + margin), abs(y - height - margin)))
    if r < math.hypot(dx, dy) or r > far:
        return None
    return x, y, r


def circle_path(circle, width, height, margin=4.0):
    """Pixel-space path. Clip very large arcs before giving them to Qt.

    Qt's raster engine cannot reliably stroke arbitrarily large ellipses;
    visible arc intervals have bounded coordinates and sample counts.
    Normal circles use Qt's smooth closed ellipse and continuous dash phase.
    """
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPainterPath
    x, y, r = circle
    path = QPainterPath()
    if max(abs(x) + r, abs(y) + r) < 16000:
        path.addEllipse(QPointF(x, y), r, r)
        return path
    left, top, right, bottom = -margin, -margin, width + margin, height + margin
    angles = {0.0, math.tau}
    for edge in (left, right):
        q = (edge - x) / r
        if -1.0 <= q <= 1.0:
            a = math.acos(q)
            angles.update((a, math.tau - a))
    for edge in (top, bottom):
        q = (edge - y) / r
        if -1.0 <= q <= 1.0:
            a = math.asin(q)
            angles.update((a % math.tau, (math.pi - a) % math.tau))
    angles = sorted(angles)
    for a, b in zip(angles, angles[1:]):
        mid = (a + b) * 0.5
        mx, my = x + r * math.cos(mid), y + r * math.sin(mid)
        if not (left <= mx <= right and top <= my <= bottom):
            continue
        # Sagitta below roughly 0.25 px; the bounded count protects preview
        # against pathological imported geometry/zoom levels.
        n = max(1, min(1024, math.ceil((b - a) * math.sqrt(r / 2.0))))
        for i in range(n + 1):
            angle = a + (b - a) * i / n
            px = min(right, max(left, x + r * math.cos(angle)))
            py = min(bottom, max(top, y + r * math.sin(angle)))
            if i == 0:
                path.moveTo(px, py)
            else:
                path.lineTo(px, py)
    return path


def nearest_segment(segments, x, y, radius=6.0):
    """Nearest visible segment index, including finite end points."""
    best, limit = None, radius * radius
    for i, (ax, ay, bx, by) in enumerate(segments):
        dx, dy = bx - ax, by - ay
        ll = dx * dx + dy * dy
        if ll <= 0.0:
            continue
        t = min(1.0, max(0.0, ((x - ax) * dx + (y - ay) * dy) / ll))
        d2 = (x - ax - t * dx)**2 + (y - ay - t * dy)**2
        if d2 < limit:
            best, limit = i, d2
    return best


class _Display:
    def __init__(self, host, settings):
        self.host = host
        self.viewport = host.viewport
        self.settings = settings
        self.appearance = Appearance.from_settings(settings)
        self.base = self.overlay = ()
        self.key = None
        self.lines = []
        self.segments = []
        self.groups = {}
        self.circles = []
        self.circle_groups = {}
        self.pixmap = None
        self.failed = False

    def invalidate(self):
        self.key = None
        self.pixmap = None
        self.lines = []
        self.segments = []
        self.groups = {}
        self.circles = []
        self.circle_groups = {}

    def model(self):
        return (getattr(self.host, "_active_layout", "Model") == "Model"
                and not getattr(getattr(self.host, "document", None), "edit_block", None)
                and not getattr(self.viewport, "space_placement", None))

    def adopt(self, scene, slot):
        guides = ()
        if self.appearance.pattern != "native" and not self.failed and self.model():
            try:
                scene, guides = styled_scene(scene, self.host.document)
            except Exception:
                LOG.exception("Architecture guide styling: native scene fallback")
        setattr(self, slot, guides)
        self.invalidate()
        return scene

    def visible_layer(self):
        return bool(visible_help_layers(self.host.document).intersection(existing_help_layers(self.host.document)))

    def style(self):
        # On switching back to native a background regen may still be in
        # flight. Keep displaying the old masked guides until it arrives.
        return self.appearance if self.appearance.pattern != "native" else Appearance()

    def _pen(self, rgb, style, *, active=False, preview=False):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QPen
        width = max(style.width, 1.5) if active or preview else style.width
        alpha = 235 if active or preview else round(style.opacity * 255 / 100)
        pen = QPen(QColor(*rgb, alpha))
        pen.setWidthF(width)
        # The painter already works in logical screen pixels, with no CAD
        # world transform. A non-cosmetic pen also follows Qt device scaling.
        pen.setCosmetic(False)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        pattern = _PATTERNS[style.pattern]
        if pattern:
            # QPen's pattern is in units of pen width, not pixels.
            pen.setDashPattern([x / width for x in pattern])
        return pen

    def _draw_groups(self, painter, style):
        painter.save()
        try:
            for rgb, lines in self.groups.items():
                painter.setPen(self._pen(rgb, style))
                painter.drawLines(lines)
            for rgb, paths in self.circle_groups.items():
                painter.setPen(self._pen(rgb, style))
                for path in paths:
                    painter.drawPath(path)
        finally:
            painter.restore()

    def _rebuild(self, key, width, height, dpr, light, style, visible=None):
        from PySide6.QtCore import QLineF, Qt
        from PySide6.QtGui import QPainter, QPixmap
        self.invalidate()
        if visible is None:
            visible = visible_help_layers(self.host.document)
        hidden = getattr(self.viewport, "_hidden_rgba", {})
        guides = {g.handle: g for g in self.base if g.handle not in hidden}
        guides.update((g.handle, g) for g in self.overlay)
        for guide in guides.values():
            if guide.layer not in visible:
                continue
            rgb = style.rgb(light, guide.rgba)
            if style.color == "auto":
                # Preserve General's validated blue-gray appearance; use
                # subdued, background-adapted accents for the new groups.
                if guide.layer in _GROUP_ACCENTS:
                    rgb = _GROUP_ACCENTS[guide.layer][0 if light else 1]
            if guide.radius is not None:
                circle = screen_circle(guide.anchor, guide.radius, self.viewport.view, width, height)
                if circle is None:
                    continue
                path = circle_path(circle, width, height)
                if not path.isEmpty():
                    self.circles.append((circle, path))
                    self.circle_groups.setdefault(rgb, []).append(path)
            else:
                segment = screen_segment(guide, self.viewport.view, width, height)
                if segment is None:
                    continue
                line = QLineF(*segment)
                self.segments.append(segment)
                self.lines.append(line)
                self.groups.setdefault(rgb, []).append(line)
        pw, ph = math.ceil(width * dpr), math.ceil(height * dpr)
        # A few guides are cheaper to draw in a single batch than to blend
        # a full-screen pixmap. Only dense views need a raster cache.
        if len(self.lines) + len(self.circles) >= _MIN_CACHE_LINES and 0 < pw * ph <= _MAX_CACHE_PIXELS:
            pixmap = QPixmap(pw, ph)
            if not pixmap.isNull():
                pixmap.setDevicePixelRatio(dpr)
                pixmap.fill(Qt.GlobalColor.transparent)
                painter = QPainter(pixmap)
                if painter.isActive():
                    try:
                        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                        self._draw_groups(painter, style)
                    finally:
                        painter.end()
                    self.pixmap = pixmap
        self.key = key

    def paint(self, painter):
        if not (self.base or self.overlay) or not self.model():
            return
        viewport = self.viewport
        view = viewport.view
        width, height = viewport.width(), viewport.height()
        if width <= 0 or height <= 0:
            return
        dpr = viewport.devicePixelRatioF()
        light = viewport._light_background()
        style = self.style()
        visible = visible_help_layers(self.host.document).intersection(existing_help_layers(self.host.document))
        if not visible:
            return
        key = (view.cx, view.cy, view.scale, view.width, view.height,
               width, height, dpr, light, style, visible)
        if self.key != key:
            self._rebuild(key, width, height, dpr, light, style, visible)
        if self.pixmap is not None:
            painter.drawPixmap(0, 0, self.pixmap)
        else:
            self._draw_groups(painter, style)
        cursor = getattr(viewport, "_cursor", None)
        delegate = getattr(viewport, "tool_delegate", None)
        from .help_controls import help_snap_effective
        from .tools_helplines import HelpEraseOneTool
        if (style.highlight and help_snap_effective(self.host.document)
                and not isinstance(getattr(delegate, "tool", None), HelpEraseOneTool)
                and cursor is not None and delegate is not None
                and delegate.active() and not getattr(viewport, "_panning", False)):
            x, y = cursor.x(), cursor.y()
            index = nearest_segment(self.segments, x, y)
            limit = 6.0
            if index is not None:
                ax, ay, bx, by = self.segments[index]
                dx, dy = bx - ax, by - ay
                t = min(1.0, max(0.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
                limit = math.hypot(x - ax - t * dx, y - ay - t * dy)
            chosen = None
            for (cx, cy, r), path in self.circles:
                distance = abs(math.hypot(x - cx, y - cy) - r)
                if distance < limit:
                    chosen, limit = path, distance
            if index is not None or chosen is not None:
                painter.save()
                try:
                    painter.setPen(self._pen((0, 123, 151) if light else (80, 223, 235),
                                             style, active=True))
                    if chosen is not None:
                        painter.drawPath(chosen)
                    else:
                        painter.drawLine(self.lines[index])
                finally:
                    painter.restore()

    def fail_native(self):
        if self.failed:
            return
        self.failed = True
        # Keep a way out of a Qt/host incompatibility. No exception may escape
        # the CAD paint callback. Request a native rebuild after painting.
        from PySide6.QtCore import QTimer
        from dataclasses import replace
        self.appearance = replace(self.appearance, pattern="native")
        self.appearance.save(self.settings)
        self.invalidate()
        QTimer.singleShot(0, self.host.regen_in_memory)

    def apply(self, appearance):
        was_native = self.appearance.pattern == "native" or self.failed
        self.appearance = appearance
        self.failed = False
        appearance.save(self.settings)
        self.invalidate()
        if was_native != (appearance.pattern == "native"):
            self.host.regen_in_memory()
        self.viewport.update()


def install_help_appearance(host):
    """Install on this window only, not globally in the renderer or DXF API."""
    viewport = getattr(host, "viewport", None)
    if viewport is None:
        return None
    previous = getattr(viewport, "_arq_help_display", None)
    if previous is not None:
        return previous
    required = ("set_scene", "set_overlay_scene", "hide_handles", "unhide_handles",
                "_draw_ucs_icon", "_draw_tool_overlay", "_light_background")
    if not all(callable(getattr(viewport, name, None)) for name in required):
        return None
    from PySide6.QtCore import QSettings
    state = _Display(host, QSettings())
    old = {name: getattr(viewport, name) for name in required}

    def set_scene(self, scene):
        return old["set_scene"](state.adopt(scene, "base"))

    def set_overlay(self, scene):
        return old["set_overlay_scene"](state.adopt(scene, "overlay"))

    def hide(self, handles):
        result = old["hide_handles"](handles)
        state.invalidate()
        return result

    def unhide(self, handles):
        result = old["unhide_handles"](handles)
        state.invalidate()
        return result

    def draw_ucs(self, painter):
        if not state.failed:
            try:
                state.paint(painter)
            except Exception:
                LOG.exception("Architecture guide paint failed; reverting to native")
                try:
                    state.fail_native()
                except Exception:
                    LOG.exception("Architecture guide native recovery failed")
        return old["_draw_ucs_icon"](painter)

    def draw_tool_overlay(self, painter, overlay, preview_pen):
        from .tools_helplines import _HelpBaseTool, HelpEraseOneTool
        tool = getattr(getattr(self, "tool_delegate", None), "tool", None)
        if (isinstance(tool, _HelpBaseTool) and state.model()
                and state.appearance.pattern != "native" and not state.failed):
            try:
                light = self._light_background()
                rgb = ((185, 43, 43) if light else (255, 105, 95)) if isinstance(tool, HelpEraseOneTool) else (
                    (0, 123, 151) if light else (80, 223, 235))
                preview_pen = state._pen(rgb, state.style(), preview=True)
            except Exception:
                LOG.exception("Architecture guide preview style failed")
        # Draw a continuous circular path in the same pen as the straight
        # guide preview. Retain the native segment fallback for other hosts.
        if isinstance(tool, _HelpBaseTool) and isinstance(overlay, dict) and overlay.get("help_circle") and state.model():
            try:
                center, radius = overlay["help_circle"]
                width, height = self.width(), self.height()
                circle = screen_circle(center, radius, self.view, width, height)
                if circle is not None:
                    painter.save()
                    try:
                        painter.setPen(preview_pen)
                        painter.drawPath(circle_path(circle, width, height))
                    finally:
                        painter.restore()
                overlay = dict(overlay, preview=overlay.get("help_circle_radial", ()))
            except Exception:
                LOG.exception("Architecture guide circle preview: native fallback")
        # All other roles, snap markers and non-guide tools keep native pens.
        return old["_draw_tool_overlay"](painter, overlay, preview_pen)

    hooks = {"set_scene": set_scene, "set_overlay_scene": set_overlay,
             "hide_handles": hide, "unhide_handles": unhide,
             "_draw_ucs_icon": draw_ucs, "_draw_tool_overlay": draw_tool_overlay}
    installed = []
    try:
        for name, function in hooks.items():
            setattr(viewport, name, MethodType(function, viewport))
            installed.append(name)
        viewport._arq_help_display = state
    except Exception:
        for name in installed:
            setattr(viewport, name, old[name])
        LOG.exception("Architecture guide appearance hooks unavailable")
        return None
    # Opening an existing file adopts its scene before the plugin's open hook.
    # Re-adopt only a fresh, unhidden scene, preserving native history state.
    scene = getattr(viewport, "_scene", None)
    if scene is not None and not getattr(viewport, "_hidden_rgba", {}):
        viewport.set_scene(scene)
    overlay = getattr(viewport, "_overlay_scene", None)
    if overlay is not None:
        viewport.set_overlay_scene(overlay)
    return state


def help_appearance_command(ctx, *args):
    """Arquitectura > Lineas de ayuda > Apariencia; global local preference."""
    from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                                   QFormLayout, QLabel, QPushButton, QSpinBox,
                                   QVBoxLayout)
    state = install_help_appearance(ctx.host)
    if state is None:
        ctx.echo(_t("Apariencia de guias: visor no compatible; se mantiene el modo nativo."))
        return
    dlg = QDialog(ctx.host)
    dlg.setWindowTitle(_t("Apariencia de las líneas de ayuda"))
    layout = QVBoxLayout(dlg)
    info = QLabel(_t("Solo pantalla, en la pestaña Modelo. No cambia el DXF, las referencias ni la impresión."))
    info.setWordWrap(True)
    layout.addWidget(info)
    form = QFormLayout()
    layout.addLayout(form)

    def combo(label, choices, current):
        box = QComboBox(dlg)
        for title, value in choices:
            box.addItem(title, value)
        box.setCurrentIndex(max(0, box.findData(current)))
        form.addRow(_t(label), box)
        return box

    s = state.appearance
    pattern = combo("Trazo", [("Discontinuo", "dash"), ("Continuo", "solid"),
                               ("Punteado", "dot"), ("Trazo y punto", "axis"),
                               ("Nativo de IngeCAD (DXF)", "native")], s.pattern)
    color = combo("Color", [("Automático (color por grupo)", "auto"), ("Color de la entidad/capa", "layer"),
                             ("Cian", "cyan"), ("Gris", "gray"), ("Rosa", "pink"),
                             ("Violeta", "violet")], s.color)
    opacity = QSpinBox(dlg)
    opacity.setRange(20, 100)
    opacity.setSingleStep(5)
    opacity.setSuffix(" %")
    opacity.setValue(s.opacity)
    form.addRow(_t("Intensidad"), opacity)
    width = combo("Grosor en pantalla", [("1 px", 1.0), ("1,5 px", 1.5), ("2 px", 2.0)], s.width)
    highlight = QCheckBox(_t("Resaltar la guía cercana durante un comando"), dlg)
    highlight.setChecked(s.highlight)
    form.addRow(highlight)
    hint = QLabel(_t("El resaltado indica proximidad, no confirma una referencia geométrica. "
                  "El modo nativo restaura el aspecto original y puede solicitar una regeneración."))
    hint.setWordWrap(True)
    layout.addWidget(hint)
    reset = QPushButton(_t("Restaurar aspecto recomendado"), dlg)
    layout.addWidget(reset)

    def enable_fields():
        custom = pattern.currentData() != "native"
        for widget in (color, opacity, width, highlight):
            widget.setEnabled(custom)

    def defaults():
        default = Appearance()
        for widget, value in ((pattern, default.pattern), (color, default.color), (width, default.width)):
            widget.setCurrentIndex(widget.findData(value))
        opacity.setValue(default.opacity)
        highlight.setChecked(default.highlight)
        enable_fields()

    pattern.currentIndexChanged.connect(lambda _index: enable_fields())
    reset.clicked.connect(defaults)
    enable_fields()
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=dlg)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    layout.addWidget(buttons)
    if dlg.exec() == QDialog.DialogCode.Accepted:
        state.apply(Appearance(pattern.currentData(), color.currentData(), opacity.value(),
                               float(width.currentData()), highlight.isChecked()))
        ctx.echo(_t("Apariencia de las líneas de ayuda actualizada."))


def help_native_appearance_command(ctx, *args):
    from dataclasses import replace
    state = install_help_appearance(ctx.host)
    if state is not None:
        state.apply(replace(state.appearance, pattern="native"))
    ctx.echo(_t("Líneas de ayuda: modo nativo de IngeCAD."))
