"""Tests du composant Acquisition (document des composantes, 2.5), sans caméra ni réseau extérieur."""

import base64
import io
import queue
import threading
import time
from datetime import datetime

import numpy as np
import pytest
from PIL import Image
from requests.auth import HTTPBasicAuth, HTTPDigestAuth

from videosurveillance import acquisition as acq
from videosurveillance.configuration import Secrets
from videosurveillance.messages import EtatAcquisition, TrameImage

SECRETS = Secrets(utilisateur_camera="u", mot_de_passe_camera="motdepasse-test")
BASIC = "Basic " + base64.b64encode(b"u:motdepasse-test").decode()


def _jpeg(largeur=640, hauteur=480, gris=128):
    tampon = io.BytesIO()
    Image.fromarray(np.full((hauteur, largeur, 3), gris, np.uint8)).save(tampon, "JPEG")
    return tampon.getvalue()


# Fonctions d'authentification partagées avec outils/mesures_dep.py


@pytest.mark.parametrize(
    ("entete", "attendu"),
    [
        ('Digest realm="IP Camera", qop="auth", nonce="abc"', ["Digest"]),
        ('Digest realm="x", nonce="n", Basic realm="x"', ["Digest", "Basic"]),
        ('basic realm="Digest de test"', ["Basic"]),
        ("", []),
    ],
)
def test_schemas_authentification(entete, attendu):
    assert acq.schemas_authentification(entete) == attendu


def test_choisir_auth_prefere_digest():
    assert isinstance(acq.choisir_auth(["Basic", "Digest"], "u", "p"), HTTPDigestAuth)
    assert isinstance(acq.choisir_auth(["Basic"], "u", "p"), HTTPBasicAuth)
    assert acq.choisir_auth(["Bearer"], "u", "p") is None


# SourceImagesHTTP


def test_http_lit_et_decode_en_couleur(httpserver):
    httpserver.expect_request("/picture").respond_with_data(_jpeg(), content_type="image/jpeg")
    source = acq.SourceImagesHTTP(httpserver.url_for("/picture"), Secrets())
    t1, t2 = source.lire(), source.lire()
    source.fermer()
    assert isinstance(t1, TrameImage) and isinstance(t1.horodatage, datetime)
    assert t1.image.shape == (480, 640, 3) and t1.image.dtype == np.uint8
    assert (t1.numero, t2.numero) == (1, 2)


def test_http_reduit_une_image_plus_grande_que_640_x_480(httpserver):
    httpserver.expect_request("/picture").respond_with_data(_jpeg(2048, 1536), content_type="image/jpeg")
    trame = acq.SourceImagesHTTP(httpserver.url_for("/picture"), Secrets()).lire()
    assert trame.image.shape == (480, 640, 3)


def test_http_garde_une_petite_image_telle_quelle(httpserver):
    httpserver.expect_request("/picture").respond_with_data(_jpeg(320, 240), content_type="image/jpeg")
    assert acq.SourceImagesHTTP(httpserver.url_for("/picture"), Secrets()).lire().image.shape == (240, 320, 3)


def test_http_authentification_negociee_une_seule_fois(httpserver):
    httpserver.expect_request("/picture", headers={"Authorization": BASIC}).respond_with_data(
        _jpeg(), content_type="image/jpeg"
    )
    httpserver.expect_request("/picture").respond_with_data(
        "", status=401, headers={"WWW-Authenticate": 'Basic realm="cam"'}
    )
    source = acq.SourceImagesHTTP(httpserver.url_for("/picture"), SECRETS)
    source.lire()
    source.lire()
    # 1 requête sans identifiants (lecture du schéma), puis 2 avec identifiants
    assert [("Authorization" in r.headers) for r, _ in httpserver.log] == [False, True, True]


def test_http_identifiants_refuses_puis_plus_aucun_essai(httpserver):
    httpserver.expect_request("/picture").respond_with_data(
        "", status=401, headers={"WWW-Authenticate": 'Basic realm="cam"'}
    )
    source = acq.SourceImagesHTTP(httpserver.url_for("/picture"), SECRETS)
    with pytest.raises(acq.ErreurAcquisition, match="refusés") as e:
        source.lire()
    assert "motdepasse-test" not in str(e.value)
    nb = len(httpserver.log)
    with pytest.raises(acq.ErreurAcquisition, match="refusés"):
        source.lire()
    assert len(httpserver.log) == nb  # aucun nouvel essai : la caméra bloquerait le compte


