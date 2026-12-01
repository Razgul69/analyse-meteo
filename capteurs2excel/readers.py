"""Lecture et détection automatique des formats de fichiers capteurs."""
import datetime as dt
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
    # un nombre suivi d'autres chiffres est une date ou une heure (2026-09-07, 18:17), pas une mesure
    num = m[0].mask(m[1].str.contains(r"^[-/.:]?\s*\d|:", na=False))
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


# signe « degré » tel qu'il ressort des fichiers mal encodés ou ré-enregistrés par Excel (ｰC, ?C, ºC…)
_DEGREE = r"(?:Â?[°ºｰ˚\ufffd?]|deg(?:r[ée]e?s?)?\.?)"
_UNIT_ALIASES = {"%rh": "%", "%hr": "%", "rh%": "%", "hr%": "%", "celsius": "°C", "fahrenheit": "°F",
                 "µe": "µmol/m²/s", "ue": "µmol/m²/s", "umol/m^2/s": "µmol/m²/s", "umol/m2/s": "µmol/m²/s",
                 "µmol/m^2/s": "µmol/m²/s", "µmol/m2/s": "µmol/m²/s", "w/m2": "W/m²", "w/m^2": "W/m²"}


def clean_unit(unit: str) -> str:
    u = (unit or "").strip()
    m = re.fullmatch(_DEGREE + r"\s*([CFK])", u, re.I)
    if m:
        return "°" + m.group(1).upper()
    return _UNIT_ALIASES.get(u.lower().replace(" ", ""), u)


_UNIT_RE = re.compile(
    r"^(?:" + _DEGREE + r"\s*[cfk]|celsius|fahrenheit|kelvin"
    r"|%(?:\s*(?:rh|hr|vol|v/v|sat))?|pp[mb]v?"
    r"|[hk]?pa|m?bar|atm|psi|volts?|amps?|watts?|mv|ma|kw|k?wh|ohms?|hz|[µu]e|k?lux|lx"
    r"|(?:[µum]?mol|[mk]?j|k?w|[mk]?g|m?l|mm|c?m3)\s*[/.]\s*[a-z0-9²³^/.()\- ]{1,14}"
    r"|m/s|km/h|mm|cm|[mµu]s/cm|ds/m|ph|kg|ts|rn)$", re.I)
_STAT_RE = re.compile(r"^(?:avg|smp|min|max|tot|std|sum|moy|med)$", re.I)
# unité en fin d'en-tête : symbole collé au nom (T°C, HR%) ou abréviation séparée du nom (CO2 ppm)
_HDR_SYMBOL = re.compile(r"^(.*?)[\s_,;:\-]*([°ºｰ˚]\s?[CFK]|%\s?(?:rh|hr)?)$", re.I)
_HDR_ABBR = re.compile(r"^(.*?)[\s_,;:\-]+(deg\s?[CFK]|pp[mb]|[hk]Pa|mbar|[µu]mol/m\^?[²2]/s|W/m\^?[²2]|k?lux)$",
                       re.I)
_COUNTER_HDR = re.compile(r"^(?:record|rec\.?|n°|no\.?|#|index|idx)$", re.I)


def is_unit(text) -> bool:
    return isinstance(text, str) and bool(_UNIT_RE.match(text.strip()))


def split_header(header: str):
    """'Temp (°C)' -> ('Temp', '°C', '') ; 'SN1 HR%' -> ('SN1 HR', '', '%') : (nom, unité sûre, unité probable)."""
    h = header.strip()
    m = re.search(r"[(\[]([^)\]]*)[)\]]\s*$", h)
    if m:
        return h[:m.start()].strip(), m.group(1).strip(), ""
    if is_unit(h):
        return "", "", h
    m = _HDR_SYMBOL.match(h) or _HDR_ABBR.match(h)
    if m:
        return m.group(1).strip(), "", m.group(2).strip()
    return h, "", ""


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
    if re.search(r"[,;\t]\s*Time\s*[,;\t]\s*(Celsius|Fahrenheit|Humidity|CO2)", first, re.I):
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
    # séparateur tabulation ou point-virgule : fichier ré-enregistré par Excel
    sep = max((",", "\t", ";"), key=lines[0].count)
    header = [h.strip() for h in lines[0].split(sep)]
    df = pd.read_csv(io.StringIO(text), sep=sep, header=None, skiprows=1, names=range(len(header)),
                     dtype=str, on_bad_lines="skip", skip_blank_lines=True)
    return _easylog_from_table(path, header, df, decimal_comma=sep != ",")


