"""Tests du composant Calcul (document des composantes, 2.6), sans GPU ni caméra (ENF-M1)."""

import dataclasses
import logging
import multiprocessing
import queue
import statistics
from datetime import datetime

import numpy as np
import pytest

from videosurveillance.calcul import moteur_cpu as mc
from videosurveillance.calcul.analyseur import AnalyseurImages, zones_du_masque
from videosurveillance.calcul.moteur import choisir_moteur
from videosurveillance.calcul.moteur_cpu import MoteurCalculCPU
from videosurveillance.calcul.processus import boucle_calcul
from videosurveillance.configuration import Configuration, ParametresDetection
from videosurveillance.messages import AccuseArret, CommandeArret, MiseAJourConfig, ResultatDetection, TrameImage

APPRENTISSAGE = 20  # tau = 20 s à 1 image par seconde


class Scene:
    """Fond gris de niveau 100 avec bruit gaussien à graine fixe ; rectangles « intrus » ajoutés à la demande."""

    def __init__(self, largeur=640, hauteur=480, bruit=2.0, graine=6311):
        self.largeur, self.hauteur, self.bruit = largeur, hauteur, bruit
        self.alea = np.random.default_rng(graine)
        self.numero = 0

    def image(self, intrus=(), niveau=100):
        fond = niveau + self.alea.normal(0, self.bruit, (self.hauteur, self.largeur))
        for x, y, l_r, h_r, delta in intrus:
            fond[y : y + h_r, x : x + l_r] += delta
        gris = np.clip(np.rint(fond), 0, 255).astype(np.uint8)
        return np.repeat(gris[:, :, None], 3, axis=2)

    def trame(self, **kw):
        self.numero += 1
        return TrameImage(self.numero, datetime(2026, 12, 12), self.image(**kw))


def _apprendre(moteur_ou_analyseur, scene, n=APPRENTISSAGE + 5):
    for _ in range(n):
        if isinstance(moteur_ou_analyseur, AnalyseurImages):
            moteur_ou_analyseur.analyser(scene.trame())
        else:
            moteur_ou_analyseur.calculer_masque(scene.image())


def _analyseur(**parametres):
    p = ParametresDetection(**parametres)
    return AnalyseurImages(MoteurCalculCPU(p), p)


# Étapes par pixel


def test_noyau_flou_entier_symetrique_de_somme_1024():
    assert len(mc.NOYAU_FLOU) == 11 and sum(mc.NOYAU_FLOU) == 1024
    assert mc.NOYAU_FLOU == mc.NOYAU_FLOU[::-1]
    assert all(isinstance(c, int) for c in mc.NOYAU_FLOU)


def test_gris_en_entiers():
    image = np.array([[[255, 255, 255], [0, 0, 0], [255, 0, 0]]], np.uint8)
    assert mc.gris(image).tolist() == [[255, 0, (77 * 255 + 128) >> 8]]


def test_reduction_par_blocs_et_au_plus_proche():
    g = np.arange(16, dtype=np.uint8).reshape(4, 4)
    assert mc.reduire(g, 2, 2).tolist() == [[3, 5], [11, 13]]  # moyennes arrondies de 0,1,4,5 = 2,5 -> 3
    assert mc.reduire(np.zeros((480, 640), np.uint8), 240, 300).shape == (240, 300)
    assert mc.taille_traitement((240, 320), (320, 240)) == (240, 320)
    assert mc.taille_traitement((240, 320), (640, 480)) == (240, 320)  # jamais agrandie


def test_flou_garde_une_image_constante():
    assert np.all(mc.flouter(np.full((30, 40), 100, np.uint8)) == 100)


def test_nettoyage_retire_une_tache_et_bouche_un_trou():
    masque = np.zeros((40, 40), np.uint8)
    masque[5, 5] = 1  # tache isolée
    masque[10:30, 10:30] = 1
    masque[20, 20] = 0  # trou
    propre = mc.nettoyer(masque)
    assert propre[5, 5] == 0 and propre[20, 20] == 1
    assert propre[12:28, 12:28].all()


def test_masque_exclusion_en_pixels_de_traitement():
    m = mc.masque_exclusion([(0, 0, 260, 30)], (480, 640), (240, 320))
    assert m[:15, :130].all() and m[15:, :].sum() == 0 and m[:, 130:].sum() == 0


# Moteur CPU


def test_apprentissage_sans_masque_meme_avec_un_intrus():
    moteur, scene = MoteurCalculCPU(), Scene()
    for i in range(APPRENTISSAGE):
        masque, _, reinit = moteur.calculer_masque(scene.image(intrus=[(100, 100, 80, 80, 80)] if i > 10 else ()))
        assert not masque.any() and not reinit


def test_masque_couvre_l_objet_ajoute():
    moteur, scene = MoteurCalculCPU(), Scene()
    _apprendre(moteur, scene)
    masque, fraction, reinit = moteur.calculer_masque(scene.image(intrus=[(200, 100, 60, 60, 80)]))
    assert masque.shape == (240, 320) and masque.dtype == np.uint8 and not reinit
    assert masque[50:80, 100:130].mean() > 0.95  # l'objet, à 320 x 240
    assert masque.sum() < 1.5 * 30 * 30
    assert 0 < fraction < 0.05


