"""Composant Alertes (document des composantes, 2.8).

Notificateurs interchangeables (courriel, SMS) et ServiceAlertes, qui fait les
envois dans le fil d'alertes : jusqu'à 3 essais par canal, un ResultatEnvoi par
canal déposé dans file_retours.
"""

from __future__ import annotations

import logging
import queue
import smtplib
import ssl
import threading
import time
import unicodedata
from collections.abc import Callable
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Protocol

from videosurveillance.configuration import Secrets
from videosurveillance.messages import IDENTIFIANT_TEST, Evenement, ResultatEnvoi

ESSAIS_MAX = 3

journal = logging.getLogger(__name__)

MOIS = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)  # fmt: skip


# Textes des messages (gabarits fixes de la section 2.8)


def formater_date(horodatage: datetime) -> str:
    """Date lisible au format de l'OQLF : « 1er décembre 2026 à 14 h 32 »."""
    jour = "1er" if horodatage.day == 1 else str(horodatage.day)
    mois = MOIS[horodatage.month - 1]
    return f"{jour} {mois} {horodatage.year} à {horodatage.hour} h {horodatage.minute:02d}"


def objet_courriel(nom_camera: str, horodatage: datetime) -> str:
    return f"Alerte de mouvement : caméra {nom_camera}, {formater_date(horodatage)}"


def corps_courriel(nom_camera: str, horodatage: datetime, nb_zones: int, image_jointe: bool) -> str:
    zones = "1 zone" if nb_zones == 1 else f"{nb_zones} zones"
    image = "L'image annotée est jointe." if image_jointe else "L'image annotée n'a pas pu être enregistrée."
    return (
        f"Un mouvement a été détecté par la caméra {nom_camera} le {formater_date(horodatage)}, dans {zones}. "
        f"{image} Action attendue : vérifiez la scène et, au besoin, intervenez ou prévenez la personne responsable."
    )


LONGUEUR_SMS_MAX = 160
"""Un segment SMS en alphabet GSM-7 ; un seul caractère hors de cet alphabet le réduirait à 70."""

GSM7_BASE = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 \n\r"
    "@£$¥èéùìòÇØøÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ!\"#¤%&'()*+,-./:;<=>?¡ÄÖÑÜ§¿äöñüà"
)
"""Table de base de l'alphabet GSM 03.38 ; la table d'extension ([, ], {, €...) compte double et n'est pas retenue."""

_REMPLACEMENTS_GSM7 = {
    "\u2019": "'", "\u2018": "'", "«": '"', "»": '"',
    "\u2014": "-", "\u2013": "-", "\u2026": "...",
    "œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "ø": "o", "Ø": "O", "ß": "ss",
}  # fmt: skip


def en_gsm7(texte: str) -> str:
    """Convertit un texte en GSM-7 sans accents ; un caractère sans équivalent devient « ? »."""
    for caractere, remplacement in _REMPLACEMENTS_GSM7.items():
        texte = texte.replace(caractere, remplacement)
    decompose = unicodedata.normalize("NFKD", texte)
    sans_accents = "".join(c for c in decompose if not unicodedata.combining(c))
    return "".join(c if c in GSM7_BASE else "?" for c in sans_accents)


def _sms_court(gabarit: Callable[[str], str], nom_camera: str) -> str:
    """Applique le gabarit en raccourcissant au besoin le nom pour tenir en un segment."""
    nom = en_gsm7(nom_camera)
    texte = gabarit(nom)
    while len(texte) > LONGUEUR_SMS_MAX and nom:
        nom = nom[:-1]
        texte = gabarit(nom)
    return texte


def texte_sms(nom_camera: str, horodatage: datetime, nb_zones: int) -> str:
    """SMS d'alerte, sans image ni lien (ENF-S4), en un seul segment."""
    date = en_gsm7(formater_date(horodatage))
    return _sms_court(
        lambda nom: (
            f"Alerte : mouvement detecte par la camera {nom} le {date} (zones : {nb_zones}). "
            "Verifiez la scene et le courriel."
        ),
        nom_camera,
    )


def texte_sms_test(nom_camera: str) -> str:
    return _sms_court(
        lambda nom: (
            f"Essai d'alerte : camera {nom}. Aucun mouvement detecte. "
            "Si vous lisez ce SMS, les alertes par SMS fonctionnent."
        ),
        nom_camera,
    )


