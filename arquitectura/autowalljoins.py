# SPDX-License-Identifier: GPL-3.0-or-later
"""Clean physical contacts of newly inserted native walls in one undo step.

Only visible, positively identified current wall faces are adopted.  UUIDs
group possible partners; finite geometry at each contact disambiguates copied
and previously trimmed faces.  The manual local cleaners remain authoritative
for the actual L/T/X cut and for protection of nearby drawing geometry.
"""
from __future__ import annotations

import math

from core.commands import Command
from . import actions, curvedjoins as cj, linejoins as lj, linework as lw
from . import wallgrips as wg
from . import roomgeometry as rg
from .roomdetect import _visible


_AMBIGUOUS = "Automatic wall cleanup found ambiguous wall faces; the inserted wall was kept."
_CURVES = "Automatic cleanup between two curved walls is not supported; their faces were kept."
_PARALLEL = "Overlapping parallel walls need manual editing; their faces were kept."
_CONTAINED = "One wall overlaps the interior of another without a clear crossing; their faces were kept."
_LOCKED = "A touching wall is on a locked layer."
_SOURCE = "Automatic cleanup needs a wall creation command with native wall faces."


def _hint(entity):
    data = lw._data(entity)
    if (not data or data.get("type") not in ("parallel_face", "curved_face")
            or not isinstance(data.get("wall_id"), str) or not data["wall_id"]
            or data.get("face") not in (0, 1)):
        return None
    kind = "LINE" if data["type"] == "parallel_face" else "ARC"
    return data if entity.dxftype() == kind else None


def _read_pair(first, second):
    """Read geometry without rejecting a locked pair before reporting it."""
    if first.dxftype() == second.dxftype() == "LINE":
        info = lw._pair_geometry(first, second)
        center = lj._add(info["origin"], lj._mul(info["n"], info["thickness"] / 2))
        return {**info, "kind": "line", "faces": (first, second), "center": center}
    a, b = cj._arc(first), cj._arc(second)
    epsilon = max(a["epsilon"], b["epsilon"])
    if (math.dist(a["center"], b["center"]) > epsilon
            or abs(a["radius"] - b["radius"]) <= epsilon
            or not cj._angular_overlap(a, b, epsilon / min(a["radius"], b["radius"]))):
        raise ValueError("Select two concentric ARC faces with a shared angular span.")
    return {"kind": "arc", "faces": (first, second), "arcs": (a, b),
            "circle": a["center"], "radius": (a["radius"] + b["radius"]) / 2,
            "thickness": abs(a["radius"] - b["radius"]), "epsilon": epsilon}


def _pairs(document):
    groups = {}
    for face in document.doc.modelspace():
        if not _visible(document.doc, face):
            continue
        data = _hint(face)
        if data is not None:
            key = data["type"], data["wall_id"]
            groups.setdefault(key, ([], []))[data["face"]].append(face)
    result = []
    for key, (firsts, seconds) in groups.items():
        for first in firsts:
            for second in seconds:
                try:
                    info = _read_pair(first, second)
                except (ValueError, ArithmeticError):
                    continue
                info["key"] = key
                info["curves"] = tuple(cj._foreign_geometry(e) for e in info["faces"])
                info["box"] = _box(info["curves"])
                result.append(info)
    return result


def _box(curves):
    points = []
    for curve in curves:
        if curve["kind"] == "line":
            points.extend((curve["start"], curve["end"]))
        else:
            c, r = curve["center"], curve["radius"]
            points.extend(((c[0] - r, c[1] - r), (c[0] + r, c[1] + r)))
    return (min(p[0] for p in points), min(p[1] for p in points),
            max(p[0] for p in points), max(p[1] for p in points))


def _near_boxes(a, b, epsilon):
    return not (a[0] > b[2] + epsilon or b[0] > a[2] + epsilon
                or a[1] > b[3] + epsilon or b[1] > a[3] + epsilon)


def _contacts(first, second, epsilon):
    """Exact finite-curve intersections in a translated/scaled local frame."""
    origin = first["start"]
    points = [first["start"], first["end"], second["start"], second["end"]]
    points.extend(c["center"] for c in (first, second) if c["kind"] == "arc")
    scale = max(epsilon, *(math.dist(origin, p) for p in points),
                *(c["radius"] for c in (first, second) if c["kind"] == "arc"))

    def edge(curve):
        def local(point):
            return (point[0] - origin[0]) / scale, (point[1] - origin[1]) / scale
        bulge = 0. if curve["kind"] == "line" else math.tan(curve["sweep"] / 4)
        return rg._Edge(local(curve["start"]), local(curve["end"]), bulge)

    hits, overlap = rg._intersections(edge(first), edge(second))
    result = [(origin[0] + p[0] * scale, origin[1] + p[1] * scale) for p in hits]
    # Treat only numeric endpoint coincidence as contact, never the cleaner's
    # intentionally generous extension reach.
    for a in (first["start"], first["end"]):
        for b in (second["start"], second["end"]):
            if math.dist(a, b) <= epsilon and not any(math.dist(a, p) <= epsilon for p in result):
                result.append(a)
    return result, overlap


def _inside(wall, point):
    epsilon = wall["epsilon"]
    if wall["kind"] == "line":
        offset = lj._sub(point, wall["origin"])
        station, distance = lj._dot(offset, wall["u"]), lj._dot(offset, wall["n"])
        return (wall["lower"] + epsilon < station < wall["upper"] - epsilon
                and epsilon < distance < wall["thickness"] - epsilon)
    center = wall["circle"]
    radius = math.dist(center, point)
    low, high = sorted(a["radius"] for a in wall["arcs"])
    angle = math.atan2(point[1] - center[1], point[0] - center[0])
    return low + epsilon < radius < high - epsilon and all(
        cj._angle_on(arc, angle, -epsilon) for arc in wall["arcs"])


