"""Essai des suppressions sans risque (option B), sur un NAS simulé."""

import json

import pytest

from relaxnas.dsm_client import DsmClient, ReadOnlyViolation, check_read_only, is_allowed_delete
from relaxnas.essai_suppression import run_deletion_test

D = {"shares": frozenset({"RelaxEssai"}), "users": frozenset({"relaxessai"}),
     "groups": frozenset({"relaxgroupe"})}


class Response:
    def __init__(self, payload):
        self.payload, self.status_code = payload, 200

    def json(self):
        return self.payload


class FakeNas(DsmClient):
    def __init__(self, files=(), accept=("compound", "post"), members=()):
        super().__init__("nas", scheme="https", verify=False)
        self.shares = {"Photos": {"name": "Photos", "vol_path": "/volume1"}}
        self.users = {"admin": {"name": "admin"}}
        self.groups = {"administrators": [], "users": []}
        self.files, self.accept, self.extra_members = list(files), accept, list(members)
        self.sent = []
        self._api_cache = {a: {"maxVersion": 1, "minVersion": 1, "path": "entry.cgi"} for a in (
            "SYNO.Core.Share", "SYNO.Core.User", "SYNO.Core.Group", "SYNO.Core.Group.Member",
            "SYNO.FileStation.List", "SYNO.DSM.Info")}

    def api_info(self, names):
        return self._api_cache

    def _send(self, api, method, version, params, transport, path=None):
        data = None
        if api == "SYNO.DSM.Info":
            data = {"model": "DS411", "version_string": "DSM 6.2.4"}
        elif api == "SYNO.FileStation.List":
            data = {"files": [{"name": n} for n in ["#recycle", *self.files]]}
        elif method == "list":
            if api == "SYNO.Core.Share":
                data = {"shares": list(self.shares.values())}
            elif api == "SYNO.Core.User":
                data = {"users": list(self.users.values())}
            elif api == "SYNO.Core.Group":
                data = {"groups": [{"name": g} for g in self.groups]}
            else:
                data = {"users": [{"name": n} for n in self.groups.get(params["group"], [])]}
        else:
            self.sent.append((transport, api, method, dict(params)))
            if transport not in self.accept:
                return Response({"success": False, "error": {"code": 3300}})
            if method == "delete":
                names = params["name"]
                names = json.loads(names) if isinstance(names, str) and names.startswith("[") else names
                names = [names] if isinstance(names, str) else names
                store = {"SYNO.Core.Share": self.shares, "SYNO.Core.User": self.users,
                         "SYNO.Core.Group": self.groups}[api]
                for n in names:
                    store.pop(n, None)
            elif api == "SYNO.Core.Share":
                info = params["shareinfo"]
                info = json.loads(info) if isinstance(info, str) else info
                self.shares[info["name"]] = info
            elif api == "SYNO.Core.User":
                self.users[params["name"]] = {"name": params["name"], "expired": params.get("expired")}
            elif api == "SYNO.Core.Group":
                self.groups[params["name"]] = list(self.extra_members)
        if transport == "compound":
            return Response({"success": True, "data": {"result": [
                {"api": api, "method": method, "success": True, "data": data}]}})
        return Response({"success": True, "data": data})


def test_full_run_deletes_only_test_items():
    nas = FakeNas()
    result = run_deletion_test(nas, "pw", say=lambda _: None, pause=0)
    assert all(s.ok for s in result.steps), [s.line() for s in result.steps]
    assert len(result.steps) == 7
    assert set(nas.shares) == {"Photos"} and set(nas.users) == {"admin"}
    assert set(nas.groups) == {"administrators", "users"}
    deleted = [(a, p) for t, a, m, p in nas.sent if m == "delete"]
    assert [p["name"] for _, p in deleted] == [["RelaxEssai"], ["relaxessai"], ["relaxgroupe"]]
    assert nas.deletable == {}  # autorisation retirée après chaque suppression


def test_folder_with_a_file_is_never_deleted():
    nas = FakeNas(files=["photo.jpg"])
    result = run_deletion_test(nas, "pw", say=lambda _: None, pause=0)
    assert "RelaxEssai" in nas.shares
    assert "photo.jpg" in result.steps[1].note and not result.steps[1].ok and result.steps[1].protected
    assert result.steps[1].line().startswith("[PROTÉGÉ]") and "dossier gardé" in result.steps[1].line()
    assert not any(a == "SYNO.Core.Share" and m == "delete" for _, a, m, _ in nas.sent)


def test_group_with_members_is_never_deleted():
    nas = FakeNas(members=["Alice"])
    result = run_deletion_test(nas, "pw", say=lambda _: None, pause=0)
    assert "relaxgroupe" in nas.groups and "groupe gardé" in result.steps[-1].note
    assert result.steps[-1].protected


def test_falls_back_to_direct_request():
    nas = FakeNas(accept=("post",))
    result = run_deletion_test(nas, "pw", say=lambda _: None, pause=0)
    assert result.steps[2].variant == "direct" and result.steps[2].ok


@pytest.mark.parametrize("api,params", [
    ("SYNO.Core.Share", {"name": ["Photos"]}),                   # autre dossier
    ("SYNO.Core.Share", {"name": ["RelaxEssai", "Photos"]}),     # deux à la fois
    ("SYNO.Core.Share", {"name": "homes"}),
    ("SYNO.Core.User", {"name": ["admin"]}),
    ("SYNO.Core.Group", {"name": ["administrators"]}),
    ("SYNO.Core.Group", {"name": ["users"]}),
    ("SYNO.Core.Share", {"name": ["RelaxEssai"], "force": True}),
    ("SYNO.Core.Share", {"name": []}),
    ("SYNO.Core.Share", {"name": 3}),
    ("SYNO.Core.Volume", {"name": ["RelaxEssai"]}),
])
def test_delete_guard_traps(api, params):
    assert not is_allowed_delete(api, "delete", params, D)
    with pytest.raises(ReadOnlyViolation):
        check_read_only(api, "delete", params, allow_write=True, deletable=D)


def test_delete_guard_needs_explicit_permission():
    ok = {"name": ["RelaxEssai"]}
    assert is_allowed_delete("SYNO.Core.Share", "delete", ok, D)
    assert is_allowed_delete("SYNO.Core.Share", "delete", {"name": '["RelaxEssai"]'}, D)
    assert is_allowed_delete("SYNO.Core.Share", "delete", {"name": "RelaxEssai"}, D)
    assert not is_allowed_delete("SYNO.Core.Share", "delete", ok, {})
    with pytest.raises(ReadOnlyViolation):  # client sans autorisation de suppression
        DsmClient("nas", write_enabled=True).call("SYNO.Core.Share", "delete", version=1, params=ok)
