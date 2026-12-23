"""Essai d'écriture : garde-fou et déroulé, sur un NAS simulé (aucun réseau)."""

import json

import pytest

from relaxnas.dsm_client import DsmClient, DsmError, ReadOnlyViolation, check_read_only
from relaxnas.essai import run_test


class Response:
    def __init__(self, payload):
        self.payload, self.status_code = payload, 200

    def json(self):
        return self.payload


class FakeNas(DsmClient):
    """Simule DSM : un dossier RelaxTest, un compte relaxtest, des droits en mémoire."""

    def __init__(self, right="", *, compound_set_fails=False, ignore_writes=False, has_setup=True):
        super().__init__("nas", scheme="https", verify=False)
        self.groups = {}
        self.right, self.sent = right, []
        self.compound_set_fails, self.ignore_writes, self.has_setup = (
            compound_set_fails, ignore_writes, has_setup)
        self._api_cache = {api: {"maxVersion": 1, "minVersion": 1, "path": "entry.cgi"} for api in (
            "SYNO.Core.Share.Permission", "SYNO.Core.Share", "SYNO.Core.User", "SYNO.DSM.Info")}

    def api_info(self, names):
        return self._api_cache

    def _answer(self, api, method, params, transport):
        if (api, method) == ("SYNO.DSM.Info", "getinfo"):
            return {"model": "DS415+", "version_string": "DSM 7.1.1-42962"}
        if (api, method) == ("SYNO.Core.Share", "list"):
            return {"shares": [{"name": "RelaxTest" if self.has_setup else "Autre"}]}
        if (api, method) == ("SYNO.Core.User", "list"):
            return {"users": [{"name": "relaxtest"}, {"name": "admin"}]}
        if (api, method) == ("SYNO.Core.Share.Permission", "list"):
            flags = {"is_writable": self.right == "rw", "is_readonly": self.right == "r",
                     "is_deny": self.right == "deny", "is_custom": self.right == "custom"}
            items = [] if params.get("user_group_type") == "local_group" else [dict(name="relaxtest", **flags)]
            return {"items": items, "total": len(items)}
        if (api, method) == ("SYNO.Core.Share.Permission", "set"):
            if transport == "compound" and self.compound_set_fails:
                raise LookupError
            entries = params["permissions"]
            entries = json.loads(entries) if isinstance(entries, str) else entries
            self.sent.append((transport, entries[0]))
            if not self.ignore_writes:
                e = entries[0]
                self.right = ("rw" if e["is_writable"] else "r" if e["is_readonly"]
                              else "deny" if e["is_deny"] else "")
            return None
        raise LookupError

    def _send(self, api, method, version, params, transport, path=None):
        try:
            data = self._answer(api, method, params, transport)
        except LookupError:
            return Response({"success": False, "error": {"code": 103}})
        if transport == "compound":
            return Response({"success": True, "data": {"result": [
                {"api": api, "method": method, "success": True, "data": data}]}})
        return Response({"success": True, "data": data})


def entry(**flags):
    base = {"name": "relaxtest", "is_readonly": False, "is_writable": True, "is_deny": False,
            "is_custom": False}
    return [dict(base, **flags)]


@pytest.mark.parametrize("params", [
    {"name": "Photos", "user_group_type": "local_user", "permissions": entry()},
    {"name": "RelaxTest", "user_group_type": "domain_user", "permissions": entry()},
    {"name": "RelaxTest", "user_group_type": "local_user", "permissions": entry(name="")},
    {"name": "RelaxTest", "user_group_type": "local_user", "permissions": entry(is_custom=True)},
    {"name": "RelaxTest", "user_group_type": "local_user", "permissions": entry(is_readonly=True)},
    {"name": "RelaxTest", "user_group_type": "local_user", "permissions": entry() + entry()},
    {"name": "RelaxTest", "user_group_type": "local_user", "permissions": "pas du json"},
])
def test_guard_refuses_every_other_write(params):
    with pytest.raises(ReadOnlyViolation):
        check_read_only("SYNO.Core.Share.Permission", "set", params, allow_write=True)