def objet_test(nom_camera: str) -> str:
    return f"Essai d'alerte : caméra {nom_camera}"


def corps_test(nom_camera: str) -> str:
    return (
        f"Ceci est un message d'essai du système de vidéosurveillance (caméra {nom_camera}). "
        "Aucun mouvement n'a été détecté. Si vous lisez ce message, les alertes par courriel fonctionnent."
    )


class Notificateur(Protocol):
    """Canal d'envoi ; envoyer() lève une exception sans secret en cas d'échec."""

    canal: str

    def envoyer(self, evenement: Evenement) -> None: ...

    def envoyer_test(self) -> None: ...


class ErreurEnvoi(Exception):
    """Échec d'un envoi ; le message, lisible par l'opérateur, ne contient jamais de secret."""


def ouvrir_smtp(serveur: str, port: int, delai_s: float) -> smtplib.SMTP:
    """Ouvre une connexion chiffrée (ENF-S2) : TLS dès la connexion sur le port 465, STARTTLS sinon."""
    contexte = ssl.create_default_context()
    # Sans nom local fixe, smtplib cherche le nom complet du poste par le DNS, ce qui peut
    # prendre plusieurs secondes sous Windows et compromettre ENF-P3.
    options = {"timeout": delai_s, "local_hostname": "localhost"}
    if port == 465:
        return smtplib.SMTP_SSL(serveur, port, context=contexte, **options)
    connexion = smtplib.SMTP(serveur, port, **options)
    try:
        connexion.starttls(context=contexte)
    except BaseException:
        connexion.close()
        raise
    return connexion


def _fermer(connexion: Any) -> None:
    """Termine la session SMTP sans lever : une fois le message remis, un QUIT refusé ne doit pas
    faire croire à un échec (le nouvel essai enverrait le courriel en double), et après une erreur
    il ne doit pas masquer la vraie cause."""
    try:
        connexion.quit()
    except (smtplib.SMTPException, OSError):
        pass
    finally:
        connexion.close()


class NotificateurCourriel:
    """Courriel par SMTP (Gmail par défaut), image annotée jointe.

    La connexion est créée par ouvrir_connexion, que les tests remplacent par une fausse
    connexion. Tous les destinataires reçoivent le même message, en une seule connexion.
    """

    canal = "courriel"

    def __init__(
        self,
        destinataires: tuple[str, ...],
        nom_camera: str,
        secrets: Secrets,
        serveur: str = "smtp.gmail.com",
        port: int = 465,
        *,
        ouvrir_connexion: Callable[[str, int, float], Any] = ouvrir_smtp,
        delai_s: float = 10.0,
    ) -> None:
        self.destinataires = destinataires
        self.nom_camera = nom_camera
        self._secrets = secrets
        self.serveur = serveur
        self.port = port
        self._ouvrir_connexion = ouvrir_connexion
        self.delai_s = delai_s

    def envoyer(self, evenement: Evenement) -> None:
        image = self._lire_image(evenement.chemin_image)
        corps = corps_courriel(self.nom_camera, evenement.horodatage, len(evenement.zones), image is not None)
        message = self._preparer(objet_courriel(self.nom_camera, evenement.horodatage), corps)
        if image is not None:
            contenu, nom_fichier = image
            message.add_attachment(contenu, maintype="image", subtype="jpeg", filename=nom_fichier)
        self._transmettre(message)

    def envoyer_test(self) -> None:
        self._transmettre(self._preparer(objet_test(self.nom_camera), corps_test(self.nom_camera)))

    def _preparer(self, objet: str, corps: str) -> EmailMessage:
        if not self.destinataires:
            raise ErreurEnvoi("Aucun destinataire de courriel n'est configuré.")
        if not self._secrets.utilisateur_smtp or not self._secrets.mot_de_passe_smtp:
            raise ErreurEnvoi("Identifiants SMTP absents ; renseignez SMTP_UTILISATEUR et SMTP_MOT_DE_PASSE dans .env.")
        message = EmailMessage()
        message["From"] = self._secrets.utilisateur_smtp
        message["To"] = ", ".join(self.destinataires)
        message["Subject"] = objet
        message.set_content(corps)
        return message

    @staticmethod
    def _lire_image(chemin: Path | None) -> tuple[bytes, str] | None:
        """Contenu et nom du JPEG annoté, ou None : l'alerte part alors sans pièce jointe."""
        if chemin is None:
            return None
        try:
            return chemin.read_bytes(), chemin.name
        except OSError as erreur:
            journal.warning("Image annotée illisible (%s), courriel envoyé sans pièce jointe : %s", chemin, erreur)
            return None

    def _transmettre(self, message: EmailMessage) -> None:
        adresse = f"{self.serveur}:{self.port}"
        try:
            connexion = self._ouvrir_connexion(self.serveur, self.port, self.delai_s)
            try:
                connexion.login(self._secrets.utilisateur_smtp, self._secrets.mot_de_passe_smtp)
                refuses = connexion.send_message(message)
            finally:
                _fermer(connexion)
        except UnicodeEncodeError:
            # smtplib encode les identifiants en ASCII ; le message d'origine révélerait un caractère du secret.
            raise ErreurEnvoi(
                "Les identifiants SMTP contiennent des caractères non pris en charge (accents) ; vérifiez .env."
            ) from None
        except smtplib.SMTPAuthenticationError:
            raise ErreurEnvoi(
                "Identifiants SMTP refusés par le serveur ; vérifiez SMTP_UTILISATEUR et SMTP_MOT_DE_PASSE dans .env."
            ) from None
        except TimeoutError:
            raise ErreurEnvoi(f"Délai dépassé pour joindre {adresse}.") from None
        except smtplib.SMTPException as erreur:
            code = getattr(erreur, "smtp_code", None)
            precision = f", code {code}" if code is not None else ""
            raise ErreurEnvoi(f"Erreur SMTP ({type(erreur).__name__}{precision}).") from None
        except OSError as erreur:
            raise ErreurEnvoi(f"Impossible de joindre {adresse} ({type(erreur).__name__}).") from None
        if refuses:
            journal.warning("Destinataires refusés par le serveur : %s", ", ".join(refuses))


