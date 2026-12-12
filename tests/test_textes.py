"""Tests des textes de l'écran de contrôle (fonctions pures, sans Tkinter)."""

from datetime import datetime

import numpy as np

from videosurveillance.configuration import Configuration, ParametresDetection
from videosurveillance.interface.textes import LIGNES_JOURNAL_MAX, lignes_etat, lignes_journal, texte_barre
from videosurveillance.journal import LigneJournal
from videosurveillance.messages import TrameImage
from videosurveillance.orchestrateur import ChangementCamera, EtatSysteme

MAINTENANT = datetime(2026, 12, 12, 15, 0, 0)


def _mouvement(heure, minute, seconde, nb_zones=2, courriel="envoyé", sms="", jour=12):
    return LigneJournal(1, datetime(2026, 12, jour, heure, minute, seconde), nb_zones, courriel, sms)


def _camera(heure, minute, seconde, etat):
    return ChangementCamera(datetime(2026, 12, 12, heure, minute, seconde), etat)


def test_etat_inactif():
    assert lignes_etat(EtatSysteme(configuration=Configuration())) == [
        "Surveillance : inactive",
        "Caméra : inconnue",
        "Moteur de calcul : inconnu",
        "Dernière image : aucune",
        "Cadence : 1,0 image/s",
    ]


def test_etat_actif():
    trame = TrameImage(1, datetime(2026, 12, 12, 14, 2, 31), np.zeros((4, 4, 3), np.uint8))
    configuration = Configuration(detection=ParametresDetection(cadence=1.5))
    etat = EtatSysteme(
        etat_camera="en_ligne", derniere_trame=trame, moteur="GPU", active=True, configuration=configuration
    )
    assert lignes_etat(etat) == [
        "Surveillance : active",
        "Caméra : en ligne",
        "Moteur de calcul : GPU (OpenCL)",
        "Dernière image : 14:02:31",
        "Cadence : 1,5 image/s",
    ]


def test_etat_arret_en_cours():
    assert lignes_etat(EtatSysteme(arret_en_cours=True))[0] == "Surveillance : arrêt en cours"


def test_etat_camera_figee_et_cpu():
    lignes = lignes_etat(EtatSysteme(etat_camera="figee", moteur="CPU"))
    assert lignes[1:3] == ["Caméra : figée", "Moteur de calcul : CPU"]


def test_journal_melange_trie():
    lignes = lignes_journal(
        (_mouvement(14, 1, 12), _mouvement(13, 47, 5)), (_camera(13, 30, 58, "hors_ligne"),), MAINTENANT
    )
    assert [ligne[:8] for ligne in lignes] == ["14:01:12", "13:47:05", "13:30:58"]


def test_journal_textes():
    simple = lignes_journal((_mouvement(14, 1, 12),), (), MAINTENANT)
    assert simple == ["14:01:12  Mouvement, 2 zones (courriel envoyé)"]
    avec_sms = lignes_journal((_mouvement(14, 1, 12, 1, "envoyé", "échec"),), (), MAINTENANT)
    assert avec_sms == ["14:01:12  Mouvement, 1 zone (courriel envoyé, SMS échec)"]
    camera = lignes_journal((), (_camera(13, 30, 58, "hors_ligne"), _camera(13, 31, 0, "figee")), MAINTENANT)
    assert camera == ["13:31:00  Caméra figée", "13:30:58  Caméra hors ligne"]


def test_journal_autre_jour():
    assert lignes_journal((_mouvement(14, 1, 12, jour=11),), (), MAINTENANT)[0].startswith("11 déc. 14:01:12  ")


def test_journal_borne():
    mouvements = tuple(_mouvement(10, minute, 0) for minute in range(60))
    lignes = lignes_journal(mouvements, (), MAINTENANT)
    assert len(lignes) == LIGNES_JOURNAL_MAX == 50
    assert lignes[0].startswith("10:59:00")


def test_journal_vide():
    assert lignes_journal((), (), MAINTENANT) == []


def test_barre():
    assert texte_barre(EtatSysteme(message="Échec de l'envoi", etat_camera="hors_ligne")) == "Échec de l'envoi"
    hors_ligne = EtatSysteme(etat_camera="hors_ligne", active=True)
    assert texte_barre(hors_ligne) == "Caméra hors ligne : nouvel essai automatique."
    figee = EtatSysteme(etat_camera="figee", active=True)
    assert texte_barre(figee) == "Image figée : la caméra renvoie toujours la même image."
    assert texte_barre(EtatSysteme(etat_camera="en_ligne", active=True)) == ""


def test_barre_camera_ignoree_hors_surveillance():
    assert texte_barre(EtatSysteme(etat_camera="hors_ligne")) == ""
