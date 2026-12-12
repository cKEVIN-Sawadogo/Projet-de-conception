"""Composant Orchestrateur (document des composantes, 2.4).

Contrôleur GRASP, seul élément appelé par l'Interface graphique. cycle() est le
rappel planifié par root.after : il lit les files sans bloquer (ENF-P4) et
n'envoie au Calcul qu'une TrameImage à la fois.

Les composants sont reçus par des fabriques, les vraies classes par défaut : les
tests passent des doublures, sans caméra, sans GPU et sans réseau (ENF-M1).
"""

from __future__ import annotations

import logging
import multiprocessing
import queue
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from videosurveillance.acquisition import FilAcquisition, SourceImagesFichiers, SourceImagesHTTP
from videosurveillance.alertes import NotificateurCourriel, NotificateurSMS, ServiceAlertes
from videosurveillance.calcul.processus import boucle_calcul
from videosurveillance.configuration import (
    Configuration,
    ErreurChamp,
    Secrets,
    depuis_dict,
    enregistrer_configuration,
    valider,
)
from videosurveillance.detection import DetecteurEvenements
from videosurveillance.journal import JournalEvenements, configurer_journal_technique
from videosurveillance.messages import (
    IDENTIFIANT_TEST,
    AccuseArret,
    CommandeArret,
    EtatAcquisition,
    Evenement,
    MiseAJourConfig,
    ResultatDetection,
    ResultatEnvoi,
    TrameImage,
)

if TYPE_CHECKING:
    from videosurveillance.acquisition import SourceImages
    from videosurveillance.alertes import Notificateur
    from videosurveillance.journal import LigneJournal
    from videosurveillance.messages import EtatCamera, Zone

journal = logging.getLogger(__name__)

PERIODE_CYCLE_S = 0.1
"""Période de rappel de cycle() par l'interface (valeur de conception proposée)."""
DELAI_RESULTAT_S = 2.0
"""Délai après lequel une trame sans résultat est considérée comme perdue (valeur de conception proposée)."""
DELAI_ARRET_S = 5.0
"""Délai laissé au processus CALCUL pour accuser l'arrêt avant terminate() (valeur de conception proposée)."""
PERIODE_PURGE_S = 3600.0
LIGNES_JOURNAL = 50
ENVOIS_RECENTS = 10
TRAMES_CHEZ_CALCUL_MAX = 2
"""Trames envoyées sans résultat reçu : la trame en attente plus au plus une trame perdue (ENF-F3)."""
PERTES_AVANT_MESSAGE = 3
CHANGEMENTS_CAMERA = 20
"""Changements d'état de la caméra gardés en mémoire pour le journal de l'écran de contrôle."""


@dataclass(frozen=True)
class ChangementCamera:
    """Passage de la caméra à un nouvel état, affiché dans le journal de l'écran (pas dans la base)."""

    horodatage: datetime
    etat: EtatCamera


@dataclass(frozen=True)
class EtatSysteme:
    """Ce que l'écran de contrôle affiche ; ne contient aucun secret (ENF-S1)."""

    etat_camera: EtatCamera | None = None
    derniere_trame: TrameImage | None = None
    zones: tuple[Zone, ...] = ()
    moteur: str = ""
    journal: tuple[LigneJournal, ...] = field(default=())
    message: str = ""
    active: bool = False
    envois: tuple[ResultatEnvoi, ...] = ()
    configuration: Configuration | None = None
    changements_camera: tuple[ChangementCamera, ...] = ()
    arret_en_cours: bool = False


def creer_source(configuration: Configuration, secrets: Secrets) -> SourceImages:
    """Caméra HTTP ou relecture d'une séquence enregistrée, selon le champ source."""
    if configuration.source == "http":
        return SourceImagesHTTP(configuration.adresse_camera, secrets)
    return SourceImagesFichiers(Path(configuration.dossier_sequence))


def creer_notificateurs(configuration: Configuration, secrets: Secrets) -> list[Notificateur]:
    """Le courriel toujours, puis le SMS s'il est activé (le courriel part en premier)."""
    notificateurs: list[Notificateur] = [
        NotificateurCourriel(
            configuration.destinataires_courriel,
            configuration.nom_camera,
            secrets,
            configuration.serveur_smtp,
            configuration.port_smtp,
        )
    ]
    if configuration.sms_actif:
        notificateurs.append(NotificateurSMS(configuration.destinataires_sms, configuration.nom_camera, secrets))
    return notificateurs


