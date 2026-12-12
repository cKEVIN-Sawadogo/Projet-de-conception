"""Tests de la table des champs et des conversions de l'écran de configuration (sans Tkinter)."""

from videosurveillance.configuration import Configuration, ErreurChamp, ParametresDetection, valider, vers_dict
from videosurveillance.interface.formulaire import (
    CHAMPS,
    CHEMIN_ZONES,
    depuis_textes,
    erreurs_par_champ,
    vers_textes,
)


def _configuration():
    return Configuration(
        nom_camera="Hall",
        detection=ParametresDetection(cadence=1.5, zones_exclues=((0, 0, 200, 30),)),
        destinataires_courriel=("a@b.ca", "c@d.ca"),
        destinataires_sms=("+15145550001",),
        sms_actif=True,
    )


def _textes(**surcharges):
    textes = vers_textes(vers_dict(Configuration(destinataires_courriel=("a@b.ca",))))
    textes.update(surcharges)
    return textes


def _chemins(donnees):
    return {f"{table}.{cle}" for table, valeurs in donnees.items() for cle in valeurs}


def test_aller_retour():
    donnees = vers_dict(_configuration())
    assert depuis_textes(vers_textes(donnees), [[0, 0, 200, 30]]) == donnees


def test_table_complete():
    assert {champ.chemin for champ in CHAMPS} == _chemins(vers_dict(Configuration())) - {CHEMIN_ZONES}


def test_nombre_virgule():
    assert depuis_textes(_textes(**{"camera.cadence": "1,5"}), [])["camera"]["cadence"] == 1.5
    assert depuis_textes(_textes(**{"camera.cadence": " 2 "}), [])["camera"]["cadence"] == 2.0


def test_nombre_vide():
    donnees = depuis_textes(_textes(**{"camera.cadence": ""}), [])
    assert donnees["camera"]["cadence"] == ""
    assert [e.champ for e in valider(donnees)] == ["camera.cadence"]


def test_texte_non_numerique():
    assert depuis_textes(_textes(**{"camera.cadence": "vite"}), [])["camera"]["cadence"] == "vite"


def test_entier():
    assert depuis_textes(_textes(**{"detection.seuil_fixe": "25"}), [])["detection"]["seuil_fixe"] == 25
    assert depuis_textes(_textes(**{"detection.seuil_fixe": "25,5"}), [])["detection"]["seuil_fixe"] == "25,5"


def test_listes():
    textes = _textes(**{"alertes.destinataires_courriel": "a@b.ca, c@d.ca;\n\ne@f.ca\n"})
    assert depuis_textes(textes, [])["alertes"]["destinataires_courriel"] == ["a@b.ca", "c@d.ca", "e@f.ca"]


def test_resolution():
    for texte in ("320 x 240", "320x240", "320 × 240"):
        resolution = depuis_textes(_textes(**{"detection.resolution_traitement": texte}), [])
        assert resolution["detection"]["resolution_traitement"] == [320, 240]
    grande = depuis_textes(_textes(**{"detection.resolution_traitement": "grande"}), [])
    assert grande["detection"]["resolution_traitement"] == "grande"


def test_vers_textes_affichage():
    textes = vers_textes(vers_dict(_configuration()))
    assert textes["camera.cadence"] == "1,5"
    assert vers_textes(vers_dict(Configuration()))["camera.cadence"] == "1,0"
    assert textes["alertes.destinataires_courriel"] == "a@b.ca\nc@d.ca"
    assert textes["detection.resolution_traitement"] == "320 x 240"
    assert textes["alertes.sms_actif"] is True
    assert CHEMIN_ZONES not in textes


def test_erreurs_par_champ():
    erreurs = [
        ErreurChamp("camera.cadence", "Trop rapide."),
        ErreurChamp("alertes.destinataires_courriel", "Adresse invalide : x"),
        ErreurChamp("alertes.destinataires_courriel", "Adresse invalide : y"),
        ErreurChamp(CHEMIN_ZONES, "La zone 1 sort de l'image."),
        ErreurChamp("fichier", "Impossible d'enregistrer."),
    ]
    par_champ, generales = erreurs_par_champ(erreurs)
    assert par_champ == {
        "camera.cadence": "Trop rapide.",
        "alertes.destinataires_courriel": "Adresse invalide : x\nAdresse invalide : y",
        CHEMIN_ZONES: "La zone 1 sort de l'image.",
    }
    assert generales == ["Impossible d'enregistrer."]


def test_textes_nettoyes():
    donnees = depuis_textes(_textes(**{"alertes.serveur_smtp": " smtp.gmail.com ", "camera.nom_camera": " Hall"}), [])
    assert donnees["alertes"]["serveur_smtp"] == "smtp.gmail.com"
    assert donnees["camera"]["nom_camera"] == "Hall"
