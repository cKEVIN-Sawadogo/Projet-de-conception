"""Tests du composant Journal (document des composantes, 2.10), base et dossiers temporaires (ENF-M1)."""

import logging
import multiprocessing
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import numpy as np
import pytest
from PIL import Image

from videosurveillance.journal import JournalEvenements, LigneJournal, configurer_journal_technique
from videosurveillance.messages import IDENTIFIANT_TEST, ResultatEnvoi, Zone

T0 = datetime(2026, 12, 12, 14, 32, 5)
ZONES = (Zone(100, 80, 60, 40, 2400), Zone(400, 300, 20, 30, 600))


def _image():
    return np.full((480, 640, 3), 90, np.uint8)


@pytest.fixture
def journal_ev(tmp_path):
    return JournalEvenements(tmp_path / "evenements.sqlite3", tmp_path / "alertes", 7)


def test_enregistrer_ecrit_l_image_annotee_et_la_ligne(journal_ev):
    image = _image()
    identifiant, chemin = journal_ev.enregistrer(image, ZONES, T0)
    assert identifiant == 1 and chemin is not None and chemin.exists() and chemin.parent.name == "alertes"
    annotee = np.asarray(Image.open(chemin))
    assert annotee.shape == (480, 640, 3)
    assert annotee[80, 120, 0] > 200 and annotee[80, 120, 1] < 60  # bord haut du premier rectangle, en rouge
    assert abs(int(annotee[200, 300, 0]) - 90) < 8  # hors des rectangles : intact
    assert np.all(image == 90)  # l'image reçue n'est pas modifiée
    assert journal_ev.derniers(10) == [LigneJournal(1, T0, 2, "en cours", "")]


def test_derniers_du_plus_recent_au_plus_ancien(journal_ev):
    for i in range(5):
        journal_ev.enregistrer(_image(), ZONES[:1], T0 + timedelta(minutes=i))
    lignes = journal_ev.derniers(3)
    assert [ligne.identifiant for ligne in lignes] == [5, 4, 3]


def test_enregistrer_envoi_met_a_jour_le_statut(journal_ev):
    identifiant, _ = journal_ev.enregistrer(_image(), ZONES, T0)
    journal_ev.enregistrer_envoi(ResultatEnvoi(identifiant, "courriel", True, "", 1))
    journal_ev.enregistrer_envoi(ResultatEnvoi(identifiant, "SMS", False, "solde insuffisant", 3))
    (ligne,) = journal_ev.derniers(1)
    assert (ligne.statut_courriel, ligne.statut_sms) == ("envoyé", "échec (solde insuffisant)")


def test_envoi_de_test_jamais_ecrit(journal_ev):
    journal_ev.enregistrer_envoi(ResultatEnvoi(IDENTIFIANT_TEST, "courriel", True, "", 1))
    journal_ev.enregistrer_envoi(ResultatEnvoi(-3, "courriel", True, "", 1))
    assert journal_ev.derniers(5) == []


def test_purge_apres_7_jours_pas_avant(journal_ev, tmp_path):
    ancien_id, ancien = journal_ev.enregistrer(_image(), ZONES, T0)
    recent_id, recent = journal_ev.enregistrer(_image(), ZONES, T0 + timedelta(days=3))
    assert journal_ev.purger(T0 + timedelta(days=6, hours=23)) == 0
    assert journal_ev.purger(T0 + timedelta(days=7, seconds=1)) == 1
    assert not ancien.exists() and recent.exists()
    assert [ligne.identifiant for ligne in journal_ev.derniers(10)] == [recent_id]


def test_purge_quand_l_image_a_deja_disparu(journal_ev):
    _, chemin = journal_ev.enregistrer(_image(), ZONES, T0)
    chemin.unlink()
    assert journal_ev.purger(T0 + timedelta(days=8)) == 1


def test_purge_des_images_orphelines(journal_ev):
    journal_ev.dossier_images.mkdir(parents=True, exist_ok=True)
    orpheline = journal_ev.dossier_images / "alerte_20261201_000000_000000.jpg"
    Image.new("RGB", (4, 4)).save(orpheline)
    vieux = (T0 - timedelta(days=10)).timestamp()
    os.utime(orpheline, (vieux, vieux))
    journal_ev.purger(T0)
    assert not orpheline.exists()


def test_conservation_modifiable(journal_ev):
    journal_ev.enregistrer(_image(), ZONES, T0)
    journal_ev.conservation_jours = 1
    assert journal_ev.purger(T0 + timedelta(days=1, seconds=1)) == 1


