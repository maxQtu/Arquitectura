# SPDX-License-Identifier: GPL-3.0-or-later
"""An optional compact drawing profile; all tools remain in the menus."""

# Stable command and group identifiers; keep the new measurements bar fully visible.
KEEP = {
    "arquitectura": "ARCHQUICK ARCHCHAIN ARCHCURVEDWALL ARCHRECTWALL",
    "estructura": "ARCHWALLCATALOG ARCHPILLARCATALOG ARCHSTAIRCATALOG ARCHDOORCATALOG ARCHBLOCKLIB",
    "niveles_vistas": "ARCHLEVELMANAGER ARCHEXPORTDXF",
    "estancias": "ARCHROOMRECT ARCHROOMAUTO ARCHROOMPOLYGON ARCHROOMSUM",
    "gml_coordenadas": "ARCHGMLPARCEL ARCHGMLBUILDING",
    "mediciones": "ARCHMEASUREMENTREPORT ARCHROOMTABLE ARCHROOMSUMMARY ARCHCARPENTRYMEMORY",
    "documentacion": "arquitectura_text_sizes ARCHTEXTCALLOUT ARCHLEVEL arquitectura_dimensions ARCHAUTODIMENSION ARCHNUMBER",
    "instalaciones": "ARCHPLUMBING ARCHDRAINAGE",
    "auxiliares": "ARCHHELPX ARCHHELPY ARCHHELP2POINTS ARCHHELPPARALLEL ARCHHELPPERP ARCHHELPGROUPS ARCHHELPTEMP ARCHHELPTOGGLE ARCHHELPSNAP ARCHDELETEHELPLINES",
    "archivos": "ARCHCREATECOMPONENT ARCHPLACEFILE ARCHREPLACEPLACEDFILE",
    "tramas": "ARCHFILLPOLYGON ARCHFILLPOLYGONPOINT ARCHHATCHENCLOSED ARCHHATCHTOGGLE",
    "consulta": "ARCHMEASURE ARCHLENGTH ARCHMEASURESUM ARCHAREAINCLUDED",
    "utilidades": "ARCHCAPTUREPROPERTIES ARCHHIDE ARCHSHOW ARCHLOCK ARCHUNLOCK ARCHSELECTBYATTRIBUTE IMPRIMIRPLUS",
}
KEEP = {bar: frozenset(keys.split()) for bar, keys in KEEP.items()}


def compact_hidden(identities):
    """Hide secondary icons in the listed bars; unrelated bars stay intact."""
    hidden = set()
    for identity in identities:
        bar, sep, key = identity.partition("/")
        if sep and bar in KEEP and key not in KEEP[bar]:
            hidden.add(identity)
    return hidden
