# SPDX-License-Identifier: GPL-3.0-or-later
"""Native spiral stair blocks and their tread and post solids."""
from .textos import _t
from dataclasses import dataclass
import math

from .annotations import unit_factor
from .intelligent_stairs import add, dot, mul, outline, projection_pieces, sub, unit
from .plan_blocks import AddPlanBlock
from .roomdetect import _visible
from .stair_plan import DASH, GAP, HIDDEN, LAYER as PLAN_LAYER, LOWER_COLOR, LOWER_PLAN_DATA, START_CUT_DATA, START_CUT_OVERHANG_M
from .stair_railings import POST_WIDTH_M
from .stairrun import COLOR, LAYER, arrowhead

APPID = 'INGECAD_ARCH_SPIRAL'
PLAN_APPID = 'INGECAD_ARCH_SPIRAL_2D'
MARK = 'spiral-v1'
POST_RADIUS_M = .05
MIN_RADIUS_M = .85
MIN_TREAD_M = .22
MAX_STEPS = 100
COMMAND = 'ARCHSTAIRSPIRAL'
PLAN_COMMAND = 'ARCHSTAIR2DSPIRAL'
FACET = math.radians(8.)


@dataclass(frozen=True)
class SpiralSettings:
    radius_m: float = MIN_RADIUS_M
    steps: int = 17
    angle_deg: float = 0.
    direction: int = 1
    thickness_m: float = .05
    variant: str = 'start'
    railing_kind: str = 'none'
    railing_height_m: float = 1.
    post_radius_m: float = POST_RADIUS_M

    @property
    def walking_radius_m(self):
        return (self.post_radius_m + self.radius_m) / 2

    @property
    def minimum_angle_deg(self):
        return math.degrees(self.steps * MIN_TREAD_M / self.walking_radius_m)

    @property
    def sweep(self):
        return math.radians(self.angle_deg or self.minimum_angle_deg)

    @property
    def tread_m(self):
        return self.walking_radius_m * self.sweep / self.steps

    def checked(self):
        if not (math.isfinite(self.radius_m) and MIN_RADIUS_M - 1e-10 <= self.radius_m <= 100.
                and type(self.steps) is int and 2 <= self.steps <= MAX_STEPS
                and self.direction in (-1, 1) and self.variant in ('start', 'arrival')
                and math.isfinite(self.thickness_m) and .01 <= self.thickness_m <= 1.
                and math.isfinite(self.angle_deg) and self.angle_deg >= 0.
                and math.isfinite(self.post_radius_m) and .01 <= self.post_radius_m < self.radius_m):
            raise ValueError('Dimensiones de escalera de caracol no válidas.')
        if (self.railing_kind not in ('none', 'tipo', 'cristal')
                or not math.isfinite(self.railing_height_m)
                or not .2 <= self.railing_height_m <= 2.):
            raise ValueError('Tipo o altura de barandilla no válidos.')
        if self.angle_deg and self.angle_deg < self.minimum_angle_deg - 1e-8:
            minimum = math.ceil(self.minimum_angle_deg * 100) / 100
            raise ValueError(_t('Giro mínimo {a0:.2f}° para la huella de 22 cm.', a0=minimum))
        if self.sweep >= math.tau * self.steps:
            raise ValueError('Cada peldaño debe ocupar menos de una vuelta.')
        return self


LANDING_MARK = 'spiral-landing-v1'


@dataclass(frozen=True)
class Landing:
    """Front plane distance and signed endpoints about its perpendicular foot."""
    depth_m: float
    low_m: float
    high_m: float


def landing_minimum_sweep(settings):
    terminal = math.asin((settings.radius_m - settings.post_radius_m) / settings.radius_m)
    return (settings.steps - 1) * MIN_TREAD_M / settings.walking_radius_m + terminal


def tread_angles(settings, landing=None):
    if landing is None:
        return tuple(settings.sweep * i / settings.steps for i in range(settings.steps + 1))
    required = landing_minimum_sweep(settings)
    terminal = required - (settings.steps - 1) * MIN_TREAD_M / settings.walking_radius_m
    total = math.radians(settings.angle_deg) if settings.angle_deg else required
    if total < required - 1e-10:
        angle = math.ceil(math.degrees(required) * 100) / 100
        raise ValueError(_t('El giro mínimo con meseta es de {a0:.2f}°.', a0=angle))
    angle = (total - terminal) / (settings.steps - 1)
    if angle >= math.tau:
        raise ValueError('Cada peldaño debe ocupar menos de una vuelta.')
    return (*(i * angle for i in range(settings.steps)), total)


