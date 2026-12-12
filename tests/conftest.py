"""Fixtures communes des tests."""

import tkinter as tk

import pytest


@pytest.fixture(scope="session")
def racine_tk():
    """Une seule fenêtre Tk pour toute la session : en créer une par test fait parfois échouer Tcl sous Windows."""
    try:
        racine = tk.Tk()
    except tk.TclError as erreur:
        pytest.skip(f"Tk indisponible sur ce poste ({erreur})")
    racine.withdraw()
    yield racine
    racine.destroy()


@pytest.fixture
def fenetre_tk(racine_tk):
    """Fenêtre de premier niveau propre à un test, détruite à la fin."""
    fenetre = tk.Toplevel(racine_tk)
    fenetre.withdraw()
    yield fenetre
    try:
        fenetre.destroy()
    except tk.TclError:
        pass
