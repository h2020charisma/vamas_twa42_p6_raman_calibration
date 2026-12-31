"""The figures of the Ne calibration and of the relative intensity calibration (calibration_plots.py)."""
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
from ramanchada2.protocols.calibration.ycalibration import (  # noqa: E402
    YCalibrationCertificate, YCalibrationComponent)
from ramanchada2.spectrum import Spectrum  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import calibration_plots as cp  # noqa: E402
from utils import get_figure_sample  # noqa: E402
from ramanchada2.protocols.calibration import figures as rc  # noqa: E402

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
    x, y, used = rc.matched_pairs(model)
    assert used.sum() > 10
    measured = np.concatenate([_markers(ax, rc.MEASURED, m) for m in "ox"])
    reference = np.concatenate([_markers(ax, rc.REFERENCE, m) for m in "ox"])
    assert np.allclose(np.sort(measured[:, 0]), sorted(model.spe_pos_dict))
    assert np.allclose(np.sort(reference[:, 1]), sorted(model.ref))
    assert np.allclose(_markers(ax, rc.CURVE, "o"), np.column_stack([x[used], y[used]]))
    # every marker is inside the chart
    assert ax.get_ylim()[0] < measured[:, 1].min() and ax.get_xlim()[0] < reference[:, 0].min()


def test_a_line_leads_from_each_measured_peak_to_the_curve_and_to_its_reference_line(model):
    _, ax = plt.subplots()
    rc.plot_matched_peaks(model, ax)
    segments = np.concatenate([s for c in ax.collections if c.get_alpha() == 0.45 for s in [c.get_segments()] if s])
    x, y, _ = rc.matched_pairs(model)
    ends = segments[:, 1]  # each pair twice: from the measured and from the reference peak
    for pair in zip(x, y):
        assert np.isclose(ends, pair).all(axis=1).sum() == 2


def test_a_rejected_pair_is_a_cross_in_all_panels():
    model = _reject_first(_model())
    fig = _figure(model)
    x, y, used = rc.matched_pairs(model)
    assert (~used).sum() >= 1
    for ax in fig.axes:
        crosses = _markers(ax, rc.CURVE, "x")
        assert np.allclose(np.sort(crosses[:, 0]), np.sort(x[~used]))


def test_correction_is_the_shift_and_the_residuals_are_what_is_left(model):
    fig = _figure(model)
    x, y, used = rc.matched_pairs(model)
    correction, residuals = (_markers(ax, rc.CURVE, "o") for ax in fig.axes[1:])
    assert np.median(correction[:, 1]) == pytest.approx(SHIFT, abs=0.05)
    assert np.allclose(residuals[:, 1], (y - model.model(x))[used])
    assert abs(np.median(residuals[:, 1])) < 0.05


