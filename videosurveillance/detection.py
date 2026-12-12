"""Composant Détection d'événements (document des composantes, 2.7).

Classe experte (GRASP Expert) sans dépendance : confirmation sur N images
consécutives (EF-06) et période de refroidissement (EF-11), avec une horloge
injectée pour les tests.
"""

from __future__ import annotations

from collections.abc import Callable

from videosurveillance.messages import DecisionEvenement, ResultatDetection

N_IMAGES_MIN, N_IMAGES_MAX = 1, 5


def _verifier(n_images: int, refroidissement_s: float) -> None:
    """Défense : la Configuration refuse déjà ces valeurs."""
    if isinstance(n_images, bool) or not isinstance(n_images, int) or not N_IMAGES_MIN <= n_images <= N_IMAGES_MAX:
        raise ValueError(f"n_images doit être un entier de {N_IMAGES_MIN} à {N_IMAGES_MAX} : {n_images!r}")
    if refroidissement_s < 0:
        raise ValueError(f"la période de refroidissement ne peut pas être négative : {refroidissement_s!r}")


class DetecteurEvenements:
    """Garde le nombre d'images consécutives avec mouvement et l'instant de la dernière alerte."""

    def __init__(self, n_images: int, refroidissement_s: float, horloge: Callable[[], float]) -> None:
        _verifier(n_images, refroidissement_s)
        self.n_images = n_images
        self.refroidissement_s = refroidissement_s
        self._horloge = horloge
        self._consecutives = 0
        self._derniere_alerte: float | None = None

    def soumettre(self, resultat: ResultatDetection) -> DecisionEvenement:
        """Confirmé après N résultats consécutifs avec au moins une zone ; envoyer hors refroidissement.

        À la confirmation, le compteur revient à zéro : une présence prolongée donne un nouvel événement
        toutes les N images. Un événement confirmé pendant le refroidissement (CU4, 5a) n'est pas envoyé.
        """
        if not resultat.zones:
            self._consecutives = 0
            return DecisionEvenement(confirme=False, envoyer=False)
        self._consecutives += 1
        if self._consecutives < self.n_images:
            return DecisionEvenement(confirme=False, envoyer=False)
        self._consecutives = 0
        maintenant = self._horloge()
        envoyer = self._derniere_alerte is None or maintenant - self._derniere_alerte >= self.refroidissement_s
        if envoyer:
            self._derniere_alerte = maintenant
        return DecisionEvenement(confirme=True, envoyer=envoyer)

    def appliquer_parametres(self, n_images: int, refroidissement_s: float) -> None:
        _verifier(n_images, refroidissement_s)
        self.n_images = n_images
        self.refroidissement_s = refroidissement_s

    def reinitialiser(self) -> None:
        """Après une réinitialisation du modèle : compteur à zéro, instant de la dernière alerte gardé."""
        self._consecutives = 0
