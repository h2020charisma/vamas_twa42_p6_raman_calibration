"""Status table, reuse of intensity standards and skip flags."""
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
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
    for text in ("intensity standard", "background of calcite", "lost.txt", "Neon, silicon S0N, paracetamol"):
        assert text in row["needed_calibration"]
    assert "TiPS TiO2 at 5 or more" in row["needed_twinning"]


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
    ({"background": "BACKGROUND_NOT_SUBTRACTED"}, "background of TiPS TiO2", status_utils.USABLE),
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


def test_too_few_powers_and_dark_spectra_for_twinning():
    df = pd.DataFrame([_row("TIPS_Ti", "OP1", laser_power_percent=p, laser_power_mW=p / 2) for p in (0, 5, 10, 20, 50)])
    assert status_utils.twinning_needs(df, df, "good", "good", [LED]) == (
        status_utils.USABLE, ["TiPS TiO2 at 5 or more laser powers (now 4)"])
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
