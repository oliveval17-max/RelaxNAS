"""Application des droits cochés : déroulé, arrêt, retour arrière (NAS simulé)."""

import json

import pytest

from relaxnas.apply import (Change, apply_changes, changes_from, refusal, rollback_of,
                            save_journal)
from relaxnas.dsm_client import DsmClient, ReadOnlyViolation
from tests.test_essai import Response


class Nas(DsmClient):
    def __init__(self, rights, ignore=(), fail=()):
        super().__init__("nas", verify=False, write_enabled=True)
        self.rights = dict(rights)  # {(dossier, cible, nom): droit}
        self.ignore, self.fail, self.sent = set(ignore), set(fail), []
        self._api_cache = {"SYNO.Core.Share.Permission": {"maxVersion": 1, "minVersion": 1}}

    def _send(self, api, method, version, params, transport, path=None):
        share, target = params["name"], params["user_group_type"]
        if method == "set":
            entry = params["permissions"][0]
            key = (share, target, entry["name"])
            self.sent.append(key)
            if key in self.fail:
                return Response({"success": False, "error": {"code": 105}})
            if key not in self.ignore:
                self.rights[key] = ("rw" if entry["is_writable"] else "r" if entry["is_readonly"]
                                    else "deny" if entry["is_deny"] else "")
            data = None
        else:
            items = [{"name": n, "is_writable": r == "rw", "is_readonly": r == "r",
                      "is_deny": r == "deny", "is_custom": r == "custom"}
                     for (s, t, n), r in self.rights.items() if (s, t) == (share, target)]
            data = {"items": items, "total": len(items)}
        return Response({"success": True, "data": {"result": [
            {"api": api, "method": method, "success": True, "data": data}]}})


def test_changes_from_matrices_include_groups():
    current = {"users": {"RelaxTest": {"relaxtest": ""}}, "groups": {"RelaxTest": {"users": "r"}}}
    desired = {"users": {"RelaxTest": {"relaxtest": "rw"}}, "groups": {"RelaxTest": {"users": ""}}}
    changes = changes_from(current, desired)
    assert [(c.kind, c.name, c.before, c.after) for c in changes] == [
        ("users", "relaxtest", "", "rw"), ("groups", "users", "r", "")]
    assert changes[1].label() == "RelaxTest : groupe users — lecture seule → aucun"


def test_refusals():
    assert refusal(Change("Photos", "users", "a", "", "rw")) == "dossier non autorisé"
    assert refusal(Change("Photos", "users", "a", "", "rw"), {"Photos"}) == ""
    assert "personnalisé" in refusal(Change("RelaxTest", "users", "a", "custom", "rw"))
    assert refusal(Change("RelaxTest", "users", "a", "deny", "r")) == ""


def test_apply_and_rollback():
    nas = Nas({("RelaxTest", "local_user", "relaxtest"): "", ("RelaxTest", "local_group", "users"): "r"})
    changes = [Change("RelaxTest", "users", "relaxtest", "", "rw"),
               Change("RelaxTest", "groups", "users", "r", "")]
    lines = []
    apply_changes(nas, changes, lines.append)
    assert [c.status for c in changes] == ["appliqué", "appliqué"]
    assert nas.rights[("RelaxTest", "local_user", "relaxtest")] == "rw"
    assert lines[0].startswith("✓ RelaxTest : relaxtest")

    back = apply_changes(nas, rollback_of(changes))
    assert [c.status for c in back] == ["appliqué", "appliqué"]
    assert nas.rights == {("RelaxTest", "local_user", "relaxtest"): "",
                          ("RelaxTest", "local_group", "users"): "r"}


def test_stops_at_first_problem():
    nas = Nas({}, ignore={("RelaxTest", "local_user", "a")})
    changes = [Change("RelaxTest", "users", "a", "", "rw"), Change("RelaxTest", "users", "b", "", "r")]
    apply_changes(nas, changes)
    assert [c.status for c in changes] == ["différent", "non tenté"]
    assert nas.sent == [("RelaxTest", "local_user", "a")]
    assert rollback_of(changes)[0].after == ""  # le retour arrière couvre aussi l'écart


