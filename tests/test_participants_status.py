"""Status table, reuse of intensity standards and skip flags."""
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import ramanchada2.misc.constants as rc2const
from ramanchada2.protocols.calibration.interpolators import CustomPChipInterpolator
from ramanchada2.protocols.calibration.ycalibration import CertificatesDict, YCalibrationComponent
from ramanchada2.spectrum import Spectrum

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import status_utils  # noqa: E402
import utils  # noqa: E402

LED = "LED532_EL0-9001"
X = np.arange(100.0, 3500.0, 1.0)


class Shift:
    """Calibration model that corrects a constant offset."""

    def __init__(self, offset):
        self.offset = offset

    def apply_calibration_x(self, spe, spe_units="cm-1"):
        return Spectrum(x=spe.x - self.offset, y=spe.y)


def _row(sample, optical_path, offset=2.0, **kw):
    refs = next((r for s, r in status_utils.REFERENCES.items() if sample.startswith(s)), [639., 1001.4])
    y = np.random.default_rng(0).normal(1, .1, len(X)) + sum(100 * np.exp(-((X - offset - r) / 4) ** 2) for r in refs)
    return {"sample": sample, "optical_path": optical_path, "laser_wl": 532, "grating": 600, "overexposed": "NO",
            "background": "BACKGROUND_SUBTRACTED", "file_name": __file__, "provider": "A", "instrument_make": "B",
            "instrument_model": "C", "integration_time_ms": 100, "laser_power_percent": 1, "laser_power_mW": 1, "spectrum": Spectrum(x=X, y=y), **kw}


def test_standard_of_the_same_optical_path_is_preferred():
    df = pd.DataFrame([_row(LED, "OP1"), _row(LED.replace("EL0", "ELO"), "OP2")])
    assert utils.find_intensity_standards(df, 532, "OP2", [LED])[LED]["optical_path"] == "OP2"


@pytest.mark.parametrize("change, found", [({}, True), ({"grating": 1800}, False), ({"laser_wl": 785}, False)])
def test_standard_is_reused_only_for_the_same_laser_and_grating(change, found):
    df = pd.DataFrame([_row("PST", "OP1"), _row(LED, "OP2", **change)])
    assert bool(utils.find_intensity_standards(df, 532, "OP1", [LED])) == found


def _repeats(*items, sample="PST"):
    """Rows of (exposure time, power, y values, overexposed)."""
    return pd.DataFrame([_row(sample, "OP1", spectrum=Spectrum(x=X, y=y), integration_time_ms=t, laser_power_mW=p,
                              overexposed=over) for t, p, y, over in items])


PEAK = np.exp(-((X - 1001.4) / 5) ** 2) + .01 * np.exp(-((X - 1602.3) / 5) ** 2)


@pytest.mark.parametrize("time", [100, np.nan])
def test_repeats_with_the_same_exposure_are_averaged(time):
    merged = utils.merge_repeats(_repeats(*[(time, 1, v * PEAK, "NO") for v in (1., 2., 6.)]))
    assert np.allclose(merged.y, 3 * PEAK)


@pytest.mark.parametrize("over", ["YES", "NO"])
def test_exposures_are_merged_in_counts_of_the_longest(over):
    counts = 1000 * PEAK
    long = np.minimum(10 * counts, 5000) if over == "YES" else 10 * counts
    merged = utils.merge_repeats(_repeats((100, 1, counts + 40, "NO"), (100, 1, counts + 60, "NO"), (1000, 1, long + 400, over)))
    assert np.allclose(merged.y, 10 * counts + 400, atol=1)


def test_unsaturated_long_exposure_is_not_mixed_with_a_noisy_short_one():
    short = PEAK + np.random.default_rng(0).normal(0, .5, len(X))
    merged = utils.merge_repeats(_repeats((10, 1, short, "NO"), (1000, 1, 100 * PEAK, "NO")))
    assert np.allclose(merged.y, 100 * PEAK, atol=1e-3)


def test_spectra_with_different_laser_power_are_kept_apart():
    df = _repeats(*[(100, p, PEAK, "NO") for p in ("1.0", 2.0, 1.1, np.nan, np.nan)])
    assert utils.same_power(df).tolist() == [0, 1, 0, 2, 2]