@pytest.mark.parametrize(
    ("statut", "corps", "type_contenu"),
    [(404, "", "text/plain"), (500, "", "text/plain"), (200, "pas une image", "text/plain")],
)
def test_http_echecs_sans_trame(httpserver, statut, corps, type_contenu):
    httpserver.expect_request("/picture").respond_with_data(corps, status=statut, content_type=type_contenu)
    with pytest.raises(acq.ErreurAcquisition):
        acq.SourceImagesHTTP(httpserver.url_for("/picture"), Secrets()).lire()


def test_http_jpeg_tronque(httpserver):
    httpserver.expect_request("/picture").respond_with_data(_jpeg()[:2000], content_type="image/jpeg")
    with pytest.raises(acq.ErreurAcquisition):
        acq.SourceImagesHTTP(httpserver.url_for("/picture"), Secrets()).lire()


def test_http_delai_de_lecture_depasse(httpserver):
    def lent(_requete):
        time.sleep(0.6)
        from werkzeug import Response

        return Response(_jpeg(), content_type="image/jpeg")

    httpserver.expect_request("/picture").respond_with_handler(lent)
    source = acq.SourceImagesHTTP(httpserver.url_for("/picture"), Secrets(), delais=(0.5, 0.2))
    with pytest.raises(acq.ErreurAcquisition, match="Timeout"):
        source.lire()


def test_http_connexion_refusee():
    source = acq.SourceImagesHTTP("http://127.0.0.1:9/picture", Secrets(), delais=(0.5, 0.5))
    with pytest.raises(acq.ErreurAcquisition):
        source.lire()


# SourceImagesFichiers


def test_fichiers_relecture_en_boucle_par_ordre_de_nom(tmp_path):
    for nom, gris in (("000002.jpg", 200), ("000001.jpg", 50), ("notes.txt", 0)):
        (tmp_path / nom).write_bytes(_jpeg(gris=gris) if nom.endswith(".jpg") else b"x")
    source = acq.SourceImagesFichiers(tmp_path)
    gris = [int(source.lire().image.mean()) for _ in range(4)]
    assert [g < 128 for g in gris] == [True, False, True, False]


def test_fichiers_reduit_les_grandes_images(tmp_path):
    (tmp_path / "a.JPG").write_bytes(_jpeg(2048, 1536))
    assert acq.SourceImagesFichiers(tmp_path).lire().image.shape == (480, 640, 3)


def test_fichiers_dossier_vide_ou_absent(tmp_path):
    with pytest.raises(acq.ErreurAcquisition):
        acq.SourceImagesFichiers(tmp_path).lire()
    with pytest.raises(acq.ErreurAcquisition):
        acq.SourceImagesFichiers(tmp_path / "absent").lire()


def test_fichiers_image_corrompue_puis_suivante(tmp_path):
    (tmp_path / "1.jpg").write_bytes(b"corrompu")
    (tmp_path / "2.jpg").write_bytes(_jpeg())
    source = acq.SourceImagesFichiers(tmp_path)
    with pytest.raises(acq.ErreurAcquisition):
        source.lire()
    assert source.lire().image.shape == (480, 640, 3)


# FilAcquisition (horloge simulée)


class Horloge:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def attendre(self, duree):
        self.t += max(0.0, duree)


class SourceSimulee:
    """Joue un scénario : une image (niveau de gris) ou None pour un échec ; durée de requête simulée."""

    def __init__(self, horloge, scenario, duree=0.0, arret_apres=None):
        self.horloge, self.scenario, self.duree = horloge, list(scenario), duree
        self.debuts: list[float] = []
        self.ferme = False
        self.fil = None
        self.numero = 0

    def lire(self):
        self.debuts.append(self.horloge.t)
        self.horloge.t += self.duree
        if not self.scenario:
            self.fil.arret.set()
            raise acq.ErreurAcquisition("fin du scénario")
        gris = self.scenario.pop(0)
        if gris is None:
            raise acq.ErreurAcquisition("échec simulé")
        self.numero += 1
        return TrameImage(self.numero, datetime(2026, 12, 2), np.full((4, 4, 3), gris, np.uint8))

    def fermer(self):
        self.ferme = True


def _fil(scenario, cadence=1.0, duree=0.0, taille_file=100):
    h = Horloge()
    source = SourceSimulee(h, scenario, duree)
    file = queue.Queue(maxsize=taille_file)
    fil = acq.FilAcquisition(source, cadence, file, horloge=h, attendre=h.attendre)
    source.fil = fil
    return fil, source, file, h


