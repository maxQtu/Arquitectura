# SPDX-License-Identifier: GPL-3.0-or-later
"""Lector de PDF vectorial con solo la librería estándar.

IngeCAD no incluye ninguna librería de lectura vectorial de PDF (solo
QtPdf para rasterizar la página en ``PDFATTACH``) y el ZIP del plugin es
Python puro, así que la importación se apoya en este lector propio: sin
dependencias nuevas y con la misma licencia que el resto del plugin.

Lee la tabla de referencias cruzadas (clásica y en flujo), los flujos de
objetos, los filtros habituales de los PDF de CAD (Flate, ASCII85,
ASCIIHex, RunLength y LZW), el árbol de páginas con sus recursos, los
trazados, rellenos y textos de los flujos de contenido, los formularios
XObject, las capas opcionales (OCG) y las codificaciones de fuente con
``ToUnicode``. El resultado es geometría en puntos PDF (1/72 de pulgada)
con origen en la esquina inferior izquierda de la caja de recorte y el
eje Y hacia arriba, lista para convertir a entidades CAD.
"""
from __future__ import annotations

import math
import re
import zlib
from dataclasses import dataclass, field

from .textos import _t


class PdfError(ValueError):
    """El PDF no se puede leer o no contiene lo que se pide."""


# ---------------------------------------------------------------------------
# Objetos PDF
# ---------------------------------------------------------------------------

class Name(str):
    """Un nombre PDF (``/Foo``), sin la barra."""


@dataclass(frozen=True)
class Ref:
    num: int
    gen: int = 0


class Stream:
    __slots__ = ("dict", "raw", "_decoded")

    def __init__(self, dictionary, raw):
        self.dict = dictionary
        self.raw = raw
        self._decoded = None

    def decoded(self, doc):
        if self._decoded is None:
            self._decoded = _decode_stream(doc, self.dict, self.raw)
        return self._decoded


_TOKEN_RE = re.compile(rb"""
    (?P<ws>[\x00\t\n\f\r ]+)
  | (?P<comment>%[^\r\n]*)
  | (?P<dict_open><<)
  | (?P<dict_close>>>)
  | (?P<array_open>\[)
  | (?P<array_close>\])
  | (?P<hexstring><[0-9A-Fa-f\s]*>)
  | (?P<name>/[^\x00\t\n\f\r /<>\[\](){}%]*)
  | (?P<word>[^\x00\t\n\f\r /<>\[\](){}%]+)
""", re.VERBOSE)


def _unescape_name(raw: bytes) -> str:
    def repl(match):
        return bytes([int(match.group(1), 16)])
    return re.sub(rb"#([0-9A-Fa-f]{2})", repl, raw).decode("latin-1")


class _Parser:
    """Analizador de objetos PDF sobre bytes, con posición."""

    def __init__(self, data: bytes, pos: int = 0):
        self.data = data
        self.pos = pos

    def _skip(self):
        data, n = self.data, len(self.data)
        while self.pos < n:
            byte = data[self.pos:self.pos + 1]
            if byte in b"\x00\t\n\f\r ":
                self.pos += 1
            elif byte == b"%":
                while self.pos < n and data[self.pos:self.pos + 1] not in b"\r\n":
                    self.pos += 1
            else:
                break

    def peek_word(self):
        self._skip()
        match = re.match(rb"[^\x00\t\n\f\r /<>\[\](){}%]+", self.data[self.pos:])
        return match.group(0).decode("latin-1") if match else ""

    def parse(self):
        self._skip()
        data = self.data
        if self.pos >= len(data):
            raise PdfError(_t("PDF truncado."))
        two = data[self.pos:self.pos + 2]
        if two == b"<<":
            return self._parse_dict()
        byte = data[self.pos:self.pos + 1]
        if byte == b"[":
            return self._parse_array()
        if byte == b"/":
            match = re.match(rb"/([^\x00\t\n\f\r /<>\[\](){}%]*)", data[self.pos:])
            self.pos += match.end()
            return Name(_unescape_name(match.group(1)))
        if byte == b"(":
            return self._parse_literal_string()
        if byte == b"<":
            end = data.find(b">", self.pos)
            if end < 0:
                raise PdfError(_t("PDF truncado."))
            hex_text = re.sub(rb"\s", b"", data[self.pos + 1:end])
            if len(hex_text) % 2:
                hex_text += b"0"
            self.pos = end + 1
            return bytes.fromhex(hex_text.decode("ascii")) if hex_text else b""
        word = self.peek_word()
        if not word:
            raise PdfError(_t("PDF no válido: objeto inesperado."))
        self.pos += len(word)
        if word == "true":
            return True
        if word == "false":
            return False
        if word == "null":
            return None
        try:
            number = int(word)
        except ValueError:
            try:
                return float(word)
            except ValueError:
                return Name(word)
        # ¿Referencia indirecta «n g R»?
        save = self.pos
        try:
            gen_word = self.peek_word()
            gen = int(gen_word)
            self.pos += len(gen_word)
            self._skip()
            if self.data[self.pos:self.pos + 1] == b"R" and \
                    self.data[self.pos + 1:self.pos + 2] in b"\x00\t\n\f\r /<>[](){}%":
                self.pos += 1
                return Ref(number, gen)
        except (ValueError, IndexError):
            pass
        self.pos = save
        return number

    def _parse_dict(self):
        self.pos += 2
        result = {}
        while True:
            self._skip()
            if self.data[self.pos:self.pos + 2] == b">>":
                self.pos += 2
                return result
            if self.pos >= len(self.data):
                raise PdfError(_t("PDF truncado."))
            key = self.parse()
            if not isinstance(key, Name):
                raise PdfError(_t("PDF no válido: clave de diccionario inesperada."))
            result[str(key)] = self.parse()

    def _parse_array(self):
        self.pos += 1
        result = []
        while True:
            self._skip()
            if self.data[self.pos:self.pos + 1] == b"]":
                self.pos += 1
                return result
            if self.pos >= len(self.data):
                raise PdfError(_t("PDF truncado."))
            result.append(self.parse())

    def _parse_literal_string(self):
        data = self.data
        self.pos += 1
        out = bytearray()
        depth = 1
        escapes = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8,
                   ord("f"): 12, ord("("): 40, ord(")"): 41, ord("\\"): 92}
        while self.pos < len(data):
            byte = data[self.pos]
            self.pos += 1
            if byte == 0x5C:  # barra invertida
                if self.pos >= len(data):
                    break
                nxt = data[self.pos]
                if nxt in escapes:
                    out.append(escapes[nxt])
                    self.pos += 1
                elif 0x30 <= nxt <= 0x37:
                    octal = bytes([nxt])
                    self.pos += 1
                    for _ in range(2):
                        if self.pos < len(data) and 0x30 <= data[self.pos] <= 0x37:
                            octal += bytes([data[self.pos]])
                            self.pos += 1
                        else:
                            break
                    out.append(int(octal, 8) & 0xFF)
                elif nxt in (0x0D, 0x0A):
                    if nxt == 0x0D and data[self.pos + 1:self.pos + 2] == b"\n":
                        self.pos += 1
                    self.pos += 1
                else:
                    out.append(nxt)
                    self.pos += 1
            elif byte == 0x28:
                depth += 1
                out.append(byte)
            elif byte == 0x29:
                depth -= 1
                if depth == 0:
                    return bytes(out)
                out.append(byte)
            else:
                out.append(byte)
        raise PdfError(_t("PDF truncado."))


