"""Verification of the calibration on PST/CAL/silicon: settings come from the config only."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np  # noqa: E402
import utils  # noqa: E402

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
