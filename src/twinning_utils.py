"""CWA 18134:2024 Raman instruments twinning helpers (CHARISMA).

The twinning itself is ``ramanchada2.protocols.twinning.TwinningComponent``: pairing of the laser
powers, normalization, baseline removal, fit of the reference Raman band, laser power regression, correction
factor (CF), Q_HI, and applying the CF to other samples. Its figures are in
``ramanchada2.protocols.twinning_figures``. Here is what belongs to the P6 pipeline: reading the calibrated spectra
of a participant (prepare_key_groups), the settings of the twinning (twinning_component) and
the column names of the results (result_fields, pair_table).

CWA 18134 §6 requires both instruments to be x- and y-calibrated (CWA 18133)
first; prepare_key_groups() does so with the models and the code of the
calibration pipeline (utils.calibrate_sample). The CF alone is a single scalar and
cannot compensate a wavenumber-dependent difference in spectral response.
"""

import functools
import logging
import os.path
from collections import Counter

import numpy as np
import pandas as pd
from ramanchada2.protocols.spectraframe import SpectraFrame
from ramanchada2.protocols.twinning import TwinningComponent
from ramanchada2.protocols.twinning_figures import QHI_VERY_GOOD

from utils import (calibrate_sample, get_config_intensity_units, get_config_units,
                   intensity_to_counts, load_calibration_model, load_spectrum_df,
                   load_ycalibration_models, numeric_column, parse_numeric_value, power_level, same_power,
                   silicon_tags, trim_axes, trim_sample, MERGED)

logger = logging.getLogger(__name__)

# laser_power_mW is deliberately excluded from the grouping columns: replicates
# whose power-meter readings differ by 0.1 mW would split into separate groups
# and unbalance the reference/twinned frames (mW is restored as a group mean,
# see build_twin_spectra_frame).
TWINNING_GROUPING_COLS = [
    "sample",
    "provider",
    "device",
    "device_id",
    "laser_wl",
    "laser_power_percent",
    "time_ms",
    "optical_path",
]

# column: the laser power is in % instead of mW ("relative_laser_power" in the configuration)
RELATIVE_POWER = "laser_power_relative"

# baseline removal, the same for all instruments, see ramanchada2.protocols.twinning.remove_baseline
BASELINE = {"method": "als", "lam": 1e5, "p": 0.001}

CWA_MIN_POWERS = 5  # CWA 18134 section 6.2; fewer are possible with min_powers, and noted

# prepare_key_groups group statuses
STATUS_OK = "ok"
STATUS_NO_TIPS = "no_tips_rows"
STATUS_NO_SPECTRA = "no_usable_spectra"
STATUS_ALL_OVEREXPOSED = "all_overexposed"
STATUS_NO_CALMODEL = "no_x_calmodel"
STATUS_NO_YCALMODEL = "no_y_calmodel"
STATUS_MISSING_MW = "missing_power_meter_values"
STATUS_INSUFFICIENT = "insufficient_powers"
STATUS_CALIBRATION_FAILED = "calibration_failed"

# Minimum prominence of a reference band candidate, in units of the noise (MAD).
# The default of ramanchada2 (0.01) fits every noise maximum around the band, which is
# slow and makes the fit of the weaker 638 cm-1 band abort.
PEAK_PROMINENCE_MAD = 10


# A Raman spectrum has hundreds of points. Fewer are read from the map files of some instruments,
# which have a table with one row per spectrum.
MIN_POINTS = 50


def _laser_wl_key(value):
    """Same int for 532, 532.0 and "532", so that the two instruments pair up."""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return value


SUBTRACTED = "BACKGROUND_SUBTRACTED"


def _not_overexposed(df):
    if "overexposed" not in df.columns:
        return pd.Series(True, index=df.index)
    return df["overexposed"].isna() | (df["overexposed"] == "NO")


