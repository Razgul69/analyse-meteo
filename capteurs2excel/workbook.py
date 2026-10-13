"""Écriture du classeur : README, RECAP, Graph, DATA (xlsxwriter, mode mémoire constante)."""
from datetime import datetime

import pandas as pd
import xlsxwriter

from . import APP_NAME, __version__
from .model import DECIMALS, FAMILIES
from .options import LABELS
from .excel_charts import DATA_SHEET, add_excel_charts, write_graph_data

MAX_ROWS = 1_048_575
HDR_COLOR = "#1F4E78"


class _Fmt:
    def __init__(self, wb):
        self.wb = wb
        self.title = wb.add_format({"bold": True, "font_size": 14})
        self.h1 = wb.add_format({"bold": True, "font_size": 12, "font_color": HDR_COLOR})
        self.hdr = wb.add_format({"bold": True, "font_color": "white", "bg_color": HDR_COLOR, "border": 1,
                                  "border_color": "#BFBFBF", "align": "center", "valign": "vcenter",
                                  "text_wrap": True})
        self.cell = wb.add_format({"border": 1, "border_color": "#BFBFBF"})
        self.wrap = wb.add_format({"border": 1, "border_color": "#BFBFBF", "text_wrap": True, "valign": "top"})
        self.bold = wb.add_format({"bold": True, "border": 1, "border_color": "#BFBFBF"})
        self.note = wb.add_format({"italic": True, "font_color": "#595959"})
        self.date = wb.add_format({"num_format": "dd/mm/yyyy", "border": 1, "border_color": "#BFBFBF"})
        self.dt = wb.add_format({"num_format": "dd/mm/yyyy hh:mm:ss", "border": 1, "border_color": "#BFBFBF"})
        self.time = wb.add_format({"num_format": "hh:mm:ss", "border": 1, "border_color": "#BFBFBF"})
        self.plain_dt = wb.add_format({"num_format": "dd/mm/yyyy hh:mm:ss"})
        self.plain_date = wb.add_format({"num_format": "dd/mm/yyyy"})
        self.plain_time = wb.add_format({"num_format": "hh:mm:ss"})
        self._num, self._plain, self._bnum = {}, {}, {}

    @staticmethod
    def _pattern(dec):
        return "0" if dec == 0 else "0." + "0" * dec

    def num(self, fam, bold=False):
        dec = DECIMALS.get(fam, 2)
        cache = self._bnum if bold else self._num
        if dec not in cache:
            cache[dec] = self.wb.add_format({"num_format": self._pattern(dec), "border": 1,
                                             "border_color": "#BFBFBF", "bold": bold})
        return cache[dec]

    def plain_num(self, fam):
        dec = DECIMALS.get(fam, 2)
        if dec not in self._plain:
            self._plain[dec] = self.wb.add_format({"num_format": self._pattern(dec)})
        return self._plain[dec]


def _val(ws, r, c, v, fmt):
    if v is None or (isinstance(v, float) and v != v):
        ws.write_blank(r, c, None, fmt)
    elif isinstance(v, pd.Timestamp):
        ws.write_datetime(r, c, v.to_pydatetime(), fmt)
    elif isinstance(v, (int, float)):
        ws.write_number(r, c, float(v), fmt)
    else:
        ws.write(r, c, v, fmt)


def _table(ws, f, r, headers, rows, fmts):
    for j, h in enumerate(headers):
        ws.write(r, j, h, f.hdr)
    for row in rows:
        r += 1
        for j, v in enumerate(row):
            _val(ws, r, j, v, fmts[j] if fmts[j] is not None else f.cell)
    return r + 1


def _fmt_td(td):
    if td is None or pd.isna(td):
        return ""
    s = int(td.total_seconds())
    return f"{s // 3600} h {s % 3600 // 60:02d}" if s >= 3600 else (f"{s // 60} min" if s >= 60 else f"{s} s")


