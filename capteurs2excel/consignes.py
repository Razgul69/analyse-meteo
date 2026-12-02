"""Consignes de l'expérimentation, par traitement : jour, nuit, pic journalier et transitions."""
import re
from dataclasses import asdict, dataclass, fields

import numpy as np
import pandas as pd

from .model import FAMILIES
from .options import parse_when

PHASES = ("Nuit", "Nuit→Jour", "Jour", "Montée", "Pic", "Descente", "Jour→Nuit")
_HHMM = re.compile(r"\d{1,2}:\d{2}")


@dataclass
class Setpoint:
    target: str = ""        # voie (« SN3 T ») ou famille (« Température ») : toutes les voies de la famille
    treatment: str = ""     # traitement concerné, vide = tous les capteurs
    day: float = 28.0
    night: float = 21.0
    day_start: str = "06:00"
    day_end: str = "18:00"
    dawn_hours: float = 0.0     # transition nuit -> jour, commence au début du jour
    dusk_hours: float = 0.0     # transition jour -> nuit, se termine à la fin du jour
    peak_on: bool = True
    peak: float = 39.0
    peak_start: str = "11:00"   # début du palier de pic
    peak_hours: float = 3.0     # durée du palier
    rise_hours: float = 2.0     # transition avant le palier
    fall_hours: float = 2.0     # transition après le palier
    start: str = ""             # validité, vide = toute la période
    end: str = ""

    @classmethod
    def from_dict(cls, d):
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in dict(d).items() if k in known})

    def to_dict(self):
        return asdict(self)

    def _day_length(self) -> float:
        return (_hours(self.day_end) - _hours(self.day_start)) % 24

    def errors(self):
        err = []
        if not self.target.strip():
            err.append("voie non renseignée")
        times_ok = True
        for name, label in (("day_start", "début du jour"), ("day_end", "fin du jour"),
                            ("peak_start", "début du pic")):
            if not _HHMM.fullmatch(str(getattr(self, name)).strip()):
                err.append(f"{label} : format attendu HH:MM")
                times_ok = False
        if self.dawn_hours < 0 or self.dusk_hours < 0:
            err.append("transitions jour / nuit : durées positives ou nulles attendues")
        elif times_ok and self.dawn_hours + self.dusk_hours > self._day_length():
            err.append("transitions jour / nuit : plus longues que le jour")
        if self.peak_on:
            if self.peak_hours <= 0:
                err.append("durée du pic : valeur positive attendue")
            if self.rise_hours < 0 or self.fall_hours < 0:
                err.append("transitions du pic : durées positives ou nulles attendues")
            if self.rise_hours + self.peak_hours + self.fall_hours > 24:
                err.append("pic et transitions : plus de 24 h au total")
        for name, label in (("start", "début de validité"), ("end", "fin de validité")):
            v = getattr(self, name).strip()
            if v:
                try:
                    parse_when(v)
                except ValueError:
                    err.append(f"{label} : date invalide (JJ/MM/AAAA)")
        return err

    def matches(self, chan, treatment="") -> bool:
        """`treatment` : traitement du capteur de la voie."""
        if self.treatment.strip() and self.treatment.strip().lower() != (treatment or "").strip().lower():
            return False
        t = self.target.strip().lower()
        return t in (chan.label.lower(), FAMILIES.get(chan.family, chan.family).lower())

    @property
    def name(self) -> str:
        return f"{self.treatment.strip()} – {self.target.strip()}" if self.treatment.strip() else self.target.strip()

    def summary(self, unit="") -> str:
        u = f" {unit}" if unit else ""
        s = f"jour {self.day:g}{u} ({self.day_start}–{self.day_end}), nuit {self.night:g}{u}"
        if self.dawn_hours or self.dusk_hours:
            s += f", transitions nuit→jour {self.dawn_hours:g} h et jour→nuit {self.dusk_hours:g} h"
        if self.peak_on:
            s += (f", pic {self.peak:g}{u} à {self.peak_start} pendant {self.peak_hours:g} h "
                  f"(montée {self.rise_hours:g} h, descente {self.fall_hours:g} h)")
        a, b = self.start.strip(), self.end.strip()
        if a or b:
            s += f", du {a} au {b}" if a and b else (f", à partir du {a}" if a else f", jusqu'au {b}")
        return s

    # ------------------------------------------------------------ calcul
    def _valid(self, index):
        ok = np.ones(len(index), dtype=bool)
        if self.start.strip():
            ok &= index >= parse_when(self.start)
        if self.end.strip():
            t1 = parse_when(self.end)
            if len(self.end.strip()) <= 10:
                t1 += pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
            ok &= index <= t1
        return ok

    def evaluate(self, index: pd.DatetimeIndex):
        """(consigne, phase) à chaque date ; NaN et '' hors de la période de validité."""
        h = (index.hour + index.minute / 60 + index.second / 3600).to_numpy(dtype=float)
        # heures écoulées depuis le début du jour, modulo 24 h (le jour peut passer minuit)
        d, length = (h - _hours(self.day_start)) % 24, self._day_length()
        is_day = d < length
        w = np.ones(len(h))
        dawn = is_day & (d < self.dawn_hours)
        dusk = is_day & (d > length - self.dusk_hours)
        if self.dawn_hours > 0:
            w[dawn] = d[dawn] / self.dawn_hours
        if self.dusk_hours > 0:
            w[dusk] = np.minimum(w[dusk], (length - d[dusk]) / self.dusk_hours)
        value = np.where(is_day, self.night + w * (self.day - self.night), self.night).astype(float)
        phase = np.where(is_day, "Jour", "Nuit").astype(object)
        phase[dawn], phase[dusk] = "Nuit→Jour", "Jour→Nuit"
        if self.peak_on:
            # heures écoulées depuis le début de la montée, modulo 24 h (un pic peut passer minuit)
            x = (h - (_hours(self.peak_start) - self.rise_hours)) % 24
            top, down = self.rise_hours + self.peak_hours, self.rise_hours + self.peak_hours + self.fall_hours
            w = np.zeros(len(h))
            rise, flat, fall = x < self.rise_hours, (x >= self.rise_hours) & (x <= top), (x > top) & (x < down)
            if self.rise_hours > 0:
                w[rise] = x[rise] / self.rise_hours
            w[flat] = 1.0
            if self.fall_hours > 0:
                w[fall] = (down - x[fall]) / self.fall_hours
            value = value + w * (self.peak - value)
            phase[rise & (w > 0)], phase[flat], phase[fall] = "Montée", "Pic", "Descente"
        ok = self._valid(index)
        value[~ok] = np.nan
        phase[~ok] = ""
        return value, phase


