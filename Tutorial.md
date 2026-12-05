# Tutorial

> _**Before starting:** install pyICI — see the [README](README.md#installation) (`pip install ici-analysis`). This guide assumes pyICI is installed and running._

pyICI opens with five sections, shown as tabs across the top and worked through
left to right:

1. **Data loading** — load files and view the raw data / capacity
2. **Pulse verification** — check that the current-interruption pulses are detected correctly
3. **dQ/dV analysis** — incremental-capacity curves (pulse average or LEAN)
4. **Regression** — fit ΔV vs √t for each pulse and inspect R²
5. **R & k analysis** — compute and plot the resistances *R* and *k*

The dQ/dV section only needs the loaded data; Regression and R & k are
independent of it.

Every section has its controls on the left and its plots on the right, and each
section picks its own active file, so datasets can be compared side by side.


---

## File format

pyICI reads **.txt** files, with units of **seconds, Volts and milliAmps**.

- **Single cycle** — three columns:
  ```
  Time (s)  Voltage (V)  Current (mA)
  time0     Voltage0     Current0
  time1     Voltage1     Current1
  ...       ...          ...
  ```
- **Multiple cycles** — four columns:
  ```
  Cycle number  Time (s)  Voltage (V)  Current (mA)
  Cycle0        time0     Voltage0     Current0
  Cycle1        time1     Voltage1     Current1
  ...           ...       ...          ...
  ```

See examples in the [data](/data) folder.

**Cycle detection.** Files with a cycle-number column use those numbers directly.
Three-column files have their cycles detected automatically from the current
signal — each charge + discharge pair counts as one cycle, and the brief current
interruptions are absorbed into the surrounding half-cycle. Files with **more than
three columns** (or with no recognizable header) open a **column-mapping dialog**
on load, where the columns for Time, Voltage, Current and (optionally) Cycle
number are assigned; any other columns are ignored.

<img width="424" height="399" alt="1" src="https://github.com/user-attachments/assets/b71be6e6-29d7-4372-8d7f-fa62273ce59b" />

---

## 1. Data loading

Use **Browse…** then **Add file** to load one or more datasets; they appear in the
**Loaded files** list, where the active file can be selected, a per-file sample
**mass (mg)** set, or files removed (**Clear all** removes them all). Tick **Overlay all
files** to compare several files on one plot.

The **View** dropdown switches between two plots:

- **Voltage vs time** — seconds shown in hours, coloured by cycle. Use the
  **Cycles** field to show all cycles (leave blank), a subset (`1,3,5` or `1-5`),
  or a single cycle. Tick **Show current (time view)** to add a current-vs-time
  subplot beneath the voltage.

<img width="2880" height="1704" alt="2" src="https://github.com/user-attachments/assets/51b30d78-dd99-4055-b104-564164df2be3" />


  For 10 cycles or fewer each cycle gets its own colour with a legend; with more
  than 10, the legend becomes a colorbar.

- **Capacity vs voltage** — voltage against capacity, coloured by cycle. If the
  sample **mass (mg)** is left at 0 the x-axis is capacity (mAh); set a mass and
  it becomes **specific capacity** (mAh g⁻¹).


<img width="2880" height="1704" alt="3" src="https://github.com/user-attachments/assets/a0121bfb-f922-4ff5-88c2-6bcb388e0b49" />
<img width="2880" height="1704" alt="4" src="https://github.com/user-attachments/assets/7554ff41-1427-4382-b5c6-a016ec1b78ba" />


Axis limits can be fixed with the **Axis limits** fields (blank = auto), and the
capacity data can be written to CSV. The **Export settings** panel sets figure
size / DPI / format for saving the plot.

---

## 2. Pulse verification

This section is for **checking that the ICI pulses are segmented correctly** before
they are fitted. Pick the **File**, the **Phase** (Charge / Discharge), and step through
with the **Cycle** and **Pulse** navigators (arrows, or type a number and press
**Go**). Charge is drawn in **blue**, discharge in **red**.

<img width="2880" height="1704" alt="5" src="https://github.com/user-attachments/assets/258ec5e0-d7f8-407a-9f65-b03ebe162a4f" />

Three plots update together:

- **Top (whole-cycle overview)** — the full cycle's voltage vs time (in hours),
  coloured by charge/discharge, with each pulse's **V₀** marked (the voltage just
  before each interruption) and the **currently selected pulse highlighted**.
- **Bottom-left (pulse detail)** — the selected pulse's voltage **and** current vs
  time, with its V₀ point marked.
- **Bottom-right (rest-period zoom)** — a close-up of that pulse's relaxation after
  the current switches off (voltage vs time since the interruption), with V₀ at
  t = 0. This is the raw segment the ΔV-vs-√t fit is computed on.

V₀ is the voltage immediately before the current interruption and is used to form
ΔV = E − V₀ in the Regression section.

