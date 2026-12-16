"""Assemblage du système complet pour les tests d'intégration et l'essai d'endurance (issue #14).

Version « doublures » : vrais Orchestrateur, Acquisition sur séquence enregistrée, ServiceAlertes et Configuration ;
Calcul, Détection et Journal remplacés par les doublures. Version « reel » : tous les vrais composants, moteur CPU.
Les notificateurs sont toujours factices : aucun courriel ni SMS n'est envoyé (ENF-M1).
"""

from __future__ import annotations

import multiprocessing
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from tests import doublures
from videosurveillance.acquisition import FilAcquisition
from videosurveillance.alertes import ServiceAlertes
from videosurveillance.configuration import Configuration, Secrets
from videosurveillance.orchestrateur import Orchestrateur

SPAWN = multiprocessing.get_context("spawn")
VERSIONS = ("doublures", "reel")
TAILLE_CARRE = 80
PAS_CARRE = 60


def creer_sequence(dossier: Path, images: int = 6) -> Path:
    """Fond gris fixe de 640 x 480 et un carré clair qui se déplace : un mouvement à chaque image."""
    dossier.mkdir(parents=True, exist_ok=True)
    for numero in range(images):
        image = np.full((480, 640, 3), 90, np.uint8)
        x = 40 + numero * PAS_CARRE
        image[200 : 200 + TAILLE_CARRE, x : x + TAILLE_CARRE] = 230
        Image.fromarray(image).save(dossier / f"{numero:03d}.jpg")
    return dossier


def composants_prets() -> bool:
    """Vrai quand le Calcul, la Détection et le Journal de Christian sont livrés.

    Une signature encore différente de celle attendue (TypeError) compte comme « pas encore livré » : les tests de
    la version réelle sont alors sautés au lieu de casser la collecte.
    """
    import tempfile

    from videosurveillance import detection, journal
    from videosurveillance.calcul import moteur_cpu

    try:
        detection.DetecteurEvenements(2, 0.0, time.monotonic).reinitialiser()
        moteur_cpu.MoteurCalculCPU().reinitialiser()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as dossier:
            journal.JournalEvenements(Path(dossier) / "sonde.sqlite3", Path(dossier) / "images").derniers(1)
    except (NotImplementedError, TypeError):
        return False
    return True


class JournalSobre(doublures.FauxJournal):
    """Faux Journal qui compte les événements sans garder leurs images, pour un essai de plusieurs heures."""

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.nombre = 0

    def enregistrer(self, image, zones, horodatage):
        self.nombre += 1
        return self.nombre, self.dossier_images / f"{self.nombre}.jpg"


class DetecteurSobre(doublures.FauxDetecteur):
    """Faux Détecteur qui ne garde que le dernier résultat soumis (2 par seconde, 26 Mo en 8 h sinon)."""

    def __init__(self, *args: Any) -> None:
        super().__init__(*args)
        self.soumis = deque(maxlen=1)  # type: ignore[assignment]


@dataclass
class Systeme:
    orchestrateur: Orchestrateur
    notificateur: Any
    journal: doublures.FauxJournal | None
    """Journal factice en version doublures ; None avec le vrai Journal."""

    def lignes_journal(self) -> list[Any]:
        """Événements enregistrés : par le faux Journal, ou lus par l'écran de contrôle avec le vrai."""
        if self.journal is not None:
            return self.journal.enregistrements
        return list(self.orchestrateur.etat().journal)


def construire(
    version: str, dossier: Path, notificateurs: list[Any] | None = None, *, sobre: bool = False, **surcharges: Any
) -> Systeme:
    """Système complet sur une séquence synthétique, dans dossier (créé).

    sobre : en version doublures, le faux Journal et le faux Détecteur ne gardent rien (essai d'endurance).
    surcharges remplace n'importe quel argument nommé de l'Orchestrateur (une cible de calcul en panne, par exemple).
    """
    if version not in VERSIONS:
        raise ValueError(f"Version inconnue : {version}")
    dossier.mkdir(parents=True, exist_ok=True)
    notificateurs = notificateurs or [doublures.NotificateurFactice()]
    configuration = Configuration(
        source="fichiers",
        dossier_sequence=str(creer_sequence(dossier / "sequence")),
        destinataires_courriel=("test@exemple.ca",),
        preference_moteur="cpu",
    )
    options: dict[str, Any] = {
        "dossier_donnees": dossier,
        "contexte": SPAWN,
        "horloge": time.monotonic,
        "creer_acquisition": FilAcquisition,
        "creer_notificateurs": lambda config, secrets: list(notificateurs),
        "creer_service": lambda liste, file_retours: ServiceAlertes(liste, file_retours, pause_s=0),
    }
    journal = None
    if version == "doublures":
        fabrique_journal = JournalSobre if sobre else doublures.FauxJournal
        journal = fabrique_journal(dossier / "evenements.sqlite3", dossier / "alertes")
        options |= {
            "cible_calcul": doublures.cible_reactive,
            "creer_detecteur": DetecteurSobre if sobre else doublures.FauxDetecteur,
            "creer_journal": lambda *args: journal,
            "configurer_journal": lambda file_journal: doublures.FauxEcouteur(),
        }
    # Cadence accélérée (2 images/s, au-delà de la borne de 1 image/s que l'interface impose, EF-02) et
    # apprentissage court (tau_s x cadence = 4 images) : les tests attendent moins longtemps.
    configuration = replace(configuration, detection=replace(configuration.detection, cadence=2.0, tau_s=2.0))
    options |= surcharges
    orchestrateur = Orchestrateur(configuration, Secrets(), dossier / "config.toml", **options)
    return Systeme(orchestrateur, notificateurs[0], journal)


def attendre(orchestrateur: Orchestrateur | None, condition: Callable[[], Any], delai_s: float = 20) -> bool:
    """Appelle cycle() toutes les 100 ms, comme root.after, jusqu'à la condition ou la fin du délai."""
    fin = time.monotonic() + delai_s
    while True:
        if orchestrateur is not None:
            orchestrateur.cycle()
        if condition():
            return True
        if time.monotonic() >= fin:
            return False
        time.sleep(0.1)
