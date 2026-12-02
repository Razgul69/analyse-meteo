"""Graphiques Excel natifs (nuages de points XY, modifiables dans Excel) alimentés par l'onglet GRAPH_DATA."""
import math

import matplotlib.dates as mdates
import numpy as np
import pandas as pd

from .plots import break_gaps, build_jobs, loess_curve

DATA_SHEET = "GRAPH_DATA"
# écart en jours entre l'époque matplotlib et l'origine des dates Excel (1899-12-30)
_EPOCH_OFFSET = (pd.Timestamp(mdates.get_epoch()) - pd.Timestamp("1899-12-30")).days
_UNITS = (0.25, 0.5, 1, 2, 3, 7, 14, 30, 61, 91, 182, 365)
GRID = {"visible": True, "line": {"color": "#D9D9D9", "width": 0.5}}


def _serial(index):
    return (index - pd.Timestamp("1899-12-30")) / pd.Timedelta(days=1)


def _thin(s, max_points):
    if max_points and len(s) > max_points:
        return s.iloc[:: math.ceil(len(s) / max_points)]
    return s


def add_excel_charts(wb, ws, f, ctx):
    """Crée les graphiques sur `ws` ; renvoie les colonnes (en-tête, x, y) à écrire dans GRAPH_DATA."""
    opts, lims = ctx["opts"], ctx["scales"]
    ws.write(0, 0, "Graphiques Excel natifs – clic droit > Mise en forme / Sélectionner des données ; "
                   f"données dans l'onglet {DATA_SHEET}"
                   + (f" ; LOESS span={opts.loess_span}" if opts.loess else ""), f.title)
    cols = []
    for i, (title, series, ylabel, fam, sparse, setpoints) in enumerate(build_jobs(ctx["chans"], opts)):
        ch = wb.add_chart({"type": "scatter", "subtype": "straight"})
        hidden, n_added, xs_all = [], 0, []

        def add(name, x, y, style, in_legend=True):
            nonlocal n_added
            if len(x) == 0:
                return
            c0 = 2 * len(cols)
            cols.append((f"G{i + 1} {name}", np.asarray(x, float), np.asarray(y, float)))
            n = len(x)
            ch.add_series({"name": name, "categories": [DATA_SHEET, 1, c0, n, c0],
                           "values": [DATA_SHEET, 1, c0 + 1, n, c0 + 1], **style})
            xs_all.append(np.nanmin(x))
            xs_all.append(np.nanmax(x))
            if not in_legend:
                hidden.append(n_added)
            n_added += 1

        for label, color, _raw, fit in series:
            fit = fit.dropna()
            if fit.empty:
                continue
            smooth = opts.loess and fit.count() >= 10
            if opts.show_raw or not smooth:
                pts = _thin(fit, opts.excel_max_points)
                if sparse:
                    # plage horaire : points seuls, une ligne relierait la fin d'un jour au début du suivant
                    style = {"line": {"none": True},
                             "marker": {"type": "circle", "size": 3, "border": {"none": True},
                                        "fill": {"color": color, "transparency": 40 if smooth else 0}}}
                    add(label, _serial(pts.index), pts.to_numpy(), style, in_legend=not smooth)
                else:
                    pts = break_gaps(pts)
                    # avec une consigne, la mesure reste lisible sous la courbe lissée et figure dans la légende
                    style = {"line": {"color": color, "width": 0.75 if smooth else 1.25,
                                      **({"transparency": 40 if setpoints else 70} if smooth else {})},
                             "marker": {"type": "none"}}
                    add(label, _serial(pts.index), pts.to_numpy(), style, in_legend=not smooth or bool(setpoints))
            if smooth:
                xs, ys = loess_curve(fit, opts, sparse)
                add(f"{label} (LOESS)", xs + _EPOCH_OFFSET, ys,
                    {"line": {"color": color, "width": opts.line_width}, "marker": {"type": "none"}})
        if xs_all:
            for label, color, sp in setpoints:
                add(label, _serial(sp.index), sp.to_numpy(),
                    {"line": {"color": color, "width": 1.0, "dash_type": "dash"}, "marker": {"type": "none"}})
        if not xs_all:
            continue

        x0, x1 = min(xs_all), max(xs_all)
        span = x1 - x0
        unit = next((u for u in _UNITS if span / u <= 14), 365)
        fmt = "dd/mm hh:mm" if span <= 2 else ("dd/mm" if span <= 400 else "mm/yyyy")
        ch.set_x_axis({"name": "Date et heure", "num_format": fmt, "min": math.floor(x0) if span > 2 else x0,
                       "max": x1, "major_unit": unit, "major_gridlines": GRID, "label_position": "low",
                       "num_font": {"rotation": -45}})
        y_axis = {"name": ylabel, "major_gridlines": GRID}
        lim = lims.get(fam)
        if lim:
            y_axis["min"], y_axis["max"] = lim
            if fam == "CO2" and opts.co2_tick > 0 and (lim[1] - lim[0]) / opts.co2_tick <= 40:
                y_axis["major_unit"] = opts.co2_tick
        ch.set_y_axis(y_axis)
        ch.set_title({"name": title, "name_font": {"size": 13}})
        ch.set_legend({"position": "top", "delete_series": hidden})
        ch.set_size({"width": 1100, "height": 420})
        ws.insert_chart(2 + i * 23, 0, ch)
    return cols


def write_graph_data(ws, f, cols):
    for k, (header, _, _) in enumerate(cols):
        ws.write(0, 2 * k, f"{header} – horodatage", f.hdr)
        ws.write(0, 2 * k + 1, header, f.hdr)
    ws.set_row(0, 45)
    ws.set_column(0, 2 * len(cols) - 1, 17)
    ws.freeze_panes(1, 0)
    for r in range(max(len(x) for _, x, _ in cols)):
        for k, (_, x, y) in enumerate(cols):
            if r < len(x) and not (np.isnan(x[r]) or np.isnan(y[r])):
                ws.write_number(r + 1, 2 * k, x[r], f.plain_dt)
                ws.write_number(r + 1, 2 * k + 1, y[r])
