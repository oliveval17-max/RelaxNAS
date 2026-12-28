"""Changement envoyé, réponse perdue : statut honnête, journal et retour arrière (NAS simulé).

Les mêmes pannes sont essayées sur les droits, les comptes et les dossiers.
"""

import json

import pytest
import requests

from relaxnas import accounts, apply, folders
from relaxnas.dsm_client import DsmClient, DsmError
from relaxnas.envoi import ALREADY
from tests import test_accounts, test_apply, test_folders
from tests.test_essai import Response

READS = ("list", "get", "query")


def break_send(nas, fault, applied=True, reads_ok=True, at=1):
    """Au `at`-ième envoi, le NAS agit (ou non), puis `fault` remplace sa réponse."""
    real, seen = nas._send, []

    def send(api, method, version, params, transport, path=None):
        if method in READS:
            if len(seen) >= at and not reads_ok:
                raise requests.exceptions.ChunkedEncodingError("coupé")
            return real(api, method, version, params, transport, path)
        seen.append(method)
        if len(seen) != at:
            return real(api, method, version, params, transport, path)
        if applied:
            real(api, method, version, params, transport, path)
        if isinstance(fault, Exception):
            raise fault
        return Response(fault)

    nas._send = send

    def repair():
        nas._send = real

    return repair


def rights_case():
    nas = test_apply.Nas({("RelaxTest", "local_user", "a"): ""})
    return (nas, [apply.Change("RelaxTest", "users", "a", "", "rw")], apply.apply_changes, apply,
            lambda: nas.rights[("RelaxTest", "local_user", "a")] == "")


def account_case():
    nas = test_accounts.FakeNas()
    return (nas, [accounts.AccountChange("field", "Alice", "description", "Compta", "Compta 2")],
            lambda n, c: accounts.apply_account_changes(n, c, "Gerant", {"Gerant"}), accounts,
            lambda: nas.users["Alice"]["description"] == "Compta")


def folder_case():
    nas = test_folders.FakeNas()
    before = folders.folders_from(test_folders.SNAP)["Photos"]
    after = folders.copy(before)
    after.description = "Autre"
    return (nas, [folders.FolderChange("set", "Photos", before, after)], folders.apply_folder_changes,
            folders, lambda: nas.shares["Photos"]["desc"] == before.description)


CASES = pytest.mark.parametrize("case", [rights_case, account_case, folder_case])
FAULTS = pytest.mark.parametrize("fault", [
    requests.exceptions.ReadTimeout("trop tard"),
    requests.exceptions.ConnectionError("coupé"),
    requests.exceptions.ChunkedEncodingError("réponse coupée"),
    {"success": True, "data": {}},  # lot sans sous-résultat
    {"success": True, "data": []},  # forme inattendue
    {"success": False, "error": {"code": 107}},  # requête interrompue
], ids=["delai", "connexion", "coupee", "vide", "forme", "interrompue"])


@CASES
@FAULTS
def test_lost_answer_but_applied_is_checked(case, fault):
    nas, changes, run, module, restored = case()
    repair = break_send(nas, fault)
    run(nas, changes)
    assert changes[0].status == "appliqué" and "vérifié à la relecture" in module.line(changes[0])
    repair()
    back = run(nas, module.rollback_of(changes))
    assert [c.status for c in back] == ["appliqué"] and restored()


@CASES
@FAULTS
@pytest.mark.parametrize("applied", [True, False])
def test_nas_unreadable_after_sending_is_uncertain(case, fault, applied, tmp_path):
    nas, changes, run, module, restored = case()
    repair = break_send(nas, fault, applied=applied, reads_ok=False)
    run(nas, changes)
    assert changes[0].status == "incertain" and module.line(changes[0]).startswith("? ")
    journal = json.loads(module.save_journal(changes, "nas", "application", tmp_path).read_text("utf-8"))
    assert journal["changes"][0]["status"] == "incertain"
    repair()
    # Le retour arrière remet l'état d'avant, que le NAS ait appliqué le changement ou non.
    back = run(nas, module.rollback_of(changes))
    assert [c.status for c in back] == ["appliqué"] and restored()
    assert (back[0].error == ALREADY) is not applied


