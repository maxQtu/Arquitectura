# SPDX-License-Identifier: GPL-3.0-or-later
"""Arquitectura for IngeCAD, basada en dev189."""
from pathlib import Path

from core.plugins import MenuItem, PluginSpec, SEPARATOR, Submenu, ToolbarItem, ToolbarSpec

ICON_DIR = Path(__file__).parent / "icons"
from .interface_theme import restore_saved_interface_theme
from .help_appearance import (install_help_appearance, help_appearance_command,
                              help_native_appearance_command)
from .viewport_performance import (install_viewport_performance, enable_viewport_performance,
                                   disable_viewport_performance)
from .cursor_performance import (install_cursor_performance, enable_cursor_performance,
                                 disable_cursor_performance)
from .help_controls import install_guide_snap_policy, toggle_help_visibility, toggle_help_snap
from .help_groups import group_options_command, delete_active_group_command, temporary_guides_command
from .toolbar_icons import install_toolbar_icon_manager, toolbar_icons_command
from .interface_settings import interface_settings_command
from .wall_fill_ui import wall_fill_command
from .hatch_visibility import hatch_off_command, hatch_on_command, hatch_toggle_command, hatch_visibility_regen_done
from .components import create_component, edit_selected_component, save_close_component
from .component_context import regen_done as component_context_regen_done
from .component_quickclose import install_component_exit_filter, sync_component_edit_controls
from .tools import RoomTool, RoomAutoTool, RoomRectangleTool
from .tools_lines import (
    ParallelWallTool, ParallelWallChainTool, LineOpeningDeleteTool,
    DoorDeleteTool, WindowDeleteTool,
)
from .tools_axis_edit import AxisWallMoveTool, AxisWallDeleteTool
from .tools_axis_properties import AxisWallPropertiesTool
from .tools_axis_batch_edit import (WallThicknessTool, WallMatchTool, WallAlignTool,
                                    OpeningMatchTool, OpeningCenterTool,
                                    OpeningDistanceTool, OpeningFlipTool, WallSplitTool)
from .tools_axis_openings import AxisDoorTool, AxisWindowTool, AxisOpeningDeleteTool, AxisOpeningEditTool
from .tools_axis_catalog import AxisCarpentryCatalogTool
from .tools_carpentry_repeat import RepeatAxisCarpentryTool
from .tools_custom_carpentry import CustomCarpentryTool
from .axis_property_palette import wall_property_sections
from .tools_axis_selection import AxisSelectionMoveTool, AxisSelectionDeleteTool
from .axis_native_optin import enable_native_bridge, disable_native_bridge, auto_enable_native_bridge
from .axis_preview_optin import enable_axis_grip_preview, disable_axis_grip_preview, auto_enable_axis_grip_preview
from .axis_selection_highlight import enable_wall_highlight, disable_wall_highlight, auto_enable_wall_highlight
from .tools_carpentry import (
    InteriorDoorTool, GlazedInteriorDoorTool, EntranceDoorTool, EntranceFixedDoorTool,
    ExteriorLavDoorTool, ExteriorComDoorTool, ExteriorLavB1DoorTool, ExteriorLavB2DoorTool,
    DoubleInteriorDoorTool, GlazedDoubleInteriorDoorTool, SectionalGarageDoorTool, SectionalGarageWicketTool,
    SlidingInteriorDoorTool, DoubleSlidingInteriorDoorTool,
    CenteredSlidingWardrobeDoorTool,
    SlidingExteriorDoorTool, ElevatorDoorTool, SwingGlassDoorTool,
    SingleLeafWindowTool, DoubleCasementWindowTool, DoubleSlidingWindowTool, MontanteSlidingWindowTool, VanoWindowTool,
    FloorSlidingWindowTool, TripleSlidingFloorWindowTool, FloorCasementWindowTool,
    SingleLeafFloorWindowTool, ShowcaseWindowTool, CarpentryEditTool, CarpentryDoorEditTool,
    CarpentryWindowEditTool,
)
from .tools_pillars import RectangularPillarTool, CircularPillarTool
from .tools_blockcopy import BlockCopyTool
from .tools_curvedwalls import CurvedWallTool
from .tools_quantities import RoomSumTool, PolylineVerticesTool, RoomTableTool, RoomSummaryTool
from .tools_parcel_area_table import ParcelAreaTableTool
from .tools_ceilings import CeilingTool, CeilingTableTool, CeilingOutlineTool
from .tools_carpentry_schedule import CarpentryScheduleTool
from .tools_areaincluded import IncludedAreaTool
from .tools_length import LengthTool
from .tools_measure import MeasureBetweenPointsTool
from .tools_roomfrompoly import RoomFromPolylineTool
from .tools_text import ArchitectureMiniTextTool, ArchitectureTextTool, ArchitectureTitleTextTool, ArchitectureLargeTextTool
from .tools_textcallout import TextCalloutTool
from .tools_levelmarkers import LevelMarkerTool
from .tools_dimensions import ArchitectureDimensionTool, ArchitectureTitleDimensionTool
from .dimensions import install_arch_dimension_reading

install_arch_dimension_reading()
from .tools_autodim import AutomaticDimensionTool
from .tools_dimension_chains import DimensionChainTool, DimensionSweepTool
from .tools_elevation_2d import (ProjectionTool, ProjectionSweepTool, ElevationLevelsTool,
                                 ElevationOpeningTool, ElevationFromPlanTool, ElevationSlabTool, ElevationClearTool)
from .tools_section_2d import (SectionWallTool, SectionSlabTool, SectionFoundationTool,
    SectionStairTool, SectionRoofTool, SectionOpeningTool, SectionMarkerTool)
from .tools_detail_2d import (MaterialBandTool, InsulationBandTool, MembraneBandTool,
    MaterialAreaTool, DetailBreakTool)
from .tools_measurement_report import MeasurementReportTool
from .tools_dimmatch import MatchDimensionTool
from .tools_angular_dimensions import ArchitectureAngularDimensionTool
from .tools_slope_dimensions import ArchitectureSlopeDimensionTool
from .tools_slope import RampSlopeTool
from .tools_anglelines import AngleLinesTool
from .tools_rectanglewalls import RectangularWallTool
from .tools_installations import PlumbingTool, DrainageTool
from .tools_divide import DivideBetweenLinesTool
from .tools_linepolygon import LinesToPolygonTool
from .tools_stairrun import StairPlanRunTool
from .tools_spiral_stairs import SpiralPlanTool
from .tools_ramprun import CurvedRampTool, RampOutlineTool, RampRouteTool, RampRunTool
from .tools_stairtwo import StairPlanTwoTool, StairPlanWinderTool
from .tools_stairthree import StairPlanThreeTool, StairPlanWinderThreeTool
from .tools_stair_terminal_turn import StairPlanTerminalTurnTool
from .tools_polygonfill import SolidPolygonTool, SolidPolygonByPointTool, SolidPolygonFromSelectionTool, SolidRectangleTool
from .tools_areahatch import HatchEnclosedAreasTool
from .tools_vertexinsert import AddVertexTool
from .tools_gml import ParcelGmlTool, BuildingGmlTool
from .tools_numbering import NumberingTool
from .tools_measuresum import MeasureSumTool
from .tools_textalign import AlignTextTool
from .tools_textmatch import MatchTextTool
from .tools_textedit import EditTextTool
from .tools_texttoline import RotateTextToLineTool
from .tools_texthorizontal import HorizontalTextsTool
from .tools_roofs import SlopedRoofTool, roof_layer_color_command
from .tools_selected_roof import SelectedRoofTool, escape_filter as selected_roof_escape_filter
from .tools_flatroofs import FlatRoofTool
from .tools_railings import RailingTool, GlassRailingTool, PetoTool, SeparatorSlatsTool, TorsionFenceTool, HandrailTool
from .railing_catalog import show_catalog as railing_catalog_command
from .tools_slabs import SlabTool, EditSlabTool, SlabOpeningTool, SlabEdgeTool, SlabCrossTool, SlabSegmentTool
from .tools_foundations import FoundationTool
from .foundations import show_catalog as foundation_catalog_command
from .slab_catalog import show_catalog as slab_catalog_command
from .slab_openings import remove_crosses_command
from .tools_xref_export import ExportXrefDxfTool
from .tools_igz_levels import export_igz_command
from .tools_auto_views import (automatic_views_command, automatic_elevations_command,
    automatic_isometrics_command, update_views_command, AutomaticSectionTool, AutomaticViewsCutTool,
    generate_in_master_command, GenerateInMasterTool)
def manage_levels_command(ctx, *args):
    from .manage_levels import manage_levels_command as run
    return run(ctx, *args)

from .managed_zones_ui import ManagedZoneTool
def files_command(ctx, *args):
    from .project_files_ui import files_command as run
    return run(ctx, *args)

def link_command(ctx, *args):
    from .project_files_ui import link_command as run
    return run(ctx, *args)

def sync_command(ctx, *args):
    from .project_files_ui import sync_command as run
    return run(ctx, *args)

def references_command(ctx, *args):
    from .project_workspace_ui import references_command as run
    return run(ctx, *args)

from .print_preflight import install_print_preflight

def coord_link_command(ctx, *args):
    from .project_coordination_ui import link_command
    return link_command(ctx, *args)
def projections_command(ctx, *args):
    from .plant_projections_ui import projections_command as run
    return run(ctx, *args)

def clear_command(ctx, *args):
    from .plant_projections_ui import clear_command as run
    return run(ctx, *args)

def plant_references_command(ctx, *args):
    from .plant_references_ui import configure_command as run
    return run(ctx, *args)

def plant_references_toggle(ctx, *args):
    from .plant_references_ui import toggle_command as run
    return run(ctx, *args)

def clear_references_command(ctx, *args):
    from .plant_references_ui import clear_references_command as run
    return run(ctx, *args)

def overhead_options_command(ctx, *args):
    from .overhead_projections_ui import options_command as run
    return run(ctx, *args)

def overhead_boundary_command(ctx, *args):
    from .overhead_projections_ui import boundary_command as run
    return run(ctx, *args)

from .tools_selectbyattribute import SelectByAttributeTool
from .tools_visibility import HideObjectsTool, ShowObjectsTool
from .tools_locking import LockObjectsTool, UnlockObjectsTool
from .tools_placefile import PlaceFileTool, PlaceScaledFileTool
from .tools_pdf_import import ImportPdfTool
from .tools_replacefile import ReplacePlacedFileTool
from .tools_placeblock import PlaceBlockTool
from .tools_libraryblock import PlaceLibraryBlockTool
from .tools_captureproperties import CapturePropertiesTool
from .tools_arrowesc import ScaleArrowTool, FilledScaleArrowTool
from .tools_arrowarc import CurvedFilledScaleArrowTool
from .tools_imageclip import ImageClipTool
from .tools_helplines import (
    HelpAxisXTool, HelpAxisYTool, HelpTwoPointsTool, HelpDivide2Tool, HelpThroughTool,
    HelpParallelTool, HelpPerpendicularTool, HelpAngleTool, HelpPercentTool,
    HelpEraseOneTool, HelpMultiParallelTool, HelpCircleTool,
)
from .nested_xrefs import install_nested_xref_support
from .locked_xref_display import install_locked_xref_display
from .text_selection import install_text_selection
from .advanced_print.xref_ctb import install_xref_plot_support
from .polygonfill import FILL_ERASE_REACTOR
from .carpentry_placement_preview import install_invalid_preview
from .plugin_hooks import (
    on_double_click, on_selection_changed, selection_input_filter, ERASE_REACTOR,
)
from .linked_elevations import TRACE_ERASE_REACTOR
from .stair_plan_occlusion import REACTOR as STAIR_OCCLUSION_REACTOR
from .axis_clipboard import on_copy as copy_axis_walls, paste_original_command
from .wallgrips import WALL_GRIP_HANDLER
from .axis_grips import AxisWallGripHandler
AXIS_GRIP_HANDLER = AxisWallGripHandler(WALL_GRIP_HANDLER)
from .block_library.placement import LibraryInsertTool
from .native_edit_selection import install_native_edit_selection
from .ai_tools import AI_TOOLS

# Core 0.7 expands only one XREF level. Enable attached nested project XREFs.
install_nested_xref_support()
install_locked_xref_display()
install_text_selection()


def architecture_selection_changed(ctx):
    install_native_edit_selection(ctx.host)
    auto_enable_native_bridge(ctx)
    auto_enable_axis_grip_preview(ctx)
    auto_enable_wall_highlight(ctx)
    install_invalid_preview(ctx.host)
    return on_selection_changed(ctx)

def architecture_regen_done(ctx, layout):
    hatch_visibility_regen_done(ctx, layout)
    component_context_regen_done(ctx, layout)
    sync_component_edit_controls(ctx.host)
    # 2D: do not schedule project/view regeneration after a normal REGEN.
    from .room_summary_ui import queue_xref_refresh
    queue_xref_refresh(ctx, layout)


