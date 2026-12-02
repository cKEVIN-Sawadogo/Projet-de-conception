"""Tests de l'outil de mesure de la caméra, sans caméra (serveur HTTP local)."""

import base64
import io

import numpy as np
import pytest
from PIL import Image
from requests.auth import HTTPBasicAuth, HTTPDigestAuth

from outils import mesures_dep as md

BASIC = base64.b64encode(b"u:motdepasse-test").decode()


def _jpeg(largeur=640, hauteur=480):
    tampon = io.BytesIO()
    Image.fromarray(np.full((hauteur, largeur, 3), 128, np.uint8)).save(tampon, "JPEG")
    return tampon.getvalue()


@pytest.mark.parametrize(
    ("entete", "attendu"),
    [
        ('Digest realm="IP Camera", qop="auth", nonce="abc", stale="FALSE"', ["Digest"]),
        ('Digest realm="x", nonce="n", Basic realm="x"', ["Digest", "Basic"]),
        ('basic realm="Digest de test"', ["Basic"]),
        ("", []),
    ],
)
def test_schemas_authentification(entete, attendu):
    assert md.schemas_authentification(entete) == attendu


def test_choisir_auth_prefere_digest():
    assert isinstance(md.choisir_auth(["Basic", "Digest"], "u", "p"), HTTPDigestAuth)
    assert isinstance(md.choisir_auth(["Basic"], "u", "p"), HTTPBasicAuth)
    assert md.choisir_auth(["Bearer"], "u", "p") is None


def test_statistiques():
    s = md.statistiques([float(x) for x in range(1, 101)])
    assert (s["n"], s["min"], s["max"]) == (100, 1.0, 100.0)
    assert s["mediane"] == 50.5
    assert 94.0 <= s["p95"] <= 96.0
    assert md.statistiques([7.0])["p95"] == 7.0
    with pytest.raises(ValueError):
        md.statistiques([])


def test_infos_appareil_sans_serie_ni_mac():
    xml = (
        '<?xml version="1.0"?><DeviceInfo xmlns="http://www.hikvision.com/ver20/XMLSchema">'
        "<deviceName>IP CAMERA</deviceName><model>DS-2CD2035FWD-I</model><serialNumber>SECRET123</serialNumber>"
        "<macAddress>aa:bb:cc:dd:ee:ff</macAddress><firmwareVersion>V5.5.0</firmwareVersion>"
        "<deviceType>IPCamera</deviceType></DeviceInfo>"
    )
    infos = md.infos_appareil(xml)
    assert infos == {"model": "DS-2CD2035FWD-I", "firmwareVersion": "V5.5.0", "deviceType": "IPCamera"}


def _contexte(httpserver, tmp_path, avec_secrets=True):
    env = tmp_path / ".env"
    env.write_text(
        "CAMERA_UTILISATEUR=u\nCAMERA_MOT_DE_PASSE=motdepasse-test\n" if avec_secrets else "", encoding="utf-8"
    )
    config = tmp_path / "config.toml"
    config.write_text(
        f'[camera]\nadresse_camera = "{httpserver.url_for("/picture")}"\ncadence = 2.0\n', encoding="utf-8"
    )
    return md.charger_contexte(config, env, None)


def test_contexte_exige_les_secrets(httpserver, tmp_path):
    with pytest.raises(md.ErreurMesure):
        _contexte(httpserver, tmp_path, avec_secrets=False)


def test_mot_de_passe_absent_de_repr(httpserver, tmp_path):
    assert "motdepasse-test" not in repr(_contexte(httpserver, tmp_path))


def test_sonde_basic_puis_mesure(httpserver, tmp_path):
    ctx = _contexte(httpserver, tmp_path)
    jpeg = _jpeg()
    httpserver.expect_request("/picture", headers={"Authorization": "Basic " + BASIC}).respond_with_data(
        jpeg, content_type="image/jpeg"
    )
    httpserver.expect_request("/picture").respond_with_data(
        "", status=401, headers={"WWW-Authenticate": 'Basic realm="cam"'}
    )
    with md.requests.Session() as session:
        sonde = md.sonder(session, ctx)
        assert sonde.statut_sans_identifiants == 401
        assert isinstance(sonde.auth, HTTPBasicAuth)
        m = md.mesurer(session, ctx.adresse, sonde.auth, 5)
    assert len(m.durees_ms) == 5 and not m.echecs
    assert m.resolutions == {(640, 480)}
    texte = md.rapport(ctx, sonde, m, 5)
    assert "640 x 480" in texte and "ENF-P2" in texte
    assert BASIC not in texte and "motdepasse-test" not in texte and "CAMERA_MOT_DE_PASSE" not in texte


def test_sonde_arrete_sur_identifiants_refuses(httpserver, tmp_path):
    ctx = _contexte(httpserver, tmp_path)
    httpserver.expect_request("/picture").respond_with_data(
        "", status=401, headers={"WWW-Authenticate": 'Basic realm="cam"'}
    )
    with md.requests.Session() as session, pytest.raises(md.ErreurMesure, match="refusés"):
        md.sonder(session, ctx)
    assert len(httpserver.log) == 2


def test_sequence_enregistre_images_et_index(httpserver, tmp_path):
    httpserver.expect_request("/picture").respond_with_data(_jpeg(64, 48), content_type="image/jpeg")
    dossier = tmp_path / "seq"
    with md.requests.Session() as session:
        total = md.enregistrer_sequence(session, httpserver.url_for("/picture"), None, dossier, 0.25, 20.0)
    assert total == 5
    lignes = (dossier / "index.csv").read_text(encoding="utf-8").splitlines()
    assert lignes[0] == "numero,horodatage,fichier,duree_ms"
    assert len(lignes) == total + 1
    assert (dossier / "000001.jpg").read_bytes()[:2] == b"\xff\xd8"


def test_sonde_chemin_introuvable(httpserver, tmp_path):
    ctx = _contexte(httpserver, tmp_path)
    httpserver.expect_request("/picture").respond_with_data("", status=404)
    with md.requests.Session() as session, pytest.raises(md.ErreurMesure, match="introuvable"):
        md.sonder(session, ctx)


def test_sonde_refus_apres_identifiants_sans_trace(httpserver, tmp_path):
    ctx = _contexte(httpserver, tmp_path)
    httpserver.expect_request("/picture", headers={"Authorization": "Basic " + BASIC}).respond_with_data("", status=503)
    httpserver.expect_request("/picture").respond_with_data(
        "", status=401, headers={"WWW-Authenticate": 'Basic realm="cam"'}
    )
    with md.requests.Session() as session, pytest.raises(md.ErreurMesure, match="HTTP 503"):
        md.sonder(session, ctx)
