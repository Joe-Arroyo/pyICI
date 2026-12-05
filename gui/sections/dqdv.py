#!/usr/bin/env python3
"""dQ/dV analysis section for the pyICI GUI.

Differential capacity (dQ/dV vs voltage) of the selected cycles, by one of two
methods from ``analysis.dqdv_analyzer``:

* **Pulse average** (default) - the voltage averaged over one pulse of charge
  before the derivative, which removes the pattern repeated inside every ICI
  pulse.
* **LEAN** - charge summed in voltage buckets (Feng et al. 2020), with an
  optional reversible filter. The bucket width is chosen automatically unless
  the user sets it.

Both work on the measured voltage (no ohmic-drop correction). Rests, low-current
samples and the voltage recovery after each rest are removed first. Files are
taken from the Data loading section; everything else is self-contained, so this
section needs nothing from Regression or R & k.
"""
import os
import tkinter as tk
from tkinter import filedialog

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import customtkinter as ctk

from gui import theme
from gui.components.plot_panel import PlotPanel
from gui.components.export_helper import export_figure
from gui.components.scroll import AutoHideScrollableFrame
import analysis.dqdv_analyzer as dq
import analysis.rk_analyzer as ka

FILE_PALETTE = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e",
                "#17becf", "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22"]

METHOD_LABELS = {"Pulse average": dq.METHOD_PULSE, "LEAN": dq.METHOD_LEAN}
FILTER_LABELS = {"None": "none", "① 3-point": "1", "② 5-point": "2", "③ 7-point": "3"}
PHASE_LABELS = {"Both": ("charge", "discharge"), "Charge": ("charge",),
                "Discharge": ("discharge",)}
BUCKET_CHOICES = ["Auto", "2", "3", "4", "5", "6", "7", "8", "10", "12", "15", "20"]
STEP_CHOICES = ["Auto", "1", "2", "3", "4", "5", "7", "10"]


def _truncate_cmap(cmap, lo=0.4, hi=1.0, n=256):
    from matplotlib.colors import LinearSegmentedColormap
    return LinearSegmentedColormap.from_list(
        f"{cmap.name}_trunc", cmap(np.linspace(lo, hi, n)))


