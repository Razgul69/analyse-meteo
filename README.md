# Analyse météo (Capteurs2Excel)

Transforme des fichiers bruts de capteurs (`.txt` / `.csv`) en un classeur Excel : README, RECAP, graphiques et valeurs brutes.

Formats lus : EasyLog (SN1 à SN4), trames CO2, Campbell (TOA5), Yocto, CSV avec colonne de date. Plusieurs fichiers peuvent être additionnés.

## Utilisation (Windows)

1. Télécharger `Capteurs2Excel.exe` dans la page [Releases](../../releases/latest) (aucune installation, Python non requis).
2. Ajouter les fichiers, régler les options, cliquer sur **Générer le fichier Excel** ; l'emplacement du fichier est choisi à ce moment-là.

## Contenu du classeur

| Onglet | Contenu |
|---|---|
| README | dictionnaire des colonnes de chaque onglet (origine, unité, pas, formule) |
| RECAP | statistiques globales, tableaux journaliers (moyenne / min / max), jour/nuit, analyse d'une plage horaire, plages détectées, tableau par périodes |
| Graph | graphiques PNG (mesures brutes + lissage LOESS, échelles communes par famille) |
| Graph_Excel / GRAPH_DATA | mêmes graphiques en objets Excel natifs modifiables, et leurs données |
| DATA | mesures des fichiers sources, sans correction de valeur |

## Principales options

- LOESS (span, itérations), mesures brutes, échelles communes ou fixes, graphiques par famille ou par voie.
- Plage horaire manuelle ou **détection automatique** (profil journalier médian découpé en paliers ; la plage la plus contrastée est retenue).
- **Périodes** sur toute la plage de mesure : détection automatique des phases de plusieurs jours (toutes les voies ou une voie), puis tableau modifiable (noms, dates de début et de fin).
- Colonnes optionnelles du tableau journalier : **VPD** (Tetens) et **degrés-jours** (jour + somme cumulée, température de base modifiable dans Excel).
- Période, rééchantillonnage, fusion des voies identiques, tableau jour / nuit.

## Depuis les sources

```
pip install -r requirements.txt
python app.py                                  # interface
python -m capteurs2excel fichier.txt -o sortie.xlsx --auto-window   # ligne de commande
build_exe.bat                                  # construit Capteurs2Excel.exe (PyInstaller)
```
