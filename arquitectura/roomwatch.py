# SPDX-License-Identifier: GPL-3.0-or-later
"""Refresh Architecture's derived drawing parts at the host change signal.

IngeCAD 0.7 exposes no generic plugin history reactor.  This observer uses
ToolController.changed without replacing host methods: commands and committed
grips emit it synchronously, as do undo/redo and document attachment.  Labels
are derived from current contours, so recalculation adds no undo-stack entry.

Headless callers must use roomassoc.refresh_rooms explicitly.  An already-open
drawing gets its observer when a room tool or the refresh command is first used;
the plugin's on_document_open hook handles newly created/opened documents.
"""
from __future__ import annotations

import weakref

from PySide6.QtCore import QObject, QTimer, Slot

from core.i18n import tr


_ATTRIBUTE = "_arquitectura_room_watch"


def _weak(value):
    try:
        return weakref.ref(value)
    except TypeError:
        # Small test/service hosts need not be QObjects or weak-referenceable.
        return lambda: value


def _copy_groups(history):
    """Current copies of the applied operation, kept as separate groups.

    Native COPY destroys and recreates clones on redo.  Read its live .copies
    each time instead of caching handles or guessing source/copy order.
    """
    commands = getattr(history, "_undo", ()) if history is not None else ()
    if not commands:
        return ()
    groups = []

    def visit(command):
        copies = getattr(command, "copies", None)
        if copies:
            groups.append(tuple(copies))
        for child in getattr(command, "commands", ()) or ():
            visit(child)

    visit(commands[-1])
    return tuple(groups)


