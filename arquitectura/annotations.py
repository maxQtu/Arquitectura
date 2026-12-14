# SPDX-License-Identifier: GPL-3.0-or-later
"""Paper-sized annotations and fixed Architecture text sizes follow the drawing scale.

The current CANNOSCALE ratio is authoritative when set. Older drawings use
their positive DIMSCALE, then 1:100. Text remains native MTEXT/TEXT; its model
height is derived after committed edits and scale changes. This is one model
working scale, not independent representations for simultaneous viewports.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json
import math

from core.commands import Command
from core import annotative
from core.units import MM_PER_INSUNIT, insunits


APPID = "INGECAD_ARQ_TEXT"
PAPER_HEIGHT_MM = 3.0
TEXT_TYPE_HEIGHTS_MM = {
    # Shared annotation roles retained for dimensions, roof labels, numbering, etc.
    "normal": 3.0,
    "title": 5.0,
    # Free Architecture text roles. Keep them separate so changing the text
    # toolbar does not resize dimensions or other annotation families.
    "mini": 1.5,
    "body": 2.25,
    "heading": 4.0,
    "large": 8.0,
}
SETTINGS_KEY = "INGECAD_ARQ_SETTINGS"
PAPER_HEIGHT_KEY = "TEXT_PAPER_MM"


def _positive(value, message):
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(message) from exc
    if isinstance(value, bool) or not math.isfinite(number) or number <= 0:
        raise ValueError(message)
    return number


def unit_factor(document, fallback=None):
    if fallback is not None:
        return _positive(fallback, "Metres per drawing unit must be finite and greater than zero.")
    drawing = getattr(document, "doc", document)
    code = insunits(drawing)
    return MM_PER_INSUNIT[code] / 1000 if code and code in MM_PER_INSUNIT else 1.0


metres_per_unit = unit_factor


_scale_snapshot = ContextVar("architecture_scale_snapshot", default=None)


@contextmanager
def reuse_working_scales():
    """Share lookups during an update pass that does not edit drawing scales."""
    token = _scale_snapshot.set({})
    try:
        yield
    finally:
        _scale_snapshot.reset(token)


def working_scale(document):
    drawing = getattr(document, "doc", document)
    cache = _scale_snapshot.get()
    if cache is None:
        return _read_working_scale(drawing)
    if drawing not in cache:
        cache[drawing] = _read_working_scale(drawing)
    return cache[drawing]


def _read_working_scale(drawing):
    current = annotative.current_scale(drawing)
    if current is not None:
        message = "The working scale must be finite and greater than zero."
        return _positive(_positive(current.drawing, message) / _positive(current.paper, message), message)
    try:
        value = float(drawing.header.get("$DIMSCALE", 100))
        if math.isfinite(value) and value > 0:
            return value
    except (TypeError, ValueError, OverflowError):
        pass
    return 100.0


def _paper_height(value):
    message = "Choose a printed text height of 3 or 5 mm."
    height = _positive(value, message)
    if height not in (3.0, 5.0):
        raise ValueError(message)
    return height


def _settings_dictionary(drawing):
    settings = drawing.rootdict.get(SETTINGS_KEY)
    if settings is not None and settings.dxftype() != "DICTIONARY":
        raise ValueError("Architecture text-size settings are invalid.")
    return settings


def _paper_variable(settings):
    variable = settings.get(PAPER_HEIGHT_KEY) if settings is not None else None
    if variable is not None and variable.dxftype() != "DICTIONARYVAR":
        raise ValueError("Architecture text-size settings are invalid.")
    return variable


def _remove_created_entry(drawing, dictionary, key):
    """Remove a command-created object even from a soft-owned DXF dictionary."""
    entity = dictionary.get(key)
    if entity is None:
        return
    del dictionary[key]
    if entity.is_alive:
        drawing.objects.delete_entity(entity)


def paper_height_mm(document):
    """Read the drawing's paper-text preference; old drawings default to 3 mm."""
    if document is None:
        return PAPER_HEIGHT_MM
    drawing = getattr(document, "doc", document)
    variable = _paper_variable(_settings_dictionary(drawing))
    return _paper_height(variable.dxf.value) if variable is not None else PAPER_HEIGHT_MM


