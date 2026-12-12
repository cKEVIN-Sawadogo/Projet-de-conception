"""Écran de configuration : onglets Caméra, Détection et Alertes ; erreurs affichées champ par champ (EF-13).

Conforme au CU1 : les valeurs courantes sont affichées, Enregistrer passe par Orchestrateur.appliquer_configuration,
qui valide, enregistre et applique sans redémarrage ; Annuler ne change rien ; Valeurs par défaut remplit les champs
sans rien enregistrer. La fenêtre ne lit que la Configuration, qui ne contient aucun secret (ENF-S1).
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import TYPE_CHECKING, Any

from videosurveillance.configuration import Configuration, vers_dict
from videosurveillance.interface.formulaire import (
    CHAMPS,
    CHEMIN_ZONES,
    LIBELLES_ONGLETS,
    ONGLETS,
    Champ,
    depuis_textes,
    erreurs_par_champ,
    vers_textes,
)
from videosurveillance.interface.traceur_zones import TraceurZones

if TYPE_CHECKING:
    from videosurveillance.orchestrateur import Orchestrateur

VERT_TITRE = "#c6e0b4"
ROUGE_ERREUR = "#b00000"
LARGEUR_CHAMP = 34
"""Largeur des champs de saisie en caractères."""
LARGEUR_LIBELLE = 260
"""Largeur des libellés en pixels ; un libellé plus long passe à la ligne."""


class EcranConfiguration:
    def __init__(
        self, parent: tk.Misc, orchestrateur: Orchestrateur, *, a_la_fermeture: Callable[[], None] | None = None
    ) -> None:
        self.orchestrateur = orchestrateur
        self._a_la_fermeture = a_la_fermeture
        etat = orchestrateur.etat()
        configuration = etat.configuration or Configuration()

        self.fenetre = tk.Toplevel(parent)
        self.fenetre.title("Vidéosurveillance : configuration")
        self.fenetre.transient(parent.winfo_toplevel())
        self.fenetre.protocol("WM_DELETE_WINDOW", self.annuler)
        self.widgets: dict[str, Any] = {}
        self.etiquettes_erreur: dict[str, tk.Label] = {}
        self._cases: dict[str, tk.BooleanVar] = {}
        self._cadres: dict[str, tk.Frame] = {}
        self._construire(etat.derniere_trame)
        self._remplir(configuration)
        self.fenetre.after_idle(self.saisir_le_focus)

    def _construire(self, trame: Any) -> None:
        cadre = tk.Frame(self.fenetre, padx=10, pady=6)
        cadre.pack(fill="both", expand=True)
        tk.Label(
            cadre, text="Vidéosurveillance : configuration", bg=VERT_TITRE, font=("Segoe UI", 12, "bold"), pady=4
        ).pack(fill="x", pady=(0, 6))

        self.onglets = ttk.Notebook(cadre)
        self.onglets.pack(fill="both", expand=True)
        for onglet in ONGLETS:
            page = tk.Frame(self.onglets, padx=10, pady=6)
            self.onglets.add(page, text=LIBELLES_ONGLETS[onglet])
            champs = tk.Frame(page)
            champs.grid(row=0, column=0, sticky="nw")
            self._cadres[onglet] = page
            ligne = 0
            for champ in (c for c in CHAMPS if c.onglet == onglet):
                self._ajouter_champ(champs, champ, ligne)
                ligne += 2
        self.traceur = TraceurZones(self._cadres["detection"], trame)
        self.traceur.grid(row=0, column=1, sticky="nw", padx=(16, 0))

        bas = tk.Frame(cadre)
        bas.pack(fill="x", pady=(8, 0))
        boutons = tk.Frame(bas)
        boutons.pack(side="right")
        self.message = tk.Label(bas, text="", fg=ROUGE_ERREUR, anchor="w", justify="left", wraplength=700)
        self.message.pack(side="left", fill="x", expand=True)
        self.bouton_enregistrer = tk.Button(boutons, text="Enregistrer", width=16, command=self.enregistrer)
        self.bouton_annuler = tk.Button(boutons, text="Annuler", width=16, command=self.annuler)
        self.bouton_defaut = tk.Button(boutons, text="Valeurs par défaut", width=18, command=self.valeurs_par_defaut)
        for bouton in (self.bouton_enregistrer, self.bouton_annuler, self.bouton_defaut):
            bouton.pack(side="left", padx=(8, 0))

    def _ajouter_champ(self, parent: tk.Frame, champ: Champ, ligne: int) -> None:
        libelle = tk.Label(parent, text=champ.libelle, anchor="w", justify="left", wraplength=LARGEUR_LIBELLE)
        libelle.grid(row=ligne, column=0, sticky="nw", padx=(0, 10), pady=(4, 0))
        widget: Any
        if champ.genre == "choix":
            widget = ttk.Combobox(
                parent, values=[texte for _, texte in champ.choix], state="readonly", width=LARGEUR_CHAMP - 2
            )
            # La molette ne change pas la valeur : un défilement au-dessus de la liste passerait inaperçu.
            widget.bind("<MouseWheel>", lambda _evenement: "break")
        elif champ.genre == "case":
            variable = tk.BooleanVar(master=parent)
            self._cases[champ.chemin] = variable
            widget = tk.Checkbutton(parent, variable=variable)
        elif champ.genre == "liste":
            widget = tk.Text(parent, width=LARGEUR_CHAMP, height=3)
        else:
            widget = tk.Entry(parent, width=LARGEUR_CHAMP)
        widget.grid(row=ligne, column=1, sticky="w", pady=(4, 0))
        erreur = tk.Label(parent, text="", fg=ROUGE_ERREUR, anchor="w", justify="left", wraplength=LARGEUR_LIBELLE)
        erreur.grid(row=ligne + 1, column=1, sticky="w")
        self.widgets[champ.chemin] = widget
        self.etiquettes_erreur[champ.chemin] = erreur

    def _remplir(self, configuration: Configuration) -> None:
        textes = vers_textes(vers_dict(configuration))
        for champ in CHAMPS:
            valeur, widget = textes[champ.chemin], self.widgets[champ.chemin]
            if champ.genre == "choix":
                widget.set(dict(champ.choix).get(valeur, str(valeur)))
            elif champ.genre == "case":
                self._cases[champ.chemin].set(bool(valeur))
            elif champ.genre == "liste":
                widget.delete("1.0", "end")
                widget.insert("1.0", valeur)
            else:
                widget.delete(0, "end")
                widget.insert(0, valeur)
        self.traceur.definir(configuration.detection.zones_exclues)

    def valeurs(self) -> dict[str, Any]:
        """Valeurs saisies, par chemin, sous la forme de vers_textes."""
        valeurs: dict[str, Any] = {}
        for champ in CHAMPS:
            widget = self.widgets[champ.chemin]
            if champ.genre == "choix":
                par_texte = {texte: valeur for valeur, texte in champ.choix}
                valeurs[champ.chemin] = par_texte.get(widget.get(), widget.get())
            elif champ.genre == "case":
                valeurs[champ.chemin] = self._cases[champ.chemin].get()
            elif champ.genre == "liste":
                valeurs[champ.chemin] = widget.get("1.0", "end-1c")
            else:
                valeurs[champ.chemin] = widget.get()
        return valeurs

    def enregistrer(self) -> None:
        """Passe les valeurs saisies à Orchestrateur.appliquer_configuration et affiche les erreurs."""
        erreurs = self.orchestrateur.appliquer_configuration(depuis_textes(self.valeurs(), self.traceur.zones()))
        if not erreurs:
            self._fermer()
            return
        par_champ, generales = erreurs_par_champ(erreurs)
        self._afficher_erreurs(par_champ, generales)
        premier = next((chemin for chemin in (e.champ for e in erreurs) if chemin in par_champ), None)
        if premier is not None:
            self.onglets.select(self._cadres[premier.split(".")[0]])

    def _afficher_erreurs(self, par_champ: dict[str, str], generales: list[str]) -> None:
        for chemin, etiquette in self.etiquettes_erreur.items():
            etiquette.configure(text=par_champ.get(chemin, ""))
        self.traceur.afficher_erreur(par_champ.get(CHEMIN_ZONES, ""))
        self.message.configure(text="\n".join(generales))

    def annuler(self) -> None:
        """Ferme sans rien changer (CU1, 4a)."""
        self._fermer()

    def valeurs_par_defaut(self) -> None:
        """Remplit les champs avec les valeurs par défaut ; rien n'est enregistré avant Enregistrer (CU1, 3a)."""
        self._remplir(Configuration())
        self._afficher_erreurs({}, [])

    def saisir_le_focus(self) -> None:
        """Rend la fenêtre modale ; sans effet tant qu'elle n'est pas affichée."""
        if not self.fenetre.winfo_exists():
            return
        try:
            self.fenetre.grab_set()
            self.fenetre.focus_set()
        except tk.TclError:
            pass  # fenêtre pas encore visible : elle reste utilisable sans être modale

    def _fermer(self) -> None:
        try:
            self.fenetre.grab_release()
        except tk.TclError:
            pass
        self.fenetre.destroy()
        if self._a_la_fermeture is not None:
            self._a_la_fermeture()
