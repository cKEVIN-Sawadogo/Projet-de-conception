"""Tests de l'écran de configuration avec une vraie fenêtre Tk et un faux Orchestrateur."""

import tkinter as tk
from tkinter import ttk

import pytest

from tests.doublures import banc
from videosurveillance.configuration import Configuration, ErreurChamp, ParametresDetection, Secrets, vers_dict
from videosurveillance.interface.ecran_configuration import EcranConfiguration
from videosurveillance.interface.formulaire import CHEMIN_ZONES, ONGLETS, vers_textes
from videosurveillance.orchestrateur import EtatSysteme

COURANTE = Configuration(
    nom_camera="Hall",
    detection=ParametresDetection(cadence=1.5, zones_exclues=((0, 0, 200, 30),)),
    destinataires_courriel=("a@b.ca", "c@d.ca"),
)

VUES = []


@pytest.fixture
def racine(fenetre_tk):
    yield fenetre_tk
    while VUES:
        vue = VUES.pop()
        if vue.fenetre.winfo_exists():
            vue.fenetre.destroy()


class FauxOrchestrateur:
    def __init__(self, configuration=COURANTE):
        self.configuration = configuration
        self.recus = []
        self.reponses = []

    def etat(self):
        return EtatSysteme(configuration=self.configuration)

    def appliquer_configuration(self, donnees):
        self.recus.append(donnees)
        return self.reponses.pop(0) if self.reponses else []


def ouvrir(racine, orchestrateur=None, **options):
    orchestrateur = orchestrateur or FauxOrchestrateur()
    vue = EcranConfiguration(racine, orchestrateur, **options)
    vue.fenetre.withdraw()
    VUES.append(vue)
    return vue, orchestrateur


def saisir(vue, chemin, texte):
    widget = vue.widgets[chemin]
    if isinstance(widget, tk.Text):
        widget.delete("1.0", "end")
        widget.insert("1.0", texte)
    else:
        widget.delete(0, "end")
        widget.insert(0, texte)


def onglet_courant(vue):
    return ONGLETS[vue.onglets.index("current")]


def textes_de(widget):
    """Tous les textes de la fenêtre : étiquettes, boutons, champs de saisie, zones de texte et listes."""
    textes = []
    if isinstance(widget, tk.Text):
        textes.append(widget.get("1.0", "end"))
    elif isinstance(widget, tk.Entry | ttk.Entry):
        textes.append(widget.get())
    else:
        for option in ("text", "values"):
            try:
                textes.append(str(widget.cget(option)))
            except tk.TclError:
                pass
    for enfant in widget.winfo_children():
        textes += textes_de(enfant)
    return textes


def test_valeurs_courantes_affichees(racine):
    vue, _ = ouvrir(racine)
    assert vue.widgets["camera.nom_camera"].get() == "Hall"
    assert vue.widgets["camera.cadence"].get() == "1,5"
    assert vue.widgets["alertes.destinataires_courriel"].get("1.0", "end-1c") == "a@b.ca\nc@d.ca"
    assert vue.widgets["camera.source"].get() == "Caméra (HTTP)"
    assert vue.valeurs() == vers_textes(vers_dict(COURANTE))
    assert vue.traceur.zones() == [[0, 0, 200, 30]]


def test_enregistrer_valide(racine):
    vue, orchestrateur = ouvrir(racine)
    saisir(vue, "camera.cadence", "2")
    vue.widgets["detection.mode"].set("Simple")
    vue.bouton_enregistrer.invoke()
    attendu = vers_dict(COURANTE)
    attendu["camera"]["cadence"] = 2.0
    attendu["detection"]["mode"] = "simple"
    assert orchestrateur.recus == [attendu]
    assert not vue.fenetre.winfo_exists()


def test_cadence_refusee(racine):
    vue, orchestrateur = ouvrir(racine)
    orchestrateur.reponses = [[ErreurChamp("camera.cadence", "La cadence doit être comprise entre 0,6 et 2.")]]
    vue.onglets.select(2)
    saisir(vue, "camera.cadence", "5")
    vue.bouton_enregistrer.invoke()
    assert vue.fenetre.winfo_exists()
    assert vue.etiquettes_erreur["camera.cadence"]["text"] == "La cadence doit être comprise entre 0,6 et 2."
    assert vue.etiquettes_erreur["camera.nom_camera"]["text"] == ""
    assert onglet_courant(vue) == "camera"


def test_erreur_onglet_alertes(racine):
    vue, orchestrateur = ouvrir(racine)
    orchestrateur.reponses = [[ErreurChamp("alertes.destinataires_courriel", "Adresse de courriel invalide : x")]]
    vue.bouton_enregistrer.invoke()
    assert onglet_courant(vue) == "alertes"


def test_erreur_fichier_dans_le_message(racine):
    vue, orchestrateur = ouvrir(racine)
    orchestrateur.reponses = [[ErreurChamp("fichier", "Impossible d'enregistrer la configuration (OSError).")]]
    vue.bouton_enregistrer.invoke()
    assert vue.message["text"] == "Impossible d'enregistrer la configuration (OSError)."
    assert vue.fenetre.winfo_exists()


