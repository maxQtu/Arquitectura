# SPDX-License-Identifier: GPL-3.0-or-later
"""Pre-save .bak backup: the interim guard for the non-atomic host save."""
from arquitectura.dxf_save_default import make_backup


def test_backup_copies_existing_drawing(tmp_path):
    target = tmp_path / "plano.dxf"
    target.write_bytes(b"original")
    backup = make_backup(target)
    assert backup == tmp_path / "plano.dxf.bak"
    assert backup.read_bytes() == b"original"
    target.write_bytes(b"nuevo")
    make_backup(target)
    assert backup.read_bytes() == b"nuevo"
    assert not list(tmp_path.glob("*.tmp"))


def test_no_backup_for_new_or_foreign_files(tmp_path):
    assert make_backup(tmp_path / "nuevo.dxf") is None
    other = tmp_path / "notas.txt"
    other.write_text("hola")
    assert make_backup(other) is None
    assert not (tmp_path / "notas.txt.bak").exists()
