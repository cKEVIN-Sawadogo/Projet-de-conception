"""Tests du composant Configuration (document des composantes, 2.9 ; issue #2)."""

import copy
import logging
import os
from pathlib import Path

import pytest

from videosurveillance import configuration
from videosurveillance.configuration import (
    Configuration,
    ParametresDetection,
    Secrets,
    charger_configuration,
    charger_secrets,
    enregistrer_configuration,
    valider,
)

RACINE = Path(__file__).resolve().parent.parent

DONNEES_VALIDES = {
    "camera": {
        "source": "http",
        "dossier_sequence": "sequences/demo",
        "adresse_camera": "http://192.168.1.64/ISAPI/Streaming/channels/101/picture",
        "nom_camera": "Camera du laboratoire",
        "cadence": 1.0,
    },
    "detection": {
        "mode": "gaussienne",
        "seuil_fixe": 25,
        "aire_minimale": 500,
        "zones_exclues": [],
        "resolution_traitement": [320, 240],
        "tau_s": 20.0,
        "n_images": 2,
        "preference_moteur": "gpu",
    },
    "alertes": {
        "destinataires_courriel": ["op@exemple.ca"],
        "destinataires_sms": [],
        "sms_actif": False,
        "refroidissement_s": 60.0,
        "conservation_jours": 7,
        "serveur_smtp": "smtp.gmail.com",
        "port_smtp": 465,
    },
}


def _donnees(**surcharges):
    """Copie des données valides, avec des valeurs remplacées par leur chemin pointé (table.champ)."""
    donnees = copy.deepcopy(DONNEES_VALIDES)
    for chemin, valeur in surcharges.items():
        table, champ = chemin.split(".")
        donnees[table][champ] = valeur
    return donnees


def _champs_fautifs(donnees, **options):
    return [e.champ for e in valider(donnees, **options)]


# Validation


BORNES = [
    ("camera.cadence", 0.59, False),
    ("camera.cadence", 0.6, True),
    ("camera.cadence", 1, True),
    ("camera.cadence", 1.01, False),
    ("camera.cadence", 2, False),
    ("detection.n_images", 0, False),
    ("detection.n_images", 1, True),
    ("detection.n_images", 5, True),
    ("detection.n_images", 6, False),
    ("detection.seuil_fixe", 0, False),
    ("detection.seuil_fixe", 1, True),
    ("detection.seuil_fixe", 255, True),
    ("detection.seuil_fixe", 256, False),
    ("detection.aire_minimale", 0, False),
    ("detection.aire_minimale", 1, True),
    ("detection.aire_minimale", 307_200, True),
    ("detection.aire_minimale", 307_201, False),
    ("alertes.refroidissement_s", -1, False),
    ("alertes.refroidissement_s", 0, True),
    ("alertes.refroidissement_s", 3600, True),
    ("alertes.refroidissement_s", 3601, False),
    ("alertes.conservation_jours", 0, False),
    ("alertes.conservation_jours", 1, True),
    ("alertes.conservation_jours", 30, True),
    ("alertes.conservation_jours", 31, False),
]


@pytest.mark.parametrize("champ, valeur, accepte", BORNES)
def test_bornes(champ, valeur, accepte):
    assert (champ not in _champs_fautifs(_donnees(**{champ: valeur}))) == accepte


def test_donnees_valides_sans_erreur():
    assert valider(_donnees()) == []


def test_plusieurs_erreurs_ensemble():
    fautifs = _champs_fautifs(_donnees(**{"camera.cadence": 5, "detection.n_images": 9}))
    assert set(fautifs) == {"camera.cadence", "detection.n_images"}


def test_mauvais_type_sans_exception():
    donnees = _donnees(**{"camera.cadence": "vite", "detection.seuil_fixe": True, "detection.n_images": 2.5})
    assert set(_champs_fautifs(donnees)) == {"camera.cadence", "detection.seuil_fixe", "detection.n_images"}


def test_choix_fermes():
    donnees = _donnees(**{"camera.source": "ftp", "detection.mode": "x", "detection.preference_moteur": "x"})
    assert set(_champs_fautifs(donnees)) == {"camera.source", "detection.mode", "detection.preference_moteur"}


