# SPDX-License-Identifier: GPL-3.0-or-later
"""AI assistant tools (PluginSpec.ai_tools) over a faithful PluginContext.

The fake context mirrors IngeCAD 0.8.2.1's ``core.plugins.PluginContext``:
``host`` + ``echo``, ``document`` from the host, and ``execute`` running
the command through ``host.tools._execute`` (one undo step per command,
grouped by the assistant's turn in the real host).
"""
import ezdxf
import pytest


class _Document:
    def __init__(self, doc):
        self.doc = doc
        self.dirty = False
        self.edit_block = None
        self.active_layout = None

    def mark_dirty_no_revision(self):
        self.dirty = True


class _Tools:
    """host.tools: _execute runs a Command and keeps the undo stack."""

    def __init__(self, document):
        self.document = document
        self.undo_stack = []

    def _execute(self, command):
        command.do(self.document)
        self.undo_stack.append(command)

    def undo(self):
        self.undo_stack.pop().undo(self.document)


class _Host:
    def __init__(self, document):
        self.document = document
        self.tools = _Tools(document)


class PluginContext:
    """Same surface as core.plugins.PluginContext in IngeCAD 0.8.2.1."""

    def __init__(self, host, echo=lambda text: None):
        self.host = host
        self.echo = echo

    @property
    def document(self):
        return getattr(self.host, "document", None)

    def execute(self, command):
        self.host.tools._execute(command)


@pytest.fixture(autouse=True)
def _command_space(monkeypatch):
    # The test harness stubs core.commands.Command bare; the real one
    # resolves the Model space for the command.
    from arquitectura import axis_commands

    monkeypatch.setattr(axis_commands.Command, "space",
                        lambda self, document: document.doc.modelspace(),
                        raising=False)


def _ctx(doc=None):
    if doc is None:
        doc = ezdxf.new("R2010")
        doc.units = 6  # metres
    document = _Document(doc)
    return PluginContext(_Host(document)), document


def _seed(ctx, document):
    """Two walls and a room, as the hand tools would leave them."""
    from arquitectura import actions
    from arquitectura.axis_commands import AxisWallEdit

    ctx.execute(AxisWallEdit(document, [((0, 0), (5, 0)), ((5, 0), (5, 4))],
                             0.24))
    room = actions.AddRoomCommand(document, [(0, 0), (5, 0), (5, 4), (0, 4)],
                                  label="Salón")
    ctx.execute(room)


def test_project_info_counts_and_units():
    from arquitectura.ai_tools import project_info

    ctx, document = _ctx()
    _seed(ctx, document)
    info = project_info(ctx)
    assert info["levels"] == []
    assert info["counts"]["walls"] == 2
    assert info["counts"]["rooms"] == 1
    assert info["metres_per_drawing_unit"] == 1.0


def test_list_rooms_and_walls():
    from arquitectura.ai_tools import list_rooms, list_walls

    ctx, document = _ctx()
    _seed(ctx, document)
    rooms = list_rooms(ctx)
    assert rooms["total"] == 1
    assert rooms["rooms"][0]["name"] == "Salón"
    assert rooms["rooms"][0]["area_m2"] == pytest.approx(20.0)
    walls = list_walls(ctx, limit=1)
    assert walls["total"] == 2 and walls["truncated"] is True
    wall = walls["walls"][0]
    assert wall["length_m"] == pytest.approx(5.0)
    assert wall["thickness_m"] == pytest.approx(0.24)
    assert wall["start"] == [0.0, 0.0] and wall["end"] == [5.0, 0.0]


def test_create_wall_is_a_smart_wall_and_undoes():
    from arquitectura.ai_tools import create_wall, list_walls
    from arquitectura.axis_scene_dxf import read_scene

    ctx, document = _ctx()
    result = create_wall(ctx, 0, 0, 4, 0, 0.25)
    assert result["created"] is True
    assert result["length_m"] == pytest.approx(4.0)
    assert result["thickness_m"] == pytest.approx(0.25)
    scene = read_scene(document.doc)
    assert len(scene.walls) == 1
    assert scene.walls[0].wall_id == result["id"]
    # Projection lines were drawn, so views/IGZ see the same wall.
    assert list_walls(ctx)["total"] == 1
    ctx.host.tools.undo()
    assert read_scene(document.doc).walls == ()


def test_create_wall_partition_height():
    from arquitectura.ai_tools import create_wall
    from arquitectura.axis_scene_dxf import read_scene

    ctx, document = _ctx()
    create_wall(ctx, 0, 0, 3, 0, 0.10, height_m=2.4)
    assert read_scene(document.doc).walls[0].height_m == pytest.approx(2.4)


def test_create_wall_validation_is_plain():
    from arquitectura.ai_tools import ToolError, create_wall

    ctx, _document = _ctx()
    with pytest.raises(ToolError, match="thickness must be positive"):
        create_wall(ctx, 0, 0, 4, 0, 0)
    with pytest.raises(ToolError, match="same"):
        create_wall(ctx, 1, 1, 1, 1, 0.25)
    with pytest.raises(ToolError, match="height_m"):
        create_wall(ctx, 0, 0, 4, 0, 0.10, height_m=0.01)
    with pytest.raises(ToolError, match="no Arquitectura levels"):
        create_wall(ctx, 0, 0, 4, 0, 0.25, level="Planta baja")


def test_no_drawing_is_a_plain_error():
    from arquitectura.ai_tools import ToolError, project_info

    ctx = PluginContext(_Host(None))
    with pytest.raises(ToolError, match="No drawing is open"):
        project_info(ctx)


def test_tools_register_only_with_host_support():
    # Without core.plugins.AiTool (older IngeCAD / bare test harness) the
    # plugin registers nothing extra instead of failing to activate.
    from arquitectura import ai_tools

    if ai_tools.AiTool is None:
        assert ai_tools.AI_TOOLS == ()
    else:
        names = [t.name for t in ai_tools.AI_TOOLS]
        assert names == ["arquitectura_project_info",
                         "arquitectura_list_rooms",
                         "arquitectura_list_walls",
                         "arquitectura_create_wall"]
        assert ai_tools.AI_TOOLS[-1].mutates is True
