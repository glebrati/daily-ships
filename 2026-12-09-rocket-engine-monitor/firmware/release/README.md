# Firmware précompilé REMS-DAQ-01 rev A

Image prête à flasher. Pas besoin d'installer de compilateur.

| Fichier | Usage |
|---|---|
| `rems_fw_revA.hex` | À charger avec STM32CubeProgrammer (USB ou ST-LINK). C'est le fichier à utiliser par défaut. |
| `rems_fw_revA.bin` | Image brute, à écrire à l'adresse 0x08000000 (dfu-util, OpenOCD). |
| `rems_fw_revA.elf` | Avec les symboles, pour déboguer avec une sonde. |
| `SHA256SUMS` | Empreintes pour vérifier que les fichiers sont intacts. |

Compilé depuis `firmware/bsp/stm32g474` avec arm-none-eabi-gcc 13.2.1. Il utilise 39 252 octets de flash sur 131 072 (30 %) et 18 312 octets de RAM statique sur 131 072. L'image est liée pour 128 Ko de flash : elle tourne sur le STM32G474RBT6 que JLCPCB monte, et aussi sur le STM32G474RET6. Le firmware n'écrit jamais dans la flash interne. Deux compilations le même jour donnent un binaire identique au bit près. Seule la date de compilation, intégrée à la trame INFO, change d'un jour à l'autre.

**Statut honnête : cette image n'a jamais tourné sur une vraie carte.** Le même code passe les 15 exécutables de test sur PC, dont la simulation complète de la carte. Les points du portage matériel encore non vérifiés sont listés dans `firmware/bsp/stm32g474/README.md`, sections 9 et 11.

## Vérifier les fichiers

Linux ou macOS : `cd firmware/release && sha256sum -c SHA256SUMS`

Windows (PowerShell) : `Get-FileHash rems_fw_revA.hex`, puis compare avec la ligne correspondante de `SHA256SUMS`.

## Méthode 1 : par USB, sans sonde (à essayer en premier)

Il te faut un câble USB-C de données et STM32CubeProgrammer (gratuit sur st.com, Windows, macOS et Linux).

1. Branche la carte au PC par J4 (USB-C). L'USB suffit à l'alimenter pour le flashage.
2. Maintiens SW2 (BOOT), appuie puis relâche SW1 (RESET), puis relâche SW2.
3. Dans STM32CubeProgrammer, choisis **USB** dans la liste en haut à droite, clique sur le bouton de rafraîchissement, puis sur **Connect**. Le port s'appelle « USB1 » ou similaire.
4. Ouvre `rems_fw_revA.hex` (onglet Erasing & Programming), coche **Verify programming**, puis clique sur **Start Programming**.
5. Appuie sur SW1 (RESET). La LED RUN (D6) clignote à 1 Hz : le firmware tourne. Un clignotement à 4 Hz signale le mode SAFE ; regarde alors la trame HEALTH dans la console.

En ligne de commande, l'équivalent est `dfu-util -a 0 -s 0x08000000:leave -D rems_fw_revA.bin`.

**Si la carte n'apparaît pas en USB :** sur STM32G4, la broche BOOT0 n'est prise en compte que si le bit d'option nSWBOOT0 vaut 1. Les sources ST consultées ne s'accordent pas sur sa valeur en sortie d'usine (BSP README, section 9). Dans ce cas, passe par la méthode 2 une seule fois. Ensuite, dans STM32CubeProgrammer, onglet **OB** (Option Bytes), section User Configuration, coche **nSWBOOT0** et clique sur **Apply**. Le bouton BOOT fonctionnera alors pour les mises à jour suivantes.

## Méthode 2 : par sonde ST-LINK (marche à tous les coups)

Il te faut une sonde ST-LINK et un câble qui se branche sur J2 (connecteur 2x5 au pas de 1,27 mm, avec détrompeur).

* Le plus simple : **STLINK-V3SET**. ST le livre avec un câble 10 points « MIPI10 » qui entre dans le détrompeur de J2.
* La STLINK-V3MINIE n'est livrée qu'avec un câble 14 points. Ce câble n'entre pas dans J2 : il faut en plus un câble 14 vers 10 points (ligne 17 du kit de banc).

1. Alimente la carte, soit par J1 (12 V limité à 100 mA pour le premier essai), soit par l'USB.
2. Branche la sonde sur J2 en respectant le détrompeur.
3. Dans STM32CubeProgrammer, choisis **ST-LINK**, mode **Normal**, reset **Hardware reset**, puis clique sur **Connect**. La fenêtre doit afficher le composant STM32G47x/G48x.
4. Programme `rems_fw_revA.hex` avec **Verify programming**, puis fais un reset.

En ligne de commande : `STM32_Programmer_CLI -c port=SWD -w rems_fw_revA.hex -v -rst`

## Recompiler (facultatif)

`cd firmware/bsp/stm32g474 && make deps && make DEPS=deps`, puis copier `build/rems_fw.*` ici et régénérer `SHA256SUMS`.
