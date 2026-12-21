# SPDX-License-Identifier: GPL-3.0-or-later
"""Transfer smart wall axes and their hosted openings with the native clipboard."""
from .textos import _t
import json
import math
from types import MethodType

from ezdxf import DXFError, xref
from ezdxf.math import Matrix44

from core.actions import PasteCommand, transform_entity
from core.commands import Command
from .axis_scene import WallScene
from .axis_scene_dxf import (
    _APPID, is_axis_projection, projection_wall_id, projection_opening_id,
    read_scene, selected_axis_ids, write_scene,
)
from .wall_fill import APPID as FILL_APPID, is_fill

MIME = 'application/x-ingecad-arquitectura-axis-walls-v1'


def _generated(entity):
    return is_axis_projection(entity) or is_fill(entity)


def snapshot(document, entities):
    projected = [entity for entity in entities if is_axis_projection(entity)]
    if not projected:
        return None
    scene = read_scene(document.doc)
    known = {wall.wall_id for wall in scene.walls}
    live = [entity for entity in projected
            if projection_wall_id(entity) is None or projection_wall_id(entity) in known]
    ids = set(selected_axis_ids(scene, live))
    selected = frozenset(ids)
    for opening in scene.corner_openings.values():
        if selected.intersection((opening.wall_a, opening.wall_b)):
            ids.update((opening.wall_a, opening.wall_b))
    if not ids:
        return None
    data = scene.to_dict()
    data['walls'] = [wall for wall in data['walls'] if wall['id'] in ids]
    data['openings'] = [item for item in data['openings'] if item['wall_id'] in ids]
    data['corner_openings'] = [item for item in data['corner_openings']
                              if {item['wall_a'],item['wall_b']} <= ids]
    data['connections'] = [pair for pair in data['connections'] if set(pair) <= ids]
    return json.dumps({'scene': data, 'metres_per_unit': scene.metres_per_unit}, ensure_ascii=True)


def _axis_merge(destination, data, base, point, scale):
    """Scale drawing coordinates while retaining dimensions expressed in metres."""
    data = WallScene.from_dict(data).to_dict()
    ids = {wall['id']: destination._new_id() for wall in data['walls']}
    used = set(destination.openings) | set(destination.corner_openings)
    serial = destination._next_opening_id()
    for item in (*data['openings'], *data['corner_openings']):
        while f'o_{serial}' in used:
            serial += 1
        item['id'] = f'o_{serial}'
        serial += 1
        for key in ('wall_id','wall_a','wall_b'):
            if key in item:
                item[key] = ids[item[key]]
        for key in ('width','width_a','width_b','frame_width','frame_depth','leaf_thickness'):
            if item.get(key) is not None:
                item[key] *= scale
    for wall in data['walls']:
        wall['id'] = ids[wall['id']]
        for key in ('start','end','center'):
            if key in wall:
                wall[key] = [p+(v-b)*scale for p,v,b in zip(point,wall[key],base)]
        for key in ('radius','thickness','start_skew','end_skew'):
            if key in wall:
                wall[key] *= scale
    data['connections'] = [sorted(ids[key] for key in pair) for pair in data['connections']]
    combined = destination.to_dict()
    for key in ('walls','openings','corner_openings','connections'):
        combined[key].extend(data[key])
    return WallScene.from_dict(combined).to_json()


def _copy_styles(source, target, walls):
    if source is None or source is target:
        return
    loader = xref.Loader(source, target, conflict_policy=xref.ConflictPolicy.KEEP)
    loader.load_layers(sorted({wall['layer'] for wall in walls if wall['layer'] in source.layers}))
    loader.load_linetypes(sorted({wall['linetype'] for wall in walls if wall['linetype'] in source.linetypes}))
    loader.execute()


