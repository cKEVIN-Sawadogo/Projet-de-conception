"""Tests du script d'endurance : résumé des relevés, mesure de la mémoire, lancement court et interruption."""

import csv
import logging
import multiprocessing
import subprocess
import sys

import psutil
import pytest

from outils import endurance
from outils.endurance import COLONNES, CompteurErreurs, Releve, executer, main, memoire_mo, resumer, texte_resume
from tests import doublures
from tests.integration import attendre, construire

PAS_S = 900.0
"""20 relevés espacés de 15 min : un essai de 4 h 45, dont la première heure sert d'échauffement."""


def releves(debut_mo, fin_mo, nombre=20, exceptions=0, redemarrages=0):
    """Mémoire à debut_mo pendant la première moitié des relevés, puis à fin_mo."""
    return [
        Releve(PAS_S * i, debut_mo if i < nombre // 2 else fin_mo, 0.0, 120 * i, i,
               exceptions if i == nombre - 1 else 0, 0, redemarrages if i == nombre - 1 else 0)
        for i in range(nombre)
    ]  # fmt: skip


def test_resumer_stable():
    resume = resumer(releves(100.0, 105.0))
    assert resume.memoire_debut_mo == pytest.approx(100.0)
    assert resume.memoire_fin_mo == pytest.approx(105.0)
    assert resume.hausse_mo == pytest.approx(5.0)
    assert resume.hausse_relative == pytest.approx(0.05)
    assert resume.duree_s == PAS_S * 19
    assert resume.stable


def test_resumer_fuite():
    assert not resumer(releves(100.0, 150.0)).stable


def test_seuil_de_dix_pour_cent():
    assert resumer(releves(100.0, 109.9)).stable
    assert not resumer(releves(100.0, 110.0)).stable


def test_resumer_exception_ou_redemarrage():
    assert not resumer(releves(100.0, 100.0, exceptions=1)).stable
    assert not resumer(releves(100.0, 100.0, redemarrages=1)).stable


def test_resumer_compte_principal_et_calcul():
    premier = Releve(0.0, 60.0, 40.0, 0, 0, 0, 0, 0)
    dernier = Releve(60.0, 61.0, 44.0, 120, 1, 0, 0, 0)
    assert resumer([premier, dernier]).hausse_mo == pytest.approx(5.0)


def test_resumer_peu_de_releves():
    seul = resumer(releves(100.0, 100.0, nombre=1))
    assert seul.hausse_mo == 0.0
    assert resumer(releves(100.0, 110.0, nombre=2)).hausse_mo == pytest.approx(10.0)


def test_resumer_vide():
    with pytest.raises(ValueError):
        resumer([])


def test_memoire_sans_processus_calcul():
    assert memoire_mo(None) == 0.0
    assert memoire_mo(psutil.Process()) > 0.0
    enfant = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.5)"])
    processus = psutil.Process(enfant.pid)
    enfant.wait()
    assert memoire_mo(processus) == 0.0


def test_texte_resume(tmp_path):
    texte = texte_resume(resumer(releves(100.0, 105.0)), tmp_path / "endurance-x.csv")
    assert "stable" in texte
    assert "5,0 Mo" in texte
    assert "5,0 %" in texte
    assert "endurance-x.csv" in texte
    assert "instable" in texte_resume(resumer(releves(100.0, 150.0)), tmp_path / "endurance-x.csv")


def _lire_csv(dossier):
    (chemin,) = dossier.glob("endurance-*.csv")
    with chemin.open(encoding="utf-8", newline="") as fichier:
        return list(csv.reader(fichier))


def test_lancement_court(tmp_path):
    sortie = tmp_path / "nouveau" / "mesures"
    resume = executer(4, 1, True, sortie)
    lignes = _lire_csv(sortie)
    assert tuple(lignes[0]) == COLONNES
    assert len(lignes) >= 3
    assert int(lignes[-1][COLONNES.index("images")]) > 0
    (rapport,) = sortie.glob("endurance-*.md")
    assert "Verdict" in rapport.read_text(encoding="utf-8")
    assert resume.erreurs == 0
    assert resume.interruptions == 0
    assert not multiprocessing.active_children()


def test_interruption_ecrit_le_resume(tmp_path):
    appels = []

    def attente(duree):
        appels.append(duree)
        if len(appels) == 3:
            raise KeyboardInterrupt

    resume = executer(3600, 1, True, tmp_path, attente=attente)
    assert len(_lire_csv(tmp_path)) >= 2
    (rapport,) = tmp_path.glob("endurance-*.md")
    assert resume.interrompu
    assert "interrompu" in rapport.read_text(encoding="utf-8")
    assert not multiprocessing.active_children()


