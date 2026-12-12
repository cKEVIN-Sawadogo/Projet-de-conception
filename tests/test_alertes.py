"""Tests du composant Alertes (document des composantes, 2.8 ; issue #8)."""

import email
import email.policy
import logging
import queue
import smtplib
import subprocess
import sys
import time
from datetime import datetime

import pytest
import requests
from twilio.base.exceptions import TwilioRestException

from videosurveillance.alertes import (
    GSM7_BASE,
    LONGUEUR_SMS_MAX,
    ErreurEnvoi,
    NotificateurCourriel,
    NotificateurSMS,
    ServiceAlertes,
    corps_courriel,
    corps_test,
    creer_client_twilio,
    en_gsm7,
    formater_date,
    masquer_numero,
    objet_courriel,
    objet_test,
    ouvrir_smtp,
    texte_sms,
    texte_sms_test,
)
from videosurveillance.configuration import Secrets
from videosurveillance.messages import IDENTIFIANT_TEST, Evenement, ResultatEnvoi, Zone

H = datetime(2026, 12, 1, 14, 32)


# Textes


def test_date_premier_du_mois():
    assert formater_date(H) == "1er décembre 2026 à 14 h 32"


def test_date_heure_sans_zero():
    assert formater_date(datetime(2026, 12, 9, 9, 5)) == "9 décembre 2026 à 9 h 05"


def test_date_autre_mois():
    assert formater_date(datetime(2026, 2, 28, 0, 0)) == "28 février 2026 à 0 h 00"


def test_objet():
    assert objet_courriel("Laboratoire", H) == "Alerte de mouvement : caméra Laboratoire, 1er décembre 2026 à 14 h 32"


def test_corps_exact():
    assert corps_courriel("Laboratoire", H, 2, True) == (
        "Un mouvement a été détecté par la caméra Laboratoire le 1er décembre 2026 à 14 h 32, dans 2 zones. "
        "L'image annotée est jointe. Action attendue : vérifiez la scène et, au besoin, intervenez ou "
        "prévenez la personne responsable."
    )


def test_corps_une_zone():
    assert "dans 1 zone." in corps_courriel("Labo", H, 1, True)


def test_corps_sans_image():
    corps = corps_courriel("Labo", H, 2, False)
    assert "L'image annotée n'a pas pu être enregistrée." in corps
    assert "est jointe" not in corps


def test_message_de_test():
    assert objet_test("Labo") == "Essai d'alerte : caméra Labo"
    assert "caméra Labo" in corps_test("Labo")
    assert "Aucun mouvement n'a été détecté." in corps_test("Labo")


# NotificateurCourriel

SECRETS = Secrets(utilisateur_smtp="alertes@exemple.ca", mot_de_passe_smtp="mdp-secret")
ZONE = Zone(x=10, y=20, largeur=30, hauteur=40, aire=1200)
JPEG = b"\xff\xd8\xff\xe0fausse-image\xff\xd9"


class FausseConnexion:
    """Remplace la connexion SMTP : garde les messages reçus et simule les pannes demandées."""

    def __init__(self, erreur_login=None, erreur_envoi=None, refuses=None, erreur_quit=None):
        self.erreur_login = erreur_login
        self.erreur_envoi = erreur_envoi
        self.erreur_quit = erreur_quit
        self.refuses = refuses or {}
        self.identifiants = None
        self.messages = []
        self.fermee = False

    def quit(self):
        if self.erreur_quit:
            raise self.erreur_quit

    def close(self):
        self.fermee = True

    def login(self, utilisateur, mot_de_passe):
        self.identifiants = (utilisateur, mot_de_passe)
        if self.erreur_login:
            raise self.erreur_login

    def send_message(self, message):
        if self.erreur_envoi:
            raise self.erreur_envoi
        self.messages.append(message)
        return dict(self.refuses)


class FausseFabrique:
    """Remplace ouvrir_smtp : note les paramètres de chaque connexion demandée."""

    def __init__(self, connexion=None, erreur=None):
        self.connexion = connexion or FausseConnexion()
        self.erreur = erreur
        self.appels = []

    def __call__(self, serveur, port, delai_s):
        self.appels.append((serveur, port, delai_s))
        if self.erreur:
            raise self.erreur
        return self.connexion


def _notificateur(fabrique, nom="Laboratoire", destinataires=("a@x.ca", "b@x.ca"), secrets=SECRETS, **options):
    return NotificateurCourriel(destinataires, nom, secrets, ouvrir_connexion=fabrique, **options)


