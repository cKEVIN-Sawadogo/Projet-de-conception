"""Cible du processus CALCUL : lit file_calcul, répond dans file_resultats.

La fonction doit rester au niveau du module et ses arguments doivent pouvoir être
sérialisés (mode spawn de Windows). pyopencl n'est importé que dans ce processus,
par choisir_moteur.
"""

from __future__ import annotations

import logging
import logging.handlers
from typing import TYPE_CHECKING

from videosurveillance.calcul.analyseur import AnalyseurImages
from videosurveillance.calcul.moteur import choisir_moteur
from videosurveillance.messages import AccuseArret, CommandeArret, MiseAJourConfig, TrameImage

if TYPE_CHECKING:
    import multiprocessing.queues

    from videosurveillance.configuration import Configuration

journal = logging.getLogger(__name__)


def boucle_calcul(
    file_entree: multiprocessing.queues.Queue,
    file_sortie: multiprocessing.queues.Queue,
    file_journal: multiprocessing.queues.Queue | None,
    configuration: Configuration,
) -> None:
    """TrameImage -> ResultatDetection ; MiseAJourConfig -> nouveaux paramètres ; CommandeArret -> AccuseArret."""
    racine = logging.getLogger("videosurveillance")
    gestionnaire = logging.handlers.QueueHandler(file_journal) if file_journal is not None else None
    if gestionnaire is not None:
        racine.addHandler(gestionnaire)
        if racine.level == logging.NOTSET or racine.level > logging.INFO:
            racine.setLevel(logging.INFO)
    try:
        moteur = choisir_moteur(configuration.preference_moteur)
        moteur.appliquer_parametres(configuration.detection)
        analyseur = AnalyseurImages(moteur, configuration.detection)
        while True:
            message = file_entree.get()
            if isinstance(message, TrameImage):
                file_sortie.put(analyseur.analyser(message))
            elif isinstance(message, MiseAJourConfig):
                try:
                    analyseur.appliquer_parametres(message.configuration.detection)
                    journal.info("paramètres de détection appliqués")
                except Exception:
                    journal.exception("nouveaux paramètres de détection non appliqués")
            elif isinstance(message, CommandeArret):
                break
            else:
                journal.warning("message inattendu dans file_calcul : %s", type(message).__name__)
        fermer = getattr(analyseur.moteur, "fermer", None)
        if callable(fermer):
            fermer()
        journal.info("processus de calcul arrêté")
        file_sortie.put(AccuseArret())
    finally:
        if gestionnaire is not None:
            racine.removeHandler(gestionnaire)