class PasteWalls(Command):
    name = 'Pegar muros y carpinterías'
    needs_regen = touches_blocks = True

    def __init__(self, document, sources, originals, base, point, payload):
        if originals is not None and len(originals)!=len(sources):
            originals = None
        self.payload = payload
        self.base = tuple(base[:2])
        self.point = tuple(point[:2])
        self.before = self.after = None
        self.scale = 1.
        # The first original still alive: a wall regenerated after the copy
        # replaced its LINEs, and a dead entity has no .doc any more.
        alive = [e for e in (originals or ()) if getattr(e, 'is_alive', False)]
        source = getattr((alive or sources)[0], 'doc', None)
        self.source = source
        if not all(map(math.isfinite, (*self.base,*self.point))):
            raise ValueError('Punto de pegado no válido.')
        if payload:
            scene = read_scene(document.doc)
            source_units = float(payload['metres_per_unit'])
            if not math.isfinite(source_units) or source_units<=0.:
                raise ValueError('Unidades de portapapeles no válidas.')
            self.scale = source_units / scene.metres_per_unit
            self.before = scene.to_json()
            self.after = _axis_merge(scene,payload['scene'],self.base,self.point,self.scale)
        transferred = {wall['id'] for wall in payload['scene']['walls']} if payload else set()
        keep = [i for i,entity in enumerate(sources)
                if not payload or not _generated(entity) or
                (is_axis_projection(entity) and projection_wall_id(entity) not in transferred
                 and projection_wall_id(entity) is not None)]
        ordinary = [sources[i] for i in keep]
        original_entities = [originals[i] for i in keep] if originals is not None else None
        dx,dy = (p-b for p,b in zip(self.point,self.base))
        self.paste = PasteCommand(ordinary,dx,dy,originals=original_entities) if ordinary else None

    def do(self, document):
        if self.before is not None and read_scene(document.doc).to_json()!=self.before:
            raise ValueError('El dibujo ha cambiado antes de pegar los muros.')
        try:
            if self.paste is not None:
                self.paste.do(document)
                x,y = self.point
                matrix = (Matrix44.translate(-x,-y,0.) @ Matrix44.scale(self.scale)
                          @ Matrix44.translate(x,y,0.)) if self.scale!=1. else None
                for entity in self.paste.copies:
                    for appid in (_APPID,FILL_APPID):
                        if entity.has_xdata(appid):
                            entity.discard_xdata(appid)
                    if matrix is not None:
                        transform_entity(entity,matrix)
            if self.after is not None:
                _copy_styles(self.source,document.doc,self.payload['scene']['walls'])
                write_scene(document.doc,WallScene.from_json(self.after))
        except Exception:
            if self.paste is not None and self.paste.copies:
                self.paste.undo(document)
            raise
        document.dirty = True

    def undo(self, document):
        if self.after is not None:
            write_scene(document.doc,WallScene.from_json(self.before))
        if self.paste is not None:
            self.paste.undo(document)
        document.dirty = True


def detach_orphans(document, scene):
    """Preserve old incomplete pastes as CAD linework when their axis is absent."""
    from .axis_scene_dxf import _RECORD
    if document.doc.rootdict.get(_RECORD) is None:
        # No scene record at all (another program or a converter dropped it):
        # the strokes are the only trace of the walls left. Keep their data
        # rather than turning every wall into plain lines on opening.
        return 0
    known = {wall.wall_id for wall in scene.walls}
    openings = scene.openings.keys() | scene.corner_openings.keys()
    count = 0
    for entity in document.doc.modelspace():
        if is_axis_projection(entity):
            owner,opening = projection_wall_id(entity),projection_opening_id(entity)
            if (owner is not None and owner not in known) or (opening is not None and opening not in openings):
                entity.discard_xdata(_APPID)
                count += 1
        elif is_fill(entity):
            tags = entity.get_xdata(FILL_APPID)
            if len(tags)>=2 and tags[1].value not in known:
                entity.discard_xdata(FILL_APPID)
                count += 1
    return count


def on_copy(ctx, entities, mime):
    payload = getattr(getattr(ctx.host,'tools',None),'_arquitectura_axis_clip',None)
    if payload is not None:
        mime.setData(MIME,payload.encode('utf-8'))


def _enabled(services):
    host = getattr(services,'window',None)
    plugins = getattr(host,'plugins',None)
    return plugins is None or plugins.is_active('arquitectura')


def _payload(tool):
    from views.clipboard import current_mime

    controller = tool.ctx.services
    own = tool._originals and tool._originals == getattr(controller,'_clipboard_originals',None)
    if own:
        raw = getattr(controller,'_arquitectura_axis_clip',None)
    else:
        mime = current_mime()
        raw = bytes(mime.data(MIME)) if mime is not None and mime.hasFormat(MIME) else None
    value = json.loads(raw) if raw else None
    if value is not None:
        WallScene.from_dict(value['scene'])
    return value


