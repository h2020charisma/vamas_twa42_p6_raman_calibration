"""Figures of the calibrations: Ne wavelength calibration and relative intensity calibration.

``plot_neon_calibration`` shows which peaks are matched and how well the curve fits them. The peaks are drawn as in the Ne plot of ramanchada2 (``XCalibrationComponent.plot``): stems with
normalized intensities, ● matched, × rejected as outlier, ○ not matched.

``plot_intensity_calibration`` shows the measured intensity standard with the curve fitted to it, the
correction factor and a sample before and after the correction. ``plot_laser_comparison`` shows whether
the lasers agree on the band intensities of a sample after the correction.
"""
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from ramanchada2.protocols.calibration.interpolators import CustomPChipInterpolator

from plot_style import COLORS, PALETTE
from status_utils import CALCITE, PARACETAMOL, POLYSTYRENE, intensity_factor

MEASURED, REFERENCE, CURVE = COLORS["measured"], COLORS["fit"], COLORS["reference"]
LIGHT_GRID = dict(color="#e4e4e4", linewidth=0.5)  # the lines between the matched peaks stay visible
# True: the curve is dashed beyond the first and the last matched line, where it is extrapolated.
# False: one solid line.
DASHED_EXTRAPOLATION = True
STEMS = 0.2  # length of the highest stem, as part of the wavelength range
# unmatched first, the matched ones are drawn on top
STATUS_STYLE = {
    "unmatched": (0.4, dict(marker="o", markerfacecolor="white", markeredgewidth=0.8)),
    "rejected": (1, dict(marker="x")),
    "matched": (1, dict(marker="o")),
}


def matched_pairs(model_ne):
    """Measured and reference positions of the pairs, and which of them the curve is derived from."""
    pairs = model_ne.matched_peaks
    used = (pairs["inlier_mask"].to_numpy(dtype=bool) if "inlier_mask" in pairs.columns
            else np.ones(len(pairs), dtype=bool))
    return pairs["spe"].to_numpy(dtype=float), pairs["reference"].to_numpy(dtype=float), used


def decreasing_points(y):
    """Both end points of each decreasing step of a curve, and the number of these steps."""
    decreasing = np.diff(y) < 0
    points = np.zeros(len(y), dtype=bool)
    points[:-1] |= decreasing
    points[1:] |= decreasing
    return points, int(np.count_nonzero(decreasing))


def _peak_range(*positions):
    lo, hi = min(p.min() for p in positions), max(p.max() for p in positions)
    return lo, hi, (hi - lo) or 1.0


def _stems(ax, positions, heights, status, color, base, horizontal=False):
    lines = ax.hlines if horizontal else ax.vlines
    for name, (alpha, marker) in STATUS_STYLE.items():
        sel = status == name
        if not sel.any():
            continue
        tips = base + heights[sel]
        lines(positions[sel], base, tips, color=color, linewidth=1.2, alpha=alpha)
        xy = (tips, positions[sel]) if horizontal else (positions[sel], tips)
        ax.plot(*xy, linestyle="", color=color, markersize=4, zorder=3, **marker)


def _pairs(ax, x, y, used):
    ax.plot(x[used], y[used], "o", color=CURVE, markersize=3, zorder=3)
    ax.plot(x[~used], y[~used], "x", color=CURVE, markersize=5, zorder=3)


def _curve(ax, x, y, bad, x_used, label=None):
    style = dict(color=CURVE, linewidth=1.0)
    if DASHED_EXTRAPOLATION and len(x_used):
        lo, hi = x_used.min(), x_used.max()
        inside = (x >= lo) & (x <= hi)
        ax.plot(x[inside], y[inside], label=label, **style)
        name = "extrapolated"
        for part in (x <= lo, x >= hi):
            if part.any():
                ax.plot(x[part], y[part], linestyle=(0, (4, 3)), label=name, **style)
                name = None  # one legend entry for both ends
    else:
        ax.plot(x, y, label=label, **style)
    if bad.any():
        ax.plot(x, np.where(bad, y, np.nan), color=COLORS["warn"], linewidth=2.5, label="non-monotonic")


