# Validation sur des vidéos réelles de CDnet 2014 (14 décembre 2026)

## Données
Six vidéos de CDnet 2014 (changedetection.net), caméra fixe, extraites de `dataset2014.zip` par
`sequences/convertir_cdnet.py` :

| Vidéo | Scène | Images gardées | Taille |
|---|---|---|---|
| baseline/pedestrians | piétons sur un sentier | 180 (1 sur 5) | 360 x 240 |
| baseline/PETS2006 | hall de gare, personnes et bagage | 201 (1 sur 5) | 720 x 576 |
| shadow/backdoor | entrée de bâtiment au soleil | 341 (1 sur 5) | 320 x 240 |
| shadow/peopleInShade | personnes sous un feuillage, ombres mouvantes | 210 (1 sur 5) | 380 x 244 |
| lowFramerate/tramCrossroad_1fps | carrefour, voitures, trams, piétons, déjà à 1 image/s | 400 (toutes) | 640 x 350 |
| dynamicBackground/fall | route derrière un arbre agité par le vent | 400 (1 sur 5) | 720 x 480 |

Les 20 premières images de chaque séquence servent à l'apprentissage. Une image est étiquetée « avec passage » si au
moins 0,15 % de ses pixels sont en mouvement dans la vérité terrain de CDnet ; les images consécutives forment un
passage. Les vidéos filmées en continu sont accélérées (une image sur 5, jouée à 1 image par seconde) : les
fréquences de fausses alarmes par heure ne sont donc pas représentatives d'une heure réelle.

## Résultats avec la configuration remise (k = 2,5, seuil minimal 15, aire 500, N = 2, refroidissement 60 s)
Moteur CPU (masques identiques au GPU, EF-19). Une alerte est vraie si elle tombe dans un passage étiqueté ou
jusqu'à 2 images après ; une alerte fausse est classée selon que sa zone est dans la zone évaluée par CDnet
(ROI.bmp) ou en dehors.

| Séquence | Passages détectés | Alertes envoyées | vraies | fausses dans la zone évaluée | fausses hors zone évaluée |
|---|---|---|---|---|---|
| PETS2006 | 1 sur 1 | 3 | 3 | 0 | 0 |
| backdoor | 2 sur 2 | 6 | 3 | 3 | 0 |
| fall | 10 sur 10 | 7 | 2 | 5 | 0 |
| pedestrians | 2 sur 2 | 3 | 3 | 0 | 0 |
| peopleInShade | 5 sur 5 | 4 | 2 | 2 | 0 |
| tramCrossroad_1fps | 11 sur 11 | 7 | 4 | 0 | 3 |
| **Total** | **31 sur 31** | **30** | **17** | **10** | **3** |

Avec k = 3,0 et une aire de 250 (réglage favorisé par les séquences du laboratoire) : 31 passages sur 31,
30 alertes, 16 vraies, 13 fausses dans la zone évaluée, 1 hors zone ; pas de gain sur ces vidéos.

## Lecture
- **Détection (ENF-F1) :** tous les passages sont détectés (31 sur 31), dans les six scènes, y compris à
  l'ombre et en intérieur.
- **Fausses alertes hors zone évaluée (tramCrossroad) :** de vraies voitures et de vrais trams, hors de la partie
  annotée par CDnet ; ce ne sont pas des erreurs du détecteur.
- **Fausses alertes dans la zone évaluée :** feuillage agité par le vent (fall), ombres de feuillage mouvantes
  (peopleInShade), variations d'éclairage au sol en bas de l'image (backdoor). C'est la limite connue d'un modèle à
  une seule gaussienne par pixel devant un fond dynamique. Parade disponible dans le logiciel : exclure les zones
  agitées (feuillage, bord d'image) dans l'écran de configuration.
