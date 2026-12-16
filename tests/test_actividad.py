# SPDX-License-Identifier: GPL-3.0-or-later
"""Activity detection used by patch wrappers after deactivation."""
from arquitectura.actividad import reactors_indicate_active


def test_owner_is_first_entry_item():
    reactors = [["otro-plugin", object(), 1], ["arquitectura", object(), 2]]
    assert reactors_indicate_active(reactors)


def test_reactor_object_is_not_the_owner():
    # Regression: entries are [owner, reactor, count]; comparing the
    # reactor itself with the plugin id always gave False.
    reactors = [["otro-plugin", "arquitectura", 1]]
    assert not reactors_indicate_active(reactors)


def test_empty_and_malformed_entries():
    assert not reactors_indicate_active([])
    assert not reactors_indicate_active(None)
    assert not reactors_indicate_active([None, [], []])
    assert reactors_indicate_active([None, ["arquitectura"]])
