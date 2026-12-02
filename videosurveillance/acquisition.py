"""Composant Acquisition (document des composantes, 2.5).

Sources d'images interchangeables (patron Variation protégée) et fil
d'acquisition qui applique la cadence, les 3 échecs avant l'état hors ligne, le
délai croissant d'au plus 30 s et la détection d'image figée.

Les images plus grandes que TAILLE_MAX sont réduites dès le décodage (mesures du
2 décembre 2026 : la caméra du laboratoire fournit 2048 x 1536 et ne sait pas
réduire son instantané). Le reste du système reçoit donc des images d'au plus
640 x 480, la résolution de référence de la spécification.
"""

from __future__ import annotations

import io
import logging
import queue
import re
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Protocol

import numpy as np
import requests
from PIL import Image
from requests.auth import AuthBase, HTTPBasicAuth, HTTPDigestAuth

from videosurveillance.configuration import Secrets
from videosurveillance.messages import EtatAcquisition, TrameImage

DELAI_CONNEXION_S = 2.0
DELAI_LECTURE_S = 5.0
ECHECS_AVANT_HORS_LIGNE = 3
DELAI_REPRISE_MAX_S = 30.0
DELAIS_REPRISE_S = (1.0, 2.0, 4.0, 8.0, 16.0, DELAI_REPRISE_MAX_S)
TAILLE_MAX = (640, 480)
ATTENTE_DEPOT_S = 0.2
EXTENSIONS_JPEG = {".jpg", ".jpeg"}

journal = logging.getLogger(__name__)


class ErreurAcquisition(Exception):
    """Échec de lecture d'une image ; le message ne contient jamais d'identifiant."""


class SourceImages(Protocol):
    """Source d'instantanés JPEG décodés."""

    def lire(self) -> TrameImage: ...

    def fermer(self) -> None: ...


# Authentification HTTP (aussi utilisée par outils/mesures_dep.py)


def schemas_authentification(entete: str) -> list[str]:
    """Schémas annoncés dans un en-tête WWW-Authenticate (requests joint plusieurs en-têtes par des virgules)."""
    trouves = re.findall(r"(?:^|,)\s*(Basic|Digest|Bearer|Negotiate|NTLM)\b", entete or "", flags=re.IGNORECASE)
    resultat: list[str] = []
    for schema in trouves:
        schema = "NTLM" if schema.upper() == "NTLM" else schema.capitalize()
        if schema not in resultat:
            resultat.append(schema)
    return resultat


def choisir_auth(schemas: list[str], utilisateur: str, mot_de_passe: str) -> AuthBase | None:
    """Digest de préférence (mot de passe jamais transmis en clair), Basic s'il est le seul annoncé."""
    if "Digest" in schemas:
        return HTTPDigestAuth(utilisateur, mot_de_passe)
    if "Basic" in schemas:
        return HTTPBasicAuth(utilisateur, mot_de_passe)
    return None


# Décodage


def decoder_jpeg(contenu: bytes, taille_max: tuple[int, int] | None = TAILLE_MAX) -> np.ndarray:
    """JPEG vers tableau uint8 hauteur x largeur x 3, réduit si plus grand que taille_max (proportions gardées)."""
    try:
        with Image.open(io.BytesIO(contenu)) as image:
            if image.format != "JPEG":
                raise ErreurAcquisition(f"format {image.format} au lieu de JPEG")
            trop_grande = taille_max is not None and (image.width > taille_max[0] or image.height > taille_max[1])
            if trop_grande:
                image.draft("RGB", taille_max)  # décodage JPEG réduit (1/2, 1/4 ou 1/8), beaucoup plus rapide
            couleur = image.convert("RGB")
        if trop_grande:
            couleur.thumbnail(taille_max, Image.Resampling.BILINEAR)
        return np.array(couleur, dtype=np.uint8)
    except ErreurAcquisition:
        raise
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as e:
        raise ErreurAcquisition(f"JPEG invalide ({type(e).__name__})") from e


# Sources


class SourceImagesHTTP:
    """Instantané par HTTP GET (caméra du laboratoire ou caméra Axis).

    La première requête part sans identifiants ; si la caméra répond 401, le schéma annoncé (Digest de
    préférence) est retenu pour la suite de la session. Après un refus des identifiants, la source n'envoie plus
    rien : les caméras Hikvision bloquent le compte après plusieurs échecs. Il faut recréer la source après
    correction de .env.
    """

    def __init__(
        self,
        adresse: str,
        secrets: Secrets,
        *,
        delais: tuple[float, float] = (DELAI_CONNEXION_S, DELAI_LECTURE_S),
        taille_max: tuple[int, int] | None = TAILLE_MAX,
    ) -> None:
        self.adresse = adresse
        self._secrets = secrets
        self._delais = delais
        self._taille_max = taille_max
        self._session = requests.Session()
        self._auth: AuthBase | None = None
        self._refuse = False
        self._numero = 0

    def lire(self) -> TrameImage:
        if self._refuse:
            raise ErreurAcquisition("identifiants de la caméra refusés ; corriger .env puis relancer la surveillance")
        debut = time.perf_counter()
        try:
            reponse = self._session.get(self.adresse, auth=self._auth, timeout=self._delais)
            if reponse.status_code == 401 and self._auth is None:
                self._auth = choisir_auth(
                    schemas_authentification(reponse.headers.get("WWW-Authenticate", "")),
                    self._secrets.utilisateur_camera,
                    self._secrets.mot_de_passe_camera,
                )
                if self._auth is None or not self._secrets.utilisateur_camera:
                    self._refuse = True
                    raise ErreurAcquisition(
                        "la caméra exige des identifiants absents ou d'un schéma non pris en charge"
                    )
                reponse = self._session.get(self.adresse, auth=self._auth, timeout=self._delais)
        except requests.RequestException as e:
            raise ErreurAcquisition(f"requête échouée ({type(e).__name__})") from e
        if reponse.status_code in (401, 403):
            self._refuse = True
            raise ErreurAcquisition(f"identifiants de la caméra refusés (HTTP {reponse.status_code})")
        if reponse.status_code != 200:
            raise ErreurAcquisition(f"HTTP {reponse.status_code}")
        duree_ms = (time.perf_counter() - debut) * 1000
        image = decoder_jpeg(reponse.content, self._taille_max)
        self._numero += 1
        journal.debug("image %d reçue en %.0f ms (%d octets)", self._numero, duree_ms, len(reponse.content))
        return TrameImage(self._numero, datetime.now(), image)

    def fermer(self) -> None:
        self._session.close()


