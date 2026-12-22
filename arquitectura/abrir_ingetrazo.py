# SPDX-License-Identifier: GPL-3.0-or-later
"""Abrir un IGZ exportado en IngeTrazo.

Se busca el ejecutable de IngeTrazo en las rutas habituales de Windows
(Program Files, AppData local, carpeta del usuario...) y en el PATH; si no
aparece, se usa el comando asociado a la extensión ``.igz`` en el registro,
y en último caso la aplicación asociada del sistema. Si nada de eso
funciona se devuelve un aviso claro en vez de fallar en silencio.

Sin Qt a propósito: así se puede probar sin IngeCAD.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from .textos import _t

EXE_NAMES = ('IngeTrazo.exe', 'ingetrazo.exe', 'IngeTrazo', 'ingetrazo')


def _candidate_dirs(environ):
    """Carpetas donde suele instalarse IngeTrazo en Windows."""
    dirs = []
    for key in ('ProgramFiles', 'ProgramFiles(x86)', 'ProgramW6432'):
        if environ.get(key):
            dirs.append(Path(environ[key]))
    local = environ.get('LOCALAPPDATA')
    if local:
        dirs += [Path(local) / 'Programs', Path(local)]
    if environ.get('APPDATA'):
        dirs.append(Path(environ['APPDATA']))
    if environ.get('USERPROFILE'):
        dirs.append(Path(environ['USERPROFILE']))
    dirs += [Path('C:/IngeTrazo'), Path('C:/Program Files/IngeTrazo')]
    seen, unique = set(), []
    for folder in dirs:
        if str(folder).lower() not in seen:
            seen.add(str(folder).lower())
            unique.append(folder)
    return unique


def find_ingetrazo(environ=None, which=shutil.which):
    """Ruta del ejecutable de IngeTrazo, o ``None`` si no se encuentra."""
    environ = os.environ if environ is None else environ
    for name in EXE_NAMES:
        found = which(name)
        if found:
            return Path(found)
    for folder in _candidate_dirs(environ):
        for name in EXE_NAMES:
            exe = folder / 'IngeTrazo' / name
            if exe.is_file():
                return exe
            exe = folder / name
            if exe.is_file():
                return exe
        # Instalaciones con versión en el nombre: IngeTrazo 0.6.6, etc.
        try:
            for sub in sorted(folder.glob('IngeTrazo*')):
                if sub.is_dir():
                    for name in EXE_NAMES:
                        exe = sub / name
                        if exe.is_file():
                            return exe
        except OSError:
            continue
    return None


def registry_open_command(suffix='.igz'):
    """Comando asociado a la extensión en el registro de Windows, o None."""
    try:
        import winreg
    except ImportError:
        return None
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, rf'Software\Classes\{suffix}') as key:
                prog_id = winreg.QueryValueEx(key, '')[0]
            if not prog_id:
                continue
            with winreg.OpenKey(
                    root, rf'Software\Classes\{prog_id}\shell\open\command') as key:
                command = winreg.QueryValueEx(key, '')[0]
            if command:
                return command
        except OSError:
            continue
    return None


def command_argv(command, path):
    """Convierte el comando del registro (con ``%1``) en lista de argumentos."""
    expanded = os.path.expandvars(command)
    if '%1' in expanded or '%*' in expanded:
        expanded = (expanded.replace('"%1"', '%1').replace('"%*"', '%*')
                    .replace('%1', f'"{path}"').replace('%*', f'"{path}"'))
        return [part.strip('"') for part in shlex.split(expanded, posix=False)]
    return [part.strip('"') for part in shlex.split(expanded, posix=False)] + [str(path)]


def _launch(argv, popen):
    kwargs = {}
    if sys.platform == 'win32':
        kwargs['creationflags'] = (getattr(subprocess, 'DETACHED_PROCESS', 0)
                                   | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0))
    popen(argv, close_fds=True, **kwargs)


def open_in_ingetrazo(path, environ=None, popen=subprocess.Popen,
                      startfile=None, registry_command=registry_open_command,
                      which=shutil.which):
    """Abre ``path`` en IngeTrazo. Devuelve ``(True, '')`` o ``(False, aviso)``."""
    path = Path(path)
    if not path.is_file():
        return False, _t('No se encuentra el archivo exportado: {a0}', a0=path)
    exe = find_ingetrazo(environ, which)
    if exe is not None:
        try:
            _launch([str(exe), str(path)], popen)
            return True, ''
        except OSError as exc:
            return False, _t('No se ha podido abrir IngeTrazo ({a0}): {a1}', a0=exe, a1=exc)
    command = registry_command()
    if command:
        argv = command_argv(command, path)
        if argv and Path(argv[0]).is_file():
            try:
                _launch(argv, popen)
                return True, ''
            except OSError as exc:
                return False, _t('No se ha podido abrir el programa asociado a .igz: {a0}', a0=exc)
    opener = startfile if startfile is not None else getattr(os, 'startfile', None)
    if opener is not None:
        try:
            opener(str(path))
            return True, ''
        except OSError:
            pass
    return False, _t('No se ha encontrado IngeTrazo en este equipo ni un programa '
                     'asociado a los archivos .igz. Abre el archivo a mano desde '
                     'IngeTrazo:\n{a0}', a0=path)
