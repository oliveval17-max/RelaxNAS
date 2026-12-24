"""Essai des comptes (v0.4) : garde-fou et déroulé, sur un NAS simulé (aucun réseau)."""

import json

import pytest

from relaxnas.dsm_client import (DsmClient, ReadOnlyViolation, check_read_only,
                                 is_allowed_account_write)
from relaxnas.essai_comptes import run_accounts_test

U, G = frozenset({"relaxessai"}), frozenset({"relaxgroupe"})


class Response:
    def __init__(self, payload):
        self.payload, self.status_code = payload, 200

    def json(self):
        return self.payload


class FakeNas(DsmClient):
    """Simule DSM : comptes, groupes et membres en mémoire."""

    def __init__(self, *, compound_fails=False, ignore_expired=False, no_member_api=False,
                 refuse_expired_on_create=False, weak_password=False):
        super().__init__("nas", scheme="https", verify=False)
        self.users = {"admin": {"name": "admin", "expired": "now"}}
        self.groups = {"administrators": [], "users": []}
        self.sent = []
        self.compound_fails, self.ignore_expired = compound_fails, ignore_expired
        self.no_member_api, self.refuse_expired_on_create = no_member_api, refuse_expired_on_create
        self.weak_password = weak_password
        self._api_cache = {api: {"maxVersion": 1, "minVersion": 1, "path": "entry.cgi"} for api in (
            "SYNO.Core.User", "SYNO.Core.Group", "SYNO.Core.Group.Member", "SYNO.Core.User.Group",
            "SYNO.DSM.Info")}

    def api_info(self, names):
        return self._api_cache

    def _answer(self, api, method, params, transport):
        if (api, method) == ("SYNO.DSM.Info", "getinfo"):
            return {"model": "DS411", "version_string": "DSM 6.2.4-25556"}
        if method in ("create", "set", "add", "remove"):
            self.sent.append((transport, api, method, dict(params)))
            if transport == "compound" and self.compound_fails:
                raise LookupError
        if api == "SYNO.Core.User":
            if method == "list":
                return {"users": list(self.users.values())}
            if method == "create":
                if "passwd_never_expire" not in params:  # comme le DS411 : code 3103 sans ces champs
                    raise LookupError
                if self.refuse_expired_on_create and "expired" in params:
                    raise LookupError
                self.users[params["name"]] = {"expired": "normal", **{
                    k: v for k, v in params.items() if k != "password"}}
                return None
            if method == "set":
                changes = {k: v for k, v in params.items()
                           if not (k == "expired" and self.ignore_expired)}
                self.users[params["name"]].update(changes)
                return None
        if api == "SYNO.Core.Group":
            if method == "list":
                return {"groups": [{"name": g} for g in self.groups]}
            if method == "create":
                self.groups[params["name"]] = []
                return None
        if api == "SYNO.Core.User.Group" and method == "join":
            loads = lambda v: json.loads(v) if isinstance(v, str) else v  # noqa: E731
            for g in loads(params["join_group"]):
                self.groups[g].append(params["name"])
            for g in loads(params["leave_group"]):
                self.groups[g].remove(params["name"])
            return {"task_id": "t1"}
        if api == "SYNO.Core.Group.Member":
            if method == "list":
                return {"users": [{"name": n} for n in self.groups[params["group"]]]}
            if self.no_member_api:
                raise LookupError
            names = params["name"]
            names = json.loads(names) if isinstance(names, str) else names
            members = self.groups[params["group"]]
            for n in names:
                if method == "add" and n not in members:
                    members.append(n)
                if method == "remove" and n in members:
                    members.remove(n)
            return None
        raise LookupError

    def _send(self, api, method, version, params, transport, path=None):
        if self.weak_password and (api, method) == ("SYNO.Core.User", "create"):
            self.sent.append((transport, api, method, dict(params)))
            return Response({"success": False, "error": {"code": 3121 if transport == "compound" else 3103}})
        try:
            data = self._answer(api, method, params, transport)
        except LookupError:
            return Response({"success": False, "error": {"code": 103}})
        if transport == "compound":
            return Response({"success": True, "data": {"result": [
                {"api": api, "method": method, "success": True, "data": data}]}})
        return Response({"success": True, "data": data})


@pytest.mark.parametrize("api,method,params", [
    ("SYNO.Core.User", "create", {"name": "admin", "password": "x"}),           # autre compte
    ("SYNO.Core.User", "set", {"name": "relaxessai", "new_name": "admin"}),    # champ non prévu
    ("SYNO.Core.User", "set", {"name": "relaxessai", "expired": "2030-01-01"}),
    ("SYNO.Core.User", "delete", {"name": "relaxessai"}),                      # jamais supprimer
    ("SYNO.Core.Group", "create", {"name": "administrators"}),
    ("SYNO.Core.Group", "delete", {"name": "relaxgroupe"}),
    ("SYNO.Core.Group.Member", "add", {"group": "administrators", "name": ["relaxessai"]}),
    ("SYNO.Core.Group.Member", "add", {"group": "relaxgroupe", "name": ["admin"]}),
    ("SYNO.Core.Group.Member", "add", {"group": "relaxgroupe", "name": "pas une liste"}),
])
def test_guard_refuses_anything_else(api, method, params):
    assert not is_allowed_account_write(api, method, params, U, G)
    with pytest.raises(ReadOnlyViolation):
        check_read_only(api, method, params, allow_write=True, users=U, groups=G)


