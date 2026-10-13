import json
import os
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import pandas as pd

from . import APP_NAME
from .model import FAMILIES


@dataclass
class Options:
    # sortie
    output_dir: str = ""
    output_name: str = ""
    include_data_sheet: bool = True
    open_after: bool = True
    ask_location: bool = True
    # traitement
    merge_same: bool = True
    start: str = ""
    end: str = ""
    resample_min: int = 0
    trim_first: int = 0
    trim_last: int = 0
    # recap
    recap_daily: bool = True
    recap_daynight: bool = False
    day_start: str = "06:00"
    day_end: str = "18:00"
    recap_vpd: bool = False
    recap_dj: bool = False
    dj_base: float = 10.0
    dj_floor_zero: bool = False
    window_enabled: bool = True
    window_start: str = "10:30"
    window_end: str = "13:30"
    window_weeks: int = 3
    window_families: list = field(default_factory=lambda: ["RH"])
    window_auto: bool = False
    window_detect_channel: str = ""
    window_min_hours: float = 1.5
    window_sensitivity: float = 0.08
    periods_enabled: bool = False
    periods_auto: bool = True
    periods_channel: str = ""
    period_min_days: float = 2.0
    period_sensitivity: float = 0.15
    periods_manual: list = field(default_factory=list)  # [[nom, début, fin], ...]
    # graphiques
    graphs_enabled: bool = True
    graph_overlay: bool = True
    graph_per_channel: bool = False
    graph_window: bool = True
    excel_charts: bool = True
    excel_max_points: int = 3000
    loess: bool = True
    loess_span: float = 0.12
    loess_iter: int = 1
    show_raw: bool = True
    raw_alpha: float = 0.18
    line_width: float = 2.2
    common_scales: bool = True
    manual_scales: dict = field(default_factory=dict)  # famille -> [min, max]
    co2_tick: int = 50
    fig_width: float = 14.0
    fig_height: float = 5.0
    dpi: int = 110
    export_png: bool = True
    png_subdir: str = ""

    def validate(self):
        err = []
        if not self.output_dir:
            err.append("Dossier de destination non renseigné.")
        if not self.output_name:
            err.append("Nom du fichier Excel non renseigné.")
        for name in ("day_start", "day_end", "window_start", "window_end"):
            if not re.fullmatch(r"\d{1,2}:\d{2}", getattr(self, name)):
                err.append(f"{LABELS[name]} : format attendu HH:MM.")
        for name in ("start", "end"):
            v = getattr(self, name).strip()
            if v:
                try:
                    pd.Timestamp(v)
                except ValueError:
                    err.append(f"{LABELS[name]} : date invalide (AAAA-MM-JJ [HH:MM]).")
        if not 0 < self.loess_span <= 1:
            err.append("Span LOESS : valeur entre 0 et 1.")
        if not 0 < self.window_sensitivity <= 1:
            err.append("Sensibilité de détection : valeur entre 0 et 1.")
        if self.window_min_hours <= 0:
            err.append("Durée minimale d'une plage : valeur positive attendue.")
        if not 0 < self.period_sensitivity <= 1:
            err.append("Sensibilité des périodes : valeur entre 0 et 1.")
        if self.period_min_days <= 0:
            err.append("Durée minimale d'une période : valeur positive attendue.")
        for i, row in enumerate(self.periods_manual, 1):
            try:
                a, b = pd.Timestamp(row[1]), pd.Timestamp(row[2])
                if a > b:
                    err.append(f"Période {i} : le début est après la fin.")
            except (ValueError, IndexError, TypeError):
                err.append(f"Période {i} : dates invalides (AAAA-MM-JJ).")
        if not 0 <= self.raw_alpha <= 1:
            err.append("Transparence mesures brutes : valeur entre 0 et 1.")
        for name in ("resample_min", "trim_first", "trim_last", "window_weeks", "loess_iter", "co2_tick", "excel_max_points"):
            if getattr(self, name) < 0:
                err.append(f"{LABELS[name]} : valeur positive attendue.")
        for fam, lim in self.manual_scales.items():
            if len(lim) != 2 or lim[0] >= lim[1]:
                err.append(f"Échelle {FAMILIES.get(fam, fam)} : min doit être < max.")
        if err:
            raise ValueError("\n".join(err))

    @property
    def output_path(self) -> Path:
        name = self.output_name if self.output_name.lower().endswith(".xlsx") else self.output_name + ".xlsx"
        return Path(self.output_dir) / name