def test_refus_sans_composants(tmp_path, monkeypatch):
    monkeypatch.setattr(endurance, "composants_prets", lambda: False)
    assert main(["--duree", "1", "--sortie", str(tmp_path)]) == 2
    assert not list(tmp_path.iterdir())


def test_resumer_ignore_la_premiere_heure():
    demarrage = [Releve(float(t), 50.0, 2.0, 0, 0, 0, 0, 0) for t in range(0, 3600, 600)]
    regime = [Releve(float(t), 51.0, 49.0, t, 1, 0, 0, 0) for t in range(3600, 3 * 3600, 600)]
    resume = resumer(demarrage + regime)
    assert resume.memoire_debut_mo == pytest.approx(100.0)
    assert resume.hausse_mo == pytest.approx(0.0)
    assert resume.echauffement_respecte
    assert resume.stable


def test_essai_plus_court_que_l_echauffement(tmp_path):
    resume = resumer([Releve(0.0, 50.0, 2.0, 0, 0, 0, 0, 0), Releve(5.0, 51.0, 49.0, 10, 1, 0, 0, 0)])
    assert not resume.echauffement_respecte
    assert not resume.stable
    texte = texte_resume(resume, tmp_path / "e.csv")
    assert "Verdict : indéterminé" in texte
    assert "instable" not in texte
    assert "Mémoire au début" in texte
    assert "première heure" not in texte.split("Verdict")[0]


def test_resumer_interruption_instable():
    regime = [Releve(float(t), 50.0, 50.0, t, 1, 0, 0, 0) for t in range(3600, 3 * 3600, 600)]
    stable = resumer(regime)
    assert stable.stable
    coupure = regime[:-1] + [Releve(regime[-1].instant_s, 50.0, 0.0, 0, 1, 0, 0, 0, interruptions=1)]
    assert resumer(coupure).interruptions == 1
    assert not resumer(coupure).stable


def test_calcul_mort_compte_une_interruption(tmp_path):
    def fabrique(dossier):
        return construire("doublures", dossier, sobre=True, cible_calcul=doublures.cible_morte)

    resume = executer(4, 1, True, tmp_path, fabrique=fabrique)
    assert resume.interruptions == 1
    assert "Interruptions de la surveillance : 1" in next(tmp_path.glob("*.md")).read_text(encoding="utf-8")


def test_erreurs_journalisees_comptees(tmp_path):
    def fabrique(dossier):
        systeme = construire("doublures", dossier, sobre=True)

        def panne(*args):
            raise OSError("disque plein")

        systeme.journal.enregistrer = panne
        return systeme

    resume = executer(4, 1, True, tmp_path, fabrique=fabrique)
    assert resume.erreurs >= 1
    assert not logging.getLogger().handlers or all(
        not isinstance(h, CompteurErreurs) for h in logging.getLogger().handlers
    )


def test_compteur_erreurs():
    compteur = CompteurErreurs()
    racine = logging.getLogger()
    racine.addHandler(compteur)
    try:
        logging.getLogger("essai").warning("avertissement")
        logging.getLogger("essai").error("panne")
    finally:
        racine.removeHandler(compteur)
    assert compteur.prendre() == 1
    assert compteur.prendre() == 0


def test_resume_ecrit_si_le_dossier_temporaire_reste_verrouille(tmp_path):
    ouverts = []

    def fabrique(dossier):
        ouverts.append((dossier / "verrou.sqlite3").open("w"))  # comme une base SQLite restée ouverte
        return construire("doublures", dossier, sobre=True)

    try:
        executer(3, 1, True, tmp_path, fabrique=fabrique)
    finally:
        for fichier in ouverts:
            fichier.close()
    assert list(tmp_path.glob("endurance-*.md"))


def test_detecteur_sobre(tmp_path):
    systeme = construire("doublures", tmp_path, sobre=True)
    orchestrateur = systeme.orchestrateur
    try:
        orchestrateur.demarrer()
        assert attendre(orchestrateur, lambda: len(systeme.notificateur.evenements) >= 1)
        assert attendre(orchestrateur, lambda: orchestrateur.etat().derniere_trame.numero >= 6)
        assert len(orchestrateur._detecteur.soumis) <= 1
    finally:
        orchestrateur.fermer()


def test_memoire_privee_utilisee():
    """La mesure suit la colonne Mémoire du Gestionnaire des tâches (ensemble de travail privé), pas la réserve."""
    attendu = psutil.Process().memory_full_info().uss / (1024 * 1024)
    assert memoire_mo(psutil.Process()) == pytest.approx(attendu, rel=0.25)
