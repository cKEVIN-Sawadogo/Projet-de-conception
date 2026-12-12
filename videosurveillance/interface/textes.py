"""Textes de l'écran de contrôle, calculés à partir d'EtatSysteme ; sans Tkinter, donc testables seuls."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from videosurveillance.journal import LigneJournal
    from videosurveillance.orchestrateur import ChangementCamera, EtatSysteme

LIGNES_JOURNAL_MAX = 50

ETATS_CAMERA = {"en_ligne": "en ligne", "hors_ligne": "hors ligne", "figee": "figée"}
MOIS_ABREGES = (
    "janv.", "févr.", "mars", "avr.", "mai", "juin",
    "juil.", "août", "sept.", "oct.", "nov.", "déc.",
)  # fmt: skip


def lignes_etat(etat: EtatSysteme) -> list[str]:
    """Panneau « État » de la maquette : surveillance, caméra, moteur, dernière image, cadence."""
    if etat.arret_en_cours:
        surveillance = "arrêt en cours"
    else:
        surveillance = "active" if etat.active else "inactive"
    camera = ETATS_CAMERA.get(etat.etat_camera or "", "inconnue")
    moteur = {"GPU": "GPU (OpenCL)", "": "inconnu"}.get(etat.moteur, etat.moteur)
    image = etat.derniere_trame.horodatage.strftime("%H:%M:%S") if etat.derniere_trame else "aucune"
    if etat.configuration is None:
        cadence = "inconnue"
    else:
        cadence = f"{etat.configuration.detection.cadence:.1f}".replace(".", ",") + " image/s"
    return [
        f"Surveillance : {surveillance}",
        f"Caméra : {camera}",
        f"Moteur de calcul : {moteur}",
        f"Dernière image : {image}",
        f"Cadence : {cadence}",
    ]


def _heure(horodatage: datetime, maintenant: datetime) -> str:
    heure = horodatage.strftime("%H:%M:%S")
    if horodatage.date() == maintenant.date():
        return heure
    return f"{horodatage.day} {MOIS_ABREGES[horodatage.month - 1]} {heure}"


def _texte_mouvement(ligne: LigneJournal) -> str:
    zones = f"{ligne.nb_zones} zone" + ("s" if ligne.nb_zones > 1 else "")
    envois = f"courriel {ligne.statut_courriel}"
    if ligne.statut_sms:
        envois += f", SMS {ligne.statut_sms}"
    return f"Mouvement, {zones} ({envois})"


def lignes_journal(
    lignes: tuple[LigneJournal, ...], changements: tuple[ChangementCamera, ...], maintenant: datetime
) -> list[str]:
    """Mouvements et changements d'état de la caméra, les plus récents en haut."""
    entrees = [(ligne.horodatage, _texte_mouvement(ligne)) for ligne in lignes]
    entrees += [(c.horodatage, f"Caméra {ETATS_CAMERA.get(c.etat, c.etat)}") for c in changements]
    entrees.sort(key=lambda entree: entree[0], reverse=True)
    return [f"{_heure(horodatage, maintenant)}  {texte}" for horodatage, texte in entrees[:LIGNES_JOURNAL_MAX]]


def texte_barre(etat: EtatSysteme) -> str:
    """Barre d'état : le dernier message de l'Orchestrateur, sinon un problème de caméra pendant la surveillance.

    L'Orchestrateur efface son message quand la caméra change d'état : le dernier événement l'emporte.
    """
    if etat.message:
        return etat.message
    if not etat.active:
        return ""
    if etat.etat_camera == "hors_ligne":
        return "Caméra hors ligne : nouvel essai automatique."
    if etat.etat_camera == "figee":
        return "Image figée : la caméra renvoie toujours la même image."
    return ""