def _evenement(chemin_image=None):
    return Evenement(7, H, (ZONE, ZONE), chemin_image)


def _image(dossier):
    chemin = dossier / "alerte_7.jpg"
    chemin.write_bytes(JPEG)
    return chemin


def test_courriel_complet(tmp_path):
    fabrique = FausseFabrique()
    _notificateur(fabrique).envoyer(_evenement(_image(tmp_path)))
    message = fabrique.connexion.messages[0]
    assert message["From"] == "alertes@exemple.ca"
    assert message["To"] == "a@x.ca, b@x.ca"
    assert message["Subject"] == objet_courriel("Laboratoire", H)
    assert fabrique.connexion.identifiants == ("alertes@exemple.ca", "mdp-secret")
    assert fabrique.connexion.fermee
    pieces = list(message.iter_attachments())
    assert len(pieces) == 1
    assert pieces[0].get_content_type() == "image/jpeg"
    assert pieces[0].get_filename() == "alerte_7.jpg"
    assert pieces[0].get_content() == JPEG
    assert "est jointe" in message.get_body().get_content()


def test_image_disparue(tmp_path):
    fabrique = FausseFabrique()
    _notificateur(fabrique).envoyer(_evenement(tmp_path / "absente.jpg"))
    message = fabrique.connexion.messages[0]
    assert list(message.iter_attachments()) == []
    assert "n'a pas pu être enregistrée" in message.get_body().get_content()


def test_sans_chemin_image():
    fabrique = FausseFabrique()
    _notificateur(fabrique).envoyer(_evenement(None))
    assert list(fabrique.connexion.messages[0].iter_attachments()) == []


def test_envoyer_test():
    fabrique = FausseFabrique()
    _notificateur(fabrique).envoyer_test()
    message = fabrique.connexion.messages[0]
    assert message["Subject"] == objet_test("Laboratoire")
    assert list(message.iter_attachments()) == []


def test_accents():
    fabrique = FausseFabrique()
    _notificateur(fabrique, nom="Caméra du hall").envoyer(_evenement())
    message = fabrique.connexion.messages[0]
    assert "Caméra du hall" in message["Subject"]
    assert "Caméra du hall" in message.get_body().get_content()


def test_identifiants_absents():
    fabrique = FausseFabrique()
    with pytest.raises(ErreurEnvoi):
        _notificateur(fabrique, secrets=Secrets()).envoyer(_evenement())
    assert fabrique.appels == []


def test_aucun_destinataire():
    with pytest.raises(ErreurEnvoi):
        _notificateur(FausseFabrique(), destinataires=()).envoyer(_evenement())


def test_identifiants_refuses_sans_secret():
    refus = smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")
    fabrique = FausseFabrique(FausseConnexion(erreur_login=refus))
    with pytest.raises(ErreurEnvoi) as erreur:
        _notificateur(fabrique).envoyer(_evenement())
    assert "mdp-secret" not in str(erreur.value)
    assert "SMTP_MOT_DE_PASSE" in str(erreur.value)


def test_delai_depasse():
    with pytest.raises(ErreurEnvoi) as erreur:
        _notificateur(FausseFabrique(erreur=TimeoutError())).envoyer(_evenement())
    assert "smtp.gmail.com:465" in str(erreur.value)


def test_serveur_injoignable():
    with pytest.raises(ErreurEnvoi) as erreur:
        _notificateur(FausseFabrique(erreur=ConnectionRefusedError())).envoyer(_evenement())
    assert "smtp.gmail.com:465" in str(erreur.value)


def test_autre_erreur_smtp():
    fabrique = FausseFabrique(FausseConnexion(erreur_envoi=smtplib.SMTPDataError(554, b"refus")))
    with pytest.raises(ErreurEnvoi) as erreur:
        _notificateur(fabrique).envoyer(_evenement())
    assert "554" in str(erreur.value)


def test_refus_partiel(caplog):
    fabrique = FausseFabrique(FausseConnexion(refuses={"b@x.ca": (550, b"inconnu")}))
    with caplog.at_level(logging.WARNING):
        _notificateur(fabrique).envoyer(_evenement())
    assert "b@x.ca" in caplog.text


def test_parametres_de_connexion():
    fabrique = FausseFabrique()
    _notificateur(fabrique, serveur="smtp.exemple.ca", port=587).envoyer(_evenement())
    assert fabrique.appels == [("smtp.exemple.ca", 587, 10.0)]


