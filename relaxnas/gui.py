"""Interface graphique RelaxNAS (Tkinter, bibliothèque standard Python).

v0.2 : lecture du NAS puis écran à coches (droits par utilisateur) et
plan/dry-run. Aucune modification du NAS : l'application du profil
arrivera en v0.3, après récapitulatif validé.

Lancement : python -m relaxnas --gui
"""

from __future__ import annotations

import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, ttk
from typing import Any

from .dsm_client import DsmClient, DsmError
from .export import save_snapshot
from .inventory import Inventory
from .planner import build_plan, count_changes

# Palette (choix utilisateur, déc. 2026)
BG = "#150a20"        # fond de fenêtre
BG_DARK = "#1e1032"   # bandeaux, panneau latéral, pied de page
BG_ROW = "#2b0f5d"    # lignes alternées
FIELD_BG = "#1d0f2f"  # fond des champs de saisie (discrètement plus clair que BG)
FIELD_BORDER = "#f62f03"
ACCENT = "#f62f03"    # titre, boutons, accents
FG = "#f5f6fa"        # texte principal (blanc)
FG_DIM = "#b9a9d6"    # texte secondaire
OK_GREEN = "#5dd39e"


def _pick_family(root: tk.Misc, candidates: list[str]) -> str:
    """Renvoie la première famille de police réellement installée."""
    families = set(tkfont.families(root))
    for candidate in candidates:
        if candidate in families:
            return candidate
    return "Helvetica"


