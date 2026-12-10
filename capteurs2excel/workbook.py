"""Écriture du classeur : README, RECAP, Graph, DATA (xlsxwriter, mode mémoire constante)."""
from datetime import datetime

import pandas as pd
import xlsxwriter
import xlsxwriter.utility

from . import APP_NAME, __version__
from .model import DECIMALS, FAMILIES
from .processing import air_t_channels, graph_average, hhmm_seconds, tod_seconds
from .consignes import active, evaluate_for, treatment_of
from .plots import sensor_colors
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
        self.input = wb.add_format({"bg_color": "#FFF2CC", "border": 1, "bold": True, "num_format": "0.0"})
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
def _letter(i):
    return xlsxwriter.utility.xl_col_to_name(i)


def _dictionary(ctx):
    """Lignes (onglet, tableau, colonne, en-tête, description, capteur / source / calcul, pas natif, unité)."""
    opts, chans, segs = ctx["opts"], ctx["chans"], ctx["segments"]
    wdaily, woverall, _ = ctx["window"]
    air = air_t_channels(chans)
    rows = []

    def add(tab, table, header, desc, src="", col="", step="", unit=""):
        rows.append((tab, table, col, header, desc, src, step, unit))

    if opts.include_data_sheet:
        if opts.grid_mode == "average":
            stamp = f"Début de l'intervalle de moyenne ({opts.avg_label})."
            origin = f"Moyenne des mesures du fichier source sur chaque intervalle de {opts.avg_label}."
        elif opts.grid_mode == "reference":
            stamp = "Date et heure de la trame de référence (voir Traitements appliqués)."
            origin = ("Valeur du fichier source ; pour les voies calées, " +
                      ("interpolée" if opts.align_method == "interp" else "reportée sans modification") +
                      " à la date de la trame de référence.")
        else:
            stamp, origin = "Date et heure de la mesure.", "Valeur brute du fichier source."
        add("DATA", "Mesures", "Horodatage", stamp, col="A", unit="jj/mm/aaaa hh:mm:ss")
        add("DATA", "Mesures", "Date", "Jour de la mesure (pour filtrer ou regrouper par jour).", col="B", unit="date")
        add("DATA", "Mesures", "Heure", "Heure de la mesure.", col="C", unit="hh:mm:ss")
        for i, c in enumerate(chans):
            step = c.native_step if c.native_step is not None else c.data.index.to_series().diff().median()
            add("DATA", "Mesures", c.column,
                f"{FAMILIES.get(c.family, c.family)} – {c.variable} – capteur {c.sensor}. {origin}",
                f"{c.source} ({c.fmt})" + (f", n° série {c.serial}" if c.serial else ""), _letter(3 + i),
                _fmt_td(step), c.unit)
        with_sp = [c for c in chans if evaluate_for(c, opts) is not None]
        for k, c in enumerate(with_sp):
            add("DATA", "Mesures", _consigne_column(c),
                f"Consigne de l'expérimentation pour {c.label} à la date de la ligne (jour, nuit, pic et transitions).",
                "Consignes saisies dans l'application (voir Traitements appliqués)", _letter(3 + len(chans) + k),
                unit=c.unit)

    if opts.recap_daynight:
        for table in ("Synthèse par chambre", "TOTAL BY DAY"):
            averaging = (f" Pour TOTAL BY DAY, moyennes calculées à partir des intervalles de "
                         f"{opts.graph_avg_minutes} min utilisés dans GRAPH_DATA ; min/max des mesures."
                         if table == "TOTAL BY DAY" and opts.graph_avg_minutes else "")
            add("RECAP", table, "Jour / Nuit / Min / Max",
                f"Moyennes des mesures de jour ({opts.day_start} inclus à {opts.day_end} exclu) et de nuit, "
                "minimum et maximum sur la période entière ou la date civile." + averaging, unit="unité de la voie")
            if opts.recap_vpd:
                add("RECAP", table, "VPD (kPa) Jour / Nuit / Min / Max",
                    "Statistiques du VPD calculé à chaque paire température de l'air et humidité du capteur "
                    "par la formule de Tetens.", unit="kPa")
        add("RECAP", "TOTAL BY DAY", "Date", "Date civile : la nuit avant et après minuit appartient à sa "
            "propre date, comme dans le modèle ENORA.", unit="date")
    if active(opts):
        add("RECAP", "Consignes de l'expérimentation", "Traitement / Chambre / Voie / Consigne",
            "Consignes configurées par voie et par période, avec valeurs jour, nuit, pics et transitions. "
            "En cas de chevauchement, une consigne de voie est prioritaire sur une consigne de famille, "
            "puis une consigne associée à un traitement sur une consigne générale.")

    u = "unité de la voie"

    if segs:
        for h, d, unit in (("Plage", "Palier horaire stable d'un jour à l'autre.", ""),
                           ("Début / Fin", "Heures de début et de fin du palier (un palier peut passer minuit).",
                            "hh:mm"),
                           ("Durée (h)", "Durée du palier.", "h"),
                           ("Moyenne / Min / Max / N", "Statistiques des mesures dans le palier, tous jours confondus.",
                            u),
                           ("Retenue", "« oui » : palier le plus éloigné du niveau médian du profil, utilisé comme "
                                       "plage horaire.", "")):
            add("RECAP", "Plages horaires détectées", h, d, f"Profil journalier médian de {ctx['detect_label']}",
                unit=unit)

    if opts.window_enabled and woverall:
        add("RECAP", f"Plage {opts.window_start}–{opts.window_end}", "Moyenne / Min / Max / N",
            "Statistiques des mesures comprises dans la plage horaire, sur la période indiquée dans le titre.",
            "Familles choisies dans l'application", unit=u)
        if not wdaily.empty:
            add("RECAP", f"Plage {opts.window_start}–{opts.window_end} – détail", "<voie> Moy / Min / Max / N",
                "Mêmes statistiques, jour par jour. La dernière ligne donne la moyenne de la période.", unit=u)

    if not opts.recap_daynight and (opts.recap_daily or opts.recap_vpd or opts.recap_dj):
        add("RECAP", "Tableau journalier", "Date", "Jour calendaire (00:00 à 24:00).", unit="date")
        if opts.recap_daily:
            add("RECAP", "Tableau journalier", "<voie> Moy / Min / Max",
                "Moyenne, minimum et maximum des mesures du jour pour chaque voie.", unit=u)
        if opts.recap_vpd:
            add("RECAP", "Tableau journalier", "<capteur> VPD (kPa) – Moy",
                "Déficit de pression de vapeur de l'air, moyenne du jour.",
                "Calcul de Tetens à chaque mesure : 0.6108 · e^(17.27·T / (T + 237.3)) · (1 − RH / 100), avec la "
                "température de l'air et la RH du même capteur (appariées à l'horodatage le plus proche), "
                "puis moyenne du jour.", unit="kPa")
        if opts.recap_dj and air:
            add("RECAP", "Tableau journalier", "<voie> Degrés-jours – DJ jour",
                "Degrés-jours du jour = température moyenne du jour − température de base"
                + (" (0 si négatif)." if opts.dj_floor_zero else "."),
                "Formule Excel ; la température de base est la cellule jaune au-dessus du tableau (modifiable).",
                unit="°C·j")
            add("RECAP", "Tableau journalier", "<voie> Degrés-jours – Σ DJ",
                "Somme cumulée des degrés-jours depuis le premier jour.", "Formule Excel (cumul de la colonne DJ jour).",
                unit="°C·j")
    if ctx["periods"]:
        t = "Périodes"
        add("RECAP", t, "Période / Début / Fin / Jours",
            "Phase de la mesure : nom, premier et dernier jour inclus, nombre de jours.", ctx["period_label"])
        add("RECAP", t, "<voie> Moy / Min / Max", "Statistiques des mesures de la voie sur la période.", unit=u)
        if opts.recap_vpd and ctx["vpd"]:
            add("RECAP", t, "<capteur> VPD (kPa) – Moy", "VPD moyen sur la période.", "Voir Tableau journalier",
                unit="kPa")
        if opts.recap_dj and air:
            add("RECAP", t, "<voie> DJ – Σ DJ", "Somme des degrés-jours des jours de la période.",
                f"Moyenne du jour − {opts.dj_base:g} °C", unit="°C·j")

    if ctx["excel_charts"]:
        add("GRAPH_DATA", "Points des graphiques Excel", "G<n> horodatage",
            "Date et heure du point, commune à toutes les voies du graphique (n = numéro dans Graph_Excel).",
            unit="date")
        add("GRAPH_DATA", "Points des graphiques Excel", "G<n> <voie>",
            (f"Moyenne par intervalle de {opts.graph_avg_minutes} min, datée du début de l'intervalle."
             if opts.graph_avg_minutes else "Mesure (éclaircie selon la limite de points Excel)."), unit=u)
        if opts.loess:
            add("GRAPH_DATA", "Points des graphiques Excel", "G<n> <voie> (LOESS)",
                f"Courbe lissée LOESS (span {opts.loess_span}) calculée par l'application, interpolée aux "
                "horodatages des mesures.", unit=u)
    return rows