DELAI_TWILIO_S = 10.0
"""Délai d'une requête à Twilio, comme pour le courriel : sans lui, un serveur muet bloquerait le fil d'alertes."""


def creer_client_twilio(sid: str, jeton: str) -> Any:
    """Crée le client de l'API Twilio ; twilio n'est chargé qu'au premier envoi de SMS."""
    from twilio.http.http_client import TwilioHttpClient
    from twilio.rest import Client

    return Client(sid, jeton, http_client=TwilioHttpClient(timeout=DELAI_TWILIO_S))


def masquer_numero(numero: str) -> str:
    """Désigne un numéro par ses 4 derniers chiffres, pour ne pas l'écrire en entier dans un message."""
    chiffres = "".join(c for c in numero if c.isdigit())
    return f"numéro se terminant par {chiffres[-4:]}"


class NotificateurSMS:
    """SMS par l'API de Twilio, sans image ni lien (ENF-S4), sans accents (GSM-7).

    Twilio envoie un SMS par numéro. Les numéros déjà atteints pour l'événement en cours sont
    retenus : un nouvel essai de ServiceAlertes ne vise que les numéros manqués, sans doublon.
    """

    canal = "SMS"

    def __init__(
        self,
        destinataires: tuple[str, ...],
        nom_camera: str,
        secrets: Secrets,
        *,
        creer_client: Callable[[str, str], Any] = creer_client_twilio,
    ) -> None:
        self.destinataires = destinataires
        self.nom_camera = nom_camera
        self._secrets = secrets
        self._creer_client = creer_client
        self._atteints: tuple[int, set[str]] | None = None

    def envoyer(self, evenement: Evenement) -> None:
        if self._atteints is None or self._atteints[0] != evenement.identifiant:
            self._atteints = (evenement.identifiant, set())
        texte = texte_sms(self.nom_camera, evenement.horodatage, len(evenement.zones))
        self._transmettre(texte, self._atteints[1])

    def envoyer_test(self) -> None:
        self._transmettre(texte_sms_test(self.nom_camera), set())

    def _transmettre(self, texte: str, atteints: set[str]) -> None:
        """Envoie aux numéros pas encore atteints ; ajoute à atteints ceux qui réussissent."""
        from twilio.base.exceptions import TwilioRestException

        if not self.destinataires:
            raise ErreurEnvoi("Aucun destinataire de SMS n'est configuré.")
        secrets = self._secrets
        if not (secrets.twilio_sid and secrets.twilio_jeton and secrets.twilio_numero):
            raise ErreurEnvoi(
                "Identifiants Twilio absents ; renseignez TWILIO_SID, TWILIO_JETON et TWILIO_NUMERO dans .env."
            )
        client = self._creer_client(secrets.twilio_sid, secrets.twilio_jeton)
        echecs: list[str] = []
        for numero in self.destinataires:
            if numero in atteints:
                continue
            try:
                client.messages.create(to=numero, from_=secrets.twilio_numero, body=texte)
            except TwilioRestException as erreur:
                if erreur.code == 20003:
                    raise ErreurEnvoi(
                        "Identifiants Twilio refusés ; vérifiez TWILIO_SID et TWILIO_JETON dans .env."
                    ) from None
                if erreur.code == 21608:
                    cause = "non vérifié (compte d'essai Twilio)"
                else:
                    cause = f"refusé par Twilio (code {erreur.code})"
                echecs.append(f"{masquer_numero(numero)} : {cause}")
            except Exception as erreur:
                echecs.append(f"{masquer_numero(numero)} : Twilio injoignable ({type(erreur).__name__})")
            else:
                atteints.add(numero)
        if echecs:
            raise ErreurEnvoi("Échec du SMS : " + " ; ".join(echecs) + ".")