def test_a_far_rejected_pair_does_not_set_the_scale_of_the_residuals():
    model = _reject_first(_model())
    model.matched_peaks.loc[0, "reference"] += 5
    _, ax = plt.subplots()
    rc.plot_residuals(model, ax)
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
    x, _, used = rc.matched_pairs(model)
    lo, hi = x[used].min(), x[used].max()
    for ax in _figure(model).axes[:2]:
        curves = [line for line in ax.lines if line.get_color() == rc.CURVE and len(line.get_xdata()) > 1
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
    assert rc.decreasing_points(np.array([0.0, 1, 2, 1.5, 3]))[0].tolist() == [False, False, True, True, False]


def _ycal(cert="NIST532_SRM2242a", response=lambda x: np.exp(-x / 1500), **kwargs):
    """Intensity standard measured (1000 counts) by an instrument with this response."""
    certificate = YCalibrationCertificate.load(532, cert)
    x = np.arange(100.0, 4000.0, 2.0)
    y = np.asarray(certificate.Y(x), dtype=float) * response(x)
    y = 1000 * y / y.max() + np.random.default_rng(1).normal(0, 2, len(x))
    return YCalibrationComponent(532, Spectrum(x=x, y=y), certificate, **kwargs)


def _line(ax, label):
    return next(line for line in ax.lines if line.get_label().startswith(label)).get_xydata().T


def _sample(ycal):
    x = np.arange(200.0, 3400.0, 1.0)
    y = 1 + sum(h * np.exp(-((x - c) / 5) ** 2) for c, h in ((1001.4, 100), (1602.3, 30)))
    before = Spectrum(x=x, y=y)
    return "Polystyrene", 1001.4, before, ycal.process(before)


def test_intensity_standard_is_shown_with_its_fit_on_one_axis():
    ycal = _ycal()
    axes = rc.plot_y_calibration(ycal, title="P6 532nm OP1")
    assert set(axes) == {"standard", "deviation", "factor"}
    assert len(axes["standard"].figure.axes) == 3  # no twin axes
    x, measured = _line(axes["standard"], "measured")
    lo, hi = ycal.ref.raman_shift
    assert lo <= x.min() and x.max() <= hi
    assert np.allclose(_line(axes["standard"], "fit, equation of the certificate")[1], ycal.model(x))
    assert _line(axes["standard"], "certified (SRM2242a)")[1].max() == pytest.approx(1) == measured.max()
    deviation = axes["deviation"].lines[0].get_ydata()
    assert np.allclose(deviation, 100 * (measured - ycal.model(x)))
    assert axes["deviation"].texts[0].get_text() == f"RMS {np.sqrt(np.mean(deviation ** 2)):.1f} %"


def test_the_factor_is_the_applied_one_and_follows_the_measured_points():
    ycal = _ycal()
    axes = rc.plot_y_calibration(ycal)
    x, factor = _line(axes["factor"], "certified / fit")
    assert np.interp(1000, x, factor) == pytest.approx(1, abs=1e-3)
    ones = Spectrum(x=x, y=np.ones(len(x)))
    applied = ycal.process(ones).y
    middle = (x > 500) & (x < 2500)
    assert np.allclose((applied / np.interp(1000, x, applied))[middle], factor[middle], rtol=1e-3)
    assert np.median(np.abs(_line(axes["factor"], "certified / measured")[1] / factor - 1)[middle]) < 0.03


def test_a_failed_fit_is_named_and_not_drawn():
    axes = rc.plot_y_calibration(_ycal(model_method="pchip"))
    assert not any(line.get_label().startswith("fit") for line in axes["standard"].lines)
    assert "interpolated" in axes["deviation"].texts[0].get_text()
    assert [line.get_label() for line in axes["factor"].lines][0] == "certified / measured"


def test_the_sample_is_normalized_to_the_same_band_before_and_after():
    ycal = _ycal()
    axes = rc.plot_y_calibration(ycal, sample=_sample(ycal))
    ratios = []
    for name in ("before", "after"):
        x, y = _line(axes["sample"], name)
        assert y[np.abs(x - 1001.4) < 10].max() == pytest.approx(1)
        ratios.append(y[np.abs(x - 1602.3) < 10].max())
    # the response decreases with the Raman shift, so the correction raises the band at 1602 cm-1
    assert ratios[1] / ratios[0] == pytest.approx(np.exp(601 / 1500), rel=0.05)


ROLES = {"pst_tag": "PST", "apap_tag": "APAP", "calcite_tag": "CAL"}


def _intensity_figure(monkeypatch, config, measured):
    """Axes of plot_intensity_calibration for an optical path with these samples."""
    ycal = _ycal()
    before = _sample(ycal)[2]
    monkeypatch.setattr(cp, "average_spe", lambda op_data, tag: before if tag in measured else None)
    monkeypatch.setattr(cp, "calibrate_sample", lambda spe, xcalmodel, ycal: (spe, spe, ycal.process(spe)))
    axes = cp.plot_intensity_calibration(ycal, "title", None, object(), ROLES, config, "A")
    return axes["sample"].get_title(loc="left").split()[1].rstrip(","), axes["zoom"].get_xlim() if "zoom" in axes else None


@pytest.mark.parametrize("setting, measured, expected", [
    ({}, ["PST", "APAP"], ("PST", (2800, 3100))),
    ({}, ["APAP"], ("APAP", (2800, 3100))),
    ({"tag": "APAP"}, ["PST", "APAP"], ("APAP", (2800, 3100))),
    ({"tag": "CAL"}, ["PST", "CAL"], ("CAL", None)),
    ({"tag": "CAL", "zoom": [250, 800]}, ["PST", "CAL"], ("CAL", (250, 800))),
    ({"tag": "CAL", "zoom": [250, 800]}, ["PST"], ("PST", (2800, 3100))),  # not measured
    ({"tag": "TiPS"}, ["PST", "TiPS"], ("TiPS", (2800, 3100))),
    ({"zoom": [1550, 1650]}, ["PST"], ("PST", (1550, 1650))),
    ({"zoom": None}, ["PST"], ("PST", None)),
])
def test_the_sample_and_the_enlarged_range_are_settings(monkeypatch, setting, measured, expected):
    assert _intensity_figure(monkeypatch, {"templates": {"A": {"figure_sample": setting}}}, measured) == expected
    assert _intensity_figure(monkeypatch, {"templates": {"A": {}}, "figure_sample": setting}, measured) == expected


def test_a_sample_without_a_known_band_is_normalized_to_its_strongest_one(monkeypatch):
    x = np.arange(200.0, 3400.0)
    spe = Spectrum(x=x, y=1 + np.exp(-((x - 640) / 5) ** 2))
    monkeypatch.setattr(cp, "average_spe", lambda op_data, tag: spe)
    monkeypatch.setattr(cp, "calibrate_sample", lambda spe, xcalmodel, ycal: (spe, spe, spe))
    assert cp.corrected_sample(None, object(), None, {"TiPS": None})[:2] == ("TiPS", 640)


@pytest.mark.parametrize("zoom", [100, [3100, 2800], [1, 2, 3]])
def test_a_wrong_enlarged_range_is_reported(zoom):
    with pytest.raises(ValueError, match="figure_sample"):
        get_figure_sample({"figure_sample": {"zoom": zoom}}, "A")


def test_a_fit_that_goes_through_zero_keeps_the_scale_of_the_factor_readable():
    ycal = _ycal(response=lambda x: np.exp(-(x / 900) ** 2))
    axes = rc.plot_y_calibration(ycal, sample=_sample(ycal))
    axes["factor"].figure.canvas.draw()
    lo, hi = axes["factor"].get_ylim()
    assert 0 < lo < 1 < hi <= 1000 and axes["factor"].get_yscale() == "log"


def _lasers(paths=3):
    """The same sample with two lasers; at 785 nm the detector loses the bands at high Raman shift."""
    spectra = []
    for laser_wl, decay in ((532, 1e9), (785, 700)):
        for i in range(paths):
            x = np.arange(200.0, 3300.0, 1.0)
            true = (1 + i) * sum(h * np.exp(-((x - c) / 5) ** 2)
                                 for c, h in ((1001.4, 100), (1602.3, 30), (3054.3, 60)))
            spectra.append((laser_wl, Spectrum(x=x, y=true * np.exp(-x / decay)), Spectrum(x=x, y=true)))
    return spectra


def test_the_band_areas_show_if_the_lasers_agree():
    table = cp.laser_band_areas(_lasers(), "pst_tag")
    assert (table["optical paths"] == 3).all()
    for band, shift in zip(cp.LASER_COMPARISON["pst_tag"]["areas"], (1602.3, 3054.3)):
        ratio = table.loc[(band, 785)] / table.loc[(band, 532)]
        assert ratio["before"] == pytest.approx(np.exp(-(shift - 1001.4) / 700), rel=0.02)
        assert ratio["after"] == pytest.approx(1)


def test_the_lasers_are_compared_before_and_after_the_correction():
    axes = cp.plot_laser_comparison(_lasers(), "pst_tag", "PST")
    assert axes.shape == (2, 2)
    peak = {(row, wl): _line(axes[row, 1], f"{wl} nm")[1].max() for row in (0, 1) for wl in (532, 785)}
    assert peak[0, 785] < 0.1 * peak[0, 532]
    assert peak[1, 785] == pytest.approx(peak[1, 532])
    assert axes[0, 0].get_ylim() == axes[1, 1].get_ylim()  # one scale, before and after can be compared


def test_an_optical_path_that_does_not_cover_the_ch_bands_is_left_out_there():
    spectra = _lasers()
    spectra[-1] = (785, *(s.trim_axes(method="x-axis", boundaries=(200, 2000)) for s in spectra[-1][1:]))
    labels = [line.get_label() for ax in cp.plot_laser_comparison(spectra, "pst_tag", "PST")[1] for line in ax.lines]
    assert labels == ["532 nm, median of 3", "785 nm, median of 3", "532 nm, median of 3", "785 nm, median of 2"]
    table = cp.laser_band_areas(spectra, "pst_tag")["optical paths"]
    assert table.loc[("C–H, 2800–3100 cm⁻¹", 785)] == 2


def test_no_band_covered_gives_an_empty_table():
    x = np.arange(200.0, 900.0)
    assert cp.laser_band_areas([(532, Spectrum(x=x, y=x), Spectrum(x=x, y=x))], "pst_tag").empty


@pytest.mark.parametrize("role, panels", [("pst_tag", 2), ("apap_tag", 2), ("calcite_tag", 1)])
def test_each_sample_has_its_own_bands(role, panels):
    sample = cp.LASER_COMPARISON[role]
    x = np.arange(200.0, 3300.0, 1.0)
    centers = [sample["band"]] + [np.mean(limits) for limits in sample["areas"].values()]
    y = sum(h * np.exp(-((x - c) / 5) ** 2) for c, h in zip(centers, (100, 20, 20, 20)))
    spectra = [(wl, Spectrum(x=x, y=y * np.exp(-x / decay)), Spectrum(x=x, y=y)) for wl, decay in ((532, 1e9), (785, 700))]
    axes = cp.plot_laser_comparison(spectra, role, "any tag")
    assert axes.shape == (2, panels)
    assert "any tag before" in axes[0, 0].get_title(loc="left")
    table = cp.laser_band_areas(spectra, role)
    assert list(table.index) == [(band, wl) for band in sample["areas"] for wl in (532, 785)]
    after = table["after"].unstack()
    assert np.allclose(after[532], after[785])
    # every compared band is in a panel
    assert all(any(lo <= a and b <= hi for lo, hi in sample["ranges"]) for a, b in sample["areas"].values())


def test_the_sample_panels_have_one_legend_below_them():
    x = np.arange(300.0, 3372.0)
    fig, axes = plt.subplots(1, 2, layout="constrained")
    panels = [("PST", axes[0]), ("S0B", axes[1]), ("S0N", axes[1])]
    right = {}
    for _, ax in panels:
        right[ax] = cp.plot_before_after_calibration(
            ax, Spectrum(x=x, y=np.exp(-((x - 1000) / 5) ** 2)),
            Spectrum(x=x, y=500 * np.exp(-((x - 1001) / 5) ** 2)), right=right.get(ax))
    cp.label_sample_panels(fig, panels, "x-calibrated")
    fig.canvas.draw()
    assert [ax.get_title() for ax in axes] == ["PST", "S0B, S0N"]
    assert len(fig.axes) == 4 and len(right[axes[1]].lines) == 2  # one right axis per panel
    assert all(ax.get_legend() is None for ax in fig.axes)
    legend, = fig.legends
    assert [text.get_text() for text in legend.get_texts()] == ["original (left axis)", "x-calibrated (right axis)"]
    assert legend.get_window_extent().y1 <= min(ax.get_tightbbox().y0 for ax in axes)
    # the lines have the colors of the legend, also with two samples in one panel
    assert {line.get_color() for ax in axes for line in ax.lines} == {cp.COLORS["measured"]}
