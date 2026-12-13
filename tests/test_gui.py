"""Tests de la fenêtre GUI (exécutés sous serveur d'affichage virtuel en CI)."""

import pytest


def test_gui_app_builds_and_destroys():
    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception:
        pytest.skip("tkinter ou affichage indisponible dans cet environnement")
        return
    from relaxnas.gui import RelaxNasApp

    app = RelaxNasApp(root)
    root.update_idletasks()
    root.destroy()
