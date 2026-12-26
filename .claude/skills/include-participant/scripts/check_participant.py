"""Read-only checks for one participant of the VAMAS P6 pipeline. Writes nothing.

Run from src/ (it reads env.yaml there):
  uv run python ../.claude/skills/include-participant/scripts/check_participant.py <command> [KEY] [options]

  coverage              data folders without an entry in the config
  template KEY          template rows against the files on disk, and suspicious rows
  loaded KEY            loaded spectra per sample: exposures, intensities, strongest peaks, units
  neon KEY              Ne line matching for several peak finding options, in memory
  xcal KEY [--run STR]  sample peaks before/after calibration, for every processed_*STR* folder
  ycal KEY [--run STR]  PST band ratios before/after the intensity correction, to compare participants
"""
import argparse
import glob
import os
import sys
import time
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np
import pandas as pd
import yaml
from scipy.signal import find_peaks

warnings.filterwarnings("ignore")
sys.path.insert(0, os.getcwd())  # src/

# cm-1: ASTM E1840 (APAP, PST), CWA 18133 (Si, CAL)
REFERENCES = {
    "S0B": [520.45], "S0N": [520.45], "CAL": [281.26, 711.8, 1085.9],
    "PST": [620.9, 1001.4, 1031.8, 1602.3, 3054.3],
    "APAP": [390.9, 857.9, 1168.5, 1323.9, 1648.4, 2931.1],
}


def settings():
    from utils import load_config
    env = yaml.safe_load(open("env.yaml", encoding="utf-8"))
    config = load_config(os.path.join(env["config_root"], env["config_templates"]))
    return env, config


def loaded_spectra(env, key):
    (path,) = glob.glob(os.path.join(env["config_output"], key, "spectraframe_load-*.h5"))
    df = pd.read_hdf(path, key="templates_read")
    return df, df[df["background"] == "BACKGROUND_SUBTRACTED"]


def strongest(spe, n=5, lo=110, hi=3300):
    keep = (spe.x > lo) & (spe.x < hi)
    x, y = spe.x[keep], spe.y[keep]
    if len(y) < 5:
        return []
    pos, info = find_peaks(y, prominence=np.ptp(y) * .05)
    return [round(float(v), 1) for v in x[pos[np.argsort(-info["prominences"])][:n]]]


def position(spe, near, window=12):
    """Peak position by a parabola through the top of the highest point near a reference."""
    keep = np.flatnonzero(abs(spe.x - near) < window)
    if len(keep) < 5:
        return None
    x, y = spe.x[keep], spe.y[keep]
    i = int(np.argmax(y))
    edge = np.median(np.r_[y[:2], y[-2:]])
    if i in (0, len(y) - 1) or y[i] - edge < 5 * np.median(abs(np.diff(y))) / 2:
        return None
    top = np.flatnonzero(y - edge > .6 * (y[i] - edge))
    top = top[abs(top - i) <= max(2, len(top))]
    if len(top) < 3:
        top = np.arange(i - 1, i + 2)
    a, b, _ = np.polyfit(x[top] - x[i], y[top], 2)
    return float(x[i] - b / (2 * a)) if a < 0 else float(x[i])


def coverage(env, config, args):
    root = env["config_root"]
    used = {}
    for key, entry in config["templates"].items():
        for path in (entry["template"], entry["path"]):
            used.setdefault(path.replace("\\", "/").split("/")[0], set()).add(key)
    for folder in sorted(os.listdir(root)):
        if os.path.isdir(os.path.join(root, folder)):
            print(f"{folder:32}", ", ".join(sorted(used.get(folder, []))) or "NOT IN THE CONFIG")
    for name in ("dataset_key", "calibration_key"):
        print(f"in the config, not in {name}:", sorted(set(config["templates"]) - set(env[name])))


