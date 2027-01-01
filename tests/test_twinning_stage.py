"""Runs the src/twinning.py stage itself on small synthetic upstream products.

The stage is a Ploomber notebook-script, so it is executed the way Ploomber does
it: injected parameters override the "parameters" cell. Every declared product
must exist afterwards, otherwise Ploomber fails the build.
"""
import json
import pickle
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
import yaml  # noqa: E402
from ramanchada2.protocols.calibration.ycalibration import (  # noqa: E402
    YCalibrationCertificate, YCalibrationComponent)
from ramanchada2.spectrum import Spectrum  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path[:0] = [str(SRC), str(ROOT / "tests")]

import release_inputs  # noqa: E402
import twinning_utils  # noqa: E402
import utils  # noqa: E402
from test_twinning import POWERS, TARGET_CF, make_frame  # noqa: E402

PIPELINE = SRC / "pipeline.twinning.yaml"
ENV_EXAMPLE = SRC / "env.twinning.example.yaml"
PRODUCTS = {"nb": "twinning.html", "results": "twinning_results.csv",
            "results_xlsx": "twinning_results.xlsx", "plots": "plots",
            "h5": "twinning_harmonized.h5"}


class _IdentityCalmodel:
    def apply_calibration_x(self, spe, spe_units=None):
        return spe


CERT = "NIST532_SRM2242a"
X = np.arange(0.0, 4100.0, 2.0)


def _response(key, x):
    """Spectral sensitivity: flat for the reference, falling for the twinned."""
    return np.ones_like(x) if key == "REF" else np.exp(-x / 1500)


def _with_response(key, spe):
    return Spectrum(x=spe.x, y=spe.y * _response(key, spe.x))


def _write_ycalmodel(folder, key):
    """What spectraframe_ycalibrate.py saves: the measured standard and its certificate."""
    cert = YCalibrationCertificate.load(532, CERT)
    measured = Spectrum(x=X, y=cert.Y(X) * _response(key, X))
    folder.mkdir(exist_ok=True)
    with open(folder / f"ycalmodel_532_OP1_{CERT}.pkl", "wb") as f:
        # pchip: the default model can only represent responses of the certificate's
        # own functional form, which is not what these tests are about
        pickle.dump(YCalibrationComponent(532, measured, cert, model_method="pchip"), f)
    return {"ycalmodels": str(folder)}


def _write_upstream(folder, key, slope, powers, laser_wl=532, response=False):
    df = pd.DataFrame(make_frame(key, slope, powers))
    # a second sample, measured at one power, and a dark frame filed as 0 %
    other = df.loc[df["laser_power_percent"] == powers[-1]].assign(sample="PST")
    dark = df.iloc[[0]].assign(laser_power_percent=0.0, laser_power_mW=0.0)
    df = pd.concat([df, other, dark], ignore_index=True).rename(
        columns={"time_ms": "integration_time_ms"})
    if response:
        df["spectrum"] = [_with_response(key, spe) for spe in df["spectrum"]]
    if key == "TWN":
        df["sample"] = df["sample"].replace("TiPS_Ti", "TIPS_Ti")
    df["laser_wl"] = laser_wl
    df = df.assign(overexposed="NO", background="BACKGROUND_SUBTRACTED",
                   instrument_make="Make", instrument_model="Model")
    h5 = folder / f"{key}.h5"
    df.to_hdf(h5, key="templates_read")
    return {"h5": str(h5)}


@pytest.fixture
def run_stage(tmp_path, monkeypatch):
    monkeypatch.setattr(twinning_utils, "load_calibration_model",
                        lambda *args: _IdentityCalmodel())

    def _run(twin_powers, twin_wl=532, response=False, ycalmodels=True, **params):
        (tmp_path / "config.json").write_text(json.dumps({"templates": {}}))
        out = tmp_path / "output" / "twinning"  # deliberately not created
        product = {name: str(out / filename) for name, filename in PRODUCTS.items()}
        calibration = {
            "spectraframe_*": {
                "spectraframe_REF": _write_upstream(
                    tmp_path, "REF", 1.0, POWERS, response=response),
                "spectraframe_TWN": _write_upstream(
                    tmp_path, "TWN", 1.0 / TARGET_CF, twin_powers, twin_wl, response),
            },
            "spectracal_*": {f"spectracal_{k}": {"calmodels": str(tmp_path)}
                             for k in ("REF", "TWN")},
            "spectracaly_*": {
                f"spectracaly_{k}": _write_ycalmodel(tmp_path / f"ycal_{k}", k)
                if ycalmodels else {"ycalmodels": str(tmp_path)}
                for k in ("REF", "TWN")},
        }
        found = tmp_path / "calibration_products.json"
        found.write_text(json.dumps({"calibration": {
            name: {"products": paths} for tasks in calibration.values() for name, paths in tasks.items()}}))
        injected = {
            "product": product,
            "upstream": {"calibration_products": {"products": str(found)}},
            "config_templates": "config.json",
            "config_root": str(tmp_path),
            "reference_key": "REF",
            "twinned_keys": ["REF", "TWN"],
            **params,
        }
        head, body = (SRC / "twinning.py").read_text(encoding="utf-8").split("\n# -\n", 1)
        namespace = {"__name__": "twinning_stage", "_injected": injected}
        exec(compile(f"{head}\nglobals().update(_injected)\n{body}", "twinning.py", "exec"),
             namespace)
        return product

    return _run


