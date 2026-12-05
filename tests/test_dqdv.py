"""Tests for analysis.dqdv_analyzer (dQ/dV by LEAN and pulse average)."""
import os

import numpy as np
import pandas as pd
import pytest

import analysis.dqdv_analyzer as dq
from analysis.data_loader import run_data_analysis

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


# ---------------------------------------------------------------------------
# A synthetic ICI cycle with a known dQ/dV peak
# ---------------------------------------------------------------------------
CAP = 50.0          # mAh
I_MA = 10.0         # mA  (C/5)
R_OHM = 5.0         # ohmic drop = I*R = 50 mV
X_PEAK = 0.5        # state of charge of the transition
V_PEAK = 3.75       # equilibrium voltage of the transition (V)


def _ocv(x):
    """Equilibrium curve with a plateau-like transition at x = 0.5 (V = 3.75):
    the slope drops from 0.5 to 0.1 V per unit charge there, so dQ/dV peaks."""
    return 3.5 + 0.5 * x - 0.012 * np.tanh((x - X_PEAK) / 0.03)


def _synthetic_ici(t_pulse=600.0, t_rest=10.0, dt=5.0, dt_rest=0.5, k=0.2e-3):
    """One charge + one discharge of ICI: pulses of ``t_pulse`` s with rests of
    ``t_rest`` s. Pulse voltage = OCV ± I·R ± k·√t (overpotential rebuilt in
    every pulse); during a rest the overpotential relaxes exponentially."""
    rows = []
    t = 0.0
    for sign in (+1, -1):
        q = 0.0 if sign > 0 else CAP           # mAh in the cell
        while True:
            # pulse
            tp = 0.0
            while tp < t_pulse:
                tp += dt
                t += dt
                q += sign * I_MA * dt / 3600
                x = np.clip(q / CAP, 0, 1)
                v = _ocv(x) + sign * (I_MA * 1e-3 * R_OHM + k * np.sqrt(tp))
                rows.append((t, v, sign * I_MA))
                if (sign > 0 and q >= CAP) or (sign < 0 and q <= 0):
                    break
            done = (sign > 0 and q >= CAP) or (sign < 0 and q <= 0)
            eta = sign * k * np.sqrt(tp)
            # rest
            tr = 0.0
            while tr < t_rest:
                tr += dt_rest
                t += dt_rest
                rows.append((t, _ocv(np.clip(q / CAP, 0, 1)) + eta * np.exp(-tr / 3.0), 0.0))
            if done:
                break
    df = pd.DataFrame(rows, columns=["t/s", "E/V", "I/mA"])
    df.insert(0, "cycle", 1)
    return df


@pytest.fixture(scope="module")
def synthetic():
    return _synthetic_ici()


def _main_peak(res, phase):
    part = res.data[res.data["phase"] == phase]
    i = int(np.argmax(np.abs(part["dqdv"].to_numpy())))
    return float(part["voltage"].iloc[i])


@pytest.mark.parametrize("method", [dq.METHOD_LEAN, dq.METHOD_PULSE])
def test_peak_position(synthetic, method):
    res = dq.compute_dqdv(synthetic, method=method)
    # Measured (raw) voltage: the peak sits at the transition shifted by I·R and
    # by part of the small sqrt(t) overpotential (<= 5 mV here).
    shift = I_MA * 1e-3 * R_OHM
    assert _main_peak(res, "charge") == pytest.approx(V_PEAK + shift, abs=0.012)
    assert _main_peak(res, "discharge") == pytest.approx(V_PEAK - shift, abs=0.012)


def test_lean_area_equals_capacity(synthetic):
    res = dq.compute_dqdv(synthetic, method=dq.METHOD_LEAN, bucket_mV=4)
    for phase in ("charge", "discharge"):
        y = res.data.loc[res.data["phase"] == phase, "dqdv"].to_numpy()
        area = np.abs(y).sum() * 0.004
        info = next(d for d in res.info if d["phase"] == phase)
        # area of the curve = constant-current charge (recovery charge carried over)
        assert area == pytest.approx(info["charge_cc_mAh"], rel=1e-6)
        assert info["charge_curve_mAh"] == pytest.approx(info["charge_cc_mAh"], rel=1e-9)
        assert info["charge_cc_mAh"] == pytest.approx(CAP, rel=0.02)


def test_signs_and_units(synthetic):
    res = dq.compute_dqdv(synthetic, method=dq.METHOD_LEAN, mass_mg=500)
    assert res.units == "mAh g⁻¹ V⁻¹"
    assert (res.data.loc[res.data["phase"] == "charge", "dqdv"] >= 0).all()
    assert (res.data.loc[res.data["phase"] == "discharge", "dqdv"] <= 0).all()
    plain = dq.compute_dqdv(synthetic, method=dq.METHOD_LEAN, bucket_mV=res.settings["bucket_mV"])
    assert res.data["dqdv"].to_numpy() == pytest.approx(plain.data["dqdv"].to_numpy() * 2.0)