def plot_matched_peaks(model_ne, ax, npoints=2000):
    """All measured (x axis) and reference peaks (y axis), lines from the matched ones to the curve.

    Returns the number of non-monotonic steps of the curve.
    """
    spe, ref = (np.array(list(d.keys()), dtype=float) for d in (model_ne.spe_pos_dict, model_ne.ref))
    spe_y = np.array(list(model_ne.spe_pos_dict.values()), dtype=float)
    ref_y = np.asarray(model_ne._reference_intensities(), dtype=float)
    x, y, used = matched_pairs(model_ne)

    # one range for both axes, unless the measured positions are pixels
    pixel = model_ne.spe_units == "pixel"
    x_lo, x_hi, x_span = _peak_range(spe) if pixel else _peak_range(spe, ref)
    y_lo, y_hi, y_span = _peak_range(ref) if pixel else (x_lo, x_hi, x_span)
    x_base, y_base = x_lo - (STEMS + 0.06) * x_span, y_lo - (STEMS + 0.06) * y_span
    # the measured stems stand on the x axis (length in y units), the reference stems on the y axis
    spe_h, ref_h = spe_y / spe_y.max() * STEMS * y_span, ref_y / ref_y.max() * STEMS * x_span

    x_tip = y_base + np.array([spe_h[np.argmin(np.abs(spe - v))] for v in x])
    y_tip = x_base + np.array([ref_h[np.argmin(np.abs(ref - v))] for v in y])
    for sel, style in ((used, "-"), (~used, (0, (3, 2)))):
        ax.vlines(x[sel], x_tip[sel], y[sel], color=MEASURED, linewidth=0.5, alpha=0.45, linestyle=style)
        ax.hlines(y[sel], y_tip[sel], x[sel], color=REFERENCE, linewidth=0.5, alpha=0.45, linestyle=style)

    grid = np.linspace(x_lo, x_hi, npoints)
    curve = np.asarray(model_ne.model(grid), dtype=float)
    bad, n_bad = decreasing_points(curve)
    _curve(ax, grid, curve, bad, x[used])
    _pairs(ax, x, y, used)

    _stems(ax, spe, spe_h, model_ne._match_status("spe", spe), MEASURED, y_base)
    _stems(ax, ref, ref_h, model_ne._match_status("reference", ref), REFERENCE, x_base, horizontal=True)
    ax.hlines(y_base, x_lo, x_hi, color=CURVE, linewidth=0.6)
    ax.vlines(x_base, y_lo, y_hi, color=CURVE, linewidth=0.6)

    ax.grid(True, **LIGHT_GRID)
    ax.set_xlim(x_base - 0.02 * x_span, x_hi + 0.03 * x_span)
    ax.set_ylim(y_base - 0.02 * y_span, y_hi + 0.03 * y_span)
    ax.set_xticks([t for t in ax.get_xticks() if x_lo - 0.03 * x_span <= t <= x_hi + 0.03 * x_span])
    ax.set_yticks([t for t in ax.get_yticks() if y_lo - 0.03 * y_span <= t <= y_hi + 0.03 * y_span])
    ax.set_xlabel(f"Ne peaks (measured) / {'pixel' if pixel else 'nm'}", color=MEASURED)
    ax.set_ylabel("Reference peaks / nm", color=REFERENCE)
    ax.set_title("● matched   × rejected as outlier   ○ not matched", fontsize=8, color=COLORS["neutral"])
    return n_bad


