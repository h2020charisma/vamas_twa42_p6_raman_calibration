"""State of the data of each participant: what is good, what is bad, what is missing.

Used by participants_status.py and by the include-participant skill.
"""
import os

import numpy as np
import pandas as pd
import ramanchada2.misc.constants as rc2const
from ramanchada2.spectrum import Spectrum

from ramanchada2.protocols.calibration.interpolators import CustomPChipInterpolator
from utils import (calibrate_sample, find_intensity_standards, get_config_units,
                   load_calibration_model, load_ycalibration_models, parse_numeric_value, trim_sample, MERGED,
                   units_tag, SI_PEAK_CM1)


def reference_band(bands, near):
    """Position (cm-1) of the band of a ramanchada2 reference list that is nearest to ``near``."""
    return min(bands, key=lambda band: abs(band - near))


# cm-1: ASTM E1840 (APAP, PST), CWA 18133 (Si, CAL). from the lists of ramanchada2
REFERENCES = {
    "S0B": [SI_PEAK_CM1], "S0N": [SI_PEAK_CM1],
    "CAL": [reference_band(rc2const.calcite_cwa, near) for near in (281, 712, 1086)],
    "PST": [reference_band(rc2const.PST_RS_dict, near) for near in (621, 1001, 1032, 1602, 3054)],
    "APAP": [reference_band(rc2const.APAP_RS_dict, near) for near in (391, 858, 1169, 1324, 1648, 2931)],
}
# sample tags of the template; other tags of env.yaml are renamed to these, see standard_tags
SAMPLES = ["Neon", "S0B", "S0N", "CAL", "PST", "APAP", "TiPS_PS", "TiPS_Ti"]
NAMES = {"Neon": "Neon", "S0B": "silicon", "S0N": "silicon S0N", "CAL": "calcite", "PST": "polystyrene",
         "APAP": "paracetamol", "TiPS_PS": "TiPS polystyrene", "TiPS_Ti": "TiPS TiO2"}
GOOD, REMARKS, NOT_CALIBRATED = "Good", "Usable, with remarks", "Not calibrated"
SUPPORTING = "Calibration spectra only"
NOT_USED = "Not used"
READY, USABLE, NOT_READY, NOT_POSSIBLE = "data complete", "usable, with remarks", "data incomplete", "not possible"
CALIBRATION_SAMPLES = [s for s in SAMPLES if not s.startswith("TiPS")]
MIN_POWERS = 5  # CWA 18134, section 6.2
MIN_USABLE_POWERS = 4  # twinning_min_powers of pipeline.twinning.yaml
CALCITE = reference_band(REFERENCES["CAL"], 1086)
POLYSTYRENE = reference_band(REFERENCES["PST"], 1001)
PARACETAMOL = reference_band(REFERENCES["APAP"], 858)
# CWA 18133 Table 3: SNR = (S - B) / N of the peaks to be analysed
SNR_MIN, SNR_IDEAL = 8, 100
SNR_PEAKS = {"S0B": SI_PEAK_CM1, "S0N": SI_PEAK_CM1, "CAL": CALCITE, "PST": POLYSTYRENE, "APAP": PARACETAMOL,
             "TiPS_PS": POLYSTYRENE, "TiPS_Ti": 639.}
FLAT = (1800, 2600)  # cm-1, none of the samples has peaks here
NITROGEN = (2300, 2360)  # except for the air in the laser path


def peak_position(spe, near, window=12):
    """Peak position by a parabola through the top of the highest point near a reference.

    None if there is no peak. The window is wider for spectra with few points.
    """
    if not len(spe.x) or not spe.x.min() < near < spe.x.max():
        return None
    step = abs(np.gradient(spe.x)[np.argmin(abs(spe.x - near))])
    keep = np.flatnonzero(abs(spe.x - near) < max(window, 4 * step))
    if len(keep) < 5:
        return None
    x, y = spe.x[keep], spe.y[keep]
    i = int(np.argmax(y))
    edge = np.median(np.r_[y[:2], y[-2:]])
    if i in (0, len(y) - 1) or y[i] - edge < 5 * spe.y_noise_MAD():
        return None
    top = np.flatnonzero(y - edge > .6 * (y[i] - edge))
    top = top[abs(top - i) <= max(2, len(top))]
    if len(top) < 3:
        top = np.arange(i - 1, i + 2)
    a, b, _ = np.polyfit(x[top] - x[i], y[top], 2)
    return float(x[i] - b / (2 * a)) if a < 0 else float(x[i])


