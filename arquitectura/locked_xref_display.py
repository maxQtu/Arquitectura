# SPDX-License-Identifier: GPL-3.0-or-later
"""Screen appearance of an XREF protected by Bloqueo."""
from copy import copy
from functools import wraps

from .locking import is_locked_by_architecture

REFERENCE_GRAY = '#9a9a9a'
REFERENCE_GROUP = -2  # Below IngeCAD's ordinary Send to Back group (-1).
_BATCHES = ('triangles', 'lines', 'points', 'thick')


def _tint_rasters(images):
    if not images:
        return
    import numpy as np
    from PIL import Image

    # Keep the tonal information of scanned drawings and their clip alpha.
    palette = [round(154 + (value - 127.5) * .55) for value in range(256)]
    for image in images:
        pixels = Image.fromarray(image['pixels']).convert('RGBA')
        gray = pixels.convert('L').point(palette)
        image['pixels'] = np.asarray(Image.merge('RGBA', (gray, gray, gray, pixels.getchannel('A'))))


def _draw_reference(native, frontend, backend, insert, properties):
    frame = backend._open[-1]
    original_bucket = backend._bucket
    previous_bucket = backend.__dict__.get('_bucket')
    image_start = len(backend.images)

    def gray_bucket(props):
        entity = backend.current_entity
        if backend._kind != 'TM' and (entity is None or entity.dxftype() != 'WIPEOUT'):
            props = props._replace(color=REFERENCE_GRAY + props.color[7:])
        return original_bucket(props)

    backend._open[-1] = (frame[0], frame[1], REFERENCE_GROUP, frame[3])
    backend._group = REFERENCE_GROUP
    backend._bucket = gray_bucket
    try:
        native(frontend, insert, properties)
        _tint_rasters(backend.images[image_start:])
    finally:
        backend._open[-1] = frame
        backend._group = frame[2]
        if previous_bucket is None:
            del backend._bucket
        else:
            backend._bucket = previous_bucket


def _live_group_scenes(scene):
    """Share the uploaded VBOs, giving each pass only its own draw ranges."""
    from render.batches import Batch

    cached = getattr(scene, '_arq_locked_reference_groups', None)
    if cached is not None:
        return cached
    groups = set().union(*(getattr(scene, name).group_set() for name in _BATCHES))
    views = []
    if REFERENCE_GROUP in groups and len(groups) > 1:
        for group in sorted(groups):
            view = copy(scene)
            for name in _BATCHES:
                batch = getattr(scene, name)
                mask = batch.groups == group
                ranges = [item for item in batch.ranges if item.group == group]
                attrs = [value[mask] if value is not None else None
                         for value in (batch.bounds, batch.is_text, batch.text_height)]
                setattr(view, name, Batch(batch.data, ranges, *attrs))
            views.append(view)
    scene._arq_locked_reference_groups = tuple(views)
    return scene._arq_locked_reference_groups


def install_locked_xref_display():
    from render.backend import TolerantFrontend, VertexBackend
    from views.viewport import Viewport

    native_draw = TolerantFrontend._draw_xref
    if getattr(native_draw, '_arq_locked_xref_display', False):
        return
    native_live = Viewport._draw_one_live_viewport

    @wraps(native_draw)
    def draw(self, insert, properties):
        backend = self.pipeline.backend
        if (isinstance(backend, VertexBackend) and not self.ctx.export_mode
                and backend._open and backend.current_entity is insert
                and is_locked_by_architecture(insert)):
            return _draw_reference(native_draw, self, backend, insert, properties)
        return native_draw(self, insert, properties)

    @wraps(native_live)
    def draw_live(self, gl, live, scene, buffers):
        for view in _live_group_scenes(scene) or (scene,):
            native_live(self, gl, live, view, buffers)

    draw._arq_locked_xref_display = True
    TolerantFrontend._draw_xref = draw
    Viewport._draw_one_live_viewport = draw_live
