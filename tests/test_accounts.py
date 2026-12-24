"""Comptes (v0.4) : plan, garde-fous, application avec relecture, retour arrière."""

import json
import string

import pytest

from relaxnas.accounts import (Account, AccountChange, account_changes, accounts_from, check_new_group,
                               apply_account_changes, check_new_user, generate_password,
                               members_from, refusal, rollback_of, save_journal)
from relaxnas.dsm_client import DsmClient

SNAP = {
    "users": {"users": [{"name": "admin", "expired": "now"},
                        {"name": "Gerant", "description": "Admin", "email": "", "expired": "normal"},
                        {"name": "Alice", "description": "Compta", "email": "a@x.fr", "expired": "normal"}]},
    "group_members": {"administrators": ["Gerant"], "users": ["Gerant", "Alice"], "compta": []},
}


def test_reads_accounts_and_members():
    acc = accounts_from(SNAP)
    assert acc["admin"].enabled is False and acc["Alice"] == Account("Compta", "a@x.fr", True)
    assert members_from(SNAP)["administrators"] == {"Gerant"}


def test_plan_orders_and_labels():
    cur, mem = accounts_from(SNAP), members_from(SNAP)
    des = {n: Account(**a.__dict__) for n, a in cur.items()}
    des["Alice"].enabled = False
    des["Alice"].email = "alice@x.fr"
    des["marie"] = Account("Marie", "", True)
    wanted = {g: set(n) for g, n in mem.items()}
    wanted["compta"] |= {"Alice", "marie"}
    plan = account_changes(cur, des, mem, wanted, {"marie": "Solide-123!"})
    assert [c.action for c in plan] == ["create", "field", "join", "join", "enabled"]
    assert plan[0].label() == "Nouveau compte « marie » (activé)" and plan[0].password == "Solide-123!"
    assert "a@x.fr" in plan[1].label() and "alice@x.fr" in plan[1].label()
    assert plan[-1].label() == "Alice : activé → désactivé"
    assert "Solide" not in json.dumps([c.to_dict() for c in plan])


@pytest.mark.parametrize("change,reason", [
    (AccountChange("join", "Alice", "administrators", False, True), "groupe administrators"),
    (AccountChange("enabled", "moi", "", True, False), "compte utilisé par RelaxNAS"),
    (AccountChange("enabled", "Gerant", "", True, False), "administrateur"),
    (AccountChange("create", "x", "", None, Account()), "mot de passe manquant"),
])
def test_refusals(change, reason):
    assert reason in refusal(change, "moi", {"Gerant"})
    assert refusal(AccountChange("enabled", "Gerant", "", False, True), "moi", {"Gerant"}) == ""


def test_new_user_checks():
    assert check_new_user("", set(), "a", "a") == "Indique un nom."
    assert "sans espace" in check_new_user("Marie Dupont", set(), "a", "a")
    assert "existe déjà" in check_new_user("ALICE", {"Alice"}, "a", "a")
    assert "différents" in check_new_user("marie", set(), "a", "b")
    assert check_new_user("marie.d", set(), "Solide-123!", "Solide-123!") == ""


def test_generated_password_is_strong():
    for _ in range(50):
        pw = generate_password()
        assert len(pw) == 16
        assert any(c.isupper() for c in pw) and any(c.islower() for c in pw)
        assert any(c in string.digits for c in pw) and any(not c.isalnum() for c in pw)
        assert not set(pw) & set("O0lI1")


class Response:
    def __init__(self, payload):
        self.payload, self.status_code = payload, 200

    def json(self):
        return self.payload


class FakeNas(DsmClient):
    def __init__(self, weak=False):
        super().__init__("nas", scheme="https", verify=False, write_enabled=True)
        self.users = {u["name"]: dict(u) for u in SNAP["users"]["users"]}
        self.groups = {g: list(n) for g, n in SNAP["group_members"].items()}
        self.sent, self.weak = [], weak
        self._api_cache = {a: {"maxVersion": 1, "minVersion": 1, "path": "entry.cgi"} for a in (
            "SYNO.Core.User", "SYNO.Core.Group.Member")}

    def _send(self, api, method, version, params, transport, path=None):
        if method != "list":
            self.sent.append((api, method, dict(params)))
        data = None
        if api == "SYNO.Core.User":
            if method == "list":
                data = {"users": list(self.users.values())}
            elif method == "create":
                if self.weak:
                    return Response({"success": False, "error": {"code": 3121}})
                self.users[params["name"]] = {k: v for k, v in params.items() if k != "password"}
            else:
                self.users[params["name"]].update(params)
        else:
            if method == "list":
                data = {"users": [{"name": n} for n in self.groups[params["group"]]]}
            else:
                (self.groups[params["group"]].append if method == "add"
                 else self.groups[params["group"]].remove)(params["name"][0])
        if transport != "compound":
            return Response({"success": True, "data": data})
        return Response({"success": True, "data": {"result": [
            {"api": api, "method": method, "success": True, "data": data}]}})


