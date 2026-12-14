"""Validation de la détection sur des séquences enregistrées et étiquetées (issue #15 ; ENF-F1, ENF-F2).

À lancer depuis la racine du dépôt, environnement virtuel activé :

    python -m outils.valider_detection sequences/scene_vide_2026-12-02_10h49 sequences/passages_2026-12-02_10h55

Chaque dossier contient les images (000001.jpg, ...) et un fichier etiquettes.csv :

    debut,fin,nature
    19,21,main

(numéros d'image inclus ; une ligne par passage). Pour chaque combinaison de k, du seuil minimal, de
l'aire minimale et de N, le moteur CPU (identique au GPU, EF-19) rejoue les séquences ; un événement
confirmé dans un passage (ou jusqu'à TOLERANCE images après) le détecte, sinon c'est une fausse alarme.
Rappel par passage (ENF-F1 : au moins 90 %), précision, fausses alarmes par heure (ENF-F2 : au plus 1).
"""

from __future__ import annotations

import argparse
import csv
import itertools
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from videosurveillance.acquisition import EXTENSIONS_JPEG, decoder_jpeg
from videosurveillance.calcul import moteur_cpu as mc
from videosurveillance.calcul.analyseur import zones_du_masque
from videosurveillance.calcul.moteur_cpu import MoteurCalculCPU
from videosurveillance.configuration import ParametresDetection
from videosurveillance.detection import DetecteurEvenements
from videosurveillance.messages import ResultatDetection, Zone

RACINE = Path(__file__).resolve().parent.parent
TOLERANCE = 2  # images après la fin d'un passage encore attribuées à ce passage (confirmation sur N images)
HORODATAGE_CAMERA_LABO = ((0, 0, 270, 40),)  # heure incrustée en haut à gauche (mesures du 2 décembre)
RAPPEL_MIN, FA_PAR_HEURE_MAX = 0.90, 1.0  # ENF-F1, ENF-F2
GRILLE = {"ks": [2.0, 2.5, 3.0], "seuils_min": [10, 15, 20], "aires": [100, 150, 250, 500], "ns": [1, 2, 3]}


@dataclass(frozen=True)
class Passage:
    debut: int
    fin: int
    nature: str


@dataclass
class Sequence:
    nom: str
    images: list[np.ndarray]
    passages: list[Passage]
    cadence: float = 1.0


def lire_etiquettes(chemin: Path) -> list[Passage]:
    if not chemin.exists():
        return []
    lignes = [ligne for ligne in chemin.read_text(encoding="utf-8").splitlines() if ligne and not ligne.startswith("#")]
    return [
        Passage(int(ligne["debut"]), int(ligne["fin"]), ligne.get("nature", "").strip())
        for ligne in csv.DictReader(lignes)
    ]


def charger_sequence(dossier: Path, cadence: float = 1.0) -> Sequence:
    fichiers = sorted(f for f in Path(dossier).iterdir() if f.suffix.lower() in EXTENSIONS_JPEG)
    images = [decoder_jpeg(f.read_bytes()) for f in fichiers]
    return Sequence(Path(dossier).name, images, lire_etiquettes(Path(dossier) / "etiquettes.csv"), cadence)


@contextmanager
def constantes_seuil(k: float, seuil_min: int) -> Iterator[None]:
    """Change k et le seuil minimal du moteur le temps d'un essai (constantes lues à chaque appel)."""
    avant = (mc.COEF_SEUIL, mc.SEUIL_MIN)
    mc.COEF_SEUIL, mc.SEUIL_MIN = round(k**2 * (1 << mc.Q)), seuil_min
    try:
        yield
    finally:
        mc.COEF_SEUIL, mc.SEUIL_MIN = avant


def evenements_confirmes(mouvement: list[bool], n_images: int) -> list[int]:
    """Numéros d'image (à partir de 1) où DetecteurEvenements confirme un événement, sans refroidissement."""
    detecteur = DetecteurEvenements(n_images, 0.0, lambda: 0.0)
    zone = (Zone(0, 0, 1, 1, 1),)
    confirmes = []
    for numero, present in enumerate(mouvement, start=1):
        if detecteur.soumettre(ResultatDetection(numero, zone if present else (), 0.0, False, "CPU", 0.0)).confirme:
            confirmes.append(numero)
    return confirmes


