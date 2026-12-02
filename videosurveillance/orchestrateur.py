"""Composant Orchestrateur (document des composantes, 2.4).

Contrôleur GRASP, seul élément appelé par l'Interface graphique. cycle() est le
rappel planifié par root.after : il lit les files sans bloquer (ENF-P4) et
n'envoie au Calcul qu'une TrameImage à la fois.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from videosurveillance.configuration import Configuration, ErreurChamp

if TYPE_CHECKING:
    from videosurveillance.journal import LigneJournal
    from videosurveillance.messages import EtatCamera, TrameImage, Zone

DELAI_RESULTAT_S = 2.0
"""Délai après lequel une trame sans résultat est considérée comme perdue (valeur de conception proposée)."""


@dataclass(frozen=True)
class EtatSysteme:
    """Ce que l'écran de contrôle affiche."""

    etat_camera: EtatCamera | None = None
    derniere_trame: TrameImage | None = None
    zones: tuple[Zone, ...] = ()
    moteur: str = ""
    journal: tuple[LigneJournal, ...] = field(default=())
    message: str = ""


class Orchestrateur:
    def __init__(self, configuration: Configuration) -> None:
        self.configuration = configuration

    def demarrer(self) -> None:
        raise NotImplementedError

    def arreter(self) -> None:
        raise NotImplementedError

    def appliquer_configuration(self, configuration: dict[str, Any]) -> list[ErreurChamp]:
        """Valide les valeurs saisies ; liste vide = acceptées, enregistrées et appliquées."""
        raise NotImplementedError

    def tester_alerte(self) -> None:
        raise NotImplementedError

    def cycle(self) -> None:
        raise NotImplementedError

    def etat(self) -> EtatSysteme:
        raise NotImplementedError