def plot_correction(model_ne, ax, npoints=2000):
    """The shift the calibration applies: reference - measured position."""
    x, y, used = matched_pairs(model_ne)
    lo, hi, _ = _peak_range(np.array(list(model_ne.spe_pos_dict.keys()), dtype=float),
                            np.array(list(model_ne.ref.keys()), dtype=float))
    grid = np.linspace(lo, hi, npoints)
    curve = np.asarray(model_ne.model(grid), dtype=float)
    degree = getattr(model_ne.model, "degree", None)
    ax.axhline(0, color=COLORS["neutral"], linewidth=0.6)
    _curve(ax, grid, curve - grid, decreasing_points(curve)[0], x[used],
           label="calibration curve" if degree is None else f"polynomial degree {degree}")
    _pairs(ax, x, y - x, used)
    ax.grid(True, **LIGHT_GRID)
    ax.set_ylabel("Reference − measured / nm")
    ax.set_title("Correction", fontsize=9)
    ax.legend(fontsize=7)


def plot_residuals(model_ne, ax):
    """What is left after the calibration: reference - calibrated position.

    The y axis is scaled to the pairs used for the curve, the rejected ones can be far outside.
    """
    x, y, used = matched_pairs(model_ne)
    residuals = y - np.asarray(model_ne.model(x), dtype=float)
    ax.axhline(0, color=COLORS["neutral"], linewidth=0.6)
    _pairs(ax, x, residuals, used)
    note = ""
    if used.any():
        limit = 1.25 * np.abs(residuals[used]).max() or 1e-3
        ax.set_ylim(-limit, limit)
        outside = int((np.abs(residuals[~used]) > limit).sum())
        note = f"\n{outside} rejected outside the scale" if outside else ""
        rms = np.sqrt(np.mean(residuals[used] ** 2))
        ax.set_title(f"Residuals: RMS {rms:.3f} nm, {used.sum()} pairs used{note}", fontsize=9)
    ax.grid(True, **LIGHT_GRID)
    ax.set_xlabel(f"Ne peaks (measured) / {'pixel' if model_ne.spe_units == 'pixel' else 'nm'}")
    ax.set_ylabel("Reference − calibrated / nm")


def plot_neon_calibration(model_ne, title=None, si_peak=None):
    """Figure with the matched peaks, the correction and the residuals of a Ne calibration.

    ``si_peak`` (calibrated wavelength of the silicon peak, nm) is marked on the curve, and an empty
    panel for the silicon spectrum is added. No correction panel for measured positions in pixels:
    reference - measured has no meaning there. Returns the axes by name: "matches", "correction",
    "residuals", "silicon".
    """
    pixel = model_ne.spe_units == "pixel"
    mosaic = [["matches", "residuals"]] if pixel else [["matches", "correction"], ["matches", "residuals"]]
    size = dict(figsize=(10, 5))
    if si_peak is not None:
        mosaic = [row + ["silicon"] for row in mosaic]
        size = dict(figsize=(13, 5), width_ratios=[1.3, 1.1, 1])
    fig, axes = plt.subplot_mosaic(mosaic, layout="constrained", **size)
    n_bad = plot_matched_peaks(model_ne, axes["matches"])
    if not pixel:
        plot_correction(model_ne, axes["correction"])
        axes["residuals"].sharex(axes["correction"])
    plot_residuals(model_ne, axes["residuals"])
    if si_peak is not None:
        ax = axes["matches"]
        ax.axhline(si_peak, color=COLORS["neutral"], linewidth=0.9, linestyle=":")
        ax.annotate(f"Si {si_peak:.3f} nm", (1, si_peak), xycoords=("axes fraction", "data"), xytext=(0, 2),
                    textcoords="offset points", ha="right", va="bottom", fontsize=7, color=COLORS["neutral"])
        axes["silicon"].grid(True, **LIGHT_GRID)
    if n_bad:
        title = f"{title or ''}  Number of non-monotonic points: {n_bad}".strip()
    if title:
        fig.suptitle(title)
    return axes


RAMAN_SHIFT = "Raman shift / cm⁻¹"
FACTOR_TICKS = (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)


def _panel(ax, letter, title):
    ax.set_title(f"({letter}) {title}", loc="left", fontsize=9)
    ax.grid(True, **LIGHT_GRID)