def _assert_all_products_exist(product):
    missing = [name for name, path in product.items()
               if name != "nb" and not Path(path).exists()]
    assert not missing, f"Ploomber would fail the build, products missing: {missing}"


def test_fresh_run_twins_the_pair_and_writes_every_product(run_stage):
    product = run_stage(POWERS)
    _assert_all_products_exist(product)
    (row,) = pd.read_csv(product["results"]).to_dict("records")
    assert row["verdict"] == "PASS", row["reason"]
    assert row["CF"] == pytest.approx(TARGET_CF, abs=0.02)
    assert sorted(p.stem.rsplit("_", 1)[1] for p in Path(product["plots"]).glob("*.png")) == [
        "baseline", "evaluation", "spectra"]
    assert len(pd.read_hdf(product["h5"], key="twinned_harmonized")) == len(POWERS)


def test_nothing_twinable_is_reported_without_failing_the_build(run_stage):
    product = run_stage(POWERS[:4])
    _assert_all_products_exist(product)
    (row,) = pd.read_csv(product["results"]).to_dict("records")
    assert row["verdict"] == "skipped"
    assert "insufficient" in row["reason"]
    assert pd.read_hdf(product["h5"], key="twinned_harmonized").empty


@pytest.mark.parametrize("paths, verdict", [(["OP1"], "PASS"), (["OP2"], "skipped")])
def test_reference_optical_path_and_pairing_are_configurable(run_stage, paths, verdict):
    product = run_stage([5.0, 10.0, 25.0, 50.0, 90.0], reference_optical_paths=paths)
    (row,) = pd.read_csv(product["results"]).to_dict("records")
    assert row["verdict"] == verdict, row["reason"]


def test_qhi_sheets_identify_the_configuration(run_stage):
    product = run_stage(POWERS, validation_powers=[20.0], min_powers=4)
    for sheet, n_rows in (("qhi_by_power", 4), ("qhi_validation", 1)):
        df = pd.read_excel(product["results_xlsx"], sheet_name=sheet)
        assert len(df) == n_rows
        assert set(df["laser_wl"]) == {532}
        assert set(df["optical_path_ref"]) == set(df["optical_path_twin"]) == {"OP1"}
        assert (df["Q_HI"] > 0.95).all()


def test_four_powers_without_background_are_twinned_with_a_note(run_stage, tmp_path, monkeypatch):
    """The spectra without background are read from the files, the loader does not keep them."""
    write = _write_upstream

    def without_background(folder, key, *args, **kwargs):
        paths = write(folder, key, *args, **kwargs)
        if key == "TWN":
            df = pd.read_hdf(paths["h5"], key="templates_read").reset_index(drop=True)
            df["file_name"] = [str(folder / f"{i}.txt") for i in df.index]
            for name, spe in zip(df["file_name"], df["spectrum"]):
                np.savetxt(name, np.column_stack([spe.x, spe.y + 500]))
            df = df.assign(background="BACKGROUND_NOT_SUBTRACTED", spectrum=np.nan)
            df.to_hdf(paths["h5"], key="templates_read", mode="w")
        return paths

    monkeypatch.setitem(globals(), "_write_upstream", without_background)
    product = run_stage(POWERS[1:], min_powers=4, reference_key=["OTHER", "REF"])
    (row,) = pd.read_csv(product["results"]).to_dict("records")
    assert (row["reference_key"], row["verdict"]) == ("REF", "PASS"), row["reason"]
    assert row["CF"] == pytest.approx(TARGET_CF, abs=0.03)
    assert "only 4 laser powers" in row["notes"] and "twinned: background not subtracted" in row["notes"]