def test_average_spe_uses_the_merged_spectrum_or_all():
    df = _repeats(*[(100, 1, v * PEAK, "NO") for v in (1., 2., 6.)])
    assert np.allclose(utils.average_spe(df, "PST").y, 3 * PEAK)
    merged = _repeats((100, 1, 5 * PEAK, utils.MERGED))
    assert np.allclose(utils.average_spe(pd.concat([df, merged]), "PST").y, 5 * PEAK)
    assert utils.average_spe(df, "CAL") is None


def test_average_of_spectra_with_different_axes():
    mean = utils.mean_spectrum([Spectrum(x=x, y=np.exp(-((x - 1001.4) / 5) ** 2)) for x in (X, X[:-7] * 1.001 + 3)])
    assert mean.x[np.argmax(mean.y)] == pytest.approx(1001.4, abs=2)
    assert np.all(np.isfinite(mean.y))


def test_merged_standard_is_used():
    df = _repeats((100, 1, PEAK, "NO"), (100, 1, PEAK, "NO"), (100, 1, 7 * PEAK, utils.MERGED), sample=LED)
    assert np.allclose(utils.find_intensity_standards(df, 532, "OP1", [LED])[LED]["spectrum"].y, 7 * PEAK)


def test_standard_is_not_reused_if_the_grating_is_unknown():
    df = pd.DataFrame([_row("PST", "OP1", grating="?"), _row(LED, "OP2", grating="?")])
    assert utils.find_intensity_standards(df, 532, "OP1", [LED]) == {}


def test_peak_errors_before_and_after():
    df = pd.DataFrame([_row(s, "OP1") for s in ("S0B", "CAL", "PST", "APAP_tablet")])
    errors = status_utils.peak_errors(df, Shift(2.0))
    assert set(errors["sample"]) == {"S0B", "CAL", "PST", "APAP"}
    assert errors["before"].mean() == pytest.approx(2, abs=.1)
    assert errors["after"].mean() == pytest.approx(0, abs=.1)


def test_missing_items_and_the_reason_for_no_calibration():
    df = pd.DataFrame([_row(s, "OP1", offset=.2) for s in ("S0B", "PST")]
                      + [_row("CAL", "OP1", background="BACKGROUND_NOT_SUBTRACTED", file_name="lost.txt")])
    row = status_utils.optical_path_status(df, 532, "OP1", [LED], skipped="no Neon spectra")
    assert row["overall"] == status_utils.NOT_CALIBRATED
    assert "no Neon spectra" in row["problems"]
    assert row["CAL"] == "no background" and row["S0B"] == "yes" and row["Neon"] == "-"
    for text in ("intensity standard", "background of CAL", "lost.txt", "Neon, S0N, APAP"):
        assert text in row["needed_calibration"]
    assert "TiPS_Ti at 5 or more" in row["needed_twinning"]


def test_good_row(monkeypatch, tmp_path):
    samples = [s for s in status_utils.SAMPLES if s != "TiPS_Ti"]
    df = pd.DataFrame([_row(s, "OP1") for s in samples] + [_row("TIPS_Ti", "OP1", laser_power_percent=p, laser_power_mW=p / 2) for p in (5, 10, 20, 50, 100)]
                      + [_row(LED, "OP1")])
    df = pd.concat([df, df.assign(background="BACKGROUND_NOT_SUBTRACTED")], ignore_index=True)
    monkeypatch.setattr(status_utils, "load_calibration_model", lambda *a: Shift(2.0))
    monkeypatch.setattr(status_utils, "load_ycalibration_models", lambda *a: ["model"])
    monkeypatch.setattr(status_utils, "corrected_pst_ratio", lambda *a: (.2, .3))
    resolution = {"spectral_resolution": 2., "calcite_center": 1086., "within_cwa_boundary": True,
                  "max_neon_fwhm_nm": .2, "sres_plausible": True, "uniform_grid": False}
    row = status_utils.optical_path_status(df, 532, "OP1", [LED], "x", "y", resolution)
    assert (row["overall"], row["problems"], row["needed_calibration"]) == (status_utils.GOOD, "", "")
    assert (row["twinning"], row["needed_twinning"]) == (status_utils.READY, "")


