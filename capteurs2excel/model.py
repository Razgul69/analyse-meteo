from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

FAMILIES = {
    "T": "Température",
    "RH": "Humidité relative",
    "DEW": "Point de rosée",
    "CO2": "CO2",
    "P": "Pression",
    "PAR": "Rayonnement",
    "OTHER": "Autre",
}
AXIS_LABELS = {"T": "Température", "RH": "RH", "DEW": "Point de rosée", "CO2": "CO2",
               "P": "Pression", "PAR": "Rayonnement", "OTHER": "Valeur"}
DECIMALS = {"T": 1, "RH": 1, "DEW": 1, "CO2": 0, "P": 1, "PAR": 0, "OTHER": 2, "VPD": 2, "DJ": 1}


@dataclass
class Channel:
    source: str
    fmt: str
    sensor: str
    variable: str
    unit: str
    family: str
    data: pd.Series  # index : horodatage local naïf, valeurs float, trié et unique
    include: bool = True
    serial: str = ""
    native_step: object = None  # pas de mesure du fichier source, avant moyenne ou calage

    @property
    def label(self) -> str:
        return f"{self.sensor} {self.variable}".strip()

    @property
    def column(self) -> str:
        return f"{self.label} ({self.unit})" if self.unit else self.label


@dataclass
class Source:
    path: Path
    fmt: str
    encoding: str
    n_rows: int
    channels: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.path.name

    def _index(self):
        idx = [c.data.index for c in self.channels if len(c.data)]
        return idx

    @property
    def start(self):
        idx = self._index()
        return min(i.min() for i in idx) if idx else None

    @property
    def end(self):
        idx = self._index()
        return max(i.max() for i in idx) if idx else None

    @property
    def interval(self):
        for c in self.channels:
            if len(c.data) > 2:
                return c.data.index.to_series().diff().median()
        return None

    @property
    def sensors(self) -> str:
        return ", ".join(dict.fromkeys(c.sensor for c in self.channels))
