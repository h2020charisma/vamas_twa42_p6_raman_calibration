"""CWA 18134:2024 twinning protocol (CHARISMA) — CF + Q_HI per instrument pair.

Twins each configured participant (RI_T) against the configured reference (RI_R):
the TiPS test-sample spectra (>= min_powers distinct laser powers, measured mW
from a calibrated power meter) are x-calibrated with the spectracal calmodels,
paired per laser power (power_pairing) and passed through the TwinningComponent of ramanchada2, which yields the
Correction Factor CF = S_RIR / S_RIT (Formula 3) plus the Q_HI quality factor
(Formula 4, PASS > 0.9) and the CWA section 6.5 verification figures. The CF is
then applied to other samples of the twinned instrument (section 7).

Runs in two modes, like calibration_verify.py:
- "xy": spectra are also y-calibrated, as CWA 18134 section 6 requires. The
  intensity certificates start above 144 cm-1, so this mode uses the 638 cm-1
  band, which Annex A allows.
- "x": no y-calibration, for comparison. Not CWA 18134 conformant.
"""
import os.path
import traceback
import warnings
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from IPython.display import Image, Markdown, display
from ramanchada2.protocols.spectraframe import SpectraFrame
from ramanchada2.protocols.twinning import NotTwinable
from ramanchada2.protocols.twinning_figures import plot_baseline, plot_harmonization

import release_inputs
from twinning_utils import (CWA_MIN_POWERS, RELATIVE_POWER, SAMPLE_NAMES, STATUS_OK, SUBTRACTED, pair_table,
                            prepare_key_groups, result_fields, twinning_component)
from utils import init_logging, load_config, toc_collapsible, toc_heading

# + tags=["parameters"]
product = None
upstream = None
config_templates = None
config_root = None
reference_key = None
twinned_keys = None
tips_sample_tag = "TiPS_Ti"
mode = "x"
reference_band_cm1 = 144
reference_band_ycal_cm1 = 638
sample_tags = None
boundaries = (50, 2000)
min_powers = 5
baseline = None
power_tolerance = 0.0
power_pairing = "order"
reference_optical_paths = None
validation_powers = None
# -


# the spectra are objects, pandas can only pickle them
warnings.filterwarnings("ignore", category=pd.errors.PerformanceWarning)
logger = init_logging(Path(product["nb"]).parent, f"twinning_{mode}.log", roots=[config_root])
if mode not in ("x", "xy"):
    raise ValueError(f"mode must be 'x' or 'xy', got {mode!r}")
rrb = float(reference_band_ycal_cm1 if mode == "xy" else reference_band_cm1)
sample_tags = sample_tags or []
validation_powers = validation_powers or []
boundaries = tuple(boundaries)

_config = load_config(os.path.join(config_root, config_templates))
# loaded spectra and calibration made by pipeline.yaml
calibration = release_inputs.load(upstream["calibration_products"]["products"], "calibration", release_inputs.USED_BY_TWINNING)

RESULT_COLUMNS = [
    "mode", "reference_key", "twinned_key", "laser_wl", "optical_path_ref", "optical_path_twin",
    "tips_sample_tag", "ycal_ref", "ycal_twin", "rrb_cm1", "range_lo_cm1", "range_hi_cm1", "n_powers_fit", "paired_powers",
    "unpaired_ref_powers", "unpaired_twin_powers",
    "slope_ref", "intercept_ref", "r2_ref", "slope_twin", "intercept_twin", "r2_twin",
    "CF", "Q_HI_mean", "Q_HI_min", "n_powers_validation", "Q_HI_validation_mean",
    "verdict", "reason", "notes",
]

PAIR_COLUMNS = ["reference_key", "twinned_key", "laser_wl",
                "optical_path_ref", "optical_path_twin"]

# one reference for all lasers, or a list: for each laser the first one that has it
reference_keys = [reference_key] if isinstance(reference_key, str) else list(reference_key)

qhi_rows, val_rows, harmonized_frames = [], [], []
sample_rows, sample_frames = [], []


def key_paths(key):
    """h5, calmodels and (mode "xy") ycalmodels paths of one participant."""
    h5 = calibration["spectraframe_*"][f"spectraframe_{key}"]["h5"]
    calmodels = calibration["spectracal_*"][f"spectracal_{key}"]["calmodels"]
    ycalmodels = None
    if mode == "xy":
        ycalmodels = calibration["spectracaly_*"][f"spectracaly_{key}"]["ycalmodels"]
    return h5, calmodels, ycalmodels


