# Guide de construction REMS : il ne reste que le travail physique

La conception, le code, les fichiers de fabrication et la console sol sont faits. Ce guide suit l'ordre réel de construction : commander, acheter, imprimer, monter, flasher, tester. À chaque étape, il indique le fichier à utiliser.

**À savoir avant de dépenser de l'argent.** Aucune carte REMS n'a encore été fabriquée ni testée. C'est une révision A de prototype. Les vérifications faites sur ordinateur (DRC, calculs, simulation complète du firmware, contrôle d'interférences du boîtier) passent toutes. Une seule relecture reste recommandée avant de commander : celle du routage par une personne expérimentée (section 1.5). Tout tourne en basse tension : 12 V, 0,25 A au maximum en usage normal.

Le projet ne contient aucun moteur, aucun ergol, aucun allumeur et aucun système sous pression. Les capteurs se testent avec la main, de l'eau tiède, un séchoir à cheveux, une seringue (100 kPa au plus) et deux potentiomètres.

## 0. Budget et délais (ordre de grandeur)

| Poste | Où | Estimation |
|---|---|---|
| 5 circuits imprimés 4 couches, dont 1 ou 2 assemblés | JLCPCB | le devis JLCPCB donne le prix exact. La plus grosse ligne est le forfait « extended » (environ 3 USD par référence) : la variante économique de la section 1.7 le fait passer de 60 à 37 références |
| Kit de banc (capteurs, fiches, alimentation, écran, visserie) | `hardware/bom/bench_kit.md` | environ 143 USD, plus 50 USD d'options |
| Sonde ST-LINK (seulement si le flash par USB échoue) | ST, DigiKey, Mouser | voir section 5 |
| Filament PETG | | moins de 150 g |

## 1. Commander la carte chez JLCPCB

### 1.1 Vérifier le stock le jour de la commande

Le stock bouge tous les jours. Lance ceci depuis le dossier du projet, avec le nombre de cartes à faire assembler :

```
python3 hardware/bom/jlcpcb.py --check 2
```

La dernière ligne doit afficher `RESULT: all lines in stock`. Une ligne marquée `SHORT` veut dire que la pièce manque ; voir la section 1.6.

### 1.2 Fichiers à envoyer

| Étape JLCPCB | Fichier |
|---|---|
| Gerber (circuit nu) | `hardware/fab/REMS-DAQ-01-fab-rev-A.zip` |
| BOM (assemblage) | `hardware/bom/REMS-DAQ-01_JLCPCB_BOM.csv` |
| CPL (placement) | `hardware/fab/assembly/REMS-DAQ-01_JLCPCB_CPL.csv` |
| Contrôle visuel (polarités, broche 1) | `hardware/fab/assembly/REMS-DAQ-01-assembly-top.pdf` |

### 1.3 Options du circuit imprimé

| Option | Valeur |
|---|---|
| Layers | 4 |
| Dimensions | 100 x 76 mm (détecté depuis le zip) |
| PCB Qty | 5 |
| PCB Thickness | 1.6 mm |
| Surface Finish | ENIG conseillé (surface plate pour U5 et U4 au pas de 0,5 mm). HASL sans plomb coûte moins cher et passe en général à ce pas, avec un peu plus de risque de pont de soudure |
| Couleur du masque, sérigraphie | vert, blanc |
| Outer / inner copper | 1 oz / 0.5 oz (valeurs par défaut) |
| Via Covering | Tented |
| Impedance control | non (l'USB pleine vitesse n'en a pas besoin) |
| Remove order number | au choix : JLCPCB imprime sinon un numéro sur la sérigraphie |

Les règles de dessin (piste de 0,15 mm minimum, perçage de 0,3 mm) sont dans les capacités standard 4 couches de JLCPCB.

### 1.4 Options d'assemblage

* PCB Assembly : activé, face **Top**, quantité **2**.
* Type : prends **Economic** si JLCPCB le propose pour cette carte, sinon **Standard**.
* **Confirm Parts Placement : Yes.** Un technicien JLCPCB vérifie alors les orientations avant la production.
* Envoie la BOM et le CPL de la section 1.2. Toutes les lignes doivent trouver une pièce. Le commentaire entre parenthèses (par exemple `STM32G474RET6 (STM32G474RBT6)`) indique un remplaçant choisi pour le stock ; la raison est donnée dans `hardware/bom/jlcpcb.py`.
* Les connecteurs traversants (J1, J3, J5, J6, J8 à J13) sont dans les fichiers. JLCPCB les monte contre un supplément ; tu peux aussi les décocher et les souder à la main, c'est la soudure la plus facile de la carte.