def noise_level(spe, flat=FLAT):
    """Standard deviation of the noise in a flat region without peaks (CWA 18133 Table 3).

    The region is divided in parts of about 25 points and the slope of each part is removed,
    so that a broad background is not counted as noise; the result is the median of the parts.
    If the spectrum does not cover the region (flat=None, or less than 20 points) it is estimated from the
    differences of neighbouring points, y_noise_MAD, which is 0.954 of the standard
    deviation for normally distributed noise.
    """
    if flat is not None:
        keep = (spe.x > flat[0]) & (spe.x < flat[1]) & ~((spe.x > NITROGEN[0]) & (spe.x < NITROGEN[1]))
        if keep.sum() >= 20:
            parts = np.array_split(np.argsort(spe.x[keep]), max(1, round(keep.sum() / 25)))
            x, y = spe.x[keep] - np.mean(flat), spe.y[keep]
            return float(np.median([np.std(y[p] - np.polyval(np.polyfit(x[p], y[p], 1), x[p]), ddof=2) for p in parts]))
    return float(spe.y_noise_MAD() / .954)


def signal_to_noise(spe, peak=None, window=12):
    """(S - B) / N of a peak; of the strongest line if peak is None (Neon, which has no flat region)."""
    if peak is None:
        signal = spe.y.max() - np.median(spe.y)
        noise = noise_level(spe, None)
    else:
        if not spe.x.min() < peak < spe.x.max():
            return np.nan
        step = abs(np.gradient(spe.x)[np.argmin(abs(spe.x - peak))])
        y = spe.y[abs(spe.x - peak) < max(window, 4 * step)]
        signal = y.max() - np.median(np.r_[y[:2], y[-2:]])
        noise = noise_level(spe)
    return float(signal / noise) if noise > 0 else np.nan


def standard_tags(df, tags):
    """Rows with the tags of env.yaml renamed to those of SAMPLES, which are used here.

    A sample with a standard tag that is not in use gets the name "unused <tag>"; if two standard
    tags are exchanged (si_tag S0N), both are renamed.

    Args:
        tags: dict of the standard tag and the one of env.yaml
    """
    changed = {standard: tag for standard, tag in tags.items() if tag and tag != standard}
    names = {tag.lower(): standard for standard, tag in changed.items()}
    for standard, tag in changed.items():
        names.setdefault(standard.lower(), tag if tag in SAMPLES else f"unused {standard}")

    def rename(name):
        for tag in sorted(names, key=len, reverse=True):
            if str(name).lower().startswith(tag):
                return names[tag] + str(name)[len(tag):]
        return name
    return df.assign(sample=df["sample"].map(rename)) if changed else df


def sample_titles(tags):
    """Tags of env.yaml by the standard tag, for the tables."""
    titles = {sample: tags.get(sample) or sample for sample in SAMPLES}
    for standard, tag in tags.items():
        if tag in SAMPLES and tag != standard and titles[tag] == tag:
            titles[tag] = standard
    return titles


def of_sample(df, sample):
    """Rows of a sample; participants add suffixes (APAP_tablet) and change the case (TIPS_Ti)."""
    rows = df[df["sample"].astype(str).str.lower().str.startswith(sample.lower())]
    # the spectrum merged from repeats, the one that is used, comes first
    return rows.iloc[np.argsort((rows["overexposed"] != MERGED).values, kind="stable")]


