"""MoteurCalculCPU : réalisation numpy, oracle de justesse du moteur GPU (document des composantes, 2.6).

Tout le calcul par pixel se fait en entiers ou en virgule fixe, pour que le moteur GPU puisse produire
exactement le même masque (EF-19). Les fonctions de ce module sont la référence que les noyaux OpenCL
reproduisent.

Représentation du modèle d'arrière-plan (gaussienne mobile, Wren et al., 1997) :
- mu : moyenne en virgule fixe Q8 (niveau de gris x 256), int64 ;
- var : variance en Q8 (niveau de gris au carré x 256), int64 ;
- d = I x 256 - mu (Q8) ; d² est en Q16 ;
- seuil au carré en Q16 : 6,25 x var borné entre 15² et 40² ; le test |d| > seuil devient d² > seuil².
"""

from __future__ import annotations

import logging
import math
from typing import TYPE_CHECKING

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from videosurveillance.configuration import ParametresDetection

if TYPE_CHECKING:
    from collections.abc import Sequence

journal = logging.getLogger(__name__)

# Gris : Y = (77 R + 150 G + 29 B + 128) >> 8 (coefficients BT.601 en Q8)
COEFS_GRIS = (77, 150, 29)

# Flou gaussien sigma = 1,5 : rayon ceil(3 x 1,5) = 5, 11 coefficients entiers de somme 1024
SIGMA_FLOU = 1.5
RAYON_FLOU = math.ceil(3 * SIGMA_FLOU)
DECALAGE_FLOU = 10


def _noyau_flou() -> tuple[int, ...]:
    brut = [math.exp(-(i * i) / (2 * SIGMA_FLOU**2)) for i in range(-RAYON_FLOU, RAYON_FLOU + 1)]
    echelle = (1 << DECALAGE_FLOU) / sum(brut)
    noyau = [round(v * echelle) for v in brut]
    noyau[RAYON_FLOU] += (1 << DECALAGE_FLOU) - sum(noyau)  # somme exacte de 1024
    return tuple(noyau)


NOYAU_FLOU = _noyau_flou()

Q = 8  # virgule fixe des niveaux de gris
Q_ALPHA = 16  # virgule fixe des taux d'apprentissage
SIGMA_INITIAL = 6  # 2,5 x 6 = 15 : seuil initial égal au plancher
VAR_INITIALE = SIGMA_INITIAL**2 << Q
SEUIL_MIN, SEUIL_MAX, SEUIL_SIMPLE_DEFAUT = 15, 40, 25
K_SIGMA = 2.5  # pixel en mouvement si |d| > k sigma, borné entre SEUIL_MIN et SEUIL_MAX
COEF_SEUIL = round(K_SIGMA**2 * (1 << Q))  # k² en Q8 : var (Q8) x 1600 = 6,25 var en Q16
FRACTION_MAX = 0.40  # garde des 40 % (EF-08)
DIVISEUR_MOUVEMENT = 10  # alpha des pixels en mouvement = alpha / 10


# Étapes par pixel (références pour les noyaux OpenCL)


def gris(image: np.ndarray) -> np.ndarray:
    """Couleur uint8 h x l x 3 vers gris uint8 h x l."""
    rgb = image.astype(np.int32)
    r, v, b = COEFS_GRIS
    return ((r * rgb[..., 0] + v * rgb[..., 1] + b * rgb[..., 2] + 128) >> 8).astype(np.uint8)


def taille_traitement(forme_image: tuple[int, int], resolution: Sequence[int]) -> tuple[int, int]:
    """(hauteur, largeur) de traitement : la résolution demandée, sans jamais agrandir l'image."""
    hauteur, largeur = forme_image
    return min(hauteur, int(resolution[1])), min(largeur, int(resolution[0]))