def test_files_that_are_not_one_spectrum(tmp_path, caplog):
    """Maps and missing files are named in one line; a warning only if a laser power is lost."""
    x = np.arange(100.0, 2000.0, 2.0)
    np.savetxt(tmp_path / "average.txt", np.column_stack([x, x]))
    np.savetxt(tmp_path / "map.txt", np.column_stack([x, x])[:20])
    rows = pd.DataFrame({"file_name": [str(tmp_path / n) for n in ("average.txt", "map.txt", "none.txt")],
                         "sample": "TiPS_Ti", "background": "UNKNOWN", "overexposed": "NO", "optical_path": "OP1",
                         "laser_power_percent": [10.0, 10.0, 10.0], "laser_power_mW": 1.0})
    with caplog.at_level("INFO"):
        kept = twinning_utils.add_spectra_without_background(rows, rows[:0], {}, "P")
        assert len(kept) == 1
        assert [r.levelname for r in caplog.records] == ["INFO"]
        assert "2 of 3 files" in caplog.text and "file not found" in caplog.text
        caplog.clear()
        rows.loc[2, "laser_power_percent"] = 50.0
        twinning_utils.add_spectra_without_background(rows, rows[:0], {}, "P")
        assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_figures_do_not_warn(run_stage, tmp_path):
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        product = run_stage(POWERS, mode="xy", sample_tags=["PST"], response=True)
    (row,) = pd.read_csv(product["results"]).to_dict("records")
    assert row["verdict"] == "PASS", row["reason"]
    assert any(p.stem.endswith("_PST") for p in Path(product["plots"]).glob("*.png"))


def test_results_are_in_the_folder_of_the_calibration_settings():
    tasks = {t["name"]: t for path in (PIPELINE, SRC / "pipeline.yaml")
             for t in yaml.safe_load(path.read_text(encoding="utf-8"))["tasks"] if "name" in t}
    calibration = tasks["spectracal_[[key]]"]["product"]["calmodels"].split("/[[key]]")[0]
    for path in tasks["twinning_[[mode]]"]["product"].values():
        assert path.startswith(f"{calibration}/twinning/[[mode]]/")


def test_validation_with_different_powers(run_stage):
    """CWA §6.5: here 40 % of the reference is compared with 10 % of the twinned instrument."""
    product = run_stage([5.0, 10.0, 25.0, 50.0, 90.0], validation_powers=[40.0, 10.0], min_powers=4)
    df = pd.read_excel(product["results_xlsx"], sheet_name="qhi_validation")
    assert df[["laser_power_percent", "laser_power_percent_twinned"]].values.tolist() == [[40, 10]]
    assert df["Q_HI"].iloc[0] > 0.95


def test_laser_wavelength_type_does_not_prevent_pairing(run_stage):
    """Excel gives 532 or 532.0 depending on the participant's sheet."""
    product = run_stage(POWERS, twin_wl=532.0)
    results = pd.read_csv(product["results"])
    assert list(results["verdict"]) == ["PASS"]


def test_figures_are_embedded_in_the_report(run_stage, monkeypatch):
    import IPython.display

    shown = []
    monkeypatch.setattr(IPython.display, "display", lambda *objs, **kw: shown.extend(objs))
    run_stage(POWERS)
    assert sum(isinstance(obj, IPython.display.Image) for obj in shown) == 3


def test_unexpected_error_is_not_reported_as_a_property_of_the_data(run_stage, monkeypatch):
    def boom(self, *args, **kwargs):
        raise RuntimeError("plotting broke")

    monkeypatch.setattr(twinning_utils.TwinningComponent, "plot", boom)
    product = run_stage(POWERS)
    (row,) = pd.read_csv(product["results"]).to_dict("records")
    assert row["verdict"] == "error"
    assert "plotting broke" in row["reason"]


def test_ycalibration_removes_a_difference_in_spectral_response(run_stage):
    """CWA §6 requires y-calibration: a scalar CF cannot correct a sloped response."""
    q = {}
    for mode in ("x", "xy"):
        product = run_stage(POWERS, response=True, mode=mode)
        _assert_all_products_exist(product)
        (row,) = pd.read_csv(product["results"]).to_dict("records")
        assert row["mode"] == mode
        q[mode] = row
    assert q["x"]["rrb_cm1"] == 144 and pd.isna(q["x"]["ycal_ref"])
    assert q["xy"]["rrb_cm1"] == 638 and q["xy"]["ycal_ref"] == q["xy"]["ycal_twin"] == CERT
    assert q["xy"]["range_lo_cm1"] >= 150, "outside the certified range"
    assert q["xy"]["Q_HI_mean"] > 0.97 > 0.95 > q["x"]["Q_HI_mean"]