**Contrôle obligatoire dans l'aperçu de placement.** KiCad et JLCPCB ne comptent pas toujours la rotation de la même façon. Compare chaque pièce avec le PDF d'assemblage, surtout la broche 1 de U1 à U11 et des boîtiers SOT-23 (Q1 à Q3, D21 à D24, D40), et la polarité de D2, D3, D4, C1 et des LED D5 à D9. D1 est bidirectionnelle : son sens n'a pas d'importance. Une pièce tournée de 90 ou 180 degrés se corrige dans l'aperçu.

### 1.5 Relecture recommandée avant de payer

Le routage a été fait par un routeur automatique. Il respecte toutes les règles de dessin, mais il ne sait pas quelles pistes sont sensibles. Si quelqu'un d'expérimenté peut regarder 15 minutes le fichier `hardware/kicad/REMS-DAQ-01.kicad_pcb` dans KiCad, demande à cette personne de vérifier trois zones : les entrées analogiques et thermocouples, les lignes SPI1 sur la couche In2, et la boucle du convertisseur à découpage autour de U1 et L1. Sans relecture, le risque est financier (une révision B), pas un risque de sécurité.

### 1.6 Si une pièce manque

* **U2 (AP7361C-33E-13)** : 5 pièces en stock le 2026-12-09, **0 le 2026-12-10**. S'il manque toujours, retire U2 de l'assemblage (décoche sa ligne dans la BOM JLCPCB, le reste de la carte est monté normalement). Achète le même composant chez DigiKey ou Mouser et soude ce composant à la main : c'est un boîtier SOT-223, gros et facile.
* Pour toute autre pièce : relance `jlcpcb.py --check`, puis cherche le même MPN dans l'outil de choix de pièces de JLCPCB. Ne remplace jamais une pièce par une autre de brochage différent sans relire le schéma.

### 1.7 Variante économique (recommandée si le devis est trop cher)

Trois fichiers remplacent la BOM et le CPL de la section 1.2. Aucune valeur du schéma ne change.

| Étape JLCPCB | Fichier |
|---|---|
| BOM (assemblage) | `hardware/bom/REMS-DAQ-01_JLCPCB_BOM_eco.csv` |
| CPL (placement) | `hardware/bom/REMS-DAQ-01_JLCPCB_CPL_eco.csv` |
| Pièces à souder à la main | `hardware/bom/REMS-DAQ-01_hand_solder_eco.csv` |

Ce qui change :

* **16 références remplacées par une pièce « basic » JLCPCB** de même valeur, même boîtier, même tolérance et même puissance ou tension (13 résistances, le condensateur 100 nF X7R, le 100 pF C0G, la LED rouge). Les pièces basic n'ont pas de forfait. Le détail et la raison de chaque remplacement sont dans `hardware/bom/jlcpcb.py` (`BASIC_EQUIV`).
* **12 pièces à souder à la main**, retirées de l'assemblage : les 10 connecteurs traversants (J1, J3, J5, J6, J8 à J13, les soudures les plus faciles de la carte), U2 (en rupture, boîtier SOT-223) et J7, le connecteur Qwiic optionnel (aucune fonction du firmware n'en dépend ; JLCPCB impose d'en acheter 43). Commande-les chez LCSC, DigiKey ou Mouser avec les codes du fichier ; pour 1 carte, les connecteurs coûtent environ 7 USD.
* **Assemble 1 carte au lieu de 2** si le budget est serré : les 4 autres circuits restent nus, tu pourras en assembler une plus tard.

Estimation avec les prix JLCPCB du 2026-12-10, pièces assemblées plus forfait extended à 3 USD, sans le circuit nu, le montage ni le port :

| Commande | 2 cartes assemblées | 1 carte assemblée |
|---|---|---|
| BOM complète (section 1.2) | environ 328 USD | environ 282 USD |
| Variante économique | environ 226 USD | environ 183 USD |

