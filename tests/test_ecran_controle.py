"""Tests de l'écran de contrôle avec une vraie fenêtre Tk cachée et un faux Orchestrateur."""

import time
import tkinter as tk
from datetime import datetime
from tkinter import font as tkfont

import numpy as np
import pytest

from tests.doublures import banc
from videosurveillance.configuration import Configuration, ParametresDetection, Secrets
from videosurveillance.interface.ecran_controle import EcranControle
from videosurveillance.journal import LigneJournal
from videosurveillance.messages import TrameImage, Zone
from videosurveillance.orchestrateur import EtatSysteme

HEURE = datetime(2026, 12, 12, 14, 2, 31)


ECRANS = []
"""Écrans créés par le test en cours ; fermés à la fin pour ne laisser aucun rappel planifié."""


@pytest.fixture
def racine(fenetre_tk):
    yield fenetre_tk
    while ECRANS:
        ECRANS.pop().fermer()


class Ecran(EcranControle):
    """Écran dont l'horloge est fixée au jour de HEURE : les textes du journal ne dépendent pas du jour du test."""

    def __init__(self, *args):
        super().__init__(*args, maintenant=lambda: HEURE.replace(hour=15))
        ECRANS.append(self)


class FauxOrchestrateur:
    def __init__(self, etat=None):
        self.etat_courant = etat or EtatSysteme(configuration=Configuration())
        self.appels = {"demarrer": 0, "arreter": 0, "tester_alerte": 0, "cycle": 0}
        self.erreur_cycle = None

    def demarrer(self):
        self.appels["demarrer"] += 1

    def arreter(self):
        self.appels["arreter"] += 1

    def tester_alerte(self):
        self.appels["tester_alerte"] += 1

    def cycle(self):
        self.appels["cycle"] += 1
        if self.erreur_cycle is not None:
            raise self.erreur_cycle

    def etat(self):
        return self.etat_courant

    def appliquer_configuration(self, donnees):
        return []


def trame(numero=1, forme=(480, 640, 3)):
    return TrameImage(numero, HEURE, np.full(forme, 100, np.uint8))


def ecran(racine, etat=None):
    orchestrateur = FauxOrchestrateur(etat)
    vue = Ecran(racine, orchestrateur)
    vue.rafraichir()
    return vue, orchestrateur


def textes_affiches(widget):
    """Tous les textes visibles sous un widget : étiquettes, boutons, listes et textes du canvas."""
    textes = []
    if isinstance(widget, tk.Listbox):
        textes += list(widget.get(0, "end"))
    elif isinstance(widget, tk.Canvas):
        textes += [widget.itemcget(i, "text") for i in widget.find_all() if widget.type(i) == "text"]
    else:
        try:
            textes.append(str(widget.cget("text")))
        except tk.TclError:
            pass
    for enfant in widget.winfo_children():
        textes += textes_affiches(enfant)
    return textes


def test_boutons_appellent_l_orchestrateur(racine):
    vue, orchestrateur = ecran(racine, EtatSysteme(active=True, configuration=Configuration()))
    vue.bouton_arreter.invoke()
    vue.bouton_tester.invoke()
    orchestrateur.etat_courant = EtatSysteme(configuration=Configuration())
    vue.rafraichir()
    vue.bouton_demarrer.invoke()
    assert orchestrateur.appels["demarrer"] == 1
    assert orchestrateur.appels["arreter"] == 1
    assert orchestrateur.appels["tester_alerte"] == 1


def test_etat_des_boutons(racine):
    vue, orchestrateur = ecran(racine)
    etats = lambda: (str(vue.bouton_demarrer["state"]), str(vue.bouton_arreter["state"]))  # noqa: E731
    assert etats() == ("normal", "disabled")
    orchestrateur.etat_courant = EtatSysteme(active=True)
    vue.rafraichir()
    assert etats() == ("disabled", "normal")
    orchestrateur.etat_courant = EtatSysteme(arret_en_cours=True)
    vue.rafraichir()
    assert etats() == ("disabled", "disabled")
    assert str(vue.bouton_configuration["state"]) == "normal"


def test_zones_dessinees(racine):
    zones = (Zone(10, 20, 30, 40, 1200), Zone(100, 100, 5, 5, 25))
    vue, _ = ecran(racine, EtatSysteme(derniere_trame=trame(), zones=zones))
    rectangles = vue.canvas.find_withtag("zone")
    assert [vue.canvas.coords(r) for r in rectangles] == [[10, 20, 40, 60], [100, 100, 105, 105]]
    assert all(vue.canvas.itemcget(r, "outline") == "red" for r in rectangles)


def test_zones_exclues_dessinees(racine):
    configuration = Configuration(detection=ParametresDetection(zones_exclues=((0, 0, 200, 30),)))
    vue, _ = ecran(racine, EtatSysteme(configuration=configuration))
    [rectangle] = vue.canvas.find_withtag("exclue")
    assert vue.canvas.coords(rectangle) == [0, 0, 200, 30]


def test_image_convertie_si_nouvelle_trame(racine):
    image = trame(1)
    vue, orchestrateur = ecran(racine, EtatSysteme(derniere_trame=image))
    vue.rafraichir()
    vue.rafraichir()
    assert vue.conversions == 1
    orchestrateur.etat_courant = EtatSysteme(derniere_trame=trame(2))
    vue.rafraichir()
    assert vue.conversions == 2


