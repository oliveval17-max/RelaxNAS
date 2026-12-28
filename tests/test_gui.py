"""Tests de la fenêtre GUI (exécutés sous serveur d'affichage virtuel en CI)."""

import pytest

from relaxnas.dossier import files_dir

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
    app._on_view("Droits des dossiers")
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
    app._on_view("Droits des dossiers")
    app._select("pierre")
    app.share_switches["Photos"]["rw"].toggle()
    app._change_nas()
    root.update_idletasks()
    assert app.ent_host.get() == "192.168.1.6"
    assert app.ent_user.get() == "admin_tool"
    app._screen_matrix()  # bouton « Revenir à … »
    assert app.selected == "pierre"
    assert app.desired["users"]["Photos"]["pierre"] == "rw"


def test_gui_security_tab(root):
    from relaxnas.gui import RelaxNasApp

    snapshot = dict(SNAPSHOT, terminal={"enable_ssh": False, "enable_telnet": True})
    app = RelaxNasApp(root)
    app.load_snapshot(snapshot)
    app._on_view("Droits des dossiers")
    app._on_view("Bilan de sécurité")
    root.update_idletasks()
    assert app.view == "security"
    statuses = {f.id: f.status for f in app.findings}
    assert statuses["telnet"] == "risk"
    assert statuses["account_admin"] == "ok"
    app._on_view("Droits des dossiers")
    assert app.view == "rights" and "Photos" in app.share_switches


def test_tooltip_shows_and_hides(root):
    import customtkinter as ctk

    from relaxnas.gui import tip

    button = ctk.CTkButton(root, text="x")
    button.pack()
    root.update()
    tooltip = tip(button, "Aide")._relax_tooltip
    tooltip._show()
    assert tooltip.window is not None
    tooltip._hide()
    assert tooltip.window is None


@pytest.mark.parametrize("from_bottom", [60, 20])  # 20 : la fenêtre déborde de l'écran
def test_long_tooltip_stays_on_screen(root, from_bottom):
    from relaxnas.audit import check_2fa
    from relaxnas.gui import Tooltip, tk

    # « ? » placé tout en bas de l'écran : la bulle doit passer au-dessus.
    root.geometry(f"300x60+0+{root.winfo_screenheight() - from_bottom}")
    label = tk.Label(root, text="?")
    label.pack(side="bottom")
    root.update()
    tooltip = Tooltip(label, check_2fa({}).help)
    tooltip._show()
    tooltip.window.update()
    top = tooltip.window.winfo_rooty()
    assert top >= 0
    assert top + tooltip.window.winfo_height() <= root.winfo_screenheight()
    tooltip._hide()


def test_gui_stops_after_two_wrong_passwords(root):
    from relaxnas.dsm_client import DsmError
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root, host="nas", user="bob")
    app._pending = ("nas", "bob")
    wrong = DsmError("Compte inexistant ou mot de passe incorrect", code=400)
    app._on_loaded(None, wrong)
    assert "Il te reste 1 essai" in app.lbl_status.cget("text")
    assert app.btn_connect.cget("state") == "normal"
    app._on_loaded(None, wrong)
    assert "s'arrête" in app.lbl_status.cget("text")
    assert app.btn_connect.cget("state") == "disabled"
    # autre compte : le bouton redevient utilisable
    app.ent_user.delete(0, "end")
    app.ent_user.insert(0, "alice")
    app._refresh_connect_button()
    assert app.btn_connect.cget("state") == "normal"