def _middle(wall):
    if wall["kind"] == "line":
        return lj._add(lj._mul(lj._add(wall["start"], wall["end"]), .5),
                       lj._mul(wall["n"], wall["thickness"] / 2))
    arc = wall["arcs"][0]
    angle = arc["angle"] + arc["sweep"] / 2
    return lj._add(wall["circle"], (wall["radius"] * math.cos(angle),
                                    wall["radius"] * math.sin(angle)))


def _samples(wall):
    """Boundary and centerline witnesses for an overlap with no face crossing."""
    result = [_middle(wall)]
    for curve in wall["curves"]:
        result.extend((curve["start"], curve["end"]))
    if wall["kind"] == "line":
        result.extend(lj._add(point, lj._mul(wall["n"], wall["thickness"] / 2))
                      for point in (wall["start"], wall["end"]))
    else:
        for arc in wall["arcs"]:
            for angle in (arc["angle"], arc["angle"] + arc["sweep"]):
                result.append(lj._add(wall["circle"], (wall["radius"] * math.cos(angle),
                                                      wall["radius"] * math.sin(angle))))
    return result


def _already_connected(first, second, points, overlap, epsilon):
    if overlap or not points:
        return False
    curves = first["curves"], second["curves"]
    # A completed miter or tangential continuation has both face endpoints
    # joined and has no intersection in the interior of either face.
    for group in curves:
        if not all(any(min(math.dist(p, curve["start"]), math.dist(p, curve["end"])) <= epsilon
                       for p in points) for curve in group):
            return False
    return all(any(min(math.dist(p, c["start"]), math.dist(p, c["end"])) <= epsilon
                   for c in curves[0]) and
               any(min(math.dist(p, c["start"]), math.dist(p, c["end"])) <= epsilon
                   for c in curves[1]) for p in points)


def _junctions(first, second, contacts):
    """One event per actual crossing, including both sides of a long arc."""
    if first["kind"] == second["kind"] == "line":
        denominator = lj._cross(first["u"], second["u"])
        if abs(denominator) <= 1e-8:
            return [(contacts[0], contacts[0])]
        along = lj._cross(lj._sub(second["center"], first["center"]), second["u"]) / denominator
        junction = lj._add(first["center"], lj._mul(first["u"], along))
        return [(junction, min(contacts, key=lambda p: math.dist(p, junction)))]
    if first["kind"] == second["kind"] == "arc":
        return [(contacts[0], contacts[0])]
    line, arc = (first, second) if first["kind"] == "line" else (second, first)
    try:
        roots = cj._circle_line(arc["circle"], arc["radius"], line["center"], line["u"],
                                max(first["epsilon"], second["epsilon"]))
    except ValueError:
        return [(contacts[0], contacts[0])]
    groups = {}
    for point in contacts:
        index = min(range(len(roots)), key=lambda i: math.dist(point, roots[i]))
        groups.setdefault(index, []).append(point)
    return [(roots[i], min(points, key=lambda p: math.dist(p, roots[i]))) for i, points in groups.items()]


def _local(wall, point):
    if wall["kind"] == "line":
        station = lj._dot(lj._sub(point, wall["origin"]), wall["u"])
        return wall["lower"] - wall["epsilon"] <= station <= wall["upper"] + wall["epsilon"]
    angle = math.atan2(point[1] - wall["circle"][1], point[0] - wall["circle"][0])
    return all(cj._angle_on(arc, angle, wall["epsilon"]) for arc in wall["arcs"])


def _ambiguous(wall, point, pairs):
    for face in wall["faces"]:
        candidates = [pair for pair in pairs if pair["key"] == wall["key"]
                      and face in pair["faces"] and _local(pair, point)]
        if len(candidates) > 1:
            return True
    return False


def _faces_local_to_junction(wall, point):
    """Reject synthetic face pairs whose fragments live at different junctions.

    A cleaned straight wall can have one face split into several native LINE
    fragments. ``_pairs`` intentionally considers all opposite-face
    combinations so later edits remain possible, but a long fragment on one
    face must not be paired with an unrelated fragment of the other face at a
    different T junction.  Both physical faces of the candidate wall must
    therefore pass locally beside the centre-line junction.
    """
    if wall["kind"] != "line":
        return True
    tolerance = max(wall["epsilon"] * 8, wall["thickness"] * 0.75, 1e-9)
    return all(_point_segment_distance(point, curve["start"], curve["end"])
               <= wall["thickness"] / 2.0 + tolerance
               for curve in wall["curves"])


def _point_segment_distance(point, start, end):
    delta = lj._sub(end, start)
    length2 = lj._dot(delta, delta)
    if length2 <= 1e-30:
        return math.dist(point, start)
    t = max(0.0, min(1.0, lj._dot(lj._sub(point, start), delta) / length2))
    nearest = lj._add(start, lj._mul(delta, t))
    return math.dist(point, nearest)


def _anchor_on_end_cap(wall, anchor):
    """True when a user-picked anchor lies on an end cap of a straight wall.

    The two faces of a wall can start at different coordinates after a miter.
    Testing the cap segment, instead of just individual endpoints, lets an
    insertion point on any reference axis (first face / centre / opposite
    face) express the same intentional corner connection.
    """
    if wall["kind"] != "line":
        return False
    a, b = wall["curves"]
    tolerance = max(wall["epsilon"] * 8, wall["thickness"] * 1e-7, 1e-9)
    return (_point_segment_distance(anchor, a["start"], b["start"]) <= tolerance
            or _point_segment_distance(anchor, a["end"], b["end"]) <= tolerance)


