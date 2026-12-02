"""Mesures de la caméra du laboratoire (issue #3 ; spécification v1.2, DEP2 et ENF-P2).

À lancer depuis la racine du dépôt, sur un poste branché au réseau de la caméra :

    python -m outils.mesures_dep sonde
    python -m outils.mesures_dep latence -n 100
    python -m outils.mesures_dep sequence --nom scene_vide --duree 300

L'adresse vient de config.toml (sinon config.exemple.toml) et les identifiants de
.env (CAMERA_UTILISATEUR, CAMERA_MOT_DE_PASSE). Les identifiants ne sont jamais
affichés ni écrits. Après un refus d'identifiants, l'outil s'arrête sans
réessayer : la caméra bloque le compte après plusieurs échecs.
"""

from __future__ import annotations

import argparse
import csv
import io
import platform
import re
import statistics
import sys
import time
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import requests
from dotenv import dotenv_values
from PIL import Image
from requests.auth import AuthBase, HTTPBasicAuth, HTTPDigestAuth

from videosurveillance.acquisition import DELAI_CONNEXION_S, DELAI_LECTURE_S

RACINE = Path(__file__).resolve().parent.parent
CHEMIN_INFO_APPAREIL = "/ISAPI/System/deviceInfo"
SEUIL_ENF_P2_MS = 400.0
DELAIS = (DELAI_CONNEXION_S, DELAI_LECTURE_S)


class ErreurMesure(Exception):
    """Arrêt de la mesure avec un message destiné à l'utilisateur."""


# Fonctions pures (testées sans caméra)


def schemas_authentification(entete: str) -> list[str]:
    """Schémas annoncés dans un en-tête WWW-Authenticate (requests joint plusieurs en-têtes par des virgules)."""
    trouves = re.findall(r"(?:^|,)\s*(Basic|Digest|Bearer|Negotiate|NTLM)\b", entete or "", flags=re.IGNORECASE)
    resultat: list[str] = []
    for schema in trouves:
        schema = schema.capitalize() if schema.upper() != "NTLM" else "NTLM"
        if schema not in resultat:
            resultat.append(schema)
    return resultat


def choisir_auth(schemas: list[str], utilisateur: str, mot_de_passe: str) -> AuthBase | None:
    """Digest de préférence, Basic seulement s'il est le seul annoncé, None si aucun des deux."""
    if "Digest" in schemas:
        return HTTPDigestAuth(utilisateur, mot_de_passe)
    if "Basic" in schemas:
        return HTTPBasicAuth(utilisateur, mot_de_passe)
    return None


def statistiques(durees_ms: list[float]) -> dict[str, float]:
    """Minimum, médiane, 95e centile, maximum et moyenne, en millisecondes."""
    if not durees_ms:
        raise ValueError("aucune durée")
    p95 = statistics.quantiles(durees_ms, n=20, method="inclusive")[18] if len(durees_ms) > 1 else durees_ms[0]
    return {
        "n": len(durees_ms),
        "min": min(durees_ms),
        "mediane": statistics.median(durees_ms),
        "p95": p95,
        "max": max(durees_ms),
        "moyenne": statistics.fmean(durees_ms),
    }


def infos_appareil(xml_texte: str) -> dict[str, str]:
    """Modèle, type et micrologiciel tirés de la réponse ISAPI deviceInfo (sans numéro de série ni adresse MAC)."""
    racine = ET.fromstring(xml_texte)
    voulus = {"deviceType", "model", "firmwareVersion", "firmwareReleasedDate"}
    infos: dict[str, str] = {}
    for element in racine.iter():
        nom = element.tag.rsplit("}", 1)[-1]
        if nom in voulus and element.text:
            infos[nom] = element.text.strip()
    return infos


# Accès à la caméra


@dataclass
class Contexte:
    adresse: str
    utilisateur: str
    mot_de_passe: str = field(repr=False)
    cadence: float


def charger_contexte(chemin_config: Path | None, chemin_env: Path, adresse: str | None) -> Contexte:
    if chemin_config is None:
        chemin_config = RACINE / "config.toml"
        if not chemin_config.exists():
            chemin_config = RACINE / "config.exemple.toml"
    with chemin_config.open("rb") as f:
        camera = tomllib.load(f).get("camera", {})
    secrets = dotenv_values(chemin_env) if chemin_env.exists() else {}
    utilisateur = secrets.get("CAMERA_UTILISATEUR") or ""
    mot_de_passe = secrets.get("CAMERA_MOT_DE_PASSE") or ""
    if not utilisateur or not mot_de_passe:
        raise ErreurMesure(f"CAMERA_UTILISATEUR et CAMERA_MOT_DE_PASSE doivent être remplis dans {chemin_env}")
    return Contexte(adresse or camera["adresse_camera"], utilisateur, mot_de_passe, float(camera.get("cadence", 1.0)))


@dataclass
class Sonde:
    statut_sans_identifiants: int
    schemas: list[str]
    auth: AuthBase | None = field(repr=False)
    infos: dict[str, str]