def install(host):
    """Extend the native controller without replacing its selection/point UI."""
    from tools.edit import PasteTool

    controller = getattr(host,'tools',None)
    publish = getattr(controller,'_publish_clipboard',None)
    if callable(publish) and not getattr(controller,'_arquitectura_copy_installed',False):
        def capture(self, entities, base):
            self._arquitectura_axis_clip = None
            if _enabled(self):
                try:
                    self._arquitectura_axis_clip = snapshot(self.window.document,entities)
                except (ValueError,TypeError,KeyError,DXFError):
                    pass
            return publish(entities,base)
        controller._publish_clipboard = MethodType(capture,controller)
        controller._arquitectura_copy_installed = True

    if getattr(PasteTool,'_arquitectura_axis_installed',False):
        return
    start,native_place = PasteTool.start,PasteTool.on_point

    def start_paste(self):
        start(self)
        self._axis_payload = None
        self._axis_paste = (_enabled(self.ctx.services) and any(
            _generated(entity) for entity in getattr(self,'_sources',()) or ()))
        if self._axis_paste:
            from .tools import _document
            try:
                document = _document(self.ctx)
                if document.active_layout is None and document.edit_block is None:
                    self._axis_payload = _payload(self)
                    if self._axis_payload:
                        scale = float(self._axis_payload['metres_per_unit'])/read_scene(document.doc).metres_per_unit
                        if not math.isfinite(scale) or scale<=0.:
                            raise ValueError('Unidades de portapapeles no válidas.')
                        if scale!=1.:
                            x,y = self._base
                            matrix = (Matrix44.translate(-x,-y,0.) @ Matrix44.scale(scale)
                                      @ Matrix44.translate(x,y,0.))
                            ghosts = [entity.copy() for entity in self._sources]
                            for entity in ghosts:
                                transform_entity(entity,matrix)
                            self.ghost_entities = ghosts
            except (ValueError,TypeError,KeyError,AttributeError,DXFError):
                self._axis_payload = None
                self.ctx.echo(_t('Portapapeles sin ejes recuperables. Se pegarán como geometría CAD.'))

    def place_paste(self,point):
        if not self._axis_paste:
            return native_place(self,point)
        from .tools import _document, _report
        try:
            self.ctx.execute(PasteWalls(_document(self.ctx),self._sources,self._originals,
                                        self._base,point,self._axis_payload))
            if self._axis_payload is None:
                self.ctx.echo(_t('Geometría pegada como CAD. Vuelve a copiar desde el dibujo de origen para conservar los muros inteligentes.'))
        except (ValueError,TypeError,KeyError,DXFError) as exc:
            _report(self.ctx,exc)
            return
        self.ctx.finish()

    PasteTool.start = start_paste
    PasteTool.on_point = place_paste
    PasteTool._arquitectura_axis_installed = True


def paste_original_command(ctx):
    """PASTEORIG: paste the clipboard at its original coordinates.

    Same clipboard as Ctrl+V (including smart walls), placed where it was
    copied from instead of asking for an insertion point. Useful between
    drawings that share coordinates (UTM, project grids).
    """
    from .tools import _document, _report
    services = getattr(ctx, 'services', None)
    sources, base = (services.clipboard_data() if services else (None, None))
    if not sources or base is None:
        ctx.echo(_t('Portapapeles vacío.'))
        return
    originals_fn = getattr(services, 'clipboard_originals', None)
    originals = originals_fn() if callable(originals_fn) else None
    try:
        document = _document(ctx)
        if any(_generated(entity) for entity in sources) \
                and document.active_layout is None and document.edit_block is None:
            holder = type('Holder', (), {'ctx': ctx, '_originals': originals})()
            try:
                payload = _payload(holder)
            except (ValueError, TypeError, KeyError, AttributeError, DXFError):
                payload = None
            ctx.execute(PasteWalls(document, sources, originals, base, base, payload))
            if payload is None:
                ctx.echo(_t('Geometría pegada como CAD en su ubicación original. '
                         'Vuelve a copiar desde el dibujo de origen para conservar los muros inteligentes.'))
        else:
            ctx.execute(PasteCommand(sources, 0., 0., originals=originals))
    except (ValueError, TypeError, KeyError, DXFError) as exc:
        _report(ctx, exc)
        return
    ctx.echo(_t('Pegado en la ubicación original.'))