def test_image_impossible_a_ecrire_ligne_sans_chemin(tmp_path, caplog):
    (tmp_path / "alertes").write_text("un fichier à la place du dossier")
    j = JournalEvenements(tmp_path / "evenements.sqlite3", tmp_path / "alertes")
    with caplog.at_level(logging.ERROR):
        identifiant, chemin = j.enregistrer(_image(), ZONES, T0)
    assert identifiant == 1 and chemin is None
    assert "sans pièce jointe" in caplog.text


def test_base_inaccessible_identifiant_provisoire_negatif(tmp_path, caplog):
    (tmp_path / "base").mkdir()  # un dossier à la place du fichier de la base
    with caplog.at_level(logging.ERROR):
        j = JournalEvenements(tmp_path / "base", tmp_path / "alertes")
        premier, chemin = j.enregistrer(_image(), ZONES, T0)
        second, _ = j.enregistrer(_image(), ZONES, T0 + timedelta(seconds=1))
    assert (premier, second) == (-1, -2)
    assert chemin is not None and chemin.exists()  # l'alerte part avec son image


def test_identifiants_jamais_reutilises_apres_purge(journal_ev):
    journal_ev.enregistrer(_image(), ZONES, T0)
    journal_ev.purger(T0 + timedelta(days=8))
    identifiant, _ = journal_ev.enregistrer(_image(), ZONES, T0 + timedelta(days=8))
    assert identifiant == 2


def test_schema_de_la_base(journal_ev):
    with closing(sqlite3.connect(journal_ev.chemin_base)) as base:
        colonnes = [c[1] for c in base.execute("PRAGMA table_info(evenements)")]
        index = [i[1] for i in base.execute("PRAGMA index_list(evenements)")]
    assert colonnes == ["id", "horodatage", "nb_zones", "aire_max", "chemin_image", "statut_courriel", "statut_sms"]
    assert "evenements_horodatage" in index


# Journal technique (EF-18, ENF-S1)


def _ecrire_depuis_un_autre_processus(file_journal):
    import logging.handlers

    j = logging.getLogger("videosurveillance.calcul.essai")
    j.addHandler(logging.handlers.QueueHandler(file_journal))
    j.setLevel(logging.INFO)
    j.warning("plus de 40 %s de l'image a changé : modèle réinitialisé", "%")


def test_journal_technique_recoit_les_deux_processus(tmp_path):
    contexte = multiprocessing.get_context("spawn")
    file_journal = contexte.Queue()
    chemin = tmp_path / "logs" / "videosurveillance.log"
    ecouteur = configurer_journal_technique(file_journal, chemin)
    try:
        logging.getLogger("videosurveillance.orchestrateur").info("Surveillance démarrée")
        processus = contexte.Process(target=_ecrire_depuis_un_autre_processus, args=(file_journal,))
        processus.start()
        processus.join(timeout=30)
    finally:
        ecouteur.stop()
    texte = chemin.read_text(encoding="utf-8")
    assert "INFO videosurveillance.orchestrateur : Surveillance démarrée" in texte
    assert "WARNING videosurveillance.calcul.essai : plus de 40 % de l'image a changé" in texte
    premiere = texte.splitlines()[0]
    datetime.strptime(premiere[:19], "%Y-%m-%d %H:%M:%S")  # ligne datée


def test_arret_de_l_ecouteur_retire_le_gestionnaire(tmp_path):
    file_journal = multiprocessing.get_context("spawn").Queue()
    racine = logging.getLogger("videosurveillance")
    avant = list(racine.handlers)
    ecouteur = configurer_journal_technique(file_journal, tmp_path / "j.log")
    assert len(racine.handlers) == len(avant) + 1
    ecouteur.stop()
    assert racine.handlers == avant


def test_aucun_secret_dans_le_journal_apres_un_scenario(tmp_path):
    from videosurveillance.configuration import Secrets

    secrets = Secrets(mot_de_passe_camera="secret-camera-123", mot_de_passe_smtp="secret-smtp-456")
    file_journal = multiprocessing.get_context("spawn").Queue()
    chemin = tmp_path / "j.log"
    ecouteur = configurer_journal_technique(file_journal, chemin)
    try:
        j = JournalEvenements(tmp_path / "e.sqlite3", tmp_path / "alertes")
        identifiant, _ = j.enregistrer(_image(), ZONES, T0)
        j.enregistrer_envoi(ResultatEnvoi(identifiant, "courriel", False, "authentification refusée", 3))
        logging.getLogger("videosurveillance.essai").info("secrets chargés : %s", secrets)
    finally:
        ecouteur.stop()
    contenu = chemin.read_text(encoding="utf-8") + (tmp_path / "e.sqlite3").read_bytes().decode("latin-1")
    assert "secret-camera-123" not in contenu and "secret-smtp-456" not in contenu