def test_refused_change_sends_nothing():
    nas = Nas({})
    changes = [Change("Photos", "users", "a", "", "rw"), Change("RelaxTest", "users", "b", "", "r")]
    apply_changes(nas, changes)
    assert [c.status for c in changes] == ["échec", "non tenté"] and nas.sent == []


def test_nas_error_is_reported():
    nas = Nas({}, fail={("RelaxTest", "local_user", "a")})
    changes = [Change("RelaxTest", "users", "a", "", "rw")]
    apply_changes(nas, changes)
    assert changes[0].status == "échec" and changes[0].error


def test_guard_still_applies_without_write_mode():
    nas = Nas({})
    nas.write_enabled = False
    changes = [Change("RelaxTest", "users", "a", "", "rw")]
    apply_changes(nas, changes)
    assert changes[0].status == "échec" and "lecture seule" in changes[0].error and nas.sent == []


def test_journal(tmp_path):
    path = save_journal([Change("RelaxTest", "users", "a", "", "rw", status="appliqué")],
                        "DS415+", "application", tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["action"] == "application" and data["changes"][0]["status"] == "appliqué"


def test_additions_are_applied_before_removals():
    current = {"users": {"C": {}}, "groups": {"C": {"users": "r"}}}
    desired = {"users": {"C": {"b": "r", "a": ""}}, "groups": {"C": {"users": ""}}}
    order = [(c.kind, c.name) for c in changes_from(current, desired)]
    assert order == [("users", "b"), ("groups", "users")]


def test_stops_if_changed_in_dsm_since_reading():
    """Point soulevé par Mistral : ne jamais écraser un droit changé dans DSM entre-temps."""
    nas = Nas({("RelaxTest", "local_user", "a"): ""})
    changes = [Change("RelaxTest", "users", "a", "", "rw")]
    apply_changes(nas, changes)
    nas.rights[("RelaxTest", "local_user", "a")] = "r"  # quelqu'un change le droit dans DSM
    back = apply_changes(nas, rollback_of(changes))
    assert back[0].status == "échec" and "changé dans DSM" in back[0].error
    assert "lecture seule" in back[0].error
    assert nas.rights[("RelaxTest", "local_user", "a")] == "r"  # rien écrasé
    assert nas.sent == [("RelaxTest", "local_user", "a")]  # aucun envoi pour le retour arrière


def test_group_handoffs_summary():
    from relaxnas.apply import group_handoffs

    changes = [Change("RelaxTest", "users", "bob", "", "r"), Change("RelaxTest", "users", "eve", "", "rw"),
               Change("RelaxTest", "groups", "users", "r", ""), Change("Photos", "users", "x", "r", "")]
    assert group_handoffs(changes) == [
        "RelaxTest : le groupe users ne donne plus accès ; droit personnel pour bob, eve."]


@pytest.mark.parametrize("group", ["administrators", "http", "Administrators"])
def test_system_groups_rights_are_never_changed(group):
    from relaxnas.dsm_client import PERMISSION_API, WRITE_FLAGS, is_allowed_write

    nas = Nas({("RelaxTest", "local_group", group): "rw"})
    change = Change("RelaxTest", "groups", group, "rw", "")
    apply_changes(nas, [change])
    assert change.status == "échec" and "à régler dans DSM" in change.error and nas.sent == []
    # Dernière barrière : le client refuse aussi, même appelé directement, en liste ou en texte.
    for transport in ("compound", "post"):
        with pytest.raises(ReadOnlyViolation):
            nas.set_share_right("RelaxTest", "local_group", group, "", 1, transport)
    assert nas.sent == []
    entry = [{"name": "famille", **WRITE_FLAGS[""]}]
    assert is_allowed_write(PERMISSION_API, "set", {"name": "RelaxTest", "user_group_type": "local_group",
                                                    "permissions": entry})