def sonder(session: requests.Session, ctx: Contexte) -> Sonde:
    """Une requête sans identifiants pour lire les schémas, puis une seule requête avec identifiants."""
    try:
        r = session.get(ctx.adresse, timeout=DELAIS)
    except requests.RequestException as e:
        raise ErreurMesure(f"caméra injoignable à {ctx.adresse} : {type(e).__name__}") from e
    schemas = schemas_authentification(r.headers.get("WWW-Authenticate", ""))
    auth = None
    if r.status_code == 401:
        auth = choisir_auth(schemas, ctx.utilisateur, ctx.mot_de_passe)
        if auth is None:
            raise ErreurMesure(f"schémas non pris en charge : {schemas or 'aucun'}")
        r2 = session.get(ctx.adresse, auth=auth, timeout=DELAIS)
        if r2.status_code in (401, 403):
            raise ErreurMesure(f"identifiants refusés (HTTP {r2.status_code}) ; vérifier .env avant de réessayer")
        if r2.status_code != 200:
            raise ErreurMesure(f"la caméra refuse la requête avec identifiants : HTTP {r2.status_code} {r2.reason}")
    elif r.status_code == 404:
        raise ErreurMesure("chemin introuvable (HTTP 404) ; essayer /ISAPI/Streaming/channels/101/picture")
    elif r.status_code != 200:
        raise ErreurMesure(f"réponse inattendue sans identifiants : HTTP {r.status_code}")
    infos: dict[str, str] = {}
    base = re.match(r"^https?://[^/]+", ctx.adresse)
    if base:
        try:
            ri = session.get(base.group(0) + CHEMIN_INFO_APPAREIL, auth=auth, timeout=DELAIS)
            if ri.status_code == 200:
                infos = infos_appareil(ri.text)
        except (requests.RequestException, ET.ParseError):
            pass
    return Sonde(r.status_code, schemas, auth, infos)


@dataclass
class Mesures:
    durees_ms: list[float] = field(default_factory=list)
    tailles_octets: list[int] = field(default_factory=list)
    decodage_ms: list[float] = field(default_factory=list)
    resolutions: set[tuple[int, int]] = field(default_factory=set)
    types_contenu: set[str] = field(default_factory=set)
    echecs: list[str] = field(default_factory=list)


def lire_instantane(session: requests.Session, adresse: str, auth: AuthBase | None) -> tuple[bytes, float, str]:
    debut = time.perf_counter()
    r = session.get(adresse, auth=auth, timeout=DELAIS)
    duree_ms = (time.perf_counter() - debut) * 1000
    r.raise_for_status()
    return r.content, duree_ms, r.headers.get("Content-Type", "")


def mesurer(session: requests.Session, adresse: str, auth: AuthBase | None, n: int) -> Mesures:
    m = Mesures()
    for i in range(n):
        try:
            contenu, duree_ms, type_contenu = lire_instantane(session, adresse, auth)
        except requests.RequestException as e:
            m.echecs.append(f"requête {i + 1} : {type(e).__name__}")
            continue
        m.durees_ms.append(duree_ms)
        m.tailles_octets.append(len(contenu))
        m.types_contenu.add(type_contenu)
        debut = time.perf_counter()
        with Image.open(io.BytesIO(contenu)) as image:
            image.load()
            m.resolutions.add(image.size)
        m.decodage_ms.append((time.perf_counter() - debut) * 1000)
    return m


def rapport(ctx: Contexte, sonde: Sonde, m: Mesures, n: int) -> str:
    s = statistiques(m.durees_ms)
    d = statistiques(m.decodage_ms)
    taille_ko = statistics.fmean(m.tailles_octets) / 1024
    verdict = "respectée" if s["mediane"] <= SEUIL_ENF_P2_MS else "NON respectée"
    infos = (
        ", ".join(f"{k} = {v}" for k, v in sonde.infos.items())
        or "non disponible (droits insuffisants ou chemin absent)"
    )
    schemas = ", ".join(sonde.schemas) or "aucun"
    t_min, t_max = min(m.tailles_octets) / 1024, max(m.tailles_octets) / 1024
    resolutions = ", ".join(f"{w} x {h}" for w, h in sorted(m.resolutions))
    lignes = [
        "# Mesures de la caméra du laboratoire",
        "",
        f"- Date : {datetime.now():%Y-%m-%d %H:%M}",
        f"- Poste : {platform.node()} ({platform.platform()}), Python {platform.python_version()}",
        f"- Adresse : {ctx.adresse}",
        f"- Appareil (ISAPI) : {infos}",
        f"- Sans identifiants : HTTP {sonde.statut_sans_identifiants} ; schémas annoncés : {schemas}",
        f"- Authentification utilisée : {type(sonde.auth).__name__ if sonde.auth else 'aucune'}",
        f"- Résolution de l'instantané : {resolutions} ; type : {', '.join(sorted(m.types_contenu))}",
        f"- Taille moyenne du JPEG : {taille_ko:.1f} Kio (de {t_min:.1f} à {t_max:.1f})",
        "",
        f"## Temps de réponse ({s['n']} requêtes réussies sur {n}, session HTTP réutilisée, "
        f"délais {DELAIS[0]} s et {DELAIS[1]} s)",
        "",
        "| min | médiane | 95e centile | max | moyenne |",
        "|---|---|---|---|---|",
        "| " + " | ".join(f"{s[c]:.0f} ms" for c in ("min", "mediane", "p95", "max", "moyenne")) + " |",
        "",
        f"ENF-P2 (médiane au plus {SEUIL_ENF_P2_MS:.0f} ms) : {verdict}.",
        "",
        f"Décodage Pillow : médiane {d['mediane']:.1f} ms, maximum {d['max']:.1f} ms.",
    ]
    if m.echecs:
        lignes += ["", f"## Échecs ({len(m.echecs)})", "", *[f"- {e}" for e in m.echecs]]
    return "\n".join(lignes) + "\n"


