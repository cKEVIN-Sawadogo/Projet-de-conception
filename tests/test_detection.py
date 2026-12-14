"""Tests du composant Détection d'événements (document des composantes, 2.7), horloge simulée, sans sleep."""

import pytest

from videosurveillance.detection import DetecteurEvenements
from videosurveillance.messages import DecisionEvenement, ResultatDetection, Zone

ZONE = Zone(10, 20, 30, 40, 1200)
RIEN = DecisionEvenement(confirme=False, envoyer=False)
ALERTE = DecisionEvenement(confirme=True, envoyer=True)
SANS_ENVOI = DecisionEvenement(confirme=True, envoyer=False)


class Horloge:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _r(mouvement, numero=1):
    return ResultatDetection(numero, (ZONE,) if mouvement else (), 0.01, False, "CPU", 5.0)


def _detecteur(n=2, refroidissement=60.0):
    h = Horloge()
    return DetecteurEvenements(n, refroidissement, h), h


def test_mouvement_sur_une_seule_image_aucun_evenement():
    d, _ = _detecteur()
    assert [d.soumettre(_r(m)) for m in (True, False, True, False)] == [RIEN] * 4


def test_deux_images_consecutives_confirment():
    d, _ = _detecteur()
    assert [d.soumettre(_r(m)) for m in (True, True)] == [RIEN, ALERTE]


@pytest.mark.parametrize("n", [1, 5])
def test_n_extremes(n):
    d, h = _detecteur(n=n, refroidissement=0.0)
    decisions = []
    for _ in range(n):
        decisions.append(d.soumettre(_r(True)))
        h.t += 1
    assert decisions == [RIEN] * (n - 1) + [ALERTE]


def test_presence_prolongee_nouvel_evenement_toutes_les_n_images():
    d, h = _detecteur(n=2, refroidissement=0.0)
    decisions = []
    for _ in range(6):
        decisions.append(d.soumettre(_r(True)))
        h.t += 1
    assert decisions == [RIEN, ALERTE] * 3


def test_deux_evenements_a_30_s_une_seule_alerte_5a():
    d, h = _detecteur()
    assert d.soumettre(_r(True)) == RIEN and d.soumettre(_r(True)) == ALERTE
    h.t += 30
    assert d.soumettre(_r(True)) == RIEN and d.soumettre(_r(True)) == SANS_ENVOI


def test_envoi_de_nouveau_apres_60_s():
    d, h = _detecteur()
    d.soumettre(_r(True))
    d.soumettre(_r(True))
    h.t += 60
    d.soumettre(_r(True))
    assert d.soumettre(_r(True)) == ALERTE


def test_evenement_non_envoye_ne_prolonge_pas_le_refroidissement():
    d, h = _detecteur()
    d.soumettre(_r(True))
    d.soumettre(_r(True))  # alerte à t = 1000
    h.t += 50
    d.soumettre(_r(True))
    assert d.soumettre(_r(True)) == SANS_ENVOI  # t = 1050, non envoyé
    h.t += 10
    d.soumettre(_r(True))
    assert d.soumettre(_r(True)) == ALERTE  # t = 1060 : 60 s après la dernière alerte envoyée


def test_reinitialiser_remet_le_compteur_et_garde_le_refroidissement():
    d, h = _detecteur()
    d.soumettre(_r(True))
    d.soumettre(_r(True))  # alerte
    d.soumettre(_r(True))
    d.reinitialiser()
    assert d.soumettre(_r(True)) == RIEN  # le compteur repart de zéro
    h.t += 10
    assert d.soumettre(_r(True)) == SANS_ENVOI  # refroidissement toujours en cours


def test_appliquer_parametres():
    d, h = _detecteur(n=2, refroidissement=60.0)
    d.appliquer_parametres(3, 5.0)
    assert (d.n_images, d.refroidissement_s) == (3, 5.0)
    assert [d.soumettre(_r(True)) for _ in range(3)] == [RIEN, RIEN, ALERTE]
    h.t += 5
    assert [d.soumettre(_r(True)) for _ in range(3)] == [RIEN, RIEN, ALERTE]


@pytest.mark.parametrize(("n", "refroidissement"), [(0, 60.0), (6, 60.0), (2, -1.0), (True, 60.0), (2.5, 60.0)])
def test_valeurs_refusees(n, refroidissement):
    with pytest.raises(ValueError):
        DetecteurEvenements(n, refroidissement, Horloge())
    d, _ = _detecteur()
    with pytest.raises(ValueError):
        d.appliquer_parametres(n, refroidissement)