def test_bruit_seul_aucune_detection():
    analyseur, scene = _analyseur(), Scene(bruit=3.0)
    _apprendre(analyseur, scene)
    resultats = [analyseur.analyser(scene.trame()) for _ in range(100)]
    assert all(r.zones == () for r in resultats)


def test_meme_entree_meme_masque():
    a, b = MoteurCalculCPU(), MoteurCalculCPU()
    s1, s2 = Scene(graine=1), Scene(graine=1)
    for i in range(APPRENTISSAGE + 10):
        intrus = [(300, 200, 50, 70, 60)] if i % 3 == 0 else ()
        ma, fa, _ = a.calculer_masque(s1.image(intrus=intrus))
        mb, fb, _ = b.calculer_masque(s2.image(intrus=intrus))
        assert np.array_equal(ma, mb) and fa == fb


def test_garde_des_40_pour_cent_reinitialise(caplog):
    analyseur, scene = _analyseur(), Scene()
    _apprendre(analyseur, scene)
    with caplog.at_level(logging.WARNING):
        r = analyseur.analyser(scene.trame(niveau=170))  # image entièrement éclaircie
    assert r.zones == () and r.modele_reinitialise and r.fraction_changee > 0.4
    assert "réinitialisé" in caplog.text
    # nouvel apprentissage : un intrus n'est pas signalé tout de suite
    suivant = analyseur.analyser(scene.trame(niveau=170, intrus=[(100, 100, 80, 80, 60)]))
    assert suivant.zones == () and not suivant.modele_reinitialise


def test_changement_dans_une_zone_exclue_ignore():
    analyseur, scene = _analyseur(zones_exclues=((0, 0, 260, 30),)), Scene()
    _apprendre(analyseur, scene)
    assert analyseur.analyser(scene.trame(intrus=[(20, 4, 200, 20, 90)])).zones == ()  # « horodatage »
    assert len(analyseur.analyser(scene.trame(intrus=[(300, 300, 40, 40, 90)])).zones) == 1


def test_mode_simple_seuil_fixe():
    analyseur, scene = _analyseur(mode="simple", seuil_fixe=25), Scene()
    _apprendre(analyseur, scene)
    assert analyseur.analyser(scene.trame(intrus=[(300, 300, 40, 40, 20)])).zones == ()
    assert len(analyseur.analyser(scene.trame(intrus=[(300, 300, 40, 40, 40)])).zones) == 1


def test_nouvelle_resolution_reinitialise_le_modele():
    p = ParametresDetection()
    moteur, scene = MoteurCalculCPU(p), Scene()
    _apprendre(moteur, scene)
    moteur.appliquer_parametres(dataclasses.replace(p, resolution_traitement=(160, 120)))
    masque, _, _ = moteur.calculer_masque(scene.image(intrus=[(200, 100, 80, 80, 80)]))
    assert masque.shape == (120, 160) and not masque.any()  # apprentissage repris


def test_nouvelles_zones_exclues_sans_reapprendre():
    p = ParametresDetection()
    analyseur, scene = AnalyseurImages(MoteurCalculCPU(p), p), Scene()
    _apprendre(analyseur, scene)
    analyseur.appliquer_parametres(dataclasses.replace(p, zones_exclues=((280, 280, 100, 100),)))
    assert analyseur.analyser(scene.trame(intrus=[(300, 300, 40, 40, 90)])).zones == ()
    assert len(analyseur.analyser(scene.trame(intrus=[(100, 100, 40, 40, 90)])).zones) == 1


# AnalyseurImages


@pytest.mark.parametrize(("largeur", "hauteur", "detecte"), [(30, 20, True), (20, 15, False)])
def test_aire_minimale_600_detecte_300_ignore(largeur, hauteur, detecte):
    analyseur, scene = _analyseur(), Scene()
    _apprendre(analyseur, scene)
    r = analyseur.analyser(scene.trame(intrus=[(300, 200, largeur, hauteur, 30)]))
    assert (len(r.zones) == 1) is detecte


def test_coordonnees_ramenees_a_l_image():
    analyseur, scene = _analyseur(), Scene()
    _apprendre(analyseur, scene)
    (zone,) = analyseur.analyser(scene.trame(intrus=[(300, 200, 60, 40, 30)])).zones
    assert abs(zone.x - 300) <= 4 and abs(zone.y - 200) <= 4
    assert abs(zone.largeur - 60) <= 6 and abs(zone.hauteur - 40) <= 6
    assert 0.8 * 2400 <= zone.aire <= 1.2 * 2400
    assert zone.x % 2 == 0 and zone.aire % 4 == 0  # rapport 2 en x et en y