def test_guard_allows_only_the_test_account_and_group():
    assert is_allowed_account_write("SYNO.Core.User", "create",
                                    {"name": "relaxessai", "password": "x", "expired": "now"}, U, G)
    assert is_allowed_account_write("SYNO.Core.Group.Member", "remove",
                                    {"group": "relaxgroupe", "name": '["relaxessai"]'}, U, G)
    # sans autorisation explicite du client : refusé
    with pytest.raises(ReadOnlyViolation):
        check_read_only("SYNO.Core.User", "create", {"name": "relaxessai"}, allow_write=True)
    nas = FakeNas()
    with pytest.raises(ReadOnlyViolation):  # client normal : lecture seule
        nas.call("SYNO.Core.User", "create", version=1, params={"name": "relaxessai"})


def test_full_run_creates_modifies_and_leaves_disabled():
    nas = FakeNas()
    result = run_accounts_test(nas, "Secret-123", say=lambda _: None)
    assert result.stopped == "" and all(s.ok for s in result.steps), [s.line() for s in result.steps]
    assert len(result.steps) == 7 and result.left_disabled is True
    user = nas.users["relaxessai"]
    assert user["expired"] == "now" and user["email"] == "essai@example.com"
    assert nas.groups["relaxgroupe"] == []
    assert {name for name in nas.users} == {"admin", "relaxessai"}  # rien d'autre touché
    assert "Secret-123" not in json.dumps(result.to_dict())  # mot de passe jamais dans le compte rendu
    create = next(p for t, a, m, p in nas.sent if m == "create" and a == "SYNO.Core.User")
    assert create["expired"] == "now"  # désactivé dès la création


def test_falls_back_to_direct_request_with_json_lists():
    nas = FakeNas(compound_fails=True)
    result = run_accounts_test(nas, "pw", say=lambda _: None)
    assert all(s.ok and s.transport == "post" for s in result.steps)
    add = next(p for t, a, m, p in nas.sent if m == "add" and t == "post")
    assert add["name"] == '["relaxessai"]'
    assert any("code 103" in e for e in result.steps[0].errors)


def test_reports_when_nas_ignores_disabling():
    nas = FakeNas(ignore_expired=True)
    nas.users["relaxessai"] = {"name": "relaxessai", "expired": "normal"}  # essai précédent, actif
    result = run_accounts_test(nas, "pw", say=lambda _: None)
    assert result.steps[0].ok is False or "déjà présent" in result.steps[0].note
    assert not all(s.ok for s in result.steps)
    assert result.left_disabled is False


def test_falls_back_to_user_group_join():
    nas = FakeNas(no_member_api=True)
    result = run_accounts_test(nas, "pw", say=lambda _: None)
    assert all(s.ok for s in result.steps), [s.line() for s in result.steps]
    assert result.steps[3].variant == "groupes-du-compte"
    assert result.left_disabled is True


def test_never_creates_an_active_account():
    nas = FakeNas(refuse_expired_on_create=True)  # un NAS qui refuserait « expired »
    result = run_accounts_test(nas, "pw", say=lambda _: None)
    assert "relaxessai" not in nas.users and result.stopped
    creates = [p for t, a, m, p in nas.sent if m == "create" and a == "SYNO.Core.User"]
    assert creates and all(p.get("expired") == "now" for p in creates)


def test_post_sends_booleans_as_lowercase_text():
    nas = FakeNas(compound_fails=True)
    run_accounts_test(nas, "pw", say=lambda _: None)
    create = next(p for t, a, m, p in nas.sent if m == "create" and t == "post" and a == "SYNO.Core.User")
    assert create["send_password"] == "false" and create["passwd_never_expire"] == "true"


@pytest.mark.parametrize("params", [
    {"name": "relaxessai", "password": "x", "send_password": True},
    {"name": "relaxessai", "password": "x", "notify_by_email": "true"},
])
def test_guard_never_sends_mail(params):
    assert not is_allowed_account_write("SYNO.Core.User", "create", params, U, G)


def test_guard_user_group_join():
    ok = {"name": "relaxessai", "join_group": '["relaxgroupe"]', "leave_group": "[]"}
    assert is_allowed_account_write("SYNO.Core.User.Group", "join", ok, U, G)
    for bad in ({**ok, "join_group": '["administrators"]'}, {**ok, "name": "admin"},
                {**ok, "join_group": "[]"}):
        assert not is_allowed_account_write("SYNO.Core.User.Group", "join", bad, U, G)


def test_weak_password_stops_at_once_with_a_clear_message():
    nas = FakeNas(weak_password=True)
    lines = []
    result = run_accounts_test(nas, "1234", say=lines.append)
    assert len([x for x in nas.sent if x[2] == "create"]) == 1  # pas d'autres formes inutiles
    assert "Mot de passe refusé" in lines[-1] and "code 3121" in lines[-1]
    assert result.stopped == "Relance l'essai avec un mot de passe plus solide."
    assert "relaxessai" not in nas.users


def test_friendly_error_for_user_codes_only():
    from relaxnas.errors import friendly_error
    assert friendly_error(3121, "SYNO.Core.User").startswith("Mot de passe refusé")
    assert friendly_error(3121, "SYNO.Core.Share") == "Erreur DSM (code 3121)"
