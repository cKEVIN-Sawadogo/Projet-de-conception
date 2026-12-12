"""Tests de l'Orchestrateur, sans caméra, sans GPU et sans réseau (doublures dans tests/doublures.py)."""

from __future__ import annotations

import logging
import multiprocessing
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from tests import doublures
from tests.doublures import banc
from videosurveillance.acquisition import SourceImagesFichiers, SourceImagesHTTP
from videosurveillance.alertes import NotificateurCourriel, NotificateurSMS
from videosurveillance.configuration import Configuration, Secrets, depuis_dict, vers_dict
from videosurveillance.messages import EtatAcquisition, ResultatDetection, TrameImage
from videosurveillance.orchestrateur import EtatSysteme, creer_notificateurs, creer_source

SECRETS = Secrets(utilisateur_camera="camera-secret", mot_de_passe_smtp="smtp-secret")


@pytest.fixture(autouse=True)
def _vider_recus():
    doublures.RECUS.clear()
    yield
    while doublures.BANCS:
        doublures.BANCS.pop().orchestrateur.fermer()


# Préparatifs


def test_vers_dict_public():
    configuration = Configuration(nom_camera="Hall", destinataires_courriel=("a@b.ca",))
    assert depuis_dict(vers_dict(configuration)) == configuration


def test_creer_source_http():
    source = creer_source(Configuration(source="http", adresse_camera="http://camera/image.jpg"), SECRETS)
    assert isinstance(source, SourceImagesHTTP)
    assert source.adresse == "http://camera/image.jpg"


def test_creer_source_fichiers(tmp_path):
    source = creer_source(Configuration(source="fichiers", dossier_sequence=str(tmp_path)), SECRETS)
    assert isinstance(source, SourceImagesFichiers)
    assert source.dossier == Path(tmp_path)


def test_creer_notificateurs_sans_sms():
    notificateurs = creer_notificateurs(Configuration(destinataires_courriel=("a@b.ca",)), SECRETS)
    assert len(notificateurs) == 1
    assert isinstance(notificateurs[0], NotificateurCourriel)


def test_creer_notificateurs_avec_sms():
    configuration = Configuration(sms_actif=True, destinataires_sms=("+15145550001",))
    notificateurs = creer_notificateurs(configuration, SECRETS)
    assert [n.canal for n in notificateurs] == ["courriel", "SMS"]
    assert isinstance(notificateurs[1], NotificateurSMS)


def test_etat_systeme_sans_secret():
    texte = repr(EtatSysteme(active=True, configuration=Configuration()))
    assert "camera-secret" not in texte and "smtp-secret" not in texte
    assert EtatSysteme().envois == ()


def test_construction_ne_lance_rien(tmp_path):
    def interdit(*args):
        raise AssertionError("fabrique appelée à la construction")

    b = banc(tmp_path, creer_detecteur=interdit, creer_journal=interdit, configurer_journal=interdit)
    assert b.orchestrateur.etat().active is False
    assert b.contexte.processus == []


# Démarrage, trames et arrêt

SPAWN = multiprocessing.get_context("spawn")


def trame(numero, valeur=128):
    image = np.full((48, 64, 3), valeur, np.uint8)
    return TrameImage(numero, datetime(2026, 12, 1, 14, 32, numero % 60), image)


def deposer(b, *messages):
    for message in messages:
        b.orchestrateur._file_trames.put_nowait(message)


def cycler_jusqua(b, condition, delai_s=5.0):
    """Appelle cycle() comme le ferait root.after, jusqu'à ce que la condition soit vraie."""
    fin = time.monotonic() + delai_s
    while time.monotonic() < fin:
        b.orchestrateur.cycle()
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("condition jamais atteinte")


def trames_envoyees(b):
    return [m for m in b.orchestrateur._file_calcul.deposes if isinstance(m, TrameImage)]


