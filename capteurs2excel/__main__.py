"""Ligne de commande : python -m capteurs2excel fichier1 [fichier2 ...] -o sortie.xlsx"""
import argparse
import re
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
    p.add_argument("--start", default="", help="début de période : JJ/MM/AAAA [HH:MM] ou AAAA-MM-JJ [HH:MM]")
    p.add_argument("--end", default="", help="fin de période (même format)")
    p.add_argument("--common", action="store_true", help="limite à la période commune à toutes les voies")
    p.add_argument("--average", default="", metavar="DUREE",
                   help="moyenne par intervalle, toutes les voies sur la même trame : 30min, 1h, 1j")
    p.add_argument("--resample", type=int, default=0, help="comme --average, en minutes (0 = aucun)")
    p.add_argument("--align", nargs="?", const="", default=None, metavar="VOIE",
                   help="cale les voies sur la trame d'une voie de référence (sans nom : la première voie)")
    p.add_argument("--interp", action="store_true", help="avec --align : interpolation linéaire au lieu de la "
                                                         "mesure la plus proche")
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
    grid = {"grid_mode": "none"}
    average = a.average or (f"{a.resample}min" if a.resample > 0 else "")
    if average:
        m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*(min|h|j)\s*", average)
        if not m:
            p.error("--average : durée attendue sous la forme 30min, 1h ou 1j")
        grid = {"grid_mode": "average", "avg_value": float(m.group(1).replace(",", ".")), "avg_unit": m.group(2)}
    elif a.align is not None:
        grid = {"grid_mode": "reference", "align_ref": a.align, "align_method": "interp" if a.interp else "nearest"}
    opts = Options(output_dir=str(out.parent.resolve()), output_name=out.name, loess=not a.no_loess,
                   loess_span=a.span, start=a.start, end=a.end, common_range=a.common, **grid,
                   include_data_sheet=not a.no_data,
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
