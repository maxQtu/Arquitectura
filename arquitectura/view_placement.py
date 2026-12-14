# SPDX-License-Identifier: GPL-3.0-or-later
"""Position witnesses for generated views whose drawing entities are editable."""
from collections import Counter, defaultdict
import math

EPS = 1e-6


def _sample(items, limit):
    if len(items) <= limit:
        return items
    return tuple(items[i*(len(items)-1)//(limit-1)] for i in range(limit))


def _ends(line):
    return tuple(line.dxf.start)[:2], tuple(line.dxf.end)[:2]


def witnesses(lines):
    """Keep a bounded set of body lines, independent of titles and notes."""
    return [[str(line.dxf.handle), *a, *b] for line in _sample(lines, 9)
            for a,b in (_ends(line),)]


def measured_shift(saved, live_lines):
    votes = []
    for handle,x,y,X,Y in saved:
        line = live_lines.get(handle)
        if line is None:
            continue
        a,b = _ends(line)
        # A reversal of DXF endpoints alone does not move the line.
        a,b = sorted((a,b))
        p,q = sorted(((x,y),(X,Y)))
        shift = (a[0]-p[0], a[1]-p[1])
        tail = (b[0]-q[0], b[1]-q[1])
        votes.append(shift if math.dist(shift,tail) <= EPS else None)
    if not votes:
        return (0.,0.)
    for shift in votes:
        if shift is None or math.hypot(*shift) <= EPS:
            continue
        support = sum(v is not None and math.dist(v,shift) <= EPS for v in votes)
        if support > len(votes)/2:
            return shift
    return (0.,0.)


def _shape(line):
    a,b = sorted(_ends(line))
    return (line.dxf.layer.upper(),round(b[0]-a[0],6),round(b[1]-a[1],6)),a


def legacy_shifts(add, old):
    """Recover older views from matching body strokes and their own title."""
    titles = defaultdict(list)
    shapes = defaultdict(set)
    for entity in old:
        if entity.dxftype() == 'TEXT':
            titles[entity.dxf.text].append(entity)
        elif entity.dxftype() == 'LINE':
            shape,start = _shape(entity)
            shapes[shape].add(start)
    for lines,title in zip(add.placement_lines,add.placement_titles):
        labels = titles[title.dxf.text]
        if len(labels) != 1 or len(lines) < 2:
            yield (0.,0.)
            continue
        old_title = labels[0].get_placement()[1]
        new_title = title.get_placement()[1]
        target = (old_title.x-new_title.x,old_title.y-new_title.y)
        votes = Counter()
        sample = _sample(lines, 25)
        for line in sample:
            shape,(x,y) = _shape(line)
            candidates = shapes[shape]
            if len(candidates) <= 128:
                votes.update({(round(a-x,6),round(b-y,6)) for a,b in candidates})
        if not votes:
            yield (0.,0.)
            continue
        shift = max(votes,key=lambda v:(votes[v],-math.dist(v,target),-math.hypot(*v),v))
        supported = votes[shift] >= max(2,math.ceil(len(sample)/3))
        closer = math.dist(shift,target)+EPS < math.hypot(*target)
        # A single view can also have been moved without its title. Require
        # a clear majority with no equally plausible translation in that case.
        decisive = (len(add.placement_lines)==1 and votes[shift]>=max(3,math.ceil(.8*len(sample)))
                    and all(votes[shift]>count for v,count in votes.items() if v!=shift))
        yield shift if supported and (closer or decisive) else (0.,0.)
