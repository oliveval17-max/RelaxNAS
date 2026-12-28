"""Tests hors NAS : simule les réponses de entry.cgi.

Exécution : python -m pytest tests/ -v
"""

import json
from unittest.mock import patch

import pytest

from relaxnas.dossier import files_dir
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
            {"name": "Photos", "enable_recycle_bin": True, "vol_path": "/volume2"},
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
FAKE_COMPOUND_BLOCKLIST = set()
FAKE_MID_SESSION_403 = set()
FAKE_ERROR_CODES: dict = {}  # (api, method) → code d'erreur DSM
FAKE_NETWORK_ERRORS = set()  # {(api, method)} → lève une erreur réseau (kind is not None)
SENT = []


def make_client(**kwargs):
    client = DsmClient(host="192.168.1.6", scheme="https", verify=False)

    def fake_request(method, url, **kwargs):
        params = (
            kwargs.get("params")
            or kwargs.get("data")
            or kwargs.get("json")
            or {}
        )
        SENT.append((method, dict(kwargs.get("params") or {}), dict(params)))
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
            if (api, call_method) in FAKE_MID_SESSION_403:
                return FakeResponse({"success": False, "error": {"code": 403}})
            key = (api, call_method)
        if (api, call_method) in FAKE_NETWORK_ERRORS:
            import requests
            raise requests.exceptions.ConnectionError("simulated network error")
        blocked_compound = via_compound and (api, call_method) in FAKE_COMPOUND_BLOCKLIST
        if key not in FAKE_DATA or (api, call_method) in FAKE_METHOD_BLOCKLIST or blocked_compound:
            code = FAKE_ERROR_CODES.get((api, call_method), 103)
            sub = {"success": False, "error": {"code": code}}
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


def test_share_permission_falls_back_to_direct_call(tmp_path):
    import tests.test_inventory as mod

    client = make_client()
    with patch.object(mod, "FAKE_COMPOUND_BLOCKLIST", {("SYNO.Core.Share.Permission", "list")}):
        client.login("admin_tool", "secret")
        snapshot = Inventory(client).collect()
    assert snapshot["share_rights"]["Photos"]["pierre"] == "rw"
    assert not any(e["section"] == "share_permissions" for e in snapshot["meta"]["errors"])
    assert any("[v1 json]" in d and ": OK" in d for d in snapshot["meta"]["diagnostics"])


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
    monkeypatch.setattr("relaxnas.connect.DsmClient", make_client)
    monkeypatch.setattr("builtins.input", lambda *a: "123456")
    monkeypatch.setattr("getpass.getpass", lambda *a: "secret")
    monkeypatch.chdir(tmp_path)

    args = parse_args(["192.168.1.6", "--insecure", "--user", "admin_tool"])
    code = run(args)
    assert code == 0
    assert list(files_dir().glob("relaxnas_snapshot_*.json"))
    assert not list(tmp_path.glob("relaxnas_*.json"))  # plus rien dans le dossier courant


def test_cli_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr("relaxnas.connect.DsmClient", make_client)
    monkeypatch.setattr("getpass.getpass", lambda *a: "secret")
    monkeypatch.chdir(tmp_path)

    args = parse_args(["192.168.1.6", "--insecure", "--user", "admin_tool"])
    code = run(args)
    assert code == 0

    files = list(files_dir().glob("relaxnas_snapshot_*.json"))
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


# --- correctifs (revue v0.1.8 + test réel DS411 / DSM 6.2.4) -------------------------------------------


def test_permissions_cover_all_shares_users_and_groups():
    client = make_client()
    client.login("admin_tool", "secret")
    snapshot = Inventory(client).collect()
    expected = {"home", "Photos", "Sauvegardes"}
    assert set(snapshot["share_permissions"]) == expected
    assert set(snapshot["share_group_permissions"]) == expected
    assert set(snapshot["share_rights"]) == expected
    assert set(snapshot["share_group_rights"]) == expected


def test_winning_variant_is_reused_for_next_shares():
    import tests.test_inventory as mod

    client = make_client()
    with patch.object(mod, "FAKE_COMPOUND_BLOCKLIST", {("SYNO.Core.Share.Permission", "list")}):
        client.login("admin_tool", "secret")
        inventory = Inventory(client)
        inventory.collect()
    perm_lines = [d for d in inventory.diagnostics if d.startswith("SYNO.Core.Share.Permission")]
    # 1er dossier : 2 compound refusés + json OK (×2 cibles) ; ensuite json direct.
    assert len(perm_lines) == 3 * 2 + 1 * 2 * 2


