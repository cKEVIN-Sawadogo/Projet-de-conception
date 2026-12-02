SYSTÈME DE VIDÉOSURVEILLANCE
Projet de conception 6GEI311 Architecture des logiciels, UQAC, automne 2026
Christian Kevin Sawadogo, Jérémie Arno Soppewe Tchawou

État : squelette (v0.0.1). Les classes ont leurs noms et signatures ; leur
réalisation suit les issues GitHub (jalons v0.1.0, v0.2.0, v1.0.0).

PRÉREQUIS
- Windows 10 ou 11, 64 bits
- Python 3.13 (python.org), lanceur py inclus
- Pilote graphique Intel ou AMD avec OpenCL (sinon le moteur CPU est utilisé)

INSTALLATION
1. setup.bat          (ou setup.bat dev pour les outils de test)
2. Compléter .env avec les identifiants (caméra, SMTP, Twilio)
3. Adapter config.toml (adresse de la caméra, destinataires)

EXÉCUTION
.venv\Scripts\activate
python -m videosurveillance

TESTS
.venv\Scripts\activate
pytest -q
ruff check .

DOCUMENTATION
docs\  : plan de projet, spécification des exigences v1.2, détermination des
         composantes v1.1, diagrammes PlantUML
