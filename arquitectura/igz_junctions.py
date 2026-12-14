# SPDX-License-Identifier: GPL-3.0-or-later
"""Conservative exact unions of orthogonal unperforated wall boxes.

No mesh Boolean dependency, no snapping, no loss of hosted apertures.
Non-rectangular, curved, skewed or perforated walls stay independent. A
bounded coordinate grid emits only the outer boundary of the union. If the
native mesh validator rejects a candidate we retain the original pieces.
"""
from collections import defaultdict
import math
from .igz_walls import SolidWall, native_group, MIN_EDGE


def box(shell):
    if shell.curved or shell.openings or len(shell.faces)!=6:return None
    pts=set(p for f in shell.faces for p in f)
    if len(pts)!=8:return None
    lo=tuple(min(p[k] for p in pts) for k in range(3));hi=tuple(max(p[k] for p in pts) for k in range(3))
    if any(b-a<MIN_EDGE for a,b in zip(lo,hi)):return None
    # Do not silently snap or expand tilted geometry.
    if any(any(v not in (lo[k],hi[k]) for k,v in enumerate(p)) for p in pts):return None
    return lo,hi


def connected(a,b):
    overlap=tuple(min(a[1][k],b[1][k])-max(a[0][k],b[0][k]) for k in range(3))
    return min(overlap)>=0. and sum(v>=MIN_EDGE for v in overlap)>=2


def union(shells,boxes):
    axes=[sorted({p[k] for b in boxes for p in b}) for k in range(3)]
    counts=tuple(len(a)-1 for a in axes)
    if math.prod(counts)>80000:raise ValueError('Unión ortogonal demasiado compleja.')
    if any(b-a<MIN_EDGE for axis in axes for a,b in zip(axis,axis[1:])):raise ValueError('Unión con estaciones demasiado próximas.')
    idx=[{v:i for i,v in enumerate(a)} for a in axes]
    cells=set()
    for lo,hi in boxes:
        cells.update((i,j,k) for i in range(idx[0][lo[0]],idx[0][hi[0]])
                     for j in range(idx[1][lo[1]],idx[1][hi[1]])
                     for k in range(idx[2][lo[2]],idx[2][hi[2]]))
    faces=[]
    for i,j,k in sorted(cells):
        x,X=axes[0][i:i+2];y,Y=axes[1][j:j+2];z,Z=axes[2][k:k+2]
        a,b,c,d=(x,y,z),(X,y,z),(X,Y,z),(x,Y,z)
        A,B,C,D=(x,y,Z),(X,y,Z),(X,Y,Z),(x,Y,Z)
        for neighbor,face in (((i,j,k-1),(d,c,b,a)),((i,j,k+1),(A,B,C,D)),
            ((i-1,j,k),(d,a,A,D)),((i+1,j,k),(b,c,C,B)),
            ((i,j-1,k),(a,b,B,A)),((i,j+1,k),(c,d,D,C))):
            if neighbor not in cells:faces.append(face)
    return SolidWall('Unión '+shells[0].id,axes[2][0],axes[2][-1]-axes[2][0],tuple(faces),())


def merge(shells,row,local):
    eligible=[(i,b) for i,s in enumerate(shells) if (b:=box(s)) is not None]
    parent={i:i for i,b in eligible};bounds=dict(eligible)
    def root(i):
        while i!=parent[i]:
            parent[i]=parent[parent[i]];i=parent[i]
        return i
    # Sweep on X to avoid comparing all separated boxes.
    active=[]
    for i,b in sorted(eligible,key=lambda v:v[1][0][0]):
        active=[j for j in active if bounds[j][1][0]>=b[0][0]]
        for j in active:
            if connected(b,bounds[j]):parent[root(i)]=root(j)
        active.append(i)
    groups=defaultdict(list)
    for i,b in eligible:groups[root(i)].append(i)
    removed=set();result=[];details=[];notes=[]
    for members in groups.values():
        if len(members)<2:continue
        original=[shells[i] for i in members]
        try:
            candidate=union(original,[bounds[i] for i in members]);native_group(candidate,row,local)
        except ValueError as exc:
            notes.append(f'Encuentro {original[0].id}: se conservan muros independientes ({exc}).');continue
        removed.update(members);result.append(candidate)
        details.append({'id':candidate.id,'source_wall_ids':[s.id for s in original]})
    return [s for i,s in enumerate(shells) if i not in removed]+result,details,notes
