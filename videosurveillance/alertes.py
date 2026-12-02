"""Composant Alertes (document des composantes, 2.8).

Notificateurs interchangeables (courriel, SMS) et ServiceAlertes, qui fait les
envois dans le fil d'alertes : jusqu'à 3 essais par canal, un ResultatEnvoi par
canal déposé dans file_retours.
"""

from __future__ import annotations

import queue
import threading
from typing import Protocol

from videosurveillance.configuration import Secrets
from videosurveillance.messages import Evenement

ESSAIS_MAX = 3


class Notificateur(Protocol):
    """Canal d'envoi ; envoyer() lève une exception sans secret en cas d'échec."""

    canal: str

    def envoyer(self, evenement: Evenement) -> None: ...

    def envoyer_test(self) -> None: ...


class NotificateurCourriel:
    """Courriel par le SMTP de Gmail, image annotée jointe."""

    canal = "courriel"

    def __init__(self, destinataires: tuple[str, ...], nom_camera: str, secrets: Secrets) -> None:
        self.destinataires = destinataires
        self.nom_camera = nom_camera
        self._secrets = secrets

    def envoyer(self, evenement: Evenement) -> None:
        raise NotImplementedError

    def envoyer_test(self) -> None:
        raise NotImplementedError


class NotificateurSMS:
    """SMS par l'API de Twilio, sans image ni lien (ENF-S4), sans accents (GSM-7)."""

    canal = "SMS"

    def __init__(self, destinataires: tuple[str, ...], nom_camera: str, secrets: Secrets) -> None:
        self.destinataires = destinataires
        self.nom_camera = nom_camera
        self._secrets = secrets

    def envoyer(self, evenement: Evenement) -> None:
        raise NotImplementedError

    def envoyer_test(self) -> None:
        raise NotImplementedError


class ServiceAlertes(threading.Thread):
    """Fil d'alertes ; soumettre() et tester() ne font que déposer dans file_alertes."""

    def __init__(self, notificateurs: list[Notificateur], file_retours: queue.Queue) -> None:
        super().__init__(name="alertes", daemon=True)
        self.notificateurs = notificateurs
        self.file_alertes: queue.Queue = queue.Queue()
        self.file_retours = file_retours

    def soumettre(self, evenement: Evenement) -> None:
        raise NotImplementedError

    def tester(self) -> None:
        raise NotImplementedError

    def run(self) -> None:
        raise NotImplementedError
