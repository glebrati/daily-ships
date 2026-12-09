# REMS : Rocket Engine Monitoring System

Démonstrateur d'électronique et d'instrumentation de niveau universitaire : une
unité d'acquisition et de surveillance de banc d'essai, conçue comme un vrai
projet. Elle comprend une carte KiCad 4 couches prête à fabriquer, un
firmware STM32G474, un simulateur logiciel, une console sol de type GSE, un
boîtier imprimable et un rapport d'ingénierie.

![Console sol sur l'enregistrement de démonstration](dashboard/screenshots/02_warning.png)

## Ce que le système fait, et ce qu'il ne fait pas

REMS **mesure, surveille, enregistre et signale**. Il ne commande rien : pas
d'allumage, pas de vanne, pas d'ergol, pas de mise en pression. Toutes les
entrées de test sont électriques, en basse tension, ou simulées :

* potentiomètres sur les entrées analogiques ;
* simulateur de thermocouple ;
* capteur de pression de 100 kPa au plus, actionné à la seringue dans un
  volume fermé.

La règle de sécurité est rappelée mot pour mot dans
`docs/safety_and_test_policy.md`.

**Aucune carte n'a été fabriquée ni testée sur matériel.** Les résultats
ci dessous viennent de calculs, de vérifications automatiques des fichiers de
conception et de simulation. Le rapport de test sépare clairement ces trois
sources de ce qui reste à mesurer.

## Chiffres clés

| Élément | Valeur |
|---|---|
| Voies | 2 thermocouples (MAX31856), 2 soudures froides, 4 entrées ratiométriques (ADS1220 24 bits), tension, courant et puissance d'alimentation (INA226), rails 5 V et excitation, température MCU : 14 voies à 100 Hz |
| Carte | 100 x 76 mm, 4 couches, 184 composants, 1493 segments, 293 vias |
| DRC KiCad 7 | 0 erreur, 0 connexion manquante, 28 avertissements de sérigraphie justifiés |
| Cohérence schéma et carte | 525 broches comparées, 0 écart |
| Coût BOM | 90,89 USD par carte pour 5 cartes (estimations signalées comme telles) |
| Firmware | C11, boucle 100 Hz non bloquante ; cible : 39 252 o de flash, 0 warning |
| Tests logiciels | 15 exécutables firmware (5317 vérifications), 138 tests console, 16 tests passerelle, essai de bout en bout console contre simulateur |
| Exigences | 72 : 22 vérifiées par analyse, 13 par inspection, 5 par simulation, 15 partiellement par simulation, 1 prévue en simulation, 16 en attente de matériel |

## Contenu

| Dossier | Livrable |
|---|---|
| `docs/architecture/` | Schémas d'architecture système, alimentation, firmware et flux de données |
| `hardware/kicad/` | Projet KiCad 7 : schéma hiérarchique, carte routée |
| `hardware/fab/` | Gerber, perçages, fichiers de placement (dont JLCPCB), plan d'assemblage, STEP de la carte, rendus, rapport DRC |
| `hardware/bom/` | BOM : référence fabricant, spécifications, prix estimés, liens fournisseurs, raison de chaque choix (CSV, XLSX, Markdown) |
| `hardware/gen/` | Générateur unique : `design.py` décrit la carte, tout le reste en est dérivé |
| `analysis/` | 90 vérifications de marges, constats F-01 à F-13, exigences et matrice de vérification |
| `firmware/` | Cœur portable, pilotes, application, BSP STM32G474, simulateur SIL, tests |
| `dashboard/` | Console sol dans le navigateur et passerelle Python (USB, UART, SIL, rejeu) |
| `mechanical/` | Boîtier paramétrique CadQuery, STEP et STL, 6 plans cotés, rendus, contrôle d'interférences |
| `docs/` | ICD, plan de test, montage et mise en service, rapport de test, rapport PDF |

Le rapport complet est `docs/REMS_Engineering_Report.pdf`.

## Lancer

```
# firmware : tests unitaires et simulation
make -C firmware test sil

# console sol contre le simulateur (Python 3, navigateur local)
python3 dashboard/bridge/bridge.py --sil firmware/build/rems_sil
# puis ouvrir http://127.0.0.1:8765

# console seule, sans rien installer
# ouvrir dashboard/rems_console_standalone.html, puis OPEN .REMS
# et choisir dashboard/recordings/demo_faults.rems

# vérifications de conception
python3 analysis/calc.py --check
python3 analysis/verification.py --check
python3 tools/check_pinmap.py
/usr/bin/python3 hardware/gen/fab.py      # Python de KiCad 7 : DRC, cohérence, fabrication
```

La liste complète des commandes et de leurs résultats est dans
`docs/test_validation_report.md`, section 11.

## Ce qui reste ouvert

La liste est détaillée dans `docs/report/09_open_issues.md`. Les points
principaux avant de commander des cartes :

* capacité C0 du quartz (marge de l'oscillateur) ;
* forme des pattes de SW4 ;
* puissance des résistances 1206 ;
* relecture humaine du routage automatique de la partie analogique.

Ensuite viennent la campagne de test matériel (`docs/test_plan.md`) et la
liste des modifications de la révision B.

## Méthode

Le projet a été mené par phases : exigences et architecture, schéma, carte,
BOM, firmware, console, mécanique, puis documentation et validation. À chaque
phase, les décisions sont expliquées, les problèmes trouvés sont corrigés à la
source, et ce qui n'a pas pu être vérifié est dit explicitement.
