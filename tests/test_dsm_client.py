"""Garde-fou du client (le cœur de la sécurité) : batterie de cas pièges.

Tout ce qui n'est pas explicitement permis doit être refusé, quelle que soit la forme.
"""

import json

import pytest

from relaxnas import __version__
from relaxnas.dsm_client import (DsmClient, ReadOnlyViolation, check_read_only, is_allowed_account_write,
                                 is_allowed_write)

PERM = "SYNO.Core.Share.Permission"
SHARES = frozenset({"RelaxTest"})
U, G = frozenset({"relaxessai"}), frozenset({"relaxgroupe"})
RW = {"is_readonly": False, "is_writable": True, "is_deny": False, "is_custom": False}


def perm(**over):
    params = {"name": "RelaxTest", "user_group_type": "local_user",
              "permissions": [{"name": "alice", **RW}]}
    params.update(over)
    return params


# ------------------------------------------------------------ lecture seule par défaut

@pytest.mark.parametrize("api,method", [
    ("SYNO.Core.User", "create"), ("SYNO.Core.User", "delete"), ("SYNO.Core.Share", "set"),
    ("SYNO.Core.Share", "delete"), ("SYNO.Core.System", "reboot"), ("SYNO.Core.System", "shutdown"),
    ("SYNO.Core.Upgrade.Server", "download"), ("SYNO.Core.Upgrade", "start"),
    ("SYNO.Core.User", "List"),  # la casse compte : « List » n'est pas « list »
    ("SYNO.Core.User", ""), ("SYNO.Core.User", "list "),
])
def test_everything_but_reading_is_refused_by_default(api, method):
    with pytest.raises(ReadOnlyViolation):
        check_read_only(api, method, {})


def test_reading_and_login_are_allowed():
    check_read_only("SYNO.Core.User", "list")
    check_read_only("SYNO.API.Auth", "login")
    check_read_only("SYNO.Core.Upgrade.Server", "check")


def test_a_permitted_write_is_still_refused_without_write_mode():
    with pytest.raises(ReadOnlyViolation):
        check_read_only(PERM, "set", perm(), allow_write=False, shares=SHARES)
    check_read_only(PERM, "set", perm(), allow_write=True, shares=SHARES)


def test_client_is_read_only_unless_asked():
    client = DsmClient("nas")
    assert client.write_enabled is False and client.writable_users == frozenset()
    with pytest.raises(ReadOnlyViolation):
        client.call(PERM, "set", version=1, params=perm())


# ------------------------------------------------------------ droits des dossiers

@pytest.mark.parametrize("params", [
    perm(name="Photos"),                                   # dossier non autorisé
    perm(name="relaxtest"),                                # casse différente
    perm(name=["RelaxTest"]),                              # liste au lieu d'un nom
    perm(name=None),
    perm(user_group_type="domain_user"),                   # cible non prévue
    perm(user_group_type=["local_user"]),
    perm(permissions=[]),                                  # aucune entrée
    perm(permissions=[{"name": "alice", **RW}, {"name": "bob", **RW}]),  # deux entrées
    perm(permissions=[{"name": "alice", **RW, "is_admin": True}]),        # champ en plus
    perm(permissions=[{"name": "alice", **{**RW, "is_custom": True}}]),   # personnalisé
    perm(permissions=[{"name": "alice", "is_readonly": True, "is_writable": True,
                       "is_deny": False, "is_custom": False}]),           # combinaison inconnue
    perm(permissions=[{"name": "", **RW}]),                # nom vide
    perm(permissions=[{"name": "  ", **RW}]),
    perm(permissions=[{"name": 7, **RW}]),                 # nom non texte
    perm(permissions=[{**RW}]),                            # pas de nom
    perm(permissions="[{"),                                # JSON cassé
    perm(permissions=json.dumps({"name": "alice", **RW})),  # objet au lieu d'une liste
    perm(permissions=["alice"]),
])
def test_share_right_traps(params):
    assert not is_allowed_write(PERM, "set", params, SHARES)
    with pytest.raises(ReadOnlyViolation):
        check_read_only(PERM, "set", params, allow_write=True, shares=SHARES)


