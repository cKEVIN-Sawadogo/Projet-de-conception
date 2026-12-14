# Rapport de test du système de vidéosurveillance

Cours 6GEI311, Architecture des logiciels, UQAC, automne 2026. Issue #14, validation du système complet.
Version du 12 décembre 2026.

## 1. Objet

Ce rapport présente les essais qui vérifient le système complet et sa stabilité. Il couvre quatre exigences de la
spécification :

- ENF-F3 : fonctionnement sans interruption pendant au moins 8 h, avec une mémoire stable (hausse de moins de 10 %
  après la première heure) ;
- ENF-M1 : chaque module non graphique peut être testé sans caméra, sans processeur graphique (GPU) et sans réseau ;
- ENF-M2 : les tests automatisés couvrent au moins 70 % des lignes des modules non graphiques ;
- CC-11 : rapport de couverture produit par pytest-cov.

À la date du rapport, trois composants du coéquipier (Calcul, Détection et Journal) lèvent encore
`NotImplementedError`. Les essais ont donc été préparés pour deux versions du système, décrites à la section 2. La
version réelle s'activera sans modification des tests à la livraison de ces composants.

## 2. Méthode

### 2.1 Environnement

Les essais tournent sous Windows 11 avec Python 3.13, dans l'environnement virtuel du projet. Les outils sont pytest
9.2.0, pytest-cov 7.1.0, psutil 7.2.2 et ruff 0.17.6, aux versions épinglées dans `requirements-dev.txt`.
L'intégration continue (GitHub Actions, `windows-latest`) lance `ruff check .` puis `pytest -q -m "not gpu"` à chaque
envoi.

### 2.2 Source d'images et notificateurs

Aucun essai n'utilise la caméra, le GPU ni le réseau, ce qui satisfait ENF-M1. La caméra est remplacée par
`SourceImagesFichiers`, qui relit en boucle une séquence synthétique générée par le test : un fond gris fixe de
640 x 480 pixels et un carré clair de 80 x 80 pixels qui se déplace de 60 pixels par image. Chaque image contient donc
un mouvement. Les notificateurs de courriel et de SMS sont remplacés par un notificateur factice qui enregistre les
envois sans rien transmettre.

### 2.3 Deux versions du système

Les tests d'intégration (`tests/test_integration.py`) assemblent le vrai Orchestrateur, la vraie Acquisition, le vrai
service d'alertes et la vraie Configuration. Les processus sont lancés en mode spawn, comme dans l'application.

| Version | Calcul, Détection et Journal | État au 12 décembre 2026 |
|---|---|---|
| Doublures | doublures des tests unitaires (`tests/doublures.py`) | exécutée |
| Réelle | composants du coéquipier, moteur de calcul sur processeur central (CPU) | sautée automatiquement tant que ces composants lèvent `NotImplementedError` |

Chaque test borne son attente à 20 s et vérifie qu'aucun processus enfant ne reste après la fermeture du système.
Les tests de la version réelle sont sautés tant qu'un de ces composants lève `NotImplementedError` ou n'a pas
encore la signature attendue.

## 3. Résultats des tests automatisés

### 3.1 Suite complète

La commande `pytest -q --cov=videosurveillance` donne 390 tests réussis et 8 tests sautés. Les 8 tests
sautés sont les 7 tests d'intégration de la version réelle et le test de bout en bout réel de l'Orchestrateur, tous en
attente des composants du coéquipier. L'analyse statique `ruff check .` ne signale aucune erreur.

### 3.2 Cas d'utilisation

| Cas | Test | Ce qui est vérifié | Doublures | Réelle |
|---|---|---|---|---|
| CU1 Configurer | `test_cu1_configuration_appliquee_sans_redemarrage` | une cadence de 1 image/s et 3 images de confirmation sont enregistrées dans le fichier et appliquées pendant la surveillance, sans redémarrage | réussi | en attente |
| CU1 Configurer | `test_cu1_valeur_refusee` | une cadence de 5 images/s est refusée avec le champ `camera.cadence`, la configuration courante est inchangée | réussi | en attente |
| CU2 Démarrer, arrêter | `test_cu2_demarrer_arreter_redemarrer` | images reçues, arrêt sans processus restant, redémarrage | réussi | en attente |
| CU3 Superviser | `test_cu3_ecran_de_controle` | l'écran de contrôle affiche l'image et « Caméra : en ligne », chaque rafraîchissement dure moins de 0,5 s (ENF-P4) | réussi | en attente |
| CU4 Alerter | `test_cu4_mouvement_donne_une_alerte` | le mouvement produit une alerte avec zones et image jointe, et une entrée de journal | réussi | en attente |
| CU5 Tester l'alerte | `test_cu5_test_d_alerte` | le test d'alerte donne un envoi réussi | réussi | en attente |
| CU5 Tester l'alerte | `test_cu5_echec_signale` | un notificateur en panne donne un envoi en échec avec sa raison | réussi | en attente |

L'écran de configuration (CU1, saisie et erreurs champ par champ) est en plus couvert par
`tests/test_ecran_configuration.py`, dont un test passe par le vrai Orchestrateur.

### 3.3 Couverture

La couverture totale des lignes du paquet `videosurveillance` est de 97 % (1 605 instructions, 51 non exécutées).
ENF-M2 ne porte que sur les modules non graphiques : en retirant l'interface (`videosurveillance/interface`, 451
instructions) et le point d'entrée (`__main__.py`, 35 instructions), il reste 1 119 instructions, dont 39 non
exécutées, soit 96,5 %. Le seuil de 70 % d'ENF-M2 est donc dépassé.