def test_petite_image(racine):
    petite = EtatSysteme(derniere_trame=trame(forme=(240, 320, 3)), zones=(Zone(10, 10, 20, 20, 400),))
    vue, _ = ecran(racine, petite)
    [image] = vue.canvas.find_withtag("image")
    assert vue.canvas.coords(image) == [0, 0]
    assert vue.canvas.itemcget(image, "anchor") == "nw"
    [rectangle] = vue.canvas.find_withtag("zone")
    assert vue.canvas.coords(rectangle) == [10, 10, 30, 30]


def test_image_grise(racine):
    vue, _ = ecran(racine, EtatSysteme(derniere_trame=trame(forme=(480, 640))))
    assert vue.conversions == 1
    assert "Erreur" not in vue.barre["text"]


def test_textes_affiches(racine):
    ligne = LigneJournal(1, HEURE, 2, "envoyé", "")
    vue, _ = ecran(racine, EtatSysteme(etat_camera="en_ligne", journal=(ligne,), message="Configuration enregistrée."))
    assert "Caméra : en ligne" in vue.etiquette_etat["text"]
    assert "14:02:31  Mouvement, 2 zones (courriel envoyé)" in vue.liste_journal.get(0, "end")
    assert vue.barre["text"] == "Configuration enregistrée."


def test_textes_longs(racine):
    long = "x" * 300
    ligne = LigneJournal(1, HEURE, 2, long, long)
    vue, _ = ecran(racine, EtatSysteme(journal=(ligne,), moteur=long, message=long))
    racine.update_idletasks()
    assert racine.winfo_reqwidth() <= 1280


def test_aucun_secret_affiche(racine, tmp_path):
    secrets = Secrets(
        utilisateur_camera="SECRET-cam-u", mot_de_passe_camera="SECRET-cam-p", utilisateur_smtp="SECRET-smtp-u",
        mot_de_passe_smtp="SECRET-smtp-p", twilio_sid="SECRET-sid", twilio_jeton="SECRET-jeton",
        twilio_numero="SECRET-numero",
    )
    b = banc(tmp_path, secrets=secrets)
    b.orchestrateur.demarrer()
    vue = Ecran(racine, b.orchestrateur)
    vue.rafraichir()
    assert not [t for t in textes_affiches(racine) if "SECRET" in t]


def test_exception_dans_cycle(racine):
    orchestrateur = FauxOrchestrateur()
    orchestrateur.erreur_cycle = RuntimeError("panne")
    vue = Ecran(racine, orchestrateur)
    vue.rafraichir()
    assert vue.barre["text"].startswith("Erreur d'affichage")
    assert vue._rappel in racine.tk.call("after", "info")


def test_rafraichir_rapide(racine):
    vue, orchestrateur = ecran(racine)
    for numero in range(1, 6):
        orchestrateur.etat_courant = EtatSysteme(derniere_trame=trame(numero), zones=(Zone(1, 1, 50, 50, 2500),))
        debut = time.perf_counter()
        vue.rafraichir()
        racine.update_idletasks()
        assert time.perf_counter() - debut < 0.5


def test_fermer_annule_le_rappel(racine):
    vue, _ = ecran(racine)
    rappel = vue._rappel
    vue.fermer()
    assert rappel not in racine.tk.call("after", "info")
    racine.destroy()
    racine.update()


def test_aucune_image_au_demarrage(racine):
    vue, _ = ecran(racine)
    textes = [vue.canvas.itemcget(i, "text") for i in vue.canvas.find_withtag("vide")]
    assert textes == ["Aucune image"]


def test_ligne_type_entierement_visible(racine):
    ligne = LigneJournal(1, datetime(2026, 12, 1, 14, 1, 12), 2, "en attente", "en attente")
    vue, _ = ecran(racine, EtatSysteme(journal=(ligne,)))
    texte = vue.liste_journal.get(0)
    assert texte.startswith("1 déc. 14:01:12  Mouvement")
    # Tk donne à une Listbox de n caractères la largeur de n fois le caractère « 0 » de sa police.
    police = tkfont.Font(root=racine, font=vue.liste_journal.cget("font"))
    assert police.measure(texte) <= int(vue.liste_journal.cget("width")) * police.measure("0")


def fenetres_configuration(racine):
    return [f for f in racine.winfo_children() if isinstance(f, tk.Toplevel)]


def test_bouton_configuration_ouvre_une_seule_fenetre(racine):
    vue, _ = ecran(racine)
    vue.bouton_configuration.invoke()
    vue.ecran_configuration.fenetre.withdraw()
    vue.bouton_configuration.invoke()
    assert len(fenetres_configuration(racine)) == 1
    vue.ecran_configuration.bouton_annuler.invoke()
    assert vue.ecran_configuration is None
    assert fenetres_configuration(racine) == []


def test_configuration_enregistree_ferme_la_fenetre(racine):
    vue, _ = ecran(racine)
    vue.bouton_configuration.invoke()
    vue.ecran_configuration.fenetre.withdraw()
    vue.ecran_configuration.bouton_enregistrer.invoke()
    assert vue.ecran_configuration is None
    vue.bouton_configuration.invoke()
    assert len(fenetres_configuration(racine)) == 1
    vue.ecran_configuration.annuler()