def test_rests_and_recovery_are_removed(synthetic):
    res = dq.compute_dqdv(synthetic, method=dq.METHOD_LEAN)
    info = next(d for d in res.info if d["phase"] == "charge")
    assert info["rests"] > 0
    assert info["recovery"] > 0            # the rebuilt overpotential after each rest
    assert info["kept"] + info["recovery"] + info["low_current"] <= info["samples"] - info["rests"]


def test_lean_charge_weighting_equals_counting():
    # Constant current and sampling interval: charge weighting == sample counts.
    rng = np.random.default_rng(0)
    V = np.sort(rng.uniform(3.0, 4.0, 5000))
    q = 0.01
    x, y = dq.lean_dqdv(V, np.full(len(V), q), 0.01, sign=1, filter_name="none")
    counts, _ = np.histogram(V, np.arange(300, 401) * 0.01)
    assert y == pytest.approx(counts * q / 0.01)


def test_filters_keep_area_and_symmetry():
    y = np.zeros(41)
    y[20] = 1.0
    for name in ("1", "2", "3"):
        for passes in (1, 2):
            f = dq.apply_filter(y, name, passes)
            assert f.sum() == pytest.approx(1.0, abs=1e-3)
            assert f[::-1] == pytest.approx(f)
    # filter 1 applied twice is the 5-point binomial filter
    f2 = dq.apply_filter(y, "1", 2)
    assert f2[18:23] == pytest.approx(np.array([1, 4, 6, 4, 1]) / 16)
    assert dq.apply_filter(y, "none") is not None
    assert dq.filter_span_buckets("1", 2) == 5


def test_pulse_average_needs_rests():
    # Continuous constant current, no rests: LEAN works, pulse average does not.
    t = np.arange(1, 3601) * 5.0
    x = t / t[-1]
    df = pd.DataFrame({"cycle": 1, "t/s": t, "E/V": _ocv(x), "I/mA": I_MA})
    lean = dq.compute_dqdv(df, method=dq.METHOD_LEAN)
    assert not lean.data.empty
    pa = dq.compute_dqdv(df, method=dq.METHOD_PULSE)
    assert pa.data.empty
    assert any("rests" in w for w in pa.warnings)


def test_invalid_arguments(synthetic):
    with pytest.raises(ValueError):
        dq.compute_dqdv(synthetic, method="spline")
    with pytest.raises(ValueError):
        dq.compute_dqdv(synthetic, filter_name="4")


def test_settings_summary(synthetic):
    res = dq.compute_dqdv(synthetic, method=dq.METHOD_LEAN, bucket_mV=5, filter_name="2", passes=2)
    s = dq.settings_summary(res.settings)
    assert "LEAN" in s and "5 mV" in s and "②" in s and "×2" in s and "(auto)" not in s
    res = dq.compute_dqdv(synthetic, method=dq.METHOD_PULSE)
    assert "Pulse average" in dq.settings_summary(res.settings)


# ---------------------------------------------------------------------------
# Bundled example files
# ---------------------------------------------------------------------------
def _load(fname):
    if not os.path.exists(os.path.join(DATA_DIR, fname)):
        pytest.skip(f"example data file not present: {fname}")
    return run_data_analysis(DATA_DIR, fname).df_raw


@pytest.mark.parametrize("fname, lo, hi", [("1 cycle data.txt", 3, 10),
                                           ("10 cycles data.txt", 8, 20)])
def test_auto_bucket_on_example_files(fname, lo, hi):
    df = _load(fname)
    res = dq.compute_dqdv(df, method=dq.METHOD_LEAN)
    assert lo <= res.settings["bucket_mV"] <= hi
    assert np.isfinite(res.data["dqdv"]).all()
    for d in res.info:
        assert d["charge_curve_mAh"] == pytest.approx(d["charge_cc_mAh"], rel=1e-6)


def test_methods_agree_on_one_cycle_file():
    df = _load("1 cycle data.txt")
    lean = dq.compute_dqdv(df, method=dq.METHOD_LEAN)
    pa = dq.compute_dqdv(df, method=dq.METHOD_PULSE)
    for phase in ("charge", "discharge"):
        # every prominent peak of the pulse average (graphite ~3.44 V, main
        # ~3.65 V, H2->H3 ~4.13 V on charge) has a LEAN peak within 20 mV
        def peaks(res):
            part = res.data[res.data["phase"] == phase]
            return dq.find_peaks_with_width(part["voltage"].to_numpy(), part["dqdv"].to_numpy())
        lean_v = [p[0] for p in peaks(lean)]
        pa_peaks = peaks(pa)
        assert pa_peaks
        for v, _h, _w in pa_peaks:
            assert min(abs(v - lv) for lv in lean_v) < 0.02


def test_default_method_is_pulse_average(synthetic):
    res = dq.compute_dqdv(synthetic)
    assert res.settings["method"] == dq.METHOD_PULSE
