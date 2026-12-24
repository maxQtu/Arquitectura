# SPDX-License-Identifier: GPL-3.0-or-later
"""Botón «Abrir en IngeTrazo» de la ventana de IGZ exportado."""
from arquitectura.abrir_ingetrazo import (
    command_argv, find_ingetrazo, open_in_ingetrazo)


def _igz(tmp_path):
    path = tmp_path / 'modelo.igz'
    path.write_bytes(b'{}')
    return path


def test_finds_exe_in_program_files(tmp_path):
    exe = tmp_path / 'IngeTrazo' / 'IngeTrazo.exe'
    exe.parent.mkdir()
    exe.write_bytes(b'')
    found = find_ingetrazo({'ProgramFiles': str(tmp_path)}, which=lambda name: None)
    assert found == exe


def test_finds_versioned_install_folder(tmp_path):
    exe = tmp_path / 'Programs' / 'IngeTrazo 0.6.6' / 'IngeTrazo.exe'
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b'')
    found = find_ingetrazo({'LOCALAPPDATA': str(tmp_path)}, which=lambda name: None)
    assert found == exe


def test_opens_with_found_exe(tmp_path):
    exe = tmp_path / 'IngeTrazo' / 'IngeTrazo.exe'
    exe.parent.mkdir()
    exe.write_bytes(b'')
    calls = []
    ok, warning = open_in_ingetrazo(
        _igz(tmp_path), environ={'ProgramFiles': str(tmp_path)},
        popen=lambda argv, **kw: calls.append(argv),
        registry_command=lambda: None, which=lambda name: None)
    assert ok and not warning
    assert calls == [[str(exe), str(tmp_path / 'modelo.igz')]]


def test_registry_association_fallback(tmp_path):
    exe = tmp_path / 'visor.exe'
    exe.write_bytes(b'')
    calls = []
    ok, _ = open_in_ingetrazo(
        _igz(tmp_path), environ={},
        popen=lambda argv, **kw: calls.append(argv),
        registry_command=lambda: f'"{exe}" "%1"', which=lambda name: None)
    assert ok
    assert calls == [[str(exe), str(tmp_path / 'modelo.igz')]]


def test_startfile_fallback(tmp_path):
    opened = []
    ok, _ = open_in_ingetrazo(
        _igz(tmp_path), environ={}, popen=lambda argv, **kw: None,
        startfile=opened.append, registry_command=lambda: None,
        which=lambda name: None)
    assert ok and opened == [str(tmp_path / 'modelo.igz')]


def test_not_found_warns_clearly(tmp_path):
    def no_association(path):
        raise OSError('sin asociación')
    ok, warning = open_in_ingetrazo(
        _igz(tmp_path), environ={}, popen=lambda argv, **kw: None,
        startfile=no_association, registry_command=lambda: None,
        which=lambda name: None)
    assert not ok
    assert 'No se ha encontrado IngeTrazo' in warning
    assert 'modelo.igz' in warning


def test_missing_file_warns(tmp_path):
    ok, warning = open_in_ingetrazo(tmp_path / 'no.igz', environ={},
                                    registry_command=lambda: None,
                                    which=lambda name: None)
    assert not ok and 'No se encuentra' in warning


def test_command_argv_replaces_placeholder(tmp_path):
    argv = command_argv(r'"C:\Program Files\IngeTrazo\IngeTrazo.exe" "%1"',
                        tmp_path / 'a b.igz')
    assert argv[0].endswith('IngeTrazo.exe"') or 'IngeTrazo.exe' in argv[0]
    assert 'a b.igz' in argv[-1]
