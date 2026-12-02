"""Composant Acquisition (document des composantes, 2.5).

Sources d'images interchangeables (patron Variation protégée) et fil
d'acquisition qui applique la cadence, les 3 échecs avant l'état hors ligne, le
délai croissant d'au plus 30 s et la détection d'image figée.
"""

from __future__ import annotations

import queue
import threading
from pathlib import Path
from typing import Protocol

from videosurveillance.configuration import Secrets
from videosurveillance.messages import TrameImage

DELAI_CONNEXION_S = 2.0
DELAI_LECTURE_S = 5.0
ECHECS_AVANT_HORS_LIGNE = 3
DELAI_REPRISE_MAX_S = 30.0


class SourceImages(Protocol):
    """Source d'instantanés JPEG décodés."""

    def lire(self) -> TrameImage: ...

    def fermer(self) -> None: ...


class SourceImagesHTTP:
    """Instantané par HTTP GET (caméra du laboratoire ou caméra Axis)."""

    def __init__(self, adresse: str, secrets: Secrets) -> None:
        self.adresse = adresse
        self._secrets = secrets

    def lire(self) -> TrameImage:
        raise NotImplementedError

    def fermer(self) -> None:
        raise NotImplementedError


class SourceImagesFichiers:
    """Relecture d'une séquence d'images enregistrées (développement, tests, démonstration)."""

    def __init__(self, dossier: Path) -> None:
        self.dossier = dossier

    def lire(self) -> TrameImage:
        raise NotImplementedError

    def fermer(self) -> None:
        raise NotImplementedError


class FilAcquisition(threading.Thread):
    """Fil qui lit la source à la cadence configurée et dépose dans file_trames."""

    def __init__(self, source: SourceImages, cadence: float, file_trames: queue.Queue) -> None:
        super().__init__(name="acquisition", daemon=True)
        self.source = source
        self.cadence = cadence
        self.file_trames = file_trames
        self.arret = threading.Event()

    def run(self) -> None:
        raise NotImplementedError
