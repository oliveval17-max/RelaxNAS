"""Onglet « Dossiers » de l'interface (v0.4) : dossiers partagés, nouveau dossier.

Mélangé à RelaxNasApp (gui.py), comme l'onglet Comptes. Rien n'est envoyé au NAS avant
« Voir les changements prévus » → « Appliquer » → confirmation et mot de passe.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any

import customtkinter as ctk

from .folders import Folder, FolderChange, check_new_folder, copy, folder_changes, folders_from, volumes_from
from .textes import accord, nb

NEW_FOLDER = None


class FoldersView:
    """Méthodes de l'onglet Dossiers ; `self` est l'application (RelaxNasApp)."""

    def load_folders(self, snapshot: dict[str, Any]) -> None:
        self.fold_current: dict[str, Folder] = folders_from(snapshot)
        self.fold_desired = {n: copy(f) for n, f in self.fold_current.items()}
        self.fold_volumes = volumes_from(snapshot)
        self.fold_selected = sorted(self.fold_current, key=str.lower)[0] if self.fold_current else NEW_FOLDER

    def folder_plan(self) -> list[FolderChange]:
        return folder_changes(self.fold_current, self.fold_desired)

    # ------------------------------------------------------------- écran

    def _build_folders(self) -> None:
        body = self.body
        body.grid_columnconfigure(0, weight=0)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)
        side = self._card(body, width=250)
        side.grid(row=0, column=0, sticky="nsw", padx=(0, 16))
        side.grid_propagate(False)
        side.pack_propagate(False)
        self.btn_fold_new = self._secondary(side, "+ Nouveau dossier", lambda: self._fold_select(NEW_FOLDER),
                                            height=34)
        self._tip(self.btn_fold_new, "Prépare un dossier partagé. Rien n'est créé sur le NAS avant que tu "
                                     "appliques les changements prévus.")
        self.btn_fold_new.pack(fill="x", padx=12, pady=(12, 8))
        self._label(side, "Choisis un dossier :", font=self.f_small, color=self.C["FG_MUTED"]).pack(
            anchor="w", padx=16, pady=(0, 4))
        self.fold_list = ctk.CTkScrollableFrame(side, fg_color="transparent",
                                                scrollbar_button_color=self.C["BORDER"])
        self.fold_list.pack(fill="both", expand=True, padx=4, pady=(0, 8))
        self.fold_main = self._card(body)
        self.fold_main.grid(row=0, column=1, sticky="nsew")

        foot = self.foot
        self.lbl_changed = self._label(foot, "Aucun changement", color=self.C["FG_DIM"])
        self.lbl_changed.pack(side="left", padx=20)
        self._tip(ctk.CTkSwitch(
            foot, text="Mode écriture", variable=self.var_write, command=self._on_write_mode,
            progress_color=self.C["ACCENT"], button_color=self.C["FG"], font=self.f_small,
            text_color=self.C["FG_DIM"]),
            "Désactivé par défaut : RelaxNAS ne fait que lire. Activé, la fenêtre des changements "
            "prévus propose « Appliquer », toujours après confirmation.").pack(side="left", padx=8)
        self._tip(self._primary(foot, "Voir les changements prévus", self._show_folders_plan, width=230),
                  "Affiche la liste de ce qui changerait sur le NAS. Rien n'est appliqué : "
                  "c'est une simulation.").pack(side="right", padx=(8, 18))
        self._fill_folders()

    def _fill_folders(self) -> None:
        for widget in self.fold_list.winfo_children():
            widget.destroy()
        self.fold_buttons = {}
        if self.fold_selected is not NEW_FOLDER and self.fold_selected not in self.fold_desired:
            self.fold_selected = NEW_FOLDER
        for name in sorted(self.fold_desired, key=str.lower):
            note = "   · nouveau" if name not in self.fold_current else ""
            btn = ctk.CTkButton(self.fold_list, text=f"{name}{note}", anchor="w", height=34, corner_radius=8,
                                fg_color="transparent", hover_color=self.C["SURFACE_HI"], font=self.f_body,
                                text_color=self.C["FG"], command=lambda n=name: self._fold_select(n))
            btn.pack(fill="x", padx=4, pady=1)
            self.fold_buttons[name] = btn
        self._fold_select(self.fold_selected)

    def _fold_select(self, name: str | None) -> None:
        self.fold_selected = name
        for other, btn in self.fold_buttons.items():
            btn.configure(fg_color=self.C["SURFACE_HI"] if other == name else "transparent")
        creating = name is NEW_FOLDER
        self.btn_fold_new.configure(fg_color=self.C["ACCENT"] if creating else "transparent",
                                    hover_color=self.C["ACCENT_HOVER"] if creating else self.C["SURFACE_HI"],
                                    border_width=0 if creating else 1)
        for widget in self.fold_main.winfo_children():
            widget.destroy()
        self._fold_form(name)
        self._refresh_folders_count()

    # ---------------------------------------------------------- formulaire

    def _fold_head(self, title: str, hint: str) -> ctk.CTkScrollableFrame:
        head = ctk.CTkFrame(self.fold_main, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 4))
        self._label(head, title, font=self.f_h1).pack(anchor="w")
        self._label(head, hint, font=self.f_small, color=self.C["FG_DIM"], justify="left",
                    wraplength=640).pack(anchor="w")
        form = ctk.CTkScrollableFrame(self.fold_main, fg_color="transparent",
                                      scrollbar_button_color=self.C["BORDER"])
        form.pack(fill="both", expand=True, padx=12, pady=(4, 8))
        form.grid_columnconfigure(1, weight=1)
        return form

    def _fold_switch(self, form, row: int, text: str, value: bool, help_text: str) -> tk.BooleanVar:
        var = tk.BooleanVar(master=self.root, value=value)
        switch = ctk.CTkSwitch(form, text=text, variable=var, command=self._fold_on_edit,
                               progress_color=self.C["ACCENT"], button_color=self.C["FG"],
                               font=self.f_body, text_color=self.C["FG"])
        switch.grid(row=row, column=1, sticky="w", pady=4)
        self._tip(switch, help_text)
        return var

    def _fold_form(self, name: str | None) -> None:
        new = name is NEW_FOLDER
        pending = not new and name not in self.fold_current
        folder = Folder(volume=(self.fold_volumes or [""])[0]) if new else self.fold_desired[name]
        hint = ("Rien n'est créé sur le NAS tout de suite. Au départ, seuls les administrateurs y ont "
                "accès : tu choisiras ensuite qui y a accès dans « Droits des dossiers »." if new else
                "Nouveau dossier, pas encore créé sur le NAS." if pending else
                "Modifie les réglages, puis « Voir les changements prévus ». Pour qui y a accès : "
                "onglet « Droits des dossiers ».")
        form = self._fold_head("Nouveau dossier" if new else f"Dossier {name}", hint)
        row = 0
        if new:
            self.fold_name = self._acc_field(form, row, "Nom", placeholder="Par exemple : Photos de famille",
                                             help_text="Le nom du dossier tel qu'il apparaîtra sur les "
                                                       "ordinateurs. Il ne pourra pas être changé ensuite "
                                                       "par RelaxNAS.")
            row += 1
        self.fold_desc = self._acc_field(form, row, "Description", folder.description,
                                         "Facultatif, par exemple : Les photos de toute la famille")
        if not new:
            self.fold_desc.bind("<KeyRelease>", lambda e: self._fold_on_edit(), add="+")
        row += 1
        self._label(form, "Volume", font=self.f_small, color=self.C["FG_DIM"]).grid(
            row=row, column=0, sticky="w", padx=(8, 12), pady=6)
        if new and len(self.fold_volumes) > 1:
            self.fold_volume = ctk.CTkOptionMenu(form, values=self.fold_volumes, font=self.f_body,
                                                 fg_color=self.C["FIELD_BG"], button_color=self.C["BORDER"])
            self.fold_volume.set(self.fold_volumes[0])
            self.fold_volume.grid(row=row, column=1, sticky="w", pady=6)
        else:
            self.fold_volume = None
            text = folder.volume or "aucun volume trouvé : crée-en un dans DSM (Gestionnaire de stockage)"
            self._label(form, text + ("" if new else "   · ne se change pas ici"), font=self.f_small,
                        color=self.C["FG_MUTED"]).grid(row=row, column=1, sticky="w", pady=6)
        row += 1
        self.fold_recycle = self._fold_switch(
            form, row, "Corbeille", folder.recycle_bin,
            "Les fichiers supprimés depuis le réseau vont dans une corbeille (#recycle) au lieu "
            "de disparaître : on peut les récupérer.")
        self.fold_admin_only = self._fold_switch(
            form, row + 1, "Corbeille réservée aux administrateurs", folder.recycle_admin_only,
            "Seuls les administrateurs peuvent ouvrir la corbeille et récupérer les fichiers.")
        self.fold_hidden = self._fold_switch(
            form, row + 2, "Masquer dans « Réseau »", folder.hidden,
            "Le dossier n'apparaît plus dans « Réseau » sous Windows ; on y accède encore en tapant "
            "son adresse. Ce n'est pas une protection : les droits restent ce qui compte.")
        row += 3
        if new:
            self.fold_error = self._label(form, "", font=self.f_small, color=self.C["DANGER"])
            self.fold_error.grid(row=row, column=1, sticky="w", pady=(10, 0))
            self._primary(form, "Ajouter aux changements prévus", self._fold_add_new, width=280).grid(
                row=row + 1, column=1, sticky="w", pady=(6, 8))
        elif pending:
            self._secondary(form, "Retirer ce nouveau dossier", lambda: self._fold_drop(name),
                            width=220, height=34).grid(row=row, column=1, sticky="w", pady=(14, 4))

    def _fold_values(self, folder: Folder) -> None:
        folder.description = self.fold_desc.get().strip()
        folder.recycle_bin = bool(self.fold_recycle.get())
        folder.recycle_admin_only = bool(self.fold_admin_only.get())
        folder.hidden = bool(self.fold_hidden.get())

    def _fold_on_edit(self) -> None:
        name = self.fold_selected
        if name is NEW_FOLDER or name not in self.fold_desired:
            return
        self._fold_values(self.fold_desired[name])
        self._refresh_folders_count()

    def _fold_add_new(self) -> None:
        name = self.fold_name.get()
        volume = self.fold_volume.get() if self.fold_volume is not None else (self.fold_volumes or [""])[0]
        error = check_new_folder(name, set(self.fold_desired), volume, self.fold_volumes)
        if error:
            self.fold_error.configure(text=error)
            return
        folder = Folder(volume=volume)
        self._fold_values(folder)
        self.fold_desired[name] = folder
        self.fold_selected = name
        self._fill_folders()

    def _fold_drop(self, name: str) -> None:
        self.fold_desired.pop(name, None)
        self.fold_selected = NEW_FOLDER
        self._fill_folders()

    # -------------------------------------------------------------- plan

    def _refresh_folders_count(self) -> None:
        label = getattr(self, "lbl_changed", None)
        if label is None or not label.winfo_exists():
            return
        total = len(self.folder_plan())
        label.configure(text=f"{nb(total, 'changement')} {accord(total, 'prévu', 'prévus')}"
                        if total else "Aucun changement",
                        text_color=self.C["OK_GREEN"] if total else self.C["FG_DIM"])

    def _show_folders_plan(self) -> None:
        changes = self.folder_plan()
        lines = [("+" if c.action == "create" else "~", c.label(),
                  "ajout" if c.action == "create" else "modification") for c in changes]
        extra = []
        if self.var_write.get() and changes:
            extra.append((f"\nMode écriture : {nb(len(changes), 'changement')} "
                          f"{accord(len(changes), 'applicable', 'applicables')}.", ""))
        self._plan_window(lines, extra, changes if self.var_write.get() else [])

    def _folders_applied(self, changes: list[FolderChange]) -> None:
        """L'écran reflète ce que le NAS a relu ; un dossier créé apparaît dans les droits."""
        for change in changes:
            got = change.read_back
            if change.status not in ("appliqué", "différent") or got is None:
                continue
            self.fold_current[change.name] = copy(got)
            self.fold_desired[change.name] = copy(got)
            share = next((s for s in self.shares if s.get("name") == change.name), None)
            if share is None:
                share = {"name": change.name}
                self.shares.append(share)
            share.update({"desc": got.description, "vol_path": got.volume,  # étiquettes des droits
                          "enable_recycle_bin": got.recycle_bin,
                          "recycle_bin_admin_only": got.recycle_admin_only, "hidden": got.hidden})
            if change.action == "create":
                for kind in ("users", "groups"):
                    rights = (change.rights or {}).get(kind)
                    if rights is None:  # non relus : « non lu », jamais « aucun droit »
                        continue
                    self.current[kind][change.name] = dict(rights)
                    self.desired[kind][change.name] = dict(rights)
