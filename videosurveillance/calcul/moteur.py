"""Interface MoteurCalcul et choix du moteur au démarrage du processus CALCUL."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import numpy as np

    from videosurveillance.configuration import ParametresDetection


class MoteurCalcul(Protocol):
    """Calcul par pixel (gaussienne mobile) ; GPU et CPU donnent des résultats identiques (EF-19)."""

    nom: str

    def calculer_masque(self, image: np.ndarray) -> tuple[np.ndarray, float, bool]:
        """Renvoie le masque binaire, la fraction de pixels changés et l'indicateur de réinitialisation."""
        ...

    def appliquer_parametres(self, p: ParametresDetection) -> None: ...

    def reinitialiser(self) -> None: ...


def choisir_moteur(preference: str) -> MoteurCalcul:
    """Essaie le GPU si demandé, puis se replie sur le CPU en journalisant le moteur retenu."""
    raise NotImplementedError
