# SPDX-License-Identifier: GPL-3.0-or-later
from .stair_terminal_turn import COMMAND, PLAN_COMMAND, DEFAULT_PATTERN, terminal_geometry
from .stair_winders import division_count
from .tools_stairtwo import StairTwoTool


class StairTerminalTurnTool(StairTwoTool):
    command = COMMAND

    def _configure_catalogue(self, values):
        self._landing_pattern = values[9] if len(values) > 9 else DEFAULT_PATTERN
        if self._variant is None:
            self._variant = 'complete'
        return True

    def _alignment_prompt(self):
        if self._turn is not None:
            self.prompt('Marca el lado del giro final de 90°:')
        else:
            super()._alignment_prompt()

    def ortho_applies(self):
        return self._turn is None and super().ortho_applies()

    def _finish_second(self, point):
        self._complete(None, point)

    def _plan_geometry(self, cursor):
        n, m, lines = terminal_geometry(self._start, self._turn, cursor, self._width,
                                       self._tread, self._alignment, landing_pattern=self._landing_pattern)
        return (n, m), lines

    def _with_railing(self, segments):
        from .stair_railings import plan_accessories

        divided = self._turn is not None and self._landing_pattern != 'one'
        return tuple(segments) + plan_accessories(segments, self._width, self._factor,
                                                  self._railing_side, self._handrail_side, divided=divided)

    def _run_counter_text(self, cursor):
        if self._turn is None:
            return super()._run_counter_text(cursor)
        try:
            plan = self._make_plan(cursor)
            parts = division_count(self._landing_pattern)
            return (f'<b>{plan.riser_count} peldaños</b><br>'
                    f'Huellas rectas: {plan.counts[0]} · Giro: {parts}')
        except (ValueError, ArithmeticError):
            return '<b>Indica el lado del giro</b>'


class StairPlanTerminalTurnTool(StairTerminalTurnTool):
    command = PLAN_COMMAND
    plan_only = True
