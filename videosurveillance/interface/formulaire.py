"""Champs de l'écran de configuration et conversions entre les valeurs saisies et le format de valider().

Ce module n'utilise pas Tkinter : la table CHAMPS décrit chaque champ une seule fois, et l'écran en tire ses widgets.
"""

import re
from dataclasses import dataclass
from typing import Any

from videosurveillance.configuration import ErreurChamp

ONGLETS = ("camera", "detection", "alertes")
LIBELLES_ONGLETS = {"camera": "Caméra", "detection": "Détection", "alertes": "Alertes"}
CHEMIN_ZONES = "detection.zones_exclues"
"""Les zones exclues ne sont pas un champ de la table : le traceur de zones les tient."""


@dataclass(frozen=True)
class Champ:
    """Un champ du formulaire : chemin dans le fichier TOML (table.champ), libellé affiché et genre de widget.

    genre vaut texte, entier, nombre, choix, case, liste ou resolution. choix associe chaque valeur à son libellé.
    """

    chemin: str
    libelle: str
    genre: str
    choix: tuple[tuple[Any, str], ...] = ()

    @property
    def onglet(self) -> str:
        return self.chemin.split(".")[0]


CHAMPS = (
    Champ(
        "camera.source", "Source des images", "choix", (("http", "Caméra (HTTP)"), ("fichiers", "Séquence enregistrée"))
    ),
    Champ("camera.adresse_camera", "Adresse (URL) de la caméra", "texte"),
    Champ("camera.dossier_sequence", "Dossier de la séquence enregistrée", "texte"),
    Champ("camera.nom_camera", "Nom de la caméra (30 caractères au plus)", "texte"),
    Champ("camera.cadence", "Cadence d'acquisition (images/s), de 0,6 à 2", "nombre"),
    Champ("detection.mode", "Mode de détection", "choix", (("gaussienne", "Gaussienne"), ("simple", "Simple"))),
    Champ("detection.seuil_fixe", "Seuil en mode simple, de 1 à 255", "entier"),
    Champ("detection.aire_minimale", "Aire minimale (pixels)", "entier"),
    Champ("detection.n_images", "Images de confirmation, de 1 à 5", "entier"),
    Champ("detection.tau_s", "Constante de temps du fond (s)", "nombre"),
    Champ("detection.resolution_traitement", "Résolution de traitement (largeur x hauteur)", "resolution"),
    Champ("detection.preference_moteur", "Moteur de calcul préféré", "choix", (("gpu", "GPU"), ("cpu", "CPU"))),
    Champ("alertes.destinataires_courriel", "Destinataires des courriels (un par ligne)", "liste"),
    Champ("alertes.destinataires_sms", "Destinataires des SMS (un numéro par ligne)", "liste"),
    Champ("alertes.sms_actif", "Envoyer aussi un SMS", "case"),
    Champ("alertes.refroidissement_s", "Période de refroidissement (s), de 0 à 3 600", "nombre"),
    Champ("alertes.conservation_jours", "Conservation des images (jours), de 1 à 30", "entier"),
    Champ("alertes.serveur_smtp", "Serveur SMTP", "texte"),
    Champ("alertes.port_smtp", "Port SMTP", "choix", ((465, "465 (TLS)"), (587, "587 (STARTTLS)"))),
)

_ENTIER = re.compile(r"[+-]?\d+")
_RESOLUTION = re.compile(r"(\d+)\s*[xX×]\s*(\d+)")
_SEPARATEURS = re.compile(r"[,;\n]")


def _lire(donnees: dict[str, Any], chemin: str) -> Any:
    table, cle = chemin.split(".")
    return donnees[table][cle]


def vers_textes(donnees: dict[str, Any]) -> dict[str, Any]:
    """Valeurs à afficher, par chemin : nombres avec virgule décimale, listes une valeur par ligne."""
    textes: dict[str, Any] = {}
    for champ in CHAMPS:
        valeur = _lire(donnees, champ.chemin)
        if champ.genre == "nombre":
            textes[champ.chemin] = str(valeur).replace(".", ",")
        elif champ.genre == "entier":
            textes[champ.chemin] = str(valeur)
        elif champ.genre == "liste":
            textes[champ.chemin] = "\n".join(valeur)
        elif champ.genre == "resolution":
            textes[champ.chemin] = f"{valeur[0]} x {valeur[1]}"
        else:
            textes[champ.chemin] = valeur
    return textes


def _convertir(champ: Champ, valeur: Any) -> Any:
    """Convertit une saisie ; une saisie qui ne se convertit pas passe telle quelle, et valider() la refuse."""
    if champ.genre == "nombre":
        texte = str(valeur).strip().replace(",", ".")
        try:
            return float(texte)
        except ValueError:
            return valeur
    if champ.genre == "entier":
        texte = str(valeur).strip()
        return int(texte) if _ENTIER.fullmatch(texte) else valeur
    if champ.genre == "liste":
        return [element.strip() for element in _SEPARATEURS.split(str(valeur)) if element.strip()]
    if champ.genre == "resolution":
        correspondance = _RESOLUTION.fullmatch(str(valeur).strip())
        return [int(correspondance[1]), int(correspondance[2])] if correspondance else valeur
    if champ.genre == "texte":
        return str(valeur).strip()  # une espace collée ferait échouer la connexion au serveur SMTP
    return valeur


def depuis_textes(textes: dict[str, Any], zones: list[list[int]]) -> dict[str, dict[str, Any]]:
    """Inverse de vers_textes : donne le dictionnaire attendu par valider() et appliquer_configuration()."""
    donnees: dict[str, dict[str, Any]] = {onglet: {} for onglet in ONGLETS}
    for champ in CHAMPS:
        table, cle = champ.chemin.split(".")
        donnees[table][cle] = _convertir(champ, textes[champ.chemin])
    donnees["detection"]["zones_exclues"] = [list(zone) for zone in zones]
    return donnees


def erreurs_par_champ(erreurs: list[ErreurChamp]) -> tuple[dict[str, str], list[str]]:
    """Range les messages par chemin de champ (une ligne par erreur) ; les autres forment le message général."""
    connus = {champ.chemin for champ in CHAMPS} | {CHEMIN_ZONES}
    par_champ: dict[str, list[str]] = {}
    generales: list[str] = []
    for erreur in erreurs:
        if erreur.champ in connus:
            par_champ.setdefault(erreur.champ, []).append(erreur.message)
        else:
            generales.append(erreur.message)
    return {chemin: "\n".join(messages) for chemin, messages in par_champ.items()}, generales