def _anchored_corner(first, second, anchors):
    if first["kind"] != "line" or second["kind"] != "line":
        return None
    # Parallel/collinear starts are continuations, not a corner cleanup.
    if abs(lj._cross(first["u"], second["u"])) <= 1e-8:
        return None
    for anchor in anchors:
        if _anchor_on_end_cap(first, anchor) and _anchor_on_end_cap(second, anchor):
            return anchor
    return None


def _anchored_l_to_t(document, new_wall, old_wall, anchors):
    """Convert an existing clean L to a T when a new wall continues its leg.

    The user path anchor is the centre-line intent.  If a new wall continues a
    collinear leg of an already-clean L, inheriting the old staggered miter is
    wrong: the result is three wall arms and therefore a T.  Make the collinear
    wall continuous through the junction and trim/extend both faces of the
    perpendicular branch to the branch-side face of that continuous wall.
    """
    if new_wall["kind"] != "line" or old_wall["kind"] != "line":
        return None
    if abs(lj._cross(new_wall["u"], old_wall["u"])) > 1e-8:
        return None
    epsilon = max(new_wall["epsilon"], old_wall["epsilon"])
    if abs(new_wall["thickness"] - old_wall["thickness"]) > max(epsilon * 8, new_wall["thickness"] * 1e-7):
        return None
    if abs(lj._cross(lj._sub(old_wall["center"], new_wall["center"]), new_wall["u"])) > max(epsilon * 8, 1e-9):
        return None

    anchor = next((p for p in anchors
                   if _anchor_on_end_cap(new_wall, p) and _anchor_on_end_cap(old_wall, p)), None)
    if anchor is None:
        return None

    # The explicit path anchor is authoritative.  This helper is also used as a
    # final normalisation pass after the generic junction cleaner: that cleaner
    # can temporarily turn the former L into a T whose two branch faces stop on
    # different faces of the through wall.  Therefore do not require the old
    # end to remain staggered here; instead require a unique perpendicular arm
    # attached at the same explicit anchor.
    old_near = [min((curve["start"], curve["end"]), key=lambda p: math.dist(p, anchor))
                for curve in old_wall["curves"]]
    stations = [lj._dot(lj._sub(p, anchor), old_wall["u"]) for p in old_near]
    if max(abs(value) for value in stations) > 2.5 * max(new_wall["thickness"], old_wall["thickness"]):
        return None

    candidates = []
    for branch in _pairs(document):
        if branch["key"] in (new_wall["key"], old_wall["key"]) or branch["kind"] != "line":
            continue
        if abs(lj._cross(old_wall["u"], branch["u"])) <= 1e-8:
            continue
        if _anchored_corner(old_wall, branch, (anchor,)) is None:
            continue
        candidates.append(branch)
    if len(candidates) != 1:
        return None
    branch = candidates[0]

    # The perpendicular arm must genuinely leave the anchor in one direction;
    # a through wall would describe a cross rather than the L -> T conversion.
    branch_points = (branch["start"], branch["end"])
    far = max(branch_points, key=lambda p: math.dist(p, anchor))
    branch_vec = lj._sub(far, anchor)
    branch_len = math.hypot(*branch_vec)
    if branch_len <= epsilon:
        return None
    branch_vec = (branch_vec[0] / branch_len, branch_vec[1] / branch_len)

    # Choose geometrically the face of the continuous wall on the side where
    # the branch lives.  Do not rely on face index: copied/reversed walls can
    # legitimately have their stored face order opposite to the local normal.
    # Both branch faces must terminate on this *same* physical face in a T.
    def side_score(curve):
        midpoint = lj._mul(lj._add(curve["start"], curve["end"]), .5)
        return lj._dot(lj._sub(midpoint, old_wall["center"]), branch_vec)

    side_curve = max(old_wall["curves"], key=side_score)

    def project(point, curve):
        direction = lj._sub(curve["end"], curve["start"])
        length = math.hypot(*direction)
        if length <= epsilon:
            raise ValueError
        unit = (direction[0] / length, direction[1] / length)
        return lj._add(curve["start"], lj._mul(unit, lj._dot(lj._sub(point, curve["start"]), unit)))

    def intersect(first, second):
        a = first["start"]
        u = lj._sub(first["end"], first["start"])
        b = second["start"]
        v = lj._sub(second["end"], second["start"])
        den = lj._cross(u, v)
        if abs(den) <= 1e-12:
            raise ValueError
        return lj._add(a, lj._mul(u, lj._cross(lj._sub(b, a), v) / den))

    old_entities = []
    replacements = []
    changed = False

    # Make both collinear wall faces continuous at the path anchor.  The two
    # native wall objects may keep separate ids; coincident endpoints are enough
    # to remove the visible seam while preserving safe edit history.
    for wall in (old_wall, new_wall):
        for entity, curve in zip(wall["faces"], wall["curves"]):
            target = project(anchor, curve)
            start, end = lw._line_points(entity)
            old_start, old_end = start, end
            if math.dist(start, anchor) <= math.dist(end, anchor):
                start = target
            else:
                end = target
            if math.dist(start, end) <= epsilon:
                return None
            old_entities.append(entity)
            replacements.append(lw._copy_line(entity, start, end))
            changed |= math.dist(start, old_start) > epsilon or math.dist(end, old_end) > epsilon

    # Turn the previous L arm into the branch of the T: both of its faces end
    # on the same branch-side face of the now-continuous collinear wall.
    for entity, curve in zip(branch["faces"], branch["curves"]):
        try:
            target = intersect(curve, side_curve)
        except ValueError:
            return None
        start, end = lw._line_points(entity)
        old_start, old_end = start, end
        if math.dist(start, anchor) <= math.dist(end, anchor):
            start = target
        else:
            end = target
        if math.dist(start, end) <= epsilon:
            return None
        old_entities.append(entity)
        replacements.append(lw._copy_line(entity, start, end))
        changed |= math.dist(start, old_start) > epsilon or math.dist(end, old_end) > epsilon

    if not changed:
        return None
    command = lw._NativeCommand(document, "Convert existing L to T for continued wall",
                                tuple(old_entities), tuple(replacements), (), faces=tuple(replacements))
    command.touches_blocks = False
    command.converted_contact = frozenset((new_wall["key"], branch["key"]))
    return command


