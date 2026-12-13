"""Tests hors NAS : simule les réponses de entry.cgi.

Exécution : python -m pytest tests/ -v
"""

import json
from unittest.mock import patch

import pytest

from relaxnas.cli import parse_args, run
from relaxnas.dsm_client import DsmClient, DsmError
from relaxnas.inventory import Inventory


FAKE_INFO = {
    "SYNO.API.Auth": {"path": "entry.cgi", "maxVersion": 7, "minVersion": 1},
    "SYNO.DSM.Info": {"path": "entry.cgi", "maxVersion": 2, "minVersion": 1},
    "SYNO.Core.User": {"path": "entry.cgi", "maxVersion": 5, "minVersion": 1},
    "SYNO.Core.Group": {"path": "entry.cgi", "maxVersion": 3, "minVersion": 1},
    "SYNO.Core.Share": {"path": "entry.cgi", "maxVersion": 1, "minVersion": 1},
    "SYNO.Core.Share.Permission": {"path": "entry.cgi", "maxVersion": 1, "minVersion": 1},
    "SYNO.Core.FileServ.SMB": {"path": "entry.cgi", "maxVersion": 3, "minVersion": 1},
    "SYNO.Core.FileServ.AFP": {"path": "entry.cgi", "maxVersion": 2, "minVersion": 1},
    "SYNO.Core.FileServ.FTP": {"path": "entry.cgi", "maxVersion": 2, "minVersion": 1},
    "SYNO.Core.FileServ.NFS": {"path": "entry.cgi", "maxVersion": 2, "minVersion": 1},
    "SYNO.Core.FileServ.Rsync": {"path": "entry.cgi", "maxVersion": 2, "minVersion": 1},
    "SYNO.Core.FileServ.Home": {"path": "entry.cgi", "maxVersion": 2, "minVersion": 1},
    "SYNO.Core.Terminal": {"path": "entry.cgi", "maxVersion": 2, "minVersion": 1},
    "SYNO.Core.Security.AutoBlock": {"path": "entry.cgi", "maxVersion": 2, "minVersion": 1},
    "SYNO.FileStation.Info": {"path": "entry.cgi", "maxVersion": 2, "minVersion": 1},
    "SYNO.FileStation.List": {"path": "entry.cgi", "maxVersion": 2, "minVersion": 1},
    "SYNO.Core.ACL": {"path": "entry.cgi", "maxVersion": 2, "minVersion": 1},
}

FAKE_OTP_REQUIRED = False

FAKE_DATA = {
    ("SYNO.API.Auth", "login"): {"sid": "test-sid-123"},
    ("SYNO.API.Auth", "logout"): {},
    ("SYNO.API.Info", "query"): FAKE_INFO,
    ("SYNO.DSM.Info", "getinfo"): {
        "model": "DS416play",
        "version_string": "DSM 7.2.2-72806 Update 11",
        "ram": 8192,
    },
    ("SYNO.FileStation.Info", "getinfo"): {
        "hostname": "nas-maison",
        "model": "DS416play",
    },
    ("SYNO.Core.User", "list"): {
        "users": [
            {"name": "admin_tool", "expired": False},
            {"name": "pierre", "expired": False},
            {"name": "ancien_compte", "expired": True},
        ]
    },
    ("SYNO.Core.Group", "list"): {
        "groups": [{"name": "administrators"}, {"name": "users"}, {"name": "famille"}]
    },
    ("SYNO.Core.Share", "list"): {
        "shares": [
            {"name": "home", "enable_recycle_bin": False},
            {"name": "Photos", "enable_recycle_bin": True},
            {"name": "Sauvegardes", "enable_recycle_bin": True},
        ]
    },
    ("SYNO.Core.Share.Permission", "list"): {
        "items": [
            {"name": "admin_tool", "is_admin": True, "is_writable": False, "is_readonly": False},
            {"name": "pierre", "is_admin": False, "is_writable": True, "is_readonly": False},
            {"name": "ancien_compte", "is_admin": False, "is_writable": False, "is_readonly": True},
        ],
        "total": 3,
    },
    ("SYNO.Core.Share.Permission", "get"): {
        "items": [
            {"name": "pierre", "is_admin": False, "is_writable": True, "is_readonly": False},
        ],
        "total": 1,
    },
    ("SYNO.Core.ACL", "get"): {"acl": []},
    ("SYNO.FileStation.List", "list_share"): {
        "shares": [{"name": "Photos", "additional": {"perm": []}}]
    },
    ("SYNO.Core.FileServ.SMB", "get"): {"enable_samba": True, "smb_min_protocol": 1},
    ("SYNO.Core.FileServ.AFP", "get"): {"enable_afp": False},
    ("SYNO.Core.FileServ.FTP", "get"): {"enable_ftp": False},
    ("SYNO.Core.FileServ.NFS", "get"): {"enable_nfs": False},
    ("SYNO.Core.FileServ.Rsync", "get"): {"enable": True},
    ("SYNO.Core.FileServ.Home", "get"): {"enable": True},
    ("SYNO.Core.Terminal", "get"): {"enable_ssh": True, "enable_telnet": False},
    ("SYNO.Core.Security.AutoBlock", "get"): {"enable": True, "attempts": 5},
}


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


