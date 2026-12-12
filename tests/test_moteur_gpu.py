"""Tests du moteur GPU (EF-19) : chaque étape donne exactement le résultat du moteur CPU, l'oracle.

Sautés sans périphérique OpenCL (ENF-M1) ; l'intégration continue les écarte par -m "not gpu".
Sur un poste sans GPU, pocl (OpenCL sur le processeur) permet de les exécuter avec appareils="tout".
"""

import dataclasses

import numpy as np
import pytest

from videosurveillance.calcul import moteur_cpu as mc
from videosurveillance.calcul.moteur_cpu import MoteurCalculCPU
from videosurveillance.configuration import ParametresDetection

pytestmark = pytest.mark.gpu
cl = pytest.importorskip("pyopencl")


def _opencl_present():
    try:
        return any(p.get_devices() for p in cl.get_platforms())
    except cl.Error:
        return False


if not _opencl_present():
    pytest.skip("aucun périphérique OpenCL", allow_module_level=True)

from videosurveillance.calcul.moteur_gpu import MoteurCalculGPU  # noqa: E402


def _gpu(p=None):
    return MoteurCalculGPU(p, appareils="tout")


def _image(alea, largeur=640, hauteur=480, intrus=(), niveau=100, bruit=3.0, couleur=False):
    if couleur:
        image = alea.integers(0, 256, (hauteur, largeur, 3)).astype(np.float64)
    else:
        image = np.repeat((niveau + alea.normal(0, bruit, (hauteur, largeur)))[:, :, None], 3, axis=2)
    for x, y, l_r, h_r, delta in intrus:
        image[y : y + h_r, x : x + l_r] += delta
    return np.clip(np.rint(image), 0, 255).astype(np.uint8)


def test_nom_et_description():
    moteur = _gpu()
    assert moteur.nom == "GPU" and isinstance(moteur.description, str) and moteur.description


@pytest.mark.parametrize(
    ("taille", "resolution"),
    [((640, 480), (320, 240)), ((640, 480), (300, 240)), ((640, 480), (640, 480)), ((320, 240), (320, 240))],
)
def test_pretraitement_identique(taille, resolution):
    alea = np.random.default_rng(1)
    image = _image(alea, *taille, couleur=True)
    p = ParametresDetection(resolution_traitement=resolution)
    assert np.array_equal(_gpu(p).pretraiter(image), MoteurCalculCPU(p).pretraiter(image))


def test_nettoyage_identique():
    alea = np.random.default_rng(2)
    masque = (alea.random((240, 320)) < 0.3).astype(np.uint8)
    masque[50:120, 80:200] = 1
    assert np.array_equal(_gpu().nettoyer(masque), mc.nettoyer(masque))


def _comparer(scenario, p, alea, taille=(640, 480)):
    cpu, gpu = MoteurCalculCPU(p), _gpu(p)
    for i, etape in enumerate(scenario):
        if isinstance(etape, ParametresDetection):
            cpu.appliquer_parametres(etape)
            gpu.appliquer_parametres(etape)
            continue
        image = _image(alea, *taille, **etape)
        mc_, fc, rc = cpu.calculer_masque(image)
        mg, fg, rg = gpu.calculer_masque(image)
        assert mg.dtype == np.uint8 and mg.shape == mc_.shape, i
        assert np.array_equal(mg, mc_), f"masques différents à l'image {i}"
        assert (fg, rg) == (fc, rc), i


def _scenario(n_fond=24):
    etapes = [{} for _ in range(n_fond)]
    etapes += [{"intrus": [(100 + 30 * k, 150, 50, 90, 70), (20, 4, 230, 20, 90)]} for k in range(6)]
    etapes += [{"niveau": 180}]  # garde des 40 % : réinitialisation
    etapes += [{"niveau": 180} for _ in range(22)]
    etapes += [{"niveau": 180, "intrus": [(300, 200, 40, 60, -60)]} for _ in range(3)]
    return etapes


def test_masques_identiques_mode_gaussienne_avec_zones_exclues():
    p = ParametresDetection(zones_exclues=((0, 0, 270, 40),))
    _comparer(_scenario(), p, np.random.default_rng(3))


def test_masques_identiques_mode_simple():
    _comparer(_scenario(), ParametresDetection(mode="simple", seuil_fixe=25), np.random.default_rng(4))


def test_masques_identiques_a_autre_cadence_et_resolution():
    p = ParametresDetection(cadence=0.6, tau_s=10.0, resolution_traitement=(300, 220))
    _comparer(_scenario(n_fond=8), p, np.random.default_rng(5))


def test_masques_identiques_apres_changement_de_parametres():
    p = ParametresDetection()
    scenario = _scenario()[:30]
    scenario.insert(26, dataclasses.replace(p, zones_exclues=((80, 120, 200, 160),)))
    scenario.insert(28, dataclasses.replace(p, resolution_traitement=(160, 120)))
    scenario += [{} for _ in range(22)] + [{"intrus": [(300, 200, 60, 60, 80)]}]
    _comparer(scenario, p, np.random.default_rng(6))


def test_reinitialiser_reprend_l_apprentissage():
    alea = np.random.default_rng(7)
    gpu = _gpu()
    for _ in range(25):
        gpu.calculer_masque(_image(alea))
    gpu.reinitialiser()
    masque, _, _ = gpu.calculer_masque(_image(alea, intrus=[(200, 200, 80, 80, 90)]))
    assert not masque.any()
