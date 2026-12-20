# SPDX-License-Identifier: GPL-3.0-or-later
"""Read intelligent pillars in attached, nested DXFs in floor coordinates.

The outer floor INSERT is a presentation placement and is deliberately not
applied. Each inner INSERT, however, places geometry within that floor and
must be applied exactly once. Never explode or write the source drawings.
"""
from .textos import _t
from collections import OrderedDict
from dataclasses import replace
from pathlib import Path
import hashlib
import math

from core import xrefs
from .roomdetect import _visible
from .pillar_elevations import read_pillars

MAX_DEPTH = 8
_STATES = OrderedDict()


def file_state(path):
    s = path.stat()
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def load_source(path):
    """Use native caching, but invalidate it on changes below float mtime precision."""
    path = Path(path).resolve()
    try:
        state = file_state(path)
    except OSError as exc:
        raise ValueError(_t('No se encuentra la XREF {a0}.', a0=path.name)) from exc
    if _STATES.get(path) != state:
        xrefs.forget(path)
    child = xrefs.load(path)
    if child is None:
        raise ValueError(_t('No se puede leer la XREF {a0}.', a0=path.name))
    try:
        if file_state(path) != state:
            raise ValueError(_t('La XREF {a0} ha cambiado durante la lectura.', a0=path.name))
    except OSError as exc:
        raise ValueError(_t('La XREF {a0} ha desaparecido durante la lectura.', a0=path.name)) from exc
    _STATES[path] = state
    _STATES.move_to_end(path)
    while len(_STATES) > 128:
        _STATES.popitem(last=False)
    return child, state


def _requested(owner, raw):
    return (Path(owner.path).parent if getattr(owner, 'path', None) else Path.cwd()).joinpath(raw.replace('\\', '/')).resolve()


def _walk(owner, *, strict=True, paths=None, matrices=(), chain=(), ancestors=None):
    if ancestors is None:
        ancestors = frozenset({Path(owner.path).resolve()}) if getattr(owner, 'path', None) else frozenset()
    # Only the actual model-space attachments are relevant. Paper-space
    # references and unplaced block definitions are not part of this floor.
    for ins in owner.doc.modelspace().query('INSERT'):
        if not xrefs.is_xref_insert(ins) or not _visible(owner.doc, ins):
            continue
        block = owner.doc.blocks.get(ins.dxf.name)
        if block is None or xrefs.is_overlay(block):
            continue
        raw = xrefs.xref_path_of(block)
        if paths is not None and raw:
            paths.add(_requested(owner, raw))
        actual = xrefs.resolve_path(owner.path, raw)
        if actual is not None:
            actual = Path(actual).resolve()
            if paths is not None:
                paths.add(actual)
        label = f'{Path(owner.path).name if getattr(owner,"path",None) else "Planta"} / {block.name}'
        try:
            if block.name in xrefs.unloaded(owner):
                raise ValueError('referencia descargada')
            if actual is None:
                raise ValueError('archivo no encontrado')
            if actual in ancestors:
                raise ValueError('referencia circular')
            if len(chain) >= MAX_DEPTH:
                raise ValueError('profundidad de XREF excesiva')
            child, state = load_source(actual)
            # Include placement identity, not merely path: the same DXF may
            # be inserted more than once. Keep IDs stable on folder moves.
            key = (str(ins.dxf.handle), str(block.block_record_handle), raw)
            next_chain = (*chain, key)
            next_matrices = (ins.matrix44(), *matrices)
        except (ValueError, OSError, TypeError, ArithmeticError, AttributeError) as exc:
            if strict:
                raise ValueError(_t('{a0}: {a1}. Se conserva la última vista válida.', a0=label, a1=exc)) from exc
            continue
        yield child, next_matrices, next_chain, actual, state
        yield from _walk(child, strict=strict, paths=paths, matrices=next_matrices,
                         chain=next_chain, ancestors=ancestors | {actual})


def nested_signature(owner):
    """JSON-compatible dependencies; empty leaves old signatures unchanged."""
    return [[list(list(k) for k in chain), str(path), list(state)]
            for _, _, chain, path, state in _walk(owner)]


def observed_paths(path):
    """Cheap on unchanged files (native cache); observe missing paths too."""
    paths = {Path(path).resolve()}
    try:
        child, _ = load_source(path)
        for _ in _walk(child, strict=False, paths=paths):
            pass
    except (ValueError, OSError):
        pass
    return paths


def _transformed(pillar, matrices, chain):
    def p(point):
        v = (*point, 0.)
        for matrix in matrices:
            v = matrix.transform(v)
        if not all(math.isfinite(x) for x in v) or abs(v[2]) > 1e-7:
            raise ValueError('Pilar de XREF fuera del plano de la planta.')
        return float(v[0]), float(v[1])
    origin, x, y = p((0., 0.)), p((1., 0.)), p((0., 1.))
    u = (x[0]-origin[0], x[1]-origin[1]); v = (y[0]-origin[0], y[1]-origin[1])
    a, b = math.hypot(*u), math.hypot(*v)
    if min(a,b) <= 1e-12 or abs(u[0]*v[1]-u[1]*v[0]) <= 1e-10*a*b:
        raise ValueError('Transformación degenerada de pilar de XREF.')
    identity = hashlib.sha256(repr(chain).encode('utf-8')).hexdigest()[:24]
    key = f'pillar:xref:{identity}:{pillar.key.split(":")[-1]}'
    if not pillar.circular:
        return replace(pillar, key=key, points=tuple(p(q) for q in pillar.points))
    if abs(a-b) <= 1e-7*max(a,b) and abs(u[0]*v[0]+u[1]*v[1]) <= 1e-7*a*b:
        return replace(pillar, key=key, center=p(pillar.center), radius=pillar.radius*(a+b)/2)
    # A nonuniformly scaled circle is an ellipse. The existing polygonal
    # pillar pipeline handles it without manufacturing a false circular radius.
    cx,cy = pillar.center; r = pillar.radius
    ring = tuple(p((cx+r*math.cos(i*math.tau/128),cy+r*math.sin(i*math.tau/128))) for i in range(128))
    return replace(pillar, key=key, points=ring, center=(), radius=0.)


def floor_pillars(owner):
    """Native pillars and visible nested attachments, in owner's DXF units."""
    yield from read_pillars(owner.doc.modelspace())
    for child, matrices, chain, _, _ in _walk(owner):
        for pillar in read_pillars(child.doc.modelspace()):
            yield _transformed(pillar, matrices, chain)
