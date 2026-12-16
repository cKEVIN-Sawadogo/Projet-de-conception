"""Convertit des vidéos de CDnet 2014 (changedetection.net) en séquences pour le système de vidéosurveillance.

Lit directement dataset2014.zip, sans tout extraire. Pour chaque vidéo : une image sur PAS (les vidéos CDnet sont
filmées en continu ; le système tourne à 1 image par seconde), renommées 000001.jpg..., et un etiquettes.csv
(format de outils/valider_detection.py) tiré de la vérité terrain : une image est « avec passage » si au moins
SEUIL_FRACTION de ses pixels sont en mouvement (valeur 255 dans groundtruth/gtXXXXXX.png).

La séquence commence APPRENTISSAGE images avant le début de la zone temporelle évaluée par CDnet
(temporalROI.txt) : le modèle apprend la scène sur ces images et n'y produit aucune zone.

Usage, depuis la racine du dépôt :
    python -m outils.convertir_cdnet dataset2014.zip sequences [categorie/video[:pas] ...]
"""

from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

VIDEOS_PAR_DEFAUT = (
    "baseline/pedestrians:5",
    "baseline/PETS2006:5",
    "shadow/backdoor:5",
    "shadow/peopleInShade:5",
    "lowFramerate/tramCrossroad_1fps:1",
    "dynamicBackground/fall:5",
)
APPRENTISSAGE = 20  # images (tau 20 s à 1 image par seconde)
IMAGES_MAX = 400
SEUIL_FRACTION = 0.0015  # 0,15 % de l'image en mouvement (environ 460 pixels en 640 x 480)
MOUVEMENT = 255


def convertir(archive: zipfile.ZipFile, video: str, pas: int, sortie: Path) -> str:
    racine = f"dataset/{video}"
    debut_roi, fin_roi = (int(v) for v in archive.read(f"{racine}/temporalROI.txt").split())
    premiere = max(1, debut_roi - APPRENTISSAGE * pas)
    numeros = list(range(premiere, fin_roi + 1, pas))[:IMAGES_MAX]
    dossier = sortie / f"cdnet_{video.split('/')[1]}"
    dossier.mkdir(parents=True, exist_ok=True)
    etiquetees = []
    for rang, numero in enumerate(numeros, start=1):
        (dossier / f"{rang:06d}.jpg").write_bytes(archive.read(f"{racine}/input/in{numero:06d}.jpg"))
        if numero >= debut_roi:
            png = archive.read(f"{racine}/groundtruth/gt{numero:06d}.png")
            gt = np.asarray(Image.open(io.BytesIO(png)).convert("L"))
            if np.count_nonzero(gt == MOUVEMENT) >= SEUIL_FRACTION * gt.size:
                etiquetees.append(rang)
    intervalles = []
    for rang in etiquetees:
        if intervalles and rang <= intervalles[-1][1] + 2:  # un trou d'une image ne coupe pas le passage
            intervalles[-1][1] = rang
        else:
            intervalles.append([rang, rang])
    with (dossier / "etiquettes.csv").open("w", encoding="utf-8") as f:
        f.write(f"# CDnet 2014 {video}, une image sur {pas} à partir de l'image {premiere}\n")
        f.write("debut,fin,nature\n")
        for debut, fin in intervalles:
            f.write(f"{debut},{fin},mouvement CDnet\n")
    taille = Image.open(dossier / "000001.jpg").size
    return (f"{dossier.name}: {len(numeros)} images {taille[0]}x{taille[1]}, apprentissage 1-{APPRENTISSAGE}, "
            f"{len(intervalles)} passages étiquetés")


def principal(arguments: list[str]) -> None:
    archive = zipfile.ZipFile(arguments[0])
    sortie = Path(arguments[1])
    for element in arguments[2:] or VIDEOS_PAR_DEFAUT:
        video, _, pas = element.partition(":")
        print(convertir(archive, video, int(pas or 5), sortie), flush=True)


if __name__ == "__main__":
    principal(sys.argv[1:])
