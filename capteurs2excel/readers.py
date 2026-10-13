"""Lecture et détection automatique des formats de fichiers capteurs."""
import io
import re
from pathlib import Path

import numpy as np
import pandas as pd

from .model import Channel, Source

SUPPORTED_EXT = (".txt", ".csv", ".xlsx")


class FormatError(ValueError):
    pass


# ---------------------------------------------------------------- utilitaires
def read_text(path: Path):
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc), enc.replace("-sig", "")
        except UnicodeDecodeError:
            continue
    raise FormatError("Encodage illisible")


def parse_dt(values: pd.Series) -> pd.Series:
    """Accepte ISO (AAAA-MM-JJ) et format français (JJ/MM/AAAA), avec ou sans secondes."""
    s = values.astype(str).str.strip().str.strip('"')
    sample = s.dropna().head(50)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
                "%d/%m/%y %H:%M:%S", "%d/%m/%y %H:%M", "%Y/%m/%d %H:%M:%S", "%d-%m-%Y %H:%M:%S",
                "%Y-%m-%dT%H:%M:%S"):
        if pd.to_datetime(sample, format=fmt, errors="coerce").notna().mean() > 0.9:
            return pd.to_datetime(s, format=fmt, errors="coerce")
    dayfirst = bool(sample.str.match(r"^\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}").mean() > 0.5)
    return pd.to_datetime(s, dayfirst=dayfirst, errors="coerce", format="mixed")


_NUM_RE = re.compile(r"^\s*([+-]?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?)\s*(.*?)\s*$")


def to_num(values: pd.Series, decimal_comma=False):
    """Convertit en float ; renvoie aussi l'unité collée aux valeurs (ex. '+13,5°C' -> 13.5, '°C')."""
    s = values.astype(str).str.strip().str.strip('"')
    m = s.str.extract(_NUM_RE)
    num = m[0]
    if decimal_comma or num.str.contains(",", na=False).any():
        num = num.str.replace(",", ".", regex=False)
    out = pd.to_numeric(num, errors="coerce")
    suffix = m[1].dropna()
    suffix = suffix[suffix != ""]
    unit = suffix.mode().iat[0] if len(suffix) else ""
    return out, unit


def make_series(ts: pd.Series, values: pd.Series) -> pd.Series:
    s = pd.Series(np.asarray(values, dtype=float), index=pd.DatetimeIndex(ts))
    s = s[s.index.notna() & s.notna()]
    s = s.groupby(level=0).mean().sort_index()
    s.index.name = None
    return s


def sensor_name(raw: str, fallback: str) -> str:
    raw = (raw or "").strip().strip('"')
    if not raw:
        return fallback
    return raw.upper() if re.fullmatch(r"sn\s*\d+", raw, re.I) else raw


UNIT_FAMILY = [
    (r"°\s*c|deg\s*c|celsius|°f|fahrenheit", "T"),
    (r"%\s*rh|^%$|%hr", "RH"),
    (r"ppm", "CO2"),
    (r"hpa|mbar|kpa|^pa$", "P"),
    (r"µe|µmol|umol|w/m|lux|klux", "PAR"),
]
NAME_FAMILY = [
    (r"dew|ros[ée]e", "DEW"),
    (r"co2|carbon", "CO2"),
    (r"hygro|humid|\brh\b|^rh|hr\b", "RH"),
    (r"temp|t°c|\bt\b|ptemp|air|sol", "T"),
    (r"press", "P"),
    (r"radiation|rayonnement|par\b|lumi|solaire", "PAR"),
]


def guess_family(name: str, unit: str) -> str:
    n = name.lower()
    for pat, fam in NAME_FAMILY[:1]:
        if re.search(pat, n):
            return fam
    u = (unit or "").lower()
    for pat, fam in UNIT_FAMILY:
        if u and re.search(pat, u):
            return fam
    for pat, fam in NAME_FAMILY[1:]:
        if re.search(pat, n):
            return fam
    return "OTHER"


def clean_unit(unit: str) -> str:
    u = (unit or "").strip()
    return {"Deg C": "°C", "degC": "°C", "%rh": "%", "%RH": "%", "µE": "µmol/m²/s"}.get(u, u)