def plan_for_marie():
    cur, mem = accounts_from(SNAP), members_from(SNAP)
    des = {n: Account(**a.__dict__) for n, a in cur.items()}
    des["marie"] = Account("Marie", "", True)
    des["Alice"].description = "Compta 2"
    wanted = {g: set(n) for g, n in mem.items()}
    wanted["compta"].add("marie")
    return account_changes(cur, des, mem, wanted, {"marie": "Solide-123!"})


def test_apply_reads_back_and_rollback_disables_instead_of_deleting(tmp_path):
    nas = FakeNas()
    changes = apply_account_changes(nas, plan_for_marie(), "Gerant", {"Gerant"})
    assert [c.status for c in changes] == ["appliqué"] * 3
    assert nas.users["marie"]["send_password"] is False and nas.groups["compta"] == ["marie"]
    assert all(c.password == "" for c in changes)  # oublié après envoi
    back = rollback_of(changes)
    assert [c.label() for c in back] == ["marie : quitte le groupe compta",
                                         "Alice : description « Compta 2 » → « Compta »",
                                         "marie : activé → désactivé"]
    apply_account_changes(nas, back, "Gerant", {"Gerant"})
    assert nas.users["marie"]["expired"] == "now" and "marie" in nas.users  # jamais supprimé
    assert not any(m == "delete" for _, m, _ in nas.sent)
    journal = save_journal(changes, "nas", "application", tmp_path).read_text(encoding="utf-8")
    assert "Solide" not in journal


def test_weak_password_stops_with_clear_message():
    nas = FakeNas(weak=True)
    changes = apply_account_changes(nas, plan_for_marie(), "Gerant", {"Gerant"})
    assert changes[0].status == "échec" and "Mot de passe refusé" in changes[0].error
    assert {c.status for c in changes[1:]} == {"non tenté"}


def test_guard_blocks_administrators_even_if_authorized():
    nas = FakeNas()
    change = AccountChange("join", "Alice", "administrators", False, True)
    apply_account_changes(nas, [change], "Gerant", {"Gerant"})
    assert change.status == "échec" and not nas.sent


def test_stops_if_account_changed_in_dsm_since_reading():
    nas = FakeNas()
    nas.users["Alice"]["description"] = "Changé dans DSM"
    change = AccountChange("field", "Alice", "description", "Compta", "Compta 2")
    apply_account_changes(nas, [change], "Gerant", {"Gerant"})
    assert change.status == "échec" and "changé dans DSM" in change.error
    assert nas.users["Alice"]["description"] == "Changé dans DSM" and not nas.sent


def test_create_stops_if_account_appeared_meanwhile():
    nas = FakeNas()
    plan = plan_for_marie()
    nas.users["marie"] = {"name": "marie", "expired": "normal"}  # créé dans DSM entre-temps
    apply_account_changes(nas, plan, "Gerant", {"Gerant"})
    assert plan[0].status == "échec" and "existe déjà" in plan[0].error
    assert not any(m == "create" for _, m, _ in nas.sent)


def group_nas():
    nas = FakeNas()
    nas._api_cache["SYNO.Core.Group"] = {"maxVersion": 1, "minVersion": 1, "path": "entry.cgi"}
    nas.group_desc = {"administrators": "System default admin group", "users": "System default group",
                      "compta": "Compta"}
    original = nas._send

    def send(api, method, version, params, transport, path=None):
        if api != "SYNO.Core.Group":
            if api == "SYNO.Core.Group.Member" and params.get("group") not in nas.groups:
                nas.groups[params["group"]] = []
            return original(api, method, version, params, transport, path)
        data = None
        if method == "list":
            data = {"groups": [{"name": g, "description": d} for g, d in nas.group_desc.items()]}
        else:
            nas.sent.append((api, method, dict(params)))
            nas.group_desc[params["name"]] = params["description"]
            nas.groups.setdefault(params["name"], [])
        if transport != "compound":
            return Response({"success": True, "data": data})
        return Response({"success": True, "data": {"result": [
            {"api": api, "method": method, "success": True, "data": data}]}})

    nas._send = send
    return nas