def test_guard_refuses_other_write_apis():
    params = {"name": "RelaxTest", "user_group_type": "local_user", "permissions": entry()}
    for api, method in (("SYNO.Core.Share", "set"), ("SYNO.Core.User", "set"),
                        ("SYNO.Core.Share.Permission", "delete")):
        with pytest.raises(ReadOnlyViolation):
            check_read_only(api, method, params, allow_write=True)


def test_guard_allows_simple_rights_on_test_share_only_in_write_mode():
    for params in (
        {"name": "RelaxTest", "user_group_type": "local_user", "permissions": entry()},
        {"name": "RelaxTest", "user_group_type": "local_group", "permissions": entry(name="users")},
        {"name": "RelaxTest", "user_group_type": "local_user",
         "permissions": json.dumps(entry(is_writable=False, is_deny=True))},
    ):
        check_read_only("SYNO.Core.Share.Permission", "set", params, allow_write=True)
        with pytest.raises(ReadOnlyViolation):  # mode lecture seule par défaut
            check_read_only("SYNO.Core.Share.Permission", "set", params)


def test_default_client_never_writes():
    nas = FakeNas()
    nas.write_enabled = False
    with pytest.raises(ReadOnlyViolation):
        nas.set_share_right("RelaxTest", "local_user", "relaxtest", "rw", 1)
    assert nas.sent == []


def test_full_run_restores_starting_right():
    nas = FakeNas(right="")
    result = run_test(nas, say=lambda _: None)
    assert [s.wanted for s in result.steps] == ["rw", "r", "deny", ""]
    assert all(s.ok for s in result.steps) and result.restored and not result.stopped
    assert nas.right == "" and {t for t, _ in nas.sent} == {"compound"}
    assert result.dsm == "DS415+ · DSM 7.1.1-42962"


def test_falls_back_to_direct_request_and_keeps_it():
    nas = FakeNas(right="r", compound_set_fails=True)
    result = run_test(nas, say=lambda _: None)
    assert all(s.ok and s.transport == "post" for s in result.steps)
    assert nas.right == "r" and result.restored


def test_stops_when_nas_does_not_apply_the_change():
    nas = FakeNas(right="", ignore_writes=True)
    lines = []
    result = run_test(nas, say=lines.append)
    assert len(result.steps) == 1 and not result.steps[0].ok
    assert "DIFFÉRENT" in lines[-1] and result.stopped and result.restored


def test_never_touches_custom_rights():
    nas = FakeNas(right="custom")
    result = run_test(nas, say=lambda _: None)
    assert nas.sent == [] and "personnalisés" in result.stopped and result.steps == []


def test_explains_missing_test_share():
    nas = FakeNas(has_setup=False)
    result = run_test(nas, say=lambda _: None)
    assert nas.sent == [] and "RelaxTest" in result.stopped


def test_cli_needs_explicit_oui(monkeypatch, tmp_path, capsys):
    from relaxnas.cli import run_write_test

    nas = FakeNas()
    monkeypatch.setattr("builtins.input", lambda _: "oui ?")
    assert run_write_test(nas, tmp_path) == 0
    assert nas.sent == [] and "annulé" in capsys.readouterr().out

    monkeypatch.setattr("builtins.input", lambda _: "OUI")
    assert run_write_test(nas, tmp_path) == 0
    report = json.loads(next(tmp_path.glob("relaxnas_essai_ecriture_*.json")).read_text(encoding="utf-8"))
    assert report["restored"] and all(step["ok"] for step in report["steps"])


def test_client_writes_only_on_authorized_shares():
    nas = FakeNas()
    nas.write_enabled = True
    with pytest.raises(ReadOnlyViolation):
        nas.set_share_right("Photos", "local_user", "relaxtest", "rw", 1)
    nas.writable_shares = frozenset({"Photos"})
    nas.set_share_right("Photos", "local_user", "relaxtest", "rw", 1)  # autorisé : envoyé
    with pytest.raises(ReadOnlyViolation):
        nas.set_share_right("RelaxTest", "local_user", "relaxtest", "rw", 1)
