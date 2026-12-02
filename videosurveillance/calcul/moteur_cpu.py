"""MoteurCalculCPU : réalisation numpy, oracle de justesse du moteur GPU."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

    from videosurveillance.configuration import ParametresDetection


class MoteurCalculCPU:
    nom = "CPU"

    def calculer_masque(self, image: np.ndarray) -> tuple[np.ndarray, float, bool]:
        raise NotImplementedError

    def appliquer_parametres(self, p: ParametresDetection) -> None:
        raise NotImplementedError

    def reinitialiser(self) -> None:
        raise NotImplementedError
