"""Synthetic checks for the CWA 18134 twinning component (no file IO).

The Ploomber stage around it is covered by test_twinning_stage.py.

Fabricates reference and twinned TiPS SpectraFrames (TiO2 144 cm-1 RRB band whose
intensity is strictly proportional to slope * laser_power_mW, plus a 638 cm-1 band
for meaningful areas) and drives twinning_component (the
TwinningComponent of ramanchada2 with the settings of the pipeline).

Cases (per docs/cwa18134_summary.md):
  * happy path: twinned slope = reference slope / 1.39  ->  CF ~= 1.39 (CWA Annex D
    worked example), exactly one Q_HI row per paired power with mean > 0.95
    (Formula 4), verdict PASS, plot renders incl. the §6.5(a) CF-corrected overlay
  * near-miss power levels pair only with power_tolerance > 0 (control: they do
    not pair at tolerance 0)
  * unbalanced power sets (5 ref vs 4 twinned, intersection < min_powers)
  * fewer than min_powers=5 distinct powers on both sides
  * twinned rows missing calibrated-meter laser_power_mW (CWA §5/§6.2)
  * flat-zero spectra -> all peak fits fail
  ... all four negatives must raise NotTwinable with a reason.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import matplotlib

matplotlib.use("Agg")  # headless rendering

import numpy as np
import pandas as pd
import pytest
import ramanchada2
from ramanchada2.protocols.spectraframe import SpectraFrame
from ramanchada2.spectrum import Spectrum

from ramanchada2.protocols import twinning_figures  # noqa: E402
from ramanchada2.protocols.twinning import NotTwinable, TwinningComponent, remove_baseline  # noqa: E402
from twinning_utils import (  # noqa: E402
    build_twin_spectra_frame,
    pair_table,
    result_fields,
    select_tips_rows,
    tagged_rows,
    twinning_component,
)

from utils import parse_numeric_value  # noqa: E402

X = np.arange(0.0, 3200.0, 1.0)
POWERS = [20.0, 40.0, 60.0, 80.0, 100.0]  # % of available power
MW_FACTOR = 2.0  # mW per percent
TIME_MS = 1000.0
BANDS = [(144.0, 20.0, 1.0), (638.0, 18.0, 0.3)]  # (center, sigma, amp fraction)
TARGET_CF = 1.39  # CWA 18134 Annex D worked example
NOISE_REL = 0.001


def _gauss(x, center, sigma, amp):
    return amp * np.exp(-0.5 * ((x - center) / sigma) ** 2)


def _spectrum(slope, mW, flat=False, seed=7):
    """Intensity ∝ slope * mW on the RRB bands (+ small noise); flat=True -> pure zeros."""
    if flat:
        return Spectrum(x=X.copy(), y=np.zeros_like(X))
    rng = np.random.default_rng(seed)
    amp = slope * mW
    y = np.full_like(X, 0.02 * amp)  # constant pedestal, removed by baseline_snip
    for center, sigma, frac in BANDS:
        y = y + _gauss(X, center, sigma, amp * frac)
    y = y + rng.normal(0.0, NOISE_REL * amp, size=X.shape)
    return Spectrum(x=X.copy(), y=y)


def make_frame(key, slope, powers, mW_values=None, mW_missing=False, flat=False, wl=532):
    """One instrument: replicate rows per (power), schema-valid for SpectraFrame."""
    rows = []
    for p_i, pct in enumerate(powers):
        mW = (float(mW_values[p_i]) if mW_values else pct * MW_FACTOR)
        for rep in (1, 2, 3):
            rows.append(
                dict(
                    sample="TiPS_Ti",
                    provider=key,
                    device=f"{key} BWtek iRaman",
                    device_id=f"{key} BWtek 785nm-{wl}",
                    laser_wl=int(wl),
                    laser_power_percent=float(pct),
                    laser_power_mW=(np.nan if mW_missing else float(mW)),
                    time_ms=TIME_MS,
                    replicate=rep,
                    optical_path="OP1",
                    spectrum=_spectrum(slope, mW, flat=flat, seed=7 + 11 * p_i + rep),
                )
            )
    df = pd.DataFrame(rows)
    return SpectraFrame.from_dataframe(df, column_mapping={})


def run_pair(ref_kwargs, twin_kwargs, power_tolerance=0.0, power_pairing="order"):
    """Construct twinning_component and derive_model — the contract point."""
    cmp = twinning_component(
        twinned=make_frame("TWN", **twin_kwargs),
        reference=make_frame("REF", **ref_kwargs),
        boundaries=(50, 2000),
        reference_band_cm1=144.0,
        min_powers=5,
        power_tolerance=power_tolerance,
        power_pairing=power_pairing,
    )
    cmp.derive_model()
    return cmp


def _qhi_values(qhi_df):
    col = next(c for c in qhi_df.columns if c.upper().startswith("Q_HI"))
    return qhi_df[col].astype(float)


def _assert_cf_and_qhi(cmp, n_pairs=5):
    assert abs(cmp.correction_factor - TARGET_CF) < 0.05, (
        f"CF {cmp.correction_factor:.4f} not within 0.05 of {TARGET_CF}"
    )
    qhi_df = pair_table(cmp.quality_factor())
    qhi = _qhi_values(qhi_df)
    assert len(qhi) == n_pairs, f"expected exactly {n_pairs} power-pair rows, got {len(qhi)}"
    assert ((qhi > 0.0) & (qhi < 1.5)).all(), f"implausible Q_HI values: {list(qhi)}"
    assert qhi.mean() > 0.95, f"Q_HI mean {qhi.mean():.4f} <= 0.95"


def _assert_corrected_overlay(cmp):
    """CWA §6.5(a): the plot must show RRB intensity * CF vs the reference regression."""
    axes = cmp.plot()  # regression lines, corrected intensities, Q_HI
    assert len(axes) == 3
    ax = axes[1:]
    expected = np.asarray(cmp.twinned["peak_intensity"], dtype=float) * cmp.correction_factor
    found = False
    for ln in ax[0].get_lines():
        label = str(ln.get_label()).lower()
        yd = ln.get_ydata()
        try:
            y = np.asarray(yd, dtype=float)
        except (TypeError, ValueError):
            continue
        if y.shape == expected.shape and np.allclose(y, expected, rtol=1e-6, equal_nan=True):
            found = True
            break
        if "corrected" in label and y.shape[0] == expected.shape[0]:
            found = True
            break
    assert found, (
        "no CF-corrected-points overlay line in ax[0] "
        f"({len(ax[0].get_lines())} lines; expected RRB intensity * CF = {cmp.correction_factor:.3f})"
    )
    import matplotlib.pyplot as plt

    plt.close("all")


def test_happy_path():
    # reference slope s, twinned slope s/1.39 -> CF must be ~1.39
    cmp = run_pair(dict(slope=1.0, powers=POWERS), dict(slope=1.0 / TARGET_CF, powers=POWERS))
    _assert_cf_and_qhi(cmp)
    assert result_fields(cmp)["verdict"] == "PASS"
    _assert_corrected_overlay(cmp)


def _expect_not_twinable(label, ref_kwargs, twin_kwargs, reason_contains=None,
                         power_tolerance=0.0, power_pairing="order"):
    try:
        run_pair(ref_kwargs, twin_kwargs, power_tolerance=power_tolerance, power_pairing=power_pairing)
    except NotTwinable as e:
        msg = str(e)
        if reason_contains and reason_contains.lower() not in msg.lower():
            raise AssertionError(
                f"{label}: NotTwinable reason {msg!r} lacks {reason_contains!r}"
            )
        print(f"    ({label}) NotTwinable: {e}")
        return
    except Exception as e:
        raise AssertionError(
            f"{label}: expected NotTwinable, got {type(e).__name__}: {e}"
        ) from e
    raise AssertionError(f"{label}: expected NotTwinable, but the pair twinned fine")


def test_unbalanced_powers():
    # intersection (4) < min_powers=5 despite ref having 5 powers
    _expect_not_twinable(
        "5 vs 4 powers",
        dict(slope=1.0, powers=POWERS),
        dict(slope=0.5, powers=POWERS[:4]),
    )


def test_too_few_powers():
    _expect_not_twinable(
        "both sides 4 powers",
        dict(slope=1.0, powers=POWERS[:4]),
        dict(slope=0.5, powers=POWERS[:4]),
    )


def test_missing_mW():
    # CWA §5/§6.2: real measured (calibrated power meter) mW are mandatory
    _expect_not_twinable(
        "twinned laser_power_mW missing",
        dict(slope=1.0, powers=POWERS),
        dict(slope=0.5, powers=POWERS, mW_missing=True),
        reason_contains="laser_power_mW",
    )


def test_power_tolerance_pairing():
    # Near-miss power levels (20.1 vs 20 …): pairing works only with a
    # positive power_tolerance; with the default 0 the sets don't intersect.
    # Identical measured mW both sides keeps the CF/Q_HI merge well defined.
    tol_powers = [20.1, 40.1, 60.1, 80.1, 100.0]
    mWs = [40.0, 80.0, 120.0, 160.0, 200.0]
    ref = dict(slope=1.0, powers=tol_powers, mW_values=mWs)
    twin = dict(slope=1.0 / TARGET_CF, powers=POWERS, mW_values=mWs)
    cmp = run_pair(ref, twin, power_tolerance=1.0, power_pairing="percent")
    _assert_cf_and_qhi(cmp)
    # control: without tolerance the same pair must not twin
    _expect_not_twinable(
        "tolerance actually required", ref, twin, power_tolerance=0.0,
        power_pairing="percent"
    )


def test_all_fits_fail():
    # flat zero spectra: no RRB anywhere -> every peak fit fails
    _expect_not_twinable(
        "flat zero spectra",
        dict(slope=1.0, powers=POWERS, flat=True),
        dict(slope=0.5, powers=POWERS, flat=True),
    )


@pytest.mark.parametrize("mw_ratio", [0.5, 0.8, 2.0])
def test_cf_is_independent_of_the_twinned_laser_power(mw_ratio):
    """CWA §6.3: intensities rescaled to LP_R must be regressed against LP_R.

    Regressing them against the twinned instrument's own mW multiplies CF by
    LP_T / LP_R, which is invisible whenever both lasers have equal power.
    """
    ref_mw = [p * MW_FACTOR for p in POWERS]
    cmp = run_pair(
        dict(slope=1.0, powers=POWERS, mW_values=ref_mw),
        dict(slope=1.0 / TARGET_CF, powers=POWERS, mW_values=[mw * mw_ratio for mw in ref_mw]),
    )
    _assert_cf_and_qhi(cmp)
    _assert_corrected_overlay(cmp)
    # the measured power stays available, unchanged, for reporting
    assert np.allclose(cmp.twinned["laser_power_mW"], [mw * mw_ratio for mw in ref_mw])


def test_corrected_points_lie_on_the_reference_line():
    """CWA §6.5(a), checked at the abscissa where the points are drawn."""
    ref_mw = [p * MW_FACTOR for p in POWERS]
    cmp = run_pair(
        dict(slope=1.0, powers=POWERS, mW_values=ref_mw),
        dict(slope=1.0 / TARGET_CF, powers=POWERS, mW_values=[mw * 0.5 for mw in ref_mw]),
    )
    ax = cmp.plot()[1:]
    line = next(ln for ln in ax[0].get_lines() if "corrected" in str(ln.get_label()))
    intercept, slope = cmp.linreg_reference
    x, y = (np.asarray(v, dtype=float) for v in (line.get_xdata(), line.get_ydata()))
    assert np.allclose(y, intercept + slope * x, rtol=0.02)
    assert "mW" in ax[0].get_xlabel()
    matplotlib.pyplot.close("all")


def test_figure_of_the_spectra_has_the_enlarged_range_and_ends_with_equal_spectra():
    """CWA 18134 Figure 8: RI_R solid, RI_T dashed, in the same color for each laser power."""
    cmp = run_pair(dict(slope=1.0, powers=POWERS), dict(slope=1.0 / TARGET_CF, powers=POWERS))
    fig = twinning_figures.plot_harmonization(cmp.reference, cmp.twinned, cmp.correction_factor)
    before, after, zoom_before, zoom_after = fig.axes
    assert zoom_before.get_xlim() == zoom_after.get_xlim() == twinning_figures.ZOOM
    for ax, equal in ((before, False), (after, True)):
        solid, dashed = ([ln for ln in ax.lines if ln.get_linestyle() == style] for style in ("-", "--"))
        assert len(solid) == len(dashed) == len(POWERS)
        assert [ln.get_color() for ln in solid] == [ln.get_color() for ln in dashed]
        band = [ln.get_ydata().max() for ln in (solid[-1], dashed[-1])]
        assert np.isclose(*band, rtol=0.05) == equal
    matplotlib.pyplot.close(fig)


@pytest.mark.parametrize("line, text", [((-436.2, 3118.6), "y = 3119·LP − 436"), ((0.5, 0.0355), "y = 0.0355·LP + 0.5"),
                                        ((0, 2.5e6), "y = 2.50·10$^{6}$·LP + 0")])
def test_equation_of_the_regression_line(line, text):
    assert twinning_figures.equation(*line) == text


@pytest.mark.parametrize("baseline", [{"method": "als", "lam": 1e5, "p": 0.001}, {"method": "snip", "niter": 40}])
def test_baseline_is_the_same_for_all_point_spacings(baseline):
    """CWA 18134 section 6.3: the same criterion for all spectra."""
    areas = []
    for step in (0.5, 1.0, 4.0):
        x = np.arange(200.0, 2000.0, step)
        y = 1000 * np.exp(-0.5 * ((x - 1000) / 400) ** 2) + 500 * np.exp(-0.5 * ((x - 640) / 8) ** 2)
        frame = pd.DataFrame({"spe_processed": [Spectrum(x=x, y=y)]})
        remove_baseline(frame, baseline)
        areas.append(frame["spe_processed"][0].y.sum() * step)
    assert np.allclose(areas, areas[0], rtol=0.05)


def test_unknown_baseline_method_is_refused():
    with pytest.raises(ValueError, match="snip"):
        remove_baseline(pd.DataFrame({"spe_processed": []}), {"method": "rolling ball"})


def test_unpaired_powers_are_reported():
    cmp = run_pair(
        dict(slope=1.0, powers=[10.0] + POWERS),
        dict(slope=1.0, powers=POWERS + [110.0]),
        power_pairing="percent",
    )
    assert cmp.unpaired_reference_powers == [10.0]
    assert cmp.unpaired_twinned_powers == [110.0]
    assert cmp.paired_powers == POWERS


@pytest.mark.parametrize("twin_powers, pairs, unpaired", [
    ([1.0, 2.5, 5.0, 10.0, 25.0], ["20/1", "40/2.5", "60/5", "80/10", "100/25"], []),
    ([5.0, 10.0, 20.0, 40.0, 60.0, 80.0, 100.0],
     ["20/5", "40/20", "60/40", "80/60", "100/100"], [10.0, 80.0]),
])
def test_different_powers_are_paired_by_order(twin_powers, pairs, unpaired):
    """CWA §6.2: laser powers can be different in each instrument, Formula 1 normalizes."""
    twin = make_frame("TWN", slope=1.0 / TARGET_CF, powers=twin_powers)
    ref = make_frame("REF", slope=1.0, powers=POWERS)
    cmp = twinning_component(twin, ref)
    cmp.derive_model()
    _assert_cf_and_qhi(cmp)
    assert (cmp.paired_powers, cmp.unpaired_reference_powers, cmp.unpaired_twinned_powers) == (pairs, [], unpaired)
    with pytest.raises(NotTwinable):
        twinning_component(make_frame("TWN", slope=1.0, powers=POWERS[:4]), ref)


def test_missing_percentages_are_calculated_from_the_measured_power():
    rows = pd.DataFrame(make_frame("TWN", slope=1.0, powers=POWERS)).rename(
        columns={"time_ms": "integration_time_ms"}).assign(laser_power_percent=np.nan)
    frame, reason = build_twin_spectra_frame(rows, "TWN")
    assert reason == "" and sorted(frame["laser_power_percent"].unique()) == POWERS


def test_averages_given_by_the_participant_replace_the_maps():
    df = pd.DataFrame({"sample": ["TiPS_Ti", "TiPS_Ti_avg", "TIPS_Ti", "TiPS_PS"],
                       "optical_path": ["OP1", "OP1", "OP2", "OP1"]})
    assert list(tagged_rows(df, "TiPS_Ti").index) == [1, 2]


def test_integration_time_with_accumulations():
    assert parse_numeric_value("5000, 2 acc") == 10000


def test_very_small_intensities_are_fitted():
    """Some participants deliver intensities per second and mW."""
    twin = make_frame("TWN", slope=1e-7, powers=POWERS)
    cmp = twinning_component(twin, make_frame("REF", slope=1.0, powers=POWERS))
    cmp.derive_model()
    assert cmp.correction_factor == pytest.approx(1e7, rel=0.03)


@pytest.mark.parametrize("failures", [0, 2, 3, 9])
def test_failed_peak_fit_is_repeated(monkeypatch, failures):
    """In narrower ranges, at last with half the prominence; None if there is no band."""
    calls = []

    def fit(self, spe, boundaries=None, prominence_coeff=None, **kwargs):
        calls.append((boundaries, prominence_coeff))
        return (None, None, None) if len(calls) <= failures else (1., 638., "fit")

    monkeypatch.setattr(TwinningComponent, "calc_peak_intensity", fit)
    component = object.__new__(TwinningComponent)
    component.reference_band_nm = 638
    component.peak_prominence_coeff = 10
    intensity, _, _ = component.fit_reference_band(Spectrum(x=X, y=np.full_like(X, 4.)))
    assert intensity == (4. if failures < 4 else None)
    assert calls[:4] == [((588, 688), 10), ((593, 683), 10), ((598, 678), 10), ((588, 688), 5)][:len(calls)]
    assert len(calls) == min(failures, 3) + 1


def test_relative_laser_power_is_an_option():
    """Without mW the spectra are used only if the participant is configured for it."""
    rows = pd.DataFrame({"sample": "TiPS_Ti", "spectrum": [Spectrum(x=X, y=X * p) for p in POWERS],
                         "background": "BACKGROUND_SUBTRACTED", "laser_power_percent": POWERS, "laser_power_mW": np.nan,
                         "integration_time_ms": TIME_MS, "laser_wl": 785, "optical_path": "OP1"})
    assert build_twin_spectra_frame(rows, "KEY", {})[0] is None
    frame, _ = build_twin_spectra_frame(rows, "KEY", {"templates": {"KEY": {"relative_laser_power": True}}})
    assert frame["laser_power_mW"].tolist() == POWERS
    assert frame["laser_power_relative"].all()


def test_averaged_replicates_replace_the_single_spectra():
    """Averaged by spectraframe_load.py; a level without replicates keeps its spectrum."""
    rows = pd.DataFrame(
        [("TiPS_Ti", "BACKGROUND_SUBTRACTED", over, percent, 2. * percent, time, name) for over, percent, time, name in [
            ("NO", 20, 1000, "a"), ("NO", 20, 1000, "b"), ("HDR_MERGE", 20, 1000, "mean of a and b"),
            ("NO", 20, 500, "other time"), ("NO", 40, 1000, "single"), ("YES", 40, 1000, "overexposed")]],
        columns=["sample", "background", "overexposed", "laser_power_percent", "laser_power_mW",
                 "integration_time_ms", "spectrum"])
    kept, info = select_tips_rows(rows, "TiPS_Ti")
    assert kept["spectrum"].tolist() == ["mean of a and b", "other time", "single"]
    assert info["n_dropped_overexposed"] == 1


def test_select_tips_rows_keeps_only_background_subtracted():
    """templates_read holds raw, dark and subtracted rows side by side (§6.2)."""
    df = pd.DataFrame({
        "sample": ["TiPS_Ti"] * 4 + ["Neon"],
        "background": ["BACKGROUND_ONLY", "BACKGROUND_NOT_SUBTRACTED",
                       "BACKGROUND_SUBTRACTED", "BACKGROUND_SUBTRACTED",
                       "BACKGROUND_SUBTRACTED"],
        "overexposed": ["NO", "NO", "NO", "YES", "NO"],
    })
    kept, info = select_tips_rows(df, "TiPS_Ti")
    assert list(kept.index) == [2]
    assert info == {"n_tagged": 4, "n_dropped_background": 2, "n_dropped_overexposed": 1}


def _shipped_tips(instrument):
    """TiPS power series of a real 785 nm instrument, shipped with ramanchada2."""
    folder = (Path(ramanchada2.__file__).parent / "auxiliary" / "spectra" / "datasets2"
              / instrument / "twinning")
    rows = []
    for path in sorted(folder.glob("*.txt")):
        percent, mw, ms, _, replicate = map(
            int, re.search(r"_(\d+)\((\d+)mW\)_(\d+)msx(\d+)ac_(\d+)", path.name).groups())
        rows.append(dict(
            sample="TiPS_Ti", provider=instrument, device=instrument, device_id=instrument,
            laser_wl=785, laser_power_percent=float(percent), laser_power_mW=float(mw),
            time_ms=float(ms), replicate=replicate, optical_path="OP1",
            spectrum=Spectrum.from_local_file(str(path))))
    assert len(rows) == 25, f"expected 5 powers x 5 replicates in {folder}"
    return SpectraFrame.from_dataframe(pd.DataFrame(rows), {})


def test_real_instruments_give_reciprocal_correction_factors():
    """Different powers (292 vs 285 mW at 100 %) and exposure times (6 vs 7 s)."""
    a, b = _shipped_tips("FNMT-B_BW785"), _shipped_tips("ICV_BW785")
    forward, backward = twinning_component(b, a), twinning_component(a, b)
    forward.derive_model()
    backward.derive_model()
    assert forward.paired_powers == ["20/20", "40/40", "60/60", "80/80", "100/100"]
    assert forward.correction_factor * backward.correction_factor == pytest.approx(1, abs=0.01)
    assert min(forward.r_squared(forward.reference), forward.r_squared(forward.twinned)) > 0.95
    forward.quality_factor()
    assert forward.qhi_mean > 0.85


def test_other_sample_without_reference_measurement_keeps_its_conditions():
    """CWA §7: CF times the spectrum is what the reference would have measured."""
    cmp = run_pair(dict(slope=1.0, powers=POWERS), dict(slope=1.0 / TARGET_CF, powers=POWERS))
    other = make_frame("TWN", slope=0.5, powers=[50.0], mW_values=[7.0])
    table, twinned, reference = cmp.harmonize_sample(other)
    assert reference is None
    assert table["qhi"].isna().all()
    assert table["laser_power_mW_harmonized"].iloc[0] == 7.0
    ratio = max(twinned["spectrum_harmonized"].iloc[0].y) / max(twinned["spe_processed"].iloc[0].y)
    assert ratio == pytest.approx(TARGET_CF, abs=0.02)


def test_areas_are_compared_over_the_common_range():
    ref = make_frame("REF", slope=1.0, powers=POWERS)
    twin = make_frame("TWN", slope=1.0, powers=POWERS)
    twin["spectrum"] = [spe.trim_axes(method="x-axis", boundaries=(90, 1200))
                        for spe in twin["spectrum"]]
    cmp = twinning_component(twin, ref, boundaries=(50, 2000))
    cmp.derive_model()
    assert cmp.window == pytest.approx((90, 1200), abs=1)