def annotation_settings(document):
    """Both settings affect text and its derived coordinate-table layout."""
    return working_scale(document), paper_height_mm(document)


def text_type_height_mm(text_type):
    """The free-text type fixes paper height independently of other labels."""
    if not isinstance(text_type, str) or text_type not in TEXT_TYPE_HEIGHTS_MM:
        raise ValueError("Choose a supported Architecture text size.")
    return TEXT_TYPE_HEIGHTS_MM[text_type]


def text_height(document, metres_per_unit=None, *, text_type=None):
    factor = unit_factor(document, metres_per_unit)
    scale = working_scale(document)
    paper_mm = paper_height_mm(document) if text_type is None else text_type_height_mm(text_type)
    return _positive(paper_mm / 1000 * scale / factor,
                     "The text height exceeds the supported numeric range.")


def _tags(entity):
    if not entity.has_xdata(APPID):
        return ()
    return tuple((tag.code, tag.value) for tag in entity.get_xdata(APPID))


def _data(entity):
    try:
        text = "".join(str(value) for code, value in _tags(entity) if code == 1000)
        if len(text) > 2048:
            return None
        data = json.loads(text)
        return data if isinstance(data, dict) and data.get("schema") == 1 else None
    except (ValueError, TypeError, AttributeError):
        return None


def _text_tags(factor, paper_mm=PAPER_HEIGHT_MM, *, text_type=None, data=None, old_tags=()):
    payload = {**(data or {}), "schema": 1, "paper_mm": paper_mm,
               "metres_per_unit": factor}
    if text_type is not None:
        payload["text_type"] = text_type
    encoded = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    if len(encoded) > 2048:
        raise ValueError("Architecture text metadata exceeds the supported size.")
    return (tuple((1000, encoded[i:i+230]) for i in range(0, len(encoded), 230))
            + tuple((code, value) for code, value in old_tags if code != 1000))


def annotate_text(entity, *, metres_per_unit=None, paper_mm=None, text_type=None):
    """Tag a bound or detached native text; its command owns APPID creation."""
    if entity.dxftype() not in ("TEXT", "MTEXT"):
        raise ValueError("Select a text or room label for working-scale text.")
    if metres_per_unit is None and entity.doc is None:
        raise ValueError("Specify drawing units before tagging a detached text.")
    factor = unit_factor(entity.doc, metres_per_unit)
    data = _data(entity)
    if text_type is None and data is not None and "text_type" in data:
        text_type = data["text_type"]
        text_type_height_mm(text_type)
    if text_type is not None:
        height = text_type_height_mm(text_type)
        message = "The printed height must match the selected text type."
        if paper_mm is not None and _positive(paper_mm, message) != height:
            raise ValueError(message)
    else:
        height = paper_height_mm(entity.doc) if paper_mm is None else _paper_height(paper_mm)
    entity.set_xdata(APPID, _text_tags(factor, height, text_type=text_type,
                                      data=data, old_tags=_tags(entity)))


tag_text = annotate_text


def _height_field(entity):
    return "char_height" if entity.dxftype() == "MTEXT" else "height"


def _locked(drawing, entity):
    name = entity.dxf.get("layer", "0")
    return name in drawing.layers and drawing.layers.get(name).is_locked()


def _fingerprint(entity):
    field = _height_field(entity)
    value = entity.dxf.get(field, 0)
    return (entity.dxf.get("owner"), entity.dxf.get("layer"), str(value), _tags(entity))


def _legacy_room_units(drawing, label):
    from . import actions

    data = actions._data(label)
    if not data or data.get("type") != "room-label":
        return None
    references = [str(tag.value) for tag in label.get_xdata(actions.APPID) if tag.code == 1005]
    if len(references) != 1:
        return None
    boundary = drawing.entitydb.get(references[0])
    if boundary is None or not boundary.is_alive or boundary.dxf.get("owner") != label.dxf.get("owner"):
        return None
    source = actions._data(boundary)
    if not source or source.get("type") != "room":
        return None
    links = [str(tag.value) for tag in boundary.get_xdata(actions.APPID) if tag.code == 1005]
    if links != [label.dxf.handle] or source.get("room_id") != data.get("room_id"):
        return None
    return source.get("metres_per_unit")