@pytest.mark.parametrize("change, words, twinning", [
    ({"laser_power_percent": 5}, "laser power in %", status_utils.NOT_READY),
    ({"laser_power_mW": None}, "laser power in mW", status_utils.NOT_READY),
    ({"integration_time_ms": None}, "exposure time", status_utils.NOT_READY),
    ({"overexposed": "YES"}, "not overexposed", status_utils.NOT_READY),
    ({"background": "BACKGROUND_NOT_SUBTRACTED"}, "background of TiPS_Ti", status_utils.USABLE),
])
def test_what_is_needed_for_twinning(change, words, twinning):
    df = pd.DataFrame([{**_row("TIPS_Ti", "OP1", laser_power_percent=p, laser_power_mW=p / 2), **change} for p in (5, 10, 20, 50, 100)])
    rows = df[df["background"] == "BACKGROUND_SUBTRACTED"]
    state, needs = status_utils.twinning_needs(df, rows, "good", "good", [LED])
    assert state == twinning and len(needs) == 1 and words in needs[0]
    assert status_utils.twinning_needs(df, rows, "good", "no certificate", [])[0] == status_utils.NOT_POSSIBLE


def test_measured_power_is_enough_for_twinning():
    df = pd.DataFrame([_row("TIPS_Ti", "OP1", laser_power_percent=None, laser_power_mW=p) for p in (5, 10, 20, 50, 100)])
    assert status_utils.twinning_needs(df, df, "good", "good", [LED]) == (status_utils.READY, [])


def test_relative_power_for_twinning():
    df = pd.DataFrame([_row("TIPS_Ti", "OP1", laser_power_percent=p, laser_power_mW=None) for p in (5, 10, 20, 50, 100)])
    state, needs = status_utils.twinning_needs(df, df, "good", "good", [LED], relative_power=True)
    assert state == status_utils.USABLE and needs == ["laser power in mW of TiPS_Ti"]


def test_too_few_powers_and_dark_spectra_for_twinning():
    df = pd.DataFrame([_row("TIPS_Ti", "OP1", laser_power_percent=p, laser_power_mW=p / 2) for p in (0, 5, 10, 20, 50)])
    assert status_utils.twinning_needs(df, df, "good", "good", [LED]) == (
        status_utils.USABLE, ["TiPS_Ti at 5 or more laser powers (now 4)"])
    assert status_utils.twinning_needs(df[:4], df[:4], "good", "good", [LED])[0] == status_utils.NOT_READY


def test_polystyrene_ratio_without_valid_intensities(monkeypatch):
    flat = Spectrum(x=X, y=np.zeros_like(X))
    monkeypatch.setattr(status_utils, "calibrate_sample", lambda *a: (flat, flat, flat))
    with np.errstate(invalid="raise", divide="raise"):
        ratios = status_utils.corrected_pst_ratio(pd.DataFrame([_row("PST", "OP1")]), None, None)
    assert np.isnan(ratios).all()


def test_optical_path_with_calibration_spectra_only():
    status = pd.DataFrame({"key": "A", "laser_wl": 532, "optical_path": ["OP1", "OP2"], "good": "", "problems": "", "needed_calibration": "x",
                           "overall": [status_utils.NOT_CALIBRATED, status_utils.REMARKS]})
    assert status_utils.mark_supporting(status)["overall"].tolist() == [status_utils.SUPPORTING, status_utils.REMARKS]


def test_skip_reason():
    config = {"templates": {"A": {"skip": {"calibration": "no Neon"}}, "B": {"skip": {"all": "old"}}, "C": {}}}
    assert [utils.get_skip_reason(config, k) for k in "ABC"] == ["no Neon", "old", None]
    assert utils.get_skip_reason(config, "A", "all") is None


def test_peak_position_with_few_points():
    x = np.arange(900.0, 1100.0, 5.2)
    y = np.random.default_rng(0).normal(0, .1, len(x)) + 100 * np.exp(-((x - 997) / 6) ** 2)
    assert status_utils.peak_position(Spectrum(x=x, y=y), 1001.4) == pytest.approx(997, abs=.7)
    assert status_utils.peak_position(Spectrum(x=x, y=y), 3054.3) is None


def _noisy(height, sigma=2.0, x=X):
    y = np.random.default_rng(3).normal(0, sigma, len(x)) + .01 * x + height * np.exp(-((x - 1001.4) / 5) ** 2)
    return Spectrum(x=x, y=y)


