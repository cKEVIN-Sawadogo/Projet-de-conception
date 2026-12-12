"""Composant Journal (document des composantes, 2.10).

Base SQLite des événements et des envois (seul écrivain : le fil Tkinter),
images annotées dans alertes/, purge selon la durée de conservation (ENF-S3) et
journal technique (EF-18) écrit par un seul QueueListener.
"""

from __future__ import annotations

import logging
import logging.handlers
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image, ImageDraw

from videosurveillance.messages import ResultatEnvoi, Zone

if TYPE_CHECKING:
    import multiprocessing.queues

    import numpy as np

journal = logging.getLogger(__name__)

CHEMIN_JOURNAL_TECHNIQUE = Path("logs") / "videosurveillance.log"
TAILLE_JOURNAL_OCTETS = 1_000_000
SAUVEGARDES_JOURNAL = 5
FORMAT_JOURNAL = "%(asctime)s %(levelname)s %(name)s : %(message)s"
FORMAT_DATE = "%Y-%m-%d %H:%M:%S"

STATUT_EN_COURS = "en cours"
STATUT_ENVOYE = "envoyé"
COULEUR_ZONE = (255, 0, 0)
QUALITE_JPEG = 90
LONGUEUR_RAISON_MAX = 200

SCHEMA = """
CREATE TABLE IF NOT EXISTS evenements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    horodatage TEXT NOT NULL,
    nb_zones INTEGER NOT NULL,
    aire_max INTEGER NOT NULL,
    chemin_image TEXT,
    statut_courriel TEXT NOT NULL,
    statut_sms TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS evenements_horodatage ON evenements (horodatage);
"""


@dataclass(frozen=True)
class LigneJournal:
    """Ligne affichée par l'écran de contrôle."""

    identifiant: int
    horodatage: datetime
    nb_zones: int
    statut_courriel: str
    statut_sms: str


def annoter(image: np.ndarray, zones: tuple[Zone, ...]) -> Image.Image:
    """Copie de l'image avec le rectangle de chaque zone ; l'image reçue n'est jamais modifiée."""
    copie = Image.fromarray(image).convert("RGB")
    dessin = ImageDraw.Draw(copie)
    epaisseur = max(2, copie.width // 320)
    for z in zones:
        dessin.rectangle([z.x, z.y, z.x + z.largeur - 1, z.y + z.hauteur - 1], outline=COULEUR_ZONE, width=epaisseur)
    return copie


def statut_envoi(resultat: ResultatEnvoi) -> str:
    if resultat.succes:
        return STATUT_ENVOYE
    return f"échec ({resultat.raison[:LONGUEUR_RAISON_MAX]})"


class JournalEvenements:
    """Seul écrivain de la base ; une connexion par opération, rien n'est gardé en mémoire (ENF-F3)."""

    def __init__(self, chemin_base: Path, dossier_images: Path, conservation_jours: int = 7) -> None:
        self.chemin_base = Path(chemin_base)
        self.dossier_images = Path(dossier_images)
        self.conservation_jours = conservation_jours
        self._provisoire = 0
        try:
            self._executer_script(SCHEMA)
        except sqlite3.Error:
            journal.exception("base des événements inaccessible : %s", self.chemin_base)

    # Base

    def _connexion(self) -> sqlite3.Connection:
        self.chemin_base.parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(self.chemin_base, timeout=5)

    def _executer_script(self, script: str) -> None:
        with closing(self._connexion()) as base, base:
            base.executescript(script)

    # Opérations publiques

    def enregistrer(self, image: np.ndarray, zones: tuple[Zone, ...], horodatage: datetime) -> tuple[int, Path | None]:
        """Dessine les zones, écrit le JPEG et la ligne ; chemin None si l'image n'a pas pu être écrite.

        Base inaccessible : identifiant provisoire négatif, l'alerte part quand même (2.10).
        """
        chemin = self._ecrire_image(image, zones, horodatage)
        aire_max = max((z.aire for z in zones), default=0)
        try:
            with closing(self._connexion()) as base, base:
                curseur = base.execute(
                    "INSERT INTO evenements (horodatage, nb_zones, aire_max, chemin_image, statut_courriel, statut_sms)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        horodatage.isoformat(),
                        len(zones),
                        aire_max,
                        str(chemin) if chemin else None,
                        STATUT_EN_COURS,
                        "",
                    ),
                )
                return int(curseur.lastrowid), chemin
        except sqlite3.Error:
            self._provisoire -= 1
            journal.exception("événement non inscrit dans la base : identifiant provisoire %d", self._provisoire)
            return self._provisoire, chemin

    def _ecrire_image(self, image: np.ndarray, zones: tuple[Zone, ...], horodatage: datetime) -> Path | None:
        chemin = self.dossier_images / f"alerte_{horodatage:%Y%m%d_%H%M%S_%f}.jpg"
        try:
            self.dossier_images.mkdir(parents=True, exist_ok=True)
            annoter(image, zones).save(chemin, "JPEG", quality=QUALITE_JPEG)
            return chemin
        except (OSError, ValueError):
            journal.exception("image de l'alerte non écrite : l'alerte partira sans pièce jointe")
            return None

    def enregistrer_envoi(self, resultat: ResultatEnvoi) -> None:
        """Statut du canal : « envoyé » ou « échec (raison) » (EF-12)."""
        if resultat.identifiant_evenement < 1:
            return  # envoi de test ou identifiant provisoire : rien dans la base
        colonne = "statut_sms" if resultat.canal == "SMS" else "statut_courriel"
        try:
            with closing(self._connexion()) as base, base:
                base.execute(
                    f"UPDATE evenements SET {colonne} = ? WHERE id = ?",  # colonne fixe, jamais saisie
                    (statut_envoi(resultat), resultat.identifiant_evenement),
                )
        except sqlite3.Error:
            journal.exception("statut d'envoi non inscrit (événement %d)", resultat.identifiant_evenement)

    def derniers(self, n: int) -> list[LigneJournal]:
        """Les n événements les plus récents, le plus récent en premier."""
        with closing(self._connexion()) as base:
            lignes = base.execute(
                "SELECT id, horodatage, nb_zones, statut_courriel, statut_sms FROM evenements ORDER BY id DESC LIMIT ?",
                (n,),
            ).fetchall()
        return [LigneJournal(i, datetime.fromisoformat(h), nb, c, s) for i, h, nb, c, s in lignes]

    def purger(self, maintenant: datetime) -> int:
        """Retire lignes et images plus anciennes que la durée de conservation ; renvoie leur nombre."""
        limite = maintenant - timedelta(days=self.conservation_jours)
        with closing(self._connexion()) as base, base:
            anciennes = base.execute(
                "SELECT id, chemin_image FROM evenements WHERE horodatage < ?", (limite.isoformat(),)
            ).fetchall()
            for _, chemin in anciennes:
                if chemin:
                    Path(chemin).unlink(missing_ok=True)  # image déjà absente : la ligne part quand même
            base.executemany("DELETE FROM evenements WHERE id = ?", [(i,) for i, _ in anciennes])
        self._purger_images_orphelines(limite)
        return len(anciennes)

    def _purger_images_orphelines(self, limite: datetime) -> None:
        """Images d'alertes sans ligne (base inaccessible au moment de l'événement)."""
        if not self.dossier_images.is_dir():
            return
        for fichier in self.dossier_images.glob("alerte_*.jpg"):
            try:
                if datetime.fromtimestamp(fichier.stat().st_mtime) < limite:
                    fichier.unlink()
            except OSError:
                journal.warning("image ancienne non supprimée : %s", fichier.name)


