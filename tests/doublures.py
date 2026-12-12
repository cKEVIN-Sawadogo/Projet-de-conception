"""Doublures de l'Orchestrateur : composants de Christian simulés, faux contexte multiprocessing, banc d'essai.

Les cibles de calcul sont au niveau du module pour pouvoir partir dans un vrai processus spawn.
"""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from videosurveillance.alertes import ServiceAlertes
from videosurveillance.configuration import Configuration, Secrets
from videosurveillance.messages import (
    AccuseArret,
    CommandeArret,
    MiseAJourConfig,
    ResultatDetection,
    TrameImage,
    Zone,
)
from videosurveillance.orchestrateur import Orchestrateur

ZONE = Zone(0, 0, 10, 10, 100)
BANCS: list[Any] = []
"""Bancs créés pendant le test en cours ; la fixture de test_orchestrateur les ferme tous."""
RECUS: list[Any] = []
"""MiseAJourConfig reçues par cible_reactive ; rempli seulement avec le faux contexte (même processus)."""


class _Fin:
    """Demande au faux processus de s'arrêter (remplace terminate pour un fil)."""


FIN = _Fin()


def _resultat(trame: TrameImage) -> ResultatDetection:
    moyenne = float(trame.image.mean())
    if moyenne == 0:
        return ResultatDetection(trame.numero, (), 0.0, False, "FAUX", 1.0)
    if moyenne == 255:
        return ResultatDetection(trame.numero, (), 1.0, True, "FAUX", 1.0)
    return ResultatDetection(trame.numero, (ZONE,), 0.1, False, "FAUX", 1.0)


def cible_reactive(file_entree, file_sortie, file_journal, configuration) -> None:
    """Image noire : aucune zone ; blanche : modèle réinitialisé ; autre : une zone."""
    while True:
        message = file_entree.get()
        if isinstance(message, TrameImage):
            file_sortie.put(_resultat(message))
        elif isinstance(message, MiseAJourConfig):
            RECUS.append(message)
        elif isinstance(message, CommandeArret):
            file_sortie.put(AccuseArret())
            return
        elif isinstance(message, _Fin):
            return


def cible_muette(file_entree, file_sortie, file_journal, configuration) -> None:
    """Ne répond jamais, même à CommandeArret ; seul terminate l'arrête."""
    while not isinstance(file_entree.get(), _Fin):
        pass


def cible_sourde(file_entree, file_sortie, file_journal, configuration) -> None:
    """Ne lit jamais sa file : une trame déposée y reste, comme chez un calcul bloqué."""
    while True:
        time.sleep(1)


def cible_morte(file_entree, file_sortie, file_journal, configuration) -> None:
    """S'arrête aussitôt, comme un processus qui plante."""


class FauxProcessus:
    def __init__(self, target, args=(), name=None, daemon=None) -> None:
        self._args = args
        self._fil = threading.Thread(target=target, args=args, name=name, daemon=True)
        self.termine = False
        self.exitcode: int | None = None

    def start(self) -> None:
        self._fil.start()

    def is_alive(self) -> bool:
        return self._fil.is_alive() and not self.termine

    def join(self, timeout: float | None = None) -> None:
        self._fil.join(timeout)
        if not self._fil.is_alive():
            self.exitcode = 0

    def terminate(self) -> None:
        self.termine = True
        self._args[0].put(FIN)


class FileEspion(queue.Queue):
    """queue.Queue qui garde la trace de tout ce qui y a été déposé."""

    def __init__(self) -> None:
        super().__init__()
        self.deposes: list[Any] = []

    def put(self, item, block=True, timeout=None) -> None:
        self.deposes.append(item)
        super().put(item, block, timeout)


class FauxContexte:
    """Processus remplacé par un fil et files multiprocessing par des FileEspion."""

    def __init__(self) -> None:
        self.processus: list[FauxProcessus] = []

    def Queue(self) -> FileEspion:  # noqa: N802 (même nom que multiprocessing)
        return FileEspion()

    def Process(self, target, args=(), name=None, daemon=None) -> FauxProcessus:  # noqa: N802
        processus = FauxProcessus(target, args, name, daemon)
        self.processus.append(processus)
        return processus


class Horloge:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class FauxDetecteur:
    """N résultats consécutifs avec zone confirment ; pas d'envoi pendant le refroidissement."""

    def __init__(self, n_images: int, refroidissement_s: float, horloge) -> None:
        self.n_images = n_images
        self.refroidissement_s = refroidissement_s
        self._horloge = horloge
        self._compte = 0
        self._dernier_envoi: float | None = None
        self.soumis: list[ResultatDetection] = []
        self.reinitialisations = 0
        self.parametres: list[tuple[int, float]] = []
        self.erreur: Exception | None = None

    def soumettre(self, resultat):
        from videosurveillance.messages import DecisionEvenement

        if self.erreur is not None:
            erreur, self.erreur = self.erreur, None
            raise erreur
        self.soumis.append(resultat)
        self._compte = self._compte + 1 if resultat.zones else 0
        if self._compte < self.n_images:
            return DecisionEvenement(confirme=False, envoyer=False)
        self._compte = 0
        maintenant = self._horloge()
        envoyer = self._dernier_envoi is None or maintenant - self._dernier_envoi >= self.refroidissement_s
        if envoyer:
            self._dernier_envoi = maintenant
        return DecisionEvenement(confirme=True, envoyer=envoyer)

    def appliquer_parametres(self, n_images: int, refroidissement_s: float) -> None:
        self.n_images, self.refroidissement_s = n_images, refroidissement_s
        self.parametres.append((n_images, refroidissement_s))

    def reinitialiser(self) -> None:
        self._compte = 0
        self.reinitialisations += 1