def reduire(image_grise: np.ndarray, hauteur: int, largeur: int) -> np.ndarray:
    """Moyenne par blocs arrondie si le rapport est entier, sinon pixel le plus proche (indices entiers)."""
    h_src, l_src = image_grise.shape
    if (h_src, l_src) == (hauteur, largeur):
        return image_grise.copy()
    if h_src % hauteur == 0 and l_src % largeur == 0:
        ky, kx = h_src // hauteur, l_src // largeur
        n = ky * kx
        somme = image_grise.reshape(hauteur, ky, largeur, kx).sum(axis=(1, 3), dtype=np.int32)
        return ((somme + n // 2) // n).astype(np.uint8)
    lignes = (np.arange(hauteur) * h_src) // hauteur
    colonnes = (np.arange(largeur) * l_src) // largeur
    return image_grise[np.ix_(lignes, colonnes)]


def _convoluer(image: np.ndarray, axe: int) -> np.ndarray:
    bord = [(0, 0), (0, 0)]
    bord[axe] = (RAYON_FLOU, RAYON_FLOU)
    etendue = np.pad(image.astype(np.int32), bord, mode="edge")  # bords répliqués
    fenetres = sliding_window_view(etendue, 2 * RAYON_FLOU + 1, axis=axe)
    somme = fenetres @ np.asarray(NOYAU_FLOU, dtype=np.int32)
    return ((somme + (1 << (DECALAGE_FLOU - 1))) >> DECALAGE_FLOU).astype(np.uint8)


def flouter(image: np.ndarray) -> np.ndarray:
    """Flou gaussien séparable en entiers : passe horizontale puis verticale, arrondi à chaque passe."""
    return _convoluer(_convoluer(image, axe=1), axe=0)


def _filtre_carre(masque: np.ndarray, cote: int, minimum: bool) -> np.ndarray:
    rayon = cote // 2
    resultat = masque
    for axe in (1, 0):
        bord = [(0, 0), (0, 0)]
        bord[axe] = (rayon, rayon)
        etendu = np.pad(resultat, bord, constant_values=0)  # hors de l'image : aucun mouvement
        fenetres = sliding_window_view(etendu, cote, axis=axe)
        resultat = fenetres.min(axis=-1) if minimum else fenetres.max(axis=-1)
    return resultat


def eroder(masque: np.ndarray, cote: int) -> np.ndarray:
    return _filtre_carre(masque, cote, minimum=True)


def dilater(masque: np.ndarray, cote: int) -> np.ndarray:
    return _filtre_carre(masque, cote, minimum=False)


def nettoyer(masque: np.ndarray) -> np.ndarray:
    """Ouverture 3 x 3 (retire les taches) puis fermeture 5 x 5 (bouche les trous)."""
    ouvert = dilater(eroder(masque, 3), 3)
    return eroder(dilater(ouvert, 5), 5)


def masque_exclusion(
    zones: Sequence[Sequence[int]], forme_image: tuple[int, int], forme_traitement: tuple[int, int]
) -> np.ndarray:
    """1 sur les pixels de traitement couverts par une zone exclue (rectangles en pixels de l'image)."""
    h_img, l_img = forme_image
    hauteur, largeur = forme_traitement
    masque = np.zeros(forme_traitement, dtype=np.uint8)
    for x, y, l_zone, h_zone in zones:
        x0, x1 = (x * largeur) // l_img, -((-(x + l_zone) * largeur) // l_img)  # plancher et plafond
        y0, y1 = (y * hauteur) // h_img, -((-(y + h_zone) * hauteur) // h_img)
        masque[max(0, y0) : min(hauteur, y1), max(0, x0) : min(largeur, x1)] = 1
    return masque


def alpha(p: ParametresDetection) -> float:
    """alpha = intervalle / tau (2.6) : 0,05 à 1 image par seconde avec tau = 20 s."""
    return min(1.0, (1.0 / p.cadence) / p.tau_s)


def images_apprentissage(p: ParametresDetection) -> int:
    """L'apprentissage dure tau : 20 images à 1 image par seconde."""
    return max(1, math.ceil(p.tau_s * p.cadence))


def taux_q16(alpha: float) -> int:
    return round(alpha * (1 << Q_ALPHA))


def _arrondi_q16(produit: np.ndarray) -> np.ndarray:
    return (produit + (1 << (Q_ALPHA - 1))) >> Q_ALPHA  # décalage arithmétique, comme en OpenCL


class MoteurCalculCPU:
    """Gaussienne mobile en numpy ; possède son modèle d'arrière-plan (patron Expert)."""

    nom = "CPU"

    def __init__(self, parametres: ParametresDetection | None = None) -> None:
        self._p = parametres or ParametresDetection()
        self._mu: np.ndarray | None = None
        self._var: np.ndarray | None = None
        self._vues = 0
        self._forme_image: tuple[int, int] | None = None
        self._exclusion: np.ndarray | None = None

    # Interface MoteurCalcul

    def appliquer_parametres(self, p: ParametresDetection) -> None:
        ancien = self._p
        self._p = p
        if tuple(p.resolution_traitement) != tuple(ancien.resolution_traitement):
            self.reinitialiser()  # les tableaux du modèle changent de taille
        elif tuple(p.zones_exclues) != tuple(ancien.zones_exclues):
            self._exclusion = None

    def reinitialiser(self) -> None:
        self._mu = self._var = None
        self._vues = 0
        self._exclusion = None

    def calculer_masque(self, image: np.ndarray) -> tuple[np.ndarray, float, bool]:
        """Masque binaire uint8 (0 ou 1) à la résolution de traitement, fraction changée, réinitialisation."""
        reduite = self.pretraiter(image)
        forme_image = image.shape[:2]
        if self._mu is None or self._mu.shape != reduite.shape or self._forme_image != forme_image:
            self._initialiser(reduite, forme_image)
            return np.zeros(reduite.shape, np.uint8), 0.0, False

        exclusion = self._masque_exclu(forme_image, reduite.shape)
        d = (reduite.astype(np.int64) << Q) - self._mu
        brut = (d * d > self._seuil_carre()).astype(np.uint8)
        brut[exclusion == 1] = 0
        surveilles = int(exclusion.size - np.count_nonzero(exclusion))
        fraction = float(np.count_nonzero(brut)) / surveilles if surveilles else 0.0

        if self._en_apprentissage():
            self._mettre_a_jour(d, np.zeros_like(brut), apprentissage=True)
            return np.zeros_like(brut), fraction, False

        if fraction > FRACTION_MAX:
            journal.warning(
                "plus de %.0f %% de l'image a changé (%.1f %%) : modèle réinitialisé (EF-08)",
                FRACTION_MAX * 100,
                fraction * 100,
            )
            self._initialiser(reduite, forme_image)
            return np.zeros_like(brut), fraction, True

        masque = nettoyer(brut)
        self._mettre_a_jour(d, masque, apprentissage=False)
        return masque, fraction, False

    # Étapes internes

    def pretraiter(self, image: np.ndarray) -> np.ndarray:
        """Gris, réduction à la résolution de traitement, flou."""
        g = gris(image)
        return flouter(reduire(g, *taille_traitement(g.shape, self._p.resolution_traitement)))

    def _initialiser(self, reduite: np.ndarray, forme_image: tuple[int, int]) -> None:
        self._mu = reduite.astype(np.int64) << Q
        self._var = np.full(reduite.shape, VAR_INITIALE, dtype=np.int64)
        self._vues = 1
        self._forme_image = forme_image
        self._exclusion = None

    def _masque_exclu(self, forme_image: tuple[int, int], forme_traitement: tuple[int, int]) -> np.ndarray:
        if self._exclusion is None or self._exclusion.shape != forme_traitement:
            self._exclusion = masque_exclusion(self._p.zones_exclues, forme_image, forme_traitement)
        return self._exclusion

    def _seuil_carre(self) -> np.ndarray | int:
        if self._p.mode == "simple":
            return int(self._p.seuil_fixe) ** 2 << (2 * Q)
        # k² x var en Q16, borné entre SEUIL_MIN² et SEUIL_MAX² (constantes lues à l'appel, pour le balayage)
        return np.clip(self._var * COEF_SEUIL, SEUIL_MIN**2 << (2 * Q), SEUIL_MAX**2 << (2 * Q))

    def _en_apprentissage(self) -> bool:
        return self._vues < images_apprentissage(self._p)

    def _mettre_a_jour(self, d: np.ndarray, masque: np.ndarray, apprentissage: bool) -> None:
        taux_calme = taux_q16(alpha(self._p))
        if apprentissage:
            taux_calme = max(taux_calme, taux_q16(1.0 / (self._vues + 1)))  # moyenne cumulée au début
        calme = masque == 0
        alpha_mvt = taux_q16(alpha(self._p) / DIVISEUR_MOUVEMENT)
        taux = np.where(calme, taux_calme, alpha_mvt)
        self._mu = self._mu + _arrondi_q16(taux * d)
        d2_q8 = (d * d) >> Q
        nouvelle_var = self._var + _arrondi_q16(taux_calme * (d2_q8 - self._var))
        self._var = np.where(calme, nouvelle_var, self._var)  # variance inchangée sur le mouvement
        self._vues += 1