class EnregistreurSMTP:
    """Remplace les classes de smtplib dans les tests d'ouvrir_smtp."""

    instances = []
    erreur_starttls = None

    def __init__(self, serveur, port, **options):
        self.serveur, self.port, self.options = serveur, port, options
        self.starttls_options = None
        self.fermee = False
        EnregistreurSMTP.instances.append(self)

    def starttls(self, **options):
        self.starttls_options = options
        if EnregistreurSMTP.erreur_starttls:
            raise EnregistreurSMTP.erreur_starttls

    def close(self):
        self.fermee = True


def test_ouvrir_smtp_465(monkeypatch):
    EnregistreurSMTP.instances = []
    monkeypatch.setattr(smtplib, "SMTP_SSL", EnregistreurSMTP)
    connexion = ouvrir_smtp("smtp.gmail.com", 465, 10.0)
    assert connexion.options["timeout"] == 10.0
    assert connexion.options["context"] is not None
    assert connexion.starttls_options is None


def test_ouvrir_smtp_587(monkeypatch):
    EnregistreurSMTP.instances = []
    monkeypatch.setattr(smtplib, "SMTP", EnregistreurSMTP)
    connexion = ouvrir_smtp("smtp.gmail.com", 587, 10.0)
    assert connexion.options["timeout"] == 10.0
    assert connexion.starttls_options["context"] is not None


# ServiceAlertes


class FauxNotificateur:
    """Échoue les `echecs` premières fois, puis réussit ; compte ses appels."""

    def __init__(self, canal="courriel", echecs=0, exception=None):
        self.canal = canal
        self.echecs = echecs
        self.exception = exception or ErreurEnvoi("panne")
        self.envois = []
        self.tests = 0

    def _essayer(self):
        if self.echecs > 0:
            self.echecs -= 1
            raise self.exception

    def envoyer(self, evenement):
        self.envois.append(evenement.identifiant)
        self._essayer()

    def envoyer_test(self):
        self.tests += 1
        self._essayer()


class Attente:
    def __init__(self):
        self.pauses = []

    def __call__(self, secondes):
        self.pauses.append(secondes)


def _executer(notificateurs, deposer):
    """Démarre le fil, dépose les messages, l'arrête et renvoie les résultats publiés et les pauses."""
    retours = queue.Queue()
    attente = Attente()
    service = ServiceAlertes(notificateurs, retours, attendre=attente)
    service.start()
    deposer(service)
    service.arreter()
    service.join(timeout=2)
    assert not service.is_alive()
    resultats = []
    while not retours.empty():
        resultats.append(retours.get_nowait())
    return resultats, attente.pauses


def test_soumettre_ne_fait_que_deposer():
    notificateur = FauxNotificateur()
    service = ServiceAlertes([notificateur], queue.Queue())
    service.soumettre(_evenement())
    assert service.file_alertes.qsize() == 1
    assert notificateur.envois == []


def test_tester_ne_fait_que_deposer():
    notificateur = FauxNotificateur()
    service = ServiceAlertes([notificateur], queue.Queue())
    service.tester()
    assert service.file_alertes.qsize() == 1
    assert notificateur.tests == 0


def test_reussite_premier_essai():
    resultats, pauses = _executer([FauxNotificateur()], lambda s: s.soumettre(_evenement()))
    assert resultats == [ResultatEnvoi(7, "courriel", True, "", 1)]
    assert pauses == []


def test_deux_echecs_puis_reussite():
    resultats, pauses = _executer([FauxNotificateur(echecs=2)], lambda s: s.soumettre(_evenement()))
    assert resultats == [ResultatEnvoi(7, "courriel", True, "", 3)]
    assert pauses == [2.0, 2.0]


def test_trois_echecs():
    resultats, pauses = _executer([FauxNotificateur(echecs=5)], lambda s: s.soumettre(_evenement()))
    assert resultats == [ResultatEnvoi(7, "courriel", False, "panne", 3)]
    assert pauses == [2.0, 2.0]


def test_echec_dun_canal_sans_effet_sur_lautre():
    courriel, sms = FauxNotificateur("courriel", echecs=5), FauxNotificateur("SMS")
    resultats, _ = _executer([courriel, sms], lambda s: s.soumettre(_evenement()))
    assert [(r.canal, r.succes) for r in resultats] == [("courriel", False), ("SMS", True)]


