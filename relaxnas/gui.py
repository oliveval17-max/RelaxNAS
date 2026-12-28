"""Interface graphique RelaxNAS (CustomTkinter).

Écran 1 : connexion. Écran 2 : droits des utilisateurs et des groupes sur
les dossiers partagés, à cocher. Fenêtre « plan » : dry-run des différences.
Lecture seule par défaut. Le « mode écriture » (v0.3) ajoute un bouton
« Appliquer » à la fenêtre des changements prévus : confirmation, mot de passe
redemandé, application un par un avec relecture, journal et retour arrière.
Pour l'instant, seul le dossier d'essai « RelaxTest » peut être modifié.

Lancement : python -m relaxnas --gui
"""

from __future__ import annotations

import threading
import sys
import tkinter as tk
from dataclasses import astuple
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any

import customtkinter as ctk

from . import verified
from .audit import SYSTEM_GROUPS, STATUS_LABELS, by_category, count_by_status, run_audit
from .connect import WRONG_PASSWORD, LoginGuard, find_nas, parse_address
from . import accounts, dossier, folders, settings
from .accounts import AccountChange
from .folders import FolderChange
from .apply import (Change, access_losses, apply_changes, changes_from, group_handoffs, line, refusal,
                    rollback_of, save_journal)
from .gui_accounts import AccountsView
from .gui_folders import FoldersView
from .dsm_client import TEST_SHARE, DsmClient, DsmError, is_locked_group
from .export import save_snapshot
from .inventory import API_NAMES, Inventory
from .planner import build_plan, count_changes
from .rights import PROTECTED_GROUPS, access, describe, groups_of, set_access
from .textes import MISSING_PDF, accord, nb, resume_bilan, resume_changements

# Palette (choix utilisateur, déc. 2026)
BG = "#150a20"            # fond de fenêtre
SURFACE = "#1e1032"       # cartes, barres
SURFACE_HI = "#2a1745"    # survol, ligne sélectionnée
FIELD_BG = "#1d0f2f"      # champs de saisie
BORDER = "#3b2160"        # contour discret des cartes et champs
ACCENT = "#f62f03"        # orange RelaxNAS
ACCENT_HOVER = "#c92602"
FG = "#f5f6fa"
FG_DIM = "#b9a9d6"
FG_MUTED = "#7d6a9c"
OK_GREEN = "#5dd39e"
DANGER = "#ff6b6b"

WARN = "#ffb36b"
INFO_BLUE = "#8fb4ff"
STATUS_COLORS = {"risk": DANGER, "warn": WARN, "ok": OK_GREEN, "verified": OK_GREEN, "info": INFO_BLUE,
                 "unknown": FG_MUTED}

STATUS_PLURALS = {
    "risk": ("risqué", "risqués"),
    "warn": ("à améliorer", "à améliorer"),
    "ok": ("conforme", "conformes"),
    "info": ("information", "informations"),
    "unknown": ("non vérifié", "non vérifiés"),
    "verified": ("vérifié par toi", "vérifiés par toi"),
}

RADIUS = 14
SPECIAL_RIGHTS = {
    "deny": ("pas d'accès",
             "« Pas d'accès » est un refus : il l'emporte sur les droits donnés par les groupes. "
             "Il se règle dans DSM (Dossier partagé → Modifier → Permissions)."),
    "custom": ("personnalisé",
               "Des droits fins ont été réglés dans DSM (case « Personnalisé »). RelaxNAS ne les "
               "modifie pas, pour ne rien casser : à changer dans DSM si besoin."),
}
# Droits que le NAS n'a pas donnés, ou réponse illisible : jamais affichés « aucun ».
UNREAD = ("non lu", "Les droits de ce dossier n'ont pas pu être lus sur le NAS. Relis le NAS ; si cela "
                    "continue, regarde-les dans DSM (Dossier partagé → Modifier → Permissions).")
LOCKED_GROUP = ("géré par DSM", "Les droits de ce groupe ne se changent pas dans RelaxNAS : les "
                                "administrateurs doivent garder leur accès. À régler dans DSM si besoin.")
# Ordre d'un débutant : qui (comptes), quoi (dossiers), qui a accès à quoi (droits), vérifier (bilan).
VIEWS = {"accounts": "Comptes", "folders": "Dossiers", "rights": "Droits des dossiers",
         "security": "Bilan de sécurité"}
KINDS = {"users": "Utilisateurs", "groups": "Groupes"}
MODES = {"person": "Par personne", "folder": "Par dossier"}


def _body_family(root: tk.Misc) -> str:
    import tkinter.font as tkfont

    families = set(tkfont.families(root))
    for candidate in ("Segoe UI Variable Text", "Segoe UI", "Ubuntu", "Noto Sans", "DejaVu Sans"):
        if candidate in families:
            return candidate
    return "Helvetica"


class Tooltip:
    """Infobulle : apparaît au survol après un court délai, disparaît en sortant."""

    DELAY_MS = 450

    def __init__(self, widget: tk.Misc, text: str, width: int = 340):
        self.widget = widget
        self.text = text
        self.width = width
        self.window: tk.Toplevel | None = None
        self._job: str | None = None
        for target in self._targets(widget):
            target.bind("<Enter>", self._schedule, add="+")
            target.bind("<Leave>", self._hide, add="+")
            target.bind("<ButtonPress>", self._hide, add="+")

    @staticmethod
    def _targets(widget: tk.Misc) -> list[tk.Misc]:
        # Les widgets CustomTkinter dessinent dans un canevas et un label internes.
        targets = [widget]
        for name in ("_canvas", "_text_label", "_image_label"):
            inner = getattr(widget, name, None)
            if inner is not None:
                targets.append(inner)
        return targets

    def _schedule(self, _event=None) -> None:
        self._cancel()
        self._job = self.widget.after(self.DELAY_MS, self._show)

    def _cancel(self) -> None:
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    def _show(self) -> None:
        if self.window is not None or not self.text:
            return
        try:
            x = self.widget.winfo_rootx() + 12
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        except tk.TclError:
            return
        self.window = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.configure(bg=BORDER)
        label = tk.Label(tw, text=self.text, justify="left", wraplength=self.width,
                         bg=SURFACE_HI, fg=FG, padx=10, pady=7, bd=0,
                         font=("Segoe UI", 10))
        label.pack(padx=1, pady=1)
        tw.update_idletasks()
        top = self.widget.winfo_toplevel()
        right = min(top.winfo_rootx() + top.winfo_width(), tw.winfo_screenwidth()) - 8
        if x + tw.winfo_width() > right:
            # Bulle alignée sur le bord droit du « ? » pour rester dans la fenêtre.
            x = max(8, self.widget.winfo_rootx() + self.widget.winfo_width() - tw.winfo_width())
        height = tw.winfo_reqheight()
        bottom = tw.winfo_screenheight() - 8
        if y + height > bottom:
            # Pas assez de place en dessous : bulle au-dessus du « ? », sans dépasser l'écran
            # (la fenêtre peut elle-même déborder en bas).
            y = max(8, min(self.widget.winfo_rooty() - height - 6, bottom - height))
        tw.wm_geometry(f"+{x}+{y}")

    def _hide(self, _event=None) -> None:
        self._cancel()
        if self.window is not None:
            try:
                self.window.destroy()
            except tk.TclError:
                pass
            self.window = None


def tip(widget: tk.Misc, text: str) -> tk.Misc:
    widget._relax_tooltip = Tooltip(widget, text)
    return widget


def is_disabled(user: dict[str, Any]) -> bool:
    expired = user.get("expired")
    return expired is True or (isinstance(expired, str) and expired.lower() == "now")


def _masked(widget: Any) -> bool:
    """Champ de mot de passe masqué (même quand il affiche encore son texte d'aide)."""
    if getattr(widget, "_placeholder_text_active", False):
        return bool(getattr(widget, "_pre_placeholder_arguments", {}).get("show"))
    inner = getattr(widget, "_entry", None)
    return inner is not None and inner.cget("show") != ""


def add_context_menu(widget: Any, editable: bool = True) -> None:
    """Clic droit dans un champ ou une zone de texte : Couper, Copier, Coller, Tout sélectionner.
    Un mot de passe masqué ne se copie pas : seuls Coller et Tout sélectionner sont proposés."""
    inner = getattr(widget, "_entry", None) or getattr(widget, "_textbox", None) or widget

    def select_all() -> None:
        if isinstance(inner, tk.Text):
            inner.tag_add("sel", "1.0", "end-1c")
        else:
            inner.select_range(0, "end")
            inner.icursor("end")

    def show(event: tk.Event) -> str:
        masked = _masked(widget)
        menu = tk.Menu(inner, tearoff=0)
        if editable and not masked:
            menu.add_command(label="Couper", command=lambda: inner.event_generate("<<Cut>>"))
        if not masked:
            menu.add_command(label="Copier", command=lambda: inner.event_generate("<<Copy>>"))
        if editable:
            menu.add_command(label="Coller", command=lambda: inner.event_generate("<<Paste>>"))
        menu.add_separator()
        menu.add_command(label="Tout sélectionner", command=select_all)
        inner.focus_set()
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    for button in ("<Button-3>",) + (("<Button-2>",) if sys.platform == "darwin" else ()):
        inner.bind(button, show, add="+")


def domain_of(changes: list) -> str:
    """Quel genre de changements : droits des dossiers, comptes ou dossiers."""
    if changes and isinstance(changes[0], AccountChange):
        return "accounts"
    if changes and isinstance(changes[0], FolderChange):
        return "folders"
    return "rights"