# ---------------------------------------------------------------- README
def _readme(ws, f, ctx):
    opts, sources, chans = ctx["opts"], ctx["sources"], ctx["chans"]
    ws.set_column(0, 0, 34)
    ws.set_column(1, 1, 22)
    ws.set_column(2, 9, 16)
    ws.write(0, 0, f"{APP_NAME} v{__version__} – rapport capteurs", f.title)
    ws.write(1, 0, f"Généré le {datetime.now():%d/%m/%Y %H:%M} – fichier : {opts.output_path}")
    r = 3
    ws.write(r, 0, "Contenu des onglets", f.h1)
    tabs = [("README", "Ce descriptif : sources, voies, traitements et options utilisés."),
            ("RECAP", "Statistiques globales, tableaux journaliers (moyenne / min / max), jour/nuit, "
                      "analyse sur plage horaire."),
            ("Graph", "Graphiques par famille de mesure (images PNG, échelles communes).")]
    if ctx["excel_charts"]:
        tabs += [("Graph_Excel", "Mêmes graphiques en objets Excel natifs, modifiables."),
                 (DATA_SHEET, "Points des graphiques Excel (mesures éclairècies et courbe LOESS calculée).")]
    tabs.append(("DATA", "Mesures des fichiers sources, une colonne par voie, sans correction de valeur."))
    for name, txt in tabs:
        r += 1
        ws.write(r, 0, name, f.bold)
        ws.write(r, 1, txt)

    r += 2
    ws.write(r, 0, "Fichiers sources", f.h1)
    rows = []
    for s in sources:
        meta = "; ".join(f"{k} : {v}" for k, v in s.meta.items() if v)
        rows.append((s.name, s.fmt, s.encoding, s.sensors, meta, s.start, s.end, _fmt_td(s.interval), s.n_rows,
                     " ".join(s.warnings)))
    r = _table(ws, f, r + 1, ["Fichier", "Format", "Encodage", "Capteurs", "Métadonnées", "Début", "Fin",
                              "Pas médian", "Lignes", "Remarques"], rows,
               [f.wrap, None, None, f.wrap, f.wrap, f.dt, f.dt, None, None, f.wrap])

    r += 1
    ws.write(r, 0, "Voies exportées", f.h1)
    rows = [(c.column, c.source, c.fmt, FAMILIES.get(c.family, c.family), c.unit, c.serial,
             int(c.data.count()), c.data.index.min(), c.data.index.max()) for c in chans]
    r = _table(ws, f, r + 1, ["Voie (colonne DATA)", "Source(s)", "Format", "Famille", "Unité", "N° série",
                              "Points", "Début", "Fin"], rows,
               [f.wrap, f.wrap, None, None, None, None, None, f.dt, f.dt])

    r += 1
    ws.write(r, 0, "Traitements appliqués", f.h1)
    steps = ctx["steps"] or ["Aucun : les valeurs de DATA sont identiques à celles des fichiers sources."]
    for st in steps:
        r += 1
        ws.write(r, 0, "• " + st)
    r += 1
    ws.write(r, 0, "Aucune valeur de mesure n'est modifiée par l'application.", f.note)

    r += 2
    ws.write(r, 0, "Options", f.h1)
    keys = ["resample_min", "start", "end", "trim_first", "trim_last", "merge_same", "recap_daily",
            "recap_daynight", "day_start", "day_end", "window_enabled", "window_start", "window_end", "window_weeks",
            "window_families", "window_auto", "window_detect_channel", "window_min_hours", "window_sensitivity",
            "graphs_enabled", "excel_charts", "excel_max_points", "loess", "loess_span", "loess_iter", "show_raw",
            "raw_alpha",
            "line_width", "common_scales", "manual_scales", "co2_tick", "fig_width", "fig_height", "dpi"]
    for k in keys:
        v = getattr(opts, k)
        if isinstance(v, bool):
            v = "oui" if v else "non"
        elif isinstance(v, list):
            v = ", ".join(FAMILIES.get(x, x) for x in v) or "—"
        elif isinstance(v, dict):
            v = "; ".join(f"{FAMILIES.get(a, a)} {b[0]}–{b[1]}" for a, b in v.items()) or "auto"
        r += 1
        ws.write(r, 0, LABELS.get(k, k), f.cell)
        ws.write(r, 1, str(v) if v != "" else "—", f.cell)
    if ctx["scales"]:
        r += 1
        ws.write(r, 0, "Échelles utilisées", f.cell)
        ws.write(r, 1, "; ".join(f"{FAMILIES.get(k, k)} {a:.1f}–{b:.1f}" for k, (a, b) in ctx["scales"].items()),
                 f.cell)
    if ctx["pngs"] and opts.export_png:
        r += 2
        ws.write(r, 0, "Images PNG", f.h1)
        for _, p in ctx["pngs"]:
            r += 1
            ws.write(r, 0, str(p))


