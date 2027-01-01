"""Figures saved by the tasks and the static site made from them; small made-up products, no data."""
import json
import os
import sys
from fnmatch import fnmatch
from pathlib import Path

import matplotlib
import pandas as pd
import pytest
import yaml

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

import release_inputs  # noqa: E402
import site_builder  # noqa: E402
from figure_files import FigureFiles, read_index  # noqa: E402
from utils import without_local_paths  # noqa: E402

CDN = '<html><head><script src="https://cdnjs.cloudflare.com/x/require.min.js"></script></head><body>report</body></html>'
USED, OTHER = "NIST785_SRM2241", "NIR785_EL0-9002A"


@pytest.fixture
def fig():
    figure = plt.figure(figsize=(1, 1))
    yield figure
    plt.close(figure)


def test_figures_are_listed_in_the_index(tmp_path, fig):
    files = FigureFiles(tmp_path / "f", key="P6_0701")
    name = files.save(fig, "intensity", "Title", laser_wl=785, optical_path="OP3", certificate=USED)
    assert name == "P6_0701_785_OP3_intensity_NIST785_SRM2241.png"
    assert (tmp_path / "f" / name).is_file()
    assert read_index(tmp_path / "f").iloc[0][["kind", "optical_path", "title"]].tolist() == ["intensity", "OP3", "Title"]


