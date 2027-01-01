"""spectraframe_load.py with intensity_units and trim_axes set in config_pipeline.json.

HDR merge (spectraframe_load.py) and twinning divide by integration_time_ms, so
the load stage has to hand them counts whatever the participant delivered. The
stage is a Ploomber notebook-script and is executed with injected parameters.
"""
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from ramanchada2.spectrum import Spectrum  # noqa: E402

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

import utils  # noqa: E402

X = np.arange(100.0, 2000.0, 1.0)
ADC_MAX = 60000.0


def _line(x0, rate):
    return rate * np.exp(-((X - x0) / 4) ** 2)


# counts per second: a strong line that saturates the long exposure, and a weak one
RATE = _line(600, 20000) + _line(1500, 300)
DARK = 50.0
TIMES = {"short": 1000, "long": 10000}


def _write_data(folder, units):
    """Two neon exposures of the same lamp, each with its background."""
    rows = []

    def add(name, background, time_ms, counts):
        y = counts / (time_ms / 1000) if units == "cps" else counts
        np.savetxt(folder / f"{name}.txt", np.column_stack([X, y]), fmt="%.6f")
        rows.append({"sample": "Neon", "measurement": len(rows), "file_name": str(folder / f"{name}.txt"),
                     "background": background, "overexposed": "NO", "optical_path": "OP1",
                     "laser_wl": 532, "integration_time_ms": time_ms, "laser_power_mW": .001 * (len(rows) // 2 + 1),
                     "exposure": name.split("_")[0]})

    for name, time_ms in TIMES.items():
        seconds = time_ms / 1000
        add(name, "BACKGROUND_NOT_SUBTRACTED", time_ms,
            np.minimum((RATE + DARK) * seconds, ADC_MAX))
        add(f"{name}_bkg", "BACKGROUND_ONLY", time_ms, np.full_like(X, DARK * seconds))
    return pd.DataFrame(rows)


@pytest.fixture
def load_stage(tmp_path, monkeypatch):
    def _run(delivered, configured=None, neon_tag="Neon", **options):
        folder = tmp_path / f"{delivered}_{configured}_{neon_tag}"
        folder.mkdir()
        rows = _write_data(folder, delivered).assign(sample=neon_tag)
        monkeypatch.setattr(utils, "read_template", lambda *args, **kwargs: rows)
        entry = {"template": "t.xlsx", "path": ".", "exclude_cols": [
            "measurement", "file_name", "background", "source", "overexposed"], **options}
        if configured:
            entry["intensity_units"] = configured
        (folder / "config.json").write_text(json.dumps({"templates": {"KEY": entry}}))
        injected = {
            "product": {name: str(folder / "out" / f"load.{name}") for name in ("h5", "xlsx")},
            "config_templates": "config.json", "config_root": str(folder), "key": "KEY", "neon_tag": neon_tag,
        }
        head, body = (SRC / "spectraframe_load.py").read_text(encoding="utf-8").split("\n# -\n", 1)
        exec(compile(f"{head}\nglobals().update(_injected)\n{body}", "spectraframe_load.py", "exec"),
             {"__name__": "load_stage", "_injected": injected})
        df = pd.read_hdf(injected["product"]["h5"], key="templates_read")
        # full paths only in the .h5, the next tasks need them; the workbook is released
        table = pd.read_excel(injected["product"]["xlsx"])
        assert len(table) == len(df) and "short.txt" in set(table["file_name"])
        assert "short.txt" in " ".join(table["spectrum"].astype(str))
        assert not table.astype(str).apply(lambda column: column.str.contains(folder.name, regex=False)).values.any()
        return df.loc[df["background"] == "BACKGROUND_SUBTRACTED"]

    return _run


def _hdr(df):
    (spe,) = df.loc[df["overexposed"] == "HDR_MERGE", "spectrum"]
    return spe


def _line_ratio(spe):
    return spe.y[np.argmin(abs(X - 600))] / spe.y[np.argmin(abs(X - 1500))]


def test_counts_and_cps_give_the_same_spectra_and_hdr_merge(load_stage):
    counts, cps = load_stage("counts"), load_stage("cps", "cps")
    assert len(counts) == len(cps) == 3  # two exposures and their HDR merge
    for a, b in zip(counts["spectrum"], cps["spectrum"]):
        np.testing.assert_allclose(a.y, b.y, rtol=1e-3, atol=1e-3)
    assert _line_ratio(_hdr(cps)) == pytest.approx(20000 / 300, rel=0.01)


def test_undeclared_cps_distorts_the_hdr_merge(load_stage):
    """The reason for the setting: the merge divides by the time a second time."""
    ratio = _line_ratio(_hdr(load_stage("cps")))
    assert ratio == pytest.approx(10 * 20000 / 300, rel=0.01)


def test_units_default_to_counts_and_a_typo_is_an_error():
    def units(**entry):
        return utils.get_config_intensity_units({"templates": {"KEY": entry}}, "KEY")

    assert units() == "counts"
    assert units(intensity_units="cps") == "cps"
    with pytest.raises(ValueError, match="KEY.*CPS"):
        units(intensity_units="CPS")


@pytest.mark.parametrize("time_ms, factor", [(12000, 12), ("500", 0.5), (np.nan, 1), (0, 1)])
def test_conversion_needs_an_integration_time(time_ms, factor):
    row = {"spectrum": Spectrum(x=X, y=RATE), "integration_time_ms": time_ms, "file_name": "a.txt"}
    np.testing.assert_allclose(utils.intensity_to_counts(row).y, RATE * factor)


def test_rows_without_a_spectrum_are_kept():
    assert utils.intensity_to_counts({"spectrum": None, "integration_time_ms": 1, "file_name": "a"}) is None


def test_trim_axes_is_applied_at_load_and_before_the_hdr_merge(load_stage):
    trimmed = load_stage("counts", preprocess={"trim_axes": {"boundaries": [400, 1800]}})
    assert len(trimmed) == 3
    for spe in trimmed["spectrum"]:
        assert spe.x.min() >= 400 and spe.x.max() <= 1800 and len(spe.x) > 1390


@pytest.mark.parametrize("trim, sample, units, expected", [
    ({"boundaries": [400, 1800]}, "S0B", {}, (400, 1800)),
    ({"optical_paths": {"OP1": [500, 1500]}}, "S0B", {}, (500, 1500)),
    ({"boundaries": [400, 1800], "optical_paths": {"OP1": [500, 1500]}}, "S0B", {}, (500, 1500)),
    ({"optical_paths": {"OP2": [500, 1500]}}, "S0B", {}, (100, 1999)),
    ({"boundaries": [400, 1800]}, "Neon", {"neon": "nm"}, (100, 1999)),
    ({"boundaries": {"neon": [400, 1800]}}, "Neon", {}, (400, 1800)),
    ({"boundaries": {"neon": [400, 1800]}}, "TiPS_Ti", {}, (100, 1999)),
    ({"optical_paths": {"OP1": {"neon": [500, 1500]}}}, "Neon", {}, (500, 1500)),
    ({"boundaries": [400, 1800], "optical_paths": {"OP1": {"neon": [500, 1500]}}}, "S0B", {}, (100, 1999)),
])
def test_trim_range_per_sample_and_optical_path(trim, sample, units, expected):
    row = {"spectrum": Spectrum(x=X, y=RATE), "optical_path": "OP1", "sample": sample}
    x = utils.trim_axes(row, {"preprocess": {"trim_axes": trim}, "units": units}).x
    assert (x.min(), x.max()) == pytest.approx(expected, abs=1)


def test_empty_rows_between_samples_are_ignored(tmp_path):
    columns = [f"c{i}" for i in range(13)]
    files = pd.DataFrame([["Neon", 1, "a.txt", "Background_Only", "NO", "OP1"] + [None] * 7,
                          [None] * 13,
                          ["S0B", 2, " b.txt", "Background_Only", "NO", "OP1"] + [None] * 7], columns=columns)
    front = [["Organisation", "ORG"] + [None] * 5 + ["STUDY"] + [None] * 4] + [[None] * 12] * 3
    front += [[f"h{i}" for i in range(12)], ["OP1", "make", "model", 785] + [None] * 8]
    with pd.ExcelWriter(tmp_path / "t.xlsx") as xls:
        files.to_excel(xls, sheet_name="Files sheet", index=False)
        pd.DataFrame(front).to_excel(xls, sheet_name="Front sheet", index=False, header=False)
    df = utils.read_template(tmp_path / "t.xlsx", path_spectra="data")
    assert [Path(f).name for f in df["file_name"]] == ["a.txt", "b.txt"]
    assert list(df["laser_wl"]) == [785, 785] and list(df["provider"]) == ["ORG", "ORG"]


def test_skipped_files_are_not_merged(load_stage):
    df = load_stage("counts", skip_files=["long.txt", "long_bkg.txt"])
    assert [Path(f).name for f in df["file_name"]] == ["short.txt"]
    assert "HDR_MERGE" not in set(df["overexposed"])


def test_check_files_finds_mistyped_missing_and_repeated_names(tmp_path):
    for name in ("PST_1_OP1.txt", "CAL_1_OP1.txt", "S0B_l_OP1.txt", "skipped.txt", "photo.jpg"):
        (tmp_path / name).write_text("")
    names = ["PST_1_OP1.txt", "PST_1_OP1.txt", "CAL_1_OP1.txt", "S0B_1_OP1.txt", "TiPS_Ti_40mW.txt"]
    df = pd.DataFrame({"file_name": [str(tmp_path / n) for n in names], "sample": "s", "measurement": range(5),
                       "background": "BACKGROUND_ONLY", "optical_path": ["OP1", "OP1", "OP2", "OP1", "OP1"]})
    problems, unlisted = utils.check_files(df, str(tmp_path), ["skipped.txt"])
    assert problems["problem"].tolist() == ["in 2 rows", "in 2 rows", "OP1 in the name", "not found", "not found"]
    assert problems["similar_file"].tolist() == ["", "", "", "S0B_l_OP1.txt", ""]
    assert unlisted == ["S0B_l_OP1.txt"]


def test_merge_can_be_switched_off(load_stage):
    assert "HDR_MERGE" not in set(load_stage("counts", merge_repeats=False)["overexposed"])


@pytest.mark.parametrize("offset", [0., -40.])
def test_enlighten_file_is_read_from_the_processed_column(tmp_path, offset):
    """Regression test for ramanchada2 #257/#258: rows of unused pixels hid the header, the pixels were read as intensity."""
    x = 80 + 1.55 * np.arange(1960)
    y = 5000 * np.exp(-((x - 1085.9) / 5) ** 2) + offset
    lines = ["ENLIGHTEN Version,4.1.16", "Model,WP-785", "", "Pixel,Wavelength,Wavenumber,Processed", "0,784.94,-4.12,NA"]
    lines += [f"{i + 40},{1e7 / (1e7 / 785 - a):.2f},{a:.2f},{b:.2f}" for i, (a, b) in enumerate(zip(x, y))]
    path = tmp_path / "calcite.csv"
    path.write_text("\n".join(lines) + "\n")
    spe = utils.load_spectrum(str(path))
    assert spe.x[np.argmax(spe.y)] == pytest.approx(1085.9, abs=1)
    assert spe.y.max() == pytest.approx(5000 + offset, rel=.02)
    assert utils.load_spectrum_df({"file_name": str(path)}).y.max() == spe.y.max()


def test_other_files_are_read_by_ramanchada2(tmp_path):
    path = tmp_path / "s.csv"
    np.savetxt(path, np.column_stack([X, RATE]), fmt="%.4f", delimiter=",", header="Raman_shift,Intensity", comments="")
    np.testing.assert_allclose(utils.load_spectrum(str(path)).y, Spectrum.from_local_file(str(path)).y)


def test_another_neon_tag_is_merged_like_neon(load_stage):
    """The exposures have different laser powers: only for lamps they are repeats of one spectrum."""
    assert np.allclose(_hdr(load_stage("counts", neon_tag="Discharge")).y, _hdr(load_stage("counts")).y)


def test_the_neon_settings_apply_to_another_neon_tag():
    entry = {"units": {"neon": "nm", "pst": "cm-1"}, "preprocess": {"trim_axes": {
        "boundaries": {"neon": [400, 1800]}, "optical_paths": {"OP2": {"neon": [500, 1500]}, "OP3": [1, 2]}}}}
    config = utils.with_neon_tag(entry, "Discharge")
    assert (utils.get_xunit("Discharge", config), utils.get_xunit("PST", config)) == ("nm", "cm-1")
    assert [utils.get_boundaries("Discharge", op, config) for op in ("OP1", "OP2", "OP3")] == [[400, 1800], [500, 1500], [1, 2]]
    assert utils.with_neon_tag(entry, "Neon")["units"] == entry["units"] and "discharge" not in entry["units"]
    assert utils.get_boundaries("Discharge", "OP1", utils.with_neon_tag({}, "Discharge")) is None


def test_witec_export_is_read(tmp_path):
    path = tmp_path / "Scan (Total Average).txt"
    path.write_text("//Exported ASCII-File\n[Header]\nFileName = C:\\a b\\c.wip\nSizeX = 1\n\n[Data]\n"
                    "X-Axis\tScan (Total Average)\nrel. 1/cm\tCCD cts\n-3.1E+02\t 7.2E+02\n1.0E+02\t 7.3E+02\n")
    spe = utils.load_spectrum(str(path))
    np.testing.assert_allclose([spe.x, spe.y], [[-310, 100], [720, 730]])
