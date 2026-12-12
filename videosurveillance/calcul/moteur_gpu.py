"""MoteurCalculGPU : noyaux OpenCL (PyOpenCL), calcul en entiers ou en virgule fixe.

pyopencl est importé dans les méthodes seulement, jamais au niveau du module.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

    from videosurveillance.configuration import ParametresDetection


class MoteurCalculGPU:
    nom = "GPU"

    def __init__(self) -> None:
        raise NotImplementedError("moteur GPU pas encore réalisé (issue #10)")

    def calculer_masque(self, image: np.ndarray) -> tuple[np.ndarray, float, bool]:
        raise NotImplementedError

    def appliquer_parametres(self, p: ParametresDetection) -> None:
        raise NotImplementedError

    def reinitialiser(self) -> None:
        raise NotImplementedError