def test_gui_shows_unencrypted_note(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app._pending = ("nas", "bob")
    app._on_loaded(SNAPSHOT, None, "Connexion en HTTP (port 5000)")
    assert app.connection_note.startswith("Connexion en HTTP")


def test_help_window_and_wording(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    win = app.show_help()
    root.update_idletasks()
    assert win.winfo_exists()
    win.destroy()
    app.load_snapshot(SNAPSHOT)
    app._on_view("Droits des dossiers")
    root.update_idletasks()
    assert "(s)" not in app.lbl_changed.cget("text")
    app._on_view("Bilan de sécurité")
    root.update_idletasks()


def test_gui_saves_report(root, monkeypatch, tmp_path):
    from relaxnas import gui

    pytest.importorskip("fpdf")
    shown, target = [], tmp_path / "rapport.pdf"
    monkeypatch.setattr(gui.messagebox, "showinfo", lambda title, text: shown.append(title))
    monkeypatch.setattr(gui.messagebox, "showerror", lambda title, text: shown.append(title))
    app = gui.RelaxNasApp(root)
    app.load_snapshot(SNAPSHOT)
    app._on_view("Droits des dossiers")
    app._on_view("Bilan de sécurité")

    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **kw: "")
    app._save_report()  # annulé : rien n'est écrit, aucun message
    assert shown == [] and not target.exists()

    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **kw: str(target))
    app._save_report()
    assert shown == ["Rapport enregistré"] and target.read_bytes().startswith(b"%PDF-")

    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **kw: str(tmp_path))
    app._save_report()  # écriture impossible (ici, un dossier)
    assert shown[-1] == "Rapport non enregistré"


def _fill_login(app, host, port=""):
    for entry, value in ((app.ent_host, host), (app.ent_port, port),
                         (app.ent_user, "bob"), (app.ent_pass, "secret")):
        entry.delete(0, "end")
        entry.insert(0, value)


def test_gui_understands_address_with_port(root, monkeypatch):
    from relaxnas import gui

    asked = []

    class Thread:
        def __init__(self, target, daemon):
            self.start = target

    def fake_find(host, **kw):
        asked.append((host, kw["port"], kw["scheme"]))
        raise gui.DsmError("fin de l'essai")

    monkeypatch.setattr(gui.threading, "Thread", Thread)
    monkeypatch.setattr(gui, "find_nas", fake_find)
    app = gui.RelaxNasApp(root)
    for text in ("192.168.1.6:5001", "https://192.168.1.6:5001/"):
        _fill_login(app, text)
        app._connect()
        root.update()
        assert "fin de l'essai" in app.lbl_status.cget("text")
    assert asked == [("192.168.1.6", 5001, None), ("192.168.1.6", 5001, "https")]