def test_nom_camera_30_caracteres():
    assert _champs_fautifs(_donnees(**{"camera.nom_camera": "a" * 30})) == []
    assert _champs_fautifs(_donnees(**{"camera.nom_camera": "a" * 31})) == ["camera.nom_camera"]


def test_tau_strictement_positif():
    assert _champs_fautifs(_donnees(**{"detection.tau_s": 0})) == ["detection.tau_s"]
    assert _champs_fautifs(_donnees(**{"detection.tau_s": 0.1})) == []


@pytest.mark.parametrize(
    "resolution, accepte", [([320, 240], True), ([641, 240], False), ([0, 240], False), ([320], False)]
)
def test_resolution_traitement(resolution, accepte):
    fautifs = _champs_fautifs(_donnees(**{"detection.resolution_traitement": resolution}))
    assert (fautifs == []) == accepte


@pytest.mark.parametrize(
    "zones, accepte",
    [
        ([[600, 400, 40, 80]], True),
        ([[600, 400, 41, 80]], False),
        ([[0, 0, 0, 10]], False),
        ([[0, 0, 10]], False),
        ([["a", 0, 1, 1]], False),
    ],
)
def test_zones_exclues(zones, accepte):
    fautifs = _champs_fautifs(_donnees(**{"detection.zones_exclues": zones}))
    assert (fautifs == []) == accepte


def test_une_erreur_par_zone_fautive():
    zones = [[0, 0, 0, 10], [10, 10, 5, 5], [700, 0, 1, 1]]
    assert _champs_fautifs(_donnees(**{"detection.zones_exclues": zones})) == ["detection.zones_exclues"] * 2


def test_courriel_obligatoire_a_lenregistrement():
    assert _champs_fautifs(_donnees(**{"alertes.destinataires_courriel": []})) == ["alertes.destinataires_courriel"]


def test_courriel_facultatif_a_la_lecture():
    donnees = _donnees(**{"alertes.destinataires_courriel": []})
    assert valider(donnees, exiger_destinataire=False) == []


@pytest.mark.parametrize("adresse, accepte", [("abc", False), ("@b", False), ("a@", False), ("a@b", True)])
def test_format_courriel(adresse, accepte):
    fautifs = _champs_fautifs(_donnees(**{"alertes.destinataires_courriel": [adresse]}))
    assert (fautifs == []) == accepte


def test_table_invalide():
    donnees = _donnees()
    donnees["camera"] = 3
    assert _champs_fautifs(donnees) == ["camera"]


def test_messages_lisibles():
    erreur = valider(_donnees(**{"camera.cadence": 5}))[0]
    assert "0,6" in erreur.message and "1." in erreur.message


# Lecture de config.toml


def _ecrire(dossier, texte):
    chemin = dossier / "config.toml"
    chemin.write_text(texte, encoding="utf-8")
    return chemin