def _readme(ws, f, ctx):
    opts = ctx["opts"]
    for c, w in enumerate((12, 30, 6, 32, 70, 48, 10, 18)):
        ws.set_column(c, c, w)
    ws.write(0, 0, f"{APP_NAME} v{__version__} – README : description des colonnes", f.title)
    if opts.grid_mode == "average":
        values, data_tab = f"Les mesures sont moyennées par intervalle de {opts.avg_label}.", "mesures moyennées"
    elif opts.grid_mode == "reference" and opts.align_method == "interp":
        values, data_tab = "Les voies calées sur la trame de référence sont interpolées.", "mesures calées"
    elif opts.grid_mode == "reference":
        values = "Les valeurs de mesure ne sont pas modifiées ; les voies calées prennent la date de la trame de " \
                 "référence."
        data_tab = "mesures calées"
    else:
        values, data_tab = "Les valeurs de mesure ne sont pas modifiées par l'application.", "mesures brutes"
    ws.write(1, 0, f"Généré le {datetime.now():%d/%m/%Y %H:%M}. {values}", f.note)
    r = 3
    tabs = [("README", "ce descriptif"), ("RECAP", "tableaux de synthèse"), ("Graph", "graphiques PNG")]
    if ctx["excel_charts"]:
        tabs += [("Graph_Excel", "graphiques Excel modifiables"), (DATA_SHEET, "points de ces graphiques")]
    if opts.include_data_sheet:
        tabs.append(("DATA", data_tab))
    ws.write(r, 0, "Onglets : " + " | ".join(f"{a} = {b}" for a, b in tabs))
    r += 2
    if ctx["steps"]:
        ws.write(r, 0, "Traitements appliqués", f.h1)
        for step in ctx["steps"]:
            r += 1
            ws.write(r, 0, step)
        r += 2
    ws.write(r, 0, "Dictionnaire des colonnes", f.h1)
    rows = _dictionary(ctx)
    _table(ws, f, r + 1, ["Onglet", "Tableau", "Col.", "En-tête", "Description", "Capteur / source / calcul",
                          "Pas natif", "Unité"], rows, [f.bold, f.wrap, f.cell, f.wrap, f.wrap, f.wrap, f.cell, f.wrap])
    # volets figés seulement si l'en-tête du dictionnaire reste en haut de l'écran
    if r < 12:
        ws.freeze_panes(r + 2, 0)