@dataclass(frozen=True)
class TextChange:
    entity: object
    height: float
    tags: tuple
    old_height: float
    old_tags: tuple
    fingerprint: tuple
    frame: object | None = None
    geometry_before: tuple | None = None


@dataclass
class TextUpdatePlan:
    changes: tuple
    statuses: dict
    warnings: tuple
    _drawing: object
    _scale: float
    _paper_mm: float = PAPER_HEIGHT_MM

    @property
    def changed_entities(self):
        return tuple(entity for change in self.changes
                     for entity in ((change.entity, change.frame) if change.frame is not None
                                    else (change.entity,)))


def annotation_update_plan(document, *, include_legacy=False, _candidates=None):
    """Read-only plan; explicit working-scale changes also adopt older rooms."""
    drawing = document.doc
    changes, statuses = [], {}
    candidates = (drawing.modelspace() if _candidates is None or include_legacy
                  else _candidates.tagged(APPID))
    for entity in candidates:
        if entity.dxftype() not in ("TEXT", "MTEXT"):
            continue
        data = _data(entity)
        factor = data.get("metres_per_unit") if data is not None else None
        if data is None and include_legacy:
            factor = _legacy_room_units(drawing, entity)
        if factor is None:
            continue
        handle = entity.dxf.handle
        try:
            factor = metres_per_unit(document, factor)
            text_type = data.get("text_type") if data is not None else None
            if data is not None and "text_type" in data:
                text_type_height_mm(text_type)
            height = text_height(document, factor, text_type=text_type)
            paper_mm = (paper_height_mm(document) if text_type is None
                        else text_type_height_mm(text_type))
            old_tags = _tags(entity)
            tags = _text_tags(factor, paper_mm, text_type=text_type,
                              data=data, old_tags=old_tags)
        except ValueError:
            statuses[handle] = "invalid"
            continue
        old_height = float(entity.dxf.get(_height_field(entity), 0))
        needs_update = not math.isclose(old_height, height, rel_tol=1e-12, abs_tol=0) or tags != old_tags
        if needs_update and _locked(drawing, entity):
            statuses[handle] = "locked"
            continue
        statuses[handle] = "valid"
        if needs_update:
            # A callout has a native rectangle which must grow/shrink with
            # its ARCHTEXT paper height.  Validate the reciprocal link and
            # capture both entities for atomic undo before altering the text.
            frame, geometry = None, None
            from .textcallout import is_callout_text, linked_frame, capture_frame
            if is_callout_text(entity):
                try:
                    frame = linked_frame(document, entity)
                    if _locked(drawing, frame):
                        statuses[handle] = "locked"
                        continue
                    geometry = capture_frame(entity, frame)
                except (ValueError, KeyError, AttributeError):
                    statuses[handle] = "invalid"
                    continue
            changes.append(TextChange(entity, height, tags, old_height, old_tags,
                                      _fingerprint(entity), frame, geometry))
    warnings = []
    if "locked" in statuses.values():
        warnings.append("Some Architecture text is on a locked layer and could not be resized.")
    if "invalid" in statuses.values():
        warnings.append("Some Architecture text has invalid drawing units, working scale or text type.")
    scale, paper_mm = annotation_settings(document)
    return TextUpdatePlan(tuple(changes), statuses, tuple(warnings), drawing, scale, paper_mm)


def _restore(change):
    if change.frame is not None and change.frame.is_alive and change.geometry_before is not None:
        from .textcallout import restore_frame
        restore_frame(change.entity, change.frame, change.geometry_before)
    change.entity.dxf.set(_height_field(change.entity), change.old_height)
    if change.old_tags:
        change.entity.set_xdata(APPID, change.old_tags)
    elif change.entity.has_xdata(APPID):
        change.entity.discard_xdata(APPID)


