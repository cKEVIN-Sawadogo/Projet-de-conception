"""Tests de l'outil de validation de la détection (issue #15 ; ENF-F1, ENF-F2)."""

import numpy as np
import pytest
from PIL import Image

from outils import valider_detection as vd
from videosurveillance.calcul import moteur_cpu as mc


def test_lire_etiquettes(tmp_path):
    chemin = tmp_path / "etiquettes.csv"
    chemin.write_text("debut,fin,nature\n10,14,passant\n# commentaire ignoré\n30,31,main\n", encoding="utf-8")
    assert vd.lire_etiquettes(chemin) == [vd.Passage(10, 14, "passant"), vd.Passage(30, 31, "main")]


def test_lire_etiquettes_absentes(tmp_path):
    assert vd.lire_etiquettes(tmp_path / "absent.csv") == []


def test_evaluer_rappel_precision_et_fausses_alarmes():
    passages = [vd.Passage(10, 14, "passant"), vd.Passage(30, 31, "main"), vd.Passage(50, 52, "passant")]
    # 12 : dans le 1er ; 33 : dans la tolérance du 2e ; 80 et 90 : fausses alarmes ; le 3e est manqué
    m = vd.evaluer([12, 13, 33, 80, 90], passages, nb_images=3600, cadence=1.0, tolerance=2)
    assert (m["detectes"], m["passages"]) == (2, 3)
    assert m["rappel"] == pytest.approx(2 / 3)
    assert m["fausses_alarmes"] == 2 and m["fa_par_heure"] == pytest.approx(2.0)
    assert m["precision"] == pytest.approx(3 / 5)


def test_evaluer_sans_evenement_ni_passage():
    m = vd.evaluer([], [], nb_images=300, cadence=1.0)
    assert m["rappel"] is None and m["precision"] is None and m["fausses_alarmes"] == 0


def test_evenements_confirmes_sur_n_images():
    zones = [False, True, True, True, True, False, True, False]
    assert vd.evenements_confirmes(zones, n_images=2) == [3, 5]  # numéros d'image à partir de 1
    assert vd.evenements_confirmes(zones, n_images=1) == [2, 3, 4, 5, 7]


def test_constantes_de_seuil_temporaires():
    avant = (mc.COEF_SEUIL, mc.SEUIL_MIN)
    with vd.constantes_seuil(k=3.0, seuil_min=10):
        assert (mc.COEF_SEUIL, mc.SEUIL_MIN) == (round(3.0**2 * 256), 10)
    assert (mc.COEF_SEUIL, mc.SEUIL_MIN) == avant
    assert mc.COEF_SEUIL == round(mc.K_SIGMA**2 * 256) == 1600


def _sequence(dossier, n=40, intrus_de=30, intrus_a=33):
    dossier.mkdir()
    alea = np.random.default_rng(5)
    for i in range(1, n + 1):
        gris = 100 + alea.normal(0, 2, (480, 640))
        if intrus_de <= i <= intrus_a:
            x = 100 + 20 * (i - intrus_de)
            gris[200:260, x : x + 40] = 190
        image = np.repeat(np.clip(gris, 0, 255).astype(np.uint8)[:, :, None], 3, axis=2)
        Image.fromarray(image).save(dossier / f"{i:06d}.jpg")
    (dossier / "etiquettes.csv").write_text(f"debut,fin,nature\n{intrus_de},{intrus_a},passant\n", encoding="utf-8")
    return dossier


def test_balayage_sur_une_sequence_synthetique(tmp_path):
    seq = vd.charger_sequence(_sequence(tmp_path / "seq"))
    lignes = vd.balayer([seq], ks=[2.5], seuils_min=[15], aires=[500, 50_000], ns=[2])
    assert len(lignes) == 2
    bonne = next(ligne for ligne in lignes if ligne["aire_minimale"] == 500)
    assert bonne["rappel"] == 1.0 and bonne["fausses_alarmes"] == 0
    trop_grande = next(ligne for ligne in lignes if ligne["aire_minimale"] == 50_000)
    assert trop_grande["rappel"] == 0.0


def test_point_de_fonctionnement_prefere_les_exigences():
    lignes = [
        {"rappel": 0.95, "fa_par_heure": 3.0, "aire_minimale": 100},
        {"rappel": 0.92, "fa_par_heure": 0.5, "aire_minimale": 300},
        {"rappel": 0.80, "fa_par_heure": 0.0, "aire_minimale": 500},
    ]
    assert vd.point_de_fonctionnement(lignes)["aire_minimale"] == 300
    sans_solution = [ligne for ligne in lignes if ligne["aire_minimale"] != 300]
    assert vd.point_de_fonctionnement(sans_solution)["aire_minimale"] in (100, 500)