def _log_unreadable(raw, spectra, failed, key):
    """One line per participant: which files are not used, and whether a laser power is lost with them."""
    if not failed:
        return
    level = raw["optical_path"].astype(str) + " " + power_level(raw).astype(str)
    lost = sorted(set(level.loc[list(failed)]) - set(level.loc[list(spectra)]))
    # without the numbers, which differ between the files
    reasons = "; ".join(f"{n} × {reason}" for reason, n in Counter(failed.values()).most_common(3))
    first = raw.loc[next(iter(failed)), "file_name"]
    text = f"{key}: {len(failed)} of {len(raw)} files are not used ({reasons}), the first one is {first}. "
    if lost:
        logger.warning(text + f"No spectrum at the laser power(s) {', '.join(lost)}")
    else:
        logger.info(text + "Other spectra at the same laser powers are used")


def add_spectra_without_background(rows, kept, cfg, key):
    """Use the spectra as measured at the laser powers that have none with subtracted background.

    spectraframe_load.py saves only the spectra with subtracted background, so they are
    read here, with the same pedestal, units and trimming as there. The baseline is
    removed later, by the calibration and by the twinning (CWA 18134 section 6.3).
    """
    raw = rows.loc[~rows["background"].isin([SUBTRACTED, "BACKGROUND_ONLY"]) & _not_overexposed(rows)]
    if raw.empty:
        return kept
    raw = raw.loc[~power_level(raw).isin(power_level(kept))]
    spectra, failed = {}, {}
    for index, row in raw.iterrows():
        if not os.path.isfile(row["file_name"]):
            failed[index] = "file not found"
            continue
        try:
            spe = load_spectrum_df(row)
        except Exception as err:
            failed[index] = str(err)
            continue
        if len(spe.x) < MIN_POINTS:
            failed[index] = f"less than {MIN_POINTS} points, not a single spectrum"
            continue
        spe.y = spe.y - np.min(spe.y)
        spectra[index] = spe
    _log_unreadable(raw, spectra, failed, key)
    if not spectra:
        return kept
    raw = raw.loc[list(spectra)].assign(spectrum=list(spectra.values()))
    if get_config_intensity_units(cfg, key) == "cps":
        raw["spectrum"] = [intensity_to_counts(row) for _, row in raw.iterrows()]
    entry = cfg.get("templates", {}).get(key, {})
    if "trim_axes" in entry.get("preprocess", {}):
        raw["spectrum"] = [trim_axes(row, config=entry) for _, row in raw.iterrows()]
    return raw if kept.empty else pd.concat([kept, raw])


def tagged_rows(df, tag):
    """Rows of a sample; participants write TiPS_Ti as well as TIPS_Ti.

    If a participant gives the averages of its maps as <tag>_avg, only these are used: a map
    file holds thousands of spectra and can not be read as one spectrum.
    """
    names, tag = df["sample"].astype(str).str.lower(), str(tag).lower()
    averaged = names == f"{tag}_avg"
    paths = df["optical_path"] if "optical_path" in df else pd.Series("", index=df.index)
    return df.loc[averaged | ((names == tag) & ~paths.isin(paths[averaged]))]


def select_tips_rows(df, tips_tag):
    """Rows of one sample usable for twinning from a templates_read slice.

    Keeps background-subtracted, non-overexposed rows of the given sample tag
    (overexposed "NO" or unset; values include "NO", free text, "HDR_MERGE").
    templates_read also holds the raw and BACKGROUND_ONLY rows, which must not
    be averaged with the subtracted ones (CWA 18134 section 6.2). Replicates of TiPS
    averaged by spectraframe_load.py are used instead of the single spectra.

    Returns:
        (kept_df, info): kept rows and a dict with n_tagged /
        n_dropped_background / n_dropped_overexposed.
    """
    tagged = tagged_rows(df, tips_tag)
    info = {"n_tagged": int(tagged.shape[0]), "n_dropped_background": 0,
            "n_dropped_overexposed": 0}
    if tagged.empty:
        return tagged, info
    subtracted = tagged["background"] == SUBTRACTED
    info["n_dropped_background"] = int((~subtracted).sum())
    tagged = tagged.loc[subtracted]
    ok = _not_overexposed(tagged)
    merged = tagged["overexposed"] == MERGED if "overexposed" in tagged else ~ok
    info["n_dropped_overexposed"] = int((~ok & ~merged).sum())
    if merged.any() and str(tips_tag).lower().startswith("tips"):
        level = (power_level(tagged) + numeric_column(tagged, "integration_time_ms").map(" {:g} ms ".format)
                 + same_power(tagged).astype(str))
        ok = merged | (ok & ~level.isin(level[merged]))
    return tagged.loc[ok], info