def _events(document, new_keys, anchors=()):
    pairs = _pairs(document)
    new = [p for p in pairs if p["key"] in new_keys]
    old = [p for p in pairs if p["key"] not in new_keys]
    for first in new:
        for second in old:
            epsilon = max(first["epsilon"], second["epsilon"])
            anchor = _anchored_corner(first, second, anchors)
            if not _near_boxes(first["box"], second["box"], epsilon) and anchor is None:
                continue
            points, overlap = [], False
            for a in first["curves"]:
                for b in second["curves"]:
                    hits, coincident = _contacts(a, b, epsilon)
                    overlap |= coincident
                    points.extend(p for p in hits if not any(math.dist(p, q) <= epsilon for q in points))
            if _already_connected(first, second, points, overlap, epsilon):
                continue
            contained = False
            if not points:
                if anchor is not None:
                    # The user explicitly started/ended the newly drawn wall on
                    # this existing corner.  Permit the local cleaner to extend
                    # the offset face that does not physically touch yet.
                    points = [anchor]
                else:
                    witness = next((p for p in _samples(first) if _inside(second, p)), None)
                    if witness is None:
                        witness = next((p for p in _samples(second) if _inside(first, p)), None)
                    if witness is None:
                        continue
                    points, contained = [witness], True
            for junction, contact in _junctions(first, second, points):
                if (not _faces_local_to_junction(first, junction)
                        or not _faces_local_to_junction(second, junction)):
                    continue
                reason = _CONTAINED if contained else None
                if _ambiguous(first, contact, pairs) or _ambiguous(second, contact, pairs):
                    reason = _AMBIGUOUS
                elif first["kind"] == second["kind"] == "arc":
                    reason = _CURVES
                elif first["kind"] == second["kind"] == "line" and abs(lj._cross(first["u"], second["u"])) <= 1e-8:
                    reason = reason or _PARALLEL
                if any(e.dxf.layer in document.doc.layers and document.doc.layers.get(e.dxf.layer).is_locked()
                       for e in (*first["faces"], *second["faces"])):
                    reason = _LOCKED
                yield first, second, junction, contact, epsilon, reason


