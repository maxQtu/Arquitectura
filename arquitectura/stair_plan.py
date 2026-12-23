# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan representations shared by the two stair catalogues."""
import math

from ezdxf.entities import Line

from .intelligent_stairs import APPID as MODEL_APPID, add, dot, flight_offsets, mul, route_offsets as _route_offsets, stair_from_tags, sub, tags, unit
from .plan_blocks import AddPlanBlock
from .stair_railings import offset_path, plan_accessories
from .stairrun import COLOR, LAYER as MODEL_LAYER, arrowhead

LAYER = 'ARQ-ESCALERAS-2D'
APPID = 'INGECAD_ARCH_STAIR_2D'
DISPLAY_APPID = 'INGECAD_ARCH_STAIR_DISPLAY'
START_CUT_APPID = 'INGECAD_ARCH_STAIR_START_CUT'
START_CUT_DATA = ((START_CUT_APPID, ((1000, 'transverse-v1'),)),)
START_CUT_OVERHANG_M = .05
# ACI 9 is the standard light grey (192,192,192). Unlike Inicio,
# the portion seen from below uses continuous lines.
LOWER_COLOR = 9
LOWER_PLAN_APPID = 'INGECAD_ARCH_STAIR_LOWER_PLAN'
LOWER_PLAN_DATA = ((LOWER_PLAN_APPID, ((1000, 'grey-v1'),)),)
PREFIX = 'ARQ_ESCALERA2D_'
HIDDEN = 'ARQ-ESCALERA-OCULTO'
DASH = .25
GAP = .15
VARIANTS = (('Inicio', 'start'), ('Intermedio', 'middle'), ('Llegada', 'arrival'))
MODEL_VARIANTS = (('Completa (3D)', 'complete'), *VARIANTS[:2], ('Llegada (solo planta)', 'arrival'))