def test_noise_is_the_standard_deviation_in_the_flat_region():
    assert status_utils.noise_level(_noisy(1000)) == pytest.approx(2, rel=.1)
    assert status_utils.noise_level(_noisy(1000, x=np.arange(100., 1700., .5))) == pytest.approx(2, rel=.1)


@pytest.mark.parametrize("height, words", [(8, "signal to noise below 8"), (100, "above 8"), (1000, "above 100")])
def test_signal_to_noise_is_reported(height, words):
    row = status_utils.optical_path_status(pd.DataFrame([_row("PST", "OP1", spectrum=_noisy(height))]), 532, "OP1", [LED])
    assert row["snr_PST"] == pytest.approx(height / 2, abs=.1 * height + 3)
    assert words in row["problems" if height == 8 else "good"]


# --- choice and comparison of intensity standards ---

SRM = "NIST785_SRM2241"
NIR = "NIR785_EL0-9002A"


def _ycal(cert, extra=0.):
    """Model of a standard measured with a flat response, with an extra band if extra > 0."""
    certificate = CertificatesDict().get_certificates(wavelength=785)[cert]
    x = np.arange(*certificate.raman_shift, 2.)
    y = certificate.Y(x)
    return YCalibrationComponent(785, Spectrum(x=x, y=y / y.max() + extra * np.exp(-((x - 1555) / 150) ** 2)), certificate)


@pytest.mark.parametrize("value, expected", [
    (None, None), (SRM, SRM), ({"optical_paths": {"OP4": SRM}}, SRM), ({"optical_paths": {"OP3": SRM}}, None)])
def test_preferred_intensity_standard(value, expected):
    config = {"templates": {"A": {} if value is None else {"intensity_standard": value}}}
    assert utils.get_intensity_standard(config, "A", "OP4") == expected


@pytest.mark.parametrize("value, expected", [
    (None, "certificate"), ("log", "log"), ({"optical_paths": {"OP4": "log"}}, "log"),
    ({"optical_paths": {"OP3": "log"}}, "certificate")])
def test_fit_of_the_intensity_standard(value, expected):
    config = {"templates": {"A": {} if value is None else {"intensity_fit": value}}}
    assert utils.get_intensity_fit(config, "A", "OP4") == expected


def test_unknown_fit_of_the_intensity_standard_is_an_error():
    with pytest.raises(ValueError, match="intensity_fit"):
        utils.get_intensity_fit({"templates": {"A": {"intensity_fit": "logarithm"}}}, "A", "OP4")


@pytest.mark.parametrize("used, expected", [(None, [NIR, SRM]), (NIR, [NIR, SRM]), (SRM, [SRM, NIR])])
def test_the_used_standard_is_loaded_first(tmp_path, used, expected):
    for cert in (SRM, NIR):
        (tmp_path / f"ycalmodel_785_OP4_{cert}.pkl").write_bytes(pickle.dumps(cert))
    if used:
        pd.DataFrame([{"laser_wl": 785, "optical_path": op, "certificate": c, "used": (c == used) == (op == "OP4")}
                      for op in ("OP4", "OP3") for c in (SRM, NIR)]).to_csv(
                          tmp_path / utils.INTENSITY_STANDARDS_FILE, index=False)
    assert utils.load_ycalibration_models(785, "OP4", str(tmp_path)) == expected


def test_comparison_shows_the_standard_with_an_extra_band():
    df = pd.DataFrame([_row("PST", "OP4", laser_wl=785)])
    table = status_utils.compare_intensity_standards(
        df, Shift(2.0), {SRM: _ycal(SRM), NIR: _ycal(NIR, extra=3.)}).set_index("certificate")
    assert table.loc[SRM, "fit_deviation_percent"] < 1 < 5 < table.loc[NIR, "fit_deviation_percent"]
    assert set(table["model"]) == {"fitted curve"}
    assert table.loc[SRM, ["factor_640", "factor_2500"]].tolist() == pytest.approx([1, 1], abs=.05)
    assert table.loc[SRM, "pst_1602_1001_after"] == pytest.approx(table.loc[SRM, "pst_1602_1001_before"], rel=.05)


