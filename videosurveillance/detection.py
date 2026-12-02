"""Composant Détection d'événements (document des composantes, 2.7).

Classe experte (GRASP Expert) sans dépendance : confirmation sur N images
consécutives (EF-06) et période de refroidissement (EF-11), avec une horloge
injectée pour les tests.
"""

from __future__ import annotations

from collections.abc import Callable

from videosurveillance.messages import DecisionEvenement, ResultatDetection


class DetecteurEvenements:
    def __init__(self, n_images: int, refroidissement_s: float, horloge: Callable[[], float]) -> None:
        self.n_images = n_images
        self.refroidissement_s = refroidissement_s
        self._horloge = horloge

    def soumettre(self, resultat: ResultatDetection) -> DecisionEvenement:
        raise NotImplementedError

    def appliquer_parametres(self, n_images: int, refroidissement_s: float) -> None:
        raise NotImplementedError

    def reinitialiser(self) -> None:
        raise NotImplementedError