class StairPlan:
    def __init__(self, segments, counts, width, tread, *, landing_pattern=None, exit_landing_pattern=None, flight_widths=None):
        self.segments = tuple(segments)
        self.counts = counts
        self.width = width
        self.flight_widths = tuple(flight_widths) if flight_widths else ()
        self.tread = tread
        self.landing_pattern = landing_pattern
        self.exit_landing_pattern = exit_landing_pattern
        from .stair_winders import division_count
        self.landing_risers = tuple(division_count(pattern)-1 for pattern in
                                   (landing_pattern,exit_landing_pattern) if pattern is not None)
        self.riser_count = sum(count+1 for count in counts)+sum(self.landing_risers)
        red = [(a, b) for a, b, color in self.segments if color == 1]
        self.route = (red[0][0], *(b for _, b in red[:-3]))
        self.flights = []
        if len(counts) == 1:
            legs = (0,)
        elif len(counts) == 2:
            legs = (0, len(self.route) - 2)
        else:
            legs = (0,2,3) if len(self.route)==5 else (0,1,2)
        for i, (leg, count) in enumerate(zip(legs, counts)):
            start, end = self.route[leg:leg + 2]
            direction = unit(start, end)
            if i and i == len(counts) - 1:
                start = sub(end, mul(direction, count * tread))
            elif i:
                start = add(start, mul(direction, self.width / 2))
            self.flights.append((leg, start, direction, count))

    def width_for(self, index):
        return self.flight_widths[index] if self.flight_widths else self.width

    def route_offsets(self):
        route=tuple(zip(self.route,self.route[1:]))
        flights=tuple((start,start,count,leg) for leg,start,_,count in self.flights)
        widths=self.flight_widths or tuple(self.width for _ in flights)
        return _route_offsets(route,flights,self.width,widths)

    def offsets_for(self,index):
        route=tuple(zip(self.route,self.route[1:]))
        flights=tuple((start,start,count,leg) for leg,start,_,count in self.flights)
        widths=self.flight_widths or tuple(self.width for _ in flights)
        return flight_offsets(route,flights,self.width,widths)[index]

    def route_widths(self):
        return tuple(left+right for left,right in self.route_offsets())

    def centered_route(self):
        """Walking line through the real centre of each (possibly widened)
        flight. The stored route stays on the general-width centre line so
        the inner face remains anchored; only the drawing shifts outwards
        by half the extra width."""
        offsets = self.route_offsets()
        if all(abs(left-right) <= 1e-12 for left, right in offsets):
            return self.route
        from .stair_railings import offset_path_widths
        shifts = [(left-right)/2 for left, right in offsets]
        points = list(offset_path_widths(self.route, shifts))
        # Keep the ends at the stair faces: shift across, never along.
        for index, leg in ((0, 0), (-1, len(self.route)-2)):
            direction = unit(*self.route[leg:leg+2])
            normal = (-direction[1], direction[0])
            points[index] = add(self.route[index], mul(normal, shifts[leg]))
        return tuple(points)

    def _display_segments(self, segments):
        """Segments with the red walking line and arrow centred on the
        actual width of each flight (metadata route untouched)."""
        centered = self.centered_route()
        if centered == self.route:
            return segments
        out = [(a, b, color) for a, b, color in segments if color != 1]
        out.extend((a, b, 1) for a, b in zip(centered, centered[1:]))
        direction = unit(*self.route[-2:])
        normal = (-direction[1], direction[0])
        tip = centered[-1]
        width = self.route_widths()[-1]
        back = sub(tip, mul(direction, min(width * .2, self.tread * .8)))
        wing = mul(normal, min(width * .15, self.tread * .6))
        out.extend((a, b, 1) for a, b in arrowhead(tip, sub(back, wing), add(back, wing)))
        return tuple(out)

    def _cut_vector(self, leg, direction):
        normal = (-direction[1], direction[0])
        if len(self.route) == 2:
            later_side = -1
        else:
            before, after = (leg - 1, leg) if leg else (0, 1)
            incoming = unit(*self.route[before:before + 2])
            outgoing = unit(*self.route[after:after + 2])
            turn = incoming[0] * outgoing[1] - incoming[1] * outgoing[0]
            later_side = -1 if turn > 0 else 1
        return add(mul(direction, self.tread), mul(normal, later_side * self.route_widths()[leg]))

    def _cut_line(self, leg, tip, direction):
        normal = (-direction[1], direction[0])
        if len(self.route) == 2:
            later_side = -1
        else:
            before, after = (leg - 1, leg) if leg else (0, 1)
            incoming = unit(*self.route[before:before + 2])
            outgoing = unit(*self.route[after:after + 2])
            turn = incoming[0] * outgoing[1] - incoming[1] * outgoing[0]
            later_side = -1 if turn > 0 else 1
        left,right = self.route_offsets()[leg]
        ends=[]
        for sign in (1,-1):
            side = left if sign*later_side>0 else -right
            ends.append(add(add(tip,mul(direction,sign*self.tread/2)),mul(normal,side)))
        return tuple(ends)

    def cut_at(self, point=None, *, variant='middle', factor=1.):
        """Return the flight and zero-based tread interval at the cut."""
        if point is None:
            total = sum(self.counts)
            index = min(total - 1, int(2 * total / 3))
            for flight, count in enumerate(self.counts):
                if index < count:
                    return flight, index
                index -= count

        candidates = []
        for flight, (leg, start, direction, count) in enumerate(self.flights):
            if not count:
                continue
            station = dot(sub(point, start), direction) / self.tread
            if not math.isfinite(station):
                raise ValueError('Posición de corte no válida.')
            index = max(0, min(count - 1, math.floor(station)))
            tip = add(start, mul(direction, (index + .5) * self.tread))
            if variant == 'start':
                normal = (-direction[1], direction[0])
                marker = mul(normal, self.route_widths()[leg] + 2 * START_CUT_OVERHANG_M / factor)
            else:
                marker = self._cut_vector(leg, direction)
            # Compare neighbouring intervals near the marker's side edges.
            for interval in range(max(0, index - 1), min(count, index + 2)):
                center = add(tip, mul(direction, (interval - index) * self.tread))
                fraction = max(-.5, min(.5, dot(sub(point, center), marker) / dot(marker, marker)))
                candidates.append((math.dist(point, add(center, mul(marker, fraction))), flight, interval))
        _, flight, index = min(candidates)
        return flight, index

    def _middle_strokes(self, segments, leg, normal, cut_line, factor):
        """Colour the ascent prefix, splitting any outline across the cut.

        Use the actual swept footprint of the preceding route, rather than
        an infinite cutting plane (which would incorrectly grey a parallel
        return flight). Shared edges remain visible if they bound the ascent.
        """
        from .roof_openings import cuts
        from .roofs import _contains

        a, b = cut_line
        right, left = (a, b) if dot(sub(b, a), normal) > 0 else (b, a)
        from .stair_railings import offset_path_widths
        offsets=self.route_offsets()
        left_edge = offset_path_widths(self.route, [left for left,_ in offsets])
        right_edge = offset_path_widths(self.route, [-right for _,right in offsets])
        visible = (*left_edge[:leg + 1], left, right, *right_edge[:leg + 1][::-1])
        eps = max(self.tread * 1e-8, 1e-8 / factor)
        for a, b, color in segments:
            if color != COLOR:
                yield a, b, color, False
                continue
            delta = sub(b, a)
            # Keep original coordinates for unsplit segments and join
            # consecutive same-colour pieces to avoid needless DXF entities.
            events = cuts(a, b, (visible,), eps)
            pieces = []
            for lo, hi in zip(events, events[1:]):
                point = add(a, mul(delta, (lo + hi) / 2))
                shade = COLOR if _contains(visible, point, eps) else LOWER_COLOR
                if pieces and pieces[-1][2] == shade:
                    pieces[-1] = (pieces[-1][0], hi, shade)
                else:
                    pieces.append((lo, hi, shade))
            for lo, hi, shade in pieces:
                p = a if lo == 0. else add(a, mul(delta, lo))
                q = b if hi == 1. else add(a, mul(delta, hi))
                if p != q:
                    yield p, q, shade, False

    def strokes(self, variant, cut=None, *, factor=1., railing_side='none', handrail_side='none'):
        """Return start point, end point, ACI colour and hidden-line flag."""
        divided=any(p not in (None,'one') for p in (self.landing_pattern,self.exit_landing_pattern))
        full = self.segments
        if variant in ('arrival', 'complete'):
            accessories = plan_accessories(full, self.width, factor, railing_side, handrail_side, divided=divided, route_offsets=self.route_offsets())
            return tuple((a, b, LOWER_COLOR if variant == 'arrival' and color == COLOR else color, False)
                         for a, b, color in self._display_segments(full) + accessories)

        flight, index = self.cut_at() if cut is None else cut
        leg, start, direction, _ = self.flights[flight]
        normal = (-direction[1], direction[0])
        left_off,right_off = self.offsets_for(flight)
        tip = add(start, mul(direction, (index + .5) * self.tread))
        if variant == 'start':
            right, left = sub(tip, mul(normal, right_off)), add(tip, mul(normal, left_off))
            overhang = mul(normal, START_CUT_OVERHANG_M / factor)
            cut_line = sub(right, overhang), add(left, overhang)
        else:
            # The diagonal for Intermedio spans one tread.
            cut_line = self._cut_line(leg, tip, direction)
        head_length = min(self.width_for(flight) * .20, self.tread * .5)
        wing = mul(normal, min(self.width_for(flight) * .15, head_length * .75))
        # Arrow centred on the real width of this flight, like the
        # walking line; the cut line already spans the actual faces.
        display_tip = add(tip, mul(normal, (left_off-right_off)/2))
        back = sub(display_tip, mul(direction, head_length))
        head = arrowhead(display_tip, sub(back, wing), add(back, wing))
        original_back = sub(tip, mul(direction, head_length))
        original_head = arrowhead(tip, sub(original_back, wing), add(original_back, wing))

        if variant == 'middle':
            accessories = plan_accessories(full, self.width, factor, railing_side, handrail_side, divided=divided, route_offsets=self.route_offsets())
            strokes = list(self._middle_strokes(self._display_segments(full) + accessories, leg, normal, cut_line, factor))
        elif variant == 'start':
            strokes = []
            def draw(points, color=COLOR, hidden=False):
                strokes.extend((a, b, color, hidden) for a, b in zip(points, points[1:])
                               if math.dist(a, b) > self.tread * 1e-8)

            ends = []
            from .stair_railings import offset_path_widths
            for side, edge in ((-1, right), (1, left)):
                outline = offset_path_widths(self.route, [left if side>0 else -right for left,right in self.route_offsets()])
                draw((*outline[:leg + 1], edge))
                draw((edge, *outline[leg + 1:]), 9, True)
                ends.append(outline[-1])
            draw(ends, 9, True)

            for i, (_, origin, axis, count) in enumerate(self.flights[:flight + 1]):
                lo,ro = self.offsets_for(i)
                n=(-axis[1], axis[0])
                for step in range((index if i == flight else count) + 1):
                    center = add(origin, mul(axis, step * self.tread))
                    draw((sub(center, mul(n,ro)), add(center, mul(n,lo))))

            from .stair_winders import landing_for_flights, quarter_cells
            for i, pattern in enumerate((self.landing_pattern,self.exit_landing_pattern)[:flight]):
                if pattern is not None:
                    _,start,axis,count = self.flights[i]
                    end = add(start,mul(axis,count*self.tread))
                    _,next_start,next_axis,_ = self.flights[i+1]
                    anchored = ({'pivot_offset':self.width/2} if self.flight_widths else {})
                    if i==1 and len(self.route)==5:
                        cuts,_ = quarter_cells(end,axis,next_axis,max(self.width_for(i),self.width_for(i+1)),pattern,**anchored)
                    else:
                        extra = ({'base_width':self.width,'outer':tuple(self.width_for(j)-self.width/2 for j in (i,i+1))}
                                 if self.flight_widths else {})
                        cuts,_ = landing_for_flights(end,next_start,axis,next_axis,max(self.width_for(i),self.width_for(i+1)),pattern,**extra)
                    for a,b in cuts:
                        draw((a,b))

            draw((*self.centered_route()[:leg + 1], display_tip), 1)
            # Accessories offset from the stored (general-width) route, so
            # hand them that route, not the centred drawing of it.
            visible = tuple((a, b, color) for a, b, color, hidden in strokes
                            if not hidden and color != 1)
            visible += tuple((a, b, 1) for a, b in zip((*self.route[:leg + 1], tip),
                                                       (*self.route[1:leg + 1], tip)))
            visible += tuple((a, b, 1) for a, b in original_head)
            accessories = plan_accessories(visible, self.width, factor, railing_side, handrail_side, divided=divided, route_offsets=self.route_offsets())
            strokes.extend((*stroke, False) for stroke in accessories)
        else:
            raise ValueError('Variante de escalera 2D no válida.')

        strokes.extend((a, b, 1, False) for a, b in head)
        strokes.append((*cut_line, 7, False))
        return tuple(strokes)


