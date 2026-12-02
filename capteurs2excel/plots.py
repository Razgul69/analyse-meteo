"""Graphiques PNG (style ENORA : mesures brutes fines + LOESS épais, échelles communes par famille)."""
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.ticker import MultipleLocator  # noqa: E402

from .consignes import evaluate_for, plot_line, treatment_of  # noqa: E402
from .loess import lowess  # noqa: E402
from .model import AXIS_LABELS, FAMILIES  # noqa: E402
from .processing import time_mask  # noqa: E402

SN_COLORS = {"SN1": "#4472C4", "SN2": "#ED7D31", "SN3": "#70AD47", "SN4": "#BF9000",
             "CO2-1": "#4472C4", "CO2-2": "#ED7D31"}
CYCLE = ["#4472C4", "#ED7D31", "#70AD47", "#BF9000", "#7030A0", "#C00000", "#00B0F0", "#7F7F7F",
         "#2F5597", "#C55A11", "#548235", "#806000"]
RAW_ALPHA_SETPOINT = 0.6  # opacité minimale des mesures brutes quand une consigne est tracée

plt.rcParams.update({"font.family": "DejaVu Sans", "axes.grid": True, "grid.alpha": 0.3, "grid.linewidth": 0.5})


def slug(text):
    s = re.sub(r"[^\w\-]+", "_", text, flags=re.UNICODE).strip("_")
    return s[:60] or "graph"


def break_gaps(s: pd.Series) -> pd.Series:
    """Insère des NaN dans les trous > 3 pas médians pour ne pas relier les morceaux."""
    if len(s) < 3:
        return s
    dt = s.index.to_series().diff()
    step = dt.median()
    gaps = dt[dt > 3 * step].index
    if len(gaps) == 0:
        return s
    nan_idx = gaps - step
    return pd.concat([s, pd.Series(np.nan, index=nan_idx)]).sort_index()


def sensor_colors(chans):
    out = {}
    for s in dict.fromkeys(c.sensor.upper() for c in chans):
        col = SN_COLORS.get(s)
        if col is None or col in out.values():
            col = next((x for x in CYCLE if x not in out.values()), CYCLE[len(out) % len(CYCLE)])
        out[s] = col
    return out


def colors_for(chans, base):
    """Couleur du capteur ; les voies suivantes d'un même capteur prennent une couleur libre."""
    out, used = {}, set()
    for c in chans:
        col = base[c.sensor.upper()]
        if col in used:
            col = next((x for x in CYCLE if x not in used and x not in base.values()),
                       next((x for x in CYCLE if x not in used), CYCLE[len(used) % len(CYCLE)]))
        used.add(col)
        out[c.label] = col
    return out


def darker(color: str, factor=0.55) -> str:
    """Teinte foncée d'une couleur '#RRGGBB'."""
    return "#" + "".join(f"{int(int(color[i:i + 2], 16) * factor):02X}" for i in (1, 3, 5))


def family_limits(chans, opts):
    lims = {}
    for fam in dict.fromkeys(c.family for c in chans):
        if fam in opts.manual_scales:
            lims[fam] = tuple(opts.manual_scales[fam])
            continue
        if not opts.common_scales:
            continue
        vals = pd.concat([c.data for c in chans if c.family == fam] +
                         [r[0].dropna() for r in (evaluate_for(c, opts) for c in chans if c.family == fam) if r])
        lo, hi = float(vals.min()), float(vals.max())
        pad = 0.05 * (hi - lo) or 1.0
        lims[fam] = (lo - pad, hi + pad)
    return lims


