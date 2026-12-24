"""Essai des dossiers partagés (v0.4) : garde-fou et déroulé, sur un NAS simulé."""

import json

import pytest

from relaxnas.dsm_client import DsmClient, ReadOnlyViolation, check_read_only, is_allowed_share_write
from relaxnas.essai_dossiers import run_folders_test

F = frozenset({"RelaxEssai"})
INFO = {"name": "RelaxEssai", "name_org": "", "vol_path": "/volume1", "desc": "x",
        "enable_recycle_bin": True, "recycle_bin_admin_only": True}


class Response:
    def __init__(self, payload):
        self.payload, self.status_code = payload, 200

    def json(self):
        return self.payload


class FakeNas(DsmClient):
    def __init__(self, accept=("compound", "post")):
        super().__init__("nas", scheme="https", verify=False)
        self.shares = {"Photos": {"name": "Photos", "vol_path": "/volume1", "desc": "",
                                  "enable_recycle_bin": False}}
        self.sent, self.accept = [], accept
        self._api_cache = {a: {"maxVersion": 1, "minVersion": 1, "path": "entry.cgi"}
                           for a in ("SYNO.Core.Share", "SYNO.DSM.Info")}

    def api_info(self, names):
        return self._api_cache

    def _send(self, api, method, version, params, transport, path=None):
        data = None
        if (api, method) == ("SYNO.DSM.Info", "getinfo"):
            data = {"model": "DS411", "version_string": "DSM 6.2.4"}
        elif method == "list":
            data = {"shares": list(self.shares.values())}
        else:
            self.sent.append((transport, method, dict(params)))
            if transport not in self.accept:
                return Response({"success": False, "error": {"code": 3300}})
            info = params["shareinfo"]
            info = json.loads(info) if isinstance(info, str) else info
            self.shares[info["name"]] = {k: v for k, v in info.items() if k != "name_org"}
        if transport == "compound":
            return Response({"success": True, "data": {"result": [
                {"api": api, "method": method, "success": True, "data": data}]}})
        return Response({"success": True, "data": data})


def test_full_run():
    nas = FakeNas()
    result = run_folders_test(nas, say=lambda _: None)
    assert result.stopped == "" and [s.ok for s in result.steps] == [True] * 4, [s.line() for s in result.steps]
    share = nas.shares["RelaxEssai"]
    assert share["vol_path"] == "/volume1" and share["enable_recycle_bin"] is True
    assert share["desc"].endswith("(modifié)")
    assert set(nas.shares) == {"Photos", "RelaxEssai"}  # rien d'autre touché
    assert not any(m == "delete" for _, m, _ in nas.sent)


def test_falls_back_to_direct_request():
    nas = FakeNas(accept=("post",))
    result = run_folders_test(nas, say=lambda _: None)
    assert all(s.ok and s.variant == "direct" for s in result.steps)
    assert any("code 3300" in e for e in result.steps[0].errors)


def test_stops_without_any_existing_share():
    nas = FakeNas()
    nas.shares = {}
    result = run_folders_test(nas, say=lambda _: None)
    assert "volume" in result.stopped and not nas.sent


@pytest.mark.parametrize("method,params", [
    ("create", {"name": "Photos", "shareinfo": {**INFO, "name": "Photos"}}),       # autre dossier
    ("set", {"name": "RelaxEssai", "shareinfo": {**INFO, "name": "Autre", "name_org": "RelaxEssai"}}),  # renommage
    ("set", {"name": "RelaxEssai", "shareinfo": {**INFO, "name_org": "Photos"}}),
    ("create", {"name": "RelaxEssai", "shareinfo": {**INFO, "encryption": 1}}),     # chiffrement
    ("create", {"name": "RelaxEssai", "shareinfo": {**INFO, "enc_passwd": "x"}}),
    ("create", {"name": "RelaxEssai", "shareinfo": {**INFO, "vol_path": "/volume1/../etc"}}),
    ("create", {"name": "RelaxEssai", "shareinfo": {**INFO, "vol_path": "/tmp"}}),
    ("create", {"name": "RelaxEssai", "shareinfo": {**INFO, "hidden": "yes"}}),
    ("create", {"name": "RelaxEssai", "shareinfo": "{cassé"}),
    ("create", {"name": "RelaxEssai", "shareinfo": INFO, "force": True}),
    ("delete", {"name": "RelaxEssai", "shareinfo": INFO}),
    ("create", {"name": ["RelaxEssai"], "shareinfo": INFO}),
])
def test_share_guard_traps(method, params):
    assert not is_allowed_share_write("SYNO.Core.Share", method, params, F)
    with pytest.raises(ReadOnlyViolation):
        check_read_only("SYNO.Core.Share", method, params, allow_write=True, folders=F)


def test_share_guard_allows_test_folder_only_when_authorized():
    ok = {"name": "RelaxEssai", "shareinfo": INFO}
    assert is_allowed_share_write("SYNO.Core.Share", "create", ok, F)
    assert is_allowed_share_write("SYNO.Core.Share", "set",
                                  {"name": '"RelaxEssai"', "shareinfo": json.dumps(INFO)}, F)
    with pytest.raises(ReadOnlyViolation):  # sans autorisation explicite
        check_read_only("SYNO.Core.Share", "create", ok, allow_write=True)
