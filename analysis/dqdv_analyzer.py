#!/usr/bin/env python3
"""
ICI Battery Analysis - dQ/dV (incremental capacity) analyzer.

Differential capacity curves from ICI cycling data, by one of two methods
(``compute_dqdv`` uses the pulse average unless told otherwise):

* **LEAN** (Level Evaluation ANalysis, Feng et al., eTransportation 3 (2020)
  100051), adapted to ICI data: every kept sample adds the charge passed since
  the previous sample to the voltage bucket it falls in, and each bucket's total
  is divided by the bucket width. Weighting by charge (rather than counting
  samples) makes the result independent of the sampling interval, so the dense
  sampling of rests and pulse starts does not bias it. An optional symmetric
  filter (Feng et al., Table 3) is then applied across buckets.
* **Pulse average**: the kept samples are put on an even charge grid, the
  voltage is averaged over exactly one pulse of charge (which cancels the
  pattern that repeats inside every pulse), and dQ/dV is taken over fixed
  voltage steps of the averaged curve. Its resolution is one pulse.

Both methods use the same preparation of each half-cycle (charge or discharge
of one cycle), on the measured voltage (no ohmic-drop correction):

1. rests (I = 0) are removed - no charge passes during them;
2. samples below ``cc_fraction`` of the median pulse current are removed (the
   current ramp at pulse starts, CV holds, low-current tails);
3. *recovery* samples are removed: after each rest the voltage takes a few
   samples to return to where it was; those lying more than ``recovery_tol``
   behind the running extreme (max on charge, min on discharge) are dropped.
   For LEAN their charge is carried to the next kept sample, so the area under
   the curve still equals the constant-current capacity.

The functions here are pure (no GUI); the dQ/dV section of the GUI and the
public ``pyici.compute_dqdv`` call them.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from analysis.phase_classifier import classify_charge_discharge

# =============================================================================
# CONFIGURATION
# =============================================================================

METHOD_LEAN = "lean"
METHOD_PULSE = "pulse_average"
METHODS = (METHOD_LEAN, METHOD_PULSE)

CC_CURRENT_FRACTION = 0.99      # keep samples with |I| >= this x median pulse current
RECOVERY_TOL_MV = 0.5           # recovery samples: > this behind the running extreme

# Reversible smoothing filters of Feng et al. (2020), Table 3 (sum to 1).
FILTERS = {
    "none": None,
    "1": (0.25, 0.5, 0.25),
    "2": (0.0668, 0.2417, 0.3830, 0.2417, 0.0668),
    "3": (0.1059, 0.121, 0.1745, 0.1972, 0.1745, 0.121, 0.1059),
}
DEFAULT_FILTER = "1"

# Candidate bucket widths (mV) for the automatic choice.
AUTO_BUCKETS_MV = (1, 1.5, 2, 2.5, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20)
AUTO_ROUGHNESS_MARGIN = 1.25    # smallest bucket within 25 % of the smoothest
AUTO_MAX_HALF_CYCLES = 12       # half-cycles sampled for the automatic choice
MIN_SAMPLES_PER_BUCKET = 20     # below this a bucket is noisy
PEAK_WIDTH_FRACTION = 0.2       # smoothing should stay below 1/5 of a peak's FWHM
PULSE_STEP_MV_RANGE = (1.0, 5.0)


# =============================================================================
# DATA STRUCTURES
# =============================================================================

@dataclass
class HalfCycle:
    """One prepared half-cycle (charge or discharge of one cycle)."""
    cycle: int
    phase: str                 # 'charge' | 'discharge'
    sign: int                  # +1 charge, -1 discharge
    V: np.ndarray              # kept voltages (V), in time order
    w: np.ndarray              # charge per kept sample (mAh), recovery charge carried
    Q: np.ndarray              # instrument charge at each kept sample (mAh)
    q_sample: float            # median charge per constant-current sample (mAh)
    q_pulse: float             # median charge per pulse (mAh); nan if no rests
    i_pulse: float             # median pulse current magnitude (mA)
    t_pulse: float             # median pulse duration (s); nan if no rests
    dt_sample: float           # median sampling interval during pulses (s)
    n_rests: int
    stats: dict = field(default_factory=dict)


@dataclass
class DqdvResult:
    """Output of :func:`compute_dqdv`.

    ``data`` has columns ``cycle``, ``phase``, ``voltage`` (V) and ``dqdv``
    (mAh V⁻¹, or mAh g⁻¹ V⁻¹ when a mass was given); charge is positive and
    discharge negative. ``settings`` records exactly what was used (method,
    bucket/step, filter, ...), ``info`` holds one diagnostics dict per
    half-cycle and ``warnings`` short human-readable messages.
    """
    data: pd.DataFrame
    settings: dict
    info: list
    warnings: list
    units: str


# =============================================================================
# PREPARATION
# =============================================================================

def split_half_cycles(df_raw, cycles=None, phases=("charge", "discharge")):
    """Split standardized data (``cycle``, ``t/s``, ``E/V``, ``I/mA``) into
    half-cycles. Returns a list of ``(cycle, phase, frame)`` where ``frame`` has
    columns ``t``, ``E``, ``I`` and ``dt`` (time since the previous sample of
    the file, so the first sample of a phase is not given a gap)."""
    if cycles is None:
        cycles = sorted(pd.unique(df_raw["cycle"]))
    out = []
    for cyc in cycles:
        g = df_raw[df_raw["cycle"] == cyc]
        if len(g) < 3:
            continue
        t = g["t/s"].to_numpy(dtype=float)
        dt = np.r_[0.0, np.diff(t)]
        labels = classify_charge_discharge(g)
        for phase in phases:
            m = labels == phase
            if not m.any():
                continue
            frame = pd.DataFrame({
                "t": t[m],
                "E": g["E/V"].to_numpy(dtype=float)[m],
                "I": g["I/mA"].to_numpy(dtype=float)[m],
                "dt": dt[m],
            })
            if np.count_nonzero(frame["I"].to_numpy()) < 10:
                continue
            out.append((cyc, phase, frame))
    return out


def _runs(mask):
    """Start/end (exclusive) indices of the True runs of a boolean array."""
    d = np.diff(np.r_[0, mask.astype(np.int8), 0])
    return np.flatnonzero(d == 1), np.flatnonzero(d == -1)


def prepare_half_cycle(frame, cycle, phase, cc_fraction=CC_CURRENT_FRACTION,
                       recovery_tol_mV=RECOVERY_TOL_MV):
    """Clean one half-cycle and compute the charge carried by each kept sample.

    Returns a :class:`HalfCycle`, or ``None`` when nothing usable remains.
    """
    I = frame["I"].to_numpy(dtype=float)
    V = frame["E"].to_numpy(dtype=float)
    t = frame["t"].to_numpy(dtype=float)
    dt = frame["dt"].to_numpy(dtype=float)
    dq = np.abs(I) * dt / 3600.0                      # mAh passed up to each sample
    on = I != 0
    if np.count_nonzero(on) < 10:
        return None
    sign = 1 if np.median(I[on]) > 0 else -1
    i_pulse = float(np.median(np.abs(I[on])))
    cc = on & (np.abs(I) >= cc_fraction * i_pulse)
    idx = np.flatnonzero(cc)
    if len(idx) < 10:
        return None

    tol = recovery_tol_mV / 1000.0
    v = V[idx]
    front = np.maximum.accumulate(v) if sign > 0 else np.minimum.accumulate(v)
    recovery = (front - v > tol) if sign > 0 else (v - front > tol)

    # Charge per kept sample; a recovery sample's charge goes to the next kept one.
    w = np.zeros(len(idx))
    carry = 0.0
    dq_cc = dq[idx]
    for j in range(len(idx)):
        if recovery[j]:
            carry += dq_cc[j]
        else:
            w[j] = dq_cc[j] + carry
            carry = 0.0
    keep = ~recovery
    if carry > 0 and keep.any():                      # recovery samples at the very end
        w[np.flatnonzero(keep)[-1]] += carry

    q_instr = np.cumsum(dq)                           # instrument charge (mAh)

    # Pulse metrics from the runs of non-zero current.
    starts, ends = _runs(on)
    n_rests = max(len(starts) - 1, 0)
    if len(starts) >= 2:
        q_pulse = float(np.median([dq[a:b].sum() for a, b in zip(starts, ends)]))
        t_pulse = float(np.median(t[ends - 1] - t[starts]))
    else:
        q_pulse, t_pulse = float("nan"), float("nan")
    dts = dt[idx][dt[idx] > 0]
    dt_sample = float(np.median(dts)) if len(dts) else float("nan")

    stats = {
        "samples": int(len(frame)),
        "rests": int(np.count_nonzero(~on)),
        "low_current": int(np.count_nonzero(on & ~cc)),
        "recovery": int(np.count_nonzero(recovery)),
        "kept": int(np.count_nonzero(keep)),
        "charge_cc_mAh": float(dq_cc.sum()),
        "charge_curve_mAh": float(w[keep].sum()),
    }
    return HalfCycle(
        cycle=int(cycle), phase=phase, sign=sign,
        V=V[idx][keep], w=w[keep], Q=q_instr[idx][keep],
        q_sample=float(np.median(dq_cc)) if len(dq_cc) else float("nan"),
        q_pulse=q_pulse, i_pulse=i_pulse, t_pulse=t_pulse, dt_sample=dt_sample,
        n_rests=n_rests, stats=stats)


# =============================================================================
# FILTERS
# =============================================================================

def apply_filter(y, name=DEFAULT_FILTER, passes=1):
    """Apply one of :data:`FILTERS` ``passes`` times along ``y`` (edge values
    repeated, so the ends do not sag). Applying filter '1' n times equals the
    (2n+1)-point binomial filter."""
    kernel = FILTERS.get(str(name))
    y = np.asarray(y, dtype=float)
    if kernel is None or len(y) == 0:
        return y
    a = np.asarray(kernel, dtype=float)
    p = len(a) // 2
    for _ in range(max(int(passes), 1)):
        y = np.convolve(np.pad(y, p, mode="edge"), a, mode="valid")
    return y


def filter_span_buckets(name=DEFAULT_FILTER, passes=1):
    """Number of buckets a filter reaches (1 for no filter)."""
    kernel = FILTERS.get(str(name))
    if kernel is None:
        return 1
    return 1 + max(int(passes), 1) * (len(kernel) - 1)


def describe_filter(name=DEFAULT_FILTER, passes=1):
    if FILTERS.get(str(name)) is None:
        return "none"
    label = {"1": "①", "2": "②", "3": "③"}[str(name)]
    return label if int(passes) <= 1 else f"{label} ×{int(passes)}"


# =============================================================================
# THE TWO METHODS
# =============================================================================

def lean_dqdv(V, w, bucket_V, sign=1, filter_name=DEFAULT_FILTER, passes=1):
    """Charge-weighted LEAN: sum ``w`` (mAh) in voltage buckets of width
    ``bucket_V`` and divide by the width. Bucket edges are multiples of
    ``bucket_V`` so curves of different cycles share the same grid. Returns
    ``(bucket centres, dQ/dV)`` in V and mAh V⁻¹ (sign applied)."""
    V = np.asarray(V, dtype=float)
    w = np.asarray(w, dtype=float)
    if len(V) == 0 or bucket_V <= 0:
        return np.array([]), np.array([])
    k0 = int(np.floor(V.min() / bucket_V))
    k1 = int(np.floor(V.max() / bucket_V)) + 1
    edges = np.arange(k0, k1 + 1) * bucket_V
    h, _ = np.histogram(V, edges, weights=w)
    y = apply_filter(h / bucket_V, filter_name, passes)
    return 0.5 * (edges[1:] + edges[:-1]), sign * y


def pulse_average_dqdv(Q, V, q_pulse, step_V, sign=1, n_pulses=1, grid_points=200):
    """Pulse average: V(Q) on an even charge grid (``grid_points`` per pulse),
    a moving average over ``n_pulses`` pulses of charge, then dQ/dV between
    points spaced ``step_V`` apart in voltage. Only samples that advance the
    voltage are used. Returns ``(mid voltages, dQ/dV)`` (sign applied)."""
    Q = np.asarray(Q, dtype=float)
    V = np.asarray(V, dtype=float)
    if len(Q) < 3 or not np.isfinite(q_pulse) or q_pulse <= 0 or step_V <= 0:
        return np.array([]), np.array([])
    # keep samples that strictly advance the voltage (charge: up, discharge: down)
    keep = [0]
    last = V[0]
    for j in range(1, len(V)):
        if sign * (V[j] - last) > 0:
            keep.append(j)
            last = V[j]
    keep = np.asarray(keep)
    Qk, Vk = Q[keep], V[keep]
    window_q = q_pulse * max(int(n_pulses), 1)
    dq = q_pulse / grid_points
    if Qk[-1] - Qk[0] <= window_q + dq:
        return np.array([]), np.array([])
    q = np.arange(Qk[0], Qk[-1], dq)
    v = np.interp(q, Qk, Vk)
    n = max(int(round(window_q / dq)), 1)
    vs = np.convolve(v, np.ones(n) / n, mode="valid")
    qs = q[n // 2: n // 2 + len(vs)]
    sel = [0]
    last = vs[0]
    for i in range(1, len(vs)):
        if sign * (vs[i] - last) >= step_V:
            sel.append(i)
            last = vs[i]
    sel = np.asarray(sel)
    if len(sel) < 2:
        return np.array([]), np.array([])
    x = 0.5 * (vs[sel][1:] + vs[sel][:-1])
    y = np.diff(qs[sel]) / np.abs(np.diff(vs[sel]))
    return x, sign * y


# =============================================================================
# AUTOMATIC SETTINGS AND DIAGNOSTICS
# =============================================================================

def voltage_resolution(V):
    """Smallest step between recorded voltages (V) - the instrument resolution
    when the data are quantized, a tiny number otherwise."""
    d = np.abs(np.diff(np.asarray(V, dtype=float)))
    d = d[d > 1e-9]
    return float(d.min()) if len(d) else 0.0


def _roughness(y):
    """Relative high-frequency texture of a curve: RMS of |y| minus a 7-point
    binomial smoothing of itself, over the region above 25 % of the maximum,
    divided by the median signal there."""
    ya = np.abs(np.asarray(y, dtype=float))
    if len(ya) < 9:
        return np.inf
    ref = apply_filter(ya, "1", passes=3)
    m = ref > 0.25 * ref.max()
    if np.count_nonzero(m) < 5:
        return np.inf
    return float(np.sqrt(np.mean((ya[m] - ref[m]) ** 2)) / np.median(ref[m]))


def find_peaks_with_width(x, y, min_prominence_frac=0.25):
    """Peaks of |y| with prominence >= ``min_prominence_frac`` x max|y|, each as
    ``(position V, height, FWHM V)``; FWHM measured at half prominence."""
    x = np.asarray(x, dtype=float)
    ya = np.abs(np.asarray(y, dtype=float))
    n = len(ya)
    if n < 5:
        return []
    o = np.argsort(x)
    x, ya = x[o], ya[o]
    min_prom = min_prominence_frac * ya.max()
    peaks = []
    for i in range(1, n - 1):
        if not (ya[i] > ya[i - 1] and ya[i] >= ya[i + 1]):
            continue
        # walk left/right until a higher point; the minima on the way are the bases
        j = i
        lmin = ya[i]
        while j > 0 and ya[j - 1] <= ya[i]:
            j -= 1
            lmin = min(lmin, ya[j])
        k = i
        rmin = ya[i]
        while k < n - 1 and ya[k + 1] <= ya[i]:
            k += 1
            rmin = min(rmin, ya[k])
        prom = ya[i] - max(lmin, rmin)
        if prom < min_prom:
            continue
        half = ya[i] - prom / 2
        a = i
        while a > 0 and ya[a] > half:
            a -= 1
        b = i
        while b < n - 1 and ya[b] > half:
            b += 1
        xl = np.interp(half, [ya[a], ya[a + 1]], [x[a], x[a + 1]]) if ya[a + 1] != ya[a] else x[a]
        xr = np.interp(half, [ya[b], ya[b - 1]], [x[b], x[b - 1]]) if ya[b - 1] != ya[b] else x[b]
        peaks.append((float(x[i]), float(ya[i]), float(abs(xr - xl))))
    return peaks


def _sample_half_cycles(halves, n_max=AUTO_MAX_HALF_CYCLES):
    if len(halves) <= n_max:
        return halves
    pick = np.unique(np.linspace(0, len(halves) - 1, n_max).round().astype(int))
    return [halves[i] for i in pick]


def recommend_bucket_mV(halves, filter_name=DEFAULT_FILTER, passes=1):
    """Automatic LEAN bucket (mV): for each half-cycle, the smallest candidate
    width whose curve is within 25 % of the smoothest one (roughness measured
    after the chosen filter), never below the voltage resolution; the median
    over the (sampled) half-cycles is returned."""
    picks = []
    for h in _sample_half_cycles(halves):
        res_mV = voltage_resolution(h.V) * 1000.0
        cands = [c for c in AUTO_BUCKETS_MV if c >= res_mV]
        if not cands:
            continue
        rough = []
        for c in cands:
            _, y = lean_dqdv(h.V, h.w, c / 1000.0, h.sign, filter_name, passes)
            rough.append(_roughness(y))
        rough = np.asarray(rough)
        if not np.isfinite(rough).any():
            continue
        best = np.nanmin(rough[np.isfinite(rough)])
        ok = np.flatnonzero(rough <= AUTO_ROUGHNESS_MARGIN * best)
        pick = cands[int(ok[0])]
        # never fewer than MIN_SAMPLES_PER_BUCKET samples in a typical bucket
        _, y = lean_dqdv(h.V, h.w, pick / 1000.0, h.sign, filter_name, passes)
        ya = np.abs(y)
        sig = ya[ya > 0.25 * ya.max()] if len(ya) else ya
        if len(sig) and h.q_sample > 0:
            need_mV = MIN_SAMPLES_PER_BUCKET * h.q_sample / float(np.median(sig)) * 1000.0
            if need_mV > pick:
                bigger = [c for c in cands if c >= need_mV]
                pick = bigger[0] if bigger else cands[-1]
        picks.append(pick)
    if not picks:
        return 5.0
    med = float(np.median(picks))
    return float(min(AUTO_BUCKETS_MV, key=lambda c: (abs(c - med), c)))


def recommend_step_mV(halves, bucket_mV):
    """Automatic pulse-average voltage step (mV): about half the narrowest
    peak's FWHM/5 limit, within 1-5 mV."""
    lo, hi = PULSE_STEP_MV_RANGE
    widths = []
    for h in _sample_half_cycles(halves, 6):
        x, y = lean_dqdv(h.V, h.w, bucket_mV / 1000.0, h.sign, DEFAULT_FILTER, 1)
        widths += [p[2] for p in find_peaks_with_width(x, y)]
    if not widths:
        return 3.0
    limit = PEAK_WIDTH_FRACTION * min(widths) * 1000.0
    return float(np.clip(round(limit * 2) / 2, lo, hi))