FAKE_METHOD_BLOCKLIST = set()
FAKE_MID_SESSION_OTP = set()


def make_client(**kwargs):
    client = DsmClient(host="192.168.1.6", scheme="https", verify=False)

    def fake_request(method, url, **kwargs):
        params = (
            kwargs.get("params")
            or kwargs.get("data")
            or kwargs.get("json")
            or {}
        )
        api = params.get("api", "")
        call_method = params.get("method", "")
        via_compound = False
        if api == "SYNO.Entry.Request":
            compound = json.loads(params.get("compound", "[]"))
            if not compound:
                return FakeResponse({"success": False, "error": {"code": 101}})
            via_compound = True
            params = dict(compound[0])
            params["_sid"] = "test-sid-123"
            api = params.get("api", "")
            call_method = params.get("method", "")
        if api == "SYNO.API.Info":
            key = (api, "query")
        elif api == "SYNO.API.Auth":
            if call_method == "login":
                if params.get("passwd") != "secret":
                    return FakeResponse({"success": False, "error": {"code": 400}})
                if FAKE_OTP_REQUIRED and not params.get("otp_code"):
                    return FakeResponse({"success": False, "error": {"code": 403}})
                if params.get("otp_code") not in (None, "123456"):
                    return FakeResponse({"success": False, "error": {"code": 404}})
            key = (api, call_method)
        else:
            if not params.get("_sid"):
                return FakeResponse({"success": False, "error": {"code": 119}})
            if (api, call_method) in FAKE_MID_SESSION_OTP and not params.get("otp_code"):
                return FakeResponse({"success": False, "error": {"code": 403}})
            key = (api, call_method)
        if key not in FAKE_DATA or (api, call_method) in FAKE_METHOD_BLOCKLIST:
            sub = {"success": False, "error": {"code": 103}}
        else:
            sub = {"success": True, "data": FAKE_DATA[key]}
        if via_compound:
            result = {"api": api, "method": call_method, "version": 1, "success": sub["success"]}
            if sub["success"]:
                result["data"] = sub["data"]
            else:
                result["error"] = sub["error"]
            return FakeResponse(
                {"success": True, "data": {"has_fail": not sub["success"], "result": [result]}}
            )
        return FakeResponse(sub)

    def fake_get(url, **kwargs):
        return fake_request("GET", url, **kwargs)

    def fake_post(url, **kwargs):
        return fake_request("POST", url, **kwargs)

    client.session.get = fake_get
    client.session.post = fake_post
    return client