def test_band_outside_the_certified_range_is_refused(run_stage):
    product = run_stage(POWERS, mode="xy", reference_band_ycal_cm1=144)
    (row,) = pd.read_csv(product["results"]).to_dict("records")
    assert row["verdict"] == "not_twinable"
    assert "144" in row["reason"] and "outside" in row["reason"]


def test_missing_ycalibration_is_reported(run_stage):
    product = run_stage(POWERS, mode="xy", ycalmodels=False)
    (row,) = pd.read_csv(product["results"]).to_dict("records")
    assert row["verdict"] == "skipped"
    assert "no y-calibration model" in row["reason"]


@pytest.mark.parametrize("tag, lo, hi", [("TiPS_Ti", 300, 2000), ("S0N", 470.45, 570.45)])
def test_shared_calibration_steps(tag, lo, hi):
    """calibrate_sample is what calibration_verify.py and twinning.py both run."""
    cert = YCalibrationCertificate.load(532, CERT)
    ycalmodel = YCalibrationComponent(532, Spectrum(x=X, y=cert.Y(X)), cert)
    raw = Spectrum(x=X, y=50 + X / 100 + 1000 * np.exp(-(((X - 520) / 8) ** 2)))
    before = raw.y.copy()
    prepared, xcal, calibrated = utils.calibrate_sample(
        utils.trim_sample(raw, tag, (300, 2000)), _IdentityCalmodel(), ycalmodel)
    assert np.array_equal(raw.y, before), "the input spectrum must not change"
    assert prepared.x[[0, -1]] == pytest.approx([lo, hi], abs=3)
    assert abs(np.median(prepared.y)) < 5 and prepared.y.max() > 900
    # CWA 18133 section 7: the factor is applied to the measured intensities, the baseline is removed after it
    _, xcal, calibrated = utils.calibrate_sample(
        utils.trim_sample(raw, tag, (300, 2000)), _IdentityCalmodel(), ycalmodel, baseline=False)
    assert np.array_equal(calibrated.y, utils.without_zero_ends(ycalmodel.process(xcal)).y)
    assert xcal.y.min() == 0 and np.median(xcal.y) > 0.5


def test_factor_is_applied_to_the_spectrum_with_its_baseline():
    """A background with the shape of the sensitivity is flat after the correction, not before it."""
    cert = YCalibrationCertificate.load(532, CERT)
    ycalmodel = YCalibrationComponent(532, Spectrum(x=X, y=cert.Y(X)), cert)
    seen = []

    class Ycal:
        ref = cert

        def process(self, spe):
            seen.append(spe.y.copy())
            return ycalmodel.process(spe)

    raw = Spectrum(x=X, y=500 + 400 * np.sin(X / 700))
    utils.calibrate_sample(utils.trim_sample(raw, "PST", (300, 2000)), _IdentityCalmodel(), Ycal())
    assert np.ptp(seen[0]) > 250, "the baseline was removed before the y-calibration"


def test_points_without_factor_are_cut_only_at_the_ends():
    spe = utils.without_zero_ends(Spectrum(x=np.arange(7.0), y=np.array([0, 0, 3, 0, 5, 1, 0.0])))
    assert list(spe.x) == [2, 3, 4, 5] and list(spe.y) == [3, 0, 5, 1]


@pytest.mark.parametrize("mode", ["x", "xy"])
def test_cf_is_applied_to_other_samples(run_stage, mode):
    """CWA §7; samples that were not measured are left out."""
    product = run_stage(POWERS, mode=mode, sample_tags=["PST", "S0N"], response=mode == "xy")
    table = pd.read_excel(product["results_xlsx"], sheet_name="harmonized_samples")
    assert list(table["sample"]) == ["PST"]
    assert table["Q_HI"].iloc[0] > 0.97
    spectra = pd.read_hdf(product["h5"], key="samples_harmonized")
    assert len(spectra) == 1 and "spectrum_harmonized" in spectra
    assert any(path.name.endswith("_PST.png") for path in Path(product["plots"]).iterdir())


def _placeholders(node):
    import re
    return set(re.findall(r"\{\{\s*(\w+)\s*\}\}", yaml.safe_dump(node)))


