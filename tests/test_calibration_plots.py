"""The figure with the matched Ne peaks, the correction and the residuals (calibration_plots.py)."""
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402
import ramanchada2.misc.constants as rc2const  # noqa: E402
from ramanchada2.misc.utils.ramanshift_to_wavelength import abs_nm_to_shift_cm_1  # noqa: E402
from ramanchada2.protocols.calibration.calibration_model import CalibrationModel  # noqa: E402
from ramanchada2.spectrum import Spectrum  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import calibration_plots as cp  # noqa: E402

WL = 785
SHIFT = 0.3  # nm, error of the simulated wavelength axis


@pytest.fixture(autouse=True)
def close_figures():
    yield
    plt.close("all")


def _model(units="cm-1", interpolator="polyinverse"):
    """Ne calibration of a simulated spectrum, one more peak than there are reference lines."""
    x = np.arange(100.0, 2500.0, 1.0)
    lines = [nm - SHIFT for nm in rc2const.NEON_WL[WL]] + [805.0]
    y = np.random.default_rng(1).normal(10, 0.5, len(x))
    for center in abs_nm_to_shift_cm_1(np.array(lines), WL):
        y += 300 * np.exp(-((x - center) / 3) ** 2)
    if units == "pixel":
        x = np.arange(len(x), dtype=float)
    calmodel = CalibrationModel(WL)
    return calmodel.derive_model_curve(
        spe=Spectrum(x=x, y=y), spe_units=units, ref_units="nm", find_kw={"wlen": 50, "width": 1, "prominence": 30},
        fit_peaks_kw={}, should_fit=False, match_method="qargmin2d", interpolator_method=interpolator)


@pytest.fixture(scope="module")
def model():
    return _model()


def _figure(*args, **kwargs):
    return cp.plot_neon_calibration(*args, **kwargs)["matches"].figure


def _markers(ax, color, marker):
    """Points drawn with this color and marker, as an array of (x, y)."""
    xy = [line.get_xydata() for line in ax.lines if line.get_color() == color and line.get_marker() == marker]
    return np.concatenate(xy) if xy else np.empty((0, 2))


def _reject_first(model):
    model.matched_peaks = model.matched_peaks.reset_index(drop=True)
    model.matched_peaks.loc[0, "inlier_mask"] = False
    return model


def test_all_peaks_are_on_the_axes_and_the_matched_ones_on_the_curve(model):
    ax = _figure(model, title="P6 785nm OP1").axes[0]
    x, y, used = cp.matched_pairs(model)
    assert used.sum() > 10
    measured = np.concatenate([_markers(ax, cp.MEASURED, m) for m in "ox"])
    reference = np.concatenate([_markers(ax, cp.REFERENCE, m) for m in "ox"])
    assert np.allclose(np.sort(measured[:, 0]), sorted(model.spe_pos_dict))
    assert np.allclose(np.sort(reference[:, 1]), sorted(model.ref))
    assert np.allclose(_markers(ax, cp.CURVE, "o"), np.column_stack([x[used], y[used]]))
    # every marker is inside the chart
    assert ax.get_ylim()[0] < measured[:, 1].min() and ax.get_xlim()[0] < reference[:, 0].min()


def test_a_line_leads_from_each_measured_peak_to_the_curve_and_to_its_reference_line(model):
    _, ax = plt.subplots()
    cp.plot_matched_peaks(model, ax)
    segments = np.concatenate([s for c in ax.collections if c.get_alpha() == 0.45 for s in [c.get_segments()] if s])
    x, y, _ = cp.matched_pairs(model)
    ends = segments[:, 1]  # each pair twice: from the measured and from the reference peak
    for pair in zip(x, y):
        assert np.isclose(ends, pair).all(axis=1).sum() == 2


def test_a_rejected_pair_is_a_cross_in_all_panels():
    model = _reject_first(_model())
    fig = _figure(model)
    x, y, used = cp.matched_pairs(model)
    assert (~used).sum() >= 1
    for ax in fig.axes:
        crosses = _markers(ax, cp.CURVE, "x")
        assert np.allclose(np.sort(crosses[:, 0]), np.sort(x[~used]))


def test_correction_is_the_shift_and_the_residuals_are_what_is_left(model):
    fig = _figure(model)
    x, y, used = cp.matched_pairs(model)
    correction, residuals = (_markers(ax, cp.CURVE, "o") for ax in fig.axes[1:])
    assert np.median(correction[:, 1]) == pytest.approx(SHIFT, abs=0.05)
    assert np.allclose(residuals[:, 1], (y - model.model(x))[used])
    assert abs(np.median(residuals[:, 1])) < 0.05


def test_a_far_rejected_pair_does_not_set_the_scale_of_the_residuals():
    model = _reject_first(_model())
    model.matched_peaks.loc[0, "reference"] += 5
    _, ax = plt.subplots()
    cp.plot_residuals(model, ax)
    assert ax.get_ylim()[1] < 1
    assert "1 rejected outside the scale" in ax.get_title()


def test_the_silicon_peak_is_marked_and_gets_its_own_panel(model):
    axes = cp.plot_neon_calibration(model, si_peak=818.5)
    assert set(axes) == {"matches", "correction", "residuals", "silicon"}
    assert [818.5, 818.5] in [list(line.get_ydata()) for line in axes["matches"].lines]
    assert "Si 818.500 nm" in [text.get_text() for text in axes["matches"].texts]
    assert "silicon" not in cp.plot_neon_calibration(model)


def test_pixels_have_no_correction_panel():
    fig = _figure(_model(units="pixel"))
    assert len(fig.axes) == 2
    assert "pixel" in fig.axes[0].get_xlabel() and "nm" in fig.axes[0].get_ylabel()


@pytest.mark.parametrize("interpolator", ["poly", "pchip", "pchipinverse", "rbfinverse"])
def test_other_interpolators(interpolator):
    fig = _figure(_model(interpolator=interpolator))
    fig.canvas.draw()
    assert len(fig.axes) == 3


def _dashed(line):
    return line.get_linestyle() == "--"


@pytest.mark.parametrize("dashed", [True, False])
def test_the_extrapolated_part_is_dashed_and_can_be_switched_off(model, monkeypatch, dashed):
    monkeypatch.setattr(cp, "DASHED_EXTRAPOLATION", dashed)
    x, _, used = cp.matched_pairs(model)
    lo, hi = x[used].min(), x[used].max()
    for ax in _figure(model).axes[:2]:
        curves = [line for line in ax.lines if line.get_color() == cp.CURVE and len(line.get_xdata()) > 1
                  and line.get_marker() == "None"]
        outside = [line for line in curves if _dashed(line)]
        solid = np.concatenate([line.get_xdata() for line in curves if not _dashed(line)])
        if dashed:
            assert outside and solid.min() >= lo and solid.max() <= hi
            assert all(line.get_xdata().max() <= lo or line.get_xdata().min() >= hi for line in outside)
        else:
            assert not outside and solid.max() > hi


def test_a_decreasing_curve_is_reported(monkeypatch):
    model = _model()
    curve = model.model
    lo, hi = min(model.spe_pos_dict), max(model.spe_pos_dict)
    monkeypatch.setattr(model, "model", lambda x: curve(x) - 40 * np.exp(-((x - (lo + hi) / 2) / 5) ** 2))
    fig = _figure(model, title="P6 785nm OP1")
    assert "Number of non-monotonic points" in fig._suptitle.get_text()
    assert cp.decreasing_points(np.array([0.0, 1, 2, 1.5, 3]))[0].tolist() == [False, False, True, True, False]