def template(env, config, args):
    from utils import read_template, metadata_cleanup
    entry, root = config["templates"][args.key], env["config_root"]
    base = os.path.join(root, entry["path"])
    df = metadata_cleanup(read_template(os.path.join(root, entry["template"]), path_spectra=base,
                                        subfolders=entry.get("subfolders", {})))
    norm = df["file_name"].map(lambda f: os.path.normcase(os.path.normpath(str(f))))
    print("rows", len(df), "| laser and optical path", df.groupby(["optical_path", "laser_wl"], dropna=False).size().to_dict())
    print("missing files:", df.loc[~df["file_name"].map(os.path.isfile), "file_name"].map(os.path.basename).tolist())
    print("used more than once:", df.loc[norm.duplicated(), "file_name"].map(os.path.basename).tolist())
    kinds = {os.path.splitext(f)[1].lower() for f in df["file_name"]}
    disk = {os.path.normcase(os.path.normpath(os.path.join(d, f))) for d, _, fs in os.walk(base) for f in fs
            if os.path.splitext(f)[1].lower() in kinds}
    print("on disk, not in the template:", sorted(os.path.relpath(f, base) for f in disk - set(norm)))
    print("samples:", df.groupby(["optical_path", "sample", "background"], dropna=False).size().to_dict())
    named = df["file_name"].map(lambda f: any(t in f.lower() for t in ("bkg", "background")))
    print("background in the name but not in the template, or the reverse:",
          df.loc[named != (df["background"] == "BACKGROUND_ONLY"), "file_name"].map(os.path.basename).tolist())


def loaded(env, config, args):
    df, sub = loaded_spectra(env, args.key)
    raw = df[df["background"] == "BACKGROUND_NOT_SUBTRACTED"]
    print("rows", len(df), "| not subtracted, without a background file:", int(raw["background_file"].isna().sum()))
    for (op, wl, sample), g in sub.groupby(["optical_path", "laser_wl", "sample"], dropna=False):
        spectra = [s for s in g["spectrum"] if hasattr(s, "x")]
        if not spectra:
            print(op, wl, sample, "NO SPECTRA")
            continue
        s = spectra[0]
        top = [(t, round(float(v.y.max()))) for t, v in zip(g["integration_time_ms"], g["spectrum"]) if hasattr(v, "x")]
        flat = sum(int((v.y > .995 * v.y.max()).sum() > 4) for v in spectra)
        print(f"{op} {wl} {sample:17} n={len(g):2} points {len(s.x)} {s.x.min():.0f}..{s.x.max():.0f}"
              f" | (ms, max) {top[:6]} | flat top {flat} negative mean {sum(v.y.mean() < 0 for v in spectra)}"
              f" | peaks {strongest(s)}")


def _neon_job(x, y, nm, wl, wlen, width, noise=3):
    import ramanchada2.misc.constants as rc2const
    import utils  # noqa: F401  registers the 660 nm lines
    from ramanchada2.protocols.calibration.xcalibration import fit_peaks, match_peaks
    from ramanchada2.spectrum import Spectrum
    raw = Spectrum(x=x, y=y)
    spe = raw if nm else raw.shift_cm_1_to_abs_nm_filter(laser_wave_length_nm=wl)
    find_kw = {"wlen": wlen, "width": width, "prominence": raw.y_noise_MAD() * noise}
    start = time.time()
    cand = spe.find_peak_multipeak(**find_kw, sharpening=None).get_pos_ampl_dict()
    strong = np.array([p for p, a in cand.items() if a > .05 * max(cand.values())])
    fits, pos = fit_peaks(spe, find_kw, {}, should_fit=True)
    kept, tol = np.array(list(pos)), max(3 * np.median(np.diff(spe.x)), .25)
    lost = [round(float(p), 1) for p in strong if abs(kept - p).min() > tol]
    *_, df = match_peaks(pos, rc2const.NEON_WL[wl], "nm", match_method="qargmin2d")
    good = df[df["inlier_mask"].astype(bool)]
    diff = good["spe"] - good["reference"]
    curve = np.polyval(np.polyfit(good["spe"], diff, 2), good["spe"]) if len(good) > 3 else diff.mean()
    odd = [(round(s, 2), round(r, 2)) for s, r, e in zip(good["spe"], good["reference"], diff - curve) if abs(e) > .15]
    return (f"wlen {wlen:3} width {width} noise x{noise:<3} | {time.time() - start:4.0f}s groups {len(fits):3} not converged "
            f"{sum(not f.errorbars for f in fits):2} | strong lines {len(strong):2} lost {lost} | matched {len(good):2} "
            f"rejected {len(df) - len(good):2} offset {diff.median():+.2f} nm scatter {np.std(diff - curve):.3f} | doubtful {odd}")