def _hours(hhmm: str) -> float:
    h, m = str(hhmm).strip().split(":")
    return int(h) + int(m) / 60


def active(opts):
    """Consignes de l'expérimentation à appliquer ([] si l'option est décochée)."""
    return [Setpoint.from_dict(d) for d in opts.setpoints] if opts.setpoints_enabled else []


def treatment_of(chan, opts) -> str:
    """Traitement du capteur de la voie ('' s'il n'en a pas)."""
    return str(opts.treatments.get(chan.sensor, "")).strip()


def evaluate_for(chan, opts, index=None):
    """(Series consigne, tableau des phases) pour une voie, None si aucune consigne ne la concerne.
    Priorité croissante : famille, famille d'un traitement, voie ; à priorité égale, la dernière ligne du tableau
    l'emporte."""
    treatment = treatment_of(chan, opts)
    sps = [sp for sp in active(opts) if sp.matches(chan, treatment)]
    if not sps:
        return None
    index = chan.data.index if index is None else index
    value = np.full(len(index), np.nan)
    phase = np.full(len(index), "", dtype=object)
    for sp in sorted(sps, key=lambda sp: (sp.target.strip().lower() == chan.label.lower(), bool(sp.treatment.strip()))):
        v, p = sp.evaluate(index)
        ok = ~np.isnan(v)
        value[ok], phase[ok] = v[ok], p[ok]
    if np.isnan(value).all():
        return None
    return pd.Series(value, index=index), phase


def plot_line(sp: pd.Series) -> pd.Series:
    """Consigne réduite aux points où sa pente change (elle est linéaire par morceaux) : tracé léger et exact."""
    if len(sp) < 3:
        return sp
    t = sp.index.as_unit("ns").asi8 / 1e9
    v = sp.to_numpy()
    slope = np.diff(v) / np.diff(t)
    keep = np.ones(len(v), dtype=bool)
    keep[1:-1] = ~(np.abs(slope[1:] - slope[:-1]) < 1e-12)
    return sp[keep]


def setpoint_stats(chans, opts):
    """Lignes (traitement, voie, famille, phase, consigne moyenne, mesure moyenne, écart moyen, écart absolu moyen,
    écart maximal, N) ; écart = mesure − consigne."""
    rows = []
    for c in chans:
        res = evaluate_for(c, opts)
        if res is None:
            continue
        sp, phase = res
        ok = sp.notna().to_numpy()
        diff = (c.data - sp).to_numpy()
        for name in PHASES + ("Ensemble",):
            m = ok if name == "Ensemble" else ok & (phase == name)
            if not m.any():
                continue
            d = diff[m]
            rows.append((treatment_of(c, opts), c.label, c.family, name, float(sp.to_numpy()[m].mean()),
                         float(c.data.to_numpy()[m].mean()), float(d.mean()), float(np.abs(d).mean()),
                         float(d[np.abs(d).argmax()]), int(m.sum())))
    return rows