class DqdvSection(ctk.CTkFrame):
    """Left controls + right dQ/dV plot (same layout as the other sections)."""

    def __init__(self, parent, app):
        super().__init__(parent, fg_color="transparent")
        self.app = app

        self.sel_file = None
        self._result = None           # DqdvResult for the selected file
        self._overlay = None          # {fname: DqdvResult} when overlay is on
        self._cycle_list = []

        self.file_var = tk.StringVar(value="")
        self.overlay_var = tk.BooleanVar(value=False)
        self.cycle_text_var = tk.StringVar(value="")
        self.phase_var = tk.StringVar(value="Both")
        self.method_var = tk.StringVar(value="Pulse average")
        self.bucket_var = tk.StringVar(value="Auto")
        self.filter_var = tk.StringVar(value="① 3-point")
        self.passes_var = tk.StringVar(value="1")
        self.step_var = tk.StringVar(value="Auto")
        self.window_var = tk.StringVar(value="1")
        self.recovery_var = tk.StringVar(value=f"{dq.RECOVERY_TOL_MV:g}")
        self.cc_var = tk.StringVar(value=f"{dq.CC_CURRENT_FRACTION * 100:g}")

        self.xmin_var = tk.StringVar(value="")
        self.xmax_var = tk.StringVar(value="")
        self.ymin_var = tk.StringVar(value="")
        self.ymax_var = tk.StringVar(value="")

        self.fig_w_var = tk.StringVar(value="8")
        self.fig_h_var = tk.StringVar(value="6")
        self.dpi_var = tk.StringVar(value="300")
        self.fmt_var = tk.StringVar(value="png")
        self._adv_open = False
        self._export_open = False

        self._build()

    # ---- layout -----------------------------------------------------------
    def _build(self):
        card, outer = theme.card(self, "dQ/dV analysis - controls", width=theme.CONTROL_W)
        card.pack(side="left", fill="y", padx=(0, theme.GAP))
        card.pack_propagate(False)
        body = AutoHideScrollableFrame(outer, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=(2, 12))
        self._body = body

        def slabel(text, pady=(0, 2), parent=None):
            ctk.CTkLabel(parent or body, text=text, font=theme.font_sans(13, "bold"),
                         text_color=theme.TEXT, anchor="w").pack(fill="x", pady=pady)

        def teal_combo(parent, variable, values, command):
            return ctk.CTkComboBox(
                parent, variable=variable, values=values, state="readonly", command=command,
                fg_color=theme.ACCENT, text_color="#ffffff",
                border_color=theme.ACCENT_HOVER, border_width=1,
                button_color=theme.ACCENT_HOVER, button_hover_color=theme.ACCENT,
                font=theme.font_sans(13), dropdown_font=theme.font_sans(13),
                dropdown_fg_color=theme.SURFACE, dropdown_text_color=theme.TEXT,
                dropdown_hover_color=theme.ACCENT_TINT)

        def value_row(parent, label, widget_factory):
            r = ctk.CTkFrame(parent, fg_color="transparent")
            r.pack(fill="x", pady=(6, 0))
            ctk.CTkLabel(r, text=label, font=theme.font_sans(12), text_color=theme.MUTED,
                         anchor="w").pack(side="left")
            w = widget_factory(r)
            w.pack(side="right")
            return w

        def small_combo(parent, variable, values, width=110, editable=False):
            return ctk.CTkComboBox(
                parent, variable=variable, values=values, width=width,
                state="normal" if editable else "readonly",
                font=theme.font_mono(12), dropdown_font=theme.font_sans(12),
                button_color=theme.ACCENT, button_hover_color=theme.ACCENT_HOVER,
                border_color=theme.BORDER, corner_radius=theme.RADIUS_INPUT)

        # File
        slabel("File")
        self.file_menu = teal_combo(body, self.file_var, ["(no files)"], self._on_file_change)
        self.file_menu.pack(fill="x", pady=(2, 0))
        ctk.CTkLabel(body, text="(files are loaded in Data loading)", font=theme.font_sans(12),
                     text_color=theme.MUTED, anchor="w").pack(fill="x", pady=(0, 2))
        ctk.CTkCheckBox(body, text="Overlay all files (compare)", variable=self.overlay_var,
                        font=theme.font_sans(13), text_color=theme.TEXT,
                        fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER
                        ).pack(anchor="w", pady=(6, 0))

        # Cycles and phase
        slabel("Cycles", pady=(10, 2))
        ctk.CTkLabel(body, text="blank = all,  e.g. 1,3,5  or  1-5", font=theme.font_sans(12),
                     text_color=theme.MUTED, anchor="w").pack(fill="x", pady=(0, 2))
        self.cycle_entry = ctk.CTkEntry(body, textvariable=self.cycle_text_var,
                                        font=theme.font_sans(13), corner_radius=theme.RADIUS_INPUT)
        self.cycle_entry.pack(fill="x")
        self.cycle_entry.bind("<Return>", lambda e: self._compute_and_plot())
        self.cycle_hint = ctk.CTkLabel(body, text="", font=theme.font_sans(12),
                                       text_color=theme.MUTED, anchor="w")
        self.cycle_hint.pack(fill="x")

        slabel("Phase", pady=(8, 2))
        ctk.CTkSegmentedButton(
            body, values=list(PHASE_LABELS.keys()), variable=self.phase_var,
            font=theme.font_sans(13, "bold"),
            selected_color=theme.ACCENT, selected_hover_color=theme.ACCENT_HOVER,
            unselected_color=theme.MUTED, unselected_hover_color=theme.TEXT,
            text_color="#ffffff").pack(fill="x")

        # Method
        slabel("Method", pady=(12, 2))
        self.method_menu = teal_combo(body, self.method_var, list(METHOD_LABELS.keys()),
                                      lambda _c: self._sync_method_controls())
        self.method_menu.pack(fill="x")

        # Method-specific controls (one frame shown at a time)
        self.method_box = ctk.CTkFrame(body, fg_color="transparent")
        self.method_box.pack(fill="x")

        self.lean_frame = ctk.CTkFrame(self.method_box, fg_color="transparent")
        self.bucket_combo = value_row(self.lean_frame, "Bucket (mV)",
                                      lambda r: small_combo(r, self.bucket_var, BUCKET_CHOICES,
                                                            editable=True))
        value_row(self.lean_frame, "Filter",
                  lambda r: small_combo(r, self.filter_var, list(FILTER_LABELS.keys()), width=140))
        value_row(self.lean_frame, "Filter passes",
                  lambda r: small_combo(r, self.passes_var, ["1", "2", "3"], width=80))
        ctk.CTkLabel(self.lean_frame, text="Auto: smallest bucket that keeps the curve smooth\n"
                                           "and ≥ 20 samples per bucket",
                     font=theme.font_sans(11), text_color=theme.MUTED, anchor="w",
                     justify="left").pack(fill="x", pady=(4, 0))

        self.pulse_frame = ctk.CTkFrame(self.method_box, fg_color="transparent")
        value_row(self.pulse_frame, "Voltage step (mV)",
                  lambda r: small_combo(r, self.step_var, STEP_CHOICES, editable=True))
        value_row(self.pulse_frame, "Window (pulses)",
                  lambda r: small_combo(r, self.window_var, ["1", "2", "3"], width=80))
        ctk.CTkLabel(self.pulse_frame, text="Resolution: one pulse of charge.\n"
                                            "Needs rests (ICI pulses).",
                     font=theme.font_sans(11), text_color=theme.MUTED, anchor="w",
                     justify="left").pack(fill="x", pady=(4, 0))
        self._sync_method_controls(replot=False)

        # Advanced (cleaning thresholds)
        self.adv_toggle = ctk.CTkButton(
            body, text="⚙  Advanced   +", anchor="w", height=30, command=self._toggle_adv,
            fg_color=theme.BG, text_color=theme.MUTED, hover_color=theme.ACCENT_TINT,
            font=theme.font_sans(12), corner_radius=theme.RADIUS_INPUT)
        self.adv_toggle.pack(fill="x", pady=(12, 0))
        self.adv_frame = ctk.CTkFrame(body, fg_color=theme.BG, corner_radius=theme.RADIUS_INPUT)
        inner = ctk.CTkFrame(self.adv_frame, fg_color="transparent")
        inner.pack(fill="x", padx=8, pady=(2, 8))
        value_row(inner, "Recovery tolerance (mV)",
                  lambda r: ctk.CTkEntry(r, textvariable=self.recovery_var, width=70,
                                         font=theme.font_mono(12), corner_radius=theme.RADIUS_INPUT))
        value_row(inner, "Constant-current threshold (%)",
                  lambda r: ctk.CTkEntry(r, textvariable=self.cc_var, width=70,
                                         font=theme.font_mono(12), corner_radius=theme.RADIUS_INPUT))

        ctk.CTkButton(body, text="Plot dQ/dV", command=self._compute_and_plot,
                      fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER,
                      font=theme.font_sans(13, "bold"), corner_radius=theme.RADIUS_INPUT
                      ).pack(fill="x", pady=(12, 0))

        # Axis limits
        ctk.CTkLabel(body, text="Axis limits  (blank = auto)", font=theme.font_sans(12, "bold"),
                     text_color=theme.TEXT, anchor="w").pack(fill="x", pady=(14, 2))
        self._limit_row(body, "V", self.xmin_var, self.xmax_var)
        self._limit_row(body, "dQ/dV", self.ymin_var, self.ymax_var)
        lim_btns = ctk.CTkFrame(body, fg_color="transparent")
        lim_btns.pack(fill="x", pady=(4, 0))
        ctk.CTkButton(lim_btns, text="Apply", command=self._plot, height=30,
                      fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER,
                      font=theme.font_sans(12, "bold"), corner_radius=theme.RADIUS_INPUT
                      ).pack(side="left", fill="x", expand=True, padx=(0, 3))
        ctk.CTkButton(lim_btns, text="Auto", command=self._auto_limits, height=30,
                      fg_color=theme.SURFACE, text_color=theme.ACCENT, border_color=theme.ACCENT,
                      border_width=1, hover_color=theme.ACCENT_TINT, font=theme.font_sans(12),
                      corner_radius=theme.RADIUS_INPUT).pack(side="left", fill="x", expand=True,
                                                             padx=(3, 0))

        # Short status of the last calculation (settings + any warnings), like
        # the info line of the R & k section.
        self.info = ctk.CTkLabel(body, text="", font=theme.font_mono(12), text_color=theme.MUTED,
                                 anchor="w", justify="left", wraplength=320)
        self.info.pack(fill="x", pady=(10, 0))

        # Export figure (collapsible) + CSV
        self.exp_toggle = ctk.CTkButton(
            body, text="⚙  Export settings   +", anchor="w", height=30, command=self._toggle_export,
            fg_color=theme.BG, text_color=theme.MUTED, hover_color=theme.ACCENT_TINT,
            font=theme.font_sans(12), corner_radius=theme.RADIUS_INPUT)
        self.exp_toggle.pack(fill="x", pady=(12, 0))
        self.exp_frame = ctk.CTkFrame(body, fg_color=theme.BG, corner_radius=theme.RADIUS_INPUT)
        self._build_export(self.exp_frame)
        self.csv_btn = ctk.CTkButton(body, text="Export dQ/dV CSV", command=self._export_csv,
                                     fg_color=theme.SURFACE, text_color=theme.ACCENT,
                                     border_color=theme.ACCENT, border_width=1,
                                     hover_color=theme.ACCENT_TINT, font=theme.font_sans(13),
                                     corner_radius=theme.RADIUS_INPUT)
        self.csv_btn.pack(fill="x", pady=(8, 0))

        # Plot card: the plot only, as in the other sections
        plot_card, plot_body = theme.card(self, "dQ/dV analysis - plot")
        plot_card.pack(side="left", fill="both", expand=True)
        self.panel = PlotPanel(plot_body, figsize=(8, 6))
        self.panel.pack(fill="both", expand=True)

    def _limit_row(self, parent, label, lo_var, hi_var):
        r = ctk.CTkFrame(parent, fg_color="transparent")
        r.pack(fill="x", pady=1)
        ctk.CTkLabel(r, text=label, font=theme.font_sans(12), text_color=theme.MUTED,
                     width=48, anchor="w").pack(side="left")
        ctk.CTkEntry(r, textvariable=lo_var, placeholder_text="min", width=80,
                     font=theme.font_mono(12), corner_radius=theme.RADIUS_INPUT
                     ).pack(side="left", padx=(4, 6))
        ctk.CTkEntry(r, textvariable=hi_var, placeholder_text="max", width=80,
                     font=theme.font_mono(12), corner_radius=theme.RADIUS_INPUT).pack(side="left")

    def _build_export(self, parent):
        pad = 8
        size_row = ctk.CTkFrame(parent, fg_color="transparent")
        size_row.pack(fill="x", padx=pad, pady=(pad, 1))
        ctk.CTkLabel(size_row, text="Size (in)", font=theme.font_sans(12),
                     text_color=theme.MUTED, width=62, anchor="w").pack(side="left")
        ctk.CTkEntry(size_row, textvariable=self.fig_w_var, width=58, font=theme.font_mono(12),
                     corner_radius=theme.RADIUS_INPUT).pack(side="left")
        ctk.CTkLabel(size_row, text="×", font=theme.font_sans(12),
                     text_color=theme.MUTED, width=16).pack(side="left")
        ctk.CTkEntry(size_row, textvariable=self.fig_h_var, width=58, font=theme.font_mono(12),
                     corner_radius=theme.RADIUS_INPUT).pack(side="left")
        dpi_row = ctk.CTkFrame(parent, fg_color="transparent")
        dpi_row.pack(fill="x", padx=pad, pady=1)
        ctk.CTkLabel(dpi_row, text="DPI", font=theme.font_sans(12),
                     text_color=theme.MUTED, width=62, anchor="w").pack(side="left")
        ctk.CTkEntry(dpi_row, textvariable=self.dpi_var, width=58, font=theme.font_mono(12),
                     corner_radius=theme.RADIUS_INPUT).pack(side="left")
        ctk.CTkLabel(dpi_row, text="Format", font=theme.font_sans(12),
                     text_color=theme.MUTED, anchor="e").pack(side="left", padx=(12, 4))
        ctk.CTkOptionMenu(dpi_row, variable=self.fmt_var, values=["png", "pdf", "svg", "tiff"],
                          width=78, fg_color=theme.SURFACE, text_color=theme.TEXT,
                          button_color=theme.ACCENT, button_hover_color=theme.ACCENT_HOVER,
                          font=theme.font_sans(12), dropdown_font=theme.font_sans(12)
                          ).pack(side="left")
        ctk.CTkButton(parent, text="Export figure", command=self._export_figure,
                      fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER,
                      font=theme.font_sans(13, "bold"), corner_radius=theme.RADIUS_INPUT
                      ).pack(fill="x", padx=pad, pady=(6, pad))

    # ---- collapsibles / method switch --------------------------------------
    def _toggle_adv(self):
        self._adv_open = not self._adv_open
        if self._adv_open:
            self.adv_frame.pack(fill="x", pady=(6, 0), after=self.adv_toggle)
            self.adv_toggle.configure(text="⚙  Advanced   –")
        else:
            self.adv_frame.pack_forget()
            self.adv_toggle.configure(text="⚙  Advanced   +")

    def _toggle_export(self):
        self._export_open = not self._export_open
        if self._export_open:
            self.exp_frame.pack(fill="x", pady=(6, 0), after=self.exp_toggle)
            self.exp_toggle.configure(text="⚙  Export settings   –")
        else:
            self.exp_frame.pack_forget()
            self.exp_toggle.configure(text="⚙  Export settings   +")

    def _sync_method_controls(self, replot=True):
        self.lean_frame.pack_forget()
        self.pulse_frame.pack_forget()
        if METHOD_LABELS[self.method_var.get()] == dq.METHOD_LEAN:
            self.lean_frame.pack(fill="x")
        else:
            self.pulse_frame.pack(fill="x")
        # Picking a method redraws at once with that method's current settings
        # (Auto by default), so the two methods can be compared by switching.
        if replot and self.sel_file in self._files():
            self._compute_and_plot()

    # ---- shared-data access ----------------------------------------------
    def _status(self, msg):
        try:
            self.app.set_status(msg)
        except Exception:
            pass

    def _files(self):
        return getattr(self.app.section_frames.get("data"), "files", {})

    def on_show(self):
        self._refresh_from_data()

    def _refresh_from_data(self):
        ds = self.app.section_frames.get("data")
        files = self._files()
        names = list(files.keys())
        self.file_menu.configure(values=names or ["(no files)"])
        if not names:
            self.sel_file = None
            self._result = None
            self._overlay = None
            self.file_var.set("")
            self.cycle_hint.configure(text="")
            self.info.configure(text="Load a file in the Data loading section first.")
            self.panel.figure.clear()
            self.panel.refresh()
            return
        changed = self.sel_file not in files
        if changed:
            self.sel_file = getattr(ds, "active_name", None) or names[0]
        self.file_var.set(self.sel_file)
        self._cycle_list = list(files[self.sel_file]["cycle_list"])
        self.cycle_hint.configure(
            text=f"available: {min(self._cycle_list)}–{max(self._cycle_list)} "
                 f"({len(self._cycle_list)})" if self._cycle_list else "")
        if changed or (self._result is None and self._overlay is None):
            self._compute_and_plot()

    def _on_file_change(self, name):
        if name not in self._files():
            return
        self.sel_file = name
        self._result = None
        self._refresh_from_data()

    # ---- settings parsing ---------------------------------------------------
    def _read_settings(self):
        """Collect the controls into keyword arguments for compute_dqdv, or
        return None (with a status message) when a value is invalid."""
        method = METHOD_LABELS[self.method_var.get()]

        def opt_float(text, what):
            s = str(text).strip()
            if s.lower() in ("", "auto"):
                return None, True
            try:
                v = float(s)
            except ValueError:
                self._status(f"{what} must be a number or Auto")
                return None, False
            if v <= 0:
                self._status(f"{what} must be positive")
                return None, False
            return v, True

        kw = {"method": method, "phases": PHASE_LABELS[self.phase_var.get()]}
        if method == dq.METHOD_LEAN:
            b, ok = opt_float(self.bucket_var.get(), "Bucket")
            if not ok:
                return None
            kw.update(bucket_mV=b, filter_name=FILTER_LABELS[self.filter_var.get()],
                      passes=int(self.passes_var.get()))
        else:
            s, ok = opt_float(self.step_var.get(), "Voltage step")
            if not ok:
                return None
            kw.update(step_mV=s, n_pulses=int(self.window_var.get()))
        try:
            kw["recovery_tol_mV"] = float(self.recovery_var.get())
            kw["cc_fraction"] = float(self.cc_var.get()) / 100.0
        except ValueError:
            self._status("Advanced settings must be numbers")
            return None
        if kw["recovery_tol_mV"] <= 0 or not (0 < kw["cc_fraction"] <= 1):
            self._status("Recovery tolerance must be > 0 and the threshold within 0-100 %")
            return None
        return kw

    def _cycles_for(self, rec):
        cyc_list = list(rec["cycle_list"])
        return ka.parse_cycle_input(self.cycle_text_var.get(), cyc_list) or cyc_list

    # ---- compute + plot ---------------------------------------------------
    def _compute_and_plot(self):
        files = self._files()
        if not files or self.sel_file not in files:
            self._status("Load a file first")
            return
        kw = self._read_settings()
        if kw is None:
            return
        self._status("Computing dQ/dV…")
        try:
            if self.overlay_var.get() and len(files) > 1:
                self._overlay = {}
                for fname, rec in files.items():
                    self._overlay[fname] = dq.compute_dqdv(
                        rec["df_raw"], self._cycles_for(rec),
                        mass_mg=float(rec.get("mass", 0.0) or 0.0), **kw)
                self._result = None
                self.info.configure(text=self._info_text(self._overlay, overlay=True))
            else:
                rec = files[self.sel_file]
                self._overlay = None
                self._result = dq.compute_dqdv(
                    rec["df_raw"], self._cycles_for(rec),
                    mass_mg=float(rec.get("mass", 0.0) or 0.0), **kw)
                self.info.configure(text=self._info_text({self.sel_file: self._result}))
        except Exception as exc:          # keep the GUI alive on odd files
            self._status(f"dQ/dV failed: {exc}")
            return
        res = self._result or next(iter(self._overlay.values()))
        n_warn = sum(len(r.warnings) for r in ([self._result] if self._result else
                                               self._overlay.values()))
        self._status(f"dQ/dV ready: {dq.settings_summary(res.settings)}"
                     + (f" · {n_warn} warning(s)" if n_warn else ""))
        self._plot()

    def _plot(self):
        fig = self.panel.figure
        fig.clear()
        ax = fig.add_subplot(111)
        if self._overlay is not None:
            self._plot_overlay(fig, ax)
        elif self._result is not None:
            self._plot_single(fig, ax)
        else:
            self.panel.refresh()
            return
        ax.axhline(0, color="black", linewidth=0.8, alpha=0.5)
        ax.set_xlabel("Voltage (V)", fontsize=12)
        res = self._result or next(iter(self._overlay.values()))
        ax.set_ylabel(f"dQ/dV ({res.units})", fontsize=12)
        ax.grid(True, alpha=0.3)
        self._apply_limits(ax)
        self.panel.refresh()

    def _plot_single(self, fig, ax):
        data = self._result.data
        if data.empty:
            ax.text(0.5, 0.5, "No dQ/dV for the selected cycles", ha="center", va="center",
                    transform=ax.transAxes, color=theme.MUTED)
            return
        full = self._cycle_list or sorted(data["cycle"].unique())
        lo, hi = min(full), max(full)
        span = (hi - lo) or 1
        cmap_c, cmap_d = plt.colormaps["Blues"], plt.colormaps["Reds"]

        def shade(cmap, cyc):
            return cmap(0.4 + 0.6 * (cyc - lo) / span)

        drawn = []
        for cyc in sorted(data["cycle"].unique()):
            cd = data[data["cycle"] == cyc]
            for phase, cmap in (("charge", cmap_c), ("discharge", cmap_d)):
                part = cd[cd["phase"] == phase]
                if not part.empty:
                    ax.plot(part["voltage"], part["dqdv"], "-", color=shade(cmap, cyc),
                            linewidth=1.5, alpha=0.9)
            drawn.append(cyc)
        if len(drawn) > 10:
            from matplotlib.cm import ScalarMappable
            from matplotlib.colors import Normalize
            norm = Normalize(vmin=lo, vmax=hi)
            for cmap, label, pad in ((cmap_c, "Charge – cycle", 0.02),
                                     (cmap_d, "Discharge – cycle", 0.10)):
                sm = ScalarMappable(cmap=_truncate_cmap(cmap), norm=norm)
                sm.set_array([])
                cb = fig.colorbar(sm, ax=ax, pad=pad, fraction=0.05)
                cb.set_label(label, rotation=270, labelpad=14)
        elif drawn:
            from matplotlib.legend_handler import HandlerTuple
            handles = [(Line2D([0], [0], color=shade(cmap_c, c), linewidth=1.8),
                        Line2D([0], [0], color=shade(cmap_d, c), linewidth=1.8)) for c in drawn]
            leg = ax.legend(handles, [f"Cycle {c}" for c in drawn],
                            handler_map={tuple: HandlerTuple(ndivide=None)}, loc="best", fontsize=9)
            if leg is not None:
                leg.set_draggable(True)

    def _plot_overlay(self, fig, ax):
        for i, (fname, res) in enumerate(self._overlay.items()):
            color = FILE_PALETTE[i % len(FILE_PALETTE)]
            first = True
            for (cyc, phase), part in res.data.groupby(["cycle", "phase"], sort=False):
                ax.plot(part["voltage"], part["dqdv"], "-", color=color, linewidth=1.4,
                        alpha=0.85, label=fname if first else "_nolegend_")
                first = False
        leg = ax.legend(loc="best", fontsize=8)
        if leg is not None:
            leg.set_draggable(True)

    def _apply_limits(self, ax):
        def _val(var):
            s = var.get().strip()
            try:
                return float(s) if s else None
            except ValueError:
                return None
        xlo, xhi = _val(self.xmin_var), _val(self.xmax_var)
        ylo, yhi = _val(self.ymin_var), _val(self.ymax_var)
        if xlo is not None or xhi is not None:
            ax.set_xlim(left=xlo, right=xhi)
        if ylo is not None or yhi is not None:
            ax.set_ylim(bottom=ylo, top=yhi)

    def _auto_limits(self):
        for v in (self.xmin_var, self.xmax_var, self.ymin_var, self.ymax_var):
            v.set("")
        self._plot()

    # ---- info line ------------------------------------------------------
    @staticmethod
    def _info_text(results, overlay=False):
        """Settings of the last calculation and any warnings, kept short."""
        first = next(iter(results.values()))
        lines = [dq.settings_summary(first.settings)]
        if overlay:
            lines.append(f"Overlay: {len(results)} files")
        for fname, res in results.items():
            for w in res.warnings:
                lines.append(f"! {fname}: {w}" if overlay else f"! {w}")
        return "\n".join(lines)

    # ---- export -----------------------------------------------------------
    def _export_figure(self):
        if self._result is None and not self._overlay:
            self._status("Nothing to export - plot dQ/dV first")
            return
        try:
            w = float(self.fig_w_var.get())
            h = float(self.fig_h_var.get())
            dpi = int(float(self.dpi_var.get()))
        except ValueError:
            self._status("Figure size and DPI must be numbers")
            return
        if w <= 0 or h <= 0 or dpi <= 0:
            self._status("Figure size and DPI must be positive")
            return
        fmt = self.fmt_var.get()
        stem = "pyICI_overlay" if self._overlay else os.path.splitext(self.sel_file or "pyICI")[0]
        path = filedialog.asksaveasfilename(
            title="Export dQ/dV figure", defaultextension=f".{fmt}",
            initialfile=f"{stem}_dQdV.{fmt}",
            filetypes=[(fmt.upper(), f"*.{fmt}"), ("All files", "*.*")])
        if not path:
            return
        try:
            export_figure(self.panel.figure, path, width_in=w, height_in=h, dpi=dpi)
        except Exception as exc:
            self._status(f"Export failed: {exc}")
            return
        self._status(f"Exported → {os.path.basename(path)}  ({w:g}×{h:g} in, {dpi} dpi)")

    def _export_csv(self):
        results = (self._overlay if self._overlay
                   else ({self.sel_file: self._result} if self._result is not None else None))
        if not results:
            self._status("Nothing to export - plot dQ/dV first")
            return
        frames = []
        for fname, res in results.items():
            df = res.data.rename(columns={"cycle": "Cycle", "phase": "Phase",
                                          "voltage": "Voltage (V)",
                                          "dqdv": f"dQ/dV ({res.units})"}).copy()
            if self._overlay:
                df.insert(0, "File", fname)
            frames.append(df)
        table = pd.concat(frames, ignore_index=True)
        if table.empty:
            self._status("No dQ/dV data to export")
            return
        stem = "pyICI_overlay" if self._overlay else os.path.splitext(self.sel_file or "pyICI")[0]
        path = filedialog.asksaveasfilename(
            title="Export dQ/dV data", defaultextension=".csv", initialfile=f"{stem}_dQdV.csv",
            filetypes=[("CSV", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        first = next(iter(results.values()))
        s = first.settings
        header = [
            "# pyICI dQ/dV export",
            f"# file(s): {', '.join(results.keys())}",
            f"# settings: {dq.settings_summary(s)}",
            f"# cleaning: rests removed; samples below {s['cc_fraction'] * 100:g} % of the pulse "
            f"current removed; recovery samples > {s['recovery_tol_mV']:g} mV behind the running "
            f"extreme removed" + (" (their charge carried to the next kept sample)"
                                  if s["method"] == dq.METHOD_LEAN else ""),
            "# LEAN: Feng et al., eTransportation 3 (2020) 100051; filters from its Table 3",
            "# charge positive, discharge negative; no ohmic-drop correction",
        ]
        try:
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write("\n".join(header) + "\n")
                table.to_csv(fh, index=False)
        except Exception as exc:
            self._status(f"CSV export failed: {exc}")
            return
        self._status(f"Exported {len(table)} rows → {os.path.basename(path)}")