def test_example_env_defines_every_pipeline_placeholder():
    spec = yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))
    env = yaml.safe_load(ENV_EXAMPLE.read_text(encoding="utf-8"))
    assert _placeholders(spec) - set(env) == {"now"}  # given by Ploomber
    assert set(env) - _placeholders(spec) == set(), "example env has unused settings"
    assert set(env["twinning_reference_key"]) <= set(env["twinning_keys"])


def test_twinning_task_wiring_matches_the_stage():
    tasks = yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))["tasks"]
    task = next(t for t in tasks if t["name"] == "twinning_[[mode]]")
    assert task["upstream"] == ["calibration_products"]
    assert set(task["grid"]["mode"]) == {"x", "xy"}
    assert all("[[mode]]" in path for path in task["product"].values())
    assert set(task["product"]) == set(PRODUCTS)


def test_twinning_pipeline_has_no_calibration_tasks():
    """It reads the results of pipeline.yaml; no task or product of it may be one of pipeline.yaml."""
    def tasks(path):
        return yaml.safe_load(path.read_text(encoding="utf-8"))["tasks"]

    main, twin = tasks(SRC / "pipeline.yaml"), tasks(PIPELINE)
    assert [t["source"] for t in twin] == ["twinning_inputs.py", "twinning.py"]
    products = [{path for t in found for path in t["product"].values()} for found in (main, twin)]
    assert not products[0] & products[1]


def test_calibration_is_found_or_the_twinning_stops(tmp_path, monkeypatch):
    """twinning_inputs.py with the real pipeline.yaml."""
    monkeypatch.setattr(release_inputs, "read_pipeline", _read_main_pipeline(tmp_path, release_inputs.read_pipeline))
    monkeypatch.chdir(SRC)
    out = tmp_path / "twinning"
    out.mkdir()
    product = {"nb": str(out / "c.html"), "products": str(out / "c.json")}

    def run(twinned):
        head, body = (SRC / "twinning_inputs.py").read_text(encoding="utf-8").split("\n# -\n", 1)
        exec(compile(f"{head}\nglobals().update(_injected)\n{body}", "twinning_inputs.py", "exec"), {
            "__name__": "twinning_inputs", "_injected": {
                "product": product, "reference_key": ["A"], "twinned_keys": twinned, "settings": {
                    "config_output": str(tmp_path), "fit_ne_peaks": True, "match_mode": "m", "interpolator": "i"}}})

    with pytest.raises(RuntimeError, match="run pipeline.yaml first"):
        run(["A", "B"])
    assert not Path(product["products"]).exists()
    tasks = release_inputs.read_pipeline("pipeline.yaml", "env.yaml", {"config_output": str(tmp_path), "fit_ne_peaks": True,
                                                                     "match_mode": "m", "interpolator": "i"})
    for name in release_inputs.calibration_of(tasks, ["A", "B"]):
        for path in tasks[name]["products"].values():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text("x")
    run(["A", "B"])  # C is not calibrated, and not needed
    found = release_inputs.load(product["products"], "calibration", release_inputs.USED_BY_TWINNING)
    assert set(found["spectracal_*"]) == {"spectracal_A", "spectracal_B"}
    assert Path(found["spectracaly_*"]["spectracaly_B"]["ycalmodels"]).is_relative_to(tmp_path / "processed_True_m_i" / "B")
    with pytest.raises(ValueError, match="spectraframe_D.*env.yaml"):
        run(["A", "D"])


def _read_main_pipeline(folder, read):
    """read_pipeline with an env.yaml of three participants."""
    env = yaml.safe_load((SRC / "env_example.yaml").read_text(encoding="utf-8"))
    env.update(config_output=str(folder), dataset_key=["A", "B", "C"], calibration_key=["C", "A", "B"])
    (folder / "env.yaml").write_text(yaml.safe_dump(env), encoding="utf-8")
    return lambda pipeline, _, settings: read(pipeline, folder / "env.yaml", settings)


def test_ploomber_finds_the_documented_env_file(tmp_path, monkeypatch):
    from ploomber.util.default import path_to_env_from_spec

    for name in ("pipeline.twinning.yaml", "env.yaml", "env.twinning.yaml"):
        (tmp_path / name).write_text("{}")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PLOOMBER_ENV_FILENAME", raising=False)
    assert Path(path_to_env_from_spec("pipeline.twinning.yaml")).name == "env.twinning.yaml"
