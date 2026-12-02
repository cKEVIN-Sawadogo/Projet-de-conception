"""Composant Configuration (document des composantes, 2.9).

Lit, valide et enregistre config.toml (tables [camera], [detection] et
[alertes]) ; lit les secrets à part dans .env (ENF-S1). Les valeurs par défaut
viennent de la spécification v1.2 ou sont des valeurs de conception proposées.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

Rectangle = tuple[int, int, int, int]
"""Zone exclue : x, y, largeur, hauteur en pixels de l'image de la caméra."""


@dataclass(frozen=True)
class ParametresDetection:
    """Sous-ensemble de la configuration dont le Calcul a besoin (2.6 et 2.9)."""

    cadence: float = 1.0
    mode: Literal["gaussienne", "simple"] = "gaussienne"
    seuil_fixe: int = 25
    aire_minimale: int = 500
    zones_exclues: tuple[Rectangle, ...] = ()
    resolution_traitement: tuple[int, int] = (320, 240)
    tau_s: float = 20.0


@dataclass(frozen=True)
class Configuration:
    """Configuration complète, sans aucun secret."""

    # [camera]
    source: Literal["http", "fichiers"] = "http"
    dossier_sequence: str = "sequences/demo"
    adresse_camera: str = ""
    nom_camera: str = "Camera du laboratoire"
    # [detection]
    detection: ParametresDetection = field(default_factory=ParametresDetection)
    n_images: int = 2
    preference_moteur: Literal["gpu", "cpu"] = "gpu"
    # [alertes]
    destinataires_courriel: tuple[str, ...] = ()
    destinataires_sms: tuple[str, ...] = ()
    sms_actif: bool = False
    refroidissement_s: float = 60.0
    conservation_jours: int = 7


@dataclass(frozen=True)
class ErreurChamp:
    """Erreur de validation : champ fautif et message affiché à l'opérateur."""

    champ: str
    message: str


@dataclass(frozen=True)
class Secrets:
    """Identifiants lus dans .env ; exclus de repr pour ne jamais apparaître dans un journal."""

    utilisateur_camera: str = field(default="", repr=False)
    mot_de_passe_camera: str = field(default="", repr=False)
    utilisateur_smtp: str = field(default="", repr=False)
    mot_de_passe_smtp: str = field(default="", repr=False)
    twilio_sid: str = field(default="", repr=False)
    twilio_jeton: str = field(default="", repr=False)
    twilio_numero: str = field(default="", repr=False)


def charger_configuration(chemin: Path) -> Configuration:
    """Lit config.toml (tomllib) ; valeurs par défaut si le fichier est absent."""
    raise NotImplementedError


def valider(donnees: dict[str, Any]) -> list[ErreurChamp]:
    """Vérifie champ par champ et renvoie toutes les erreurs à la fois (EF-13)."""
    raise NotImplementedError


def enregistrer_configuration(configuration: Configuration, chemin: Path) -> None:
    """Écrit config.toml (tomli-w) dans un fichier temporaire, puis os.replace."""
    raise NotImplementedError


def charger_secrets(chemin_env: Path) -> Secrets:
    """Lit .env ; les champs manquants restent vides."""
    raise NotImplementedError
