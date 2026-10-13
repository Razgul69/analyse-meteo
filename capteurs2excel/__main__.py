"""Ligne de commande : python -m capteurs2excel fichier1 [fichier2 ...] -o sortie.xlsx"""
import argparse
import sys
from pathlib import Path

from .options import Options
from .pipeline import run
from .readers import load


def main(argv=None):
    p = argparse.ArgumentParser(prog="capteurs2excel", description="Convertit des fichiers capteurs en classeur Excel.")
    p.add_argument("files", nargs="+")
    p.add_argument("-o", "--output", required=True, help="chemin du fichier .xlsx")
    p.add_argument("--no-loess", action="store_true")
    p.add_argument("--span", type=float, default=0.12)
    p.add_argument("--resample", type=int, default=0, help="pas en minutes (0 = aucun)")
    p.add_argument("--no-data", action="store_true", help="sans onglet DATA")
    p.add_argument("--no-png", action="store_true", help="ne pas conserver les PNG")
    p.add_argument("--window", default="10:30-13:30")
    p.add_argument("--weeks", type=int, default=3)
    p.add_argument("--auto-window", action="store_true", help="détecte la plage horaire la plus contrastée")
    p.add_argument("--no-excel-charts", action="store_true", help="sans graphiques Excel natifs")
    p.add_argument("--vpd", action="store_true", help="colonne VPD dans le tableau journalier")
    p.add_argument("--dj", action="store_true", help="colonnes degrés-jours (jour + cumul)")
    p.add_argument("--base-temp", type=float, default=10.0, help="température de base des degrés-jours")
    p.add_argument("--periods", action="store_true", help="détecte et tabule les périodes de la mesure")
    a = p.parse_args(argv)

    out = Path(a.output)
    ws, we = a.window.split("-")
    opts = Options(output_dir=str(out.parent.resolve()), output_name=out.name, loess=not a.no_loess,
                   loess_span=a.span, resample_min=a.resample, include_data_sheet=not a.no_data,
                   export_png=not a.no_png, window_start=ws, window_end=we, window_weeks=a.weeks,
                   window_auto=a.auto_window, excel_charts=not a.no_excel_charts, recap_vpd=a.vpd, recap_dj=a.dj,
                   dj_base=a.base_temp, periods_enabled=a.periods)
    sources = []
    for f in a.files:
        s = load(f)
        print(f"{s.name} : {s.fmt}, {len(s.channels)} voies" + (f" – {' '.join(s.warnings)}" if s.warnings else ""))
        sources.append(s)
    run(sources, opts)


if __name__ == "__main__":
    sys.exit(main())
