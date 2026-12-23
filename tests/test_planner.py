"""Tests du plan dry-run (logique pure, sans NAS ni interface)."""

from relaxnas.planner import build_plan, count_changes


def test_plan_reports_added_removed_and_changed():
    current = {"Photos": {"bob": "rw", "marie": "r"}}
    desired = {"Photos": {"bob": "r", "marie": "r", "leo": "rw"}}
    actions = build_plan(current, desired)

    assert len(actions) == 2
    kinds = {(a["user"], a["kind"]) for a in actions}
    assert ("bob", "modification") in kinds
    assert ("leo", "ajout") in kinds


def test_plan_removal_when_right_disappears():
    current = {"Photos": {"marie": "rw"}}
    desired = {"Photos": {"marie": ""}}
    actions = build_plan(current, desired)

    assert len(actions) == 1
    assert actions[0]["kind"] == "retrait"
    assert "aucun" in actions[0]["target"]


def test_plan_no_difference():
    current = {"Photos": {"bob": "rw"}, "homes": {}}
    desired = {"Photos": {"bob": "rw"}, "homes": {}}
    assert build_plan(current, desired) == []


def test_plan_handles_new_share_and_labels():
    current = {}
    desired = {"Sauvegardes": {"pierre": "r"}}
    actions = build_plan(current, desired)

    assert len(actions) == 1
    assert actions[0]["kind"] == "ajout"
    assert actions[0]["current"] == "aucun"
    assert actions[0]["target"] == "lecture seule"


def test_count_changes():
    actions = [
        {"kind": "ajout"},
        {"kind": "ajout"},
        {"kind": "retrait"},
    ]
    assert count_changes(actions) == {"ajout": 2, "retrait": 1, "modification": 0}


def test_plan_labels_refusal_and_custom():
    from relaxnas.planner import build_plan

    actions = build_plan({"D": {"eve": "deny"}}, {"D": {"eve": "r"}})
    assert actions[0]["label"] == "D : eve — pas d'accès → lecture seule"
