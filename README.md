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
| RECAP | synthèse chambre T/RH jour/nuit, TOTAL BY DAY et VPD, tableaux journaliers, analyse d'une plage horaire, plages détectées, tableau par périodes |
| Graph | graphiques PNG (mesures brutes + lissage LOESS, échelles communes par famille) |
| Graph_Excel / GRAPH_DATA | mêmes graphiques en objets Excel natifs modifiables, et leurs données |
| DATA | mesures des fichiers sources, sans correction de valeur (moyennées ou calées si une trame horaire commune est demandée) |

## Principales options

- **Période** : dates de début et de fin (`JJ/MM/AAAA [HH:MM]` ou `AAAA-MM-JJ [HH:MM]`), ou période commune à toutes les voies.
- **Trame horaire commune** quand les capteurs n'enregistrent pas aux mêmes instants :
  - *moyenne par intervalle* (minutes, heures ou jours) : chaque ligne est la moyenne des mesures de l'intervalle, datée du début de l'intervalle ;
  - *calage sur la trame d'une voie de référence* : chaque mesure des autres voies est reportée à la date la plus proche de la référence (valeur inchangée, écart d'un demi-pas au plus), ou interpolée linéairement.
- **Traitements et consignes de l'expérimentation** : chaque capteur est rattaché à un traitement (ex. `SN3` = TSL, `SN4` = NCT) et chaque traitement a ses consignes par famille de mesure (température, humidité…) : valeur de jour, valeur de nuit, transitions nuit → jour et jour → nuit, pic journalier (palier de durée choisie, transitions de montée et de descente), dates de validité facultatives. Une consigne peut aussi viser une seule voie, ou tous les capteurs (traitement vide). La consigne est tracée en pointillés sur les graphiques, ajoutée en colonne dans DATA et présentée en début de RECAP.
- LOESS (span, itérations), mesures brutes, échelles communes ou fixes, graphiques par famille ou par voie.
- Plage horaire manuelle ou **détection automatique** (profil journalier médian découpé en paliers ; la plage la plus contrastée est retenue).
- **Périodes** sur toute la plage de mesure : détection automatique des phases de plusieurs jours (toutes les voies ou une voie), puis tableau modifiable (noms, dates de début et de fin).
- Colonnes optionnelles du tableau journalier : **VPD** (Tetens) et **degrés-jours** (jour + somme cumulée, température de base modifiable dans Excel).
- Suppression de points en début ou fin de voie, fusion des voies identiques, tableau jour / nuit.

RECAP présente en tête les consignes programmées par traitement, chambre, voie et période, y compris les pics et transitions. Les valeurs sont des consignes configurées, pas des moyennes mesurées ; en cas de règles chevauchantes, la priorité dépend de la voie et du traitement. Si le tableau jour/nuit est activé, suivent une synthèse par chambre et un **TOTAL BY DAY** inspirés d'ENORA : pour chaque température et humidité, moyenne de jour, moyenne de nuit, minimum et maximum. Le VPD figure également si l'option correspondante est activée. Les couleurs identifient les chambres. Le jour commence à l'heure indiquée et se termine juste avant l'heure de fin ; la nuit est le reste de la date civile. Les tableaux « Statistiques globales » et « Consignes et écarts » ne sont pas inclus dans le RECAP.

Pour le protocole Vitropic configuré, les deux chambres sont en acclimatation jusqu'au 15/09/2026 inclus : jour 27 °C et 91 % RH, nuit 21 °C et 95 % RH, transitions d'une heure. À partir du 16/09, SN3 (TSL) suit jour 30 °C / 78 % RH, pic 39 °C / 40 % RH de 10 h 30 à 13 h 30 avec montée de 9 h 30 à 10 h 30 et descente de 13 h 30 à 14 h 30, puis nuit 21 °C / 95 % RH. SN4 (NCT) suit jour 26 °C / 91 % RH, pic 32 °C / 66 % RH aux mêmes horaires et nuit 19 °C / 95 % RH. Pour les deux traitements, la transition du jour vers la nuit commence à 17 h et dure une heure ; la transition nuit vers jour est de 6 h à 7 h.

Dans **Graphiques**, l'option « Moyenne graphes et TOTAL BY DAY » permet par exemple de choisir 30 minutes : les mesures tracées dans Graph et GRAPH_DATA sont moyennées sur des intervalles calés sur minuit et datés de leur début. Les moyennes jour/nuit du TOTAL BY DAY et les courbes de consigne des graphiques sont calculées sur ces mêmes intervalles ; les minimums et maximums restent ceux des mesures avant cette moyenne. Le VPD est calculé à chaque paire de mesures puis moyenné de la même façon. Les intervalles vides sont exclus, les intervalles partiels ont le même poids que les autres, et un intervalle est affecté au jour ou à la nuit selon son heure de début. DATA conserve son propre pas et les consignes à chaque date. Les graphiques Excel reprennent les bornes et les espacements de graduation des graphiques PNG lorsque ces espacements sont réguliers. La courbe mesurée est mise en avant ; LOESS et consignes sont plus discrets. Dans GRAPH_DATA, chaque graphique a une colonne d'horodatage commune : LOESS et consignes sont interpolés aux horodatages des mesures, sans cellule vide.

## Depuis les sources

```
pip install -r requirements.txt
python app.py                                  # interface
python -m capteurs2excel fichier.txt -o sortie.xlsx --auto-window   # ligne de commande
python -m capteurs2excel sn3.xlsx sn4.xlsx -o sortie.xlsx --align "SN3 T"   # cale SN4 sur la trame de SN3
python -m capteurs2excel sn3.xlsx sn4.xlsx -o sortie.xlsx --average 30min   # moyenne par demi-heure
build_exe.bat                                  # construit Capteurs2Excel.exe (PyInstaller)
```