class _EcouteurJournal(logging.handlers.QueueListener):
    """QueueListener qui retire aussi le QueueHandler du processus principal à l'arrêt."""

    def __init__(self, file_journal, gestionnaire_fichier, gestionnaire_file, journal_racine) -> None:
        super().__init__(file_journal, gestionnaire_fichier, respect_handler_level=True)
        self._gestionnaire_file = gestionnaire_file
        self._journal_racine = journal_racine
        self._fichier = gestionnaire_fichier

    def stop(self) -> None:
        self._journal_racine.removeHandler(self._gestionnaire_file)
        super().stop()
        self._fichier.close()


def configurer_journal_technique(
    file_journal: multiprocessing.queues.Queue, chemin: Path = CHEMIN_JOURNAL_TECHNIQUE
) -> logging.handlers.QueueListener:
    """Installe le QueueListener et le RotatingFileHandler, seul écrivain du fichier (EF-18).

    Les enregistrements du processus principal passent eux aussi par file_journal (QueueHandler sur le
    journal « videosurveillance »), comme ceux du processus CALCUL. Lignes datées : 2026-12-01 14:32:05.
    """
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    fichier = logging.handlers.RotatingFileHandler(
        chemin, maxBytes=TAILLE_JOURNAL_OCTETS, backupCount=SAUVEGARDES_JOURNAL, encoding="utf-8"
    )
    fichier.setFormatter(logging.Formatter(FORMAT_JOURNAL, datefmt=FORMAT_DATE))
    racine = logging.getLogger("videosurveillance")
    if racine.level == logging.NOTSET or racine.level > logging.INFO:
        racine.setLevel(logging.INFO)
    gestionnaire_file = logging.handlers.QueueHandler(file_journal)
    racine.addHandler(gestionnaire_file)
    ecouteur = _EcouteurJournal(file_journal, fichier, gestionnaire_file, racine)
    ecouteur.start()
    return ecouteur
