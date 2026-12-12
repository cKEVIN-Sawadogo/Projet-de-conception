"""Tests du point d'entrée avec une vraie fenêtre, fermée par un rappel."""

import multiprocessing
import tkinter as tk

from videosurveillance import orchestrateur
from videosurveillance.__main__ import main


def test_main_ouvre_la_fenetre(tmp_path, monkeypatch, racine_tk):
    fermetures = []
    fermer = orchestrateur.Orchestrateur.fermer

    def espion(self):
        fermetures.append(self)
        fermer(self)

    monkeypatch.setattr(orchestrateur.Orchestrateur, "fermer", espion)
    fenetres = []

    def creer_fenetre():
        fenetre = tk.Toplevel(racine_tk)
        fenetre.withdraw()

        def croix():
            # Clic sur la croix : gestionnaire WM_DELETE_WINDOW installé par main(). Une Toplevel ne termine
            # pas mainloop en se détruisant (la fenêtre Tk de la session reste), d'où le quit().
            fenetre.tk.call(fenetre.protocol("WM_DELETE_WINDOW"))
            racine_tk.quit()

        fenetre.after(300, croix)
        fenetres.append(fenetre)
        return fenetre

    assert main(tmp_path / "config.toml", tmp_path / ".env", creer_fenetre=creer_fenetre) == 0
    assert len(fermetures) == 1
    assert multiprocessing.active_children() == []