class RelaxNasApp(AccountsView, FoldersView):
    C = {"BG": BG, "SURFACE": SURFACE, "SURFACE_HI": SURFACE_HI, "BORDER": BORDER, "ACCENT": ACCENT,
         "ACCENT_HOVER": ACCENT_HOVER, "FG": FG, "FG_DIM": FG_DIM, "FG_MUTED": FG_MUTED,
         "OK_GREEN": OK_GREEN, "DANGER": DANGER, "WARN": WARN, "FIELD_BG": FIELD_BG}
    _tip = staticmethod(lambda widget, text: tip(widget, text))

    def __init__(
        self,
        root: tk.Misc,
        host: str | None = None,
        port: int | None = None,
        user: str | None = None,
        insecure: bool = False,
    ):
        ctk.set_appearance_mode("dark")
        self.root = root
        self.client: DsmClient | None = None
        self.snapshot: dict[str, Any] = {}
        self.current: dict[str, dict[str, dict[str, str]]] = {"users": {}, "groups": {}}
        self.desired: dict[str, dict[str, dict[str, str]]] = {"users": {}, "groups": {}}
        self.entities: dict[str, list[str]] = {"users": [], "groups": []}
        self.disabled_users: set[str] = set()
        self.kind = "users"
        self.mode = "person"  # porte d'entrée : « Par personne » ou « Par dossier »
        self.folder: str | None = None
        self.selected: str | None = None
        self.entity_buttons: dict[str, ctk.CTkButton] = {}
        self.share_switches: dict[str, dict[str, ctk.CTkCheckBox]] = {}
        self.last_login: dict[str, Any] = {}
        self.view = "accounts"
        self.guard = LoginGuard()
        self.connection_note = ""
        self.findings: list = []
        self.endpoint: dict[str, Any] = {}
        self.var_write = tk.BooleanVar(master=root, value=False)

        root.title("RelaxNAS — configuration DSM (lecture seule)")
        root.geometry("1040x680")
        root.minsize(860, 560)
        root.configure(bg=BG)
        try:
            root.configure(fg_color=BG)
        except (tk.TclError, ValueError):
            pass

        family = _body_family(root)
        self.f_body = ctk.CTkFont(family=family, size=13)
        self.f_small = ctk.CTkFont(family=family, size=11)
        self.f_bold = ctk.CTkFont(family=family, size=13, weight="bold")
        self.f_h1 = ctk.CTkFont(family=family, size=20, weight="bold")
        self.f_h2 = ctk.CTkFont(family=family, size=15, weight="bold")
        self.f_caps = ctk.CTkFont(family=family, size=11, weight="bold")

        self.container = ctk.CTkFrame(root, fg_color=BG, corner_radius=0)
        self.container.pack(fill="both", expand=True)
        self._screen_connexion(host, port, user, insecure)

    # ------------------------------------------------------------------
    # Briques visuelles
    # ------------------------------------------------------------------
    def _logo(self, parent: tk.Misc, small: bool = False) -> None:
        logo_path = Path(__file__).parent / "assets" / "logo.png"
        try:
            image = tk.PhotoImage(file=str(logo_path))
            if small:
                image = image.subsample(2, 2)
        except Exception:
            image = None
        if image is None:
            size = 20 if small else 40
            ctk.CTkLabel(parent, text="RelaxNAS", text_color=ACCENT,
                         font=ctk.CTkFont(size=size, weight="bold")).pack(side="left" if small else "top")
            return
        holder = "_logo_small" if small else "_logo_big"
        setattr(self, holder, image)  # référence tenue, sinon l'image disparaît
        bg = parent.cget("fg_color") if isinstance(parent, ctk.CTkBaseClass) else BG
        if isinstance(bg, (tuple, list)):
            bg = bg[-1]
        if bg == "transparent":
            bg = BG
        tk.Label(parent, image=image, bg=bg, bd=0).pack(side="left" if small else "top")

    def _card(self, parent: tk.Misc, **kw) -> ctk.CTkFrame:
        return ctk.CTkFrame(parent, fg_color=SURFACE, corner_radius=RADIUS,
                            border_width=1, border_color=BORDER, **kw)

    def _primary(self, parent: tk.Misc, text: str, command, **kw) -> ctk.CTkButton:
        kw.setdefault("height", 40)
        return ctk.CTkButton(parent, text=text, command=command, fg_color=ACCENT,
                             hover_color=ACCENT_HOVER, text_color=FG, corner_radius=10,
                             font=self.f_bold, **kw)

    def _secondary(self, parent: tk.Misc, text: str, command, **kw) -> ctk.CTkButton:
        kw.setdefault("height", 40)
        return ctk.CTkButton(parent, text=text, command=command, fg_color="transparent",
                             hover_color=SURFACE_HI, border_width=1, border_color=BORDER,
                             text_color=FG, corner_radius=10, font=self.f_body, **kw)

    def _entry(self, parent: tk.Misc, placeholder: str, show: str = "") -> ctk.CTkEntry:
        entry = ctk.CTkEntry(parent, placeholder_text=placeholder, show=show, height=40,
                             corner_radius=10, fg_color=FIELD_BG, border_color=BORDER,
                             border_width=1, text_color=FG, placeholder_text_color=FG_MUTED,
                             font=self.f_body)
        entry.bind("<FocusIn>", lambda e: entry.configure(border_color=ACCENT), add="+")
        entry.bind("<FocusOut>", lambda e: entry.configure(border_color=BORDER), add="+")
        add_context_menu(entry)
        return entry

    def _label(self, parent, text, font=None, color=FG, **kw) -> ctk.CTkLabel:
        return ctk.CTkLabel(parent, text=text, font=font or self.f_body, text_color=color, **kw)

    def _help_badge(self, parent: tk.Misc, text: str) -> ctk.CTkLabel:
        badge = ctk.CTkLabel(parent, text="?", width=20, height=20, corner_radius=10,
                             fg_color=SURFACE_HI, text_color=FG_DIM, font=self.f_caps)
        tip(badge, text)
        return badge

    def _clear(self) -> None:
        for widget in self.container.winfo_children():
            widget.destroy()

    # ------------------------------------------------------------------
    # Écran 1 : connexion
    # ------------------------------------------------------------------
    def _screen_connexion(self, host=None, port=None, user=None, insecure=False) -> None:
        self._clear()
        wrap = ctk.CTkFrame(self.container, fg_color=BG)
        wrap.place(relx=0.5, rely=0.5, anchor="center")

        if self.snapshot:
            name = (self.snapshot.get("dsm_info") or {}).get("hostname") or "NAS"
            self._secondary(self.container, f"←  Revenir à {name}", self._screen_matrix,
                            height=34).place(x=18, y=16)

        self._secondary(self.container, "Aide", self.show_help, width=80, height=34).place(
            relx=1.0, x=-18, y=16, anchor="ne")

        self._logo(wrap)
        self._label(wrap, "Lecture de la configuration — aucune modification du NAS",
                    color=FG_DIM).pack(pady=(6, 18))

        card = self._card(wrap)
        card.pack()
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(padx=28, pady=24)
        inner.grid_columnconfigure(0, weight=1)

        def caption(row: int, text: str) -> None:
            self._label(inner, text, font=self.f_caps, color=FG_DIM).grid(
                row=row, column=0, columnspan=2, sticky="w", pady=(10, 4))

        caption(0, "ADRESSE DU NAS")
        self._help_badge(inner, "L'adresse du NAS sur ton réseau, par exemple 192.168.1.6. "
                         "Tu la trouves sur find.synology.com ou dans Synology Assistant. "
                         "Tu peux aussi coller l'adresse copiée du navigateur. "
                         "Le petit champ à droite est le port : laisse-le vide, RelaxNAS le trouve tout seul."
                         ).grid(row=0, column=1, sticky="e", pady=(10, 4))
        self.ent_host = self._entry(inner, "192.168.1.6")
        self.ent_host.grid(row=1, column=0, sticky="ew", padx=(0, 10))
        self.ent_port = self._entry(inner, "auto")
        self.ent_port.configure(width=90)
        self.ent_port.grid(row=1, column=1, sticky="e")

        caption(2, "COMPTE ADMINISTRATEUR")
        self._help_badge(inner, "Un compte qui fait partie du groupe « administrators » du NAS. "
                         "RelaxNAS ne fait que lire : rien n'est modifié."
                         ).grid(row=2, column=1, sticky="e", pady=(10, 4))
        self.ent_user = self._entry(inner, "admin")
        self.ent_user.grid(row=3, column=0, columnspan=2, sticky="ew")

        caption(4, "MOT DE PASSE")
        self._help_badge(inner, "Le mot de passe n'est jamais enregistré. Attention : plusieurs "
                         "erreurs de suite peuvent bloquer ton adresse sur le NAS (blocage automatique)."
                         ).grid(row=4, column=1, sticky="e", pady=(10, 4))
        pw_row = ctk.CTkFrame(inner, fg_color="transparent")
        pw_row.grid(row=5, column=0, columnspan=2, sticky="ew")
        pw_row.grid_columnconfigure(0, weight=1)
        self.ent_pass = self._entry(pw_row, "Non enregistré", show="•")
        self.ent_pass.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.btn_show = ctk.CTkButton(pw_row, text="Afficher", width=90, height=40,
                                      corner_radius=10, fg_color=FIELD_BG,
                                      hover_color=SURFACE_HI, border_width=1,
                                      border_color=BORDER, text_color=FG_DIM,
                                      font=self.f_small, command=self._toggle_password)
        self.btn_show.grid(row=0, column=1)

        opts = ctk.CTkFrame(inner, fg_color="transparent")
        opts.grid(row=6, column=0, columnspan=2, sticky="w", pady=(18, 0))
        self.var_https = tk.BooleanVar(value=self.last_login.get("https", True))
        self.var_insecure = tk.BooleanVar(value=bool(insecure))
        switch_style = dict(progress_color=ACCENT, button_color=FG, button_hover_color=FG_DIM,
                            fg_color=BORDER, text_color=FG, font=self.f_body)
        tip(ctk.CTkSwitch(opts, text="Connexion sécurisée", variable=self.var_https,
                          command=self._on_https_toggle, **switch_style),
            "Connexion chiffrée (HTTPS) : le mot de passe ne circule pas en clair. "
            "À laisser activé : si le NAS ne l'accepte pas, RelaxNAS le dit et passe en HTTP.",
            ).pack(side="left", padx=(0, 22))
        tip(ctk.CTkSwitch(opts, text="Accepter le certificat du NAS", variable=self.var_insecure,
                          **switch_style),
            "La plupart des NAS ont un certificat fabriqué par Synology (dit « auto-signé »), "
            "que l'ordinateur ne reconnaît pas. Active cette option si RelaxNAS te le demande : "
            "la connexion reste chiffrée.",
            ).pack(side="left")

        self.btn_connect = self._primary(inner, "Lire le NAS", self._connect)
        self.btn_connect.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(22, 0))

        self.progress = ctk.CTkProgressBar(inner, mode="indeterminate", height=4,
                                           progress_color=ACCENT, fg_color=FIELD_BG)
        self.lbl_status = self._label(inner, "", font=self.f_small, color=FG_DIM,
                                      wraplength=380, justify="left")
        self.lbl_status.grid(row=9, column=0, columnspan=2, sticky="w", pady=(10, 0))

        inner.configure(width=420)
        for entry, value in ((self.ent_host, host), (self.ent_user, user),
                             (self.ent_port, str(port) if port else "")):
            if value:
                entry.insert(0, value)
        for entry in (self.ent_host, self.ent_port, self.ent_user, self.ent_pass):
            entry.bind("<Return>", lambda e: self._connect(), add="+")
        for entry in (self.ent_host, self.ent_user):
            entry.bind("<KeyRelease>", lambda e: self._refresh_connect_button(), add="+")
        self._on_https_toggle()
        (self.ent_pass if host and user else self.ent_host).focus_set()

    def _refresh_connect_button(self) -> None:
        """Le bouton reste grisé tant qu'on vise le même NAS et le même compte bloqués."""
        account = self.ent_user.get().strip()
        try:
            host = parse_address(self.ent_host.get()).host
        except DsmError:
            host = ""
        blocked = bool(host and account) and self.guard.blocked(host, account)
        self.btn_connect.configure(state="disabled" if blocked else "normal")

    def _toggle_password(self) -> None:
        hidden = self.ent_pass.cget("show") != ""
        self.ent_pass.configure(show="" if hidden else "•")
        self.btn_show.configure(text="Masquer" if hidden else "Afficher")

    def _on_https_toggle(self) -> None:
        self.ent_port.configure(placeholder_text="auto" if self.var_https.get() else "5000")

    def _set_busy(self, busy: bool, message: str = "", error: bool = False) -> None:
        if busy:
            self.btn_connect.configure(state="disabled", text="Lecture en cours…")
            self.progress.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(12, 0))
            self.progress.start()
        else:
            self.progress.stop()
            self.progress.grid_remove()
            self.btn_connect.configure(state="normal", text="Lire le NAS")
        self.lbl_status.configure(text=message, text_color=DANGER if error else FG_DIM)

    def _connect(self) -> None:
        if str(self.btn_connect.cget("state")) == "disabled":
            return
        host = self.ent_host.get().strip()
        account = self.ent_user.get().strip()
        password = self.ent_pass.get()
        if not host or not account or not password:
            self._set_busy(False, "Adresse, compte et mot de passe requis.", error=True)
            return
        port_text = self.ent_port.get().strip()
        if port_text and not port_text.isdecimal():
            self._set_busy(False, "Le port doit être un nombre.", error=True)
            return
        scheme = "https" if self.var_https.get() else "http"
        port = int(port_text) if port_text else None
        # Port vide + HTTPS : détection automatique (HTTPS d'abord, puis HTTP).
        wanted_scheme = None if (port is None and scheme == "https") else scheme
        typed_host = host
        try:
            host, port, wanted_scheme = astuple(parse_address(typed_host, port, wanted_scheme))
        except DsmError as exc:
            self._set_busy(False, str(exc), error=True)
            return
        if self.var_insecure.get():
            try:
                import urllib3

                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            except ImportError:
                pass

        self.last_login = {"host": typed_host, "port": port_text, "user": account,
                           "https": self.var_https.get(), "insecure": self.var_insecure.get()}
        if self.guard.blocked(host, account):
            self._set_busy(False, self.guard.message(host, account), error=True)
            return
        self._set_busy(True, f"Recherche du NAS {host}…")
        verify = not self.var_insecure.get()
        self._pending = (host, account)

        def work() -> None:
            client = None
            try:
                found = find_nas(host, port=port, scheme=wanted_scheme, verify=verify)
                client = found.client
                self.client = client
                self.root.after(0, lambda: self.lbl_status.configure(
                    text=f"Connexion à {client.scheme}://{host}:{client.port}…"))
                client.login(account, password)
                self._pending_endpoint = {"host": host, "port": client.port, "scheme": client.scheme,
                                          "verify": verify, "account": account}
                snapshot = Inventory(client).collect()
                self.root.after(0, lambda: self._on_loaded(snapshot, None, found.note))
            except DsmError as exc:
                self.root.after(0, lambda exc=exc: self._on_loaded(None, exc))
            except Exception as exc:
                self.root.after(0, lambda exc=exc: self._on_loaded(
                    None, DsmError(f"Erreur inattendue : {exc}")))
            finally:
                if client is not None:
                    client.logout()

        threading.Thread(target=work, daemon=True).start()

    def _on_loaded(self, snapshot: dict | None, error: Exception | None, note: str = "") -> None:
        host, account = getattr(self, "_pending", ("", ""))
        if error is not None:
            self.guard.record(host, account, error)
            if getattr(error, "code", None) == WRONG_PASSWORD:
                message = self.guard.message(host, account)
            else:
                message = str(error)
                if getattr(error, "code", None) == 403:
                    message += "\nLa connexion avec 2FA n'est pas encore gérée ici : utilise la ligne de commande."
            self._set_busy(False, message, error=True)
            if self.guard.blocked(host, account):
                self.btn_connect.configure(state="disabled", text="Lire le NAS")
            return
        self.guard.success(host, account)
        self.endpoint = getattr(self, "_pending_endpoint", {})
        self.var_write.set(False)  # chaque NAS lu repart en lecture seule
        self.connection_note = note
        self.load_snapshot(snapshot or {})

    # ------------------------------------------------------------------
    # Données
    # ------------------------------------------------------------------
    def load_snapshot(self, snapshot: dict[str, Any]) -> None:
        self.snapshot = snapshot
        # Dossiers que RelaxNAS a le droit de modifier : autorisés un par un, pour ce NAS
        # et cette séance seulement (le dossier d'essai l'est d'office).
        self.authorized_shares = {TEST_SHARE}
        self.current = {
            "users": snapshot.get("share_rights", {}) or {},
            "groups": snapshot.get("share_group_rights", {}) or {},
        }
        self.desired = {
            kind: {share: dict(m) for share, m in matrix.items()}
            for kind, matrix in self.current.items()
        }
        users = (snapshot.get("users", {}) or {}).get("users", []) or []
        groups = (snapshot.get("groups", {}) or {}).get("groups", []) or []
        self.disabled_users = {u["name"] for u in users if u.get("name") and is_disabled(u)}
        self.entities = {
            "users": [u["name"] for u in users if u.get("name")]
            or sorted({n for m in self.current["users"].values() for n in m}),
            "groups": [n for n in ([g["name"] for g in groups if g.get("name")]
                                   or sorted({n for m in self.current["groups"].values() for n in m}))
                       if n not in SYSTEM_GROUPS],  # groupes internes de DSM : masqués
        }
        self.shares = [s for s in (snapshot.get("shares", {}) or {}).get("shares", []) if s.get("name")]
        self.findings = verified.apply(snapshot, run_audit(snapshot))
        self.kind = "users"
        self.load_accounts(snapshot)
        self.load_folders(snapshot)
        self._screen_matrix()

    # ------------------------------------------------------------------
    # Écran 2 : droits
    # ------------------------------------------------------------------
    def _screen_matrix(self) -> None:
        self._clear()
        info = self.snapshot.get("dsm_info", {}) or {}

        top = ctk.CTkFrame(self.container, fg_color=SURFACE, corner_radius=0, height=64)
        top.pack(fill="x")
        top.pack_propagate(False)
        brand = ctk.CTkFrame(top, fg_color=SURFACE)
        brand.pack(side="left", padx=(18, 14))
        self._logo(brand, small=True)
        ident = ctk.CTkFrame(top, fg_color="transparent")
        ident.pack(side="left", fill="y", pady=10)
        self._label(ident, info.get("hostname", "NAS"), font=self.f_h2).pack(anchor="w")
        self._label(ident, f"{info.get('model', '')} · {info.get('version_string', '')}",
                    font=self.f_small, color=FG_DIM).pack(anchor="w")
        tip(self._secondary(top, "Changer de NAS", self._change_nas, height=34),
            "Lire un autre NAS. Celui-ci reste en mémoire : un bouton permet d'y revenir.").pack(
            side="right", padx=(6, 18))
        tip(self._secondary(top, "?", self.show_help, width=34, height=34),
            "Aide : comment ça marche ?").pack(side="right")
        self.stats_bar = self._stats(top)
        self.stats_bar.pack(side="right", padx=6)

        tabs = ctk.CTkFrame(self.container, fg_color=BG)
        tabs.pack(fill="x", padx=16, pady=(14, 0))
        self.view_seg = ctk.CTkSegmentedButton(
            tabs, values=list(VIEWS.values()), command=self._on_view,
            selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
            unselected_color=SURFACE, unselected_hover_color=SURFACE_HI,
            fg_color=SURFACE, text_color=FG, font=self.f_body, corner_radius=10, height=36,
        )
        self.view_seg.set(VIEWS[self.view])
        self.view_seg.pack(side="left")
        if self.connection_note:
            tip(self._label(tabs, "  ⚠ connexion non chiffrée", font=self.f_small, color=WARN),
                self.connection_note).pack(side="right")
        counts = count_by_status(self.findings)
        if counts["risk"] or counts["warn"]:
            text = (f"{nb(counts['risk'], 'point')} {'risqué' if counts['risk'] <= 1 else 'risqués'}"
                    if counts["risk"] else f"{nb(counts['warn'], 'point')} à améliorer")
            alert = self._label(tabs, f"  {text}", font=self.f_small,
                                color=DANGER if counts["risk"] else WARN)
            alert.pack(side="left", padx=10)

        self.foot = ctk.CTkFrame(self.container, fg_color=SURFACE, corner_radius=0, height=64)
        self.foot.pack(fill="x", side="bottom")
        self.foot.pack_propagate(False)
        self.body = ctk.CTkFrame(self.container, fg_color=BG)
        self.body.pack(fill="both", expand=True, padx=16, pady=(12, 16))
        self._build_view()

    def _on_view(self, value: str) -> None:
        self.view = next(k for k, v in VIEWS.items() if v == value)
        self.view_seg.set(value)
        self._build_view()

    def _build_view(self) -> None:
        for frame in (self.body, self.foot):
            for widget in frame.winfo_children():
                widget.destroy()
        if self.view == "security":
            self._build_security()
        elif self.view == "accounts":
            self._build_accounts()
        elif self.view == "folders":
            self._build_folders()
        else:
            self._build_rights()

    # ---------------------------------------------------------------- droits

    def _build_rights(self) -> None:
        body = self.body
        body.grid_columnconfigure(0, weight=0)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        side = self._card(body, width=250)
        side.grid(row=0, column=0, sticky="nsw", padx=(0, 16))
        side.grid_propagate(False)
        side.pack_propagate(False)
        self.seg = ctk.CTkSegmentedButton(
            side, values=list(MODES.values()), command=self._on_mode,
            selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
            unselected_color=FIELD_BG, unselected_hover_color=SURFACE_HI,
            fg_color=FIELD_BG, text_color=FG, font=self.f_small, corner_radius=8, height=32,
        )
        self.seg.set(MODES[self.mode])
        self.seg.pack(fill="x", padx=12, pady=(12, 4))
        self.lbl_question = self._label(side, "", font=self.f_small, color=FG_MUTED)
        self.lbl_question.pack(anchor="w", padx=16, pady=(0, 4))
        tip(self.lbl_question, "Deux façons de voir les mêmes droits. Par personne : ce qu'une "
                               "personne peut ouvrir. Par dossier : qui peut ouvrir un dossier. Un clic "
                               "sur un nom de dossier ou de personne passe d'une vue à l'autre.")
        self.entity_list = ctk.CTkScrollableFrame(
            side, fg_color="transparent", scrollbar_button_color=BORDER,
            scrollbar_button_hover_color=FG_MUTED)
        self.entity_list.pack(fill="both", expand=True, padx=4, pady=(0, 8))

        main = self._card(body)
        main.grid(row=0, column=1, sticky="nsew")
        head = ctk.CTkFrame(main, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 4))
        # Repère de la vue active (retour d'utilisation : les deux vues se ressemblent).
        pill = ctk.CTkFrame(head, fg_color=ACCENT, corner_radius=10)
        pill.pack(anchor="w", pady=(0, 6))
        self.lbl_mode = self._label(pill, "", font=self.f_caps, color=FG)
        self.lbl_mode.pack(padx=10, pady=2)
        tip(pill, "Deux façons de voir les mêmes droits. Pour changer de vue : « Par personne » ou "
                  "« Par dossier », en haut à gauche, ou un clic sur un nom.")
        self.lbl_title = self._label(head, "", font=self.f_h1)
        self.lbl_title.pack(anchor="w")
        self.lbl_hint = self._label(head, "", font=self.f_small, color=FG_DIM)
        self.lbl_hint.pack(anchor="w")
        self.var_authorized = tk.BooleanVar(master=self.root, value=False)
        self.sw_authorize = ctk.CTkSwitch(
            head, text="Autoriser RelaxNAS à modifier ce dossier", variable=self.var_authorized,
            command=self._on_authorize, progress_color=WARN, button_color=FG, font=self.f_small,
            text_color=FG)
        tip(self.sw_authorize,
            "Désactivé par défaut pour chaque dossier. Activé, les changements cochés sur ce dossier "
            "peuvent être appliqués (toujours après confirmation). Vaut pour cette séance seulement.")
        self._on_write_mode()

        cols = ctk.CTkFrame(main, fg_color="transparent")
        cols.pack(fill="x", padx=20, pady=(12, 2))
        cols.grid_columnconfigure(0, weight=1)
        col_help = (
            "Les dossiers partagés du NAS, tels qu'ils apparaissent sur le réseau.",
            "Lecture : la personne peut ouvrir et copier les fichiers, sans rien modifier.",
            "Écriture : la personne peut aussi ajouter, modifier et supprimer des fichiers. "
            "Cocher l'écriture coche automatiquement la lecture.",
        )
        self.col_labels = []
        for col, text in enumerate(("DOSSIER PARTAGÉ", "LECTURE", "ÉCRITURE")):
            label = self._label(cols, text, font=self.f_caps, color=FG_MUTED, width=0 if col == 0 else 90)
            tip(label, col_help[col]).grid(row=0, column=col, sticky="w")
            self.col_labels.append(label)
        self.share_list = ctk.CTkScrollableFrame(
            main, fg_color="transparent", scrollbar_button_color=BORDER,
            scrollbar_button_hover_color=FG_MUTED)
        self.share_list.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        if self.mode == "person":
            self._build_share_rows()

        foot = self.foot
        self.lbl_changed = self._label(foot, "Aucun changement", color=FG_DIM)
        self.lbl_changed.pack(side="left", padx=20)
        self.sw_write = ctk.CTkSwitch(
            foot, text="Mode écriture", variable=self.var_write, command=self._on_write_mode,
            progress_color=ACCENT, button_color=FG, font=self.f_small, text_color=FG_DIM)
        tip(self.sw_write,
            "Désactivé par défaut : RelaxNAS ne fait que lire. Activé, la fenêtre des changements "
            "prévus propose « Appliquer », seulement pour les dossiers que tu as autorisés un par un "
            "(vue « Par dossier »).").pack(side="left", padx=8)
        tip(self._primary(foot, "Voir les changements prévus", self._show_plan, width=230),
            "Affiche la liste de ce qui changerait sur le NAS. Rien n'est appliqué : "
            "c'est une simulation.").pack(side="right", padx=(8, 18))
        tip(self._secondary(foot, "Enregistrer une copie", self._save_json, width=180),
            "Enregistre sur l'ordinateur une copie de tout ce qui a été lu sur le NAS, avec le "
            "bilan de sécurité (fichier .json). Elle contient les noms des comptes : "
            "garde-la pour toi.").pack(side="right")

        self._fill_entities()

    # ------------------------------------------------------------------ aide

    HELP_BEFORE = (
        "Avant RelaxNAS : l'installation, dans DSM",
        "Sur un NAS neuf, l'assistant de Synology fait trois choses que RelaxNAS ne fait pas : "
        "installer DSM, créer le premier compte administrateur, puis créer le groupe de stockage "
        "et le volume (Gestionnaire de stockage ; SHR et Btrfs conseillés). Créer un volume efface "
        "les disques : RelaxNAS n'y touche jamais. Ensuite, RelaxNAS te guide et prend le relais "
        "à partir de l'étape 1 ci-dessous.")
    HELP_STEPS = (
        ("Se connecter",
         "Indique l'adresse du NAS et le compte administrateur. Laisse le port sur « auto » : "
         "RelaxNAS le trouve tout seul. Il commence toujours par lire : rien n'est modifié tant "
         "que tu n'as pas activé le mode écriture."),
        ("Comptes",
         "Crée les comptes des personnes (« + Nouvel utilisateur ») et range-les dans des groupes. "
         "Un compte n'est jamais supprimé par RelaxNAS : on le désactive."),
        ("Dossiers",
         "Crée les dossiers partagés (« + Nouveau dossier ») : Photos, Documents… Au départ, seuls "
         "les administrateurs y ont accès. Un dossier n'est jamais supprimé par RelaxNAS."),
        ("Droits des dossiers",
         "« Par personne » : ce que chacun peut faire sur chaque dossier. « Par dossier » : qui a "
         "accès à un dossier. Lecture = ouvrir et copier ; Écriture = aussi ajouter, modifier, supprimer."),
        ("Préparer, puis appliquer",
         "Coche ou décoche, puis « Voir les changements prévus » : c'est une simulation. Pour "
         "appliquer : active le mode écriture (et, pour un dossier, « Autoriser RelaxNAS à modifier "
         "ce dossier »), puis confirme avec le mot de passe. Chaque changement est vérifié sur le "
         "NAS ; « Revenir en arrière » annule."),
        ("Bilan de sécurité",
         "Chaque point est classé : rouge = risqué, orange = à améliorer, vert = conforme, "
         "bleu = simple information. Survole le « ? » pour savoir à quoi il sert et où le régler dans DSM."),
        ("Garder une copie",
         "« Enregistrer le rapport » (onglet du bilan) crée un PDF à lire ou à imprimer. "
         "« Enregistrer une copie » garde sur l'ordinateur ce qui a été lu, avec le bilan. "
         "Ces fichiers contiennent les noms des comptes : garde-les pour toi."),
    )
    HELP_TIPS = (
        "Le mot de passe n'est jamais enregistré.",
        "Après deux mots de passe refusés, RelaxNAS s'arrête pour que le NAS ne bloque pas ton ordinateur.",
        "Tout ce que RelaxNAS modifie apparaît dans DSM → Centre des journaux, au nom du compte utilisé.",
        "Si quelque chose a changé dans DSM pendant que RelaxNAS était ouvert, il s'arrête au lieu "
        "d'écraser : relis le NAS (« Changer de NAS », puis reconnecte-toi).",
        "« Changer de NAS » permet d'en lire un autre, puis de revenir au premier sans se reconnecter.",
        "Clic droit dans un champ : couper, copier, coller.",
    )

    def show_help(self) -> ctk.CTkToplevel:
        win = ctk.CTkToplevel(self.root, fg_color=BG)
        win.title("RelaxNAS — Comment ça marche ?")
        win.geometry("620x700")
        win.transient(self.root)
        self._label(win, "Comment ça marche ?", font=self.f_h1).pack(anchor="w", padx=24, pady=(20, 2))
        self._label(win, "RelaxNAS t'aide à configurer ton NAS Synology simplement : comptes, droits "
                         "des dossiers, sécurité.",
                    font=self.f_small, color=FG_DIM).pack(anchor="w", padx=24, pady=(0, 10))
        body = ctk.CTkScrollableFrame(win, fg_color="transparent", scrollbar_button_color=BORDER)
        body.pack(fill="both", expand=True, padx=12)
        before = self._card(body)
        before.configure(border_color=WARN)
        before.pack(fill="x", padx=8, pady=5)
        before.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(before, text="DSM", width=34, height=34, corner_radius=17, fg_color=SURFACE_HI,
                     text_color=WARN, font=self.f_caps).grid(row=0, column=0, rowspan=2, padx=(14, 12),
                                                             pady=14, sticky="n")
        self._label(before, self.HELP_BEFORE[0], font=self.f_bold, color=WARN).grid(
            row=0, column=1, sticky="w", pady=(14, 0))
        self._label(before, self.HELP_BEFORE[1], font=self.f_small, color=FG_DIM, wraplength=440,
                    justify="left").grid(row=1, column=1, sticky="w", padx=(0, 14), pady=(2, 14))
        for index, (title, text) in enumerate(self.HELP_STEPS, start=1):
            card = self._card(body)
            card.pack(fill="x", padx=8, pady=5)
            card.grid_columnconfigure(1, weight=1)
            badge = ctk.CTkLabel(card, text=str(index), width=34, height=34, corner_radius=17,
                                 fg_color=ACCENT, text_color=FG, font=self.f_bold)
            badge.grid(row=0, column=0, rowspan=2, padx=(14, 12), pady=14, sticky="n")
            self._label(card, title, font=self.f_bold).grid(row=0, column=1, sticky="w", pady=(14, 0))
            self._label(card, text, font=self.f_small, color=FG_DIM, wraplength=470,
                        justify="left").grid(row=1, column=1, sticky="w", padx=(0, 14), pady=(2, 14))
        self._label(body, "BON À SAVOIR", font=self.f_caps, color=FG_MUTED).pack(anchor="w", padx=12, pady=(14, 4))
        for line in self.HELP_TIPS:
            self._label(body, f"•  {line}", font=self.f_small, color=FG_DIM, wraplength=540,
                        justify="left").pack(anchor="w", padx=16, pady=2)
        foot = ctk.CTkFrame(win, fg_color="transparent")
        foot.pack(fill="x", padx=24, pady=14)
        self.var_help_at_start = tk.BooleanVar(master=self.root, value=not settings.load()["help_at_start"])
        ctk.CTkCheckBox(foot, text="Ne plus afficher cette fenêtre au démarrage",
                        variable=self.var_help_at_start, font=self.f_small, text_color=FG_DIM,
                        fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=FG_MUTED,
                        command=lambda: settings.save(help_at_start=not self.var_help_at_start.get())
                        ).pack(side="left")
        self._secondary(foot, "Fermer", win.destroy, width=120).pack(side="right")
        win.after(100, win.lift)
        return win

    # -------------------------------------------------------------- sécurité

    def _build_security(self) -> None:
        counts = count_by_status(self.findings)
        body = self.body
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=0)
        body.grid_rowconfigure(0, weight=1)

        main = self._card(body)
        main.grid(row=0, column=0, sticky="nsew")
        head = ctk.CTkFrame(main, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 6))
        self._label(head, "Bilan de sécurité", font=self.f_h1).pack(anchor="w")
        self._label(head, "Lecture seule : RelaxNAS indique quoi améliorer, sans rien modifier. "
                    "Survole les « ? » pour comprendre chaque point.",
                    font=self.f_small, color=FG_DIM).pack(anchor="w")

        chips = ctk.CTkFrame(main, fg_color="transparent")
        chips.pack(fill="x", padx=20, pady=(8, 4))
        chip_help = {
            "risk": "Points à corriger en priorité.",
            "warn": "Points qui fonctionnent, mais qu'il vaut mieux améliorer.",
            "ok": "Points déjà bien réglés.",
            "info": "Simples informations, sans reproche (par exemple la 2FA, qui reste un choix).",
            "unknown": "Réglages que ce NAS n'a pas permis de lire.",
            "verified": "Points que tu as vérifiés toi-même, là où RelaxNAS ne peut pas lire.",
        }
        for status in ("risk", "warn", "ok", "verified", "info", "unknown"):
            if status == "verified" and not counts[status]:
                continue
            chip = ctk.CTkFrame(chips, fg_color=FIELD_BG, corner_radius=16)
            chip.pack(side="left", padx=(0, 8))
            tip(self._label(chip, f"{counts[status]}", font=self.f_bold,
                            color=STATUS_COLORS[status]), chip_help[status]).pack(side="left", padx=(12, 4), pady=4)
            tip(self._label(chip, STATUS_PLURALS[status][0 if counts[status] <= 1 else 1],
                            font=self.f_small, color=FG_DIM),
                chip_help[status]).pack(side="left", padx=(0, 12))

        lst = ctk.CTkScrollableFrame(main, fg_color="transparent", scrollbar_button_color=BORDER,
                                     scrollbar_button_hover_color=FG_MUTED)
        lst.pack(fill="both", expand=True, padx=8, pady=(4, 8))
        for label, items in by_category(self.findings):
            self._label(lst, label.upper(), font=self.f_caps, color=FG_MUTED).pack(
                anchor="w", padx=12, pady=(12, 4))
            for finding in items:
                self._finding_row(lst, finding)

        foot = self.foot
        color = DANGER if counts["risk"] else WARN if counts["warn"] else OK_GREEN
        self._label(foot, resume_bilan(counts), color=color).pack(side="left", padx=20)
        tip(self._primary(foot, "Enregistrer le rapport", self._save_report, width=190),
            "Enregistre un document PDF à lire ou à imprimer : ce qu'il y a à faire, le bilan "
            "expliqué point par point, et la configuration du NAS.").pack(side="right", padx=(8, 18))
        tip(self._secondary(foot, "Enregistrer une copie", self._save_json, width=180),
            "Enregistre sur l'ordinateur une copie de la lecture du NAS et de ce bilan "
            "(fichier .json). Elle contient les noms des comptes : garde-la pour toi.").pack(side="right")

    def _finding_row(self, parent: tk.Misc, finding) -> None:
        color = STATUS_COLORS.get(finding.status, FG_MUTED)
        row = ctk.CTkFrame(parent, fg_color=FIELD_BG, corner_radius=10)
        row.pack(fill="x", padx=6, pady=3)
        row.grid_columnconfigure(1, weight=1)
        bar = ctk.CTkFrame(row, fg_color=color, width=4, height=8, corner_radius=2)
        bar.grid(row=0, column=0, rowspan=4, sticky="ns", padx=(8, 10), pady=10)
        line = ctk.CTkFrame(row, fg_color="transparent")
        line.grid(row=0, column=1, sticky="ew", pady=(8, 0))
        self._label(line, finding.title, font=self.f_bold).pack(side="left")
        pill = ctk.CTkFrame(line, fg_color=SURFACE_HI, corner_radius=8)
        pill.pack(side="left", padx=8)
        self._label(pill, STATUS_LABELS[finding.status], font=self.f_small, color=color).pack(padx=8, pady=1)
        help_text = finding.help
        if finding.where:
            help_text += f"\n\nOù le régler dans DSM :\n{finding.where}"
        self._help_badge(row, help_text).grid(row=0, column=2, sticky="ne", padx=12, pady=(8, 0))
        self._label(row, finding.detail, font=self.f_small, color=FG_DIM, wraplength=640,
                    justify="left").grid(row=1, column=1, columnspan=2, sticky="w",
                                         pady=(0, 0 if finding.advice else 8))
        if finding.status == "verified":
            day = "/".join(reversed(finding.verified_on.split("-")))
            self._label(row, f"✓ Vérifié par toi le {day}", font=self.f_small, color=OK_GREEN,
                        justify="left").grid(row=2, column=1, columnspan=2, sticky="w", pady=(2, 8))
        elif finding.advice:
            self._label(row, f"→ {finding.advice}", font=self.f_small, color=FG, wraplength=640,
                        justify="left").grid(row=2, column=1, columnspan=2, sticky="w", pady=(2, 8))
        if finding.status in verified.CAN_VERIFY or finding.status == "verified":
            done = finding.status == "verified"
            day = "/".join(reversed(finding.verified_on.split("-"))) if done else ""
            text = "Annuler" if done else "Je l'ai vérifié"
            btn = self._secondary(row, text, lambda f=finding: self._toggle_verified(f),
                                  width=130, height=28)
            btn.grid(row=3, column=1, sticky="w", pady=(0, 8))
            tip(btn, f"Vérifié par toi le {day}. Annuler : le point redevient à vérifier." if done else
                "À utiliser quand RelaxNAS ne peut pas lire ce réglage (par exemple celui de la box) "
                "et que tu l'as vérifié toi-même. Gardé sur cet ordinateur ; si la situation change "
                "sur le NAS, le point redevient à vérifier.")

    def _toggle_verified(self, finding) -> None:
        try:
            if finding.status == "verified":
                verified.unmark(self.snapshot, finding.id)
            else:
                verified.mark(self.snapshot, finding)
        except OSError:
            messagebox.showerror("Non enregistré", "Impossible d'enregistrer la vérification sur cet ordinateur.")
            return
        self.findings = verified.apply(self.snapshot, run_audit(self.snapshot))
        self._screen_matrix()

    def _change_nas(self) -> None:
        """Écran de connexion pré-rempli ; le NAS lu reste en mémoire (bouton retour)."""
        last = self.last_login
        self._screen_connexion(
            host=last.get("host"),
            port=int(last["port"]) if str(last.get("port") or "").isdigit() else None,
            user=last.get("user"),
            insecure=last.get("insecure", False),
        )

    def _refresh_stats(self) -> None:
        """Compteurs du haut (utilisateurs, groupes, dossiers) après une création."""
        bar = getattr(self, "stats_bar", None)
        if bar is None or not bar.winfo_exists():
            return
        for widget in bar.winfo_children():
            widget.destroy()
        self._fill_stats(bar)

    def _stats(self, parent: tk.Misc) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        self._fill_stats(frame)
        return frame

    def _fill_stats(self, frame: ctk.CTkFrame) -> None:
        for value, label in (
            (len(self.entities["users"]), accord(len(self.entities["users"]), "utilisateur", "utilisateurs")),
            (len(self.entities["groups"]), accord(len(self.entities["groups"]), "groupe", "groupes")),
            (len(self.shares), accord(len(self.shares), "dossier", "dossiers")),
        ):
            chip = ctk.CTkFrame(frame, fg_color=FIELD_BG, corner_radius=16)
            chip.pack(side="left", padx=4)
            self._label(chip, f"{value}", font=self.f_bold, color=ACCENT).pack(side="left", padx=(12, 4), pady=4)
            self._label(chip, label, font=self.f_small, color=FG_DIM).pack(side="left", padx=(0, 12))

    def _on_kind(self, value: str) -> None:
        """Compatibilité : choisit le premier utilisateur ou le premier groupe."""
        kind = next(k for k, v in KINDS.items() if v == value)
        self.mode = "person"
        names = self.entities[kind]
        if names:
            self._select(names[0], kind)

    def _on_mode(self, value: str) -> None:
        mode = next(k for k, v in MODES.items() if v == value)
        if mode != self.mode:
            self.mode = mode
            self._build_view()

    def _entity_button(self, kind: str, name: str, command) -> ctk.CTkButton:
        disabled = kind == "users" and name in self.disabled_users
        btn = ctk.CTkButton(
            self.entity_list, text=f"{name}   · désactivé" if disabled else name, anchor="w",
            height=34, corner_radius=8, fg_color="transparent", hover_color=SURFACE_HI,
            font=self.f_body, text_color=FG_MUTED if disabled else FG, command=command)
        btn.pack(fill="x", padx=4, pady=1)
        if disabled:
            tip(btn, "Ce compte est désactivé sur le NAS : il ne peut pas se connecter.")
        self.entity_buttons[f"{kind}:{name}"] = btn
        return btn

    def _fill_entities(self) -> None:
        for widget in self.entity_list.winfo_children():
            widget.destroy()
        self.entity_buttons = {}
        if self.mode == "folder":
            self.lbl_question.configure(text="Choisis un dossier :")
            names = [s["name"] for s in self.shares]
            for name in names:
                self._entity_button("shares", name, lambda n=name: self._select_folder(n))
            if not names:
                self.lbl_mode.configure(text="VUE PAR DOSSIER")
                self._label(self.entity_list, "Aucun dossier lu", color=FG_MUTED,
                            font=self.f_small).pack(pady=12)
                self._refresh_changed_count()
                return
            self._select_folder(self.folder if self.folder in names else names[0])
            self._refresh_changed_count()
            return

        self.lbl_question.configure(text="Choisis une personne :")
        for name in self.entities["users"]:
            self._entity_button("users", name, lambda n=name: self._select(n, "users"))
        if self.entities["groups"]:
            tip(self._label(self.entity_list, "GROUPES", font=self.f_caps, color=FG_MUTED),
                "Un groupe donne ses droits à tous ses membres. Le plus simple est de régler les "
                "droits par personne ; les groupes restent là pour ceux qui s'en servent.").pack(
                anchor="w", padx=12, pady=(12, 2))
            for name in self.entities["groups"]:
                self._entity_button("groups", name, lambda n=name: self._select(n, "groups"))
        previous, self.selected = self.selected, None
        names = self.entities[self.kind]
        if previous in names:
            self._select(previous, self.kind)
        else:
            # Premier compte actif par défaut : « admin » est souvent désactivé.
            active = [n for n in self.entities["users"] if n not in self.disabled_users]
            first = (active or self.entities["users"] or [None])[0]
            if first is not None:
                self._select(first, "users")
            elif self.entities["groups"]:
                self._select(self.entities["groups"][0], "groups")
            else:
                self.lbl_title.configure(text="Droits")
                self.lbl_mode.configure(text="VUE PAR PERSONNE")
                self._sync_switches()
        self._refresh_changed_count()

    def _highlight(self, key: str) -> None:
        for other, btn in self.entity_buttons.items():
            btn.configure(fg_color=SURFACE_HI if other == key else "transparent")

    def _select(self, name: str, kind: str | None = None) -> None:
        kind = kind or self.kind
        if self.mode != "person":  # lien depuis la vue par dossier
            self.mode, self.kind, self.selected = "person", kind, name
            self._build_view()
            return
        self.kind, self.selected = kind, name
        self._highlight(f"{kind}:{name}")
        prefix = "Ce que peut ouvrir" if kind == "users" else "Ce que donne le groupe"
        self.lbl_title.configure(text=f"{prefix} {name}")
        self.lbl_mode.configure(text=(f"VUE PAR PERSONNE  ·  {'une personne' if kind == 'users' else 'un groupe'}"
                                      " → tous les dossiers"))
        self._sync_switches()

    def _select_folder(self, share: str) -> None:
        if self.mode != "folder":  # lien depuis la vue par personne
            self.mode, self.folder = "folder", share
            self._build_view()
            return
        self.folder = share
        self._highlight(f"shares:{share}")
        self.lbl_title.configure(text=f"Qui a accès à {share}")
        self.lbl_mode.configure(text="VUE PAR DOSSIER  ·  un dossier → toutes les personnes")
        self._on_write_mode()
        self.col_labels[0].configure(text="PERSONNE")
        self._build_people_rows()

    def _unread(self, share: str, *kinds: str) -> bool:
        """Vrai si les droits de ce dossier n'ont pas été lus (comptes, groupes ou les deux)."""
        return any(share not in self.current[kind] for kind in kinds)

    # ----------------------------------------------------------- vue par dossier

    def _memberships(self) -> dict[str, list[str]] | None:
        return groups_of(self.snapshot)

    def _is_admin(self, user: str, memberships: dict[str, list[str]]) -> bool:
        return any(g in PROTECTED_GROUPS for g in memberships.get(user, []))

    def _build_people_rows(self) -> None:
        for widget in self.share_list.winfo_children():
            widget.destroy()
        self.share_switches, self.share_notes, self.share_access = {}, {}, {}
        self.people_switches, self.people_notes, self.people_access = {}, {}, {}
        memberships = self._memberships()
        if memberships is None:
            self._label(self.share_list, "Les membres des groupes n'ont pas pu être lus : la vue par "
                        "dossier reste en lecture seule. Utilise la vue par personne.",
                        color=WARN, font=self.f_small, wraplength=520, justify="left").pack(
                anchor="w", padx=10, pady=(4, 8))
        box_style = dict(text="", width=24, checkbox_width=22, checkbox_height=22,
                         corner_radius=6, border_width=2, border_color=FG_MUTED,
                         fg_color=ACCENT, hover_color=ACCENT_HOVER, checkmark_color=FG)
        for user in self.entities["users"]:
            row = ctk.CTkFrame(self.share_list, fg_color=FIELD_BG, corner_radius=10)
            row.pack(fill="x", padx=6, pady=3)
            row.grid_columnconfigure(0, weight=1)
            left = ctk.CTkFrame(row, fg_color="transparent")
            left.grid(row=0, column=0, sticky="w", padx=10, pady=4)
            line = ctk.CTkFrame(left, fg_color="transparent")
            line.pack(anchor="w")
            disabled = user in self.disabled_users
            link = ctk.CTkButton(line, text=user, anchor="w", width=0, height=24, fg_color="transparent",
                                 hover_color=SURFACE_HI, font=self.f_bold,
                                 text_color=FG_MUTED if disabled else FG,
                                 command=lambda u=user: self._select(u, "users"))
            link.pack(side="left")
            tip(link, f"Voir tout ce que {user} peut ouvrir.")
            note = self._label(line, "désactivé" if disabled else "", font=self.f_small, color=FG_MUTED)
            note.pack(side="left", padx=6)
            tip(note, "")
            real = self._label(left, "", font=self.f_small, color=FG_DIM)
            real.pack(anchor="w", padx=6)
            boxes = {}
            for col, key in ((1, "r"), (2, "rw")):
                cell = ctk.CTkFrame(row, fg_color="transparent", width=90)
                cell.grid(row=0, column=col)
                box = ctk.CTkCheckBox(cell, command=lambda u=user, k=key: self._on_person_toggle(u, k),
                                      **box_style)
                box.pack(padx=33)
                boxes[key] = box
            self.people_switches[user], self.people_notes[user], self.people_access[user] = boxes, note, real
        self._sync_people()

    def _sync_people(self) -> None:
        memberships = self._memberships()
        share = self.folder
        unread = self._unread(share, "users", "groups")
        for user, boxes in getattr(self, "people_switches", {}).items():
            item = access(user, share, self.desired["users"], self.desired["groups"],
                          (memberships or {}).get(user, []))
            admin = memberships is not None and self._is_admin(user, memberships)
            locked = memberships is None or unread or admin or item.right in SPECIAL_RIGHTS
            for key, box in boxes.items():
                on = item.right == "rw" if key == "rw" else item.right in ("r", "rw")
                box.select() if on else box.deselect()
                box.configure(state="disabled" if locked else "normal")
            note = self.people_notes[user]
            if admin:
                label = "administrateur"
                if user in self.disabled_users:
                    label += " · désactivé"
                note.configure(text=label, text_color=FG_MUTED)
                note._relax_tooltip.text = ("Les administrateurs gardent toujours l'accès : leurs "
                                            "droits se règlent dans DSM.")
            elif unread:
                note.configure(text=UNREAD[0], text_color=WARN)
                note._relax_tooltip.text = UNREAD[1]
            elif item.right in SPECIAL_RIGHTS:
                label, help_text = SPECIAL_RIGHTS[item.right]
                note.configure(text=label, text_color=WARN)
                note._relax_tooltip.text = help_text
            real = self.people_access[user]
            real.configure(text=describe(item) if memberships is not None and not unread else "",
                           text_color=WARN if item.from_groups and not admin else FG_DIM)

    def _on_person_toggle(self, user: str, key: str) -> None:
        boxes = self.people_switches[user]
        read, write = boxes["r"].get() == 1, boxes["rw"].get() == 1
        if key == "rw" and write:
            read = True
        if key == "r" and not read:
            write = False
        target = "rw" if write else "r" if read else ""
        memberships = self._memberships()
        if memberships is None:
            self._sync_people()
            return
        try:
            set_access(self.folder, user, target, self.desired["users"], self.desired["groups"],
                       memberships, skip=self.disabled_users)
        except ValueError:
            pass
        self._sync_people()
        self._refresh_changed_count()

    def _build_share_rows(self) -> None:
        self.share_switches = {}
        self.share_notes = {}
        self.share_access = {}
        if not self.shares:
            self._label(self.share_list, "Aucun dossier partagé lu.", color=FG_MUTED).pack(pady=20)
            return
        box_style = dict(text="", width=24, checkbox_width=22, checkbox_height=22,
                         corner_radius=6, border_width=2, border_color=FG_MUTED,
                         fg_color=ACCENT, hover_color=ACCENT_HOVER, checkmark_color=FG)
        for share in self.shares:
            name = share["name"]
            row = ctk.CTkFrame(self.share_list, fg_color=FIELD_BG, corner_radius=10)
            row.pack(fill="x", padx=6, pady=4)
            row.grid_columnconfigure(0, weight=1)
            left = ctk.CTkFrame(row, fg_color="transparent")
            left.grid(row=0, column=0, sticky="w", padx=14, pady=8)
            line = ctk.CTkFrame(left, fg_color="transparent")
            line.pack(anchor="w")
            link = ctk.CTkButton(line, text=name, anchor="w", width=0, height=24,
                                 fg_color="transparent", hover_color=SURFACE_HI, font=self.f_bold,
                                 text_color=FG, command=lambda n=name: self._select_folder(n))
            link.pack(side="left")
            tip(link, f"Voir qui a accès à {name}.")
            if share.get("enable_recycle_bin"):
                badge = ctk.CTkFrame(line, fg_color=SURFACE_HI, corner_radius=8)
                badge.pack(side="left", padx=8)
                self._label(badge, "corbeille", font=self.f_small, color=FG_DIM).pack(padx=8, pady=1)
            note = self._label(line, "", font=self.f_small, color=WARN)
            note.pack(side="left", padx=8)
            tip(note, "")  # texte choisi selon le compte affiché
            self.share_notes[name] = note
            if share.get("vol_path"):
                self._label(left, f"{share['vol_path']}/{name}", font=self.f_small,
                            color=FG_MUTED).pack(anchor="w")
            real = self._label(left, "", font=self.f_small, color=FG_DIM)
            real.pack(anchor="w")
            tip(real, "")
            self.share_access[name] = real
            boxes = {}
            for col, key in ((1, "r"), (2, "rw")):
                cell = ctk.CTkFrame(row, fg_color="transparent", width=90)
                cell.grid(row=0, column=col)
                box = ctk.CTkCheckBox(cell, command=lambda s=name, k=key: self._on_toggle(s, k),
                                      **box_style)
                box.pack(padx=33)
                boxes[key] = box
            self.share_switches[name] = boxes

    def _sync_switches(self) -> None:
        matrix = self.desired[self.kind]
        for share, boxes in self.share_switches.items():
            right = matrix.get(share, {}).get(self.selected, "") if self.selected else ""
            # « Pas d'accès » et « Personnalisé » se règlent dans DSM : cases verrouillées.
            unread = bool(self.selected) and self._unread(share, self.kind)
            system = self.kind == "groups" and bool(self.selected) and is_locked_group(self.selected)
            locked = unread or system or right in SPECIAL_RIGHTS
            for key, box in boxes.items():
                on = right == "rw" if key == "rw" else right in ("r", "rw")
                box.select() if on else box.deselect()
                box.configure(state="normal" if self.selected and not locked else "disabled")
            note = self.share_notes.get(share)
            if note is not None:
                label, help_text = (UNREAD if unread else SPECIAL_RIGHTS.get(
                    right, LOCKED_GROUP if system else ("", "")))
                note.configure(text=label)
                note._relax_tooltip.text = help_text
        self._sync_access()

    def _sync_access(self) -> None:
        """Accès réel du compte affiché, droits des groupes compris, d'après les cases cochées."""
        memberships = groups_of(self.snapshot)
        for share, label in self.share_access.items():
            if (self.kind != "users" or not self.selected or memberships is None
                    or self._unread(share, "users", "groups")):
                label.configure(text="")
                label._relax_tooltip.text = ""
                continue
            item = access(self.selected, share, self.desired["users"], self.desired["groups"],
                          memberships.get(self.selected, []))
            label.configure(text=describe(item), text_color=WARN if item.from_groups else FG_DIM)
            label._relax_tooltip.text = (
                "Ce que la personne peut vraiment faire sur ce dossier : son droit à elle, plus "
                "ceux de ses groupes. « Pas d'accès » l'emporte sur tout ; sinon, le droit le plus "
                "large gagne. En orange : l'accès vient d'un groupe, pas des cases ci-contre. "
                "Calculé d'après les cases cochées, avant application.")

    def _on_toggle(self, share: str, key: str) -> None:
        if not self.selected:
            return
        boxes = self.share_switches[share]
        read, write = boxes["r"].get() == 1, boxes["rw"].get() == 1
        if key == "rw" and write:
            boxes["r"].select()
            read = True
        if key == "r" and not read and write:
            boxes["rw"].deselect()
            write = False
        right = "rw" if write else "r" if read else ""
        self.desired[self.kind].setdefault(share, {})[self.selected] = right
        self._sync_access()
        self._refresh_changed_count()

    # ------------------------------------------------------------------
    # Plan dry-run
    # ------------------------------------------------------------------
    def plan_actions(self) -> list[dict[str, str]]:
        actions = []
        for kind in ("users", "groups"):
            for action in build_plan(self.current[kind], self.desired[kind]):
                if kind == "groups":
                    action = dict(action, label=action["label"].replace(
                        f" : {action['user']} —", f" : groupe {action['user']} —", 1))
                actions.append(action)
        return actions

    def _refresh_changed_count(self) -> None:
        counts = count_changes(self.plan_actions())
        total = sum(counts.values())
        self.lbl_changed.configure(text=resume_changements(counts),
                                   text_color=OK_GREEN if total else FG_DIM)

    def _show_plan(self) -> None:
        actions = self.plan_actions()
        win = ctk.CTkToplevel(self.root, fg_color=BG)
        win.title("Changements prévus — simulation, rien n'est appliqué")
        win.geometry("680x500")
        win.transient(self.root)
        self._label(win, "Changements prévus", font=self.f_h1).pack(anchor="w", padx=20, pady=(18, 0))
        self._label(win, "Simulation : voici ce qui changerait. Rien n'a été modifié sur le NAS.",
                    font=self.f_small, color=ACCENT).pack(anchor="w", padx=20, pady=(0, 10))
        text = ctk.CTkTextbox(win, fg_color=SURFACE, text_color=FG, corner_radius=RADIUS,
                              border_width=1, border_color=BORDER,
                              font=ctk.CTkFont(family="Consolas", size=12), wrap="word")
        add_context_menu(text, editable=False)
        text.pack(fill="both", expand=True, padx=20, pady=(0, 12))
        text.tag_config("ajout", foreground=OK_GREEN)
        text.tag_config("retrait", foreground=DANGER)
        text.tag_config("modification", foreground="#ffb36b")
        if not actions:
            text.insert("end", "Aucune différence : l'état coché correspond au NAS.\n")
        else:
            for action in actions:
                prefix = {"ajout": "+", "retrait": "−", "modification": "~"}.get(action["kind"], "?")
                text.insert("end", f"{prefix} {action['label']}\n", action["kind"])
            counts = count_changes(actions)
            text.insert("end", f"\nTotal : {resume_changements(counts)}\n")
            handoffs = group_handoffs(changes_from(self.current, self.desired))
            if handoffs:
                text.insert("end", "\nEn résumé (les autres membres gardent leur accès) :\n")
                for handoff in handoffs:
                    text.insert("end", f"  {handoff}\n")
            self._insert_losses(text, changes_from(self.current, self.desired))
        allowed = self._write_section(win, text) if self.var_write.get() and actions else []
        text.configure(state="disabled")
        buttons = ctk.CTkFrame(win, fg_color="transparent")
        buttons.pack(fill="x", padx=20, pady=(0, 16))
        self._secondary(buttons, "Fermer", win.destroy, width=120).pack(side="right")
        if allowed:
            tip(self._primary(buttons, "Appliquer…",
                              lambda: self._confirm_apply(allowed, "application", win), width=150),
                "Demande une confirmation et le mot de passe avant le moindre changement.").pack(
                side="right", padx=(0, 8))
        win.after(100, win.lift)

    def _plan_window(self, lines: list[tuple[str, str, str]], extra: list[tuple[str, str]],
                     allowed: list) -> ctk.CTkToplevel:
        """Fenêtre « Changements prévus » : lignes (signe, texte, couleur), puis le bouton Appliquer."""
        win = ctk.CTkToplevel(self.root, fg_color=BG)
        win.title("Changements prévus — simulation, rien n'est appliqué")
        win.geometry("680x500")
        win.transient(self.root)
        self._label(win, "Changements prévus", font=self.f_h1).pack(anchor="w", padx=20, pady=(18, 0))
        self._label(win, "Simulation : voici ce qui changerait. Rien n'a été modifié sur le NAS.",
                    font=self.f_small, color=ACCENT).pack(anchor="w", padx=20, pady=(0, 10))
        text = ctk.CTkTextbox(win, fg_color=SURFACE, text_color=FG, corner_radius=RADIUS,
                              border_width=1, border_color=BORDER,
                              font=ctk.CTkFont(family="Consolas", size=12), wrap="word")
        add_context_menu(text, editable=False)
        text.pack(fill="both", expand=True, padx=20, pady=(0, 12))
        text.tag_config("ajout", foreground=OK_GREEN)
        text.tag_config("retrait", foreground=DANGER)
        text.tag_config("modification", foreground="#ffb36b")
        if not lines:
            text.insert("end", "Aucune différence : l'état voulu correspond au NAS.\n")
        for sign, label, tag in lines:
            text.insert("end", f"{sign} {label}\n", tag)
        for label, tag in extra:
            text.insert("end", f"{label}\n", tag)
        text.configure(state="disabled")
        self.plan_text = text
        buttons = ctk.CTkFrame(win, fg_color="transparent")
        buttons.pack(fill="x", padx=20, pady=(0, 16))
        self._secondary(buttons, "Fermer", win.destroy, width=120).pack(side="right")
        if allowed:
            tip(self._primary(buttons, "Appliquer…",
                              lambda: self._confirm_apply(allowed, "application", win), width=150),
                "Demande une confirmation et le mot de passe avant le moindre changement.").pack(
                side="right", padx=(0, 8))
        win.after(100, win.lift)
        return win

    # ------------------------------------------------------------------
    # Mode écriture (v0.3)
    # ------------------------------------------------------------------
    def _on_write_mode(self) -> None:
        on = self.var_write.get()
        if getattr(self, "lbl_hint", None) is not None and self.lbl_hint.winfo_exists():
            if self.mode == "folder":
                base = ("Coche qui doit avoir accès. Si tu retires quelqu'un qui avait accès par un "
                        "groupe, les autres membres gardent le leur.")
            else:
                base = "Coche les droits souhaités puis « Voir les changements prévus »."
            self.lbl_hint.configure(
                text=(f"{base}\nMode écriture : on peut appliquer, seulement sur les dossiers "
                      "autorisés (vue « Par dossier »)." if on else f"{base} Rien n'est modifié sur le NAS."),
                text_color=WARN if on else FG_DIM, justify="left")
        self.root.title("RelaxNAS — configuration DSM" + (" (mode écriture)" if on else " (lecture seule)"))
        self._sync_authorize()

    def _sync_authorize(self) -> None:
        """L'interrupteur d'autorisation n'apparaît qu'en mode écriture, dans la vue par dossier."""
        switch = getattr(self, "sw_authorize", None)
        if switch is None or not switch.winfo_exists():
            return
        if self.var_write.get() and self.mode == "folder" and self.folder:
            self.var_authorized.set(self.folder in self.authorized_shares)
            switch.pack(anchor="w", pady=(6, 0))
        else:
            switch.pack_forget()

    def _on_authorize(self) -> None:
        share = self.folder
        if not share:
            return
        if not self.var_authorized.get():
            self.authorized_shares.discard(share)
            return
        if share != TEST_SHARE and not messagebox.askyesno(
                "Autoriser ce dossier",
                f"RelaxNAS pourra modifier les droits du dossier « {share} » pendant cette séance, "
                "toujours après ta confirmation et avec retour arrière possible.\n\nAutoriser ?"):
            self.var_authorized.set(False)
            return
        self.authorized_shares.add(share)

    def _insert_losses(self, text: ctk.CTkTextbox, changes: list[Change]) -> None:
        """Nomme ceux qui perdront vraiment un accès, avant d'appliquer."""
        losses = access_losses(changes, self.current, self._memberships(), self.disabled_users,
                               set(self.snapshot.get("group_members") or {}))
        if losses:
            text.tag_config("perte", foreground=WARN)
            text.insert("end", "\n\nAttention, accès retirés ou réduits :\n", "perte")
            text.insert("end", "\n".join(f"  {loss}" for loss in losses) + "\n", "perte")

    def _write_section(self, win: tk.Misc, text: ctk.CTkTextbox) -> list[Change]:
        """Ajoute au plan ce qui sera appliqué ou ignoré ; renvoie les changements applicables."""
        changes = changes_from(self.current, self.desired)
        allowed = [c for c in changes if not refusal(c, self.authorized_shares)]
        ignored = [c for c in changes if refusal(c, self.authorized_shares)]
        text.insert("end", f"\nMode écriture : {nb(len(allowed), 'changement')} "
                           f"{accord(len(allowed), 'applicable', 'applicables')}.\n")
        for change in ignored:
            reason = refusal(change, self.authorized_shares)
            if reason == "dossier non autorisé":
                reason += " : à autoriser dans la vue « Par dossier »"
            text.insert("end", f"  ignoré : {change.label()} ({reason})\n", "retrait")
        return allowed

    def _confirm_apply(self, changes: list[Change], action: str, parent: tk.Misc | None = None) -> None:
        """Confirmation : liste, sauvegarde DSM, mot de passe redemandé (jamais gardé)."""
        if not self.endpoint:
            messagebox.showerror("Impossible d'appliquer", "Relis d'abord le NAS.")
            return
        rollback = action == "retour arrière"
        win = ctk.CTkToplevel(self.root, fg_color=BG)
        win.title("Retour arrière" if rollback else "Appliquer sur le NAS")
        win.geometry("660x560")
        win.transient(self.root)
        self._label(win, "Retour arrière" if rollback else "Appliquer sur le NAS",
                    font=self.f_h1).pack(anchor="w", padx=20, pady=(18, 0))
        self._label(win, f"{nb(len(changes), 'changement')}, un par un. Chacun est relu sur le NAS ; "
                         "RelaxNAS s'arrête au premier écart.",
                    font=self.f_small, color=FG_DIM).pack(anchor="w", padx=20, pady=(0, 8))
        box = ctk.CTkTextbox(win, fg_color=SURFACE, text_color=FG, corner_radius=RADIUS, height=150,
                             border_width=1, border_color=BORDER, wrap="word",
                             font=ctk.CTkFont(family="Consolas", size=12))
        add_context_menu(box, editable=False)
        box.pack(fill="both", expand=True, padx=20)
        box.insert("end", "\n".join(c.label() for c in changes))
        if domain_of(changes) == "rights":
            self._insert_losses(box, changes)  # seulement ce qui sera vraiment appliqué
        box.configure(state="disabled")
        self.confirm_text = box

        checked = tk.BooleanVar(master=win, value=rollback)
        if not rollback:
            self._label(win, "Avant d'appliquer, fais une sauvegarde de la configuration dans DSM :\n"
                             "Panneau de configuration → Mise à jour et restauration → "
                             "Sauvegarde de configuration → Sauvegarder.",
                        font=self.f_small, color=WARN, justify="left").pack(anchor="w", padx=20, pady=(10, 4))
            ctk.CTkCheckBox(win, text="C'est fait (ou je choisis de m'en passer pour cet essai)",
                            variable=checked, font=self.f_small, text_color=FG, fg_color=ACCENT,
                            hover_color=ACCENT_HOVER, command=lambda: refresh()).pack(anchor="w", padx=20)
        self._label(win, f"Mot de passe de {self.endpoint['account']} (non enregistré) :",
                    font=self.f_small, color=FG_DIM).pack(anchor="w", padx=20, pady=(10, 2))
        pwd = self._entry(win, "Mot de passe", show="•")
        pwd.pack(fill="x", padx=20)
        status = self._label(win, "", font=self.f_small, color=FG_DIM)
        status.pack(anchor="w", padx=20, pady=(6, 0))
        buttons = ctk.CTkFrame(win, fg_color="transparent")
        buttons.pack(fill="x", padx=20, pady=(8, 16))
        go = self._primary(buttons, "Revenir en arrière" if rollback else "Appliquer", lambda: start(),
                           width=180)
        go.pack(side="right", padx=(8, 0))
        self._secondary(buttons, "Annuler", win.destroy, width=120).pack(side="right")

        def refresh(_event=None) -> None:
            ready = checked.get() and bool(pwd.get())
            go.configure(state="normal" if ready else "disabled",
                         fg_color=ACCENT if ready else SURFACE_HI)

        pwd.bind("<KeyRelease>", refresh)
        refresh()

        def start() -> None:
            if str(go.cget("state")) == "disabled":
                return
            password = pwd.get()
            go.configure(state="disabled", text="En cours…")
            status.configure(text="Connexion au NAS…", text_color=FG_DIM)
            threading.Thread(target=lambda: self._run_apply(changes, action, password, win),
                             daemon=True).start()

        win.after(100, win.lift)
        if parent is not None:
            parent.destroy()

    def _run_apply(self, changes: list[Change], action: str, password: str, win: tk.Misc) -> None:
        """Dans un fil à part : connexion, copie avant, application, journal, déconnexion."""
        ep = self.endpoint
        client = DsmClient(ep["host"], port=ep["port"], scheme=ep["scheme"], verify=ep["verify"],
                           write_enabled=True)
        client.writable_shares = frozenset(self.authorized_shares)
        domain = domain_of(changes)
        if domain != "rights":
            client.writable_shares = frozenset()
        error, journal, before = None, None, None
        try:
            client.api_info(API_NAMES)
            client.login(ep["account"], password)
            if action == "application":
                try:
                    before = save_snapshot(self.snapshot, dossier.ready())
                except OSError as exc:
                    raise DsmError("La copie de l'état avant n'a pas pu être enregistrée dans "
                                   f"{dossier.files_dir()} : rien n'a été modifié ({exc}).") from exc
            if domain == "accounts":
                accounts.apply_account_changes(client, changes, ep["account"], self._admins())
            elif domain == "folders":
                folders.apply_folder_changes(client, changes)
            else:
                apply_changes(client, changes)
        except DsmError as exc:
            error = exc
        except Exception as exc:  # noqa: BLE001 — la fenêtre ne doit jamais rester bloquée
            error = DsmError(f"Erreur inattendue : {exc}")
        finally:
            try:
                client.logout()
            except Exception:  # noqa: BLE001 — se déconnecter n'empêche jamais d'écrire le journal
                pass
        if any(c.status != "prévu" for c in changes):
            info = self.snapshot.get("dsm_info", {}) or {}
            nas = f"{info.get('hostname', ep['host'])} · {info.get('model', '')}"
            try:
                journal = {"accounts": accounts.save_journal, "folders": folders.save_journal,
                           "rights": save_journal}[domain](changes, nas, action, dossier.ready())
            except (OSError, TypeError, ValueError) as exc:
                if error is None:
                    error = DsmError(f"Le journal n'a pas pu être enregistré : {exc}")
        self.root.after(0, lambda: self._on_applied(changes, action, error, journal, before, win))

    def _on_applied(self, changes: list[Change], action: str, error: Exception | None,
                    journal: Path | None, before: Path | None, win: tk.Misc) -> None:
        if win.winfo_exists():
            win.destroy()
        domain = domain_of(changes)
        on_accounts = domain == "accounts"
        if on_accounts:
            self._accounts_applied(changes)
        if domain == "folders":
            self._folders_applied(changes)
        if domain != "rights":
            self._refresh_stats()  # un compte, un groupe ou un dossier a pu être créé
        for change in (changes if domain == "rights" else []):  # l'écran reflète ce que le NAS a relu
            if change.read_back is not None:
                for matrix in (self.current, self.desired):
                    matrix[change.kind].setdefault(change.share, {})[change.name] = change.read_back
        if self.view == "rights" and self.mode == "folder" and getattr(self, "people_switches", None):
            self._sync_people()
            self._refresh_changed_count()
        elif self.view == "rights" and self.share_switches:
            self._sync_switches()
            self._refresh_changed_count()
        elif self.view == "accounts" and on_accounts:
            self._fill_accounts()
        elif self.view == "folders" and domain == "folders":
            self._fill_folders()

        done = [c for c in changes if c.status == "appliqué"]
        ok = error is None and len(done) == len(changes)
        res = ctk.CTkToplevel(self.root, fg_color=BG)
        res.title("Résultat")
        res.geometry("660x480")
        res.transient(self.root)
        title = ("Retour arrière terminé" if action == "retour arrière" else "Changements appliqués") \
            if ok else "Application incomplète"
        self._label(res, title, font=self.f_h1, color=OK_GREEN if ok else WARN).pack(
            anchor="w", padx=20, pady=(18, 4))
        box = ctk.CTkTextbox(res, fg_color=SURFACE, text_color=FG, corner_radius=RADIUS,
                             border_width=1, border_color=BORDER, wrap="word",
                             font=ctk.CTkFont(family="Consolas", size=12))
        add_context_menu(box, editable=False)
        box.pack(fill="both", expand=True, padx=20)
        if error is not None:
            box.insert("end", f"{error}\n\n")
        back = {"accounts": accounts.rollback_of, "folders": folders.rollback_of,
                "rights": rollback_of}[domain](changes)
        line_of = {"accounts": accounts.line, "folders": folders.line, "rights": line}[domain]
        box.insert("end", "\n".join(line_of(c) for c in changes))
        if domain == "folders" and action == "application" and any(
                c.action == "create" and c.status == "appliqué" for c in changes):
            box.insert("end", "\n\nUn dossier créé n'est accessible qu'aux administrateurs. Pour "
                              "choisir qui y a accès : onglet « Droits des dossiers » → « Par dossier ». "
                              "RelaxNAS ne supprime jamais un dossier : « Revenir en arrière » ne "
                              "défait que les réglages. Pour le supprimer : DSM → Dossier partagé.")
        if on_accounts and action == "application":
            if any(c.action == "create" and c.status == "appliqué" for c in changes):
                box.insert("end", "\n\nUn compte créé n'est jamais supprimé par RelaxNAS : « Revenir "
                                  "en arrière » le désactive. Pour le supprimer : DSM → Utilisateur.")
            if any(c.action == "gcreate" and c.status == "appliqué" for c in changes):
                box.insert("end", "\n\nUn groupe créé n'est jamais supprimé par RelaxNAS : « Revenir "
                                  "en arrière » le vide. Pour le supprimer : DSM → Groupe.")
        if any(c.status == "incertain" for c in changes):
            box.insert("end", "\n\n« ? » : le changement est parti, mais RelaxNAS ne sait pas si le "
                              "NAS l'a appliqué. Vérifie dans DSM ou relis le NAS." +
                              (" « Revenir en arrière » le vérifie aussi, et ne défait que ce qui a "
                               "changé." if action == "application" and back else ""))
        if before is not None:
            box.insert("end", f"\n\nCopie de l'état avant : {before.resolve()}")
        if journal is not None:
            box.insert("end", f"\n{'' if before is not None else chr(10)}Journal : {journal.resolve()}")
        box.configure(state="disabled")
        buttons = ctk.CTkFrame(res, fg_color="transparent")
        buttons.pack(fill="x", padx=20, pady=(8, 16))
        self._secondary(buttons, "Fermer", res.destroy, width=120).pack(side="right")
        if before is not None or journal is not None:
            tip(self._secondary(buttons, "Ouvrir le dossier", self._open_files, width=150),
                "Le dossier où RelaxNAS range les copies et les journaux, toujours le même.").pack(side="left")
        if action == "application" and back:
            tip(self._primary(buttons, "Revenir en arrière",
                              lambda: self._confirm_apply(back, "retour arrière", res), width=180),
                "Remet les droits d'avant, un par un, avec relecture.").pack(side="right", padx=(0, 8))
        res.after(100, res.lift)

    def _files_dir(self) -> str:
        try:
            return str(dossier.ready())
        except OSError:
            return str(Path.home())

    def _open_files(self) -> None:
        if not dossier.open_dir(dossier.files_dir()):
            messagebox.showinfo("Dossier des copies", f"Le dossier est ici :\n{dossier.files_dir()}")

    def _save_json(self) -> None:
        self.snapshot["security_report"] = [f.to_dict() for f in self.findings]
        try:
            path = save_snapshot(self.snapshot, dossier.ready())
        except OSError as exc:
            messagebox.showerror("Copie non enregistrée",
                                 f"Impossible d'écrire dans {dossier.files_dir()} : {exc}")
            return
        messagebox.showinfo("Copie enregistrée",
                            f"La copie de la configuration est enregistrée ici :\n{path.resolve()}")

    def _save_report(self) -> None:
        try:
            from .report import report_filename, save_report
        except ImportError:
            messagebox.showerror("Rapport non enregistré", MISSING_PDF)
            return
        chosen = filedialog.asksaveasfilename(
            parent=self.root, title="Enregistrer le rapport", defaultextension=".pdf",
            filetypes=[("Document PDF", "*.pdf")], initialfile=report_filename(self.snapshot),
            initialdir=self._files_dir())
        if not chosen:
            return
        try:
            path = save_report(self.snapshot, Path(chosen), self.findings)
        except OSError:
            messagebox.showerror(
                "Rapport non enregistré",
                "Impossible d'écrire ce fichier. S'il est déjà ouvert, ferme-le, "
                "ou choisis un autre dossier.")
            return
        messagebox.showinfo("Rapport enregistré", f"Le rapport est enregistré ici :\n{path.resolve()}")


def run_gui(
    host: str | None = None,
    port: int | None = None,
    user: str | None = None,
    insecure: bool = False,
) -> None:
    root = ctk.CTk()
    app = RelaxNasApp(root, host=host, port=port, user=user, insecure=insecure)
    if settings.load()["help_at_start"]:  # rassure le débutant ; décochable dans la fenêtre
        root.after(600, app.show_help)
    root.mainloop()