def test_compound_success_without_result_is_an_error():
    client = make_client()
    client.login("admin_tool", "secret")
    client.session.post = lambda url, **kw: FakeResponse({"success": True, "data": {"result": []}})
    with pytest.raises(DsmError, match="compound"):
        client.call("SYNO.Core.Share.Permission", "list", 1, {"name": "x"}, http_method="compound")


def test_compound_mismatched_api_is_an_error():
    client = make_client()
    client.login("admin_tool", "secret")
    client.session.post = lambda url, **kw: FakeResponse(
        {"success": True, "data": {"result": [{"api": "SYNO.Autre", "success": True, "data": {}}]}}
    )
    with pytest.raises(DsmError, match="incohérente"):
        client.call("SYNO.Core.ACL", "get", 1, {}, http_method="compound")


def test_read_only_guard_blocks_before_sending():
    from relaxnas.dsm_client import ReadOnlyViolation

    client = make_client()
    client.login("admin_tool", "secret")
    SENT.clear()
    for method in ("set", "create", "delete", "request"):
        with pytest.raises(ReadOnlyViolation):
            client.call("SYNO.Core.User", method, 1, {})
    assert SENT == []


def test_mid_session_403_is_not_treated_as_2fa(monkeypatch):
    import tests.test_inventory as mod

    def no_input(*a):
        raise AssertionError("aucun code 2FA ne doit être demandé en cours de session")

    monkeypatch.setattr("builtins.input", no_input)
    client = make_client()
    with patch.object(mod, "FAKE_MID_SESSION_403", {("SYNO.Core.User", "list")}):
        client.login("admin_tool", "secret")
        snapshot = Inventory(client).collect()
    errors = [e for e in snapshot["meta"]["errors"] if e["section"] == "users"]
    assert errors and "code 403" in errors[0]["error"]
    assert "requis" not in errors[0]["error"]


def test_login_password_never_in_url():
    client = make_client()
    SENT.clear()
    client.login("admin_tool", "secret")
    for _verb, query, _body in SENT:
        assert "passwd" not in query


def test_acl_uses_share_volume_path():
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
    paths = {e["file_path"] for e in elements if e.get("api") == "SYNO.Core.ACL"}
    assert "/volume2/Photos" in paths
    assert any(w["section"] == "share_acl" and "home" in w["error"] for w in snapshot["meta"]["warnings"])


def test_dsm6_uses_query_cgi_and_auth_cgi():
    """DSM 6 : entry.cgi ne connaît ni SYNO.API.Info ni SYNO.API.Auth (code 102)."""
    client = make_client()
    original_get, original_post = client.session.get, client.session.post
    urls = []

    def dsm6(original):
        def handler(url, **kwargs):
            params = kwargs.get("params") or kwargs.get("data") or {}
            urls.append((url.rsplit("/", 1)[-1], params.get("api")))
            if url.endswith("entry.cgi") and params.get("api") in ("SYNO.API.Info", "SYNO.API.Auth"):
                return FakeResponse({"success": False, "error": {"code": 102}})
            return original(url, **kwargs)
        return handler

    client.session.get = dsm6(original_get)
    client.session.post = dsm6(original_post)
    with patch.dict(FAKE_INFO, {"SYNO.API.Auth": {"path": "auth.cgi", "maxVersion": 6, "minVersion": 1}}):
        client.login("admin_tool", "secret")
        assert client.sid == "test-sid-123"
        assert ("auth.cgi", "SYNO.API.Auth") in urls
        assert ("query.cgi", "SYNO.API.Info") in urls
        client.logout()
    assert urls[-1] == ("auth.cgi", "SYNO.API.Auth")


def test_account_state_reads_dsm_strings():
    from relaxnas.cli import account_state

    assert account_state("normal") == ""
    assert account_state(False) == ""
    assert account_state(None) == ""
    assert account_state("now") == " [désactivé]"
    assert account_state(True) == " [désactivé]"
    assert account_state("2027/1/31") == " [expire le 2027/1/31]"