**Cycle numbering.** How cycles are numbered depends on the file. Files **with a
cycle-number column** keep the file's own numbers exactly as given — so a file that
counts from 0 shows Cycle 0, 1, 2 … Files **without** one (three-column) are
numbered automatically from the current signal, **starting at 1**: one cycle = one
charge + one discharge half-cycle pair, detected regardless of whether cycling
begins on charge or discharge (brief current interruptions are absorbed into the
surrounding half-cycle). So the same data can start at Cycle 0 or Cycle 1 depending
on whether the file carries its own cycle column.

---

## 3. dQ/dV analysis

This section draws **incremental-capacity (dQ/dV) curves** from the ICI data. It
needs nothing from the other sections beyond the loaded files. Pick the **File**,
the **Cycles** (blank = all, `1,3,5` or `1-5`) and the **Phase** (Both / Charge /
Discharge), choose a **Method** and click **Plot dQ/dV**. Choosing a method in
the list redraws the curve straight away with that method's current settings
(Auto by default). Charge is plotted positive (blues), discharge negative
(reds), shaded by cycle; tick **Overlay all files** to compare files in one
colour each.

**Which samples are used.** Only the constant-current part of each pulse:
rest samples (I = 0), samples below 99 % of the pulse current (the
constant-voltage tail, ramps) and the first samples of each pulse whose voltage
is still recovering from the previous rest (more than 0.5 mV behind the running
maximum on charge, minimum on discharge) are removed. Both thresholds are under
**Advanced**. The voltage is used as measured; **no ohmic-drop (IR) correction**
is applied, so charge peaks sit slightly above and discharge peaks slightly
below their equilibrium positions, by about *I·R*.

**Methods.**

- **Pulse average** (default) — the charge axis is resampled evenly and the
  voltage is averaged over a window of one pulse (or 2–3 pulses), then
  differentiated over a fixed **Voltage step** (Auto = a fifth of the narrowest
  peak width, 1–5 mV). Its resolution is one pulse, and it needs the rest
  periods of an ICI protocol. If a file has no rests (plain constant-current
  cycling), use LEAN; a warning says so. LEAN is also a useful
  cross-check: both methods should give the same peaks.
