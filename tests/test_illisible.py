"""Une réponse illisible du NAS n'est jamais prise pour « aucun droit » ou « aucun membre »."""

import pytest

from relaxnas import accounts, apply, folders
from relaxnas.audit import run_audit
from relaxnas.dsm_client import DsmClient, DsmError
from relaxnas.inventory import API_NAMES, Inventory, listed, rights_matrix
from tests import test_accounts, test_apply, test_folders
from tests.test_essai import Response

BAD = [None, {}, [], [1], "texte", {"items": None}, {"items": {}}, {"items": [1]}, {"items": ["a"]}]


@pytest.mark.parametrize("bad", BAD, ids=repr)
def test_unreadable_folder_is_left_out_of_the_matrix(bad):
    good = {"items": [{"name": "a", "is_writable": True}]}
    assert rights_matrix({"Illisible": bad, "Photos": good, "Vide": {"items": []}}) == {
        "Photos": {"a": "rw"}, "Vide": {}}


def test_listed_accepts_only_a_list_or_an_explicit_zero():
    assert listed({"users": []}, "users") == [] == listed({"total": 0}, "users")
    for bad in (None, {}, [], {"users": None}, {"users": None, "total": 0}, {"users": [1]},
                {"total": 2}, {"total": False}):
        with pytest.raises(DsmError):
            listed(bad, "users")


class FakeNas(DsmClient):
    """NAS simulé : `bad` répond `value`, tout le reste répond normalement."""

    GOOD = {"SYNO.Core.User": {"users": [{"name": "a"}]}, "SYNO.Core.Group": {"groups": [{"name": "users"}]},
            "SYNO.Core.Share": {"shares": [{"name": "Photos"}]},
            "SYNO.Core.Share.Permission": {"items": [{"name": "a", "is_writable": True}]},
            "SYNO.Core.Group.Member": {"users": ["a"]}}

    def __init__(self, bad=None, value=None, only=None):
        super().__init__("nas")
        self.bad, self.value, self.only = bad, value, only

    def api_info(self, names):
        self._api_cache = {a: {"minVersion": 1, "maxVersion": 3} for a in API_NAMES}
        return self._api_cache

    def call(self, api, method, version=1, params=None, http_method="get"):
        if api == self.bad and self.only in (None, http_method):
            return self.value
        return self.GOOD.get(api, {})


@pytest.mark.parametrize("api", API_NAMES)
def test_inventory_never_fails_as_a_whole(api):
    for value in (None, {}, [], [1], "texte", 5, {"users": 5, "groups": 5, "shares": 5, "items": 5},
                  {"users": [1], "groups": [1], "shares": [1], "items": [1]}):
        snapshot = Inventory(FakeNas(api, value)).collect()
        run_audit(snapshot)
        assert "meta" in snapshot


def test_unreadable_rights_are_reported():
    snapshot = Inventory(FakeNas("SYNO.Core.Share.Permission", {})).collect()
    assert "Photos" not in snapshot.get("share_rights", {})
    assert any("Photos" in e["error"] and "illisibles" in e["error"] for e in snapshot["meta"]["errors"])


def test_next_form_is_tried_when_the_first_is_unreadable():
    snapshot = Inventory(FakeNas("SYNO.Core.Share.Permission", {}, only="compound")).collect()
    assert snapshot["share_rights"] == {"Photos": {"a": "rw"}}


def ignore_writes_then_answer(nas, value):
    """Le NAS ne fait rien, dit oui, puis répond `value` à toutes les relectures."""
    real, sent = nas._send, []

    def send(api, method, version, params, transport, path=None):
        if method == "list" and not sent:
            return real(api, method, version, params, transport, path)
        if method != "list":
            sent.append(method)
        data = value if method == "list" else None
        return Response({"success": True, "data": {"result": [{"api": api, "success": True, "data": data}]}}
                        if transport == "compound" else {"success": True, "data": data})

    nas._send = send


@pytest.mark.parametrize("value", [None, {}, []], ids=repr)
def test_removal_is_never_confirmed_by_an_unreadable_answer(value):
    nas = test_apply.Nas({("RelaxTest", "local_user", "a"): "rw"})
    ignore_writes_then_answer(nas, value)
    right = apply.Change("RelaxTest", "users", "a", "rw", "")
    apply.apply_changes(nas, [right])
    assert right.status == "incertain" and "illisibles" in right.error

    nas = test_accounts.FakeNas()
    nas.groups["compta"] = ["Alice"]
    ignore_writes_then_answer(nas, value)
    leave = accounts.AccountChange("leave", "Alice", "compta", True, False)
    accounts.apply_account_changes(nas, [leave], "Gerant", {"Gerant"})
    assert leave.status == "incertain"


@pytest.mark.parametrize("value", [None, {}, []], ids=repr)
def test_unreadable_before_sending_sends_nothing(value):
    nas = test_folders.FakeNas()
    real = nas._send
    nas._send = lambda api, method, *a, **k: (Response({"success": True, "data": value})
                                              if method == "list" else real(api, method, *a, **k))
    new = folders.FolderChange("create", "Docs", None, folders.Folder("", "/volume1"))
    folders.apply_folder_changes(nas, [new])
    assert new.status == "échec" and not nas.sent
