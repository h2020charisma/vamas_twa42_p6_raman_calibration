"""Status table, reuse of intensity standards and skip flags."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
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
            "instrument_model": "C", "laser_power_percent": 1, "laser_power_mW": 1, "spectrum": Spectrum(x=X, y=y), **kw}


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
        assert text in row["missing"]


def test_good_row(monkeypatch, tmp_path):
    samples = [s for s in status_utils.SAMPLES if s != "TiPS_Ti"]
    df = pd.DataFrame([_row(s, "OP1") for s in samples] + [_row("TIPS_Ti", "OP1", laser_power_percent=p) for p in (1, 10)]
                      + [_row(LED, "OP1")])
    df = pd.concat([df, df.assign(background="BACKGROUND_NOT_SUBTRACTED")], ignore_index=True)
    monkeypatch.setattr(status_utils, "load_calibration_model", lambda *a: Shift(2.0))
    monkeypatch.setattr(status_utils, "load_ycalibration_models", lambda *a: ["model"])
    monkeypatch.setattr(status_utils, "corrected_pst_ratio", lambda *a: (.2, .3))
    resolution = {"spectral_resolution": 2., "calcite_center": 1086., "within_cwa_boundary": True,
                  "max_neon_fwhm_nm": .2, "sres_plausible": True, "uniform_grid": False}
    row = status_utils.optical_path_status(df, 532, "OP1", [LED], "x", "y", resolution)
    assert (row["overall"], row["problems"], row["missing"]) == (status_utils.GOOD, "", "")


def test_optical_path_with_calibration_spectra_only():
    status = pd.DataFrame({"key": "A", "laser_wl": 532, "optical_path": ["OP1", "OP2"], "good": "", "problems": "", "missing": "x",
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