def segments_for_widths(flights, route, widths, tread, base_width=None):
    """Plan strokes anchored on the inner face: centre lines, counts and
    tread stay, extra width grows outwards enlarging the opening."""
    from .stair_railings import offset_path_widths
    base = widths[0] if base_width is None else base_width
    # Normalise flight ends: middle flights start at the general-width
    # landing edge, not half their own (wider) width along the route.
    fixed=[]
    for i,(a,b,n,leg) in enumerate(flights):
        if n:
            u=unit(a,b)
            if i and i<len(flights)-1:
                a=add(route[leg][0],mul(u,base/2)); b=add(a,mul(u,n*tread))
            elif i:
                a=sub(b,mul(u,n*tread))
            else:
                b=add(a,mul(u,n*tread))
        fixed.append((a,b,n,leg))
    flights=tuple(fixed)
    offsets=_route_offsets(route,flights,base,widths)
    lines=[]
    def seg(a,b,c=COLOR):
        if math.dist(a,b)>1e-12: lines.append((a,b,c))
    points=(route[0][0],)+tuple(b for _,b in route)
    left=offset_path_widths(points,[lo for lo,_ in offsets])
    right=offset_path_widths(points,[-ro for _,ro in offsets])
    for outline in (left,right):
        for a,b in zip(outline,outline[1:]): seg(a,b)
    seg(left[0],right[0])
    per_flight=flight_offsets(route,flights,base,widths)
    for i,(a,b,n,leg) in enumerate(flights):
        if not n:
            continue
        u=unit(a,b); normal=(-u[1],u[0]); lo,ro=per_flight[i]
        for j in range(n+1):
            c=add(a,mul(sub(b,a),j/n))
            seg(add(c,mul(normal,lo)),sub(c,mul(normal,ro)))
    for a,b in route: seg(a,b,1)
    a,b,n,leg=flights[-1]
    u=unit(a,b) if n else unit(*route[leg])
    tip=b if n else route[leg][1]
    back=sub(tip,mul(u,min(widths[-1]*.2,tread*.8)))
    head=min(widths[-1]*.15,tread*.6)
    v=mul((-u[1],u[0]),head)
    for x,y in arrowhead(tip,sub(back,v),add(back,v)): seg(x,y,1)
    return tuple(lines)