def peak_errors(subtracted, calmodel, units=lambda sample: "cm-1"):
    """Peak position errors, cm-1: DataFrame of sample, reference, before, after calibration."""
    found = []
    for sample, references in REFERENCES.items():
        spectra = [s for s in of_sample(subtracted, sample)["spectrum"] if hasattr(s, "x")]
        if not spectra:
            continue
        raw = spectra[0]
        cal = None
        if calmodel is not None:
            cal = calmodel.apply_calibration_x(raw, spe_units=units(sample))
            order = np.argsort(cal.x)
            cal = Spectrum(x=cal.x[order], y=cal.y[order])
        for ref in references:
            before = peak_position(raw, ref) if units(sample) == "cm-1" else None
            after = None if cal is None else peak_position(cal, ref)
            found.append((sample, ref, *(np.nan if p is None else p - ref for p in (before, after))))
    return pd.DataFrame(found, columns=["sample", "reference", "before", "after"]).dropna(
        subset=["before", "after"], how="all")


def corrected_pst_ratio(subtracted, calmodel, ycalmodel):
    """Polystyrene 1602 / 1001 band height before and after the intensity correction."""
    spectra = [s for s in of_sample(subtracted, "PST")["spectrum"] if hasattr(s, "x")]
    if not spectra:
        return None
    _, xcal, xycal = calibrate_sample(spectra[0], calmodel, ycalmodel)

    def ratio(s):
        a, b = (s.y[abs(s.x - v) < 8] for v in (reference_band(REFERENCES["PST"], 1602), POLYSTYRENE))
        return float(a.max() / b.max()) if len(a) and len(b) and b.max() != 0 else np.nan
    return ratio(xcal), ratio(xycal)


def intensity_factor(ycalmodel, x):
    """Factor of the intensity correction at x, relative to 1000 cm-1."""
    def factor(v):
        return np.asarray(ycalmodel.ref.Y(v), float) / np.asarray(ycalmodel.model(v), float)
    return factor(np.asarray(x, float)) / factor(np.array([1000.]))[0]


def compare_intensity_standards(subtracted, calmodel, ycalmodels, shifts=(300, 640, 1600, 2000, 2500, 3000)):
    """One row per intensity standard of an optical path, to see if they agree.

    fit_deviation_percent is the rms difference between the measured spectrum of the
    standard and the curve fitted to it, relative to the maximum. It is large if the
    spectrum does not have the shape described by the certificate. It is empty if the
    fit failed and the measured spectrum itself is interpolated (column model).

    Args:
        ycalmodels: dict of certificate id and model
    """
    rows = []
    for cert, model in ycalmodels.items():
        spe = model.spe.trim_axes(method="x-axis", boundaries=model.ref.raman_shift)
        interpolated = isinstance(model.model, CustomPChipInterpolator)
        y = spe.y / np.max(np.abs(spe.y))
        row = {"certificate": cert, "model": "interpolation" if interpolated else "fitted curve",
               "fit_deviation_percent": np.nan if interpolated else
               100 * float(np.sqrt(np.mean((y - model.model(spe.x)) ** 2)))}
        lo, hi = max(model.ref.raman_shift[0], min(spe.x)), min(model.ref.raman_shift[1], max(spe.x))
        for shift, value in zip(shifts, intensity_factor(model, shifts)):
            row[f"factor_{shift}"] = value if lo <= shift <= hi else np.nan
        try:
            ratios = None if calmodel is None else corrected_pst_ratio(subtracted, calmodel, model)
        except Exception:
            ratios = None
        row["pst_1602_1001_before"], row["pst_1602_1001_after"] = ratios or (np.nan, np.nan)
        rows.append(row)
    return pd.DataFrame(rows)


def _unknown(value):
    return pd.isna(value) or str(value).strip() in ("", "?", "nan")


def _names(samples):
    return ", ".join(NAMES[s] for s in samples)


