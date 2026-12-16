# SPDX-License-Identifier: GPL-3.0-or-later
"""Static integrity checks that need neither the host nor a GUI."""
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "arquitectura"


def test_all_plugin_modules_compile():
    failures = []
    for path in sorted(PLUGIN.rglob("*.py")):
        try:
            compile(path.read_bytes(), str(path), "exec")
        except SyntaxError as error:  # pragma: no cover - failure path
            failures.append(f"{path.relative_to(ROOT)}: {error}")
    assert not failures, "\n".join(failures)


def test_plugin_json_files_are_valid():
    for path in sorted(PLUGIN.rglob("*.json")):
        json.loads(path.read_text(encoding="utf-8"))


def test_version_matches_readme():
    init = (PLUGIN / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'version="([^"]+)"', init)
    assert match, "PluginSpec version not found"
    readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
    assert match.group(1) in readme.splitlines()[0]