def build_twin_spectra_frame(rows, key, cfg=None):
    """Build one SpectraFrame of TiPS replicates for a (key, laser_wl, optical_path).

    Coerces the template numerics (ranges like "45-50" via parse_numeric_value),
    sets laser_power_mW to its (percent, time) group mean, synthesizes an integer
    replicate index, maps integration_time_ms to the SpectraFrame schema column
    time_ms and resamples mixed x-grids to a common one when point counts differ.

    Returns:
        (SpectraFrame | None, reason): reason is "" on success, otherwise one of
        "no_rows" / "missing_power_meter_values".
    """
    df = rows.copy()
    if df.empty:
        return None, "no_rows"
    for col in ["laser_power_percent", "laser_power_mW", "integration_time_ms"]:
        if col not in df.columns:
            df[col] = np.nan
        df[col] = df[col].map(parse_numeric_value)
    # Without any measured mW: Q_HI does not depend on the unit of the power, but the CF does,
    # see RELATIVE_POWER in the notes of the results
    relative = (cfg or {}).get("templates", {}).get(key, {}).get("relative_laser_power", False)
    df[RELATIVE_POWER] = bool(relative and df["laser_power_mW"].isna().all())
    if df[RELATIVE_POWER].any():
        df["laser_power_mW"] = df["laser_power_percent"]
    if df["laser_power_percent"].isna().all():
        # the measured mW is what CWA 18134 needs; the percentage only names the power level
        logger.info(f"{key}: no laser power in %, calculated from the highest measured mW")
        df["laser_power_percent"] = (100 * df["laser_power_mW"] / df["laser_power_mW"].max()).round(1)
    # dark frames recorded as a 0 % "power level" carry no Raman signal
    dark = (df["laser_power_percent"] == 0) | (df["laser_power_mW"] == 0)
    df = df.loc[~dark].copy()
    if df.empty:
        return None, "no_rows"
    # CWA 18134 §5 requires calibrated-power-meter measured mW for every used
    # spectrum — no fallback to percent x max_laser_power_mW.
    bad = df[["laser_power_percent", "laser_power_mW", "integration_time_ms"]].isna().any(axis=1)
    if bad.all():
        return None, STATUS_MISSING_MW
    if bad.any():
        logger.warning(f"{key}: {bad.sum()} spectra without laser power or integration time are not used")
        df = df.loc[~bad].copy()

    # hazard 3: one representative mW per (percent, time) group so averaging
    # and the power normalization stay consistent
    df["laser_power_mW"] = df.groupby(
        ["laser_power_percent", "integration_time_ms"]
    )["laser_power_mW"].transform("mean")

    df["provider"] = key
    instrument = str(df["instrument_make"].iloc[0]) if "instrument_make" in df else ""
    model = str(df["instrument_model"].iloc[0]) if "instrument_model" in df else ""
    df["device"] = f"{instrument} {model}".strip()
    laser_wl = int(float(df["laser_wl"].iloc[0]))
    df["laser_wl"] = laser_wl
    # the title of the figures; an unknown maker is "?" in some templates
    df["device_id"] = " ".join(part for part in (key, instrument.replace("?", "").strip(), f"{laser_wl}nm") if part)
    # hazard 5: pydantic wants an int replicate, not the template measurement
    df["replicate"] = (
        df.groupby(["laser_power_percent", "integration_time_ms"]).cumcount() + 1
    )

    # equal x-grid within one instrument, else Spectrum arithmetic is undefined
    point_counts = df["spectrum"].map(lambda spe: len(spe.x)).unique()
    if len(point_counts) > 1:
        min_x = min(min(spe.x) for spe in df["spectrum"])
        max_x = max(max(spe.x) for spe in df["spectrum"])
        bins = int(max(point_counts))
        logger.info(
            f"{key} wl{laser_wl}: resampling {len(point_counts)} export grids to "
            f"common x-range ({min_x:.1f}, {max_x:.1f}) x {bins} points"
        )
        df["spectrum"] = df["spectrum"].map(
            lambda spe: spe.resample_spline_filter(
                x_range=(min_x, max_x), xnew_bins=bins, spline="akima"
            )
        )

    return SpectraFrame.from_dataframe(df, {"integration_time_ms": "time_ms"}), ""