class FauxJournal:
    def __init__(self, chemin_base: Path, dossier_images: Path, conservation_jours: int = 7) -> None:
        self.chemin_base = chemin_base
        self.dossier_images = dossier_images
        self.conservation_jours = conservation_jours
        self.enregistrements: list[tuple[Any, tuple, Any]] = []
        self.envois: list[Any] = []
        self.purges: list[Any] = []
        self.appels_derniers = 0
        self.chemin_absent = False
        self.erreur: Exception | None = None
        self.erreur_derniers: Exception | None = None

    def enregistrer(self, image, zones, horodatage):
        if self.erreur is not None:
            raise self.erreur
        self.enregistrements.append((image, zones, horodatage))
        identifiant = len(self.enregistrements)
        chemin = None if self.chemin_absent else self.dossier_images / f"{identifiant}.jpg"
        return identifiant, chemin

    def enregistrer_envoi(self, resultat) -> None:
        self.envois.append(resultat)

    def derniers(self, n: int) -> list:
        self.appels_derniers += 1
        if self.erreur_derniers is not None:
            raise self.erreur_derniers
        return []

    def purger(self, maintenant) -> int:
        self.purges.append(maintenant)
        return 0


class FauxEcouteur:
    def __init__(self) -> None:
        self.arrete = False

    def stop(self) -> None:
        self.arrete = True


class FauxFil:
    """Remplace FilAcquisition : les tests déposent eux-mêmes dans file_trames."""

    def __init__(self, source, cadence: float, file_trames: queue.Queue) -> None:
        self.source = source
        self.cadence = cadence
        self.file_trames = file_trames
        self.arret = threading.Event()
        self._lance = False

    def start(self) -> None:
        self._lance = True

    def is_alive(self) -> bool:
        return self._lance and not self.arret.is_set()


class NotificateurFactice:
    def __init__(self, canal: str = "courriel", echec: Exception | None = None, lenteur_s: float = 0.0) -> None:
        self.canal = canal
        self.echec = echec
        self.lenteur_s = lenteur_s
        self.evenements: list[tuple[float, Any]] = []
        self.tests: list[float] = []

    def envoyer(self, evenement) -> None:
        time.sleep(self.lenteur_s)
        self.evenements.append((time.monotonic(), evenement))
        if self.echec is not None:
            raise self.echec

    def envoyer_test(self) -> None:
        time.sleep(self.lenteur_s)
        self.tests.append(time.monotonic())
        if self.echec is not None:
            raise self.echec


@dataclass
class Banc:
    """Orchestrateur câblé sur les doublures, et accès aux doublures pour les vérifications."""

    orchestrateur: Orchestrateur
    contexte: Any
    horloge: Horloge
    journal: FauxJournal
    notificateur: NotificateurFactice
    detecteurs: list[FauxDetecteur] = field(default_factory=list)
    fils: list[Any] = field(default_factory=list)
    ecouteurs: list[Any] = field(default_factory=list)
    appels_notificateurs: list[Configuration] = field(default_factory=list)

    @property
    def detecteur(self) -> FauxDetecteur:
        return self.detecteurs[-1]

    @property
    def fil(self) -> Any:
        return self.fils[-1]


def banc(tmp_path: Path, configuration: Configuration | None = None, **surcharges: Any) -> Banc:
    """Construit un Orchestrateur sur faux contexte ; surcharges remplace n'importe quel argument nommé."""
    horloge = Horloge()
    journal = FauxJournal(tmp_path / "evenements.sqlite3", tmp_path / "alertes")
    notificateur = NotificateurFactice()
    b = Banc(None, None, horloge, journal, notificateur)  # type: ignore[arg-type]

    def creer_detecteur(n, refroidissement, horloge_detecteur):
        detecteur = FauxDetecteur(n, refroidissement, horloge_detecteur)
        b.detecteurs.append(detecteur)
        return detecteur

    def creer_acquisition(source, cadence, file_trames):
        fil = FauxFil(source, cadence, file_trames)
        b.fils.append(fil)
        return fil

    def configurer_journal(file_journal):
        ecouteur = FauxEcouteur()
        b.ecouteurs.append(ecouteur)
        return ecouteur

    def creer_notificateurs(config, secrets):
        b.appels_notificateurs.append(config)
        return [notificateur]

    options: dict[str, Any] = {
        "dossier_donnees": tmp_path,
        "contexte": FauxContexte(),
        "cible_calcul": cible_reactive,
        "creer_source": lambda config, secrets: object(),
        "creer_acquisition": creer_acquisition,
        "creer_notificateurs": creer_notificateurs,
        "creer_detecteur": creer_detecteur,
        "creer_journal": lambda *args: journal,
        "configurer_journal": configurer_journal,
        "creer_service": lambda notificateurs, file_retours: ServiceAlertes(notificateurs, file_retours, pause_s=0),
        "horloge": horloge,
    }
    options.update(surcharges)
    b.contexte = options["contexte"]
    b.orchestrateur = Orchestrateur(
        configuration or Configuration(), options.pop("secrets", Secrets()), tmp_path / "config.toml", **options
    )
    BANCS.append(b)
    return b
