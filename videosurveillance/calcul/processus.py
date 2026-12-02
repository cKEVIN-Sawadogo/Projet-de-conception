"""Cible du processus CALCUL : lit file_calcul, répond dans file_resultats.

La fonction doit rester au niveau du module et ses arguments doivent pouvoir être
sérialisés (mode spawn de Windows).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import multiprocessing.queues

    from videosurveillance.configuration import Configuration


def boucle_calcul(
    file_entree: multiprocessing.queues.Queue,
    file_sortie: multiprocessing.queues.Queue,
    file_journal: multiprocessing.queues.Queue,
    configuration: Configuration,
) -> None:
    """TrameImage -> ResultatDetection ; MiseAJourConfig -> nouveaux paramètres ; CommandeArret -> AccuseArret."""
    raise NotImplementedError