def _lost_files(raw, samples, all_lost):
    """What to ask for if files named in the template are not in the data folder."""
    found = []
    for s in samples:
        names = {os.path.basename(str(f)) for f in of_sample(raw, s)["file_name"]}
        lost = sorted((names & all_lost) - {"?"})
        if "?" in names & all_lost:
            unnamed = of_sample(raw, s)["file_name"].map(lambda f: os.path.basename(str(f)) == "?")
            found.append(f"file names of {unnamed.sum()} {NAMES[s]} spectra")
        if lost:
            found.append(f"{NAMES[s]} files: {', '.join(lost)}" if len(lost) <= 3 else f"{len(lost)} {NAMES[s]} files, see the list")
    return found


def twinning_needs(measured, subtracted, x_state, y_state, certificates, relative_power=False):
    """State and missing data for twinning, CWA 18134: TiPS TiO2 at 5 or more known laser powers.

    twinning.py uses the spectra as measured if there is no background, and MIN_USABLE_POWERS
    are enough for it, so these are needed but do not make the twinning impossible.

    Args:
        measured: rows of the optical path as measured, without the background spectra
        subtracted: rows with subtracted background
        relative_power: % is used if no mW is known ("relative_laser_power" in the configuration)
    """
    tips, usable = of_sample(measured, "TiPS_Ti"), of_sample(subtracted, "TiPS_Ti")
    needs = []
    if not certificates:
        return NOT_POSSIBLE, ["no certified intensity standard exists for this laser"]
    if x_state == "not calibrated":
        needs.append("the wavenumber calibration")
    if y_state != "good":
        needs.append("the intensity calibration")
    calibrated = not needs
    rows = tips if len(tips) else usable
    if not len(rows):
        return NOT_READY, needs + [f"TiPS TiO2 at {MIN_POWERS} or more laser powers, with background"]
    overexposed = rows["overexposed"].astype(str).str.upper().isin(["YES", "TRUE"])
    if not len(usable):
        needs.append("background of TiPS TiO2")
    if overexposed.all():
        needs.append("TiPS TiO2 that is not overexposed")
    percent, power, time = (rows[c].map(parse_numeric_value) if c in rows else pd.Series(np.nan, rows.index)
                            for c in ("laser_power_percent", "laser_power_mW", "integration_time_ms"))
    lit = (percent != 0) & (power != 0)
    percent, power, time, overexposed = percent[lit], power[lit], time[lit], overexposed[lit]
    same_percent = percent.nunique() == 1 and power.max() > 1.5 * power.min()
    level = percent if percent.notna().any() and not same_percent else power  # % is only a name
    if level.nunique() < MIN_POWERS:
        needs.append(f"TiPS TiO2 at {MIN_POWERS} or more laser powers (now {level.nunique()})")
    column = "laser_power_percent" if level is percent else "laser_power_mW"
    if len(usable) and usable[column].map(parse_numeric_value).nunique() < min(level.nunique(), MIN_POWERS):
        needs.append("background of TiPS TiO2 for every exposure time and power")
    for name, bad in (("laser power in %", (percent.isna() & percent.notna().any()) | same_percent), ("laser power in mW", power.isna()),
                      ("exposure time", time.isna())):
        if bad.any():
            needs.append(f"{name} of " + ("TiPS TiO2" if bad.all() else f"{bad.sum()} of the {len(bad)} TiPS TiO2 spectra"))
    if not needs:
        return READY, needs
    if relative_power and power.isna().all():
        power = percent
    enough = level[power.notna() & time.notna() & ~overexposed].nunique() >= MIN_USABLE_POWERS
    return (USABLE if calibrated and enough and not same_percent else NOT_READY), needs


