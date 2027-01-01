"""spectraframe_calibrate.py at laser wavelengths ramanchada2 has no Ne lines for.

ramanchada2 selects Ne reference lines for 514, 532, 633 and 785 nm; utils.py adds
660 nm. Any other wavelength (e.g. 1064 nm) is skipped, and must not stop the
other optical paths from being calibrated.
"""
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
import ramanchada2.misc.constants as rc2const  # noqa: E402
from ramanchada2.misc.utils.ramanshift_to_wavelength import abs_nm_to_shift_cm_1  # noqa: E402
from ramanchada2.spectrum import Spectrum  # noqa: E402

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

import utils  # noqa: E402

X = np.arange(100.0, 2000.0, 2.0)
OFFSET = 3.0  # cm-1, error of the simulated wavenumber axis


def _spectrum(lines):
    y = np.random.default_rng(1).normal(10, 0.5, len(X))
    for x0, height in lines.items():
        y += height * np.exp(-((X - x0) / 5) ** 2)
    return Spectrum(x=X, y=y)


def _neon(laser_wl):
    return _spectrum({abs_nm_to_shift_cm_1(nm, laser_wl) + OFFSET: 300 for nm in rc2const.NEON_WL[660]})


def test_660_is_calibrated_and_an_unsupported_wavelength_is_skipped(tmp_path):
    assert 1064 not in rc2const.NEON_WL, "use another unsupported wavelength in this test"
    neon = _neon(660)
    silicon = _spectrum({520.45 + OFFSET: 1000})
    rows = [{"sample": tag, "spectrum": spe, "laser_wl": wl, "optical_path": op,
             "background": "BACKGROUND_SUBTRACTED", "overexposed": "NO"}
            for op, wl in (("OP1", 1064), ("OP2", 660))
            for tag, spe in (("Neon", neon), ("S0B", silicon))]
    rows.append(dict(rows[1], optical_path="OP0", laser_wl=532))  # no neon, skipped too
    h5 = tmp_path / "load.h5"
    pd.DataFrame(rows).to_hdf(h5, key="templates_read")
    (tmp_path / "config.json").write_text(json.dumps({"templates": {"KEY": {}}}))
    product = {"nb": str(tmp_path / "cal.html"), "calmodels": str(tmp_path / "calmodels"),
               "matched_peaks": str(tmp_path / "matched_peaks.csv")}
    injected = {
        "product": product, "upstream": {"spectraframe_*": {"spectraframe_KEY": {"h5": str(h5)}}},
        "config_templates": "config.json", "config_root": str(tmp_path), "key": "KEY",
        "neon_tag": "Neon", "si_tag": "S0B", "pst_tag": "PST", "apap_tag": "APAP",
        "calcite_tag": "CAL", "fit_neon_peaks": False, "match_mode": "qargmin2d",
        "interpolator": "poly", "test_offset": 0,
    }
    head, body = (SRC / "spectraframe_calibrate.py").read_text(encoding="utf-8").split("\n# -\n", 1)
    exec(compile(f"{head}\nglobals().update(_injected)\n{body}", "spectraframe_calibrate.py", "exec"),
         {"__name__": "calibrate_stage", "_injected": injected})

    models = {p.name for p in Path(product["calmodels"]).glob("*.pkl")}
    assert models == {"calmodel_660_OP2.pkl"}
    assert set(pd.read_csv(product["matched_peaks"])["laser_wl"]) == {660}
    calmodel = utils.load_calibration_model(660, "OP2", product["calmodels"])
    calibrated = calmodel.apply_calibration_x(silicon, spe_units="cm-1")
    assert calibrated.x[np.argmax(calibrated.y)] == pytest.approx(520.45, abs=2)  # 2 cm-1 grid


def test_excluded_neon_lines_come_from_the_config_and_ramanchada2_leaves_them_out():
    from ramanchada2.protocols.calibration.xcalibration import exclude_reference_lines
    config = {"templates": {"SET": {"neon_exclude": [811.85, 878.38]}, "EMPTY": {"neon_exclude": []}}}
    assert utils.get_neon_exclude(config, "OTHER") is None
    assert utils.get_neon_exclude(config, "EMPTY") is None
    exclude = utils.get_neon_exclude(config, "SET")
    full = rc2const.NEON_WL[785]
    lines = exclude_reference_lines(full, exclude, "nm", 785)
    assert {round(nm, 2) for nm in set(full) - set(lines)} == {811.85, 878.38}
    assert len(rc2const.NEON_WL[785]) == len(lines) + 2  # the library list is not changed


def test_660_nm_lines_are_in_ramanchada2():
    assert 660 in rc2const.NEON_WL and len(rc2const.NEON_WL[660]) > 10


def test_one_default_window_for_all_samples_and_the_config_overrides_it():
    config = {"templates": {"SET": {"find_kw": {"ne": {"wlen": 10, "width": 2}}}}}
    assert utils.get_config_findkw(config, "OTHER", "ne") == {"wlen": 50, "width": 1}
    assert utils.get_config_findkw(config, "OTHER", "si") == {"wlen": 50, "width": 1}
    assert utils.get_config_findkw(config, "SET", "ne") == {"wlen": 10, "width": 2}


def test_noise_threshold_can_be_set():
    config = {"templates": {"SET": {"prominence_coeff": {"ne": 30}}}}
    assert utils.get_config_prominence_coeff(config, "OTHER") == 3
    assert utils.get_config_prominence_coeff(config, "SET") == 30
    assert utils.get_config_prominence_coeff(config, "SET", "si") == 3