# ---------------------------------------------------------------------------
# Filtros de flujo
# ---------------------------------------------------------------------------

def _apply_predictor(data: bytes, parms: dict) -> bytes:
    predictor = int(parms.get("Predictor", 1) or 1)
    if predictor <= 1:
        return data
    columns = int(parms.get("Columns", 1) or 1)
    colors = int(parms.get("Colors", 1) or 1)
    bpc = int(parms.get("BitsPerComponent", 8) or 8)
    row_size = (colors * columns * bpc + 7) // 8
    bpp = max(1, (colors * bpc + 7) // 8)
    if predictor == 2:  # TIFF
        rows = [bytearray(data[i:i + row_size])
                for i in range(0, len(data) - row_size + 1, row_size)]
        for row in rows:
            for i in range(bpp, row_size):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        return b"".join(bytes(row) for row in rows)
    out = bytearray()
    prev = bytearray(row_size)
    pos = 0
    while pos < len(data):
        tag = data[pos]
        pos += 1
        row = bytearray(data[pos:pos + row_size])
        pos += row_size
        if len(row) < row_size:
            row.extend(b"\x00" * (row_size - len(row)))
        if tag == 1:
            for i in range(bpp, row_size):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif tag == 2:
            for i in range(row_size):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif tag == 3:
            for i in range(row_size):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif tag == 4:
            for i in range(row_size):
                left = row[i - bpp] if i >= bpp else 0
                up = prev[i]
                up_left = prev[i - bpp] if i >= bpp else 0
                p = left + up - up_left
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - up_left)
                pred = left if (pa <= pb and pa <= pc) else (up if pb <= pc else up_left)
                row[i] = (row[i] + pred) & 0xFF
        out.extend(row)
        prev = row
    return bytes(out)


def _lzw_decode(data: bytes) -> bytes:
    result = bytearray()
    table = [bytes([i]) for i in range(256)] + [b"", b""]
    code_len = 9
    bit_pos = 0
    total_bits = len(data) * 8
    prev = None

    def read_code():
        nonlocal bit_pos
        if bit_pos + code_len > total_bits:
            return None
        value = 0
        for _ in range(code_len):
            byte = data[bit_pos >> 3]
            value = (value << 1) | ((byte >> (7 - (bit_pos & 7))) & 1)
            bit_pos += 1
        return value

    while True:
        code = read_code()
        if code is None or code == 257:
            break
        if code == 256:
            table = [bytes([i]) for i in range(256)] + [b"", b""]
            code_len = 9
            prev = None
            continue
        if prev is None:
            entry = table[code]
            result.extend(entry)
            prev = entry
            continue
        if code < len(table) and table[code]:
            entry = table[code]
        else:
            entry = prev + prev[:1]
        result.extend(entry)
        table.append(prev + entry[:1])
        if len(table) + 1 >= (1 << code_len) and code_len < 12:
            code_len += 1
        prev = entry
    return bytes(result)


def _decode_stream(doc, dictionary, raw: bytes) -> bytes:
    filters = dictionary.get("Filter")
    if filters is None:
        return raw
    if isinstance(filters, (Name, str)):
        filters = [filters]
    parms_list = dictionary.get("DecodeParms") or dictionary.get("DP")
    if isinstance(parms_list, dict) or parms_list is None:
        parms_list = [parms_list]
    data = raw
    for index, name in enumerate(filters):
        name = str(doc.resolve(name))
        parms = parms_list[index] if index < len(parms_list) else None
        parms = doc.resolve(parms) or {}
        if name in ("FlateDecode", "Fl"):
            data = zlib.decompress(data)
            data = _apply_predictor(data, parms)
        elif name in ("ASCII85Decode", "A85"):
            import base64
            text = re.sub(rb"\s", b"", data)
            if text.endswith(b"~>"):
                text = text[:-2]
            data = base64.a85decode(text, adobe=False)
            data = _apply_predictor(data, parms)
        elif name in ("ASCIIHexDecode", "AHx"):
            text = re.sub(rb"[^0-9A-Fa-f>]", b"", data).split(b">")[0]
            if len(text) % 2:
                text += b"0"
            data = bytes.fromhex(text.decode("ascii")) if text else b""
        elif name in ("RunLengthDecode", "RL"):
            out = bytearray()
            pos = 0
            while pos < len(data):
                length = data[pos]
                pos += 1
                if length == 128:
                    break
                if length < 128:
                    out.extend(data[pos:pos + length + 1])
                    pos += length + 1
                else:
                    if pos < len(data):
                        out.extend([data[pos]] * (257 - length))
                        pos += 1
            data = bytes(out)
        elif name in ("LZWDecode", "LZW"):
            data = _lzw_decode(data)
            data = _apply_predictor(data, parms)
        else:
            raise PdfError(_t(
                "El PDF usa un filtro no soportado ({a0}).", a0=name))
    return data


# ---------------------------------------------------------------------------
# Documento: referencias cruzadas y páginas
# ---------------------------------------------------------------------------