# ---------------------------------------------------------------- RECAP
def _multi_header(ws, f, r, firsts, groups):
    """Deux lignes d'en-tête : groupe fusionné puis sous-colonnes. Une ligne à la fois (mode mémoire constante)."""
    for j in range(len(firsts)):
        ws.write(r, j, "", f.hdr)
    c = len(firsts)
    for g, subs in groups:
        if len(subs) > 1:
            ws.merge_range(r, c, r, c + len(subs) - 1, g, f.hdr)
        else:
            ws.write(r, c, g, f.hdr)
        c += len(subs)
    for j, name in enumerate(firsts):
        ws.write(r + 1, j, name, f.hdr)
    c = len(firsts)
    for _, subs in groups:
        for s in subs:
            ws.write(r + 1, c, s, f.hdr)
            c += 1
    return r + 2


def _chamber_recap(ws, f, ctx, r):
    opts = ctx["opts"]
    chans = [c for c in ctx["chans"] if c.family in ("T", "RH")]
    colors = sensor_colors(ctx["chans"])
    headers = {}
    for sensor, color in colors.items():
        headers[sensor] = f.wb.add_format({"bold": True, "font_color": "white", "bg_color": color,
                                           "border": 1, "align": "center", "valign": "vcenter",
                                           "text_wrap": True})

    def stats(s):
        t = tod_seconds(s.index)
        a, b = hhmm_seconds(opts.day_start), hhmm_seconds(opts.day_end)
        day = (t >= a) & (t < b) if a < b else (t >= a) | (t < b)
        return (s[day].mean(), s[~day].mean(), s.min(), s.max())

    entries = []
    for sensor in dict.fromkeys(c.sensor for c in chans):
        for c in (c for c in chans if c.sensor == sensor):
            entries.append((sensor, c.column, c.family, c.data))
        if sensor in ctx["vpd_raw"]:
            entries.append((sensor, f"{sensor} VPD (kPa)", "VPD", ctx["vpd_raw"][sensor]))
    if not entries:
        return r

    names = ["Jour", "Nuit", "Min", "Max"]
    ws.write(r, 0, "Synthèse par chambre – température, RH et VPD", f.h1)
    ws.write(r + 1, 0, f"Jour : {opts.day_start} inclus à {opts.day_end} exclu ; nuit : reste de la date civile.",
             f.note)
    ws.write_row(r + 2, 0, ["Chambre", "Traitement", "Variable"] + names, f.hdr)
    r += 3
    for sensor, label, family, data in entries:
        ws.write(r, 0, sensor, headers[sensor.upper()])
        chan = next(c for c in chans if c.sensor == sensor)
        ws.write(r, 1, treatment_of(chan, opts), f.cell)
        ws.write(r, 2, label, f.cell)
        averaged = graph_average(data, opts.graph_avg_minutes)
        vals = list(stats(averaged)[:2]) + [data.min(), data.max()]
        for col, value in enumerate(vals, 3):
            _val(ws, r, col, value, f.num(family))
        r += 1
    r += 1
    ws.write(r, 0, "TOTAL BY DAY – synthèse journalière par chambre", f.h1)
    note = (f"Moyennes jour/nuit sur intervalles de {opts.graph_avg_minutes} min ; min/max des mesures."
            if opts.graph_avg_minutes else "Consignes évaluées aux dates des mesures.")
    ws.write(r + 1, 0, note, f.note)
    r += 2
    ws.write(r, 0, "Date", f.hdr)
    col = 1
    for sensor, label, _, _ in entries:
        ws.merge_range(r, col, r, col + 3, label, headers[sensor.upper()])
        col += 4
    r += 1
    ws.write(r, 0, "Date", f.hdr)
    col = 1
    for sensor, _, _, _ in entries:
        for name in names:
            ws.write(r, col, name, headers[sensor.upper()])
            col += 1
    ws.set_row(r, 34)
    r += 1
    grouped = []
    for _, _, _, data in entries:
        averaged = graph_average(data, opts.graph_avg_minutes)
        grouped.append((data.groupby(data.index.normalize()), averaged.groupby(averaged.index.normalize())))
    days = sorted(set().union(*(set(raw.groups) | set(avg.groups) for raw, avg in grouped)))
    for day in days:
        ws.write_datetime(r, 0, day.to_pydatetime(), f.date)
        col = 1
        for (_, _, family, _), (data_groups, avg_groups) in zip(entries, grouped):
            data = data_groups.get_group(day) if day in data_groups.groups else None
            averaged = avg_groups.get_group(day) if day in avg_groups.groups else None
            values = list(stats(averaged)[:2]) if averaged is not None else [None] * 2
            values += [data.min(), data.max()] if data is not None else [None] * 2
            for value in values:
                _val(ws, r, col, value, f.num(family))
                col += 1
        r += 1
    return r + 1