def test_inventory_collects_all_sections(tmp_path):
    client = make_client()
    client.login("admin_tool", "secret")
    snapshot = Inventory(client).collect()

    assert snapshot["dsm_info"]["model"] == "DS416play"
    assert snapshot["dsm_info"]["hostname"] == "nas-maison"
    assert snapshot["dsm_info"]["hostname_source"] == "SYNO.FileStation.Info.getinfo v2"
    assert snapshot["meta"]["errors"] == []
    assert len(snapshot["users"]["users"]) == 3
    assert len(snapshot["shares"]["shares"]) == 3
    # matrice complète : un droit par dossier, PAS seulement le premier
    assert set(snapshot["share_permissions"]) == {"home", "Photos", "Sauvegardes"}
    assert snapshot["share_rights"]["home"]["pierre"] == "rw"
    assert snapshot["share_rights"]["home"]["ancien_compte"] == "r"
    assert snapshot["services"]["smb"]["enable_samba"] is True
    assert snapshot["terminal"]["enable_ssh"] is True


def test_share_permission_falls_back_to_get(tmp_path):
    import tests.test_inventory as mod

    client = make_client()
    with patch.object(mod, "FAKE_METHOD_BLOCKLIST", {("SYNO.Core.Share.Permission", "list")}):
        client.login("admin_tool", "secret")
        snapshot = Inventory(client).collect()
    assert snapshot["share_permissions"]["home"]["total"] == 1
    assert snapshot["share_rights"]["home"]["pierre"] == "rw"
    assert not any(e["section"] == "share_permissions" for e in snapshot["meta"]["errors"])
    assert any("SYNO.Core.Share.Permission.list" in d for d in snapshot["meta"]["diagnostics"])


def test_share_permission_notes_error_when_all_methods_fail(tmp_path):
    import tests.test_inventory as mod

    client = make_client()
    blocked = {
        ("SYNO.Core.Share.Permission", "list"),
        ("SYNO.Core.Share.Permission", "get"),
    }
    with patch.object(mod, "FAKE_METHOD_BLOCKLIST", blocked):
        client.login("admin_tool", "secret")
        snapshot = Inventory(client).collect()
    assert any(e["section"] == "share_permissions" for e in snapshot["meta"]["errors"])


def test_inventory_tolerates_missing_api(tmp_path):
    data = {k: v for k, v in FAKE_DATA.items() if k[0] != "SYNO.Core.Share"}
    info = {k: v for k, v in FAKE_INFO.items() if k != "SYNO.Core.Share"}
    client = make_client()
    with patch.dict(FAKE_INFO, info, clear=True), patch.dict(FAKE_DATA, data, clear=True):
        client.login("admin_tool", "secret")
        snapshot = Inventory(client).collect()
    assert snapshot["shares"] == {}
    assert any(w["section"] == "shares" for w in snapshot["meta"]["warnings"])
    assert snapshot["meta"]["api_catalog"]["SYNO.Core.User"]["maxVersion"] == 5


def test_wrong_password_raises():
    client = make_client()
    with pytest.raises(DsmError):
        client.login("admin_tool", "mauvais_mdp")


def test_best_version_caps_at_max():
    client = make_client()
    client.api_info(["SYNO.Core.User"])
    assert client.best_version("SYNO.Core.User", 99) == 5
    assert client.best_version("SYNO.API.Auth", 6) == 6
    assert client.best_version("SYNO.Inconnu", 1) is None


def test_cli_2fa_flow(tmp_path, monkeypatch):
    import tests.test_inventory as mod

    monkeypatch.setattr(mod, "FAKE_OTP_REQUIRED", True)
    monkeypatch.setattr("relaxnas.cli.DsmClient", make_client)
    monkeypatch.setattr("builtins.input", lambda *a: "123456")
    monkeypatch.setattr("getpass.getpass", lambda *a: "secret")
    monkeypatch.chdir(tmp_path)

    args = parse_args(["192.168.1.6", "--insecure", "--user", "admin_tool"])
    code = run(args)
    assert code == 0
    assert list(tmp_path.glob("relaxnas_snapshot_*.json"))


