"""Enchaînement complet : voies -> recap -> graphiques -> classeur."""
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path

from .options import Options
from .consignes import active, setpoint_stats, treatment_of
from .plots import family_limits, make_graphs
from .processing import (air_t_channels, daily_stats, daily_vpd, daynight_stats, global_stats, period_stats,
                         prepare, vpd_series, window_stats)
from .periods import detect_periods, manual_periods
from .windows import detect_windows, pick_channel
from .workbook import write_workbook


def run(sources, opts: Options, log=print, progress=lambda p: None):
    opts.validate()
    out = opts.output_path
    out.parent.mkdir(parents=True, exist_ok=True)
    channels = [c for s in sources for c in s.channels]
    progress(5)
    log("Préparation des voies")
    chans, steps = prepare(channels, opts, log)
    log(f"{len(chans)} voie(s) : " + ", ".join(c.label for c in chans))
    if opts.graph_avg_minutes:
        steps.append(f"Graphiques et moyennes jour/nuit du TOTAL BY DAY : moyennes par intervalles de "
                     f"{opts.graph_avg_minutes} min, datées du début de chaque intervalle ; DATA inchangé.")
    progress(15)

    segments, detect_label, detect_family = [], "", "OTHER"
    if opts.window_enabled and opts.window_auto:
        ch = pick_channel(chans, opts.window_detect_channel, opts.window_families)
        segments = detect_windows(ch.data, min_hours=opts.window_min_hours,
                                  sensitivity=opts.window_sensitivity) if ch else []
        best = next((w for w in segments if w.chosen), None)
        if best:
            detect_label, detect_family = ch.label, ch.family
            opts = replace(opts, window_start=best.start, window_end=best.end)
            steps.append(f"Plage horaire détectée automatiquement sur {ch.label} (profil journalier médian) : "
                         f"{best.start}–{best.end}.")
            log(f"Plage détectée : {best.start}–{best.end} ({len(segments)} palier(s) sur {ch.label})")
        else:
            segments = []
            log(f"Aucune plage stable détectée : plage manuelle {opts.window_start}–{opts.window_end} conservée.")

    vpd = vpd_series(chans) if (opts.recap_vpd or opts.periods_enabled) else {}
    if opts.recap_vpd and not vpd:
        log("VPD ignoré : aucun capteur ne possède à la fois une température de l'air et une RH.")
    if opts.recap_dj and not air_t_channels(chans):
        log("Degrés-jours ignorés : aucune voie de température de l'air.")

    periods, period_label = [], ""
    if opts.periods_enabled:
        if opts.periods_auto:
            sel = [c for c in chans if c.label == opts.periods_channel] or chans
            periods = detect_periods([c.data for c in sel], min_days=opts.period_min_days,
                                     sensitivity=opts.period_sensitivity)
            what = sel[0].label if len(sel) == 1 else f"{len(sel)} voies"
            period_label = f"détection automatique sur {what}" if periods else ""
            log(f"{len(periods)} période(s) détectée(s) sur {what}" if periods else
                f"Aucune période distincte détectée sur {what} : tableau des périodes non créé.")
        else:
            periods = manual_periods(opts.periods_manual)
            period_label = "périodes définies manuellement"
            if not periods:
                log("Aucune période manuelle renseignée : tableau des périodes non créé.")
        if periods:
            steps.append(f"Périodes ({period_label}) : " + " ; ".join(
                f"{p.name} {p.start:%d/%m/%Y}→{p.end:%d/%m/%Y}" for p in periods))

    log("Calcul du recap")
    ctx = {"opts": opts, "sources": sources, "chans": chans, "steps": steps,
           "segments": segments, "detect_label": detect_label, "detect_family": detect_family,
           "vpd": daily_vpd(vpd) if opts.recap_vpd else {},
           "vpd_raw": vpd if opts.recap_vpd else {},
           "periods": periods, "period_label": period_label,
           "period_df": period_stats(chans, periods, opts, vpd) if periods else None,
           "excel_charts": opts.graphs_enabled and opts.excel_charts,
           "global": global_stats(chans),
           "daily": daily_stats(chans) if (opts.recap_daily or opts.recap_vpd or opts.recap_dj) else None,
           "daynight": daynight_stats(chans, opts) if opts.recap_daynight else None,
           "window": window_stats(chans, opts) if opts.window_enabled else (None, {}, None),
           "scales": family_limits(chans, opts), "pngs": [],
           "setpoints": setpoint_stats(chans, opts)}
    sps = active(opts)
    groups = {}
    for c in chans:
        if treatment_of(c, opts):
            groups.setdefault(treatment_of(c, opts), []).append(c.sensor)
    if sps and groups:
        steps.append("Traitements : " + " ; ".join(
            f"{name} = {', '.join(dict.fromkeys(sensors))}" for name, sensors in groups.items()) + ".")
    for sp in sps:
        hit = [c for c in chans if sp.matches(c, treatment_of(c, opts))]
        if hit:
            steps.append(f"Consigne {sp.name} ({', '.join(c.label for c in hit)}) : {sp.summary(hit[0].unit)}.")
        else:
            log(f"Consigne « {sp.name} » ignorée : aucune voie ne correspond (vérifier le traitement des capteurs).")
    progress(25)

    tmp = None
    if opts.graphs_enabled:
        if opts.export_png:
            png_dir = out.parent / opts.png_subdir if opts.png_subdir.strip() else out.parent
        else:
            tmp = Path(tempfile.mkdtemp(prefix="capteurs2excel_"))
            png_dir = tmp
        ctx["pngs"], ctx["graph_axes"] = make_graphs(chans, opts, png_dir, out.stem, log)
    progress(60)

    try:
        log(f"Écriture de {out}")
        path = write_workbook(ctx, log)
    except PermissionError as e:
        raise PermissionError(f"Impossible d'écrire {out} : fichier ouvert dans Excel ?") from e
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    progress(100)
    log("Terminé.")
    return path, [p for _, p in ctx["pngs"]] if opts.export_png else []
