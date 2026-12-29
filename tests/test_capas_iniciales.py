"""Abrir un plano ajeno no debe tocarlo (arreglo pedido por Marco)."""
import ezdxf

from arquitectura.initial_layers import (
    ensure_initial_layers,
    is_architecture_drawing,
)

INITIAL = ("ARQ-PROYECCIONES-1", "ARQ-PROYECCIONES-2", "No Imprime")


def test_plano_ajeno_no_es_de_arquitectura():
    doc = ezdxf.new()
    doc.modelspace().add_line((0, 0), (1, 1))
    assert not is_architecture_drawing(doc)
    # La guarda de __init__.py: sin marca de Arquitectura no se crean capas.
    if is_architecture_drawing(doc):
        ensure_initial_layers(doc)
    assert all(name not in doc.layers for name in INITIAL)


def test_plano_arquitectura_por_capa_recibe_capas_iniciales():
    doc = ezdxf.new()
    doc.layers.add("ARQ-MUROS")
    assert is_architecture_drawing(doc)
    assert ensure_initial_layers(doc)
    assert all(name in doc.layers for name in INITIAL)
    assert not ensure_initial_layers(doc)  # segunda vez: sin cambios


def test_plano_arquitectura_por_appid():
    doc = ezdxf.new()
    doc.appids.add("INGECAD_ARCH_WALL")
    assert is_architecture_drawing(doc)


def test_init_usa_la_guarda_antes_de_crear_capas():
    import pathlib

    init = (pathlib.Path(__file__).resolve().parents[1]
            / "arquitectura" / "__init__.py").read_text(encoding="utf-8")
    assert ("is_architecture_drawing(document.doc) "
            "and ensure_initial_layers(document.doc)") in init