@CASES
def test_not_applied_after_a_cut_answer_is_a_failure(case):
    nas, changes, run, module, _ = case()
    break_send(nas, requests.exceptions.ChunkedEncodingError("coupé"), applied=False)
    run(nas, changes)
    assert changes[0].status == "échec" and module.rollback_of(changes) == []


@CASES
def test_timeout_not_visible_yet_stays_uncertain(case):
    """Après un délai dépassé, le NAS peut encore appliquer le changement plus tard."""
    nas, changes, run, module, _ = case()
    break_send(nas, requests.exceptions.ReadTimeout("trop tard"), applied=False)
    run(nas, changes)
    assert changes[0].status == "incertain" and len(module.rollback_of(changes)) == 1


@CASES
def test_clear_refusal_stays_a_failure(case):
    nas, changes, run, module, _ = case()
    break_send(nas, {"success": False, "error": {"code": 105}}, applied=False)
    run(nas, changes)
    assert changes[0].status == "échec" and module.rollback_of(changes) == []


@CASES
def test_cut_before_sending_is_a_failure(case):
    nas, changes, run, _, _ = case()

    def cut(*args, **kwargs):
        raise requests.exceptions.ChunkedEncodingError("coupé")

    nas._send = cut
    run(nas, changes + [changes[0].__class__(**{**changes[0].__dict__})])
    assert changes[0].status == "échec" and "interrompu" in changes[0].error


def test_rollback_after_a_gap_undoes_everything():
    """Le NAS garde autre chose que prévu sur le 2e changement : le 1er est annulé quand même."""
    nas = test_apply.Nas({("RelaxTest", "local_user", n): "" for n in "ab"})
    real = nas._send

    def send(api, method, version, params, transport, path=None):
        response = real(api, method, version, params, transport, path)
        if method == "set" and params["permissions"][0]["name"] == "b":
            nas.rights[("RelaxTest", "local_user", "b")] = "r"
        return response

    nas._send = send
    changes = [apply.Change("RelaxTest", "users", n, "", "rw") for n in "ab"]
    apply.apply_changes(nas, changes)
    assert [c.status for c in changes] == ["appliqué", "différent"]
    nas._send = real
    back = apply.apply_changes(nas, apply.rollback_of(changes))
    assert [c.status for c in back] == ["appliqué", "appliqué"] and set(nas.rights.values()) == {""}


def test_uncertain_account_creation_is_disabled_or_ignored():
    for applied in (True, False):
        nas = test_accounts.FakeNas()
        new = accounts.AccountChange("create", "marie", "", None, accounts.Account("", "", True),
                                     password="Solide-123!")
        repair = break_send(nas, requests.exceptions.ReadTimeout("x"), applied=applied, reads_ok=False)
        accounts.apply_account_changes(nas, [new], "Gerant", {"Gerant"})
        assert new.status == "incertain" and new.password == ""
        repair()
        back = accounts.apply_account_changes(nas, accounts.rollback_of([new]), "Gerant", {"Gerant"})
        assert back[0].status == "appliqué"
        assert nas.users["marie"]["expired"] == "now" if applied else "marie" not in nas.users


def test_client_translates_every_network_error(monkeypatch):
    client = DsmClient("nas", verify=False)
    client.sid = "abc"

    def cut(*args, **kwargs):
        raise requests.exceptions.ChunkedEncodingError("coupé")

    monkeypatch.setattr(client, "_send", cut)
    with pytest.raises(DsmError) as caught:
        client.call("SYNO.DSM.Info", "getinfo", version=1)
    assert caught.value.kind == "interrupted"
    client.logout()  # ne lève rien
    assert client.sid is None
