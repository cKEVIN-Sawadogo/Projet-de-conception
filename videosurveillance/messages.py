"""Messages échangés entre les composants (document des composantes, 2.2.1).

Tous les messages sont des dataclasses figées. Le tableau numpy d'une
TrameImage reste modifiable : par convention, une image n'est jamais modifiée
après son envoi.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    import numpy as np

    from videosurveillance.configuration import Configuration

EtatCamera = Literal["en_ligne", "hors_ligne", "figee"]
Canal = Literal["courriel", "SMS"]

IDENTIFIANT_TEST = 0
"""identifiant_evenement d'un envoi de test : jamais écrit dans la base."""


@dataclass(frozen=True)
class Zone:
    """Rectangle englobant d'une zone en mouvement, en pixels de l'image de la caméra."""

    x: int
    y: int
    largeur: int
    hauteur: int
    aire: int


@dataclass(frozen=True)
class TrameImage:
    """Instantané décodé en couleur : tableau uint8 hauteur x largeur x 3."""

    numero: int
    horodatage: datetime
    image: np.ndarray = field(repr=False)


@dataclass(frozen=True)
class EtatAcquisition:
    """État de la caméra publié par le fil d'acquisition (EF-16)."""

    etat: EtatCamera


@dataclass(frozen=True)
class ResultatDetection:
    """Résultat du Calcul : un par TrameImage reçue, sans zone si le traitement a échoué."""

    numero: int
    zones: tuple[Zone, ...]
    fraction_changee: float
    modele_reinitialise: bool
    moteur: str
    duree_ms: float


@dataclass(frozen=True)
class DecisionEvenement:
    """Réponse de DetecteurEvenements.soumettre."""

    confirme: bool
    envoyer: bool


@dataclass(frozen=True)
class Evenement:
    """Événement confirmé à envoyer ; chemin_image vaut None si l'image n'a pas pu être écrite."""

    identifiant: int
    horodatage: datetime
    zones: tuple[Zone, ...]
    chemin_image: Path | None


@dataclass(frozen=True)
class ResultatEnvoi:
    """Résultat d'un envoi par canal (au plus 3 essais) ; identifiant 0 pour un test."""

    identifiant_evenement: int
    canal: Canal
    succes: bool
    raison: str
    essais: int


@dataclass(frozen=True)
class MiseAJourConfig:
    """Configuration complète et validée, appliquée par le Calcul entre deux images."""

    configuration: Configuration


@dataclass(frozen=True)
class CommandeArret:
    """Sentinelle qui demande l'arrêt du processus CALCUL."""


@dataclass(frozen=True)
class AccuseArret:
    """Accusé de l'arrêt du processus CALCUL."""