# ---------------------------------------------------------------- détection
def detect(lines, path: Path) -> str:
    head = "\n".join(lines[:5])
    first = lines[0] if lines else ""
    if "Hansatech" in head or "Pocket PEA" in head:
        raise FormatError("Fichier Hansatech Pocket PEA (fluorescence) : ce n'est pas un capteur d'ambiance.")
    if re.search(r"LI-6800|\[Header\]|SysConst|OpenVersion", head):
        raise FormatError("Fichier LI-COR 6800 : non pris en charge.")
    if first.lstrip('"').startswith("TOA5"):
        return "campbell"
    if first.startswith("CO2 ppm"):
        return "co2"
    if re.search(r",\s*Time\s*,\s*(Celsius|Fahrenheit|Humidity|CO2)", first, re.I):
        return "easylog"
    if "UNIX time" in first:
        return "yocto"
    return "generic"


def load(path) -> Source:
    path = Path(path)
    if path.suffix.lower() not in SUPPORTED_EXT:
        raise FormatError(f"Extension non prise en charge : {path.suffix}")
    if path.suffix.lower() == ".xlsx":
        return _read_xlsx(path)
    text, enc = read_text(path)
    lines = text.splitlines()
    if not any(l.strip() for l in lines):
        raise FormatError("Fichier vide")
    fmt = detect(lines, path)
    reader = {"campbell": _read_campbell, "co2": _read_co2, "easylog": _read_easylog,
              "yocto": _read_yocto, "generic": _read_generic}[fmt]
    src = reader(path, text, lines)
    src.encoding = enc
    src.channels = [c for c in src.channels if len(c.data)]
    if not src.channels:
        raise FormatError(f"Aucune donnée exploitable (format détecté : {fmt}).")
    return src


# ---------------------------------------------------------------- EasyLog (Lascar)
def _read_easylog(path, text, lines):
    header = [h.strip() for h in lines[0].split(",")]
    sensor = sensor_name(header[0], path.stem)
    ncol = len(header)
    df = pd.read_csv(io.StringIO(text), header=None, skiprows=1, names=range(ncol),
                     dtype=str, on_bad_lines="skip", skip_blank_lines=True)
    t_col = next(i for i, h in enumerate(header) if h.lower() == "time")
    ts = parse_dt(df[t_col])
    serial = ""
    src = Source(path, "EasyLog", "", len(df))
    for i, h in enumerate(header):
        if i in (0, t_col):
            continue
        if h.lower().startswith("serial"):
            vals = df[i].dropna()
            serial = vals.iat[0].strip() if len(vals) else ""
            continue
        unit_m = re.search(r"\((.*?)\)", h)
        unit = clean_unit(unit_m.group(1) if unit_m else "")
        vals = pd.to_numeric(df[i], errors="coerce")
        name = h.lower()
        if name.startswith("fahrenheit"):
            vals, unit = (vals - 32) * 5 / 9, "°C"
        if name.startswith(("celsius", "fahrenheit")):
            var, fam = "T", "T"
        elif name.startswith("humidity"):
            var, fam = "RH", "RH"
        elif name.startswith("dew"):
            var, fam = "Point de rosée", "DEW"
        elif name.startswith("co2"):
            var, fam = "CO2", "CO2"
        else:
            var, fam = re.sub(r"\(.*?\)", "", h).strip(), guess_family(h, unit)
        src.channels.append(Channel(path.name, "EasyLog", sensor, var, unit, fam, make_series(ts, vals),
                                    include=fam != "DEW"))
    for c in src.channels:
        c.serial = serial
    src.meta = {"Nom logger": header[0], "N° série": serial}
    return src


# ---------------------------------------------------------------- trames CO2 (2 capteurs, RAW / MOY)
def _read_co2(path, text, lines):
    sep = "\t" if "\t" in lines[0] else ","
    names = ["ts", "sid", "co2", "t", "rh", "flag", "cnt"]
    df = pd.read_csv(io.StringIO(text), sep=sep, header=None, skiprows=1, usecols=range(7), names=names,
                     dtype=str, on_bad_lines="skip", skip_blank_lines=True)
    df = df.dropna(subset=["ts", "sid"])
    df["ts"] = parse_dt(df["ts"])
    df["flag"] = df["flag"].str.strip().str.upper()
    n_before = len(df)
    df = df.drop_duplicates(subset=["sid", "flag", "cnt", "ts"])
    src = Source(path, "Trames CO2", "", n_before)
    if n_before - len(df):
        src.warnings.append(f"{n_before - len(df)} lignes en double supprimées (fichier cumulatif).")
    if not df["ts"].is_monotonic_increasing:
        src.warnings.append("Lignes non chronologiques : données triées.")
    for sid, g in df.groupby("sid", sort=True):
        sensor = f"CO2-{sid.strip()}"
        for flag, suffix in (("RAW", ""), ("MOY", " moy30")):
            gg = g[g["flag"] == flag]
            if gg.empty:
                continue
            for col, var, unit, fam in (("co2", "CO2", "ppm", "CO2"), ("t", "T", "°C", "T"), ("rh", "RH", "%", "RH")):
                src.channels.append(Channel(path.name, "Trames CO2", sensor, var + suffix, unit, fam,
                                            make_series(gg["ts"], pd.to_numeric(gg[col], errors="coerce")),
                                            include=flag == "RAW"))
    return src