class PdfDocument:
    def __init__(self, data: bytes):
        if not data.startswith(b"%PDF-"):
            # Algunos PDF llevan basura delante de la cabecera.
            head = data.find(b"%PDF-")
            if head < 0 or head > 1024:
                raise PdfError(_t("El archivo no es un PDF."))
            data = data[head:]
        self.data = data
        self._xref = {}          # num -> (tipo, offset/objstm, gen/índice)
        self._trailer = {}
        self._cache = {}
        self._read_xref_chain()
        if "Encrypt" in self._trailer:
            raise PdfError(_t(
                "El PDF está protegido con contraseña; quítale la "
                "protección y vuelve a intentarlo."))
        root = self.resolve(self._trailer.get("Root"))
        if not isinstance(root, dict):
            raise PdfError(_t("PDF no válido: falta el catálogo."))
        self.root = root
        self._pages = None

    # -- referencias cruzadas -------------------------------------------
    def _read_xref_chain(self):
        tail = self.data[-4096:]
        match = None
        for match in re.finditer(rb"startxref\s+(\d+)", tail):
            pass
        if match is None:
            raise PdfError(_t("PDF no válido: falta la tabla de referencias."))
        offset = int(match.group(1))
        seen = set()
        while offset is not None and offset not in seen:
            seen.add(offset)
            offset = self._read_xref_at(offset)
        if not self._xref:
            raise PdfError(_t("PDF no válido: tabla de referencias vacía."))

    def _read_xref_at(self, offset):
        parser = _Parser(self.data, offset)
        parser._skip()
        if self.data[parser.pos:parser.pos + 4] == b"xref":
            parser.pos += 4
            while True:
                parser._skip()
                if self.data[parser.pos:parser.pos + 7] == b"trailer":
                    parser.pos += 7
                    break
                header = re.match(rb"(\d+)\s+(\d+)", self.data[parser.pos:])
                if not header:
                    raise PdfError(_t("PDF no válido: tabla de referencias."))
                first, count = int(header.group(1)), int(header.group(2))
                parser.pos += header.end()
                for i in range(count):
                    parser._skip()
                    entry = re.match(rb"(\d{10})\s+(\d{5})\s+([nf])",
                                     self.data[parser.pos:])
                    if not entry:
                        # Entradas cortas de algunos generadores.
                        entry = re.match(rb"(\d+)\s+(\d+)\s+([nf])",
                                         self.data[parser.pos:])
                    if not entry:
                        raise PdfError(_t("PDF no válido: tabla de referencias."))
                    parser.pos += entry.end()
                    if entry.group(3) == b"n":
                        num = first + i
                        if num not in self._xref:
                            self._xref[num] = (1, int(entry.group(1)),
                                               int(entry.group(2)))
            trailer = parser.parse()
            if isinstance(trailer, dict):
                for key, value in trailer.items():
                    self._trailer.setdefault(key, value)
                prev = trailer.get("Prev")
                return int(prev) if isinstance(prev, int) else None
            return None
        # Flujo de referencias cruzadas: «n g obj <<...>> stream ...»
        obj = self._parse_indirect_at(offset)
        if not isinstance(obj, Stream) or str(obj.dict.get("Type")) != "XRef":
            raise PdfError(_t("PDF no válido: tabla de referencias."))
        dictionary = obj.dict
        for key, value in dictionary.items():
            self._trailer.setdefault(key, value)
        widths = [int(w) for w in dictionary.get("W", [1, 2, 1])]
        index = dictionary.get("Index") or [0, int(dictionary.get("Size", 0))]
        data = obj.decoded(self)
        entry_size = sum(widths)
        pos = 0
        for pair in range(0, len(index) - 1, 2):
            first, count = int(index[pair]), int(index[pair + 1])
            for i in range(count):
                chunk = data[pos:pos + entry_size]
                pos += entry_size
                if len(chunk) < entry_size:
                    break
                fields = []
                at = 0
                for width in widths:
                    value = int.from_bytes(chunk[at:at + width], "big") if width else 0
                    fields.append(value)
                    at += width
                kind = fields[0] if widths[0] else 1
                num = first + i
                if kind == 1 and num not in self._xref:
                    self._xref[num] = (1, fields[1], fields[2])
                elif kind == 2 and num not in self._xref:
                    self._xref[num] = (2, fields[1], fields[2])
        prev = dictionary.get("Prev")
        return int(prev) if isinstance(prev, int) else None

    def _parse_indirect_at(self, offset):
        parser = _Parser(self.data, offset)
        header = re.match(rb"(\d+)\s+(\d+)\s+obj\b", self.data[parser.pos:])
        if not header:
            raise PdfError(_t("PDF no válido: objeto indirecto."))
        parser.pos += header.end()
        value = parser.parse()
        parser._skip()
        if self.data[parser.pos:parser.pos + 6] == b"stream":
            parser.pos += 6
            if self.data[parser.pos:parser.pos + 2] == b"\r\n":
                parser.pos += 2
            elif self.data[parser.pos:parser.pos + 1] in b"\r\n":
                parser.pos += 1
            length = value.get("Length") if isinstance(value, dict) else None
            length = self.resolve(length)
            if isinstance(length, int) and length >= 0:
                raw = self.data[parser.pos:parser.pos + length]
            else:
                end = self.data.find(b"endstream", parser.pos)
                if end < 0:
                    raise PdfError(_t("PDF truncado."))
                raw = self.data[parser.pos:end].rstrip(b"\r\n")
            return Stream(value if isinstance(value, dict) else {}, raw)
        return value

    def resolve(self, value):
        depth = 0
        while isinstance(value, Ref):
            depth += 1
            if depth > 32:
                raise PdfError(_t("PDF no válido: referencias circulares."))
            value = self._load(value.num)
        return value

    def _load(self, num):
        if num in self._cache:
            return self._cache[num]
        entry = self._xref.get(num)
        if entry is None:
            return None
        kind, first, second = entry
        if kind == 1:
            value = self._parse_indirect_at(first)
        else:
            container = self._load(first)
            if not isinstance(container, Stream):
                raise PdfError(_t("PDF no válido: flujo de objetos."))
            count = int(container.dict.get("N", 0))
            first_offset = int(container.dict.get("First", 0))
            data = container.decoded(self)
            header = data[:first_offset].split()
            pairs = [(int(header[i]), int(header[i + 1]))
                     for i in range(0, min(len(header), count * 2) - 1, 2)]
            if second >= len(pairs):
                return None
            start = first_offset + pairs[second][1]
            end = (first_offset + pairs[second + 1][1]
                   if second + 1 < len(pairs) else len(data))
            value = _Parser(data[start:end]).parse()
        self._cache[num] = value
        return value

    # -- páginas ----------------------------------------------------------
    def pages(self):
        if self._pages is None:
            pages = []
            root_pages = self.resolve(self.root.get("Pages"))
            self._walk_pages(root_pages, {}, pages, 0)
            self._pages = pages
        return self._pages

    def _walk_pages(self, node, inherited, pages, depth):
        if depth > 64 or not isinstance(node, dict):
            return
        merged = dict(inherited)
        for key in ("Resources", "MediaBox", "CropBox", "Rotate"):
            if key in node:
                merged[key] = node[key]
        if str(node.get("Type")) == "Page" or "Contents" in node:
            page = dict(merged)
            page.update(node)
            pages.append(page)
            return
        kids = self.resolve(node.get("Kids")) or []
        for kid in kids:
            self._walk_pages(self.resolve(kid), merged, pages, depth + 1)

    def page_count(self):
        return len(self.pages())

    def hidden_layers(self):
        """Referencias de capas opcionales apagadas por defecto."""
        hidden = set()
        ocprops = self.resolve(self.root.get("OCProperties")) or {}
        default = self.resolve(ocprops.get("D")) or {}
        for ref in self.resolve(default.get("OFF")) or []:
            if isinstance(ref, Ref):
                hidden.add(ref.num)
        return hidden


def open_pdf(path):
    with open(path, "rb") as handle:
        return PdfDocument(handle.read())


# ---------------------------------------------------------------------------
# Resultado de una página
# ---------------------------------------------------------------------------

@dataclass
class PdfPath:
    """Trazado en puntos PDF: subcaminos de segmentos ya transformados.

    Cada segmento es ``("l", p1, p2)`` o ``("c", p0, p1, p2, p3)``.
    """
    subpaths: list
    closed: list
    stroke: tuple | None = None
    fill: tuple | None = None
    width: float = 1.0
    dash: tuple | None = None
    layer: str | None = None
    even_odd: bool = False
    clip: tuple | None = None


