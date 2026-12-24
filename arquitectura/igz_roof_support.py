# SPDX-License-Identifier: GPL-3.0-or-later
"""Inclined-roof soffits for IGZ export: walls and pillars meet the slab.

The 2D views already extend supports to the inclined soffit
(``roof_support.add_extensions``); the 3D export cut them at the flat
level height and left a visible gap under the slopes.  A soffit here is
exactly the underside of the roof solid the exporter itself generates
(datum - inclined slab + slope rise), so the extension touches it.
"""
import math

from .roofs import _contains


class Soffit:
    """Underside heights (metres) of the inclined roofs over one level."""

    def __init__(self, roofs):
        # roofs: (geometry, datum_m, inclined_slab_m, metres_per_unit)
        self.roofs = tuple(roofs)
        self.rings = tuple(
            tuple((p[0] * factor, p[1] * factor) for p in ring)
            for geometry, _datum, _depth, factor in self.roofs
            for ring in (geometry.eaves, *geometry.holes,
                         *(face.points for face in geometry.faces)))

    def __bool__(self):
        return bool(self.roofs)

    def z_at(self, point):
        """Soffit height in metres over a metre point, or None outside."""
        best = None
        for geometry, datum, depth, factor in self.roofs:
            p = (point[0] / factor, point[1] / factor)
            eps = geometry.epsilon * 8
            if not _contains(geometry.eaves, p, eps):
                continue
            if any(_contains(hole, p, eps, strict=True)
                   for hole in geometry.holes):
                continue
            try:
                z = datum - depth + factor * geometry.height_at(p)
            except ValueError:
                continue
            if math.isfinite(z) and (best is None or z > best):
                best = z
        return best


def soffits_by_row(document, setup, rows, read_source, options):
    """Map level-row index -> Soffit of the inclined roofs it supports.

    A floor-mode roof drawn in a level file sits on the level below (its
    datum is that file's floor, as in ``igz_building``); a ceiling-mode
    roof sits on its own level.  ``read_source(row)`` returns
    ``(drawing, metres_per_unit)`` and may raise for unreadable rows,
    which are then simply skipped: no roof, no extension.
    """
    from .roof_elevations import recognize, LAYER as ROOF_LAYER
    count = len(setup.levels)
    found = {}
    for row in rows:
        try:
            drawing, factor = read_source(row)
        except Exception:
            continue
        if (ROOF_LAYER in drawing.layers and not options.include_nonplot
                and not drawing.layers.get(ROOF_LAYER).dxf.get('plot', 1)):
            continue
        try:
            roofs = tuple(recognize(drawing.modelspace(), identify=True))
        except Exception:
            continue
        for roof in roofs:
            geometry = roof.geometry
            if roof.peto is not None or not getattr(geometry, 'faces', ()):
                continue
            if not roof.inclined_slab_m:
                # Roof on a flat slab: walls and pillars are cut at the
                # flat slab underside (their flat level top), they do
                # not grow through it up to the tile slopes.
                continue
            if roof.level_mode == 'ceiling':
                if row.index >= count:
                    continue
                height = setup.levels[row.index].height_m
                depth = roof.inclined_slab_m or (
                    setup.levels[row.index + 1].slab_m
                    if row.index + 1 < count else setup.roof_slab_m) or 0.
                datum = row.elevation + height + depth + roof.level_offset_m
                target = row.index
            else:
                datum = row.elevation + roof.level_offset_m
                target = row.index - 1
            if target < 0:
                continue
            found.setdefault(target, []).append(
                (geometry, datum, roof.inclined_slab_m or 0., factor))
    return {index: Soffit(roofs) for index, roofs in found.items()}
