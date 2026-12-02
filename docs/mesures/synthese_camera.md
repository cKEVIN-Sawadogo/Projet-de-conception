# Synthèse des mesures de la caméra du laboratoire

Issue #3. Mesures du 2 décembre 2026, de 10 h 15 à 11 h 00, sur le portable de Christian (Windows 11, Python 3.13.5),
relié au réseau Wi-Fi interne de la caméra, avec `python -m outils.mesures_dep`. Les rapports détaillés sont les
fichiers `camera_2026-12-02_*.md` du même dossier.

## Appareil

| Élément | Valeur |
|---|---|
| Modèle | Hikvision DS-2CD2035FWD-I (interface web et réponse ISAPI `deviceInfo`) |
| Micrologiciel | V5.5.3 build 171025 |
| Adresse | 192.168.1.64, sur un réseau Wi-Fi interne sans accès à Internet |
| Chemin de l'instantané | `/ISAPI/Streaming/channels/101/picture` (le chemin `/Streaming/channels/1/picture` répond 404) |
| Authentification | Digest retenue ; Basic aussi proposée, non utilisée (mot de passe en clair) |

## Image et temps de réponse (100 requêtes par essai, session HTTP réutilisée)

| Essai | Flux | Résolution | Taille moyenne | Médiane | 95e centile | Maximum | Décodage Pillow (médiane) |
|---|---|---|---|---|---|---|---|
| 10 h 15 | 102 | 2048 x 1536 | 167,5 Kio | 999 ms | 1 069 ms | 2 029 ms | 16,8 ms |
| 10 h 29 | 102 | 2048 x 1536 | 165,1 Kio | 998 ms | 1 058 ms | 1 597 ms | 18,0 ms |
| 10 h 31 | 101 | 2048 x 1536 | 171,9 Kio | 1 001 ms | 1 059 ms | 1 998 ms | 17,2 ms |

Les 300 requêtes ont toutes réussi. Le flux 102 renvoie la même image que le flux 101, et les paramètres
`videoResolutionWidth` et `videoResolutionHeight` sont refusés (HTTP 503) : l'instantané n'est pas redimensionnable
par l'adresse.

## Séquences enregistrées (dossier `sequences/`, non versionné)

| Séquence | Images | Durée | Cadence effective | Requête (médiane, 95e centile, max) | Échecs |
|---|---|---|---|---|---|
| `scene_vide_2026-12-02_10h49` | 300 | 303 s | 0,99 image/s | 1 004 ms, 1 108 ms, 2 096 ms | 0 |
| `passages_2026-12-02_10h55` | 300 | 302 s | 0,99 image/s | 1 006 ms, 1 101 ms, 2 034 ms | 0 |

## Décision (option A)

La résolution du flux principal n'est pas modifiée, car la caméra est partagée. Le système accepte l'image de
2048 x 1536 et la réduit lui-même : décodage réduit par `Image.draft` de Pillow, puis 320 x 240 pour le traitement.
Le temps de réponse d'environ 1 s limite la cadence à 1 image par seconde. La spécification passe en v1.3 :
EF-02 (cadence de 0,6 à 1 image par seconde), ENF-P2 (médiane d'au plus 1 100 ms), DEP2 et le réseau double du
poste (Wi-Fi de la caméra et réseau avec Internet pour les alertes).

## Conséquences pour les autres issues

- #2 Configuration : borne de cadence de 0,6 à 1 (EF-02).
- #4 Acquisition : chemin ISAPI, `HTTPDigestAuth`, session réutilisée, décodage réduit ; délai de lecture de 5 s
  suffisant (maximum mesuré d'environ 2 s).
- #14 Intégration : poste relié aux deux réseaux pour la démonstration avec alertes.
- #15 Validation : les deux séquences servent de premier jeu d'essai (scène vide et passages).