class _AutomaticWallCommand(Command):
    name = "Create wall and clean junctions"
    needs_regen = True

    def __init__(self, document, creation):
        actions._check_modelspace(document)
        if not getattr(creation, "faces", None):
            raise ValueError(_SOURCE)
        bound_space = getattr(creation, "_space", None)
        if (bound_space is None or bound_space.doc is not document.doc
                or bound_space.block_record_handle != document.doc.modelspace().block_record_handle):
            raise ValueError("Select entities in the current Model space.")
        self.creation = creation
        self.commands = [creation]
        self.faces = tuple(creation.faces)
        self.entities = tuple(getattr(creation, "entities", self.faces))
        self.space(document)
        self._drawing = document.doc
        self._finished = self._applied = False
        self._new_keys = set()
        self.cleaned_count = self.skipped_count = 0
        self.warnings = ()
        self.touches_blocks = bool(getattr(creation, "touches_blocks", False))

    def _publish(self):
        live, seen = [], set()
        for command in self.commands:
            for entity in getattr(command, "entities", ()):
                if (entity.is_alive and entity.dxf.get("owner") == self._space.block_record_handle
                        and id(entity) not in seen):
                    live.append(entity)
                    seen.add(id(entity))
        self.entities = tuple(live)
        self.faces = tuple(e for e in live if _hint(e) is not None
                           and (_hint(e)["type"], _hint(e)["wall_id"]) in self._new_keys)
        self.removed_handles = [handle for command in self.commands
                                for handle in getattr(command, "removed_handles", ())]
        self.touches_blocks = any(getattr(command, "touches_blocks", False) for command in self.commands)

    def _clean_miter_continuations(self, document, anchors):
        """Convert existing L corners to T junctions at explicit collinear path anchors."""
        while True:
            pairs = _pairs(document)
            new = [pair for pair in pairs if pair["key"] in self._new_keys]
            old = [pair for pair in pairs if pair["key"] not in self._new_keys]
            operation = None
            for first in new:
                for second in old:
                    operation = _anchored_l_to_t(document, first, second, anchors)
                    if operation is not None:
                        break
                if operation is not None:
                    break
            if operation is None:
                return
            self.commands.append(operation)
            operation.do(document)
            contact = getattr(operation, "converted_contact", None)
            if contact is not None:
                self._converted_contacts.add(contact)
            self.cleaned_count += 1

    def _clean(self, document):
        attempted, warnings = [], []
        self._new_keys = {(data["type"], data["wall_id"]) for face in self.creation.faces
                          if (data := _hint(face)) is not None}
        if not self._new_keys:
            raise ValueError(_SOURCE)
        anchors = tuple(getattr(self.creation, "wall_path_anchors", ()) or ())
        self._converted_contacts = set()
        self._clean_miter_continuations(document, anchors)
        while True:
            candidate = None
            for event in _events(document, self._new_keys, anchors):
                first, second, junction, _contact, epsilon, _reason = event
                if frozenset((first["key"], second["key"])) in self._converted_contacts:
                    continue
                key = first["key"], second["key"]
                if any(key == other and math.dist(junction, point) <= max(epsilon, eps) * 8
                       for other, point, eps in attempted):
                    continue
                candidate = event
                attempted.append((key, junction, epsilon))
                break
            if candidate is None:
                break
            first, second, junction, contact, epsilon, reason = candidate
            if reason is None:
                try:
                    operation = cj.clean_wall_junction(document, first["faces"], second["faces"],
                                                       first_point=contact, second_point=contact)
                except ValueError as exc:
                    reason = str(exc)
                    if reason == "This wall junction is already clean.":
                        continue
                else:
                    # Record before applying: even an unexpected writer that
                    # raises after completing its mutation can be unwound.
                    self.commands.append(operation)
                    operation.do(document)
                    self.cleaned_count += 1
                    self._clean_miter_continuations(document, anchors)
                    continue
            self.skipped_count += 1
            warnings.append(reason)
        self.warnings = tuple(dict.fromkeys(warnings))

    def do(self, document):
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        if document.doc is not self._drawing:
            raise ValueError("Select entities in the current Model space.")
        if not self._finished:
            actions._check_modelspace(document)
        dirty = document.dirty
        applied = []
        try:
            if self._finished:
                for command in self.commands:
                    applied.append(command)
                    command.do(document)
            else:
                applied.append(self.creation)
                self.creation.do(document)
                self._clean(document)
                applied = list(self.commands)
                self._finished = True
        except Exception:
            # _clean records every completed cleanup immediately. Individual
            # native commands roll back their own partially failed mutation.
            if not self._finished:
                applied = list(self.commands) if applied else []
            for command in reversed(applied):
                command.undo(document)
            if not self._finished:
                self.commands = [self.creation]
                self.cleaned_count = self.skipped_count = 0
                self.warnings = ()
                self._new_keys.clear()
            document.dirty = dirty
            raise
        self._applied = True
        self._publish()

    def undo(self, document):
        if not self._applied:
            return
        removed = []
        for command in reversed(self.commands):
            command.undo(document)
            removed.extend(getattr(command, "removed_handles", ()))
        self.removed_handles = removed
        self._applied = False


def prepare_auto_wall(document, creation_command):
    """Wrap native wall creation and local cleanup in one atomic history step."""
    return _AutomaticWallCommand(document, creation_command)


def _retry_partial_t(document, first, second, contact):
    """Retry a local straight-wall partial AUTO result as an explicit T.

    Adjacent cleanups can split one face of the through wall while the other
    still crosses the junction.  AUTO intentionally refuses that ambiguous
    representation.  ARCHCLEAN, however, is explicitly repairing a known wall
    junction, so choose as the through wall the candidate with more face spans
    crossing the theoretical intersection and retry T locally.
    """
    if first["kind"] != "line" or second["kind"] != "line":
        return None
    try:
        walls = [lj._wall(document, first["faces"]), lj._wall(document, second["faces"])]
        a, b = walls
        cross = lj._cross(a["u"], b["u"])
        if abs(cross) <= 1e-8:
            return None
        center = lj._add(
            a["center"],
            lj._mul(a["u"], lj._cross(lj._sub(b["center"], a["center"]), b["u"]) / cross),
        )
        epsilon = max(a["epsilon"], b["epsilon"], lw._epsilon((center,)))
        for wall in walls:
            wall["intervals"] = [tuple(sorted(
                lj._dot(lj._sub(point, center), wall["u"])
                for point in lw._line_points(line)))
                for line in wall["lines"]]
            wall["cuts"] = [[], []]
        for i in (0, 1):
            p = lj._mul(a["n"], (i - .5) * a["thickness"])
            for j in (0, 1):
                q = lj._mul(b["n"], (j - .5) * b["thickness"])
                corner = lj._add(p, lj._mul(
                    a["u"], lj._cross(lj._sub(q, p), b["u"]) / cross))
                a["cuts"][i].append(lj._dot(corner, a["u"]))
                b["cuts"][j].append(lj._dot(corner, b["u"]))
        through_counts = [sum(lj._face_through(wall, epsilon)) for wall in walls]
        if through_counts[0] == through_counts[1]:
            return None
        main, branch = ((first, second) if through_counts[0] > through_counts[1]
                        else (second, first))
        return cj.clean_wall_junction(
            document, main["faces"], branch["faces"], mode="T",
            first_point=contact, second_point=contact)
    except (ValueError, ArithmeticError, ZeroDivisionError):
        return None



class _FragmentedTCommand(lw._NativeCommand):
    """Repair a T when the through wall's opposite face is already fragmented."""
    def __init__(self, document, old, new, changed, ignore):
        super().__init__(document, "Clean fragmented T wall junction", old, new, (), faces=new)
        self.changed_segments = tuple(changed)
        self.ignore = tuple(ignore)
        self.epsilon = max((lw._epsilon(seg) for seg in self.changed_segments), default=1e-9)
        self.touches_blocks = False

    def _resolve(self, document):
        super()._resolve(document)
        # Keep the same obstruction protection as the normal line-junction cleaner,
        # while ignoring every face belonging to the two walls participating in this T.
        lj._check_neighborhood(document, self.ignore, self.changed_segments, self.epsilon)