def _contenu(file):
    sortie = []
    while not file.empty():
        m = file.get_nowait()
        sortie.append(m.etat if isinstance(m, EtatAcquisition) else m.numero)
    return sortie


@pytest.mark.parametrize("cadence", [0.6, 1.0])
def test_cadence_sur_60_s_simulees(cadence):
    n = int(60 * cadence)
    fil, source, file, _ = _fil(list(range(n)), cadence=cadence, duree=0.3)
    fil.run()
    debuts = source.debuts[:n]
    intervalle = (debuts[-1] - debuts[0]) / (n - 1)
    assert intervalle == pytest.approx(1 / cadence, rel=0.10)
    assert _contenu(file) == ["en_ligne", *range(1, n + 1)]


def test_requete_plus_longue_qu_une_periode_suivante_aussitot():
    fil, source, _, _ = _fil([1, 2, 3], cadence=1.0, duree=1.5)
    fil.run()
    assert source.debuts[:3] == [0.0, 1.5, 3.0]


def test_trois_echecs_hors_ligne_delai_croissant_puis_reprise():
    scenario = [None] * 9 + [10, 20]
    fil, source, file, _ = _fil(scenario, cadence=1.0)
    fil.run()
    ecarts = [round(b - a, 3) for a, b in zip(source.debuts, source.debuts[1:], strict=False)]
    # 2 échecs à la cadence, puis 1, 2, 4, 8, 16, 30, 30 s après le 3e échec et les suivants
    assert ecarts[:9] == [1.0, 1.0, 1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0]
    assert _contenu(file) == ["hors_ligne", "en_ligne", 1, 2]


def test_deux_echecs_ne_mettent_pas_hors_ligne():
    fil, _, file, _ = _fil([5, None, None, 6], cadence=1.0)
    fil.run()
    assert _contenu(file) == ["en_ligne", 1, 2]


def test_image_figee_non_transmise_puis_retour_en_ligne():
    fil, _, file, _ = _fil([7, 7, 7, 8], cadence=1.0)
    fil.run()
    assert _contenu(file) == ["en_ligne", 1, "figee", "en_ligne", 4]


def test_source_fermee_a_l_arret():
    fil, source, _, _ = _fil([1], cadence=1.0)
    fil.run()
    assert source.ferme


def test_file_pleine_tete_trame_remplacee():
    fil, _, _, _ = _fil([])
    file = queue.Queue(maxsize=2)
    fil.file_trames = file
    t = [TrameImage(i, datetime(2026, 12, 2), np.zeros((1, 1, 3), np.uint8)) for i in (1, 2, 3)]
    for trame in t:
        fil.deposer_trame(trame)
    assert [m.numero for m in (file.get_nowait(), file.get_nowait())] == [2, 3]


def test_file_pleine_tete_etat_nouvelle_trame_abandonnee():
    fil, _, _, _ = _fil([])
    file = queue.Queue(maxsize=2)
    fil.file_trames = file
    file.put(EtatAcquisition("hors_ligne"))
    t = [TrameImage(i, datetime(2026, 12, 2), np.zeros((1, 1, 3), np.uint8)) for i in (1, 2)]
    for trame in t:
        fil.deposer_trame(trame)
    assert _contenu(file) == ["hors_ligne", 1]


def test_etat_attend_une_place_mais_s_arrete_au_signal():
    fil, _, _, _ = _fil([])
    file = queue.Queue(maxsize=1)
    file.put(EtatAcquisition("en_ligne"))
    fil.file_trames = file
    threading.Timer(0.3, fil.arret.set).start()
    debut = time.monotonic()
    assert fil.deposer_etat(EtatAcquisition("hors_ligne")) is False
    assert time.monotonic() - debut < 2.0


def test_vrai_fil_avec_fichiers_demarre_et_s_arrete(tmp_path):
    for i in range(3):
        (tmp_path / f"{i}.jpg").write_bytes(_jpeg(gris=40 * i))
    file = queue.Queue(maxsize=2)
    fil = acq.FilAcquisition(acq.SourceImagesFichiers(tmp_path), 2.0, file)
    fil.start()
    premier = file.get(timeout=3)
    trame = file.get(timeout=3)
    fil.arret.set()
    fil.join(timeout=3)
    assert not fil.is_alive()
    assert premier == EtatAcquisition("en_ligne")
    assert trame.image.shape == (480, 640, 3)
