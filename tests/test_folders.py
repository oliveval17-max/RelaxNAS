"""Dossiers partagés (v0.4) : plan, garde-fous, application avec relecture, retour arrière."""

import json

from relaxnas.dsm_client import DsmClient
from relaxnas.folders import (Folder, FolderChange, apply_folder_changes, check_new_folder, folder_changes,
                              folders_from, rollback_of, save_journal, volumes_from)

SNAP = {"shares": {"shares": [{"name": "Photos", "desc": "Famille", "vol_path": "/volume1",
                               "enable_recycle_bin": True, "recycle_bin_admin_only": True, "hidden": False}]},
        "security": {"storage": {"volumes": [{"vol_path": "/volume1"}, {"vol_path": "/volume2"}]}}}


def test_reads_folders_and_volumes():
    assert folders_from(SNAP)["Photos"] == Folder("Famille", "/volume1", True, True, False)
    assert volumes_from(SNAP) == ["/volume1", "/volume2"]
    assert volumes_from({"shares": SNAP["shares"]}) == ["/volume1"]


def test_new_folder_checks():
    vols = ["/volume1"]
    assert check_new_folder("Photos de famille", {"Photos"}, "/volume1", vols) == ""
    assert check_new_folder("Écoles", set(), "/volume1", vols) == ""  # accents acceptés
    assert "existe déjà" in check_new_folder("photos", {"Photos"}, "/volume1", vols)
    assert "réservé" in check_new_folder("homes", set(), "/volume1", vols)
    assert "espace" in check_new_folder(" Photos", set(), "/volume1", vols)
    assert "Nom :" in check_new_folder("a/b", set(), "/volume1", vols)
    assert "volume" in check_new_folder("Docs", set(), "/volume9", vols)


def test_plan_labels():
    cur = folders_from(SNAP)
    des = {"Photos": Folder("Famille et amis", "/volume1", False, True, True),
           "Docs": Folder("", "/volume1")}
    plan = folder_changes(cur, des)
    assert [c.label() for c in plan] == [
        "Nouveau dossier « Docs » sur /volume1",
        "Photos : description « Famille » → « Famille et amis » ; corbeille désactivée ; masqué dans le réseau"]


class Response:
    def __init__(self, payload):
        self.payload, self.status_code = payload, 200

    def json(self):
        return self.payload


class FakeNas(DsmClient):
    def __init__(self):
        super().__init__("nas", scheme="https", verify=False, write_enabled=True)
        self.shares = {s["name"]: dict(s) for s in SNAP["shares"]["shares"]}
        self.sent = []
        self._api_cache = {a: {"maxVersion": 1, "minVersion": 1, "path": "entry.cgi"}
                           for a in ("SYNO.Core.Share", "SYNO.Core.Share.Permission")}

    def _send(self, api, method, version, params, transport, path=None):
        data = None
        if api == "SYNO.Core.Share.Permission":
            items = [{"name": "administrators", "is_admin": True, "is_writable": True, "is_readonly": False,
                      "is_deny": False, "is_custom": False}] if params.get("user_group_type") == "local_group" else []
            data = {"items": items, "total": len(items)}
        elif method == "list":
            data = {"shares": list(self.shares.values())}
        else:
            self.sent.append((method, dict(params)))
            info = params["shareinfo"]
            self.shares[info["name"]] = {"name": info["name"], "desc": info["desc"], "vol_path": info["vol_path"],
                                         "enable_recycle_bin": info["enable_recycle_bin"],
                                         "recycle_bin_admin_only": info["recycle_bin_admin_only"],
                                         "hidden": info["hidden"]}
        if transport == "compound":
            return Response({"success": True, "data": {"result": [
                {"api": api, "method": method, "success": True, "data": data}]}})
        return Response({"success": True, "data": data})


def test_apply_and_rollback_never_deletes(tmp_path):
    cur = folders_from(SNAP)
    des = {"Photos": Folder("Famille et amis", "/volume1", True, True, False), "Docs": Folder("Bureau", "/volume1")}
    nas = FakeNas()
    plan = apply_folder_changes(nas, folder_changes(cur, des))
    assert [c.status for c in plan] == ["appliqué", "appliqué"], [c.error for c in plan]
    assert nas.shares["Docs"]["desc"] == "Bureau" and plan[0].rights["groups"]["administrators"] == "rw"
    back = rollback_of(plan)
    assert [c.label() for c in back] == ["Photos : description « Famille et amis » → « Famille »"]
    apply_folder_changes(nas, back)
    assert nas.shares["Photos"]["desc"] == "Famille" and "Docs" in nas.shares
    assert not any(m == "delete" for m, _ in nas.sent)
    assert all(p["shareinfo"]["name_org"] in ("", p["name"]) for _, p in nas.sent)  # jamais renommé
    assert "Bureau" in save_journal(plan, "nas", "application", tmp_path).read_text(encoding="utf-8")


def test_stops_if_changed_in_dsm():
    nas = FakeNas()
    nas.shares["Photos"]["desc"] = "Changé dans DSM"
    change = FolderChange("set", "Photos", folders_from(SNAP)["Photos"], Folder("X", "/volume1"))
    apply_folder_changes(nas, [change])
    assert change.status == "échec" and "changé dans DSM" in change.error and not nas.sent


def test_create_stops_if_folder_appeared():
    nas = FakeNas()
    nas.shares["Docs"] = {"name": "Docs", "vol_path": "/volume1"}
    change = FolderChange("create", "Docs", None, Folder("", "/volume1"))
    apply_folder_changes(nas, [change])
    assert change.status == "échec" and "existe déjà" in change.error and not nas.sent
    assert json.dumps(change.to_dict())
