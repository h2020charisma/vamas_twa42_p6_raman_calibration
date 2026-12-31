"""Verification of the calibration on PST/CAL/silicon: settings come from the config only."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import ramanchada2.misc.constants as rc2const  # noqa: E402
from ramanchada2.spectrum import Spectrum  # noqa: E402
import utils  # noqa: E402
from calibration_plots import LASER_COMPARISON  # noqa: E402

CONFIG = {"templates": {
    "P6_0401": {"prominence_coeff": {"ne": 30, "si": 30}, "max_match_distance": 10},
    "P6_0101": {"prominence_coeff": {"pst": 5}, "find_kw": {"pst": {"wlen": 100, "width": 2}}},
    "P6_0201": {},
}}


def test_find_kw_is_the_config_of_the_tag_or_empty():
    assert utils.get_verify_find_kw(CONFIG, "P6_0101", "PST") == {"wlen": 100, "width": 2}
    assert utils.get_verify_find_kw(CONFIG, "P6_0401", "PST") == {}
    assert utils.get_verify_find_kw(CONFIG, "P6_0201", "CAL") == {}


def test_find_kw_is_a_copy():
    utils.get_verify_find_kw(CONFIG, "P6_0101", "PST")["wlen"] = 1
    assert CONFIG["templates"]["P6_0101"]["find_kw"]["pst"]["wlen"] == 100


def test_silicon_is_verified_with_the_peak_options_of_the_calibration():
    config = {"templates": {"A": {"find_kw": {"si": {"wlen": 30, "width": 2}}}, "B": {}}}
    for key in ("A", "B"):
        for tag in utils.SILICON_TAGS:
            assert utils.get_verify_find_kw(config, key, tag) == utils.get_config_findkw(config, key, "si")
    utils.get_config_findkw(config, "A", "si")["prominence"] = 5  # as the callers do
    assert "prominence" not in utils.get_verify_find_kw(config, "A", "S0B")


def test_si_window_from_the_config():
    import pytest
    config = {"templates": {"A": {"si_window": 100}, "B": {"si_window": {"optical_paths": {"OP1": 100}}},
                            "C": {"si_window": 0}}}
    wide, default = pytest.approx((420.45, 620.45)), pytest.approx((470.45, 570.45))
    assert utils.get_si_window(config, "A", "OP2") == wide
    assert utils.get_si_window(config, "B", "OP1") == wide
    assert utils.get_si_window(config, "B", "OP2") == default
    assert utils.get_si_window(config, "unknown", "OP1") == default
    with pytest.raises(ValueError, match="si_window"):
        utils.get_si_window(config, "C", "OP1")


def test_trim_sample_uses_the_window_for_silicon_only():
    from ramanchada2.spectrum import Spectrum
    x = np.arange(100.0, 1000.0)
    spe = Spectrum(x=x, y=np.ones_like(x))
    ends = {tag: utils.trim_sample(spe, tag, (200, 900), si_window=(420.45, 620.45)).x[[0, -1]].tolist()
            for tag in ("S0B", "PST")}
    assert np.allclose(ends["S0B"], (420.45, 620.45), atol=2)
    assert ends["PST"][0] < 202 and ends["PST"][1] > 898
    assert np.allclose(utils.trim_sample(spe, "S0B").x[[0, -1]], (470.45, 570.45), atol=2)


def test_prominence_coeff_of_the_tag_silicon_tags_use_si():
    assert utils.get_verify_prominence_coeff(CONFIG, "P6_0101", "PST") == 5
    for tag in ("Si", "S0B", "S0N"):
        assert utils.get_verify_prominence_coeff(CONFIG, "P6_0401", tag) == 30
    assert utils.get_verify_prominence_coeff(CONFIG, "P6_0401", "PST") == 3  # existing default of the helper


def test_max_match_distance_from_config_default_10_null_for_no_bound():
    config = {"templates": {"A": {"max_match_distance": 3}, "B": {"max_match_distance": None}, "C": {}}}
    assert utils.get_max_match_distance(config, "A") == 3
    assert utils.get_max_match_distance(config, "B") is None
    assert utils.get_max_match_distance(config, "C") == 10
    assert utils.get_max_match_distance(config, "unknown") == 10


def test_all_silicon_tags_share_the_si_settings():
    for tag in utils.SILICON_TAGS:
        assert utils.verify_config_tag(tag) == "si"
    assert set(utils.SILICON_TAGS) == {"Si", "S0B", "S0N", "S0P", "S1N"}


def test_si_peak_label_has_skew_and_its_error():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ramanchada2.spectrum import Spectrum
    x = np.linspace(470, 570, 200)
    y = 1000 * np.exp(-((x - 520.45) / 3) ** 2 / 2) + np.random.default_rng(0).normal(0, 2, x.size)
    spe = Spectrum(x=x, y=y)
    fitres, _ = utils.find_peaks(spe, profile="Pearson4", find_kw={"wlen": 50, "width": 1}, prominence_coeff=10)
    fig, ax = plt.subplots()
    utils.plot_si_peak(spe, spe, fitres, ax=ax)
    labels = [t.get_text() for t in ax.get_legend().get_texts()]
    assert any("skew" in t and "±" in t for t in labels), labels


def test_si_profile_of_the_participant():
    import pytest
    config = {"templates": {"A": {"si_profile": "Gaussian"}, "B": {}, "C": {"si_profile": "gauss"}}}
    assert utils.get_config_si_profile(config, "A") == "Gaussian"
    assert utils.get_config_si_profile(config, "B") == "Pearson4"
    with pytest.raises(ValueError, match="si_profile"):
        utils.get_config_si_profile(config, "C")


def test_si_plot_names_the_fitted_profile_and_covers_the_peak():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ramanchada2.spectrum import Spectrum
    x = np.linspace(470, 570, 200)
    y = 1000 * np.exp(-((x - 520.45) / 3) ** 2 / 2) + np.random.default_rng(0).normal(0, 2, x.size)
    spe = Spectrum(x=x, y=y)
    for profile in ("Pearson4", "Gaussian"):
        fitres, _ = utils.find_peaks(spe, profile=profile, find_kw={"wlen": 50, "width": 1}, prominence_coeff=10)
        fig, ax = plt.subplots()
        utils.plot_si_peak(spe, spe, fitres, ax=ax)
        labels = [t.get_text() for t in ax.get_legend().get_texts()]
        assert f"Si fit ({profile})" in labels
        assert any(t.startswith("Si peak 520.4") for t in labels), labels
        line = fig.axes[1].lines[0]
        assert line.get_xdata().min() < 515 and line.get_xdata().max() > 526
        plt.close(fig)


def test_plot_si_peak_without_a_fitted_peak():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ramanchada2.spectrum import Spectrum
    x = np.linspace(470, 570, 200)
    y = 1000 * np.exp(-((x - 520.45) / 3) ** 2 / 2) + np.random.default_rng(0).normal(0, 2, x.size)
    spe = Spectrum(x=x, y=y)
    fitres, _ = utils.find_peaks(spe, profile="Pearson4", find_kw={"wlen": 50, "width": 1}, prominence_coeff=1e6)
    assert len(fitres) == 0
    fig, ax = plt.subplots()
    utils.plot_si_peak(spe, spe, fitres, ax=ax)
    labels = [t.get_text() for t in ax.get_legend().get_texts()]
    assert "Si original" in labels and "Si calibrated" in labels
    assert not any(t.startswith("Si peak") for t in labels), labels


def _part_of_the_stage(start, end, **names):
    """Run a part of calibration_verify.py with the given globals."""
    source = (Path(utils.__file__).parent / "calibration_verify.py").read_text(encoding="utf-8")
    exec(source[source.index(start):source.index(end)], names)
    return names


def test_the_reference_bands_follow_the_tags_of_the_configuration():
    names = _part_of_the_stage("SI_CM1 =", "def get_profile", rc2const=rc2const, silicon=utils.SILICON_TAGS,
                               pst_tag="PS", calcite_tag="CALCITE")
    find = names["get_reference_peaks"]
    assert find("PS") == names["PST_CM1"] and find("CALCITE") == rc2const.calcite_cwa_dict
    assert find("S0B") == {520.45: 1}
    assert find("APAP") is None and find("PST") is None


def _laser_section(mode, laser_spectra):
    text, figures, tables, log = [], [], [], []
    _part_of_the_stage(
        "laser_samples =", 'toc_heading(f"Comparison of spectra before', mode=mode, laser_spectra=laser_spectra,
        pst_tag="PS", validation_tag="PARA", calcite_tag="CALCITE", LASER_COMPARISON=LASER_COMPARISON,
        toc_heading=lambda title, h="h3": text.append(title), display=tables.append,
        plt=SimpleNamespace(show=lambda: None, gcf=lambda: None),
        figures=SimpleNamespace(save=lambda *args, **columns: None), logger=SimpleNamespace(warning=log.append, exception=log.append),
        plot_laser_comparison=lambda spectra, role, tag: figures.append((role, tag)),
        laser_band_areas=lambda spectra, role: pd.DataFrame({"after": [1.0]}))
    return text, figures, tables, log


def test_the_lasers_are_compared_for_the_tags_of_the_configuration():
    both = [(532, None, None), (785, None, None)]
    text, figures, tables, log = _laser_section("xy", {"PS": both, "PARA": both[:1], "S0B": both})
    assert figures == [("pst_tag", "PS")] and len(tables) == 1
    # a sample that can not be compared is reported, not left out
    assert any("only 532 nm spectra with the tag PARA (apap_tag)" in line for line in text)
    assert any("no spectra with the tag CALCITE (calcite_tag)" in line for line in text)
    assert len(log) == 2


def test_no_laser_comparison_without_intensity_correction():
    assert _laser_section("x", {}) == ([], [], [], [])


def test_the_si_tag_and_configured_tags_are_silicon(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"silicon_tags": ["S2B"], "templates": {"A": {"find_kw": {"si": {"wlen": 30}}}}}')
    config = utils.load_config(path, si_tag="SiliconX")
    x = np.arange(100.0, 1000.0)
    for tag in ("S0B", "S2B", "SiliconX"):
        assert utils.get_verify_find_kw(config, "A", tag) == {"wlen": 30}
        assert utils.units_tag(config, tag, "Neon") == "si"
        assert utils.trim_sample(Spectrum(x=x, y=x), tag, silicon=utils.silicon_tags(config)).x.max() < 580
    assert "S2B" not in utils.SILICON_TAGS and "SiliconX" not in utils.silicon_tags(CONFIG)


def test_the_units_of_neon_are_found_by_its_tag():
    config = {"templates": {"A": {"units": {"neon": "nm", "pst": "pixel"}}}}
    units = {tag: utils.get_config_units(config, "A", utils.units_tag(config, tag, "NeLamp"))
             for tag in ("NeLamp", "PST", "S0B")}
    assert units == {"NeLamp": "nm", "PST": "pixel", "S0B": "cm-1"}
