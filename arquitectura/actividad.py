# SPDX-License-Identifier: GPL-3.0-or-later
"""Whether Arquitectura is currently active in the host.

IngeCAD API 2 has no ``on_deactivate`` hook, so monkeypatches installed by
this plugin can outlive deactivation.  Behaviour-changing wrappers check
here first and fall back to the native implementation when the plugin is
off.  The host registers plugin reactors as ``[owner, reactor, count]``
only while the plugin is active, which is the most reliable signal
available without a host reference.
"""
from __future__ import annotations

PLUGIN_ID = "arquitectura"


def reactors_indicate_active(reactors, plugin_id: str = PLUGIN_ID) -> bool:
    """True when a reactor entry belongs to this plugin.

    Entries are ``[owner, reactor, count]``; the owner is the first item.
    Malformed entries are ignored rather than raising inside a wrapper.
    """
    for entry in reactors or ():
        try:
            if entry[0] == plugin_id:
                return True
        except (TypeError, IndexError, KeyError):
            continue
    return False


def plugin_is_active() -> bool:
    """Best-effort activity check for patch wrappers.

    When the host registry cannot be read (standalone tools, tests), the
    plugin is assumed active so behaviour does not silently change.
    """
    try:
        from core.commands import _REACTORS
    except Exception:
        return True
    return reactors_indicate_active(_REACTORS)
