"""Préparation des voies (fusion, filtres) et calculs du recap."""
import re
from dataclasses import replace

import numpy as np
import pandas as pd

from .model import FAMILIES
from .options import parse_when


def prepare(channels, opts, log=print):
    """Renvoie (voies prêtes, liste des traitements appliqués pour le README)."""
    steps = []
    chans = []
    for c in channels:
        if not c.include:
            continue
        s = c.data
        if opts.trim_first or opts.trim_last:
            s = s.iloc[opts.trim_first: len(s) - opts.trim_last if opts.trim_last else None]
        chans.append(replace(c, data=s))
    if not chans:
        raise ValueError("Aucune voie sélectionnée.")
    if opts.trim_first or opts.trim_last:
        steps.append(f"Suppression de {opts.trim_first} point(s) en début et {opts.trim_last} en fin de chaque voie "
                     "(manipulation du capteur).")

    if opts.merge_same:
        groups = {}
        for c in chans:
            groups.setdefault((c.sensor, c.variable, c.unit), []).append(c)
        merged = []
        for (sensor, variable, unit), grp in groups.items():
            if len(grp) == 1:
                merged.append(grp[0])
                continue
            s = pd.concat([g.data for g in grp]).groupby(level=0).mean().sort_index()
            sources = " + ".join(dict.fromkeys(g.source for g in grp))
            merged.append(replace(grp[0], data=s, source=sources))
            steps.append(f"Fusion de « {grp[0].label} » depuis {len(grp)} fichiers (horodatages en double moyennés).")
        chans = merged

    if opts.start.strip() or opts.end.strip():
        t0 = parse_when(opts.start) if opts.start.strip() else None
        t1 = parse_when(opts.end) if opts.end.strip() else None
        if t1 is not None and len(opts.end.strip()) <= 10:
            t1 = t1 + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
        chans = [replace(c, data=c.data.loc[t0:t1]) for c in chans]
        steps.append(f"Période retenue : {t0 or 'début'} → {t1 or 'fin'}.")
    chans = _drop_empty(chans, log)

    chans = [replace(c, native_step=_step(c.data)) for c in chans]
    if opts.grid_mode == "average":
        step = opts.avg_step
        origin = min(c.data.index.min() for c in chans).normalize()
        slow = [c.label for c in chans if c.native_step is not None and c.native_step > step]
        chans = [replace(c, data=c.data.resample(step, origin=origin).mean().dropna()) for c in chans]
        steps.append(f"Moyenne par intervalle de {opts.avg_label} : chaque ligne est la moyenne des mesures de "
                     "l'intervalle et porte la date de début de l'intervalle ; toutes les voies ont la même trame "
                     "horaire.")
        if slow:
            log(f"Pas de mesure supérieur à l'intervalle de moyenne ({opts.avg_label}), valeurs laissées telles "
                "quelles : " + ", ".join(slow))
    elif opts.grid_mode == "reference" and len(chans) > 1:
        chans, lines = align_channels(chans, opts, log)
        steps += lines

    chans = _drop_empty(chans, log)
    # après la mise sur une trame commune, pour ne pas perdre les mesures des bords de la période
    if opts.common_range and len(chans) > 1:
        t0 = max(c.data.index.min() for c in chans)
        t1 = min(c.data.index.max() for c in chans)
        if t0 > t1:
            raise ValueError("Aucune période commune à toutes les voies (décocher l'option ou retirer une voie).")
        chans = _drop_empty([replace(c, data=c.data.loc[t0:t1]) for c in chans], log)
        steps.append(f"Période commune à toutes les voies : {t0:%d/%m/%Y %H:%M:%S} → {t1:%d/%m/%Y %H:%M:%S}.")
    counts = pd.Series([c.label for c in chans]).value_counts()
    chans = [replace(c, variable=f"{c.variable} [{c.source}]") if counts[c.label] > 1 else c for c in chans]
    chans.sort(key=_order)
    return chans, steps


def _order(c):
    order = list(FAMILIES)
    return order.index(c.family) if c.family in order else 99, c.sensor, c.variable


def _step(s):
    """Pas de mesure médian, None s'il ne peut pas être calculé."""
    step = s.index.to_series().diff().median() if len(s) > 1 else None
    return None if step is None or pd.isna(step) else step


def _drop_empty(chans, log):
    empty = [c.label for c in chans if c.data.empty]
    if empty:
        log("Voies vides après filtrage, ignorées : " + ", ".join(empty))
    chans = [c for c in chans if not c.data.empty]
    if not chans:
        raise ValueError("Aucune donnée après filtrage (vérifier la période).")
    return chans


def _fmt_step(td):
    s = int(td.total_seconds())
    return f"{s // 3600} h {s % 3600 // 60:02d}" if s >= 3600 else (f"{s // 60} min" if s >= 60 else f"{s} s")


