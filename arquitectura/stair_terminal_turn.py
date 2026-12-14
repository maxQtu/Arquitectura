# SPDX-License-Identifier: GPL-3.0-or-later
"""A straight flight ending in a square 90-degree turn."""
import math

from .intelligent_stairs import add, dot, mul, sub, unit
from .stair_winders import quarter_cells
from .stairrun import COLOR, arrowhead, stair_geometry

COMMAND = 'ARCHSTAIRTERMINALTURN'
PLAN_COMMAND = 'ARCHSTAIR2DTERMINALTURN'
DEFAULT_PATTERN = 'three-entry'


def terminal_geometry(start, turn, side_point, width, tread, alignment=0, *, landing_pattern=DEFAULT_PATTERN):
    n, _ = stair_geometry(start, turn, width, tread, alignment)
    origin = tuple(map(float, start[:2]))
    u = unit(origin, tuple(map(float, turn[:2])))
    left = (-u[1], u[0])
    half = width / 2
    offset = alignment * half
    lateral = dot(sub(side_point, origin), left) - offset
    if not math.isfinite(lateral) or abs(lateral) <= width * 1e-8:
        raise ValueError('Marca a qué lado del eje gira la escalera.')
    v = left if lateral > 0 else mul(left, -1)
    a = n * tread

    def p(x, y):
        return add(add(origin, mul(left, offset)), add(mul(u, x), mul(v, y)))

    perimeter = (p(0, -half), p(a + width, -half), p(a + width, half), p(0, half))
    lines = [(start, end, COLOR) for start, end in zip(perimeter, (*perimeter[1:], perimeter[0]))]
    lines.extend((p(i * tread, -half), p(i * tread, half), COLOR) for i in range(1, n + 1))
    cuts, _ = quarter_cells(p(a, 0), u, v, width, landing_pattern)
    lines.extend((start, end, COLOR) for start, end in cuts)
    first, corner, tip = p(0, 0), p(a + half, 0), p(a + half, half)
    back = min(width * .2, tread * .8)
    wing = min(width * .15, back * .75)
    head = arrowhead(tip, p(a + half - wing, half - back), p(a + half + wing, half - back))
    lines.extend((start, end, 1) for start, end in ((first, corner), (corner, tip), *head))
    if any(start == end or not all(map(math.isfinite, start + end)) for start, end, _ in lines):
        raise ValueError('Dimensiones demasiado pequeñas para las coordenadas del dibujo.')
    # The second leg is the exit edge of the winding square, with zero
    # straight treads. The final riser is still part of the full ascent.
    return n, 0, tuple(lines)