class SourceImagesFichiers:
    """Relecture d'une séquence d'images enregistrées (développement, tests, démonstration).

    Les fichiers .jpg et .jpeg sont lus par ordre de nom ; à la fin, la relecture reprend au début.
    """

    def __init__(self, dossier: Path, *, taille_max: tuple[int, int] | None = TAILLE_MAX) -> None:
        self.dossier = Path(dossier)
        self._taille_max = taille_max
        self._fichiers: list[Path] | None = None
        self._indice = 0
        self._numero = 0

    def _liste(self) -> list[Path]:
        if self._fichiers is None:
            if not self.dossier.is_dir():
                raise ErreurAcquisition(f"dossier de séquence introuvable : {self.dossier}")
            self._fichiers = sorted(
                (f for f in self.dossier.iterdir() if f.suffix.lower() in EXTENSIONS_JPEG), key=lambda f: f.name
            )
        if not self._fichiers:
            raise ErreurAcquisition(f"aucune image JPEG dans {self.dossier}")
        return self._fichiers

    def lire(self) -> TrameImage:
        fichiers = self._liste()
        chemin = fichiers[self._indice % len(fichiers)]
        self._indice = (self._indice + 1) % len(fichiers)
        try:
            contenu = chemin.read_bytes()
        except OSError as e:
            raise ErreurAcquisition(f"lecture impossible de {chemin.name} ({type(e).__name__})") from e
        image = decoder_jpeg(contenu, self._taille_max)
        self._numero += 1
        return TrameImage(self._numero, datetime.now(), image)

    def fermer(self) -> None:
        pass


# Fil d'acquisition


class FilAcquisition(threading.Thread):
    """Fil qui lit la source à la cadence configurée et dépose dans file_trames.

    La requête suivante part une période après le début de la précédente (horloge monotone), ou aussitôt si
    la requête a duré plus d'une période. horloge et attendre sont injectables pour les tests.
    """

    def __init__(
        self,
        source: SourceImages,
        cadence: float,
        file_trames: queue.Queue,
        *,
        horloge: Callable[[], float] = time.monotonic,
        attendre: Callable[[float], object] | None = None,
    ) -> None:
        super().__init__(name="acquisition", daemon=True)
        self.source = source
        self.cadence = cadence
        self.file_trames = file_trames
        self.arret = threading.Event()
        self._horloge = horloge
        self._attendre = attendre if attendre is not None else self.arret.wait
        self._etat: str | None = None

    def run(self) -> None:
        echecs = 0
        precedente: np.ndarray | None = None
        prochaine = self._horloge()
        try:
            while not self.arret.is_set():
                self._attendre(max(0.0, prochaine - self._horloge()))
                if self.arret.is_set():
                    break
                debut = self._horloge()
                try:
                    trame = self.source.lire()
                except ErreurAcquisition as e:
                    echecs += 1
                    journal.warning("échec d'acquisition %d : %s", echecs, e)
                    if echecs >= ECHECS_AVANT_HORS_LIGNE:
                        self._changer_etat("hors_ligne")
                        rang = min(echecs - ECHECS_AVANT_HORS_LIGNE, len(DELAIS_REPRISE_S) - 1)
                        prochaine = self._horloge() + DELAIS_REPRISE_S[rang]
                    else:
                        prochaine = max(debut + 1.0 / self.cadence, self._horloge())
                    continue
                echecs = 0
                if precedente is not None and np.array_equal(trame.image, precedente):
                    self._changer_etat("figee")
                else:
                    self._changer_etat("en_ligne")
                    self.deposer_trame(trame)
                precedente = trame.image
                prochaine = max(debut + 1.0 / self.cadence, self._horloge())
        finally:
            self.source.fermer()

    def _changer_etat(self, etat: str) -> None:
        if etat != self._etat and self.deposer_etat(EtatAcquisition(etat)):
            self._etat = etat

    def deposer_trame(self, trame: TrameImage) -> None:
        """File pleine : la tête est retirée si c'est une TrameImage, sinon la nouvelle trame est abandonnée."""
        try:
            self.file_trames.put_nowait(trame)
            return
        except queue.Full:
            pass
        with self.file_trames.mutex:
            contenu = self.file_trames.queue
            if contenu and isinstance(contenu[0], TrameImage):
                contenu.popleft()
                contenu.append(trame)
                return
        journal.debug("file_trames pleine d'états : image %d abandonnée", trame.numero)

    def deposer_etat(self, etat: EtatAcquisition) -> bool:
        """Attend une place (aucun changement d'état perdu) ; abandonne seulement au signal d'arrêt."""
        while not self.arret.is_set():
            try:
                self.file_trames.put(etat, timeout=ATTENTE_DEPOT_S)
                return True
            except queue.Full:
                continue
        return False
