"""Points « vérifiés par moi »."""

import copy
import json

import pytest

from relaxnas import verified
from relaxnas.audit import run_audit
from tests.test_audit import BASE


def ipv6_snapshot():
    snap = copy.deepcopy(BASE)
    snap["dsm_info"].update(hostname="NAS-ESSAI", model="DS411")
    snap["terminal"]["enable_telnet"] = True  # un point risqué
    snap["security"]["firewall"]["enable_firewall"] = False  # un point à améliorer
    return snap


def warn_finding(snap):
    return next(f for f in run_audit(snap) if f.status == "warn")


def test_mark_apply_and_unmark(relaxnas_home):
    snap = ipv6_snapshot()
    target = warn_finding(snap)
    verified.mark(snap, target)
    result = {f.id: f for f in verified.apply(snap, run_audit(snap))}
    assert result[target.id].status == "verified" and result[target.id].verified_on
    stored = json.loads((relaxnas_home / "verifications.json").read_text(encoding="utf-8"))
    assert "NAS-ESSAI|DS411|" in stored
    verified.unmark(snap, target.id)
    assert {f.id: f for f in verified.apply(snap, run_audit(snap))}[target.id].status == "warn"


def test_changed_situation_cancels_the_mark():
    snap = ipv6_snapshot()
    target = warn_finding(snap)
    verified.mark(snap, target)
    changed = [f if f.id != target.id else type(f)(**{**f.to_dict(), "detail": "autre constat"})
               for f in run_audit(snap)]
    assert next(f for f in verified.apply(snap, changed) if f.id == target.id).status == "warn"


def test_other_nas_is_not_affected():
    snap = ipv6_snapshot()
    verified.mark(snap, warn_finding(snap))
    other = copy.deepcopy(snap)
    other["dsm_info"]["hostname"] = "AUTRE"
    assert all(f.status != "verified" for f in verified.apply(other, run_audit(other)))


def test_risk_cannot_be_marked():
    snap = ipv6_snapshot()
    risk = next(f for f in run_audit(snap) if f.status == "risk")
    with pytest.raises(ValueError):
        verified.mark(snap, risk)


def test_report_and_text_show_verified():
    from relaxnas.audit import format_report
    from relaxnas.textes import resume_bilan

    snap = ipv6_snapshot()
    verified.mark(snap, warn_finding(snap))
    findings = verified.apply(snap, run_audit(snap))
    assert "VÉRIFIÉ PAR TOI LE" in format_report(snap, findings)
    from relaxnas.audit import count_by_status
    assert "1 point vérifié par toi" in resume_bilan(count_by_status(findings))


def test_verified_point_shows_date_instead_of_advice():
    from relaxnas.audit import format_report

    snap = ipv6_snapshot()
    target = warn_finding(snap)
    verified.mark(snap, target)
    text = format_report(snap, verified.apply(snap, run_audit(snap)))
    block = text[text.index(target.title):].split("\n[", 1)[0]
    assert "VÉRIFIÉ PAR TOI LE" in text and target.advice not in block