def _logical_line_walls(document):
    """Return native straight walls reconstructed from all current face fragments."""
    groups = {}
    for entity in document.doc.modelspace():
        if not _visible(document.doc, entity):
            continue
        data = _hint(entity)
        if data is None or data["type"] != "parallel_face":
            continue
        key = (data["type"], data["wall_id"])
        groups.setdefault(key, ([], []))[data["face"]].append(entity)

    result = {}
    for key, faces in groups.items():
        if not faces[0] or not faces[1]:
            continue
        best = None
        for first in faces[0]:
            for second in faces[1]:
                try:
                    info = lw._pair_geometry(first, second)
                except (ValueError, ArithmeticError):
                    continue
                if best is None or info["length"] > best["length"]:
                    best = info
        if best is None:
            continue
        center_origin = lj._add(best["origin"], lj._mul(best["n"], best["thickness"] / 2.0))
        result[key] = {**best, "key": key, "groups": faces, "center": center_origin}
    return result


def _logical_intervals(wall, center):
    """Project every native face fragment onto its wall axis around *center*."""
    groups = []
    for entities in wall["groups"]:
        intervals = []
        for entity in entities:
            a, b = lw._line_points(entity)
            low, high = sorted((lj._dot(lj._sub(a, center), wall["u"]),
                                lj._dot(lj._sub(b, center), wall["u"])))
            intervals.append((low, high, entity))
        groups.append(intervals)
    return groups


def _logical_through(intervals, epsilon):
    return all(any(low < -epsilon for low, _high, _entity in face)
               and any(high > epsilon for _low, high, _entity in face)
               for face in intervals)


def _logical_arm_sign(intervals, epsilon):
    positive = all(any(high > epsilon for _low, high, _entity in face)
                   and not any(low < -epsilon for low, _high, _entity in face)
                   for face in intervals)
    negative = all(any(low < -epsilon for low, _high, _entity in face)
                   and not any(high > epsilon for _low, high, _entity in face)
                   for face in intervals)
    if positive == negative:
        return None
    return 1 if positive else -1


def _line_intersection(a, u, b, v):
    denominator = lj._cross(u, v)
    if abs(denominator) <= 1e-12:
        raise ValueError
    return lj._add(a, lj._mul(u, lj._cross(lj._sub(b, a), v) / denominator))


def _fragmented_t_operation(document, selected_key, skipped=frozenset()):
    """Find one T involving *selected_key* whose through wall has a split opposite face.

    Standard ``clean_wall_junction`` intentionally requires a local pair of opposite
    faces.  After a nearby T has already split one face, that pair can cease to exist
    even though the logical wall is still perfectly valid.  This fallback edits only
    the branch-side face of the through wall plus the two branch faces; the already
    fragmented far face is deliberately left untouched.
    """
    walls = _logical_line_walls(document)
    selected = walls.get(selected_key)
    if selected is None:
        return None, None

    for other_key, other in walls.items():
        marker = frozenset((selected_key, other_key))
        if other_key == selected_key or marker in skipped:
            continue
        cross = lj._cross(selected["u"], other["u"])
        if abs(cross) <= 1e-8:
            continue
        try:
            center = _line_intersection(selected["center"], selected["u"],
                                        other["center"], other["u"])
        except ValueError:
            continue
        epsilon = max(selected["epsilon"], other["epsilon"], lw._epsilon((center,)))
        selected_intervals = _logical_intervals(selected, center)
        other_intervals = _logical_intervals(other, center)
        selected_through = _logical_through(selected_intervals, epsilon)
        other_through = _logical_through(other_intervals, epsilon)
        selected_sign = _logical_arm_sign(selected_intervals, epsilon)
        other_sign = _logical_arm_sign(other_intervals, epsilon)

        if selected_through and other_sign is not None and not other_through:
            main, branch, branch_sign = selected, other, other_sign
            main_intervals, branch_intervals = selected_intervals, other_intervals
        elif other_through and selected_sign is not None and not selected_through:
            main, branch, branch_sign = other, selected, selected_sign
            main_intervals, branch_intervals = other_intervals, selected_intervals
        else:
            continue

        reach = 10 * max(main["thickness"], branch["thickness"])
        ray = lj._mul(branch["u"], branch_sign)
        near = 1 if lj._dot(main["n"], ray) > 0 else 0
        near_offset = (-.5 if near == 0 else .5) * main["thickness"]
        near_origin = lj._add(center, lj._mul(main["n"], near_offset))

        # Intersections of the two branch-face support lines with the physical
        # branch-side face of the through wall define exactly the gap to open.
        targets = []
        branch_sources = []
        safe = True
        for face_index, face_intervals in enumerate(branch_intervals):
            candidates = []
            for low, high, entity in face_intervals:
                # The branch fragment nearest the junction is the only one that
                # may be extended/trimmed.  Remote opening fragments are ignored.
                station = low if branch_sign > 0 else high
                if branch_sign > 0 and high <= epsilon:
                    continue
                if branch_sign < 0 and low >= -epsilon:
                    continue
                candidates.append((abs(station), entity))
            if not candidates:
                safe = False
                break
            _distance, source = min(candidates, key=lambda item: item[0])
            a, b = lw._line_points(source)
            direction = lj._sub(b, a)
            length = math.hypot(*direction)
            if length <= epsilon:
                safe = False
                break
            unit = (direction[0] / length, direction[1] / length)
            try:
                target = _line_intersection(a, unit, near_origin, main["u"])
            except ValueError:
                safe = False
                break
            endpoint = min((a, b), key=lambda p: math.dist(p, target))
            if math.dist(endpoint, target) > reach + epsilon:
                safe = False
                break
            targets.append(target)
            branch_sources.append((source, target))
        if not safe or len(targets) != 2:
            continue

        cut_low, cut_high = sorted(lj._dot(lj._sub(point, center), main["u"])
                                   for point in targets)
        if cut_high - cut_low <= epsilon:
            continue

        old, new, changed = [], [], []

        def main_point(station):
            return lj._add(near_origin, lj._mul(main["u"], station))

        # Remove the branch width only from the face on the branch side.  The
        # opposite face may already be split by a nearby T on the other side.
        for low, high, source in main_intervals[near]:
            overlap_low, overlap_high = max(low, cut_low), min(high, cut_high)
            if overlap_high - overlap_low <= epsilon:
                continue
            old.append(source)
            pieces = []
            if low < cut_low - epsilon:
                pieces.append((low, min(high, cut_low)))
            if high > cut_high + epsilon:
                pieces.append((max(low, cut_high), high))
            source_a, source_b = lw._line_points(source)
            forward = lj._dot(lj._sub(source_b, source_a), main["u"]) >= 0
            for a_station, b_station in pieces:
                start, end = main_point(a_station), main_point(b_station)
                if not forward:
                    start, end = end, start
                new.append(lw._copy_line(source, start, end))
            changed.append((main_point(overlap_low), main_point(overlap_high)))

        if not old:
            # The near face is already open: this T needs no further repair.
            continue

        # Trim/extend the two branch faces to the same physical main-wall face.
        for source, target in branch_sources:
            a, b = lw._line_points(source)
            if math.dist(a, target) <= math.dist(b, target):
                old_endpoint, new_a, new_b = a, target, b
            else:
                old_endpoint, new_a, new_b = b, a, target
            if math.dist(old_endpoint, target) > epsilon:
                old.append(source)
                new.append(lw._copy_line(source, new_a, new_b))
                changed.append((old_endpoint, target))

        ignore = tuple(entity for wall in (main, branch) for group in wall["groups"] for entity in group)
        try:
            lj._check_neighborhood(document, ignore, changed, epsilon)
        except ValueError:
            continue
        return _FragmentedTCommand(document, tuple(old), tuple(new), tuple(changed), ignore), marker
    return None, None

