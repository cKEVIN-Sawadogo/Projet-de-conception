"""Écran de contrôle : image et zones, état de la caméra, journal des alertes, moteur, bouton de test."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import tkinter as tk

    from videosurveillance.orchestrateur import Orchestrateur


class EcranControle:
    def __init__(self, parent: tk.Misc, orchestrateur: Orchestrateur) -> None:
        self.parent = parent
        self.orchestrateur = orchestrateur

    def rafraichir(self) -> None:
        """Affiche l'EtatSysteme courant ; appelé périodiquement, ne bloque jamais (ENF-P4)."""
        raise NotImplementedError
