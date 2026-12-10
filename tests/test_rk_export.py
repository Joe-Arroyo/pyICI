"""Column names and units of the R & k CSV export."""
import pandas as pd

import analysis.rk_analyzer as ka
from test_rk import _synthetic_charge_cycle


def _result():
    df = _synthetic_charge_cycle()
    return ka.compute_R_k_for_cycle(df, 1, "charge")


def test_rk_result_rows_units():
    rows = ka.rk_result_rows(_result(), 1)
    assert rows
    cols = rows[0].keys()
    # k = -slope / I with slope in V s^-1/2 and I in A -> Ohm s^-1/2
    assert "k (Ohm·s^-0.5)" in cols
    assert "k_err (Ohm·s^-0.5)" in cols
    assert not any("s^0.5" in c for c in cols)
    assert "R (Ohm)" in cols


def test_export_writes_corrected_header(tmp_path):
    df = _synthetic_charge_cycle()
    ok = ka.export_R_k_results(df, [1], output_folder=str(tmp_path), filename_prefix="t")
    assert ok
    files = list(tmp_path.glob("t_R_k_results_charge.csv"))
    assert files
    header = pd.read_csv(files[0], nrows=0).columns
    assert "k (Ohm·s^-0.5)" in header