def _recap_setpoints(ws, f, ctx, r):
    rows = []
    chans = sorted(ctx["chans"], key=lambda c: (treatment_of(c, ctx["opts"]), c.sensor, c.family))
    for c in chans:
        treatment = treatment_of(c, ctx["opts"])
        for sp in active(ctx["opts"]):
            mask = sp._valid(c.data.index)
            if sp.matches(c, treatment) and mask.any():
                dates = c.data.index[mask]
                period = f"{dates.min():%d/%m/%Y} → {dates.max():%d/%m/%Y}"
                rows.append((treatment or "Tous", c.sensor, c.column, period, sp.summary(c.unit)))
    if not rows:
        return r
    ws.write(r, 0, "Consignes de l'expérimentation (valeurs programmées)", f.h1)
    ws.write(r + 1, 0, "Règles configurées : voie prioritaire sur famille, traitement sur règle générale.", f.note)
    ws.write_row(r + 2, 0, ["Traitement", "Chambre", "Voie", "Validité"], f.hdr)
    ws.merge_range(r + 2, 4, r + 2, 13, "Jour, nuit, pic et transitions", f.hdr)
    r += 3
    for treatment, sensor, label, period, description in rows:
        ws.set_row(r, 32)
        ws.write_row(r, 0, [treatment, sensor, label, period], f.cell)
        ws.merge_range(r, 4, r, 13, description, f.wrap)
        r += 1
    return r + 1