def plan_stair_data(entity, record):
    """Read the plant-only block written by dev191.10 and later."""
    data = record.get_xdata(APPID)
    if data and data[-1] == (1000, 'arrival'):
        return stair_from_tags(entity, data[:-1]), 'arrival', None
    model = stair_from_tags(entity, data[:-3])
    variant, cut = _decode_cut_style(data[-3:], model)
    return model, variant, cut


def projected_stair_style(record, model):
    if not record.has_xdata(DISPLAY_APPID):
        return None
    return _decode_cut_style(record.get_xdata(DISPLAY_APPID), model)


def _decode_cut_style(data, model):
    if (len(data) == 3 and data[0].code == 1000 and data[0].value in ('start', 'middle')
            and data[1].code == data[2].code == 1070):
        flight, index = data[1].value - 1, data[2].value - 1
        if 0 <= flight < len(model.flights) and 0 <= index < model.flights[flight][2]:
            return data[0].value, (flight, index)
    raise ValueError('Datos de corte de escalera no válidos.')


def preview_entities(strokes, factor, *, projected=False):
    layer = MODEL_LAYER if projected else LAYER
    # The custom linetype may not exist in the drawing until insertion.
    for a, b, color, hidden in strokes:
        if not hidden:
            yield Line.new(dxfattribs={'start': a, 'end': b, 'layer': layer, 'color': color})
            continue
        length = math.dist(a, b)
        count = min(3000, max(1, round(length * factor / (DASH + GAP))))
        axis = unit(a, b)
        period = length / count
        dash = period * DASH / (DASH + GAP)
        for i in range(count):
            start = add(a, mul(axis, i * period))
            end = b if count == 1 else add(start, mul(axis, dash))
            yield Line.new(dxfattribs={'start': start, 'end': end, 'layer': layer, 'color': color})


