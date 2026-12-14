"""Banc d'essai des moteurs de calcul (issue #16 ; ENF-P1, EF-19).

À lancer depuis la racine du dépôt, environnement virtuel activé :

    python -m outils.banc_performance
    python -m outils.banc_performance --moteurs cpu --iterations 100

Pour chaque moteur et chaque cas (taille de l'image reçue, résolution de traitement) : médiane et
95e centile sur 100 itérations après un réchauffement (perf_counter), pour
- calcul : MoteurCalcul.calculer_masque seul ;
- analyse : AnalyseurImages.analyser (calcul, étiquetage, aire minimale, zones), la durée d'ENF-P1 ;
- bout_en_bout : TrameImage déposée dans file_calcul jusqu'au ResultatDetection reçu, par le vrai
  processus CALCUL (sérialisation de l'image comprise).
Le matériel, le pilote et les versions sont consignés dans le rapport (docs/mesures/).
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import multiprocessing
import platform
import statistics
import sys
import time
from datetime import datetime
from importlib import metadata
from pathlib import Path

import numpy as np

from videosurveillance.calcul.analyseur import AnalyseurImages
from videosurveillance.calcul.processus import boucle_calcul
from videosurveillance.configuration import Configuration, ParametresDetection
from videosurveillance.messages import AccuseArret, CommandeArret, TrameImage

RACINE = Path(__file__).resolve().parent.parent
RECHAUFFEMENT = 25  # couvre l'apprentissage (20 images à 1 image par seconde)
ITERATIONS = 100
SEUIL_ENF_P1_MS = 200.0


class MoteurIndisponible(Exception):
    """Le moteur demandé ne peut pas être créé sur ce poste."""


def statistiques(durees_ms: list[float]) -> dict[str, float]:
    p95 = statistics.quantiles(durees_ms, n=20, method="inclusive")[18] if len(durees_ms) > 1 else durees_ms[0]
    return {
        "n": len(durees_ms),
        "mediane": statistics.median(durees_ms),
        "p95": p95,
        "min": min(durees_ms),
        "max": max(durees_ms),
    }


def cas_de_mesure() -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """(image reçue, résolution de traitement), en (largeur, hauteur).

    640 x 480 est la taille livrée par l'Acquisition ; 2048 x 1536 est la taille native de la caméra du
    laboratoire, mesurée pour montrer le coût d'un traitement sans réduction au décodage.
    """
    return [
        ((640, 480), (320, 240)),
        ((640, 480), (640, 480)),
        ((2048, 1536), (320, 240)),
        ((2048, 1536), (640, 480)),
    ]


def images_synthetiques(taille: tuple[int, int], n: int, graine: int = 16) -> list[np.ndarray]:
    """Fond bruité et un objet qui traverse : le masque n'est pas vide, comme pendant un passage."""
    largeur, hauteur = taille
    alea = np.random.default_rng(graine)
    images = []
    for i in range(n):
        gris = 100 + alea.normal(0, 3, (hauteur, largeur))
        x = (i * largeur // 40) % largeur
        gris[hauteur // 3 : hauteur // 3 + hauteur // 6, x : x + largeur // 12] += 70
        images.append(np.repeat(np.clip(gris, 0, 255).astype(np.uint8)[:, :, None], 3, axis=2))
    return images


def creer_moteur(nom: str, parametres: ParametresDetection | None = None):
    try:
        if nom == "gpu":
            from videosurveillance.calcul.moteur_gpu import MoteurCalculGPU

            return MoteurCalculGPU(parametres)
        from videosurveillance.calcul.moteur_cpu import MoteurCalculCPU

        return MoteurCalculCPU(parametres)
    except Exception as e:
        raise MoteurIndisponible(f"{nom.upper()} : {e}") from e


def _ligne(moteur: str, mesure: str, taille, traitement, durees: list[float]) -> dict:
    s = statistiques(durees)
    return {
        "moteur": moteur,
        "mesure": mesure,
        "image": f"{taille[0]}x{taille[1]}",
        "traitement": f"{traitement[0]}x{traitement[1]}",
        "n": s["n"],
        "mediane_ms": round(s["mediane"], 2),
        "p95_ms": round(s["p95"], 2),
        "min_ms": round(s["min"], 2),
        "max_ms": round(s["max"], 2),
    }


def _chronometrer(fonction, images: list[np.ndarray], rechauffement: int) -> list[float]:
    durees = []
    for i, image in enumerate(images):
        debut = time.perf_counter()
        fonction(image, i)
        if i >= rechauffement:
            durees.append((time.perf_counter() - debut) * 1000)
    return durees


def mesurer(
    nom: str,
    cas: list[tuple[tuple[int, int], tuple[int, int]]],
    rechauffement: int = RECHAUFFEMENT,
    iterations: int = ITERATIONS,
    processus: bool = True,
) -> list[dict]:
    lignes = []
    for taille, traitement in cas:
        p = ParametresDetection(resolution_traitement=traitement)
        images = images_synthetiques(taille, rechauffement + iterations)

        moteur = creer_moteur(nom, p)
        durees = _chronometrer(lambda image, _i, m=moteur: m.calculer_masque(image), images, rechauffement)
        lignes.append(_ligne(moteur.nom, "calcul", taille, traitement, durees))

        analyseur = AnalyseurImages(creer_moteur(nom, p), p)
        durees = _chronometrer(
            lambda image, i, a=analyseur: a.analyser(TrameImage(i, datetime.now(), image)), images, rechauffement
        )
        lignes.append(_ligne(analyseur.moteur.nom, "analyse", taille, traitement, durees))

        if processus:
            lignes += mesurer_processus(nom, taille, traitement, rechauffement, iterations)
    return lignes


def mesurer_processus(
    nom: str, taille: tuple[int, int], traitement: tuple[int, int], rechauffement: int, iterations: int
) -> list[dict]:
    """Aller-retour par le vrai processus CALCUL (mode spawn, comme sous Windows)."""
    contexte = multiprocessing.get_context("spawn")
    entree, sortie = contexte.Queue(), contexte.Queue()
    configuration = dataclasses.replace(
        Configuration(),
        preference_moteur=nom,
        detection=dataclasses.replace(ParametresDetection(), resolution_traitement=traitement),
    )
    proc = contexte.Process(target=boucle_calcul, args=(entree, sortie, None, configuration), daemon=True)
    proc.start()
    durees, moteur = [], "?"
    try:
        for i, image in enumerate(images_synthetiques(taille, rechauffement + iterations)):
            trame = TrameImage(i, datetime.now(), image)
            debut = time.perf_counter()
            entree.put(trame)
            resultat = sortie.get(timeout=60)
            if i >= rechauffement:
                durees.append((time.perf_counter() - debut) * 1000)
            moteur = resultat.moteur
    finally:
        entree.put(CommandeArret())
        while not isinstance(sortie.get(timeout=60), AccuseArret):
            pass
        proc.join(timeout=10)
    return [_ligne(moteur, "bout_en_bout", taille, traitement, durees)]


def _version(paquet: str) -> str:
    try:
        return metadata.version(paquet)
    except metadata.PackageNotFoundError:
        return "absent"


def materiel() -> dict[str, str]:
    infos = {
        "date": f"{datetime.now():%Y-%m-%d %H:%M}",
        "poste": platform.node(),
        "systeme": platform.platform(),
        "processeur": platform.processor() or platform.machine(),
        "python": platform.python_version(),
        "numpy": _version("numpy"),
        "scipy": _version("scipy"),
        "pillow": _version("pillow"),
        "pyopencl": _version("pyopencl"),
        "opencl": "aucun périphérique",
    }
    try:
        import pyopencl as cl

        appareils = [
            f"{a.name.strip()} ({a.version.strip()}, pilote {a.driver_version.strip()})"
            for p in cl.get_platforms()
            for a in p.get_devices()
        ]
        infos["opencl"] = " ; ".join(appareils) or infos["opencl"]
    except Exception as e:
        infos["opencl"] = f"indisponible ({type(e).__name__})"
    return infos


LIBELLES = {
    "date": "Date",
    "poste": "Poste",
    "systeme": "Système",
    "processeur": "Processeur",
    "python": "Python",
    "opencl": "Périphériques OpenCL",
}
NOMS_MESURES = {"calcul": "calcul seul", "analyse": "analyse (ENF-P1)", "bout_en_bout": "bout en bout"}


def ecrire_rapport(lignes: list[dict], infos: dict[str, str], dossier: Path) -> tuple[Path, Path]:
    dossier.mkdir(parents=True, exist_ok=True)
    base = f"performance_{datetime.now():%Y-%m-%d_%Hh%M}"
    fichier_csv = dossier / f"{base}.csv"
    with fichier_csv.open("w", newline="", encoding="utf-8") as f:
        ecrivain = csv.DictWriter(f, fieldnames=list(lignes[0]))
        ecrivain.writeheader()
        ecrivain.writerows(lignes)

    texte = ["# Banc d'essai des moteurs de calcul", "", "## Matériel et versions", ""]
    texte += [f"- {LIBELLES.get(cle, cle)} : {valeur}" for cle, valeur in infos.items()]
    texte += [
        "",
        f"## Résultats ({lignes[0]['n']} itérations après réchauffement, en millisecondes)",
        "",
        "| Moteur | Mesure | Image | Traitement | Médiane | 95e centile | Min | Max |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for ligne in lignes:
        texte.append(
            f"| {ligne['moteur']} | {NOMS_MESURES.get(ligne['mesure'], ligne['mesure'])} | {ligne['image']} | "
            f"{ligne['traitement']} | {ligne['mediane_ms']} | {ligne['p95_ms']} | "
            f"{ligne['min_ms']} | {ligne['max_ms']} |"
        )
    texte += ["", "## ENF-P1 (analyse d'une image de 640 x 480, médiane d'au plus 200 ms)", ""]
    for ligne in lignes:
        if ligne["mesure"] == "analyse" and ligne["image"] == "640x480" and ligne["traitement"] == "320x240":
            verdict = "respectée" if ligne["mediane_ms"] <= SEUIL_ENF_P1_MS else "NON respectée"
            texte.append(f"- {ligne['moteur']} : médiane {ligne['mediane_ms']} ms, {verdict}")
    md = dossier / f"{base}.md"
    md.write_text("\n".join(texte) + "\n", encoding="utf-8")
    return md, fichier_csv


def principal(arguments: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(prog="python -m outils.banc_performance", description=__doc__.splitlines()[0])
    parseur.add_argument("--moteurs", default="cpu,gpu", help="liste séparée par des virgules (défaut : cpu,gpu)")
    parseur.add_argument("--iterations", type=int, default=ITERATIONS)
    parseur.add_argument("--rechauffement", type=int, default=RECHAUFFEMENT)
    parseur.add_argument("--sans-processus", action="store_true", help="omet la mesure de bout en bout")
    parseur.add_argument("--sortie", type=Path, default=RACINE / "docs" / "mesures")
    args = parseur.parse_args(arguments)

    lignes: list[dict] = []
    for nom in args.moteurs.split(","):
        nom = nom.strip().lower()
        print(f"Moteur {nom.upper()}...")
        try:
            lignes += mesurer(nom, cas_de_mesure(), args.rechauffement, args.iterations, not args.sans_processus)
        except MoteurIndisponible as e:
            print(f"  indisponible : {e}")
    if not lignes:
        print("Aucun moteur mesuré.", file=sys.stderr)
        return 1
    md, fichier_csv = ecrire_rapport(lignes, materiel(), args.sortie)
    print(md.read_text(encoding="utf-8"))
    print(f"Rapport : {md.relative_to(RACINE) if md.is_relative_to(RACINE) else md} et {fichier_csv.name}")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