# ---------------------------------------------------------------- Campbell TOA5 (natif ou ré-enregistré par Excel)
def _split(line, sep):
    return [f.strip().strip('"') for f in line.split(sep)]


CAMPBELL_VARS = {"air": "T air", "sol1": "T sol1", "sol2": "T sol2", "ptemp_c": "T panneau", "ptemp": "T panneau",
                 "batt_volt": "Batterie"}


def _read_campbell(path, text, lines):
    sep = "\t" if "\t" in lines[0] else ","
    meta = _split(lines[0], sep)
    station = meta[1] if len(meta) > 1 else path.stem
    header = _split(lines[1], sep)
    units = _split(lines[2], sep) + [""] * len(header)
    header = [h if h else f"_vide{i}" for i, h in enumerate(header)]
    df = pd.read_csv(io.StringIO("\n".join(lines[4:])), sep=sep, header=None, names=header, dtype=str,
                     quotechar='"', na_values=["NAN", "nan", ""], on_bad_lines="skip", index_col=False)
    ts = parse_dt(df["TIMESTAMP"])
    src = Source(path, "Campbell TOA5", "", len(df))
    src.meta = {"Station": station, "Modèle": meta[2] if len(meta) > 2 else "",
                "N° série": meta[3] if len(meta) > 3 else "", "Programme": meta[5] if len(meta) > 5 else "",
                "Table": meta[7] if len(meta) > 7 else ""}
    if "RECORD" in df and pd.to_numeric(df["RECORD"], errors="coerce").diff().lt(0).any():
        src.warnings.append("Compteur RECORD remis à zéro (rechargement du programme).")
    for i, col in enumerate(header):
        if col in ("TIMESTAMP", "RECORD") or col.startswith("_vide"):
            continue
        vals, _ = to_num(df[col])
        if vals.notna().sum() == 0:
            continue
        unit = clean_unit(units[i])
        m = re.match(r"(SN\d+)_(.+)", col, re.I)
        sensor, var = (m.group(1).upper(), m.group(2)) if m else (station, col)
        stat = re.search(r"_(Avg|Max|Min|Std|Tot)$", var, re.I)
        var = re.sub(r"_(Avg|Max|Min|Std|Tot)$", "", var, flags=re.I)
        var = CAMPBELL_VARS.get(var.lower(), var)
        if stat and stat.group(1).lower() != "avg":
            var += f" {stat.group(1).lower()}"
        fam = guess_family(var, unit)
        include = "panneau" not in var and "Batterie" not in var
        src.channels.append(Channel(path.name, "Campbell TOA5", sensor, var, unit, fam, make_series(ts, vals),
                                    include=include, serial=src.meta["N° série"]))
    return src


# ---------------------------------------------------------------- Yoctopuce (export CSV / XLSX)
YOCTO_QTY = {"carbondioxide": ("CO2", "ppm", "CO2"), "humidity": ("RH", "%", "RH"),
             "temperature": ("T", "°C", "T"), "pressure": ("P", "hPa", "P"), "lightsensor": ("Lumière", "lx", "PAR")}


