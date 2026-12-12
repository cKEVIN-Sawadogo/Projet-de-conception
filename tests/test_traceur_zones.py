"""Tests du traceur de zones exclues, avec une vraie fenêtre Tk cachée et des gestes de souris simulés."""

from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest

from videosurveillance.interface.traceur_zones import TraceurZones
from videosurveillance.messages import TrameImage


@pytest.fixture
def traceur(fenetre_tk):
    vue = TraceurZones(fenetre_tk, None)
    vue.pack()
    fenetre_tk.update()
    return vue


def geste(x, y):
    return SimpleNamespace(x=x, y=y)


def glisser(vue, depart, arrivee):
    """Gestes simulés par appel des gestionnaires : une fenêtre cachée ne reçoit pas les événements générés."""
    vue._debut(geste(*depart))
    vue._deplacement(geste((depart[0] + arrivee[0]) // 2, (depart[1] + arrivee[1]) // 2))
    vue._deplacement(geste(*arrivee))
    assert len(vue.canvas.find_withtag("provisoire")) == 1
    vue._fin(geste(*arrivee))


def clic_droit(vue, x, y):
    vue._retirer(geste(x, y))


def test_gestes_lies(traceur):
    for sequence in ("<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>", "<Button-3>"):
        assert traceur.canvas.bind(sequence)


def test_trace_simple(traceur):
    glisser(traceur, (10, 20), (110, 70))
    assert traceur.zones() == [[10, 20, 100, 50]]
    assert len(traceur.canvas.find_withtag("zone")) == 1
    assert not traceur.canvas.find_withtag("provisoire")


def test_trace_a_l_envers(traceur):
    glisser(traceur, (110, 70), (10, 20))
    assert traceur.zones() == [[10, 20, 100, 50]]


def test_trace_hors_du_canvas(traceur):
    glisser(traceur, (600, 450), (700, 520))
    glisser(traceur, (-20, -5), (30, 40))
    assert traceur.zones() == [[600, 450, 40, 30], [0, 0, 30, 40]]


def test_petit_rectangle_ignore(traceur):
    glisser(traceur, (10, 10), (12, 30))
    assert traceur.zones() == []
    assert not traceur.canvas.find_withtag("provisoire")


def test_clic_droit_retire(traceur):
    glisser(traceur, (10, 10), (60, 60))
    glisser(traceur, (200, 200), (300, 300))
    clic_droit(traceur, 30, 30)
    assert traceur.zones() == [[200, 200, 100, 100]]
    assert len(traceur.canvas.find_withtag("zone")) == 1


def test_clic_droit_hors_zone(traceur):
    glisser(traceur, (10, 10), (60, 60))
    clic_droit(traceur, 400, 400)
    assert traceur.zones() == [[10, 10, 50, 50]]


def test_clic_droit_zones_superposees(traceur):
    glisser(traceur, (10, 10), (110, 110))
    glisser(traceur, (50, 50), (150, 150))
    clic_droit(traceur, 80, 80)
    assert traceur.zones() == [[10, 10, 100, 100]]


def test_effacer(traceur):
    glisser(traceur, (10, 10), (60, 60))
    traceur.bouton_effacer.invoke()
    assert traceur.zones() == []
    assert not traceur.canvas.find_withtag("zone")


def test_definir(traceur):
    traceur.definir([[0, 0, 200, 30]])
    assert traceur.zones() == [[0, 0, 200, 30]]
    assert len(traceur.canvas.find_withtag("zone")) == 1
    traceur.definir([])
    assert not traceur.canvas.find_withtag("zone")


def test_image_affichee(fenetre_tk):
    image = np.zeros((480, 640, 3), dtype=np.uint8)
    avec = TraceurZones(fenetre_tk, TrameImage(1, datetime(2026, 12, 12, 14, 0), image))
    assert len(avec.canvas.find_withtag("image")) == 1
    sans = TraceurZones(fenetre_tk, None)
    textes = [sans.canvas.itemcget(i, "text") for i in sans.canvas.find_withtag("vide")]
    assert textes == ["Aucune image"]


def test_afficher_erreur(traceur):
    traceur.afficher_erreur("La zone 1 sort de l'image.")
    assert traceur.erreur["text"] == "La zone 1 sort de l'image."
    traceur.afficher_erreur("")
    assert traceur.erreur["text"] == ""


def test_erreur_vide_ne_prend_pas_de_place(traceur):
    assert not traceur.erreur.winfo_manager()
    traceur.afficher_erreur("La zone 1 sort de l'image.")
    assert traceur.erreur.winfo_manager() == "grid"
    traceur.afficher_erreur("")
    assert not traceur.erreur.winfo_manager()