def remove_unused_appid(document):
    if APPID in document.doc.appids and not any(
            entity.has_xdata(APPID) for block in document.doc.blocks for entity in block):
        document.doc.appids.remove(APPID)


def _callout_frame_unchanged(document, change):
    """Reject stale scale plans before moving another entity's callout frame."""
    if change.frame is None:
        return True
    if not change.frame.is_alive or _locked(document.doc, change.frame):
        return False
    from .textcallout import linked_frame, capture_frame
    try:
        return (linked_frame(document, change.entity) is change.frame
                and capture_frame(change.entity, change.frame) == change.geometry_before)
    except (ValueError, KeyError, AttributeError, TypeError):
        return False


def apply_annotation_updates(document, plan):
    if document.doc is not plan._drawing or annotation_settings(document) != (plan._scale, plan._paper_mm) or any(
            not change.entity.is_alive or _fingerprint(change.entity) != change.fingerprint
            or _locked(document.doc, change.entity)
            or not _callout_frame_unchanged(document, change) for change in plan.changes):
        raise ValueError("Architecture text changed or became locked before resizing.")
    created = bool(plan.changes and APPID not in document.doc.appids)
    applied, dirty = [], document.dirty
    try:
        if created:
            document.doc.appids.add(APPID)
        for change in plan.changes:
            applied.append(change)
            change.entity.dxf.set(_height_field(change.entity), change.height)
            change.entity.set_xdata(APPID, change.tags)
            if change.frame is not None:
                from .textcallout import refit_callout
                refit_callout(document, change.entity)
    except Exception:
        for change in reversed(applied):
            _restore(change)
        if created:
            remove_unused_appid(document)
        document.dirty = dirty
        raise
    if plan.changes:
        document.dirty = True
    return plan.changed_entities


def refresh_texts(document, *, include_legacy=False):
    plan = annotation_update_plan(document, include_legacy=include_legacy)
    apply_annotation_updates(document, plan)
    return plan


