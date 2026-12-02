"""AnalyseurImages : du masque aux zones (étiquetage scipy, aire minimale, coordonnées d'origine)."""

from __future__ import annotations

from videosurveillance.calcul.moteur import MoteurCalcul
from videosurveillance.configuration import ParametresDetection
from videosurveillance.messages import ResultatDetection, TrameImage


class AnalyseurImages:
    def __init__(self, moteur: MoteurCalcul, parametres: ParametresDetection) -> None:
        self.moteur = moteur
        self.parametres = parametres

    def analyser(self, trame: TrameImage) -> ResultatDetection:
        """Toujours un ResultatDetection, sans zone si le traitement échoue."""
        raise NotImplementedError