def room_document_opened(ctx, document):
    # Schedule out-of-date notices first: QTimer.singleShot(0) inside them
    # fires on the first event-loop turn after opening finishes, the
    # earliest a modal dialog can appear without breaking the open.
    try:
        from .dxf_save_default import schedule_dxf_notice
        schedule_dxf_notice(ctx)
    except Exception:
        pass
    try:
        from .carpentry_sheet import check_sheet_on_open
        check_sheet_on_open(ctx, document)
    except Exception:
        pass
    try:
        from .view_open_notice import check_views_on_open
        check_views_on_open(ctx, document)
    except Exception:
        pass
    try:
        from .view_open_notice import check_master_on_open
        check_master_on_open(ctx, document)
    except Exception:
        pass
    try:
        # Reducida huérfana de una memoria borrada (cubierta sin
        # códigos): sin título ya no es de ninguna memoria y en la
        # dev.134 ni se podía seleccionar para borrarla a mano.
        from .carpentry_schedule import clean_orphan_reduced_plans
        if clean_orphan_reduced_plans(document):
            document.dirty = True
    except Exception:
        pass
    from .block_point_pick import install_block_point_pick

    # Office defaults (1:50, initial layers) only for a drawing that is
    # already architecture: a colleague's plan or a new drawing must open
    # exactly as it was, without new layers or asking to be saved
    # (Marco's review; the guard had been lost again in desarrollo).
    from .initial_layers import ensure_initial_layers, is_architecture_drawing
    if is_architecture_drawing(document.doc):
        from .startup_profile import initialize_annotation_scale
        if initialize_annotation_scale(document):
            refresh_scale = getattr(ctx.host, "_refresh_annotation_controls", None)
            if callable(refresh_scale):
                refresh_scale()
        if ensure_initial_layers(document.doc):
            document.dirty = True
    install_block_point_pick(document,ctx.host)
    install_cursor_performance(document)
    install_guide_snap_policy(document)
    install_native_edit_selection(ctx.host)
    # Enable native wall-aware MOVE/ERASE only once the plugin is active.
    auto_enable_native_bridge(ctx)
    auto_enable_axis_grip_preview(ctx)
    auto_enable_wall_highlight(ctx)
    from .roomwatch import refresh_room_watch
    from .toolbar_state import install_toolbar_state_persistence
    from .wallstretch import install_wall_stretch
    from .dxf_save_default import install_dxf_save_default
    from .plot_toolbar import install_plot_toolbar
    from .interface_bindings import install_interface_bindings
    from .annotation_overlay import install_annotation_overlay

    # Some host save/reload paths preserve the physical split wall and the
    # carpentry symbol but lose INGECAD_ARCH hints on the surrounding LINEs.
    # Restore only exact, unambiguous local matches so reopened walls remain
    # Architecture walls and deleting a door/window closes the gap again.
    try:
        from .linework import rehydrate_reopened_wall_hints
        rehydrate_reopened_wall_hints(document)
    except (ValueError, AttributeError, TypeError):
        pass

    refresh_room_watch(ctx.host, force=True)
    restore_saved_interface_theme()
    install_toolbar_state_persistence(ctx.host)
    install_toolbar_icon_manager(ctx.host)
    install_wall_stretch(ctx.host)
    install_dxf_save_default(ctx.host)
    install_plot_toolbar(ctx.host)
    # Apply saved CTB pens to ARCHPLACEFILE references in native PLOT/PUBLISH.
    install_xref_plot_support()
    install_print_preflight()
    install_interface_bindings(ctx.host)
    install_annotation_overlay(ctx.host)
    install_help_appearance(ctx.host)
    install_viewport_performance(ctx.host)
    install_invalid_preview(ctx.host)
    install_component_exit_filter(ctx.host)
    # The drawing viewport owns only a transparent, mouse-pass-through overlay;
    # axis faces and scene metadata remain untouched during the drag.
    # A help-line layer created by older versions was printable. Migrate it
    # once to No Plot, then preserve any explicit user change to the Plot flag.
    from .helplines import set_help_layer_nonplot_default, existing_help_layers
    for name in existing_help_layers(document):
        if set_help_layer_nonplot_default(document.doc, name):
            document.dirty = True
    # Case-only migration keeps the original layer handle, color and state.
    from .railings import normalize_layer_case
    if normalize_layer_case(document.doc):
        document.dirty = True
    # Plotting lineweights are applied when a command creates or uses its
    # layer, never on opening (Marco's review): a lineweight set by hand
    # must not be silently replaced every time the drawing opens.
    from .axis_scene_dxf import read_scene, refresh_side_window_plans as refresh_axis_side_windows
    from .linework import refresh_side_window_plans as refresh_native_side_windows
    from .roof_plan import sync_roof_plan
    from .stair_plan_occlusion import sync_opened as sync_stair_plan
    from .section_legacy import upgrade_section_mass_color
    from .axis_clipboard import install as install_axis_clipboard, detach_orphans
    install_axis_clipboard(ctx.host)
    scene = read_scene(document.doc)
    repaired = detach_orphans(document,scene)
    axis_changed = refresh_axis_side_windows(document.doc, scene)
    native_changed = refresh_native_side_windows(document.doc)
    stairs_changed = sync_stair_plan(document)
    section_mass_changed = upgrade_section_mass_color(document.doc)
    if sync_roof_plan(document.doc, scene) or axis_changed or native_changed or stairs_changed or repaired or section_mass_changed:
        document.dirty = True
        regenerate=getattr(ctx.host,'regen_in_memory',None)
        if regenerate is not None:
            regenerate()

    # 2D: no automatic project controller or host save/session adapters.


def quick_tools_command(ctx, *args):
    from .quick_tools import quick_tools_command as show_quick_tools
    return show_quick_tools(ctx, *args)


def open_advanced_print_command(ctx, *args):
    """Open the integrated Imprimir v0.1.22 panel on demand."""
    from .advanced_print import open_print_plugin
    return open_print_plugin(ctx, *args)


def stair_catalog_command(ctx, *args):
    from .structure_catalog import show_catalog
    return show_catalog(ctx, 'stairs')


def pillar_catalog_command(ctx, *args):
    from .structure_catalog import show_catalog
    return show_catalog(ctx, 'pillars')


def roof_catalog_command(ctx, *args):
    from .structure_catalog import show_catalog
    return show_catalog(ctx, 'roofs')


def ceiling_catalog_command(ctx, *args):
    from .ceiling_catalog import show_catalog
    return show_catalog(ctx)


def wall_catalog_command(ctx, *args):
    from .wall_catalog import show_catalog
    return show_catalog(ctx, *args)


def door_catalog_command(ctx, *args):
    from .carpentry_catalog import show_catalog
    return show_catalog(ctx, 'door')


def window_catalog_command(ctx, *args):
    from .carpentry_catalog import show_catalog
    return show_catalog(ctx, 'glazing')


def open_block_library_command(ctx, *args):
    """Integrated DXF library (former standalone Biblioteca de bloques)."""
    from .block_library.panel import show_library
    show_library(ctx)


def refresh_rooms_command(ctx, *args):
    from core.i18n import tr
    from .roomwatch import refresh_room_watch

    if ctx.document is None:
        ctx.echo(tr("Open a drawing first."))
        return
    plan = refresh_room_watch(ctx.host, force=True, refresh_stairs=True)
    if plan is not None:
        count = sum(status == "valid" for status in plan.statuses.values())
        ctx.echo(tr("Room areas synchronized: {count} associated label(s).", count=count))


def refresh_pillars_command(ctx, *args):
    from core.i18n import tr
    from .roomwatch import refresh_room_watch

    if ctx.document is None:
        ctx.echo(tr("Open a drawing first."))
        return
    refresh_room_watch(ctx.host, force=True)
    watch = getattr(ctx.host, "_arquitectura_room_watch", None)
    plan = getattr(watch, "last_pillar_plan", None)
    if plan is not None:
        ctx.echo(tr("Pillar axes and solid fills synchronized."))


def layer_colors_command(ctx, *args):
    """Update an existing drawing's requested layer colors in one undo step."""
    from core.i18n import tr
    from .layercolors import update_architecture_layer_colors

    try:
        command = update_architecture_layer_colors(ctx.document)
        if command is None:
            ctx.echo(tr("No architecture layer colors need updating."))
            return
        ctx.execute(command)
    except ValueError as exc:
        ctx.echo(tr(str(exc)))
        return
    ctx.echo(tr("Architecture layer colors updated: {layers} layer(s), {lines} drainage line(s).",
                layers=command.layer_count, lines=command.drainage_count))