def groups_for(key):
    h5, calmodels, ycalmodels = key_paths(key)
    return prepare_key_groups(key, h5, calmodels, _config, tips_sample_tag,
                              logger=logger, min_powers=min_powers,
                              ycalmodels_dir=ycalmodels, boundaries=boundaries)


def sample_frame(key, tag, laser_wl, optical_path):
    """Calibrated spectra of one more sample, None if there are none usable."""
    h5, calmodels, ycalmodels = key_paths(key)
    groups = prepare_key_groups(key, h5, calmodels, _config, tag, logger=logger, min_powers=1,
                                ycalmodels_dir=ycalmodels, boundaries=boundaries)
    frame, status, reason = groups.get((laser_wl, optical_path), (None, "not_measured", ""))
    if status != STATUS_OK:
        logger.info(f"[{key}] {tag} {laser_wl}nm {optical_path}: not harmonized, {status} {reason}")
    return frame


def split_validation(frame):
    """(fit_rows, validation_rows) by membership in validation_powers (section 6.5)."""
    if not validation_powers:
        return frame, None
    vpct = {round(float(v), 4) for v in validation_powers}
    mask = frame["laser_power_percent"].map(lambda v: round(float(v), 4) in vpct)
    # loc drops SpectraFrame back to DataFrame — rewrap for the frame methods
    return SpectraFrame(frame.loc[~mask]), SpectraFrame(frame.loc[mask])


def save_and_show(fig, filename):
    """Save a figure to the plots product and embed it in the report."""
    path = os.path.join(product["plots"], filename)
    fig.savefig(path)
    plt.close(fig)
    display(Image(filename=path))


def plot_pair(cmp, stem):
    """The figures of CWA 18134 for one pair, with the numbers of the figures they follow."""
    reference, twinned = cmp.reference, cmp.twinned
    show_figure(plot_baseline(cmp), f"{stem}_baseline.png",
                "Calibrated spectra before and after the baseline removal (as CWA 18134 Figure 7), those of RI_T "
                "normalized to the laser power and integration time of RI_R. Baseline settings for all spectra: "
                f"{', '.join(f'{name} {value}' for name, value in cmp.baseline.items())}. "
                "A baseline that remains is counted in the areas of Q_HI.")
    show_figure(plot_harmonization(reference, twinned, cmp.correction_factor), f"{stem}_spectra.png",
                "Spectra before and after applying the CF (as CWA 18134 Figure 8 a, b); lower row: the marked range "
                "for the highest laser power only.")
    show_figure(cmp.plot()[0].figure, f"{stem}_evaluation.png",
                "Laser power regression lines (as CWA 18134 Figure 8 c) and verification (section 6.5): "
                "intensities of RI_T multiplied by the CF on the line of RI_R, and Q_HI.")


def show_figure(fig, filename, caption):
    save_and_show(fig, filename)
    display(Markdown(caption))


def harmonize_samples(cmp, pair, stem):
    """Section 7: apply the CF to the other samples of the twinned instrument."""
    for tag in sample_tags:
        frame_twin = sample_frame(pair["twinned_key"], tag, pair["laser_wl"],
                                  pair["optical_path_twin"])
        if frame_twin is None:
            continue
        frame_ref = sample_frame(pair["reference_key"], tag, pair["laser_wl"], pair["optical_path_ref"])
        table, twinned, reference = cmp.harmonize_sample(frame_twin, frame_ref)
        table = table.rename(columns=SAMPLE_NAMES)
        sample_rows.append(table.assign(**pair)[[*pair, *table.columns]])
        sample_frames.append(twinned.assign(**pair))
        show_figure(plot_harmonization(reference, twinned, cmp.correction_factor, tag), f"{stem}_{tag}.png",
                    f"{tag} before and after applying the CF of {tips_sample_tag} (CWA 18134 section 7).")
        display(sample_rows[-1])