@functools.lru_cache(maxsize=4)
def _read_templates(h5_path):
    """templates_read of one participant; read once for all requested samples."""
    return pd.read_hdf(h5_path, key="templates_read")


def prepare_key_groups(key, h5_path, calmodels_dir, cfg, tips_tag, logger=None, min_powers=5,
                       ycalmodels_dir=None, boundaries=(50, 2000)):
    """Per (laser_wl, optical_path) calibrated TiPS SpectraFrames for one participant.

    Args:
        key: participant key (used as SpectraFrame provider).
        h5_path: spectraframe_load h5 with the 'templates_read' key.
        calmodels_dir: spectracal calmodels folder for this key.
        cfg: loaded config_pipeline json (for per-sample units).
        tips_tag: sample tag, case-insensitive (TiPS, or any sample to harmonize).
        min_powers: minimum distinct laser power levels for an ok group.
        ycalmodels_dir: spectracaly ycalmodels folder; None to calibrate x only. The
            certificate used is recorded in the ycal_certificate column.
        boundaries: spectral range, cm-1.

    Returns:
        dict[(laser_wl, optical_path)] -> (SpectraFrame | None, status, reason)
        with un-averaged replicate frames; status one of STATUS_* constants.
    """
    log = logger if logger is not None else globals()["logger"]
    groups = {}
    tips = tagged_rows(_read_templates(h5_path), tips_tag)
    if tips.empty:
        return groups

    spe_units = get_config_units(
        cfg, key, tag="ti" if str(tips_tag).lower().startswith("tips") else str(tips_tag).lower())

    for (laser_wl, optical_path), rows in tips.groupby(
        ["laser_wl", "optical_path"], dropna=False
    ):
        laser_wl = _laser_wl_key(laser_wl)
        entry_id = f"[{key}] {laser_wl}nm {optical_path}"
        kept, info = select_tips_rows(rows, tips_tag)
        kept = add_spectra_without_background(rows, kept, cfg, key)
        if kept.empty:
            if info["n_dropped_overexposed"]:
                status = STATUS_ALL_OVEREXPOSED
            elif info["n_dropped_background"]:
                status = STATUS_NO_SPECTRA
            else:
                status = STATUS_NO_TIPS
            groups[(laser_wl, optical_path)] = (None, status, f"{info} at {entry_id}")
            continue

        try:
            calmodel = load_calibration_model(int(float(laser_wl)), optical_path, calmodels_dir)
        except Exception:
            calmodel = None
        if calmodel is None:
            groups[(laser_wl, optical_path)] = (
                None, STATUS_NO_CALMODEL, f"no x-cal model for {entry_id}")
            continue

        ycalmodel = None
        if ycalmodels_dir is not None:
            ycalmodels = load_ycalibration_models(laser_wl, optical_path, ycalmodels_dir)
            if len(ycalmodels) == 0:
                groups[(laser_wl, optical_path)] = (
                    None, STATUS_NO_YCALMODEL, f"no y-calibration model for {entry_id} (CWA §6)")
                continue
            ycalmodel = ycalmodels[0]

        failed = 0
        calibrated = []
        for spe in kept["spectrum"]:
            try:
                trimmed = trim_sample(spe, tips_tag, boundaries, silicon=silicon_tags(cfg))
                # the baseline is removed after the normalization, CWA 18134 section 6.3
                calibrated.append(calibrate_sample(trimmed, calmodel, ycalmodel, spe_units, baseline=False)[-1])
            except Exception:
                calibrated.append(None)
                failed += 1
        if failed == len(calibrated):
            groups[(laser_wl, optical_path)] = (
                None, STATUS_CALIBRATION_FAILED, f"calibration failed for all {failed} spectra")
            continue
        if failed:
            log.warning(f"{entry_id}: calibration failed for {failed} {tips_tag} spectra, dropping them")
            kept = kept.loc[[spe is not None for spe in calibrated]]
        kept = kept.assign(spectrum=[spe for spe in calibrated if spe is not None],
                           ycal_certificate=None if ycalmodel is None else ycalmodel.ref.id)

        frame, reason = build_twin_spectra_frame(kept, key, cfg)
        if frame is None:
            groups[(laser_wl, optical_path)] = (None, reason, reason)
            continue
        n_powers = frame["laser_power_percent"].nunique()
        if n_powers < min_powers:
            groups[(laser_wl, optical_path)] = (
                None, STATUS_INSUFFICIENT,
                f"insufficient laser powers (n={n_powers} < min_powers={min_powers})")
            continue
        groups[(laser_wl, optical_path)] = (frame, STATUS_OK, "")
    return groups


