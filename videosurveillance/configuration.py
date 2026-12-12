"""Composant Configuration (document des composantes, 2.9).

Lit, valide et enregistre config.toml (tables [camera], [detection] et
[alertes]) ; lit les secrets à part dans .env (ENF-S1). Les valeurs par défaut
viennent de la spécification v1.2 ou sont des valeurs de conception proposées.
"""

from __future__ import annotations

import logging
import math
import os
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import tomli_w
from dotenv import dotenv_values

Rectangle = tuple[int, int, int, int]
"""Zone exclue : x, y, largeur, hauteur en pixels de l'image de la caméra."""

TAILLE_IMAGE = (640, 480)
"""Taille maximale des images reçues : l'Acquisition réduit les images plus grandes."""

REGLES_BORNES: dict[str, tuple[Literal["entier", "nombre"], float, float]] = {
    "camera.cadence": ("nombre", 0.6, 2.0),
    "detection.n_images": ("entier", 1, 5),
    "detection.seuil_fixe": ("entier", 1, 255),
    "detection.aire_minimale": ("entier", 1, TAILLE_IMAGE[0] * TAILLE_IMAGE[1]),
    "alertes.refroidissement_s": ("nombre", 0, 3600),
    "alertes.conservation_jours": ("entier", 1, 30),
}
"""Champs numériques bornés, désignés par leur chemin dans le fichier TOML (table.champ)."""

CHOIX: dict[str, tuple[str, ...]] = {
    "camera.source": ("http", "fichiers"),
    "detection.mode": ("gaussienne", "simple"),
    "detection.preference_moteur": ("gpu", "cpu"),
}

LONGUEUR_NOM_CAMERA_MAX = 30
"""Le nom de la caméra figure dans le SMS, qui doit tenir en un segment de 160 caractères."""

PORTS_SMTP = (465, 587)
"""Ports SMTP chiffrés (ENF-S2) : 465 en TLS dès la connexion, 587 en STARTTLS."""

TABLES = ("camera", "detection", "alertes")

_ABSENT = object()

journal = logging.getLogger(__name__)


@dataclass(frozen=True)
class ParametresDetection:
    """Sous-ensemble de la configuration dont le Calcul a besoin (2.6 et 2.9)."""

    cadence: float = 1.0
    mode: Literal["gaussienne", "simple"] = "gaussienne"
    seuil_fixe: int = 25
    aire_minimale: int = 500
    zones_exclues: tuple[Rectangle, ...] = ()
    resolution_traitement: tuple[int, int] = (320, 240)
    tau_s: float = 20.0


@dataclass(frozen=True)
class Configuration:
    """Configuration complète, sans aucun secret."""

    # [camera]
    source: Literal["http", "fichiers"] = "http"
    dossier_sequence: str = "sequences/demo"
    adresse_camera: str = ""
    nom_camera: str = "Camera du laboratoire"
    # [detection]
    detection: ParametresDetection = field(default_factory=ParametresDetection)
    n_images: int = 2
    preference_moteur: Literal["gpu", "cpu"] = "gpu"
    # [alertes]
    destinataires_courriel: tuple[str, ...] = ()
    destinataires_sms: tuple[str, ...] = ()
    sms_actif: bool = False
    refroidissement_s: float = 60.0
    conservation_jours: int = 7
    serveur_smtp: str = "smtp.gmail.com"
    port_smtp: int = 465


@dataclass(frozen=True)
class ErreurChamp:
    """Erreur de validation : champ fautif et message affiché à l'opérateur."""

    champ: str
    message: str


@dataclass(frozen=True)
class Secrets:
    """Identifiants lus dans .env ; exclus de repr pour ne jamais apparaître dans un journal."""

    utilisateur_camera: str = field(default="", repr=False)
    mot_de_passe_camera: str = field(default="", repr=False)
    utilisateur_smtp: str = field(default="", repr=False)
    mot_de_passe_smtp: str = field(default="", repr=False)
    twilio_sid: str = field(default="", repr=False)
    twilio_jeton: str = field(default="", repr=False)
    twilio_numero: str = field(default="", repr=False)