def test_envoi_de_test_identifiant_zero():
    notificateur = FauxNotificateur()
    resultats, _ = _executer([notificateur], lambda s: s.tester())
    assert resultats == [ResultatEnvoi(IDENTIFIANT_TEST, "courriel", True, "", 1)]
    assert notificateur.tests == 1


def test_exception_imprevue():
    def deposer(service):
        service.soumettre(_evenement())
        service.soumettre(Evenement(8, H, (ZONE,), None))

    notificateur = FauxNotificateur(echecs=3, exception=TypeError("bogue"))
    resultats, _ = _executer([notificateur], deposer)
    assert [(r.identifiant_evenement, r.succes) for r in resultats] == [(7, False), (8, True)]
    assert resultats[0].raison == "bogue"


def test_ordre_des_messages():
    def deposer(service):
        for identifiant in (1, 2, 3):
            service.soumettre(Evenement(identifiant, H, (ZONE,), None))

    resultats, _ = _executer([FauxNotificateur()], deposer)
    assert [r.identifiant_evenement for r in resultats] == [1, 2, 3]


def test_enf_p3_delai_de_remise():
    """ENF-P3 : il reste 4 570 ms au fil d'alertes pour remettre le courriel (section 2.4)."""
    remise = []

    class ConnexionChronometree(FausseConnexion):
        def send_message(self, message):
            remise.append(time.monotonic())
            return super().send_message(message)

    notificateur = _notificateur(FausseFabrique(ConnexionChronometree()))
    retours = queue.Queue()
    service = ServiceAlertes([notificateur], retours)
    service.start()
    debut = time.monotonic()
    service.soumettre(_evenement())
    retours.get(timeout=5)
    service.arreter()
    service.join(timeout=2)
    assert remise and remise[0] - debut < 4.57


# Corrections de la relecture finale


def test_quit_refuse_apres_envoi_reussi():
    connexion = FausseConnexion(erreur_quit=smtplib.SMTPResponseException(421, b"fermeture"))
    _notificateur(FausseFabrique(connexion)).envoyer(_evenement())
    assert len(connexion.messages) == 1
    assert connexion.fermee


def test_quit_refuse_garde_le_message_des_identifiants():
    connexion = FausseConnexion(
        erreur_login=smtplib.SMTPAuthenticationError(535, b"refus"),
        erreur_quit=smtplib.SMTPResponseException(421, b"fermeture"),
    )
    with pytest.raises(ErreurEnvoi) as erreur:
        _notificateur(FausseFabrique(connexion)).envoyer(_evenement())
    assert "Identifiants SMTP refusés" in str(erreur.value)
    assert connexion.fermee


def test_connexion_fermee_apres_un_echec():
    connexion = FausseConnexion(erreur_envoi=smtplib.SMTPDataError(554, b"refus"))
    with pytest.raises(ErreurEnvoi):
        _notificateur(FausseFabrique(connexion)).envoyer(_evenement())
    assert connexion.fermee


def test_mot_de_passe_accentue_sans_fuite():
    class ConnexionAscii(FausseConnexion):
        def login(self, utilisateur, mot_de_passe):
            ("\0" + utilisateur + "\0" + mot_de_passe).encode("ascii")

    secrets = Secrets(utilisateur_smtp="alertes@exemple.ca", mot_de_passe_smtp="motdepassé123")
    with pytest.raises(ErreurEnvoi) as erreur:
        _notificateur(FausseFabrique(ConnexionAscii()), secrets=secrets).envoyer(_evenement())
    message = str(erreur.value)
    assert "motdepass" not in message and "é" not in message.replace("vérifiez", "")
    assert "ascii" not in message
    assert erreur.value.__context__ is None or erreur.value.__suppress_context__