LABELS = {
    "output_dir": "Dossier de destination",
    "output_name": "Nom du fichier Excel",
    "include_data_sheet": "Onglet DATA (valeurs brutes)",
    "open_after": "Ouvrir le fichier après génération",
    "ask_location": "Choisir l'emplacement à chaque génération (Enregistrer sous)",
    "merge_same": "Fusionner les voies identiques de fichiers différents",
    "start": "Début de période",
    "end": "Fin de période",
    "resample_min": "Rééchantillonnage (min, 0 = aucun)",
    "trim_first": "Points supprimés en début de voie",
    "trim_last": "Points supprimés en fin de voie",
    "recap_daily": "Tableau journalier",
    "recap_daynight": "Tableau jour / nuit",
    "day_start": "Début du jour",
    "day_end": "Fin du jour",
    "recap_vpd": "Colonne VPD (kPa) dans le tableau journalier",
    "recap_dj": "Colonnes degrés-jours (jour + somme cumulée)",
    "dj_base": "Température de base des degrés-jours (°C)",
    "dj_floor_zero": "Ne pas compter les degrés-jours négatifs",
    "window_enabled": "Analyse plage horaire",
    "window_start": "Début plage horaire",
    "window_end": "Fin plage horaire",
    "window_weeks": "Dernières semaines (0 = toute la période)",
    "window_families": "Familles analysées sur la plage",
    "window_auto": "Détection automatique de la plage (plage la plus contrastée)",
    "window_detect_channel": "Voie utilisée pour la détection",
    "window_min_hours": "Durée minimale d'une plage (h)",
    "window_sensitivity": "Sensibilité (fraction de l'amplitude, petit = plus fin)",
    "periods_enabled": "Tableau par périodes sur toute la plage de mesure",
    "periods_auto": "Détection automatique des périodes à la génération",
    "periods_channel": "Voie utilisée pour la détection (vide = toutes les voies)",
    "period_min_days": "Durée minimale d'une période (jours)",
    "period_sensitivity": "Sensibilité (fraction de l'amplitude, petit = plus fin)",
    "periods_manual": "Périodes manuelles",
    "graphs_enabled": "Graphiques",
    "graph_overlay": "Graphique par famille (voies superposées)",
    "graph_per_channel": "Graphique par voie",
    "graph_window": "Graphique plage horaire",
    "excel_charts": "Graphiques Excel natifs modifiables (onglets Graph_Excel et GRAPH_DATA)",
    "excel_max_points": "Points max par courbe Excel (0 = tous)",
    "loess": "Lissage LOESS",
    "loess_span": "Span LOESS",
    "loess_iter": "Itérations robustes LOESS",
    "show_raw": "Afficher les mesures brutes",
    "raw_alpha": "Transparence mesures brutes",
    "line_width": "Épaisseur courbe",
    "common_scales": "Échelles communes par famille",
    "manual_scales": "Échelles fixes",
    "co2_tick": "Graduation CO2 (ppm, 0 = auto)",
    "fig_width": "Largeur graphique (pouces)",
    "fig_height": "Hauteur graphique (pouces)",
    "dpi": "Résolution (dpi)",
    "export_png": "Exporter les PNG",
    "png_subdir": "Sous-dossier PNG",
}


def config_path() -> Path:
    base = Path(os.environ.get("APPDATA", Path.home()))
    return base / APP_NAME / "config.json"


def load_options() -> Options:
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Options()
    known = {f.name for f in fields(Options)}
    try:
        return Options(**{k: v for k, v in data.items() if k in known})
    except TypeError:
        return Options()


def save_options(opts: Options):
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(asdict(opts), ensure_ascii=False, indent=2), encoding="utf-8")