def test_share_right_forms_that_pass():
    assert is_allowed_write(PERM, "set", perm(), SHARES)
    assert is_allowed_write(PERM, "set", perm(permissions=json.dumps([{"name": "a", **RW}])), SHARES)
    assert is_allowed_write(PERM, "set", perm(user_group_type="local_group"), SHARES)
    assert not is_allowed_write(PERM, "delete", perm(), SHARES)
    assert not is_allowed_write("SYNO.Core.Share", "set", perm(), SHARES)
    assert not is_allowed_write(PERM, "set", perm(), frozenset())  # aucun dossier autorisé


# ------------------------------------------------------------ comptes et groupes

@pytest.mark.parametrize("api,method,params", [
    ("SYNO.Core.User", "create", {"name": "admin", "password": "x"}),
    ("SYNO.Core.User", "create", {"name": ["relaxessai"], "password": "x"}),
    ("SYNO.Core.User", "create", {"name": "relaxessai", "password": "x", "is_admin": True}),
    ("SYNO.Core.User", "create", {"name": "relaxessai", "password": "x", "send_password": "true"}),
    ("SYNO.Core.User", "set", {"name": "relaxessai", "expired": "never"}),
    ("SYNO.Core.User", "set", {"name": "relaxessai", "expired": ["now"]}),
    ("SYNO.Core.User", "set", {"name": "relaxessai", "new_name": "admin"}),
    ("SYNO.Core.User", "delete", {"name": "relaxessai"}),
    ("SYNO.Core.Group", "create", {"name": "administrators"}),
    ("SYNO.Core.Group", "set", {"name": "relaxgroupe", "new_name": "administrators"}),
    ("SYNO.Core.Group", "delete", {"name": "relaxgroupe"}),
    ("SYNO.Core.Group.Member", "add", {"group": "administrators", "name": ["relaxessai"]}),
    ("SYNO.Core.Group.Member", "add", {"group": "relaxgroupe", "name": ["relaxessai", "admin"]}),
    ("SYNO.Core.Group.Member", "add", {"group": "relaxgroupe", "name": []}),
    ("SYNO.Core.Group.Member", "add", {"group": "relaxgroupe", "name": "[relaxessai"}),
    ("SYNO.Core.Group.Member", "add", {"group": "relaxgroupe", "name": [1]}),
    ("SYNO.Core.Group.Member", "add", {"group": ["relaxgroupe"], "name": ["relaxessai"]}),
    ("SYNO.Core.Group.Member", "add", {"group": "relaxgroupe", "name": ["relaxessai"], "x": 1}),
    ("SYNO.Core.User.Group", "join", {"name": "relaxessai", "join_group": '["administrators"]',
                                      "leave_group": "[]"}),
    ("SYNO.Core.User.Group", "join", {"name": "relaxessai", "join_group": "[]", "leave_group": "[]"}),
    ("SYNO.Core.User.Group", "join", {"name": "relaxessai", "join_group": "nope", "leave_group": "[]"}),
])
def test_account_traps(api, method, params):
    assert not is_allowed_account_write(api, method, params, U, G)
    with pytest.raises(ReadOnlyViolation):
        check_read_only(api, method, params, allow_write=True, users=U, groups=G)


def test_administrators_refused_even_if_listed_as_authorized():
    groups = frozenset({"relaxgroupe", "administrators"})
    assert not is_allowed_account_write("SYNO.Core.Group.Member", "add",
                                        {"group": "administrators", "name": ["relaxessai"]}, U, groups)
    assert not is_allowed_account_write("SYNO.Core.User.Group", "join",
                                        {"name": "relaxessai", "join_group": ["administrators"],
                                         "leave_group": []}, U, groups)


def test_accounts_refused_without_authorized_names():
    with pytest.raises(ReadOnlyViolation):
        check_read_only("SYNO.Core.User", "set", {"name": "relaxessai", "description": "x"},
                        allow_write=True)


def test_user_agent_follows_version():
    assert DsmClient("nas").session.headers["User-Agent"] == f"RelaxNAS/{__version__}"
