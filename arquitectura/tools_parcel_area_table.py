# SPDX-License-Identifier: GPL-3.0-or-later
"""Guía del cuadro de superficies de parcela, con ventanitas.

Flujo de Alfonso: cuántas calificaciones tiene la parcela; por cada una,
nombre y selección de su polilínea; cesión a ayuntamiento sí/no y su
polilínea; ocupación de la vivienda; tratamiento de parcela sí/no y, en su
caso, acceso peatonal, acceso de vehículos, terrazas, piscina y acera perimetral sí/no con su polilínea.
Al final, punto de inserción del cuadro.
"""
from __future__ import annotations

from . import parcel_area_table
from .textos import _t
from .tools import _report
from .tools_quantities import _QuantityTool

# Pasos tras las calificaciones: (clave, pregunta sí/no o None, texto de
# selección). La clave «tratamiento» es la puerta de los tres últimos.
_PLAN = (
    ("cesion", "¿Cesión a ayuntamiento?",
     "Selecciona la polilínea de la cesión a ayuntamiento:"),
    ("ocupacion", None,
     "Selecciona una o varias polilíneas de ocupación de la vivienda "
     "en parcela (Intro para terminar):"),
    ("tratamiento", "¿Tratamiento de parcela?", None),
    ("acceso_peatonal", "¿Acceso peatonal?",
     "Selecciona la polilínea del acceso peatonal:"),
    ("acceso_vehiculos", "¿Acceso vehículos?",
     "Selecciona la polilínea del acceso de vehículos:"),
    ("terrazas", "¿Terrazas?",
     "Selecciona la polilínea de las terrazas:"),
    ("piscina", "¿Piscina?",
     "Selecciona la polilínea de la piscina:"),
    ("acera_perimetral", "¿Acera perimetral?",
     "Selecciona una o varias polilíneas de la acera perimetral "
     "(Intro para terminar):"),
)

_TITLE = "Cuadro de superficies de parcela"


class ParcelAreaTableTool(_QuantityTool):
    automatic_units = True
    command_name = "ARCHPARCELAREATABLE"
    insert_prompt = "Indica el punto superior izquierdo del cuadro de superficies de parcela:"
    success_message = "Cuadro de superficies de parcela creado."

    # -- ventanitas ------------------------------------------------------
    @property
    def _parent(self):
        return (getattr(self.ctx, "host", None)
                or getattr(getattr(self.ctx, "services", None), "window", None))

    def _ask_count(self):
        from PySide6.QtWidgets import QInputDialog
        value, accepted = QInputDialog.getInt(
            self._parent, _t(_TITLE),
            _t("¿Cuántas calificaciones tiene la parcela?"), 1, 1, 20, 1)
        return value if accepted else None

    def _ask_name(self, index):
        from PySide6.QtWidgets import QInputDialog
        value, accepted = QInputDialog.getText(
            self._parent, _t(_TITLE),
            _t("Nombre de la calificación {index}:", index=index))
        return value.strip() if accepted else None

    def _ask_yes_no(self, question):
        from PySide6.QtWidgets import QMessageBox
        answer = QMessageBox.question(
            self._parent, _t(_TITLE), _t(question),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        return answer == QMessageBox.StandardButton.Yes

    def _ask_info(self, message):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(self._parent, _t(_TITLE), _t(message))

    # -- flujo -----------------------------------------------------------
    def start(self):
        self._selections = {"qualifications": [], "cesion": None,
                            "ocupacion": None, "tratamiento": False,
                            "acceso_peatonal": None, "acceso_vehiculos": None,
                            "terrazas": None, "piscina": None,
                            "acera_perimetral": None}
        self._used_handles = set()
        self._phase = None
        self._prompt_text = ""
        self._qual_index = 0
        self._plan_index = 0
        super().start()
        if self._stage != "select":
            return
        count = self._ask_count()
        if count is None:
            self.ctx.finish()
            return
        self._count = count
        self._ask_qualification()

    def selection_prompt(self):
        return self._prompt_text

    def _request_selection(self, prompt):
        self._prompt_text = prompt
        clear = getattr(self.ctx.services, "clear_selection", None)
        if clear is not None:
            clear()
        request = getattr(self.ctx.services, "request_selection", None)
        if request is not None:
            request()
        else:
            self.prompt(self.selection_prompt())

    def _ask_qualification(self):
        if self._qual_index >= self._count:
            self._advance_plan()
            return
        name = self._ask_name(self._qual_index + 1)
        if name is None:
            self.ctx.finish()
            return
        if not name:
            _report(self.ctx, ValueError(
                _t("Indica el nombre de cada calificación.")))
            self._ask_qualification()
            return
        self._current_name = name
        self._phase = "qualificacion"
        self._request_selection(_t(
            'Selecciona la polilínea de la calificación "{name}":',
            name=name))

    def _advance_plan(self):
        while self._plan_index < len(_PLAN):
            key, question, prompt = _PLAN[self._plan_index]
            self._plan_index += 1
            if key == "tratamiento":
                self._selections["tratamiento"] = self._ask_yes_no(question)
                if not self._selections["tratamiento"]:
                    break
                continue
            if question is not None and not self._ask_yes_no(question):
                self._selections[key] = None
                continue
            if key == "ocupacion":
                self._ask_info(
                    "Selecciona la ocupación de la vivienda en parcela: "
                    "puedes seleccionar varias polilíneas y se sumarán.")
            if key == "acera_perimetral":
                self._ask_info(
                    "Selecciona la acera perimetral: puedes seleccionar "
                    "varias polilíneas y se sumarán.")
            self._phase = key
            self._request_selection(_t(prompt))
            return
        self._finish_guide()

    def _finish_guide(self):
        try:
            self._command((0, 0))  # Validar antes de pedir el punto.
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self._stage = "insert"
        self.prompt(_t(self.insert_prompt))

    def on_selection(self, entities):
        entities = tuple(entities or ())
        try:
            if self._phase in ("ocupacion", "acera_perimetral"):
                if not entities:
                    raise ValueError(_t(
                        "Selecciona una o varias polilíneas cerradas."))
                chosen = entities
            else:
                if len(entities) != 1:
                    raise ValueError(_t("Selecciona una sola polilínea cerrada."))
                chosen = entities
            handles = [str(entity.dxf.handle) for entity in chosen]
            if len(set(handles)) != len(handles) or any(
                    handle in self._used_handles for handle in handles):
                raise ValueError(_t(
                    "Un polígono no puede estar en dos apartados del cuadro."))
            areas = [parcel_area_table.polygon_area_m2(
                self._doc, entity, self._factor) for entity in chosen]
            entity, handle, area = chosen[0], handles[0], sum(areas)
        except ValueError as exc:
            _report(self.ctx, exc)
            self._request_selection(self._prompt_text)
            return
        self._used_handles.update(handles)
        if self._phase == "qualificacion":
            self._selections["qualifications"].append((self._current_name, entity))
            self.ctx.echo(_t(
                'Calificación "{name}": {area:.2f} m².',
                name=self._current_name, area=area))
            self._qual_index += 1
            self._ask_qualification()
            return
        self._selections[self._phase] = (
            tuple(chosen) if self._phase in ("ocupacion", "acera_perimetral") else entity)
        self.ctx.echo(_t("{label}: {area:.2f} m².",
                         label=self._phase.replace("_", " "), area=area))
        self._advance_plan()

    def _command(self, point):
        selections = dict(self._selections)
        selections["qualifications"] = tuple(selections["qualifications"])
        return parcel_area_table.AddParcelAreaTableCommand(
            self._doc, selections, point, self._factor)