Le reste du coût d'une carte vient surtout des circuits intégrés (MCU, ADC, convertisseurs thermocouple) : il ne baisse plus sans changer le schéma.

## 2. Acheter le reste

La liste complète, avec les références, les prix vus et la raison de chaque pièce, est dans `hardware/bom/bench_kit.md`. Le minimum pour faire tourner la carte :

| Article | Quantité | Sert à |
|---|---|---|
| Alimentation 12 V 1 A, idéalement de laboratoire avec limite de courant | 1 | J1 |
| Fiche Phoenix 1757019 (alimentation) | 1 | J1 |
| Câble USB-C de données | 1 | J4, flash et console |
| Thermocouples type K | 2 | J8, J9, avec 2 fiches 1840366 |
| Capteur de pression 0 à 100 kPa (MPX5100GP), tube silicone, seringue 20 ml, raccord Luer | 1 de chaque | une entrée AIN |
| Potentiomètres 10 kOhm linéaires et boutons | 2 | entrées AIN simulées |
| Fiches Phoenix 1840379 (3 points) | 5 | J5 et J10 à J13 |
| Écran 2,0 pouces 240 x 320 ST7789V SPI (Waveshare 2inch LCD Module) et nappe 8 fils femelle femelle | 1 | J6 |
| Inserts M3 x 5,7 à chaud, entretoises M3 x 25 mâle femelle, vis M3 x 8 tête bombée | 4 de chaque | boîtier |
| Tige acrylique de 3 mm coupée à 26,2 mm (ou guides de lumière de 3 mm) | 5 | LED D5 à D9 |
| Vis M2 x 4 autotaraudeuses | 4 | écran sur le couvercle |
| Pieds caoutchouc de 10 x 3 mm, colliers de 2,5 mm | 4, 8 | boîtier |

Le brochage du capteur MPX5100GP n'a pas été vérifié ici : relis la fiche NXP avant de câbler. Sur la carte, chaque entrée AIN a dans l'ordre EXC (alimentation 5 V du capteur), SIG et GND.

## 3. Imprimer le boîtier

Les fichiers STL sont dans `mechanical/out/stl`, déjà orientés pour l'impression.

* Matière : PETG. Buse de 0,4 mm, couches de 0,2 mm, 4 périmètres, remplissage gyroïde à 30 %.
* Températures : buse 230 à 245 °C, plateau 70 à 85 °C, ventilation 30 à 50 %.
* Aucun support n'est nécessaire.
* Pièces du boîtier : `base`, `lid`, `front_panel`, `rear_panel`, `ack_plunger`.
* Pièces de banc : `pressure_bracket`, `tc_clamp_base`, `tc_clamp_cap`, `pot_box`, `pot_box_lid`. Option rail DIN : `din_clip`.

Avant d'imprimer les panneaux et le couvercle, mesure tes fiches et ton écran. Le dessin suppose certaines dimensions de fiches et un module d'écran précis (`mechanical/README.md`, dernière section). Si ton écran diffère, seul le couvercle change.

## 4. Monter

1. **Soudure des traversants**, si JLCPCB ne les a pas montés : J1, J3, J5, J6, J8 à J13. Fer vers 350 °C, flux, une broche d'abord, puis vérifie que le connecteur est bien à plat avant de souder les autres.
2. **Inspection** à la loupe : pas de pont de soudure sur U5 (le microcontrôleur, pas de 0,5 mm), ni sur U4 et J4.
3. **Boîtier** (ordre détaillé dans `mechanical/README.md`) :
   * enfonce les 4 inserts dans la base avec le fer vers 250 °C et laisse refroidir ;
   * colle les pieds ;
   * pose la carte, puis visse les 4 entretoises M3 x 25 à travers la carte dans les inserts ;
   * glisse les panneaux avant et arrière dans leurs rainures ;
   * sur le couvercle, monte les 5 guides de lumière, le poussoir ACK et l'écran ;
   * branche la nappe sur J6, pose le couvercle, puis serre les 4 vis M3 x 8.

## 5. Premier allumage puis flash du firmware

### 5.1 Contrôles hors tension

Mesure à l'ohmmètre chaque point de test par rapport à TP6 (GND), dans les deux sens : TP1, TP2, TP3, TP4 et TP5. Aucun ne doit être sous 100 Ohm. Note les valeurs.

### 5.2 Mise sous tension limitée

