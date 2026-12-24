# SPDX-License-Identifier: GPL-3.0-or-later
"""Test harness for Arquitectura without a running IngeCAD.

The plugin package ``__init__`` registers itself with the host and installs
monkeypatches, so importing it in a test would need the whole application.
Instead we register a bare package object pointing at the real
``arquitectura/`` directory: relative imports between plugin modules work,
but the host-facing entry point never runs.

The only host module the pure geometry/DXF layer needs is ``core.units``;
a minimal stand-in with IngeCAD's own conversion table is provided here.
When the tests run inside a real IngeCAD checkout the real module wins.
"""
from __future__ import annotations

import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parent.parent

if "arquitectura" not in sys.modules:
    package = types.ModuleType("arquitectura")
    package.__path__ = [str(ROOT / "arquitectura")]
    sys.modules["arquitectura"] = package

try:  # pragma: no cover - only inside a real IngeCAD tree
    import core.units  # noqa: F401
except ImportError:
    class _Core(types.ModuleType):
        def __getattr__(self, item):
            module = _Stub(f"core.{item}")
            setattr(self, item, module)
            sys.modules[f"core.{item}"] = module
            return module

    class _Stub(types.ModuleType):
        def __getattr__(self, item):
            stub = type(item, (), {})
            setattr(self, item, stub)
            return stub

    core = _Core("core")
    core.__path__ = []
    units = types.ModuleType("core.units")
    # Millimetres per drawing unit, by $INSUNITS (same table as IngeCAD).
    units.MM_PER_INSUNIT = {
        0: 1.0, 1: 25.4, 2: 304.8, 3: 1609344.0, 4: 1.0, 5: 10.0,
        6: 1000.0, 7: 1e6, 8: 2.54e-5, 9: 0.0254, 10: 914.4,
        11: 1e-7, 12: 1e-6, 13: 1e-3, 14: 100.0, 15: 1e4, 16: 1e5,
    }

    def insunits(drawing, default: int = 0) -> int:
        try:
            return int(drawing.header.get("$INSUNITS", default))
        except (TypeError, ValueError):
            return default

    units.insunits = insunits
    core.units = units
    commands = types.ModuleType("core.commands")

    class Command:  # minimal stand-in for the host undoable command
        pass

    commands.Command = Command
    commands._REACTORS = []
    core.commands = commands
    annotative = types.ModuleType("core.annotative")
    annotative.current_scale = lambda drawing: None
    annotative.is_annotative = lambda entity: False
    core.annotative = annotative
    for name in ("hatch_trace", "hatch_boundary", "ocs", "xrefs", "actions",
                 "i18n", "ucs", "isolate", "layers", "attributes", "select",
                 "trimmode", "document", "plugins"):
        module = _Stub(f"core.{name}")
        setattr(core, name, module)
        sys.modules[f"core.{name}"] = module
    sys.modules.setdefault("core", core)
    sys.modules["core.units"] = units
    sys.modules["core.commands"] = commands
    tools_pkg = _Core("tools")
    tools_pkg.__path__ = []
    sys.modules.setdefault("tools", tools_pkg)
    sys.modules.setdefault("tools.base", _Stub("tools.base"))
    sys.modules["core.annotative"] = annotative
    formats = _Core("formats")
    formats.__path__ = []
    sys.modules.setdefault("formats", formats)
    sys.modules.setdefault("formats.dwg_bridge", _Stub("formats.dwg_bridge"))