def enregistrer_sequence(
    session: requests.Session, adresse: str, auth: AuthBase | None, dossier: Path, duree_s: float, cadence: float
) -> int:
    """Enregistre les JPEG bruts (000001.jpg, ...) et index.csv ; Ctrl+C arrête proprement."""
    dossier.mkdir(parents=True, exist_ok=False)
    periode = 1.0 / cadence
    numero = 0
    debut = time.monotonic()
    with (dossier / "index.csv").open("w", newline="", encoding="utf-8") as f:
        ecrivain = csv.writer(f)
        ecrivain.writerow(["numero", "horodatage", "fichier", "duree_ms"])
        try:
            while numero * periode < duree_s:
                prochaine = debut + numero * periode
                attente = prochaine - time.monotonic()
                if attente > 0:
                    time.sleep(attente)
                numero += 1
                horodatage = datetime.now()
                try:
                    contenu, duree_ms, _ = lire_instantane(session, adresse, auth)
                except requests.RequestException as e:
                    print(f"  image {numero} : échec ({type(e).__name__})")
                    continue
                fichier = f"{numero:06d}.jpg"
                (dossier / fichier).write_bytes(contenu)
                ecrivain.writerow([numero, horodatage.isoformat(timespec="milliseconds"), fichier, f"{duree_ms:.0f}"])
                if numero % 30 == 0:
                    print(f"  {numero} images ({time.monotonic() - debut:.0f} s)")
        except KeyboardInterrupt:
            print("  arrêt demandé")
    return sum(1 for _ in dossier.glob("*.jpg"))


def principal(arguments: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(prog="python -m outils.mesures_dep", description=__doc__.splitlines()[0])
    parseur.add_argument(
        "--config", type=Path, help="config.toml (par défaut : config.toml, sinon config.exemple.toml)"
    )
    parseur.add_argument("--env", type=Path, default=RACINE / ".env")
    parseur.add_argument("--adresse", help="remplace adresse_camera de la configuration")
    commandes = parseur.add_subparsers(dest="commande", required=True)
    commandes.add_parser("sonde", help="authentification et identification de l'appareil")
    p_lat = commandes.add_parser("latence", help="temps de réponse, taille et résolution ; rapport dans docs/mesures/")
    p_lat.add_argument("-n", type=int, default=100)
    p_seq = commandes.add_parser("sequence", help="enregistre une séquence dans sequences/<nom>_<date>/")
    p_seq.add_argument("--nom", required=True, help="ex. scene_vide, passages")
    p_seq.add_argument("--duree", type=float, default=300.0, help="secondes (défaut 300)")
    p_seq.add_argument("--cadence", type=float, help="images par seconde (défaut : celle de la configuration)")
    args = parseur.parse_args(arguments)

    try:
        ctx = charger_contexte(args.config, args.env, args.adresse)
        with requests.Session() as session:
            sonde = sonder(session, ctx)
            print(
                f"Caméra jointe : schémas {sonde.schemas or 'aucun'}, authentification "
                f"{type(sonde.auth).__name__ if sonde.auth else 'aucune'}"
            )
            for cle, valeur in sonde.infos.items():
                print(f"  {cle} : {valeur}")
            if args.commande == "latence":
                print(f"Mesure sur {args.n} requêtes...")
                m = mesurer(session, ctx.adresse, sonde.auth, args.n)
                if not m.durees_ms:
                    raise ErreurMesure(f"aucune requête réussie ({m.echecs[0] if m.echecs else ''})")
                texte = rapport(ctx, sonde, m, args.n)
                sortie = RACINE / "docs" / "mesures" / f"camera_{datetime.now():%Y-%m-%d_%Hh%M}.md"
                sortie.parent.mkdir(parents=True, exist_ok=True)
                sortie.write_text(texte, encoding="utf-8")
                print(texte)
                print(f"Rapport écrit dans {sortie.relative_to(RACINE)}")
            elif args.commande == "sequence":
                cadence = args.cadence or ctx.cadence
                dossier = RACINE / "sequences" / f"{args.nom}_{datetime.now():%Y-%m-%d_%Hh%M}"
                print(f"Enregistrement de {args.duree:.0f} s à {cadence} image/s dans {dossier.relative_to(RACINE)}")
                total = enregistrer_sequence(session, ctx.adresse, sonde.auth, dossier, args.duree, cadence)
                print(f"{total} images enregistrées")
    except ErreurMesure as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(principal())
