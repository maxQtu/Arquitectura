# SPDX-License-Identifier: GPL-3.0-or-later
"""Associated room totals and numbered native-polyline coordinate listings.

The sources stay ordinary CAD entities. A separate XDATA application records
self/source handles so copying a label alone cannot attach it to the original
geometry. Exact native COPY groups can rebind complete source/annotation copies.
All refresh planning is read-only; the observer applies derived changes atomically.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import math
import uuid

from ezdxf.entities import MText, Point, Circle, Line
from ezdxf.lldxf.tagwriter import TagCollector

from core.commands import Command
from . import actions, roomassoc
from .geometry import point2, positive


APPID = "INGECAD_ARQ_QUANTITIES"
_TABLE_TYPES = ("room-sum", "vertices-table", "room-table", "room-summary")
_SURFACE_TYPES = ("room-table", "room-summary")
_DETAIL_TYPES = ("vertex-number", "vertex-point", "vertex-mark", "room-table-frame")
_SURFACE_SPACING = 1.2
_MAX_VERTICES = 1000


def quantity_data(entity):
    if entity is None or not getattr(entity, "is_alive", False):
        return None
    try:
        if not entity.has_xdata(APPID):
            return None
        raw = "".join(tag.value for tag in entity.get_xdata(APPID) if tag.code == 1000)
        if len(raw) > 8192:
            return None
        data = json.loads(raw)
        if (isinstance(data, dict) and data.get("schema") == 1
                and data.get("type") in (*_TABLE_TYPES, *_DETAIL_TYPES)):
            return data
    except Exception:
        pass
    return None


def _tags(entity):
    try:
        return tuple((tag.code, tag.value) for tag in entity.get_xdata(APPID))
    except Exception:
        return ()


def _refs(tags):
    return tuple(str(value) for code, value in tags if code == 1005)


def _make_tags(data, refs):
    return tuple(actions._tags(data) + [(1005, handle) for handle in refs])


def _on_model(document, entity):
    return bool(entity is not None and getattr(entity, "is_alive", False)
                and entity.doc is document.doc
                and entity.dxf.get("owner") == document.doc.modelspace().block_record_handle)


def _locked(document, entity=None):
    layer = entity.dxf.get("layer", "0") if entity is not None else actions.LAYERS["label"][0]
    return layer in document.doc.layers and document.doc.layers.get(layer).is_locked()


def _get(document, handle):
    entity = document.doc.entitydb.get(handle)
    return entity if _on_model(document, entity) else None


def room_source(document, entity):
    """Resolve a selected room outline or its uniquely associated label."""
    if not _on_model(document, entity):
        raise ValueError("Select an Architecture room boundary or its associated area label.")
    data = actions._data(entity) or {}
    if data.get("type") == "room-label":
        reference = roomassoc._reference(roomassoc._tags(entity))
        boundary = _get(document, reference) if reference else None
        boundary_data = actions._data(boundary) if boundary is not None else None
        if not boundary_data or boundary_data.get("type") != "room":
            raise ValueError("The selected room label has no valid boundary association.")
        if data.get("associative") or data.get("room_id") or boundary_data.get("room_id"):
            if (data.get("room_id") != boundary_data.get("room_id")
                    or roomassoc._reference(roomassoc._tags(boundary)) != entity.dxf.handle):
                raise ValueError("The selected room label has no valid boundary association.")
        entity, data = boundary, boundary_data
    if data.get("type") != "room":
        raise ValueError("Select an Architecture room boundary or its associated area label.")
    roomassoc._measure(entity, data)
    return entity


def selected_rooms(document, entities):
    """Deduplicate outlines and labels before adding exact (unrounded) areas."""
    sources = {}
    for entity in entities:
        data = actions._data(entity) if _on_model(document, entity) else None
        if data and data.get("type") in ("room", "room-label"):
            source = room_source(document, entity)
            sources.setdefault(source.dxf.handle, source)
    if not sources:
        raise ValueError("Select one or more Architecture room boundaries or their area labels.")
    return tuple(sources.values())


def _sum_area(document, sources, *, gross=False):
    areas = []
    for source in sources:
        if not _on_model(document, source):
            raise ValueError("A selected room boundary is missing.")
        data = actions._data(source) or {}
        if data.get("type") != "room":
            raise ValueError("A selected source is no longer an Architecture room boundary.")
        areas.append(roomassoc._measure(source, data, gross=gross))
    try:
        total = math.fsum(areas)
    except OverflowError as exc:
        raise ValueError("The total room area exceeds the supported numeric range.") from exc
    if not math.isfinite(total):
        raise ValueError("The total room area exceeds the supported numeric range.")
    return total



def room_table_name(document, source, fallback="Estancia", checks=None):
    """Read the live name of the reciprocal label, not its rounded area row."""
    from ezdxf.tools.text import plain_mtext
    data = actions._data(source) or {}
    label = _get(document, roomassoc._reference(roomassoc._tags(source))) if source is not None else None
    if label is not None and label.dxftype() == "MTEXT":
        try:
            label_data = actions._data(label) or {}
            if (data.get("type") == "room" and label_data.get("type") == "room-label"
                    and roomassoc._reference(roomassoc._tags(label)) == source.dxf.handle
                    and (not (data.get("room_id") or label_data.get("room_id"))
                         or data.get("room_id") == label_data.get("room_id"))):
                if checks is not None:
                    checks[label.dxf.handle] = label
                prefix = roomassoc._name_prefix(label, data.get("label", fallback))
                name = " ".join(plain_mtext(prefix).split())
                if name:
                    return name
        except (ValueError, TypeError, AttributeError, ArithmeticError):
            pass
    return " ".join(str(data.get("label") or fallback).split()) or fallback


def _surface_number(value):
    return "—" if value is None else f"{value:.2f}".replace(".", ",") + " m²"


def _surface_text_width(document, table=None):
    """Measure in nominal text heights, with a safe fallback for missing fonts."""
    factor = 1.0
    try:
        from ezdxf.fonts import fonts
        entity = table if table is not None else MText.new(dxfattribs={"style": "Standard"})
        style = document.doc.styles.get(entity.dxf.style)
        factor = positive(style.dxf.width, "Text width factor")
        face = fonts.get_entity_font_face(entity, document.doc)
        font = fonts.make_font(fonts.find_font_file_name(face), 1.0, factor)
    except Exception:
        font = None

    def measure(value):
        if not value:
            return 0.0
        # Keep the previous minimum column widths for ordinary CAD fonts,
        # but accommodate wider glyphs, substituted fonts and style widths.
        minimum = len(value) * max(1.0, factor)
        if font is not None:
            try:
                actual = font.text_width(value)
                if math.isfinite(actual) and actual > 0:
                    return max(minimum, actual * 1.15 + .5)
            except Exception:
                pass
        return minimum * 1.4
    return measure


def _surface_cell(value):
    # A right tab in MTEXT aligns the next *word*, not the whole cell.
    # DXF \~ makes the number and unit one rigid, non-wrapping group.
    return actions._literal_mtext(value).replace(" ", r"\~")


def _surface_group(value):
    if not isinstance(value, str) or any(ord(c) < 32 for c in value) or len(value.strip()) > 60:
        raise ValueError("El nombre del grupo debe tener hasta 60 caracteres en una sola línea.")
    return value.strip()


def _surface_total(values):
    values = tuple(values)
    if values and all(value is not None for value in values):
        try:
            total = math.fsum(values)
            if math.isfinite(total):
                return total
        except OverflowError:
            pass
    return None


def _group_surface_rows(header, details, groups, subtotal, *, order=None, divide_groups=False):
    grouped = {}
    for index in order if order is not None else range(len(groups)):
        name = groups[index]
        grouped.setdefault(name or "Sin grupo", []).append(index)
    rows, separators = [header], []
    for name,indices in grouped.items():
        if divide_groups and len(rows) > 1:
            separators.append(len(rows))
        rows.append((name,) + ("",) * (len(header)-1))
        rows.extend(details[index] for index in indices if details[index] is not None)
        separators.append(len(rows))
        rows.append(subtotal("Subtotal " + name, indices))
    return rows, separators


def room_table_groups(data, count):
    groups = [""] * count
    for name,indices in data.get("room_groups", {}).items():
        name = _surface_group(name)
        for index in indices:
            if type(index) is not int or not 0 <= index < count:
                raise ValueError("El cuadro contiene un grupo con recintos no válidos.")
            groups[index] = name
    return groups


def room_table_order(data, count):
    order = tuple(data.get("room_order",range(count)))
    if len(order) != count or any(type(i) is not int for i in order) or set(order) != set(range(count)):
        raise ValueError("El orden de las filas del cuadro no es válido.")
    return order


def _room_table_options(title, useful_count, source_count, groups, order=None):
    title = str(title).strip()
    if not title or len(title) > 160 or any(ord(c) < 32 for c in title):
        raise ValueError("El título del cuadro debe tener entre 1 y 160 caracteres en una sola línea.")
    named = {}
    if groups is not None:
        if len(groups) != source_count:
            raise ValueError("Asigna los grupos a los recintos seleccionados.")
        for index,name in enumerate(groups):
            name = _surface_group(name)
            if name:
                named.setdefault(name, []).append(index)
    options = {"title": title, "useful_count": useful_count}
    if named:
        options["room_groups"] = named
    ordering = room_table_order({"room_order":order} if order is not None else {},source_count)
    if ordering != tuple(range(source_count)):
        options["room_order"] = list(ordering)
    if len(json.dumps(options, ensure_ascii=True)) > 7500:
        raise ValueError("Demasiados datos de grupos. Reduce el número de nombres distintos o su longitud.")
    return options


def _surface_contents(document, sources, data, height, checks=None, *, table=None):
    """Measure live room boundaries and render their area breakdown."""
    count = data.get("useful_count")
    if type(count) is not int or not 1 <= count <= len(sources):
        raise ValueError("El cuadro de superficies no tiene una selección válida.")
    title = data.get("title", "CUADRO DE SUPERFICIES")
    if not isinstance(title, str) or not title.strip() or len(title) > 160 or any(ord(c) < 32 for c in title):
        raise ValueError("El título del cuadro debe tener entre 1 y 160 caracteres en una sola línea.")
    groups = room_table_groups(data,len(sources))
    order = room_table_order(data,len(sources))
    grouped = any(groups)
    details, areas = [], []
    for i, source in enumerate(sources):
        try:
            area = _sum_area(document,(source,),gross=i>=count)
        except (ValueError, TypeError, ArithmeticError, KeyError, AttributeError):
            area = None
        areas.append(area)
        fallback = f"Estancia {i+1}" if i < count else f"Construida {i-count+1}"
        name = (room_table_name(document, source, fallback, checks) if source is not None
                else fallback + " (sin origen)")
        value = _surface_number(area)
        details.append((name,value,"") if i < count else (name,"",value))

    def totals(label, indices):
        useful = [areas[i] for i in indices if i < count]
        built = [areas[i] for i in indices if i >= count]
        return (label, _surface_number(_surface_total(useful)) if useful else "",
                _surface_number(_surface_total(built)) if built else "")

    header = ("", "ÚTIL", "CONSTRUIDA")
    if grouped:
        def name_key(name):
            return " ".join(name.split()).casefold()

        by_name = {}
        for group in set(groups[:count]) - {""}:
            by_name.setdefault(name_key(group),set()).add(group)
        for i in range(count,len(sources)):
            if not groups[i]:
                matches = by_name.get(name_key(details[i][0]),())
                groups[i] = next(iter(matches)) if len(matches) == 1 else "Superficie construida"
        built_per_group = Counter(groups[count:])
        useful_groups = set(groups[:count]) - {""}
        for i in range(count,len(sources)):
            group = groups[i]
            if group in useful_groups and built_per_group[group] == 1 and areas[i] is not None:
                details[i] = None  # The corresponding floor subtotal already shows this area.
        rows, separators = _group_surface_rows(header,details,groups,totals,
                                                order=order,divide_groups=True)
    else:
        rows = [header, *(details[i] for i in order)]
        separators = [count+1] if count < len(sources) and all(i < count for i in order[:count]) else []
    label,useful,built = totals("TOTAL:",range(len(areas)))
    rows.append((label,useful or "—",built or "—"))
    return _surface_rows(document, rows, title, height, any(v is None for v in areas),
                         "(Origen no válido: revisar estancias)", separators, table=table)


@dataclass(frozen=True)
class SurfaceLayout:
    text: str
    width: float
    state: str
    line_count: int
    separators: tuple[int, ...]


def _surface_rows(document, rows, title, height, invalid, warning, separators=(), *, table=None):
    """Shared frame/text formatting for detailed tables and summaries."""
    measure = _surface_text_width(document, table)
    # Widths and tab stops are expressed in nominal character heights.
    columns = list(zip(*rows))
    right = max(12.0, max(map(measure,columns[0]))) + 2.0
    widths = [max(map(measure,column)) + 2.0 for column in columns[1:]]
    stops = []
    for width in widths:
        right += width
        stops.append(right)
    header = "\\pxi0,l0,r0,t" + ",".join(f"c{stop-width/2:.6f}" for stop,width in zip(stops,widths)) + ";"
    paragraph = "\\pxi0,l0,r0,t" + ",".join(f"r{stop:.6f}" for stop in stops) + ";"
    body = []
    for row in rows[1:]:
        last = max((i for i,value in enumerate(row[1:],1) if value),default=0)
        # An empty tab before another number becomes a left tab in MTEXT.
        # A non-breaking space consumes the empty column's right tab instead.
        values = (_surface_cell(value) if value else r"\~" for value in row[1:last+1])
        body.append("\t".join((actions._literal_mtext(row[0]), *values)))
    text = (actions._literal_mtext(title) + r"\P" + header + "\t".join(rows[0])
            + r"\P" + paragraph + r"\P".join(body))
    if invalid:
        text += r"\P" + warning
    width = max(right + 2.5, measure(title) + 2.5,
                measure(warning) + 2.5 if invalid else 0.0) * height
    return SurfaceLayout(text,width,"invalid" if invalid else "valid",len(rows) + 1 + invalid,
                         (0,1,*separators,len(rows)-1))


def add_room_table(document, useful_entities, built_entities, point, *, title="CUADRO DE SUPERFICIES",
                   metres_per_unit=None, groups=None, order=None):
    useful = selected_rooms(document, useful_entities)
    built = selected_rooms(document, built_entities) if built_entities else ()
    if {e.dxf.handle for e in useful}.intersection(e.dxf.handle for e in built):
        raise ValueError("Una estancia no puede estar en la selección útil y construida a la vez.")
    if len(useful) + len(built) > 250:
        raise ValueError("Selecciona un máximo de 250 recintos por cuadro.")
    data = _room_table_options(title,len(useful),len(useful)+len(built),groups,order)
    return AddQuantityCommand(document, "room-table", (*useful, *built), point,
                              metres_per_unit, table_options=data)


def surface_table_from_entity(document, entity, kind):
    if not _on_model(document,entity):
        return None
    data = quantity_data(entity) or {}
    if data.get("type") == "room-table-frame":
        refs = _refs(_tags(entity))
        if len(refs) != 2 or refs[0] != entity.dxf.handle:
            return None
        entity = _get(document,refs[1])
        target = quantity_data(entity) or {}
        if target.get("group_id") != data.get("group_id"):
            return None
        data = target
    refs = _refs(_tags(entity))
    if (entity is not None and entity.dxftype() == "MTEXT" and data.get("type") == kind
            and refs and refs[0] == entity.dxf.handle):
        return entity
    return None


class EditRoomTable(Command):
    name = "Editar cuadro de superficies"
    needs_regen = True

    def __init__(self, document, table, title, groups, order=None):
        actions._check_modelspace(document)
        if surface_table_from_entity(document,table,"room-table") is not table or _locked(document,table):
            raise ValueError("Cuadro de superficies no válido o bloqueado.")
        self.table = table
        self.old = _tags(table)
        refs = _refs(self.old)
        data = quantity_data(table)
        count = data["useful_count"]
        if order is None:
            order = room_table_order(data,len(refs)-1)
        data.pop("room_groups",None)
        data.pop("room_order",None)
        data.update(_room_table_options(title,count,len(refs)-1,groups,order))
        sources = tuple(_get(document,handle) for handle in refs[1:])
        _surface_contents(document,sources,data,table.dxf.char_height,table=table)
        self.new = _make_tags(data,refs)

    def do(self, document):
        self.table.set_xdata(APPID,self.new)
        document.dirty = True

    def undo(self, document):
        self.table.set_xdata(APPID,self.old)
        document.dirty = True


def polyline_vertices(document, entity):
    """Real ordered WCS vertices, including Z; never tessellate curved edges."""
    if not _on_model(document, entity):
        raise ValueError("Select one closed polyline in Model space.")
    if entity.dxftype() == "LWPOLYLINE":
        if not entity.closed:
            raise ValueError("Select a closed polyline for the vertex coordinate list.")
        points = tuple(tuple(point) for point in entity.vertices_in_wcs())
    elif entity.dxftype() == "POLYLINE" and entity.is_2d_polyline:
        if not entity.is_closed:
            raise ValueError("Select a closed polyline for the vertex coordinate list.")
        points = tuple(tuple(point) for point in entity.points_in_wcs())
    else:
        raise ValueError("Select a closed 2D polyline for the vertex coordinate list.")
    if points and points[0] == points[-1]:
        points = points[:-1]
    if not 2 <= len(points) <= _MAX_VERTICES:
        raise ValueError("The coordinate list supports between 2 and 1000 vertices.")
    if any(len(point) != 3 or not all(math.isfinite(value) for value in point) for point in points):
        raise ValueError("Polyline vertex coordinates must be finite.")
    return points


def _coordinate(value):
    rendered = f"{value:.2f}"
    if rendered == "-0.00":
        rendered = "0.00"
    return rendered.replace(".", ",")


def _coordinate_row(index, point):
    x, y, z = (_coordinate(value) for value in point)
    if z == "0,00":
        z = ""
    return str(index), x, y, z


def _coordinate_table(points):
    rows = [_coordinate_row(index, point)
            for index, point in enumerate(points, 1)]
    hide_z = all(row[3] == "" for row in rows)
    if hide_z:
        headers = ("Nº", "X", "Y")
        rows = [row[:3] for row in rows]
    else:
        headers = ("Nº", "X", "Y", "Z")
    return headers, rows


def _coordinate_text(points):
    headers, rows = _coordinate_table(points)
    columns = list(zip(headers, *rows))
    widths = [max(len(value) for value in column) for column in columns]
    # MTEXT paragraph tab stops are measured in nominal text heights. Use
    # generous column spacing, so large survey coordinates never overlap.
    stops, location = [], 0.0
    for width in widths[:-1]:
        location += width * .85 + 1.5
        stops.append(f"{location:g}")
    paragraph = "\\pxi0,l0,r0,t" + ",".join(stops) + ";"
    return paragraph + r"\P".join("\t".join(row) for row in [headers, *rows])


def _coordinate_width(points, height):
    headers, rows = _coordinate_table(points)
    columns = list(zip(headers, *rows))
    # Keep a real frame sized to the columns that are actually visible.
    return height * (sum(max(map(len, column)) * .85 + 1.5 for column in columns) + 2)


def _units(document, value=None):
    if value is None:
        from .tools import _scale_from_header
        value = _scale_from_header(document) or 1.0
    if isinstance(value, bool):
        raise ValueError("Metres per drawing unit must be finite and greater than zero.")
    return positive(value, "Metres per drawing unit")


def _height(document, factor):
    from .annotations import text_height
    return text_height(document, metres_per_unit=factor)


def _tag_text(entity, factor, document):
    from .annotations import paper_height_mm, tag_text
    # Planned vertex numbers are detached until the atomic update is applied.
    # Read the drawing preference explicitly so they carry the selected paper
    # height from creation, without needing another annotation refresh.
    tag_text(entity, metres_per_unit=factor, paper_mm=paper_height_mm(document))


def _detail_specs(points, height):
    for index, point in enumerate(points, 1):
        label_point = (point[0] + .45 * height, point[1] + .45 * height, point[2])
        if not all(math.isfinite(value) for value in label_point) or .08 * height <= 0:
            raise ValueError("Vertex annotation geometry exceeds the supported numeric range.")
        yield "vertex-number", index, "MTEXT", {
            "insert": label_point,
            "char_height": height, "attachment_point": 7,
        }, str(index)
        yield "vertex-point", index, "POINT", {"location": point}, None
        yield "vertex-mark", index, "CIRCLE", {"center": point, "radius": .08 * height}, None


def _surface_frame_specs(table, layout, height):
    """Native LINEs tied to the MTEXT; gaps follow exact 3-on-5 spacing.

    The upper-left MTEXT anchor remains the insertion point. Other attachments
    are supported using the same reference rectangle. No extra undo step.
    """
    from ezdxf.tools.text_layout import leading
    width = layout.width
    pitch = leading(height, _SURFACE_SPACING)
    text_height = height + (layout.line_count - 1) * pitch
    padding = .70 * height
    # MTEXT's defined reference width and height govern its attachment.
    attach = int(table.dxf.get("attachment_point", 1)) - 1
    shift_x = -(attach % 3) * width / 2
    shift_y = (attach // 3) * text_height / 2
    ucs = table.ucs()
    def wcs(x, y):
        return ucs.to_wcs((x + shift_x, y + shift_y, 0))
    left, right = -padding, width + padding
    top, bottom = padding, -text_height - padding
    corners = [(left,top),(right,top),(right,bottom),(left,bottom)]
    lines = list(zip(corners, corners[1:] + corners[:1]))
    for row in layout.separators:
        y = -(row * pitch + (height + pitch) / 2)
        lines.append(((left,y),(right,y)))
    for index, (a,b) in enumerate(lines, 1):
        yield "room-table-frame", index, "LINE", {
            "start": wcs(*a), "end": wcs(*b), "layer": table.dxf.layer,
        }, None


def _new_entity(kind, attrs, text=None, *, layer_key="label"):
    attrs = {"layer": actions.LAYERS[layer_key][0], **attrs}
    entity = {"MTEXT": MText, "POINT": Point, "CIRCLE": Circle, "LINE": Line}[kind].new(dxfattribs=attrs)
    if text is not None:
        entity.text = text
    return entity


class _Resources:
    def create(self, document, *, include_points=False):
        from .annotations import APPID as TEXT_APPID
        self.appids = []
        self.layer = False
        for appid in (APPID, TEXT_APPID):
            if appid not in document.doc.appids:
                document.doc.appids.add(appid)
                self.appids.append(appid)
        self.layers = []
        for key in (("label", "point") if include_points else ("label",)):
            name, color = actions.LAYERS[key]
            if name not in document.doc.layers:
                document.doc.layers.add(name, color=color)
                self.layers.append(name)

    def undo(self, document):
        placed = [entity for block in document.doc.blocks for entity in block]
        for appid in reversed(getattr(self, "appids", ())):
            if appid in document.doc.appids and not any(entity.has_xdata(appid) for entity in placed):
                document.doc.appids.remove(appid)
        for name in reversed(getattr(self, "layers", ())):
            if (name in document.doc.layers
                    and document.doc.header.get("$CLAYER", "0") != name
                    and not any(entity.dxf.get("layer", "0") == name for entity in placed)):
                document.doc.layers.remove(name)


class AddQuantityCommand(Command):
    needs_regen = True

    def __init__(self, document, kind, sources, point, metres_per_unit=None, *, table_options=None):
        actions._check_modelspace(document)
        self.kind = kind
        self.table_options = dict(table_options or {})
        actions._check_layers(document, ("label", "point") if self.kind == "vertices-table" else ("label",))
        self.sources = tuple(sources)
        self.point = point2(point)
        self.factor = _units(document, metres_per_unit)
        self.group_id = uuid.uuid4().hex
        self.entity = None
        self.entities = []
        self.resources = _Resources()
        self.name = {"room-sum": "Sum room areas", "vertices-table": "Polyline vertex coordinates",
                     "room-table": "Cuadro de superficies", "room-summary": "Cuadro resumen de superficies"}[kind]
        self._contents(document,_height(document,self.factor))
        self.space(document)

    def _contents(self, document, height):
        if self.kind == "room-sum":
            return "TOTAL\\P" + f"{_sum_area(document, self.sources):.2f} m²", (), None
        if self.kind in _SURFACE_TYPES:
            renderer = _surface_contents
            if self.kind == "room-summary":
                from .room_summary import contents as renderer
            layout = renderer(document,self.sources,self.table_options,height)
            if layout.state != "valid":
                raise ValueError("Selecciona recintos válidos para crear el cuadro.")
            return layout.text, (), layout
        points = polyline_vertices(document, self.sources[0])
        return _coordinate_text(points), points, None

    def do(self, document):
        actions._check_layers(document, ("label", "point") if self.kind == "vertices-table" else ("label",))
        height = _height(document, self.factor)
        text, points, layout = self._contents(document,height)
        table_width = layout.width if layout is not None else _coordinate_width(points,height) if points else 0
        space = self.space(document)
        dirty = document.dirty
        added = []
        reused = self.entity is not None and self.entity.is_alive
        try:
            self.resources.create(document, include_points=self.kind == "vertices-table")
            if reused:
                for entity in self.entities:
                    if entity.is_alive:
                        space.add_entity(entity)
                        added.append(entity)
            else:
                self.entity = _new_entity("MTEXT", {
                    "insert": self.point, "char_height": height, "attachment_point": 1,
                    "width": table_width,
                    **({"line_spacing_style": 2, "line_spacing_factor": _SURFACE_SPACING} if self.kind in _SURFACE_TYPES else {}),
                }, text)
                space.add_entity(self.entity)
                added.append(self.entity)
                table_data = {
                    "schema": 1, "type": self.kind, "group_id": self.group_id,
                    "metres_per_unit": self.factor,
                    **self.table_options,
                }
                # Vertex-coordinate annotations are snapshots.  They keep an
                # internal group id so deleting/undoing the table can still
                # manage its number/point markers, but deliberately do not
                # retain a reference to the source polyline.  Moving or editing
                # that polyline must never rewrite an already inserted list.
                if self.kind == "vertices-table":
                    table_data["static"] = True
                    refs = (self.entity.dxf.handle,)
                else:
                    refs = (self.entity.dxf.handle, *(source.dxf.handle for source in self.sources))
                self.entity.set_xdata(APPID, _make_tags(table_data, refs))
                _tag_text(self.entity, self.factor, document)
                specs = (_surface_frame_specs(self.entity,layout,height)
                         if layout is not None else _detail_specs(points,height))
                for role, index, kind, attrs, value in specs:
                    entity = _new_entity(kind, attrs, value,
                                         layer_key="point" if role in ("vertex-point", "vertex-mark") else "label")
                    space.add_entity(entity)
                    added.append(entity)
                    entity.set_xdata(APPID, _make_tags({
                        "schema": 1, "type": role, "index": index,
                        "group_id": self.group_id,
                    }, (entity.dxf.handle, self.entity.dxf.handle)))
                    if kind == "MTEXT":
                        _tag_text(entity, self.factor, document)
                self.entities = list(added)
        except Exception:
            for entity in reversed(added):
                if entity.is_alive and entity.dxf.get("owner") == space.block_record_handle:
                    if reused:
                        space.unlink_entity(entity)
                    else:
                        space.delete_entity(entity)
            if not reused:
                self.entity = None
                self.entities = []
            self.resources.undo(document)
            document.dirty = dirty
            raise
        document.dirty = True

    def undo(self, document):
        space = self.space(document)
        handle = self.entity.dxf.handle
        # Details created by later vertex-count refreshes belong to this same
        # undoable result. Preserve these actual objects for redo as well.
        self.entities = [entity for entity in space if entity is self.entity or (
            quantity_data(entity) and _refs(_tags(entity)) == (entity.dxf.handle, handle))]
        self.removed_handles = [entity.dxf.handle for entity in self.entities]
        for entity in reversed(self.entities):
            space.unlink_entity(entity)
        self.resources.undo(document)
        document.dirty = True


def add_room_sum(document, entities, point, *, metres_per_unit=None):
    return AddQuantityCommand(document, "room-sum", selected_rooms(document, entities),
                              point, metres_per_unit)


def add_polyline_vertices(document, entity, point, *, metres_per_unit=None):
    polyline_vertices(document, entity)
    return AddQuantityCommand(document, "vertices-table", (entity,), point, metres_per_unit)


def _fingerprint(entity):
    # Stringifying tags also makes NaN corruption comparable for stale-plan
    # checks; it can then be reported as invalid instead of looping forever.
    tags = tuple((tag.code, str(tag.value)) for tag in TagCollector.dxftags(entity))
    if entity.dxftype() == "POLYLINE":
        # Legacy POLYLINE vertices are separate DXF entities.
        return tags, roomassoc._fingerprint(entity)
    return tags


def _state(entity):
    names = {"MTEXT": ("insert", "char_height", "attachment_point", "width", "layer"),
             "POINT": ("location", "layer"), "CIRCLE": ("center", "radius", "layer"),
             "LINE": ("start", "end", "layer")}.get(entity.dxftype(), ())
    attrs = {name: entity.dxf.get(name) for name in names}
    if entity.dxftype() == "MTEXT" and (quantity_data(entity) or {}).get("type") in _SURFACE_TYPES:
        attrs.update(line_spacing_style=entity.dxf.get("line_spacing_style", 1),
                     line_spacing_factor=entity.dxf.get("line_spacing_factor", 1.0))
    return (entity.text if entity.dxftype() == "MTEXT" else None, attrs, _tags(entity))


@dataclass(frozen=True)
class QuantityChange:
    entity: object
    operation: str
    old: object
    new: object


@dataclass
class QuantityUpdatePlan:
    changes: tuple
    statuses: dict
    warnings: tuple
    _checks: tuple
    _handles: tuple
    _drawing: object
    _sources: tuple
    _settings: tuple[float, float]

    @property
    def changed_entities(self):
        return tuple(change.entity for change in self.changes)


def _quantity_handles(document):
    return tuple(entity.dxf.handle for entity in document.doc.modelspace()
                 if entity.is_alive and entity.has_xdata(APPID))


def quantity_update_plan(document, copy_groups=(), *, _candidates=None):
    """Plan totals, tables and point/number markers without writing the DXF."""
    model = document.doc.modelspace()
    entities, records, handles = {}, {}, []
    candidates = model if _candidates is None else _candidates.tagged(APPID)
    for entity in candidates:
        if not entity.has_xdata(APPID):
            continue
        handle = entity.dxf.handle
        handles.append(handle)
        if data := quantity_data(entity):
            entities[handle] = entity
            records[handle] = data
    tags = {handle: _tags(entity) for handle, entity in entities.items()}
    tables = {handle: entity for handle, entity in entities.items()
              if records[handle]["type"] in _TABLE_TYPES and entity.dxftype() == "MTEXT"}
    checks = dict(entities)
    # Rebind only exact copies of all sources plus their table. A copied table
    # alone retains its old self handle and is shown explicitly as unlinked.
    for group in copy_groups:
        mapping = {}
        for entity in group:
            source = getattr(entity, "source_of_copy", None)
            if _on_model(document, entity) and source is not None and source.is_alive:
                mapping.setdefault(source.dxf.handle, []).append(entity.dxf.handle)
        for entity in group:
            if not _on_model(document, entity) or entity.dxf.handle not in tables:
                continue
            handle = entity.dxf.handle
            if records[handle]["type"] == "room-summary":
                continue
            refs = _refs(tags[handle])
            source = getattr(entity, "source_of_copy", None)
            if (not refs or refs[0] == handle or source is None
                    or refs[0] != source.dxf.handle or refs[0] not in tables):
                continue
            source_refs = _refs(tags[refs[0]])
            if source_refs != refs or not all(len(mapping.get(old, ())) == 1 for old in refs):
                continue
            new_refs = tuple(mapping[old][0] for old in refs)
            if new_refs[0] != handle:
                continue
            group_id = uuid.uuid4().hex
            records[handle] = {**records[handle], "group_id": group_id}
            tags[handle] = _make_tags(records[handle], new_refs)
            for child in group:
                if not _on_model(document, child) or child.dxf.handle not in records:
                    continue
                child_handle = child.dxf.handle
                child_refs = _refs(tags[child_handle])
                if records[child_handle]["type"] in _DETAIL_TYPES and len(child_refs) == 2 and child_refs[1] == refs[0]:
                    original = getattr(child, "source_of_copy", None)
                    if original is not None and child_refs[0] == original.dxf.handle:
                        records[child_handle] = {**records[child_handle], "group_id": group_id}
                        tags[child_handle] = _make_tags(records[child_handle], (child_handle, handle))

    changes, statuses, warnings = [], {}, []
    source_states = {}
    handled = set()

    def update(entity, text, attrs, new_tags):
        old = _state(entity)
        new = (text, {**old[1], **attrs}, new_tags)
        if old != new:
            changes.append(QuantityChange(entity, "update", old, new))

    for handle, table in tables.items():
        data, refs = records[handle], _refs(tags[handle])
        source_handles = refs[1:]
        # A vertices table is a deliberate snapshot of the polyline at the
        # moment of insertion.  Keep its annotation group intact for erase /
        # undo bookkeeping, but never derive it again from geometry.
        if data.get("type") == "vertices-table" and data.get("static"):
            statuses[handle] = "static"
            for child_handle, entity in entities.items():
                child_data, child_refs = records[child_handle], _refs(tags[child_handle])
                if (child_data["type"] in _DETAIL_TYPES
                        and child_refs == (child_handle, handle)
                        and child_data.get("group_id") == data.get("group_id")):
                    handled.add(child_handle)
            continue
        source_states.update({source_handle: _get(document, source_handle)
                              for source_handle in source_handles})
        linked = (bool(refs) and refs[0] == handle and len(source_handles) > 0
                  and (data["type"] != "vertices-table" or len(source_handles) == 1)
                  and (data["type"] == "room-summary" or len(source_handles) == len(set(source_handles))
                       or (data["type"] == "room-table" and len([h for h in source_handles if h != "0"])
                           == len({h for h in source_handles if h != "0"}))))
        points = ()
        surface = None
        state = "unlinked"
        height = table.dxf.char_height
        title = (table.text.split(r"\P", 1)[0] if r"\P" in table.text else "TOTAL") if data["type"] == "room-sum" else (actions._literal_mtext(data.get("title", "CUADRO DE SUPERFICIES")) if data["type"] in _SURFACE_TYPES else "COORDENADAS")
        try:
            factor = _units(document, data.get("metres_per_unit"))
            height = _height(document, factor)
            if linked:
                sources = tuple(_get(document, h) for h in source_handles)
                checks.update({e.dxf.handle: e for e in sources if e is not None})
                if data["type"] == "room-table":
                    surface = _surface_contents(document,sources,data,height,checks,table=table)
                elif data["type"] == "room-summary":
                    from .room_summary import contents
                    surface = contents(document,sources,data,height,checks,table=table)
                elif any(source is None for source in sources):
                    raise ValueError("A quantity source is missing.")
                elif data["type"] == "room-sum":
                    total = _sum_area(document, sources)
                    text = title + r"\P" + f"{total:.2f} m²"
                else:
                    points = polyline_vertices(document, sources[0])
                    text = _coordinate_text(points)
                if surface is not None:
                    text,state = surface.text,surface.state
                else:
                    state = "valid"
            else:
                text = title + r"\P— (sin vínculo)"
        except (ValueError, TypeError, KeyError, ArithmeticError, AttributeError):
            state = "invalid"
            text = title + r"\P— (origen no válido)"

        children = {}
        for child_handle, entity in entities.items():
            child_data, child_refs = records[child_handle], _refs(tags[child_handle])
            if (child_data["type"] in _DETAIL_TYPES and child_refs == (child_handle, handle)
                    and child_data.get("group_id") == data.get("group_id")):
                children.setdefault((child_data["type"], child_data.get("index")), []).append(entity)
                handled.add(child_handle)
        if _locked(document, table) or any(_locked(document, e) for values in children.values() for e in values):
            statuses[handle] = "locked"
            continue
        statuses[handle] = state
        table_attrs = {"char_height": height}
        if surface is not None:
            table_attrs.update(width=surface.width, line_spacing_style=2, line_spacing_factor=_SURFACE_SPACING)
        elif points:
            table_attrs["width"] = _coordinate_width(points, height)
        update(table, text, table_attrs, tags[handle])
        wanted = set()
        specs = (_surface_frame_specs(table,surface,height)
                 if surface is not None else _detail_specs(points,height))
        for role, index, kind, attrs, value in specs:
            key = (role, index)
            wanted.add(key)
            candidates = children.get(key, ())
            target_attrs = {"layer": actions.LAYERS["point" if role in ("vertex-point", "vertex-mark") else "label"][0], **attrs}
            if len(candidates) == 1 and candidates[0].dxftype() == kind:
                entity = candidates[0]
                update(entity, value, target_attrs, tags[entity.dxf.handle])
            else:
                for entity in candidates:
                    changes.append(QuantityChange(entity, "remove", _state(entity), None))
                entity = _new_entity(kind, attrs, value,
                                     layer_key="point" if role in ("vertex-point", "vertex-mark") else "label")
                entity.set_xdata(APPID, _make_tags({
                    "schema": 1, "type": role, "index": index,
                    "group_id": data["group_id"],
                }, ("0", handle)))
                if kind == "MTEXT":
                    _tag_text(entity, factor, document)
                changes.append(QuantityChange(entity, "add", None, _state(entity)))
        for key, values in children.items():
            if key not in wanted:
                changes.extend(QuantityChange(entity, "remove", _state(entity), None) for entity in values)

    # Removing a table removes its derived point markers too. Isolated copied
    # details (self handle mismatch) remain ordinary copies, never rebound by
    # proximity to another table or polygon.
    for handle, entity in entities.items():
        refs = _refs(tags[handle])
        if (handle not in handled and records[handle]["type"] in _DETAIL_TYPES
                and len(refs) == 2 and refs[0] == handle and refs[1] not in tables
                and not _locked(document, entity)):
            changes.append(QuantityChange(entity, "remove", _state(entity), None))
    if "locked" in statuses.values():
        warnings.append("An area total or coordinate list is on a locked layer and could not be updated.")
    if "invalid" in statuses.values():
        warnings.append("An area total or coordinate list has an invalid or missing source.")
    if "unlinked" in statuses.values():
        warnings.append("A copied area total or coordinate list has no complete source association.")
    from .annotations import annotation_settings
    return QuantityUpdatePlan(tuple(changes), statuses, tuple(warnings),
                              tuple((e, _fingerprint(e)) for e in checks.values()),
                              tuple(handles), document.doc,
                              tuple(source_states.items()), annotation_settings(document))


def _restore(entity, state):
    text, attrs, tags = state
    if text is not None:
        entity.text = text
    for name, value in attrs.items():
        entity.dxf.set(name, value)
    entity.set_xdata(APPID, tags)


def apply_quantity_updates(document, plan):
    """Apply derived changes atomically, preserving all unaffected CAD data."""
    from .annotations import annotation_settings
    if (document.doc is not plan._drawing or _quantity_handles(document) != plan._handles
            or annotation_settings(document) != plan._settings
            or any(_get(document, handle) is not expected for handle, expected in plan._sources)
            or any(not _on_model(document, entity) or _fingerprint(entity) != expected
                   for entity, expected in plan._checks)):
        raise ValueError("Quantity sources changed before their annotations could be updated.")
    if any(_locked(document, change.entity) for change in plan.changes):
        raise ValueError("An annotation layer became locked before updating quantities.")
    model, dirty, applied = document.doc.modelspace(), document.dirty, []
    try:
        for change in plan.changes:
            applied.append(change)
            if change.operation == "add":
                model.add_entity(change.entity)
                refs = _refs(_tags(change.entity))
                change.entity.set_xdata(APPID, _make_tags(quantity_data(change.entity),
                                                        (change.entity.dxf.handle, *refs[1:])))
            elif change.operation == "remove":
                model.unlink_entity(change.entity)
            else:
                _restore(change.entity, change.new)
    except Exception:
        for change in reversed(applied):
            if change.operation == "add":
                if change.entity.is_alive and change.entity.dxf.get("owner") == model.block_record_handle:
                    model.unlink_entity(change.entity)
            elif change.operation == "remove":
                if change.entity.is_alive and change.entity.dxf.get("owner") is None:
                    model.add_entity(change.entity)
            else:
                _restore(change.entity, change.old)
        document.dirty = dirty
        raise
    if plan.changes:
        document.dirty = True
    return plan.changed_entities


def refresh_quantities(document, copy_groups=()):
    plan = quantity_update_plan(document, copy_groups)
    apply_quantity_updates(document, plan)
    return plan