def evaluer(
    evenements: list[int], passages: list[Passage], nb_images: int, cadence: float, tolerance: int = TOLERANCE
) -> dict:
    def dans(e: int, p: Passage) -> bool:
        return p.debut <= e <= p.fin + tolerance

    detectes = sum(1 for p in passages if any(dans(e, p) for e in evenements))
    vrais = sum(1 for e in evenements if any(dans(e, p) for p in passages))
    fausses = len(evenements) - vrais
    heures = nb_images / cadence / 3600
    return {
        "passages": len(passages),
        "detectes": detectes,
        "evenements": len(evenements),
        "vrais": vrais,
        "fausses_alarmes": fausses,
        "heures": heures,
        "rappel": detectes / len(passages) if passages else None,
        "precision": vrais / len(evenements) if evenements else None,
        "fa_par_heure": fausses / heures if heures else 0.0,
    }


def _masques(sequence: Sequence, zones_exclues) -> list[tuple[np.ndarray, bool]]:
    moteur = MoteurCalculCPU(ParametresDetection(cadence=sequence.cadence, zones_exclues=zones_exclues))
    resultats = []
    for image in sequence.images:
        masque, _, reinitialise = moteur.calculer_masque(image)
        resultats.append((masque, reinitialise))
    return resultats


def balayer(
    sequences: list[Sequence],
    ks=GRILLE["ks"],
    seuils_min=GRILLE["seuils_min"],
    aires=GRILLE["aires"],
    ns=GRILLE["ns"],
    zones_exclues=(),
) -> list[dict]:
    lignes = []
    for k, seuil_min in itertools.product(ks, seuils_min):
        with constantes_seuil(k, seuil_min):
            masques = {s.nom: _masques(s, zones_exclues) for s in sequences}
        for aire in aires:
            mouvements = {
                s.nom: [
                    not reinit and bool(zones_du_masque(masque, s.images[0].shape[:2], aire))
                    for masque, reinit in masques[s.nom]
                ]
                for s in sequences
            }
            for n in ns:
                totaux = {
                    "passages": 0,
                    "detectes": 0,
                    "evenements": 0,
                    "vrais": 0,
                    "fausses_alarmes": 0,
                    "heures": 0.0,
                }
                detail = {}
                for s in sequences:
                    m = evaluer(evenements_confirmes(mouvements[s.nom], n), s.passages, len(s.images), s.cadence)
                    detail[s.nom] = m
                    for cle in totaux:
                        totaux[cle] += m[cle]
                lignes.append(
                    {
                        "k": k,
                        "seuil_min": seuil_min,
                        "aire_minimale": aire,
                        "n_images": n,
                        "rappel": totaux["detectes"] / totaux["passages"] if totaux["passages"] else None,
                        "precision": totaux["vrais"] / totaux["evenements"] if totaux["evenements"] else None,
                        "fausses_alarmes": totaux["fausses_alarmes"],
                        "fa_par_heure": totaux["fausses_alarmes"] / totaux["heures"] if totaux["heures"] else 0.0,
                        "detectes": totaux["detectes"],
                        "passages": totaux["passages"],
                        "evenements": totaux["evenements"],
                        "detail": detail,
                    }
                )
    return lignes


def point_de_fonctionnement(lignes: list[dict]) -> dict:
    """Respecte ENF-F1 et ENF-F2 si possible (le moins de fausses alarmes, puis le meilleur rappel) ;
    sinon le meilleur rappel sans dépasser 1 fausse alarme par heure ; sinon le moins de fausses alarmes."""

    def rappel(ligne):
        return ligne["rappel"] or 0.0

    conformes = [x for x in lignes if rappel(x) >= RAPPEL_MIN and x["fa_par_heure"] <= FA_PAR_HEURE_MAX]
    if conformes:
        return min(conformes, key=lambda x: (x["fa_par_heure"], -rappel(x)))
    sobres = [x for x in lignes if x["fa_par_heure"] <= FA_PAR_HEURE_MAX]
    if sobres:
        return max(sobres, key=lambda x: (rappel(x), -x["fa_par_heure"]))
    return min(lignes, key=lambda x: (x["fa_par_heure"], -rappel(x)))


def _pct(valeur) -> str:
    return "n.d." if valeur is None else f"{100 * valeur:.0f} %"