def optical_path_status(df, laser_wl, optical_path, certificates, calmodels=None, ycalmodels=None,
                        resolution=None, neon=None, units=lambda sample: "cm-1", max_error=1.0,
                        skipped=None, relative_power=False):
    """One row of the status table.

    needed_calibration and needed_twinning list what to ask the participant for. Only the
    calibration counts for the overall state.

    Args:
        df: all rows of the participant, as saved by spectraframe_load.py
        certificates: ids of the intensity standards for this laser wavelength
        calmodels, ycalmodels: folders of the saved models, None if not calibrated
        resolution: row of resolution_summary.csv, or None
        neon: matched Ne peaks of this optical path (matched_peaks.csv), or None
        units: function giving the x axis units of a sample
        max_error: mean sample peak error in cm-1 that is still good
        skipped: reason of the skip flag, or None
        relative_power: see twinning_needs
    """
    all_subtracted = df[df["background"] == "BACKGROUND_SUBTRACTED"]
    rows = df[(df["laser_wl"] == laser_wl) & (df["optical_path"] == optical_path)]
    subtracted = all_subtracted[(all_subtracted["laser_wl"] == laser_wl) & (all_subtracted["optical_path"] == optical_path)]
    raw = rows[rows["background"] != "BACKGROUND_SUBTRACTED"]
    raw = raw[raw["overexposed"] != "HDR_MERGE"]
    first = rows.iloc[0]
    good, bad, needed, numbers = [], [], [], {}

    present = {s: len(of_sample(raw[raw["background"] != "BACKGROUND_ONLY"], s)) > 0
               or len(of_sample(subtracted, s)) > 0 for s in SAMPLES}
    used = {s: len(of_sample(subtracted, s)) > 0 for s in SAMPLES}
    presence = {s: "yes" if used[s] else "no background" if present[s] else "-" for s in SAMPLES}

    # wavenumber
    model = None if calmodels is None else load_calibration_model(laser_wl, optical_path, calmodels)
    try:
        errors = peak_errors(subtracted, model, units)
    except Exception as err:
        errors = pd.DataFrame(columns=["before", "after"], dtype=float)
        bad.append(f"sample peaks cannot be checked ({err})")
    both = errors.dropna(subset=["before", "after"]) if model is not None else errors
    before, after = (float(both[c].abs().mean()) if both[c].notna().any() else np.nan for c in ("before", "after"))
    numbers.update(error_before=before, error_after=after)
    if model is None:
        x_state = "not calibrated"
        cause = [NAMES[s] for s in ("Neon", "S0B") if not used[s]]
        reason = skipped or (f"no usable {' and '.join(cause)}" if cause else "the calibration failed")
        bad.append(f"no wavenumber calibration: {reason}")
        if np.isfinite(before):
            good.append(f"original axis within {before:.1f} cm-1") if before <= max_error else bad.append(
                f"original axis off by {before:.1f} cm-1")
    elif not np.isfinite(after):
        x_state = "not verified"
        bad.append("calibrated peak positions cannot be verified")
    else:
        x_state = "good" if after <= max_error else "poor"
        change = f"{after:.2f} cm-1" + (f" (was {before:.2f})" if np.isfinite(before) else "")
        good.append(f"mean peak error {change}") if x_state == "good" else bad.append(f"mean peak error {change}")
        if np.isfinite(before) and after > before + .2:
            bad.append("calibration makes the peak positions worse")
        far = both[both["after"].abs() > 3 * max_error]
        if len(far):
            bad.append("peaks off by more than %g cm-1: " % (3 * max_error) + ", ".join(
                f"{NAMES[s]} {r:.0f} ({a:+.1f})" for s, r, a in zip(far["sample"], far["reference"], far["after"])))
    if neon is not None and len(neon):
        numbers["neon_error_nm"] = float((neon["spe"] - neon["reference"]).abs().median())

    # intensity
    standards = find_intensity_standards(all_subtracted, laser_wl, optical_path, certificates)
    y_state = "no standard"
    if not certificates:
        y_state = "no certificate"
        bad.append(f"no certified intensity standard exists for {laser_wl:.0f} nm")
    elif not standards:
        needed.append(f"intensity standard for {laser_wl:.0f} nm (LED or NIST SRM), with background")
    else:
        source = {r["optical_path"] for r in standards.values()} - {optical_path}
        shared = f" (measured on {', '.join(sorted(source))})" if source else ""
        numbers["intensity_standard"] = ", ".join(standards) + shared
        models = [] if ycalmodels is None or model is None else load_ycalibration_models(
            laser_wl, optical_path, ycalmodels)
        if not models:
            y_state = "not calibrated"
            if model is not None:
                bad.append("intensity calibration failed")
        else:
            if len(standards) > 1:
                chosen = getattr(getattr(models[0], "ref", None), "id", None)
                numbers["intensity_standard"] = ", ".join(
                    f"{c} (used)" if c == chosen else c for c in standards) + shared
            try:
                ratios = corrected_pst_ratio(subtracted, model, models[0])
            except Exception:
                ratios = (np.nan, np.nan)
            if ratios is None:
                y_state = "not verified"
            elif np.isfinite(ratios[1]) and ratios[1] > 0:
                y_state = "good"
                good.append("intensity corrected" + shared)
                numbers["pst_ratio_before"], numbers["pst_ratio_after"] = ratios
            else:
                y_state = "poor"
                dark = [cert for cert, r in standards.items() if np.mean(r["spectrum"].y) < 0]
                needed += [f"background of {cert}, measured with the LED off" for cert in dark]
                bad.append("intensity correction gives no valid values" + (
                    f": the background of {', '.join(dark)} is stronger than its spectrum" if dark else ""))

    # resolution
    # CWA 18133 limits the width of the Ne lines, not the spectral resolution from calcite
    r_state = "not available"
    if resolution is not None and pd.notna(resolution["max_neon_fwhm_nm"]):
        width = float(resolution["max_neon_fwhm_nm"])
        numbers["neon_width_nm"] = width
        r_state = "within CWA limit" if str(resolution["within_cwa_boundary"]) == "True" else "outside CWA limit"
        if r_state == "outside CWA limit":
            bad.append(f"Ne lines up to {width:.2f} nm wide, the CWA limit is 0.8 nm")
        value, centre = resolution["spectral_resolution"], resolution["calcite_center"]
        if pd.notna(value) and abs(centre - CALCITE) >= 3:
            bad.append(f"spectral resolution not valid, calcite peak at {centre:.0f} instead of 1086 cm-1")
        elif pd.notna(value) and str(resolution["sres_plausible"]) == "False":
            bad.append("spectral resolution not reliable, the calcite peak is narrower than the Ne lines")
        elif pd.notna(value):
            numbers["resolution"] = float(value)
            good.append(f"spectral resolution {value:.1f} cm-1")
        if str(resolution["uniform_grid"]) == "True":
            bad.append("axis resampled by the instrument software")

    # data
    absent = [s for s in CALIBRATION_SAMPLES if not present[s]]
    if absent:
        needed.insert(0, _names(absent))
    unused = [s for s in CALIBRATION_SAMPLES if present[s] and not used[s]]
    if unused:
        needed.append("background of " + _names(unused))
    lost = {os.path.basename(str(f)) for f in raw["file_name"] if not os.path.isfile(str(f))}
    needed += _lost_files(raw, CALIBRATION_SAMPLES, lost)
    snr = {}
    for s in SAMPLES:
        spectra = of_sample(subtracted, s)
        if s == "Neon":  # the merged spectrum has another scale
            spectra = spectra[spectra["overexposed"] != "HDR_MERGE"]
        values = [signal_to_noise(v, SNR_PEAKS.get(s)) for v in spectra["spectrum"] if hasattr(v, "y") and len(v.y) > 20]
        if values and np.isfinite(values).any():
            # the calibration uses all Neon spectra, but only the first spectrum of the other samples;
            # TiPS is measured at several laser powers and is not used in the calibration
            snr[s] = np.nanmax(values) if s in ("Neon", "TiPS_PS", "TiPS_Ti") else values[0]
            if snr[s] < SNR_MIN <= np.nanmax(values):
                bad.append(f"the first spectrum of {NAMES[s]} is used, but another one has less noise")
    numbers.update({f"snr_{s}": round(v, 1) for s, v in snr.items()})
    noisy = {s: v for s, v in snr.items() if v < SNR_MIN}
    if noisy:
        bad.append(f"signal to noise below {SNR_MIN}, the CWA minimum: " + ", ".join(f"{NAMES[s]} ({v:.0f})" for s, v in noisy.items()))
        weak = [s for s in noisy if s in CALIBRATION_SAMPLES]
        needed += [f"{_names(weak)} with a stronger signal (longer exposure)"] if weak else []
    elif snr and min(snr.values()) >= SNR_IDEAL:
        good.append(f"signal to noise above {SNR_IDEAL} for all samples")
    elif snr:
        low = min(snr, key=snr.get)
        good.append(f"signal to noise above {SNR_MIN} for all samples (lowest {snr[low]:.0f}, {NAMES[low]})")
    dark = subtracted["laser_power_mW"].map(parse_numeric_value) == 0  # a background spectrum minus itself
    negative = [s for s in SAMPLES if any(hasattr(v, "y") and np.mean(v.y) < 0 for v in of_sample(
        subtracted[~dark | (subtracted["sample"] == "Neon")], s)["spectrum"])]
    if negative:
        bad.append("wrong intensities (negative) in some spectra of " + _names(negative))
    measured = raw[raw["background"] != "BACKGROUND_ONLY"]
    over = [s for s in SAMPLES if len(of_sample(measured, s))
            and of_sample(measured, s)["overexposed"].astype(str).str.upper().isin(["YES", "TRUE"]).all()]
    if over:
        bad.append("all spectra overexposed: " + _names(over))
        if set(over) & set(CALIBRATION_SAMPLES):
            needed.append(_names([s for s in over if s in CALIBRATION_SAMPLES]) + " that is not overexposed")
    details = [n for c, n in (("instrument_make", "make"), ("instrument_model", "model"), ("grating", "grating"))
               if _unknown(first[c])]
    if details:
        needed.append("instrument details: " + ", ".join(details))

    if model is None:
        overall = NOT_CALIBRATED
    else:
        overall = REMARKS if bad or needed else GOOD
    twinning, needed_twinning = twinning_needs(measured, subtracted, x_state, y_state, certificates, relative_power)
    needed_twinning += _lost_files(raw, ["TiPS_PS", "TiPS_Ti"], lost)
    return {
        "optical_path": optical_path, "laser_wl": int(laser_wl), "provider": first["provider"],
        "instrument": " ".join(str(first[c]) for c in ("instrument_make", "instrument_model") if not _unknown(first[c])) or "not given",
        "grating": "" if _unknown(first["grating"]) else first["grating"],
        "overall": overall, "wavenumber": x_state, "intensity": y_state, "resolution_state": r_state,
        "good": "; ".join(good), "problems": "; ".join(bad), "needed_calibration": "; ".join(needed),
        "twinning": twinning, "needed_twinning": "; ".join(needed_twinning), "files": sorted(lost - {"?"}),
        **numbers, **presence}


def mark_supporting(status):
    """Optical paths of a calibrated participant with only some calibration materials are not a failure."""
    status = status.copy()
    for (_, laser_wl), rows in status.groupby(["key", "laser_wl"]):
        calibrated = rows.loc[rows["overall"] != NOT_CALIBRATED, "optical_path"].tolist()
        if not calibrated:
            continue
        for i in rows.index[rows["overall"] == NOT_CALIBRATED]:
            columns = ["overall", "wavenumber", "intensity", "resolution_state", "twinning", "good",
                       "needed_calibration", "needed_twinning", "intensity_standard"]
            status.loc[i, [c for c in columns if c in status]] = [SUPPORTING] + [""] * (len([c for c in columns if c in status]) - 1)
            status.loc[i, "problems"] = f"incomplete set, samples are calibrated on {', '.join(calibrated)}"
    return status


def units_of(config, key, tags):
    """x axis units per sample, as spectraframe_calibrate.py reads them; tags: see standard_tags."""
    titles = sample_titles(tags)
    return lambda sample: get_config_units(config, key, tag=units_tag(config, titles[sample], titles["Neon"]))