def _pair_matches_logical_record(pair, record):
    """Return True when a pair descriptor belongs to the picked physical wall.

    ``wall_id`` can be duplicated by native COPY, so phase 3 does not rely on
    the id alone.  The pair must also share the selected wall's direction,
    thickness and centre-line support, and overlap its logical axis span.
    """
    if record is None or pair.get("kind") != "line":
        return False
    if pair.get("key") != ("parallel_face", record["wall_id"]):
        return False
    u = record["u"]
    pu = pair["u"]
    if abs(lj._cross(u, pu)) > 1e-7:
        return False
    tol = max(record["eps"] * 16, record["thickness"] * 1e-6, 1e-8)
    if abs(pair["thickness"] - record["thickness"]) > tol:
        return False
    # Distance between the two centre-line supports.
    center = record["center_origin"]
    pair_center = pair["center"]
    n = (-u[1], u[0])
    if abs(lj._dot(lj._sub(pair_center, center), n)) > tol:
        return False
    # The local pair must overlap the logical wall span around its centreline.
    low = min(record["axis_low"], record["axis_high"])
    high = max(record["axis_low"], record["axis_high"])
    stations = []
    for face in pair["faces"]:
        a, b = lw._line_points(face)
        stations.extend((lj._dot(lj._sub(a, record["center_origin"]), u),
                         lj._dot(lj._sub(b, record["center_origin"]), u)))
    return bool(stations) and min(high, max(stations)) >= max(low, min(stations)) - tol