def _date_axis(ax, x0, x1):
    span = (x1 - x0).total_seconds() / 86400
    if span <= 2:
        ax.xaxis.set_major_locator(mdates.HourLocator(interval=3 if span <= 1 else 6))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m %Hh"))
    elif span <= 60:
        ax.xaxis.set_major_locator(mdates.DayLocator(interval=max(1, int(round(span / 15)))))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))
    elif span <= 400:
        ax.xaxis.set_major_locator(mdates.WeekdayLocator(byweekday=mdates.MO, interval=max(1, int(span // 120))))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))
    else:
        ax.xaxis.set_major_locator(mdates.MonthLocator())
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%m/%Y"))


def _mask_gaps(x, xs, ys, min_gap_days):
    """Insère une coupure (NaN) dans la courbe LOESS au niveau des interruptions de mesures."""
    x = np.sort(x)
    step = np.median(np.diff(x)) if len(x) > 1 else 0
    gap = max(min_gap_days, 20 * step)
    big = np.where(np.diff(xs) > gap)[0]
    if len(big) == 0:
        return xs, ys
    xs = np.insert(xs, big + 1, xs[big] + gap / 2)
    ys = np.insert(ys.astype(float), big + 1, np.nan)
    return xs, ys


def loess_curve(fit, opts, sparse):
    """(x en date matplotlib, y lissé) avec coupures dans les interruptions de mesures."""
    x = mdates.date2num(fit.index.to_pydatetime())
    xs, ys = lowess(x, fit.values, frac=opts.loess_span, it=opts.loess_iter)
    return _mask_gaps(x, xs, ys, min_gap_days=2.0 if sparse else 1.0)


def _plot(series_list, title, ylabel, fam, ylim, opts, path, sparse=False, setpoints=()):
    """series_list : [(label, couleur, série brute à tracer, série pour LOESS)] ; setpoints : [(label, couleur,
    consigne)]."""
    xlim = (min(s[2].index.min() for s in series_list), max(s[2].index.max() for s in series_list))
    fig, ax = plt.subplots(figsize=(opts.fig_width, opts.fig_height), dpi=opts.dpi)
    for label, color, raw, fit in series_list:
        smooth = opts.loess and fit.count() >= 10
        if opts.show_raw or not smooth:
            # plage horaire : segments courts, sinon quasi invisibles
            alpha = (min(1.0, opts.raw_alpha * 2.5) if sparse else opts.raw_alpha) if smooth else 1.0
            lw = (1.2 if sparse else 0.5) if smooth else 1.0
            if smooth and setpoints:
                # comparaison aux consignes : la mesure doit rester lisible sous la courbe lissée
                alpha, lw = max(alpha, RAW_ALPHA_SETPOINT), max(lw, 0.8)
            ax.plot(raw.index, raw.values, color=color, lw=lw, alpha=alpha,
                    label=None if smooth and not setpoints else label)
        if smooth:
            xs, ys = loess_curve(fit, opts, sparse)
            ax.plot(mdates.num2date(xs), ys, color=color, lw=opts.line_width, label=f"{label} (LOESS)", zorder=4)
    for label, color, sp in setpoints:
        ax.plot(sp.index, sp.values, color=color, lw=1.0, ls="--", label=label, zorder=3)
    ax.set_title(title, fontsize=13, fontweight="bold")
    ax.set_xlabel("Date et heure")
    ax.set_ylabel(ylabel)
    if ylim:
        ax.set_ylim(*ylim)
    ax.set_xlim(*xlim)
    if fam == "CO2" and opts.co2_tick > 0:
        lo, hi = ax.get_ylim()
        if (hi - lo) / opts.co2_tick <= 40:
            ax.yaxis.set_major_locator(MultipleLocator(opts.co2_tick))
    _date_axis(ax, *xlim)
    ax.legend(loc="upper right", framealpha=0.9)
    fig.autofmt_xdate(rotation=45)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def build_jobs(chans, opts):
    """[(titre, [(label, couleur, brut à tracer, série pour LOESS)], axe Y, famille, plage horaire ?,
    [(label, couleur, consigne)])]."""
    base = sensor_colors(chans)
    jobs = []
    families = list(dict.fromkeys(c.family for c in chans))
    consigne = {c.label: r[0] for c, r in ((c, evaluate_for(c, opts)) for c in chans) if r}

    def setpoints(fam_chans, colors, window=False):
        """Consigne en noir sur un graphique d'une seule voie, sinon dans une teinte foncée de la couleur de la voie."""
        out = []
        for c in fam_chans:
            sp = consigne.get(c.label)
            if sp is None:
                continue
            if window:
                sp = sp.where(time_mask(sp.index, opts.window_start, opts.window_end))
            color = "#000000" if len(fam_chans) == 1 else darker(colors[c.label])
            out.append((f"{c.label} consigne {treatment_of(c, opts)}".strip(), color, plot_line(sp)))
        return out

    def unit_of(fam_chans):
        units = list(dict.fromkeys(c.unit for c in fam_chans if c.unit))
        return f" ({', '.join(units)})" if units else ""

    for fam in families:
        fc = [c for c in chans if c.family == fam]
        colors = colors_for(fc, base)
        ylabel = AXIS_LABELS.get(fam, fam) + unit_of(fc)
        if opts.graph_overlay and (len(fc) > 1 or not opts.graph_per_channel):
            sensors = ", ".join(dict.fromkeys(c.sensor for c in fc))
            title = f"{FAMILIES.get(fam, fam)} - {sensors}"
            jobs.append((title, [(c.label, colors[c.label], break_gaps(c.data), c.data) for c in fc], ylabel, fam,
                         False, setpoints(fc, colors)))
        if opts.graph_per_channel:
            for c in fc:
                jobs.append((f"{FAMILIES.get(fam, fam)} - {c.label}",
                             [(c.label, colors[c.label], break_gaps(c.data), c.data)], ylabel, fam, False,
                             setpoints([c], colors)))

    if opts.window_enabled and opts.graph_window:
        for fam in families:
            if fam not in opts.window_families:
                continue
            fc = [c for c in chans if c.family == fam]
            colors = colors_for(fc, base)
            series = []
            for c in fc:
                m = time_mask(c.data.index, opts.window_start, opts.window_end)
                raw = break_gaps(c.data).copy()
                raw[~time_mask(raw.index, opts.window_start, opts.window_end)] = np.nan
                series.append((c.label, colors[c.label], raw, c.data[m]))
            title = f"{FAMILIES.get(fam, fam)} {opts.window_start}-{opts.window_end} - " + \
                    ", ".join(dict.fromkeys(c.sensor for c in fc))
            jobs.append((title, series, AXIS_LABELS.get(fam, fam) + unit_of(fc), fam, True,
                         setpoints(fc, colors, window=True)))

    return jobs


def make_graphs(chans, opts, out_dir: Path, prefix: str, log=print):
    """Renvoie [(titre, chemin PNG)]."""
    out_dir.mkdir(parents=True, exist_ok=True)
    lims = family_limits(chans, opts)
    jobs = build_jobs(chans, opts)

    results = []
    for i, (title, series, ylabel, fam, sparse, setpoints) in enumerate(jobs, 1):
        path = out_dir / f"{prefix}_{i:02d}_{slug(title)}.png"
        log(f"Graphique {i}/{len(jobs)} : {title}")
        _plot(series, title, ylabel, fam, lims.get(fam), opts, path, sparse, setpoints)
        results.append((title, path))
    return results
