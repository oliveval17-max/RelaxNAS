"""Essai des suppressions sans risque (option B), sur un NAS simulé."""

import json

import pytest

from relaxnas.dsm_client import DsmClient, ReadOnlyViolation, check_read_only, is_allowed_delete
from relaxnas.essai_suppression import SNAPSHOT_API, run_deletion_test, why_not_empty

D = {"shares": frozenset({"RelaxEssai"}), "users": frozenset({"relaxessai"}),
     "groups": frozenset({"relaxgroupe"})}


class Response:
    def __init__(self, payload):
        self.payload, self.status_code = payload, 200

    def json(self):
        return self.payload


class Raw(tuple):
    """Réponse brute, telle quelle : Raw([valeur])."""


class FakeNas(DsmClient):
    def __init__(self, files=(), accept=("compound", "post"), members=()):
        super().__init__("nas", scheme="https", verify=False)
        self.shares = {"Photos": {"name": "Photos", "vol_path": "/volume1"}}
        self.users = {"admin": {"name": "admin"}}
        self.groups = {"administrators": [], "users": []}
        self.tree = {"/RelaxEssai": ["#recycle", "@eaDir", *files], "/RelaxEssai/#recycle": ["@eaDir"]}
        self.accept, self.extra_members = accept, list(members)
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
            answer = self.tree.get(params["folder_path"], 408)
            if isinstance(answer, int):
                return Response({"success": False, "error": {"code": answer}})
            data = {"files": [n if isinstance(n, dict) else {"name": n} for n in answer]} \
                if isinstance(answer, (list, tuple)) and not isinstance(answer, Raw) else answer[0]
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


def kept(nas):
    """Lance l'essai : le dossier doit être gardé ; renvoie l'explication affichée."""
    result = run_deletion_test(nas, "pw", say=lambda _: None, pause=0)
    assert "RelaxEssai" in nas.shares and result.steps[1].protected
    assert not any(a == "SYNO.Core.Share" and m == "delete" for _, a, m, _ in nas.sent)
    return result.steps[1].note


BAD = [Raw([v]) for v in (None, {}, [], {"files": None}, {"files": {}}, {"files": ["a"]}, {"total": 0})]


@pytest.mark.parametrize("path", ["/RelaxEssai", "/RelaxEssai/#recycle", "/RelaxEssai/#snapshot"])
@pytest.mark.parametrize("answer", [*BAD, 105, 407], ids=repr)
def test_unreadable_content_keeps_the_folder(path, answer):
    nas = FakeNas()
    nas.tree[path] = answer
    assert "lecture impossible" in kept(nas)


def test_empty_subfolder_keeps_the_folder():
    assert "contient 1 élément (vide)" in kept(FakeNas(files=[{"name": "vide", "isdir": True}]))


@pytest.mark.parametrize("listed_in_folder", [True, False])
def test_recycle_bin_with_a_file_keeps_the_folder(listed_in_folder):
    nas = FakeNas()
    nas.tree["/RelaxEssai"] = ["#recycle"] if listed_in_folder else []
    nas.tree["/RelaxEssai/#recycle"] = ["ancien.txt"]
    assert "corbeille non vide (ancien.txt)" in kept(nas)


ICON = {"name": "desktop.ini", "isdir": False}


def test_emptied_recycle_bin_on_dsm6():
    """DS411 (DSM 6.2.4) : desktop.ini reste dans la corbeille vidée."""
    nas = FakeNas()
    nas.tree["/RelaxEssai/#recycle"] = [ICON]
    result = run_deletion_test(nas, "pw", say=lambda _: None, pause=0)
    assert all(s.ok for s in result.steps) and len(result.steps) == 7
    assert "RelaxEssai" not in nas.shares


@pytest.mark.parametrize("inside,shown", [
    ([ICON, "ancien.txt"], "ancien.txt"),                  # un vrai fichier à côté
    ([{"name": "desktop.ini", "isdir": True}], "desktop.ini"),  # un dossier qui porte ce nom
    ([{"name": "desktop.ini"}], "desktop.ini"),            # nature inconnue
    ([{"name": "Desktop.ini", "isdir": False}], "Desktop.ini"),  # autre nom
])
def test_recycle_bin_icon_never_hides_the_rest(inside, shown):
    nas = FakeNas()
    nas.tree["/RelaxEssai/#recycle"] = inside
    assert f"corbeille non vide ({shown})" in kept(nas)


