# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only audit of pre-axis wall pairs; never alters a DXF drawing."""
from __future__ import annotations
from collections import defaultdict
from dataclasses import asdict
from .axis_walls import centerline_from_faces


def inspect_legacy_walls(drawing):
    """Return reconstructible axes and unresolved walls, with no destructive edits.

    Requires an ezdxf drawing. Exact 1+1 face pairs are converted. A wall with
    fragmented faces is flagged explicitly rather than inferred from XDATA.
    """
    from .linework import _data
    groups=defaultdict(lambda: ([], []))
    for entity in drawing.modelspace():
        if entity.dxftype() != 'LINE':
            continue
        hint = _data(entity)
        if (not hint or hint.get('type') != 'parallel_face'
                or hint.get('face') not in (0,1) or not hint.get('wall_id')):
            continue
        groups[hint['wall_id']][hint['face']].append(entity)
    safe=[]
    flagged=[]
    for uid,(left,right) in sorted(groups.items()):
        if len(left)!=1 or len(right)!=1:
            flagged.append({'wall_id':uid,'face_fragments':(len(left),len(right)),
                            'reason':'Fragmented faces require topology reconstruction'})
            continue
        try:
            axis=centerline_from_faces(uid,(left[0].dxf.start,left[0].dxf.end),
                                      (right[0].dxf.start,right[0].dxf.end))
        except (ValueError,ArithmeticError) as exc:
            flagged.append({'wall_id':uid,'face_fragments':(1,1),'reason':str(exc)})
            continue
        safe.append(asdict(axis))
    return {'wall_count':len(groups),'reconstructible':safe,'needs_review':flagged}
