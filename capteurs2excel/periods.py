"""Détection automatique de périodes (phases) sur toute la plage de mesure, et périodes manuelles."""
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .windows import split_levels


@dataclass
class Period:
    name: str
    start: pd.Timestamp  # jour (00:00)
    end: pd.Timestamp  # dernier jour inclus (00:00)

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def stop(self) -> pd.Timestamp:
        """Borne haute exclusive pour l'extraction des mesures."""
        return self.end + pd.Timedelta(days=1)


def manual_periods(rows):
    """[[nom, début, fin], ...] -> [Period] (lignes incomplètes ignorées)."""
    out = []
    for i, row in enumerate(rows, 1):
        name, a, b = (list(row) + ["", "", ""])[:3]
        if not str(a).strip() or not str(b).strip():
            continue
        out.append(Period(str(name).strip() or f"Période {i}", pd.Timestamp(a).normalize(),
                          pd.Timestamp(b).normalize()))
    return out


def _profile(s: pd.Series, block_h, nb):
    """Jours complets x tranches horaires, centr?s r?duits par l'amplitude (P5-P95) de la voie."""
    amp = np.percentile(s, 95) - np.percentile(s, 5)
    if amp <= 0:
        return None
    tab = s.groupby([s.index.normalize(), s.index.hour // block_h]).mean().unstack().reindex(columns=range(nb))
    tab = tab[tab.notna().all(axis=1)] / amp
    tab.columns = [f"{s.name}|{c}" for c in tab.columns]
    return tab


def detect_periods(series, block_h=3, min_days=2.0, sensitivity=0.08):
    """Phases de plusieurs jours o? le profil journalier des voies ne change pas.

    Chaque jour complet est d?crit, pour chaque voie, par ses moyennes par tranche de `block_h` h exprim?es en
    fraction de l'amplitude (P5-P95) de la voie ; la suite de jours est d?coup?e en paliers. Deux paliers voisins
    sont distincts si l'?cart de leurs profils d?passe `sensitivity`. Les p?riodes couvrent sans trou toute la
    plage de mesure.
    """
    series = [s.dropna().rename(i) for i, s in enumerate(series) if s.notna().any()]
    if not series:
        return []
    nb = 24 // block_h
    tabs = [t for t in (_profile(s, block_h, nb) for s in series) if t is not None]
    min_len = max(1, int(np.ceil(min_days)))
    if not tabs:
        return []
    tab = pd.concat(tabs, axis=1, join="inner")  # jours complets pour toutes les voies
    if len(tab) < 2 * min_len:
        return []
    y = tab.to_numpy(float)
    delta = sensitivity

    segs = []
    split_levels(y, 0, len(y), 2 * delta ** 2, 1, segs)

    def level(sg):
        return y[sg[0]:sg[1]].mean(axis=0)

    def dist(a, b):
        return float(np.linalg.norm(level(a) - level(b)))

    while len(segs) > 1:  # paliers trop courts (transitions) absorb?s par le voisin le plus proche
        short = [i for i, sg in enumerate(segs) if sg[1] - sg[0] < min_len]
        if not short:
            break
        i = min(short, key=lambda k: segs[k][1] - segs[k][0])
        j = min((k for k in (i - 1, i + 1) if 0 <= k < len(segs)), key=lambda k: dist(segs[k], segs[i]))
        segs[j] = [min(segs[i][0], segs[j][0]), max(segs[i][1], segs[j][1])]
        del segs[i]
    merged = True
    while merged and len(segs) > 1:
        merged = False
        for i in range(len(segs) - 1):
            if dist(segs[i], segs[i + 1]) < delta:
                segs[i] = [segs[i][0], segs[i + 1][1]]
                del segs[i + 1]
                merged = True
                break
    if len(segs) < 2:
        return []

    days = tab.index
    starts = [days[sg[0]] for sg in segs]
    starts[0] = min(s.index.min() for s in series).normalize()
    last = max(s.index.max() for s in series).normalize()
    return [Period(f"P?riode {i + 1}", a, (starts[i + 1] - pd.Timedelta(days=1)) if i + 1 < len(starts) else last)
            for i, a in enumerate(starts)]
