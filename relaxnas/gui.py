"""Interface graphique RelaxNAS (CustomTkinter).

Écran 1 : connexion. Écran 2 : droits des utilisateurs et des groupes sur
les dossiers partagés, à cocher. Fenêtre « plan » : dry-run des différences.
Aucune modification du NAS : l'application du profil arrivera en v0.3,
après récapitulatif validé.

Lancement : python -m relaxnas --gui
"""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

from .dsm_client import DsmClient, DsmError
from .export import save_snapshot
from .inventory import Inventory
from .planner import build_plan, count_changes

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

RADIUS = 14
KINDS = {"users": "Utilisateurs", "groups": "Groupes"}


def _body_family(root: tk.Misc) -> str:
    import tkinter.font as tkfont

    families = set(tkfont.families(root))
    for candidate in ("Segoe UI Variable Text", "Segoe UI", "Ubuntu", "Noto Sans", "DejaVu Sans"):
        if candidate in families:
            return candidate
    return "Helvetica"


def is_disabled(user: dict[str, Any]) -> bool:
    expired = user.get("expired")
    return expired is True or (isinstance(expired, str) and expired.lower() == "now")


class RelaxNasApp:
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
        self.selected: str | None = None
        self.entity_buttons: dict[str, ctk.CTkButton] = {}
        self.share_switches: dict[str, dict[str, ctk.CTkCheckBox]] = {}
        self.last_login: dict[str, Any] = {}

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
        return entry

    def _label(self, parent, text, font=None, color=FG, **kw) -> ctk.CTkLabel:
        return ctk.CTkLabel(parent, text=text, font=font or self.f_body, text_color=color, **kw)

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
        self.ent_host = self._entry(inner, "192.168.1.6")
        self.ent_host.grid(row=1, column=0, sticky="ew", padx=(0, 10))
        self.ent_port = self._entry(inner, "5001")
        self.ent_port.configure(width=90)
        self.ent_port.grid(row=1, column=1, sticky="e")

        caption(2, "COMPTE ADMINISTRATEUR")
        self.ent_user = self._entry(inner, "admin")
        self.ent_user.grid(row=3, column=0, columnspan=2, sticky="ew")

        caption(4, "MOT DE PASSE")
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
        ctk.CTkSwitch(opts, text="HTTPS", variable=self.var_https,
                      command=self._on_https_toggle, **switch_style).pack(side="left", padx=(0, 22))
        ctk.CTkSwitch(opts, text="Certificat auto-signé", variable=self.var_insecure,
                      **switch_style).pack(side="left")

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
        self._on_https_toggle()
        (self.ent_pass if host and user else self.ent_host).focus_set()

    def _toggle_password(self) -> None:
        hidden = self.ent_pass.cget("show") != ""
        self.ent_pass.configure(show="" if hidden else "•")
        self.btn_show.configure(text="Masquer" if hidden else "Afficher")

    def _on_https_toggle(self) -> None:
        self.ent_port.configure(placeholder_text="5001" if self.var_https.get() else "5000")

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
        if port_text and not port_text.isdigit():
            self._set_busy(False, "Le port doit être un nombre.", error=True)
            return
        scheme = "https" if self.var_https.get() else "http"
        if self.var_insecure.get():
            try:
                import urllib3

                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            except ImportError:
                pass

        self.last_login = {"host": host, "port": port_text, "user": account,
                           "https": self.var_https.get(), "insecure": self.var_insecure.get()}
        self._set_busy(True, f"Connexion à {host}…")
        client = DsmClient(host=host, port=int(port_text) if port_text else None,
                           scheme=scheme, verify=not self.var_insecure.get())
        inventory = Inventory(client)
        self.client = client

        def work() -> None:
            try:
                client.login(account, password)
                snapshot = inventory.collect()
                self.root.after(0, lambda: self._on_loaded(snapshot, None))
            except DsmError as exc:
                self.root.after(0, lambda exc=exc: self._on_loaded(None, exc))
            finally:
                client.logout()

        threading.Thread(target=work, daemon=True).start()

    def _on_loaded(self, snapshot: dict | None, error: Exception | None) -> None:
        if error is not None:
            hint = ""
            if getattr(error, "code", None) == 403:
                hint = "\nLa connexion avec 2FA n'est pas encore gérée ici : utilise la ligne de commande."
            self._set_busy(False, f"{error}{hint}", error=True)
            return
        self.load_snapshot(snapshot or {})

    # ------------------------------------------------------------------
    # Données
    # ------------------------------------------------------------------
    def load_snapshot(self, snapshot: dict[str, Any]) -> None:
        self.snapshot = snapshot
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
            "groups": [g["name"] for g in groups if g.get("name")]
            or sorted({n for m in self.current["groups"].values() for n in m}),
        }
        self.shares = [s for s in (snapshot.get("shares", {}) or {}).get("shares", []) if s.get("name")]
        self.kind = "users"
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
        self._secondary(top, "Changer de NAS", self._change_nas, height=34).pack(
            side="right", padx=18)
        self._stats(top).pack(side="right", padx=6)

        body = ctk.CTkFrame(self.container, fg_color=BG)
        body.pack(fill="both", expand=True, padx=16, pady=16)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        side = self._card(body, width=250)
        side.grid(row=0, column=0, sticky="nsw", padx=(0, 16))
        side.grid_propagate(False)
        side.pack_propagate(False)
        self.seg = ctk.CTkSegmentedButton(
            side, values=list(KINDS.values()), command=self._on_kind,
            selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
            unselected_color=FIELD_BG, unselected_hover_color=SURFACE_HI,
            fg_color=FIELD_BG, text_color=FG, font=self.f_small, corner_radius=8, height=32,
        )
        self.seg.set(KINDS[self.kind])
        self.seg.pack(fill="x", padx=12, pady=(12, 8))
        self.entity_list = ctk.CTkScrollableFrame(
            side, fg_color="transparent", scrollbar_button_color=BORDER,
            scrollbar_button_hover_color=FG_MUTED)
        self.entity_list.pack(fill="both", expand=True, padx=4, pady=(0, 8))

        main = self._card(body)
        main.grid(row=0, column=1, sticky="nsew")
        head = ctk.CTkFrame(main, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 4))
        self.lbl_title = self._label(head, "", font=self.f_h1)
        self.lbl_title.pack(anchor="w")
        self._label(head, "Coche les droits souhaités puis « Voir le plan ». Rien n'est modifié sur le NAS.",
                    font=self.f_small, color=FG_DIM).pack(anchor="w")

        cols = ctk.CTkFrame(main, fg_color="transparent")
        cols.pack(fill="x", padx=20, pady=(12, 2))
        cols.grid_columnconfigure(0, weight=1)
        for col, text in enumerate(("DOSSIER PARTAGÉ", "LECTURE", "ÉCRITURE")):
            self._label(cols, text, font=self.f_caps, color=FG_MUTED,
                        width=0 if col == 0 else 90).grid(row=0, column=col, sticky="w")
        self.share_list = ctk.CTkScrollableFrame(
            main, fg_color="transparent", scrollbar_button_color=BORDER,
            scrollbar_button_hover_color=FG_MUTED)
        self.share_list.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._build_share_rows()

        foot = ctk.CTkFrame(self.container, fg_color=SURFACE, corner_radius=0, height=64)
        foot.pack(fill="x", side="bottom")
        foot.pack_propagate(False)
        self.lbl_changed = self._label(foot, "Aucun changement", color=FG_DIM)
        self.lbl_changed.pack(side="left", padx=20)
        self._primary(foot, "Voir le plan (dry-run)", self._show_plan, width=200).pack(
            side="right", padx=(8, 18))
        self._secondary(foot, "Enregistrer l'instantané", self._save_json, width=190).pack(
            side="right")

        self._fill_entities()

    def _change_nas(self) -> None:
        """Écran de connexion pré-rempli ; le NAS lu reste en mémoire (bouton retour)."""
        last = self.last_login
        self._screen_connexion(
            host=last.get("host"),
            port=int(last["port"]) if str(last.get("port") or "").isdigit() else None,
            user=last.get("user"),
            insecure=last.get("insecure", False),
        )

    def _stats(self, parent: tk.Misc) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        services = self.snapshot.get("services", {}) or {}
        enabled = [k for k, v in services.items() if isinstance(v, dict)
                   and any(bool(val) for key, val in v.items() if key.startswith("enable"))]
        for value, label in (
            (len(self.entities["users"]), "utilisateurs"),
            (len(self.entities["groups"]), "groupes"),
            (len(self.shares), "dossiers"),
            (len(enabled), "services"),
        ):
            chip = ctk.CTkFrame(frame, fg_color=FIELD_BG, corner_radius=16)
            chip.pack(side="left", padx=4)
            self._label(chip, f"{value}", font=self.f_bold, color=ACCENT).pack(side="left", padx=(12, 4), pady=4)
            self._label(chip, label, font=self.f_small, color=FG_DIM).pack(side="left", padx=(0, 12))
        return frame

    def _on_kind(self, value: str) -> None:
        self.kind = next(k for k, v in KINDS.items() if v == value)
        self._fill_entities()

    def _fill_entities(self) -> None:
        for widget in self.entity_list.winfo_children():
            widget.destroy()
        self.entity_buttons = {}
        names = self.entities[self.kind]
        if not names:
            self._label(self.entity_list, "Aucune donnée lue", color=FG_MUTED,
                        font=self.f_small).pack(pady=12)
        for name in names:
            disabled = self.kind == "users" and name in self.disabled_users
            text = f"{name}   · désactivé" if disabled else name
            btn = ctk.CTkButton(
                self.entity_list, text=text, anchor="w", height=36, corner_radius=8,
                fg_color="transparent", hover_color=SURFACE_HI, font=self.f_body,
                text_color=FG_MUTED if disabled else FG,
                command=lambda n=name: self._select(n),
            )
            btn.pack(fill="x", padx=4, pady=1)
            self.entity_buttons[name] = btn
        previous, self.selected = self.selected, None
        if names:
            self._select(previous if previous in names else names[0])
        else:
            self.lbl_title.configure(text=KINDS[self.kind])
            self._sync_switches()
        self._refresh_changed_count()

    def _select(self, name: str) -> None:
        if self.selected in self.entity_buttons:
            self.entity_buttons[self.selected].configure(fg_color="transparent")
        self.selected = name
        self.entity_buttons[name].configure(fg_color=SURFACE_HI)
        prefix = "Droits de" if self.kind == "users" else "Droits du groupe"
        self.lbl_title.configure(text=f"{prefix} {name}")
        self._sync_switches()

    def _build_share_rows(self) -> None:
        self.share_switches = {}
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
            self._label(line, name, font=self.f_bold).pack(side="left")
            if share.get("enable_recycle_bin"):
                badge = ctk.CTkFrame(line, fg_color=SURFACE_HI, corner_radius=8)
                badge.pack(side="left", padx=8)
                self._label(badge, "corbeille", font=self.f_small, color=FG_DIM).pack(padx=8, pady=1)
            if share.get("vol_path"):
                self._label(left, f"{share['vol_path']}/{name}", font=self.f_small,
                            color=FG_MUTED).pack(anchor="w")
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
            for key, box in boxes.items():
                on = right == "rw" if key == "rw" else right in ("r", "rw")
                box.select() if on else box.deselect()
                box.configure(state="normal" if self.selected else "disabled")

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
        if not total:
            self.lbl_changed.configure(text="Aucun changement", text_color=FG_DIM)
        else:
            self.lbl_changed.configure(
                text=(f"{total} différence(s) · {counts['ajout']} ajout(s) · "
                      f"{counts['retrait']} retrait(s) · {counts['modification']} modification(s)"),
                text_color=OK_GREEN,
            )

    def _show_plan(self) -> None:
        actions = self.plan_actions()
        win = ctk.CTkToplevel(self.root, fg_color=BG)
        win.title("Plan (dry-run) — aucune modification appliquée")
        win.geometry("680x500")
        win.transient(self.root)
        self._label(win, "Plan dry-run", font=self.f_h1).pack(anchor="w", padx=20, pady=(18, 0))
        self._label(win, "Voici ce qui serait appliqué en v0.3. Rien n'a été modifié sur le NAS.",
                    font=self.f_small, color=ACCENT).pack(anchor="w", padx=20, pady=(0, 10))
        text = ctk.CTkTextbox(win, fg_color=SURFACE, text_color=FG, corner_radius=RADIUS,
                              border_width=1, border_color=BORDER,
                              font=ctk.CTkFont(family="Consolas", size=12), wrap="word")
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
            text.insert("end", f"\nTotal : {counts['ajout']} ajout(s), {counts['retrait']} "
                               f"retrait(s), {counts['modification']} modification(s)\n")
        text.configure(state="disabled")
        self._secondary(win, "Fermer", win.destroy, width=120).pack(anchor="e", padx=20, pady=(0, 16))
        win.after(100, win.lift)

    def _save_json(self) -> None:
        path = save_snapshot(self.snapshot, Path("."))
        messagebox.showinfo("Instantané", f"Instantané enregistré :\n{path.resolve()}")


def run_gui(
    host: str | None = None,
    port: int | None = None,
    user: str | None = None,
    insecure: bool = False,
) -> None:
    root = ctk.CTk()
    RelaxNasApp(root, host=host, port=port, user=user, insecure=insecure)
    root.mainloop()