def test_users_detail_stops_on_network_error():
    """_users_detail s'arrête aussi sur erreur réseau (kind is not None),
    pas seulement sur erreur de session."""
    from relaxnas.inventory import Inventory

    client = make_client()
    client.login("admin_tool", "secret")
    inventory = Inventory(client)
    inventory.sections["users"] = {
        "users": [{"name": "alice"}, {"name": "bob"}, {"name": "charlie"}]
    }

    calls = []

    def fake_call(api, method, version=1, params=None, http_method="get"):
        calls.append(params.get("name") if params else None)
        if params and params.get("name") == "bob":
            raise DsmError("réseau coupé", kind="unreachable")
        return {"name": params.get("name"), "cannot_chg_passwd": False}

    client.call = fake_call
    details = inventory._users_detail()

    # alice traitée, bob en erreur réseau → charlie n'est PAS traité
    assert calls == ["alice", "bob"]
    assert "alice" in details
    assert "bob" not in details
    assert "charlie" not in details


def test_users_detail_continues_on_api_error():
    """_users_detail continue sur une erreur API simple (pas session, pas réseau)."""
    from relaxnas.inventory import Inventory

    client = make_client()
    client.login("admin_tool", "secret")
    inventory = Inventory(client)
    inventory.sections["users"] = {
        "users": [{"name": "alice"}, {"name": "bob"}, {"name": "charlie"}]
    }

    calls = []

    def fake_call(api, method, version=1, params=None, http_method="get"):
        calls.append(params.get("name") if params else None)
        if params and params.get("name") == "bob":
            raise DsmError("paramètre invalide", code=101)
        return {"name": params.get("name"), "cannot_chg_passwd": False}

    client.call = fake_call
    details = inventory._users_detail()

    # bob en erreur API → charlie EST quand même traité
    assert calls == ["alice", "bob", "charlie"]
    assert "alice" in details
    assert "charlie" in details


def test_share_permissions_stops_on_session_error():
    """collect_share_permissions s'arrête complètement sur erreur de session,
    pas seulement la boucle interne."""
    import tests.test_inventory as mod

    client = make_client()
    client.login("admin_tool", "secret")
    inventory = Inventory(client)
    inventory.sections["shares"] = {
        "shares": [{"name": "home"}, {"name": "Photos"}, {"name": "Docs"}]
    }
    inventory.client.api_info(["SYNO.Core.Share.Permission"])

    attempted = []

    def fake_try_variants(family, api, variants, check=None):
        # Récupère le nom du share depuis les params de la première variante
        name = variants[0].params.get("name")
        attempted.append(name)
        if name == "home":
            raise DsmError("session expirée", code=106)
        return {"items": []}

    inventory.try_variants = fake_try_variants
    inventory.collect_share_permissions()

    # home échoue avec session expirée → Photos et Docs ne sont PAS essayés
    assert attempted == ["home"]
    assert inventory.sections.get("share_permissions") is None or "Photos" not in inventory.sections.get("share_permissions", {})


def test_rights_matrix_distinguishes_refusal_and_custom():
    """Champs réels de DSM 6.2.4 (DS411, 21/12/2026) : is_readonly, is_writable, is_deny, is_custom."""
    from relaxnas.inventory import rights_matrix

    def item(name, **flags):
        base = {"is_readonly": False, "is_writable": False, "is_deny": False, "is_custom": False}
        return dict(base, name=name, **flags)

    matrix = rights_matrix({"Test": {"items": [
        item("ecrit", is_writable=True), item("lit", is_readonly=True),
        item("refuse", is_deny=True), item("fin", is_custom=True), item("rien"),
    ]}})
    assert matrix["Test"] == {"ecrit": "rw", "lit": "r", "refuse": "deny", "fin": "custom", "rien": ""}


def test_collect_group_members():
    class Client:
        def has_api(self, api):
            return True

        def best_version(self, api, preferred):
            return 1

        def call(self, api, method, version, params=None, **kw):
            if params["group"] == "http":
                raise DsmError("refusé", code=105)
            return {"users": [{"name": "Alice"}, {"name": "Gerant"}]} if params["group"] == "users" \
                else {"users": [{"name": "Gerant"}]}

    inv = Inventory(Client())
    inv.sections["groups"] = {"groups": [{"name": "administrators"}, {"name": "http"}, {"name": "users"}]}
    inv.collect_group_members()
    assert inv.sections["group_members"] == {"administrators": ["Gerant"], "users": ["Alice", "Gerant"]}
    assert any("group_members.http" in w["section"] for w in inv.warnings)
