"""Détection automatique de plages horaires stables sur le profil journalier médian d'une voie."""
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .processing import time_mask, tod_seconds


@dataclass
class Window:
    start: str
    end: str
    hours: float
    mean: float
    vmin: float
    vmax: float
    n: int
    contrast: float
    chosen: bool = False


def _hhmm(minutes: int) -> str:
    minutes %= 1440
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def split_levels(y, lo, hi, pen, min_piece, out):
    """Segmentation binaire (y 1D ou n x k) : coupe tant que le gain de variance dépasse `pen`."""
    n = hi - lo
    if n >= 2 * min_piece:
        seg = y[lo:hi]
        c, c2 = np.cumsum(seg, axis=0), np.cumsum(seg ** 2, axis=0)
        total = np.sum(c2[-1] - c[-1] ** 2 / n)
        best_k, best_gain = None, 0.0
        for k in range(min_piece, n - min_piece + 1):
            left = np.sum(c2[k - 1] - c[k - 1] ** 2 / k)
            right = np.sum((c2[-1] - c2[k - 1]) - (c[-1] - c[k - 1]) ** 2 / (n - k))
            gain = total - left - right
            if gain > best_gain:
                best_gain, best_k = gain, k
        if best_k is not None and best_gain > pen:
            split_levels(y, lo, lo + best_k, pen, min_piece, out)
            split_levels(y, lo + best_k, hi, pen, min_piece, out)
            return
    out.append([lo, hi])


def detect_windows(s: pd.Series, bin_min=15, min_hours=1.5, sensitivity=0.08):
    """Plages horaires où la valeur est stable d'un jour à l'autre (hors transitions).

    Le profil médian par tranche de `bin_min` min est découpé en paliers ; un palier est retenu s'il dure au
    moins `min_hours`. `sensitivity` est la fraction de l'amplitude du profil (P5-P95) à partir de laquelle
    deux niveaux sont jugés différents. La plage la plus éloignée du niveau médian du profil est marquée `chosen`.
    """
    s = s.dropna()
    nb = 1440 // bin_min
    if s.empty:
        return []
    bins = np.asarray(tod_seconds(s.index) // (bin_min * 60), dtype=int)
    prof = s.groupby(bins).median().reindex(range(nb))
    if prof.notna().sum() < 0.6 * nb:
        return []
    y = prof.interpolate(limit_direction="both").to_numpy(float)
    amp = np.percentile(y, 95) - np.percentile(y, 5)
    if amp <= 0:
        return []
    delta = sensitivity * amp
    min_len = max(2, int(round(min_hours * 60 / bin_min)))

    # on démarre à la plus forte marche du profil : aucun palier n'est coupé par minuit
    jump = int(np.argmax(np.abs(np.diff(np.r_[y, y[0]])))) + 1
    yr = np.roll(y, -jump)

    segs = []
    split_levels(yr, 0, nb, 2 * delta ** 2, 2, segs)

    def level(sg):
        return yr[sg[0]:sg[1]].mean()

    while len(segs) > 1:  # les segments trop courts (rampes) sont absorbés par le voisin le plus proche
        short = [i for i, sg in enumerate(segs) if sg[1] - sg[0] < min_len]
        if not short:
            break
        i = min(short, key=lambda k: segs[k][1] - segs[k][0])
        j = min((k for k in (i - 1, i + 1) if 0 <= k < len(segs)), key=lambda k: abs(level(segs[k]) - level(segs[i])))
        segs[j] = [min(segs[i][0], segs[j][0]), max(segs[i][1], segs[j][1])]
        del segs[i]
    merged = True
    while merged and len(segs) > 1:
        merged = False
        for i in range(len(segs) - 1):
            if abs(level(segs[i]) - level(segs[i + 1])) < delta:
                segs[i] = [segs[i][0], segs[i + 1][1]]
                del segs[i + 1]
                merged = True
                break
    if len(segs) < 2:
        return []

    median_level = float(np.median(y))
    out = []
    for lo, hi in segs:
        med = float(np.median(yr[lo:hi]))  # écarte les bords de rampe encore dans le palier
        while hi - lo > min_len and abs(yr[lo] - med) > delta:
            lo += 1
        while hi - lo > min_len and abs(yr[hi - 1] - med) > delta:
            hi -= 1
        if hi - lo < min_len:
            continue
        start, end = (lo + jump) * bin_min, (hi + jump) * bin_min
        vals = s[time_mask(s.index, _hhmm(start), _hhmm(end))]
        if vals.empty:
            continue
        out.append(Window(_hhmm(start), _hhmm(end), (hi - lo) * bin_min / 60, float(vals.mean()), float(vals.min()),
                          float(vals.max()), int(vals.count()), abs(float(yr[lo:hi].mean()) - median_level)))
    out.sort(key=lambda w: (int(w.start[:2]) * 60 + int(w.start[3:])))
    if out:
        max(out, key=lambda w: w.contrast).chosen = True
    return out


def pick_channel(chans, label, families):
    """Voie utilisée pour une détection : choix explicite, sinon première voie des familles indiquées."""
    for c in chans:
        if label and c.label == label:
            return c
    for c in chans:
        if c.family in families:
            return c
    return chans[0] if chans else None