def deviations(n_powers, **frames):
    """What does not follow the CWA, for the notes of the results."""
    notes = []
    if n_powers < CWA_MIN_POWERS:
        notes.append(f"only {n_powers} laser powers, CWA 18134 requires {CWA_MIN_POWERS}")
    for name, frame in frames.items():
        if RELATIVE_POWER in frame and frame[RELATIVE_POWER].any():
            notes.append(f"{name}: laser power in % instead of mW, the CF is in arbitrary units")
        raw = frame.loc[frame["background"] != SUBTRACTED, "laser_power_percent"].nunique()
        if raw:
            total = frame["laser_power_percent"].nunique()
            notes.append(f"{name}: background not subtracted" + (f" at {raw} of {total} laser powers" if raw < total else ""))
    return "; ".join(notes)


def run_pair(ref_key, twin_key, laser_wl, op_ref, frame_ref, op_twin, frame_twin):
    """Twin one (reference, candidate) optical-path pair; returns the summary row."""
    fit_r, val_r = split_validation(frame_ref)
    fit_t, val_t = split_validation(frame_twin)
    cmp = twinning_component(
        fit_t, fit_r,
        boundaries=boundaries,
        reference_band_cm1=rrb,
        min_powers=min_powers,
        power_tolerance=power_tolerance,
        power_pairing=power_pairing,
        baseline=baseline,
    )
    cmp.derive_model()
    qhi = pair_table(cmp.quality_factor())
    row = result_fields(cmp)
    row.update(ycal_ref=frame_ref["ycal_certificate"].iloc[0],
               ycal_twin=frame_twin["ycal_certificate"].iloc[0],
               notes=deviations(row["n_powers_fit"], reference=frame_ref, twinned=frame_twin))

    pair = dict(zip(PAIR_COLUMNS, (ref_key, twin_key, laser_wl, op_ref, op_twin)))

    def identified(df):
        """Prefix a per-power table with the columns that identify the pair."""
        return df.assign(**pair)[[*pair, *df.columns]]

    qhi = identified(qhi)
    qhi_rows.append(qhi)
    row["n_powers_validation"] = 0
    row["Q_HI_validation_mean"] = None
    if validation_powers and len(val_r) and len(val_t):
        try:
            vdf = pair_table(cmp.validation_qhi(val_t, val_r))
            val_rows.append(identified(vdf))
            row["n_powers_validation"] = len(vdf)
            row["Q_HI_validation_mean"] = cmp.validation_qhi_mean
        except NotTwinable as err:
            logger.warning(f"{ref_key} {twin_key} {laser_wl}nm: no validation, {err}")

    stem = f"{ref_key}__{twin_key}_wl{laser_wl}_{op_ref}_{op_twin}"
    toc_collapsible(
        f"{stem}: CF={cmp.correction_factor:.4g} "
        f"Q_HI_mean={row['Q_HI_mean']:.3f} verdict={row['verdict']}",
        (f"{row['notes']}. " if row["notes"] else "")
        + f"Figures: plots/{stem}_baseline.png, plots/{stem}_spectra.png and plots/{stem}_evaluation.png")
    plot_pair(cmp, stem)
    display(qhi)

    harmonized_frames.append(cmp.twinned.assign(**pair))
    harmonize_samples(cmp, pair, stem)
    return row


def skipped_row(ref_key, twin_key, laser_wl, reason):
    row = {col: None for col in RESULT_COLUMNS}
    row.update({
        "reference_key": ref_key, "twinned_key": twin_key,
        "mode": mode, "laser_wl": laser_wl, "tips_sample_tag": tips_sample_tag,
        "rrb_cm1": rrb, "verdict": "skipped", "reason": reason,
    })
    return row


toc_heading(
    f"Raman instruments twinning (CWA 18134) — RI_R: {', '.join(reference_keys)}, "
    f"tag: {tips_sample_tag}, RRB: {rrb:g} cm-1, calibration: {mode}", "h1")
if mode == "x":
    toc_heading("Not CWA 18134 conformant: no y-calibration (section 6), for comparison only", "p")

for path in (product["plots"], product["results"], product["results_xlsx"], product["h5"]):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
Path(product["plots"]).mkdir(parents=True, exist_ok=True)

summary_rows = []
references = {}  # laser_wl: (participant, {optical path: group})
for ref_key in reference_keys:
    try:
        ref_groups = groups_for(ref_key)
    except Exception:
        traceback.print_exc()
        logger.error(f"reference {ref_key}: TiPS preparation failed")
        continue
    for (wl, op), group in ref_groups.items():
        if reference_optical_paths and op not in reference_optical_paths:
            continue
        owner, ops = references.setdefault(str(wl), (ref_key, {}))
        if owner == ref_key:
            ops[op] = group

