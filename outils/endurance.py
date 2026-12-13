"""Essai d'endurance (ENF-F3) : le système tourne longtemps et la mémoire est relevée à intervalle fixe.

Lancement : python -m outils.endurance [--duree 28800] [--periode 60] [--doublures] [--sortie docs/mesures]

Le système tourne sans fenêtre sur une séquence synthétique avec un mouvement, et cycle() est appelé toutes les
100 ms comme par l'écran de contrôle. Les notificateurs sont factices : aucun courriel n'est envoyé. --doublures
remplace le Calcul, la Détection et le Journal par les doublures des tests. Chaque relevé est écrit dans un fichier
CSV dès qu'il est pris ; à la fin, ou après Ctrl+C, un résumé en Markdown est écrit à côté.
"""

from __future__ import annotations

import argparse
import csv
import logging
import statistics
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import astuple, dataclass, fields, replace
from datetime import datetime
from pathlib import Path

import psutil

from tests.integration import Systeme, composants_prets, construire

journal = logging.getLogger(__name__)

HAUSSE_RELATIVE_MAX = 0.10
"""ENF-F3 : la mémoire doit monter de moins de 10 % après la première heure."""
ECHAUFFEMENT_S = 3600.0
"""ENF-F3 : la première heure est exclue du verdict ; le processus CALCUL y charge aussi ses bibliothèques."""
PERIODE_CYCLE_S = 0.1
OCTETS_PAR_MO = 1024 * 1024


@dataclass(frozen=True)
class Releve:
    instant_s: float
    memoire_principal_mo: float
    memoire_calcul_mo: float
    images: int
    alertes: int
    erreurs: int
    """Messages de niveau ERROR ou plus journalisés pendant la période (cycle() attrape lui-même ses exceptions)."""
    changements_camera: int
    redemarrages_calcul: int
    interruptions: int = 0
    """Arrêts de la surveillance que l'essai n'a pas demandés (processus CALCUL mort, par exemple)."""

    @property
    def memoire_totale_mo(self) -> float:
        return self.memoire_principal_mo + self.memoire_calcul_mo


COLONNES = tuple(champ.name for champ in fields(Releve))


@dataclass(frozen=True)
class Resume:
    duree_s: float
    memoire_debut_mo: float
    memoire_fin_mo: float
    hausse_mo: float
    hausse_relative: float
    erreurs: int
    interruptions: int
    redemarrages_calcul: int
    changements_camera: int
    images: int
    alertes: int
    echauffement_respecte: bool
    """Faux si l'essai est plus court que l'échauffement : le verdict n'est alors qu'indicatif."""
    stable: bool
    interrompu: bool = False
    """Vrai si l'essai a été arrêté par Ctrl+C avant la durée prévue."""


class CompteurErreurs(logging.Handler):
    """Compte les messages de niveau ERROR ou plus, y compris ceux des exceptions attrapées par cycle()."""

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self._nombre = 0

    def emit(self, record: logging.LogRecord) -> None:
        self._nombre += 1

    def prendre(self) -> int:
        """Nombre de messages depuis le dernier appel."""
        nombre, self._nombre = self._nombre, 0
        return nombre


def memoire_mo(processus: psutil.Process | None) -> float:
    """Ensemble de travail privé en Mo (1 Mo = 1 048 576 octets) ; 0 si le processus n'existe pas ou plus.

    C'est la colonne Mémoire du Gestionnaire des tâches. La mémoire privée réservée (environ 390 Mo par processus
    avec numpy) diluerait une fuite dans le seuil de 10 % d'ENF-F3. Sans droit de lecture : mémoire résidente.
    """
    if processus is None:
        return 0.0
    try:
        return processus.memory_full_info().uss / OCTETS_PAR_MO
    except psutil.AccessDenied:
        pass
    except psutil.Error:
        return 0.0
    try:
        return processus.memory_info().rss / OCTETS_PAR_MO
    except psutil.Error:
        return 0.0


