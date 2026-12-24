"""Onglet « Comptes » de l'interface (v0.4) : utilisateurs, nouvel utilisateur, groupes.

Mélangé à RelaxNasApp (gui.py) : utilise ses briques visuelles (_card, _label, _entry…),
son mode écriture et sa fenêtre de confirmation. Rien n'est envoyé au NAS avant
« Voir les changements prévus » → « Appliquer » → confirmation et mot de passe.
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import replace
from typing import Any

import customtkinter as ctk

from .accounts import (AUTO_GROUP, PROTECTED_GROUP, Account, AccountChange, account_changes,
                       accounts_from, check_new_group, check_new_user, generate_password,
                       groups_from, members_from, refusal)
from .audit import SYSTEM_GROUPS
from .textes import accord, nb

NEW = None  # sélection « Nouvel utilisateur »
NEW_GROUP = ("group", None)
ACC_KINDS = {"people": "Personnes", "groups": "Groupes"}  # sélection « Nouveau groupe » ; un groupe choisi : ("group", nom)


class AccountsView:
    """Méthodes de l'onglet Comptes ; `self` est l'application (RelaxNasApp)."""

    # ------------------------------------------------------------ données

    def load_accounts(self, snapshot: dict[str, Any]) -> None:
        self.acc_current: dict[str, Account] = accounts_from(snapshot)
        self.acc_desired = {n: replace(a) for n, a in self.acc_current.items()}
        self.acc_members: dict[str, set[str]] = members_from(snapshot)
        self.acc_wanted = {g: set(n) for g, n in self.acc_members.items()}
        self.acc_passwords: dict[str, str] = {}
        self.acc_gcurrent: dict[str, str] = groups_from(snapshot) or {g: "" for g in sorted(self.acc_members)}
        self.acc_gwanted = dict(self.acc_gcurrent)
        active = [n for n, a in self.acc_current.items() if a.enabled]
        self.acc_selected = (active or list(self.acc_current) or [NEW])[0]

    def _admins(self) -> set[str]:
        return set(self.acc_members.get(PROTECTED_GROUP, set()))

    @property
    def acc_groups(self) -> list[str]:
        """Groupes montrés (http, groupe interne de DSM, masqué), nouveaux compris."""
        return [g for g in self.acc_gwanted if g not in SYSTEM_GROUPS]

    def account_plan(self) -> list[AccountChange]:
        return account_changes(self.acc_current, self.acc_desired, self.acc_members,
                               self.acc_wanted, self.acc_passwords, self.acc_gcurrent,
                               self.acc_gwanted)

    # ------------------------------------------------------------- écran

    def _build_accounts(self) -> None:
        body = self.body
        body.grid_columnconfigure(0, weight=0)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        side = self._card(body, width=250)
        side.grid(row=0, column=0, sticky="nsw", padx=(0, 16))
        side.grid_propagate(False)
        side.pack_propagate(False)
        # Comme « Par personne / Par dossier » : l'onglet actif en orange montre où l'on est.
        self.acc_seg = ctk.CTkSegmentedButton(
            side, values=list(ACC_KINDS.values()), command=self._acc_on_kind,
            selected_color=self.C["ACCENT"], selected_hover_color=self.C["ACCENT_HOVER"],
            unselected_color=self.C["FIELD_BG"], unselected_hover_color=self.C["SURFACE_HI"],
            fg_color=self.C["FIELD_BG"], text_color=self.C["FG"], font=self.f_small,
            corner_radius=8, height=32)
        self.acc_seg.set(ACC_KINDS[self._acc_kind()])
        self.acc_seg.pack(fill="x", padx=12, pady=(12, 6))
        self.btn_acc_new = self._secondary(side, "", self._acc_new, height=34)
        self.btn_acc_new.pack(fill="x", padx=12, pady=(0, 8))
        self.lbl_acc_choose = self._label(side, "", font=self.f_small, color=self.C["FG_MUTED"])
        self.lbl_acc_choose.pack(anchor="w", padx=16, pady=(0, 4))
        self.acc_list = ctk.CTkScrollableFrame(side, fg_color="transparent",
                                               scrollbar_button_color=self.C["BORDER"])
        self.acc_list.pack(fill="both", expand=True, padx=4, pady=(0, 8))

        self.acc_main = self._card(body)
        self.acc_main.grid(row=0, column=1, sticky="nsew")

        foot = self.foot
        self.lbl_changed = self._label(foot, "Aucun changement", color=self.C["FG_DIM"])
        self.lbl_changed.pack(side="left", padx=20)
        self._tip(ctk.CTkSwitch(
            foot, text="Mode écriture", variable=self.var_write, command=self._on_write_mode,
            progress_color=self.C["ACCENT"], button_color=self.C["FG"], font=self.f_small,
            text_color=self.C["FG_DIM"]),
            "Désactivé par défaut : RelaxNAS ne fait que lire. Activé, la fenêtre des changements "
            "prévus propose « Appliquer », toujours après confirmation.").pack(side="left", padx=8)
        self._tip(self._primary(foot, "Voir les changements prévus", self._show_accounts_plan, width=230),
                  "Affiche la liste de ce qui changerait sur le NAS. Rien n'est appliqué : "
                  "c'est une simulation.").pack(side="right", padx=(8, 18))
        self._fill_accounts()

    def _acc_kind(self) -> str:
        return "groups" if isinstance(getattr(self, "acc_selected", None), tuple) else "people"

    def _acc_kind_shown(self) -> str:
        """Rubrique affichée dans la liste (Personnes ou Groupes)."""
        return next((k for k, v in ACC_KINDS.items() if v == self.acc_seg.get()), "people")

    def _acc_on_kind(self, value: str) -> None:
        kind = next(k for k, v in ACC_KINDS.items() if v == value)
        if kind == self._acc_kind() and kind == self._acc_kind_shown():
            return
        if kind == "groups":
            groups = sorted(self.acc_groups, key=str.lower)
            self.acc_selected = ("group", groups[0]) if groups else NEW_GROUP
        else:
            active = [n for n in sorted(self.acc_desired, key=str.lower) if self.acc_desired[n].enabled]
            self.acc_selected = (active or sorted(self.acc_desired, key=str.lower) or [NEW])[0]
        self._fill_accounts()

    def _acc_new(self) -> None:
        self._acc_select(NEW_GROUP if self._acc_kind() == "groups" else NEW)

    def _fill_accounts(self) -> None:
        selected = self.acc_selected
        if isinstance(selected, tuple):
            if selected[1] is not None and selected[1] not in self.acc_gwanted:
                self.acc_selected = NEW_GROUP
        elif selected is not NEW and selected not in self.acc_desired:
            self.acc_selected = NEW
        kind = self._acc_kind()
        self.acc_seg.set(ACC_KINDS[kind])
        self._tip(self.btn_acc_new, ("Prépare un groupe (par exemple « famille » ou « compta ») et choisis "
                                     "ses membres." if kind == "groups" else "Prépare un nouveau compte.")
                  + " Rien n'est créé sur le NAS avant que tu appliques les changements prévus.")
        self.btn_acc_new.configure(text="+ Nouveau groupe" if kind == "groups" else "+ Nouvel utilisateur")
        self.lbl_acc_choose.configure(text="Choisis un groupe :" if kind == "groups"
                                      else "Choisis une personne :")
        for widget in self.acc_list.winfo_children():
            widget.destroy()
        self.acc_buttons = {}
        if kind == "people":
            for name in sorted(self.acc_desired, key=str.lower):
                account = self.acc_desired[name]
                note = "   · nouveau" if name not in self.acc_current else (
                    "" if account.enabled else "   · désactivé")
                self.acc_buttons[name] = self._acc_list_button(
                    f"{name}{note}", account.enabled, lambda n=name: self._acc_select(n))
        else:
            for group in sorted(self.acc_groups, key=str.lower):
                note = "   · nouveau" if group not in self.acc_gcurrent else ""
                self.acc_buttons[("group", group)] = self._acc_list_button(
                    f"{group}{note}", True, lambda g=group: self._acc_select(("group", g)))
        self._acc_select(self.acc_selected)

    def _acc_list_button(self, text: str, active: bool, command) -> ctk.CTkButton:
        btn = ctk.CTkButton(
            self.acc_list, text=text, anchor="w", height=34, corner_radius=8,
            fg_color="transparent", hover_color=self.C["SURFACE_HI"], font=self.f_body,
            text_color=self.C["FG"] if active else self.C["FG_MUTED"], command=command)
        btn.pack(fill="x", padx=4, pady=1)
        return btn

    def _acc_select(self, name: str | None) -> None:
        self.acc_selected = name
        if isinstance(name, tuple) != (self._acc_kind_shown() == "groups"):
            self._fill_accounts()  # change de rubrique (ex. après « Ajouter » d'un groupe)
            return
        for other, btn in self.acc_buttons.items():
            btn.configure(fg_color=self.C["SURFACE_HI"] if other == name else "transparent")
        creating = name is NEW or name == NEW_GROUP
        self.btn_acc_new.configure(  # orange quand on est dans le formulaire de création
            fg_color=self.C["ACCENT"] if creating else "transparent",
            hover_color=self.C["ACCENT_HOVER"] if creating else self.C["SURFACE_HI"],
            border_width=0 if creating else 1)
        for widget in self.acc_main.winfo_children():
            widget.destroy()
        if name is NEW:
            self._acc_form_new()
        elif name == NEW_GROUP:
            self._acc_form_new_group()
        elif isinstance(name, tuple):
            self._acc_group_form(name[1])
        else:
            self._acc_form(name)
        self._refresh_accounts_count()

    # ---------------------------------------------------------- formulaires

    def _acc_head(self, title: str, hint: str) -> ctk.CTkScrollableFrame:
        head = ctk.CTkFrame(self.acc_main, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 4))
        self._label(head, title, font=self.f_h1).pack(anchor="w")
        self._label(head, hint, font=self.f_small, color=self.C["FG_DIM"], justify="left",
                    wraplength=640).pack(anchor="w")
        form = ctk.CTkScrollableFrame(self.acc_main, fg_color="transparent",
                                      scrollbar_button_color=self.C["BORDER"])
        form.pack(fill="both", expand=True, padx=12, pady=(4, 8))
        form.grid_columnconfigure(1, weight=1)
        return form

    def _acc_field(self, form, row: int, caption: str, value: str = "", placeholder: str = "",
                   help_text: str = "") -> ctk.CTkEntry:
        label = self._label(form, caption, font=self.f_small, color=self.C["FG_DIM"])
        label.grid(row=row, column=0, sticky="w", padx=(8, 12), pady=6)
        if help_text:
            self._tip(label, help_text)
        entry = self._entry(form, placeholder)
        entry.grid(row=row, column=1, columnspan=3, sticky="ew", padx=(0, 8), pady=6)
        if value:
            entry.insert(0, value)
        return entry

    def _acc_groups(self, form, row: int, name: str | None, wanted: set[str]) -> dict[str, tk.BooleanVar]:
        self._tip(self._label(form, "GROUPES", font=self.f_caps, color=self.C["FG_MUTED"]),
                  "Un groupe donne ses droits à tous ses membres.").grid(
            row=row, column=0, sticky="w", padx=8, pady=(14, 2))
        boxes: dict[str, tk.BooleanVar] = {}
        for i, group in enumerate(self.acc_groups):
            var = tk.BooleanVar(master=self.root, value=group in wanted or group == AUTO_GROUP)
            box = ctk.CTkCheckBox(form, text=group, variable=var, font=self.f_body,
                                  text_color=self.C["FG"], fg_color=self.C["ACCENT"],
                                  hover_color=self.C["ACCENT_HOVER"], border_color=self.C["FG_MUTED"])
            box.grid(row=row + 1 + i, column=1, sticky="w", pady=2)
            if group == PROTECTED_GROUP:
                box.configure(state="disabled")
                self._tip(box, "Les administrateurs ont tous les droits sur le NAS. Ce groupe se "
                               "règle dans DSM, pas dans RelaxNAS : c'est plus sûr.")
            elif group == AUTO_GROUP:
                box.configure(state="disabled")
                self._tip(box, "Tout le monde fait partie du groupe « users » : DSM le gère seul.")
            else:
                box.configure(command=lambda: self._acc_on_edit())
            boxes[group] = var
        return boxes

    def _acc_form(self, name: str) -> None:
        account = self.acc_desired[name]
        new = name not in self.acc_current
        admin = name in self._admins()
        hint = ("Nouveau compte, pas encore créé sur le NAS." if new else
                "Modifie la fiche puis « Voir les changements prévus ». Rien n'est modifié sur le NAS "
                "avant que tu appliques.")
        if admin:
            hint += "\nAdministrateur : sa désactivation et le groupe administrators se règlent dans DSM."
        form = self._acc_head(name, hint)
        self.acc_desc = self._acc_field(form, 0, "Description", account.description,
                                        "Par exemple : Comptabilité, Marie")
        self.acc_email = self._acc_field(form, 1, "E-mail", account.email, "Facultatif",
                                         "Sert aux notifications de DSM, par exemple pour retrouver "
                                         "un mot de passe oublié.")
        for entry in (self.acc_desc, self.acc_email):
            entry.bind("<KeyRelease>", lambda e: self._acc_on_edit(), add="+")
        self.acc_enabled = tk.BooleanVar(master=self.root, value=account.enabled)
        switch = ctk.CTkSwitch(form, text="Compte activé", variable=self.acc_enabled,
                               command=self._acc_on_edit, progress_color=self.C["ACCENT"],
                               button_color=self.C["FG"], font=self.f_body, text_color=self.C["FG"])
        switch.grid(row=2, column=1, sticky="w", pady=(10, 4))
        self._tip(switch, "Désactivé, le compte ne peut plus se connecter, mais il garde ses fichiers "
                          "et ses droits. RelaxNAS ne supprime jamais de compte.")
        if admin or name == (self.endpoint or {}).get("account"):
            if account.enabled:
                switch.configure(state="disabled")
        wanted = {g for g, n in self.acc_wanted.items() if name in n}
        self.acc_boxes = self._acc_groups(form, 3, name, wanted)
        if new:
            self._secondary(form, "Retirer ce nouveau compte", lambda: self._acc_drop(name),
                            width=220, height=34).grid(row=4 + len(self.acc_groups), column=1,
                                                       sticky="w", pady=(14, 4))

    def _acc_on_edit(self) -> None:
        name = self.acc_selected
        if name is NEW or name not in self.acc_desired:
            return
        account = self.acc_desired[name]
        account.description = self.acc_desc.get().strip()
        account.email = self.acc_email.get().strip()
        account.enabled = bool(self.acc_enabled.get())
        for group, var in self.acc_boxes.items():
            if group in (PROTECTED_GROUP, AUTO_GROUP):
                continue
            members = self.acc_wanted.setdefault(group, set())
            (members.add if var.get() else members.discard)(name)
        btn = self.acc_buttons.get(name)
        if btn is not None:
            note = "   · nouveau" if name not in self.acc_current else (
                "" if account.enabled else "   · désactivé")
            btn.configure(text=f"{name}{note}",
                          text_color=self.C["FG"] if account.enabled else self.C["FG_MUTED"])
        self._refresh_accounts_count()

    def _acc_drop(self, name: str) -> None:
        self.acc_desired.pop(name, None)
        self.acc_passwords.pop(name, None)
        for members in self.acc_wanted.values():
            members.discard(name)
        self.acc_selected = NEW
        self._fill_accounts()

    def _acc_form_new(self) -> None:
        form = self._acc_head(
            "Nouvel utilisateur",
            "Rien n'est créé sur le NAS tout de suite : le compte s'ajoute aux changements prévus.")
        self.new_name = self._acc_field(form, 0, "Nom", placeholder="Par exemple : marie",
                                        help_text="Le nom pour se connecter : lettres, chiffres, point, "
                                                  "tiret ou tiret bas, sans espace ni accent.")
        self.new_desc = self._acc_field(form, 1, "Description", placeholder="Par exemple : Marie, compta")
        self.new_email = self._acc_field(form, 2, "E-mail", placeholder="Facultatif")

        self._label(form, "Mot de passe", font=self.f_small, color=self.C["FG_DIM"]).grid(
            row=3, column=0, sticky="w", padx=(8, 12), pady=6)
        self.new_pwd = self._entry(form, "Mot de passe", show="•")
        self.new_pwd.grid(row=3, column=1, sticky="ew", pady=6)
        self.btn_show = self._secondary(form, "Afficher", self._acc_toggle_show, width=90, height=40)
        self._tip(self.btn_show, "Montre le mot de passe en clair pour vérifier la frappe.")
        self.btn_show.grid(row=3, column=2, padx=(6, 0), pady=6)
        self._tip(self._secondary(form, "Générer", self._acc_generate, width=90, height=40),
                  "Crée un mot de passe solide, l'affiche et remplit les deux champs. "
                  "Note-le pour la personne : il n'est enregistré nulle part.").grid(
            row=3, column=3, padx=(6, 8), pady=6)
        self._label(form, "Retape-le", font=self.f_small, color=self.C["FG_DIM"]).grid(
            row=4, column=0, sticky="w", padx=(8, 12), pady=6)
        self.new_pwd2 = self._entry(form, "Le même mot de passe", show="•")
        self.new_pwd2.grid(row=4, column=1, sticky="ew", pady=6)
        self._label(form, "Il doit respecter les règles de mot de passe du NAS ; sinon le NAS le "
                          "refusera au moment d'appliquer. Il n'est jamais enregistré par RelaxNAS.",
                    font=self.f_small, color=self.C["FG_MUTED"], wraplength=460, justify="left").grid(
            row=5, column=1, columnspan=3, sticky="w")
        self.new_enabled = tk.BooleanVar(master=self.root, value=True)
        ctk.CTkSwitch(form, text="Compte activé", variable=self.new_enabled,
                      progress_color=self.C["ACCENT"], button_color=self.C["FG"], font=self.f_body,
                      text_color=self.C["FG"]).grid(row=6, column=1, sticky="w", pady=(10, 4))
        self.new_boxes = self._acc_groups(form, 7, None, set())
        row = 8 + len(self.acc_groups)
        self.new_error = self._label(form, "", font=self.f_small, color=self.C["DANGER"])
        self.new_error.grid(row=row, column=1, columnspan=3, sticky="w", pady=(10, 0))
        self._primary(form, "Ajouter aux changements prévus", self._acc_add_new, width=280).grid(
            row=row + 1, column=1, columnspan=3, sticky="w", pady=(6, 8))
        self.acc_boxes = {}

    # ------------------------------------------------------------ groupes

    def _acc_members_boxes(self, form, row: int, group: str | None, locked: bool) -> dict[str, tk.BooleanVar]:
        self._tip(self._label(form, "MEMBRES", font=self.f_caps, color=self.C["FG_MUTED"]),
                  "Coche les personnes qui font partie du groupe : elles reçoivent ses droits.").grid(
            row=row, column=0, sticky="w", padx=8, pady=(14, 2))
        members = self.acc_wanted.get(group, set()) if group else set()
        boxes: dict[str, tk.BooleanVar] = {}
        for i, name in enumerate(sorted(self.acc_desired, key=str.lower)):
            var = tk.BooleanVar(master=self.root, value=name in members)
            text = name if self.acc_desired[name].enabled else f"{name}   (désactivé)"
            box = ctk.CTkCheckBox(form, text=text, variable=var, font=self.f_body,
                                  text_color=self.C["FG"], fg_color=self.C["ACCENT"],
                                  hover_color=self.C["ACCENT_HOVER"], border_color=self.C["FG_MUTED"],
                                  command=(lambda: self._acc_on_group_edit()) if group else None)
            box.grid(row=row + 1 + i, column=1, sticky="w", pady=2)
            if locked:
                box.configure(state="disabled")
            boxes[name] = var
        return boxes

    def _acc_group_form(self, group: str) -> None:
        new = group not in self.acc_gcurrent
        locked = group in (PROTECTED_GROUP, AUTO_GROUP)
        hint = ("Nouveau groupe, pas encore créé sur le NAS." if new else
                "Modifie la description ou les membres, puis « Voir les changements prévus ».")
        unreadable = self.acc_gcurrent.get(group, "") is None
        if unreadable and not new:
            hint = "Modifie les membres, puis « Voir les changements prévus »."
        if group == PROTECTED_GROUP:
            hint = "Les administrateurs ont tous les droits sur le NAS : ce groupe se règle dans DSM."
        elif group == AUTO_GROUP:
            hint = "Tout le monde fait partie du groupe « users » : DSM le gère seul."
        form = self._acc_head(f"Groupe {group}", hint)
        if locked or unreadable:
            # Pas de champ grisé (on le prendrait pour un champ vide) : un texte qui dit pourquoi.
            self.grp_desc = None
            self._label(form, "Description", font=self.f_small, color=self.C["FG_DIM"]).grid(
                row=0, column=0, sticky="w", padx=(8, 12), pady=6)
            text = (f"Non lue : ce DSM ne la donne pas à RelaxNAS. Pour la voir ou la changer : "
                    f"DSM → Panneau de configuration → Groupe → {group} → Modifier."
                    if unreadable else (self.acc_gwanted.get(group) or "(aucune)") + "   · réglée dans DSM")
            self._label(form, text, font=self.f_small, color=self.C["FG_MUTED"], wraplength=560,
                        justify="left").grid(row=0, column=1, columnspan=3, sticky="w", pady=6)
        else:
            self.grp_desc = self._acc_field(form, 0, "Description", self.acc_gwanted.get(group) or "",
                                            "Par exemple : Toute la famille")
            self.grp_desc.bind("<KeyRelease>", lambda e: self._acc_on_group_edit(), add="+")
        self.grp_boxes = self._acc_members_boxes(form, 1, group, locked)
        if new:
            self._secondary(form, "Retirer ce nouveau groupe", lambda: self._acc_drop_group(group),
                            width=220, height=34).grid(row=2 + len(self.acc_desired), column=1,
                                                       sticky="w", pady=(14, 4))

    def _acc_on_group_edit(self) -> None:
        selected = self.acc_selected
        if not isinstance(selected, tuple) or selected[1] is None:
            return
        group = selected[1]
        if group in (PROTECTED_GROUP, AUTO_GROUP):
            return
        if self.grp_desc is not None:
            self.acc_gwanted[group] = self.grp_desc.get().strip()
        members = self.acc_wanted.setdefault(group, set())
        for name, var in self.grp_boxes.items():
            (members.add if var.get() else members.discard)(name)
        self._refresh_accounts_count()

    def _acc_drop_group(self, group: str) -> None:
        self.acc_gwanted.pop(group, None)
        self.acc_wanted.pop(group, None)
        self.acc_selected = NEW_GROUP
        self._fill_accounts()

    def _acc_form_new_group(self) -> None:
        form = self._acc_head("Nouveau groupe",
                              "Un groupe donne les mêmes droits à toutes les personnes qu'il contient. "
                              "Rien n'est créé sur le NAS tout de suite.")
        self.newg_name = self._acc_field(form, 0, "Nom", placeholder="Par exemple : famille",
                                         help_text="Lettres, chiffres, point, tiret ou tiret bas, "
                                                   "sans espace ni accent.")
        self.newg_desc = self._acc_field(form, 1, "Description", placeholder="Par exemple : Toute la famille")
        self.newg_boxes = self._acc_members_boxes(form, 2, None, False)
        row = 3 + len(self.acc_desired)
        self.newg_error = self._label(form, "", font=self.f_small, color=self.C["DANGER"])
        self.newg_error.grid(row=row, column=1, columnspan=3, sticky="w", pady=(10, 0))
        self._primary(form, "Ajouter aux changements prévus", self._acc_add_new_group, width=280).grid(
            row=row + 1, column=1, columnspan=3, sticky="w", pady=(6, 8))

    def _acc_add_new_group(self) -> None:
        name = self.newg_name.get().strip()
        error = check_new_group(name, set(self.acc_gwanted))
        if error:
            self.newg_error.configure(text=error)
            return
        self.acc_gwanted[name] = self.newg_desc.get().strip()
        self.acc_wanted[name] = {n for n, var in self.newg_boxes.items() if var.get()}
        self.acc_selected = ("group", name)
        self._fill_accounts()

    def _acc_toggle_show(self) -> None:
        shown = self.new_pwd.cget("show") == ""
        for entry in (self.new_pwd, self.new_pwd2):
            entry.configure(show="•" if shown else "")
        self.btn_show.configure(text="Afficher" if shown else "Masquer")

    def _acc_generate(self) -> None:
        password = generate_password()
        for entry in (self.new_pwd, self.new_pwd2):
            entry.delete(0, "end")
            entry.insert(0, password)
            entry.configure(show="")
        self.btn_show.configure(text="Masquer")

    def _acc_add_new(self) -> None:
        name = self.new_name.get().strip()
        error = check_new_user(name, set(self.acc_desired), self.new_pwd.get(), self.new_pwd2.get())
        if error:
            self.new_error.configure(text=error)
            return
        self.acc_desired[name] = Account(self.new_desc.get().strip(), self.new_email.get().strip(),
                                         bool(self.new_enabled.get()))
        self.acc_passwords[name] = self.new_pwd.get()
        for group, var in self.new_boxes.items():
            if var.get() and group not in (PROTECTED_GROUP, AUTO_GROUP):
                self.acc_wanted.setdefault(group, set()).add(name)
        self.acc_selected = name
        self._fill_accounts()

    def _accounts_applied(self, changes: list[AccountChange]) -> None:
        """L'écran reflète ce que le NAS a relu ; les mots de passe sont oubliés."""
        for change in changes:
            got = change.read_back
            if change.status not in ("appliqué", "différent") or got is None:
                continue
            if change.action in ("gcreate", "gfield"):
                # gcreate relit seulement l'existence : la description est celle envoyée
                description = change.after if change.action == "gcreate" else got
                self.acc_gcurrent[change.key] = description
                self.acc_gwanted[change.key] = description
                if change.key not in self.entities["groups"]:
                    self.entities["groups"].append(change.key)
                self.acc_members.setdefault(change.key, set())
                continue
            if change.action == "create":
                self.acc_current[change.user] = replace(got)
                self.acc_desired[change.user] = replace(got)
                self.acc_passwords.pop(change.user, None)
                if change.user not in self.entities["users"]:
                    self.entities["users"].append(change.user)
            elif change.action in ("join", "leave"):
                for matrix in (self.acc_members, self.acc_wanted):
                    members = matrix.setdefault(change.key, set())
                    (members.add if got else members.discard)(change.user)
            else:
                for matrix in (self.acc_current, self.acc_desired):
                    if change.action == "field":
                        setattr(matrix[change.user], change.key, got)
                    else:
                        matrix[change.user].enabled = got
        self.disabled_users = {n for n, a in self.acc_current.items() if not a.enabled}
        self.snapshot["group_members"] = {g: sorted(n) for g, n in self.acc_members.items()}

    # -------------------------------------------------------------- plan

    def _refresh_accounts_count(self) -> None:
        label = getattr(self, "lbl_changed", None)
        if label is None or not label.winfo_exists():
            return
        total = len(self.account_plan())
        label.configure(text=f"{nb(total, 'changement')} {accord(total, 'prévu', 'prévus')}"
                        if total else "Aucun changement",
                        text_color=self.C["OK_GREEN"] if total else self.C["FG_DIM"])

    def _show_accounts_plan(self) -> None:
        changes = self.account_plan()
        me = (self.endpoint or {}).get("account", "")
        admins = self._admins()
        allowed = [c for c in changes if not refusal(c, me, admins)]
        added = ("create", "gcreate", "join")
        lines = [("+" if c.action in added else "~", c.label(),
                  "ajout" if c.action in added else "modification") for c in changes]
        extra = []
        if self.var_write.get() and changes:
            extra.append((f"\nMode écriture : {nb(len(allowed), 'changement')} "
                          f"{accord(len(allowed), 'applicable', 'applicables')}.", ""))
            for change in changes:
                reason = refusal(change, me, admins)
                if reason:
                    extra.append((f"  ignoré : {change.label()} ({reason})", "retrait"))
        self._plan_window(lines, extra, allowed if self.var_write.get() else [])
