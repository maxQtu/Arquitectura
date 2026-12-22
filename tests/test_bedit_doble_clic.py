from types import SimpleNamespace

import ezdxf

from arquitectura import plugin_hooks
from arquitectura import textos
import core.xrefs


def _no_xref(monkeypatch):
    monkeypatch.setattr(core.xrefs, "is_xref_insert", lambda e: False, raising=False)
    monkeypatch.setattr(textos, "_t", lambda t: t, raising=False)


def _ctx(doc):
    run, started = [], []
    ctx = SimpleNamespace(document=SimpleNamespace(doc=doc, edit_block=None),
                          host=SimpleNamespace(), run_command=run.append,
                          start_tool=started.append, echo=lambda m: None)
    return ctx, run, started


def test_ctrl_double_click_generic_block_opens_bedit(monkeypatch):
    doc = ezdxf.new("R2018")
    block = doc.blocks.new("Mesa")
    block.add_line((0, 0), (1, 0))
    insert = doc.modelspace().add_blockref("Mesa", (2, 2))
    ctx, run, started = _ctx(doc)
    _no_xref(monkeypatch)
    monkeypatch.setattr(plugin_hooks, "_t", lambda t: t, raising=False)
    monkeypatch.setattr(plugin_hooks, "_ctrl_pressed", lambda: True)
    assert plugin_hooks._ctrl_block_edit(ctx, insert) is True
    assert run == ["BEDIT Mesa"]
    assert started == []


def test_double_click_generic_block_still_copies(monkeypatch):
    doc = ezdxf.new("R2018")
    doc.blocks.new("Mesa").add_line((0, 0), (1, 0))
    insert = doc.modelspace().add_blockref("Mesa", (2, 2))
    ctx, run, started = _ctx(doc)
    _no_xref(monkeypatch)
    monkeypatch.setattr(plugin_hooks, "_t", lambda t: t, raising=False)
    monkeypatch.setattr(plugin_hooks, "_ctrl_pressed", lambda: False)
    assert plugin_hooks._ctrl_block_edit(ctx, insert) is False
    assert run == []


def test_ctrl_double_click_architecture_block_not_bedit(monkeypatch):
    doc = ezdxf.new("R2018")
    doc.appids.add("INGECAD_ARCH")
    doc.blocks.new("ARQ_PLANTA_CORTE_01").add_line((0, 0), (1, 0))
    insert = doc.modelspace().add_blockref("ARQ_PLANTA_CORTE_01", (0, 0))
    ctx, run, started = _ctx(doc)
    _no_xref(monkeypatch)
    monkeypatch.setattr(plugin_hooks, "_t", lambda t: t, raising=False)
    monkeypatch.setattr(plugin_hooks, "_ctrl_pressed", lambda: True)
    plugin_hooks._ctrl_block_edit(ctx, insert)
    assert run == []
