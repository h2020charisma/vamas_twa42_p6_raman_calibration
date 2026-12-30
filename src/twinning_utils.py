"""CWA 18134:2024 Raman instruments twinning helpers (CHARISMA).

Adapts P6 template metadata to ramanchada2 SpectraFrames and extends
``ramanchada2.protocols.twinning.TwinningComponent`` (the CWA 18134 §6
reference implementation: normalize by laser power and integration time,
baseline removal, Voigt fit of the TiO2 144 cm-1 reference Raman band,
laser-power regression, CF = S_RIR / S_RIT) with:

- power-aligned reference/twinned pairing that protects the positional zip in
  ``TwinningComponent.normalize_by_laserpower_time``,
- regression of the normalized twinned intensities against the reference laser
  power they were normalized to (section 6.3), instead of the twinned
  instrument's own power,
- the Formula 4 quality factor Q_HI per power pair and its mean (section 6.5),
- the corrected-points verification overlay (section 6.5(a)), drawn by twinning_plots.

CWA 18134 §6 requires both instruments to be x- and y-calibrated (CWA 18133)
first; prepare_key_groups() does so with the models and the code of the
calibration pipeline (utils.calibrate_sample). The CF alone is a single scalar and
cannot compensate a wavenumber-dependent difference in spectral response.
"""

import contextlib
import functools
import io
import logging
import os.path
from collections import Counter

import numpy as np
import pandas as pd
from ramanchada2.protocols.spectraframe import SpectraFrame
from ramanchada2.protocols.twinning import TwinningComponent
from ramanchada2.spectrum import Spectrum
from sklearn.linear_model import LinearRegression

from twinning_plots import NORMALIZED_MW, plot_evaluation
from utils import (calibrate_sample, get_config_intensity_units, get_config_units,
                   intensity_to_counts, load_calibration_model, load_spectrum_df,
                   load_ycalibration_models, numeric_column, parse_numeric_value, power_level, same_power,
                   silicon_tags, trim_axes, trim_sample, MERGED)

logger = logging.getLogger(__name__)

# laser_power_mW is deliberately excluded from the grouping columns: replicates
# whose power-meter readings differ by 0.1 mW would split into separate groups
# and unbalance the reference/twinned frames (mW is restored as a group mean,
# see build_twin_spectra_frame and _attach_mw).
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

# baseline removal, see remove_baseline
BASELINE_METHODS = {"snip": "subtract_baseline_rc1_snip", "als": "subtract_baseline_rc1_als"}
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
# The parent default (0.01) fits every noise maximum around the band, which is
# slow and makes the fit of the weaker 638 cm-1 band abort.
PEAK_PROMINENCE_MAD = 10


# A Raman spectrum has hundreds of points. Fewer are read from the map files of some instruments,
# which have a table with one row per spectrum.
MIN_POINTS = 50


class NotTwinable(Exception):
    """The pair does not satisfy a CWA 18134 prerequisite; the message says which."""


class NotEnoughPowers(NotTwinable):
    """A reference/twinned group cannot be twinned (too few usable powers)."""


def _percent_key(value, tolerance=0.0):
    """Power-pairing key for a laser_power_percent value.

    With tolerance > 0 values are snapped to the tolerance grid so that
    near-equal set points (e.g. 80 vs 80.4 %) still pair up.
    """
    if pd.isna(value):
        return None
    value = float(value)
    if tolerance and tolerance > 0:
        return round(round(value / tolerance) * tolerance, 4)
    return round(value, 6)


def _mw_table(frame):
    """laser_power_mW group means keyed by (round(percent, 4), round(time, 4))."""
    table = {}
    for (pct, time), group in frame.groupby(
        ["laser_power_percent", "time_ms" if "time_ms" in frame.columns else "integration_time_ms"]
    ):
        table[(round(float(pct), 4), round(float(time), 4))] = float(
            group["laser_power_mW"].mean()
        )
    return table


def _laser_wl_key(value):
    """Same int for 532, 532.0 and "532", so that the two instruments pair up."""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return value


def _attach_mw(frame, mw_table):
    """Re-attach laser_power_mW after average() dropped it (it is not a group col)."""
    frame["laser_power_mW"] = [
        mw_table.get(
            (
                round(float(pct), 4),
                round(float(time), 4),
            ),
            np.nan,
        )
        for pct, time in zip(frame["laser_power_percent"], frame["time_ms"])
    ]
    return frame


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
    df["device_id"] = f"{key} {instrument} {laser_wl}nm".strip()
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


