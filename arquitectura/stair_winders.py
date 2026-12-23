# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan geometry of subdivided quarter-turn and return-stair landings."""
import math

PATTERNS = (
    ('1 · Meseta', 'one'),
    ('2 · División central', 'two'),
    ('3 · Diagonal en la segunda mitad', 'three-exit'),
    ('3 · Diagonal en la primera mitad', 'three-entry'),
    ('4 · Dos diagonales', 'four'),
    ('5 · Abanico simétrico', 'five'),
    ('6 · Abanico simétrico', 'six'),
)
_ANGLES = {
    'one': (),
    'two': (.5,),
    'three-exit': (.5,.75),
    'three-entry': (.25,.5),
    'four': (.25,.5,.75),
    'five': tuple(i/5 for i in range(1,5)),
    'six': tuple(i/6 for i in range(1,6)),
}


def _division_angles(pattern):
    try:
        return _ANGLES[pattern]
    except (KeyError,TypeError) as exc:
        raise ValueError('División del descanso no válida.') from exc


def division_count(pattern):
    return len(_division_angles(pattern))+1


def three_landing_patterns(first, second):
    """Keep both landing positions when either quarter turn is divided."""
    first, second = first or 'one', second or 'one'
    return (None, None) if first == second == 'one' else (first, second)


def pattern_combo(parent, selected='one'):
    from PySide6.QtWidgets import QComboBox

    combo = QComboBox(parent)
    for label,key in PATTERNS:
        combo.addItem(label,key)
    combo.setCurrentIndex(combo.findData(selected))
    return combo


def landing_cells(first_end, second_start, first_axis, width, pattern, *, anchored=False, outer=None):
    """Return the division rays and cell outlines in the ascent order."""
    from .intelligent_stairs import add, mul, sub

    pivot = mul(add(first_end,second_start),.5)
    span = math.dist(first_end,second_start)
    across = mul(sub(second_start,first_end),(span+width)/(2*span*width))
    if anchored:
        # Inner longitudinal edge at the flight ends; the landing depth and
        # both outer faces grow outwards with the wider flight.
        south,north = outer or (width/2,width/2)
        def anchored_edge(station):
            exact = {0.:(0.,-1.),.25:(1.,-1.),.5:(1.,0.),.75:(1.,1.),1.:(0.,1.)}
            if station in exact:
                u,v = exact[station]
            else:
                angle = math.pi*station
                u,v = math.sin(angle),-math.cos(angle)
                radius = max(u,abs(v)); u,v = u/radius,v/radius
            along = width*u
            side = (span/2+south)*v if v<0 else (span/2+north)*v
            return add(pivot,add(mul(first_axis,along),
                                 mul(sub(second_start,first_end),side/span)))
        stops = (0.,*_division_angles(pattern),1.)
        cuts = tuple((pivot,anchored_edge(station)) for station in stops[1:-1])
        cells = tuple((pivot,anchored_edge(a),*(anchored_edge(c) for c in (.25,.75) if a<c<b),anchored_edge(b))
                      for a,b in zip(stops,stops[1:]))
        return cuts,cells
    divisions = _division_angles(pattern)

    def edge(station):
        # Snap the axes/corners of the rectangular landing to avoid tiny slivers.
        exact = {0.:(0.,-1.),.25:(1.,-1.),.5:(1.,0.),.75:(1.,1.),1.:(0.,1.)}
        if station in exact:
            u,v = exact[station]
        else:
            angle = math.pi*station
            u,v = math.sin(angle),-math.cos(angle)
            radius = max(u,abs(v))
            u,v = u/radius,v/radius
        return add(pivot,add(mul(first_axis,width*u),mul(across,width*v)))

    stops = (0.,*divisions,1.)
    cuts = tuple((pivot,edge(station)) for station in divisions)
    cells = tuple((pivot,edge(a),*(edge(c) for c in (.25,.75) if a<c<b),edge(b))
                  for a,b in zip(stops,stops[1:]))
    return cuts,cells