@dataclass
class PdfText:
    text: str
    pos: tuple
    height: float
    rotation: float = 0.0
    width_factor: float = 1.0
    color: tuple = (0.0, 0.0, 0.0)
    layer: str | None = None
    font: str = ""
    clip: tuple | None = None


@dataclass
class PdfPage:
    width: float
    height: float
    paths: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    images: int = 0
    warnings: list = field(default_factory=list)

    @property
    def has_vectors(self):
        return bool(self.paths or self.texts)


# ---------------------------------------------------------------------------
# Fuentes: codificación y anchos
# ---------------------------------------------------------------------------

_GLYPH_NAMES = {
    "space": " ", "exclam": "!", "quotedbl": '"', "numbersign": "#",
    "dollar": "$", "percent": "%", "ampersand": "&", "quotesingle": "'",
    "parenleft": "(", "parenright": ")", "asterisk": "*", "plus": "+",
    "comma": ",", "hyphen": "-", "period": ".", "slash": "/",
    "colon": ":", "semicolon": ";", "less": "<", "equal": "=",
    "greater": ">", "question": "?", "at": "@", "bracketleft": "[",
    "backslash": "\\", "bracketright": "]", "asciicircum": "^",
    "underscore": "_", "grave": "`", "braceleft": "{", "bar": "|",
    "braceright": "}", "asciitilde": "~", "bullet": "•", "endash": "–",
    "emdash": "—", "quoteleft": "‘", "quoteright": "’",
    "quotedblleft": "“", "quotedblright": "”", "ellipsis": "…",
    "degree": "°", "plusminus": "±", "multiply": "×", "divide": "÷",
    "Euro": "€", "sterling": "£", "yen": "¥", "cent": "¢",
    "copyright": "©", "registered": "®", "trademark": "™",
    "section": "§", "paragraph": "¶", "ordmasculine": "º",
    "ordfeminine": "ª", "exclamdown": "¡", "questiondown": "¿",
    "guillemotleft": "«", "guillemotright": "»", "nobreakspace": " ",
    "softhyphen": "-", "macron": "¯", "acute": "´", "cedilla": "¸",
    "dieresis": "¨", "tilde": "˜", "circumflex": "ˆ", "caron": "ˇ",
    "breve": "˘", "dotaccent": "˙", "ring": "˚", "ogonek": "˛",
    "hungarumlaut": "˝", "Alpha": "Α", "Beta": "Β", "Gamma": "Γ",
    "Delta": "Δ", "Omega": "Ω", "alpha": "α", "beta": "β",
    "gamma": "γ", "delta": "δ", "epsilon": "ε", "lambda": "λ",
    "mu": "μ", "pi": "π", "sigma": "σ", "phi": "φ", "omega": "ω",
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}
for _base, _marks in (
        ("a", "àáâãäå"), ("e", "èéêë"), ("i", "ìíîï"), ("o", "òóôõö"),
        ("u", "ùúûü"), ("y", "ýÿ"), ("n", "ñ"), ("c", "ç")):
    for _suffix, _char in zip(
            ("grave", "acute", "circumflex", "tilde", "dieresis", "ring"),
            _marks):
        _GLYPH_NAMES[_base + _suffix] = _char
        _GLYPH_NAMES[_base.upper() + _suffix] = _char.upper()
_GLYPH_NAMES.update({
    "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ", "oslash": "ø",
    "Oslash": "Ø", "ssharp": "ß", "germandbls": "ß", "eth": "ð",
    "Eth": "Ð", "thorn": "þ", "Thorn": "Þ", "scaron": "š",
    "Scaron": "Š", "zcaron": "ž", "Zcaron": "Ž", "ccaron": "č",
    "Ccaron": "Č", "ncaron": "ň", "Ncaron": "Ň", "rcaron": "ř",
    "Rcaron": "Ř", "lacute": "ĺ", "Lacute": "Ĺ", "sacute": "ś",
    "Sacute": "Ś", "zacute": "ź", "Zacute": "Ź", "zdotaccent": "ż",
    "Zdotaccent": "Ż", "aogonek": "ą", "Aogonek": "Ą",
    "eogonek": "ę", "Eogonek": "Ę", "lslash": "ł", "Lslash": "Ł",
    "nacute": "ń", "Nacute": "Ń", "cacute": "ć", "Cacute": "Ć",
    "abreve": "ă", "Abreve": "Ă", "scommaaccent": "ș",
    "tcommaaccent": "ț", "gcommaaccent": "ģ",
})


def _glyph_to_unicode(name: str) -> str:
    name = name.split(".")[0]
    if len(name) == 1:
        return name
    if name in _GLYPH_NAMES:
        return _GLYPH_NAMES[name]
    match = re.fullmatch(r"uni([0-9A-Fa-f]{4})+", name)
    if match:
        return "".join(chr(int(name[i:i + 4], 16))
                       for i in range(3, len(name), 4))
    match = re.fullmatch(r"u([0-9A-Fa-f]{4,6})", name)
    if match:
        return chr(int(match.group(1), 16))
    return ""


def _decode_pdf_string(raw: bytes) -> str:
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", "replace")
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le", "replace")
    return raw.decode("cp1252", "replace")


