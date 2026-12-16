"""Séquence de test semi-synthétique avec vérité terrain, pour les essais fonctionnels du système.

Fond : les vraies images de la caméra du laboratoire (scène du 2 décembre 2026, 1 image par seconde), avec leur
bruit, leurs nuages et leurs passants lointains. On y incruste des personnes en marche et des pièges dont le
résultat attendu est connu. La caméra est montée tournée de 90 degrés : le sol est à gauche, le ciel à droite ;
une personne debout apparaît couchée, tête vers la droite, et marche selon l'axe vertical de l'image.

Usage, depuis la racine du dépôt :
    python -m outils.generer_sequence_test sequences/scene_vide_2026-12-02_10h49 sequences/essai_fonctionnel
Produit 300 images 000001.jpg à 000300.jpg (640 x 480), etiquettes.csv (passages à détecter, format de
outils/valider_detection.py) et scenario.csv (tous les éléments, avec le comportement attendu).
"""

from __future__ import annotations

import csv
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

LARGEUR, HAUTEUR = 640, 480
NOMBRE_IMAGES = 300
GRAINE = 20261214


@dataclass(frozen=True)
class Passage:
    debut: int  # numéros d'image inclus, à partir de 1
    fin: int
    taille: int  # hauteur de la personne en pixels (le long de l'axe x de l'image)
    x_pieds: int  # position des pieds sur l'axe x
    y_depart: int
    y_arrivee: int
    vetement: tuple[int, int, int]
    attendu: str


# Apprentissage du modèle : images 1 à 20 (tau 20 s à 1 image par seconde). Refroidissement : 60 s.
PASSAGES = (
    Passage(30, 37, 120, 120, 450, 270, (35, 40, 55), "alerte"),
    Passage(100, 106, 85, 175, 280, 440, (110, 30, 30), "alerte"),
    Passage(170, 177, 120, 125, 440, 260, (60, 60, 60), "alerte"),
    Passage(185, 191, 90, 165, 270, 430, (30, 70, 40), "événement sans alerte (refroidissement)"),
    Passage(260, 267, 110, 130, 450, 280, (50, 40, 80), "alerte"),
)
PIEGES = (
    (60, 60, "oiseau sur une seule image", "aucun événement (N = 2)"),
    (130, 137, "petit animal (environ 200 pixels)", "aucun événement (aire minimale 500)"),
    (215, 299, "éclairage qui change d'un coup (+40 %)", "modèle réinitialisé, aucune alerte (EF-08), réapprentissage"),
)


def silhouette(taille: int, phase: float, couleur: tuple[int, int, int], rng: np.random.Generator) -> Image.Image:
    """Personne debout (RGBA), tête en haut, jambes écartées selon la phase de la marche."""
    largeur = int(taille * 0.45)
    image = Image.new("RGBA", (largeur, taille), (0, 0, 0, 0))
    d = ImageDraw.Draw(image)
    peau = (175, 140, 115, 255)
    tete = int(taille * 0.13)
    cx = largeur // 2
    d.ellipse([cx - tete // 2, 0, cx + tete // 2, tete], fill=peau)
    haut = tete
    bas_torse = int(taille * 0.55)
    epaule = int(taille * 0.13)
    d.rounded_rectangle([cx - epaule, haut, cx + epaule, bas_torse], radius=epaule // 2, fill=(*couleur, 255))
    ecart = int(taille * 0.10 * np.sin(phase))
    jambe = int(taille * 0.06)
    pantalon = tuple(max(0, c - 15) for c in couleur)
    for signe in (-1, 1):
        d.polygon([(cx - jambe, bas_torse), (cx + jambe, bas_torse),
                   (cx + signe * ecart + jambe, taille - 1), (cx + signe * ecart - jambe, taille - 1)],
                  fill=(*pantalon, 255))
        d.line([(cx + signe * epaule, haut + 4), (cx + signe * (epaule + 2) - signe * ecart // 2, bas_torse)],
               fill=(*couleur, 255), width=max(2, jambe))
    tableau = np.asarray(image).astype(np.int16)
    bruit = rng.normal(0, 8, tableau.shape[:2])[..., None]
    tableau[..., :3] = np.clip(tableau[..., :3] + bruit, 0, 255)
    return Image.fromarray(tableau.astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8))


def incruster(fond: Image.Image, sprite: Image.Image, x: int, y: int) -> None:
    fond.alpha_composite(sprite, (int(x), int(y)))


def generer(dossier_fond: Path, sortie: Path) -> None:
    rng = np.random.default_rng(GRAINE)
    fonds = sorted(dossier_fond.glob("*.jpg"))[:NOMBRE_IMAGES]
    if len(fonds) < NOMBRE_IMAGES:
        raise SystemExit(f"{len(fonds)} images de fond trouvées, {NOMBRE_IMAGES} attendues")
    sortie.mkdir(parents=True, exist_ok=True)
    for numero, chemin in enumerate(fonds, start=1):
        image = Image.open(chemin).convert("RGB").resize((LARGEUR, HAUTEUR), Image.Resampling.BILINEAR).convert("RGBA")
        for p in PASSAGES:
            if p.debut <= numero <= p.fin:
                avance = (numero - p.debut) / (p.fin - p.debut)
                y = p.y_depart + avance * (p.y_arrivee - p.y_depart)
                personne = silhouette(p.taille, numero * 1.7, p.vetement, rng).rotate(-90, expand=True)
                incruster(image, personne, p.x_pieds, y - personne.height / 2)
        if numero == 60:  # oiseau : une seule image
            d = ImageDraw.Draw(image)
            d.ellipse([430, 210, 470, 232], fill=(40, 40, 45, 255))
            d.polygon([(445, 212), (470, 190), (458, 215)], fill=(40, 40, 45, 255))
        if 130 <= numero <= 137:  # petit animal sur la pelouse
            y = 430 - (numero - 130) * 18
            ImageDraw.Draw(image).ellipse([150, y, 168, y + 12], fill=(90, 70, 50, 255))
        rgb = np.asarray(image.convert("RGB")).astype(np.float32)
        if numero >= 215:  # éclairage qui change d'un coup et reste
            rgb = np.clip(rgb * 1.4 + 10, 0, 255)
        Image.fromarray(rgb.astype(np.uint8)).save(sortie / f"{numero:06d}.jpg", quality=88)
    with (sortie / "etiquettes.csv").open("w", newline="", encoding="utf-8") as f:
        ecrivain = csv.writer(f)
        ecrivain.writerow(["debut", "fin", "nature"])
        for p in PASSAGES:
            ecrivain.writerow([p.debut, p.fin, f"personne {p.taille} px"])
    with (sortie / "scenario.csv").open("w", newline="", encoding="utf-8") as f:
        ecrivain = csv.writer(f)
        ecrivain.writerow(["debut", "fin", "element", "attendu"])
        ecrivain.writerow([1, 20, "apprentissage du modèle", "aucune zone"])
        lignes = [(p.debut, p.fin, f"personne de {p.taille} px qui traverse", p.attendu) for p in PASSAGES]
        lignes += list(PIEGES)
        for ligne in sorted(lignes):
            ecrivain.writerow(ligne)


if __name__ == "__main__":
    generer(Path(sys.argv[1]), Path(sys.argv[2]))
