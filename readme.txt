SYSTÈME DE VIDÉOSURVEILLANCE, version 1.0.0
Projet de conception 6GEI311 Architecture des logiciels, UQAC, automne 2026
Christian Kevin Sawadogo, Jérémie Arno Soppewe Tchawou

Le logiciel lit à 1 image par seconde l'instantané JPEG d'une caméra IP (ou une
séquence d'images enregistrées), compare chaque image à un modèle de la scène
sur le GPU (OpenCL, avec repli sur le CPU aux résultats identiques) et, quand un
mouvement est confirmé sur N images, envoie une alerte par courriel avec
l'image annotée, et par SMS si l'option est activée. Python 3.13, sans OpenCV.


PRÉREQUIS
- Windows 10 ou 11, 64 bits
- Python 3.13 (python.org), avec le lanceur py
- Pilote graphique avec OpenCL (Intel Iris Xe testé) ; sans OpenCL, le moteur
  CPU est utilisé automatiquement
- Pour la caméra du laboratoire : le poste branché sur le Wi-Fi interne de la
  caméra ; pour les courriels : un second accès à Internet


INSTALLATION (moins de 15 minutes)
1. setup.bat
   (setup.bat dev installe aussi pytest et ruff pour les tests)
   setup.bat crée .venv, installe requirements.txt, copie config.exemple.toml
   en config.toml et .env.example en .env.
2. Compléter .env (ce fichier n'est jamais versionné) :
   CAMERA_UTILISATEUR, CAMERA_MOT_DE_PASSE   identifiants de la caméra
   SMTP_UTILISATEUR                          adresse Gmail qui envoie les alertes
   SMTP_MOT_DE_PASSE                         mot de passe d'application Gmail
                                             (16 lettres, créé dans le compte
                                             Google après la validation en deux
                                             étapes ; pas le mot de passe habituel)
   TWILIO_SID, TWILIO_JETON, TWILIO_NUMERO   facultatif, pour les SMS
3. Régler la configuration, dans config.toml ou par l'écran Configuration :
   adresse de la caméra, destinataires des courriels et des SMS, zones exclues.


EXÉCUTION
.venv\Scripts\activate
python -m videosurveillance

Écran de contrôle :
- Démarrer / Arrêter : lance ou arrête la surveillance.
- Configuration : caméra, détection et alertes ; les changements s'appliquent
  sans redémarrage, sauf un changement de source (au prochain Démarrer).
- Tester l'alerte : envoie un courriel (et un SMS) d'essai.
Le fichier .env n'est lu qu'au lancement : relancer l'application après l'avoir
modifié.

Sans caméra : dans Configuration, source « Séquence enregistrée » et un dossier
d'images JPEG numérotées (000001.jpg, 000002.jpg...), lues en boucle.


DONNÉES PRODUITES
evenements.sqlite3          journal des événements et statut de chaque envoi
alertes\                    image annotée de chaque alerte (purge après 7 jours)
logs\videosurveillance.log  journal technique (1 Mo, 5 sauvegardes)


TESTS
.venv\Scripts\activate
pytest -q
ruff check .
Les tests marqués gpu demandent un périphérique OpenCL ; l'intégration continue
(GitHub Actions, Windows) les exclut : pytest -q -m "not gpu".

Outils de mesure (dossier outils\, résultats dans docs\mesures\) :
python -m outils.banc_performance       durées du calcul, GPU et CPU (ENF-P1)
python -m outils.valider_detection DOSSIER...   rappel, précision et fausses
                                        alarmes sur des séquences étiquetées
python -m outils.endurance [--duree s]  essai d'endurance, mémoire (ENF-F3)
python -m outils.convertir_cdnet ZIP sequences   vidéos CDnet 2014 en séquences
                                        étiquetées (changedetection.net)
python -m outils.generer_sequence_test FOND SORTIE   séquence de test au
                                        résultat attendu connu
python -m outils.mesures_dep sonde | latence -n 100
                                        mesures de la caméra (ENF-P2)


LIMITES CONNUES
- Un compte d'essai Twilio refuse les SMS au texte personnalisé (erreur 572006) :
  le courriel reste le canal principal ; le SMS demande un compte payant.
- Le modèle à une gaussienne par pixel réagit au feuillage agité et aux ombres
  mouvantes : exclure ces zones dans l'écran Configuration.


DOCUMENTATION (dossier docs\)
Plan de projet, Spécification des exigences, Détermination des composantes,
Architecture et conception (PDF, inclut les résultats), diagrammes PlantUML
(docs\diagrammes), mesures et validations (docs\mesures), rapport de tests.
