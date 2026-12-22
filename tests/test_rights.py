"""Accès réel : règles vérifiées avec la colonne « Aperçu » de DSM (DS411, 22/12/2026)."""

from relaxnas.rights import access, describe, groups_of

# RelaxTest sur le DS411 après le retour arrière : relaxtest en lecture seule, groupe users en
# lecture seule, administrators en lecture/écriture. DSM affichait alors : Arzu lecture seule,
# Gardien lecture/écriture, relaxtest lecture seule.
USERS = {"RelaxTest": {"relaxtest": "r"}}
GROUPS = {"RelaxTest": {"administrators": "rw", "users": "r", "http": ""}}


def test_matches_dsm_preview():
    assert access("Arzu", "RelaxTest", USERS, GROUPS, ["users"]).right == "r"
    assert access("Gardien", "RelaxTest", USERS, GROUPS, ["administrators", "users"]).right == "rw"
    assert access("relaxtest", "RelaxTest", USERS, GROUPS, ["users"]).right == "r"
    # groupe users à « aucun » : DSM affichait « Pas d'accès » pour Arzu
    assert access("Arzu", "RelaxTest", USERS, {"RelaxTest": {"users": ""}}, ["users"]).right == ""


def test_group_access_is_flagged():
    item = access("Arzu", "RelaxTest", USERS, GROUPS, ["users"])
    assert item.from_groups and item.by_groups == ["users"]
    assert describe(item) == "Accès réel : lecture seule (par le groupe users)"
    own = access("relaxtest", "RelaxTest", USERS, GROUPS, ["users"])
    assert not own.from_groups and describe(own) == "Accès réel : lecture seule"


def test_refusal_wins_everywhere():
    item = access("a", "D", {"D": {"a": "rw"}}, {"D": {"g": "deny"}}, ["g"])
    assert item.right == "deny" and describe(item) == "Accès réel : aucun (refus) (refusé par le groupe g)"
    assert access("a", "D", {"D": {"a": "deny"}}, {"D": {"g": "rw"}}, ["g"]).right == "deny"


def test_widest_right_and_custom():
    assert access("a", "D", {"D": {"a": "r"}}, {"D": {"g": "rw"}}, ["g"]).right == "rw"
    assert access("a", "D", {}, {"D": {"g": "custom"}}, ["g"]).right == "custom"
    assert access("a", "D", {}, {}, []).right == ""


def test_groups_of():
    assert groups_of({}) is None
    assert groups_of({"group_members": {"users": ["a", "b"], "administrators": ["a"]}}) == {
        "a": ["users", "administrators"], "b": ["users"]}
