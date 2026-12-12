"""Traceur des zones exclues : rectangles tracés à la souris sur l'image de la caméra (spécification, section 7.1).

Glisser avec le bouton gauche trace une zone ; un clic droit retire la zone la plus récente sous le pointeur.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any

from PIL import Image, ImageTk

from videosurveillance.configuration import TAILLE_IMAGE
from videosurveillance.messages import TrameImage

LARGEUR, HAUTEUR = TAILLE_IMAGE
TAILLE_MIN = 4
"""Côté minimal d'une zone en pixels : un rectangle plus petit vient d'un clic accidentel et il est ignoré."""
GRIS_IMAGE = "#dddddd"
COULEUR_ZONE = "#666666"


class TraceurZones(tk.Frame):
    def __init__(self, parent: tk.Misc, trame: TrameImage | None) -> None:
        super().__init__(parent)
        self._zones: list[list[int]] = []
        self._depart: tuple[int, int] | None = None
        self._photo: ImageTk.PhotoImage | None = None

        self.canvas = tk.Canvas(
            self, width=LARGEUR, height=HAUTEUR, bg=GRIS_IMAGE, highlightthickness=1, highlightbackground="#444444",
            cursor="crosshair",
        )  # fmt: skip
        self.canvas.grid(row=0, column=0, columnspan=2, sticky="nw")
        consigne = "Glissez pour tracer une zone exclue ; clic droit sur une zone pour la retirer."
        tk.Label(self, text=consigne, anchor="w").grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.bouton_effacer = tk.Button(self, text="Effacer les zones", command=self.effacer)
        self.bouton_effacer.grid(row=1, column=1, sticky="e", pady=(4, 0))
        self.erreur = tk.Label(self, text="", fg="#b00000", anchor="w", justify="left", wraplength=LARGEUR)

        self._afficher_image(trame)
        self.canvas.bind("<ButtonPress-1>", self._debut)
        self.canvas.bind("<B1-Motion>", self._deplacement)
        self.canvas.bind("<ButtonRelease-1>", self._fin)
        self.canvas.bind("<Button-3>", self._retirer)

    def zones(self) -> list[list[int]]:
        """Zones tracées, en [x, y, largeur, hauteur], dans l'ordre du tracé."""
        return [list(zone) for zone in self._zones]

    def definir(self, zones: Any) -> None:
        """Remplace les zones, à l'ouverture de l'écran ou pour les valeurs par défaut."""
        self._zones = [list(zone) for zone in zones]
        self._redessiner()

    def effacer(self) -> None:
        self.definir([])

    def afficher_erreur(self, texte: str) -> None:
        """Affiche une erreur sous l'image ; sans erreur, la ligne ne prend aucune place."""
        self.erreur.configure(text=texte)
        if texte:
            self.erreur.grid(row=2, column=0, columnspan=2, sticky="w")
        else:
            self.erreur.grid_remove()

    def _afficher_image(self, trame: TrameImage | None) -> None:
        if trame is None:
            self.canvas.create_text(LARGEUR // 2, HAUTEUR // 2, text="Aucune image", fill="#555555", tags="vide")
            return
        self._photo = ImageTk.PhotoImage(Image.fromarray(trame.image), master=self.canvas)
        self.canvas.create_image(0, 0, anchor="nw", image=self._photo, tags="image")

    def _redessiner(self) -> None:
        self.canvas.delete("zone")
        for x, y, largeur, hauteur in self._zones:
            self.canvas.create_rectangle(
                x, y, x + largeur, y + hauteur, outline=COULEUR_ZONE, width=2, dash=(4, 2), tags="zone"
            )

    @staticmethod
    def _rogner(x: int, y: int) -> tuple[int, int]:
        return min(max(x, 0), LARGEUR), min(max(y, 0), HAUTEUR)

    def _debut(self, evenement: tk.Event) -> None:
        self._depart = self._rogner(evenement.x, evenement.y)

    def _deplacement(self, evenement: tk.Event) -> None:
        if self._depart is None:
            return
        self.canvas.delete("provisoire")
        x, y = self._rogner(evenement.x, evenement.y)
        self.canvas.create_rectangle(*self._depart, x, y, outline="#b00000", width=2, tags="provisoire")

    def _fin(self, evenement: tk.Event) -> None:
        self.canvas.delete("provisoire")
        if self._depart is None:
            return
        x1, y1 = self._depart
        x2, y2 = self._rogner(evenement.x, evenement.y)
        self._depart = None
        largeur, hauteur = abs(x2 - x1), abs(y2 - y1)
        if largeur < TAILLE_MIN or hauteur < TAILLE_MIN:
            return
        self._zones.append([min(x1, x2), min(y1, y2), largeur, hauteur])
        self._redessiner()

    def _retirer(self, evenement: tk.Event) -> None:
        for indice in range(len(self._zones) - 1, -1, -1):  # la plus récente d'abord
            x, y, largeur, hauteur = self._zones[indice]
            if x <= evenement.x <= x + largeur and y <= evenement.y <= y + hauteur:
                del self._zones[indice]
                self._redessiner()
                return
