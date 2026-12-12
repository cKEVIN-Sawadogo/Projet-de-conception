"""Tests du squelette : structure, messages et règles transverses du document des composantes."""

import dataclasses
import importlib
import pickle
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from videosurveillance import acquisition, alertes, configuration, messages, orchestrateur

MODULES = [
    "videosurveillance",
    "videosurveillance.__main__",
    "videosurveillance.messages",
    "videosurveillance.configuration",
    "videosurveillance.acquisition",
    "videosurveillance.calcul.moteur",
    "videosurveillance.calcul.moteur_cpu",
    "videosurveillance.calcul.moteur_gpu",
    "videosurveillance.calcul.analyseur",
    "videosurveillance.calcul.processus",
    "videosurveillance.detection",
    "videosurveillance.alertes",
    "videosurveillance.journal",
    "videosurveillance.orchestrateur",
    "videosurveillance.interface.ecran_controle",
    "videosurveillance.interface.ecran_configuration",
]


@pytest.mark.parametrize("nom", MODULES)
def test_module_importable(nom):
    importlib.import_module(nom)


def test_pyopencl_jamais_importe_par_le_processus_principal():
    """Vérifié dans un Python neuf : d'autres tests créent légitimement un moteur GPU dans le processus de pytest."""
    code = (
        "import importlib, sys\n"
        f"for nom in {MODULES!r}:\n"
        "    importlib.import_module(nom)\n"
        "print('pyopencl' in sys.modules)"
    )
    sortie = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert sortie.stdout.strip() == "False"


def _trame():
    return messages.TrameImage(numero=1, horodatage=datetime(2026, 12, 2), image=np.zeros((480, 640, 3), np.uint8))


def _messages():
    zone = messages.Zone(x=10, y=20, largeur=30, hauteur=40, aire=1200)
    return [
        zone,
        _trame(),
        messages.EtatAcquisition("hors_ligne"),
        messages.ResultatDetection(1, (zone,), 0.01, False, "CPU", 12.5),
        messages.DecisionEvenement(confirme=True, envoyer=False),
        messages.Evenement(1, datetime(2026, 12, 2), (zone,), None),
        messages.ResultatEnvoi(messages.IDENTIFIANT_TEST, "courriel", True, "", 1),
        messages.MiseAJourConfig(configuration.Configuration()),
        messages.CommandeArret(),
        messages.AccuseArret(),
    ]


@pytest.mark.parametrize("message", _messages(), ids=lambda m: type(m).__name__)
def test_messages_figes(message):
    assert dataclasses.is_dataclass(message)
    champs = dataclasses.fields(message)
    if champs:
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(message, champs[0].name, None)


@pytest.mark.parametrize("message", _messages(), ids=lambda m: type(m).__name__)
def test_messages_serialisables_pour_multiprocessing(message):
    copie = pickle.loads(pickle.dumps(message))
    assert type(copie) is type(message)


def test_resultat_detection_a_six_champs():
    assert [c.name for c in dataclasses.fields(messages.ResultatDetection)] == [
        "numero",
        "zones",
        "fraction_changee",
        "modele_reinitialise",
        "moteur",
        "duree_ms",
    ]


def test_evenement_sans_image_possible():
    assert messages.Evenement(-1, datetime(2026, 12, 2), (), None).chemin_image is None
    assert messages.Evenement(1, datetime(2026, 12, 2), (), Path("alertes/a.jpg")).chemin_image.name == "a.jpg"


def test_valeurs_par_defaut_de_la_specification():
    c = configuration.Configuration()
    assert c.detection.cadence == 1.0
    assert c.detection.seuil_fixe == 25
    assert c.detection.aire_minimale == 500
    assert c.detection.resolution_traitement == (320, 240)
    assert c.detection.tau_s == 20.0
    assert c.n_images == 2
    assert c.refroidissement_s == 60.0
    assert c.conservation_jours == 7
    assert c.source == "http"


def test_secrets_absents_de_repr():
    s = configuration.Secrets(mot_de_passe_camera="valeur-secrete", twilio_jeton="jeton-secret")
    assert "valeur-secrete" not in repr(s)
    assert "jeton-secret" not in repr(s)


def test_constantes_du_document():
    assert acquisition.ECHECS_AVANT_HORS_LIGNE == 3
    assert acquisition.DELAI_REPRISE_MAX_S == 30.0
    assert (acquisition.DELAI_CONNEXION_S, acquisition.DELAI_LECTURE_S) == (2.0, 5.0)
    assert alertes.ESSAIS_MAX == 3
    assert orchestrateur.DELAI_RESULTAT_S == 2.0
    assert messages.IDENTIFIANT_TEST == 0