def align_nearest(s, grid, tol):
    """Reporte chaque mesure à la date de `grid` la plus proche (écart <= tol) ; une mesure ne sert qu'une fois.
    Renvoie (série calée, écarts absolus en secondes)."""
    pos = s.index.get_indexer(grid, method="nearest", tolerance=tol)
    hit = np.flatnonzero(pos >= 0)
    gap = np.abs((grid[hit] - s.index[pos[hit]]).total_seconds())
    m = pd.DataFrame({"grid": hit, "src": pos[hit], "gap": gap})
    m = m.sort_values("gap", kind="stable").drop_duplicates("src").sort_values("grid")
    return pd.Series(s.to_numpy()[m["src"]], index=grid[m["grid"]]), m["gap"]


def align_interp(s, grid, max_gap):
    """Valeur interpolée linéairement à chaque date de `grid` encadrée par deux mesures distantes de max_gap au plus."""
    x, g = s.index.as_unit("ns").asi8, grid.as_unit("ns").asi8
    nxt = np.searchsorted(x, g, side="left")
    after, before = np.clip(nxt, 0, len(x) - 1), np.clip(nxt - 1, 0, len(x) - 1)
    ok = (x[after] == g) | ((nxt > 0) & (nxt < len(x)) & (x[after] - x[before] <= max_gap.as_unit("ns").value))
    return pd.Series(np.interp(g[ok], x, s.to_numpy()), index=grid[ok])


def align_channels(chans, opts, log=print):
    """Cale toutes les voies sur les dates de la voie de référence ; renvoie (voies, lignes pour le README)."""
    ref = next((c for c in chans if c.label == opts.align_ref), None)
    if ref is None:
        ref = min(chans, key=_order)
        if opts.align_ref.strip():
            log(f"Voie de référence « {opts.align_ref} » absente : trame de {ref.label} utilisée.")
    grid = ref.data.index
    interp = opts.align_method == "interp"
    out, notes = [], {}
    for c in chans:
        if c.data.index.equals(grid):
            out.append(c)
            continue
        native = [x for x in (ref.native_step, c.native_step) if x is not None]
        if interp:
            s = align_interp(c.data, grid, 2 * c.native_step if c.native_step is not None else pd.Timedelta(0))
            note = f"{len(grid) - len(s)} date(s) de la trame sans valeur"
        else:
            s, gap = align_nearest(c.data, grid, max(native) / 2 if native else pd.Timedelta(0))
            note = (f"écart médian {gap.median():.0f} s, maximal {gap.max():.0f} s ; " if len(gap) else "") + \
                   f"{len(c.data) - len(s)} mesure(s) non reportée(s), {len(grid) - len(s)} date(s) de la trame " \
                   "sans valeur"
        out.append(replace(c, data=s))
        notes.setdefault(note, []).append(c.label)
    how = "interpolation linéaire entre les deux mesures qui encadrent chaque date" if interp else \
        "mesure la plus proche, valeur inchangée"
    step = f", pas {_fmt_step(ref.native_step)}" if ref.native_step is not None else ""
    lines = [f"Calage sur la trame horaire de « {ref.label} » ({len(grid)} dates{step}) – {how}."]
    lines += [f"   {', '.join(labels)} : {note}." for note, labels in notes.items()]
    log(f"Trame de référence : {ref.label} ; {sum(len(v) for v in notes.values())} voie(s) calée(s).")
    return out, lines


def tod_seconds(index: pd.DatetimeIndex):
    return index.hour * 3600 + index.minute * 60 + index.second


def hhmm_seconds(v: str) -> int:
    h, m = v.split(":")
    return int(h) * 3600 + int(m) * 60


def graph_average(s, minutes):
    """Moyennes par intervalle calé sur minuit, étiquetées par le début de l'intervalle."""
    return s.resample(f"{minutes}min", origin="start_day").mean().dropna() if minutes else s


def time_mask(index, start: str, end: str):
    """Masque [start, end] inclusif ; gère les plages qui passent minuit."""
    t = tod_seconds(index)
    a, b = hhmm_seconds(start), hhmm_seconds(end)
    return (t >= a) & (t <= b) if a <= b else (t >= a) | (t <= b)


def global_stats(chans):
    rows = []
    for c in chans:
        s = c.data
        rows.append({"Voie": c.label, "Famille": FAMILIES.get(c.family, c.family), "Unité": c.unit,
                     "N": int(s.count()), "Moyenne": s.mean(), "Min": s.min(), "Max": s.max(),
                     "Écart-type": s.std(), "Début": s.index.min(), "Fin": s.index.max(), "_fam": c.family})
    return rows


def daily_stats(chans, mask_fn=None):
    """DataFrame index=date, colonnes MultiIndex (voie, stat)."""
    parts = {}
    for c in chans:
        s = c.data
        if mask_fn is not None:
            s = s[mask_fn(s.index)]
        if s.empty:
            continue
        parts[c.label] = s.groupby(s.index.normalize()).agg(["mean", "min", "max", "count"])
    if not parts:
        return pd.DataFrame()
    return pd.concat(parts, axis=1).sort_index()