def test_erreurs_effacees_au_nouvel_essai(racine):
    vue, orchestrateur = ouvrir(racine)
    orchestrateur.reponses = [
        [ErreurChamp("camera.cadence", "Trop rapide."), ErreurChamp("fichier", "Disque plein.")],
        [ErreurChamp("camera.nom_camera", "Trop long.")],
    ]
    vue.bouton_enregistrer.invoke()
    vue.bouton_enregistrer.invoke()
    assert vue.etiquettes_erreur["camera.cadence"]["text"] == ""
    assert vue.etiquettes_erreur["camera.nom_camera"]["text"] == "Trop long."
    assert vue.message["text"] == ""


def test_erreur_de_zone_au_traceur(racine):
    vue, orchestrateur = ouvrir(racine)
    orchestrateur.reponses = [[ErreurChamp(CHEMIN_ZONES, "La zone 1 doit être un rectangle compris dans l'image.")]]
    vue.bouton_enregistrer.invoke()
    assert vue.traceur.erreur["text"] == "La zone 1 doit être un rectangle compris dans l'image."
    assert onglet_courant(vue) == "detection"


def test_annuler(racine):
    vue, orchestrateur = ouvrir(racine)
    saisir(vue, "camera.cadence", "2")
    vue.bouton_annuler.invoke()
    assert orchestrateur.recus == []
    assert not vue.fenetre.winfo_exists()


def test_valeurs_par_defaut(racine):
    vue, orchestrateur = ouvrir(racine)
    saisir(vue, "camera.cadence", "2")
    vue.bouton_defaut.invoke()
    assert vue.valeurs() == vers_textes(vers_dict(Configuration()))
    assert vue.traceur.zones() == []
    assert orchestrateur.recus == []
    assert vue.fenetre.winfo_exists()


def test_croix_relache_le_grab(racine):
    fermetures = []
    vue, orchestrateur = ouvrir(racine, a_la_fermeture=lambda: fermetures.append(1))
    vue.fenetre.deiconify()
    vue.fenetre.update()
    vue.saisir_le_focus()
    assert vue.fenetre.grab_current() is not None
    vue.fenetre.tk.call(vue.fenetre.protocol("WM_DELETE_WINDOW"))
    assert not vue.fenetre.winfo_exists()
    assert racine.grab_current() is None
    assert fermetures == [1]
    assert orchestrateur.recus == []


def test_taille_de_la_fenetre(racine):
    vue, _ = ouvrir(racine)
    vue.fenetre.update_idletasks()
    assert vue.fenetre.winfo_reqwidth() <= 1280
    # 720 px d'écran moins la barre de titre et la barre des tâches de Windows.
    assert vue.fenetre.winfo_reqheight() <= 640


def test_aucun_secret_affiche(racine, tmp_path):
    secrets = Secrets(
        utilisateur_camera="SECRET-cam-u", mot_de_passe_camera="SECRET-cam-p", utilisateur_smtp="SECRET-smtp-u",
        mot_de_passe_smtp="SECRET-smtp-p", twilio_sid="SECRET-sid", twilio_jeton="SECRET-jeton",
        twilio_numero="SECRET-numero",
    )  # fmt: skip
    b = banc(tmp_path, COURANTE, secrets=secrets)
    try:
        vue, _ = ouvrir(racine, b.orchestrateur)
        textes = textes_de(vue.fenetre)
        assert "Hall" in textes  # la fenêtre montre bien la configuration du vrai Orchestrateur
        assert not [t for t in textes if "SECRET" in t]
    finally:
        b.orchestrateur.fermer()


def test_valeurs_par_defaut_efface_les_erreurs(racine):
    vue, orchestrateur = ouvrir(racine)
    orchestrateur.reponses = [
        [
            ErreurChamp("camera.cadence", "Trop rapide."),
            ErreurChamp(CHEMIN_ZONES, "Zone 1."),
            ErreurChamp("fichier", "Disque plein."),
        ]
    ]
    vue.bouton_enregistrer.invoke()
    vue.bouton_defaut.invoke()
    assert vue.etiquettes_erreur["camera.cadence"]["text"] == ""
    assert vue.traceur.erreur["text"] == ""
    assert vue.message["text"] == ""


def test_molette_sans_effet_sur_les_listes(racine):
    vue, _ = ouvrir(racine)
    for chemin in ("camera.source", "detection.mode", "alertes.port_smtp"):
        assert vue.widgets[chemin].bind("<MouseWheel>")


def test_cadence_hors_bornes_avec_le_vrai_orchestrateur(racine, tmp_path):
    b = banc(tmp_path, COURANTE)
    try:
        vue, _ = ouvrir(racine, b.orchestrateur)
        saisir(vue, "camera.cadence", "2,5")
        vue.onglets.select(2)
        vue.bouton_enregistrer.invoke()
        assert vue.fenetre.winfo_exists()
        assert vue.etiquettes_erreur["camera.cadence"]["text"]
        assert onglet_courant(vue) == "camera"
        assert b.orchestrateur.configuration.detection.cadence == 1.5
        saisir(vue, "camera.cadence", "")
        vue.bouton_enregistrer.invoke()
        assert vue.etiquettes_erreur["camera.cadence"]["text"] == "Entrez un nombre."
    finally:
        b.orchestrateur.fermer()