class SetWorkingScaleCommand(Command):
    """Set Model scale and paper-text height, adopting older rooms in one step."""
    name = "Architecture working scale"
    needs_regen = True

    def __init__(self, document, denominator, *, paper_height_mm=PAPER_HEIGHT_MM):
        from .actions import _check_modelspace

        _check_modelspace(document)
        self.denominator = _positive(denominator, "The working scale must be finite and greater than zero.")
        self.paper_height_mm = _paper_height(paper_height_mm)
        self.scale_name = f"1:{self.denominator:g}"
        self.plan = None
        self.dimension_plan = None
        self.level_plan = None
        self._created_scale = None
        self._created_scale_dict = self._created_variables = False
        self._old_name = None
        self._created_appid = False
        self._created_settings = False
        self._old_paper_value = None

    @property
    def warnings(self):
        return tuple(dict.fromkeys(
            warning for plan in (self.plan, self.dimension_plan, self.level_plan) if plan is not None
            for warning in plan.warnings))

    def _restore_paper_height(self, drawing):
        settings = _settings_dictionary(drawing)
        if self._old_paper_value is not None:
            settings.set_or_add_dict_var(PAPER_HEIGHT_KEY, self._old_paper_value)
        elif settings is not None and PAPER_HEIGHT_KEY in settings:
            _remove_created_entry(drawing, settings, PAPER_HEIGHT_KEY)
        if self._created_settings and settings is not None and not len(settings):
            _remove_created_entry(drawing, drawing.rootdict, SETTINGS_KEY)

    def _restore_scale(self, drawing):
        variables = drawing.rootdict.get("AcDbVariableDictionary")
        if self._old_name is not None:
            variables.set_or_add_dict_var("CANNOSCALE", self._old_name)
        elif variables is not None and "CANNOSCALE" in variables:
            _remove_created_entry(drawing, variables, "CANNOSCALE")
        if self._created_variables and variables is not None and not len(variables):
            _remove_created_entry(drawing, drawing.rootdict, "AcDbVariableDictionary")
        if self._created_scale is not None:
            scales = drawing.rootdict.get("ACAD_SCALELIST")
            # Preserve a scale if another object has started referencing it.
            in_use = any(
                any(rep.scale.handle == self._created_scale.handle
                    for rep in annotative.representations(entity))
                for block in drawing.blocks for entity in block
                if entity.has_extension_dict)
            in_use = in_use or any(
                (value := annotative.viewport_scale(entity)) is not None
                and value.handle == self._created_scale.handle
                for layout in drawing.layouts for entity in layout.query("VIEWPORT"))
            if scales is not None and not in_use:
                record = drawing.entitydb.get(self._created_scale.handle)
                for key, value in tuple(scales.items()):
                    if value.dxf.handle == self._created_scale.handle:
                        scales.discard(key)
                if record is not None and record.is_alive:
                    drawing.objects.delete_entity(record)
                if self._created_scale_dict and not len(scales):
                    _remove_created_entry(drawing, drawing.rootdict, "ACAD_SCALELIST")

    def do(self, document):
        from .dimensions import (dimension_update_plan, apply_dimension_updates,
                                 restore_dimension_updates, finalize_dimension_updates)
        from .levelmarkers import level_scale_plan, apply_level_scales, restore_level_scales

        drawing, dirty = document.doc, document.dirty
        revision = document.revision
        previous_scale = working_scale(document)
        current = annotative.find_scale(drawing, self.scale_name)
        if current is not None and not math.isclose(current.factor, self.denominator, rel_tol=1e-12):
            raise ValueError("The named annotation scale has a different ratio. Choose another scale.")
        settings = _settings_dictionary(drawing)
        variable = _paper_variable(settings)
        self._created_settings = settings is None
        self._old_paper_value = variable.dxf.value if variable is not None else None
        self._old_name = annotative._variable(drawing, "CANNOSCALE")
        self._created_scale_dict = drawing.rootdict.get("ACAD_SCALELIST") is None
        self._created_variables = drawing.rootdict.get("AcDbVariableDictionary") is None
        self._created_appid = APPID not in drawing.appids
        self._created_scale = None
        dimensions_applied = text_applied = levels_applied = False
        try:
            scale = current or annotative.ensure_scale(drawing, self.scale_name, 1, self.denominator)
            if current is None:
                self._created_scale = scale
            annotative.set_current_scale(drawing, scale)
            if settings is None:
                settings = drawing.rootdict.add_new_dict(SETTINGS_KEY, hard_owned=True)
            settings.set_or_add_dict_var(PAPER_HEIGHT_KEY, f"{self.paper_height_mm:g}")
            self.plan = annotation_update_plan(document, include_legacy=True)
            self.dimension_plan = dimension_update_plan(document)
            self.level_plan = level_scale_plan(document,legacy_scale=previous_scale)
            # Keep the old native dimension blocks until all text changes
            # have succeeded, so a failed scale command is fully reversible.
            apply_dimension_updates(document, self.dimension_plan, keep_old_blocks=True)
            dimensions_applied = True
            apply_annotation_updates(document, self.plan)
            text_applied = True
            apply_level_scales(document,self.level_plan)
            levels_applied = True
            finalize_dimension_updates(document, self.dimension_plan)
        except Exception:
            if levels_applied:
                restore_level_scales(document,self.level_plan)
            if text_applied:
                for change in reversed(self.plan.changes):
                    _restore(change)
            if dimensions_applied:
                restore_dimension_updates(document, self.dimension_plan)
            self._restore_paper_height(drawing)
            self._restore_scale(drawing)
            if self._created_appid:
                remove_unused_appid(document)
            document.dirty = dirty
            document.revision = revision
            raise
        document.dirty = True

    def undo(self, document):
        from .dimensions import restore_dimension_updates
        from .levelmarkers import restore_level_scales

        if self.level_plan is not None:
            restore_level_scales(document,self.level_plan)
        if self.plan is not None:
            for change in reversed(self.plan.changes):
                if change.entity.is_alive:
                    _restore(change)
        if self.dimension_plan is not None:
            restore_dimension_updates(document, self.dimension_plan)
        self._restore_paper_height(document.doc)
        self._restore_scale(document.doc)
        if self._created_appid:
            remove_unused_appid(document)
        document.dirty = True
