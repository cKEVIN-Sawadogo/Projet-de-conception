"""Interface MoteurCalcul et choix du moteur au démarrage du processus CALCUL."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import numpy as np

    from videosurveillance.configuration import ParametresDetection

journal = logging.getLogger(__name__)


class MoteurCalcul(Protocol):
    """Calcul par pixel (gaussienne mobile) ; GPU et CPU donnent des résultats identiques (EF-19)."""

    nom: str

    def calculer_masque(self, image: np.ndarray) -> tuple[np.ndarray, float, bool]:
        """Renvoie le masque binaire, la fraction de pixels changés et l'indicateur de réinitialisation."""
        ...

    def appliquer_parametres(self, p: ParametresDetection) -> None: ...

    def reinitialiser(self) -> None: ...


def choisir_moteur(preference: str) -> MoteurCalcul:
    """Essaie le GPU si demandé, puis se replie sur le CPU en journalisant le moteur retenu (EF-19, CU2 2a)."""
    from videosurveillance.calcul.moteur_cpu import MoteurCalculCPU

    if preference == "gpu":
        try:
            from videosurveillance.calcul.moteur_gpu import MoteurCalculGPU  # pyopencl importé à l'intérieur

            moteur = MoteurCalculGPU()
            journal.info("moteur de calcul : GPU (%s)", getattr(moteur, "description", "OpenCL"))
            return moteur
        except Exception as erreur:  # pilote absent, noyaux non compilés, module manquant
            journal.warning("GPU indisponible (%s : %s) : repli sur le CPU", type(erreur).__name__, erreur)
    moteur = MoteurCalculCPU()
    journal.info("moteur de calcul : CPU")
    return moteur