@pytest.mark.parametrize(
    ("taille_image", "resolution"), [((640, 480), (640, 480)), ((640, 480), (320, 240)), ((320, 240), (320, 240))]
)
def test_traitement_aux_deux_resolutions(taille_image, resolution):
    analyseur, scene = _analyseur(resolution_traitement=resolution), Scene(*taille_image)
    _apprendre(analyseur, scene)
    echelle = taille_image[0] // 320
    (zone,) = analyseur.analyser(
        scene.trame(intrus=[(150 * echelle, 100 * echelle, 30 * echelle, 20 * echelle, 40)])
    ).zones
    assert abs(zone.x - 150 * echelle) <= 2 * echelle


def test_zones_triees_par_aire_decroissante():
    masque = np.zeros((240, 320), np.uint8)
    masque[10:30, 10:30] = 1
    masque[100:140, 100:140] = 1
    zones = zones_du_masque(masque, (480, 640), 500)
    assert [z.aire for z in zones] == [6400, 1600]


class MoteurEnPanne:
    def __init__(self, nom):
        self.nom = nom

    def calculer_masque(self, image):
        raise RuntimeError("panne simulée")

    def appliquer_parametres(self, p):
        pass

    def reinitialiser(self):
        pass


def test_echec_du_traitement_donne_un_resultat_sans_zone(caplog):
    analyseur = AnalyseurImages(MoteurEnPanne("CPU"), ParametresDetection())
    with caplog.at_level(logging.ERROR):
        r = analyseur.analyser(Scene().trame())
    assert r == ResultatDetection(1, (), 0.0, False, "CPU", r.duree_ms) and r.duree_ms >= 0
    assert "échec du traitement" in caplog.text


def test_erreur_du_gpu_passage_au_cpu():
    analyseur = AnalyseurImages(MoteurEnPanne("GPU"), ParametresDetection())
    r = analyseur.analyser(Scene().trame())
    assert r.moteur == "GPU" and r.zones == ()
    assert isinstance(analyseur.moteur, MoteurCalculCPU)


# choisir_moteur


def test_choisir_moteur_repli_sur_le_cpu(monkeypatch, caplog):
    from videosurveillance.calcul import moteur_gpu

    class SansGPU:
        def __init__(self):
            raise RuntimeError("aucun GPU OpenCL trouvé")

    monkeypatch.setattr(moteur_gpu, "MoteurCalculGPU", SansGPU)  # même résultat sur un poste avec ou sans GPU
    with caplog.at_level(logging.INFO):
        moteur = choisir_moteur("gpu")
    assert moteur.nom == "CPU" and "repli sur le CPU" in caplog.text


def test_choisir_moteur_cpu_demande():
    assert choisir_moteur("cpu").nom == "CPU"


# Processus CALCUL


def test_boucle_calcul_en_mode_spawn_avec_arret_propre():
    contexte = multiprocessing.get_context("spawn")
    entree, sortie, journal = contexte.Queue(), contexte.Queue(), contexte.Queue()
    configuration = dataclasses.replace(Configuration(), preference_moteur="cpu")  # indépendant du poste
    processus = contexte.Process(target=boucle_calcul, args=(entree, sortie, journal, configuration), daemon=True)
    processus.start()
    scene = Scene(bruit=1.0)
    for _ in range(3):
        entree.put(scene.trame())
    entree.put(MiseAJourConfig(dataclasses.replace(configuration, n_images=3)))
    entree.put(scene.trame())
    entree.put(CommandeArret())
    messages = [sortie.get(timeout=30) for _ in range(5)]
    processus.join(timeout=10)
    assert not processus.is_alive() and processus.exitcode == 0
    assert [m.numero for m in messages[:4]] == [1, 2, 3, 4]
    assert all(isinstance(m, ResultatDetection) and m.moteur == "CPU" for m in messages[:4])
    assert isinstance(messages[4], AccuseArret)
    textes = []
    while True:
        try:
            textes.append(journal.get(timeout=1).getMessage())
        except queue.Empty:
            break
    assert any("moteur de calcul : CPU" in t for t in textes)


def test_boucle_calcul_sans_file_journal():
    entree, sortie = queue.Queue(), queue.Queue()
    entree.put(Scene().trame())
    entree.put("message inconnu")
    entree.put(CommandeArret())
    boucle_calcul(entree, sortie, None, Configuration())
    assert isinstance(sortie.get_nowait(), ResultatDetection)
    assert isinstance(sortie.get_nowait(), AccuseArret)


# ENF-P1


def test_enf_p1_mediane_sous_200_ms_a_640_x_480():
    analyseur, scene = _analyseur(), Scene()
    trames = [scene.trame(intrus=[(100 + i, 100, 40, 60, 60)] if i % 2 else ()) for i in range(120)]
    durees = [analyseur.analyser(t).duree_ms for t in trames][20:]
    assert statistics.median(durees) <= 200


def test_choisir_moteur_retient_le_gpu_disponible(monkeypatch, caplog):
    from videosurveillance.calcul import moteur_gpu

    class GPUFactice:
        nom = "GPU"
        description = "GPU factice (essai)"

    monkeypatch.setattr(moteur_gpu, "MoteurCalculGPU", GPUFactice)
    with caplog.at_level(logging.INFO):
        moteur = choisir_moteur("gpu")
    assert moteur.nom == "GPU" and "GPU factice (essai)" in caplog.text
