"""Runs the src/twinning.py stage itself on small synthetic upstream products.

The stage is a Ploomber notebook-script, so it is executed the way Ploomber does
it: injected parameters override the "parameters" cell. Every declared product
must exist afterwards, otherwise Ploomber fails the build.
"""
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import pandas as pd  # noqa: E402
import pytest  # noqa: E402
import yaml  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path[:0] = [str(SRC), str(ROOT / "tests")]

import twinning_utils  # noqa: E402
from test_twinning import POWERS, TARGET_CF, make_frame  # noqa: E402

PIPELINE = SRC / "pipeline.twinning.yaml"
ENV_EXAMPLE = SRC / "env.twinning.example.yaml"
PRODUCTS = {"nb": "twinning.html", "results": "twinning_results.csv",
            "results_xlsx": "twinning_results.xlsx", "plots": "plots",
            "h5": "twinning_harmonized.h5"}


class _IdentityCalmodel:
    def apply_calibration_x(self, spe, spe_units=None):
        return spe


def _write_upstream(folder, key, slope, powers, laser_wl=532):
    df = pd.DataFrame(make_frame(key, slope, powers)).rename(
        columns={"time_ms": "integration_time_ms"})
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

    def _run(twin_powers, twin_wl=532, **params):
        (tmp_path / "config.json").write_text(json.dumps({"templates": {}}))
        out = tmp_path / "output" / "twinning"  # deliberately not created
        product = {name: str(out / filename) for name, filename in PRODUCTS.items()}
        injected = {
            "product": product,
            "upstream": {
                "spectraframe_*": {
                    "spectraframe_REF": _write_upstream(tmp_path, "REF", 1.0, POWERS),
                    "spectraframe_TWN": _write_upstream(
                        tmp_path, "TWN", 1.0 / TARGET_CF, twin_powers, twin_wl),
                },
                "spectracal_*": {f"spectracal_{k}": {"calmodels": str(tmp_path)}
                                 for k in ("REF", "TWN")},
            },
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
    assert len(list(Path(product["plots"]).glob("*.png"))) == 2
    assert len(pd.read_hdf(product["h5"], key="twinned_harmonized")) == len(POWERS)


def test_nothing_twinable_is_reported_without_failing_the_build(run_stage):
    product = run_stage(POWERS[:4])
    _assert_all_products_exist(product)
    (row,) = pd.read_csv(product["results"]).to_dict("records")
    assert row["verdict"] == "skipped"
    assert "insufficient" in row["reason"]
    assert pd.read_hdf(product["h5"], key="twinned_harmonized").empty


def test_qhi_sheets_identify_the_configuration(run_stage):
    product = run_stage(POWERS, validation_powers=[20.0], min_powers=4)
    for sheet, n_rows in (("qhi_by_power", 4), ("qhi_validation", 1)):
        df = pd.read_excel(product["results_xlsx"], sheet_name=sheet)
        assert len(df) == n_rows
        assert set(df["laser_wl"]) == {532}
        assert set(df["optical_path_ref"]) == set(df["optical_path_twin"]) == {"OP1"}
        assert (df["Q_HI"] > 0.95).all()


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
    assert sum(isinstance(obj, IPython.display.Image) for obj in shown) == 2


def test_unexpected_error_is_not_reported_as_a_property_of_the_data(run_stage, monkeypatch):
    def boom(self, *args, **kwargs):
        raise RuntimeError("plotting broke")

    monkeypatch.setattr(twinning_utils.QhiTwinningComponent, "_plot", boom)
    product = run_stage(POWERS)
    (row,) = pd.read_csv(product["results"]).to_dict("records")
    assert row["verdict"] == "error"
    assert "plotting broke" in row["reason"]


def _placeholders(node):
    import re
    return set(re.findall(r"\{\{\s*(\w+)\s*\}\}", yaml.safe_dump(node)))


def test_example_env_defines_every_pipeline_placeholder():
    spec = yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))
    env = yaml.safe_load(ENV_EXAMPLE.read_text(encoding="utf-8"))
    assert _placeholders(spec) - set(env) == set()
    assert set(env) - _placeholders(spec) == set(), "example env has unused settings"
    assert env["twinning_reference_key"] in env["twinning_keys"]


def test_twinning_task_wiring_matches_the_stage():
    tasks = yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))["tasks"]
    task = next(t for t in tasks if t["name"] == "twinning")
    assert set(task["upstream"]) == {"spectraframe_*", "spectracal_*"}
    assert set(task["product"]) == set(PRODUCTS)


def test_shared_tasks_match_the_main_pipeline():
    """Products are reused only while the shared tasks stay identical."""
    def tasks(path):
        return {t.get("name"): t for t in
                yaml.safe_load(path.read_text(encoding="utf-8"))["tasks"]}

    main, twin = tasks(SRC / "pipeline.yaml"), tasks(PIPELINE)
    for name in ("spectraframe_[[key]]", "spectracal_[[key]]"):
        assert twin[name]["product"] == main[name]["product"], name
        assert twin[name]["params"] == main[name]["params"], name


def test_ploomber_finds_the_documented_env_file(tmp_path, monkeypatch):
    from ploomber.util.default import path_to_env_from_spec

    for name in ("pipeline.twinning.yaml", "env.yaml", "env.twinning.yaml"):
        (tmp_path / name).write_text("{}")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PLOOMBER_ENV_FILENAME", raising=False)
    assert Path(path_to_env_from_spec("pipeline.twinning.yaml")).name == "env.twinning.yaml"