def intensity_standard(ycal):
    """Certified range of the measured standard: x, measured (maximum 1), fit and certified intensity.

    The fit is None if it failed; the measured spectrum itself is interpolated then.
    """
    spe = ycal.spe if ycal.ref.raman_shift is None else ycal.spe.trim_axes(
        method="x-axis", boundaries=ycal.ref.raman_shift)
    x, y = np.asarray(spe.x, dtype=float), np.asarray(spe.y, dtype=float)
    fit = None if isinstance(ycal.model, CustomPChipInterpolator) else np.asarray(ycal.model(x), dtype=float)
    return x, y / np.max(np.abs(y)), fit, np.asarray(ycal.ref.Y(x), dtype=float)


def plot_intensity_standard(ycal, ax, ax_deviation):
    """Certified curve, measured standard and fit on one axis; measured - fit below."""
    x, y, fit, certified = intensity_standard(ycal)
    ax.plot(x, certified / certified.max(), "--", color=CURVE, linewidth=1.2,
            label=f"certified ({ycal.ref.id.split('_', 1)[-1]})")
    ax.plot(x, y, color=MEASURED, linewidth=0.8, alpha=0.7, label="measured")
    if fit is None:
        text = "fit failed, the measured spectrum is interpolated"
    else:
        order = ycal.ref.polynomial_order if ycal.fit_order is None else ycal.fit_order
        name = "equation of the certificate" if order is None else f"polynomial degree {order}"
        ax.plot(x, fit, color=COLORS["fit"], linewidth=1.3, label=f"fit, {name}")
        deviation = 100 * (y - fit)
        ax_deviation.plot(x, deviation, color=MEASURED, linewidth=0.7)
        text = f"RMS {np.sqrt(np.mean(deviation ** 2)):.1f} %"
    ax_deviation.axhline(0, color=COLORS["neutral"], linewidth=0.6)
    ax_deviation.text(0.99, 0.95, text, transform=ax_deviation.transAxes, ha="right", va="top", fontsize=7)
    low = min(0, y.min(), 0 if fit is None else fit.min())
    ax.set_ylim(low - 0.02, 1.45)  # room for the legend
    ax.set_ylabel("Normalized intensity")
    ax.legend(loc="upper right", fontsize=7)
    ax_deviation.set_ylabel("Meas. − fit\n/ % of max.", fontsize=8)
    ax_deviation.set_xlabel(RAMAN_SHIFT)
    ax_deviation.grid(True, **LIGHT_GRID)


def plot_correction_factor(ycal, ax):
    """The factor applied to the spectra, relative to 1000 cm-1, over the one of each measured point."""
    x, y, fit, certified = intensity_standard(ycal)
    with np.errstate(all="ignore"):
        factor = np.asarray(intensity_factor(ycal, x), dtype=float)
        if fit is not None:
            at_1000 = float(ycal.ref.Y(1000.0)) / float(np.ravel(ycal.model(np.array([1000.0])))[0])
            measured = np.where(y > 0, certified / y / at_1000, np.nan)
            ax.plot(x, measured, color=MEASURED, linewidth=0.6, alpha=0.6, label="certified / measured")
    factor[~(np.isfinite(factor) & (factor > 0))] = np.nan
    ax.plot(x, factor, color=COLORS["fit"], linewidth=1.4,
            label=f"certified / {'measured' if fit is None else 'fit'}")
    ax.axhline(1, color=COLORS["neutral"], linewidth=0.6)
    if np.isfinite(factor).any():
        # a fit close to zero gives a pole, the axis ends at the last tick then
        lo = max(0.8 * np.nanmin(factor), FACTOR_TICKS[0])
        hi = min(1.3 * np.nanmax(factor), FACTOR_TICKS[-1])
        if hi / lo > 8:
            ax.set_yscale("log")
            ticks = [t for t in FACTOR_TICKS if lo <= t <= hi]
            ax.set_yticks(ticks, [f"{t:g}" for t in ticks])
            ax.minorticks_off()
        ax.set_ylim(lo, hi)
    ax.set_ylabel("Factor, 1 at 1000 cm⁻¹")
    ax.set_xlabel(RAMAN_SHIFT)
    ax.legend(loc="upper left", fontsize=7)


