"""Tests du banc d'essai de performance (issue #16), sur CPU et en quelques itérations."""

import csv

import pytest

from outils import banc_performance as banc


def test_statistiques_mediane_et_95e_centile():
    s = banc.statistiques([float(x) for x in range(1, 101)])
    assert s["mediane"] == 50.5 and 94.0 <= s["p95"] <= 96.0 and s["n"] == 100


def test_cas_mesures():
    cas = banc.cas_de_mesure()
    assert ((640, 480), (320, 240)) in cas and ((640, 480), (640, 480)) in cas
    assert any(taille[0] > 640 for taille, _ in cas)  # « et plus »


def test_mesurer_un_moteur_cpu(tmp_path):
    lignes = banc.mesurer("cpu", [((320, 240), (320, 240))], rechauffement=2, iterations=5, processus=False)
    assert {ligne["mesure"] for ligne in lignes} == {"calcul", "analyse"}
    for ligne in lignes:
        assert ligne["moteur"] == "CPU" and ligne["n"] == 5 and ligne["mediane_ms"] > 0
        assert ligne["p95_ms"] >= ligne["mediane_ms"]


def test_bout_en_bout_par_le_processus_calcul():
    (ligne,) = banc.mesurer_processus("cpu", (320, 240), (320, 240), rechauffement=2, iterations=4)
    assert ligne["mesure"] == "bout_en_bout" and ligne["n"] == 4 and ligne["mediane_ms"] > 0


def test_rapport_ecrit_markdown_et_csv(tmp_path):
    lignes = banc.mesurer("cpu", [((320, 240), (320, 240))], rechauffement=1, iterations=3, processus=False)
    md, fichier_csv = banc.ecrire_rapport(lignes, banc.materiel(), tmp_path)
    texte = md.read_text(encoding="utf-8")
    assert "Python" in texte and "numpy" in texte and "| CPU |" in texte
    with fichier_csv.open(encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == len(lignes)


def test_gpu_absent_signale_sans_planter(monkeypatch):
    from videosurveillance.calcul import moteur_gpu

    class SansGPU:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("aucun GPU OpenCL trouvé")

    monkeypatch.setattr(moteur_gpu, "MoteurCalculGPU", SansGPU)
    with pytest.raises(banc.MoteurIndisponible, match="aucun GPU"):
        banc.creer_moteur("gpu")