class Orchestrateur:
    def __init__(
        self,
        configuration: Configuration,
        secrets: Secrets,
        chemin_configuration: Path,
        *,
        dossier_donnees: Path = Path("."),
        contexte: Any = None,
        cible_calcul: Callable[..., None] = boucle_calcul,
        creer_source: Callable[[Configuration, Secrets], Any] = creer_source,
        creer_acquisition: Callable[..., Any] = FilAcquisition,
        creer_notificateurs: Callable[[Configuration, Secrets], list[Any]] = creer_notificateurs,
        creer_detecteur: Callable[..., Any] = DetecteurEvenements,
        creer_journal: Callable[..., Any] = JournalEvenements,
        configurer_journal: Callable[[Any], Any] = configurer_journal_technique,
        creer_service: Callable[[list[Any], queue.Queue], Any] = ServiceAlertes,
        horloge: Callable[[], float] = time.monotonic,
        maintenant: Callable[[], datetime] = datetime.now,
    ) -> None:
        self.configuration = configuration
        self._secrets = secrets
        self.chemin_configuration = Path(chemin_configuration)
        self.dossier_donnees = Path(dossier_donnees)
        self._contexte = contexte if contexte is not None else multiprocessing.get_context("spawn")
        self._cible_calcul = cible_calcul
        self._creer_source = creer_source
        self._creer_acquisition = creer_acquisition
        self._creer_notificateurs = creer_notificateurs
        self._creer_detecteur = creer_detecteur
        self._creer_journal = creer_journal
        self._configurer_journal = configurer_journal
        self._creer_service = creer_service
        self._horloge = horloge
        self._maintenant = maintenant

        self._active = False
        self._message = ""
        self._etat_camera: EtatCamera | None = None
        self._dernier_etat_camera: EtatCamera | None = None
        self._changements_camera: deque[ChangementCamera] = deque(maxlen=CHANGEMENTS_CAMERA)
        self._derniere_trame: TrameImage | None = None
        self._zones: tuple[Zone, ...] = ()
        self._moteur = ""

        # Gardés pour toute la vie de l'Orchestrateur (fiche 2.4).
        self._file_journal: Any = None
        self._ecouteur: Any = None
        self._evenements: Any = None
        self._service_alertes: Any = None
        self._file_retours: queue.Queue = queue.Queue()
        self._envois: deque[ResultatEnvoi] = deque(maxlen=ENVOIS_RECENTS)
        self._lignes: tuple[LigneJournal, ...] = ()
        self._derniere_purge = 0.0
        self._provisoire = 0

        # Propres à une période de surveillance, recréés à chaque démarrage.
        self._detecteur: Any = None
        self._fil: Any = None
        self._processus: Any = None
        self._file_trames: queue.Queue | None = None
        self._file_calcul: Any = None
        self._file_resultats: Any = None
        self._trame_prete: TrameImage | None = None
        self._trame_en_attente: TrameImage | None = None
        self._envoi_trame = 0.0
        self._chez_calcul = 0
        self._pertes_consecutives = 0
        self._arret_en_cours = False
        self._echeance_arret = 0.0

    @property
    def arret_en_cours(self) -> bool:
        """Vrai entre arreter() et la fin du processus CALCUL ; demarrer() est alors refusé."""
        return self._arret_en_cours

    def demarrer(self) -> None:
        """Lance le processus CALCUL et le fil d'acquisition ; revient sans attendre leur démarrage."""
        if self._active:
            return
        if self._arret_en_cours:
            self._message = "Arrêt en cours, réessayez dans un instant."
            return
        self._message = ""
        configuration = self.configuration
        processus = fil = None
        try:
            if self._ecouteur is None:
                file_journal = self._contexte.Queue()
                self._ecouteur = self._configurer_journal(file_journal)
                self._file_journal = file_journal
            if self._evenements is None:
                self._evenements = self._creer_journal(
                    self.dossier_donnees / "evenements.sqlite3",
                    self.dossier_donnees / "alertes",
                    configuration.conservation_jours,
                )
            self._service()
            detecteur = self._creer_detecteur(configuration.n_images, configuration.refroidissement_s, self._horloge)
            source = self._creer_source(configuration, self._secrets)
            file_trames: queue.Queue = queue.Queue(maxsize=2)
            file_calcul = self._contexte.Queue()
            file_resultats = self._contexte.Queue()
            processus = self._contexte.Process(
                target=self._cible_calcul,
                args=(file_calcul, file_resultats, self._file_journal, configuration),
                name="calcul",
                daemon=True,
            )
            processus.start()
            fil = self._creer_acquisition(source, configuration.detection.cadence, file_trames)
            fil.start()
        except Exception as erreur:
            journal.exception("Démarrage de la surveillance impossible")
            self._message = f"Démarrage impossible : {type(erreur).__name__} ({erreur})"
            if fil is not None:
                fil.arret.set()
            if processus is not None and processus.is_alive():
                processus.terminate()
            return
        self._detecteur, self._fil, self._processus = detecteur, fil, processus
        self._file_trames, self._file_calcul, self._file_resultats = file_trames, file_calcul, file_resultats
        self._trame_prete = self._trame_en_attente = None
        self._etat_camera = None
        self._zones = ()
        self._active = True
        journal.info("Surveillance démarrée")
        self._purger()
        self._rafraichir_journal()

    def arreter(self) -> None:
        """Demande l'arrêt sans l'attendre ; cycle() le termine (au plus DELAI_ARRET_S, puis terminate)."""
        if not self._active:
            return
        self._fil.arret.set()
        self._file_calcul.put(CommandeArret())
        self._active = False
        self._arret_en_cours = True
        self._echeance_arret = self._horloge() + DELAI_ARRET_S
        journal.info("Arrêt de la surveillance demandé")

    def appliquer_configuration(self, configuration: dict[str, Any]) -> list[ErreurChamp]:
        """Valide les valeurs saisies ; liste vide = acceptées, enregistrées et appliquées."""
        erreurs = valider(configuration)
        if erreurs:
            return erreurs
        nouvelle = depuis_dict(configuration)
        try:
            enregistrer_configuration(nouvelle, self.chemin_configuration)
        except OSError as erreur:
            journal.error("Enregistrement de la configuration impossible : %s", type(erreur).__name__)
            return [ErreurChamp("fichier", f"Impossible d'enregistrer la configuration ({type(erreur).__name__}).")]
        ancienne, self.configuration = self.configuration, nouvelle
        self._message = "Configuration enregistrée."
        if self._service_alertes is not None:
            # Remplacement de la référence : le fil d'alertes lit la liste avant chaque envoi.
            self._service_alertes.notificateurs = self._creer_notificateurs(nouvelle, self._secrets)
        if self._evenements is not None:
            self._evenements.conservation_jours = nouvelle.conservation_jours
        if self._active:
            self._file_calcul.put(MiseAJourConfig(nouvelle))
            self._detecteur.appliquer_parametres(nouvelle.n_images, nouvelle.refroidissement_s)
            self._fil.cadence = nouvelle.detection.cadence
            source = (nouvelle.source, nouvelle.adresse_camera, nouvelle.dossier_sequence)
            if source != (ancienne.source, ancienne.adresse_camera, ancienne.dossier_sequence):
                self._message = "Configuration enregistrée ; la nouvelle source s'appliquera au prochain démarrage."
        journal.info("Configuration enregistrée et appliquée")
        return []

    def tester_alerte(self) -> None:
        """Dépose une demande de test ; le résultat arrive par cycle() dans etat().envois (EF-17)."""
        self._service().tester()

    def fermer(self) -> None:
        """Fin de l'application : arrête tout ce qui tourne encore ; seule opération qui peut attendre un peu."""
        if self._active:
            self.arreter()
        processus = self._processus
        if processus is not None:
            processus.join(1)
            if processus.is_alive():
                journal.warning("Le processus de calcul ne s'est pas arrêté à la fermeture : terminate()")
                processus.terminate()
                processus.join(1)
            self._fin_periode()
        if self._service_alertes is not None:
            self._service_alertes.arreter()
            self._service_alertes.join(1)
            self._service_alertes = None
        arreter_ecouteur = getattr(self._ecouteur, "stop", None)
        if arreter_ecouteur is not None:
            arreter_ecouteur()
        self._ecouteur = None

    def cycle(self) -> None:
        """Traite les messages présents dans les files, sans attendre ; ne lève jamais."""
        for etape in (
            self._lire_trames,
            self._lire_resultats,
            self._verifier_perte,
            self._envoyer_trame,
            self._lire_retours,
            self._purger_si_besoin,
            self._suivre_arret,
            self._surveiller_processus,
        ):
            try:
                etape()
            except Exception as erreur:
                journal.exception("Erreur pendant le cycle de l'orchestrateur")
                self._message = f"Erreur : {type(erreur).__name__} ({erreur})"

    def _lire_trames(self) -> None:
        if self._file_trames is None:
            return
        while True:
            try:
                message = self._file_trames.get_nowait()
            except queue.Empty:
                return
            if isinstance(message, EtatAcquisition):
                self._etat_camera = message.etat
                if message.etat != self._dernier_etat_camera:
                    self._dernier_etat_camera = message.etat
                    self._changements_camera.append(ChangementCamera(self._maintenant(), message.etat))
                    self._message = ""  # le dernier événement l'emporte : la barre montre l'état de la caméra
            elif isinstance(message, TrameImage):
                self._derniere_trame = message
                self._trame_prete = message

    def _lire_resultats(self) -> None:
        if self._file_resultats is None:
            return
        while True:
            try:
                message = self._file_resultats.get_nowait()
            except queue.Empty:
                return
            if isinstance(message, AccuseArret):
                journal.info("Arrêt du processus de calcul accusé")
            elif isinstance(message, ResultatDetection) and self._active:
                self._chez_calcul = max(0, self._chez_calcul - 1)
                trame = self._trame_en_attente
                if trame is None or message.numero != trame.numero:
                    journal.debug("Résultat de l'image %d ignoré : elle n'est plus attendue", message.numero)
                    continue
                self._trame_en_attente = None
                self._pertes_consecutives = 0
                self._traiter_resultat(message, trame)

    def _traiter_resultat(self, resultat: ResultatDetection, trame: TrameImage) -> None:
        """Déroulement du CU4 pour le résultat de la trame en attente (fiche 2.4)."""
        self._zones = resultat.zones
        self._moteur = resultat.moteur
        if resultat.modele_reinitialise:  # CU4, 2a : déjà journalisé par le Calcul
            self._detecteur.reinitialiser()
            return
        decision = self._detecteur.soumettre(resultat)
        if not decision.confirme:
            return
        if not decision.envoyer:  # CU4, 5a
            journal.info(
                "Événement confirmé pendant le refroidissement (image %d, %d zones) : aucun envoi",
                trame.numero,
                len(resultat.zones),
            )
            return
        try:
            identifiant, chemin = self._evenements.enregistrer(trame.image, resultat.zones, trame.horodatage)
        except Exception:
            # Le Journal ne devrait pas lever (fiche 2.10) ; l'alerte part quand même, sans image.
            self._provisoire -= 1
            identifiant, chemin = self._provisoire, None
            journal.exception("Enregistrement de l'événement impossible ; alerte %d envoyée sans image", identifiant)
        self._service().soumettre(Evenement(identifiant, trame.horodatage, resultat.zones, chemin))
        journal.info("Événement %d confirmé (image %d) : alerte soumise", identifiant, trame.numero)
        self._rafraichir_journal()

    def _lire_retours(self) -> None:
        while True:
            try:
                resultat = self._file_retours.get_nowait()
            except queue.Empty:
                return
            self._envois.append(resultat)
            if not resultat.succes:
                self._message = f"Échec de l'envoi par {resultat.canal} : {resultat.raison}"
            elif resultat.identifiant_evenement == IDENTIFIANT_TEST:
                self._message = f"Test d'alerte par {resultat.canal} : envoyé."
            if resultat.identifiant_evenement >= 1:
                self._evenements.enregistrer_envoi(resultat)
                self._rafraichir_journal()

    def _purger_si_besoin(self) -> None:
        if self._evenements is not None and self._horloge() - self._derniere_purge >= PERIODE_PURGE_S:
            self._purger()

    def _purger(self) -> None:
        self._derniere_purge = self._horloge()
        try:
            retires = self._evenements.purger(datetime.now())
        except Exception as erreur:
            journal.exception("Purge du journal impossible")
            self._message = f"Purge du journal impossible : {type(erreur).__name__} ({erreur})"
            return
        if retires:
            journal.info("Purge du journal : %d événements retirés", retires)
            self._rafraichir_journal()

    def _rafraichir_journal(self) -> None:
        """Relit les dernières lignes ; appelé seulement quand elles ont pu changer, jamais à chaque cycle."""
        try:
            self._lignes = tuple(self._evenements.derniers(LIGNES_JOURNAL))
        except Exception as erreur:
            journal.exception("Lecture du journal des événements impossible")
            self._message = f"Lecture du journal impossible : {type(erreur).__name__} ({erreur})"

    def _service(self) -> Any:
        """ServiceAlertes, créé au premier besoin et gardé jusqu'à fermer()."""
        if self._service_alertes is None:
            notificateurs = self._creer_notificateurs(self.configuration, self._secrets)
            self._service_alertes = self._creer_service(notificateurs, self._file_retours)
            self._service_alertes.start()
        return self._service_alertes

    def _verifier_perte(self) -> None:
        trame = self._trame_en_attente
        if trame is not None and self._horloge() - self._envoi_trame > DELAI_RESULTAT_S:
            journal.warning("Image %d perdue : aucun résultat après %.0f s", trame.numero, DELAI_RESULTAT_S)
            self._trame_en_attente = None
            self._pertes_consecutives += 1
            if self._pertes_consecutives >= PERTES_AVANT_MESSAGE:
                self._message = "Le calcul ne suit pas la cadence : des images sont perdues."

    def _envoyer_trame(self) -> None:
        """Après une perte, la trame suivante part, mais jamais plus de deux trames chez le Calcul."""
        if (
            self._active
            and self._trame_en_attente is None
            and self._trame_prete is not None
            and self._chez_calcul < TRAMES_CHEZ_CALCUL_MAX
        ):
            self._file_calcul.put(self._trame_prete)
            self._trame_en_attente, self._trame_prete = self._trame_prete, None
            self._envoi_trame = self._horloge()
            self._chez_calcul += 1

    def _suivre_arret(self) -> None:
        if not self._arret_en_cours:
            return
        processus = self._processus
        processus.join(0)
        if processus.is_alive():
            if self._horloge() < self._echeance_arret:
                return
            journal.warning("Le processus de calcul n'a pas accusé l'arrêt après %.0f s : terminate()", DELAI_ARRET_S)
            processus.terminate()
        self._fin_periode()
        journal.info("Surveillance arrêtée")

    def _surveiller_processus(self) -> None:
        if self._active and not self._processus.is_alive():
            journal.error("Le processus de calcul s'est arrêté de façon inattendue")
            self._message = "Le processus de calcul s'est arrêté ; surveillance arrêtée."
            self._fil.arret.set()
            self._active = False
            self._fin_periode()

    def _fin_periode(self) -> None:
        """Oublie le processus et ses files ; les prochaines seront neuves (fiche 2.4)."""
        self._arret_en_cours = False
        self._processus = None
        if hasattr(self._file_calcul, "cancel_join_thread"):
            # Une trame jamais lue par un processus tué bloquerait le fil d'alimentation de la file,
            # et la sortie de Python l'attendrait sans fin.
            self._file_calcul.cancel_join_thread()
            self._file_calcul.close()
        self._file_calcul = self._file_resultats = None
        self._chez_calcul = self._pertes_consecutives = 0
        self._trame_prete = self._trame_en_attente = None

    def etat(self) -> EtatSysteme:
        return EtatSysteme(
            etat_camera=self._etat_camera,
            derniere_trame=self._derniere_trame,
            zones=self._zones,
            moteur=self._moteur,
            journal=self._lignes,
            message=self._message,
            active=self._active,
            arret_en_cours=self._arret_en_cours,
            changements_camera=tuple(self._changements_camera),
            envois=tuple(self._envois),
            configuration=self.configuration,
        )


