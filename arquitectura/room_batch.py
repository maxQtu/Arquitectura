# SPDX-License-Identifier: GPL-3.0-or-later
"""One-command room collection; no persistent watchers or geometry cache."""
from core.commands import CompositeCommand
from . import actions
from .roomdetect import room_boundary_at
from .room_tolerance import JOIN_TOLERANCE_M, simplify_straight_ring
from .annotations import unit_factor


def boundary_key(points, bulges, *, join_tolerance=0.):
    # The tracer may return a different starting vertex for the same face.
    # Straight and circular edges are compared in either traversal direction.
    if join_tolerance and not any(bulges):
        points = simplify_straight_ring(points, join_tolerance)
        bulges = (0.,) * len(points)
    rows = tuple((round(x, 8), round(y, 8), round(b, 10))
                 for (x, y), b in zip(points, bulges))
    if not rows:
        return ()
    reverse = tuple((rows[i][0], rows[i][1], -rows[(i-1)%len(rows)][2])
                    for i in range(len(rows)-1, -1, -1))
    def canonical(r):
        i = min(range(len(r)), key=r.__getitem__)
        return r[i:]+r[:i]
    return min(canonical(rows), canonical(reverse))


class RoomBatch:
    def __init__(self, document, prefix, factor):
        actions._check_modelspace(document)
        actions._check_layers(document, ('room', 'label'))
        self.document, self.prefix, self.factor = document, prefix, factor
        self.revision = document.revision
        self.commands = []
        self.preview = []
        self._number_history = []
        self.keys = set()
        self._join_tolerance = JOIN_TOLERANCE_M / unit_factor(document)
        self.labels = set()
        for entity in document.doc.modelspace().query('LWPOLYLINE'):
            data = actions._data(entity)
            if not data or data.get('type') != 'room' or not entity.closed:
                continue
            rows = list(entity.get_points('xyb'))
            self.keys.add(boundary_key([(x,y) for x,y,b in rows], [b for x,y,b in rows], join_tolerance=self._join_tolerance))
            self.labels.add(str(data.get('label', '')).casefold())
        self.next_number = 1
        self._stairs=None

    def check(self):
        if self.document.revision != self.revision:
            raise ValueError('Drawing changed during room collection. Cancel and restart.')

    def add(self, point):
        self.check()
        boundary = room_boundary_at(self.document, point, include_petos=True)
        key = boundary_key(boundary.points, boundary.bulges, join_tolerance=self._join_tolerance)
        if key in self.keys:
            raise ValueError('This room boundary is already recorded.')
        if len(self.commands) >= 500:
            raise ValueError('Room collection limit reached (500). Press Enter to save.')
        while True:
            label = actions._room_name(f'{self.prefix} {self.next_number:02d}')
            if label.casefold() not in self.labels:
                break
            self.next_number += 1
        if self._stairs is None:
            from .room_stair_deductions import footprints
            self._stairs=footprints(self.document,self.factor)
        command = actions.add_room(self.document, boundary.points, label=label,
                                   metres_per_unit=self.factor, bulges=boundary.bulges,
                                   label_point=point, stair_inventory=self._stairs)
        self.commands.append(command)
        self._number_history.append(self.next_number)
        self.preview.extend(zip(command.points, command.points[1:]+command.points[:1]))
        self.keys.add(key)
        self.labels.add(label.casefold())
        self.next_number += 1
        return command

    def undo_pending(self):
        if not self.commands:
            return False
        command = self.commands.pop()
        self.keys.discard(boundary_key(command.points, command.bulges, join_tolerance=self._join_tolerance))
        self.labels.discard(command.label.casefold())
        self.next_number = self._number_history.pop()
        del self.preview[-len(command.points):]
        return True

    def command(self):
        self.check()
        return CompositeCommand('Architectural rooms', self.commands)