def _yocto_from_df(path, df, fmt_name="Yocto"):
    src = Source(path, fmt_name, "", len(df))
    if "UNIX time" in df:
        unix = pd.to_numeric(df["UNIX time"], errors="coerce")
        ts = pd.to_datetime(unix, unit="s", utc=True).dt.tz_convert("Europe/Paris").dt.tz_localize(None)
    else:
        ts = parse_dt(df.iloc[:, 0])
    if ts.notna().any() and ts.dropna().iloc[0].year < 2000:
        src.warnings.append("Horloge du Yocto non synchronisée (dates en 1970) : horodatage inexploitable tel quel.")
    for col in df.columns:
        if col in ("UNIX time", "ISO time", "Local time"):
            continue
        name = str(col)
        prefix, _, rest = name.rpartition(".")
        parts = rest.split()
        qty = parts[0] if parts else rest
        stat = parts[1].lower() if len(parts) > 1 else "avg"
        var, unit, fam = YOCTO_QTY.get(qty.lower(), (qty, "", guess_family(qty, "")))
        if stat != "avg":
            var += f" {stat}"
        vals, _ = to_num(df[col])
        src.channels.append(Channel(path.name, fmt_name, prefix or "Yocto", var, unit, fam, make_series(ts, vals),
                                    include=stat == "avg"))
    return src


def _read_yocto(path, text, lines):
    sep = max((";", ",", "\t"), key=lines[0].count)
    df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str, on_bad_lines="skip")
    return _yocto_from_df(path, df)


def _read_xlsx(path):
    df = pd.read_excel(path, dtype=str)
    if "UNIX time" in df.columns:
        src = _yocto_from_df(path, df)
    else:
        src = _generic_from_df(path, df, title="", fmt_name="Tableur")
    src.encoding = "xlsx"
    src.channels = [c for c in src.channels if len(c.data)]
    if not src.channels:
        raise FormatError("Aucune donnée exploitable dans le classeur.")
    return src


# ---------------------------------------------------------------- générique (CSV/TXT avec colonne date)
_TIME_HDR = re.compile(r"date|time|heure|timestamp|horodat", re.I)


def _read_generic(path, text, lines):
    hdr_idx = next((i for i, l in enumerate(lines[:15]) if _TIME_HDR.search(l) and
                    max(l.count(s) for s in (";", ",", "\t")) >= 1), None)
    if hdr_idx is None:
        raise FormatError("Format non reconnu : aucune colonne date/heure trouvée.")
    hdr = lines[hdr_idx]
    sep = max((";", "\t", ","), key=hdr.count)
    title = " ".join(f.strip() for l in lines[:hdr_idx] for f in l.split(sep) if f.strip())
    df = pd.read_csv(io.StringIO("\n".join(lines[hdr_idx:])), sep=sep, dtype=str, on_bad_lines="skip",
                     skip_blank_lines=True, index_col=False)
    fmt_name = "Climat serre" if title.lower().startswith("serre") else "CSV générique"
    return _generic_from_df(path, df, title, fmt_name, decimal_comma=sep != ",")


def _generic_from_df(path, df, title, fmt_name, decimal_comma=False):
    df = df.loc[:, [c for c in df.columns if not str(c).startswith("Unnamed")]]
    cols = [str(c) for c in df.columns]
    df.columns = cols
    low = [c.lower() for c in cols]
    used = []
    if "date" in low and any(c in low for c in ("heure", "time", "hour")):
        dcol = cols[low.index("date")]
        hcol = cols[next(i for i, c in enumerate(low) if c in ("heure", "time", "hour"))]
        ts = parse_dt(df[dcol].astype(str) + " " + df[hcol].astype(str))
        used = [dcol, hcol]
    else:
        ts = None
        for c in cols:
            cand = parse_dt(df[c])
            if cand.notna().mean() > 0.8:
                ts, used = cand, [c]
                break
        if ts is None:
            raise FormatError("Format non reconnu : aucune colonne date/heure exploitable.")
    src = Source(path, fmt_name, "", len(df))
    if title:
        src.meta["Titre"] = title
    default_sensor = title or path.stem
    for c in cols:
        if c in used:
            continue
        vals, val_unit = to_num(df[c], decimal_comma)
        if vals.notna().mean() < 0.5:
            continue
        hdr_unit = re.search(r"\(([^)]*)\)\s*$", c)
        unit = clean_unit(hdr_unit.group(1) if hdr_unit else val_unit)
        name = re.sub(r"\([^)]*\)\s*$", "", c).strip()
        if ", " in name:
            sensor, var = (p.strip() for p in name.split(", ", 1))
        else:
            sensor, var = default_sensor, name
        src.channels.append(Channel(path.name, fmt_name, sensor, var, unit, guess_family(var, unit),
                                    make_series(ts, vals)))
    return src
