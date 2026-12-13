"""Écran de contrôle : image et zones, état de la caméra, journal des alertes, moteur, bouton de test.

Conforme à la maquette de la spécification (section 7.1, figure 2). L'écran n'appelle que
l'Orchestrateur ; rafraichir() se replanifie par after() et ne bloque jamais (ENF-P4).
"""

from __future__ import annotations

import logging
import tkinter as tk
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageTk

from videosurveillance.interface.ecran_configuration import EcranConfiguration
from videosurveillance.interface.textes import lignes_etat, lignes_journal, texte_barre
from videosurveillance.orchestrateur import PERIODE_CYCLE_S

if TYPE_CHECKING:
    from videosurveillance.orchestrateur import EtatSysteme, Orchestrateur

journal = logging.getLogger(__name__)

LARGEUR_IMAGE, HAUTEUR_IMAGE = 640, 480
LARGEUR_PANNEAU = 480
"""Largeur des panneaux de droite en pixels ; les textes longs y passent à la ligne."""
LARGEUR_JOURNAL = 78
"""Largeur du journal en caractères : une ligne datée avec statuts courriel et SMS y tient en entier."""
_AUCUNE = object()
"""Trame affichée au départ : différente de None, pour que « Aucune image » soit dessiné au premier rappel."""
VERT_TITRE = "#c6e0b4"
GRIS_IMAGE = "#dddddd"


