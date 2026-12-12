"""Tests du point d'entrée, sans fenêtre réelle."""

import multiprocessing

from videosurveillance import orchestrateur
from videosurveillance.__main__ import main


class FausseFenetre:
    def __init__(self):
        self.detruite = False

    def mainloop(self):
        pass

    def destroy(self):
        self.detruite = True


def test_main_sans_ecran(tmp_path, capsys, monkeypatch):
    fermetures = []
    fermer = orchestrateur.Orchestrateur.fermer

    def espion(self):
        fermetures.append(self)
        fermer(self)

    monkeypatch.setattr(orchestrateur.Orchestrateur, "fermer", espion)
    fenetres = []

    def creer_fenetre():
        fenetres.append(FausseFenetre())
        return fenetres[-1]

    assert main(tmp_path / "config.toml", tmp_path / ".env", creer_fenetre=creer_fenetre) == 1
    assert "L'écran de contrôle n'est pas encore réalisé (issue #11)." in capsys.readouterr().err
    assert len(fermetures) == 1
    assert fenetres[0].detruite
    assert multiprocessing.active_children() == []


def test_main_fenetre_deja_detruite(tmp_path):
    import tkinter as tk

    class FenetreFermee(FausseFenetre):
        def destroy(self):
            raise tk.TclError('can\'t invoke "destroy" command: application has been destroyed')

    assert main(tmp_path / "config.toml", tmp_path / ".env", creer_fenetre=FenetreFermee) == 1
