"""El ZIP de la release debe ser el árbol del repositorio, archivo a archivo.

La 0.42.1 se empaquetó desde un árbol local viejo y le faltaban i18n/en,
lugares.py y arreglos ya fusionados. Este test lo caza: si existe el ZIP
de la versión declarada en publicacion/, su contenido debe coincidir con
arquitectura/ del repo (más screenshot.jpg, que viaja solo en el ZIP).
"""
import base64
import hashlib
import io
import pathlib
import re
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _version():
    init = (ROOT / "arquitectura" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'version="([^"]+)"', init).group(1)


def test_zip_release_coincide_con_repo():
    version = _version()
    b64 = ROOT / "publicacion" / f"Arquitectura_{version}.zip.b64"
    if not b64.exists():
        pytest.skip(f"sin paquete de release para {version}")
    data = base64.b64decode(b64.read_text(encoding="ascii"))
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        en_zip = {name: hashlib.sha256(zf.read(name)).hexdigest()
                  for name in zf.namelist() if not name.endswith("/")}
    en_repo = {}
    for path in sorted((ROOT / "arquitectura").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            rel = path.relative_to(ROOT).as_posix()
            en_repo[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    extra = set(en_zip) - set(en_repo)
    assert extra <= {"arquitectura/screenshot.jpg"}, extra
    assert set(en_repo) <= set(en_zip), set(en_repo) - set(en_zip)
    distintos = [n for n in en_repo if en_repo[n] != en_zip[n]]
    assert not distintos, distintos
    # Lo que faltaba en la 0.42.1, explícito:
    assert "arquitectura/i18n/en/ui.json" in en_zip
    assert "arquitectura/lugares.py" in en_zip
    assert "arquitectura/screenshot.jpg" in en_zip