Règle l'alimentation à 12,0 V et la limite de courant à 100 mA, sortie coupée. Branche J1 (broche 1 au plus), puis allume.

* Courant attendu : environ 10 à 20 mA tant que le microcontrôleur est vierge (estimation : la LED PWR et le régulateur, excitation coupée). Si le courant dépasse 60 mA, coupe tout de suite et cherche un pont de soudure ou une pièce chaude.
* La LED PWR (D5, verte) s'allume.

| Point | Attendu |
|---|---|
| TP1 | tension d'entrée moins 0,1 V au plus |
| TP2 | 5,00 V (4,75 à 5,24 V) |
| TP3 | 3,30 V (3,234 à 3,366 V) |
| TP4 | moins de 0,1 V (l'excitation des capteurs est coupée au démarrage) |
| TP5 | égal à TP2 à 10 mV près |

Si tout est bon, monte la limite à 0,25 A.

### 5.3 Flasher

Tout est expliqué dans `firmware/release/README.md`. En bref :

* **Par USB, sans sonde** : maintiens BOOT (SW2), appuie puis relâche RESET (SW1), relâche BOOT. Ensuite, dans STM32CubeProgrammer, en mode USB, programme `firmware/release/rems_fw_revA.hex`.
* **Si la carte n'apparaît pas en USB** : passe une fois par une sonde ST-LINK sur J2. La STLINK-V3SET est livrée avec le bon câble 10 points. Coche ensuite l'option nSWBOOT0 pour que le bouton BOOT marche à l'avenir.

Après un RESET, la LED RUN (D6) clignote à 1 Hz.

## 6. Brancher la console sol

1. Branche la carte au PC en USB.
2. Lance `python3 dashboard/bridge/bridge.py` depuis le dossier du projet (Python 3 seul, aucune installation), puis ouvre `http://127.0.0.1:8765/` dans Chrome ou Edge.
3. Clique sur **WEB SERIAL** et choisis le port de la carte. La télémétrie arrive à 100 Hz.

Sous Linux ou macOS, `python3 dashboard/bridge/bridge.py --serial /dev/ttyACM0` lit directement le port série et enregistre la session.

## 7. Tests au banc, sources sûres uniquement

Une source à la fois, en suivant `docs/test_plan.md`, qui donne les critères de réussite de chaque test :

* **Thermocouples** : la main (environ 30 °C), de l'eau glacée (0 °C), de l'eau tiède, un séchoir à cheveux. Vérifie la polarité : en type K, le fil rouge est souvent le négatif (convention ANSI).
* **Pression** : la seringue reliée au capteur, 100 kPa au plus.
* **Potentiomètres** : ils balaient les entrées AIN de 0 à 5 V.
* **Alarmes** : débranche un thermocouple ; la console doit afficher le défaut « circuit ouvert ». Appuie sur ACK pour acquitter.

Pour chaque test réussi, note la date et les valeurs. Ces mesures transformeront les exigences « à tester sur matériel » (16 sur 72) en exigences vérifiées.

## 8. En cas de problème

| Symptôme | Piste |
|---|---|
| Le courant monte en limite à la mise sous tension | pont de soudure ou pièce mal orientée : inspecte U1, L1, D1, C1 et le connecteur J1 (polarité) |
| TP2 à 0 V | convertisseur U1 : soudure de U1 et L1, broche EN |
| TP3 à 0 V mais TP2 correct | U2 absent ou tourné |
| Pas de DFU en USB | bit d'option nSWBOOT0 : passer par la sonde (section 5.3) |
| Le firmware démarre mais la LED RUN clignote à 4 Hz | mode SAFE : lis la trame HEALTH dans la console, qui indique le défaut |
| Une voie thermocouple reste en défaut | fiche mal serrée ou fils inversés |

## 9. Ce qui n'est pas encore vérifié

* Le comportement réel de la carte : rien n'a été fabriqué.
* Le flash USB sur un composant neuf : cela dépend d'un bit d'option d'usine que les sources ST ne donnent pas de façon concordante.
* La capacité réelle des condensateurs de 22 µF sous 5 V (impact faible, il y a de la marge).
* Les cotes des fiches et de l'écran supposées par le boîtier.

La liste complète des points ouverts est dans `docs/report/09_open_issues.md`.