def _is_easylog(header) -> bool:
    return len(header) > 2 and header[1].lower() == "time" and \
        bool(re.match(r"celsius|fahrenheit|humidity|co2", header[2], re.I))


def _easylog_from_table(path, header, df, decimal_comma=False):
    """header : cellules de la première ligne ; df : lignes suivantes (chaînes), colonnes dans le même ordre."""
    sensor = sensor_name(header[0], path.stem)
    t_col = next(i for i, h in enumerate(header) if h.lower() == "time")
    ts = parse_dt(df.iloc[:, t_col])
    serial = ""
    src = Source(path, "EasyLog", "", len(df))
    for i, h in enumerate(header):
        if i in (0, t_col) or not h:
            continue
        col = df.iloc[:, i]
        if h.lower().startswith("serial"):
            vals = col.dropna()
            serial = vals.iat[0].strip() if len(vals) else ""
            continue
        unit_m = re.search(r"\((.*?)\)", h)
        unit = clean_unit(unit_m.group(1) if unit_m else "")
        vals = pd.to_numeric(col.str.replace(",", ".", regex=False) if decimal_comma else col, errors="coerce")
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
    """Premier onglet du classeur : tableau EasyLog, Yocto ou quelconque."""
    raw = pd.read_excel(path, header=None, dtype=object)
    table = _clean_table(raw.apply(lambda col: col.map(_cell)))
    if table.empty:
        raise FormatError("Aucune donnée exploitable dans le classeur.")
    head = [v if isinstance(v, str) else "" for v in table.iloc[0]]
    if "UNIX time" in head:
        src = _yocto_from_df(path, pd.read_excel(path, dtype=str))
    elif _is_easylog(head):
        src = _easylog_from_table(path, head, table.iloc[1:], decimal_comma=True)
    else:
        src = _generic_from_table(path, table, "Tableur")
    src.encoding = "xlsx"
    src.channels = [c for c in src.channels if len(c.data)]
    if not src.channels:
        raise FormatError("Aucune donnée exploitable dans le classeur.")
    return src


def _cell(v):
    """Cellule de classeur -> chaîne (None si vide) ; les dates sont écrites dans un format lu par parse_dt."""
    if v is None or v is pd.NaT:
        return None
    if isinstance(v, float):
        return None if v != v else repr(float(v))
    if isinstance(v, dt.datetime):
        ts = pd.Timestamp(v)
        near = ts.round("s")
        # Excel stocke les dates en fraction de jour : 18:17:12 peut ressortir 18:17:11.999
        if abs(ts - near) <= pd.Timedelta(milliseconds=2):
            return near.strftime("%Y-%m-%d %H:%M:%S")
        return ts.strftime("%Y-%m-%d %H:%M:%S.%f")
    if isinstance(v, dt.time):
        return v.strftime("%H:%M:%S")
    if isinstance(v, dt.date):
        return v.isoformat()
    return str(v).strip() or None


def _clean_table(table):
    """Retire les lignes et colonnes vides ; colonnes numérotées 0..n-1, lignes 0..m-1."""
    table = table.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)
    table.columns = range(table.shape[1])
    return table


