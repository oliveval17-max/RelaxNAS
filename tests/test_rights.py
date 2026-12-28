"""Accès réel : règles vérifiées avec la colonne « Aperçu » de DSM (DS411, 22/12/2026)."""

from relaxnas.rights import access, describe, groups_of

# RelaxTest sur le DS411 après le retour arrière : relaxtest en lecture seule, groupe users en
# lecture seule, administrators en lecture/écriture. DSM affichait alors : Alice lecture seule,
# Gerant lecture/écriture, relaxtest lecture seule.
USERS = {"RelaxTest": {"relaxtest": "r"}}
GROUPS = {"RelaxTest": {"administrators": "rw", "users": "r", "http": ""}}


def test_matches_dsm_preview():
    assert access("Alice", "RelaxTest", USERS, GROUPS, ["users"]).right == "r"
    assert access("Gerant", "RelaxTest", USERS, GROUPS, ["administrators", "users"]).right == "rw"
    assert access("relaxtest", "RelaxTest", USERS, GROUPS, ["users"]).right == "r"
    # groupe users à « aucun » : DSM affichait « Pas d'accès » pour Alice
    assert access("Alice", "RelaxTest", USERS, {"RelaxTest": {"users": ""}}, ["users"]).right == ""


def test_group_access_is_flagged():
    item = access("Alice", "RelaxTest", USERS, GROUPS, ["users"])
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


from relaxnas.rights import members_of, set_access

MEMBERS = {"Alice": ["users"], "Chloe": ["users"], "Bob": ["users"],
           "Gerant": ["administrators", "users"], "guest": ["users"]}


def matrices():
    return {"Compta": {}}, {"Compta": {"administrators": "rw", "users": "r"}}


def test_restrict_folder_to_one_person_choice_a():
    users, groups = matrices()
    for name in ("Alice", "Chloe"):  # « seul Bob »
        set_access("Compta", name, "", users, groups, MEMBERS, skip={"guest"})
    set_access("Compta", "Bob", "rw", users, groups, MEMBERS, skip={"guest"})
    assert groups["Compta"] == {"administrators": "rw", "users": ""}  # jamais de refus
    assert users["Compta"] == {"Alice": "", "Chloe": "", "Bob": "rw"}
    real = {n: access(n, "Compta", users, groups, g).right for n, g in MEMBERS.items()}
    assert real == {"Alice": "", "Chloe": "", "Bob": "rw", "Gerant": "rw", "guest": ""}


def test_others_keep_access_when_group_steps_back():
    users, groups = matrices()
    set_access("Compta", "Alice", "", users, groups, MEMBERS)
    assert users["Compta"]["Chloe"] == "r" and users["Compta"]["Bob"] == "r"
    assert "Gerant" not in users["Compta"]  # administrateur : déjà couvert


def test_more_access_leaves_group_alone():
    users, groups = matrices()
    set_access("Compta", "Alice", "rw", users, groups, MEMBERS)
    assert groups["Compta"]["users"] == "r" and users["Compta"] == {"Alice": "rw"}
    set_access("Compta", "Chloe", "r", users, groups, MEMBERS)  # déjà par le groupe
    assert "Chloe" not in users["Compta"]


def test_refusal_is_never_changed_here():
    import pytest

    users, groups = {"Compta": {"Alice": "deny"}}, {"Compta": {}}
    with pytest.raises(ValueError):
        set_access("Compta", "Alice", "r", users, groups, MEMBERS)


def test_members_of():
    assert members_of({"a": ["g", "h"], "b": ["g"]}) == {"g": ["a", "b"], "h": ["a"]}


def test_removing_someone_never_touches_a_system_group():
    from relaxnas.rights import set_access

    users, groups = {"Photos": {"bob": "rw"}}, {"Photos": {"http": "r", "famille": "r"}}
    set_access("Photos", "bob", "", users, groups, {"bob": ["http", "famille"]})
    assert groups["Photos"] == {"http": "r", "famille": ""}


# --- Qui perd un accès : dit dans le plan, avant d'appliquer (R5)

def losses(users, groups, change, skip=frozenset(), memberships=MEMBERS, read=("users", "administrators")):
    """Phrases du plan après `change(users, groups)` sur les droits de Compta."""
    from relaxnas.apply import access_losses, changes_from

    current = {"users": users, "groups": groups}
    desired = {k: {s: dict(m) for s, m in v.items()} for k, v in current.items()}
    change(desired["users"], desired["groups"])
    return access_losses(changes_from(current, desired), current, memberships, skip, set(read))


def test_losses_name_the_disabled_account_and_the_person_removed():
    users, groups = matrices()
    assert losses(users, groups, lambda u, g: set_access(
        "Compta", "Alice", "", u, g, MEMBERS, skip={"guest"}), {"guest"}) == [
        "Compta : plus aucun accès pour Alice, guest (désactivé)."]


def test_losses_name_an_administrator_only_if_really_concerned():
    users, groups = {"Compta": {}}, {"Compta": {"users": "r"}}  # administrators sans droit ici
    remove = lambda u, g: set_access("Compta", "Alice", "", u, g, MEMBERS)  # noqa: E731
    assert losses(users, groups, remove) == ["Compta : plus aucun accès pour Alice, Gerant (administrateur)."]
    groups["Compta"]["administrators"] = "rw"
    assert losses(users, groups, remove) == ["Compta : plus aucun accès pour Alice."]


def test_losses_when_a_group_is_unticked():
    users, groups = {"Compta": {"Bob": "r"}}, {"Compta": {"administrators": "rw", "users": "rw"}}
    assert losses(users, groups, lambda u, g: g["Compta"].update(users="")) == [
        "Compta : plus aucun accès pour Alice, Chloe, guest.",
        "Compta : lecture seule désormais pour Bob."]


def test_no_loss_no_line():
    users, groups = matrices()
    assert losses(users, groups, lambda u, g: u["Compta"].update(Alice="rw")) == []
    users = {"Compta": {"Alice": "r"}}  # droit personnel retiré, mais le groupe donne le même accès
    assert losses(users, groups, lambda u, g: u["Compta"].update(Alice="")) == []
    assert losses(users, {"Compta": {"vide": "r"}}, lambda u, g: g["Compta"].update(vide=""),
                  read=("vide",)) == []


def test_unknown_members_or_rights_are_said():
    users, groups = matrices()
    untick = lambda u, g: g["Compta"].update(users="")  # noqa: E731
    assert "membres non connus pour users" in losses(users, groups, untick, memberships=None, read=())[0]
    lines = losses({}, groups, untick)
    assert lines == ["Compta : droits pas tous lus, impossible de dire qui perdra son accès."]
