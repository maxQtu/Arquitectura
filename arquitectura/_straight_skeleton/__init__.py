# SPDX-License-Identifier: BSD-3-Clause
# Copyright (c) 2024, ICON. See LICENSE and NOTICE.md in this directory.
"""Local, bounded entry point for the embedded straight-skeleton kernel."""
from __future__ import annotations

import threading
from time import monotonic

from . import algorithm


_LOCK = threading.RLock()
__version__ = "0.1.0+ingecad"


class _BoundedTracer(algorithm.NoopAlgorithmTracer):
    def __init__(self, count):
        self.deadline = monotonic() + 3.0
        self.max_events = max(1000, count * count * 16)

    def on_step_begin(self, step, time, algorithm):
        if step > self.max_events or monotonic() > self.deadline:
            raise RuntimeError("Straight-skeleton calculation exceeded its processing limit.")


def compute_skeleton(exterior, holes=()):
    """Return a complete skeleton using only bundled code and the stdlib.

    Upstream resets class counters and uses a global tracer. Serializing this
    small calculation keeps previews and scripted worker calls independent.
    """
    with _LOCK:
        saved = algorithm.GLOBAL_ALGORITHM_TRACER
        algorithm.set_global_algorithm_tracer(_BoundedTracer(len(exterior)+sum(len(h) for h in holes)))
        try:
            worker = algorithm.StraightSkeletonAlgorithm()
            result = worker.compute_skeleton(exterior=exterior, holes=list(holes))
            if worker.slav:
                raise RuntimeError("Straight-skeleton wavefront was not fully resolved.")
            result.get_faces()
            return result
        finally:
            algorithm.set_global_algorithm_tracer(saved)