def add_stair_plan(document, plan, variant, cut, *, factor, thickness_m, rise_m,
                   railing_side, railing_height_m, handrail_side, railing_kind, projected=False,local_rise=False,slab_start=False):
    if variant in ('start', 'middle') and cut is None:
        cut = plan.cut_at()
    if variant == 'complete' and not projected:
        raise ValueError('Esta escalera pertenece al catálogo 2D.')
    strokes = plan.strokes(variant, cut, factor=factor, railing_side=railing_side,
                          handrail_side=handrail_side)
    origin = plan.route[0]
    lines = (
        (sub(a, origin), sub(b, origin), {
            'layer': '0', 'color': color, 'linetype': HIDDEN if hidden else 'CONTINUOUS',
            **({'ltscale': 1 / factor} if hidden else {}),
        })
        for a, b, color, hidden in strokes
    )
    data = tags(plan.segments, origin, plan.counts, plan.width, plan.tread, thickness_m,
                rise_m, railing_side, railing_height_m, handrail_side, railing_kind,
                landing_pattern=plan.landing_pattern,exit_landing_pattern=plan.exit_landing_pattern,local_rise=local_rise,slab_start=slab_start,flight_widths=plan.flight_widths or None)
    style_tags = ((1000, variant), (1070, cut[0] + 1), (1070, cut[1] + 1)) if cut is not None else ((1000, variant),)
    label = 'Completa' if variant == 'complete' else next(label for label,key in VARIANTS if key == variant)
    family = ''
    if plan.landing_pattern is not None:
        family = (' con giro final de 90°' if len(plan.counts)==2 and plan.counts[-1]==0
                  else ' de tres tramos' if len(plan.counts)==3 and len(plan.route)==4
                  else ' de dos tramos' if len(plan.route)==3 else ' ida y vuelta')
    linetype = (HIDDEN, [DASH + GAP, DASH, -GAP]) if variant == 'start' else None
    display_data = ((DISPLAY_APPID, style_tags),) if projected and variant != 'complete' else ()
    if variant == 'start':
        display_data += START_CUT_DATA
    elif variant in ('middle', 'arrival'):
        display_data += LOWER_PLAN_DATA
    if projected and variant != 'arrival':
        # Keep the regular model metadata intact for sections and elevations.
        # The block record owns the display style across copies, edits and XREFs.
        return AddPlanBlock(document, name=f'Escalera 3D{family} · {label}', prefix='ARQ_ESCALERA_',
                            layer=MODEL_LAYER, color=COLOR, origin=origin, lines=lines,
                            appid=MODEL_APPID, tags=data, block_xdata=display_data,
                            linetype=linetype, linetype_description='Escalera - contorno oculto')
    return AddPlanBlock(document, name=f'Escalera 2D{family} · {label}', prefix=PREFIX, layer=LAYER,
                        color=COLOR, origin=origin, lines=lines, appid=APPID, tags=(*data, *style_tags),
                        block_xdata=display_data,
                        linetype=linetype, linetype_description='Escalera - contorno oculto')