def resumer(releves: list[Releve]) -> Resume:
    """Début et fin : médianes de la mémoire totale sur les premiers et derniers 10 % des relevés (au moins un).

    Les relevés de l'échauffement sont écartés ; s'il n'en reste aucun, tous servent et le verdict est indicatif.
    """
    if not releves:
        raise ValueError("Aucun relevé à résumer.")
    utiles = [r for r in releves if r.instant_s - releves[0].instant_s >= ECHAUFFEMENT_S]
    echauffement_respecte = bool(utiles)
    utiles = utiles or releves
    tranche = max(1, len(utiles) // 10)
    debut = statistics.median(r.memoire_totale_mo for r in utiles[:tranche])
    fin = statistics.median(r.memoire_totale_mo for r in utiles[-tranche:])
    dernier = releves[-1]
    erreurs = sum(r.erreurs for r in releves)
    interruptions = sum(r.interruptions for r in releves)
    redemarrages = sum(r.redemarrages_calcul for r in releves)
    hausse = fin - debut
    hausse_relative = hausse / debut if debut > 0 else 0.0
    return Resume(
        duree_s=dernier.instant_s - releves[0].instant_s,
        memoire_debut_mo=debut,
        memoire_fin_mo=fin,
        hausse_mo=hausse,
        hausse_relative=hausse_relative,
        erreurs=erreurs,
        interruptions=interruptions,
        redemarrages_calcul=redemarrages,
        changements_camera=sum(r.changements_camera for r in releves),
        images=dernier.images,
        alertes=dernier.alertes,
        echauffement_respecte=echauffement_respecte,
        stable=echauffement_respecte
        and hausse_relative < HAUSSE_RELATIVE_MAX
        and erreurs == 0
        and interruptions == 0
        and redemarrages == 0,
    )


def _mo(valeur: float) -> str:
    return f"{valeur:.1f} Mo".replace(".", ",")


def _pourcent(valeur: float) -> str:
    return f"{valeur * 100:.1f} %".replace(".", ",")


def _verdict(resume: Resume) -> str:
    if not resume.echauffement_respecte:
        return "indéterminé"
    return "stable" if resume.stable else "instable"


def texte_resume(resume: Resume, chemin_csv: Path) -> str:
    heures = resume.duree_s / 3600
    libelle_debut = "Mémoire après la première heure" if resume.echauffement_respecte else "Mémoire au début"
    lignes = [
        "# Essai d'endurance",
        "",
        f"- Relevés : `{chemin_csv.name}`",
        f"- Durée : {resume.duree_s:.0f} s ({heures:.2f} h)".replace(".", ","),
        f"- {libelle_debut} : {_mo(resume.memoire_debut_mo)}",
        f"- Mémoire à la fin : {_mo(resume.memoire_fin_mo)}",
        f"- Hausse : {_mo(resume.hausse_mo)}, soit {_pourcent(resume.hausse_relative)} "
        f"(limite d'ENF-F3 : moins de {_pourcent(HAUSSE_RELATIVE_MAX)})",
        f"- Images reçues : {resume.images}",
        f"- Alertes envoyées au notificateur factice : {resume.alertes}",
        f"- Interruptions de la surveillance : {resume.interruptions}",
        f"- Erreurs journalisées : {resume.erreurs}",
        f"- Redémarrages du processus CALCUL : {resume.redemarrages_calcul}",
        f"- Changements d'état de la caméra : {resume.changements_camera}",
        "",
        f"**Verdict : {_verdict(resume)}.**",
        "",
    ]
    if not resume.echauffement_respecte:
        lignes += ["Essai plus court qu'une heure : la hausse est mesurée depuis le démarrage, à titre indicatif.", ""]
    if resume.interrompu:
        lignes += ["Essai interrompu par Ctrl+C avant la durée prévue.", ""]
    return "\n".join(lignes)


def executer(
    duree_s: float,
    periode_s: float,
    doublures: bool,
    sortie: Path,
    *,
    horloge: Callable[[], float] = time.monotonic,
    attente: Callable[[float], None] = time.sleep,
    fabrique: Callable[[Path], Systeme] | None = None,
) -> Resume:
    """Fait tourner le système duree_s secondes ; un relevé toutes les periode_s secondes et un dernier à la fin.

    fabrique construit le système dans un dossier temporaire (par défaut : construire avec sobre=True).
    """
    if fabrique is None:
        version = "doublures" if doublures else "reel"
        fabrique = lambda dossier: construire(version, dossier, sobre=True)  # noqa: E731
    sortie.mkdir(parents=True, exist_ok=True)
    nom = f"endurance-{datetime.now():%Y-%m-%d-%H%M%S}"
    chemin_csv, chemin_resume = sortie / f"{nom}.csv", sortie / f"{nom}.md"
    releves: list[Releve] = []
    interrompu = False
    compteur = CompteurErreurs()
    logging.getLogger().addHandler(compteur)
    try:
        # ignore_cleanup_errors : sous Windows, une base SQLite restée ouverte empêcherait le nettoyage.
        with (
            tempfile.TemporaryDirectory(prefix="endurance-", ignore_cleanup_errors=True) as dossier,
            chemin_csv.open("w", encoding="utf-8", newline="") as fichier_csv,
        ):
            interrompu = _boucle(
                fabrique(Path(dossier)), duree_s, periode_s, horloge, attente, compteur, fichier_csv, releves
            )
    finally:
        logging.getLogger().removeHandler(compteur)
        if releves:
            resume = replace(resumer(releves), interrompu=interrompu)
            chemin_resume.write_text(texte_resume(resume, chemin_csv), encoding="utf-8")
    return resume


def _boucle(systeme, duree_s, periode_s, horloge, attente, compteur, fichier_csv, releves) -> bool:
    """Boucle de l'essai ; renvoie vrai si elle a été interrompue par Ctrl+C. Ferme toujours l'Orchestrateur."""
    orchestrateur = systeme.orchestrateur
    principal = psutil.Process()
    ecrivain = csv.writer(fichier_csv)
    ecrivain.writerow(COLONNES)
    periode = {"changements": 0, "redemarrages": 0, "interruptions": 0}
    images = 0
    derniere_trame, dernier_etat, dernier_pid, processus_calcul = None, None, None, None
    surveillance_coupee = False
    debut = horloge()

    def relever() -> None:
        releve = Releve(
            horloge() - debut, memoire_mo(principal), memoire_mo(processus_calcul), images,
            len(systeme.notificateur.evenements), compteur.prendre(), periode["changements"],
            periode["redemarrages"], periode["interruptions"],
        )  # fmt: skip
        periode.update(changements=0, redemarrages=0, interruptions=0)
        releves.append(releve)
        ecrivain.writerow(astuple(releve))
        fichier_csv.flush()

    interrompu = False
    try:
        orchestrateur.demarrer()
        prochain_releve = debut
        while horloge() - debut < duree_s:
            orchestrateur.cycle()
            etat = orchestrateur.etat()
            if etat.derniere_trame is not None and etat.derniere_trame is not derniere_trame:
                derniere_trame = etat.derniere_trame
                images += 1
            if etat.etat_camera != dernier_etat:
                if dernier_etat is not None:
                    periode["changements"] += 1
                dernier_etat = etat.etat_camera
            coupee = not etat.active and not etat.arret_en_cours
            if coupee and not surveillance_coupee:
                periode["interruptions"] += 1  # l'essai ne demande jamais d'arrêt : toute coupure est une panne
            surveillance_coupee = coupee
            pid = getattr(orchestrateur._processus, "pid", None)
            if pid != dernier_pid:
                if dernier_pid is not None and pid is not None:
                    periode["redemarrages"] += 1
                dernier_pid, processus_calcul = pid, _processus(pid)
            if horloge() >= prochain_releve:
                relever()
                prochain_releve += periode_s
            attente(PERIODE_CYCLE_S)
        relever()
    except KeyboardInterrupt:
        # Pas de relevé final : sous Windows, Ctrl+C atteint aussi le processus CALCUL, qui compterait pour 0 Mo.
        journal.warning("Essai interrompu par l'utilisateur")
        interrompu = True
    finally:
        orchestrateur.fermer()
    return interrompu


def _processus(pid: int | None) -> psutil.Process | None:
    if pid is None:
        return None
    try:
        return psutil.Process(pid)
    except psutil.Error:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Essai d'endurance du système de vidéosurveillance (ENF-F3).")
    parser.add_argument("--duree", type=float, default=8 * 3600, help="durée en secondes (8 h par défaut)")
    parser.add_argument("--periode", type=float, default=60, help="secondes entre deux relevés (60 par défaut)")
    parser.add_argument("--doublures", action="store_true", help="Calcul, Détection et Journal des tests")
    parser.add_argument("--sortie", type=Path, default=Path("docs/mesures"), help="dossier des relevés")
    arguments = parser.parse_args(argv)
    if not arguments.doublures and not composants_prets():
        print("Les composants Calcul et Détection ne sont pas encore livrés : relancez avec --doublures.")
        return 2
    logging.basicConfig(level=logging.WARNING)
    try:
        resume = executer(arguments.duree, arguments.periode, arguments.doublures, arguments.sortie)
    except KeyboardInterrupt:
        print("Essai interrompu pendant la fermeture ; les relevés déjà pris sont dans le fichier CSV.")
        return 130
    print(f"Verdict : {_verdict(resume)} (hausse {_pourcent(resume.hausse_relative)}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
