# Système de vidéosurveillance

[![CI](https://github.com/cKEVIN-Sawadogo/Projet-de-conception/actions/workflows/ci.yml/badge.svg)](https://github.com/cKEVIN-Sawadogo/Projet-de-conception/actions/workflows/ci.yml)

Projet de conception du cours **6GEI311 Architecture des logiciels** (UQAC, automne 2026).

Le système acquiert les images d'une caméra réseau, détecte les événements qui s'y produisent, les consigne dans un journal et envoie des alertes par courriel et par SMS. Le projet suit toute la démarche d'architecture : spécification des exigences, détermination des composantes, diagrammes, puis réalisation en Python.

## Équipe

| Membre | Part du travail |
| --- | --- |
| Christian Kevin Sawadogo | Composantes Détection d'événements et Journal |
| Jérémie Arno Soppewe Tchawou | *(à compléter par Jérémie)* |

Les documents de conception (plan de projet, spécification des exigences, détermination des composantes) ont été produits ensemble.

## État

En cours de réalisation. Les fonctions arrivent par demandes de fusion, suivies dans les issues GitHub et regroupées en jalons : v0.1.0, v0.2.0, puis v1.0.0 pour la remise du 16 décembre 2026.

## Prérequis

- Windows 10 ou 11, 64 bits
- Python 3.13 ([python.org](https://www.python.org)), lanceur `py` inclus
- Pilote graphique Intel ou AMD avec OpenCL (sinon, le calcul se fait sur le processeur)

## Installation

```bat
setup.bat          :: dépendances d'exécution
setup.bat dev      :: ajoute les outils de test (pytest, ruff)
```

`setup.bat` crée aussi `.env` et `config.toml` à partir de leurs modèles. Ensuite :

1. Inscrire dans `.env` les identifiants (caméra, SMTP, Twilio). Ce fichier n'est jamais versionné.
2. Adapter `config.toml` (adresse de la caméra, détection, destinataires des alertes).

## Exécution

```bat
.venv\Scripts\activate
python -m videosurveillance
```

## Tests

```bat
.venv\Scripts\activate
pytest -q
ruff check .
```

L'intégration continue lance l'analyse statique (ruff) et les tests (pytest) sous Windows à chaque demande de fusion. Les tests qui exigent un périphérique OpenCL sont marqués `gpu` et sautés en intégration continue.

## Documentation

| Document | Contenu |
| --- | --- |
| [`docs/`](docs) | Plan de projet, spécification des exigences, détermination des composantes |
| [`docs/diagrammes/`](docs/diagrammes) | Diagrammes de contexte, de composants et de déploiement, écrits en PlantUML |
| [`docs/mesures/`](docs/mesures) | Mesures de la caméra du laboratoire |

## Organisation du code

| Module | Rôle |
| --- | --- |
| `acquisition.py` | Lecture des images de la caméra réseau (HTTP) ou de fichiers |
| `detection.py` | Détection d'événements dans les images |
| `journal.py` | Journal des événements |
| `alertes.py`, `messages.py` | Envoi des alertes par courriel et par SMS |
| `orchestrateur.py` | Coordination des composantes, seul point d'entrée de l'interface |
| `configuration.py` | Lecture de `config.toml` et de `.env` |
| `calcul/` | Analyse des images dans un processus séparé, sur OpenCL ou sur le processeur |
| `interface/` | Interface graphique Tkinter : écrans de contrôle et de configuration |
