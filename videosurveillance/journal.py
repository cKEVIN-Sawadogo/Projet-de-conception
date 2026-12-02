"""Composant Journal (document des composantes, 2.10).

Base SQLite des événements et des envois (seul écrivain : le fil Tkinter),
images annotées dans alertes/, purge selon la durée de conservation (ENF-S3) et
journal technique (EF-18) écrit par un seul QueueListener.
"""

from __future__ import annotations

import logging.handlers
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from videosurveillance.messages import ResultatEnvoi, Zone

if TYPE_CHECKING:
    import multiprocessing.queues

    import numpy as np


@dataclass(frozen=True)
class LigneJournal:
    """Ligne affichée par l'écran de contrôle."""

    identifiant: int
    horodatage: datetime
    nb_zones: int
    statut_courriel: str
    statut_sms: str


class JournalEvenements:
    def __init__(self, chemin_base: Path, dossier_images: Path, conservation_jours: int = 7) -> None:
        self.chemin_base = chemin_base
        self.dossier_images = dossier_images
        self.conservation_jours = conservation_jours

    def enregistrer(self, image: np.ndarray, zones: tuple[Zone, ...], horodatage: datetime) -> tuple[int, Path | None]:
        """Dessine les zones, écrit le JPEG et la ligne ; chemin None si l'image n'a pas pu être écrite."""
        raise NotImplementedError

    def enregistrer_envoi(self, resultat: ResultatEnvoi) -> None:
        raise NotImplementedError

    def derniers(self, n: int) -> list[LigneJournal]:
        raise NotImplementedError

    def purger(self, maintenant: datetime) -> int:
        """Retire lignes et images plus anciennes que la durée de conservation ; renvoie leur nombre."""
        raise NotImplementedError


def configurer_journal_technique(file_journal: multiprocessing.queues.Queue) -> logging.handlers.QueueListener:
    """Installe le QueueListener et le RotatingFileHandler, seul écrivain du fichier."""
    raise NotImplementedError