def test_gui_explains_bad_address_and_stays_usable(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    _fill_login(app, "192.168.1.600")
    app._connect()
    assert "quatre nombres" in app.lbl_status.cget("text")
    assert app.btn_connect.cget("state") == "normal"


def test_gui_unexpected_error_unlocks_the_window(root, monkeypatch):
    from relaxnas import gui

    class Thread:
        def __init__(self, target, daemon):
            self.start = target

    def broken(*args, **kw):
        raise ValueError("imprévu")

    monkeypatch.setattr(gui.threading, "Thread", Thread)
    monkeypatch.setattr(gui, "find_nas", broken)
    app = gui.RelaxNasApp(root)
    _fill_login(app, "192.168.1.6")
    app._connect()
    root.update()
    assert "Erreur inattendue" in app.lbl_status.cget("text")
    assert app.btn_connect.cget("state") == "normal"


def test_gui_opens_first_active_account_and_names_the_real_button(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(SNAPSHOT)  # « admin », désactivé, est le premier de la liste
    assert app.view == "accounts" and app.acc_selected == "pierre"  # premier onglet : Comptes
    app._on_view("Droits des dossiers")
    assert app.selected == "pierre"
    app._on_kind("Groupes")
    assert app.selected == "users"
    import relaxnas.gui as gui
    source = open(gui.__file__, encoding="utf-8").read()
    assert "Voir le plan" not in source


def test_gui_locks_refusal_and_custom_rights(root):
    from relaxnas.gui import RelaxNasApp

    snapshot = dict(SNAPSHOT, share_rights={"Photos": {"pierre": "deny"}})
    app = RelaxNasApp(root)
    app.load_snapshot(snapshot)
    app._on_view("Droits des dossiers")
    app._select("pierre")
    root.update_idletasks()
    boxes = app.share_switches["Photos"]
    assert boxes["r"].cget("state") == "disabled" and boxes["rw"].cget("state") == "disabled"
    assert app.share_notes["Photos"].cget("text") == "pas d'accès"
    assert "refus" in app.share_notes["Photos"]._relax_tooltip.text
    assert app.plan_actions() == []


def test_gui_write_mode_applies_only_on_test_share(root, monkeypatch, tmp_path):
    from relaxnas import gui
    from tests.test_apply import Nas

    monkeypatch.chdir(tmp_path)
    snapshot = dict(SNAPSHOT, shares={"shares": [{"name": "Photos"}, {"name": "RelaxTest"}]},
                    share_rights={"Photos": {"pierre": "r"}, "RelaxTest": {"pierre": ""}})
    app = gui.RelaxNasApp(root)
    app.load_snapshot(snapshot)
    app._on_view("Droits des dossiers")
    app.endpoint = {"host": "nas", "port": 5001, "scheme": "https", "verify": False, "account": "bob"}
    assert app.var_write.get() is False and "lecture seule" in root.title()

    app.desired["users"]["Photos"]["pierre"] = "rw"
    app.desired["users"]["RelaxTest"]["pierre"] = "rw"
    app.var_write.set(True)
    app._on_write_mode()
    assert "mode écriture" in root.title()
    win = gui.ctk.CTkToplevel(root)
    text = gui.ctk.CTkTextbox(win)
    allowed = app._write_section(win, text)
    assert [c.share for c in allowed] == ["RelaxTest"]
    assert "dossier non autorisé" in text.get("1.0", "end")

    nas = Nas({("RelaxTest", "local_user", "pierre"): ""})
    nas.api_info = lambda names: {}
    nas.login = lambda account, password: None
    monkeypatch.setattr(gui, "DsmClient", lambda *a, **kw: nas)
    app._run_apply(allowed, "application", "secret", win)
    root.update()
    assert allowed[0].status == "appliqué"
    assert nas.rights[("RelaxTest", "local_user", "pierre")] == "rw"
    assert app.current["users"]["RelaxTest"]["pierre"] == "rw"
    assert app.current["users"]["Photos"]["pierre"] == "r"  # jamais touché
    assert list(files_dir().glob("relaxnas_journal_*.json")) and list(files_dir().glob("relaxnas_snapshot_*.json"))


def test_gui_shows_real_access_through_groups(root):
    from relaxnas.gui import RelaxNasApp

    snapshot = dict(SNAPSHOT, group_members={"users": ["pierre"]},
                    share_rights={"Photos": {"pierre": ""}},
                    share_group_rights={"Photos": {"users": "r"}})
    app = RelaxNasApp(root)
    app.load_snapshot(snapshot)
    app._on_view("Droits des dossiers")
    app._select("pierre")
    label = app.share_access["Photos"]
    assert label.cget("text") == "Accès réel : lecture seule (par le groupe users)"
    app.share_switches["Photos"]["rw"].select()
    app._on_toggle("Photos", "rw")  # coché ici : l'accès réel suit, avant application
    assert label.cget("text") == "Accès réel : lecture et écriture"


FOLDER_SNAPSHOT = dict(
    SNAPSHOT,
    users={"users": [{"name": n} for n in ("Alice", "Gerant", "Bob")]},
    groups={"groups": [{"name": "administrators"}, {"name": "users"}]},
    group_members={"administrators": ["Gerant"], "users": ["Alice", "Gerant", "Bob"]},
    shares={"shares": [{"name": "Compta"}, {"name": "Photos"}]},
    share_rights={"Compta": {}, "Photos": {}},
    share_group_rights={"Compta": {"administrators": "rw", "users": "r"}, "Photos": {"users": "rw"}},
)


def test_gui_folder_view_shows_disabled_admin(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(dict(
        FOLDER_SNAPSHOT,
        users={"users": [{"name": "admin", "expired": "now"}, {"name": "Gerant"},
                         {"name": "guest", "expired": "now"}]},
        group_members={"administrators": ["admin", "Gerant"], "users": ["admin", "Gerant", "guest"]},
    ))
    app._on_view("Droits des dossiers")
    app._on_mode("Par dossier")
    assert app.people_notes["admin"].cget("text") == "administrateur · désactivé"
    assert app.people_notes["Gerant"].cget("text") == "administrateur"
    assert app.people_notes["guest"].cget("text") == "désactivé"


def test_gui_folder_view_restricts_with_choice_a(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(FOLDER_SNAPSHOT)
    app._on_view("Droits des dossiers")
    app._on_mode("Par dossier")
    assert app.mode == "folder" and app.folder == "Compta"
    assert app.lbl_title.cget("text") == "Qui a accès à Compta"
    gardien = app.people_switches["Gerant"]
    assert gardien["r"].cget("state") == "disabled"  # administrateur verrouillé
    assert app.people_notes["Gerant"].cget("text") == "administrateur"

    app.people_switches["Alice"]["r"].deselect()
    app._on_person_toggle("Alice", "r")  # Alice n'a plus accès à Compta
    assert app.desired["groups"]["Compta"]["users"] == ""
    assert app.desired["users"]["Compta"]["Bob"] == "r"  # Bob garde son accès
    assert app.people_access["Alice"].cget("text") == "Accès réel : aucun"
    assert app.people_access["Bob"].cget("text") == "Accès réel : lecture seule"
    labels = [a["label"] for a in app.plan_actions()]
    assert any("groupe users" in label for label in labels) and len(labels) == 2


def test_gui_links_between_the_two_doors(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(FOLDER_SNAPSHOT)
    app._on_view("Droits des dossiers")
    assert app.mode == "person" and app.selected == "Alice"
    app._select_folder("Photos")  # clic sur le nom du dossier
    assert app.mode == "folder" and app.folder == "Photos"
    app._select("Bob", "users")  # clic sur le nom de la personne
    assert app.mode == "person" and app.selected == "Bob"
    assert app.lbl_title.cget("text") == "Ce que peut ouvrir Bob"


def test_gui_verified_by_me(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(SNAPSHOT)
    app._on_view("Droits des dossiers")
    target = next((f for f in app.findings if f.status in ("warn", "unknown")), None)
    if target is None:
        pytest.skip("aucun point à vérifier dans ces données")
    app._on_view("Bilan de sécurité")
    app._toggle_verified(target)
    assert next(f for f in app.findings if f.id == target.id).status == "verified"
    app._toggle_verified(next(f for f in app.findings if f.id == target.id))
    assert next(f for f in app.findings if f.id == target.id).status == target.status


def test_gui_authorize_folder_one_by_one(root, monkeypatch):
    from relaxnas import gui

    app = gui.RelaxNasApp(root)
    app.load_snapshot(FOLDER_SNAPSHOT)
    app._on_view("Droits des dossiers")
    app.var_write.set(True)
    app._on_write_mode()
    app._on_mode("Par dossier")
    assert app.folder == "Compta" and app.var_authorized.get() is False
    app.desired["groups"]["Compta"]["users"] = ""
    win = gui.ctk.CTkToplevel(root)
    assert app._write_section(win, gui.ctk.CTkTextbox(win)) == []  # pas encore autorisé

    monkeypatch.setattr(gui.messagebox, "askyesno", lambda *a: False)
    app.var_authorized.set(True)
    app._on_authorize()  # refusé dans la fenêtre de confirmation
    assert "Compta" not in app.authorized_shares and app.var_authorized.get() is False

    monkeypatch.setattr(gui.messagebox, "askyesno", lambda *a: True)
    app.var_authorized.set(True)
    app._on_authorize()
    assert "Compta" in app.authorized_shares
    assert [c.share for c in app._write_section(win, gui.ctk.CTkTextbox(win))] == ["Compta"]

    app._select_folder("Photos")
    assert app.var_authorized.get() is False  # chaque dossier séparément
    app.load_snapshot(FOLDER_SNAPSHOT)
    app._on_view("Droits des dossiers")
    assert app.authorized_shares == {"RelaxTest"}  # nouvelle lecture : tout est retiré


def test_gui_accounts_tab_new_user_and_plan(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(dict(FOLDER_SNAPSHOT, groups={"groups": [
        {"name": "administrators"}, {"name": "users"}, {"name": "compta"}]},
        group_members={"administrators": ["Gerant"], "users": ["Alice", "Gerant", "Bob"], "compta": []}))
    app._on_view("Comptes")
    root.update_idletasks()
    assert app.acc_selected == "Alice"
    app.acc_desc.insert(0, "Compta ")
    app._acc_on_edit()
    assert app.lbl_changed.cget("text") == "1 changement prévu"

    app._acc_select(None)
    app.new_name.insert(0, "marie")
    app._acc_generate()  # remplit les deux champs, en clair
    assert app.new_pwd.get() == app.new_pwd2.get() and app.new_pwd.cget("show") == ""
    app._acc_toggle_show()
    assert app.new_pwd.cget("show") == "•"
    app.new_boxes["compta"].set(True)
    app.new_boxes["administrators"].set(True)  # case verrouillée : ignorée
    app._acc_add_new()
    assert app.acc_selected == "marie" and "marie" in app.acc_buttons
    labels = [c.label() for c in app.account_plan()]
    assert "Nouveau compte « marie » (activé)" in labels
    assert "marie : entre dans le groupe compta" in labels
    assert not any("administrators" in l for l in labels)

    app._acc_select(None)
    app.new_name.insert(0, "Alice")
    app.new_pwd.insert(0, "x")
    app.new_pwd2.insert(0, "x")
    app._acc_add_new()
    assert "existe déjà" in app.new_error.cget("text")


def test_gui_accounts_admin_switch_locked(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(FOLDER_SNAPSHOT)
    app._on_view("Droits des dossiers")
    app._on_view("Comptes")
    app._acc_select("Gerant")
    root.update_idletasks()
    assert "Administrateur" in app.acc_main.winfo_children()[0].winfo_children()[1].cget("text")


def test_gui_hides_http_group(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(dict(FOLDER_SNAPSHOT, groups={"groups": [
        {"name": "administrators"}, {"name": "http"}, {"name": "users"}]}))
    assert "http" not in app.entities["groups"] and "http" not in app.acc_groups
    assert "administrators" in app.acc_groups  # reste visible (verrouillé) : on voit qui est admin


def test_right_click_menu_in_fields(root, monkeypatch):
    import tkinter as tk

    from relaxnas.gui import RelaxNasApp

    shown = []
    monkeypatch.setattr(tk.Menu, "tk_popup", lambda self, x, y: shown.append(
        [self.entrycget(i, "label") for i in range(self.index("end") + 1)
         if self.type(i) == "command"]))
    app = RelaxNasApp(root)
    app.load_snapshot(FOLDER_SNAPSHOT)
    app._acc_select(None)
    root.update()
    for field in (app.new_name, app.new_pwd):
        field._entry.event_generate("<Button-3>", x=5, y=5)
    assert shown[0] == ["Couper", "Copier", "Coller", "Tout sélectionner"]
    assert shown[1] == ["Coller", "Tout sélectionner"]  # mot de passe masqué : pas de copie
    app._acc_generate()  # affiché en clair : copie possible
    app.new_pwd._entry.event_generate("<Button-3>", x=5, y=5)
    assert shown[2][:2] == ["Couper", "Copier"]


def test_help_starts_with_what_stays_in_dsm(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    assert "Avant RelaxNAS" in app.HELP_BEFORE[0] and "efface" in app.HELP_BEFORE[1]
    assert [t for t, _ in app.HELP_STEPS][:5] == ["Se connecter", "Comptes", "Dossiers",
                                                  "Droits des dossiers", "Préparer, puis appliquer"]
    assert any("Centre des journaux" in tip for tip in app.HELP_TIPS)
    app.show_help().destroy()


def test_help_at_start_can_be_turned_off(root):
    from relaxnas import settings
    from relaxnas.gui import RelaxNasApp

    assert settings.load()["help_at_start"] is True  # par défaut : affichée au démarrage
    app = RelaxNasApp(root)
    win = app.show_help()
    assert app.var_help_at_start.get() is False
    app.var_help_at_start.set(True)
    settings.save(help_at_start=not app.var_help_at_start.get())
    assert settings.load()["help_at_start"] is False
    win.destroy()
    assert "te guide et prend le relais à partir de l'étape 1" in app.HELP_BEFORE[1]


def test_gui_new_group_with_members(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(dict(FOLDER_SNAPSHOT, groups={"groups": [
        {"name": "administrators"}, {"name": "users"}, {"name": "http"}]},
        group_members={"administrators": ["Gerant"], "users": ["Alice", "Gerant", "Bob"]}))
    app._acc_select(("group", None))
    root.update_idletasks()
    app.newg_name.insert(0, "Users")
    app._acc_add_new_group()
    assert "existe déjà" in app.newg_error.cget("text")
    app.newg_name.delete(0, "end")
    app.newg_name.insert(0, "famille")
    app.newg_desc.insert(0, "Toute la famille")
    app.newg_boxes["Alice"].set(True)
    app._acc_add_new_group()
    assert app.acc_selected == ("group", "famille") and ("group", "famille") in app.acc_buttons
    assert ("group", "http") not in app.acc_buttons
    labels = [c.label() for c in app.account_plan()]
    assert labels == ["Nouveau groupe « famille » (Toute la famille)", "Alice : entre dans le groupe famille"]
    app.grp_boxes["Bob"].set(True)  # case cochée dans la fiche du nouveau groupe
    app._acc_on_group_edit()
    assert "Bob : entre dans le groupe famille" in [c.label() for c in app.account_plan()]
    app._acc_select(("group", "administrators"))
    assert app.grp_desc is None  # groupe de DSM : texte, pas de champ grisé


def test_gui_accounts_people_groups_switch(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(dict(FOLDER_SNAPSHOT, groups={"groups": [
        {"name": "administrators"}, {"name": "users"}, {"name": "compta"}]}))
    app._on_view("Comptes")
    assert app.acc_seg.get() == "Personnes" and app.btn_acc_new.cget("text") == "+ Nouvel utilisateur"
    assert "Alice" in app.acc_buttons and ("group", "compta") not in app.acc_buttons
    assert app.btn_acc_new.cget("fg_color") == "transparent"
    app._acc_on_kind("Groupes")
    assert app.acc_selected == ("group", "administrators") and app.btn_acc_new.cget("text") == "+ Nouveau groupe"
    assert ("group", "compta") in app.acc_buttons and "Alice" not in app.acc_buttons
    app._acc_new()  # formulaire de création : le bouton passe en orange
    assert app.acc_selected == ("group", None) and app.btn_acc_new.cget("fg_color") == app.C["ACCENT"]
    app._acc_on_kind("Personnes")
    assert app.acc_selected == "Alice" and app.acc_seg.get() == "Personnes"


def test_gui_group_description_unreadable_on_dsm6(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(dict(FOLDER_SNAPSHOT, groups={"groups": [
        {"name": n, "description": ""} for n in ("administrators", "users", "famille")]}))
    app._acc_select(("group", "famille"))
    root.update_idletasks()
    assert app.grp_desc is None
    import customtkinter as ctk

    def labels(widget):
        for child in widget.winfo_children():
            if isinstance(child, ctk.CTkLabel):
                yield child.cget("text")
            yield from labels(child)

    texts = list(labels(app.acc_main))
    assert any("Non lue" in t and "Groupe → famille → Modifier" in t for t in texts)
    app.grp_boxes["Alice"].set(True)
    app._acc_on_group_edit()  # les membres restent modifiables
    assert [c.label() for c in app.account_plan()] == ["Alice : entre dans le groupe famille"]


def test_gui_folders_tab(root):
    from relaxnas.gui import RelaxNasApp

    snap = dict(FOLDER_SNAPSHOT)
    snap["shares"] = {"shares": [{"name": "RelaxTest", "desc": "Essai", "vol_path": "/volume1",
                                  "enable_recycle_bin": True, "recycle_bin_admin_only": True}]}
    app = RelaxNasApp(root)
    app.load_snapshot(snap)
    app._on_view("Dossiers")
    root.update_idletasks()
    from relaxnas.gui import VIEWS
    VIEWS_ORDER = VIEWS.values()
    assert list(VIEWS_ORDER) == ["Comptes", "Dossiers", "Droits des dossiers", "Bilan de sécurité"]
    assert app.fold_selected == "RelaxTest"
    app.fold_desc.delete(0, "end")
    app.fold_desc.insert(0, "Essai 2")
    app._fold_on_edit()
    assert app.lbl_changed.cget("text") == "1 changement prévu"
    app._fold_select(None)
    app.fold_name.insert(0, "homes")
    app._fold_add_new()
    assert "réservé" in app.fold_error.cget("text")
    app.fold_name.delete(0, "end")
    app.fold_name.insert(0, "Photos de famille")
    app._fold_add_new()
    assert app.fold_selected == "Photos de famille"
    assert [c.label() for c in app.folder_plan()] == [
        "Nouveau dossier « Photos de famille » sur /volume1", "RelaxTest : description « Essai » → « Essai 2 »"]


def test_gui_created_folder_shows_badge_and_counts(root):
    from relaxnas.folders import Folder, FolderChange
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(FOLDER_SNAPSHOT)
    before = len(app.shares)
    change = FolderChange("create", "Docs", None, Folder("", "/volume1"), status="appliqué",
                          read_back=Folder("", "/volume1", True, True, False),
                          rights={"users": {}, "groups": {"administrators": "rw"}})
    app._folders_applied([change])
    app._refresh_stats()
    share = next(s for s in app.shares if s["name"] == "Docs")
    assert share["enable_recycle_bin"] is True and len(app.shares) == before + 1
    assert app.current["groups"]["Docs"] == {"administrators": "rw"}
    texts = [w.cget("text") for chip in app.stats_bar.winfo_children() for w in chip.winfo_children()]
    assert str(before + 1) in texts


def test_rights_view_shows_which_view_is_active(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(FOLDER_SNAPSHOT)
    app._on_view("Droits des dossiers")
    assert app.lbl_mode.cget("text").startswith("VUE PAR PERSONNE")
    app._on_mode("Par dossier")
    assert app.lbl_mode.cget("text").startswith("VUE PAR DOSSIER")
    app._select("Alice", "users")  # lien vers la vue par personne
    assert app.lbl_mode.cget("text").startswith("VUE PAR PERSONNE")


def test_gui_uncertain_change_keeps_journal_and_offers_rollback(root, monkeypatch, tmp_path):
    """Réponse perdue, NAS illisible, déconnexion qui échoue : journal écrit, retour proposé."""
    import json

    import requests

    from relaxnas import gui
    from relaxnas.apply import Change
    from tests.test_apply import Nas
    from tests.test_envoi import break_send

    monkeypatch.chdir(tmp_path)
    app = gui.RelaxNasApp(root)
    app.load_snapshot(SNAPSHOT)
    app.endpoint = {"host": "nas", "port": 5001, "scheme": "https", "verify": False, "account": "bob"}
    nas = Nas({("RelaxTest", "local_user", "pierre"): ""})
    nas.api_info = lambda names: {}
    nas.login = lambda account, password: None

    def logout():
        raise RuntimeError("déconnexion impossible")

    nas.logout = logout
    break_send(nas, requests.exceptions.ReadTimeout("trop tard"), reads_ok=False)
    monkeypatch.setattr(gui, "DsmClient", lambda *a, **kw: nas)
    changes = [Change("RelaxTest", "users", "pierre", "", "rw")]
    app._run_apply(changes, "application", "secret", gui.ctk.CTkToplevel(root))
    root.update()

    journal = json.loads(next(files_dir().glob("relaxnas_journal_*.json")).read_text("utf-8"))
    assert journal["changes"][0]["status"] == "incertain"

    def walk(widget):
        yield widget
        for child in widget.winfo_children():
            yield from walk(child)

    result = [w for w in root.winfo_children() if isinstance(w, gui.ctk.CTkToplevel)][-1]
    widgets = list(walk(result))
    assert any(isinstance(w, gui.ctk.CTkButton) and w.cget("text") == "Revenir en arrière" for w in widgets)
    text = next(w for w in widgets if isinstance(w, gui.ctk.CTkTextbox)).get("1.0", "end")
    assert "ne sait pas si le NAS l'a appliqué" in text


def test_gui_unread_folder_is_locked_and_said(root):
    """Droits non lus : cases verrouillées et « non lu », jamais « aucun »."""
    from relaxnas.gui import RelaxNasApp

    snapshot = dict(FOLDER_SNAPSHOT, share_group_rights={"Compta": {"users": "r"}})  # Photos non lu
    app = RelaxNasApp(root)
    app.load_snapshot(snapshot)
    app._on_view("Droits des dossiers")
    app._select("users", "groups")
    assert app.share_switches["Photos"]["r"].cget("state") == "disabled"
    assert app.share_notes["Photos"].cget("text") == "non lu"
    assert app.share_switches["Compta"]["r"].cget("state") == "normal"
    app._select("Alice", "users")
    assert app.share_access["Photos"].cget("text") == ""  # accès réel inconnu
    assert app.share_access["Compta"].cget("text") != ""
    app._select_folder("Photos")
    assert app.people_switches["Alice"]["r"].cget("state") == "disabled"
    assert app.people_notes["Alice"].cget("text") == "non lu"
    assert app.people_access["Alice"].cget("text") == ""


def test_gui_administrators_rights_are_locked(root):
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    app.load_snapshot(FOLDER_SNAPSHOT)
    app._on_view("Droits des dossiers")
    app._select("administrators", "groups")
    boxes = app.share_switches["Compta"]
    assert boxes["r"].cget("state") == "disabled" and boxes["rw"].cget("state") == "disabled"
    assert boxes["rw"].get() == 1  # le droit reste visible
    assert app.share_notes["Compta"].cget("text") == "géré par DSM"
    app._select("users", "groups")
    assert app.share_switches["Compta"]["r"].cget("state") == "normal"
    assert app.share_notes["Compta"].cget("text") == ""


def test_gui_plan_and_confirmation_name_who_loses_access(root):
    from relaxnas import gui

    app = gui.RelaxNasApp(root)
    app.load_snapshot(dict(FOLDER_SNAPSHOT, users={"users": [
        {"name": "Alice"}, {"name": "Gerant"}, {"name": "Bob", "expired": "now"}]}))
    app._on_view("Droits des dossiers")
    app._select_folder("Compta")
    app.people_switches["Alice"]["r"].deselect()
    app._on_person_toggle("Alice", "r")
    app.endpoint = {"host": "nas", "port": 5001, "scheme": "https", "verify": False, "account": "Gerant"}
    expected = "Compta : plus aucun accès pour Alice, Bob (désactivé)."

    app._show_plan()
    root.update()

    def walk(widget):
        yield widget
        for child in widget.winfo_children():
            yield from walk(child)

    assert any(expected in w.get("1.0", "end") for w in walk(root) if isinstance(w, gui.ctk.CTkTextbox))
    app._confirm_apply(gui.changes_from(app.current, app.desired), "application")
    assert expected in app.confirm_text.get("1.0", "end")


def test_gui_sends_nothing_if_the_copy_cannot_be_saved(root, monkeypatch, tmp_path):
    """Pas de copie de l'état avant : rien n'est envoyé au NAS, et l'écran dit pourquoi."""
    from relaxnas import gui
    from relaxnas.apply import Change
    from tests.test_apply import Nas
    from tests.test_dossier import blocked

    blocked(monkeypatch, tmp_path)
    app = gui.RelaxNasApp(root)
    app.load_snapshot(SNAPSHOT)
    app.endpoint = {"host": "nas", "port": 5001, "scheme": "https", "verify": False, "account": "bob"}
    nas = Nas({("RelaxTest", "local_user", "pierre"): ""})
    nas.api_info = lambda names: {}
    nas.login = lambda account, password: None
    monkeypatch.setattr(gui, "DsmClient", lambda *a, **kw: nas)
    shown = []
    monkeypatch.setattr(app, "_on_applied", lambda changes, action, error, *rest: shown.append(str(error)))
    app._run_apply([Change("RelaxTest", "users", "pierre", "", "rw")], "application", "secret", None)
    root.update()
    assert nas.sent == [] and "rien n'a été modifié" in shown[0]
    errors = []
    monkeypatch.setattr(gui.messagebox, "showerror", lambda title, text: errors.append(title))
    app._save_json()
    assert errors == ["Copie non enregistrée"]