- **LEAN** (Feng et al., *eTransportation* 3 (2020) 100051) — the
  voltage axis is cut into buckets of fixed width and the charge passed in each
  bucket is divided by the bucket width. Options:
  - **Bucket (mV)** — **Auto** picks, per file, the smallest bucket that keeps
    the curve smooth and then raises it until each bucket holds at least 20
    samples; or type a value. Narrow buckets resolve sharp peaks but show the
    pulse-to-pulse texture and counting noise.
  - **Filter** — None, or the paper's filters ① (3-point), ② (5-point) or
    ③ (7-point); they keep the area under the curve. The circled numbers
    follow the numbering of Table 3 in Feng et al. 2020, where the
    coefficients and purpose of each filter are given.
  - **Filter passes** — apply the filter 1–3 times; ① applied *n* times equals
    the (2*n*+1)-point binomial filter.
  See [How LEAN is adapted to ICI data](#how-lean-is-adapted-to-ici-data)
  for what differs from the paper.

#### How LEAN is adapted to ICI data

LEAN was written for one continuous constant-current curve sampled at a fixed
interval: dQ/dV at each voltage level is *I · N · dt / dV*, with *N* the number
of samples counted in the bucket. ICI data have rests, relaxations and
uneven sampling, so pyICI keeps the calculation and the filters but changes
how the data are fed to it and how the bucket is chosen:

| | Feng et al. 2020 | pyICI |
|---|---|---|
| What goes in a bucket | number of samples *N* (constant *I* and *dt*) | the charge \|*I*\|·*dt* of each sample; identical to *I·N·dt* when *I* and *dt* are constant, and still correct when the sampling interval changes |
| Data used | the whole constant-current curve | constant-current samples only: rests (I = 0), samples below 99 % of the pulse current and relaxation-recovery samples are removed first |
| Recovery samples | — | their charge is moved to the next kept sample, so the area under each curve still equals the charge passed (`compute_dqdv(...).info` reports both) |
| Bucket width | dV = K·dR (K a whole number, dR the voltage resolution) and larger than the voltage noise | **Auto**: the smallest bucket that keeps the curve smooth, raised to at least 20 samples per bucket, because in ICI data the roughness comes from the voltage pattern inside each pulse, not from instrument noise; the bucket is not rounded to a whole multiple of dR (with dR ≈ 0.02 mV and buckets of several mV, the effect is below 1 %) |
| Bucket positions | one per sampled voltage level | edges at whole multiples of the bucket width |
| Filters | Table 3, applied once | filters ①–③ of Table 3, applied 1–3 times; filter ④ (moving average) is not offered because for many curve lengths it cannot be undone, which the paper requires; the curve ends are padded with their end values |
| Ohmic drop | not corrected | not corrected |

**Info line and warnings.** Below the axis limits, an info line shows the
settings used for the curve (method, bucket or step, filter, and whether they
were chosen automatically) followed by any warnings, each starting with **!**,
for example when the file has no rests (pulse average), the curve shows fine
texture, buckets hold too few samples, or the bucket plus filter is wider than
the narrowest peak.

Axis limits, **Export settings** (figure size / DPI / format) and **Export
dQ/dV CSV** work as in the other sections; the CSV header records the method,
settings and cleaning used.

---

## 4. Regression

For the selected **File / Phase / Cycle / Pulse**, the top plot shows the per-pulse
linear fit of **ΔV vs √time** (with a secondary **Time (s)** axis on top), and the
bottom plot tracks **R²** across the pulses of the current cycle.

<img width="2880" height="1704" alt="6" src="https://github.com/user-attachments/assets/b5d6723a-a13e-479a-992a-3c9220a3a89e" />

- **Regression window.** The fit window defaults to **0.1–1.0 s**. The mode
  dropdown switches between **time** (seconds) and **index** (sample points); set
  **start** and **end**, keeping them inside the interruption period.
- **Applying a window.** **Apply → pulse / cycle / all cycles** previews the typed
  window at that scope; the **Save** button beside each **persists** it (per file),
  so it survives navigation and feeds the R & k analysis. Hand-tuned pulses keep
  their saved window; untuned pulses use the default. **Restore defaults** clears
  them.
- **Automatic fit window (Auto).** The **Fit window** switch toggles between
  **Manual** (above) and **Auto**. Selecting **Auto** immediately estimates the
  optimal ΔV-vs-√t window for **every pulse of every cycle** (both phases) at once:
  for each pulse it keeps the lowest-error window that still passes a **linearity**
  check (adjusted R²) and an **edge-curvature** check — which rejects windows that
  reach past the straight-line √t region — and it **flags** any pulse it cannot fit
  cleanly (e.g. `low_confidence`, `edge_curvature`). Flagged pulses are listed in
  the status bar and marked on the pulse so they can be reviewed. The suggested
  windows show for review; **Save auto windows** persists them per file (like a
  manual Save) and **Restore defaults** discards them. The **⚙ Auto fit options**
  panel exposes the thresholds — *skip first* (IR-drop points to ignore),
  *min points*, *min adj R²* (linearity), and *edge points* (how many points at
  each end the curvature check averages) — with a **Re-run auto fit** button to
  apply changes.

  > The automatic window detection is inspired by the **"Estimate optimal window"**
  > feature of **[ICI Studio](https://github.com/mjlacey/ici_studio)** (Matthew J.
  > Lacey). pyICI adapts its idea of scoring candidate ΔV-vs-√t windows by fit
  > linearity (adjusted R²) and edge-curvature diagnostics, but estimates a window
  > **per pulse** rather than applying a single global window across the file.
- **R** and **k** for the current pulse are shown on the fit plot.
- **Overall check (R² all cycles)** toggles the bottom plot to show R² of every
  pulse across every cycle — charge in blues, discharge in reds, darkening by cycle.
  The **R² plot axis limits** (X / R²) allow zooming in on fit quality.

<img width="2880" height="1704" alt="7" src="https://github.com/user-attachments/assets/ded3a77a-21c7-4d62-9d87-0a9cf07b75fb" />

---

## 5. R & k analysis

Using the per-pulse windows carried over from Regression, this section computes the
internal resistance **R** and the diffusion resistance coefficient **k**:

```
R = -intercept / I
k = -slope / I
```

with *I* the current just before each interruption (in amps). Pick the **File**,
**Phase**, and the **Cycles** to include, choose the **X-axis** (Voltage, Capacity,
or Specific capacity), and click **Plot R & k**. R and k are shown on two stacked
plots with 1σ error bars, coloured by cycle (legend for ≤ 10 cycles, colorbar above).

<img width="2880" height="1704" alt="8" src="https://github.com/user-attachments/assets/2909b8a0-72ad-418a-9b8c-6a9ada812814" />

- **Overlay all files** compares several files on the same axes (one colour per file).

<img width="2880" height="1704" alt="9" src="https://github.com/user-attachments/assets/60856623-6ebf-4a7d-a865-13eee0dca7d6" />

- **Axis limits** (X, R, k) fix the ranges; **Auto** clears them.
- **Export.** The **Export settings** panel saves the figure (size / DPI / format),
  and the **Plots** dropdown chooses **Both**, **R only**, or **k only**. The
  **Export … CSV** button writes *V*, *R*, *R_errors*, *k*, *k_errors* and *R²* per
  pulse — charge and discharge in separate files (and one row per file when
  overlaid). See the exported results for the 10-cycle example in the
  [data](/data) folder.



