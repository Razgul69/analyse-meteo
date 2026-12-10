import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

import pandas as pd
from openpyxl import load_workbook

from capteurs2excel.consignes import Setpoint
from capteurs2excel.model import Channel, Source
from capteurs2excel.options import Options
from capteurs2excel.pipeline import run
from capteurs2excel.processing import tetens


class ChamberRecapTest(unittest.TestCase):
    def test_calendar_days_setpoints_and_vpd(self):
        index = pd.to_datetime(["2026-09-15 05:00", "2026-09-15 06:00", "2026-09-15 18:00",
                                "2026-09-16 05:00", "2026-09-16 06:00"])
        t = Channel("test", "test", "SN3", "T", "°C", "T",
                    pd.Series([10., 20., 30., 40., 50.], index=index))
        rh = Channel("test", "test", "SN3", "RH", "%", "RH",
                     pd.Series([50., 50., 50., 50., 50.], index=index))
        other = Channel("test", "test", "SN4", "T", "°C", "T",
                        pd.Series([5., 7.], index=index[:2]))
        source = Source(Path("test.xlsx"), "test", "", len(index), [t, rh, other])
        target = Setpoint(target="SN3 T", day=25, night=15, peak_on=False, start="2026-09-16")
        with tempfile.TemporaryDirectory() as tmp:
            opts = Options(output_dir=tmp, output_name="result.xlsx", recap_daynight=True, recap_vpd=True,
                           setpoints_enabled=True, setpoints=[target.to_dict()], treatments={"SN3": "TSL"},
                           graphs_enabled=False, window_enabled=False)
            path, _ = run([source], opts, log=lambda _: None)
            wb = load_workbook(path, data_only=True)
            ws = wb["RECAP"]
            rows = list(ws.iter_rows(values_only=True))
            summary = next(i for i, row in enumerate(rows) if row[0] == "Synthèse par chambre – température, RH et VPD")
            trow = next(row for row in rows[summary + 3:] if row[2] == "SN3 T (°C)")
            self.assertEqual(trow[0:3], ("SN3", "TSL", "SN3 T (°C)"))
            self.assertEqual((trow[3], trow[5], trow[6]), (35, 10, 50))
            self.assertAlmostEqual(trow[4], 80 / 3)
            self.assertTrue(all(v is None for v in trow[7:]))
            rules = next(i for i, row in enumerate(rows) if row[0] == "Consignes de l'expérimentation (valeurs programmées)")
            self.assertLess(rules, summary)
            self.assertEqual(rows[rules + 3][:3], ("TSL", "SN3", "SN3 T (°C)"))
            self.assertIn("16/09/2026", rows[rules + 3][3])
            self.assertIn("jour 25 °C", rows[rules + 3][4])
            self.assertIn("nuit 15 °C", rows[rules + 3][4])
            daily = next(i for i, row in enumerate(rows) if row[0] == "TOTAL BY DAY – synthèse journalière par chambre")
            groups, subheads = rows[daily + 2], rows[daily + 3]
            start = groups.index("SN3 T (°C)")
            self.assertEqual(subheads[start:start + 4], ("Jour", "Nuit", "Min", "Max"))
            first, second = rows[daily + 4], rows[daily + 5]
            self.assertEqual(first[start:start + 4], (20, 20, 10, 30))
            self.assertEqual(second[start:start + 4], (50, 40, 40, 50))
            self.assertNotIn("Consigne Jour", subheads)
            self.assertNotIn("Consigne Nuit", subheads)
            vpd_start = groups.index("SN3 VPD (kPa)")
            self.assertAlmostEqual(first[vpd_start], tetens(20, 50))
            self.assertAlmostEqual(first[vpd_start + 1], (tetens(10, 50) + tetens(30, 50)) / 2)
            other_start = groups.index("SN4 T (°C)")
            self.assertIsNone(second[other_start])
            self.assertNotEqual(ws.cell(daily + 3, start + 1).fill.fgColor.rgb,
                                ws.cell(daily + 3, other_start + 1).fill.fgColor.rgb)
            recap_titles = [row[0] for row in rows if isinstance(row[0], str)]
            self.assertNotIn("Statistiques globales", recap_titles)
            self.assertNotIn("Consignes et écarts (mesure − consigne)", recap_titles)
            self.assertFalse(any(title.startswith("Tableau journalier") for title in recap_titles))
            wb.close()

    def test_vitropic_acclimation_and_treatment_schedule(self):
        index = pd.to_datetime([
            "2026-09-15 05:30", "2026-09-15 06:00", "2026-09-15 06:30", "2026-09-15 07:00",
            "2026-09-16 09:30", "2026-09-16 10:00", "2026-09-16 10:30", "2026-09-16 13:30",
            "2026-09-16 14:00", "2026-09-16 14:30", "2026-09-16 17:00", "2026-09-16 17:30",
            "2026-09-16 18:00",
        ])
        common = dict(day_start="06:00", day_end="18:00", dawn_hours=1, dusk_hours=1)
        acclimation = Setpoint(target="T", day=27, night=21, peak_on=False, end="15/09/2026", **common)
        self.assertEqual(acclimation.evaluate(index[:4])[0].tolist(), [21, 21, 24, 27])
        tsl = Setpoint(target="T", day=30, night=21, peak=39, peak_start="10:30", peak_hours=3,
                       rise_hours=1, fall_hours=1, start="16/09/2026", **common)
        self.assertEqual(tsl.evaluate(index[4:])[0].tolist(), [30, 34.5, 39, 39, 34.5, 30, 30, 25.5, 21])
        tsl_rh = Setpoint(target="RH", day=78, night=95, peak=40, peak_start="10:30", peak_hours=3,
                          rise_hours=1, fall_hours=1, start="16/09/2026", **common)
        self.assertEqual(tsl_rh.evaluate(index[4:])[0].tolist(), [78, 59, 40, 40, 59, 78, 78, 86.5, 95])
        nct = Setpoint(target="T", day=26, night=19, peak=32, peak_start="10:30", peak_hours=3,
                       rise_hours=1, fall_hours=1, start="16/09/2026", **common)
        self.assertEqual(nct.evaluate(index[4:])[0].tolist(), [26, 29, 32, 32, 29, 26, 26, 22.5, 19])
        nct_rh = Setpoint(target="RH", day=91, night=95, peak=66, peak_start="10:30", peak_hours=3,
                          rise_hours=1, fall_hours=1, start="16/09/2026", **common)
        self.assertEqual(nct_rh.evaluate(index[4:])[0].tolist(), [91, 78.5, 66, 66, 78.5, 91, 91, 93, 95])

    def test_graph_half_hour_averages_and_raw_data(self):
        index = pd.to_datetime(["2026-09-15 06:01", "2026-09-15 06:05", "2026-09-15 06:31"])
        chan = Channel("test", "test", "SN1", "T", "°C", "T",
                       pd.Series([0., 20., 80.], index=index))
        source = Source(Path("test.xlsx"), "test", "", len(index), [chan])
        target = Setpoint(target="SN1 T", day=25, night=15, peak_on=False)
        with tempfile.TemporaryDirectory() as tmp:
            opts = Options(output_dir=tmp, output_name="result.xlsx", recap_daynight=True,
                           graph_avg_minutes=30, setpoints_enabled=True, setpoints=[target.to_dict()],
                           excel_max_points=1, loess=False, export_png=False, window_enabled=False)
            path, _ = run([source], opts, log=lambda _: None)
            wb = load_workbook(path, data_only=True)
            data = list(wb["DATA"].iter_rows(values_only=True))
            self.assertEqual([row[3] for row in data[1:]], [0, 20, 80])
            self.assertEqual([row[4] for row in data[1:]], [25, 25, 25])
            graph = list(wb["GRAPH_DATA"].iter_rows(values_only=True))
            self.assertEqual([row[1] for row in graph[1:3]], [10, 80])
            self.assertEqual(graph[1][0], pd.Timestamp("2026-09-15 06:00").to_pydatetime())
            rows = list(wb["RECAP"].iter_rows(values_only=True))
            daily = next(i for i, row in enumerate(rows) if row[0] == "TOTAL BY DAY – synthèse journalière par chambre")
            start = rows[daily + 2].index("SN1 T (°C)")
            self.assertEqual(rows[daily + 4][start:start + 4], (45, None, 0, 80))
            wb.close()

    def test_day_interval_crossing_midnight(self):
        index = pd.to_datetime(["2026-09-15 05:00", "2026-09-15 08:00", "2026-09-15 20:00"])
        chan = Channel("test", "test", "SN1", "T", "°C", "T",
                       pd.Series([10., 20., 30.], index=index))
        source = Source(Path("test.xlsx"), "test", "", len(index), [chan])
        with tempfile.TemporaryDirectory() as tmp:
            opts = Options(output_dir=tmp, output_name="result.xlsx", recap_daynight=True,
                           day_start="20:00", day_end="08:00", graphs_enabled=False, window_enabled=False)
            path, _ = run([source], opts, log=lambda _: None)
            wb = load_workbook(path, data_only=True)
            rows = list(wb["RECAP"].iter_rows(values_only=True))
            summary = next(i for i, row in enumerate(rows) if row[0] == "Synthèse par chambre – température, RH et VPD")
            row = rows[summary + 3]
            self.assertEqual(row[3:7], (20, 20, 10, 30))
            wb.close()

    def test_graph_emphasizes_measurements(self):
        index = pd.date_range("2026-09-15 06:00", periods=12, freq="5min")
        chan = Channel("test", "test", "SN1", "T", "°C", "T",
                       pd.Series(range(12), index=index, dtype=float))
        source = Source(Path("test.xlsx"), "test", "", len(index), [chan])
        target = Setpoint(target="SN1 T", day=25, night=15, peak_on=False)
        with tempfile.TemporaryDirectory() as tmp:
            opts = Options(output_dir=tmp, output_name="result.xlsx", setpoints_enabled=True,
                           setpoints=[target.to_dict()], export_png=False, window_enabled=False)
            path, _ = run([source], opts, log=lambda _: None)
            with ZipFile(path) as archive:
                root = ElementTree.fromstring(archive.read("xl/charts/chart1.xml"))
            ns = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
                  "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
            series = root.findall(".//c:ser", ns)
            lines = {s.find("c:tx/c:v", ns).text: s.find("c:spPr/a:ln", ns) for s in series}
            measurement = lines["SN1 T"]
            loess = lines["SN1 T (LOESS)"]
            setpoint = lines["SN1 T consigne"]
            self.assertGreater(int(measurement.get("w")), int(loess.get("w")))
            self.assertGreater(int(measurement.get("w")), int(setpoint.get("w")))
            self.assertIsNotNone(loess.find(".//a:alpha", ns))
            self.assertIsNotNone(setpoint.find(".//a:alpha", ns))

    def test_excel_axes_match_png_axes_without_common_scales(self):
        from capteurs2excel import plots

        index = pd.to_datetime(["2026-09-15 06:12", "2026-09-15 06:47", "2026-09-16 08:31"])
        chan = Channel("test", "test", "SN1", "T", "°C", "T", pd.Series([12., 20., 35.], index=index))
        source = Source(Path("test.xlsx"), "test", "", len(index), [chan])
        with tempfile.TemporaryDirectory() as tmp:
            opts = Options(output_dir=tmp, output_name="result.xlsx", common_scales=False,
                           loess=False, export_png=False, window_enabled=False)
            axes = []
            original = plots._plot

            def capture(*args, **kwargs):
                result = original(*args, **kwargs)
                axes.append(result)
                return result

            with patch.object(plots, "_plot", side_effect=capture):
                path, _ = run([source], opts, log=lambda _: None)
            with ZipFile(path) as archive:
                root = ElementTree.fromstring(archive.read("xl/charts/chart1.xml"))
            ns = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
            vals = root.findall(".//c:valAx", ns)
            xlim, ylim, _, _ = axes[0]
            offset = (pd.Timestamp("1970-01-01") - pd.Timestamp("1899-12-30")).days
            for axis, expected in zip(vals, ((xlim[0] + offset, xlim[1] + offset), ylim)):
                self.assertAlmostEqual(float(axis.find("c:scaling/c:min", ns).get("val")), expected[0], places=7)
                self.assertAlmostEqual(float(axis.find("c:scaling/c:max", ns).get("val")), expected[1], places=7)


if __name__ == "__main__":
    unittest.main()
