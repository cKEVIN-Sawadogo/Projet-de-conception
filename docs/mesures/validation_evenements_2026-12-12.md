# Validation de la détection : vérification des événements

Issue #15. Séquences du 2 décembre 2026 (caméra du laboratoire, 1 image par seconde, images réduites à 640 x 480) :
`scene_vide_2026-12-02_10h49` et `passages_2026-12-02_10h55`, 300 images chacune, soit 10 minutes au total.
Heure incrustée exclue (zone 0, 0, 270, 40). Moteur CPU, identique au moteur GPU (EF-19).

## Ce que montrent les séquences

- La séquence « scène vide » n'est pas vide : le chemin extérieur porte un flux continu de passants, souvent
  plusieurs à la fois. Elle ne peut pas servir de scène statique pour ENF-F2.
- Dans « passages », aucune personne ne marche devant la caméra : les seules intrusions proches sont une main
  devant l'objectif (images 19 à 21, 25 à 27 et 55 à 58). Le reste est la même scène extérieure.
- Les passants du chemin occupent environ 100 à 500 pixels à 640 x 480 : l'hypothèse HYP2 (25 pixels par mètre)
  n'est pas satisfaite pour cette scène, et l'aire minimale par défaut de 500 pixels les manque presque tous.

## Méthode

Étiqueter chaque passant sur 600 images n'était pas réaliste ; chaque événement confirmé (N images consécutives
avec au moins une zone, refroidissement ignoré) a donc été vérifié visuellement, pour quatre réglages candidats.
Verdicts : personne, main ou véhicule en mouvement (vrais) ; ciel (nuages près du bord de l'objectif), bord
(bord du bâtiment après le masquage de l'objectif, sans doute le réajustement d'exposition de la caméra) et
immobile (voiture qui se gare, puis « fantôme » d'une personne restée immobile) (faux). Les alertes réellement
envoyées sont comptées avec le refroidissement par défaut de 60 s. Liste complète : `evenements_verifies_2026-12-12.csv`.

## Résultats (10 minutes d'images)

| k | Seuil min | Aire min | N | Événements | Vrais | Faux | Précision | Alertes fausses (refroidissement 60 s) | Causes des faux |
|---|---|---|---|---|---|---|---|---|---|
| 2,5 | 15 | 500 | 2 | 3 | 2 | 1 | 67 % | 0 sur 2 | bord 1 |
| 2,5 | 15 | 250 | 2 | 31 | 19 | 12 | 61 % | 1 sur 7 (6 par heure) | ciel 10, bord 2 |
| 2,5 | 15 | 150 | 2 | 109 | 44 | 65 | 40 % | 3 sur 8 (18 par heure) | immobile 46, ciel 16, bord 3 |
| 3,0 | 15 | 250 | 2 | 21 | 19 | 2 | 90 % | 0 sur 6 (0 par heure) | bord 2 |

## Lecture

- Avec k = 3,0 et une aire de 250 pixels, les nuages ne déclenchent plus rien et les 19 vrais événements du
  réglage k = 2,5 restent détectés : 90 % de précision et aucune alerte fausse en 10 minutes.
- Le réglage par défaut (k = 2,5, 500 pixels) ne produit presque aucune fausse alarme, mais il ne voit presque
  aucun passant de cette scène, trop petits.
- À 150 pixels, les objets qui s'arrêtent dominent : un objet immobilisé n'est absorbé qu'au taux α ÷ 10.
- Mains : seule celle des images 55 à 58 donne un événement. Celle des images 19 à 21 ne reste qu'une image
  (moins de N = 2) ; celle des images 25 à 27 couvre 68 % de l'image, la garde des 40 % réinitialise le modèle
  sans alerte, comme l'exige EF-08.

## Limites

- 10 minutes ne suffisent pas pour estimer une fréquence de fausses alarmes par heure avec précision ;
  ENF-F2 (au plus 1 par heure) demande un enregistrement plus long d'une scène calme.
- Le rappel par passage (ENF-F1) n'est pas mesurable sans passages connus : une séquence contrôlée (passages
  comptés et horodatés) est prévue au laboratoire.
