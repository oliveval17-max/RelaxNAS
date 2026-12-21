"""Rapport PDF : contenu, cas limites et enregistrement. Données fictives."""

import copy
import json
from datetime import datetime, timezone

import pytest

pytest.importorskip("fpdf")

from relaxnas import report
from tests.test_audit import BASE


@pytest.fixture
def texts(monkeypatch):
    """Tous les textes écrits dans le rapport."""
    seen = []
    original = report._Report.text_line

    def spy(self, text, *args, **kw):
        seen.append(text)
        return original(self, text, *args, **kw)

    monkeypatch.setattr(report._Report, "text_line", spy)
    return seen


def nas():
    snap = copy.deepcopy(BASE)
    snap["shares"] = {"shares": [{"name": "Photos", "vol_path": "/volume1", "enable_recycle_bin": True},
                                 {"name": "Musique"}]}
    snap["share_rights"] = {"Photos": {"alice": "rw", "bob": "r", "admin": "", "eve": "deny", "zoe": "custom"}}
    snap["share_group_rights"] = {"Photos": {"users": "r"}}
    snap["groups"] = {"groups": [{"name": "users"}]}
    return snap


def test_report_contents(texts):
    snap = nas()
    snap["terminal"]["enable_telnet"] = True
    assert report.build_report(snap).startswith(b"%PDF-")
    everything = "\n".join(texts)
    assert texts.count("Accès Telnet") == 2  # « À faire », puis le détail
    assert "→ Fermer Telnet." in everything
    assert "admin (désactivé)" in everything
    assert "Lecture et écriture, utilisateurs : alice" in everything
    assert "Lecture seule, groupes : users" in everything
    assert "Pas d'accès, utilisateurs : eve" in everything
    assert "Personnalisé, utilisateurs : zoe" in everything
    assert "Droits des utilisateurs : non lus" in everything  # « Musique » : jamais « aucun droit »


def test_every_finding_is_in_the_report(texts):
    from relaxnas.audit import run_audit

    report.build_report(BASE)
    assert {f.title for f in run_audit(BASE)} <= set(texts)
    assert "Rien à corriger parmi les points vérifiés." in texts


def test_empty_snapshot_does_not_crash(texts):
    report.build_report({})
    assert "non lus" in texts


def test_long_lists_and_unusual_names():
    snap = nas()
    snap["users"]["users"] = [{"name": f"prénom.nom-{i}", "expired": "normal"} for i in range(600)]
    snap["shares"]["shares"] = [{"name": "D" * 120}, {"name": "été & <b>été</b> 日本"}]
    assert report.build_report(snap).startswith(b"%PDF-")


def test_unread_service_is_never_shown_as_disabled():
    assert report.service_state("ftp", None) == "non vérifié"
    assert report.service_state("ftp", {"autre": 1}) == "non vérifié"
    assert report.service_state("ftp", {"enable_ftp": False, "enable_ftps": True}) == "activé"
    assert report.service_state("ftp", {"enable_ftp": False}) == "désactivé"


def test_date_and_filename():
    read = "2026-12-19T17:30:00+00:00"
    snap = {"dsm_info": {"hostname": "mon/nas é"}, "meta": {"exported_at": read}}
    local = datetime.fromisoformat(read).astimezone().strftime("%Y%m%d_%H%M%S")
    assert report.report_filename(snap) == f"relaxnas_rapport_mon-nas-é_{local}.pdf"
    # la date de lecture passe avant celle de l'enregistrement de la copie
    snap["meta"]["collected_at"] = "2026-12-18T10:00:00+00:00"
    assert report.report_date(snap).astimezone(timezone.utc).day == 18
    assert report.report_filename({"meta": {"host": "[fe80::1]"}}).startswith("relaxnas_rapport_fe80-1_")


def test_cli_report_from_saved_copy(tmp_path, capsys):
    from relaxnas.cli import parse_args, run

    source = tmp_path / "copie.json"
    source.write_text(json.dumps(nas()), encoding="utf-8")
    assert run(parse_args(["--depuis", str(source), "--rapport", "-o", str(tmp_path / "sortie")])) == 0
    files = list((tmp_path / "sortie").glob("relaxnas_rapport_*.pdf"))
    assert len(files) == 1 and files[0].read_bytes().startswith(b"%PDF-")
    assert "Rapport PDF enregistré" in capsys.readouterr().out