for twin_key in twinned_keys:
    if reference_keys == [twin_key]:
        continue
    toc_heading(f"RI_T: {twin_key}", "h2")
    try:
        twin_groups = groups_for(twin_key)
    except Exception:
        traceback.print_exc()
        summary_rows.append(skipped_row(None, twin_key, None, "participant load failed"))
        continue

    wavelengths = sorted({wl for wl, _ in twin_groups}, key=str)
    if not wavelengths:
        summary_rows.append(skipped_row(
            None, twin_key, None, f"twinned: no {tips_sample_tag} spectra"))
        continue

    for laser_wl in wavelengths:
        ref_key, ref_ops = references.get(str(laser_wl), (None, {}))
        if ref_key == twin_key:
            continue
        twin_ops = {op: g for (wl, op), g in twin_groups.items() if str(wl) == str(laser_wl)}
        if not ref_ops:
            summary_rows.append(skipped_row(
                None, twin_key, laser_wl, f"reference: no {tips_sample_tag} group at {laser_wl} nm"))
            continue

        for op_ref, (frame_ref, status_ref, reason_ref) in ref_ops.items():
            for op_twin, (frame_twin, status_twin, reason_twin) in twin_ops.items():
                base = {
                    "mode": mode, "reference_key": ref_key, "twinned_key": twin_key,
                    "laser_wl": laser_wl, "optical_path_ref": op_ref,
                    "optical_path_twin": op_twin, "tips_sample_tag": tips_sample_tag,
                    "rrb_cm1": rrb,
                }
                if status_ref != STATUS_OK:
                    base.update({"verdict": "skipped", "reason": f"reference: {status_ref} ({reason_ref})"})
                    summary_rows.append(base)
                    continue
                if status_twin != STATUS_OK:
                    base.update({"verdict": "skipped", "reason": f"twinned: {status_twin} ({reason_twin})"})
                    summary_rows.append(base)
                    continue
                try:
                    row = run_pair(ref_key, twin_key, laser_wl, op_ref, frame_ref, op_twin, frame_twin)
                    base.update(row)
                    base.setdefault("reason", "")
                except NotTwinable as err:
                    base.update({"verdict": "not_twinable", "reason": str(err)})
                except Exception as err:
                    traceback.print_exc()
                    base.update({"verdict": "error", "reason": f"{type(err).__name__}: {err}"})
                summary_rows.append(base)

df_summary = pd.DataFrame(summary_rows, columns=RESULT_COLUMNS)
df_summary.to_csv(product["results"], index=False)
with pd.ExcelWriter(product["results_xlsx"]) as writer:
    df_summary.to_excel(writer, sheet_name="summary", index=False)
    (pd.concat(qhi_rows) if qhi_rows else pd.DataFrame(columns=["reference_key", "twinned_key"])) \
        .to_excel(writer, sheet_name="qhi_by_power", index=False)
    (pd.concat(val_rows) if val_rows else pd.DataFrame(columns=["reference_key", "twinned_key"])) \
        .to_excel(writer, sheet_name="qhi_validation", index=False)
    (pd.concat(sample_rows) if sample_rows else pd.DataFrame(columns=PAIR_COLUMNS)) \
        .to_excel(writer, sheet_name="harmonized_samples", index=False)
# Always written, empty when nothing could be twinned: Ploomber fails the build
# if a declared product is missing.
for h5_key, frames, write_mode in (("twinned_harmonized", harmonized_frames, "w"),
                                   ("samples_harmonized", sample_frames, "a")):
    (pd.concat(frames, ignore_index=True) if frames
     else pd.DataFrame({"reference_key": [], "twinned_key": []})) \
        .to_hdf(product["h5"], key=h5_key, mode=write_mode)

toc_heading("Summary", "h2")
display(df_summary[["mode", "reference_key", "twinned_key", "laser_wl", "optical_path_ref",
                    "optical_path_twin", "ycal_ref", "ycal_twin", "n_powers_fit", "CF",
                    "Q_HI_mean", "verdict", "reason", "notes"]])
if sample_rows:
    toc_heading("CF applied to other samples (section 7)", "h2")
    display(pd.concat(sample_rows, ignore_index=True))