class _Font:
    def __init__(self, doc, dictionary):
        self.dict = dictionary or {}
        self.subtype = str(self.dict.get("Subtype", ""))
        self.base = str(self.dict.get("BaseFont", ""))
        self.two_byte = self.subtype in ("Type0", "CIDFontType0",
                                         "CIDFontType2")
        encoding = doc.resolve(self.dict.get("Encoding"))
        if isinstance(encoding, (Name, str)) and \
                str(encoding) in ("Identity-H", "Identity-V"):
            self.two_byte = True
        self.to_unicode = {}
        self._read_to_unicode(doc)
        self.encoding_map = {}
        self._read_encoding(doc, encoding)
        self.widths = {}
        self.default_width = 1000.0
        self._read_widths(doc)

    def _read_to_unicode(self, doc):
        stream = doc.resolve(self.dict.get("ToUnicode"))
        if not isinstance(stream, Stream):
            return
        try:
            text = stream.decoded(doc).decode("latin-1")
        except Exception:  # noqa: BLE001 - fuente sin mapa utilizable
            return

        def unhex(value):
            raw = bytes.fromhex(value) if value else b""
            if len(raw) >= 2 and len(raw) % 2 == 0:
                try:
                    return raw.decode("utf-16-be")
                except UnicodeDecodeError:
                    pass
            return raw.decode("latin-1", "replace")

        for src, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>",
                                   _section(text, "beginbfchar", "endbfchar")):
            self.to_unicode[int(src, 16)] = unhex(dst)
        body = _section(text, "beginbfrange", "endbfrange")
        for src1, src2, dst in re.findall(
                r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>",
                body):
            start, end, base = int(src1, 16), int(src2, 16), unhex(dst)
            if end - start > 65536 or not base:
                continue
            for code in range(start, end + 1):
                self.to_unicode[code] = base[:-1] + chr(
                    ord(base[-1]) + code - start)
        for src1, src2, array in re.findall(
                r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[([^\]]*)\]",
                body):
            start = int(src1, 16)
            for offset, dst in enumerate(
                    re.findall(r"<([0-9A-Fa-f]*)>", array)):
                self.to_unicode[start + offset] = unhex(dst)

    def _read_encoding(self, doc, encoding):
        base_name = None
        differences = None
        if isinstance(encoding, (Name, str)):
            base_name = str(encoding)
        elif isinstance(encoding, dict):
            base_name = str(encoding.get("BaseEncoding", "")) or None
            differences = doc.resolve(encoding.get("Differences"))
        codec = {"WinAnsiEncoding": "cp1252", "MacRomanEncoding": "mac_roman",
                 "PDFDocEncoding": "cp1252"}.get(base_name or "", "latin-1")
        for code in range(256):
            try:
                char = bytes([code]).decode(codec)
            except (UnicodeDecodeError, LookupError):
                char = ""
            if char and char != "\x00":
                self.encoding_map[code] = char
        if differences:
            code = 0
            for item in differences:
                item = doc.resolve(item)
                if isinstance(item, int):
                    code = item
                elif isinstance(item, (Name, str)):
                    self.encoding_map[code] = _glyph_to_unicode(str(item))
                    code += 1

    def _read_widths(self, doc):
        target = self.dict
        if self.subtype == "Type0":
            descendants = doc.resolve(self.dict.get("DescendantFonts")) or []
            if descendants:
                target = doc.resolve(descendants[0]) or {}
        self.default_width = float(target.get("DW", 1000) or 1000)
        widths = doc.resolve(target.get("Widths"))
        if widths:
            first = int(target.get("FirstChar", 0) or 0)
            for offset, width in enumerate(widths):
                width = doc.resolve(width)
                if isinstance(width, (int, float)):
                    self.widths[first + offset] = float(width)
        w_array = doc.resolve(target.get("W"))
        if w_array:
            items = [doc.resolve(item) for item in w_array]
            index = 0
            while index < len(items):
                start = items[index]
                if not isinstance(start, int) or index + 1 >= len(items):
                    break
                nxt = items[index + 1]
                if isinstance(nxt, list):
                    for offset, width in enumerate(nxt):
                        if isinstance(width, (int, float)):
                            self.widths[start + offset] = float(width)
                    index += 2
                elif isinstance(nxt, int) and index + 2 < len(items):
                    width = items[index + 2]
                    if isinstance(width, (int, float)):
                        for code in range(start, nxt + 1):
                            self.widths[code] = float(width)
                    index += 3
                else:
                    break

    def codes(self, raw: bytes):
        if self.two_byte:
            return [int.from_bytes(raw[i:i + 2], "big")
                    for i in range(0, len(raw) - 1, 2)]
        return list(raw)

    def decode(self, raw: bytes) -> str:
        out = []
        for code in self.codes(raw):
            if code in self.to_unicode:
                out.append(self.to_unicode[code])
            elif not self.two_byte and code in self.encoding_map:
                out.append(self.encoding_map[code])
            elif 32 <= code < 0x110000 and not self.two_byte:
                out.append(chr(code))
            elif self.two_byte and 32 <= code < 0xD800:
                # Identity sin ToUnicode: el código suele ser el CID, no
                # Unicode; solo se acepta si parece texto latino.
                out.append(chr(code) if code < 0x250 else "")
        return "".join(out)

    def width(self, raw: bytes) -> float:
        """Ancho en milésimas de em."""
        return sum(self.widths.get(code, self.default_width)
                   for code in self.codes(raw))


def _section(text, start, end):
    parts = []
    pos = 0
    while True:
        begin = text.find(start, pos)
        if begin < 0:
            return "\n".join(parts)
        finish = text.find(end, begin)
        if finish < 0:
            return "\n".join(parts)
        parts.append(text[begin:finish])
        pos = finish + len(end)


# ---------------------------------------------------------------------------
# Intérprete del flujo de contenido
# ---------------------------------------------------------------------------

