# SPDX-License-Identifier: GPL-3.0-or-later
"""Envuelve en ``_t(...)`` los textos que la interfaz muestra sin traducir.

    python tools/ENVOLVER_TEXTOS.py            # qué cambiaría
    python tools/ENVOLVER_TEXTOS.py --escribir

Se puede repetir: lo ya envuelto no se toca. Solo mira los argumentos de las
llamadas que muestran texto (etiquetas, avisos, títulos, ``echo``) y las
f-strings de los errores; lo que se guarda en el dibujo o se compara después
(``addItem`` sin dato, ``getItem``, celdas de tabla) se deja como está.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent / "arquitectura"
FUERA = {"_straight_skeleton", "textos.py"}

# llamada -> posiciones de los argumentos que son texto visible (None: todos)
MUESTRAN = {
    "echo": (0,), "QLabel": (0,), "QPushButton": (0,), "QCheckBox": (0,),
    "QRadioButton": (0,), "QGroupBox": (0,), "QAction": (0, 1),
    "setText": (0,), "setWindowTitle": (0,), "setToolTip": (0,),
    "setStatusTip": (0,), "setPlaceholderText": (0,), "setTitle": (0,),
    "setInformativeText": (0,), "setDetailedText": (0,), "showMessage": (0,),
    "addTab": (1,), "addRow": (0,), "addButton": (0,), "addMenu": (0,),
    "addAction": (0,), "setHorizontalHeaderLabels": (0,),
    "setHeaderLabels": (0,), "setSpecialValueText": (0,), "setSuffix": (0,),
    "information": (1, 2), "warning": (1, 2), "critical": (1, 2),
    "question": (1, 2), "getItem": (1, 2), "getText": (1, 2),
    "getDouble": (1, 2), "getInt": (1, 2), "getMultiLineText": (1, 2),
    "getOpenFileName": (1,), "getSaveFileName": (1,),
    "getExistingDirectory": (1,), "get_save_file": (1,), "get_open_file": (1,),
}
ERRORES = {"ValueError", "RuntimeError", "TypeError", "OSError",
           "ArchitectureError"}
PALABRA = re.compile(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{3}")
YA = {"tr", "_t", "_tr"}


def _nombre(func):
    return (func.id if isinstance(func, ast.Name)
            else func.attr if isinstance(func, ast.Attribute) else "")


class Archivo:
    def __init__(self, path):
        self.path = path
        self.src = path.read_bytes().decode("utf-8")      # conserva CRLF
        self.eol = "\r\n" if "\r\n" in self.src else "\n"
        self.tree = ast.parse(self.src)
        inicio, self.inicios = 0, []
        self.data = self.src.encode("utf-8")
        for linea in self.data.splitlines(keepends=True):
            self.inicios.append(inicio)
            inicio += len(linea)
        self.cambios = {}
        # campos de texto: lo que llevan es un dato, no un rótulo
        self.campos = set()
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) \
                    and _nombre(n.value.func) in ("QLineEdit", "QPlainTextEdit",
                                                  "QTextEdit", "QComboBox"):
                self.campos.update(ast.unparse(t) for t in n.targets)

    def tramo(self, n):
        return (self.inicios[n.lineno - 1] + n.col_offset,
                self.inicios[n.end_lineno - 1] + n.end_col_offset)

    def texto(self, n):
        a, b = self.tramo(n)
        return self.data[a:b].decode("utf-8")

    def poner(self, n, nuevo):
        self.cambios[self.tramo(n)] = nuevo

    def fstring(self, n):
        partes, valores = [], []
        for v in n.values:
            if isinstance(v, ast.Constant):
                partes.append(v.value.replace("{", "{{").replace("}", "}}"))
                continue
            spec = ""
            if v.format_spec is not None:
                if not all(isinstance(x, ast.Constant) for x in v.format_spec.values):
                    return None            # ancho calculado: a mano
                spec = ":" + "".join(x.value for x in v.format_spec.values)
            conv = "!" + chr(v.conversion) if v.conversion != -1 else ""
            nombre = f"a{len(valores)}"
            partes.append("{" + nombre + conv + spec + "}")
            valores.append(f"{nombre}={ast.unparse(v.value)}")
        texto = "".join(partes)
        if not PALABRA.search(re.sub(r"\{[^}]*\}", "", texto)):
            return None
        if not valores:
            return f"_t({texto.replace('{{', '{').replace('}}', '}')!r})"
        return f"_t({texto!r}, {', '.join(valores)})"

    def envolver(self, n, nombres=True):
        if isinstance(n, ast.Constant):
            if isinstance(n.value, str) and PALABRA.search(n.value):
                self.poner(n, f"_t({self.texto(n)})")
        elif isinstance(n, ast.JoinedStr):
            nuevo = self.fstring(n)
            if nuevo:
                self.poner(n, nuevo)
        elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            self.envolver(n.left, nombres)
            self.envolver(n.right, nombres)
        elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod):
            self.envolver(n.left, False)
        elif isinstance(n, ast.IfExp):
            self.envolver(n.body, nombres)
            self.envolver(n.orelse, nombres)
        elif isinstance(n, (ast.List, ast.Tuple)):
            for e in n.elts:
                self.envolver(e, nombres)
        elif isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Attribute) and f.attr == "format" \
                    and isinstance(f.value, ast.Constant):
                self.envolver(f.value)
            elif nombres and isinstance(f, ast.Name) and f.id == "str" \
                    and n.args and isinstance(n.args[0], ast.Name) \
                    and n.args[0].id in ("exc", "error", "err", "e", "ex"):
                self.poner(n, f"_t({self.texto(n)})")
        elif nombres and isinstance(n, ast.Name) \
                and n.id in ("label", "title", "caption", "text", "message",
                             "tip", "tooltip", "description", "heading",
                             "prompt", "titulo", "etiqueta", "mensaje"):
            self.poner(n, f"_t({n.id})")

    def recorrer(self):
        for n in ast.walk(self.tree):
            if not isinstance(n, ast.Call):
                continue
            nombre = _nombre(n.func)
            if nombre in MUESTRAN:
                if nombre == "setText" and isinstance(n.func, ast.Attribute) \
                        and ast.unparse(n.func.value) in self.campos:
                    continue
                for i in MUESTRAN[nombre]:
                    if i < len(n.args):
                        self.envolver(n.args[i])
            elif nombre == "addItem" and (
                    len(n.args) >= 2 or any(k.arg == "userData" for k in n.keywords)):
                for a in n.args[:2]:
                    if isinstance(a, (ast.Constant, ast.JoinedStr)) \
                            and (a is n.args[0] or len(n.args) == 3):
                        self.envolver(a)
            elif nombre in ERRORES and n.args and isinstance(n.args[0], (ast.JoinedStr, ast.BinOp)):
                self.envolver(n.args[0])
        return self.cambios

    def resultado(self):
        data, ultimo = self.data, None
        for (a, b), nuevo in sorted(self.cambios.items(), reverse=True):
            if ultimo is not None and b > ultimo:
                continue                          # dentro de otro ya cambiado
            data = data[:a] + nuevo.encode("utf-8") + data[b:]
            ultimo = a
        src = data.decode("utf-8")
        if re.search(r"^from \.+textos import _t\r?$", src, re.M):
            return src
        nivel = len(self.path.relative_to(RAIZ).parts)
        linea = f"from {'.' * nivel}textos import _t{self.eol}"
        arbol = ast.parse(src)
        tras = 0
        for n in arbol.body:
            es_doc = isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
            futuro = isinstance(n, ast.ImportFrom) and n.module == "__future__"
            if es_doc or futuro:
                tras = n.end_lineno
            else:
                break
        lineas = src.splitlines(keepends=True)
        if tras == 0:
            while tras < len(lineas) and lineas[tras].startswith("#"):
                tras += 1
        lineas.insert(tras, linea)
        return "".join(lineas)


def main():
    escribir = "--escribir" in sys.argv
    total = archivos = 0
    for path in sorted(RAIZ.rglob("*.py")):
        if FUERA & set(path.relative_to(RAIZ).parts):
            continue
        f = Archivo(path)
        if not f.recorrer():
            continue
        nuevo = f.resultado()
        compile(nuevo, str(path), "exec")
        total += len(f.cambios)
        archivos += 1
        if escribir:
            path.write_bytes(nuevo.encode("utf-8"))
        else:
            print(f"{path.relative_to(RAIZ)}: {len(f.cambios)}")
    print(f"{total} textos en {archivos} archivos" + ("" if escribir else " (sin escribir)"))


if __name__ == "__main__":
    main()
