# SPDX-License-Identifier: GPL-3.0-or-later
"""Native display fragments for intelligent roof edges crossed by Shunts."""
import math
from collections import defaultdict

from .axis_walls import _corner_miter_polygons
from .roof_openings import clip_segment
from .special_walls import is_shunt

APPID = 'INGECAD_ARCH_ROOF_PLAN'
SOURCE = 'source'
FRAGMENT = 'fragment'


def line_role(entity):
    if entity.has_xdata(APPID):
        return tuple(tag.value for tag in entity.get_xdata(APPID) if tag.code==1000)
    return ()


def _style(line):
    excluded={'handle','owner','start','end','invisible'}
    return {key:value for key,value in line.dxfattribs().items() if key not in excluded}


def snapshot_roof_plan(doc):
    """Capture roof-layer lines so a failed sync can be rolled back."""
    from .roof_elevations import LAYER
    model = doc.modelspace()
    lines = {}
    for line in model.query(f'LINE[layer=="{LAYER}"]'):
        tags = None
        if line.has_xdata(APPID):
            tags = [(tag.code, tag.value) for tag in line.get_xdata(APPID)]
        lines[line.dxf.handle] = (line.copy(), tags, line.dxf.get('invisible', 0))
    return {'appid_existed': APPID in doc.appids, 'lines': lines}


def restore_roof_plan(doc, snapshot):
    """Undo a roof sync: drop created fragments, restore sources/fragments."""
    from .roof_elevations import LAYER
    model = doc.modelspace()
    before = snapshot['lines']
    current = {line.dxf.handle: line
               for line in model.query(f'LINE[layer=="{LAYER}"]')}
    for handle, line in current.items():
        if handle not in before:
            model.delete_entity(line)
    for handle, (copy, tags, invisible) in before.items():
        line = current.get(handle)
        if line is None:
            model.add_entity(copy)
            continue
        if tags is None:
            if line.has_xdata(APPID):
                line.discard_xdata(APPID)
        else:
            line.set_xdata(APPID, tags)
        if invisible:
            line.dxf.invisible = invisible
        else:
            line.dxf.discard('invisible')
    if not snapshot['appid_existed'] and APPID in doc.appids:
        try:
            doc.appids.remove(APPID)
        except Exception:
            pass


def sync_roof_plan(doc,scene):
    """Refresh the visible roof lines, retaining originals for all roof views."""
    walls=tuple(wall for wall in scene.walls if is_shunt(wall))
    if not walls and APPID not in doc.appids:
        return False
    from .roof_elevations import LAYER, _edge, _p, recognize
    from .roof_plan_detail import APPID as DETAIL_APPID

    model=doc.modelspace()
    roof_lines=list(model.query(f'LINE[layer=="{LAYER}"]'))
    if not roof_lines:
        return False

    sources={}
    fragments=defaultdict(list)
    for line in roof_lines:
        role=line_role(line)
        if len(role)==2 and role[0]==FRAGMENT:
            fragments[role[1]].append(line)
        elif role==(SOURCE,) or not line.dxf.invisible:
            sources[line.dxf.handle]=(line,role==(SOURCE,))

    wanted={}
    if walls:
        polygons=tuple(tuple(poly) for poly in _corner_miter_polygons(walls,scene.tolerance))
        axes={}
        for roof in recognize(model,respect_layer=False):
            if roof.peto is None:
                axes.update((_edge(a,b),max(roof.geometry.epsilon*8,1e-9))
                            for a,b in roof.geometry.inner_segments)
        for handle,(line,_) in sources.items():
            if max(abs(line.dxf.start.z),abs(line.dxf.end.z))>1e-7:
                continue
            a,b=_p(line.dxf.start),_p(line.dxf.end)
            eps=1e-8 if line.has_xdata(DETAIL_APPID) else axes.get(_edge(a,b))
            if eps is None:
                continue
            visible=clip_segment(a,b,polygons,eps)
            if len(visible)==1 and math.dist(a,visible[0][0])<=eps and math.dist(b,visible[0][1])<=eps:
                continue
            wanted[handle]=visible

    obsolete=[]
    changes=[]
    pending=[]
    for handle,(line,hidden) in sources.items():
        masked=handle in wanted
        if masked!=hidden:
            changes.append((line,masked))
        old=fragments.pop(handle,[])
        desired=wanted.get(handle,())
        # Preserve DXF entity identities on repeated regenerations.
        source_style=_style(line)
        old_segments={(tuple(e.dxf.start)[:2],tuple(e.dxf.end)[:2]):e for e in old
                      if _style(e)==source_style and not e.dxf.invisible}
        kept=set()
        for segment in desired:
            fragment=old_segments.get(segment)
            if fragment is None:
                pending.append((line,segment))
            else:
                kept.add(fragment.dxf.handle)
        obsolete.extend(e for e in old if e.dxf.handle not in kept)
    obsolete.extend(line for group in fragments.values() for line in group)

    if not (changes or pending or obsolete):
        return False
    # Transactional: any failure restores sources, fragments and the APPID.
    before = snapshot_roof_plan(doc)
    try:
        if APPID not in doc.appids:
            doc.appids.new(APPID)
        for source,(a,b) in pending:
            line=source.copy()
            line.dxf.start=a
            line.dxf.end=b
            line.dxf.invisible=0
            line.set_xdata(APPID,[(1000,FRAGMENT),(1000,source.dxf.handle)])
            model.add_entity(line)
        for line,masked in changes:
            if masked:
                line.set_xdata(APPID,[(1000,SOURCE)])
                line.dxf.invisible=1
            else:
                line.discard_xdata(APPID)
                line.dxf.discard('invisible')
        for line in obsolete:
            model.delete_entity(line)
    except Exception:
        restore_roof_plan(doc, before)
        raise
    return True