def landing_sides(settings, bearing, landing, angles, factor=1.):
    """Two parallel sides of the terminal tread, ordered outside to inside."""
    end = bearing + settings.direction * angles[-1]
    forward = radial(1., end)
    across = (-forward[1], forward[0])
    side = -(settings.radius_m - settings.post_radius_m) * settings.direction
    if not (all(map(math.isfinite, (landing.depth_m, landing.low_m, landing.high_m)))
            and landing.depth_m > max(settings.post_radius_m,
                settings.radius_m * math.cos(angles[-1] - angles[-2])) + 1e-7):
        raise ValueError('El frente está demasiado cerca del centro para formar la meseta.')
    if landing.low_m > min(0., side) + 1e-7 or landing.high_m < max(0., side) - 1e-7:
        raise ValueError('El frente seleccionado no abarca todo el ancho de la meseta.')
    foot = mul(forward, landing.depth_m / factor)
    outer_start = radial(settings.radius_m / factor, bearing + settings.direction * angles[-2])
    inner_start = mul(forward, settings.post_radius_m / factor)
    return (outer_start, add(foot, mul(across, side / factor))), (inner_start, foot)


def landing_rail_normals(side, direction, exterior):
    forward = unit(*side)
    sign = -direction if exterior else direction
    end = (-forward[1] * sign, forward[0] * sign)
    start = unit((0., 0.), side[0]) if exterior else end
    return start, end


def align_landing(origin, front, settings, factor):
    a, b = front
    if math.dist(a, b) * factor < 1e-7:
        raise ValueError('Selecciona un tramo recto con longitud.')
    tangent = unit(a, b)
    foot = add(a, mul(tangent, dot(sub(origin, a), tangent)))
    depth = math.dist(origin, foot)
    if depth * factor < 1e-7:
        raise ValueError('El centro del poste debe quedar fuera de la línea del frente.')
    forward = unit(origin, foot)
    across = (-forward[1], forward[0])
    ends = sorted(dot(sub(p, foot), across) * factor for p in (a, b))
    landing = Landing(depth * factor, *ends)
    angles = tread_angles(settings, landing)
    bearing = math.atan2(forward[1], forward[0]) - settings.direction * angles[-1]
    landing_sides(settings, bearing, landing, angles, factor)
    return bearing, landing


def radial(radius, angle):
    return radius * math.cos(angle), radius * math.sin(angle)


def arc_points(radius, start, end):
    divisions = max(1, math.ceil(abs(end - start) / FACET))
    return tuple(radial(radius, start + (end - start) * i / divisions)
                 for i in range(divisions + 1))