def plot_before_after(before, after, band, ax):
    """A sample before and after the correction on one axis, both 1 at the band next to 1000 cm-1."""
    top = 1.0
    for spe, color, name in ((before, MEASURED, "before correction"), (after, COLORS["calibrated"], "after correction")):
        near = spe.y[np.abs(spe.x - band) < 10]
        height = near.max() if len(near) else 0
        if not height > 0:
            continue
        ax.plot(spe.x, spe.y / height, color=color, linewidth=1.0, label=name)
        top = max(top, np.nanmax(spe.y / height))
    ax.set_ylim(-0.03, min(1.1 * top, 2.5))  # noise multiplied by a large factor can be higher
    ax.set_ylabel("Relative intensity")
    ax.set_xlabel(RAMAN_SHIFT)
    if ax.lines:
        ax.legend(loc="upper center", fontsize=7)


def plot_intensity_calibration(ycal, title=None, sample=None):
    """Figure of a relative intensity calibration: the standard, the correction factor and a sample.

    ``sample`` is (name, reference band in cm-1, spectrum before, spectrum after); without it there is
    no panel for it. Returns the axes by name: "standard", "deviation", "factor", "sample".
    """
    mosaic = [["standard", "factor"]] * 3 + [["deviation", "factor"]]
    if sample is not None:
        mosaic += [["sample", "sample"]] * 3
    fig, axes = plt.subplot_mosaic(mosaic, figsize=(7.2, 3.6 if sample is None else 6), layout="constrained")
    _panel(axes["standard"], "a", "Intensity standard")
    axes["deviation"].sharex(axes["standard"])
    axes["standard"].tick_params(labelbottom=False)
    plot_intensity_standard(ycal, axes["standard"], axes["deviation"])
    _panel(axes["factor"], "b", "Correction factor")
    plot_correction_factor(ycal, axes["factor"])
    if sample is not None:
        name, band, before, after = sample
        _panel(axes["sample"], "c", f"{name}, both normalized to the band at {band:.0f} cm⁻¹")
        plot_before_after(before, after, band, axes["sample"])
    if title:
        fig.suptitle(title)
    return axes


LASER_COLORS = {532: PALETTE[5], 785: PALETTE[7]}
# How a sample is compared between the lasers, by its role in the configuration (pst_tag: polystyrene,
# apap_tag: paracetamol, calcite_tag: calcite). The tags themselves come from the configuration.
# All limits in cm-1.
#   band: height 1 in the figure, a strong band near 1000 cm-1, from the reference lists of status_utils
#   ranges: parts of the spectrum with bands, one panel each
#   reference: limits of the area that the other band areas are divided by, and its name
#   areas: limits of the band areas; they depend less on the spectral resolution than heights do
#   top: end of the intensity axis, for a sample whose other bands are much lower than the reference band
LASER_COMPARISON = {
    "pst_tag": dict(band=POLYSTYRENE, ranges=((580, 1650), (2800, 3100)),
                    reference=("1001 + 1032 cm⁻¹", (985, 1045)),
                    areas={"1583 + 1602 cm⁻¹": (1560, 1625), "C–H, 2800–3100 cm⁻¹": (2800, 3100)}),
    "apap_tag": dict(band=PARACETAMOL, ranges=((300, 1700), (2800, 3100)),
                     reference=("858 cm⁻¹", (845, 870)),
                     areas={"391 cm⁻¹": (375, 405), "1560–1650 cm⁻¹": (1540, 1670),
                            "C–H, 2800–3100 cm⁻¹": (2800, 3100)}),
    "calcite_tag": dict(band=CALCITE, ranges=((250, 1800),), top=0.35,
                        reference=("1086 cm⁻¹", (1065, 1105)),
                        areas={"281 cm⁻¹": (260, 305), "712 cm⁻¹": (695, 730), "1749 cm⁻¹": (1735, 1765)}),
}