def twinning_component(twinned, reference, boundaries=(50, 2000), reference_band_cm1=144.0, min_powers=CWA_MIN_POWERS,
                       power_tolerance=0.0, power_pairing="order", baseline=None):
    """The TwinningComponent of ramanchada2 for two frames of prepare_key_groups, with the settings of the pipeline."""
    return TwinningComponent(
        twinned, reference, boundaries=tuple(boundaries), reference_band_nm=reference_band_cm1,
        grouping_cols=TWINNING_GROUPING_COLS, peak_prominence_coeff=PEAK_PROMINENCE_MAD, min_powers=min_powers,
        power_tolerance=power_tolerance, power_pairing=power_pairing, baseline=baseline or BASELINE)


def result_fields(cmp):
    """The numbers of a twinning with the column names of the results table."""
    summary = cmp.summary()
    return {
        "n_powers_fit": summary["n_powers"],
        "paired_powers": ";".join(str(p) for p in summary["paired_powers"]),
        "unpaired_ref_powers": ";".join(str(p) for p in summary["unpaired_reference_powers"]),
        "unpaired_twin_powers": ";".join(str(p) for p in summary["unpaired_twinned_powers"]),
        "intercept_ref": summary["intercept_reference"],
        "slope_ref": summary["slope_reference"],
        "intercept_twin": summary["intercept_twinned"],
        "slope_twin": summary["slope_twinned"],
        "r2_ref": summary["r2_reference"],
        "r2_twin": summary["r2_twinned"],
        "CF": summary["correction_factor"],
        "Q_HI_mean": summary["qhi_mean"],
        "Q_HI_min": summary["qhi_min"],
        "range_lo_cm1": summary["window"][0],
        "range_hi_cm1": summary["window"][1],
        "verdict": "PASS" if summary["qhi_mean"] > QHI_VERY_GOOD else "FAIL",
    }


# the results name the columns of the reference (without suffix) and of the twinned instrument like this
PAIR_NAMES = {
    "laser_power_percent_reference": "laser_power_percent",
    "laser_power_percent": "laser_power_percent_twinned",
    "laser_power_mW_reference": "laser_power_mW_ref",
    "laser_power_mW_twinned": "laser_power_mW_twinned",
    "area_reference": "A_ref",
    "area_twinned_harmonized": "A_twinned_harmonized",
    "qhi": "Q_HI",
}
SAMPLE_NAMES = {"correction_factor": "CF", "area_reference": "A_ref",
                "area_twinned_harmonized": "A_twinned_harmonized", "qhi": "Q_HI"}


def pair_table(qhi):
    """Q_HI per pair of laser powers, of quality_factor() or validation_qhi(), with the columns of the results."""
    return qhi[list(PAIR_NAMES)].rename(columns=PAIR_NAMES)