def test_comparison_of_an_interpolated_standard():
    """If the fit fails the model is not scaled to 1, there is no deviation to report."""
    model = _ycal(SRM)
    model.model = CustomPChipInterpolator(model.spe.x, 5000 * model.spe.y)
    table = status_utils.compare_intensity_standards(pd.DataFrame([_row("PST", "OP4")]), Shift(2.0), {SRM: model})
    assert table["model"].tolist() == ["interpolation"] and table["fit_deviation_percent"].isna().all()
    assert table.loc[0, "factor_640"] == pytest.approx(1, abs=.05)


def test_status_names_the_standard_used(monkeypatch):
    df = pd.DataFrame([_row(s, "OP4", laser_wl=785) for s in ("S0B", "PST", NIR, SRM)])
    monkeypatch.setattr(status_utils, "load_calibration_model", lambda *a: Shift(2.0))
    monkeypatch.setattr(status_utils, "load_ycalibration_models", lambda *a: [_ycal(SRM), _ycal(NIR)])
    row = status_utils.optical_path_status(df, 785, "OP4", [NIR, SRM], "x", "y")
    assert f"{NIR}, {SRM} (used)" in row.values()


def test_the_reference_bands_are_those_of_ramanchada2():
    assert set(status_utils.REFERENCES["CAL"]) <= set(rc2const.calcite_cwa)
    assert set(status_utils.REFERENCES["PST"]) <= set(rc2const.PST_RS_dict)
    assert status_utils.REFERENCES["CAL"] == [281.26, 711.95, 1085.91]
    assert set(status_utils.REFERENCES["APAP"]) <= set(rc2const.APAP_RS_dict)
    assert status_utils.REFERENCES["APAP"] == [390.9, 857.9, 1168.5, 1323.9, 1648.4, 2931.1]
    assert status_utils.REFERENCES["PST"] == [620.9, 1001.4, 1031.8, 1602.3, 3054.3]
    assert (status_utils.POLYSTYRENE, status_utils.PARACETAMOL) == (1001.4, 857.9)


TAGS = {"Neon": "Ne", "S0B": "S0N", "PST": "PS", "CAL": "sCal", "APAP": "APAP"}


def test_other_tags_are_renamed_to_the_standard_ones():
    df = pd.DataFrame({"sample": ["Ne", "S0N", "S0B", "PS_film", "SCAL", "APAP_tablet", "CAL", LED]})
    assert status_utils.standard_tags(df, TAGS)["sample"].tolist() == [
        "Neon", "S0B", "S0N", "PST_film", "CAL", "APAP_tablet", "unused CAL", LED]
    assert status_utils.standard_tags(df, {"PST": "PST", "TiPS_Ti": None}) is df


def test_the_tables_show_the_tags_of_the_configuration():
    titles = status_utils.sample_titles(TAGS)
    assert (titles["Neon"], titles["PST"], titles["CAL"], titles["APAP"]) == ("Ne", "PS", "sCal", "APAP")
    assert (titles["S0B"], titles["S0N"]) == ("S0N", "S0B")
    assert list(titles) == status_utils.SAMPLES and len(set(titles.values())) == len(titles)


def test_the_state_does_not_depend_on_the_tags():
    standard = pd.DataFrame([_row(s, "OP1") for s in ("Neon", "S0B", "S0N", "PST", "CAL", "APAP")])
    titles = status_utils.sample_titles(TAGS)
    other = status_utils.standard_tags(standard.assign(sample=standard["sample"].map(titles)), TAGS)
    states = [status_utils.optical_path_status(df, 532, "OP1", [LED]) for df in (standard, other)]
    assert repr(states[0]) == repr(states[1])


def test_units_are_those_of_the_configured_tag():
    units = status_utils.units_of({"templates": {"A": {"units": {"neon": "nm", "scal": "pixel"}}}}, "A", TAGS)
    assert (units("Neon"), units("CAL"), units("PST")) == ("nm", "pixel", "cm-1")


def test_the_texts_use_the_tags_of_the_configuration():
    df = pd.DataFrame([_row("S0B", "OP1")])
    row = status_utils.optical_path_status(df, 532, "OP1", [LED], titles=status_utils.sample_titles(TAGS))
    assert "no wavenumber calibration: no usable Ne" in row["problems"]
    for tag in ("sCal", "PS"):
        assert tag in row["needed_calibration"]