def neon(env, config, args):
    from utils import get_config_units
    nm = get_config_units(config, args.key, "neon") == "nm"
    _, sub = loaded_spectra(env, args.key)
    with ProcessPoolExecutor(6) as pool:
        jobs = {}
        for (op, wl), g in sub[sub["sample"] == env["ne_tag"]].groupby(["optical_path", "laser_wl"]):
            merged = g[g["overexposed"] == "HDR_MERGE"]
            s = (merged if len(merged) else g)["spectrum"].iloc[0]
            for wlen, width, noise in ((20, 1, 3), (50, 1, 3), (100, 1, 3), (50, 2, 3), (50, 1, 10), (50, 1, 30)):
                jobs[pool.submit(_neon_job, s.x, s.y, nm, int(wl), wlen, width, noise)] = f"{op} {wl}"
        for job in as_completed(jobs):
            print(jobs[job], job.exception() or job.result(), flush=True)


def xcal(env, config, args):
    from utils import load_calibration_model
    _, sub = loaded_spectra(env, args.key)
    for folder in sorted(glob.glob(os.path.join(env["config_output"], f"processed_*{args.run}*", args.key))):
        (models,) = glob.glob(os.path.join(folder, "calmodels-*")) or (None,)
        if models is None:
            continue
        print("==", os.path.basename(os.path.dirname(folder)))
        for (op, wl), g in sub.groupby(["optical_path", "laser_wl"]):
            try:
                model = load_calibration_model(wl, op, models)
            except Exception as err:
                model = None
                print(op, wl, err)
            if model is None:
                print(op, wl, "no model")
                continue
            before, after, text = [], [], []
            for sample, refs in REFERENCES.items():
                rows = g[g["sample"].str.startswith(sample)]
                if rows.empty:
                    continue
                raw = rows["spectrum"].iloc[0]
                cal = model.apply_calibration_x(raw, spe_units="cm-1")
                for ref in refs:
                    a = position(raw, ref)
                    if a is None:
                        continue
                    order = np.argsort(cal.x)
                    b = position(cal.__class__(x=cal.x[order], y=cal.y[order]), ref)
                    if b is None:
                        continue
                    before.append(a - ref)
                    after.append(b - ref)
                    text.append(f"{sample} {ref:.0f}: {a - ref:+.1f} -> {b - ref:+.1f}")
            print(f"{op} {wl} mean |error| {np.mean(np.abs(before)):.2f} -> {np.mean(np.abs(after)):.2f} cm-1 | " + ", ".join(text))
        for path in glob.glob(os.path.join(folder, "matched_peaks-*.csv")):
            df = pd.read_csv(path)
            df["error"] = (df["spe"] - df["reference"]).abs()
            print("Ne lines, nm:", df.groupby(["optical_path", "laser_wl", "before_after"])["error"]
                  .agg(["count", "median", "max"]).round(3).to_dict("index"))


def ycal(env, config, args):
    import pickle
    from utils import load_calibration_model
    _, sub = loaded_spectra(env, args.key)
    for path in sorted(glob.glob(os.path.join(env["config_output"], f"processed_*{args.run}*", args.key,
                                              "ycalmodels*", "ycalmodel_*.pkl"))):
        folder = os.path.dirname(os.path.dirname(path))
        wl, op, cert = os.path.basename(path)[len("ycalmodel_"):-4].split("_", 2)
        rows = sub[(sub["optical_path"] == op) & (sub["sample"] == env["pst_tag"])]
        if rows.empty:
            print(op, wl, "no", env["pst_tag"])
            continue
        (models,) = glob.glob(os.path.join(folder, "calmodels-*"))
        spe = load_calibration_model(int(wl), op, models).apply_calibration_x(
            rows["spectrum"].iloc[0], spe_units="cm-1").subtract_baseline_rc1_snip(niter=40)
        with open(path, "rb") as f:
            corrected = pickle.load(f).process(spe)

        def ratios(s):
            top = {v: s.y[abs(s.x - v) < 8] for v in (620.9, 1001.4, 1602.3, 3054.3)}
            return {round(v): round(float(y.max() / top[1001.4].max()), 3) for v, y in top.items() if len(y) and v != 1001.4}
        print(os.path.basename(os.path.dirname(folder)), op, wl, cert, "PST / 1001:", ratios(spe), "->", ratios(corrected))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["coverage", "template", "loaded", "neon", "xcal", "ycal"])
    parser.add_argument("key", nargs="?")
    parser.add_argument("--run", default="")
    arguments = parser.parse_args()
    if arguments.command != "coverage" and not arguments.key:
        parser.error("KEY is needed")
    globals()[arguments.command](*settings(), arguments)
