# Analyse météo (Capteurs2Excel)

Transforme des fichiers bruts de capteurs (`.txt` / `.csv` / `.xlsx`) en un classeur Excel : README, RECAP, graphiques et valeurs.

Formats lus : EasyLog (SN1 à SN4, y compris ré-enregistré par Excel en classeur ou en texte tabulé), trames CO2, Campbell (TOA5), Yocto, CSV ou classeur avec colonne de date. Plusieurs fichiers peuvent être additionnés.

Pour un tableau quelconque, la ligne d'intitulés et les unités sont recherchées dans les 30 premières lignes : unités entre parenthèses ou crochets dans l'intitulé (`Temp (°C)`), en fin d'intitulé (`HR %`, `CO2 ppm`), sur une ligne à part au-dessus ou au-dessous des intitulés, ou collées aux valeurs (`13,5°C`). Elles sont reportées dans les en-têtes de DATA, dans RECAP, dans le README et sur les axes des graphiques.

## Utilisation (Windows)

1. Télécharger `Capteurs2Excel.exe` dans la page [Releases](../../releases/latest) (aucune installation, Python non requis).
2. Ajouter les fichiers, régler les options, cliquer sur **Générer le fichier Excel** ; l'emplacement du fichier est choisi à ce moment-là.

## Contenu du classeur

| Onglet | Contenu |
|---|---|
| README | traitements appliqués et dictionnaire des colonnes de chaque onglet (origine, unité, pas, formule) |
| RECAP | statistiques globales, écarts aux consignes, tableaux journaliers (moyenne / min / max), jour/nuit, analyse d'une plage horaire, plages détectées, tableau par périodes |
| Graph | graphiques PNG (mesures brutes + lissage LOESS, échelles communes par famille) |
| Graph_Excel / GRAPH_DATA | mêmes graphiques en objets Excel natifs modifiables, et leurs données |
| DATA | mesures des fichiers sources, sans correction de valeur (moyennées ou calées si une trame horaire commune est demandée) |

## Principales options

- **Période** : dates de début et de fin (`JJ/MM/AAAA [HH:MM]` ou `AAAA-MM-JJ [HH:MM]`), ou période commune à toutes les voies.
- **Trame horaire commune** quand les capteurs n'enregistrent pas aux mêmes instants :
  - *moyenne par intervalle* (minutes, heures ou jours) : chaque ligne est la moyenne des mesures de l'intervalle, datée du début de l'intervalle ;
  - *calage sur la trame d'une voie de référence* : chaque mesure des autres voies est reportée à la date la plus proche de la référence (valeur inchangée, écart d'un demi-pas au plus), ou interpolée linéairement.
- **Traitements et consignes de l'expérimentation** : chaque capteur est rattaché à un traitement (ex. `SN3` = TSL, `SN4` = NCT) et chaque traitement a ses consignes par famille de mesure (température, humidité…) : valeur de jour, valeur de nuit, transitions nuit → jour et jour → nuit, pic journalier (palier de durée choisie, transitions de montée et de descente), dates de validité facultatives. Une consigne peut aussi viser une seule voie, ou tous les capteurs (traitement vide). La consigne est tracée en pointillés sur les graphiques, ajoutée en colonne dans DATA, et RECAP donne l'écart mesure − consigne par traitement et par phase (nuit, jour, montée, pic, descente, transitions).
- LOESS (span, itérations), mesures brutes, échelles communes ou fixes, graphiques par famille ou par voie.
- Plage horaire manuelle ou **détection automatique** (profil journalier médian découpé en paliers ; la plage la plus contrastée est retenue).
- **Périodes** sur toute la plage de mesure : détection automatique des phases de plusieurs jours (toutes les voies ou une voie), puis tableau modifiable (noms, dates de début et de fin).
- Colonnes optionnelles du tableau journalier : **VPD** (Tetens) et **degrés-jours** (jour + somme cumulée, température de base modifiable dans Excel).
- Suppression de points en début ou fin de voie, fusion des voies identiques, tableau jour / nuit.

## Depuis les sources

```
pip install -r requirements.txt
python app.py                                  # interface
python -m capteurs2excel fichier.txt -o sortie.xlsx --auto-window   # ligne de commande
python -m capteurs2excel sn3.xlsx sn4.xlsx -o sortie.xlsx --align "SN3 T"   # cale SN4 sur la trame de SN3
python -m capteurs2excel sn3.xlsx sn4.xlsx -o sortie.xlsx --average 30min   # moyenne par demi-heure
build_exe.bat                                  # construit Capteurs2Excel.exe (PyInstaller)
```
