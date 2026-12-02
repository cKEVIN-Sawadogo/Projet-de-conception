"""Écran de configuration : onglets Caméra, Détection et Alertes ; erreurs affichées champ par champ (EF-13)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import tkinter as tk

    from videosurveillance.orchestrateur import Orchestrateur


class EcranConfiguration:
    def __init__(self, parent: tk.Misc, orchestrateur: Orchestrateur) -> None:
        self.parent = parent
        self.orchestrateur = orchestrateur

    def enregistrer(self) -> None:
        """Passe les valeurs saisies à Orchestrateur.appliquer_configuration et affiche les erreurs."""
        raise NotImplementedError