def test_figures_of_the_last_run_are_replaced_and_other_files_kept(tmp_path, fig):
    FigureFiles(tmp_path).save(fig, "neon")
    (tmp_path / "mine.png").write_text("x")
    FigureFiles(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["figures.csv", "mine.png"]


def test_two_figures_never_share_a_file(tmp_path, fig):
    files = FigureFiles(tmp_path)
    assert files.save(fig, "neon") and files.save(fig, "neon") is None
    assert len(read_index(tmp_path)) == 1


def test_without_the_product_nothing_is_saved(fig):
    assert FigureFiles(None).save(fig, "neon") is None


@pytest.fixture
def upstream(tmp_path, fig):
    """Products of a run: P6_0701 is calibrated, P6_0402 is not."""
    run = tmp_path / "run"

    def file(name, text="x"):
        path = run / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return str(path)

    def figures(name, *saved, **defaults):
        files = FigureFiles(run / name, **defaults)
        for kind, columns in saved:
            files.save(fig, kind, f"Title {kind}", **columns)
        return str(run / name)

    op = dict(laser_wl=785, optical_path="OP3")
    key = "P6_0701"
    file("cal/calmodel_785_OP3.json"), file("cal/calmodel_785_OP3.pkl")
    file("ycal/intensity_standards.csv", "laser_wl,optical_path,used,certificate\n"
         f"785,OP3,False,{OTHER}\n785,OP3,True,{USED}\n")
    ids = {"Participant": ["P6_0701", "P6_0402"], "Provider": ["Lab A", "Lab B"], "Laser, nm": [785.0, None],
           "Optical path": ["OP3", "OP1"]}
    status = {**ids, "Instrument": ["X", None], "Overall": ["Good", "Not used"], "Wavenumber": ["good", None],
              "Intensity": ["good", None], "Resolution": [None, None], "Twinning": ["Data complete", None],
              "Problems": [None, "a < b"],
              **{name: [None, None] for name in ("What is good", "Needed for calibration (CWA 18133)",
                                                 "Needed for twinning (CWA 18134)")}}
    with pd.ExcelWriter(run / "status.xlsx") as writer:
        for sheet, table in {
                "Status": status, "Samples": {**ids, "Neon": ["yes", "-"]}, "Signal to noise": {**ids, "Neon": [12600.0, None]},
                "Numbers": {**ids, "Mean peak error before, cm-1": [1.5, None], "Mean peak error after, cm-1": [0.5, None],
                            "Spectral resolution, cm-1": [2.0, None]},
                "Notes": {"Participant": [key], "Notes": ["a note"]}}.items():
            pd.DataFrame(table).to_excel(writer, sheet_name=sheet, index=False)
    return {
        "spectraframe_*": {f"spectraframe_{k}": {"nb": file(f"{k}/load-1.html", CDN)} for k in (key, "P6_0402")},
        "spectracal_*": {f"spectracal_{key}": {"nb": file("cal.html", CDN), "calmodels": str(run / "cal"),
                                               "figures": figures("f1", ("neon", op), ("silicon", op), key=key)}},
        "spectracaly_*": {f"spectracaly_{key}": {"nb": file("y.html", CDN), "ycalmodels": str(run / "ycal"), "figures": figures(
            "f2", ("intensity", {**op, "certificate": OTHER}), ("intensity", {**op, "certificate": USED}), key=key)}},
        "spectrares_*": {f"spectrares_{key}": {"nb": file("r.html", CDN), "figures": figures("f3", key=key)}},
        "spectranexus_*": {f"spectranexus_{key}": {"nb": file("n.html", CDN), "nexus": str(run / "none")}},
        "calibration_verify_*": {f"calibration_verify_{m}": {"nb": file(f"v{m}.html", CDN), "figures": figures(
            f"v{m}", ("samples", {**op, "key": key}), ("similarity", {"sample": "PST"}),
            *([("similarity", {"sample": "CAL"})] if m == "x" else []), mode=m)} for m in ("x", "xy")},
        "calibration_analysis": {"nb": file("a.html"), "matched_peaks": file("m.csv"),
                                 "figures": figures("f4", ("peak_errors", {"sample": "Ne"}))},
        "resolution_compare": {"nb": file("rc.html"), "summary": file("s.csv"), "envelope": file("e.csv"),
                               "figures": figures("f5", ("resolution_curves", {"laser_wl": 785}))},
        "participants_status": {"nb": file("st.html"), "data": str(run / "status.xlsx")},
        "slides": {"nb": file("sl.html"), "deck": file("deck/slides_deck.html", '<img src="figures/a.png?v=1">'),
                   "poster": file("deck/poster.html"), "stats": file("stats.csv"), "x": file("deck/figures/a.png")},
    }


def test_site_is_complete_and_self_contained(tmp_path, upstream):
    result = site_builder.build(upstream, tmp_path / "site", "Study", "context")
    assert result["warnings"] == []
    site = tmp_path / "site"
    assert not list(site.rglob("*.pkl"))
    assert "cdnjs" not in "".join(p.read_text(encoding="utf-8") for p in site.rglob("*.html"))
    page = (site / "instruments" / "P6_0701.html").read_text(encoding="utf-8")
    assert page.index(f"{USED}: used") < page.index(f"{OTHER}: measured, not used")
    assert "12600" in page and "samples_xy.png" in page and "samples_x.png" not in page
    assert page.index(">Wavenumber calibration</h3>") < page.index(">Relative intensity calibration</h3>")
    assert page.count("Go to top") == page.count("<section")
    assert "a &lt; b" in (site / "instruments" / "P6_0402.html").read_text(encoding="utf-8")
    index = (site / "index.html").read_text(encoding="utf-8")
    assert index.index("P6_0402.html") < index.index("P6_0701.html")
    assert all(f'<a href="{link}">{name}</a>' in index for name, link in site_builder.REPOSITORIES.items())
    # one similarity figure for each sample: original, x and xy; that of x only if there is no other
    comparison = (site / "comparison.html").read_text(encoding="utf-8")
    assert "similarity_PST_xy.png" in comparison and "similarity_PST_x.png" not in comparison
    assert "similarity_CAL_x.png" in comparison and comparison.count('class="tall"') == 2
    assert '<h3 class="sample">PST</h3>' in comparison and '<h3 class="sample">CAL</h3>' in comparison
    assert '<h3 class="sample">Ne</h3>' in comparison and 'class="full"' in comparison
    assert comparison.count("Go to top") == 4  # three samples and the resolution curves
    moved = site.rename(tmp_path / "elsewhere")
    assert site_builder.check_links(moved) == []


def test_every_kind_of_figure_has_a_caption(tmp_path, upstream):
    kinds = {k for found in site_builder.FIGURES.values() for k in found} | {k for k, _ in site_builder.COMPARISON}
    twinned = {f"twinning_{k}" for k, _, *_ in site_builder.PAIR_FIGURES} | {"twinning_sample"}
    assert set(site_builder.CAPTIONS) == kinds | twinned
    site_builder.build(upstream, tmp_path / "site", "Study", "")
    for page in ("comparison.html", "instruments/P6_0701.html"):
        text = (tmp_path / "site" / page).read_text(encoding="utf-8")
        assert text.count("<figure") == text.count("<figcaption>") > 0


def test_site_replaces_itself_but_no_other_folder(tmp_path, upstream):
    site_builder.build(upstream, tmp_path / "site", "Study", "")
    (tmp_path / "site" / "old.html").write_text("old")
    site_builder.build(upstream, tmp_path / "site", "Study", "")
    assert not (tmp_path / "site" / "old.html").exists()
    other = tmp_path / "other"
    other.mkdir()
    (other / "mine.txt").write_text("x")
    with pytest.raises(ValueError, match="not from this task"):
        site_builder.build(upstream, other, "Study", "")
    assert (other / "mine.txt").is_file()


def test_broken_and_external_links_are_reported(tmp_path):
    (tmp_path / "a.html").write_text('<a href="no.html">x</a> <img class="i" src="https://x.org/a.png"> '
                                     '<a href="https://x.org">fine</a> <a href="../out.html">x</a>')
    (tmp_path.parent / "out.html").write_text("outside")
    assert len(site_builder.check_links(tmp_path)) == 3


def test_every_task_with_figures_is_in_the_site():
    tasks = yaml.safe_load((SRC / "pipeline.yaml").read_text(encoding="utf-8"))["tasks"]
    names = {t["name"].replace("[[key]]", "*").replace("[[mode]]", "*") for t in tasks if "figures" in t["product"]}
    assert len(names) == 6 and names <= set(release_inputs.CALIBRATION)


@pytest.mark.parametrize("units, panels", [("nm", 2), ("cm-1", 1)])
def test_error_of_each_reference_peak_is_one_table(units, panels):
    from matched_peaks_analysis import plot_peak_stability_across_providers
    rows = [("P6_01001", "OP1", 785, 900.0, 0.1), ("P6_0701", "OP3", 785, 900.0, -0.001), ("P6_0701", "OP1", 532, 600.0, 0.2)]
    df = pd.DataFrame([dict(key=k, optical_path=op, laser_wl=wl, reference=ref, spe=ref + error, inlier_mask=True,
                            before_after="2.x") for k, op, wl, ref, error in rows])
    figure, summary = plot_peak_stability_across_providers(df, units=units)
    axes = [ax for ax in figure.axes if ax.get_xlabel().startswith("Reference")]
    assert len(axes) == panels and len(summary) == 3
    names = [label.get_text() for label in axes[-1].get_yticklabels()]
    assert names[-2:] == ["P6_0701 OP3, 785 nm", "P6_01001 OP1, 785 nm"]
    assert "−0.0" not in [text.get_text() for text in axes[-1].texts] and "−0.00" not in [t.get_text() for t in axes[-1].texts]
    plt.close(figure)


@pytest.fixture
def twinning(tmp_path):
    """Products of the twinning: OP3 is twinned, OP4 only without the y calibration, P6_0402 not at all."""
    products = {}
    for mode in ("xy", "x"):
        folder = tmp_path / "t" / mode
        (folder / "plots").mkdir(parents=True)
        pair = dict(reference_key="P6_0702", laser_wl=785, optical_path_ref="OP1")
        values = dict(Q_HI_mean=0.95, Q_HI_min=0.9, n_powers_fit=5, slope_ref=1.0, slope_twin=2.0, r2_ref=1.0, r2_twin=0.99,
                      rrb_cm1=638, ycal_ref=USED, ycal_twin=USED, notes="a note", verdict="PASS")
        rows = [{**pair, "twinned_key": "P6_0701", "optical_path_twin": op, **values, "CF": cf, "reason": None}
                for op, cf in (("OP3", 0.5), ("OP4", 0.5 if mode == "x" else None))]
        rows.append({**dict.fromkeys(rows[0]), "twinned_key": "P6_0402", "laser_wl": 660, "verdict": "skipped", "reason": "no data"})
        ids = {k: rows[0][k] for k in site_builder.PAIR}
        with pd.ExcelWriter(folder / "r.xlsx") as writer:
            pd.DataFrame(rows).to_excel(writer, sheet_name="summary", index=False)
            pd.DataFrame([{**ids, "Q_HI": 0.95}]).to_excel(writer, sheet_name="qhi_by_power", index=False)
            pd.DataFrame([{**ids, "sample": "PST"}]).to_excel(writer, sheet_name="harmonized_samples", index=False)
        for op in ("OP3", "OP4"):
            for kind in ("baseline", "spectra", "evaluation", "PST"):
                (folder / "plots" / f"P6_0702__P6_0701_wl785_OP1_{op}_{kind}.png").write_text("x")
        (folder / "r.csv").write_text("x")
        (folder / "r.html").write_text(CDN)
        products[f"twinning_{mode}"] = {"nb": folder / "r.html", "results": folder / "r.csv", "results_xlsx": folder / "r.xlsx",
                                        "plots": folder / "plots"}
    return {"twinning_*": products}


def test_twinning_site_and_its_link(tmp_path, twinning, upstream):
    result = site_builder.build_twinning(twinning, tmp_path / "ts", "Twinning", "")
    assert result["warnings"] == []
    pairs = tmp_path / "ts" / "pairs"
    page = (pairs / "P6_0702__P6_0701_wl785_OP1_OP3.html").read_text(encoding="utf-8")
    assert page.count("_PST.png") == 4 and page.index('id="xy"') < page.index('id="x"')
    # figures of an older run are not shown for a pair that is not twinned now
    page = (pairs / "P6_0702__P6_0701_wl785_OP1_OP4.html").read_text(encoding="utf-8")
    assert "figures/xy/" not in page and "figures/x/" in page
    assert len(list(pairs.iterdir())) == 2
    index = (tmp_path / "ts" / "index.html").read_text(encoding="utf-8")
    assert "no data" in index and index.count('id="P6_0701"') == 1

    assert site_builder.build(upstream, tmp_path / "site", "Study", "", tmp_path / "ts")["warnings"] == []
    assert 'href="twinning/index.html#P6_0701"' in (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    # the copy leads back to the calibration, the twinning site alone has no such link
    for page, link in (("index.html", "../index.html"), ("pairs/P6_0702__P6_0701_wl785_OP1_OP3.html", "../../index.html")):
        back = f'<a href="{link}">Calibration results</a>'
        assert back in (tmp_path / "site" / "twinning" / page).read_text(encoding="utf-8")
        assert back not in (tmp_path / "ts" / page).read_text(encoding="utf-8")
    site_builder.build(upstream, tmp_path / "site", "Study", "", tmp_path / "missing")
    assert "twinning/index.html" not in (tmp_path / "site" / "index.html").read_text(encoding="utf-8")


def test_no_task_is_its_own_upstream():
    for name in ("pipeline.yaml", "pipeline.twinning.yaml", "pipeline.release.yaml"):
        tasks = yaml.safe_load((SRC / name).read_text(encoding="utf-8"))["tasks"]
        for task in tasks:
            upstream = task.get("upstream") or []
            patterns = [upstream] if isinstance(upstream, str) else upstream
            assert not any(fnmatch(task.get("name", ""), pattern) for pattern in patterns), task["name"]


@pytest.mark.parametrize("text, expected", [
    (r"read D:\my data\P6\10_1\a b.txt now", r"read 10_1\a b.txt now"),
    (r"PosixPath('D:\\my data\\P6\\10_1\\a.txt')", r"PosixPath('10_1\\a.txt')"),
    (r'<span class="s2">&quot;D:</span><span class="se">\\</span><span class="s2">my data</span><span class="se">\\</span>'
     r'<span class="s2">P6</span><span class="se">\\</span><span class="s2">out&quot;</span>', '<span class="s2">&quot;out&quot;</span>'),
    ("folder d:/my data/P6, ok", "folder ., ok"),
    (r"D:\data\P6_other", "P6_other"),
    (r"C:\Users\me\Temp\ipykernel_1\22.py:61: UserWarning", "22.py:61: UserWarning"),
    ("https://doi.org/10.1/x P6: 1/2 CWA:/x", "https://doi.org/10.1/x P6: 1/2 CWA:/x"),
])
def test_no_full_local_paths(text, expected):
    assert without_local_paths(text, [r"D:\my data\P6", None]) == expected


def test_only_the_site_is_released(tmp_path, twinning):
    site, release = tmp_path / "ts", tmp_path / "release"
    site_builder.build_twinning(twinning, site, "Twinning", "")
    (release / "P6_0701").mkdir(parents=True)
    (release / "P6_0701" / "old.html").write_text("old release")
    for _ in range(2):
        site_builder.publish(site, release)
        (release / "site" / "left.txt").write_text("x")
    site_builder.publish(site, release)
    assert sorted(p.name for p in release.iterdir()) == ["P6_0701", "site"]
    assert {p.relative_to(site) for p in site.rglob("*")} == {p.relative_to(release / "site") for p in (release / "site").rglob("*")}
    (release / "site" / "site.txt").unlink()
    with pytest.raises(ValueError):
        site_builder.publish(site, release)


def test_products_are_read_from_the_pipeline(tmp_path, monkeypatch):
    """With the names Ploomber gives the products of a grid, and the settings of the release."""
    monkeypatch.chdir(SRC)
    env = yaml.safe_load((SRC / "env.twinning.example.yaml").read_text(encoding="utf-8"))
    env.update(config_output=str(tmp_path), fit_ne_peaks=True)
    (tmp_path / "env.yaml").write_text(yaml.safe_dump(env), encoding="utf-8")
    settings = {"config_output": str(tmp_path), "fit_ne_peaks": False, "match_mode": "m", "interpolator": "i"}
    tasks = release_inputs.read_pipeline("pipeline.twinning.yaml", tmp_path / "env.yaml", settings)
    inputs = release_inputs.select(tasks, release_inputs.TWINNING)["twinning_*"]
    assert set(inputs) == {"twinning_xy", "twinning_x"}
    path = Path(inputs["twinning_xy"]["results_xlsx"])
    assert path.is_relative_to(tmp_path / "processed_False_m_i") and path.stem.startswith("twinning_results")
    assert tasks["twinning_xy"]["upstream"] == ["calibration_products"]
    with pytest.raises(ValueError, match="config_output"):
        release_inputs.read_pipeline("pipeline.twinning.yaml", tmp_path / "env.yaml", {**settings, "config_output": "other"})


def test_missing_and_old_products_are_found(tmp_path):
    def task(name, age, *upstream, **products):
        (tmp_path / name).write_text("x")
        os.utime(tmp_path / name, (1e9 - age, 1e9 - age))
        return {"products": {"nb": str(tmp_path / name), **products}, "upstream": list(upstream)}

    tasks = {"spectracal_A": task("a", 10), "twinning_xy": task("t", 5, "spectracal_A"), "qmatch_A": task("q", 99, "spectracal_A")}
    patterns = ["spectracal_*", "twinning_*"]
    assert release_inputs.check(tasks, patterns) == ([], [])
    tasks["spectracal_A"] = task("a", 1, figures=str(tmp_path / "lost"))
    assert release_inputs.check(tasks, patterns) == (["figures of spectracal_A"], ["twinning_xy is older than spectracal_A"])


def test_twinning_older_than_the_calibration_is_found(tmp_path):
    """The two are in different pipelines."""
    def task(name, age, *upstream):
        (tmp_path / name).write_text("x")
        os.utime(tmp_path / name, (1e9 - age, 1e9 - age))
        return {"products": {"nb": str(tmp_path / name)}, "upstream": list(upstream)}

    twinning = {"calibration_products": task("c", 6), "twinning_xy": task("t", 5, "calibration_products")}
    calibration = {"spectracal_A": task("a", 10), "slides": task("s", 1)}
    found = release_inputs.with_calibration(twinning, calibration)
    assert release_inputs.check(found, release_inputs.TWINNING) == ([], [])
    calibration["spectracal_A"] = task("a", 2)
    found = release_inputs.with_calibration(twinning, calibration)
    assert release_inputs.check(found, release_inputs.TWINNING) == ([], ["twinning_xy is older than spectracal_A"])
    assert twinning["twinning_xy"]["upstream"] == ["calibration_products"]


def test_site_without_twinning(tmp_path, upstream):
    result = site_builder.build_twinning(None, tmp_path / "ts", "Twinning", "")
    assert result["pages"] == 0 and (tmp_path / "ts").is_dir()
    site_builder.build(upstream, tmp_path / "site", "Study", "", tmp_path / "ts")
    assert "twinning/index.html" not in (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    site_builder.build_twinning(None, tmp_path / "ts", "Twinning", "")


def test_scripts_of_the_release_pipeline(tmp_path, upstream, twinning, monkeypatch):
    """From the products found by release_check.py to the released site."""
    def tasks(inputs):
        flat = {}
        for name, value in inputs.items():
            flat.update(value if name.endswith("*") else {name: value})
        return {name: {"products": {k: str(v) for k, v in p.items()}, "upstream": []} for name, p in flat.items()}

    out = tmp_path / "out"
    out.mkdir()
    (out / "p.json").write_text(json.dumps({"calibration": tasks(upstream), "twinning": tasks(twinning)}), encoding="utf-8")
    made = {"release_check": {"products": str(out / "p.json")}}
    for script, products in (("twinning_site", ["nb", "site"]), ("results_site", ["nb", "site"]), ("release", ["nb"])):
        made[script] = {name: str(out / f"{script}_{name}") for name in products}
        head, body = (SRC / f"{script}.py").read_text(encoding="utf-8").split("\n# -\n", 1)
        exec(compile(f"{head}\nglobals().update(_injected)\n{body}", f"{script}.py", "exec"), {"__name__": script, "_injected": {
            "product": made[script], "upstream": made, "release_folder": str(tmp_path / "release"), "enable": True}})
    released = tmp_path / "release" / "site"
    assert (released / "twinning" / "index.html").is_file()
    assert 'href="twinning/index.html#P6_0701"' in (released / "index.html").read_text(encoding="utf-8")