def ecrire_rapport(lignes: list[dict], sequences: list[Sequence], dossier: Path) -> tuple[Path, Path]:
    dossier.mkdir(parents=True, exist_ok=True)
    base = f"validation_{datetime.now():%Y-%m-%d_%Hh%M}"
    colonnes = [c for c in lignes[0] if c != "detail"]
    fichier_csv = dossier / f"{base}.csv"
    with fichier_csv.open("w", newline="", encoding="utf-8") as f:
        ecrivain = csv.DictWriter(f, fieldnames=colonnes, extrasaction="ignore")
        ecrivain.writeheader()
        ecrivain.writerows(lignes)

    retenu = point_de_fonctionnement(lignes)
    texte = ["# Validation de la détection", "", f"Date : {datetime.now():%Y-%m-%d %H:%M}", "", "## Séquences", ""]
    for s in sequences:
        natures = sorted({p.nature for p in s.passages})
        texte.append(
            f"- {s.nom} : {len(s.images)} images à {s.cadence} image/s ({len(s.images) / s.cadence / 60:.1f} min), "
            f"{len(s.passages)} passages étiquetés ({', '.join(natures) or 'aucun'})"
        )
    texte += [
        "",
        f"Un événement confirmé entre le début d'un passage et {TOLERANCE} images après sa fin le détecte ; "
        "tout autre événement est une fausse alarme. Refroidissement ignoré (chaque confirmation compte).",
        "",
        "## Point de fonctionnement retenu",
        "",
        f"- k = {retenu['k']}, seuil minimal = {retenu['seuil_min']}, aire minimale = {retenu['aire_minimale']} px, "
        f"N = {retenu['n_images']}",
        f"- rappel {_pct(retenu['rappel'])} ({retenu['detectes']} sur {retenu['passages']}), "
        f"précision {_pct(retenu['precision'])}, {retenu['fausses_alarmes']} fausses alarmes, "
        f"soit {retenu['fa_par_heure']:.1f} par heure",
        f"- ENF-F1 : {'respectée' if (retenu['rappel'] or 0) >= RAPPEL_MIN else 'NON respectée'} ; "
        f"ENF-F2 : {'respectée' if retenu['fa_par_heure'] <= FA_PAR_HEURE_MAX else 'NON respectée'}",
        "",
        "| Séquence | Passages détectés | Événements | Fausses alarmes |",
        "|---|---|---|---|",
    ]
    for nom, m in retenu["detail"].items():
        texte.append(f"| {nom} | {m['detectes']} sur {m['passages']} | {m['evenements']} | {m['fausses_alarmes']} |")
    meilleures = sorted(lignes, key=lambda x: (-(x["rappel"] or 0), x["fa_par_heure"]))[:15]
    texte += [
        "",
        "## Balayage (15 meilleures combinaisons par rappel, puis fausses alarmes)",
        "",
        "| k | Seuil min | Aire min | N | Rappel | Précision | Fausses alarmes | Par heure |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for x in meilleures:
        texte.append(
            f"| {x['k']} | {x['seuil_min']} | {x['aire_minimale']} | {x['n_images']} | {_pct(x['rappel'])} | "
            f"{_pct(x['precision'])} | {x['fausses_alarmes']} | {x['fa_par_heure']:.1f} |"
        )
    texte += ["", f"Toutes les combinaisons : {fichier_csv.name}"]
    md = dossier / f"{base}.md"
    md.write_text("\n".join(texte) + "\n", encoding="utf-8")
    return md, fichier_csv


def principal(arguments: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(prog="python -m outils.valider_detection", description=__doc__.splitlines()[0])
    parseur.add_argument("sequences", nargs="+", type=Path, help="dossiers d'images avec etiquettes.csv")
    parseur.add_argument("--cadence", type=float, default=1.0, help="cadence d'enregistrement (défaut 1 image/s)")
    parseur.add_argument("--sans-exclusion", action="store_true", help="n'exclut pas l'heure incrustée")
    parseur.add_argument("--sortie", type=Path, default=RACINE / "docs" / "mesures")
    args = parseur.parse_args(arguments)

    sequences = []
    for dossier in args.sequences:
        print(f"Chargement de {dossier}...")
        sequences.append(charger_sequence(dossier, args.cadence))
    if not any(s.passages for s in sequences):
        print("Aucun passage étiqueté : ajoutez etiquettes.csv dans les dossiers.", file=sys.stderr)
    combinaisons = len(GRILLE["ks"]) * len(GRILLE["seuils_min"])
    print(f"Balayage : {combinaisons} réglages du moteur x {len(GRILLE['aires'])} aires x {len(GRILLE['ns'])} N...")
    lignes = balayer(sequences, zones_exclues=() if args.sans_exclusion else HORODATAGE_CAMERA_LABO)
    md, fichier_csv = ecrire_rapport(lignes, sequences, args.sortie)
    print(md.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(principal())
