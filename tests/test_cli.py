"""Ligne de commande : avertissements."""

import argparse

import relaxnas.gui as gui
from relaxnas.cli import run


def test_gui_warns_about_ignored_options(monkeypatch, capsys):
    monkeypatch.setattr(gui, "run_gui", lambda **kw: None)
    args = argparse.Namespace(gui=True, host=None, port=None, user=None, insecure=False,
                              depuis="x.json", rapport=True, essai_ecriture=False,
                              essai_comptes=False, essai_dossiers=False, essai_suppression=False, diagnostic=False)
    assert run(args) == 0
    assert "--depuis, --rapport sont ignorés" in capsys.readouterr().err


def test_gui_alone_says_nothing(monkeypatch, capsys):
    monkeypatch.setattr(gui, "run_gui", lambda **kw: None)
    args = argparse.Namespace(gui=True, host=None, port=None, user=None, insecure=False,
                              depuis=None, rapport=False, essai_ecriture=False,
                              essai_comptes=False, essai_dossiers=False, essai_suppression=False, diagnostic=False)
    run(args)
    assert capsys.readouterr().err == ""