class EcranControle:
    def __init__(
        self, parent: tk.Misc, orchestrateur: Orchestrateur, *, maintenant: Callable[[], datetime] = datetime.now
    ) -> None:
        self.parent = parent
        self._maintenant = maintenant  # injectée par les tests : la date affichée dépend du jour courant
        self.orchestrateur = orchestrateur
        self.conversions = 0
        self._rappel: str | None = None
        self._ferme = False
        self._trame_affichee: Any = _AUCUNE
        self._photo: ImageTk.PhotoImage | None = None
        self._lignes_affichees: list[str] = []
        self.ecran_configuration: EcranConfiguration | None = None
        self._construire()

    def _construire(self) -> None:
        cadre = tk.Frame(self.parent, padx=10, pady=10)
        cadre.pack(fill="both", expand=True)
        titre = tk.Label(
            cadre, text="Vidéosurveillance : écran de contrôle", bg=VERT_TITRE, font=("Segoe UI", 12, "bold"), pady=6
        )
        titre.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))

        self.canvas = tk.Canvas(
            cadre, width=LARGEUR_IMAGE, height=HAUTEUR_IMAGE, bg=GRIS_IMAGE, highlightthickness=1,
            highlightbackground="#444444",
        )  # fmt: skip
        self.canvas.grid(row=1, column=0, rowspan=2, sticky="nw")

        panneau_etat = tk.LabelFrame(cadre, text="État", padx=8, pady=8)
        panneau_etat.grid(row=1, column=1, sticky="new", padx=(10, 0))
        self.etiquette_etat = tk.Label(panneau_etat, justify="left", anchor="nw", wraplength=LARGEUR_PANNEAU)
        self.etiquette_etat.pack(fill="x")

        panneau_journal = tk.LabelFrame(cadre, text="Journal des alertes", padx=8, pady=8)
        panneau_journal.grid(row=2, column=1, sticky="nsew", padx=(10, 0), pady=(10, 0))
        self.liste_journal = tk.Listbox(panneau_journal, width=LARGEUR_JOURNAL, height=14, activestyle="none")
        self.liste_journal.pack(fill="both", expand=True)

        boutons = tk.Frame(cadre)
        boutons.grid(row=3, column=0, sticky="w", pady=10)
        self.bouton_demarrer = tk.Button(boutons, text="Démarrer", width=16, command=self.orchestrateur.demarrer)
        self.bouton_arreter = tk.Button(boutons, text="Arrêter", width=16, command=self.orchestrateur.arreter)
        self.bouton_configuration = tk.Button(
            boutons, text="Configuration", width=16, command=self.ouvrir_configuration
        )
        self.bouton_tester = tk.Button(
            boutons, text="Tester l'alerte", width=16, command=self.orchestrateur.tester_alerte
        )
        for bouton in (self.bouton_demarrer, self.bouton_arreter, self.bouton_configuration, self.bouton_tester):
            bouton.pack(side="left", padx=(0, 10))

        self.barre = tk.Label(
            cadre, anchor="w", justify="left", relief="sunken", bd=1, padx=6, pady=4,
            wraplength=LARGEUR_IMAGE + LARGEUR_PANNEAU,
        )  # fmt: skip
        self.barre.grid(row=4, column=0, columnspan=2, sticky="ew")

    def rafraichir(self) -> None:
        """Fait avancer l'Orchestrateur, affiche son état, puis se replanifie, même après une erreur."""
        if self._ferme:
            return
        try:
            self.orchestrateur.cycle()
            self._afficher(self.orchestrateur.etat())
        except Exception as erreur:
            journal.exception("Erreur pendant le rafraîchissement de l'écran de contrôle")
            self.barre.configure(text=f"Erreur d'affichage : {type(erreur).__name__} ({erreur})")
        finally:
            self._rappel = self.parent.after(int(PERIODE_CYCLE_S * 1000), self.rafraichir)

    def fermer(self) -> None:
        """Annule le rafraîchissement planifié ; à appeler avant de détruire la fenêtre."""
        self._ferme = True
        if self._rappel is not None:
            self.parent.after_cancel(self._rappel)
            self._rappel = None

    def _afficher(self, etat: EtatSysteme) -> None:
        self._afficher_image(etat)
        self._afficher_zones(etat)
        self.etiquette_etat.configure(text="\n".join(lignes_etat(etat)))
        lignes = lignes_journal(etat.journal, etat.changements_camera, self._maintenant())
        if lignes != self._lignes_affichees:  # évite de perdre le défilement de la liste à chaque rappel
            self.liste_journal.delete(0, "end")
            self.liste_journal.insert("end", *lignes)
            self._lignes_affichees = lignes
        self.barre.configure(text=texte_barre(etat))
        demarrable = not etat.active and not etat.arret_en_cours
        self.bouton_demarrer.configure(state="normal" if demarrable else "disabled")
        self.bouton_arreter.configure(state="normal" if etat.active else "disabled")

    def ouvrir_configuration(self) -> None:
        """Ouvre l'écran de configuration, ou ramène au premier plan celui qui est déjà ouvert."""
        if self.ecran_configuration is not None:
            self.ecran_configuration.fenetre.deiconify()
            self.ecran_configuration.fenetre.lift()
            return
        self.ecran_configuration = EcranConfiguration(
            self.parent, self.orchestrateur, a_la_fermeture=self._configuration_fermee
        )

    def _configuration_fermee(self) -> None:
        self.ecran_configuration = None

    def _afficher_image(self, etat: EtatSysteme) -> None:
        trame = etat.derniere_trame
        if trame is self._trame_affichee:
            return
        self._trame_affichee = trame
        self.canvas.delete("image", "vide")
        if trame is None:
            self._photo = None
            self.canvas.create_text(
                LARGEUR_IMAGE // 2, HAUTEUR_IMAGE // 2, text="Aucune image", fill="#555555", tags="vide"
            )
            return
        # Une seule PhotoImage gardée : l'ancienne est libérée au remplacement (ENF-F3).
        self._photo = ImageTk.PhotoImage(Image.fromarray(trame.image), master=self.canvas)
        self.canvas.create_image(0, 0, anchor="nw", image=self._photo, tags="image")
        self.canvas.tag_lower("image")
        self.conversions += 1

    def _afficher_zones(self, etat: EtatSysteme) -> None:
        self.canvas.delete("zone", "exclue", "exclue_texte")
        if etat.configuration is not None:
            for x, y, largeur, hauteur in etat.configuration.detection.zones_exclues:
                self.canvas.create_rectangle(
                    x, y, x + largeur, y + hauteur, outline="#666666", dash=(4, 2), tags="exclue"
                )
                self.canvas.create_text(
                    x + 4, y + 2, text="zone exclue", anchor="nw", fill="#444444", tags="exclue_texte"
                )
        for zone in etat.zones:
            self.canvas.create_rectangle(
                zone.x, zone.y, zone.x + zone.largeur, zone.y + zone.hauteur, outline="red", width=3, tags="zone"
            )
