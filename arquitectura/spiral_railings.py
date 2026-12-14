# SPDX-License-Identifier: GPL-3.0-or-later
"""Side-mounted railing geometry following the spiral's outer tread edge."""
from bisect import bisect_right
import math

from .intelligent_stairs import add, mul, sub
from .railings import BALUSTER_SPACING
from .spiral_stairs import FACET, landing_rail_normals, landing_sides, radial
from .stair_railings import GLASS_THICKNESS_M, POST_WIDTH_M


def rail_components(stair, factor, base, rise):
    settings = stair.settings
    if rise <= 0. or settings.railing_kind == 'none':
        return
    angles = stair.angles
    curved = angles[:-1] if stair.landing else angles
    sweep = curved[-1]
    height = settings.railing_height_m
    cap = min(.03, height / 5)
    lower = min(.06, height / 4)
    h = rise / settings.steps
    radius = settings.radius_m + POST_WIDTH_M / 2

    def point(radius_m, angle):
        local = radial(radius_m / stair.factor, stair.bearing + settings.direction * angle)
        return mul(stair.point(local), factor)

    def ring(a, b, width):
        outer, inner = radius + width / 2, radius - width / 2
        return (point(outer, a), point(outer, b), point(inner, b), point(inner, a))

    def pitch(angle):
        i = min(len(angles) - 2, bisect_right(angles, angle) - 1)
        progress = (angle - angles[i]) / (angles[i + 1] - angles[i])
        return base + h * min(settings.steps, i + 1 + progress)

    def member(a, b, width, lo, hi, start=False, end=False):
        z, Z = pitch(a), pitch(b)
        return (ring(a, b, width), (z + lo, Z + lo, Z + lo, z + lo),
                (z + hi, Z + hi, Z + hi, z + hi), start, end)

    stations = [0.]
    for start, end in zip(curved, curved[1:]):
        divisions = max(1, math.ceil((end - start) / FACET))
        stations.extend(start + (end - start) * i / divisions for i in range(1, divisions + 1))
    glass = settings.railing_kind == 'cristal'
    solids = []
    for i, (a, b) in enumerate(zip(stations, stations[1:])):
        start, end = i == 0, i == len(stations) - 2 and stair.landing is None
        solids.extend((member(a, b, POST_WIDTH_M, height - cap, height, start, end),
                       member(a, b, POST_WIDTH_M, lower, lower + cap, start, end)))
        if glass:
            solids.append(member(a, b, GLASS_THICKNESS_M, lower + cap, height - cap, start, end))
    if glass:
        yield solids, ()
        if stair.landing:
            yield from landing_rails(stair, factor, base + rise, cap, lower)
        return

    # End posts and intermediate supports share the helical profiles.
    # Place the feet at the actual tread edge, below the top of the tread.
    total_length = sweep * radius
    bays = max(1, min(2000, math.ceil(total_length / 2.)))
    post_angle = POST_WIDTH_M / radius
    for i in range(bays + 1):
        angle = sweep * i / bays
        a = min(max(0., angle - post_angle / 2), max(0., sweep - post_angle))
        b = min(sweep, a + post_angle)
        index = min(settings.steps, bisect_right(angles, (a + b) / 2))
        foot = base + h * index - settings.thickness_m
        top = (pitch(a) + height, pitch(b) + height, pitch(b) + height, pitch(a) + height)
        solids.append((ring(a, b, POST_WIDTH_M), (foot,) * 4, top, True, True))

    bars = []
    for i in range(bays):
        distance = sweep / bays
        start, end = i * distance + post_angle, (i + 1) * distance - post_angle
        count = min(200, max(1, math.ceil((end - start) * radius / BALUSTER_SPACING)))
        for j in range(1, count):
            angle = start + (end - start) * j / count
            xyz = point(radius, angle)
            z = pitch(angle)
            bars.append(((*xyz, z + lower + cap), (*xyz, z + height - cap)))
    yield solids, bars
    if stair.landing:
        yield from landing_rails(stair, factor, base + rise, cap, lower)


def landing_rails(stair, factor, level, cap, lower):
    """Horizontal rails carried by the two edges parallel to the arrival."""
    settings = stair.settings
    height = settings.railing_height_m
    glass = settings.railing_kind == 'cristal'
    width = POST_WIDTH_M / stair.factor
    sides = landing_sides(settings, stair.bearing, stair.landing, stair.angles, stair.factor)
    for index, side in enumerate(sides):
        a, b = side
        exterior = index == 0
        start_normal, end_normal = landing_rail_normals(side, settings.direction, exterior)

        def at(t, offset):
            normal = add(start_normal, mul(sub(end_normal, start_normal), t))
            local = add(add(a, mul(sub(b, a), t)), mul(normal, offset))
            return mul(stair.point(local), factor)

        def member(t, T, lo, hi, inset, thickness, start=True, end=True):
            ring = (at(t,inset+thickness), at(T,inset+thickness), at(T,inset), at(t,inset))
            return ring, (level+lo,) * 4, (level+hi,) * 4, start, end

        cap_start = not exterior
        solids = [member(0., 1., height-cap, height, 0., width, start=cap_start),
                  member(0., 1., lower, lower+cap, 0., width, start=cap_start)]
        if glass:
            pane = GLASS_THICKNESS_M / stair.factor
            solids.append(member(0., 1., lower+cap, height-cap, (width-pane)/2, pane, start=cap_start))
            yield solids, ()
            continue

        length = math.dist(a, b)
        post = min(.5, width / length)
        solids.extend((member(0., post, -settings.thickness_m, height, 0., width),
                       member(1.-post, 1., -settings.thickness_m, height, 0., width)))
        bays = min(2000, max(1, math.ceil((1. - 2 * post) * length * stair.factor / BALUSTER_SPACING)))
        bars = []
        for i in range(1, bays):
            t = post + (1. - 2 * post) * i / bays
            p = at(t, width / 2)
            bars.append(((*p, level + lower + cap), (*p, level + height - cap)))
        yield solids, bars