def plan_geometry(settings, bearing, factor, landing=None):
    settings.checked()
    outer = settings.radius_m / factor
    inner = settings.post_radius_m / factor
    walking = settings.walking_radius_m / factor
    angles = tread_angles(settings, landing)
    curved_end = angles[-2] if landing else angles[-1]
    direction = settings.direction
    lines, arcs = [], []

    def point(radius, angle):
        return radial(radius, bearing + direction * angle)

    def arc(radius, start, end, color, hidden=False):
        if end - start <= 1e-9:
            return
        portions = math.ceil((end - start) / math.pi)
        for i in range(portions):
            a = bearing + direction * (start + (end - start) * i / portions)
            b = bearing + direction * (start + (end - start) * (i + 1) / portions)
            a, b = sorted((a, b))
            arcs.append((radius, a, b, color, hidden))

    arc(inner, 0., math.tau, COLOR)
    if settings.variant == 'start':
        limit = max(i for i, angle in enumerate(angles) if angle <= min(math.tau, curved_end))
        cut = min(settings.steps - 1, max(1, 2 * settings.steps // 3), max(0, limit - 1))
        lo = 0.
        a0, a1 = angles[cut:cut + 2]
        hi = (a0 + a1) / 2
        rail_end = hi
        arc(outer, 0., hi, COLOR)
        arc(outer, hi, min(curved_end, math.tau), 9, True)
        if landing is None and curved_end < math.tau - 1e-9:
            lines.append((point(inner, curved_end), point(outer, curved_end), 9, True))
        overhang = START_CUT_OVERHANG_M / factor
        outer_edge = outer + (POST_WIDTH_M / factor if settings.railing_kind != 'none' else 0.)
        lines.append((point(inner - overhang, hi), point(outer_edge + overhang, hi), 7, False))
    else:
        hi = curved_end
        lo = max(0., angles[-1] - math.tau) if landing else max(0., hi - math.tau)
        # With more than a turn the terminal landing occupies the final sector.
        lo = min(lo, hi)
        rail_end = hi
        arc(outer, lo, hi, COLOR)
    if settings.railing_kind != 'none':
        rail_outer = outer + POST_WIDTH_M / factor
        arc(rail_outer, lo, rail_end, COLOR)
        if rail_end - lo < math.tau - 1e-9:
            ends = (lo,) if landing and settings.variant == 'arrival' else (lo, rail_end)
            lines.extend((point(outer, a), point(rail_outer, a), COLOR, False) for a in ends)
    if landing:
        outer_side, inner_side = landing_sides(settings, bearing, landing, angles, factor)
        hidden = settings.variant == 'start'
        color = 9 if hidden else COLOR
        lines.extend((a, b, color, hidden) for a, b in (
            outer_side, inner_side, (outer_side[1], inner_side[1])))
        if settings.railing_kind != 'none':
            for side, exterior in ((outer_side, True), (inner_side, False)):
                normals = landing_rail_normals(side, direction, exterior)
                rail = tuple(add(p, mul(n, POST_WIDTH_M / factor)) for p, n in zip(side, normals))
                lines.append((*rail, color, hidden))
                lines.append((side[1], rail[1], color, hidden))
    for i, angle in enumerate(angles):
        if lo - 1e-9 <= angle <= hi + 1e-9:
            # One shared radial edge when the final revolution closes exactly.
            if i < settings.steps and abs(hi - math.tau - angle) < 1e-9:
                continue
            lines.append((point(inner, angle), point(outer, angle), COLOR, False))
    arc(walking, lo, hi, 1)
    tip = point(walking, hi)
    angle = bearing + direction * hi
    tangent = (-direction * math.sin(angle), direction * math.cos(angle))
    cap = min(.12 / factor, walking * (hi - lo) / 3)
    back = sub(tip, mul(tangent, cap))
    wing = mul(radial(1., angle), cap * .65)
    lines.extend((a, b, 1, False) for a, b in arrowhead(tip, sub(back, wing), add(back, wing)))
    if settings.variant == 'arrival':
        lines = [(a, b, LOWER_COLOR if c == COLOR else c, h) for a, b, c, h in lines]
        arcs = [(r, a, b, LOWER_COLOR if c == COLOR else c, h) for r, a, b, c, h in arcs]
    return lines, arcs


def preview_strokes(settings, bearing=0., factor=1., landing=None):
    lines, arcs = plan_geometry(settings, bearing, factor, landing)
    if landing:
        visible = []
        for a, b, color, hidden in lines:
            if not hidden:
                visible.append((a, b, color, hidden))
                continue
            length = math.dist(a, b)
            count = min(2000, max(1, math.ceil(length * factor / (DASH + GAP))))
            part = mul(sub(b, a), 1. / count)
            visible.extend((add(a, mul(part, i)), add(a, mul(part, i + DASH / (DASH + GAP))),
                            color, True) for i in range(count))
        lines = visible
    for radius, a, b, color, hidden in arcs:
        period = (DASH + GAP) / (radius * factor)
        if hidden:
            count = min(2000, max(1, math.ceil((b - a) / period)))
            period = (b - a) / count
            spans = ((a + i * period, a + (i + DASH / (DASH + GAP)) * period)
                     for i in range(count))
        else:
            spans = ((a, b),)
        for start, end in spans:
            points = arc_points(radius, start, end)
            lines.extend((p, q, color, hidden) for p, q in zip(points, points[1:]))
    return lines


def spiral_layer(settings, plan_only):
    return PLAN_LAYER if plan_only or settings.variant == 'arrival' else LAYER


def add_spiral(document, origin, bearing, settings, *, factor=None, plan_only=False, landing=None):
    if factor is None:
        factor = unit_factor(document)
    if not all(map(math.isfinite, (*origin, bearing))):
        raise ValueError('Centro o dirección de arranque no válidos.')
    lines, arcs = plan_geometry(settings, bearing, factor, landing)

    def attributes(color, hidden):
        return {'layer': '0', 'color': color, 'linetype': HIDDEN if hidden else 'CONTINUOUS',
                **({'ltscale': 1 / factor} if hidden else {})}

    data = [(1000, MARK), (1000, settings.variant), (1040, settings.radius_m / factor),
            (1040, settings.post_radius_m / factor), (1070, settings.steps), (1040, settings.angle_deg),
            (1070, settings.direction), (1040, settings.thickness_m), (1040, bearing),
            (1040, factor)]
    if settings.railing_kind != 'none' or settings.railing_height_m != 1.:
        data.extend(((1000, settings.railing_kind), (1040, settings.railing_height_m)))
    if landing:
        data.extend(((1000, LANDING_MARK), (1040, landing.depth_m),
                     (1040, landing.low_m), (1040, landing.high_m)))
    name = 'Escalera de caracol 2D' if plan_only else 'Escalera de caracol'
    return AddPlanBlock(document, name=name, prefix='ARQ_CARACOL_',
                        layer=spiral_layer(settings, plan_only), color=COLOR, origin=origin,
                        appid=PLAN_APPID if plan_only else APPID, tags=data,
                        block_xdata=START_CUT_DATA if settings.variant == 'start' else LOWER_PLAN_DATA,
                        lines=((a, b, attributes(c, h)) for a, b, c, h in lines),
                        arcs=(((0., 0.), r, math.degrees(a) % 360, math.degrees(b) % 360, attributes(c, h))
                              for r, a, b, c, h in arcs),
                        linetype=(HIDDEN, [DASH + GAP, DASH, -GAP])
                        if any(h for *_, h in (*lines, *arcs)) else None,
                        linetype_description='Escalera - contorno oculto')


@dataclass(frozen=True)
class SpiralStair:
    settings: SpiralSettings
    bearing: float
    factor: float
    matrix: object
    plan_only: bool = False
    landing: Landing | None = None
    handle: str = ''

    @property
    def angles(self):
        return tread_angles(self.settings, self.landing)

    def point(self, point):
        v = self.matrix.transform((*point, 0.))
        return v.x, v.y

    def walking_treads_m(self, factor):
        """Arc length of each regular tread on the transformed walking line."""
        radius = self.settings.walking_radius_m / self.factor
        x,y = (self.matrix.transform_direction(axis) for axis in ((radius,0.,0.),(0.,radius,0.)))
        x,y = (x.x*factor,x.y*factor),(y.x*factor,y.y*factor)
        xx,yy = math.hypot(*x),math.hypot(*y)
        cross = math.fsum(a*b for a,b in zip(x,y))
        angles = self.angles
        if self.landing is not None:
            angles = angles[:-1]
        if math.isclose(xx,yy,rel_tol=1e-8) and abs(cross)<=1e-8*xx*yy:
            return tuple(xx*(b-a) for a,b in zip(angles,angles[1:]))

        def speed(angle):
            angle = self.bearing+self.settings.direction*angle
            c,s = math.cos(angle),math.sin(angle)
            return math.hypot(*(c*b-s*a for a,b in zip(x,y)))

        lengths = []
        for a,b in zip(angles,angles[1:]):
            spans = max(1,math.ceil((b-a)/math.radians(2.)))
            h = (b-a)/spans
            lengths.append(h/6*math.fsum(
                speed(a+i*h)+4*speed(a+(i+.5)*h)+speed(a+(i+1)*h) for i in range(spans)))
        return tuple(lengths)

    def tread_rings(self, *, facets=False):
        outer = self.settings.radius_m / self.factor
        inner = self.settings.post_radius_m / self.factor
        angles = self.angles
        direction = self.settings.direction
        for index, (start, end) in enumerate(zip(angles, angles[1:]), 1):
            a, b = self.bearing + direction * start, self.bearing + direction * end
            p = tuple(map(self.point, arc_points(inner, a, b)))
            if self.landing and index == self.settings.steps:
                outer_side, inner_side = landing_sides(
                    self.settings, self.bearing, self.landing, angles, self.factor)
                ring = (*map(self.point, (*outer_side, inner_side[1])), *reversed(p))
                if facets:
                    from ezdxf.math.triangulation import mapbox_earcut_2d
                    for triangle in mapbox_earcut_2d(ring):
                        yield index, tuple(tuple(v)[:2] for v in triangle)
                else:
                    yield index, ring
                continue
            o = tuple(map(self.point, arc_points(outer, a, b)))
            if facets:
                for j in range(len(o) - 1):
                    yield index, (p[j], o[j], o[j + 1], p[j + 1])
            else:
                yield index, (*o, *reversed(p))

    def post(self):
        points = arc_points(self.settings.post_radius_m / self.factor, 0., math.tau)
        return tuple(map(self.point, points[:-1]))

    def solids(self, base, rise, *, facets=False):
        if rise <= 0.:
            return
        h = rise / self.settings.steps
        for index, ring in self.tread_rings(facets=facets):
            z = base + index * h
            yield ring, z - self.settings.thickness_m, z
        extension = (self.settings.railing_height_m
                     if self.settings.railing_kind != 'none' else 1.)
        yield self.post(), base, base + rise + extension


def spiral_data(drawing, entity):
    record = drawing.blocks[entity.dxf.name].block_record
    plan_only = record.has_xdata(PLAN_APPID)
    data = [tag.value for tag in record.get_xdata(PLAN_APPID if plan_only else APPID)]
    landing = None
    if len(data) >= 14 and data[-4] == LANDING_MARK:
        landing = Landing(*data[-3:])
        data = data[:-4]
    if len(data) not in (10, 12) or data[0] != MARK:
        raise ValueError('Datos de escalera de caracol no válidos.')
    _, variant, radius, post, steps, angle, direction, thickness, bearing, factor, *railing = data
    if not (math.isfinite(factor) and factor > 0. and math.isfinite(bearing)
            and math.isfinite(post) and post > 0.):
        raise ValueError('Datos de escalera de caracol no válidos.')
    settings = SpiralSettings(radius * factor, steps, angle, direction, thickness, variant,
                              *railing, post_radius_m=post * factor).checked()
    if landing:
        landing_sides(settings, bearing, landing, tread_angles(settings, landing), factor)
    return SpiralStair(settings,bearing,factor,entity.matrix44(),plan_only,landing,str(entity.dxf.handle))


def read_spirals(document, entity=None, *, include_plan=False):
    drawing = document.doc
    for insert in drawing.modelspace().query('INSERT') if entity is None else (entity,):
        if not _visible(drawing, insert):
            continue
        block = drawing.blocks.get(insert.dxf.name)
        if block is not None and (block.block_record.has_xdata(APPID)
                                  or include_plan and block.block_record.has_xdata(PLAN_APPID)):
            data = spiral_data(drawing, insert)
            if data.settings.variant == 'start' and (include_plan or not data.plan_only):
                yield data


def level_rise(level, levels, *, missing=None):
    """Use finished floor elevations of the next level in the same block."""
    upper = [other.elevation_m for other in levels
             if other.elevation_m > level.elevation_m and set(level.blocks).intersection(other.blocks)]
    return min(upper) - level.elevation_m if upper else (level.height_m if missing is None else missing)


def rise_for(sources, index):
    current = sources[index]
    if getattr(current, 'spiral_rise_m', None) is not None:
        return current.spiral_rise_m
    if hasattr(current, 'level') and current.level is not None:
        return level_rise(current.level, (s.level for s in sources if s.level is not None))
    if index + 1 < len(sources):
        return current.height_m + sources[index + 1].slab_depth_m
    return current.height_m


def section_pieces(spiral, cut, factor, base, rise):
    from .planar_geometry import intervals

    for ring, low, high in spiral.solids(base, rise):
        for a, b in intervals(cut, ring, factor):
            yield a, b, low, low, high


def projection(spiral, factor, base, rise, transform, *, section=False):
    from .stair_railings import clip_prism, prism_faces

    pieces, faces, strokes = [], [], []

    def point(p, z):
        return transform(mul(p, factor), z)

    for ring, low, high in spiral.solids(base, rise, facets=True):
        top = tuple(point(p, high) for p in ring)
        bottom = tuple(point(p, low) for p in ring)
        if section:
            top, bottom = clip_prism(top, bottom)
        if top:
            pieces.extend(projection_pieces(top, bottom))
            faces.extend(prism_faces(top, bottom))
    for ring, _, high in spiral.solids(base, rise):
        strokes.extend((point(a, high), point(b, high))
                       for a, b in zip(ring, (*ring[1:], ring[0])))
    return outline(pieces), faces, strokes


def draw_spirals(drawing, stairs, factor, base, rise):
    from .isometric import _prism
    from .spiral_railings import rail_components
    from .stair_railings import draw_components

    for stair in stairs:
        for index, (ring, low, high) in enumerate(stair.solids(base, rise), 1):
            _prism(drawing, tuple(mul(p, factor) for p in ring), low, high,
                   smooth=True, structural=False)
            if stair.landing and index == stair.settings.steps:
                sides = landing_sides(stair.settings, stair.bearing, stair.landing,
                                      stair.angles, stair.factor)
                for side in sides:
                    for p in side:
                        xy = mul(stair.point(p), factor)
                        drawing.line((*xy, low), (*xy, high))
        draw_components(drawing, rail_components(stair, factor, base, rise))
