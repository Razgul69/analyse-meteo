"""Enchaînement complet : voies -> recap -> graphiques -> classeur."""
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path

from .options import Options
from .plots import family_limits, make_graphs
from .processing import daily_stats, daynight_stats, global_stats, prepare, window_stats
from .windows import detect_windows, pick_detect_channel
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
    progress(15)

    segments, detect_label, detect_family = [], "", "OTHER"
    if opts.window_enabled and opts.window_auto:
        ch = pick_detect_channel(chans, opts)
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

    log("Calcul du recap")
    ctx = {"opts": opts, "sources": sources, "chans": chans, "steps": steps,
           "segments": segments, "detect_label": detect_label, "detect_family": detect_family,
           "excel_charts": opts.graphs_enabled and opts.excel_charts,
           "global": global_stats(chans),
           "daily": daily_stats(chans) if opts.recap_daily else None,
           "daynight": daynight_stats(chans, opts) if opts.recap_daynight else None,
           "window": window_stats(chans, opts) if opts.window_enabled else (None, {}, None),
           "scales": family_limits(chans, opts), "pngs": []}
    progress(25)

    tmp = None
    if opts.graphs_enabled:
        if opts.export_png:
            png_dir = out.parent / opts.png_subdir if opts.png_subdir.strip() else out.parent
        else:
            tmp = Path(tempfile.mkdtemp(prefix="capteurs2excel_"))
            png_dir = tmp
        ctx["pngs"] = make_graphs(chans, opts, png_dir, out.stem, log)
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
