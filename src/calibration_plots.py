"""Diagnostic figure of the Ne wavelength calibration: which peaks are matched and how well the curve fits them.

The peaks are drawn as in the Ne plot of ramanchada2 (``XCalibrationComponent.plot``): stems with
normalized intensities, ● matched, × rejected as outlier, ○ not matched.
"""
import matplotlib.pyplot as plt
import numpy as np

from plot_style import COLORS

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