class _CleanSelectedWallCommand(Command):
    """Clean every safe junction belonging to one selected native wall."""
    name = "Clean all junctions of selected wall"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, pair=None, logical_entity=None):
        actions._check_modelspace(document)
        self.logical_record = None
        if logical_entity is not None:
            record = wg._local_wall_record(logical_entity)
            if record is None:
                raise ValueError("Select a native straight Architecture wall.")
            self.logical_record = record
            self.wall_key = ("parallel_face", record["wall_id"])
        else:
            pair = tuple(pair or ())
            if len(pair) != 2:
                raise ValueError("Select two wall faces for the wall.")
            _read_pair(*pair)
            hints = [_hint(face) for face in pair]
            if any(hint is None for hint in hints):
                raise ValueError("Select a native Architecture wall.")
            keys = {(hint["type"], hint["wall_id"]) for hint in hints}
            if len(keys) != 1:
                raise ValueError("Select both faces of the same Architecture wall.")
            self.wall_key = next(iter(keys))
        self._drawing = document.doc
        self.commands = []
        self.cleaned_count = 0
        self.skipped_count = 0
        self.warnings = ()
        self._finished = False
        self._applied = False

    def _clean(self, document):
        attempted, warnings = [], []
        while True:
            candidate = None
            for event in _events(document, {self.wall_key}):
                first, second, junction, _contact, epsilon, _reason = event
                if self.logical_record is not None:
                    selected_pair = first if first["key"] == self.wall_key else second
                    if not _pair_matches_logical_record(selected_pair, self.logical_record):
                        continue
                key = first["key"], second["key"]
                if any(key == other and math.dist(junction, point) <= max(epsilon, eps) * 8
                       for other, point, eps in attempted):
                    continue
                candidate = event
                attempted.append((key, junction, epsilon))
                break
            if candidate is None:
                operation, _marker = _fragmented_t_operation(document, self.wall_key, frozenset())
                if operation is not None:
                    self.commands.append(operation)
                    operation.do(document)
                    self.cleaned_count += 1
                    continue
                break
            first, second, junction, contact, epsilon, reason = candidate
            if reason is None:
                try:
                    operation = cj.clean_wall_junction(
                        document, first["faces"], second["faces"], mode="auto",
                        first_point=contact, second_point=contact,
                    )
                except ValueError as exc:
                    reason = str(exc)
                    if reason == "This wall junction is already clean.":
                        continue
                    if reason == "The selected faces describe a partial junction. Choose the junction type explicitly.":
                        operation = _retry_partial_t(document, first, second, contact)
                        if operation is None:
                            operation, _marker = _fragmented_t_operation(document, self.wall_key, frozenset())
                        if operation is not None:
                            self.commands.append(operation)
                            operation.do(document)
                            self.cleaned_count += 1
                            continue
                else:
                    self.commands.append(operation)
                    operation.do(document)
                    self.cleaned_count += 1
                    continue
            self.skipped_count += 1
            warnings.append(reason)
        self.warnings = tuple(dict.fromkeys(warnings))

    def do(self, document):
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        if document.doc is not self._drawing:
            raise ValueError("Select entities in the current Model space.")
        dirty = document.dirty
        applied = []
        try:
            if self._finished:
                for command in self.commands:
                    command.do(document)
                    applied.append(command)
            else:
                self._clean(document)
                applied = list(self.commands)
                self._finished = True
        except Exception:
            for command in reversed(applied or self.commands):
                try:
                    command.undo(document)
                except Exception:
                    pass
            if not self._finished:
                self.commands = []
                self.cleaned_count = self.skipped_count = 0
                self.warnings = ()
            document.dirty = dirty
            raise
        self._applied = True

    def undo(self, document):
        if not self._applied:
            return
        for command in reversed(self.commands):
            command.undo(document)
        self._applied = False


def prepare_clean_selected_wall(document, pair):
    """Return one undoable command that cleans all safe junctions of *pair*."""
    return _CleanSelectedWallCommand(document, pair=pair)


def prepare_clean_logical_wall(document, entity):
    """Clean a picked straight wall by its logical identity, not by a face pair.

    This is phase 3 of the wall-object model.  The picked LINE may be any
    surviving fragment of either face; the complete physical wall is rebuilt
    from ``wall_id`` plus local support geometry before junction discovery.
    """
    return _CleanSelectedWallCommand(document, logical_entity=entity)

class _CleanDrawingWallsCommand(Command):
    """Conservatively clean every identifiable native wall in one Undo step.

    Rebuild the current wall set after each operation: a successful junction
    can replace some source LINE entities, leaving old picks detached.  The
    per-wall cleaner remains the authority for collisions and ambiguous
    L/T junctions.  A failed wall must not roll back safe independent joins.
    """
    name = "Limpiar encuentros seguros del dibujo"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document):
        actions._check_modelspace(document)
        self._drawing = document.doc
        self.commands = []
        self.cleaned_count = 0
        self.skipped_count = 0
        self.warnings = ()
        self._prepared = False
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError("La limpieza de encuentros ya está aplicada.")
        if document.doc is not self._drawing:
            raise ValueError("Selecciona un dibujo en espacio Modelo.")
        previous_dirty = document.dirty
        applied = []
        try:
            if self._prepared:
                for command in self.commands:
                    command.do(document)
                    applied.append(command)
            else:
                # One deterministic visit per physical native straight wall.
                # Duplicate wall IDs are still filtered by the ordinary
                # _CleanSelectedWallCommand geometry checks.
                keys = tuple(sorted(_logical_line_walls(document)))
                skipped = 0
                warnings = []
                for key in keys:
                    current = _logical_line_walls(document).get(key)
                    if current is None:
                        continue
                    candidates = current["groups"][0] + current["groups"][1]
                    if not candidates:
                        continue
                    candidate = candidates[0]
                    try:
                        command = prepare_clean_logical_wall(document, candidate)
                        command.do(document)
                    except ValueError as exc:
                        skipped += 1
                        warnings.append(str(exc))
                        continue
                    applied.append(command)
                    self.cleaned_count += command.cleaned_count
                    skipped += command.skipped_count
                    warnings.extend(command.warnings)
                self.commands = applied[:]
                self.skipped_count = skipped
                self.warnings = tuple(dict.fromkeys(warnings))
                self._prepared = True
        except Exception:
            for command in reversed(applied):
                try:
                    command.undo(document)
                except Exception:
                    pass
            if not self._prepared:
                self.commands.clear()
                self.cleaned_count = self.skipped_count = 0
                self.warnings = ()
            document.dirty = previous_dirty
            raise
        self._applied = True

    def undo(self, document):
        if not self._applied:
            return
        for command in reversed(self.commands):
            command.undo(document)
        self._applied = False


def prepare_clean_drawing_walls(document):
    """Prepare an undoable, conservative cleanup for all native straight walls."""
    return _CleanDrawingWallsCommand(document)
