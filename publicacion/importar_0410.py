# SPDX-License-Identifier: GPL-3.0-or-later
"""Importacion reproducible del paquete autorizado de Arquitectura 0.41.0.
No ejecuta el codigo del complemento ni el generador de iconos.
"""
import argparse
import ast
import hashlib
import io
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import tomllib
import zipfile

BUNDLE = 'Arquitectura_0.41.0_PUBLICAR.zip'
ASSET = 'Arquitectura_0.41.0.zip'
BUNDLE_SHA = '67a77f9c691774cc68adb17fecfad9070f69126dbb6e28243037d01ef2b601fa'
ASSET_SHA = 'e4f6b790ddb161166967e1d5649c603060ea0460138cfbeec66a76b406611439'
FILES = {ASSET, 'GENERAR_ICONOS.py', 'INDICE_ICONOS.json', 'NOTAS_RELEASE.md', 'arquitectura.toml', 'SHA256SUMS.txt'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('bundle', type=Path)
    parser.add_argument('root', type=Path)
    parser.add_argument('asset_output', type=Path)
    parser.add_argument('--replace-private', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve()
    raw = args.bundle.read_bytes()
    require(digest(raw) == BUNDLE_SHA, 'El paquete exterior no coincide con la candidata aprobada.')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        require(set(z.namelist()) == FILES and len(z.namelist()) == len(FILES), 'Contenido exterior inesperado.')
        require(z.testzip() is None, 'Paquete exterior corrupto.')
        files = {name: z.read(name) for name in FILES}
    asset = files[ASSET]
    require(digest(asset) == ASSET_SHA, 'SHA-256 del instalador incorrecta.')
    entry = tomllib.loads(files['arquitectura.toml'].decode('utf-8'))
    require(entry['id'] == 'arquitectura' and entry['version'] == '0.41.0' and entry['sha256'] == ASSET_SHA, 'Ficha incorrecta.')
    require(entry['download'] == 'https://github.com/maxQtu/Arquitectura/releases/download/v0.41.0/' + ASSET, 'URL de release incorrecta.')
    with zipfile.ZipFile(io.BytesIO(asset)) as z:
        entries = z.infolist()
        require(len(entries) == 730 and sum(x.file_size for x in entries) <= 40 * 1024**2, 'Tamano inesperado.')
        seen = set()
        for item in entries:
            name = item.filename
            p = PurePosixPath(name)
            key = name.casefold()
            require(len(p.parts) >= 2 and p.parts[0] == 'arquitectura' and not p.is_absolute() and '..' not in p.parts and '\\' not in name and ':' not in name and '.git' not in {x.casefold() for x in p.parts}, 'Ruta no permitida: ' + name)
            require(not item.is_dir() and not stat.S_ISLNK(item.external_attr >> 16) and key not in seen and not item.flag_bits & 1, 'Entrada no permitida: ' + name)
            require(p.suffix.lower() not in {'.pyc', '.pyo', '.so', '.dll', '.exe', '.pyd'}, 'Codigo compilado no permitido.')
            seen.add(key)
        require(z.testzip() is None, 'Instalador corrupto.')
        sources = [x.filename for x in entries if x.filename.endswith('.py')]
        require(len(sources) == 372 and sum(x.filename.endswith('.svg') for x in entries) == 332 and sum(x.filename.endswith('.dxf') for x in entries) == 18, 'Inventario inesperado.')
        for name in sources:
            ast.parse(z.read(name).decode('utf-8'), filename=name)
        tree = ast.parse(z.read('arquitectura/__init__.py').decode('utf-8'))
        specs = [n.value for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'PLUGIN' for t in n.targets)]
        require(len(specs) == 1 and isinstance(specs[0], ast.Call) and isinstance(specs[0].func, ast.Name) and specs[0].func.id == 'PluginSpec', 'PluginSpec no localizado.')
        fields = {k.arg: k.value.value for k in specs[0].keywords if isinstance(k.value, ast.Constant)}
        require(fields.get('id') == 'arquitectura' and fields.get('name') == 'Arquitectura' and fields.get('version') == '0.41.0', 'Identidad del plugin incorrecta.')
        dest = root / 'arquitectura'
        require(not dest.is_symlink() and (args.replace_private or not dest.exists()), 'Ya existe una carpeta de codigo: no se sobrescribe una publicacion.')
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            z.extractall(tmp)
            if dest.exists():
                shutil.rmtree(dest)
            shutil.move(str(Path(tmp) / 'arquitectura'), dest)
    for folder in ('tools', 'catalogo'):
        (root / folder).mkdir(exist_ok=True)
    shutil.copyfile(dest / 'README.md', root / 'README.md')
    shutil.copyfile(dest / 'LICENSE', root / 'LICENSE')
    for name in ('GENERAR_ICONOS.py', 'INDICE_ICONOS.json'):
        (root / 'tools' / name).write_bytes(files[name])
    (root / 'catalogo' / 'arquitectura.toml').write_bytes(files['arquitectura.toml'])
    for name in ('NOTAS_RELEASE.md', 'SHA256SUMS.txt'):
        (root / name).write_bytes(files[name])
    args.asset_output.parent.mkdir(parents=True, exist_ok=True)
    args.asset_output.write_bytes(asset)
    print('Verificados 730 archivos, 372 modulos, 332 SVG, 18 DXF y SHA-256:', ASSET_SHA)


if __name__ == '__main__':
    main()