class RelaxNasApp:
    def __init__(
        self,
        root: tk.Tk,
        host: str | None = None,
        port: int | None = None,
        user: str | None = None,
        insecure: bool = False,
    ):
        self.root = root
        self.client: DsmClient | None = None
        self.snapshot: dict[str, Any] = {}
        self.current_rights: dict[str, dict[str, str]] = {}
        self.desired_rights: dict[str, dict[str, str]] = {}
        self.users: list[str] = []
        self.shares: list[str] = []
        self.right_vars: dict[str, dict[str, tk.BooleanVar]] = {}

        root.title("RelaxNAS — configuration DSM (lecture seule)")
        root.geometry("980x640")
        root.configure(bg=BG)

        self.fam, title_family = self._fonts(root)
        self.font_title = (title_family, 42, "bold")

        self.container = tk.Frame(root, bg=BG)
        self.container.pack(fill="both", expand=True)

        self._screen_connexion(host, port, user, insecure)

    def _draw_title(self, parent: tk.Misc) -> None:
        """Titre « RelaxNAS » : la police du mot est inchangée, seule la
        lettre X est redessinée à la main — ses deux traits croisés sont
        prolongés au-delà de leurs extrémités normales."""
        title_font = tkfont.Font(
            family=self.font_title[0], size=self.font_title[1], weight="bold"
        )
        text = "RelaxNAS"
        text_h = title_font.metrics("linespace")
        margin = 20

        before = title_font.measure("Rela")      # largeur de « Relax » moins le X
        x_w = title_font.measure("X")            # espace réservé au X
        word_w = before + x_w + title_font.measure("NAS")  # largeur réelle du mot dessiné
        text_w = word_w

        canvas = tk.Canvas(
            parent, width=text_w + 2 * margin, height=text_h + 12,
            bg=BG, highlightthickness=0,
        )
        canvas.pack()

        ascent = title_font.metrics("ascent")
        descent = title_font.metrics("descent")
        baseline = text_h - descent
        top = baseline - int(ascent * 0.72)       # haut approximatif des capitales

        # « Relax » sans le X, puis « NAS » : le X est dessiné entre les deux
        canvas.create_text(margin, 0, text="Rela", font=title_font, fill=ACCENT, anchor="nw")
        canvas.create_text(margin + before + x_w, 0, text="NAS", font=title_font, fill=ACCENT, anchor="nw")

        x0 = margin + before          # bord gauche de l'espace du X
        x1 = margin + before + x_w    # bord droit
        # X épais (version « capture 2 ») : diagonales dans la hauteur des
        # lettres, débordant légèrement de l'espace de la lettre
        extension = max(4, x_w // 5)
        stroke = max(3, self.font_title[1] // 11)
        canvas.create_line(x0 - extension, top, x1 + extension, baseline, fill=ACCENT, width=stroke)
        canvas.create_line(x1 + extension, top, x0 - extension, baseline, fill=ACCENT, width=stroke)

        # soulignement droit, épais, exactement sous le mot dessiné
        y_underline = text_h + 4
        canvas.create_line(margin, y_underline, margin + word_w, y_underline,
                           fill=ACCENT, width=3)

    @staticmethod
    def _fonts(root: tk.Tk) -> tuple[str, str]:
        body = _pick_family(root, ["Ubuntu", "Free Sans", "DejaVu Sans", "Noto Sans"])
        title = _pick_family(
            root,
            ["Orbitron", "Audiowide", "Michroma", "Exo 2", "Exo", "Rajdhani",
             "Ethnocentric", "Zekton", body],
        )
        return body, title

    # ------------------------------------------------------------------
    # Écran 1 : connexion
    # ------------------------------------------------------------------
    def _screen_connexion(self, host, port, user, insecure) -> None:
        frame = tk.Frame(self.container, bg=BG)
        frame.pack(expand=True)

        # titre + sous-titre dans le même bloc : alignement parfaitement identique
        head = tk.Frame(frame, bg=BG)
        head.pack()
        self._draw_title(head)
        tk.Label(
            head,
            text="Lecture de la configuration — aucune modification du NAS",
            font=(self.fam, 10), bg=BG, fg=FG,
        ).pack()

        form = tk.Frame(frame, bg=BG)
        form.pack()

        def field(row_idx: int, label: str, initial: str = "", show: str = "") -> tk.Entry:
            tk.Label(form, text=label, anchor="w", bg=BG, fg=FG,
                     font=(self.fam, 10)).grid(row=row_idx, column=0, sticky="w", padx=(0, 12), pady=5)
            entry = tk.Entry(
                form, show=show, bg=FIELD_BG, fg=FG, insertbackground=FG,
                relief="flat", width=28, highlightthickness=2,
                highlightbackground=FIELD_BORDER, highlightcolor=FIELD_BORDER,
                font=(self.fam, 10),
            )
            entry.grid(row=row_idx, column=1, ipady=5, pady=5)
            if initial:
                entry.insert(0, initial)
            return entry

        self.ent_host = field(0, "Adresse du NAS", host or "")
        self.ent_port = field(1, "Port", str(port) if port else "")
        self.ent_user = field(2, "Compte admin", user or "")
        self.ent_pass = field(3, "Mot de passe", show="*")

        self.var_https = tk.BooleanVar(value=True)
        self.var_insecure = tk.BooleanVar(value=bool(insecure))
        # encart des cases à cocher : traité comme un champ (fond discret + liseré orange), centré
        opts = tk.Frame(
            form, bg=FIELD_BG, highlightthickness=2,
            highlightbackground=FIELD_BORDER, highlightcolor=FIELD_BORDER,
        )
        opts.grid(row=4, column=0, columnspan=2, pady=(12, 0), ipadx=10, ipady=6)
        tk.Checkbutton(opts, text="HTTPS", variable=self.var_https, bg=FIELD_BG, fg=FG,
                       activebackground=FIELD_BG, selectcolor=BG,
                       font=(self.fam, 10), highlightthickness=0).pack(side="left", padx=(0, 16))
        tk.Checkbutton(opts, text="Certificat auto-signé (--insecure)", variable=self.var_insecure,
                       bg=FIELD_BG, fg=FG, activebackground=FIELD_BG, selectcolor=BG,
                       font=(self.fam, 10), highlightthickness=0).pack(side="left")

        btn = tk.Button(
            frame, text="Lire le NAS", command=self._connect,
            bg=ACCENT, fg=FG, font=(self.fam, 11, "bold"),
            relief="flat", padx=24, pady=6, cursor="hand2",
        )
        btn.pack(pady=24)

        self.lbl_status = tk.Label(frame, text="", bg=BG, fg=FG_DIM, wraplength=560)
        self.lbl_status.pack(pady=6)

    def _connect(self) -> None:
        host = self.ent_host.get().strip()
        account = self.ent_user.get().strip()
        password = self.ent_pass.get()
        if not host or not account or not password:
            self.lbl_status.config(text="Adresse, compte et mot de passe requis.", fg=ACCENT)
            return
        port_text = self.ent_port.get().strip()
        scheme = "https" if self.var_https.get() else "http"
        if self.var_insecure.get():
            try:
                import urllib3
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            except ImportError:
                pass

        self.lbl_status.config(text=f"Connexion à {host} — lecture en cours…", fg=FG_DIM)
        client = DsmClient(host=host, port=int(port_text) if port_text else None,
                           scheme=scheme, verify=not self.var_insecure.get())
        client.otp_provider = self._ask_otp
        inventory = Inventory(client)
        self.client = client

        def work() -> None:
            try:
                client.login(account, password)
                snapshot = inventory.collect()
                self.root.after(0, lambda: self._show_matrix(snapshot, None))
            except DsmError as exc:
                self.root.after(0, lambda: self._show_matrix(None, exc))
            finally:
                client.logout()

        threading.Thread(target=work, daemon=True).start()

    def _ask_otp(self) -> str:
        return messagebox.askstring(
            "Code 2FA", "Code de vérification demandé en cours de session :"
        ) or ""

    def _show_matrix(self, snapshot: dict | None, error: Exception | None) -> None:
        if error is not None:
            self.lbl_status.config(text=f"Erreur : {error}", fg=ACCENT)
            return
        self.snapshot = snapshot or {}
        self.current_rights = self.snapshot.get("share_rights", {}) or {}
        users = [u.get("name") for u in (self.snapshot.get("users", {}) or {}).get("users", []) if u.get("name")]
        self.users = users or sorted({u for m in self.current_rights.values() for u in m})
        self.shares = [s.get("name") for s in (self.snapshot.get("shares", {}) or {}).get("shares", []) if s.get("name")]
        # état souhaité = état actuel au démarrage
        self.desired_rights = {
            share: dict(users_map) for share, users_map in self.current_rights.items()
        }
        for widget in self.container.winfo_children():
            widget.destroy()
        self._build_matrix_screen()

    # ------------------------------------------------------------------
    # Écran 2 : matrice des droits à coches
    # ------------------------------------------------------------------
    def _build_matrix_screen(self) -> None:
        info = self.snapshot.get("dsm_info", {}) or {}
        header = tk.Frame(self.container, bg=BG_DARK)
        header.pack(fill="x")
        tk.Label(
            header,
            text=f"{info.get('hostname', 'NAS')} — {info.get('model', '')} — {info.get('version_string', '')}",
            font=(self.fam, 13, "bold"), bg=BG_DARK, fg=FG, anchor="w",
        ).pack(fill="x", padx=16, pady=10)

        body = tk.Frame(self.container, bg=BG)
        body.pack(fill="both", expand=True)

        # Colonne gauche : utilisateurs
        left = tk.Frame(body, bg=BG_DARK, width=220)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Label(left, text="UTILISATEURS", font=(self.fam, 10, "bold"),
                 bg=BG_DARK, fg=ACCENT, anchor="w").pack(fill="x", padx=12, pady=(12, 6))
        self.user_list = tk.Listbox(left, bg=BG_DARK, fg=FG, relief="flat",
                                    highlightthickness=0, selectbackground=ACCENT,
                                    selectforeground=BG_DARK, font=(self.fam, 11))
        self.user_list.pack(fill="both", expand=True, padx=8, pady=(0, 12))
        for u in self.users:
            self.user_list.insert("end", u)
        self.user_list.bind("<<ListboxSelect>>", self._on_user_selected)

        # Colonne droite : dossiers × Lecture/Écriture
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        tk.Label(right, text="DROITS SUR LES DOSSIERS PARTAGÉS",
                 font=(self.fam, 12, "bold"), bg=BG, fg=FG, anchor="w").pack(fill="x", padx=16, pady=(14, 4))
        tk.Label(right, text="Coche les droits souhaités, puis « Voir le plan (dry-run) ». Rien n'est modifié.",
                 font=(self.fam, 9), bg=BG, fg=FG_DIM, anchor="w").pack(fill="x", padx=16, pady=(0, 10))

        grid = tk.Frame(right, bg=BG)
        grid.pack(fill="both", expand=True, padx=16)
        for col, title in enumerate(["DOSSIER", "LECTURE", "ÉCRITURE", "CORBEILLE"]):
            tk.Label(grid, text=title, font=(self.fam, 9, "bold"),
                     bg=BG, fg=ACCENT, anchor="w").grid(row=0, column=col, sticky="w", padx=6, pady=4)

        self.share_canvas = tk.Canvas(grid, bg=BG, highlightthickness=0)
        self.share_canvas.grid(row=1, column=0, columnspan=4, sticky="nsew")
        grid.rowconfigure(1, weight=1)
        grid.columnconfigure(0, weight=1)
        inner = tk.Frame(self.share_canvas, bg=BG)
        self.share_canvas.create_window((0, 0), window=inner, anchor="nw")
        scrollbar = ttk.Scrollbar(grid, orient="vertical", command=self.share_canvas.yview)
        scrollbar.grid(row=1, column=4, sticky="ns")
        self.share_canvas.configure(yscrollcommand=scrollbar.set)
        inner.bind("<Configure>", lambda e: self.share_canvas.configure(
            scrollregion=self.share_canvas.bbox("all")))
        self.share_rows_frame = inner

        self.right_vars = {}
        recycle_by_name = {
            s.get("name"): bool(s.get("enable_recycle_bin"))
            for s in (self.snapshot.get("shares", {}) or {}).get("shares", [])
        }
        for row, share in enumerate(self.shares, start=1):
            bg = BG_ROW if row % 2 else BG
            tk.Label(inner, text=share, bg=bg, fg=FG, anchor="w", width=24).grid(
                row=row, column=0, sticky="w", padx=6, pady=2)
            self.right_vars[share] = {}
            for col, key in [("r", 1), ("rw", 2)]:
                var = tk.BooleanVar(value=False)
                cb = tk.Checkbutton(inner, variable=var, bg=bg, activebackground=bg,
                                    selectcolor=BG_DARK, command=lambda s=share: self._on_toggle(s))
                cb.grid(row=row, column=col, padx=10, pady=2)
                self.right_vars[share][key] = var
            tk.Checkbutton(inner, state="disabled", bg=bg, selectcolor=BG_DARK).grid(
                row=row, column=3, padx=10, pady=2)

        footer = tk.Frame(self.container, bg=BG_DARK)
        footer.pack(fill="x", side="bottom")
        self.lbl_changed = tk.Label(footer, text="Aucun changement", bg=BG_DARK, fg=FG_DIM)
        self.lbl_changed.pack(side="left", padx=16, pady=10)
        tk.Button(
            footer, text="Voir le plan (dry-run)", command=self._show_plan,
            bg=ACCENT, fg=BG_DARK, font=(self.fam, 10, "bold"),
            relief="flat", padx=18, pady=5, cursor="hand2",
        ).pack(side="right", padx=16, pady=10)
        tk.Button(
            footer, text="Enregistrer l'instantané JSON", command=self._save_json,
            bg=BG_ROW, fg=FG, relief="flat", padx=12, pady=5, cursor="hand2",
        ).pack(side="right", padx=4, pady=10)

        if self.users:
            self.user_list.selection_set(0)
            self._on_user_selected()

    def _on_user_selected(self, event=None) -> None:
        sel = self.user_list.curselection()
        if not sel:
            return
        user = self.user_list.get(sel[0])
        for share, cols in self.right_vars.items():
            right = self.desired_rights.get(share, {}).get(user, "")
            cols["r"].set(right in ("r", "rw"))
            cols["rw"].set(right == "rw")

    def _on_toggle(self, share: str) -> None:
        sel = self.user_list.curselection()
        if not sel:
            return
        user = self.user_list.get(sel[0])
        read = self.right_vars[share]["r"].get()
        write = self.right_vars[share]["rw"].get()
        if write:
            self.right_vars[share]["r"].set(True)
            right = "rw"
        elif read:
            right = "r"
        else:
            right = ""
        self.desired_rights.setdefault(share, {})[user] = right
        self._refresh_changed_count()

    def _refresh_changed_count(self) -> None:
        actions = build_plan(self.current_rights, self.desired_rights)
        counts = count_changes(actions)
        total = sum(counts.values())
        if not total:
            self.lbl_changed.config(text="Aucun changement", fg=FG_DIM)
        else:
            self.lbl_changed.config(
                text=(
                    f"{total} différence(s) : {counts['ajout']} ajout(s), "
                    f"{counts['retrait']} retrait(s), {counts['modification']} modification(s)"
                ),
                fg=OK_GREEN,
            )

    # ------------------------------------------------------------------
    # Écran 3 : plan dry-run
    # ------------------------------------------------------------------
    def _show_plan(self) -> None:
        actions = build_plan(self.current_rights, self.desired_rights)
        win = tk.Toplevel(self.root, bg=BG)
        win.title("Plan (dry-run) — aucune modification appliquée")
        win.geometry("640x480")
        tk.Label(
            win, text="DRY-RUN : voici ce qui serait appliqué en v0.3. Rien n'a été modifié.",
            bg=BG, fg=ACCENT, font=(self.fam, 10, "bold"),
        ).pack(fill="x", padx=12, pady=(12, 6))
        text = tk.Text(win, bg=BG_ROW, fg=FG, relief="flat", font=("Courier", 10))
        text.pack(fill="both", expand=True, padx=12, pady=12)
        if not actions:
            text.insert("1.0", "Aucune différence : l'état coché correspond au NAS.\n")
        else:
            for action in actions:
                prefix = {"ajout": "+", "retrait": "-", "modification": "~"}.get(action["kind"], "?")
                text.insert("end", f"{prefix} {action['label']}\n")
            counts = count_changes(actions)
            text.insert(
                "end",
                f"\nTotal : {counts['ajout']} ajout(s), {counts['retrait']} retrait(s), "
                f"{counts['modification']} modification(s)\n",
            )
        text.configure(state="disabled")

    def _save_json(self) -> None:
        path = save_snapshot(self.snapshot)
        messagebox.showinfo("Instantané", f"Instantané enregistré :\n{path.resolve()}")


def run_gui(
    host: str | None = None,
    port: int | None = None,
    user: str | None = None,
    insecure: bool = False,
) -> None:
    root = tk.Tk()
    RelaxNasApp(root, host=host, port=port, user=user, insecure=insecure)
    root.mainloop()