# ---------------------------------------------------------------- RECAP
def _multi_header(ws, f, r, first, groups, subs):
    """Deux lignes d'en-tête : groupe fusionné puis sous-colonnes (écriture ligne par ligne : mode mémoire constante)."""
    ws.write(r, 0, "", f.hdr)
    c = 1
    for g in groups:
        if len(subs) > 1:
            ws.merge_range(r, c, r, c + len(subs) - 1, g, f.hdr)
        else:
            ws.write(r, c, g, f.hdr)
        c += len(subs)
    ws.write(r + 1, 0, first, f.hdr)
    c = 1
    for _ in groups:
        for s in subs:
            ws.write(r + 1, c, s, f.hdr)
            c += 1
    return r + 2


def _recap(ws, f, ctx):
    opts, chans = ctx["opts"], ctx["chans"]
    fam_of = {c.label: c.family for c in chans}
    t0 = min(c.data.index.min() for c in chans)
    t1 = max(c.data.index.max() for c in chans)
    ws.set_column(0, 0, 30)
    ws.set_column(1, 60, 11)
    ws.write(0, 0, "RECAP", f.title)
    ws.write(1, 0, f"Période : {t0:%d/%m/%Y %H:%M} → {t1:%d/%m/%Y %H:%M} – {len(chans)} voie(s)")
    r = 3
    ws.write(r, 0, "Statistiques globales", f.h1)
    gs = ctx["global"]
    rows = [(g["Voie"], g["Famille"], g["Unité"], g["N"], g["Moyenne"], g["Min"], g["Max"], g["Écart-type"],
             g["Début"], g["Fin"]) for g in gs]
    hdr = ["Voie", "Famille", "Unité", "N", "Moyenne", "Min", "Max", "Écart-type", "Début", "Fin"]
    ws.write_row(r + 1, 0, hdr, f.hdr)
    rr = r + 1
    for g, row in zip(gs, rows):
        rr += 1
        nf = f.num(g["_fam"])
        for j, v in enumerate(row):
            _val(ws, rr, j, v, [f.bold, f.cell, f.cell, f.cell, nf, nf, nf, nf, f.dt, f.dt][j])
    r = rr + 2

    segs = ctx["segments"]
    if segs:
        ws.write(r, 0, f"Plages horaires détectées automatiquement – profil journalier médian de "
                       f"{ctx['detect_label']}", f.h1)
        nf = f.num(ctx["detect_family"])
        r = _table(ws, f, r + 1, ["Plage", "Début", "Fin", "Durée (h)", "Moyenne", "Min", "Max", "N", "Retenue"],
                   [(f"Plage {i}", w.start, w.end, w.hours, w.mean, w.vmin, w.vmax, w.n,
                     "oui" if w.chosen else "") for i, w in enumerate(segs, 1)],
                   [f.bold, None, None, f.num("OTHER"), nf, nf, nf, None, None]) + 1

    wdaily, woverall, wperiod = ctx["window"]
    if opts.window_enabled and woverall:
        d0, d1 = wperiod
        span = "toute la période" if opts.window_weeks <= 0 else f"{opts.window_weeks} dernière(s) semaine(s)"
        ws.write(r, 0, f"Plage {opts.window_start}–{opts.window_end} – {span} ({d0:%d/%m/%Y} → {d1:%d/%m/%Y})",
                 f.h1)
        ws.write_row(r + 1, 0, ["Voie", "Moyenne", "Min", "Max", "N"], f.hdr)
        rr = r + 1
        for lab, (mean, mn, mx, n) in woverall.items():
            rr += 1
            nf = f.num(fam_of[lab], bold=True)
            ws.write(rr, 0, lab, f.bold)
            for j, v in enumerate((mean, mn, mx)):
                _val(ws, rr, 1 + j, v, nf)
            ws.write_number(rr, 4, n, f.cell)
        r = rr + 2

    def daily_block(r, title, df, subs_map):
        ws.write(r, 0, title, f.h1)
        labels = list(dict.fromkeys(df.columns.get_level_values(0)))
        subs = list(subs_map)
        r = _multi_header(ws, f, r + 1, "Date", labels, list(subs_map.values()))
        for day, row in df.iterrows():
            ws.write_datetime(r, 0, day.to_pydatetime(), f.date)
            c = 1
            for lab in labels:
                for s in subs:
                    v = row.get((lab, s))
                    if s == "count":
                        _val(ws, r, c, v, f.cell)
                    else:
                        _val(ws, r, c, v, f.num(fam_of[lab]))
                    c += 1
            r += 1
        return r

    if opts.recap_daily and not ctx["daily"].empty:
        r = daily_block(r, "Tableau journalier – ensemble de la période", ctx["daily"],
                        {"mean": "Moy", "min": "Min", "max": "Max"}) + 1

    if opts.recap_daynight and not ctx["daynight"].empty:
        r = daily_block(r, f"Moyennes jour ({opts.day_start}–{opts.day_end}) / nuit", ctx["daynight"],
                        {"Jour": "Jour", "Nuit": "Nuit"}) + 1

    if opts.window_enabled and not wdaily.empty:
        r = daily_block(r, f"Plage {opts.window_start}–{opts.window_end} – détail journalier", wdaily,
                        {"mean": "Moy", "min": "Min", "max": "Max", "count": "N"})
        ws.write(r, 0, "Moyenne période", f.bold)
        c = 1
        for lab in dict.fromkeys(wdaily.columns.get_level_values(0)):
            mean, mn, mx, n = woverall[lab]
            for v in (mean, mn, mx):
                _val(ws, r, c, v, f.num(fam_of[lab], bold=True))
                c += 1
            ws.write_number(r, c, n, f.bold)
            c += 1
    ws.freeze_panes(0, 1)


