"""Tests d'intégration des cas d'utilisation CU1 à CU5 (issue #14), sans caméra, sans GPU et sans réseau.

Chaque test est joué deux fois : avec les doublures du Calcul, de la Détection et du Journal, puis avec les vrais
composants, version sautée tant qu'ils ne sont pas livrés. La source d'images est une séquence enregistrée.
"""

import multiprocessing
import time

import pytest

from tests.doublures import NotificateurFactice
from tests.integration import attendre, composants_prets, construire
from videosurveillance.configuration import charger_configuration, vers_dict
from videosurveillance.interface.ecran_controle import EcranControle
from videosurveillance.interface.textes import lignes_etat

VERSIONS = [
    "doublures",
    pytest.param(
        "reel", marks=pytest.mark.skipif(not composants_prets(), reason="composants de Christian pas encore livrés")
    ),
]


@pytest.fixture(params=VERSIONS)
def fabrique(request, tmp_path):
    """Construit des systèmes complets ; les ferme tous à la fin et vérifie qu'aucun processus ne reste."""
    systemes = []

    def creer(**options):
        systeme = construire(request.param, tmp_path / f"systeme{len(systemes)}", **options)
        systemes.append(systeme)
        return systeme

    yield creer
    for systeme in systemes:
        systeme.orchestrateur.fermer()
    assert attendre(None, lambda: not multiprocessing.active_children(), delai_s=10)


def image_recue(orchestrateur):
    return attendre(orchestrateur, lambda: orchestrateur.etat().derniere_trame is not None)


def test_cu1_configuration_appliquee_sans_redemarrage(fabrique):
    systeme = fabrique()
    orchestrateur = systeme.orchestrateur
    orchestrateur.demarrer()
    assert image_recue(orchestrateur)
    donnees = vers_dict(orchestrateur.configuration)
    donnees["camera"]["cadence"] = 1.0
    donnees["detection"]["n_images"] = 3
    assert orchestrateur.appliquer_configuration(donnees) == []
    relue = charger_configuration(orchestrateur.chemin_configuration)
    assert (relue.detection.cadence, relue.n_images) == (1.0, 3)
    assert orchestrateur._fil.cadence == 1.0
    assert orchestrateur.etat().active


def test_cu1_valeur_refusee(fabrique):
    orchestrateur = fabrique().orchestrateur
    avant = orchestrateur.configuration
    donnees = vers_dict(avant)
    donnees["camera"]["cadence"] = 5
    assert [e.champ for e in orchestrateur.appliquer_configuration(donnees)] == ["camera.cadence"]
    assert orchestrateur.configuration == avant


def test_cu2_demarrer_arreter_redemarrer(fabrique):
    orchestrateur = fabrique().orchestrateur
    orchestrateur.demarrer()
    assert image_recue(orchestrateur)
    orchestrateur.arreter()
    assert attendre(orchestrateur, lambda: not orchestrateur.etat().arret_en_cours)
    assert not orchestrateur.etat().active
    assert attendre(None, lambda: not multiprocessing.active_children(), delai_s=10)
    avant = orchestrateur.etat().derniere_trame
    orchestrateur.demarrer()
    assert attendre(orchestrateur, lambda: orchestrateur.etat().derniere_trame is not avant)
    assert orchestrateur.etat().active


def test_cu3_ecran_de_controle(fabrique, fenetre_tk):
    orchestrateur = fabrique().orchestrateur
    orchestrateur.demarrer()
    vue = EcranControle(fenetre_tk, orchestrateur)
    try:
        fin = time.monotonic() + 20
        while not vue.canvas.find_withtag("image") and time.monotonic() < fin:
            debut = time.perf_counter()
            vue.rafraichir()
            assert time.perf_counter() - debut < 0.5
            time.sleep(0.1)
        assert vue.canvas.find_withtag("image")
        assert "Caméra : en ligne" in lignes_etat(orchestrateur.etat())
        assert "Caméra : en ligne" in vue.etiquette_etat["text"]
        assert str(vue.bouton_demarrer["state"]) == "disabled"
    finally:
        vue.fermer()


def test_cu4_mouvement_donne_une_alerte(fabrique):
    systeme = fabrique()
    orchestrateur = systeme.orchestrateur
    orchestrateur.demarrer()
    assert attendre(orchestrateur, lambda: systeme.notificateur.evenements)
    _, evenement = systeme.notificateur.evenements[0]
    assert evenement.zones
    assert evenement.chemin_image is not None
    assert attendre(orchestrateur, lambda: systeme.lignes_journal())


def test_cu5_test_d_alerte(fabrique):
    orchestrateur = fabrique().orchestrateur
    orchestrateur.tester_alerte()
    assert attendre(orchestrateur, lambda: [e for e in orchestrateur.etat().envois if e.identifiant_evenement == 0])
    (envoi,) = orchestrateur.etat().envois
    assert envoi.succes


def test_cu5_echec_signale(fabrique):
    systeme = fabrique(notificateurs=[NotificateurFactice(echec=OSError("connexion refusée"))])
    orchestrateur = systeme.orchestrateur
    orchestrateur.tester_alerte()
    assert attendre(orchestrateur, lambda: orchestrateur.etat().envois)
    (envoi,) = orchestrateur.etat().envois
    assert not envoi.succes
    assert envoi.raison == "connexion refusée"


def test_composants_prets_tolere_une_autre_signature(monkeypatch):
    from videosurveillance import detection
    from videosurveillance.calcul import moteur_cpu

    class DetecteurLivre:
        def __init__(self, *args):
            pass

        def reinitialiser(self):
            pass

    class MoteurAvecArguments:
        def __init__(self, parametres):
            pass

    monkeypatch.setattr(detection, "DetecteurEvenements", DetecteurLivre)
    monkeypatch.setattr(moteur_cpu, "MoteurCalculCPU", MoteurAvecArguments)
    assert composants_prets() is False
