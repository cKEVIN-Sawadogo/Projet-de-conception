"""AnalyseurImages : du masque aux zones (étiquetage scipy, aire minimale, coordonnées d'origine)."""

from __future__ import annotations

import logging
import time

import numpy as np
from scipy import ndimage

from videosurveillance.calcul.moteur import MoteurCalcul
from videosurveillance.configuration import ParametresDetection
from videosurveillance.messages import ResultatDetection, TrameImage, Zone

journal = logging.getLogger(__name__)

CONNEXITE_8 = np.ones((3, 3), dtype=bool)  # zone d'un seul tenant, diagonales comprises


def zones_du_masque(masque: np.ndarray, forme_image: tuple[int, int], aire_minimale: int) -> tuple[Zone, ...]:
    """Zones de mouvement en pixels de l'image, triées par aire décroissante.

    L'aire minimale (en pixels de l'image) est divisée par le carré du rapport des résolutions avant le
    tri des zones du masque ; coordonnées et dimensions sont multipliées par ce rapport (2.2.1, 2.6).
    """
    rx = forme_image[1] / masque.shape[1]
    ry = forme_image[0] / masque.shape[0]
    etiquettes, nombre = ndimage.label(masque, structure=CONNEXITE_8)
    if nombre == 0:
        return ()
    aires = np.bincount(etiquettes.ravel(), minlength=nombre + 1)
    zones = []
    for numero, tranche in enumerate(ndimage.find_objects(etiquettes), start=1):
        aire_image = aires[numero] * rx * ry
        if aire_image < aire_minimale:
            continue
        lignes, colonnes = tranche
        zones.append(
            Zone(
                x=round(colonnes.start * rx),
                y=round(lignes.start * ry),
                largeur=round((colonnes.stop - colonnes.start) * rx),
                hauteur=round((lignes.stop - lignes.start) * ry),
                aire=round(aire_image),
            )
        )
    return tuple(sorted(zones, key=lambda z: z.aire, reverse=True))


class AnalyseurImages:
    def __init__(self, moteur: MoteurCalcul, parametres: ParametresDetection) -> None:
        self.moteur = moteur
        self.parametres = parametres

    def appliquer_parametres(self, parametres: ParametresDetection) -> None:
        self.parametres = parametres
        self.moteur.appliquer_parametres(parametres)

    def analyser(self, trame: TrameImage) -> ResultatDetection:
        """Toujours un ResultatDetection, sans zone si le traitement échoue."""
        debut = time.perf_counter()
        moteur = self.moteur.nom
        try:
            masque, fraction, reinitialise = self.moteur.calculer_masque(trame.image)
            zones = (
                () if reinitialise else zones_du_masque(masque, trame.image.shape[:2], self.parametres.aire_minimale)
            )
        except Exception:
            journal.exception("échec du traitement de l'image %d", trame.numero)
            self._repli_cpu()
            return ResultatDetection(trame.numero, (), 0.0, False, moteur, (time.perf_counter() - debut) * 1000)
        return ResultatDetection(
            trame.numero, zones, fraction, reinitialise, moteur, (time.perf_counter() - debut) * 1000
        )

    def _repli_cpu(self) -> None:
        """Erreur du GPU pendant la surveillance : passage au CPU et nouvel apprentissage (2.6)."""
        if self.moteur.nom == "CPU":
            return
        from videosurveillance.calcul.moteur_cpu import MoteurCalculCPU

        journal.warning("erreur du moteur %s : passage au CPU", self.moteur.nom)
        self.moteur = MoteurCalculCPU(self.parametres)