def vers_dict(configuration: Configuration) -> dict[str, dict[str, Any]]:
    """Met la configuration sous la forme du fichier TOML, avec des listes à la place des tuples."""
    detection = configuration.detection
    return {
        "camera": {
            "source": configuration.source,
            "dossier_sequence": configuration.dossier_sequence,
            "adresse_camera": configuration.adresse_camera,
            "nom_camera": configuration.nom_camera,
            "cadence": detection.cadence,
        },
        "detection": {
            "mode": detection.mode,
            "seuil_fixe": detection.seuil_fixe,
            "aire_minimale": detection.aire_minimale,
            "zones_exclues": [list(zone) for zone in detection.zones_exclues],
            "resolution_traitement": list(detection.resolution_traitement),
            "tau_s": detection.tau_s,
            "n_images": configuration.n_images,
            "preference_moteur": configuration.preference_moteur,
        },
        "alertes": {
            "destinataires_courriel": list(configuration.destinataires_courriel),
            "destinataires_sms": list(configuration.destinataires_sms),
            "sms_actif": configuration.sms_actif,
            "refroidissement_s": configuration.refroidissement_s,
            "conservation_jours": configuration.conservation_jours,
            "serveur_smtp": configuration.serveur_smtp,
            "port_smtp": configuration.port_smtp,
        },
    }


def depuis_dict(donnees: dict[str, dict[str, Any]]) -> Configuration:
    """Inverse de vers_dict ; donnees doit être complet et déjà validé."""
    camera, detection, alertes = (donnees[nom] for nom in TABLES)
    return Configuration(
        source=camera["source"],
        dossier_sequence=camera["dossier_sequence"],
        adresse_camera=camera["adresse_camera"],
        nom_camera=camera["nom_camera"],
        detection=ParametresDetection(
            cadence=float(camera["cadence"]),
            mode=detection["mode"],
            seuil_fixe=detection["seuil_fixe"],
            aire_minimale=detection["aire_minimale"],
            zones_exclues=tuple(tuple(zone) for zone in detection["zones_exclues"]),
            resolution_traitement=tuple(detection["resolution_traitement"]),
            tau_s=float(detection["tau_s"]),
        ),
        n_images=detection["n_images"],
        preference_moteur=detection["preference_moteur"],
        destinataires_courriel=tuple(alertes["destinataires_courriel"]),
        destinataires_sms=tuple(alertes["destinataires_sms"]),
        sms_actif=alertes["sms_actif"],
        refroidissement_s=float(alertes["refroidissement_s"]),
        conservation_jours=alertes["conservation_jours"],
        serveur_smtp=alertes["serveur_smtp"],
        port_smtp=alertes["port_smtp"],
    )