class RoomWatch(QObject):
    def __init__(self, host):
        super().__init__(host if isinstance(host, QObject) else None)
        self._host = _weak(host)
        self._tools = getattr(host, "tools", None)
        self._busy = False
        self._stopped = False
        self._last_document = None
        self._last_revision = None
        self._last_warnings = ()
        self._force_pending = False
        self.last_plan = None
        self.last_pillar_plan = self.last_quantity_plan = self.last_text_plan = None
        self.last_dimension_plan = self.last_fill_plan = None
        self.last_parcel_plan = None
        self.last_level_plan = None
        manager = getattr(host, "plugins", None)
        loaded = getattr(manager, "loaded", {}).get("arquitectura") if manager else None
        self._spec = getattr(loaded, "spec", None)
        self._retry_timer = QTimer(self)
        self._retry_timer.setSingleShot(True)
        self._retry_timer.setInterval(100)
        self._retry_timer.timeout.connect(self._retry)
        # The host's native CANNOSCALE command updates history and redraws
        # without emitting ToolController.changed. Listen to the visible
        # control and also inspect the scale and paper text height at a
        # low-cost timer tick; no host methods are replaced and scripted
        # edits to either annotation setting are caught.
        self._last_scale = self._scale_marker(host)
        self._scale_timer = QTimer(self)
        self._scale_timer.setInterval(250)
        self._scale_timer.timeout.connect(self._check_scale)
        self._scale_timer.start()
        self._scale_control = getattr(host, "_anno_scale_combo", None)
        if self._scale_control is not None:
            self._scale_control.activated.connect(self._check_scale)
        signal = getattr(self._tools, "changed", None)
        if signal is not None:
            signal.connect(self.on_changed)

    def matches_host(self, host):
        if self._stopped or self._host() is not host:
            return False
        manager = getattr(host, "plugins", None)
        loaded = getattr(manager, "loaded", {}).get("arquitectura") if manager else None
        return getattr(loaded, "spec", None) is self._spec

    def stop(self):
        self._stopped = True
        self._retry_timer.stop()
        self._scale_timer.stop()
        if self._scale_control is not None:
            try:
                self._scale_control.activated.disconnect(self._check_scale)
            except (RuntimeError, TypeError):
                pass
        signal = getattr(self._tools, "changed", None)
        if signal is not None:
            try:
                signal.disconnect(self.on_changed)
            except (RuntimeError, TypeError):
                pass

    def _active(self, host):
        if not self.matches_host(host):
            return False
        manager = getattr(host, "plugins", None)
        active = getattr(manager, "is_active", None)
        return active is None or active("arquitectura")

    def _echo(self, message):
        host = self._host()
        echo = getattr(host, "echo", None)
        if echo is None:
            echo = getattr(getattr(host, "command_line", None), "echo", None)
        if echo is not None:
            echo(message)

    @Slot()
    def on_changed(self):
        self.refresh()

    @Slot()
    def _retry(self):
        self.refresh(force=self._force_pending)

    def _scale_marker(self, host):
        document = getattr(host, "document", None)
        if document is None:
            return None
        from .annotations import annotation_settings

        try:
            return id(document), annotation_settings(document)
        except (ValueError, TypeError, ArithmeticError):
            return id(document), None

    @Slot()
    def _check_scale(self):
        host = self._host()
        if host is None or not self._active(host):
            return
        marker = self._scale_marker(host)
        if marker != self._last_scale:
            self.refresh(force=True)

    def refresh(self, *, force=False, refresh_stairs=False):
        host = self._host()
        if self._busy or self._stopped or host is None or not self._active(host):
            return None
        document = getattr(host, "document", None)
        tools = getattr(host, "tools", None)
        if document is None or tools is None:
            return None
        # A hot grip mutates its live entity before the history snapshot is
        # committed.  Waiting for the drop/cancel prevents preview changes
        # from leaking into a saved label or adding a separate undo action.
        if getattr(tools, "_grip_drag", None) is not None:
            self._force_pending = self._force_pending or force
            return None
        # SAVE processes GUI events while a worker reads the drawing.  Never
        # let a queued changed/repaint callback mutate that writer's input.
        if getattr(host, "_save_worker", None) is not None:
            self._force_pending = True
            if not self._retry_timer.isActive():
                self._retry_timer.start()
            return None
        revision = getattr(document, "revision", None)
        force = force or self._force_pending
        if (not force and document is self._last_document
                and revision == self._last_revision
                and self._scale_marker(host) == self._last_scale):
            return self.last_plan
        self._force_pending = False
        self._retry_timer.stop()
        self._busy = True
        try:
            from .wallcopyassoc import wall_copy_plan, apply_wall_copy_plan
            from .roomassoc import room_update_plan, apply_room_updates
            from .pillarassoc import pillar_update_plan, apply_pillar_updates
            from .quantities import quantity_update_plan, apply_quantity_updates
            from .annotations import annotation_update_plan, apply_annotation_updates, reuse_working_scales
            from .dimensions import dimension_update_plan, apply_dimension_updates
            from .levelmarkers import level_scale_plan, apply_level_scales
            from .polygonfill import fill_update_plan, apply_fill_updates
            from .parcel_area_table import parcel_update_plan, apply_parcel_updates
            from .ceilings import sync_plan as ceiling_sync_plan, apply_sync as apply_ceiling_sync
            from .ceiling_table import ceiling_table_plan, apply_ceiling_table
            from .association_candidates import AssociationCandidates

            history = getattr(host, "history", None)
            copies = _copy_groups(history)
            changed, warnings, gate_done, complete_regen = [], [], False, False
            previous_scale = (self._last_scale[1][0] if self._last_scale and self._last_scale[0]==id(document)
                              and self._last_scale[1] is not None else None)
            # A later plan can depend on an earlier association being rebound
            # after COPY. Build each plan after applying its predecessor.
            candidates = AssociationCandidates(document.doc)
            stages = (
                (lambda: wall_copy_plan(document, copy_groups=copies), apply_wall_copy_plan, "last_wall_copy_plan", False),
                (lambda: room_update_plan(document, copy_groups=copies, _candidates=candidates, refresh_stairs=refresh_stairs), apply_room_updates, "last_plan", False),
                (lambda: ceiling_sync_plan(document), apply_ceiling_sync, "last_ceiling_plan", True),
                (lambda: pillar_update_plan(document, copy_groups=copies, _candidates=candidates), apply_pillar_updates, "last_pillar_plan", True),
                (lambda: quantity_update_plan(document, copy_groups=copies, _candidates=candidates), apply_quantity_updates, "last_quantity_plan", True),
                (lambda: parcel_update_plan(document, _candidates=candidates), apply_parcel_updates, "last_parcel_plan", False),
                (lambda: ceiling_table_plan(document, _candidates=candidates), apply_ceiling_table, "last_ceiling_table_plan", False),
                (lambda: annotation_update_plan(document, _candidates=candidates), apply_annotation_updates, "last_text_plan", False),
                (lambda: dimension_update_plan(document, _candidates=candidates), apply_dimension_updates, "last_dimension_plan", True),
                (lambda: level_scale_plan(document,legacy_scale=previous_scale, _candidates=candidates), apply_level_scales, "last_level_plan", False),
                (lambda: fill_update_plan(document, copy_groups=copies, _candidates=candidates), apply_fill_updates, "last_fill_plan", True),
            )
            for build, apply, attribute, structural in stages:
                with reuse_working_scales():
                    plan = build()
                setattr(self, attribute, plan)
                warnings.extend(getattr(plan, "warnings", ()) or ())
                if not plan.changes and not getattr(plan, "detached", ()):
                    continue
                if not gate_done:
                    # The shared autosave gate also protects derived helpers.
                    gate = getattr(history, "before_mutation", None)
                    if gate is not None:
                        gate()
                    if getattr(host, "document", None) is not document:
                        self._force_pending = True
                        self._retry_timer.start()
                        return None
                    gate_done = True
                # A stage may add/remove entities or rebind XDATA. Do not
                # reuse its inventory for any subsequent read.
                candidates.invalidate()
                changed.extend(apply(document, plan))
                complete_regen = complete_regen or structural
            if changed or complete_regen:
                if complete_regen:
                    # New helpers and regenerated dimension blocks alter
                    # picking as well as display; clear their cached geometry.
                    for name in ("index", "snap_engine", "_model_snap_engine"):
                        cache = getattr(tools, name, None)
                        if cache is not None:
                            cache.invalidate()
                    invalidate = getattr(host, "invalidate_vp_model_cache", None)
                    if invalidate is not None:
                        invalidate()
                    regen = getattr(host, "regen_in_memory", None)
                    if regen is not None:
                        regen()
                    else:
                        self._redraw(host, document, changed)
                else:
                    self._redraw(host, document, changed)
            warnings = tuple(dict.fromkeys(warnings))
            if warnings != self._last_warnings:
                for message in warnings:
                    self._echo(tr("Architecture: {error}", error=tr(message)))
            self._last_warnings = warnings
            return self.last_plan
        except Exception as exc:
            # An observer must not interrupt the CAD command that has already
            # completed.  The engine rolls back its own update atomically.
            self._echo(tr("Architecture association update failed: {error}", error=str(exc)))
            return None
        finally:
            # Capture the revision after derived writes, otherwise redraw's
            # nested changed signal would schedule the same calculation.
            self._last_document = document
            self._last_revision = getattr(document, "revision", None)
            self._last_scale = self._scale_marker(host)
            self._busy = False

    def _redraw(self, host, document, entities):
        entities = tuple(entities)
        if not entities:
            return
        tools = getattr(host, "tools", None)
        invalidate = getattr(host, "invalidate_vp_model_cache", None)
        if invalidate is not None:
            invalidate()
        model = document.doc.modelspace()
        current = document.current_space()
        on_model_canvas = (current.block_record_handle == model.block_record_handle
                           and not getattr(document, "edit_block", None)
                           and getattr(tools, "space_vp", None) is None)
        if on_model_canvas:
            handles = [e.dxf.handle for e in entities
                       if e.is_alive and e.dxf.get("owner") is not None]
            # A longer area label changes its pick box as well as its look.
            # redraw_entities alone deliberately leaves these caches alone.
            for name in ("index", "snap_engine"):
                cache = getattr(tools, name, None)
                if cache is not None:
                    cache.remove_handles(handles)
                    cache.add_entities(entities)
            redraw = getattr(tools, "redraw_entities", None)
            if redraw is not None:
                redraw(entities)
                return
        else:
            # Model text must not be injected into a paper/block overlay when
            # the user undoes a model edit from another tab or active viewport.
            for name in ("index", "snap_engine", "_model_snap_engine"):
                cache = getattr(tools, name, None)
                if cache is not None:
                    cache.invalidate()
        regen = getattr(host, "regen_in_memory", None)
        if regen is not None:
            regen()


def ensure_room_watch(host, *, refresh=True):
    """Install one observer for this window, optionally syncing it immediately."""
    if host is None or getattr(host, "tools", None) is None:
        return None
    watch = getattr(host, _ATTRIBUTE, None)
    if watch is not None and not watch.matches_host(host):
        watch.stop()
        watch.deleteLater()
        watch = None
    if watch is None:
        watch = RoomWatch(host)
        setattr(host, _ATTRIBUTE, watch)
        if refresh:
            watch.refresh(force=True)
    return watch


def refresh_room_watch(host, *, force=True, refresh_stairs=False):
    """Manual/open-time sync, returning the engine plan for status reporting."""
    watch = ensure_room_watch(host, refresh=False)
    return watch.refresh(force=force, refresh_stairs=refresh_stairs) if watch is not None else None