def _erreurs_journalisees(caplog):
    return [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_fichier_absent(tmp_path):
    assert charger_configuration(tmp_path / "absent.toml") == Configuration()
    assert not (tmp_path / "absent.toml").exists()


def test_exemple_du_depot_se_charge(caplog):
    c = charger_configuration(RACINE / "config.exemple.toml")
    assert c.adresse_camera == "http://192.168.1.64/ISAPI/Streaming/channels/101/picture"
    assert c.detection.cadence == 1.0
    assert c.n_images == 2
    assert c.destinataires_courriel == ()
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_toml_invalide(tmp_path, caplog):
    chemin = _ecrire(tmp_path, "[camera")
    assert charger_configuration(chemin) == Configuration()
    assert len(_erreurs_journalisees(caplog)) == 1
    assert chemin.read_text(encoding="utf-8") == "[camera"


def test_valeur_hors_limites(tmp_path, caplog):
    chemin = _ecrire(tmp_path, "[camera]\ncadence = 9\n")
    assert charger_configuration(chemin) == Configuration()
    assert "camera.cadence" in caplog.text
    assert chemin.read_text(encoding="utf-8") == "[camera]\ncadence = 9\n"


def test_table_qui_nest_pas_une_table(tmp_path, caplog):
    assert charger_configuration(_ecrire(tmp_path, "camera = 3\n")) == Configuration()
    assert _erreurs_journalisees(caplog)


def test_cle_inconnue(tmp_path, caplog):
    c = charger_configuration(_ecrire(tmp_path, "[camera]\ncadence = 0.8\ninconnue = 1\n"))
    assert c.detection.cadence == 0.8
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1
    assert not _erreurs_journalisees(caplog)


def test_fichier_partiel(tmp_path):
    c = charger_configuration(_ecrire(tmp_path, "[camera]\ncadence = 0.8\n"))
    attendu = Configuration()
    assert c.detection.cadence == 0.8
    assert c.detection.aire_minimale == attendu.detection.aire_minimale
    assert (c.source, c.n_images, c.refroidissement_s) == (attendu.source, attendu.n_images, attendu.refroidissement_s)


def test_entier_accepte_pour_reel(tmp_path):
    c = charger_configuration(_ecrire(tmp_path, "[camera]\ncadence = 1\n[alertes]\nrefroidissement_s = 30\n"))
    assert isinstance(c.detection.cadence, float)
    assert isinstance(c.refroidissement_s, float)


def test_listes_en_tuples(tmp_path):
    texte = "[detection]\nzones_exclues = [[10, 10, 50, 50]]\nresolution_traitement = [320, 240]\n"
    c = charger_configuration(_ecrire(tmp_path, texte))
    assert c.detection.zones_exclues == ((10, 10, 50, 50),)
    assert c.detection.resolution_traitement == (320, 240)


def test_detection_n_images_et_moteur_au_premier_niveau(tmp_path):
    c = charger_configuration(_ecrire(tmp_path, '[detection]\nn_images = 4\npreference_moteur = "cpu"\n'))
    assert (c.n_images, c.preference_moteur) == (4, "cpu")


# Écriture de config.toml


def test_relecture_identique(tmp_path):
    c = Configuration(
        nom_camera="Caméra du labo",
        detection=ParametresDetection(cadence=0.8, zones_exclues=((10, 10, 50, 50),)),
        destinataires_courriel=("op@exemple.ca",),
        sms_actif=True,
        destinataires_sms=("+15145550000",),
        serveur_smtp="smtp.exemple.ca",
        port_smtp=587,
    )
    enregistrer_configuration(c, tmp_path / "config.toml")
    assert charger_configuration(tmp_path / "config.toml") == c


def test_ecriture_interrompue(tmp_path, monkeypatch):
    chemin = _ecrire(tmp_path, "[camera]\ncadence = 1.0\n")

    def panne(*args):
        raise OSError("panne simulée")

    monkeypatch.setattr(configuration.os, "replace", panne)
    with pytest.raises(OSError):
        enregistrer_configuration(Configuration(), chemin)
    assert chemin.read_text(encoding="utf-8") == "[camera]\ncadence = 1.0\n"
    assert [f.name for f in tmp_path.iterdir()] == ["config.toml"]


def test_ecrase_un_fichier_existant(tmp_path):
    chemin = tmp_path / "config.toml"
    enregistrer_configuration(Configuration(n_images=3), chemin)
    enregistrer_configuration(Configuration(n_images=4), chemin)
    assert charger_configuration(chemin).n_images == 4


# Secrets (.env)

ENV_COMPLET = """CAMERA_UTILISATEUR=admin
CAMERA_MOT_DE_PASSE=mdp-camera
SMTP_UTILISATEUR=alertes@exemple.ca
SMTP_MOT_DE_PASSE=mdp-smtp
TWILIO_SID=AC123
TWILIO_JETON=jeton-twilio
TWILIO_NUMERO=+15145550000
"""


def test_secrets_complets(tmp_path):
    (tmp_path / ".env").write_text(ENV_COMPLET, encoding="utf-8")
    assert charger_secrets(tmp_path / ".env") == Secrets(
        utilisateur_camera="admin",
        mot_de_passe_camera="mdp-camera",
        utilisateur_smtp="alertes@exemple.ca",
        mot_de_passe_smtp="mdp-smtp",
        twilio_sid="AC123",
        twilio_jeton="jeton-twilio",
        twilio_numero="+15145550000",
    )


def test_secrets_fichier_absent(tmp_path):
    assert charger_secrets(tmp_path / ".env") == Secrets()


def test_secrets_partiels(tmp_path):
    (tmp_path / ".env").write_text("SMTP_MOT_DE_PASSE=x\nTWILIO_JETON=\n", encoding="utf-8")
    secrets = charger_secrets(tmp_path / ".env")
    assert secrets == Secrets(mot_de_passe_smtp="x")


def test_env_avec_bom(tmp_path):
    (tmp_path / ".env").write_bytes("\ufeffCAMERA_UTILISATEUR=admin\n".encode())
    assert charger_secrets(tmp_path / ".env").utilisateur_camera == "admin"


def test_secrets_ni_dans_repr_ni_dans_environ(tmp_path, monkeypatch):
    monkeypatch.delenv("TWILIO_JETON", raising=False)
    (tmp_path / ".env").write_text(ENV_COMPLET, encoding="utf-8")
    secrets = charger_secrets(tmp_path / ".env")
    for valeur in ("mdp-camera", "mdp-smtp", "jeton-twilio", "AC123"):
        assert valeur not in repr(secrets)
    assert "TWILIO_JETON" not in os.environ


# Fichiers produits à la main par un opérateur (relecture finale)


@pytest.mark.parametrize("valeur", [5, "+15145550000", [5], [""]])
def test_destinataires_sms_invalides(valeur):
    assert _champs_fautifs(_donnees(**{"alertes.destinataires_sms": valeur})) == ["alertes.destinataires_sms"]


def test_destinataires_sms_scalaire_a_la_lecture(tmp_path, caplog):
    assert charger_configuration(_ecrire(tmp_path, "[alertes]\ndestinataires_sms = 5\n")) == Configuration()
    assert "alertes.destinataires_sms" in caplog.text


def test_sms_actif_doit_etre_booleen():
    assert _champs_fautifs(_donnees(**{"alertes.sms_actif": "false"})) == ["alertes.sms_actif"]


@pytest.mark.parametrize("champ", ["camera.adresse_camera", "camera.dossier_sequence", "camera.nom_camera"])
def test_champs_texte(champ):
    erreurs = valider(_donnees(**{champ: 5}))
    assert [(e.champ, e.message) for e in erreurs] == [(champ, "Entrez du texte.")]


def test_config_avec_bom(tmp_path):
    chemin = tmp_path / "config.toml"
    chemin.write_bytes("﻿[camera]\ncadence = 0.8\n".encode())
    assert charger_configuration(chemin).detection.cadence == 0.8


def test_config_en_ansi(tmp_path, caplog):
    chemin = tmp_path / "config.toml"
    chemin.write_bytes('[camera]\nnom_camera = "Caméra"\n'.encode("cp1252"))
    assert charger_configuration(chemin) == Configuration()
    assert len(_erreurs_journalisees(caplog)) == 1


# Serveur et port SMTP (issue #8)


@pytest.mark.parametrize(
    "port, accepte", [(465, True), (587, True), (25, False), ("465", False), (465.0, False), (True, False)]
)
def test_port_smtp(port, accepte):
    assert ("alertes.port_smtp" not in _champs_fautifs(_donnees(**{"alertes.port_smtp": port}))) == accepte


@pytest.mark.parametrize("serveur", ["", "   ", 5])
def test_serveur_smtp_invalide(serveur):
    assert _champs_fautifs(_donnees(**{"alertes.serveur_smtp": serveur})) == ["alertes.serveur_smtp"]


def test_smtp_par_defaut():
    assert (Configuration().serveur_smtp, Configuration().port_smtp) == ("smtp.gmail.com", 465)


def test_tau_nan_ou_infini_refuse():
    for valeur in (float("nan"), float("inf"), float("-inf")):
        assert [e.champ for e in valider({"detection": {"tau_s": valeur}}, exiger_destinataire=False)] == [
            "detection.tau_s"
        ]