def common_window(boundaries, *frames, source="spectrum"):
    """Part of boundaries that every spectrum of every frame covers.

    Formula 4 compares areas, which is only meaningful over the same range.
    """
    lo, hi = boundaries
    for frame in frames:
        lo = max([lo, *(min(spe.x) for spe in frame[source])])
        hi = min([hi, *(max(spe.x) for spe in frame[source])])
    return (float(lo), float(hi))


class QhiTwinningComponent(TwinningComponent):
    """TwinningComponent with CWA 18134 §6.5 quality-of-harmonization checks.

    On top of the parent's derive_model/process (CF = slope_R / slope_T):
    - _align() pairs the laser powers, one row per power on both sides:
      power_pairing "order" pairs the lowest with the lowest and so on up to the
      highest, "percent" only equal percentages (with an optional tolerance),
      so the parent's positional zip in normalize_by_laserpower_time never sees
      unbalanced frames; fewer than min_powers pairs raises
      NotEnoughPowers at construction time,
    - the normalized twinned intensities are regressed against the reference
      laser power; the parent uses the twinned instrument's own power, which
      scales CF by LP_T / LP_R whenever the two lasers differ,
    - failed 144 cm-1 peak fits are dropped before the regressions,
    - compute_qhi() applies Formula 4 per power pair against the reference area,
    - plot() shows the figures of CWA 18134 instead of those of the parent.
    """

    def __init__(
        self,
        twinned,
        reference,
        boundaries=(50, 2000),
        reference_band_cm1=144.0,
        grouping_cols=TWINNING_GROUPING_COLS,
        min_powers=5,
        power_tolerance=0.0,
        power_pairing="order",
        baseline=None,
    ):
        if power_pairing not in ("percent", "order"):
            raise ValueError(f"power_pairing must be 'percent' or 'order', got {power_pairing!r}")
        self.power_pairing = power_pairing
        self.baseline = baseline or BASELINE
        self.min_powers = min_powers
        self.power_tolerance = power_tolerance
        # capture mW means from the replicate frames before average() drops them
        mw_reference = _mw_table(reference)
        mw_twinned = _mw_table(twinned)
        super().__init__(
            twinned,
            reference,
            boundaries=boundaries,
            reference_band_nm=reference_band_cm1,
            grouping_cols=list(grouping_cols),
        )
        _attach_mw(self.reference, mw_reference)
        _attach_mw(self.twinned, mw_twinned)
        self.paired_powers = []
        self.unpaired_ref_powers = []
        self.unpaired_twin_powers = []
        self.qhi_mean = None
        self.qhi_min = None
        self._align()
        self.boundaries = common_window(self.boundaries, self.reference, self.twinned)
        if not self.boundaries[0] < self.reference_band_nm < self.boundaries[1]:
            raise NotTwinable(
                f"reference band {self.reference_band_nm:g} cm-1 is outside the range "
                f"{self.boundaries[0]:.0f}-{self.boundaries[1]:.0f} cm-1 usable on both "
                "instruments"
            )

    def _align(self):
        """Pair the laser powers and re-sort both frames by laser power.

        Kills the positional-zip and discarded-sort hazards: after this both
        frames have the same number of rows, one per power, ascending.
        """
        ref = self._power_keyed(self.reference)
        twin = self._power_keyed(self.twinned)
        percents = None
        if self.power_pairing == "order":
            ref, twin, percents = self._pair_by_order(ref, twin)
        common = sorted(set(ref["_pkey"]) & set(twin["_pkey"]))
        self.unpaired_ref_powers = sorted(set(ref["_pkey"]) - set(common))
        self.unpaired_twin_powers = sorted(set(twin["_pkey"]) - set(common))
        ref = ref.loc[ref["_pkey"].isin(common)].reset_index(drop=True)
        twin = twin.loc[twin["_pkey"].isin(common)].reset_index(drop=True)
        assert len(ref) == len(twin) == len(common), (
            "power alignment failed: "
            f"{len(ref)} ref vs {len(twin)} twinned rows for {len(common)} powers"
        )
        self.paired_powers = common
        if percents is not None:
            self.paired_powers, self.unpaired_ref_powers, self.unpaired_twin_powers = percents
        if len(common) < self.min_powers:
            raise NotEnoughPowers(
                f"unbalanced power sets: paired powers n={len(common)} "
                f"< min_powers={self.min_powers}; unpaired powers (%): "
                f"reference {self.unpaired_ref_powers}, twinned {self.unpaired_twin_powers}"
            )
        # CWA §5/§6.2: the regression abscissa must be the *measured* (calibrated
        # power meter) laser power — never percent x max-power. Fail with this
        # reason before the fit stage can misreport it as "peak fits failed".
        for side, frame in (("reference", ref), ("twinned", twin)):
            mw = pd.to_numeric(frame["laser_power_mW"], errors="coerce")
            if not (mw.notna() & (mw > 0)).all():
                raise NotEnoughPowers(
                    f"missing measured laser_power_mW (CWA §5, calibrated power "
                    f"meter) on the {side} instrument at "
                    f"{int((~(mw.notna() & (mw > 0))).sum())} paired power(s)"
                )
        self.reference = SpectraFrame.from_dataframe(ref.drop(columns="_pkey"), {})
        self.twinned = SpectraFrame.from_dataframe(twin.drop(columns="_pkey"), {})

    @staticmethod
    def _pair_by_order(ref, twin):
        """Pair LP_R1 with LP_T1, LP_R2 with LP_T2 ... by the measured mW.

        The two instruments may use different laser powers (CWA 18134 section 6.2),
        Formula 1 normalizes them. If one has more powers, evenly spread ones are
        used, always with the lowest and the highest.

        Returns:
            ref and twin with the pair number in _pkey, and the percentages:
            (pairs as "reference/twinned", unpaired reference, unpaired twinned).
        """
        n_pairs = min(len(ref), len(twin))
        frames, unpaired = [], []
        for frame in (ref, twin):
            frame = frame.sort_values("laser_power_mW").reset_index(drop=True)
            picked = np.linspace(0, len(frame) - 1, n_pairs).round().astype(int)
            unpaired.append(sorted(frame["_pkey"].drop(index=picked)))
            frames.append(frame.loc[picked].reset_index(drop=True))
        pairs = [f"{r:g}/{t:g}" for r, t in zip(frames[0]["_pkey"], frames[1]["_pkey"])]
        ref, twin = (frame.assign(_pkey=range(n_pairs)) for frame in frames)
        return ref, twin, (pairs, *unpaired)

    def _power_keyed(self, frame):
        frame = frame.sort_values(
            ["laser_power_percent", "laser_power_mW"]
        ).reset_index(drop=True)
        frame = frame.assign(
            _pkey=[_percent_key(v, self.power_tolerance) for v in frame["laser_power_percent"]]
        )
        # one row per power: where a participant alternated integration times at
        # the same set point, keep the longest exposure
        keep = frame.groupby("_pkey")["time_ms"].idxmax()
        if len(keep) < len(frame):
            logger.info(
                f"{len(frame) - len(keep)} shorter exposure(s) at an already "
                "measured laser power are not used for twinning"
            )
        return frame.loc[keep].reset_index(drop=True)

    def normalize_by_laserpower_time(self, source="spectrum", target="spectrum"):
        """Formulas 1-2, recording the laser power the result corresponds to."""
        super().normalize_by_laserpower_time(source=source, target=target)
        self.reference[NORMALIZED_MW] = self.reference["laser_power_mW"].astype(float)
        self.twinned[NORMALIZED_MW] = self.reference[NORMALIZED_MW].values

    def calc_peak_intensity(self, spe, boundaries=None, prominence_coeff=PEAK_PROMINENCE_MAD,
                            **kwargs):
        """Parent fit, started from maxima that stand out from the noise.

        The fit fails for very small intensities (counts divided by the exposure time), so
        it is done on the spectrum scaled to 1. If it fails, it is repeated in slightly narrower
        ranges (the Voigt fit can abort for a very good spectrum) and then with a lower
        prominence (weak bands).
        """
        scale = float(np.max(np.abs(spe.y)))
        if not scale > 0:
            return None, None, None
        if boundaries is None:
            boundaries = (self.reference_band_nm - 50, self.reference_band_nm + 50)
        low, high = boundaries
        messages = io.StringIO()  # the parent prints why a fit failed, also if a repeated one succeeds
        for margin, coeff in ((0, prominence_coeff), (5, prominence_coeff), (10, prominence_coeff),
                              (0, prominence_coeff / 2)):
            with contextlib.redirect_stdout(messages):
                intensity, position, fit = super().calc_peak_intensity(
                    spe * (1 / scale), boundaries=(low + margin, high - margin), prominence_coeff=coeff, **kwargs)
            if intensity is not None:
                return intensity * scale, position, fit
        logger.debug(messages.getvalue().strip())
        return None, None, None

    def laser_power_regression(self, df, boundaries=None, no_fit=False, source="spectrum"):
        """Intensity vs normalized laser power, without the failed peak fits.

        calc_peak_intensity returns (None, None, None) on any exception and
        LinearRegression.fit then throws on the Nones; rows whose 144 cm-1 fit
        failed are excluded and, if too few remain, NotEnoughPowers is raised.
        """
        if boundaries is None:
            boundaries = (self.reference_band_nm - 50, self.reference_band_nm + 50)
        for index, row in df.iterrows():
            peak_intensity, peak_position, _ = self.calc_peak_intensity(
                row[source], boundaries=boundaries, no_fit=no_fit
            )
            if peak_intensity is None:
                logger.warning(f"{row['device_id']}: no fit of the {self.reference_band_nm:g} cm⁻¹ band at "
                               f"{row['laser_power_mW']:g} mW, this laser power is not used")
            df.at[index, "peak_intensity"] = peak_intensity
            df.at[index, "peak_position"] = peak_position
        fit_df = df.dropna(subset=["peak_intensity"])
        if len(fit_df) < self.min_powers:
            raise NotEnoughPowers(
                f"peak fits failed (n={len(fit_df)} < min_powers={self.min_powers})"
            )
        return LinearRegression().fit(
            fit_df[[NORMALIZED_MW]].values, fit_df["peak_intensity"].values
        )

    def derive_model(self):
        """CF (section 6.4), then harmonize the twinned spectra (section 6.5(b)).

        The steps of the parent, with the same baseline settings per cm-1 for all spectra.
        """
        for frame in (self.reference, self.twinned):
            frame.trim(boundaries=self.boundaries, source="spectrum", target="spe_processed")
        self.normalize_by_laserpower_time(source="spe_processed", target="spe_processed")
        lines = []
        for frame in (self.reference, self.twinned):
            remove_baseline(frame, self.baseline)
            frame.spe_area(boundaries=self.boundaries, source="spe_processed", target="area")
            model = self.laser_power_regression(frame, source="spe_processed")
            lines.append((model.intercept_, model.coef_[0]))
        self.linreg_reference, self.linreg_twinned = lines
        self.correction_factor = self.linreg_reference[1] / self.linreg_twinned[1]
        self.twinned["correction_factor"] = self.correction_factor
        self.process(self.twinned, source="spe_processed", target="spectrum_harmonized")

    def _r2(self, frame):
        usable = frame.dropna(subset=["peak_intensity", NORMALIZED_MW])
        if len(usable) < 2:
            return None
        corr = np.corrcoef(
            usable[NORMALIZED_MW].astype(float), usable["peak_intensity"].astype(float)
        )[0, 1]
        return float(corr**2)

    def compute_qhi(self):
        """Formula 4 per power pair: Q_HI = 1 - |A_R - A_T| / A_R.

        A_T is taken on the CF-harmonized spectrum (area_harmonized from
        process()), A_R on the identically pre-processed reference (area).
        Both frames are aligned one-row-per-power by _align(), so positional
        pairing is safe.

        Returns:
            tidy DataFrame per power pair; self.qhi_mean / self.qhi_min updated.
        """
        ref, twin = self.reference, self.twinned
        df = pd.DataFrame(
            {
                "laser_power_percent": ref["laser_power_percent"].values,
                "laser_power_percent_twinned": twin["laser_power_percent"].values,
                "laser_power_mW_ref": ref["laser_power_mW"].values,
                "laser_power_mW_twinned": twin["laser_power_mW"].values,
                "A_ref": ref["area"].values,
                "A_twinned_harmonized": twin["area_harmonized"].values,
            }
        )
        df["Q_HI"] = 1.0 - (df["A_ref"] - df["A_twinned_harmonized"]).abs() / df["A_ref"]
        self.qhi_mean = float(df["Q_HI"].mean())
        self.qhi_min = float(df["Q_HI"].min())
        return df

    def summary_fields(self):
        """Regression/CF/Q_HI scalars for the twinning results table."""
        return {
            # without those where the fit of the band failed
            "n_powers_fit": int(min(self.reference["peak_intensity"].notna().sum(),
                                    self.twinned["peak_intensity"].notna().sum())),
            "paired_powers": ";".join(str(p) for p in self.paired_powers),
            "unpaired_ref_powers": ";".join(str(p) for p in self.unpaired_ref_powers),
            "unpaired_twin_powers": ";".join(str(p) for p in self.unpaired_twin_powers),
            "intercept_ref": self.linreg_reference[0],
            "slope_ref": self.linreg_reference[1],
            "intercept_twin": self.linreg_twinned[0],
            "slope_twin": self.linreg_twinned[1],
            "r2_ref": self._r2(self.reference),
            "r2_twin": self._r2(self.twinned),
            "CF": self.correction_factor,
            "Q_HI_mean": self.qhi_mean,
            "Q_HI_min": self.qhi_min,
            "verdict": "PASS" if self.qhi_mean is not None and self.qhi_mean > 0.9 else "FAIL",
        }

    def validation_qhi(self, ref_extra, twin_extra, source="spectrum"):
        """Section 6.5 validation at additional laser powers excluded from the fit.

        Multiplies the validation twinned spectra by CF * LP_R/LP_T * t_R/t_T
        (Formulas 1-2) and compares the areas to the reference, as compute_qhi
        does for the fitting powers. Returns an empty frame when either side has
        no validation rows (silent skip, never fails the run).
        """
        columns = ["laser_power_percent", "laser_power_percent_twinned", "A_ref", "A_twinned_harmonized", "Q_HI"]
        if ref_extra is None or twin_extra is None:
            return pd.DataFrame(columns=columns)
        if len(ref_extra) == 0 or len(twin_extra) == 0:
            return pd.DataFrame(columns=columns)
        ref = _average_keep_mw(ref_extra, self.grouping_cols)
        twin = _average_keep_mw(twin_extra, self.grouping_cols)
        ref, twin = self._power_keyed(ref), self._power_keyed(twin)
        if self.power_pairing == "order":
            ref, twin, _ = self._pair_by_order(ref, twin)
        keys_ref, keys_twin = list(ref["_pkey"]), list(twin["_pkey"])
        common = sorted(set(keys_ref) & set(keys_twin))
        if not common:
            return pd.DataFrame(columns=columns)
        # loc/reset_index drop SpectraFrame back to DataFrame (pandas subclass
        # metadata is not propagated) — rewrap so trim stays available
        ref = SpectraFrame(ref.loc[[k in common for k in keys_ref]].drop(columns="_pkey").reset_index(drop=True))
        twin = SpectraFrame(twin.loc[[k in common for k in keys_twin]].drop(columns="_pkey").reset_index(drop=True))

        ref = ref.trim(boundaries=self.boundaries, source=source, target="spe_processed")
        twin = twin.trim(boundaries=self.boundaries, source=source, target="spe_processed")
        # CWA §6.3 order: Formula 1 (power) and Formula 2 (time), then baseline
        for (_, row_reference), (index_twinned, row_twinned) in zip(
            ref.iterrows(), twin.iterrows()
        ):
            twin.at[index_twinned, "spe_processed"] = (
                row_twinned["spe_processed"]
                * (row_reference["laser_power_mW"] / row_twinned["laser_power_mW"])
                * (row_reference["time_ms"] / row_twinned["time_ms"])
            )
        remove_baseline(ref, self.baseline)
        remove_baseline(twin, self.baseline)
        ref.spe_area(boundaries=self.boundaries, source="spe_processed", target="area")
        self.process(twin, source="spe_processed", target="spectrum_harmonized")

        df = pd.DataFrame(
            {
                "laser_power_percent": ref["laser_power_percent"].values,
                "laser_power_percent_twinned": twin["laser_power_percent"].values,
                "A_ref": ref["area"].values,
                "A_twinned_harmonized": twin["area_harmonized"].values,
            }
        )
        df["Q_HI"] = 1.0 - (df["A_ref"] - df["A_twinned_harmonized"]).abs() / df["A_ref"]
        return df

    def harmonize_sample(self, twin_frame, ref_frame=None):
        """Section 7: apply the CF to another sample of the twinned instrument.

        With a measurement of the same sample on the reference instrument, the
        spectra are normalized to its laser power and integration time (Formulas
        1-2) and Q_HI is calculated. Without one, they keep their own conditions:
        the result is what the reference would measure at the same power and time.

        Returns:
            (table, twinned, reference): one row per measurement condition, the
            harmonized SpectraFrame and the one-row reference frame (or None).
        """
        twin = SpectraFrame(
            _average_keep_mw(twin_frame, self.grouping_cols).reset_index(drop=True))
        ref = None
        frames = [twin]
        if ref_frame is not None and len(ref_frame):
            ref = _average_keep_mw(ref_frame, self.grouping_cols)
            # one reference condition: the one that collected most light
            best = (ref["laser_power_mW"] * ref["time_ms"]).astype(float).values.argmax()
            ref = SpectraFrame(ref.iloc[[best]].reset_index(drop=True))
            frames.append(ref)
        window = common_window(self.boundaries, *frames)
        for frame in frames:
            frame.trim(boundaries=window, target="spe_processed")
        lp_twin = twin["laser_power_mW"].astype(float).values
        time_twin = twin["time_ms"].astype(float).values
        lp_ref = lp_twin if ref is None else np.full(len(twin), float(ref["laser_power_mW"].iloc[0]))
        time_ref = time_twin if ref is None else np.full(len(twin), float(ref["time_ms"].iloc[0]))
        if ref is not None:
            for index, scale in enumerate(lp_ref / lp_twin * time_ref / time_twin):
                twin.at[index, "spe_processed"] = twin.at[index, "spe_processed"] * scale
        remove_baseline(twin, self.baseline)
        twin.multiply(self.correction_factor, source="spe_processed", target="spectrum_harmonized")
        twin.spe_area(boundaries=window, source="spectrum_harmonized", target="area_harmonized")
        area_ref = np.nan
        if ref is not None:
            remove_baseline(ref, self.baseline)
            ref.spe_area(boundaries=window, source="spe_processed", target="area")
            area_ref = float(ref["area"].iloc[0])
        table = pd.DataFrame({
            "sample": twin["sample"].values,
            "laser_power_mW_twinned": lp_twin,
            "time_ms_twinned": time_twin,
            "laser_power_mW_harmonized": lp_ref,
            "time_ms_harmonized": time_ref,
            "CF": self.correction_factor,
            "A_ref": area_ref,
            "A_twinned_harmonized": twin["area_harmonized"].values,
        })
        table["Q_HI"] = 1.0 - (table["A_ref"] - table["A_twinned_harmonized"]).abs() / table["A_ref"]
        return table, twin, ref

    def plot(self):
        """Laser power regression, corrected intensities (section 6.5(a)) and Q_HI, see twinning_plots."""
        return plot_evaluation(self)