def _diagnose(h, x, y, method, bucket_V, step_V, filter_name, passes, ref_bucket_V):
    """Diagnostics for one curve: peaks, limits and warnings. Peak widths for
    the limits come from a smooth reference curve (LEAN at the automatic bucket
    with filter ①), so a noisy setting does not report noise as narrow peaks."""
    info = {
        "cycle": h.cycle, "phase": h.phase,
        "pulse_current_mA": h.i_pulse,
        "pulse_duration_s": h.t_pulse,
        "pulse_charge_mAh": h.q_pulse,
        "sampling_s": h.dt_sample,
        "charge_per_sample_mAh": h.q_sample,
        "voltage_resolution_mV": voltage_resolution(h.V) * 1000.0,
        "rests": h.n_rests,
        **h.stats,
    }
    warnings = []
    tag = f"cycle {h.cycle} {h.phase}"
    ya = np.abs(y)
    if len(ya) == 0:
        warnings.append((tag, "no curve (too few usable samples or pulses)"))
        info["peaks"] = []
        return info, warnings

    peaks = find_peaks_with_width(x, y)
    info["peaks"] = peaks
    xr, yr = lean_dqdv(h.V, h.w, ref_bucket_V, h.sign, DEFAULT_FILTER, 1)
    ref_peaks = find_peaks_with_width(xr, yr)
    signal = ya[ya > 0.25 * ya.max()]
    typical = float(np.median(signal)) if len(signal) else float("nan")
    info["typical_dqdv_mAh_V"] = typical
    if np.isfinite(h.q_pulse) and typical > 0:
        info["voltage_per_pulse_mV"] = h.q_pulse / typical * 1000.0
    if ref_peaks:
        info["narrowest_peak_fwhm_mV"] = min(p[2] for p in ref_peaks) * 1000.0
        info["peak_limit_mV"] = PEAK_WIDTH_FRACTION * info["narrowest_peak_fwhm_mV"]

    if method == METHOD_LEAN:
        r_now, r_ref = _roughness(y), _roughness(yr)
        info["roughness"] = r_now
        if np.isfinite(r_now) and np.isfinite(r_ref) and r_now > 1.5 * r_ref and r_now > 0.03:
            warnings.append((tag,
                "the curve shows fine texture (counting noise or the pattern inside each "
                "pulse) - a wider bucket or a filter smooths it"))
        if h.q_sample > 0 and typical > 0:
            info["samples_per_bucket"] = typical * bucket_V / h.q_sample
        # smoothing span vs the narrowest peak
        span_mV = bucket_V * 1000.0 * max(filter_span_buckets(filter_name, passes) / 3.0, 1.0)
        if "peak_limit_mV" in info and span_mV > info["peak_limit_mV"] * 1.5:
            warnings.append((tag,
                "bucket + filter is wide for the narrowest peak - sharp peaks may be "
                "flattened; try a smaller bucket, a lighter filter or Pulse average"))
        # low-count region
        if h.q_sample > 0:
            # samples per bucket, credited for the averaging the filter does
            counts = ya * bucket_V / h.q_sample * max(filter_span_buckets(filter_name, passes) / 2.0, 1.0)
            inside = ya > 0.25 * ya.max()            # where the signal matters
            low = inside & (counts < MIN_SAMPLES_PER_BUCKET)
            if np.count_nonzero(inside) and np.count_nonzero(low) / np.count_nonzero(inside) > 0.25:
                warnings.append((tag,
                    f"fewer than {MIN_SAMPLES_PER_BUCKET} samples per bucket in much of the "
                    f"curve - noisy; a wider bucket or Pulse average helps"))
    else:
        if "peak_limit_mV" in info and step_V * 1000.0 > info["peak_limit_mV"] * 1.5:
            warnings.append((tag, "voltage step is wide for the narrowest peak - "
                                  "sharp peaks may be flattened"))
        if "voltage_per_pulse_mV" in info and "narrowest_peak_fwhm_mV" in info \
                and info["voltage_per_pulse_mV"] > info["narrowest_peak_fwhm_mV"]:
            warnings.append((tag, "one pulse spans more voltage than the narrowest peak - "
                                  "the pulse average cannot resolve it; LEAN may do better"))
    return info, warnings


