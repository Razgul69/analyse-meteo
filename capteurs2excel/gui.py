"""Interface Tkinter."""
import os
import queue
import threading
import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import pandas as pd

from . import APP_NAME, __version__
from .consignes import Setpoint
from .model import FAMILIES
from .options import ALIGN_METHODS, AVG_UNITS, LABELS, Options, load_options, save_options
from .pipeline import run
from .periods import detect_periods
from .processing import prepare
from .readers import SUPPORTED_EXT, load
from .windows import detect_windows, pick_channel

FAM_BY_NAME = {v: k for k, v in FAMILIES.items()}


def _fmt_dt(ts):
    return f"{ts:%d/%m/%Y %H:%M}" if ts is not None else ""


def _fmt_td(td):
    if td is None:
        return ""
    s = int(td.total_seconds())
    return f"{s // 3600} h {s % 3600 // 60:02d}" if s >= 3600 else (f"{s // 60} min" if s >= 60 else f"{s} s")


class App:
    def __init__(self, root):
        self.root = root
        self.sources = []
        self.q = queue.Queue()
        self.busy = False
        self.auto_name = ""
        self.opts = load_options()
        self.vars = {}

        root.title(f"{APP_NAME} v{__version__} – données capteurs → Excel")
        root.geometry("1100x760")
        root.minsize(900, 600)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        nb = ttk.Notebook(root)
        nb.pack(fill="both", expand=True, padx=6, pady=(6, 0))
        self._tab_files(nb)
        self._tab_channels(nb)
        self._tab_recap(nb)
        self._tab_periods(nb)
        self._tab_graphs(nb)
        self._tab_output(nb)

        bottom = ttk.Frame(root)
        bottom.pack(fill="x", padx=6, pady=6)
        self.progress = ttk.Progressbar(bottom, maximum=100)
        self.progress.pack(side="left", fill="x", expand=True)
        ttk.Button(bottom, text="Ouvrir le dossier", command=self.open_dir).pack(side="right", padx=(6, 0))
        self.btn_go = ttk.Button(bottom, text="Générer le fichier Excel", command=self.generate)
        self.btn_go.pack(side="right", padx=(6, 0))

        logf = ttk.Frame(root)
        logf.pack(fill="both", padx=6, pady=(0, 6))
        self.log_txt = tk.Text(logf, height=8, state="disabled", wrap="word", font=("Consolas", 9))
        sb = ttk.Scrollbar(logf, command=self.log_txt.yview)
        self.log_txt.configure(yscrollcommand=sb.set)
        self.log_txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.root.after(100, self._poll)
        self.log("Ajouter des fichiers (EasyLog, trames CO2, Campbell TOA5, Yocto, CSV ou classeur Excel avec "
                 "colonne date).")

    # ------------------------------------------------------------ widgets génériques
    def _var(self, name):
        val = getattr(self.opts, name)
        v = tk.BooleanVar(value=val) if isinstance(val, bool) else tk.StringVar(value=str(val))
        self.vars[name] = v
        return v

    def _field(self, parent, name, row, col=0, width=10):
        v = self._var(name)
        if isinstance(v, tk.BooleanVar):
            ttk.Checkbutton(parent, text=LABELS[name], variable=v).grid(row=row, column=col, columnspan=2,
                                                                        sticky="w", padx=4, pady=2)
        else:
            ttk.Label(parent, text=LABELS[name]).grid(row=row, column=col, sticky="w", padx=4, pady=2)
            ttk.Entry(parent, textvariable=v, width=width).grid(row=row, column=col + 1, sticky="w", padx=4, pady=2)
        return v

    # ------------------------------------------------------------ onglet fichiers
    def _tab_files(self, nb):
        f = ttk.Frame(nb)
        nb.add(f, text="1. Fichiers")
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=4)
        ttk.Button(bar, text="Ajouter des fichiers…", command=self.add_files).pack(side="left", padx=4)
        ttk.Button(bar, text="Ajouter un dossier…", command=self.add_folder).pack(side="left", padx=4)
        ttk.Button(bar, text="Retirer la sélection", command=self.remove_files).pack(side="left", padx=4)
        ttk.Button(bar, text="Tout retirer", command=self.clear_files).pack(side="left", padx=4)
        cols = ("fichier", "format", "capteurs", "debut", "fin", "pas", "voies", "remarques")
        heads = ("Fichier", "Format", "Capteurs", "Début", "Fin", "Pas", "Voies", "Remarques")
        widths = (260, 110, 150, 120, 120, 60, 50, 300)
        self.tv_files = self._tree(f, cols, heads, widths)

    def _tree(self, parent, cols, heads, widths):
        fr = ttk.Frame(parent)
        fr.pack(fill="both", expand=True)
        tv = ttk.Treeview(fr, columns=cols, show="headings", selectmode="extended")
        for c, h, w in zip(cols, heads, widths):
            tv.heading(c, text=h)
            tv.column(c, width=w, stretch=c in ("fichier", "remarques", "variable", "source"))
        ys = ttk.Scrollbar(fr, orient="vertical", command=tv.yview)
        xs = ttk.Scrollbar(fr, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        tv.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        fr.rowconfigure(0, weight=1)
        fr.columnconfigure(0, weight=1)
        return tv

    def add_files(self):
        paths = filedialog.askopenfilenames(title="Fichiers capteurs",
                                            filetypes=[("Données capteurs", "*.txt *.csv *.xlsx"),
                                                       ("Tous les fichiers", "*.*")])
        if paths:
            self._load_async(list(paths))

    def add_folder(self):
        d = filedialog.askdirectory(title="Dossier de fichiers capteurs")
        if d:
            paths = sorted(str(p) for p in Path(d).iterdir() if p.suffix.lower() in SUPPORTED_EXT and p.is_file())
            if not paths:
                messagebox.showinfo(APP_NAME, "Aucun fichier .txt, .csv ou .xlsx dans ce dossier.")
                return
            self._load_async(paths)

    def _load_async(self, paths):
        if self.busy:
            return
        known = {str(s.path.resolve()) for s in self.sources}
        paths = [p for p in paths if str(Path(p).resolve()) not in known]
        if not paths:
            return
        self._set_busy(True)

        def work():
            for p in paths:
                try:
                    src = load(p)
                    self.q.put(("source", src))
                    self.q.put(("log", f"{src.name} : {src.fmt}, {len(src.channels)} voie(s)"
                                       + (f" – {' '.join(src.warnings)}" if src.warnings else "")))
                except Exception as e:  # noqa: BLE001 - fichier quelconque fourni par l'utilisateur
                    self.q.put(("log", f"IGNORÉ {Path(p).name} : {e}"))
            self.q.put(("loaded", None))

        threading.Thread(target=work, daemon=True).start()

    def remove_files(self):
        sel = set(self.tv_files.selection())
        self.sources = [s for i, s in enumerate(self.sources) if str(i) not in sel]
        self.refresh()

    def clear_files(self):
        self.sources = []
        self.refresh()

    # ------------------------------------------------------------ onglet voies
    def _tab_channels(self, nb):
        f = ttk.Frame(nb)
        nb.add(f, text="2. Voies")
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=4)
        ttk.Button(bar, text="Tout cocher", command=lambda: self._set_all(True)).pack(side="left", padx=4)
        ttk.Button(bar, text="Tout décocher", command=lambda: self._set_all(False)).pack(side="left", padx=4)
        ttk.Button(bar, text="Inverser la sélection", command=self._toggle_selected).pack(side="left", padx=4)
        ttk.Label(bar, text="Clic sur « Export » pour cocher/décocher ; double-clic sur Capteur, Variable, "
                            "Unité ou Famille pour renommer.", foreground="#595959").pack(side="left", padx=12)
        cols = ("inclure", "capteur", "variable", "unite", "famille", "source", "points", "debut", "fin")
        heads = ("Export", "Capteur", "Variable", "Unité", "Famille", "Source", "Points", "Début", "Fin")
        widths = (60, 140, 200, 80, 140, 240, 70, 120, 120)
        self.tv_ch = self._tree(f, cols, heads, widths)
        self.tv_ch.bind("<Button-1>", self._on_ch_click)
        self.tv_ch.bind("<Double-1>", self._on_ch_dclick)

    def _channel(self, iid):
        si, ci = map(int, iid.split(":"))
        return self.sources[si].channels[ci]

    def _set_all(self, value):
        for s in self.sources:
            for c in s.channels:
                c.include = value
        self.refresh_channels()

    def _toggle_selected(self):
        for iid in self.tv_ch.selection():
            c = self._channel(iid)
            c.include = not c.include
        self.refresh_channels()

    def _on_ch_click(self, ev):
        if self.tv_ch.identify_region(ev.x, ev.y) != "cell" or self.tv_ch.identify_column(ev.x) != "#1":
            return
        iid = self.tv_ch.identify_row(ev.y)
        if iid:
            c = self._channel(iid)
            c.include = not c.include
            self.tv_ch.set(iid, "inclure", "☑" if c.include else "☐")

    def _on_ch_dclick(self, ev):
        col = self.tv_ch.identify_column(ev.x)
        iid = self.tv_ch.identify_row(ev.y)
        attr = {"#2": "sensor", "#3": "variable", "#4": "unit", "#5": "family"}.get(col)
        if not iid or not attr:
            return
        x, y, w, h = self.tv_ch.bbox(iid, col)
        c = self._channel(iid)
        if attr == "family":
            ed = ttk.Combobox(self.tv_ch, values=list(FAMILIES.values()), state="readonly")
            ed.set(FAMILIES.get(c.family, c.family))
        else:
            ed = ttk.Entry(self.tv_ch)
            ed.insert(0, getattr(c, attr))
        ed.place(x=x, y=y, width=max(w, 120), height=h)
        ed.focus_set()

        def commit(_=None):
            val = ed.get().strip()
            if attr == "family":
                c.family = FAM_BY_NAME.get(val, c.family)
            elif val or attr == "unit":
                setattr(c, attr, val)
            ed.destroy()
            self.refresh_channels()

        ed.bind("<Return>", commit)
        ed.bind("<FocusOut>", commit)
        ed.bind("<Escape>", lambda _: ed.destroy())
        if attr == "family":
            ed.bind("<<ComboboxSelected>>", commit)

    # ------------------------------------------------------------ onglet recap
    def _scrollable_tab(self, nb, text):
        """Onglet dont le contenu défile verticalement quand la fenêtre est trop petite."""
        outer = ttk.Frame(nb)
        nb.add(outer, text=text)
        canvas = tk.Canvas(outer, highlightthickness=0, background=ttk.Style().lookup("TFrame", "background"))
        sb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        f = ttk.Frame(canvas, padding=8)
        canvas.create_window((0, 0), window=f, anchor="nw")
        f.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))

        def wheel(ev):
            w = self.root.winfo_containing(ev.x_root, ev.y_root)
            # les listes ont leur propre défilement
            if w is None or not str(w).startswith(str(canvas)) or w.winfo_class() in ("Treeview", "TCombobox"):
                return
            if canvas.yview() != (0.0, 1.0):
                canvas.yview_scroll(-1 if ev.delta > 0 else 1, "units")

        self.root.bind_all("<MouseWheel>", wheel, add="+")
        return f

    def _tab_recap(self, nb):
        f = self._scrollable_tab(nb, "3. Traitement & Recap")
        g1 = ttk.LabelFrame(f, text="Période et traitement des données", padding=6)
        g1.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        self._field(g1, "start", 0, width=18)
        ttk.Label(g1, text="JJ/MM/AAAA [HH:MM], vide = début", foreground="#595959").grid(row=0, column=2, sticky="w")
        self._field(g1, "end", 1, width=18)
        ttk.Label(g1, text="vide = fin", foreground="#595959").grid(row=1, column=2, sticky="w")
        self.lbl_range = ttk.Label(g1, text="", foreground="#595959")
        self.lbl_range.grid(row=2, column=0, columnspan=3, sticky="w", padx=4)
        self._field(g1, "common_range", 3)
        self._field(g1, "trim_first", 4)
        self._field(g1, "trim_last", 5)
        self._field(g1, "merge_same", 6)

        g4 = ttk.LabelFrame(f, text="Trame horaire (dates communes à toutes les voies)", padding=6)
        g4.grid(row=1, column=0, sticky="nsew", padx=4, pady=4)
        mode = self._var("grid_mode")
        ttk.Radiobutton(g4, text="Garder la trame de chaque capteur", variable=mode, value="none").grid(
            row=0, column=0, columnspan=4, sticky="w", padx=4, pady=2)
        ttk.Radiobutton(g4, text="Moyenne par intervalle de", variable=mode, value="average").grid(
            row=1, column=0, sticky="w", padx=4, pady=2)
        self.vars["avg_value"] = tk.StringVar(value=f"{self.opts.avg_value:g}")
        ttk.Entry(g4, textvariable=self.vars["avg_value"], width=7).grid(row=1, column=1, sticky="w", padx=4)
        ttk.Combobox(g4, textvariable=self._var("avg_unit"), values=list(AVG_UNITS), width=5,
                     state="readonly").grid(row=1, column=2, sticky="w")
        ttk.Label(g4, text="daté du début de l'intervalle", foreground="#595959").grid(
            row=1, column=3, sticky="w", padx=4)
        ttk.Radiobutton(g4, text="Caler les voies sur la trame de", variable=mode, value="reference").grid(
            row=2, column=0, sticky="w", padx=4, pady=2)
        self.cb_ref = ttk.Combobox(g4, textvariable=self._var("align_ref"), width=18)
        self.cb_ref.grid(row=2, column=1, columnspan=2, sticky="w", padx=4)
        ttk.Label(g4, text="vide = première voie", foreground="#595959").grid(row=2, column=3, sticky="w", padx=4)
        ttk.Label(g4, text=LABELS["align_method"]).grid(row=3, column=0, sticky="e", padx=4, pady=2)
        self.align_method = tk.StringVar(value=ALIGN_METHODS.get(self.opts.align_method, ALIGN_METHODS["nearest"]))
        ttk.Combobox(g4, textvariable=self.align_method, values=list(ALIGN_METHODS.values()), width=38,
                     state="readonly").grid(row=3, column=1, columnspan=3, sticky="w", padx=4)

        g2 = ttk.LabelFrame(f, text="Recap", padding=6)
        g2.grid(row=2, column=0, sticky="nsew", padx=4, pady=4)
        self._field(g2, "recap_daily", 0)
        self._field(g2, "recap_daynight", 1)
        self._field(g2, "day_start", 2)
        self._field(g2, "day_end", 3)
        for i, n in enumerate(("recap_vpd", "recap_dj", "dj_base", "dj_floor_zero"), 4):
            self._field(g2, n, i)

        g3 = ttk.LabelFrame(f, text="Analyse sur plage horaire", padding=6)
        g3.grid(row=0, column=1, rowspan=3, sticky="nsew", padx=4, pady=4)
        self._field(g3, "window_enabled", 0)
        self._field(g3, "window_start", 1)
        self._field(g3, "window_end", 2)
        self._field(g3, "window_weeks", 3)
        ttk.Label(g3, text=LABELS["window_families"]).grid(row=4, column=0, sticky="w", padx=4, pady=(8, 2))
        self.win_fam = {}
        for i, (k, name) in enumerate(FAMILIES.items()):
            v = tk.BooleanVar(value=k in self.opts.window_families)
            self.win_fam[k] = v
            ttk.Checkbutton(g3, text=name, variable=v).grid(row=5 + i, column=0, columnspan=2, sticky="w", padx=16)
        self._field(g3, "graph_window", 5 + len(FAMILIES))

        r0 = 6 + len(FAMILIES)
        ttk.Separator(g3, orient="horizontal").grid(row=r0, column=0, columnspan=3, sticky="we", pady=6)
        self._field(g3, "window_auto", r0 + 1)
        ttk.Label(g3, text=LABELS["window_detect_channel"]).grid(row=r0 + 2, column=0, sticky="w", padx=4, pady=2)
        self.cb_detect = ttk.Combobox(g3, textvariable=self._var("window_detect_channel"), width=28)
        self.cb_detect.grid(row=r0 + 2, column=1, columnspan=2, sticky="w", padx=4)
        self._field(g3, "window_min_hours", r0 + 3)
        self._field(g3, "window_sensitivity", r0 + 4)
        ttk.Button(g3, text="Détecter maintenant", command=self.detect_now).grid(
            row=r0 + 5, column=0, sticky="w", padx=4, pady=4)
        ttk.Label(g3, text="Double-clic sur un palier pour l'utiliser comme plage manuelle.",
                  foreground="#595959").grid(row=r0 + 5, column=1, columnspan=2, sticky="w")
        self.tv_win = ttk.Treeview(g3, columns=("plage", "duree", "moy", "ret"), show="headings", height=5)
        for c, h, w in (("plage", "Plage", 110), ("duree", "Durée (h)", 70), ("moy", "Moyenne", 70),
                        ("ret", "Retenue", 60)):
            self.tv_win.heading(c, text=h)
            self.tv_win.column(c, width=w, anchor="center")
        self.tv_win.grid(row=r0 + 6, column=0, columnspan=3, sticky="we", padx=4)
        self.tv_win.bind("<Double-1>", self._apply_window)
        self.detected = []

        g5 = ttk.LabelFrame(f, text="Traitements et consignes de l'expérimentation (jour, nuit, pic journalier, "
                                    "transitions)", padding=6)
        g5.grid(row=3, column=0, columnspan=2, sticky="nsew", padx=4, pady=4)
        bar = ttk.Frame(g5)
        bar.pack(fill="x")
        ttk.Checkbutton(bar, text=LABELS["setpoints_enabled"], variable=self._var("setpoints_enabled")).pack(
            side="left", padx=4)
        for text, cmd in (("Ajouter…", self.add_setpoint), ("Modifier…", self.edit_setpoint),
                          ("Dupliquer", self.copy_setpoint), ("Supprimer", self.remove_setpoint)):
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=2)
        ttk.Label(g5, text="Double-clic sur un capteur pour indiquer son traitement (ex. TSL, NCT), puis ajouter les "
                           "consignes de chaque traitement.", foreground="#595959").pack(anchor="w", padx=4, pady=(4, 0))
        body = ttk.Frame(g5)
        body.pack(fill="x", pady=(4, 0))
        self.tv_tr = ttk.Treeview(body, columns=("capteur", "traitement"), show="headings", height=5,
                                  selectmode="browse")
        for c, h, w in (("capteur", "Capteur", 110), ("traitement", "Traitement", 110)):
            self.tv_tr.heading(c, text=h, anchor="w")
            self.tv_tr.column(c, width=w, stretch=False)
        self.tv_tr.pack(side="left", fill="y")
        self.tv_tr.bind("<Double-1>", self._edit_treatment)
        self.tv_sp = ttk.Treeview(body, columns=("traitement", "voie", "consigne"), show="headings", height=5,
                                  selectmode="browse")
        for c, h, w in (("traitement", "Traitement", 90), ("voie", "Voie ou famille", 130), ("consigne", "Consigne", 700)):
            self.tv_sp.heading(c, text=h, anchor="w")
            self.tv_sp.column(c, width=w, stretch=c == "consigne")
        self.tv_sp.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.tv_sp.bind("<Double-1>", lambda _: self.edit_setpoint())
        self.treatments = {str(k): str(v) for k, v in self.opts.treatments.items() if str(v).strip()}
        self.setpoints = []
        for d in self.opts.setpoints:
            try:
                self.setpoints.append(Setpoint.from_dict(d))
            except (TypeError, ValueError):
                pass
        self._refresh_setpoints()

    # ------------------------------------------------------------ traitements et consignes
    def _channels(self):
        return [c for s in self.sources for c in s.channels if c.include]

    def _refresh_treatments(self):
        self.tv_tr.delete(*self.tv_tr.get_children())
        sensors = list(dict.fromkeys([c.sensor for c in self._channels()] + list(self.treatments)))
        for sensor in sensors:
            self.tv_tr.insert("", "end", iid=sensor, values=(sensor, self.treatments.get(sensor, "")))

    def _edit_treatment(self, ev):
        iid = self.tv_tr.identify_row(ev.y)
        if not iid:
            return
        x, y, w, h = self.tv_tr.bbox(iid, "#2")
        names = sorted(set(self.treatments.values()) | {sp.treatment for sp in self.setpoints if sp.treatment})
        ed = ttk.Combobox(self.tv_tr, values=names)
        ed.set(self.treatments.get(iid, ""))
        ed.place(x=x, y=y, width=w, height=h)
        ed.focus_set()

        def commit(_=None):
            if ed.winfo_exists():
                name = ed.get()
                ed.destroy()
                self._set_treatment(iid, name)

        ed.bind("<Return>", commit)
        ed.bind("<FocusOut>", commit)
        ed.bind("<<ComboboxSelected>>", commit)
        ed.bind("<Escape>", lambda _: ed.destroy())

    def _set_treatment(self, sensor, name):
        if name.strip():
            self.treatments[sensor] = name.strip()
        else:
            self.treatments.pop(sensor, None)
        self._refresh_setpoints(self._selected_setpoint())

    def _refresh_setpoints(self, select=None):
        self._refresh_treatments()
        self.tv_sp.delete(*self.tv_sp.get_children())
        chans = self._channels()
        for i, sp in enumerate(self.setpoints):
            unit = next((c.unit for c in chans if sp.matches(c, self.treatments.get(c.sensor, ""))), "")
            self.tv_sp.insert("", "end", iid=str(i), values=(sp.treatment, sp.target, sp.summary(unit)))
        if select is not None and self.tv_sp.exists(str(select)):
            self.tv_sp.selection_set(str(select))

    def _selected_setpoint(self):
        sel = self.tv_sp.selection()
        return int(sel[0]) if sel else None

    def add_setpoint(self):
        chans = self._channels()
        names = list(dict.fromkeys(self.treatments.values()))
        families = list(dict.fromkeys(FAMILIES.get(c.family, c.family) for c in chans))
        base = Setpoint(target=families[0] if families else "", treatment=names[0] if names else "",
                        day_start=self.vars["day_start"].get().strip(), day_end=self.vars["day_end"].get().strip())
        self._setpoint_dialog(base, None)

    def edit_setpoint(self):
        i = self._selected_setpoint()
        if i is not None:
            self._setpoint_dialog(self.setpoints[i], i)

    def copy_setpoint(self):
        i = self._selected_setpoint()
        if i is not None:
            self.setpoints.insert(i + 1, Setpoint.from_dict(self.setpoints[i].to_dict()))
            self._refresh_setpoints(i + 1)

    def remove_setpoint(self):
        i = self._selected_setpoint()
        if i is not None:
            del self.setpoints[i]
            self._refresh_setpoints()

    def _setpoint_dialog(self, sp, index):
        top = tk.Toplevel(self.root)
        top.title("Consigne de l'expérimentation")
        top.transient(self.root)
        top.resizable(False, False)
        frm = ttk.Frame(top, padding=10)
        frm.pack(fill="both", expand=True)
        chans = self._channels()
        families = list(dict.fromkeys(FAMILIES.get(c.family, c.family) for c in chans))
        targets = families + [c.label for c in chans]
        names = sorted(set(self.treatments.values()) | {s.treatment for s in self.setpoints if s.treatment})
        v = {"target": tk.StringVar(value=sp.target), "peak_on": tk.BooleanVar(value=sp.peak_on),
             "treatment": tk.StringVar(value=sp.treatment)}
        ttk.Label(frm, text="Traitement").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Combobox(frm, textvariable=v["treatment"], values=names, width=26).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Label(frm, text="vide = tous les capteurs", foreground="#595959").grid(row=0, column=2, sticky="w")
        ttk.Label(frm, text="Famille (ou une seule voie)").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Combobox(frm, textvariable=v["target"], values=targets, width=26).grid(row=1, column=1, sticky="w", padx=6)
        ttk.Label(frm, text="famille : toutes les voies du traitement", foreground="#595959").grid(
            row=1, column=2, sticky="w")
        rows = [("day", "Consigne de jour", "même unité que la voie"), ("night", "Consigne de nuit", ""),
                ("day_start", "Début du jour", "HH:MM"), ("day_end", "Fin du jour", "HH:MM"),
                ("dawn_hours", "Transition nuit → jour (h)", "commence au début du jour, 0 = immédiate"),
                ("dusk_hours", "Transition jour → nuit (h)", "se termine à la fin du jour"), "peak_on",
                ("peak", "Consigne du pic", ""), ("peak_start", "Début du palier de pic", "HH:MM"),
                ("peak_hours", "Durée du palier de pic (h)", ""),
                ("rise_hours", "Transition de montée (h)", "se termine au début du palier"),
                ("fall_hours", "Transition de descente (h)", "commence à la fin du palier"), "",
                ("start", "Valable à partir du", "JJ/MM/AAAA, vide = début des mesures"),
                ("end", "Valable jusqu'au", "JJ/MM/AAAA, vide = fin des mesures")]
        fields_ = [x for x in rows if not isinstance(x, str)]
        r = 2
        for row in rows:
            if isinstance(row, str):
                ttk.Separator(frm, orient="horizontal").grid(row=r, column=0, columnspan=3, sticky="we", pady=6)
                if row:
                    ttk.Checkbutton(frm, text="Pic journalier", variable=v[row]).grid(
                        row=r + 1, column=0, columnspan=3, sticky="w")
                r += 2
                continue
            name, label, hint = row
            val = getattr(sp, name)
            v[name] = tk.StringVar(value=f"{val:g}" if isinstance(val, float) else str(val))
            ttk.Label(frm, text=label).grid(row=r, column=0, sticky="w", pady=2)
            ttk.Entry(frm, textvariable=v[name], width=12).grid(row=r, column=1, sticky="w", padx=6)
            ttk.Label(frm, text=hint, foreground="#595959").grid(row=r, column=2, sticky="w")
            r += 1

        def ok(_=None):
            kw, bad = {"target": v["target"].get().strip(), "peak_on": bool(v["peak_on"].get()),
                       "treatment": v["treatment"].get().strip()}, []
            for name, label, _hint in fields_:
                raw = v[name].get().strip()
                if isinstance(getattr(sp, name), float):
                    try:
                        kw[name] = float(raw.replace(",", "."))
                    except ValueError:
                        bad.append(f"{label} : nombre attendu")
                else:
                    kw[name] = raw
            new = Setpoint(**kw) if not bad else None
            bad = bad or new.errors()
            if bad:
                messagebox.showerror(APP_NAME, "\n".join(bad), parent=top)
                return
            if index is None:
                self.setpoints.append(new)
            else:
                self.setpoints[index] = new
            self.vars["setpoints_enabled"].set(True)
            self._refresh_setpoints(len(self.setpoints) - 1 if index is None else index)
            top.destroy()

        btn = ttk.Frame(frm)
        btn.grid(row=r, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(btn, text="Annuler", command=top.destroy).pack(side="right", padx=4)
        ttk.Button(btn, text="OK", command=ok).pack(side="right")
        top.bind("<Return>", ok)
        top.bind("<Escape>", lambda _: top.destroy())
        top.grab_set()
        return top, ok, v

    def detect_now(self):
        if not self.sources:
            messagebox.showwarning(APP_NAME, "Ajouter au moins un fichier.")
            return
        try:
            opts = self.collect_options()
            chans, _ = prepare([c for s in self.sources for c in s.channels], opts, self.log)
        except ValueError as e:
            messagebox.showerror(APP_NAME, str(e))
            return
        ch = pick_channel(chans, opts.window_detect_channel, opts.window_families)
        self.detected = detect_windows(ch.data, min_hours=opts.window_min_hours, sensitivity=opts.window_sensitivity)
        self.tv_win.delete(*self.tv_win.get_children())
        for i, w in enumerate(self.detected):
            self.tv_win.insert("", "end", iid=str(i), values=(f"{w.start} → {w.end}", f"{w.hours:.2f}",
                                                              f"{w.mean:.1f}", "oui" if w.chosen else ""))
        self.log(f"Détection sur {ch.label} : {len(self.detected)} palier(s)." if self.detected else
                 f"Aucun palier stable détecté sur {ch.label} (essayer une sensibilité plus fine).")

    def _apply_window(self, _=None):
        sel = self.tv_win.selection()
        if sel:
            w = self.detected[int(sel[0])]
            self.vars["window_start"].set(w.start)
            self.vars["window_end"].set(w.end)
            self.vars["window_auto"].set(False)
            self.log(f"Plage manuelle : {w.start}–{w.end} (détection automatique désactivée).")

    # ------------------------------------------------------------ onglet périodes
    def _tab_periods(self, nb):
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="4. Périodes")
        top = ttk.LabelFrame(f, text="Détection sur toute la plage de mesure", padding=6)
        top.pack(fill="x", padx=4, pady=4)
        self._field(top, "periods_enabled", 0)
        self._field(top, "periods_auto", 1)
        ttk.Label(top, text=LABELS["periods_channel"]).grid(row=2, column=0, sticky="w", padx=4, pady=2)
        self.cb_period = ttk.Combobox(top, textvariable=self._var("periods_channel"), width=28)
        self.cb_period.grid(row=2, column=1, sticky="w", padx=4)
        self._field(top, "period_min_days", 3)
        self._field(top, "period_sensitivity", 4)
        ttk.Label(top, text="Phases de plusieurs jours où le profil journalier de la voie ne change pas. "
                            "Si la détection automatique est cochée, le tableau ci-dessous est ignoré à la génération.",
                  foreground="#595959", wraplength=900).grid(row=5, column=0, columnspan=3, sticky="w", padx=4, pady=4)

        bar = ttk.Frame(f)
        bar.pack(fill="x", padx=4, pady=4)
        ttk.Button(bar, text="Détecter maintenant", command=self.detect_periods_now).pack(side="left", padx=4)
        ttk.Button(bar, text="Ajouter une période", command=self.add_period).pack(side="left", padx=4)
        ttk.Button(bar, text="Supprimer la sélection", command=self.remove_period).pack(side="left", padx=4)
        ttk.Label(bar, text="Double-clic sur Nom, Début ou Fin pour modifier (AAAA-MM-JJ). Modifier une période désactive "
                            "la détection automatique.", foreground="#595959").pack(side="left", padx=8)
        self.tv_per = self._tree(f, ("nom", "debut", "fin", "jours"), ("Nom", "Début", "Fin", "Jours"),
                                 (220, 110, 110, 70))
        self.tv_per.bind("<Double-1>", self._edit_period)
        for row in self.opts.periods_manual:
            self.tv_per.insert("", "end", values=self._period_values(*row))

    @staticmethod
    def _period_values(name, start, end):
        try:
            days = str((pd.Timestamp(end).normalize() - pd.Timestamp(start).normalize()).days + 1)
        except (ValueError, TypeError):
            days = ""
        return (name, start, end, days)

    def _periods_from_tree(self):
        return [[v[0], v[1], v[2]] for v in (self.tv_per.item(i, "values") for i in self.tv_per.get_children())]

    def add_period(self):
        n = len(self.tv_per.get_children()) + 1
        self.tv_per.insert("", "end", values=self._period_values(f"Période {n}", "", ""))
        self.vars["periods_auto"].set(False)

    def remove_period(self):
        for i in self.tv_per.selection():
            self.tv_per.delete(i)

    def _edit_period(self, ev):
        col = self.tv_per.identify_column(ev.x)
        iid = self.tv_per.identify_row(ev.y)
        idx = {"#1": 0, "#2": 1, "#3": 2}.get(col)
        if not iid or idx is None:
            return
        x, y, w, h = self.tv_per.bbox(iid, col)
        ed = ttk.Entry(self.tv_per)
        ed.insert(0, self.tv_per.item(iid, "values")[idx])
        ed.place(x=x, y=y, width=max(w, 100), height=h)
        ed.focus_set()

        def commit(_=None):
            vals = [str(v) for v in self.tv_per.item(iid, "values")]
            vals[idx] = ed.get().strip()
            ed.destroy()
            self.tv_per.item(iid, values=self._period_values(*vals[:3]))
            self.vars["periods_auto"].set(False)

        ed.bind("<Return>", commit)
        ed.bind("<FocusOut>", commit)
        ed.bind("<Escape>", lambda _: ed.destroy())

    def detect_periods_now(self):
        if not self.sources:
            messagebox.showwarning(APP_NAME, "Ajouter au moins un fichier.")
            return
        try:
            opts = self.collect_options()
            chans, _ = prepare([c for s in self.sources for c in s.channels], opts, self.log)
        except ValueError as e:
            messagebox.showerror(APP_NAME, str(e))
            return
        sel = [c for c in chans if c.label == opts.periods_channel] or chans
        what = sel[0].label if len(sel) == 1 else f"{len(sel)} voies"
        found = detect_periods([c.data for c in sel], min_days=opts.period_min_days,
                               sensitivity=opts.period_sensitivity)
        if not found:
            self.log(f"Aucune période distincte détectée sur {what} (essayer une sensibilité plus fine ou une "
                     "autre voie).")
            return
        self.tv_per.delete(*self.tv_per.get_children())
        for p in found:
            self.tv_per.insert("", "end", values=self._period_values(p.name, f"{p.start:%Y-%m-%d}",
                                                                     f"{p.end:%Y-%m-%d}"))
        self.vars["periods_enabled"].set(True)
        self.vars["periods_auto"].set(False)
        self.log(f"{len(found)} période(s) détectée(s) sur {what} : modifiables dans le tableau "
                 "(détection automatique désactivée).")

    # ------------------------------------------------------------ onglet graphiques
    def _tab_graphs(self, nb):
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="5. Graphiques")
        g1 = ttk.LabelFrame(f, text="Contenu", padding=6)
        g1.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
        for i, n in enumerate(("graphs_enabled", "graph_overlay", "graph_per_channel", "show_raw", "common_scales",
                               "excel_charts")):
            self._field(g1, n, i)

        g2 = ttk.LabelFrame(f, text="Lissage et style", padding=6)
        g2.grid(row=1, column=0, sticky="nsew", padx=4, pady=4)
        for i, n in enumerate(("loess", "loess_span", "loess_iter", "raw_alpha", "line_width", "co2_tick",
                               "fig_width", "fig_height", "dpi", "excel_max_points", "graph_avg_minutes")):
            self._field(g2, n, i)

        g3 = ttk.LabelFrame(f, text="Échelles fixes (prioritaires sur les échelles automatiques)", padding=6)
        g3.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=4, pady=4)
        ttk.Label(g3, text="Famille").grid(row=0, column=0, sticky="w")
        ttk.Label(g3, text="Min").grid(row=0, column=1)
        ttk.Label(g3, text="Max").grid(row=0, column=2)
        self.scale_vars = {}
        for i, (k, name) in enumerate(FAMILIES.items(), 1):
            lim = self.opts.manual_scales.get(k)
            on = tk.BooleanVar(value=lim is not None)
            lo = tk.StringVar(value=str(lim[0]) if lim else "")
            hi = tk.StringVar(value=str(lim[1]) if lim else "")
            self.scale_vars[k] = (on, lo, hi)
            ttk.Checkbutton(g3, text=name, variable=on).grid(row=i, column=0, sticky="w", pady=2)
            ttk.Entry(g3, textvariable=lo, width=8).grid(row=i, column=1, padx=4)
            ttk.Entry(g3, textvariable=hi, width=8).grid(row=i, column=2, padx=4)

    # ------------------------------------------------------------ onglet sortie
    def _tab_output(self, nb):
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="6. Sortie")
        ttk.Label(f, text=LABELS["output_dir"]).grid(row=0, column=0, sticky="w", padx=4, pady=4)
        ttk.Entry(f, textvariable=self._var("output_dir"), width=70).grid(row=0, column=1, sticky="we", padx=4)
        ttk.Button(f, text="Parcourir…", command=self.browse_dir).grid(row=0, column=2, padx=4)
        ttk.Label(f, text=LABELS["output_name"]).grid(row=1, column=0, sticky="w", padx=4, pady=4)
        ttk.Entry(f, textvariable=self._var("output_name"), width=40).grid(row=1, column=1, sticky="w", padx=4)
        r = 2
        for n in ("ask_location", "include_data_sheet", "export_png", "open_after"):
            self._field(f, n, r)
            r += 1
        ttk.Label(f, text=LABELS["png_subdir"]).grid(row=r, column=0, sticky="w", padx=4, pady=4)
        ttk.Entry(f, textvariable=self._var("png_subdir"), width=30).grid(row=r, column=1, sticky="w", padx=4)
        ttk.Label(f, text="vide = même dossier que le fichier Excel", foreground="#595959").grid(
            row=r + 1, column=1, sticky="w", padx=4)
        f.columnconfigure(1, weight=1)

    def browse_dir(self):
        d = filedialog.askdirectory(title="Dossier de destination", initialdir=self.vars["output_dir"].get() or None)
        if d:
            self.vars["output_dir"].set(str(Path(d)))

    # ------------------------------------------------------------ rafraîchissements
    def refresh(self):
        tv = self.tv_files
        tv.delete(*tv.get_children())
        for i, s in enumerate(self.sources):
            tv.insert("", "end", iid=str(i), values=(s.name, s.fmt, s.sensors, _fmt_dt(s.start), _fmt_dt(s.end),
                                                     _fmt_td(s.interval), len(s.channels), " ".join(s.warnings)))
        self.refresh_channels()
        if self.sources:
            first = self.sources[0].path
            if not self.vars["output_dir"].get().strip():
                self.vars["output_dir"].set(str(first.parent))
            name = self.vars["output_name"].get().strip()
            if not name or name == self.auto_name:
                self.auto_name = f"{first.stem}_rapport.xlsx"
                self.vars["output_name"].set(self.auto_name)

    def refresh_channels(self):
        tv = self.tv_ch
        tv.delete(*tv.get_children())
        for si, s in enumerate(self.sources):
            for ci, c in enumerate(s.channels):
                tv.insert("", "end", iid=f"{si}:{ci}", values=(
                    "☑" if c.include else "☐", c.sensor, c.variable, c.unit, FAMILIES.get(c.family, c.family),
                    c.source, len(c.data), _fmt_dt(c.data.index.min()), _fmt_dt(c.data.index.max())))
        if hasattr(self, "cb_detect"):
            labels = [c.label for s in self.sources for c in s.channels if c.include]
            self.cb_detect["values"] = labels
            self.cb_period["values"] = labels
            self.cb_ref["values"] = list(dict.fromkeys(labels))
            self._refresh_setpoints(self._selected_setpoint())
            data = [c.data for s in self.sources for c in s.channels if c.include and len(c.data)]
            text = ""
            if data:
                first, last = min(d.index.min() for d in data), max(d.index.max() for d in data)
                c0, c1 = max(d.index.min() for d in data), min(d.index.max() for d in data)
                text = f"Mesures : {_fmt_dt(first)} → {_fmt_dt(last)}\n" + (
                    f"Période commune : {_fmt_dt(c0)} → {_fmt_dt(c1)}" if c0 <= c1 else "Aucune période commune")
            self.lbl_range.configure(text=text)

    # ------------------------------------------------------------ génération
    def collect_options(self) -> Options:
        kw, errors = {}, []
        defaults = Options()
        for name, v in self.vars.items():
            ref = getattr(defaults, name)
            raw = v.get()
            if isinstance(ref, bool):
                kw[name] = bool(raw)
            elif isinstance(ref, int):
                try:
                    kw[name] = int(str(raw).strip() or 0)
                except ValueError:
                    errors.append(f"{LABELS[name]} : nombre entier attendu.")
            elif isinstance(ref, float):
                try:
                    kw[name] = float(str(raw).replace(",", ".").strip())
                except ValueError:
                    errors.append(f"{LABELS[name]} : nombre attendu.")
            else:
                kw[name] = str(raw).strip()
        kw["window_families"] = [k for k, v in self.win_fam.items() if v.get()]
        kw["align_method"] = next((k for k, v in ALIGN_METHODS.items() if v == self.align_method.get()), "nearest")
        kw["periods_manual"] = self._periods_from_tree()
        kw["setpoints"] = [sp.to_dict() for sp in self.setpoints]
        kw["treatments"] = dict(self.treatments)
        scales = {}
        for k, (on, lo, hi) in self.scale_vars.items():
            if on.get():
                try:
                    scales[k] = [float(lo.get().replace(",", ".")), float(hi.get().replace(",", "."))]
                except ValueError:
                    errors.append(f"Échelle {FAMILIES[k]} : min et max numériques attendus.")
        kw["manual_scales"] = scales
        if errors:
            raise ValueError("\n".join(errors))
        opts = Options(**kw)
        opts.validate()
        return opts

    def generate(self):
        if self.busy:
            return
        if not self.sources:
            messagebox.showwarning(APP_NAME, "Ajouter au moins un fichier.")
            return
        asked = False
        if self.vars["ask_location"].get():
            name = self.vars["output_name"].get().strip() or "rapport.xlsx"
            path = filedialog.asksaveasfilename(
                title="Enregistrer le fichier Excel", defaultextension=".xlsx",
                initialdir=self.vars["output_dir"].get().strip() or None,
                initialfile=name if name.lower().endswith(".xlsx") else name + ".xlsx",
                filetypes=[("Classeur Excel", "*.xlsx")])
            if not path:
                return
            self.vars["output_dir"].set(str(Path(path).parent))
            self.vars["output_name"].set(Path(path).name)
            asked = True
        try:
            opts = self.collect_options()
        except ValueError as e:
            messagebox.showerror(APP_NAME, str(e))
            return
        if not asked and opts.output_path.exists() and not messagebox.askyesno(
                APP_NAME, f"{opts.output_path.name} existe déjà. Le remplacer ?"):
            return
        self.opts = opts
        save_options(opts)
        self._set_busy(True)
        self.progress["value"] = 0

        def work():
            try:
                path, _ = run(self.sources, opts, log=lambda m: self.q.put(("log", m)),
                              progress=lambda p: self.q.put(("progress", p)))
                self.q.put(("done", path))
            except Exception as e:  # noqa: BLE001 - remonté à l'utilisateur
                self.q.put(("log", traceback.format_exc()))
                self.q.put(("error", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def open_dir(self):
        d = self.vars["output_dir"].get().strip()
        if d and Path(d).is_dir():
            os.startfile(d)

    # ------------------------------------------------------------ boucle d'événements
    def log(self, msg):
        self.log_txt.configure(state="normal")
        self.log_txt.insert("end", msg + "\n")
        self.log_txt.see("end")
        self.log_txt.configure(state="disabled")

    def _set_busy(self, busy):
        self.busy = busy
        self.btn_go.configure(state="disabled" if busy else "normal")
        self.root.configure(cursor="watch" if busy else "")

    def _poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.log(val)
                elif kind == "progress":
                    self.progress["value"] = val
                elif kind == "source":
                    self.sources.append(val)
                elif kind == "loaded":
                    self._set_busy(False)
                    self.refresh()
                elif kind == "done":
                    self._set_busy(False)
                    self.log(f"Fichier créé : {val}")
                    if self.opts.open_after:
                        os.startfile(val)
                    else:
                        messagebox.showinfo(APP_NAME, f"Fichier créé :\n{val}")
                elif kind == "error":
                    self._set_busy(False)
                    self.progress["value"] = 0
                    messagebox.showerror(APP_NAME, val)
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def on_close(self):
        try:
            save_options(self.collect_options())
        except (ValueError, OSError):
            pass
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()