def landing_for_flights(first_end, second_start, incoming, outgoing, width, pattern, *, base_width=None, outer=None):
    """Match the landing to the two straight-flight centre lines."""
    from .intelligent_stairs import add, dot, mul, sub

    delta = sub(second_start,first_end)
    tolerance = width*1e-6
    span_width = base_width or width
    cosine = dot(incoming,outgoing)
    if cosine < -.999999:
        if abs(dot(incoming,delta))<=tolerance and math.hypot(*delta)>=span_width-tolerance:
            return landing_cells(first_end,second_start,incoming,width,pattern,anchored=base_width is not None,outer=outer)
    elif abs(cosine)<=1e-6:
        corner = add(first_end,mul(add(incoming,outgoing),span_width/2))
        if math.dist(corner,second_start)<=tolerance:
            return quarter_cells(first_end,incoming,outgoing,width,pattern,biased=True,pivot_offset=base_width/2 if base_width is not None else None)
    raise ValueError('Los tramos no coinciden con el descanso dividido.')


def _anchored(stair,i):
    if not stair.flight_widths:return {}
    return {'base_width':stair.width,
            'outer':tuple(stair.width_for(j)-stair.width/2 for j in (i,i+1))}

def model_landing(stair):
    from .intelligent_stairs import add, dot, mul, unit

    a,b,_,_ = stair.flights[0]
    c,d,_,leg = stair.flights[1]
    if stair.terminal_quarter:
        incoming, outgoing = unit(a,b), unit(*stair.route[leg])
        exit_center = add(b,mul(add(incoming,outgoing),stair.width/2))
        if (abs(dot(incoming,outgoing))>1e-6 or math.dist(c,exit_center)>stair.width*1e-6):
            raise ValueError('Los tramos no coinciden con el giro final de 90 grados.')
        return quarter_cells(b,incoming,outgoing,max(stair.width_for(0),stair.width_for(1)),stair.landing_pattern,pivot_offset=stair.width/2 if stair.flight_widths else None)
    return landing_for_flights(b,c,unit(a,b),unit(c,d),max(stair.width_for(0),stair.width_for(1)),stair.landing_pattern,**_anchored(stair,0))


def quarter_cells(first_end, incoming, outgoing, width, pattern, *, biased=False, pivot_offset=None):
    """Split the square 90° turn from its inside corner."""
    from .intelligent_stairs import add, mul

    count = division_count(pattern)
    pivot = add(first_end,mul(outgoing,width/2 if pivot_offset is None else pivot_offset))

    def edge(station):
        if station in (0.,.5,1.):
            x,y = {0.:(1.,0.), .5:(1.,1.), 1.:(0.,1.)}[station]
        else:
            angle = station*math.pi/2
            x,y = math.cos(angle),math.sin(angle)
            scale = max(x,y)
            x,y = x/scale,y/scale
        return add(pivot,add(mul(outgoing,-width*x),mul(incoming,width*y)))

    stops = ((0.,*_division_angles(pattern),1.) if biased and count==3
             else tuple(i/count for i in range(count+1)))
    cuts = tuple((pivot,edge(station)) for station in stops[1:-1])
    cells = tuple((pivot,edge(a),*( (edge(.5),) if a<.5<b else ()),edge(b))
                  for a,b in zip(stops,stops[1:]))
    return cuts,cells


def quarter_combo(parent, selected='one'):
    from PySide6.QtWidgets import QComboBox

    combo = QComboBox(parent)
    for count,key in enumerate(('one','two','three-entry','four','five','six'),1):
        combo.addItem('1 · Meseta' if count == 1 else f'{count} · Peldaños de giro',key)
    combo.setCurrentIndex(combo.findData(selected))
    return combo


def model_landings(stair):
    from .intelligent_stairs import add, dot, mul, unit

    first = model_landing(stair)
    pattern = stair.exit_landing_pattern
    if pattern is None:
        return (first,)
    a,b,_,_ = stair.flights[1]
    c,d,_,leg = stair.flights[2]
    incoming = unit(a,b)
    if len(stair.route)==3:
        return first,landing_for_flights(b,c,incoming,unit(c,d),max(stair.width_for(1),stair.width_for(2)),pattern,**_anchored(stair,1))
    outgoing = unit(*stair.route[leg])
    transfer = add(b,mul(add(incoming,outgoing),stair.width/2))
    if (abs(dot(incoming,outgoing))>1e-6 or
            dot(outgoing,unit(stair.flights[0][1],a))<.999999
            or math.dist(c,transfer)>stair.width*1e-6):
        raise ValueError('El descanso de salida exige un giro de 90 grados hacia el exterior.')
    return first,quarter_cells(b,incoming,outgoing,max(stair.width_for(1),stair.width_for(2)),pattern,pivot_offset=stair.width/2 if stair.flight_widths else None)