def remove_baseline(frame, baseline, source="spe_processed", target="spe_processed"):
    """Remove the baseline of all spectra with the same algorithm and settings.

    CWA 18134 section 6.3 asks for the same criterion for all. The algorithms of ramanchada2 count in
    points, and the instruments have between 0.4 and 5 cm-1 per point: the baseline is calculated on
    the spectrum interpolated to 1 cm-1 and subtracted from the measured points.

    baseline: "method", a key of BASELINE_METHODS, and the arguments of its function in ramanchada2.
    """
    options = dict(baseline)
    method = options.pop("method", None)
    if method not in BASELINE_METHODS:
        raise ValueError(f"baseline method must be one of {list(BASELINE_METHODS)}, got {method!r}")
    for index, row in frame.iterrows():
        spe = row[source]
        x = np.arange(spe.x[0], spe.x[-1] + 1)
        even = Spectrum(x=x, y=np.interp(x, spe.x, spe.y))
        background = even.y - getattr(even, BASELINE_METHODS[method])(**options).y
        flat = spe * 1.0
        flat.y = spe.y - np.interp(spe.x, x, background)
        frame.at[index, target] = flat


def _average_keep_mw(frame, grouping_cols=TWINNING_GROUPING_COLS):
    """Average replicates and restore the laser_power_mW column (dropped by
    SpectraFrame.average when mW is not a grouping column)."""
    mw_table = _mw_table(frame)
    averaged = frame.average(grouping_cols=list(grouping_cols))
    return _attach_mw(averaged, mw_table)