# ---------------------------------------------------------------- Graph
def _graph(ws, f, ctx):
    opts = ctx["opts"]
    ws.write(0, 0, "Graphiques" + (f" – LOESS span={opts.loess_span}" if opts.loess else " – sans lissage"), f.title)
    if not ctx["pngs"]:
        ws.write(2, 0, "Aucun graphique (option désactivée).", f.note)
        return
    px_w = opts.fig_width * opts.dpi
    px_h = opts.fig_height * opts.dpi
    scale = min(1.0, 1100 / px_w)
    step = int(px_h * scale / 20) + 3
    for i, (_, path) in enumerate(ctx["pngs"]):
        ws.insert_image(2 + i * step, 0, str(path), {"x_scale": scale, "y_scale": scale, "object_position": 3})


# ---------------------------------------------------------------- DATA
def _data(wb, f, chans, log):
    df = pd.concat({c.column: c.data for c in chans}, axis=1).sort_index()
    cols = list(df.columns)
    fams = [c.family for c in chans]
    fmts = [f.plain_num(fam) for fam in fams]
    n = len(df)
    per_sheet = MAX_ROWS - 1
    n_sheets = (n - 1) // per_sheet + 1
    if n_sheets > 1:
        log(f"DATA : {n} lignes > limite Excel, réparties sur {n_sheets} onglets.")
    values = df.to_numpy()
    index = df.index
    for k in range(n_sheets):
        ws = wb.add_worksheet("DATA" if k == 0 else f"DATA_{k + 1}")
        ws.write_row(0, 0, ["Horodatage", "Date", "Heure"] + cols, f.hdr)
        ws.set_row(0, 30)
        ws.set_column(0, 0, 19)
        ws.set_column(1, 2, 11)
        ws.set_column(3, 2 + len(cols), 14)
        ws.freeze_panes(1, 1)
        start, stop = k * per_sheet, min(n, (k + 1) * per_sheet)
        for i in range(start, stop):
            r = i - start + 1
            ts = index[i].to_pydatetime()
            ws.write_datetime(r, 0, ts, f.plain_dt)
            ws.write_datetime(r, 1, ts.replace(hour=0, minute=0, second=0, microsecond=0), f.plain_date)
            ws.write_datetime(r, 2, ts.time(), f.plain_time)
            row = values[i]
            for j, v in enumerate(row):
                if v == v:
                    ws.write_number(r, 3 + j, v, fmts[j])
            if i and i % 50000 == 0:
                log(f"DATA : {i}/{n} lignes écrites")
        ws.autofilter(0, 0, stop - start, 2 + len(cols))


def write_workbook(ctx, log=print):
    opts = ctx["opts"]
    path = opts.output_path
    wb = xlsxwriter.Workbook(str(path), {"constant_memory": True, "nan_inf_to_errors": True})
    f = _Fmt(wb)
    readme = wb.add_worksheet("README")
    recap = wb.add_worksheet("RECAP")
    graph = wb.add_worksheet("Graph")
    graph_x = wb.add_worksheet("Graph_Excel") if ctx["excel_charts"] else None
    _readme(readme, f, ctx)
    log("Onglet RECAP")
    _recap(recap, f, ctx)
    _graph(graph, f, ctx)
    gd_cols = add_excel_charts(wb, graph_x, f, ctx) if graph_x else []
    if opts.include_data_sheet:
        log("Onglet DATA")
        _data(wb, f, ctx["chans"], log)
    if gd_cols:
        write_graph_data(wb.add_worksheet(DATA_SHEET), f, gd_cols)
    readme.activate()
    wb.close()
    return path