def test_desktop_ini_outside_the_recycle_bin_keeps_the_folder():
    assert "contient 1 élément (desktop.ini)" in kept(FakeNas(files=[ICON]))


def test_visible_snapshots_keep_the_folder():
    nas = FakeNas(files=["#snapshot"])
    nas.tree["/RelaxEssai/#snapshot"] = ["GMT-2026.12.28"]
    assert "contient des instantanés" in kept(nas)


def test_folder_missing_while_shown_is_not_empty():
    nas = FakeNas()
    del nas.tree["/RelaxEssai/#recycle"]
    assert "corbeille : lecture impossible" in kept(nas)
    nas = FakeNas()
    del nas.tree["/RelaxEssai"]
    assert "contenu illisible" in kept(nas)


@pytest.mark.parametrize("answer,reason", [
    ({"snapshots": [{"time": "GMT-2026.12.28"}], "total": 1}, "contient 1 instantané"),
    ({}, "lecture impossible"), (None, "lecture impossible"), (3300, "lecture impossible"),
    ({"snapshots": [], "total": 0}, ""), ({"total": 0}, ""),
])
def test_hidden_snapshots(answer, reason):
    """Instantanés non visibles dans le dossier : demandés à DSM, si son API existe."""
    nas = FakeNas()
    nas._api_cache[SNAPSHOT_API] = {"maxVersion": 2, "minVersion": 1}
    real = nas._send

    def send(api, method, version, params, transport, path=None):
        if api != SNAPSHOT_API:
            return real(api, method, version, params, transport, path)
        assert (method, version, params) == ("list", 2, {"name": "RelaxEssai"})
        return Response({"success": False, "error": {"code": answer}} if isinstance(answer, int)
                        else {"success": True, "data": answer})

    nas._send = send
    if reason:
        assert reason in kept(nas)
    else:
        assert why_not_empty(nas, "RelaxEssai") == ""


def test_snapshot_seen_only_by_version_2():
    """DS415+ (DSM 7.1.1) : la version 1 répond « total 0 » alors qu'un instantané existe."""
    nas = FakeNas()
    nas._api_cache[SNAPSHOT_API] = {"maxVersion": 2, "minVersion": 1}
    real = nas._send

    def send(api, method, version, params, transport, path=None):
        if api != SNAPSHOT_API:
            return real(api, method, version, params, transport, path)
        found = [{"time": "GMT+01-2026.12.31-19.07.49"}] if version == 2 else []
        return Response({"success": True, "data": {"snapshots": found, "total": len(found)}})

    nas._send = send
    assert "contient 1 instantané" in kept(nas)


def test_version_1_alone_is_never_trusted():
    nas = FakeNas()
    nas._api_cache[SNAPSHOT_API] = {"maxVersion": 1, "minVersion": 1}
    real = nas._send

    def send(api, *args, **kwargs):
        assert api != SNAPSHOT_API  # sa réponse ne prouverait rien : pas demandée
        return real(api, *args, **kwargs)

    nas._send = send
    assert "instantanés : lecture impossible (version 2 absente" in kept(nas)


def test_report_keeps_what_dsm_answered():
    nas = FakeNas(files=[])
    seen = run_deletion_test(nas, "pw", say=lambda _: None, pause=0).to_dict()["seen"]
    assert seen["/RelaxEssai/#recycle"] == {"files": [{"name": "@eaDir"}]}
    assert seen["/RelaxEssai/#snapshot"]["code"] == 408


def test_unreadable_members_keep_the_group():
    nas = FakeNas()
    real = nas._send
    nas._send = lambda api, *a, **k: (Response({"success": True, "data": {}})
                                      if api == "SYNO.Core.Group.Member" else real(api, *a, **k))
    result = run_deletion_test(nas, "pw", say=lambda _: None, pause=0)
    assert "relaxgroupe" in nas.groups and "membres illisibles" in result.steps[-1].note