def delete_help_lines_command(ctx, *args):
    from core.i18n import tr
    from .helplines import delete_help_lines, HELP_LAYER, canonical_help_layer

    if ctx.document is None:
        ctx.echo(tr("Open a drawing first."))
        return
    try:
        command = delete_help_lines(ctx.document)
        if not command.entities:
            ctx.echo(tr("No help lines to delete."))
            return
        # Preserve the fast original Alt+B for drawings with General only.
        # If grouped guides exist, protect against deleting hidden groups.
        if any(canonical_help_layer(e.dxf.layer) != HELP_LAYER for e in command.entities):
            from PySide6.QtWidgets import QMessageBox
            answer = QMessageBox.question(ctx.host, "Borrar todas las auxiliares",
                f"Se borrarán {len(command.entities)} auxiliares de TODOS los grupos, incluso los ocultos. ¿Continuar?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        ctx.execute(command)
    except ValueError as exc:
        ctx.echo(tr(str(exc)))
        return
    ctx.echo(tr("Help lines deleted: {count}.", count=len(command.entities)))


def help_command(ctx, *args):
    from core.i18n import tr

    for message in (
        "Arquitectura 0.41.1 — calidad gráfica y actualización de vistas automáticas 2D; IGZ.",
        "ARCHQUICK: buscar herramientas por nombre, comando o alias; recientes primero.",
        "ARCHBLOCKLIB: búsqueda DXF, favoritos y recientes; Tab gira 45°, Mayús+Tab simetría, Intro termina la inserción múltiple.",
        "ARCHBLOCKCOPY: doble clic en un bloque ordinario; Tab o Ctrl+clic gira 45°, Mayús+clic simetría, clics sucesivos colocan copias, Esc termina.",
        "ARCHLAYERCOLORS: actualizar los colores de capas de Arquitectura, incluidos tabiques (153), forjados (9) y corte de secciones (7).",
        "ARCHWALL: thickness and two insertion points; Tab cycles the insertion axis through first face, center and opposite face.",
        "ARCHWALLTHICKNESS / ARCHWALLMATCH: selección múltiple; Tab alterna eje y caras fijas; Intro aplica.",
        "ARCHWALLALIGN: selecciona cara longitudinal de referencia y caras paralelas de destino; Intro aplica.",
        "ARCHWALLSPLIT: selecciona un muro recto y su punto de división; no corta carpinterías.",
        "ARCHOPENMATCH: origen de catálogo y destinos de la misma familia; conserva centros y orientación.",
        "ARCHOPENCENTER / ARCHOPENDISTANCE / ARCHDOORFLIP: selección múltiple; Tab alterna referencia o apertura; Intro aplica.",
        "ARCHRECTWALL: uses the last continuous-wall thickness; pick two opposite corners; Tab switches Inside, Center or Outside; all four sides join automatically.",
        "ARCHCURVEDWALL: thickness, start point, end point, middle point on the curve, thickness side.",
        "ARCHCHAIN: traza un muro continuo; Tab cambia el eje de inserción; Esc cierra el contorno y Enter termina el trazado abierto.",
        "New walls clean touching junctions automatically on insertion, in the same undo step.",
        "Los encuentros de los muros inteligentes se calculan desde sus ejes, sin herramientas manuales de limpieza.",
        "Choose a door or window type from the Architecture menu.",
        "ARCHDOOR: interior door; opening width, wall face, center, hinge jamb and opening side.",
        "ARCHDOORENTRANCEFIXED: total opening width; the leaf stays 90 cm and the fixed sidelight adapts.",
        "The fixed sidelight is opposite the selected hinge jamb; total width includes the frame profiles.",
        "ARCHDOORELEVATOR: fixed 1.10 m opening, wall face, opening center and frame side; two central sliding leaves.",
        "ARCHDOORSLIDING: single-leaf sliding door; opening width, wall face, center and sliding direction.",
        "ARCHDOORSLIDINGDOUBLE: double-leaf sliding door; opening width, wall face and center, with symmetric opening to both sides.",
        "ARCHDOORWARDROBE: sliding wardrobe door; default opening 0.60 m, leaves from 0.35 to 0.60 m, automatically centered in the available wall span and wall thickness.",
        "Wardrobe doors use 5 cm jambs, 2 cm sliding leaves in centered tracks, and two ByLayer lines across the opening at the wall faces.",
        "Pick the door hinge jamb or sliding direction with the mouse, then the opening side.",
        "ARCHWINDOW: one-leaf window; opening width, wall face, center and frame side.",
        "ARCHWINDOWSTOREFRONT: opening width, wall face, center and profile side; continuous glazing with fixed end frames.",
        "Las ventanas y ventanales en esquina estan retirados desde dev25; los DXF existentes siguen reconociendose para poder eliminarlos.",
        "ARCHWINDOWFLOOR: two-leaf sliding full-height window; the floor line is dashed.",
        "ARCHWINDOWFLOORCASEMENT: two-leaf casement full-height window; opening width, wall face, center and profile side.",
        "ARCHWINDOWFLOORTRIPLE: three-leaf sliding full-height window; three staggered tracks, two overlaps and a dashed floor line.",
        "Frame widths, door leaf thickness and profile depths use fixed sizes in drawing units.",
        "Doble clic en una carpintería inteligente para editarla. ARCHCARPENTRYREPEAT copia una carpintería inteligente seleccionada.",
        "ARCHOPENEDIT: select the symbol; edit position, opening width, hand or side.",
        "ARCHOPENDELETE: select the symbol to close its opening safely.",
        "Native ERASE/Supr of a recognized Architecture door/window closes its opening automatically.",
        "Native ERASE/Supr of a recognized intersecting Architecture wall restores the cut in the surviving wall automatically.",
        "ARCHPILLARRECT: width, depth, optional Align to line or wall face, corner insertion; Tab rotates 45 degrees, Shift+Tab mirrors, Ctrl+click rotates 90 degrees.",
        "ARCHPILLARCIRCLE: diameter, center.",
        "Pillars include a black solid fill; outlines use ACI 153 and centre axes use ACI 7, ending at the outline.",
        "ARCHPILLARREFRESH: add or update axes and fills on existing Architecture pillars.",
        "ARCHROOFSELECTED: polilínea cerrada, Puntos o Rectángulo, marcar aleros, Esc o Intro; vuelo, pendientes individuales, forjado plano o inclinado y doble clic para editar.",
        "ARCHSLOPEDROOF (compatibilidad; fuera del catálogo): select a closed straight-sided outline or Rectangle, set the overhang and common slope, then Enter to create the roof.",
        "Sloped roofs create one plane per effective side, including concave L and U outlines, with equal-height eaves and a common positive slope; their editable output is a 2D plan.",
        "Roof annotations add one drainage arrow and slope label per plane, with a 3 mm paper height; switch them on or off in the preview.",
        "ARQ-CUBIERTAS uses color 153; ARCHROOFCOLOR updates an existing roof layer without adding geometry.",
        "ARCHFLATROOF: select an open or closed outline or Rectangle; create inward parallels at 0.20 m and 0.25 m in colors 153, 153 and 8.",
        "ARCHROOM: room name, boundary vertices or Internal point.",
        "ARCHROOMRECT: room name and two opposite rectangle corners.",
        "ARCHROOMAUTO: room name and a point inside a closed room. Tab enables multiple rooms.",
        "ARCHROOMPOLYGON: select an existing closed polyline, name the room and place its associated area label.",
        "Room areas use the drawing units automatically; unitless drawings use one metre per drawing unit.",
        "ARCHROOMSUM: select room contours or labels, Enter, then place the associated total.",
        "ARCHROOMTABLE: selecciona estancias útiles, recintos construidos y coloca el cuadro vinculado.",
        "ARCHROOMSUMMARY: selecciona cuadros de superficies o XREF, configura el resumen y colócalo.",
        "ARCHHELPANGLE / ARCHHELPPERCENT: admite líneas de ayuda como referencia y crea dos guías simétricas respecto al eje vertical del punto de inserción. COPY/COPIAR permite copiar guías visibles y desbloqueadas.",
        "Barandilla / peto: cota de arranque en metros respecto al suelo de la planta, independiente de la altura.",
        "ARCHCARPENTRYMEMORY: selecciona plantas XREF, genera su memoria de carpintería y actualízala con doble clic en el título.",
        "ARCHTEXT: enter text once, place copies at 2.25 mm paper height until Esc.",
        "ARCHTEXTCALLOUT: choose leader origin and box corner, then enter text; double click the text to resize the box.",
        "ARCHTEXTTITLE: enter text once, place copies at 4 mm paper height until Esc.",
        "ARCHTEXT8: enter text once, place copies at 8 mm paper height until Esc.",
        "Text sizes follow the drawing annotation scale; use IngeCAD's scale control when needed.",
        "Intro: aceptar texto; Mayús+Intro: nueva línea; Esc: cancelar.",
        "ARCHDIMENSION: always aligned; two measurement points and the dimension line position, with oblique ticks and short extension lines.",
        "ARCHAUTODIMENSION: dimension enclosures or stairs in plan. Tab switches interior/exterior. Press Esc to finish.",
        "ARCHDIMCHAIN: pick measurement points, Enter, then place the chain; Tab toggles total.",
        "ARCHDIMSWEEP: pick two sweep endpoints, then place the chain; Tab toggles total.",
        "ARCHELEVPROJECT / ARQPROYECTAPUNTOS: eje de fachada, puntos, Intro; Tab traslada a alzado horizontal.",
        "ARCHELEVSWEEP / ARQPROYECTABARRIDO: barrido sobre planta, incluidas referencias emplazadas; Tab traslada.",
        "ARCHELEVLEVELS: cotas horizontales relativas en metros, separadas por ;.",
        "ARCHELEVOPENING: antepecho y altura en metros; dos jambas; Tab alterna ventana, puerta y hueco.",
        "ARCHELEVFROMPLAN: selecciona carpintería inteligente con alturas explícitas y coloca su alzado.",
        "ARCHELEVSLAB: canto en metros y dos extremos; Tab cambia el lado del canto.",
        "ARCHELEVCLEAR: borra solo auxiliares creadas por asistentes de alzado 2D.",
        "ARCHSECWALL / ARCHSECSLAB / ARCHSECROOF: espesores en metros separados por ;, dos puntos, Tab cambia referencia, R alterna rayado.",
        "ARCHSECFOUNDATION: ancho y canto en metros; coloca zapatas rectangulares; Tab cambia referencia.",
        "ARCHSECSTAIR: numero de contrahuellas y espesor de losa; dos puntos de nivel; Tab alterna losa o solo peldanos.",
        "ARCHSECOPENING: espesor, antepecho, altura, marco en metros; Tab alterna ventana, puerta y hueco.",
        "ARCHSECMARK: referencia y extremos del corte; Tab invierte direccion de vista.",
        "ARCHDETAILBAND / ARCHDETAILINSULATION / ARCHDETAILMEMBRANE: franja por puntos, Tab izquierda/eje/derecha; Intro confirma, U retira punto, R alterna rayado.",
        "ARCHDETAILAREA: material y escala, marca vertices; Tab rota trama, Intro cierra y crea.",
        "ARCHDETAILBREAK: dos puntos para simbolo de rotura; Tab invierte zigzag.",
        "ARCHMEASUREMENTREPORT / ARQMEDICIONES: elegir orígenes, revisar grupos y coeficientes, insertar/actualizar cuadro o exportar CSV.",
        "Muros, forjados y cubiertas multicapa: admite material:espesor en metros (ladrillo:0,12; lana mineral:0,08; camara:0,04).",
        "ARCHDIMENSIONTITLE: aligned title dimension with 5 mm paper text; two measurement points and the dimension line position.",
        "ARCHANGLEDIMENSION: select two straight lines, or press Enter to define the vertex and two sides, then place the dimension arc.",
        "ARCHSLOPEDIMENSION: select two straight lines, or press Enter to define the vertex and two sides, then place the arc; the label shows slope in percent.",
        "Slope dimensions show the absolute tangent times 100: 45 degrees equals 100 percent; perpendicular sides show infinity.",
        "Dimension text stays at 3 mm for normal, angular and slope dimensions, or 5 mm for title dimensions, at the drawing annotation scale.",
        "ARCHRAMPSLOPE: enter the slope percentage, pick the start point, the temporary horizontal reference and the inclined line's reach.",
        "Rampa-Pte creates one inclined line on the current layer; the horizontal reference is only used for direction and reach.",
        "ARCHANGLELINES: enter the angle in degrees, pick the start point, the temporary horizontal reference and the inclined line's reach.",
        "Angle creates one inclined line on the current layer; positive angles rise and negative angles fall, without drawing the horizontal reference.",
        "ARCHDIVIDEBETWEEN: equal parts, first LINE, second LINE and row position; N parts create N minus 1 interior points.",
        "Division points follow a perpendicular to the first line and use the current layer and point style.",
        "ARCHPOLYVERTICES: select a closed polyline and place its coordinate list; points and numbers mark its vertices.",
        "ARCHNUMBER: enter a prefix and place successive labels from 1 to 1000, with an increment of 1 and a 3 mm paper height.",
        "Numbering adds the hyphen automatically; Enter or Esc finishes and keeps the labels already placed.",
        "ARCHMEASURESUM: pick independent pairs of points to add their distances; each completed pair reports its length and the running total.",
        "Measurement sums use drawing units; Undo corrects the last input, Reset clears the total and Enter or Esc finishes.",
        "ARCHALIGNTEXT: select texts one by one in order, then Enter; the first text stays fixed and the rest align below it.",
        "ARCHMATCHTEXT: select a source text and then a destination text; size and compatible formatting are copied while content and position stay unchanged.",
        "ARCHMATCHDIMENSION: select a source dimension and then a destination dimension; visual properties are copied while target geometry and measurement stay unchanged.",
        "Text alignment uses rendered bounds and automatic spacing; Undo removes the last selection, Reset clears it and Esc cancels.",
        "Numbering, text alignment and text property matching are in the Documentation submenu.",
        "ARCHPLUMBING: guide points, Enter or Close, then side; three lines 5 cm apart in colors 190, 1 dashed and 5 continuous.",
        "ARCHDRAINAGE: spacing defaults to 0.15 m; Tab changes the insertion reference (right, center, left); Enter or Close creates two dashed lines using the layer color.",
        "Installation paths use ARQ-FONTANERIA and ARQ-SANEAMIENTO; these layers are ignored when detecting room areas.",
        "Internal islands and freestanding pillars are ignored; room areas include their footprint.",
        "Room contours can contain straight segments and circular arcs.",
        "Automatic contours follow the walls at creation; later label updates follow the room polygon.",
        "Lengths use drawing units. Room labels show the name and area in square meters.",
        "New room layers use color 190 without plotting; ARQ-ROTULOS uses color 153.",
        "Room area labels follow completed polygon edits, undo and redo while Architecture is active.",
        "ARCHSELECTBYATTRIBUTE: choose Lines, Polygons, Circles, Hatches, Blocks, Texts, Dimensions, Layer, Color, Object name, Walls, Doors, Windows or Pillars and select all matches in the active drawing space.",
        "ARCHHIDE: select objects to hide them from view and selection. ARCHSHOW restores objects hidden with ARCHHIDE in the current drawing space.",
        "ARCHHATCHTOGGLE: alterna la visibilidad temporal de los sombreados HATCH/MPOLYGON del dibujo activo. ARCHHATCHOFF y ARCHHATCHON permiten ocultarlos o mostrarlos directamente.",
        "ARCHSCALEARROW: flecha de contorno, dos clics. ARCHSCALEARROWFILLED: flecha maciza de dos clics y tamaño adaptado a la escala del dibujo.",
        "ARCHSCALEARROWCURVEDFILLED: flecha curva maciza por punto inicial, punto final y punto intermedio del arco; la punta va en el punto final.",
        "ARCHLEVEL: selecciona una linea horizontal a cota ±0.00, despues coloca cotas +/− en metros con clics sucesivos; al moverlas su valor permanece fijo.",
        "ARCHIMPORTPDF: insertar un PDF vectorial como bloque editable (líneas, rellenos y textos, capas del PDF) y escalarlo por referencia o factor; un PDF escaneado se ofrece como imagen de fondo.",
        "ARCHPLACEFILE: type a DWG/DXF file name from the current drawing folder or press Enter to browse; attaches at 0,0, scale 1 and rotation 0 degrees.",
        "ARCHEXPORTDXF: exportar una copia DWG AutoCAD 2000 o DXF con planos emplazados como bloques e imágenes copiadas en una carpeta relativa.",
        "ARCHPLACEBLOCK: choose an existing block, enter a uniform scale, then place it; Ctrl rotates 90 degrees and Shift mirrors.",
        "ARCHCREATECOMPONENT: select ordinary CAD entities, choose a component name; all INSERT copies share a native DXF block definition.",
        "Double click a component to edit. Double click outside the blue dashed frame to save and close automatically; all copies update.",
        "ARCHROOMREFRESH: associate earlier room labels and refresh an already-open drawing.",
        "ARCHLEVELMANAGER: asignar un dibujo emplazado a cada nivel del proyecto.",
        "ARCHAUTOVIEWS / ARQVISTAS: generar alzados, secciones e isométricas en un DXF independiente desde las plantas guardadas.",
        "ARCHGENERATEINMASTER / ARQGENERAR: generar alzados, secciones e isométricas en el propio plano maestro, reconociendo los cortes ya generados para DXF.",
        "ARCHCEILINGEDITPOLY: Ctrl+doble clic en un falso techo edita su polilínea (mover, añadir y quitar vértices).",
        "ARCHAUTOELEVATIONS / ARQALZADOSAUTO: alzados automáticos. ARCHAUTOSECTION / ARQSECCIONAUTO: marca dos puntos sobre una planta.",
        "ARCHAUTOISOMETRIC / ARQISOMETRICA: isométricas 2D. ARCHUPDATEVIEWS / ARQACTUALIZAVISTAS: regeneración expresa con copia de seguridad.",
        "ARCHEXPORTIGZ: exportar las plantas del gestor a grupos editables por nivel, con coordenadas comunes y cotas Z, en un archivo IngeTrazo IGZ.",
        "ARCHPROJECTREFERENCES (Referencias): configurar en el primer uso y mostrar/ocultar después; las opciones avanzadas conservan la configuración detallada.",
        "ARCHPROJECTFILES: registrar los DXF de planta en el coordinador.",
        "ARCHPROJECTLINK: vincular o desvincular la planta activa a un proyecto guardado.",
        "ARCHPROJECTSYNC: revisar las fuentes guardadas del proyecto.",
        "ARCHCOORDLINK: vincular un DXF de documentación al coordinador.",
        "ARCHPLANTPROJECTIONS: actualizar llegadas, vuelos, cubiertas y huecos en la planta activa.",
        "ARCHPROJECTIONOPTIONS: configurar proyección de un forjado o cubierta original.",
        "ARCHPROJECTIONBOUNDARY: definir envolventes inferiores auxiliares no imprimibles.",
        "ARCHPLANTREFERENCES: configurar referencias auxiliares no imprimibles de otras plantas.",
        "ARCHPLANTREFERENCESVISIBLE: mostrar u ocultar las referencias auxiliares.",
        "ARCHPLANTREFERENCESCLEAR: retirar referencias auxiliares y su configuración.",
        "ARCHPLANTPROJECTIONSCLEAR: eliminar expresamente las representaciones derivadas de la planta activa.",
        "ARCHHELPTOGGLE: mostrar u ocultar guías. ARCHHELPSNAP: activar o desactivar sus referencias.",
        "ARCHHELPCIRCLE (AUXCIRC): círculo de ayuda por centro y radio en el grupo activo.",
        "ARCHHELPDELETEONE: borrar una guía. ARCHHELPMULTI: paralelas múltiples por distancias.",
        "ARCHHELPGROUPS: grupos y visibilidad. ARCHHELPDELETEGROUP: borrar grupo activo. ARCHHELPTEMP: seguimiento temporal (F11).",
        "ARCHVIEWFAST: trazado de grosores optimizado. ARCHVIEWNATIVE: recuperar el trazado original del visor.",
        "ARCHCURSORFAST: selección y referencias a objetos optimizadas en el dibujo actual. ARCHCURSORNATIVE: volver a las consultas nativas.",
        "ARCHHELPSTYLE: configurar el aspecto en pantalla de las líneas de ayuda. ARCHHELPNATIVE: restaurar el dibujo nativo de guías.",
    ):
        ctx.echo(tr(message))



def send_to_back_command(ctx):
    if ctx.document is None:
        ctx.echo("Abre un dibujo primero.")
        return
    ctx.host._draworder("back")


PLUGIN = PluginSpec(
    id="arquitectura",
    name="Arquitectura",
    version="0.41.1-dev.142",
    description="Arquitectura 2D: native walls, carpentry, pillars, room areas and quick tools.",
    requires=("ezdxf",),
    api_version=3 if AI_TOOLS else 2,
    on_double_click=on_double_click,
    on_selection_changed=architecture_selection_changed,
    on_copy=copy_axis_walls,
    properties_sections=wall_property_sections,
    grip_handlers={"LINE": AXIS_GRIP_HANDLER},
    input_filters=(selected_roof_escape_filter, selection_input_filter),
    reactors=(ERASE_REACTOR, FILL_ERASE_REACTOR, TRACE_ERASE_REACTOR, STAIR_OCCLUSION_REACTOR),
    commands={"ARCHVIEWFAST": enable_viewport_performance,
              "ARCHSENDTOBACK": send_to_back_command,
              "ARCHVIEWNATIVE": disable_viewport_performance,
              "ARCHCURSORFAST": enable_cursor_performance,
              "ARCHCURSORNATIVE": disable_cursor_performance,
              "ARCHSMARTEDITON": enable_native_bridge,
              "ARCHSMARTEDITOFF": disable_native_bridge,
              "ARCHGRIPPREVIEWON": enable_axis_grip_preview,
              "ARCHGRIPPREVIEWOFF": disable_axis_grip_preview,
              "ARCHWALLHIGHLIGHTON": enable_wall_highlight,
              "ARCHWALLHIGHLIGHTOFF": disable_wall_highlight,
              "ARCHHELP": help_command,
              "ARCHPASTEORIG": paste_original_command,
              "PASTEORIG": paste_original_command,
              "ARCHINTERFACE": interface_settings_command,
              "ARCHQUICK": quick_tools_command,
              "ARCHICONMANAGER": toolbar_icons_command,
              "ARCHCREATECOMPONENT": create_component,
              "ARCHEDITCOMPONENT": edit_selected_component,
              "ARCHCLOSECOMPONENT": save_close_component,
              "ARCHWALLFILL": wall_fill_command,
              "ARCHHATCHOFF": hatch_off_command,
              "ARCHHATCHON": hatch_on_command,
              "ARCHHATCHTOGGLE": hatch_toggle_command,
              "ARCHWALLCATALOG": wall_catalog_command,
              "ARCHSTAIRCATALOG": stair_catalog_command,
              "ARCHPILLARCATALOG": pillar_catalog_command,
              "ARCHROOFCATALOG": roof_catalog_command,
              "ARCHCEILINGCATALOG": ceiling_catalog_command,
              "ARCHRAILINGCATALOG": railing_catalog_command,
              "ARCHSLABCATALOG": slab_catalog_command,
              "ARCHSLABOPENINGCLEAN": remove_crosses_command,
              "ARCHFOUNDATIONCATALOG": foundation_catalog_command,
              "ARCHLEVELMANAGER": manage_levels_command,
              "ARCHEXPORTIGZ": export_igz_command,
              "ARCHAUTOVIEWS": automatic_views_command,
              "ARCHGENERATEINMASTER": generate_in_master_command,
              "ARCHAUTOELEVATIONS": automatic_elevations_command,
              "ARCHAUTOISOMETRIC": automatic_isometrics_command,
              "ARCHUPDATEVIEWS": update_views_command,
              "ARCHPROJECTSETUP": manage_levels_command,
              "ARCHPROJECTFILES": files_command,
              "ARCHPROJECTLINK": link_command,
              "ARCHPROJECTSYNC": sync_command,
              "ARCHCOORDLINK": coord_link_command,
              "ARCHPLANTPROJECTIONS": projections_command,
              "ARCHPROJECTIONOPTIONS": overhead_options_command,
              "ARCHPROJECTIONBOUNDARY": overhead_boundary_command,
              "ARCHPLANTPROJECTIONSCLEAR": clear_command,
              "ARCHPLANTREFERENCES": plant_references_command,
              "ARCHPROJECTREFERENCES": references_command,
              "ARCHPLANTREFERENCESVISIBLE": plant_references_toggle,
              "ARCHPLANTREFERENCESCLEAR": clear_references_command,
              "ARCHDOORCATALOG": door_catalog_command,
              "ARCHWINDOWCATALOG": window_catalog_command,
              "IMPRIMIRPLUS": open_advanced_print_command,
              "ARCHPRINT": open_advanced_print_command,
              "BLOCKLIB": open_block_library_command,
              "ARCHBLOCKLIB": open_block_library_command,
              "ARCHROOMREFRESH": refresh_rooms_command,
              "ARCHPILLARREFRESH": refresh_pillars_command,
              "ARCHROOFCOLOR": roof_layer_color_command,
              "ARCHLAYERCOLORS": layer_colors_command,
              "ARCHDELETEHELPLINES": delete_help_lines_command,
              "ARCHHELPSTYLE": help_appearance_command,
              "ARCHHELPNATIVE": help_native_appearance_command,
              "ARCHHELPTOGGLE": toggle_help_visibility,
              "ARCHHELPSNAP": toggle_help_snap,
              "ARCHHELPGROUPS": group_options_command,
              "ARCHHELPDELETEGROUP": delete_active_group_command,
              "ARCHHELPTEMP": temporary_guides_command},
    tools={
        "ARCHGMLPARCEL": ParcelGmlTool,
        "ARCHGMLBUILDING": BuildingGmlTool,
        "BLIBPLACE": LibraryInsertTool,
        "ARCHWALL": ParallelWallTool,
        "ARCHAXISMOVE": AxisWallMoveTool,
        "ARCHAXISDELETE": AxisWallDeleteTool,
        "ARCHWALLPROPERTIES": AxisWallPropertiesTool,
        "ARCHWALLTHICKNESS": WallThicknessTool,
        "ARCHWALLMATCH": WallMatchTool,
        "ARCHWALLALIGN": WallAlignTool,
        "ARCHWALLSPLIT": WallSplitTool,
        "ARCHOPENMATCH": OpeningMatchTool,
        "ARCHOPENCENTER": OpeningCenterTool,
        "ARCHOPENDISTANCE": OpeningDistanceTool,
        "ARCHDOORFLIP": OpeningFlipTool,
        "ARCHMANAGEDZONE": ManagedZoneTool,
        "ARCHAXISDOOR": AxisDoorTool,
        "ARCHAXISWINDOW": AxisWindowTool,
        "ARCHAXISOPENDELETE": AxisOpeningDeleteTool,
        "ARCHAXISOPENEDIT": AxisOpeningEditTool,
        "ARCHAXISCARPENTRYCATALOG": AxisCarpentryCatalogTool,
        "ARCHCARPENTRYREPEAT": RepeatAxisCarpentryTool,
        "ARCHCUSTOMCARPENTRY": CustomCarpentryTool,
        "ARCHAXISSELMOVE": AxisSelectionMoveTool,
        "ARCHAXISSELDELETE": AxisSelectionDeleteTool,
        "ARCHRECTWALL": RectangularWallTool,
        "ARCHCURVEDWALL": CurvedWallTool,
        "ARCHDOOR": InteriorDoorTool,
        "ARCHDOORGLAZED": GlazedInteriorDoorTool,
        "ARCHDOORENTRANCE": EntranceDoorTool,
        "ARCHDOORENTRANCEFIXED": EntranceFixedDoorTool,
        "ARCHDOOREXTERIORLAV": ExteriorLavDoorTool,
        "ARCHDOOREXTERIORCOM": ExteriorComDoorTool,
        "ARCHDOOREXTERIORLAVB1": ExteriorLavB1DoorTool,
        "ARCHDOOREXTERIORLAVB2": ExteriorLavB2DoorTool,
        "ARCHDOORDOUBLE": DoubleInteriorDoorTool,
        "ARCHDOORDOUBLEGLAZED": GlazedDoubleInteriorDoorTool,
        "ARCHDOORGARAGE": SectionalGarageDoorTool,
        "ARCHDOORGARAGEWICKET": SectionalGarageWicketTool,
        "ARCHDOORSLIDING": SlidingInteriorDoorTool,
        "ARCHDOORSLIDINGDOUBLE": DoubleSlidingInteriorDoorTool,
        "ARCHDOORWARDROBE": CenteredSlidingWardrobeDoorTool,
        "ARCHDOOREXTERIORSLIDING": SlidingExteriorDoorTool,
        "ARCHDOORELEVATOR": ElevatorDoorTool,
        "ARCHDOORSWINGGLASS": SwingGlassDoorTool,
        "ARCHWINDOW": SingleLeafWindowTool,
        "ARCHWINDOWDOUBLE": DoubleCasementWindowTool,
        "ARCHWINDOWSLIDING": DoubleSlidingWindowTool,
        "ARCHWINDOWSLIDINGMONTANTE": MontanteSlidingWindowTool,
        "ARCHWINDOWVANO": VanoWindowTool,
        "ARCHWINDOWFLOOR": FloorSlidingWindowTool,
        "ARCHWINDOWFLOORTRIPLE": TripleSlidingFloorWindowTool,
        "ARCHWINDOWFLOORCASEMENT": FloorCasementWindowTool,
        "ARCHWINDOWFLOORSINGLE": SingleLeafFloorWindowTool,
        "ARCHWINDOWSTOREFRONT": ShowcaseWindowTool,
        "ARCHROOM": RoomTool,
        "ARCHROOMRECT": RoomRectangleTool,
        "ARCHROOMAUTO": RoomAutoTool,
        "ARCHROOMPOLYGON": RoomFromPolylineTool,
        "ARCHROOMSUM": RoomSumTool,
        "ARCHROOMTABLE": RoomTableTool,
        "ARCHPARCELAREATABLE": ParcelAreaTableTool,
        "ARCHCEILING": CeilingTool,
        "ARCHCEILINGTABLE": CeilingTableTool,
        "ARCHCEILINGEDITPOLY": CeilingOutlineTool,
        "ARCHROOMSUMMARY": RoomSummaryTool,
        "ARCHCARPENTRYMEMORY": CarpentryScheduleTool,
        "ARCHAREAINCLUDED": IncludedAreaTool,
        "ARCHLENGTH": LengthTool,
        "ARCHMEASURE": MeasureBetweenPointsTool,
        "ARCHPOLYVERTICES": PolylineVerticesTool,
        "ARCHTEXTMINI": ArchitectureMiniTextTool,
        "ARCHTEXT": ArchitectureTextTool,
        "ARCHTEXTCALLOUT": TextCalloutTool,
        "ARCHTEXTTITLE": ArchitectureTitleTextTool,
        "ARCHTEXT8": ArchitectureLargeTextTool,
        "ARCHLEVEL": LevelMarkerTool,
        "ARCHDIMENSION": ArchitectureDimensionTool,
        "ARCHAUTODIMENSION": AutomaticDimensionTool,
        "ARCHDIMCHAIN": DimensionChainTool,
        "ARCHDIMSWEEP": DimensionSweepTool,
        "ARCHELEVPROJECT": ProjectionTool,
        "ARCHELEVSWEEP": ProjectionSweepTool,
        "ARCHELEVLEVELS": ElevationLevelsTool,
        "ARCHELEVOPENING": ElevationOpeningTool,
        "ARCHELEVFROMPLAN": ElevationFromPlanTool,
        "ARCHELEVSLAB": ElevationSlabTool,
        "ARCHELEVCLEAR": ElevationClearTool,
        "ARCHAUTOSECTION": AutomaticSectionTool,
        "ARCHAUTOVIEWSCUTS": AutomaticViewsCutTool,
        "ARCHGENERATEINMASTER": GenerateInMasterTool,
        "ARCHSECWALL": SectionWallTool,
        "ARCHSECSLAB": SectionSlabTool,
        "ARCHSECFOUNDATION": SectionFoundationTool,
        "ARCHSECSTAIR": SectionStairTool,
        "ARCHSECROOF": SectionRoofTool,
        "ARCHSECOPENING": SectionOpeningTool,
        "ARCHSECMARK": SectionMarkerTool,
        "ARCHDETAILBAND": MaterialBandTool,
        "ARCHDETAILINSULATION": InsulationBandTool,
        "ARCHDETAILMEMBRANE": MembraneBandTool,
        "ARCHDETAILAREA": MaterialAreaTool,
        "ARCHDETAILBREAK": DetailBreakTool,
        "ARCHMEASUREMENTREPORT": MeasurementReportTool,
        "ARCHMATCHDIMENSION": MatchDimensionTool,
        "ARCHDIMENSIONTITLE": ArchitectureTitleDimensionTool,
        "ARCHANGLEDIMENSION": ArchitectureAngularDimensionTool,
        "ARCHSLOPEDIMENSION": ArchitectureSlopeDimensionTool,
        "ARCHRAMPSLOPE": RampSlopeTool,
        "ARCHANGLELINES": AngleLinesTool,
        "ARCHDIVIDEBETWEEN": DivideBetweenLinesTool,
        "ARCHLINESTOPOLYGON": LinesToPolygonTool,
        "ARCHFILLPOLYGON": SolidPolygonTool,
        "ARCHFILLRECT": SolidRectangleTool,
        "ARCHSTAIR2DSPIRAL": SpiralPlanTool,
        "ARCHSTAIR2DRUN": StairPlanRunTool,
        "ARCHRAMPRUN": RampRunTool,
        "ARCHRAMPOUTLINE": RampOutlineTool,
        "ARCHRAMPROUTE": RampRouteTool,
        "ARCHRAMPCURVED": CurvedRampTool,
        "ARCHSTAIR2DTWO": StairPlanTwoTool,
        "ARCHSTAIR2DWINDER": StairPlanWinderTool,
        StairPlanTerminalTurnTool.command: StairPlanTerminalTurnTool,
        "ARCHSTAIR2DWINDERTHREE": StairPlanWinderThreeTool,
        "ARCHSTAIR2DTHREE": StairPlanThreeTool,
        "ARCHFILLPOLYGONPOINT": SolidPolygonByPointTool,
        "ARCHFILLPOLYGONSELECT": SolidPolygonFromSelectionTool,
        "ARCHHATCHENCLOSED": HatchEnclosedAreasTool,
        "ARCHADDVERTEX": AddVertexTool,
        "ARCHNUMBER": NumberingTool,
        "ARCHMEASURESUM": MeasureSumTool,
        "ARCHALIGNTEXT": AlignTextTool,
        "ARCHMATCHTEXT": MatchTextTool,
        "ARCHEDITTEXT": EditTextTool,
        "ARCHTEXTTOLINE": RotateTextToLineTool,
        "ARCHTEXTHORIZONTAL": HorizontalTextsTool,
        "ARCHPLUMBING": PlumbingTool,
        "ARCHDRAINAGE": DrainageTool,
        "ARCHCHAIN": ParallelWallChainTool,
        "ARCHOPENEDIT": CarpentryEditTool,
        "ARCHOPENDELETE": LineOpeningDeleteTool,
        "ARCHDOOREDIT": CarpentryDoorEditTool,
        "ARCHDOORDELETE": DoorDeleteTool,
        "ARCHWINDOWEDIT": CarpentryWindowEditTool,
        "ARCHWINDOWDELETE": WindowDeleteTool,
        "ARCHPILLARRECT": RectangularPillarTool,
        "ARCHPILLARCIRCLE": CircularPillarTool,
        "ARCHBLOCKCOPY": BlockCopyTool,
        "ARCHSLOPEDROOF": SlopedRoofTool,
        "ARCHROOFSELECTED": SelectedRoofTool,
        "ARCHFLATROOF": FlatRoofTool,
        "ARCHSELECTBYATTRIBUTE": SelectByAttributeTool,
        "ARCHHIDE": HideObjectsTool,
        "ARCHSHOW": ShowObjectsTool,
        "ARCHLOCK": LockObjectsTool,
        "ARCHUNLOCK": UnlockObjectsTool,
        "ARCHPLACEFILE": PlaceFileTool,
        "ARCHEXPORTDXF": ExportXrefDxfTool,
        "ARCHPLACEFILESCALE": PlaceScaledFileTool,
        "ARCHREPLACEPLACEDFILE": ReplacePlacedFileTool,
        "ARCHPLACEBLOCK": PlaceBlockTool,
        "ARCHPLACELIBRARYFILE": PlaceLibraryBlockTool,
        "ARCHCAPTUREPROPERTIES": CapturePropertiesTool,
        "ARCHSCALEARROW": ScaleArrowTool,
        "ARCHSCALEARROWFILLED": FilledScaleArrowTool,
        "ARCHSCALEARROWCURVEDFILLED": CurvedFilledScaleArrowTool,
        "ARCHIMAGECLIP": ImageClipTool,
        "ARCHIMPORTPDF": ImportPdfTool,
        "ARCHHELPDELETEONE": HelpEraseOneTool,
        "ARCHHELPCIRCLE": HelpCircleTool,
        "ARCHHELPMULTI": HelpMultiParallelTool,
        "ARCHHELPX": HelpAxisXTool,
        "ARCHHELPY": HelpAxisYTool,
        "ARCHHELP2POINTS": HelpTwoPointsTool,
        "ARCHHELPDIVIDE2": HelpDivide2Tool,
        "ARCHHELPTHROUGH": HelpThroughTool,
        "ARCHHELPPARALLEL": HelpParallelTool,
        "ARCHHELPPERP": HelpPerpendicularTool,
        "ARCHHELPANGLE": HelpAngleTool,
        "ARCHHELPPERCENT": HelpPercentTool,
        "ARCHRAILING": RailingTool,
        "ARCHRAILINGGLASS": GlassRailingTool,
        "ARCHRAILINGPETO": PetoTool,
        "ARCHRAILINGSLATS": SeparatorSlatsTool,
        "ARCHRAILINGTORSION": TorsionFenceTool,
        "ARCHHANDRAIL": HandrailTool,
        "ARCHSLAB": SlabTool,
        "ARCHSLABEDIT": EditSlabTool,
        "ARCHSLABOPENING": SlabOpeningTool,
        "ARCHSLABEDGE": SlabEdgeTool,
        "ARCHSLABOPENINGCROSS": SlabCrossTool,
        "ARCHSLABEDGESEGMENT": SlabSegmentTool,
        "ARCHFOUNDATION": FoundationTool,
    },
    aliases={"AMU": "ARCHWALL", "AMR": "ARCHRECTWALL", "AMCV": "ARCHCURVEDWALL", "APU": "ARCHDOOR", "AVE": "ARCHWINDOW", "AES": "ARCHROOM",
             "AMC": "ARCHCHAIN", "AHE": "ARCHOPENEDIT",
             "AHB": "ARCHOPENDELETE", "AESI": "ARCHROOMAUTO", "AESR": "ARCHROOMRECT",
             "API": "ARCHPILLARRECT", "APC": "ARCHPILLARCIRCLE",
             "ARQCREARTEXTO": "ARCHTEXT", "ARQTEXTOLLAMADA": "ARCHTEXTCALLOUT", "ARQTEXTOTITULO": "ARCHTEXTTITLE",
             "ARQFLECHAESCCURVA": "ARCHSCALEARROWCURVEDFILLED",
             "ARQCREARCOTA": "ARCHDIMENSION", "ARQCOTANIVEL": "ARCHLEVEL",
             "ARQCOTAAUTOMATICA": "ARCHAUTODIMENSION",
             "ARQCOTACADENA": "ARCHDIMCHAIN",
             "ARQCOTABARRIDO": "ARCHDIMSWEEP",
             "ARQPROYECTAPUNTOS": "ARCHELEVPROJECT",
             "ARQPROYECTABARRIDO": "ARCHELEVSWEEP",
             "ARQNIVELESALZADO": "ARCHELEVLEVELS",
             "ARQCARPINTERIAALZADO": "ARCHELEVOPENING",
             "ARQALZADODESDEPLANTA": "ARCHELEVFROMPLAN",
             "ARQFORJADOALZADO": "ARCHELEVSLAB",
             "ARQBORRAPROYECCIONESALZADO": "ARCHELEVCLEAR",
             "ARQVISTAS": "ARCHAUTOVIEWS",
             "ARQGENERAR": "ARCHGENERATEINMASTER",
             "ARQALZADOSAUTO": "ARCHAUTOELEVATIONS",
             "ARQSECCIONAUTO": "ARCHAUTOSECTION",
             "ARQISOMETRICA": "ARCHAUTOISOMETRIC",
             "ARQACTUALIZAVISTAS": "ARCHUPDATEVIEWS",
             "ARQMUROSECCION": "ARCHSECWALL",
             "ARQFORJADOSECCION": "ARCHSECSLAB",
             "ARQZAPATASECCION": "ARCHSECFOUNDATION",
             "ARQESCALERASECCION": "ARCHSECSTAIR",
             "ARQCUBIERTASECCION": "ARCHSECROOF",
             "ARQCARPINTERIASECCION": "ARCHSECOPENING",
             "ARQSIMBOLOCORTE": "ARCHSECMARK",
             "ARQFRANJAMATERIAL": "ARCHDETAILBAND",
             "ARQAISLAMIENTO": "ARCHDETAILINSULATION",
             "ARQIMPERMEABILIZACION": "ARCHDETAILMEMBRANE",
             "ARQAREAMATERIAL": "ARCHDETAILAREA",
             "ARQROTURASECCION": "ARCHDETAILBREAK",
             "ARQMEDICIONES": "ARCHMEASUREMENTREPORT",
             "ARQESPESORMURO": "ARCHWALLTHICKNESS", "ARQIGUALARMUROS": "ARCHWALLMATCH",
             "ARQALINEARMUROS": "ARCHWALLALIGN", "ARQDIVIDIRMURO": "ARCHWALLSPLIT", "ARQIGUALARCARPINTERIAS": "ARCHOPENMATCH",
             "ARQCENTRARCARPINTERIAS": "ARCHOPENCENTER", "ARQDISTANCIACARPINTERIA": "ARCHOPENDISTANCE",
             "ARQINVERTIRPUERTAS": "ARCHDOORFLIP",
             "ARQIGUALARCOTA": "ARCHMATCHDIMENSION",
             "ARQIGUALARTEXTO": "ARCHMATCHTEXT",
             "AREAINCLUIDA": "ARCHAREAINCLUDED", "CUADROSUPERFICIES": "ARCHROOMTABLE", "CUADROPARCELA": "ARCHPARCELAREATABLE", "TECHOS": "ARCHCEILINGCATALOG", "CUADROTECHOS": "ARCHCEILINGTABLE", "RESUMENSUPERFICIES": "ARCHROOMSUMMARY", "MEMORIACARPINTERIA": "ARCHCARPENTRYMEMORY",
             "LONGITUD": "ARCHLENGTH",
             "ARQEDITARTEXTO": "ARCHEDITTEXT",
             "ARQTEXTOHORIZONTAL": "ARCHTEXTHORIZONTAL",
             "RAMPA-PTE": "ARCHRAMPSLOPE", "RAMPAPTE": "ARCHRAMPSLOPE",
             "ANGULO": "ARCHANGLELINES",
             "ARQLINEASAPOLIGONO": "ARCHLINESTOPOLYGON",
             "ARCHHIPROOF": "ARCHSLOPEDROOF", "ARQCUBIERTA4AGUAS": "ARCHSLOPEDROOF",
             "ARQVENTANALCORREDERA": "ARCHWINDOWFLOOR",
             "ARQPUERTACORREDERA1": "ARCHDOORSLIDING",
             "EJEX": "ARCHHELPX", "EJEY": "ARCHHELPY",
             "BORRARAUXILIARES": "ARCHDELETEHELPLINES",
             "AUXCIRC": "ARCHHELPCIRCLE", "AUX2P": "ARCHHELP2POINTS", "DIVIDIR2": "ARCHHELPDIVIDE2", "AUXPASANTE": "ARCHHELPTHROUGH",
             "AUXPERP": "ARCHHELPPERP", "AUXANG": "ARCHHELPANGLE",
             "AUXPCT": "ARCHHELPPERCENT", "IP": "IMPRIMIRPLUS"},
    menu=(
        MenuItem("Herramientas rápidas…", "ARCHQUICK", icon=ICON_DIR / "quick_tools.svg"),
        Submenu("Configuraciones", items=(
            MenuItem("Interfaz…", "ARCHINTERFACE", icon=ICON_DIR / "interface.svg"),
        )),
        SEPARATOR,
        Submenu("Exportar GML", items=(
            MenuItem("GML de parcela", "ARCHGMLPARCEL", icon=ICON_DIR / "gml_parcel.svg"),
            MenuItem("GML de edificio", "ARCHGMLBUILDING", icon=ICON_DIR / "gml_building.svg"),
        )),
        SEPARATOR,
        Submenu("Muros", items=(
            MenuItem("Muro", "ARCHWALLCATALOG", icon=ICON_DIR / "wall_catalog.svg"),
            MenuItem("Masa de color de muros", "ARCHWALLFILL", icon=ICON_DIR / "polygon_fill.svg"),
            MenuItem("Editar propiedades del muro", "ARCHWALLPROPERTIES", icon=ICON_DIR / "wall_properties.svg"),
            MenuItem("Cambiar espesor de muros", "ARCHWALLTHICKNESS", icon=ICON_DIR / "wall_properties.svg"),
            MenuItem("Igualar muros", "ARCHWALLMATCH", icon=ICON_DIR / "wall_properties.svg"),
            MenuItem("Alinear caras de muros", "ARCHWALLALIGN", icon=ICON_DIR / "wall_move.svg"),
            MenuItem("Dividir muro por un punto", "ARCHWALLSPLIT", icon=ICON_DIR / "wall_properties.svg"),
            MenuItem("Muro Continuo", "ARCHCHAIN", icon=ICON_DIR / "wall_continuous.svg"),
            MenuItem("Muro Curvo", "ARCHCURVEDWALL", icon=ICON_DIR / "wall_curved.svg"),
            MenuItem("Muro Rectángulo", "ARCHRECTWALL", icon=ICON_DIR / "wall_rectangle.svg"),
            MenuItem("Mover muro inteligente", "ARCHAXISMOVE", icon=ICON_DIR / "wall_move.svg"),
            MenuItem("Borrar muro inteligente", "ARCHAXISDELETE", icon=ICON_DIR / "wall_delete.svg"),
            MenuItem("Mover muros seleccionados", "ARCHAXISSELMOVE", icon=ICON_DIR / "wall_move_many.svg"),
        )),
        Submenu("Carpinterías", items=(
            MenuItem("Carpinterías", "ARCHDOORCATALOG", icon=ICON_DIR / "door_catalog.svg"),
            Submenu("Doors", items=(
                MenuItem("Puerta en muro inteligente", "ARCHAXISDOOR", icon=ICON_DIR / "door_interior.svg"),
                MenuItem("Exterior door", "ARCHDOORENTRANCE", icon=ICON_DIR / "door_entrance.svg"),
                MenuItem("Entrance door with fixed sidelight", "ARCHDOORENTRANCEFIXED", icon=ICON_DIR / "door_fixed.svg"),
                MenuItem("Interior door", "ARCHDOOR", icon=ICON_DIR / "door_interior.svg"),
                MenuItem("Double interior door", "ARCHDOORDOUBLE", icon=ICON_DIR / "door_double.svg"),
                MenuItem("Glazed interior door", "ARCHDOORGLAZED", icon=ICON_DIR / "door_glazed.svg"),
                MenuItem("Glazed double interior door", "ARCHDOORDOUBLEGLAZED", icon=ICON_DIR / "door_double_glazed.svg"),
                MenuItem("Sectional garage door", "ARCHDOORGARAGE", icon=ICON_DIR / "door_garage.svg"),
                MenuItem("Puerta seccional con puerta peatonal", "ARCHDOORGARAGEWICKET", icon=ICON_DIR / "door_garage.svg"),
                MenuItem("Single-leaf sliding door", "ARCHDOORSLIDING", icon=ICON_DIR / "door_slide1.svg"),
                MenuItem("Double-leaf sliding door", "ARCHDOORSLIDINGDOUBLE", icon=ICON_DIR / "door_slide2.svg"),
                MenuItem("Wardrobe door", "ARCHDOORWARDROBE", icon=ICON_DIR / "door_wardrobe.svg"),
                MenuItem("Exterior sliding door", "ARCHDOOREXTERIORSLIDING", icon=ICON_DIR / "door_slide_ext.svg"),
                MenuItem("Elevator door", "ARCHDOORELEVATOR", icon=ICON_DIR / "door_elevator.svg"),
                MenuItem("Vaivén de cristal", "ARCHDOORSWINGGLASS", icon=ICON_DIR / "door_glazed.svg"),
            )),
            Submenu("Windows", items=(
                MenuItem("Catálogo de ventanas…", "ARCHWINDOWCATALOG", icon=ICON_DIR / "win_1.svg"),
                MenuItem("Ventana en muro inteligente", "ARCHAXISWINDOW", icon=ICON_DIR / "win_1.svg"),
                MenuItem("One-leaf window", "ARCHWINDOW", icon=ICON_DIR / "win_1.svg"),
                MenuItem("Vano", "ARCHWINDOWVANO", icon=ICON_DIR / "win_vano.svg"),
                MenuItem("Two-leaf casement window", "ARCHWINDOWDOUBLE", icon=ICON_DIR / "win_2case.svg"),
                MenuItem("Two-leaf sliding window", "ARCHWINDOWSLIDING", icon=ICON_DIR / "win_2slide.svg"),
                MenuItem("One-leaf full-height window", "ARCHWINDOWFLOORSINGLE", icon=ICON_DIR / "win_floor1.svg"),
                MenuItem("Two-leaf sliding full-height window", "ARCHWINDOWFLOOR", icon=ICON_DIR / "win_floor2.svg"),
                MenuItem("Three-leaf sliding full-height window", "ARCHWINDOWFLOORTRIPLE", icon=ICON_DIR / "win_floor3.svg"),
                MenuItem("Two-leaf casement full-height window", "ARCHWINDOWFLOORCASEMENT", icon=ICON_DIR / "win_floorcase.svg"),
                MenuItem("Storefront window", "ARCHWINDOWSTOREFRONT", icon=ICON_DIR / "win_store.svg"),
            )),
            MenuItem("Catálogo de carpinterías para muro inteligente", "ARCHAXISCARPENTRYCATALOG", icon=ICON_DIR / "door_catalog.svg"),
            MenuItem("Editar carpinteria inteligente", "ARCHAXISOPENEDIT", icon=ICON_DIR / "door_edit.svg"),
            MenuItem("Copiar carpintería inteligente", "ARCHCARPENTRYREPEAT", icon=ICON_DIR / "door_catalog.svg"),
            MenuItem("Igualar carpinterías", "ARCHOPENMATCH", icon=ICON_DIR / "door_edit.svg"),
            MenuItem("Centrar carpinterías", "ARCHOPENCENTER", icon=ICON_DIR / "door_edit.svg"),
            MenuItem("Situar carpinterías a distancia", "ARCHOPENDISTANCE", icon=ICON_DIR / "door_edit.svg"),
            MenuItem("Invertir apertura de puertas", "ARCHDOORFLIP", icon=ICON_DIR / "door_edit.svg"),
            MenuItem("Eliminar carpinteria inteligente", "ARCHAXISOPENDELETE", icon=ICON_DIR / "door_delete.svg"),
        )),
        Submenu("Pillars", items=(
            MenuItem("Columna", "ARCHPILLARCATALOG", icon=ICON_DIR / "pillar_catalog.svg"),
            MenuItem("Update pillar axes and fills", "ARCHPILLARREFRESH", icon=ICON_DIR / "pillar_refresh.svg"),
        )),
        MenuItem("Escalera y Rampa", "ARCHSTAIRCATALOG", icon=ICON_DIR / "stair_catalog.svg"),
        MenuItem("Protecciones y vallados", "ARCHRAILINGCATALOG", icon=ICON_DIR / "railing_catalog.svg"),
        MenuItem("Listones separadores", "ARCHRAILINGSLATS", icon=ICON_DIR / "railing_catalog.svg"),
        MenuItem("Estructura", "ARCHSLABCATALOG", icon=ICON_DIR / "slab_catalog.svg"),
        MenuItem("Borde de forjado", "ARCHSLABEDGE", icon=ICON_DIR / "slab_catalog.svg"),
        MenuItem("Hueco en forjado", "ARCHSLABOPENING", icon=ICON_DIR / "slab_catalog.svg"),
        MenuItem("Quitar cruces de huecos de forjado", "ARCHSLABOPENINGCLEAN", icon=ICON_DIR / "slab_cross_clean.svg"),
        MenuItem("Editar espesor de forjado", "ARCHSLABEDIT", icon=ICON_DIR / "slab_catalog.svg"),
        MenuItem("Cubierta", "ARCHROOFCATALOG", icon=ICON_DIR / "roof_catalog.svg"),
        MenuItem("Techos", "ARCHCEILINGCATALOG", icon=ICON_DIR / "ceilings.svg"),
        SEPARATOR,
        MenuItem("Librería", "ARCHBLOCKLIB", icon=ICON_DIR / "block_library.svg"),
        Submenu("Room areas", items=(
            MenuItem("Create associated room", "ARCHROOM", icon=ICON_DIR / "room_points.svg"),
            MenuItem("Create room by rectangle", "ARCHROOMRECT", icon=ICON_DIR / "room_rectangle.svg"),
            MenuItem("Create room by internal point", "ARCHROOMAUTO", icon=ICON_DIR / "room_auto.svg"),
            MenuItem("Create room from polygon", "ARCHROOMPOLYGON", icon=ICON_DIR / "room_poly.svg"),
            MenuItem("Sum room areas", "ARCHROOMSUM", icon=ICON_DIR / "room_sum.svg"),
            MenuItem("Cuadro de superficies", "ARCHROOMTABLE", icon=ICON_DIR / "room_table.svg"),
            MenuItem("Cuadro resumen de superficies", "ARCHROOMSUMMARY", icon=ICON_DIR / "room_summary.svg"),
            MenuItem("Área incluida", "ARCHAREAINCLUDED", icon=ICON_DIR / "area_included.svg"),
            MenuItem("Update room areas", "ARCHROOMREFRESH", icon=ICON_DIR / "room_refresh.svg"),
        )),
        Submenu("Documentation", items=(
            MenuItem("Memoria de Carpintería", "ARCHCARPENTRYMEMORY", icon=ICON_DIR / "carpentry_memory.svg"),
            Submenu("Architecture text", items=(
                MenuItem("Text mini 1.5 mm", "ARCHTEXTMINI", icon=ICON_DIR / "text.svg"),
                MenuItem("Text 2.25 mm", "ARCHTEXT", icon=ICON_DIR / "text.svg"),
                MenuItem("Texto con llamada", "ARCHTEXTCALLOUT", icon=ICON_DIR / "text_callout.svg"),
                MenuItem("Text 4 mm", "ARCHTEXTTITLE", icon=ICON_DIR / "title.svg"),
                MenuItem("Text 8 mm", "ARCHTEXT8", icon=ICON_DIR / "title_general.svg"),
                MenuItem("Edit text", "ARCHEDITTEXT", icon=ICON_DIR / "edit_text.svg"),
                MenuItem("Girar texto a linea", "ARCHTEXTTOLINE", icon=ICON_DIR / "text_to_line.svg"),
                MenuItem("Rotate text horizontally", "ARCHTEXTHORIZONTAL", icon=ICON_DIR / "text_horizontal.svg"),
                MenuItem("Numbering", "ARCHNUMBER", icon=ICON_DIR / "number.svg"),
                MenuItem("Align text", "ARCHALIGNTEXT", icon=ICON_DIR / "align_text.svg"),
                MenuItem("Match text", "ARCHMATCHTEXT", icon=ICON_DIR / "match_text.svg"),
            )),
            Submenu("Dimensions", items=(
                MenuItem("Cota de nivel", "ARCHLEVEL", icon=ICON_DIR / "level_marker.svg"),
                MenuItem("Architectural dimension", "ARCHDIMENSION", icon=ICON_DIR / "dim.svg"),
                MenuItem("Automatic dimension", "ARCHAUTODIMENSION", icon=ICON_DIR / "dim_auto.svg"),
                MenuItem("Dimension chain", "ARCHDIMCHAIN", icon=ICON_DIR / "dim.svg"),
                MenuItem("Sweep dimensions", "ARCHDIMSWEEP", icon=ICON_DIR / "dim_auto.svg"),
                MenuItem("Architectural title dimension", "ARCHDIMENSIONTITLE", icon=ICON_DIR / "dim_title.svg"),
                MenuItem("Angular dimension", "ARCHANGLEDIMENSION", icon=ICON_DIR / "dim_angle.svg"),
                MenuItem("Slope dimension (%)", "ARCHSLOPEDIMENSION", icon=ICON_DIR / "dim_slope.svg"),
                MenuItem("Match dimension", "ARCHMATCHDIMENSION", icon=ICON_DIR / "dim_match.svg"),
            )),
        )),
        Submenu("Installation systems", items=(
            MenuItem("Plumbing", "ARCHPLUMBING", icon=ICON_DIR / "plumbing.svg"),
            MenuItem("Drainage", "ARCHDRAINAGE", icon=ICON_DIR / "drainage.svg"),
        )),
        Submenu("Lineas de ayuda", items=(
            MenuItem("Eje X", "ARCHHELPX", icon=ICON_DIR / "help_axis_x.svg"),
            MenuItem("Eje Y", "ARCHHELPY", icon=ICON_DIR / "help_axis_y.svg"),
            MenuItem("2 puntos", "ARCHHELP2POINTS", icon=ICON_DIR / "help_2points.svg"),
            MenuItem("Círculo de ayuda", "ARCHHELPCIRCLE", icon=ICON_DIR / "help_circle.svg"),
            MenuItem("Dividir2", "ARCHHELPDIVIDE2", icon=ICON_DIR / "help_divide2.svg"),
            MenuItem("Pasante", "ARCHHELPTHROUGH", icon=ICON_DIR / "help_through.svg"),
            MenuItem("Paralela", "ARCHHELPPARALLEL", icon=ICON_DIR / "help_parallel.svg"),
            MenuItem("Paralelas múltiples", "ARCHHELPMULTI", icon=ICON_DIR / "help_multi.svg"),
            MenuItem("Perpendicular", "ARCHHELPPERP", icon=ICON_DIR / "help_perpendicular.svg"),
            MenuItem("Por angulo", "ARCHHELPANGLE", icon=ICON_DIR / "help_angle.svg"),
            MenuItem("Por %", "ARCHHELPPERCENT", icon=ICON_DIR / "help_percent.svg"),
            SEPARATOR,
            MenuItem("Grupos de líneas de ayuda", "ARCHHELPGROUPS", icon=ICON_DIR / "help_groups.svg"),
            MenuItem("Guías temporales (F11)", "ARCHHELPTEMP", icon=ICON_DIR / "help_temporary.svg"),
            MenuItem("Mostrar / ocultar guías", "ARCHHELPTOGGLE", icon=ICON_DIR / "help_visibility.svg"),
            MenuItem("Activar / desactivar referencias de guía", "ARCHHELPSNAP", icon=ICON_DIR / "help_snap.svg"),
            MenuItem("Apariencia de las líneas de ayuda", "ARCHHELPSTYLE", icon=ICON_DIR / "help_appearance.svg"),
            MenuItem("Borrar una auxiliar", "ARCHHELPDELETEONE", icon=ICON_DIR / "help_delete_one.svg"),
            MenuItem("Borrar auxiliares del grupo activo", "ARCHHELPDELETEGROUP", icon=ICON_DIR / "help_delete_group.svg"),
            MenuItem("Borrar todas las auxiliares", "ARCHDELETEHELPLINES", icon=ICON_DIR / "help_delete.svg"),
        )),
        Submenu("Alzados 2D", items=(
            MenuItem("Alzados automáticos…", "ARCHAUTOELEVATIONS", icon=ICON_DIR / "auto_elevation.svg"),
            SEPARATOR,
            MenuItem("Proyectar puntos de planta", "ARCHELEVPROJECT", icon=ICON_DIR / "help_2points.svg"),
            MenuItem("Proyectar por barrido", "ARCHELEVSWEEP", icon=ICON_DIR / "dim_auto.svg"),
            MenuItem("Niveles horizontales", "ARCHELEVLEVELS", icon=ICON_DIR / "level_marker.svg"),
            MenuItem("Carpintería en alzado", "ARCHELEVOPENING", icon=ICON_DIR / "help_axis_y.svg"),
            MenuItem("Carpintería desde planta", "ARCHELEVFROMPLAN", icon=ICON_DIR / "plant_references.svg"),
            MenuItem("Canto de forjado en alzado", "ARCHELEVSLAB", icon=ICON_DIR / "help_parallel.svg"),
            MenuItem("Borrar auxiliares de alzado", "ARCHELEVCLEAR", icon=ICON_DIR / "help_delete.svg"),
        )),
        Submenu("Secciones 2D", items=(
            MenuItem("Sección automática por dos puntos…", "ARCHAUTOSECTION", icon=ICON_DIR / "auto_section.svg"),
            SEPARATOR,
            MenuItem("Proyectar corte por barrido", "ARCHELEVSWEEP", icon=ICON_DIR / "dim_auto.svg"),
            MenuItem("Proyectar puntos de corte", "ARCHELEVPROJECT", icon=ICON_DIR / "help_2points.svg"),
            MenuItem("Niveles horizontales", "ARCHELEVLEVELS", icon=ICON_DIR / "level_marker.svg"),
            SEPARATOR,
            MenuItem("Muro multicapa en sección", "ARCHSECWALL", icon=ICON_DIR / "wall_catalog.svg"),
            MenuItem("Forjado o losa multicapa en sección", "ARCHSECSLAB", icon=ICON_DIR / "slab_catalog.svg"),
            MenuItem("Zapata en sección", "ARCHSECFOUNDATION", icon=ICON_DIR / "foundation_catalog.svg"),
            MenuItem("Escalera recta en sección", "ARCHSECSTAIR", icon=ICON_DIR / "stair_run.svg"),
            MenuItem("Cubierta multicapa en sección", "ARCHSECROOF", icon=ICON_DIR / "roof_slope.svg"),
            MenuItem("Carpintería en sección", "ARCHSECOPENING", icon=ICON_DIR / "window_catalog.svg"),
            MenuItem("Símbolo de corte", "ARCHSECMARK", icon=ICON_DIR / "arrow_scale.svg"),
            SEPARATOR,
            MenuItem("Cota de nivel", "ARCHLEVEL", icon=ICON_DIR / "level_marker.svg"),
            MenuItem("Borrar auxiliares de proyección", "ARCHELEVCLEAR", icon=ICON_DIR / "help_delete.svg"),
        )),
        Submenu("Mediciones y cuadros", items=(
            MenuItem("Mediciones 2D y exportar CSV", "ARCHMEASUREMENTREPORT", icon=ICON_DIR / "measurement_report.svg"),
            MenuItem("Cuadro de superficies", "ARCHROOMTABLE", icon=ICON_DIR / "room_table.svg"),
            MenuItem("Cuadro resumen de superficies", "ARCHROOMSUMMARY", icon=ICON_DIR / "room_summary.svg"),
            MenuItem("Cuadro superficies en parcela", "ARCHPARCELAREATABLE", icon=ICON_DIR / "parcel_area_table.svg"),
            MenuItem("Cuadro superficies de falsos techos", "ARCHCEILINGTABLE", icon=ICON_DIR / "ceiling_table.svg"),
            MenuItem("Memoria de carpintería", "ARCHCARPENTRYMEMORY", icon=ICON_DIR / "carpentry_memory.svg"),
        )),
        Submenu("Detalles constructivos", items=(
            MenuItem("Franja continua de material", "ARCHDETAILBAND", icon=ICON_DIR / "help_parallel.svg"),
            MenuItem("Aislamiento continuo", "ARCHDETAILINSULATION", icon=ICON_DIR / "hatch_enclosed.svg"),
            MenuItem("Impermeabilización continua", "ARCHDETAILMEMBRANE", icon=ICON_DIR / "polygon_fill.svg"),
            MenuItem("Área de material", "ARCHDETAILAREA", icon=ICON_DIR / "polygon_fill_point.svg"),
            MenuItem("Rotura de sección", "ARCHDETAILBREAK", icon=ICON_DIR / "arrow_scale.svg"),
            SEPARATOR,
            MenuItem("Muro multicapa con materiales", "ARCHSECWALL", icon=ICON_DIR / "wall_catalog.svg"),
            MenuItem("Forjado multicapa con materiales", "ARCHSECSLAB", icon=ICON_DIR / "slab_catalog.svg"),
            MenuItem("Cubierta multicapa con materiales", "ARCHSECROOF", icon=ICON_DIR / "roof_slope.svg"),
            MenuItem("Llamada constructiva", "ARCHTEXTCALLOUT", icon=ICON_DIR / "text_callout.svg"),
        )),
        Submenu("Proyecto y referencias", items=(
            MenuItem("Gestor de niveles", "ARCHLEVELMANAGER", icon=ICON_DIR / "level_marker.svg"),
            MenuItem("Exportar a IngeTrazo…", "ARCHEXPORTIGZ", icon=ICON_DIR / "export_levels_igz.svg"),
            Submenu("Vistas automáticas 2D", items=(
                MenuItem("Vistas en dibujos aparte…", "ARCHAUTOVIEWS", icon=ICON_DIR / "auto_views.svg"),
                MenuItem("Vistas en este dibujo…", "ARCHGENERATEINMASTER", icon=ICON_DIR / "generate_master.svg"),
                MenuItem("Alzados automáticos…", "ARCHAUTOELEVATIONS", icon=ICON_DIR / "auto_elevation.svg"),
                MenuItem("Sección automática por dos puntos…", "ARCHAUTOSECTION", icon=ICON_DIR / "auto_section.svg"),
                MenuItem("Isométricas automáticas…", "ARCHAUTOISOMETRIC", icon=ICON_DIR / "auto_isometric.svg"),
                MenuItem("Actualizar todas las vistas de un DXF…", "ARCHUPDATEVIEWS", icon=ICON_DIR / "project_sync.svg"),
            )),
            MenuItem("Referencias", "ARCHPROJECTREFERENCES", icon=ICON_DIR / "plant_references.svg"),
            SEPARATOR,
            Submenu("Opciones avanzadas", items=(
                Submenu("Archivos y coordinación", items=(
                    MenuItem("Archivos del proyecto", "ARCHPROJECTFILES", icon=ICON_DIR / "project_files.svg"),
                    MenuItem("Vincular planta al proyecto", "ARCHPROJECTLINK", icon=ICON_DIR / "project_file_link.svg"),
                    MenuItem("Sincronizar fuentes del proyecto", "ARCHPROJECTSYNC", icon=ICON_DIR / "project_sync.svg"),
                    MenuItem("Vincular documentación al proyecto", "ARCHCOORDLINK", icon=ICON_DIR / "project_file_link.svg"),
                )),
                Submenu("Referencias y proyecciones", items=(
                    MenuItem("Configurar referencias auxiliares…", "ARCHPLANTREFERENCES", icon=ICON_DIR / "plant_references.svg"),
                    MenuItem("Mostrar/ocultar referencias auxiliares", "ARCHPLANTREFERENCESVISIBLE", icon=ICON_DIR / "plant_references_visible.svg"),
                    MenuItem("Retirar referencias auxiliares", "ARCHPLANTREFERENCESCLEAR", icon=ICON_DIR / "plant_references_clear.svg"),
                    MenuItem("Configurar proyección de forjado o cubierta", "ARCHPROJECTIONOPTIONS", icon=ICON_DIR / "overhead_options.svg"),
                    MenuItem("Envolvente inferior de proyecciones", "ARCHPROJECTIONBOUNDARY", icon=ICON_DIR / "projection_boundary.svg"),
                    MenuItem("Eliminar proyecciones de planta", "ARCHPLANTPROJECTIONSCLEAR", icon=ICON_DIR / "plant_projections.svg"),
                )),
                Submenu("Proyecciones manuales (transición)", items=(
                    MenuItem("Actualizar proyecciones de otras plantas", "ARCHPLANTPROJECTIONS", icon=ICON_DIR / "plant_projections.svg"),
                )),
            )),
        )),
        Submenu("Tramas", items=(
            MenuItem("Polígono de relleno", "ARCHFILLPOLYGON", icon=ICON_DIR / "polygon_fill.svg"),
            MenuItem("Rectángulo de relleno", "ARCHFILLRECT", icon=ICON_DIR / "rectangle_fill.svg"),
            MenuItem("Polígono de relleno por punto", "ARCHFILLPOLYGONPOINT", icon=ICON_DIR / "polygon_fill_point.svg"),
            MenuItem("Relleno de polígono", "ARCHFILLPOLYGONSELECT", icon=ICON_DIR / "polygon_fill_selected.svg"),
            MenuItem("Rayar área encerrada", "ARCHHATCHENCLOSED", icon=ICON_DIR / "hatch_enclosed.svg"),
            SEPARATOR,
            MenuItem("Mostrar u ocultar sombreados", "ARCHHATCHTOGGLE", icon=ICON_DIR / "hatch_toggle.svg"),
        )),
        Submenu("Componentes", items=(
            MenuItem("Crear componente...", "ARCHCREATECOMPONENT", icon=ICON_DIR / "component_create.svg"),
            MenuItem("Editar componente seleccionado", "ARCHEDITCOMPONENT", icon=ICON_DIR / "component_edit.svg"),
        )),
        Submenu("Objetos emplazados", items=(
            MenuItem("Recortar imagen", "ARCHIMAGECLIP", icon=ICON_DIR / "image_clip.svg"),
            MenuItem("Emplazar archivo", "ARCHPLACEFILE", icon=ICON_DIR / "place_file.svg"),
            MenuItem("Emplazar archivo con escala", "ARCHPLACEFILESCALE", icon=ICON_DIR / "place_file_scale.svg"),
            MenuItem("Emplazar bloque", "ARCHPLACEBLOCK", icon=ICON_DIR / "place_block.svg"),
            MenuItem("Emplazar archivo desde libreria", "ARCHPLACELIBRARYFILE", icon=ICON_DIR / "place_library.svg"),
            MenuItem("Reemplazar archivo emplazado", "ARCHREPLACEPLACEDFILE", icon=ICON_DIR / "replace_file.svg"),
            MenuItem("Exportar DXF/DWG con planos incrustados…", "ARCHEXPORTDXF", icon=ICON_DIR / "export_xref_dxf.svg"),
        )),
        Submenu("Architecture utilities", items=(
            MenuItem("Ramp slope (%)", "ARCHRAMPSLOPE", icon=ICON_DIR / "ramp.svg"),
            MenuItem("Angle lines (degrees)", "ARCHANGLELINES", icon=ICON_DIR / "angle.svg"),
            MenuItem("Divide between lines", "ARCHDIVIDEBETWEEN", icon=ICON_DIR / "divide.svg"),
            MenuItem("Lines to polygon", "ARCHLINESTOPOLYGON", icon=ICON_DIR / "lines_to_polygon.svg"),
            MenuItem("Añadir vértice", "ARCHADDVERTEX", icon=ICON_DIR / "add_vertex.svg"),
            MenuItem("Polyline vertices", "ARCHPOLYVERTICES", icon=ICON_DIR / "poly_vertices.svg"),
            MenuItem("Accumulated measurements", "ARCHMEASURESUM", icon=ICON_DIR / "measure_sum.svg"),
            MenuItem("Longitud", "ARCHLENGTH", icon=ICON_DIR / "length.svg"),
            MenuItem("Medida", "ARCHMEASURE", icon=ICON_DIR / "measure_points.svg"),
            MenuItem("Selection by Attribute", "ARCHSELECTBYATTRIBUTE", icon=ICON_DIR / "select_attribute.svg"),
            MenuItem("Ocultar", "ARCHHIDE", icon=ICON_DIR / "hide_eye.svg"),
            MenuItem("Mostrar", "ARCHSHOW", icon=ICON_DIR / "show_eye.svg"),
            MenuItem("Bloqueo", "ARCHLOCK", icon=ICON_DIR / "lock_red.svg"),
            MenuItem("Desbloqueo", "ARCHUNLOCK", icon=ICON_DIR / "unlock_blue.svg"),
            MenuItem("Capture Properties", "ARCHCAPTUREPROPERTIES", icon=ICON_DIR / "capture_properties.svg"),
            MenuItem("Scale arrow", "ARCHSCALEARROW", icon=ICON_DIR / "arrow_scale.svg"),
            MenuItem("Filled scale arrow", "ARCHSCALEARROWFILLED", icon=ICON_DIR / "arrow_scale_filled.svg"),
            MenuItem("Curved filled scale arrow", "ARCHSCALEARROWCURVEDFILLED", icon=ICON_DIR / "arrow_scale_curved_filled.svg"),
            MenuItem("Insertar PDF vectorial…", "ARCHIMPORTPDF", icon=ICON_DIR / "pdf_import.svg"),
        )),
        SEPARATOR,
        MenuItem("Impresión avanzada...", "IMPRIMIRPLUS", icon=ICON_DIR / "imprimir_plus.svg"),
        SEPARATOR,
        MenuItem("Architecture help", "ARCHHELP", icon=ICON_DIR / "architecture_help.svg"),
    ),
    # Native multiple toolbars (INGECAD 0.8 API level 2). Keep the main
    # plugin toolbar id stable so previously saved layouts can restore it.
    toolbar=(
        ToolbarItem("Herramientas rápidas…", "ARCHQUICK", icon=ICON_DIR / "quick_tools.svg"),
        ToolbarItem("Muro Continuo", "ARCHCHAIN", icon=ICON_DIR / "wall_continuous.svg"),
        ToolbarItem("Muro Curvo", "ARCHCURVEDWALL", icon=ICON_DIR / "wall_curved.svg"),
        ToolbarItem("Muro Rectángulo", "ARCHRECTWALL", icon=ICON_DIR / "wall_rectangle.svg"),
        ToolbarItem("Cambiar espesor de muros", "ARCHWALLTHICKNESS", icon=ICON_DIR / "wall_properties.svg"),
    ),
    toolbars=(
        ToolbarSpec("estructura", "Arquitectura - Catálogos", (
        ToolbarItem("Muro", "ARCHWALLCATALOG", icon=ICON_DIR / "wall_catalog.svg"),
        ToolbarItem("Columna", "ARCHPILLARCATALOG", icon=ICON_DIR / "pillar_catalog.svg"),
        ToolbarItem("Escalera y Rampa", "ARCHSTAIRCATALOG", icon=ICON_DIR / "stair_catalog.svg"),
        ToolbarItem("Carpinterías", "ARCHDOORCATALOG", icon=ICON_DIR / "door_catalog.svg"),
        ToolbarItem("Protecciones y vallados", "ARCHRAILINGCATALOG", icon=ICON_DIR / "railing_catalog.svg"),
        ToolbarItem("Estructura", "ARCHSLABCATALOG", icon=ICON_DIR / "slab_catalog.svg"),
        ToolbarItem("Cubierta", "ARCHROOFCATALOG", icon=ICON_DIR / "roof_catalog.svg"),
        ToolbarItem("Techos", "ARCHCEILINGCATALOG", icon=ICON_DIR / "ceilings.svg"),
        ToolbarItem("Librería", "ARCHBLOCKLIB", icon=ICON_DIR / "block_library.svg"),
        )),
        ToolbarSpec("niveles_vistas", "Arquitectura - Exportar", (
        ToolbarItem("Exportar DXF/DWG con planos incrustados", "ARCHEXPORTDXF", icon=ICON_DIR / "export_xref_dxf.svg"),
        ToolbarItem("Exportar a IngeTrazo", "ARCHEXPORTIGZ", icon=ICON_DIR / "export_levels_igz.svg"),
        )),
        ToolbarSpec("vistas_automaticas", "Arquitectura - Vistas automáticas 2D", (
        ToolbarItem("Gestor de niveles", "ARCHLEVELMANAGER", icon=ICON_DIR / "level_marker.svg"),
        ToolbarItem("Vistas en dibujos aparte", "ARCHAUTOVIEWS", icon=ICON_DIR / "auto_views.svg"),
        ToolbarItem("Vistas en este dibujo", "ARCHGENERATEINMASTER", icon=ICON_DIR / "generate_master.svg"),
        ToolbarItem("Alzados automáticos", "ARCHAUTOELEVATIONS", icon=ICON_DIR / "auto_elevation.svg"),
        ToolbarItem("Secciones automáticas", "ARCHAUTOSECTION", icon=ICON_DIR / "auto_section.svg"),
        ToolbarItem("Isométricas automáticas", "ARCHAUTOISOMETRIC", icon=ICON_DIR / "auto_isometric.svg"),
        ToolbarItem("Actualizar vistas", "ARCHUPDATEVIEWS", icon=ICON_DIR / "project_sync.svg"),
        )),
        ToolbarSpec("estancias", "Arquitectura - Estancias", (
        ToolbarItem("Create associated room", "ARCHROOM", icon=ICON_DIR / "room_points.svg"),
        ToolbarItem("Create room by rectangle", "ARCHROOMRECT", icon=ICON_DIR / "room_rectangle.svg"),
        ToolbarItem("Create room by internal point", "ARCHROOMAUTO", icon=ICON_DIR / "room_auto.svg"),
        ToolbarItem("Create room from polygon", "ARCHROOMPOLYGON", icon=ICON_DIR / "room_poly.svg"),
        ToolbarItem("Añadir vértice", "ARCHADDVERTEX", icon=ICON_DIR / "add_vertex.svg"),
        ToolbarItem("Lines to polygon", "ARCHLINESTOPOLYGON", icon=ICON_DIR / "lines_to_polygon.svg"),
        ToolbarItem("Sum room areas", "ARCHROOMSUM", icon=ICON_DIR / "room_sum.svg"),
        )),
        ToolbarSpec("mediciones", "Arquitectura - Mediciones y cuadros", (
        ToolbarItem("Mediciones 2D y exportar CSV", "ARCHMEASUREMENTREPORT", icon=ICON_DIR / "measurement_report.svg"),
        ToolbarItem("Cuadro de superficies", "ARCHROOMTABLE", icon=ICON_DIR / "room_table.svg"),
        ToolbarItem("Cuadro resumen de superficies", "ARCHROOMSUMMARY", icon=ICON_DIR / "room_summary.svg"),
        ToolbarItem("Cuadro superficies en parcela", "ARCHPARCELAREATABLE", icon=ICON_DIR / "parcel_area_table.svg"),
        ToolbarItem("Cuadro superficies de falsos techos", "ARCHCEILINGTABLE", icon=ICON_DIR / "ceiling_table.svg"),
        ToolbarItem("Memoria de Carpintería", "ARCHCARPENTRYMEMORY", icon=ICON_DIR / "carpentry_memory.svg"),
        )),
        ToolbarSpec("consulta", "Arquitectura - Consulta", (
        ToolbarItem("Medida", "ARCHMEASURE", icon=ICON_DIR / "measure_points.svg"),
        ToolbarItem("Longitud", "ARCHLENGTH", icon=ICON_DIR / "length.svg"),
        ToolbarItem("Medidas acumuladas", "ARCHMEASURESUM", icon=ICON_DIR / "measure_sum.svg"),
        ToolbarItem("Área incluida", "ARCHAREAINCLUDED", icon=ICON_DIR / "area_included.svg"),
        )),
        ToolbarSpec("gml_coordenadas", "Arquitectura - GML y coordenadas", (
        ToolbarItem("Polyline vertices", "ARCHPOLYVERTICES", icon=ICON_DIR / "poly_vertices.svg"),
        ToolbarItem("Exportar GML de parcela", "ARCHGMLPARCEL", icon=ICON_DIR / "gml_parcel.svg"),
        ToolbarItem("Exportar GML de edificio", "ARCHGMLBUILDING", icon=ICON_DIR / "gml_building.svg"),
        )),
        ToolbarSpec("documentacion", "Arquitectura - Textos y cotas", (
        ToolbarItem("Text mini 1.5 mm", "ARCHTEXTMINI", icon=ICON_DIR / "text.svg"),
        ToolbarItem("Text 2.25 mm", "ARCHTEXT", icon=ICON_DIR / "text.svg"),
        ToolbarItem("Texto con llamada", "ARCHTEXTCALLOUT", icon=ICON_DIR / "text_callout.svg"),
        ToolbarItem("Text 4 mm", "ARCHTEXTTITLE", icon=ICON_DIR / "title.svg"),
        ToolbarItem("Text 8 mm", "ARCHTEXT8", icon=ICON_DIR / "title_general.svg"),
        ToolbarItem("Match text", "ARCHMATCHTEXT", icon=ICON_DIR / "match_text.svg"),
        ToolbarItem("Edit text", "ARCHEDITTEXT", icon=ICON_DIR / "edit_text.svg"),
        ToolbarItem("Girar texto a linea", "ARCHTEXTTOLINE", icon=ICON_DIR / "text_to_line.svg"),
        ToolbarItem("Rotate text horizontally", "ARCHTEXTHORIZONTAL", icon=ICON_DIR / "text_horizontal.svg"),
        ToolbarItem("Cota de nivel", "ARCHLEVEL", icon=ICON_DIR / "level_marker.svg"),
        ToolbarItem("Architectural dimension", "ARCHDIMENSION", icon=ICON_DIR / "dim.svg"),
        ToolbarItem("Dimension chain", "ARCHDIMCHAIN", icon=ICON_DIR / "dim.svg"),
        ToolbarItem("Sweep dimensions", "ARCHDIMSWEEP", icon=ICON_DIR / "dim_auto.svg"),
        ToolbarItem("Match dimension", "ARCHMATCHDIMENSION", icon=ICON_DIR / "dim_match.svg"),
        ToolbarItem("Architectural title dimension", "ARCHDIMENSIONTITLE", icon=ICON_DIR / "dim_title.svg"),
        ToolbarItem("Angular dimension", "ARCHANGLEDIMENSION", icon=ICON_DIR / "dim_angle.svg"),
        ToolbarItem("Slope dimension (%)", "ARCHSLOPEDIMENSION", icon=ICON_DIR / "dim_slope.svg"),
        ToolbarItem("Automatic dimension", "ARCHAUTODIMENSION", icon=ICON_DIR / "dim_auto.svg"),
        ToolbarItem("Numbering", "ARCHNUMBER", icon=ICON_DIR / "number.svg"),
        ToolbarItem("Align text", "ARCHALIGNTEXT", icon=ICON_DIR / "align_text.svg"),
        )),
        ToolbarSpec("instalaciones", "Arquitectura - Instalaciones", (
        ToolbarItem("Plumbing", "ARCHPLUMBING", icon=ICON_DIR / "plumbing.svg"),
        ToolbarItem("Drainage", "ARCHDRAINAGE", icon=ICON_DIR / "drainage.svg"),
        )),
        ToolbarSpec("auxiliares", "Arquitectura - Lineas de ayuda", (
        ToolbarItem("Help axis X", "ARCHHELPX", icon=ICON_DIR / "help_axis_x.svg"),
        ToolbarItem("Help axis Y", "ARCHHELPY", icon=ICON_DIR / "help_axis_y.svg"),
        ToolbarItem("Help line by 2 points", "ARCHHELP2POINTS", icon=ICON_DIR / "help_2points.svg"),
        ToolbarItem("Círculo de ayuda", "ARCHHELPCIRCLE", icon=ICON_DIR / "help_circle.svg"),
        ToolbarItem("Divide help lines between 2 points", "ARCHHELPDIVIDE2", icon=ICON_DIR / "help_divide2.svg"),
        ToolbarItem("Help line through element", "ARCHHELPTHROUGH", icon=ICON_DIR / "help_through.svg"),
        ToolbarItem("Parallel help line", "ARCHHELPPARALLEL", icon=ICON_DIR / "help_parallel.svg"),
        ToolbarItem("Paralelas múltiples", "ARCHHELPMULTI", icon=ICON_DIR / "help_multi.svg"),
        ToolbarItem("Perpendicular help line", "ARCHHELPPERP", icon=ICON_DIR / "help_perpendicular.svg"),
        ToolbarItem("Help line by angle", "ARCHHELPANGLE", icon=ICON_DIR / "help_angle.svg"),
        ToolbarItem("Help line by percent", "ARCHHELPPERCENT", icon=ICON_DIR / "help_percent.svg"),
        ToolbarItem("Grupos de líneas de ayuda", "ARCHHELPGROUPS", icon=ICON_DIR / "help_groups.svg"),
        ToolbarItem("Guías temporales (F11)", "ARCHHELPTEMP", icon=ICON_DIR / "help_temporary.svg"),
        ToolbarItem("Mostrar / ocultar guías", "ARCHHELPTOGGLE", icon=ICON_DIR / "help_visibility.svg"),
        ToolbarItem("Activar / desactivar referencias de guía", "ARCHHELPSNAP", icon=ICON_DIR / "help_snap.svg"),
        ToolbarItem("Borrar una auxiliar", "ARCHHELPDELETEONE", icon=ICON_DIR / "help_delete_one.svg"),
        ToolbarItem("Borrar líneas de ayuda", "ARCHDELETEHELPLINES", icon=ICON_DIR / "help_delete.svg"),
        )),
        ToolbarSpec("archivos", "Arquitectura - Archivos y bloques", (
        ToolbarItem("Recortar imagen", "ARCHIMAGECLIP", icon=ICON_DIR / "image_clip.svg"),
        ToolbarItem("Crear componente...", "ARCHCREATECOMPONENT", icon=ICON_DIR / "component_create.svg"),
        ToolbarItem("Place file", "ARCHPLACEFILE", icon=ICON_DIR / "place_file.svg"),
        ToolbarItem("Place file with scale", "ARCHPLACEFILESCALE", icon=ICON_DIR / "place_file_scale.svg"),
        ToolbarItem("Replace placed file", "ARCHREPLACEPLACEDFILE", icon=ICON_DIR / "replace_file.svg"),
        ToolbarItem("Place file from library", "ARCHPLACELIBRARYFILE", icon=ICON_DIR / "place_library.svg"),
        )),
        ToolbarSpec("tramas", "Arquitectura - Tramas", (
        ToolbarItem("Polígono de relleno", "ARCHFILLPOLYGON", icon=ICON_DIR / "polygon_fill.svg"),
        ToolbarItem("Rectángulo de relleno", "ARCHFILLRECT", icon=ICON_DIR / "rectangle_fill.svg"),
        ToolbarItem("Polígono de relleno por punto", "ARCHFILLPOLYGONPOINT", icon=ICON_DIR / "polygon_fill_point.svg"),
        ToolbarItem("Relleno de polígono", "ARCHFILLPOLYGONSELECT", icon=ICON_DIR / "polygon_fill_selected.svg"),
        ToolbarItem("Rayar área encerrada", "ARCHHATCHENCLOSED", icon=ICON_DIR / "hatch_enclosed.svg"),
        ToolbarItem("Mostrar u ocultar sombreados", "ARCHHATCHTOGGLE", icon=ICON_DIR / "hatch_toggle.svg"),
        )),
        ToolbarSpec("utilidades", "Arquitectura - Utilidades", (
        ToolbarItem("Capture Properties", "ARCHCAPTUREPROPERTIES", icon=ICON_DIR / "capture_properties.svg"),
        ToolbarItem("Scale arrow", "ARCHSCALEARROW", icon=ICON_DIR / "arrow_scale.svg"),
        ToolbarItem("Filled scale arrow", "ARCHSCALEARROWFILLED", icon=ICON_DIR / "arrow_scale_filled.svg"),
        ToolbarItem("Curved filled scale arrow", "ARCHSCALEARROWCURVEDFILLED", icon=ICON_DIR / "arrow_scale_curved_filled.svg"),
        ToolbarItem("Ocultar", "ARCHHIDE", icon=ICON_DIR / "hide_eye.svg"),
        ToolbarItem("Mostrar", "ARCHSHOW", icon=ICON_DIR / "show_eye.svg"),
        ToolbarItem("Enviar al fondo", "ARCHSENDTOBACK", icon=ICON_DIR / "send_to_back.svg"),
        ToolbarItem("Bloqueo", "ARCHLOCK", icon=ICON_DIR / "lock_red.svg"),
        ToolbarItem("Desbloqueo", "ARCHUNLOCK", icon=ICON_DIR / "unlock_blue.svg"),
        ToolbarItem("Selection by Attribute", "ARCHSELECTBYATTRIBUTE", icon=ICON_DIR / "select_attribute.svg"),
        ToolbarItem("Impresión avanzada", "IMPRIMIRPLUS", icon=ICON_DIR / "imprimir_plus.svg"),
        ToolbarItem("Insertar PDF vectorial", "ARCHIMPORTPDF", icon=ICON_DIR / "pdf_import.svg"),
        )),
    ),
    i18n_dir=Path(__file__).parent / "i18n",
    on_document_open=room_document_opened,
    on_regen_done=architecture_regen_done,
    **({"ai_tools": AI_TOOLS} if AI_TOOLS else {}),
)