def test_new_group_with_members_and_rollback_keeps_it():
    groups = {"administrators": "", "users": "", "compta": "Compta"}
    wanted_g = dict(groups, famille="Toute la famille", compta="Comptabilité")
    cur, mem = accounts_from(SNAP), members_from(SNAP)
    wanted = {g: set(n) for g, n in mem.items()}
    wanted["famille"] = {"Alice"}
    plan = account_changes(cur, cur, mem, wanted, {}, groups, wanted_g)
    assert [c.label() for c in plan] == ["Nouveau groupe « famille » (Toute la famille)",
                                         "Groupe compta : description « Compta » → « Comptabilité »",
                                         "Alice : entre dans le groupe famille"]
    nas = group_nas()
    apply_account_changes(nas, plan, "Gerant", {"Gerant"})
    assert [c.status for c in plan] == ["appliqué"] * 3, [c.error for c in plan]
    assert nas.groups["famille"] == ["Alice"] and nas.group_desc["compta"] == "Comptabilité"
    back = rollback_of(plan)
    assert [c.label() for c in back] == ["Alice : quitte le groupe famille",
                                         "Groupe compta : description « Comptabilité » → « Compta »"]
    apply_account_changes(nas, back, "Gerant", {"Gerant"})
    assert "famille" in nas.group_desc and nas.groups["famille"] == []  # gardé, vidé


def test_system_groups_are_never_created_or_changed():
    for name in ("administrators", "users", "http"):
        assert "géré par DSM" in refusal(AccountChange("gcreate", "", name, None, ""), "x", set())
        assert "existe déjà" in check_new_group(name.upper(), set())
    assert check_new_group("famille", {"compta"}) == ""
    assert "sans espace" in check_new_group("ma famille", set())


def test_group_create_stops_if_it_appeared_meanwhile():
    nas = group_nas()
    nas.group_desc["famille"] = ""
    change = AccountChange("gcreate", "", "famille", None, "Toute la famille")
    apply_account_changes(nas, [change], "Gerant", {"Gerant"})
    assert change.status == "échec" and "existe déjà" in change.error


def test_dsm6_group_list_without_description():
    """DS411 (DSM 6.2.4) : la liste des groupes ne donne pas la description."""
    from relaxnas.accounts import groups_from

    nas = group_nas()
    real = nas._send

    def send(api, method, version, params, transport, path=None):
        response = real(api, method, version, params, transport, path)
        if api == "SYNO.Core.Group" and method == "list":
            data = response.payload["data"]
            for g in data.get("groups", []):
                g.pop("description", None)
        return response

    nas._send = send
    change = AccountChange("gcreate", "", "famille", None, "Toute la famille")
    apply_account_changes(nas, [change], "Gerant", {"Gerant"})
    assert change.status == "appliqué"  # existence relue, pas la description
    assert groups_from({"groups": {"groups": [{"name": "x"}]}}) == {"x": None}
    edit = AccountChange("gfield", "", "compta", None, "Autre")
    assert "illisible" in refusal(edit, "x", set())
    plan = account_changes({}, {}, {}, {}, {}, {"compta": None}, {"compta": None})
    assert plan == []


def test_dsm6_empty_descriptions_are_not_trusted():
    """DS411 : toutes les descriptions arrivent vides, même celle d'administrators."""
    from relaxnas.accounts import groups_from

    dsm6 = {"groups": {"groups": [{"name": n, "description": ""}
                                  for n in ("administrators", "http", "relaxfamille", "users")]}}
    assert set(groups_from(dsm6).values()) == {None}
    dsm7 = {"groups": {"groups": [{"name": "administrators", "description": "System default admin group"},
                                  {"name": "famille", "description": ""}]}}
    assert groups_from(dsm7) == {"administrators": "System default admin group", "famille": ""}