def daynight_stats(chans, opts):
    parts = {}
    for c in chans:
        s = c.data
        day = time_mask(s.index, opts.day_start, opts.day_end)
        # la nuit après minuit est rattachée à la journée de la veille au soir
        night = s[~day]
        shift = pd.Timedelta(seconds=hhmm_seconds(opts.day_start))
        parts[(c.label, "Jour")] = s[day].groupby(s[day].index.normalize()).mean()
        parts[(c.label, "Nuit")] = night.groupby((night.index - shift).normalize()).mean()
    return pd.concat(parts, axis=1).sort_index() if parts else pd.DataFrame()


def window_period(chans, weeks):
    last = max(c.data.index.max() for c in chans).normalize()
    first = min(c.data.index.min() for c in chans).normalize()
    if weeks <= 0:
        return first, last
    return max(first, last - pd.Timedelta(weeks=weeks) + pd.Timedelta(days=1)), last


def window_channels(chans, opts):
    return [c for c in chans if c.family in opts.window_families]


def window_stats(chans, opts):
    """(stats journalières sur la plage, moyennes par voie sur la période, (début, fin))."""
    wch = window_channels(chans, opts)
    if not wch:
        return pd.DataFrame(), {}, None
    d0, d1 = window_period(chans, opts.window_weeks)
    end = d1 + pd.Timedelta(days=1)

    def mask(idx):
        return time_mask(idx, opts.window_start, opts.window_end) & (idx >= d0) & (idx < end)

    daily = daily_stats(wch, mask)
    overall = {}
    for c in wch:
        s = c.data[mask(c.data.index)]
        overall[c.label] = (s.mean(), s.min(), s.max(), int(s.count()))
    return daily, overall, (d0, d1)


# ---------------------------------------------------------------- VPD, degrés-jours, périodes
SOIL = re.compile(r"soil|\bsol\b|substrat", re.IGNORECASE)


def tetens(t, rh):
    """VPD (kPa) = 0.6108 * exp(17.27 T / (T + 237.3)) * (1 - RH / 100)."""
    return np.clip(0.6108 * np.exp(17.27 * t / (t + 237.3)) * (1 - rh / 100), 0, None)


def air_t_channels(chans):
    """Voies de température de l'air (les sondes de sol sont exclues)."""
    return [c for c in chans if c.family == "T" and not SOIL.search(c.variable)]


def vpd_series(chans):
    """{capteur: VPD (kPa) à chaque mesure} pour les capteurs ayant une température et une RH ; les deux voies
    sont appariées à l'horodatage le plus proche (tolérance : demi-pas de la voie la plus lente)."""
    out = {}
    air = air_t_channels(chans)
    for sensor in dict.fromkeys(c.sensor for c in chans):
        t = next((c for c in air if c.sensor == sensor), None)
        h = next((c for c in chans if c.sensor == sensor and c.family == "RH"), None)
        if t is None or h is None:
            continue
        steps = [c.data.index.to_series().diff().median() for c in (t, h)]
        if any(pd.isna(x) for x in steps):
            continue
        a = t.data.rename("t").rename_axis("ts").reset_index()
        b = h.data.rename("rh").rename_axis("ts").reset_index()
        m = pd.merge_asof(a, b, on="ts", direction="nearest", tolerance=max(steps) / 2).dropna().set_index("ts")
        if not m.empty:
            out[sensor] = tetens(m["t"], m["rh"])
    return out


def daily_vpd(vpd):
    return {k: v.groupby(v.index.normalize()).mean() for k, v in vpd.items()}


def period_stats(chans, periods, opts, vpd):
    """DataFrame (une ligne par période) ; colonnes MultiIndex (groupe, sous-colonne)."""
    rows = []
    for p in periods:
        row = {}
        for c in chans:
            s = c.data[(c.data.index >= p.start) & (c.data.index < p.stop)]
            for k, fn in (("Moy", "mean"), ("Min", "min"), ("Max", "max")):
                row[(c.label, k)] = getattr(s, fn)() if len(s) else float("nan")
        if opts.recap_vpd:
            for sensor, v in vpd.items():
                vs = v[(v.index >= p.start) & (v.index < p.stop)]
                row[(f"{sensor} VPD (kPa)", "Moy")] = vs.mean() if len(vs) else float("nan")
        if opts.recap_dj:
            for c in air_t_channels(chans):
                s = c.data[(c.data.index >= p.start) & (c.data.index < p.stop)]
                dj = s.groupby(s.index.normalize()).mean() - opts.dj_base
                row[(f"{c.label} DJ", "Σ DJ")] = (dj.clip(lower=0) if opts.dj_floor_zero else dj).sum() \
                    if len(s) else float("nan")
        rows.append(row)
    return pd.DataFrame(rows, index=[p.name for p in periods])