def test_mid_session_otp_retry_with_provider(tmp_path):
    import tests.test_inventory as mod

    client = make_client()
    client.otp_provider = lambda: "654321"
    with patch.object(mod, "FAKE_MID_SESSION_OTP", {("SYNO.Core.User", "list")}):
        client.login("admin_tool", "secret")
        snapshot = Inventory(client).collect()
    assert len(snapshot["users"]["users"]) == 3
    assert not any(e["section"] == "users" for e in snapshot["meta"]["errors"])


def test_mid_session_otp_empty_retry_without_provider(tmp_path):
    client = make_client()
    original = client.session.get

    def fake_get(url, **kwargs):
        params = kwargs.get("params") or kwargs.get("json") or {}
        if params.get("api") == "SYNO.Core.User" and params.get("method") == "list":
            if not params.get("_sid"):
                return FakeResponse({"success": False, "error": {"code": 119}})
            if params.get("otp_code") is None:
                return FakeResponse({"success": False, "error": {"code": 403}})
            return FakeResponse(
                {"success": True, "data": FAKE_DATA[("SYNO.Core.User", "list")]}
            )
        return original(url, **kwargs)

    client.session.get = fake_get
    client.login("admin_tool", "secret")
    snapshot = Inventory(client).collect()
    assert len(snapshot["users"]["users"]) == 3
    assert not any(e["section"] == "users" for e in snapshot["meta"]["errors"])


def test_cli_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr("relaxnas.cli.DsmClient", make_client)
    monkeypatch.setattr("getpass.getpass", lambda *a: "secret")
    monkeypatch.chdir(tmp_path)

    args = parse_args(["192.168.1.6", "--insecure", "--user", "admin_tool"])
    code = run(args)
    assert code == 0

    files = list(tmp_path.glob("relaxnas_snapshot_*.json"))
    assert len(files) == 1
    snapshot = json.loads(files[0].read_text(encoding="utf-8"))
    assert snapshot["meta"]["host"] == "192.168.1.6"
    assert snapshot["dsm_info"]["hostname"] == "nas-maison"


def test_share_permission_uses_compound_envelope_first(tmp_path):
    client = make_client()
    elements = []
    original_post = client.session.post

    def fake_post(url, **kwargs):
        data = kwargs.get("data") or {}
        if data.get("api") == "SYNO.Entry.Request":
            elements.extend(json.loads(data.get("compound", "[]")))
        return original_post(url, **kwargs)

    client.session.post = fake_post
    client.login("admin_tool", "secret")
    snapshot = Inventory(client).collect()

    assert set(snapshot["share_permissions"]) == {"home", "Photos", "Sauvegardes"}
    assert elements, "aucune enveloppe compound capture"
    first = elements[0]
    assert first["api"] == "SYNO.Core.Share.Permission"
    assert first["method"] == "list"
    assert first["name"] == "home"
    assert first["user_group_type"] == "local_user"
    assert "params" not in first
    # la recette compound est rejouée sur tous les dossiers
    names_in_compound = [e["name"] for e in elements if e.get("api") == "SYNO.Core.Share.Permission"]
    assert set(names_in_compound) == {"home", "Photos", "Sauvegardes"}


def test_acl_uses_compound_envelope_first(tmp_path):
    client = make_client()
    elements = []
    original_post = client.session.post

    def fake_post(url, **kwargs):
        data = kwargs.get("data") or {}
        if data.get("api") == "SYNO.Entry.Request":
            elements.extend(json.loads(data.get("compound", "[]")))
        return original_post(url, **kwargs)

    client.session.post = fake_post
    client.login("admin_tool", "secret")
    snapshot = Inventory(client).collect()

    assert snapshot["share_acl"]["home"] == {"acl": []}
    elements = [e for e in elements if e.get("api") == "SYNO.Core.ACL"]
    assert elements
    first = elements[0]
    assert first["api"] == "SYNO.Core.ACL"
    assert first["method"] == "get"
    assert first["version"] == 1
    assert first["file_path"] == "/volume1/home"
    assert "params" not in first