| Module | Instructions | Non exécutées | Couverture |
|---|---|---|---|
| `acquisition.py` | 185 | 6 | 97 % |
| `alertes.py` | 227 | 0 | 100 % |
| `configuration.py` | 211 | 3 | 99 % |
| `messages.py` | 56 | 0 | 100 % |
| `orchestrateur.py` | 355 | 9 | 97 % |
| `calcul/` (5 modules) | 41 | 11 | 73 % |
| `detection.py` | 14 | 2 | 86 % |
| `journal.py` | 29 | 8 | 72 % |
| `interface/` (5 modules, graphique) | 451 | 8 | 98 % |
| `__main__.py` | 35 | 4 | 89 % |

Ce chiffre surestime la couverture finale. Le Calcul, la Détection et le Journal ne comptent aujourd'hui que 84
instructions de squelette, et leur code réel fera baisser le total. La mesure doit être reprise après leur livraison :
`À CONFIRMER (couverture des modules non graphiques avec le code du Calcul, de la Détection et du Journal)`.

## 4. Essai d'endurance

### 4.1 Protocole

Le script `outils/endurance.py` fait tourner le système sans fenêtre sur la séquence synthétique, en appelant le cycle
de l'Orchestrateur toutes les 100 ms comme le fait l'écran de contrôle. À intervalle fixe, il écrit une ligne dans un
fichier CSV :

- mémoire du processus principal et du processus CALCUL, mesurée par psutil comme l'ensemble de travail privé,
  c'est-à-dire la colonne Mémoire du Gestionnaire des tâches (1 Mo = 1 048 576 octets) ;
- nombre d'images reçues et d'alertes ;
- messages d'erreur journalisés, y compris les exceptions que le cycle de l'Orchestrateur attrape lui-même ;
- interruptions de la surveillance (arrêt que l'essai n'a pas demandé, par exemple un processus CALCUL qui meurt) ;
- changements d'état de la caméra et redémarrages du processus CALCUL.

La mémoire privée réservée n'a pas été retenue : avec numpy, elle atteint environ 390 Mo par processus et
diluerait une fuite réelle dans le seuil de 10 %. En version doublures, le faux Journal et le faux Détecteur ne
gardent ni images ni résultats, pour que la mémoire des doublures ne passe pas pour une fuite du système.

Le critère suit ENF-F3. La première heure est exclue, car le processus CALCUL y charge ses bibliothèques : sa mémoire
passe de 0,2 Mo à 31,8 Mo entre les deux premiers relevés de l'essai préliminaire. La mémoire de référence est la
médiane des premiers 10 % des relevés qui suivent cette heure, et la mémoire finale est la médiane des derniers 10 %.
L'essai est jugé stable si la hausse est inférieure à 10 % et s'il n'y a eu ni interruption, ni erreur journalisée, ni
redémarrage. Un essai de moins d'une heure reçoit le verdict « indéterminé ».

### 4.2 Essai préliminaire, version doublures

Un essai de 600 s avec un relevé toutes les 10 s a été fait le 12 décembre 2026
(`docs/mesures/endurance-2026-12-12-223000.csv` et son résumé `.md`). Le système a reçu 1 177 images et produit
10 alertes, sans interruption, sans erreur journalisée et sans redémarrage du processus CALCUL. Après le premier
relevé, la mémoire totale des deux processus est restée entre 62,8 Mo et 68,1 Mo, sans tendance à la hausse : la
médiane de la fin (63,4 Mo) est inférieure à celle du début (65,7 Mo).

Cet essai ne valide pas ENF-F3, faute de durée : il montre seulement que le script fonctionne et qu'aucune hausse
rapide n'apparaît dans l'Orchestrateur, l'Acquisition et le service d'alertes.

### 4.3 Essai de 8 h

L'essai de 8 h reste à faire. Il se lance depuis la racine du projet :

```
python -m outils.endurance --doublures
```

Sans `--doublures`, la même commande teste les vrais composants dès qu'ils sont livrés ; avant, elle s'arrête avec le
code 2 et un message. Un essai interrompu par Ctrl+C conserve ses relevés et écrit quand même son résumé, marqué
« interrompu ». Le relevé final est alors omis, car sous Windows le Ctrl+C atteint aussi le processus CALCUL, dont la
mémoire serait comptée pour 0 Mo.

`À CONFIRMER (résultat de l'essai de 8 h en version doublures : hausse en pourcentage et nombre d'interruptions)`

`À CONFIRMER (résultat de l'essai de 8 h avec les vrais composants, qui seul valide ENF-F3)`

## 5. Limites

Les essais décrits ici ne valident pas encore le système complet. La version réelle des tests d'intégration, la
couverture finale et l'essai de 8 h dépendent tous de la livraison du Calcul, de la Détection et du Journal. Les envois
réels de courriel et de SMS (CU5 avec identifiants valides et invalides) sont vérifiés à part, par essai manuel, comme
le prévoit la spécification.

Les essais tournent sur une séquence synthétique et non sur la caméra du laboratoire. Ils ne mesurent donc ni les
pannes de réseau réelles ni la charge d'images réelles. Les tests unitaires de l'Acquisition couvrent la caméra hors
ligne et l'image figée avec un serveur HTTP local.