# =============================================================================
# PUBLIC ENTRY POINT
# =============================================================================

def compute_dqdv(df_raw, cycles=None, method=METHOD_PULSE, bucket_mV=None,
                 filter_name=DEFAULT_FILTER, passes=1, step_mV=None, n_pulses=1,
                 mass_mg=0.0, phases=("charge", "discharge"),
                 cc_fraction=CC_CURRENT_FRACTION, recovery_tol_mV=RECOVERY_TOL_MV):
    """dQ/dV curves for the selected cycles of one file.

    Parameters
    ----------
    df_raw : pandas.DataFrame
        Standardized data with columns ``cycle``, ``t/s``, ``E/V``, ``I/mA``
        (as returned by :func:`analysis.data_loader.run_data_analysis`).
    cycles : list of int, optional
        Cycles to analyze (default: all).
    method : {'pulse_average', 'lean'}
        Default ``'pulse_average'``; files without rests need ``'lean'``.
    bucket_mV : float or None
        LEAN bucket width; ``None`` chooses it automatically.
    filter_name : {'none', '1', '2', '3'}
        LEAN smoothing filter (Feng et al. 2020, Table 3); ``passes`` applies it
        repeatedly ('1' twice = 5-point binomial).
    step_mV : float or None
        Pulse-average voltage step; ``None`` chooses it automatically.
    n_pulses : int
        Pulse-average window, in pulses (default 1).
    mass_mg : float
        Active mass; > 0 gives mAh g⁻¹ V⁻¹.
    phases : tuple
        Which half-cycles to include.
    cc_fraction, recovery_tol_mV : float
        Cleaning thresholds (see the module docstring).

    Returns
    -------
    DqdvResult
    """
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    if str(filter_name) not in FILTERS:
        raise ValueError(f"filter_name must be one of {tuple(FILTERS)}")

    halves = []
    for cyc, phase, frame in split_half_cycles(df_raw, cycles, phases):
        h = prepare_half_cycle(frame, cyc, phase, cc_fraction, recovery_tol_mV)
        if h is not None:
            halves.append(h)

    ref_bucket = recommend_bucket_mV(halves, DEFAULT_FILTER, 1) if halves else 5.0
    auto_bucket = bucket_mV is None
    if method == METHOD_LEAN and auto_bucket:
        bucket_mV = (recommend_bucket_mV(halves, filter_name, passes)
                     if (halves and (str(filter_name), int(passes)) != (DEFAULT_FILTER, 1))
                     else ref_bucket)
    auto_step = step_mV is None
    if method == METHOD_PULSE and auto_step:
        step_mV = recommend_step_mV(halves, ref_bucket) if halves else 3.0

    mass_g = float(mass_mg or 0.0) / 1000.0
    scale = 1.0 / mass_g if mass_g > 0 else 1.0
    units = "mAh g⁻¹ V⁻¹" if mass_g > 0 else "mAh V⁻¹"

    frames, info, warnings = [], [], []
    for h in halves:
        if method == METHOD_LEAN:
            x, y = lean_dqdv(h.V, h.w, bucket_mV / 1000.0, h.sign, filter_name, passes)
            bucket_V, step_V = bucket_mV / 1000.0, None
        else:
            x, y = pulse_average_dqdv(h.Q, h.V, h.q_pulse, step_mV / 1000.0, h.sign, n_pulses)
            bucket_V, step_V = None, step_mV / 1000.0
            if not np.isfinite(h.q_pulse):
                warnings.append((f"cycle {h.cycle} {h.phase}",
                                 "no rests found - Pulse average needs pulses; use LEAN"))
        d, w_ = _diagnose(h, x, y, method, bucket_V, step_V, filter_name, passes,
                          ref_bucket / 1000.0)
        info.append(d)
        warnings.extend(w_)
        if len(x):
            frames.append(pd.DataFrame({"cycle": h.cycle, "phase": h.phase,
                                        "voltage": x, "dqdv": y * scale}))

    warnings = _group_warnings(warnings)
    data = (pd.concat(frames, ignore_index=True) if frames
            else pd.DataFrame(columns=["cycle", "phase", "voltage", "dqdv"]))
    settings = {
        "method": method,
        "bucket_mV": bucket_mV if method == METHOD_LEAN else None,
        "bucket_auto": auto_bucket if method == METHOD_LEAN else None,
        "filter": describe_filter(filter_name, passes) if method == METHOD_LEAN else None,
        "step_mV": step_mV if method == METHOD_PULSE else None,
        "step_auto": auto_step if method == METHOD_PULSE else None,
        "window_pulses": int(n_pulses) if method == METHOD_PULSE else None,
        "cc_fraction": cc_fraction,
        "recovery_tol_mV": recovery_tol_mV,
        "ohmic_correction": False,
        "mass_mg": float(mass_mg or 0.0),
    }
    return DqdvResult(data=data, settings=settings, info=info, warnings=warnings, units=units)


def _group_warnings(items):
    """Merge (half-cycle tag, message) pairs into one line per message."""
    grouped = {}
    for tag, msg in items:
        grouped.setdefault(msg, []).append(tag)
    out = []
    for msg, tags in grouped.items():
        where = ", ".join(tags) if len(tags) <= 3 else f"{len(tags)} half-cycles"
        out.append(f"{msg[0].upper()}{msg[1:]} ({where})")
    return out


def settings_summary(settings):
    """One-line description of the settings, for status lines and CSV headers."""
    if settings["method"] == METHOD_LEAN:
        b = f"bucket {settings['bucket_mV']:g} mV" + (" (auto)" if settings["bucket_auto"] else "")
        return f"LEAN · {b} · filter {settings['filter']} · raw voltage"
    s = f"step {settings['step_mV']:g} mV" + (" (auto)" if settings["step_auto"] else "")
    return f"Pulse average · {settings['window_pulses']}-pulse window · {s} · raw voltage"
