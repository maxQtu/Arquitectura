# SPDX-License-Identifier: GPL-3.0-or-later
"""Capas iniciales al abrir: nada de ARQ-PROYECCIONES solas (dev.137).

Marco pidió en su revisión que abrir un plano ajeno no lo cambiara; la
guarda se había perdido en desarrollo y ARQ-PROYECCIONES-1/-2 volvían a
salir en cada dibujo. Alfonso trabaja con sus plumillas de plantilla,
así que esas capas ya no se crean nunca solas.
"""
import pathlib

import ezdxf

from arquitectura.initial_layers import ensure_initial_layers, is_architecture_drawing

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _names(doc):
    return [layer.dxf.name for layer in doc.layers]


def test_ensure_no_crea_proyecciones():
    doc = ezdxf.new("R2018")
    ensure_initial_layers(doc)
    assert "ARQ-PROYECCIONES-1" not in _names(doc)
    assert "ARQ-PROYECCIONES-2" not in _names(doc)
    assert "No Imprime" in _names(doc)


def test_proyecciones_existentes_se_quedan_como_estan():
    doc = ezdxf.new("R2018")
    doc.layers.add("ARQ-PROYECCIONES-1", color=1)
    ensure_initial_layers(doc)
    assert doc.layers.get("ARQ-PROYECCIONES-1").dxf.color == 1


def test_plano_ajeno_no_es_de_arquitectura_y_el_propio_si():
    doc = ezdxf.new("R2018")
    assert not is_architecture_drawing(doc)
    doc.layers.add("ARQ-MUROS")
    assert is_architecture_drawing(doc)


def test_la_guarda_de_marco_esta_en_el_arranque():
    init = (ROOT / "arquitectura" / "__init__.py").read_text(encoding="utf-8")
    assert "if is_architecture_drawing(document.doc):" in init
    # Los grosores no se fuerzan al abrir, solo al usar cada comando.
    assert "apply_architecture_layer_lineweight(document.doc" not in init