def charger_configuration(chemin: Path) -> Configuration:
    """Lit config.toml (tomllib) ; valeurs par défaut si le fichier est absent.

    Un fichier illisible ou une valeur hors limites donne aussi les valeurs par défaut :
    chaque erreur est journalisée et le fichier fautif reste intact pour examen.
    Les champs absents prennent leur valeur par défaut ; les clés inconnues sont ignorées.
    """
    defauts = Configuration()
    if not chemin.exists():
        return defauts
    try:
        # utf-8-sig accepte aussi un fichier enregistré par le Bloc-notes avec une marque d'ordre des octets.
        contenu = tomllib.loads(chemin.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as erreur:
        journal.error("Configuration illisible (%s) : %s ; valeurs par défaut utilisées", chemin, erreur)
        return defauts

    fusion = vers_dict(defauts)
    for nom_table, table in contenu.items():
        if nom_table not in fusion:
            journal.warning("Section inconnue [%s] ignorée dans %s", nom_table, chemin)
        elif not isinstance(table, dict):
            fusion[nom_table] = table
        else:
            for champ, valeur in table.items():
                if champ in fusion[nom_table]:
                    fusion[nom_table][champ] = valeur
                else:
                    journal.warning("Paramètre inconnu %s.%s ignoré dans %s", nom_table, champ, chemin)

    erreurs = valider(fusion, exiger_destinataire=False)
    if erreurs:
        for erreur in erreurs:
            journal.error("Configuration invalide (%s), %s : %s", chemin, erreur.champ, erreur.message)
        journal.error("Valeurs par défaut utilisées ; le fichier %s est conservé tel quel", chemin)
        return defauts
    return depuis_dict(fusion)


def _est_entier(valeur: Any) -> bool:
    return isinstance(valeur, int) and not isinstance(valeur, bool)


def _est_nombre(valeur: Any) -> bool:
    """Nombre fini : nan et l'infini, que float() accepte, sont refusés."""
    return isinstance(valeur, int | float) and not isinstance(valeur, bool) and math.isfinite(valeur)


def _en_francais(nombre: float) -> str:
    """Écrit un nombre avec la virgule décimale : 0.6 devient « 0,6 »."""
    return f"{nombre:g}".replace(".", ",")


def _verifier_borne(chemin: str, valeur: Any) -> str | None:
    genre, minimum, maximum = REGLES_BORNES[chemin]
    if genre == "entier" and not _est_entier(valeur):
        return "Entrez un nombre entier."
    if genre == "nombre" and not _est_nombre(valeur):
        return "Entrez un nombre."
    if not minimum <= valeur <= maximum:
        return f"La valeur doit être comprise entre {_en_francais(minimum)} et {_en_francais(maximum)}."
    return None


def _verifier_resolution(valeur: Any) -> str | None:
    largeur_max, hauteur_max = TAILLE_IMAGE
    if (
        not isinstance(valeur, list | tuple)
        or len(valeur) != 2
        or not all(_est_entier(v) and v > 0 for v in valeur)
        or valeur[0] > largeur_max
        or valeur[1] > hauteur_max
    ):
        return f"Indiquez une largeur et une hauteur entières, au plus {largeur_max} x {hauteur_max}."
    return None


def _zone_valide(zone: Any) -> bool:
    if not isinstance(zone, list | tuple) or len(zone) != 4 or not all(_est_entier(v) for v in zone):
        return False
    x, y, largeur, hauteur = zone
    largeur_max, hauteur_max = TAILLE_IMAGE
    dans_l_image = x + largeur <= largeur_max and y + hauteur <= hauteur_max
    return x >= 0 and y >= 0 and largeur > 0 and hauteur > 0 and dans_l_image


def _courriel_valide(adresse: Any) -> bool:
    if not isinstance(adresse, str) or "@" not in adresse:
        return False
    nom, domaine = adresse.split("@", 1)
    return bool(nom.strip()) and bool(domaine.strip())


def valider(donnees: dict[str, Any], *, exiger_destinataire: bool = True) -> list[ErreurChamp]:
    """Vérifie champ par champ et renvoie toutes les erreurs à la fois (EF-13).

    donnees a la même forme que config.toml : une table par onglet (camera, detection,
    alertes). Un champ absent n'est pas vérifié, puisqu'il prendra sa valeur par défaut.
    exiger_destinataire vaut False à la lecture du fichier : le fichier exemple n'a encore
    aucun destinataire et doit pouvoir se charger.
    """
    erreurs: list[ErreurChamp] = []
    tables: dict[str, dict[str, Any]] = {}
    for nom in TABLES:
        table = donnees.get(nom, {})
        if isinstance(table, dict):
            tables[nom] = table
        else:
            erreurs.append(ErreurChamp(nom, f"La section [{nom}] doit contenir des paramètres."))

    def lire(chemin: str) -> Any:
        nom_table, champ = chemin.split(".")
        return tables.get(nom_table, {}).get(champ, _ABSENT)

    def signaler(chemin: str, message: str | None) -> None:
        if message is not None:
            erreurs.append(ErreurChamp(chemin, message))

    for chemin in REGLES_BORNES:
        valeur = lire(chemin)
        if valeur is not _ABSENT:
            signaler(chemin, _verifier_borne(chemin, valeur))

    for chemin, choix in CHOIX.items():
        valeur = lire(chemin)
        if valeur is not _ABSENT and valeur not in choix:
            signaler(chemin, f"Choisissez parmi : {', '.join(choix)}.")

    for chemin in ("camera.adresse_camera", "camera.dossier_sequence", "camera.nom_camera"):
        valeur = lire(chemin)
        if valeur is not _ABSENT and not isinstance(valeur, str):
            signaler(chemin, "Entrez du texte.")

    nom_camera = lire("camera.nom_camera")
    if isinstance(nom_camera, str) and len(nom_camera) > LONGUEUR_NOM_CAMERA_MAX:
        signaler("camera.nom_camera", f"Le nom de la caméra doit compter au plus {LONGUEUR_NOM_CAMERA_MAX} caractères.")

    serveur_smtp = lire("alertes.serveur_smtp")
    if serveur_smtp is not _ABSENT and (not isinstance(serveur_smtp, str) or not serveur_smtp.strip()):
        signaler("alertes.serveur_smtp", "Entrez l'adresse du serveur SMTP.")

    port_smtp = lire("alertes.port_smtp")
    if port_smtp is not _ABSENT and not (_est_entier(port_smtp) and port_smtp in PORTS_SMTP):
        signaler("alertes.port_smtp", "Choisissez 465 (TLS) ou 587 (STARTTLS).")

    sms_actif = lire("alertes.sms_actif")
    if sms_actif is not _ABSENT and not isinstance(sms_actif, bool):
        signaler("alertes.sms_actif", "Choisissez vrai ou faux (true ou false).")

    numeros = lire("alertes.destinataires_sms")
    if numeros is not _ABSENT and (
        not isinstance(numeros, list | tuple) or not all(isinstance(n, str) and n.strip() for n in numeros)
    ):
        signaler("alertes.destinataires_sms", "Les destinataires des SMS doivent former une liste de numéros.")

    tau = lire("detection.tau_s")
    if tau is not _ABSENT and (not _est_nombre(tau) or tau <= 0):
        signaler("detection.tau_s", "Entrez une durée en secondes plus grande que 0.")

    resolution = lire("detection.resolution_traitement")
    if resolution is not _ABSENT:
        signaler("detection.resolution_traitement", _verifier_resolution(resolution))

    zones = lire("detection.zones_exclues")
    if zones is not _ABSENT:
        if not isinstance(zones, list | tuple):
            signaler("detection.zones_exclues", "Les zones exclues doivent former une liste de rectangles.")
        else:
            for numero, zone in enumerate(zones, start=1):
                if not _zone_valide(zone):
                    signaler(
                        "detection.zones_exclues",
                        f"La zone {numero} doit être un rectangle entièrement compris dans l'image "
                        f"de {TAILLE_IMAGE[0]} x {TAILLE_IMAGE[1]}.",
                    )

    courriels = lire("alertes.destinataires_courriel")
    if courriels is _ABSENT:
        courriels = []
    if not isinstance(courriels, list | tuple):
        signaler("alertes.destinataires_courriel", "Les destinataires doivent former une liste d'adresses.")
    else:
        for adresse in courriels:
            if not _courriel_valide(adresse):
                signaler("alertes.destinataires_courriel", f"Adresse de courriel invalide : {adresse}")
        if exiger_destinataire and not courriels:
            signaler("alertes.destinataires_courriel", "Indiquez au moins un destinataire de courriel.")

    return erreurs


def enregistrer_configuration(configuration: Configuration, chemin: Path) -> None:
    """Écrit config.toml (tomli-w) dans un fichier temporaire, puis os.replace.

    Le fichier temporaire est dans le même dossier, pour que le remplacement soit
    atomique : une panne laisse l'ancien fichier intact, jamais un fichier à moitié écrit.
    """
    texte = tomli_w.dumps(vers_dict(configuration))
    temporaire = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=chemin.parent, prefix=f"{chemin.name}.", suffix=".tmp", delete=False
    )
    try:
        with temporaire:
            temporaire.write(texte)
            temporaire.flush()
            os.fsync(temporaire.fileno())
        os.replace(temporaire.name, chemin)
    except BaseException:
        Path(temporaire.name).unlink(missing_ok=True)
        raise


CLES_SECRETS = {
    "CAMERA_UTILISATEUR": "utilisateur_camera",
    "CAMERA_MOT_DE_PASSE": "mot_de_passe_camera",
    "SMTP_UTILISATEUR": "utilisateur_smtp",
    "SMTP_MOT_DE_PASSE": "mot_de_passe_smtp",
    "TWILIO_SID": "twilio_sid",
    "TWILIO_JETON": "twilio_jeton",
    "TWILIO_NUMERO": "twilio_numero",
}
"""Clés du fichier .env (celles de .env.example) et champ de Secrets correspondant."""


def charger_secrets(chemin_env: Path) -> Secrets:
    """Lit .env ; les champs manquants restent vides.

    Les valeurs ne sont pas copiées dans les variables d'environnement du processus.
    Le fichier est lu en utf-8-sig : le Bloc-notes peut y ajouter une marque d'ordre
    des octets, qui ferait sinon perdre la première clé.
    """
    if not chemin_env.exists():
        return Secrets()
    valeurs = dotenv_values(chemin_env, encoding="utf-8-sig")
    return Secrets(**{champ: valeurs.get(cle) or "" for cle, champ in CLES_SECRETS.items()})
