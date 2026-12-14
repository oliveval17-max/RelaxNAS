"""Tests de la fenêtre GUI (exécutés sous serveur d'affichage virtuel en CI)."""

import pytest

USERS = [{"name": "admin", "expired": "now"}, {"name": "pierre", "expired": "normal"}]
SNAPSHOT = {
    "dsm_info": {"hostname": "nas", "model": "DS411", "version_string": "DSM 6.2.4"},
    "users": {"users": USERS},
    "groups": {"groups": [{"name": "users"}]},
    "shares": {"shares": [{"name": "Photos", "vol_path": "/volume1", "enable_recycle_bin": True}]},
    "share_rights": {"Photos": {"pierre": "r"}},
    "share_group_rights": {"Photos": {"users": "r"}},
}


@pytest.fixture
def root():
    try:
        import customtkinter as ctk

        window = ctk.CTk()
    except Exception:
        pytest.skip("tkinter ou affichage indisponible dans cet environnement")
    yield window
    window.destroy()


def test_gui_app_builds_and_destroys(root):
    from relaxnas.gui import RelaxNasApp

    RelaxNasApp(root)
    root.update_idletasks()


def test_gui_matrix_and_plan(root):
    from relaxnas.gui import RelaxNasApp, is_disabled

    app = RelaxNasApp(root)
    app.load_snapshot(SNAPSHOT)
    root.update_idletasks()
    assert app.disabled_users == {"admin"}
    assert not is_disabled({"expired": "normal"})

    app._select("pierre")
    app.share_switches["Photos"]["rw"].toggle()  # écriture ⇒ lecture cochée aussi
    assert app.desired["users"]["Photos"]["pierre"] == "rw"

    app._on_kind("Groupes")
    app._select("users")
    app.share_switches["Photos"]["r"].toggle()  # retire la lecture du groupe
    labels = [a["label"] for a in app.plan_actions()]
    assert any("pierre" in l and "lecture seule → lecture/écriture" in l for l in labels)
    assert any("groupe users" in l and "→ aucun" in l for l in labels)


def test_change_nas_then_back_keeps_changes(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.last_login = {"host": "192.168.1.6", "port": "", "user": "admin_tool", "https": True, "insecure": True}
    app.load_snapshot(SNAPSHOT)
    app._select("pierre")
    app.share_switches["Photos"]["rw"].toggle()
    app._change_nas()
    root.update_idletasks()
    assert app.ent_host.get() == "192.168.1.6"
    assert app.ent_user.get() == "admin_tool"
    app._screen_matrix()  # bouton « Revenir à … »
    assert app.selected == "pierre"
    assert app.desired["users"]["Photos"]["pierre"] == "rw"