def _mat_mul(m1, m2):
    """m1 seguido de m2 (primero se aplica m1)."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + b1 * c2, a1 * b2 + b1 * d2,
            c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
            e1 * a2 + f1 * c2 + e2, e1 * b2 + f1 * d2 + f2)


def _mat_point(matrix, x, y):
    a, b, c, d, e, f = matrix
    return (a * x + c * y + e, b * x + d * y + f)


_IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


@dataclass
class _State:
    ctm: tuple = _IDENTITY
    stroke: tuple = (0.0, 0.0, 0.0)
    fill: tuple = (0.0, 0.0, 0.0)
    stroke_space: object = "DeviceGray"
    fill_space: object = "DeviceGray"
    width: float = 1.0
    dash: tuple | None = None
    clip: tuple | None = None
    layer: str | None = None
    hidden: bool = False
    alpha_stroke: float = 1.0
    alpha_fill: float = 1.0

    def copy(self):
        return _State(self.ctm, self.stroke, self.fill, self.stroke_space,
                      self.fill_space, self.width, self.dash, self.clip,
                      self.layer, self.hidden, self.alpha_stroke,
                      self.alpha_fill)


def _content_tokens(data: bytes):
    """Operandos y operadores de un flujo de contenido, en orden."""
    parser = _Parser(data)
    tokens = []
    while True:
        parser._skip()
        if parser.pos >= len(data):
            return tokens
        byte = data[parser.pos:parser.pos + 1]
        if byte in b"<>[]()/":
            tokens.append(parser.parse())
            continue
        word = parser.peek_word()
        if not word:
            parser.pos += 1
            continue
        if word == "BI":
            # Imagen en línea: diccionario abreviado, ID, datos, EI.
            parser.pos += 2
            while True:
                parser._skip()
                if data[parser.pos:parser.pos + 2] == b"ID":
                    parser.pos += 2
                    break
                if parser.pos >= len(data):
                    return tokens
                parser.parse()
            if data[parser.pos:parser.pos + 1] in b"\x00\t\n\f\r ":
                parser.pos += 1
            end = data.find(b" EI", parser.pos)
            if end < 0:
                end = data.find(b"\nEI", parser.pos)
            parser.pos = len(data) if end < 0 else end + 3
            tokens.append(("inline_image",))
            continue
        try:
            number = float(word) if re.fullmatch(r"[+-]?(\d+\.\d*|\.\d+|\d+)", word) else None
        except ValueError:
            number = None
        parser.pos += len(word)
        tokens.append(number if number is not None else ("op", word))


class _Interpreter:
    def __init__(self, doc, page_dict):
        self.doc = doc
        self.page = page_dict
        box = doc.resolve(page_dict.get("CropBox")) or \
            doc.resolve(page_dict.get("MediaBox")) or [0, 0, 612, 792]
        box = [float(doc.resolve(v)) for v in box]
        self.box = box
        self.rotate = int(doc.resolve(page_dict.get("Rotate")) or 0) % 360
        width, height = box[2] - box[0], box[3] - box[1]
        if self.rotate in (90, 270):
            width, height = height, width
        self.result = PdfPage(width=width, height=height)
        self.hidden_refs = doc.hidden_layers()
        self._fonts = {}
        self._warned = set()

    def warn(self, message):
        if message not in self._warned:
            self._warned.add(message)
            self.result.warnings.append(message)

    def run(self):
        contents = self.doc.resolve(self.page.get("Contents"))
        streams = []
        if isinstance(contents, Stream):
            streams = [contents]
        elif isinstance(contents, list):
            streams = [self.doc.resolve(item) for item in contents]
        data = b"\n".join(stream.decoded(self.doc) for stream in streams
                          if isinstance(stream, Stream))
        resources = self.doc.resolve(self.page.get("Resources")) or {}
        # De coordenadas de página a origen en la esquina inferior
        # izquierda de la caja de recorte, con la rotación aplicada.
        x0, y0, x1, y1 = self.box
        if self.rotate == 90:
            base = (0.0, -1.0, 1.0, 0.0, -y0, x1)
        elif self.rotate == 180:
            base = (-1.0, 0.0, 0.0, -1.0, x1, y1)
        elif self.rotate == 270:
            base = (0.0, 1.0, -1.0, 0.0, y1, -x0)
        else:
            base = (1.0, 0.0, 0.0, 1.0, -x0, -y0)
        state = _State(ctm=base)
        clip = (0.0, 0.0, self.result.width, self.result.height)
        state.clip = clip
        self._execute(data, resources, state, depth=0)
        return self.result

    # -- recursos ---------------------------------------------------------
    def _resource(self, resources, kind, name):
        table = self.doc.resolve(resources.get(kind)) or {}
        if not isinstance(table, dict):
            return None
        return table.get(str(name))

    def _font(self, resources, name):
        ref = self._resource(resources, "Font", name)
        key = ref.num if isinstance(ref, Ref) else id(ref)
        if key not in self._fonts:
            dictionary = self.doc.resolve(ref)
            self._fonts[key] = _Font(self.doc, dictionary) \
                if isinstance(dictionary, dict) else None
        return self._fonts[key]

    def _layer_name(self, resources, props):
        """Nombre de capa OCG de un diccionario de propiedades, o None."""
        oc = None
        if isinstance(props, dict):
            oc = props.get("OC")
        elif isinstance(props, (Name, str)):
            table = self.doc.resolve(resources.get("Properties")) or {}
            entry = table.get(str(props)) if isinstance(table, dict) else None
            if isinstance(entry, dict):
                oc = entry.get("OC")
            else:
                oc = entry
        if oc is None:
            return None, False
        hidden = isinstance(oc, Ref) and oc.num in self.hidden_refs
        dictionary = self.doc.resolve(oc)
        if isinstance(dictionary, dict):
            if str(dictionary.get("Type")) == "OCMD":
                ocgs = self.doc.resolve(dictionary.get("OCGs")) or []
                names = []
                for item in ocgs if isinstance(ocgs, list) else [ocgs]:
                    if isinstance(item, Ref) and item.num in self.hidden_refs:
                        hidden = True
                    sub = self.doc.resolve(item)
                    if isinstance(sub, dict) and sub.get("Name") is not None:
                        names.append(_decode_pdf_string(
                            self.doc.resolve(sub["Name"])))
                return (names[0] if names else None), hidden
            name = dictionary.get("Name")
            if name is not None:
                return _decode_pdf_string(self.doc.resolve(name)), hidden
        return None, hidden

    # -- color --------------------------------------------------------------
    @staticmethod
    def _blend_white(color, alpha):
        """Color con transparencia, mezclado sobre el papel blanco.

        Una masa negra con ``ca`` 0,25 se ve gris claro en el PDF;
        sin mezclar entraba negra en la miniatura y en el plano.
        CAD no guarda esa transparencia en el sombreado, así que el
        color que viaja es el ya mezclado, como se ve en el papel.
        """
        alpha = max(0.0, min(1.0, float(alpha)))
        if alpha >= 1.0:
            return color
        return tuple(c * alpha + (1.0 - alpha) for c in color)

    def _color(self, space, values):
        values = [float(v) for v in values]
        if isinstance(space, list) and space:
            kind = str(space[0])
            if kind == "ICCBased" and len(space) > 1:
                stream = self.doc.resolve(space[1])
                alternate = stream.dict.get("Alternate") if isinstance(stream, Stream) else None
                return self._color(alternate or "DeviceRGB", values)
            if kind == "Indexed" and len(space) > 3:
                base, _hival, lookup = space[1], space[2], space[3]
                lookup = self.doc.resolve(lookup)
                if isinstance(lookup, Stream):
                    lookup = lookup.decoded(self.doc)
                if isinstance(lookup, (bytes, bytearray)) and values:
                    index = int(values[0])
                    components = {"DeviceRGB": 3, "DeviceCMYK": 4,
                                  "DeviceGray": 1}.get(str(base), 3)
                    chunk = lookup[index * components:(index + 1) * components]
                    if len(chunk) == components:
                        return self._color(
                            base, [byte / 255.0 for byte in chunk])
                return (0.0, 0.0, 0.0)
            if kind in ("Separation", "DeviceN"):
                self.warn(_t("Colores especiales (tintas) aproximados en gris."))
                tint = values[0] if values else 0.0
                gray = max(0.0, 1.0 - tint)
                return (gray, gray, gray)
            if kind == "Pattern":
                base = space[1] if len(space) > 1 else None
                if values:
                    return self._color(base or "DeviceRGB", values)
                return (0.5, 0.5, 0.5)
            if kind in ("CalRGB", "Lab"):
                return self._color("DeviceRGB", (values + [0, 0, 0])[:3])
            if kind == "CalGray":
                return self._color("DeviceGray", values[:1])
            return (0.0, 0.0, 0.0)
        kind = str(space or "DeviceGray")
        if kind in ("DeviceRGB", "RGB"):
            rgb = (values + [0.0, 0.0, 0.0])[:3]
        elif kind in ("DeviceCMYK", "CMYK"):
            c, m, y, k = (values + [0.0] * 4)[:4]
            rgb = (1 - min(1, c + k), 1 - min(1, m + k), 1 - min(1, y + k))
        else:
            gray = values[0] if values else 0.0
            rgb = (gray, gray, gray)
        return tuple(max(0.0, min(1.0, float(v))) for v in rgb)

    def _space_of(self, resources, name):
        if str(name) in ("DeviceRGB", "DeviceGray", "DeviceCMYK",
                         "Pattern"):
            return str(name)
        space = self.doc.resolve(self._resource(resources, "ColorSpace", name))
        return space if space is not None else str(name)

    # -- ejecución ----------------------------------------------------------
    def _execute(self, data, resources, state, depth):
        if depth > 12:
            self.warn(_t("Formularios PDF anidados demasiado profundos; "
                         "se ha omitido el resto."))
            return
        stack = []
        operands = []
        path = []          # subcaminos: lista de (segmentos, cerrado)
        current = None     # punto actual en espacio de usuario
        start = None
        segments = None
        marked = []        # (capa, oculto) de contenido marcado
        text = None        # estado de texto dentro de BT..ET

        def nums(count):
            values = operands[-count:] if count else []
            return [float(v) for v in values]

        def point(x, y):
            return _mat_point(state.ctm, x, y)

        def new_subpath(x, y):
            nonlocal current, start, segments
            if segments:
                path.append((segments, False))
            segments = []
            current = start = (x, y)

        def close_subpath():
            nonlocal current, segments
            if segments is not None and start is not None:
                if current != start:
                    segments.append(("l", point(*current), point(*start)))
                path.append((segments, True))
                segments = None
                current = start

        def finish_path(stroke, fill, even_odd=False):
            nonlocal path, segments
            if segments:
                path.append((segments, False))
            segments = None
            if path and not state.hidden and (stroke or fill):
                scale = math.hypot(state.ctm[0], state.ctm[1]) or 1.0
                self.result.paths.append(PdfPath(
                    subpaths=[segs for segs, _ in path],
                    closed=[closed for _, closed in path],
                    stroke=(self._blend_white(state.stroke,
                                              state.alpha_stroke)
                            if stroke else None),
                    fill=(self._blend_white(state.fill, state.alpha_fill)
                          if fill else None),
                    width=max(0.0, state.width * scale),
                    dash=state.dash,
                    layer=state.layer,
                    even_odd=even_odd,
                    clip=state.clip,
                ))
            path = []

        for token in _content_tokens(data):
            if not (isinstance(token, tuple) and token and token[0] == "op"):
                if token == ("inline_image",):
                    if not state.hidden:
                        self.result.images += 1
                    operands = []
                else:
                    operands.append(token)
                continue
            op = token[1]
            try:
                if op == "q":
                    stack.append(state.copy())
                elif op == "Q":
                    if stack:
                        state = stack.pop()
                elif op == "cm":
                    a, b, c, d, e, f = nums(6)
                    state.ctm = _mat_mul((a, b, c, d, e, f), state.ctm)
                elif op == "w":
                    state.width = nums(1)[0]
                elif op == "d":
                    pattern, phase = operands[-2], operands[-1]
                    pattern = [float(v) for v in pattern] \
                        if isinstance(pattern, list) else []
                    scale = math.hypot(state.ctm[0], state.ctm[1]) or 1.0
                    state.dash = (tuple(v * scale for v in pattern),
                                  float(phase) * scale) if pattern else None
                elif op == "gs":
                    self._apply_gstate(resources, operands[-1], state)
                elif op in ("g", "G"):
                    color = self._color("DeviceGray", nums(1))
                    if op == "g":
                        state.fill, state.fill_space = color, "DeviceGray"
                    else:
                        state.stroke, state.stroke_space = color, "DeviceGray"
                elif op in ("rg", "RG"):
                    color = self._color("DeviceRGB", nums(3))
                    if op == "rg":
                        state.fill, state.fill_space = color, "DeviceRGB"
                    else:
                        state.stroke, state.stroke_space = color, "DeviceRGB"
                elif op in ("k", "K"):
                    color = self._color("DeviceCMYK", nums(4))
                    if op == "k":
                        state.fill, state.fill_space = color, "DeviceCMYK"
                    else:
                        state.stroke, state.stroke_space = color, "DeviceCMYK"
                elif op in ("cs", "CS"):
                    space = self._space_of(resources, operands[-1])
                    if op == "cs":
                        state.fill_space = space
                    else:
                        state.stroke_space = space
                elif op in ("sc", "scn", "SC", "SCN"):
                    values = [v for v in operands
                              if isinstance(v, (int, float))]
                    if op in ("sc", "scn"):
                        state.fill = self._color(state.fill_space, values)
                    else:
                        state.stroke = self._color(state.stroke_space, values)
                elif op == "m":
                    x, y = nums(2)
                    new_subpath(x, y)
                elif op == "l":
                    x, y = nums(2)
                    if current is None:
                        new_subpath(x, y)
                    else:
                        segments.append(("l", point(*current), point(x, y)))
                        current = (x, y)
                elif op in ("c", "v", "y"):
                    values = nums(6 if op == "c" else 4)
                    if current is None:
                        current = start = (values[0], values[1])
                        segments = []
                    if op == "c":
                        p1, p2, p3 = (values[0], values[1]), \
                            (values[2], values[3]), (values[4], values[5])
                    elif op == "v":
                        p1, p2, p3 = current, (values[0], values[1]), \
                            (values[2], values[3])
                    else:
                        p1, p2, p3 = (values[0], values[1]), \
                            (values[2], values[3]), (values[2], values[3])
                    segments.append(("c", point(*current), point(*p1),
                                     point(*p2), point(*p3)))
                    current = p3
                elif op == "h":
                    close_subpath()
                elif op == "re":
                    x, y, w, h = nums(4)
                    new_subpath(x, y)
                    for px, py in ((x + w, y), (x + w, y + h), (x, y + h)):
                        segments.append(("l", point(*current), point(px, py)))
                        current = (px, py)
                    close_subpath()
                elif op in ("S", "s"):
                    if op == "s":
                        close_subpath()
                    finish_path(stroke=True, fill=False)
                elif op in ("f", "F", "f*"):
                    finish_path(stroke=False, fill=True,
                                even_odd=(op == "f*"))
                elif op in ("B", "B*", "b", "b*"):
                    if op in ("b", "b*"):
                        close_subpath()
                    finish_path(stroke=True, fill=True,
                                even_odd=op.endswith("*"))
                elif op == "n":
                    finish_path(stroke=False, fill=False)
                elif op in ("W", "W*"):
                    self._apply_clip(state, path, segments)
                elif op == "sh":
                    self.warn(_t("Degradados (shading) no importados."))
                elif op in ("BDC", "BMC"):
                    layer, hidden = (None, False)
                    if op == "BDC" and len(operands) >= 2:
                        layer, hidden = self._layer_name(
                            resources, operands[-1])
                    marked.append((state.layer, state.hidden))
                    if layer is not None:
                        state.layer = layer
                    if hidden:
                        state.hidden = True
                elif op == "EMC":
                    if marked:
                        state.layer, state.hidden = marked.pop()
                elif op == "Do":
                    self._do_xobject(resources, operands[-1], state, depth)
                elif op == "BT":
                    text = {"matrix": _IDENTITY, "line": _IDENTITY,
                            "font": None, "size": 0.0, "char_space": 0.0,
                            "word_space": 0.0, "h_scale": 100.0,
                            "leading": 0.0, "rise": 0.0, "render": 0}
                elif op == "ET":
                    text = None
                elif text is not None and op in (
                        "Tf", "Td", "TD", "Tm", "T*", "Tj", "TJ", "'",
                        '"', "Tc", "Tw", "Tz", "TL", "Ts", "Tr"):
                    self._text_op(op, operands, resources, state, text)
            except (IndexError, TypeError, ValueError, ZeroDivisionError):
                # Un operador mal formado no debe tumbar toda la página.
                pass
            operands = []

    def _apply_clip(self, state, path, segments):
        points = []
        subpaths = [segs for segs, _ in path]
        if segments:
            subpaths.append(segments)
        for segs in subpaths:
            for seg in segs:
                points.extend(seg[1:])
        if not points:
            return
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        clip = (min(xs), min(ys), max(xs), max(ys))
        if state.clip is not None:
            clip = (max(clip[0], state.clip[0]), max(clip[1], state.clip[1]),
                    min(clip[2], state.clip[2]), min(clip[3], state.clip[3]))
        state.clip = clip

    def _apply_gstate(self, resources, name, state):
        dictionary = self.doc.resolve(
            self._resource(resources, "ExtGState", name))
        if not isinstance(dictionary, dict):
            return
        if "LW" in dictionary:
            state.width = float(self.doc.resolve(dictionary["LW"]))
        if "CA" in dictionary:
            state.alpha_stroke = float(self.doc.resolve(dictionary["CA"]))
        if "ca" in dictionary:
            state.alpha_fill = float(self.doc.resolve(dictionary["ca"]))
        dash = self.doc.resolve(dictionary.get("D"))
        if isinstance(dash, list) and len(dash) == 2:
            pattern = [float(v) for v in self.doc.resolve(dash[0]) or []]
            scale = math.hypot(state.ctm[0], state.ctm[1]) or 1.0
            state.dash = (tuple(v * scale for v in pattern),
                          float(dash[1]) * scale) if pattern else None

    def _do_xobject(self, resources, name, state, depth):
        ref = self._resource(resources, "XObject", name)
        obj = self.doc.resolve(ref)
        if not isinstance(obj, Stream):
            return
        subtype = str(obj.dict.get("Subtype", ""))
        if subtype == "Image":
            if not state.hidden:
                self.result.images += 1
            return
        if subtype != "Form":
            return
        layer, hidden = None, False
        if "OC" in obj.dict:
            layer, hidden = self._layer_name(
                resources, {"OC": obj.dict["OC"]})
        sub_state = state.copy()
        matrix = self.doc.resolve(obj.dict.get("Matrix")) or [1, 0, 0, 1, 0, 0]
        matrix = tuple(float(self.doc.resolve(v)) for v in matrix)
        sub_state.ctm = _mat_mul(matrix, state.ctm)
        if layer is not None:
            sub_state.layer = layer
        if hidden:
            sub_state.hidden = True
        sub_resources = self.doc.resolve(obj.dict.get("Resources")) or resources
        self._execute(obj.decoded(self.doc), sub_resources, sub_state,
                      depth + 1)

    # -- texto ----------------------------------------------------------------
    def _text_op(self, op, operands, resources, state, text):
        if op == "Tf":
            text["font"] = self._font(resources, operands[-2])
            text["size"] = float(operands[-1])
        elif op in ("Td", "TD"):
            tx, ty = float(operands[-2]), float(operands[-1])
            if op == "TD":
                text["leading"] = -ty
            move = (1.0, 0.0, 0.0, 1.0, tx, ty)
            text["line"] = _mat_mul(move, text["line"])
            text["matrix"] = text["line"]
        elif op == "Tm":
            values = [float(v) for v in operands[-6:]]
            text["matrix"] = text["line"] = tuple(values)
        elif op == "T*":
            move = (1.0, 0.0, 0.0, 1.0, 0.0, -text["leading"])
            text["line"] = _mat_mul(move, text["line"])
            text["matrix"] = text["line"]
        elif op == "Tc":
            text["char_space"] = float(operands[-1])
        elif op == "Tw":
            text["word_space"] = float(operands[-1])
        elif op == "Tz":
            text["h_scale"] = float(operands[-1])
        elif op == "TL":
            text["leading"] = float(operands[-1])
        elif op == "Ts":
            text["rise"] = float(operands[-1])
        elif op == "Tr":
            text["render"] = int(operands[-1])
        elif op in ("Tj", "'", '"'):
            if op in ("'", '"'):
                if op == '"':
                    text["word_space"] = float(operands[-3])
                    text["char_space"] = float(operands[-2])
                self._text_op("T*", [], resources, state, text)
            raw = operands[-1]
            if isinstance(raw, (bytes, bytearray)):
                self._show_text(bytes(raw), state, text)
        elif op == "TJ":
            array = operands[-1]
            if isinstance(array, list):
                for item in array:
                    if isinstance(item, (bytes, bytearray)):
                        self._show_text(bytes(item), state, text,
                                        pending_space=False)
                    elif isinstance(item, (int, float)) and item < -200:
                        self._show_text(b" ", state, text, advance_only=False)

    def _show_text(self, raw, state, text, pending_space=True,
                   advance_only=False):
        font = text["font"]
        if font is None or text["size"] == 0:
            return
        decoded = font.decode(raw)
        # Matriz de render: escala de fuente, Tz y rise, por la matriz de
        # texto y la CTM.
        size = text["size"]
        render = (size * text["h_scale"] / 100.0, 0.0, 0.0, size,
                  0.0, text["rise"])
        matrix = _mat_mul(_mat_mul(render, text["matrix"]), state.ctm)
        pos = (matrix[4], matrix[5])
        height = math.hypot(matrix[2], matrix[3])
        x_scale = math.hypot(matrix[0], matrix[1])
        rotation = math.degrees(math.atan2(matrix[1], matrix[0]))
        if decoded.strip() and not state.hidden and text["render"] != 3:
            self.result.texts.append(PdfText(
                text=decoded,
                pos=pos,
                height=height,
                rotation=rotation,
                width_factor=(x_scale / height) if height else 1.0,
                color=self._blend_white(state.fill, state.alpha_fill),
                layer=state.layer,
                font=font.base,
                clip=state.clip,
            ))
        # Avance: ancho de glifos + Tc por carácter + Tw por espacio, en
        # espacio de texto sin escalar (la matriz ya lleva el tamaño).
        advance = font.width(raw) / 1000.0 * size
        advance += text["char_space"] * len(font.codes(raw))
        if not font.two_byte:
            advance += text["word_space"] * raw.count(b" ")
        advance *= text["h_scale"] / 100.0
        move = (1.0, 0.0, 0.0, 1.0, advance, 0.0)
        text["matrix"] = _mat_mul(move, text["matrix"])


def read_pdf_page(doc: PdfDocument, page_index: int) -> PdfPage:
    """Interpreta una página (índice desde 0) como geometría vectorial."""
    pages = doc.pages()
    if not pages:
        raise PdfError(_t("El PDF no tiene páginas."))
    if not 0 <= page_index < len(pages):
        raise PdfError(_t("Página fuera de rango."))
    return _Interpreter(doc, pages[page_index]).run()
