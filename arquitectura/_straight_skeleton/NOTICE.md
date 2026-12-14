# Embedded straight-skeleton kernel

Source: https://github.com/iconbuild/py_straight_skeleton

Revision: `7ee4487dca1db0ebc7819196220e6fcfcf2cf4b7` (upstream version 0.1.0).

Copyright (c) 2024, ICON. Distributed under the BSD 3-Clause License reproduced
in `LICENSE`. The copyright holders do not endorse this plugin.

Only the five calculation modules are included. The optional plotting module,
Matplotlib dependency, notebook examples and distribution metadata lookup are
not included. This package requires only Python's standard library.

Local changes:

- Package imports are relative so the kernel loads from the Architecture plugin.
- License headers identify the original source in each calculation module.
- Face traversal rejects an invalid unclosed cycle rather than looping forever.
- The small local entry point serializes use of the upstream global counters and
  tracer, limits processing time/events, and rejects unfinished wavefronts.

The Architecture geometry adapter separately normalizes coordinates and validates
facets, topology, containment and plane continuity before creating any CAD entity.