# ---------------------------------------------------------------- générique (tableau avec colonne date)
_TIME_HDR = re.compile(r"date|time|heure|timestamp|horodat", re.I)
_DATE_PAT = r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}"
_TIME_PAT = r"\d{1,2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?"
_RE_DATETIME = re.compile(rf"^{_DATE_PAT}[ T]+{_TIME_PAT}$")
_RE_DATE = re.compile(rf"^({_DATE_PAT})(?:[ T]+00:00(?::00(?:[.,]0+)?)?)?$")
_RE_TIME = re.compile(rf"^{_TIME_PAT}$")
MAX_HEADER_ROWS = 30


def _read_generic(path, text, lines):
    seps = (";", "\t", ",")
    head = lines[:MAX_HEADER_ROWS]
    hdr = next((l for l in head if _TIME_HDR.search(l) and max(l.count(s) for s in seps) >= 1), None)
    if hdr is not None:
        sep = max(seps, key=hdr.count)
    else:
        sep = max(seps, key=lambda s: sorted(l.count(s) for l in head)[len(head) // 2])
        if not any(sep in l for l in head):
            raise FormatError("Format non reconnu : aucune colonne date/heure trouvée.")
    ncol = max(l.count(sep) for l in lines[:500]) + 1
    table = pd.read_csv(io.StringIO(text), sep=sep, header=None, names=range(ncol), dtype=str,
                        on_bad_lines="skip", skip_blank_lines=True, index_col=False)
    table = _clean_table(table.apply(lambda c: c.str.strip().str.strip('"').replace("", np.nan)))
    return _generic_from_table(path, table, "CSV générique", decimal_comma=sep != ",")


def _time_kind(col):
    """('datetime' | 'date' | 'time' | None, première ligne de données) pour une colonne de chaînes."""
    s = col.dropna().astype(str)
    if s.empty:
        return None, None
    date, time = s.str.match(_RE_DATE), s.str.match(_RE_TIME)
    stamp = date | s.str.match(_RE_DATETIME)
    hit = stamp | time
    if not hit.any():
        return None, None
    first = hit.idxmax()
    for kind, ok in (("date", date), ("datetime", stamp), ("time", time)):
        if ok.loc[first:].mean() >= 0.8:
            return kind, first
    return None, None


def _timestamps(table):
    """(horodatage des lignes de données, colonnes de date à ne pas lire comme mesures, première ligne de données)."""
    kinds = {j: _time_kind(table[j]) for j in table.columns}
    stamps, dates, times = ([j for j in table.columns if kinds[j][0] == k] for k in ("datetime", "date", "time"))
    skip = stamps + dates + times
    if stamps:
        start = kinds[stamps[0]][1]
        return parse_dt(table[stamps[0]].iloc[start:]), skip, start
    if dates:
        d = dates[0]
        h = next((j for j in times if j > d), times[0] if times else None)
        start = kinds[d][1] if h is None else max(kinds[d][1], kinds[h][1])
        day = table[d].iloc[start:].astype(str).str.extract(_RE_DATE)[0]
        return parse_dt(day if h is None else day + " " + table[h].iloc[start:].astype(str)), skip, start
    # dates dans un format inhabituel : la ligne d'intitulés est repérée par son libellé
    hdr = next((i for i in range(min(len(table), MAX_HEADER_ROWS))
                if table.iloc[i].astype(str).str.contains(_TIME_HDR).any()), 0)
    data = table.iloc[hdr + 1:]
    for j in table.columns:
        if pd.to_numeric(data[j], errors="coerce").notna().mean() > 0.5:
            continue
        cand = parse_dt(data[j])
        if cand.notna().mean() > 0.8:
            return cand, [j], hdr + 1
    raise FormatError("Format non reconnu : aucune colonne date/heure exploitable.")


def _spread(row):
    """Cellule d'en-tête fusionnée : son texte vaut pour les colonnes vides situées à sa droite."""
    out, last = [], ""
    for v in row:
        last = v if isinstance(v, str) and not re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", v) else last
        out.append(last)
    return out


def _is_counter(vals) -> bool:
    """Numérotation des lignes : entiers qui partent de 0 ou 1 et augmentent de 1 en 1."""
    v = vals.dropna()
    return len(v) > 2 and v.iloc[0] in (0, 1) and bool((v % 1 == 0).all()) and (v.diff().dropna() == 1).mean() >= 0.9


def _generic_from_table(path, table, fmt_name, decimal_comma=False):
    """Tableau de chaînes sans en-tête fixe : la ligne d'intitulés et la ligne d'unités sont cherchées dans les
    lignes situées au-dessus des données, quel que soit leur rang."""
    ts, skip, start = _timestamps(table)
    if start > MAX_HEADER_ROWS:
        raise FormatError(f"Format non reconnu : les mesures doivent commencer dans les {MAX_HEADER_ROWS} "
                          "premières lignes.")
    data = table.iloc[start:]
    pre = table.iloc[max(0, start - 8):start]
    vcols = [j for j in table.columns if j not in skip]
    filled = [i for i in pre.index if pre.loc[i, vcols].notna().any()]

    unit_row = None
    if len(filled) > 1:
        unit_row = next((i for i in reversed(filled) if pre.loc[i, vcols].dropna().map(is_unit).mean() >= 0.5), None)

    def n_names(i):
        return sum(not is_unit(v) and not _STAT_RE.match(v) for v in pre.loc[i, vcols].dropna())

    cands = [i for i in filled if i != unit_row]
    name_row = max(cands, key=lambda i: (n_names(i), i)) if cands else None
    above = [i for i in range(start) if (name_row is None or i < name_row) and i != unit_row]
    # titre : lignes d'une seule cellule au-dessus des intitulés
    title = " ".join(row.iloc[0] for row in (table.loc[i].dropna() for i in above) if len(row) == 1)
    if fmt_name == "CSV générique" and title.lower().startswith("serre"):
        fmt_name = "Climat serre"

    src = Source(path, fmt_name, "", len(data))
    if title:
        src.meta["Titre"] = title
    default_sensor = title or path.stem
    found = []
    for j in vcols:
        hdr = pre.at[name_row, j] if name_row is not None else f"Colonne {j + 1}"
        if not isinstance(hdr, str) or _COUNTER_HDR.match(hdr):
            continue
        vals, val_unit = to_num(data[j], decimal_comma)
        if vals.notna().mean() < 0.5 or _is_counter(vals):
            continue
        name, sure, likely = split_header(hdr)
        row_unit = pre.at[unit_row, j] if unit_row is not None and isinstance(pre.at[unit_row, j], str) else ""
        unit = clean_unit(sure or row_unit or likely or val_unit)
        name = name or unit or hdr
        m = re.match(r"(SN\s?\d+)[\s_]+(.+)", name, re.I)
        if ", " in name:
            sensor, var = (p.strip() for p in name.split(", ", 1))
        elif m:
            sensor, var = m.group(1).upper().replace(" ", ""), m.group(2)
        else:
            sensor, var = default_sensor, name
        found.append([j, sensor, var, unit, vals])

    # même intitulé dans plusieurs blocs de colonnes : le capteur est lu dans les lignes de regroupement
    groups = [_spread(table.loc[i]) for i in above if i in pre.index]
    label = {j: " ".join(dict.fromkeys(g[j] for g in groups if g[j])) for j in vcols}
    keys = [(f[1], f[2]) for f in found]
    for key in dict.fromkeys(k for k in keys if keys.count(k) > 1):
        twins = [f for f in found if (f[1], f[2]) == key]
        labels = [label[f[0]] for f in twins]
        for n, (f, lab) in enumerate(zip(twins, labels), 1):
            if all(labels) and len(set(labels)) == len(labels):
                f[1] = lab
            elif n > 1:
                f[2] = f"{f[2]} ({n})"

    for _, sensor, var, unit, vals in found:
        src.channels.append(Channel(path.name, fmt_name, sensor, var, unit, guess_family(var, unit),
                                    make_series(ts, vals)))
    return src