def _on_grid(spe, lo, hi):
    """Spectrum at each cm-1 of the range, None if it was not measured over the whole range."""
    x = np.arange(lo, hi + 1.0)
    if spe.x.min() > lo or spe.x.max() < hi:
        return None
    return np.interp(x, spe.x, spe.y)


def laser_band_areas(spectra, role):
    """Median band areas of a sample per laser, before and after the intensity correction.

    Args:
        spectra: list of (laser wavelength, spectrum before, spectrum after), one per optical path
        role: of the sample, a key of LASER_COMPARISON
    Returns:
        DataFrame with one row per band and laser; "optical paths" are those that cover the band
    """
    sample = LASER_COMPARISON[role]
    rows = []
    for laser_wl, *stages in spectra:
        for stage, spe in zip(("before", "after"), stages):
            reference = _on_grid(spe, *sample["reference"][1])
            for band, limits in sample["areas"].items():
                y = _on_grid(spe, *limits)
                if y is not None and reference is not None and reference.sum() > 0:
                    rows.append({"band": band, "laser_wl": laser_wl, "stage": stage, "area": y.sum() / reference.sum()})
    if not rows:
        return pd.DataFrame(columns=["before", "after", "optical paths"])
    grouped = pd.DataFrame(rows).groupby(["band", "laser_wl", "stage"], sort=False)["area"]
    table = grouped.median().unstack("stage").reindex(columns=["before", "after"])
    table["optical paths"] = grouped.count().unstack("stage").max(axis=1).astype(int)
    order = [(b, wl) for b in sample["areas"] for wl in sorted({item[0] for item in spectra}) if (b, wl) in table.index]
    return table.loc[order].rename_axis(columns=None)


def plot_laser_comparison(spectra, role, tag):
    """A sample measured with each laser, before and after the intensity correction.

    The line is the median of the optical paths with this laser, the band around it the middle half of
    them, each spectrum with height 1 at the reference band. Arguments as for laser_band_areas, and the
    tag of the sample for the title. Returns the axes, first row before, second row after.
    """
    sample = LASER_COMPARISON[role]
    ranges, band = sample["ranges"], sample["band"]
    fig, axes = plt.subplots(2, len(ranges), figsize=(7.2, 5), layout="constrained", sharex="col", sharey=True,
                             squeeze=False, width_ratios=[2.4, 1][:len(ranges)])
    top = 1.0
    for row, stage in enumerate(("before", "after")):
        for ax, (lo, hi) in zip(axes[row], ranges):
            x = np.arange(lo, hi + 1.0)
            for laser_wl in sorted({item[0] for item in spectra}):
                curves = []
                for spe in (item[1 + row] for item in spectra if item[0] == laser_wl):
                    near, y = spe.y[np.abs(spe.x - band) < 8], _on_grid(spe, lo, hi)
                    if y is not None and len(near) and near.max() > 0:
                        curves.append(y / near.max())
                if not curves:
                    continue
                low, median, high = np.percentile(curves, [25, 50, 75], axis=0)
                color = LASER_COLORS.get(laser_wl, COLORS["neutral"])
                ax.fill_between(x, low, high, color=color, alpha=0.2, linewidth=0)
                ax.plot(x, median, color=color, linewidth=1.1, label=f"{laser_wl} nm, median of {len(curves)}")
                top = max(top, high.max())
            ax.set_xlim(lo, hi)
            ax.grid(True, **LIGHT_GRID)
            if ax.lines:
                ax.legend(loc="upper right" if lo < 2000 else "upper left", fontsize=7)
        cut = f" (the band at {band:.0f} cm⁻¹ is cut off)" if "top" in sample else ""
        axes[row, 0].set_title(f"({'ab'[row]}) {tag} {stage} the intensity correction{cut}",
                               loc="left", fontsize=9)
        axes[row, 0].set_ylabel(f"Intensity, 1 at {band:.0f} cm⁻¹")
    axes[0, 0].set_ylim(-0.02 * min(top, sample.get("top", top)), sample.get("top", min(1.08 * top, 2.5)))
    for ax in axes[1]:
        ax.set_xlabel(RAMAN_SHIFT)
    return axes