def test_demarrer_lance_tout(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    assert b.contexte.processus[0].is_alive()
    assert b.fil.is_alive()
    assert b.orchestrateur.etat().active
    assert len(b.ecouteurs) == 1


def test_double_demarrage(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    b.orchestrateur.demarrer()
    assert len(b.contexte.processus) == 1
    assert len(b.ecouteurs) == 1


def test_trame_envoyee_puis_resultat(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    deposer(b, trame(1))
    cycler_jusqua(b, lambda: b.orchestrateur.etat().zones)
    etat = b.orchestrateur.etat()
    assert etat.zones == (doublures.ZONE,)
    assert etat.moteur == "FAUX"
    assert etat.derniere_trame.numero == 1


def test_une_seule_trame_en_attente(tmp_path):
    b = banc(tmp_path, cible_calcul=doublures.cible_muette)
    b.orchestrateur.demarrer()
    deposer(b, trame(1))
    b.orchestrateur.cycle()
    deposer(b, trame(2), trame(3))
    b.orchestrateur.cycle()
    assert [t.numero for t in trames_envoyees(b)] == [1]
    assert b.orchestrateur.etat().derniere_trame.numero == 3


def test_trame_perdue_apres_2_s(tmp_path, caplog):
    b = banc(tmp_path, cible_calcul=doublures.cible_muette)
    b.orchestrateur.demarrer()
    deposer(b, trame(1))
    b.orchestrateur.cycle()
    deposer(b, trame(2))
    b.orchestrateur.cycle()
    b.horloge.t += 2.1
    b.orchestrateur.cycle()
    assert "perdue" in caplog.text
    assert [t.numero for t in trames_envoyees(b)] == [1, 2]


def test_resultat_tardif_ignore(tmp_path):
    b = banc(tmp_path, cible_calcul=doublures.cible_muette)
    b.orchestrateur.demarrer()
    deposer(b, trame(1))
    b.orchestrateur.cycle()
    resultats = b.orchestrateur._file_resultats
    resultats.put(ResultatDetection(99, (doublures.ZONE,), 0.1, False, "FAUX", 1.0))
    b.orchestrateur.cycle()
    assert b.orchestrateur.etat().zones == ()
    resultats.put(ResultatDetection(1, (doublures.ZONE,), 0.1, False, "FAUX", 1.0))
    b.orchestrateur.cycle()
    assert b.orchestrateur.etat().zones == (doublures.ZONE,)


def test_etat_camera(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    deposer(b, EtatAcquisition("hors_ligne"))
    b.orchestrateur.cycle()
    etat = b.orchestrateur.etat()
    assert etat.etat_camera == "hors_ligne"
    assert etat.active


def test_arreter_puis_cycle_termine(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    processus = b.contexte.processus[0]
    b.orchestrateur.arreter()
    assert not b.orchestrateur.etat().active
    assert b.fil.arret.is_set()
    cycler_jusqua(b, lambda: not b.orchestrateur.arret_en_cours)
    assert not processus.is_alive()
    assert not processus.termine


def test_demarrer_pendant_arret(tmp_path):
    b = banc(tmp_path, cible_calcul=doublures.cible_muette)
    b.orchestrateur.demarrer()
    b.orchestrateur.arreter()
    b.orchestrateur.demarrer()
    assert "Arrêt en cours" in b.orchestrateur.etat().message
    assert len(b.contexte.processus) == 1


def test_terminate_apres_5_s(tmp_path):
    b = banc(tmp_path, cible_calcul=doublures.cible_muette)
    b.orchestrateur.demarrer()
    b.orchestrateur.arreter()
    b.orchestrateur.cycle()
    assert b.orchestrateur.arret_en_cours
    b.horloge.t += 5.1
    b.orchestrateur.cycle()
    assert b.contexte.processus[0].termine
    assert not b.orchestrateur.arret_en_cours


def test_processus_mort(tmp_path):
    b = banc(tmp_path, cible_calcul=doublures.cible_morte)
    b.orchestrateur.demarrer()
    cycler_jusqua(b, lambda: not b.orchestrateur.etat().active)
    assert "processus de calcul" in b.orchestrateur.etat().message
    assert b.fil.arret.is_set()


def test_fabrique_non_realisee(tmp_path):
    def non_realise(*args):
        raise NotImplementedError

    b = banc(tmp_path, creer_detecteur=non_realise)
    b.orchestrateur.demarrer()
    assert not b.orchestrateur.etat().active
    assert "Démarrage impossible" in b.orchestrateur.etat().message
    assert all(not p.is_alive() for p in b.contexte.processus)


def test_spawn_demarrer_arreter(tmp_path):
    b = banc(tmp_path, contexte=SPAWN, horloge=time.monotonic)
    b.orchestrateur.demarrer()
    processus = b.orchestrateur._processus
    b.orchestrateur.arreter()
    cycler_jusqua(b, lambda: not b.orchestrateur.arret_en_cours, delai_s=20)
    processus.join(5)
    assert processus.exitcode == 0


def test_spawn_terminate(tmp_path):
    b = banc(tmp_path, contexte=SPAWN, cible_calcul=doublures.cible_muette)
    b.orchestrateur.demarrer()
    processus = b.orchestrateur._processus
    b.orchestrateur.arreter()
    b.orchestrateur.cycle()
    b.horloge.t += 5.1
    b.orchestrateur.cycle()
    processus.join(5)
    assert not processus.is_alive()


def test_spawn_demarrer_rapide(tmp_path):
    b = banc(tmp_path, contexte=SPAWN, cible_calcul=doublures.cible_muette)
    debut = time.perf_counter()
    b.orchestrateur.demarrer()
    duree = time.perf_counter() - debut
    processus = b.orchestrateur._processus
    processus.terminate()
    processus.join(5)
    assert duree < 0.5


# CU4, retours d'envoi, purge et état


def traiter(b, *valeurs):
    """Fait passer une image par valeur dans tout le CU4, une à la fois."""
    for numero, valeur in enumerate(valeurs, start=len(trames_envoyees(b)) + 1):
        deposer(b, trame(numero, valeur))
        cycler_jusqua(b, lambda: b.orchestrateur._trame_en_attente is None and b.orchestrateur._trame_prete is None)


def evenements_recus(b, nombre):
    cycler_jusqua(b, lambda: len(b.notificateur.evenements) >= nombre)
    return [evenement for _, evenement in b.notificateur.evenements]


def test_cu4_nominal(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    traiter(b, 128)
    deuxieme = trame(2)
    deposer(b, deuxieme)
    [evenement] = evenements_recus(b, 1)
    image, zones, horodatage = b.journal.enregistrements[0]
    assert image is deuxieme.image and zones == (doublures.ZONE,) and horodatage == deuxieme.horodatage
    assert evenement.identifiant == 1
    assert evenement.horodatage == deuxieme.horodatage
    assert evenement.zones == (doublures.ZONE,)
    assert evenement.chemin_image == tmp_path / "alertes" / "1.jpg"


def test_cu4_2a_reinitialisation(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    traiter(b, 255)
    assert b.detecteur.reinitialisations == 1
    assert b.detecteur.soumis == []
    assert b.journal.enregistrements == []


def test_cu4_3a_une_seule_image(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    traiter(b, 128, 0, 128)
    assert len(b.detecteur.soumis) == 3
    assert b.journal.enregistrements == []


def test_cu4_5a_refroidissement(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    b = banc(tmp_path, Configuration(refroidissement_s=60.0))
    b.orchestrateur.demarrer()
    traiter(b, 128, 128, 128, 128)
    assert len(b.journal.enregistrements) == 1
    assert "refroidissement" in caplog.text


def test_cu4_5b_echec_envoi(tmp_path):
    b = banc(tmp_path)
    b.notificateur.echec = RuntimeError("serveur muet")
    b.orchestrateur.demarrer()
    traiter(b, 128, 128)
    cycler_jusqua(b, lambda: b.journal.envois)
    [resultat] = b.journal.envois
    assert not resultat.succes and resultat.essais == 3
    assert b.orchestrateur.etat().message == "Échec de l'envoi par courriel : serveur muet"


def test_image_non_enregistree(tmp_path):
    b = banc(tmp_path)
    b.journal.chemin_absent = True
    b.orchestrateur.demarrer()
    traiter(b, 128, 128)
    [evenement] = evenements_recus(b, 1)
    assert evenement.chemin_image is None


def test_journal_leve(tmp_path, caplog):
    b = banc(tmp_path, Configuration(refroidissement_s=0.0))
    b.journal.erreur = OSError("disque plein")
    b.orchestrateur.demarrer()
    traiter(b, 128, 128, 128, 128)
    evenements = evenements_recus(b, 2)
    assert [e.identifiant for e in evenements] == [-1, -2]
    assert all(e.chemin_image is None for e in evenements)
    assert "disque plein" in caplog.text


def test_resultat_provisoire_ou_test_sans_base(tmp_path):
    from videosurveillance.messages import ResultatEnvoi

    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    b.orchestrateur._file_retours.put(ResultatEnvoi(0, "courriel", True, "", 1))
    b.orchestrateur._file_retours.put(ResultatEnvoi(-1, "courriel", True, "", 1))
    b.orchestrateur.cycle()
    assert b.journal.envois == []
    assert [r.identifiant_evenement for r in b.orchestrateur.etat().envois] == [0, -1]


def test_envois_recents_bornes(tmp_path):
    from videosurveillance.messages import ResultatEnvoi

    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    for identifiant in range(1, 13):
        b.orchestrateur._file_retours.put(ResultatEnvoi(identifiant, "courriel", True, "", 1))
    b.orchestrateur.cycle()
    assert len(b.journal.envois) == 12
    assert [r.identifiant_evenement for r in b.orchestrateur.etat().envois] == list(range(3, 13))


def test_purge_horaire(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    assert len(b.journal.purges) == 1
    b.horloge.t = 3599
    b.orchestrateur.cycle()
    assert len(b.journal.purges) == 1
    b.horloge.t = 3600
    b.orchestrateur.cycle()
    assert len(b.journal.purges) == 2


def test_lignes_journal_en_cache(tmp_path):
    from videosurveillance.messages import ResultatEnvoi

    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    lectures = b.journal.appels_derniers
    for _ in range(10):
        b.orchestrateur.cycle()
        b.orchestrateur.etat()
    assert b.journal.appels_derniers == lectures
    b.orchestrateur._file_retours.put(ResultatEnvoi(1, "courriel", True, "", 1))
    b.orchestrateur.cycle()
    assert b.journal.appels_derniers == lectures + 1


def test_derniers_en_panne(tmp_path):
    b = banc(tmp_path)
    b.journal.erreur_derniers = RuntimeError("base verrouillée")
    b.orchestrateur.demarrer()
    etat = b.orchestrateur.etat()
    assert etat.active
    assert "base verrouillée" in etat.message


def test_exception_dans_cycle(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    b.detecteur.erreur = RuntimeError("compteur abîmé")
    traiter(b, 128)
    assert "compteur abîmé" in b.orchestrateur.etat().message
    traiter(b, 128)
    assert len(b.detecteur.soumis) == 1


def test_retours_lus_surveillance_arretee(tmp_path):
    from videosurveillance.messages import ResultatEnvoi

    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    b.orchestrateur.arreter()
    cycler_jusqua(b, lambda: not b.orchestrateur.arret_en_cours)
    b.orchestrateur._file_retours.put(ResultatEnvoi(3, "courriel", True, "", 1))
    b.orchestrateur.cycle()
    assert len(b.journal.envois) == 1


# Configuration, test d'alerte et fermeture


def donnees(**surcharges):
    """Dictionnaire de l'écran de configuration ; surcharges au format table__cle=valeur."""
    valeurs = vers_dict(Configuration(destinataires_courriel=("a@b.ca",)))
    for cle, valeur in surcharges.items():
        table, champ = cle.split("__")
        valeurs[table][champ] = valeur
    return valeurs


def test_configuration_valide_inactive(tmp_path):
    from videosurveillance.configuration import charger_configuration

    b = banc(tmp_path)
    assert b.orchestrateur.appliquer_configuration(donnees(camera__nom_camera="Hall")) == []
    relue = charger_configuration(tmp_path / "config.toml")
    assert relue.nom_camera == "Hall"
    assert b.orchestrateur.etat().configuration == relue
    assert b.contexte.processus == []


def test_configuration_valide_active(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    nouvelles = donnees(
        camera__cadence=2.0, detection__n_images=3, alertes__refroidissement_s=120.0, alertes__conservation_jours=14
    )
    assert b.orchestrateur.appliquer_configuration(nouvelles) == []
    cycler_jusqua(b, lambda: doublures.RECUS)
    assert doublures.RECUS[0].configuration.n_images == 3
    assert b.detecteur.parametres == [(3, 120.0)]
    assert b.fil.cadence == 2.0
    assert b.journal.conservation_jours == 14


def test_configuration_invalide(tmp_path):
    b = banc(tmp_path)
    avant = b.orchestrateur.configuration
    erreurs = b.orchestrateur.appliquer_configuration(donnees(camera__cadence=5))
    assert [e.champ for e in erreurs] == ["camera.cadence"]
    assert not (tmp_path / "config.toml").exists()
    assert b.orchestrateur.configuration is avant


def test_configuration_fichier_impossible(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.chemin_configuration = tmp_path / "absent" / "config.toml"
    avant = b.orchestrateur.configuration
    erreurs = b.orchestrateur.appliquer_configuration(donnees())
    assert [e.champ for e in erreurs] == ["fichier"]
    assert b.orchestrateur.configuration is avant


def test_configuration_source_au_prochain_demarrage(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    b.orchestrateur.appliquer_configuration(donnees(camera__adresse_camera="http://autre/image.jpg"))
    assert "prochain démarrage" in b.orchestrateur.etat().message


def test_configuration_notificateurs_remplaces_a_l_arret(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.tester_alerte()
    b.orchestrateur.appliquer_configuration(donnees(alertes__destinataires_courriel=["nouveau@b.ca"]))
    assert len(b.appels_notificateurs) == 2
    assert b.appels_notificateurs[-1].destinataires_courriel == ("nouveau@b.ca",)


def test_configuration_pendant_arret(tmp_path):
    from videosurveillance.messages import MiseAJourConfig

    b = banc(tmp_path, cible_calcul=doublures.cible_muette)
    b.orchestrateur.demarrer()
    file_calcul = b.orchestrateur._file_calcul
    b.orchestrateur.arreter()
    assert b.orchestrateur.appliquer_configuration(donnees(detection__n_images=4)) == []
    assert not any(isinstance(m, MiseAJourConfig) for m in file_calcul.deposes)
    assert b.detecteur.parametres == []
    assert b.orchestrateur.configuration.n_images == 4


def test_tester_alerte_a_l_arret(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.tester_alerte()
    cycler_jusqua(b, lambda: b.orchestrateur.etat().envois)
    [resultat] = b.orchestrateur.etat().envois
    assert resultat.identifiant_evenement == 0 and resultat.succes
    assert len(b.notificateur.tests) == 1
    assert b.orchestrateur.etat().message == "Test d'alerte par courriel : envoyé."


def test_fermer(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    processus = b.contexte.processus[0]
    service = b.orchestrateur._service_alertes
    b.orchestrateur.fermer()
    assert not processus.is_alive()
    assert not service.is_alive()
    assert b.ecouteurs[0].arrete
    b.orchestrateur.fermer()


def test_fermer_ecouteur_sans_stop(tmp_path):
    b = banc(tmp_path, configurer_journal=lambda file_journal: object())
    b.orchestrateur.demarrer()
    b.orchestrateur.fermer()


def test_fermer_termine_processus_muet(tmp_path):
    b = banc(tmp_path, contexte=SPAWN, cible_calcul=doublures.cible_muette)
    b.orchestrateur.demarrer()
    processus = b.orchestrateur._processus
    b.orchestrateur.fermer()
    processus.join(5)
    assert not processus.is_alive()


# Bout en bout et ENF-P4


class SourceChronometree:
    """Enveloppe une source réelle et note l'heure de lecture de chaque trame, par horodatage."""

    def __init__(self, source):
        self.source = source
        self.lues: dict = {}

    def lire(self):
        trame_lue = self.source.lire()
        self.lues[trame_lue.horodatage] = time.monotonic()
        return trame_lue

    def fermer(self):
        self.source.fermer()


def _sequence(dossier):
    """Fond fixe pendant l'apprentissage, puis un objet qui traverse la scène (une vraie scène, pas EF-08)."""
    from PIL import Image

    dossier.mkdir()
    alea = np.random.default_rng(311)
    for i in range(20):
        image = np.clip(100 + alea.normal(0, 2, (480, 640)), 0, 255)
        if i >= 12:
            x = 100 + 40 * (i - 12)
            image[200:280, x : x + 60] = 180
        gris = image.astype(np.uint8)
        Image.fromarray(np.repeat(gris[:, :, None], 3, axis=2)).save(dossier / f"{i:03d}.jpg")
    return dossier


def composants_prets():
    from videosurveillance.calcul.moteur_cpu import MoteurCalculCPU
    from videosurveillance.detection import DetecteurEvenements

    try:
        DetecteurEvenements(2, 0.0, time.monotonic).reinitialiser()
        MoteurCalculCPU().reinitialiser()
    except NotImplementedError:
        return False
    return True


def _configuration_sequence(tmp_path, **autres):
    dossier = _sequence(tmp_path / "sequence")
    valeurs = vers_dict(Configuration(source="fichiers", dossier_sequence=str(dossier), **autres))
    valeurs["camera"]["cadence"] = 2.0
    valeurs["detection"]["tau_s"] = 5.0  # apprentissage de 10 images au lieu de 40
    return depuis_dict(valeurs)


def _chronometrer(creer_source):
    sources = []

    def creer(configuration, secrets):
        sources.append(SourceChronometree(creer_source(configuration, secrets)))
        return sources[-1]

    return creer, sources


def _attendre_alerte(b, sources):
    """Cycle toutes les 100 ms comme root.after, jusqu'à la première alerte ; vérifie ENF-P3."""
    b.orchestrateur.demarrer()
    try:
        fin = time.monotonic() + 30
        while not b.notificateur.evenements and time.monotonic() < fin:
            b.orchestrateur.cycle()
            time.sleep(0.1)
    finally:
        b.orchestrateur.fermer()
    assert b.notificateur.evenements, f"aucune alerte reçue ({b.orchestrateur.etat().message})"
    recue, evenement = b.notificateur.evenements[0]
    assert recue - sources[0].lues[evenement.horodatage] < 5.0


def test_bout_en_bout_doublures(tmp_path):
    from videosurveillance.acquisition import FilAcquisition

    creer, sources = _chronometrer(creer_source)
    b = banc(
        tmp_path,
        _configuration_sequence(tmp_path),
        contexte=SPAWN,
        horloge=time.monotonic,
        creer_source=creer,
        creer_acquisition=FilAcquisition,
    )
    _attendre_alerte(b, sources)


@pytest.mark.skipif(not composants_prets(), reason="composants de Christian pas encore livrés")
def test_bout_en_bout_reel_cpu(tmp_path):
    from videosurveillance.orchestrateur import Orchestrateur

    creer, sources = _chronometrer(creer_source)
    notificateur = doublures.NotificateurFactice()
    orchestrateur = Orchestrateur(
        _configuration_sequence(tmp_path, preference_moteur="cpu"),
        Secrets(),
        tmp_path / "config.toml",
        dossier_donnees=tmp_path,
        creer_source=creer,
        creer_notificateurs=lambda configuration, secrets: [notificateur],
    )
    b = doublures.Banc(orchestrateur, SPAWN, doublures.Horloge(), None, notificateur)  # type: ignore[arg-type]
    _attendre_alerte(b, sources)


def test_operations_rapides(tmp_path):
    b = banc(tmp_path, contexte=SPAWN, cible_calcul=doublures.cible_muette, horloge=time.monotonic)
    b.notificateur.lenteur_s = 3.0
    orchestrateur = b.orchestrateur
    operations = [
        orchestrateur.demarrer,
        orchestrateur.cycle,
        orchestrateur.tester_alerte,
        lambda: orchestrateur.appliquer_configuration(donnees(detection__n_images=3)),
        orchestrateur.cycle,
        orchestrateur.arreter,
        orchestrateur.cycle,
        orchestrateur.etat,
    ]
    try:
        for operation in operations:
            debut = time.perf_counter()
            operation()
            assert time.perf_counter() - debut < 0.5, operation
    finally:
        orchestrateur.fermer()


# Corrections de la relecture finale


def test_resultat_tardif_apres_perte(tmp_path):
    b = banc(tmp_path, cible_calcul=doublures.cible_muette)
    b.orchestrateur.demarrer()
    deposer(b, trame(1))
    b.orchestrateur.cycle()
    b.horloge.t += 2.1
    deposer(b, trame(2))
    b.orchestrateur.cycle()
    assert [t.numero for t in trames_envoyees(b)] == [1, 2]
    resultats = b.orchestrateur._file_resultats
    resultats.put(ResultatDetection(1, (doublures.ZONE,), 0.1, False, "FAUX", 1.0))
    b.orchestrateur.cycle()
    assert b.orchestrateur.etat().zones == ()
    resultats.put(ResultatDetection(2, (doublures.ZONE,), 0.1, False, "FAUX", 1.0))
    b.orchestrateur.cycle()
    assert b.orchestrateur.etat().zones == (doublures.ZONE,)


def test_au_plus_deux_trames_chez_le_calcul(tmp_path):
    b = banc(tmp_path, cible_calcul=doublures.cible_muette)
    b.orchestrateur.demarrer()
    for numero in (1, 2, 3):
        deposer(b, trame(numero))
        b.orchestrateur.cycle()
        b.horloge.t += 2.1
        b.orchestrateur.cycle()
    assert [t.numero for t in trames_envoyees(b)] == [1, 2]
    b.orchestrateur._file_resultats.put(ResultatDetection(1, (), 0.0, False, "FAUX", 1.0))
    b.orchestrateur.cycle()
    assert [t.numero for t in trames_envoyees(b)] == [1, 2, 3]
    b.horloge.t += 2.1
    b.orchestrateur.cycle()
    assert "ne suit pas" in b.orchestrateur.etat().message


def test_fermer_pendant_arret(tmp_path):
    b = banc(tmp_path, contexte=SPAWN, cible_calcul=doublures.cible_muette)
    b.orchestrateur.demarrer()
    processus = b.orchestrateur._processus
    b.orchestrateur.arreter()
    b.orchestrateur.fermer()
    processus.join(5)
    assert not processus.is_alive()
    assert not b.orchestrateur.arret_en_cours


SCRIPT_SORTIE = """
import sys, time
from datetime import datetime
from pathlib import Path
sys.path.insert(0, {racine!r})
import multiprocessing
import numpy as np
from tests import doublures
from videosurveillance.messages import TrameImage

if __name__ == "__main__":
    b = doublures.banc(Path({dossier!r}), contexte=multiprocessing.get_context("spawn"),
                       cible_calcul=doublures.cible_sourde, horloge=time.monotonic)
    b.orchestrateur.demarrer()
    b.orchestrateur._file_trames.put(TrameImage(1, datetime.now(), np.zeros((480, 640, 3), np.uint8)))
    b.orchestrateur.cycle()
    time.sleep(0.5)
    b.orchestrateur.fermer()
"""


def test_interpreteur_sort_apres_fermer(tmp_path):
    import subprocess
    import sys

    script = tmp_path / "sortie.py"
    racine = str(Path(__file__).resolve().parent.parent)
    script.write_text(SCRIPT_SORTIE.format(racine=racine, dossier=str(tmp_path)), encoding="utf-8")
    try:
        sortie = subprocess.run([sys.executable, str(script)], cwd=racine, timeout=30, capture_output=True)
    except subprocess.TimeoutExpired:
        pytest.fail("l'interpréteur ne s'est pas terminé après fermer()")
    assert sortie.returncode == 0, sortie.stderr


# Changements d'état de la caméra (issue #11)


class Heures:
    """Donne 14:00:00, 14:00:01, ... à chaque appel."""

    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        return datetime(2026, 12, 1, 14, 0, 0) + timedelta(seconds=self.n - 1)


def test_changement_camera_enregistre(tmp_path):
    b = banc(tmp_path, maintenant=Heures())
    b.orchestrateur.demarrer()
    deposer(b, EtatAcquisition("en_ligne"), EtatAcquisition("en_ligne"))
    b.orchestrateur.cycle()
    deposer(b, EtatAcquisition("hors_ligne"))
    b.orchestrateur.cycle()
    changements = b.orchestrateur.etat().changements_camera
    assert [c.etat for c in changements] == ["en_ligne", "hors_ligne"]
    assert [c.horodatage.second for c in changements] == [0, 1]


def test_changements_camera_bornes(tmp_path):
    b = banc(tmp_path, maintenant=Heures())
    b.orchestrateur.demarrer()
    for n in range(25):
        deposer(b, EtatAcquisition("hors_ligne" if n % 2 else "en_ligne"))
        b.orchestrateur.cycle()
    changements = b.orchestrateur.etat().changements_camera
    assert len(changements) == 20
    assert changements[-1].horodatage.second == 24


def test_changements_camera_gardes_apres_arret(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    deposer(b, EtatAcquisition("figee"))
    b.orchestrateur.cycle()
    b.orchestrateur.arreter()
    cycler_jusqua(b, lambda: not b.orchestrateur.arret_en_cours)
    assert [c.etat for c in b.orchestrateur.etat().changements_camera] == ["figee"]


def test_arret_en_cours_dans_etat(tmp_path):
    b = banc(tmp_path, cible_calcul=doublures.cible_muette)
    b.orchestrateur.demarrer()
    assert not b.orchestrateur.etat().arret_en_cours
    b.orchestrateur.arreter()
    assert b.orchestrateur.etat().arret_en_cours


def test_changement_camera_efface_le_message(tmp_path):
    b = banc(tmp_path)
    b.orchestrateur.demarrer()
    deposer(b, EtatAcquisition("en_ligne"))
    b.orchestrateur.cycle()
    b.orchestrateur.appliquer_configuration(donnees())
    assert b.orchestrateur.etat().message == "Configuration enregistrée."
    deposer(b, EtatAcquisition("en_ligne"))
    b.orchestrateur.cycle()
    assert b.orchestrateur.etat().message == "Configuration enregistrée."
    deposer(b, EtatAcquisition("hors_ligne"))
    b.orchestrateur.cycle()
    assert b.orchestrateur.etat().message == ""