_DEMANDE_TEST = object()
"""Demande d'envoi de test déposée par tester() (interne, sans classe de message)."""

_ARRET = object()
"""Sentinelle déposée par arreter() pour terminer le fil."""


class ServiceAlertes(threading.Thread):
    """Fil d'alertes ; soumettre() et tester() ne font que déposer dans file_alertes.

    Pour chaque message, les notificateurs sont essayés dans l'ordre reçu (le courriel
    d'abord), jusqu'à ESSAIS_MAX fois chacun, puis un ResultatEnvoi par canal est publié
    dans file_retours. L'échec d'un canal n'empêche pas les suivants.
    """

    def __init__(
        self,
        notificateurs: list[Notificateur],
        file_retours: queue.Queue,
        *,
        attendre: Callable[[float], None] = time.sleep,
        pause_s: float = 2.0,
    ) -> None:
        super().__init__(name="alertes", daemon=True)
        self.notificateurs = notificateurs
        self.file_alertes: queue.Queue = queue.Queue()
        self.file_retours = file_retours
        self._attendre = attendre
        self.pause_s = pause_s

    def soumettre(self, evenement: Evenement) -> None:
        self.file_alertes.put(evenement)

    def tester(self) -> None:
        self.file_alertes.put(_DEMANDE_TEST)

    def arreter(self) -> None:
        """Termine le fil après les messages déjà déposés."""
        self.file_alertes.put(_ARRET)

    def run(self) -> None:
        while (demande := self.file_alertes.get()) is not _ARRET:
            for notificateur in self.notificateurs:
                self.file_retours.put(self._envoyer(notificateur, demande))

    def _envoyer(self, notificateur: Notificateur, demande: Any) -> ResultatEnvoi:
        est_test = demande is _DEMANDE_TEST
        identifiant = IDENTIFIANT_TEST if est_test else demande.identifiant
        raison = ""
        for essai in range(1, ESSAIS_MAX + 1):
            try:
                if est_test:
                    notificateur.envoyer_test()
                else:
                    notificateur.envoyer(demande)
            except Exception as erreur:
                # Toute exception compte comme un échec, pour que le fil ne s'arrête jamais.
                raison = str(erreur) or type(erreur).__name__
                if essai < ESSAIS_MAX:
                    self._attendre(self.pause_s)
            else:
                journal.info("Alerte %s envoyée par %s (essai %d)", identifiant, notificateur.canal, essai)
                return ResultatEnvoi(identifiant, notificateur.canal, True, "", essai)
        journal.error(
            "Échec de l'alerte %s par %s après %d essais : %s", identifiant, notificateur.canal, ESSAIS_MAX, raison
        )
        return ResultatEnvoi(identifiant, notificateur.canal, False, raison, ESSAIS_MAX)