def test_ouvrir_smtp_nom_local_fixe(monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP_SSL", EnregistreurSMTP)
    monkeypatch.setattr(smtplib, "SMTP", EnregistreurSMTP)
    assert ouvrir_smtp("smtp.gmail.com", 465, 10.0).options["local_hostname"] == "localhost"
    assert ouvrir_smtp("smtp.gmail.com", 587, 10.0).options["local_hostname"] == "localhost"


def test_ouvrir_smtp_ferme_si_starttls_echoue(monkeypatch):
    EnregistreurSMTP.instances = []
    monkeypatch.setattr(smtplib, "SMTP", EnregistreurSMTP)
    monkeypatch.setattr(EnregistreurSMTP, "erreur_starttls", smtplib.SMTPNotSupportedError("pas de TLS"))
    with pytest.raises(smtplib.SMTPNotSupportedError):
        ouvrir_smtp("smtp.gmail.com", 587, 10.0)
    assert EnregistreurSMTP.instances[0].fermee


def test_accents_dans_le_message_serialise():
    fabrique = FausseFabrique()
    _notificateur(fabrique, nom="Caméra du hall").envoyer(_evenement())
    relu = email.message_from_bytes(fabrique.connexion.messages[0].as_bytes(), policy=email.policy.default)
    assert "Caméra du hall" in relu["Subject"]
    assert "Caméra du hall" in relu.get_body().get_content()


# Texte du SMS (GSM-7, un seul segment)

LETTRES_ACCENTUEES = set("àâäçéèêëîïôöùûüÿÀÂÄÇÉÈÊËÎÏÔÖÙÛÜÅåØøÑñìòÆæ")


def _en_gsm7_sans_accent(texte):
    return all(c in GSM7_BASE for c in texte) and not (set(texte) & LETTRES_ACCENTUEES)


def test_gsm7_sans_accents():
    assert en_gsm7("Caméra à côté, façade") == "Camera a cote, facade"


def test_gsm7_ponctuation():
    texte = "l\u2019entrée \u00abhall\u00bb \u2014 c\u0153ur\u2026 5 \u20ac"
    assert en_gsm7(texte) == 'l\'entree "hall" - coeur... 5 ?'


def test_gsm7_caracteres_exotiques():
    assert _en_gsm7_sans_accent(en_gsm7("Caméra \U0001f4f7 \u6771\u4eac [hall] {1}"))


def test_texte_sms_exemple():
    assert texte_sms("Laboratoire", H, 2) == (
        "Alerte : mouvement detecte par la camera Laboratoire le 1er decembre 2026 a 14 h 32 (zones : 2). "
        "Verifiez la scene et le courriel."
    )


def test_texte_sms_sans_lien():
    texte = texte_sms("Laboratoire", H, 2)
    assert "http" not in texte and "www" not in texte


def test_texte_sms_pire_cas():
    texte = texte_sms("a" * 30, datetime(2026, 9, 1, 14, 32), 99)
    assert len(texte) <= LONGUEUR_SMS_MAX
    assert _en_gsm7_sans_accent(texte)


def test_texte_sms_nom_raccourci():
    texte = texte_sms("\u0153" * 30, datetime(2026, 9, 1, 14, 32), 99)
    assert len(texte) <= LONGUEUR_SMS_MAX
    assert texte.startswith("Alerte : mouvement detecte par la camera oe")


def test_texte_sms_test():
    texte = texte_sms_test("Labo")
    assert "camera Labo" in texte and "Aucun mouvement detecte" in texte
    assert len(texte) <= LONGUEUR_SMS_MAX
    assert _en_gsm7_sans_accent(texte)


# NotificateurSMS

SECRETS_TWILIO = Secrets(twilio_sid="AC-sid-secret", twilio_jeton="jeton-secret", twilio_numero="+15145550000")
NUMEROS = ("+15145550001", "+15145550002")


class FauxMessagesTwilio:
    def __init__(self, echecs):
        self.echecs = echecs
        self.appels = []

    def create(self, **options):
        self.appels.append(options)
        erreur = self.echecs.get(options["to"])
        if isinstance(erreur, list):
            if erreur:
                raise erreur.pop(0)
        elif erreur is not None:
            raise erreur
        return object()


class FauxClientTwilio:
    """Remplace twilio.rest.Client ; echecs associe un numéro à une exception permanente ou à une liste consommée."""

    def __init__(self, echecs=None):
        self.messages = FauxMessagesTwilio(echecs or {})


class FabriqueTwilio:
    def __init__(self, client=None):
        self.client = client or FauxClientTwilio()
        self.appels = []

    def __call__(self, sid, jeton):
        self.appels.append((sid, jeton))
        return self.client


def _sms(fabrique, numeros=NUMEROS, secrets=SECRETS_TWILIO):
    return NotificateurSMS(numeros, "Laboratoire", secrets, creer_client=fabrique)


def _destinataires(fabrique):
    return [appel["to"] for appel in fabrique.client.messages.appels]


def test_un_sms_par_numero():
    fabrique = FabriqueTwilio()
    _sms(fabrique).envoyer(_evenement())
    appels = fabrique.client.messages.appels
    assert [a["to"] for a in appels] == list(NUMEROS)
    assert all(a["from_"] == "+15145550000" and a["body"] == texte_sms("Laboratoire", H, 2) for a in appels)
    assert all("media_url" not in a for a in appels)
    assert fabrique.appels == [("AC-sid-secret", "jeton-secret")]


def test_sms_identifiants_absents():
    fabrique = FabriqueTwilio()
    with pytest.raises(ErreurEnvoi):
        _sms(fabrique, secrets=Secrets(twilio_sid="AC", twilio_jeton="j")).envoyer(_evenement())
    assert fabrique.appels == []


def test_sms_aucun_numero():
    fabrique = FabriqueTwilio()
    with pytest.raises(ErreurEnvoi):
        _sms(fabrique, numeros=()).envoyer(_evenement())
    assert fabrique.appels == []


def test_sms_identifiants_refuses():
    refus = TwilioRestException(401, "uri", msg="Authenticate", code=20003)
    fabrique = FabriqueTwilio(FauxClientTwilio({n: refus for n in NUMEROS}))
    with pytest.raises(ErreurEnvoi) as erreur:
        _sms(fabrique).envoyer(_evenement())
    message = str(erreur.value)
    assert "TWILIO_SID" in message
    assert "AC-sid-secret" not in message and "jeton-secret" not in message


def test_numero_non_verifie():
    refus = TwilioRestException(400, "uri", msg="unverified", code=21608)
    fabrique = FabriqueTwilio(FauxClientTwilio({"+15145550002": refus}))
    with pytest.raises(ErreurEnvoi) as erreur:
        _sms(fabrique).envoyer(_evenement())
    message = str(erreur.value)
    assert "non vérifié (compte d'essai Twilio)" in message
    assert "se terminant par 0002" in message
    assert "+15145550002" not in message


def test_twilio_injoignable():
    panne = requests.ConnectionError("réseau coupé")
    fabrique = FabriqueTwilio(FauxClientTwilio({n: panne for n in NUMEROS}))
    with pytest.raises(ErreurEnvoi) as erreur:
        _sms(fabrique).envoyer(_evenement())
    assert "Twilio injoignable (ConnectionError)" in str(erreur.value)


def test_nouvel_essai_vise_les_numeros_manques():
    panne = TwilioRestException(500, "uri", code=30001)
    fabrique = FabriqueTwilio(FauxClientTwilio({"+15145550002": [panne]}))
    notificateur = _sms(fabrique)
    evenement = _evenement()
    with pytest.raises(ErreurEnvoi):
        notificateur.envoyer(evenement)
    notificateur.envoyer(evenement)
    assert _destinataires(fabrique) == ["+15145550001", "+15145550002", "+15145550002"]


def test_nouvel_evenement_repart_de_zero():
    panne = TwilioRestException(500, "uri", code=30001)
    fabrique = FabriqueTwilio(FauxClientTwilio({"+15145550002": [panne]}))
    notificateur = _sms(fabrique)
    with pytest.raises(ErreurEnvoi):
        notificateur.envoyer(_evenement())
    notificateur.envoyer(Evenement(8, H, (ZONE,), None))
    assert _destinataires(fabrique)[2:] == list(NUMEROS)


def test_envoyer_test_vise_tous_les_numeros():
    panne = TwilioRestException(500, "uri", code=30001)
    fabrique = FabriqueTwilio(FauxClientTwilio({"+15145550002": [panne]}))
    notificateur = _sms(fabrique)
    with pytest.raises(ErreurEnvoi):
        notificateur.envoyer(_evenement())
    notificateur.envoyer_test()
    appels = fabrique.client.messages.appels[2:]
    assert [a["to"] for a in appels] == list(NUMEROS)
    assert all(a["body"] == texte_sms_test("Laboratoire") for a in appels)


def test_masquage_numero_court():
    assert masquer_numero("12") == "numéro se terminant par 12"
    assert masquer_numero("+1 514 555 0000") == "numéro se terminant par 0000"


def test_twilio_non_charge_a_limport():
    code = "import sys, videosurveillance.alertes; print('twilio' in sys.modules)"
    sortie = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert sortie.stdout.strip() == "False"


def test_client_twilio_avec_delai():
    client = creer_client_twilio("AC-sid-secret", "jeton-secret")
    assert client.http_client.timeout == 10.0