def _recap(ws, f, ctx):
    opts, chans = ctx["opts"], ctx["chans"]
    fam_of = {c.label: c.family for c in chans}

    def fam(group):
        if group.endswith("VPD (kPa)"):
            return "VPD"
        return "DJ" if group.endswith(" DJ") or "Degrés-jours" in group else fam_of.get(group, "OTHER")

    t0 = min(c.data.index.min() for c in chans)
    t1 = max(c.data.index.max() for c in chans)
    ws.set_column(0, 0, 30)
    ws.set_column(1, 60, 11)
    ws.set_column(2, 2, 19)
    ws.set_column(3, 3, 30)
    ws.write(0, 0, "RECAP", f.title)
    ws.write(1, 0, f"Période : {t0:%d/%m/%Y %H:%M} → {t1:%d/%m/%Y %H:%M} – {len(chans)} voie(s)")
    r = 3
    r = _recap_setpoints(ws, f, ctx, r)
    if opts.recap_daynight:
        r = _chamber_recap(ws, f, ctx, r)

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

    def daily_block(r, title, df, subs_map, extras=(), base_cell=None):
        ws.write(r, 0, title, f.h1)
        labels = list(dict.fromkeys(df.columns.get_level_values(0)))
        subs = list(subs_map)
        groups = [(lab, list(subs_map.values())) for lab in labels] + [(e["group"], e["subs"]) for e in extras]
        r = _multi_header(ws, f, r + 1, ["Date"], groups)
        first = r
        mean_col = {lab: 1 + i * len(subs) + subs.index("mean") for i, lab in enumerate(labels)} \
            if "mean" in subs else {}
        cum = {e["group"]: 0.0 for e in extras if e["kind"] == "dj"}
        for day, row in df.iterrows():
            ws.write_datetime(r, 0, day.to_pydatetime(), f.date)
            c = 1
            for lab in labels:
                for s in subs:
                    _val(ws, r, c, row.get((lab, s)), f.cell if s == "count" else f.num(fam_of[lab]))
                    c += 1
            for e in extras:
                if e["kind"] == "vpd":
                    _val(ws, r, c, e["series"].get(day), f.num("VPD"))
                    c += 1
                    continue
                m = row.get((e["label"], "mean"))
                src = xlsxwriter.utility.xl_rowcol_to_cell(r, mean_col[e["label"]])
                ok = m is not None and m == m
                dj = (max(m - opts.dj_base, 0) if opts.dj_floor_zero else m - opts.dj_base) if ok else ""
                expr = f"MAX({src}-{base_cell},0)" if opts.dj_floor_zero else f"{src}-{base_cell}"
                ws.write_formula(r, c, f'=IF(ISNUMBER({src}),{expr},"")', f.num("DJ"), dj)
                if ok:
                    cum[e["group"]] += dj
                top = xlsxwriter.utility.xl_rowcol_to_cell(first, c, row_abs=True)
                cur = xlsxwriter.utility.xl_rowcol_to_cell(r, c)
                ws.write_formula(r, c + 1, f'=IF(ISNUMBER({cur}),SUM({top}:{cur}),"")', f.num("DJ"),
                                 cum[e["group"]] if ok else "")
                c += 2
            r += 1
        return r

    show_daily = (not opts.recap_daynight and (opts.recap_daily or opts.recap_vpd or opts.recap_dj)
                  and not ctx["daily"].empty)
    if show_daily:
        daily = ctx["daily"]
        labels = set(daily.columns.get_level_values(0))
        extras = [{"kind": "vpd", "group": f"{sensor} VPD (kPa)", "subs": ["Moy"], "series": ser}
                  for sensor, ser in ctx["vpd"].items()]
        base_cell = None
        if opts.recap_dj:
            djs = [c for c in air_t_channels(chans) if c.label in labels]
            if djs:
                ws.write(r, 0, "Température de base des degrés-jours (°C) – modifiable", f.bold)
                ws.write_number(r, 1, opts.dj_base, f.input)
                base_cell = xlsxwriter.utility.xl_rowcol_to_cell(r, 1, row_abs=True, col_abs=True)
                r += 2
                extras += [{"kind": "dj", "group": f"{c.label} Degrés-jours", "subs": ["DJ jour", "Σ DJ"],
                            "label": c.label} for c in djs]
        r = daily_block(r, "Tableau journalier – ensemble de la période", daily,
                        {"mean": "Moy", "min": "Min", "max": "Max"}, extras, base_cell) + 1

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
        r += 2

    if ctx["periods"]:
        pdf = ctx["period_df"]
        ws.write(r, 0, f"Périodes sur toute la plage de mesure – {ctx['period_label']}", f.h1)
        groups = {}
        for g, s in pdf.columns:
            groups.setdefault(g, []).append(s)
        r = _multi_header(ws, f, r + 1, ["Période", "Début", "Fin", "Jours"], list(groups.items()))
        for p, vals in zip(ctx["periods"], pdf.to_numpy()):
            ws.write(r, 0, p.name, f.bold)
            ws.write_datetime(r, 1, p.start.to_pydatetime(), f.date)
            ws.write_datetime(r, 2, p.end.to_pydatetime(), f.date)
            ws.write_number(r, 3, p.days, f.cell)
            for c, ((g, _), v) in enumerate(zip(pdf.columns, vals), 4):
                _val(ws, r, c, v, f.num(fam(g)))
            r += 1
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
def _consigne_column(c):
    return f"{c.label} consigne ({c.unit})" if c.unit else f"{c.label} consigne"


def _data(wb, f, chans, opts, log):
    df = pd.concat({c.column: c.data for c in chans}, axis=1).sort_index()
    fams = [c.family for c in chans]
    for c in chans:
        res = evaluate_for(c, opts, df.index)
        if res is not None:
            df[_consigne_column(c)] = res[0]
            fams.append(c.family)
    cols = list(df.columns)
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
        _data(wb, f, ctx["chans"], opts, log)
    if gd_cols:
        write_graph_data(wb.add_worksheet(DATA_SHEET), f, gd_cols)
    readme.activate()
    wb.close()
    return path
