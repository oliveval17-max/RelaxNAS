"""Un seul dossier, toujours le même, pour les copies, journaux, comptes rendus et rapports."""

import sys
from pathlib import Path

import pytest

from relaxnas import dossier
from relaxnas.cli import parse_args, run


def test_same_place_whatever_the_current_folder(monkeypatch, tmp_path):
    monkeypatch.delenv("RELAXNAS_HOME")
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "moi")
    monkeypatch.chdir(tmp_path)
    assert dossier.files_dir() == tmp_path / "moi" / "RelaxNAS-fichiers"
    assert not dossier.files_dir().exists()
    path = dossier.ready()
    assert path.is_dir() and dossier.ready() == path
    if sys.platform != "win32":
        assert path.stat().st_mode & 0o077 == 0  # noms de comptes : pour le propriétaire seulement


def test_output_option_still_wins(tmp_path):
    assert parse_args(["nas"]).output is None
    assert parse_args(["nas", "--output", str(tmp_path)]).output == tmp_path


def blocked(monkeypatch, tmp_path):
    """Dossier impossible à créer : un fichier porte déjà ce nom."""
    monkeypatch.setenv("RELAXNAS_HOME", str(tmp_path))
    (tmp_path / dossier.NAME).write_text("x")


def test_cli_stops_before_connecting_if_folder_is_impossible(monkeypatch, tmp_path, capsys):
    blocked(monkeypatch, tmp_path)
    monkeypatch.setattr("relaxnas.connect.DsmClient", lambda **kw: pytest.fail("connexion tentée"))
    assert run(parse_args(["nas", "--user", "bob"])) == 2
    assert "--output" in capsys.readouterr().err


def test_opening_the_folder_never_crashes(monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise OSError("pas d'explorateur")

    monkeypatch.setattr(dossier.subprocess, "Popen", fail)
    monkeypatch.setattr(dossier.os, "startfile", fail, raising=False)
    assert dossier.open_dir(tmp_path) is False
