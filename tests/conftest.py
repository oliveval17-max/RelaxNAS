"""Réglages communs aux tests : rien n'est jamais écrit dans le dossier personnel."""

import pytest


@pytest.fixture(autouse=True)
def relaxnas_home(tmp_path, monkeypatch):
    home = tmp_path / "relaxnas_home"
    monkeypatch.setenv("RELAXNAS_HOME", str(home))
    return home
