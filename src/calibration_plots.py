"""Figures of the calibrations that belong to the P6 pipeline.

The figures of one calibration are in ramanchada2 (``ramanchada2.protocols.calibration.figures``):
``plot_x_calibration`` shows which Ne peaks are matched and how well the curve fits them,
``plot_y_calibration`` the measured intensity standard with the curve fitted to it, the correction
factor and a sample before and after the correction. Here are the settings and the sample for them
(``plot_intensity_calibration`` for the latter), and
``plot_laser_comparison``, which shows whether the lasers agree on the band intensities of a sample after
the correction.
"""
import traceback

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from ramanchada2.misc.plot_style import LIGHT_GRID, RAMAN_SHIFT_LABEL
from ramanchada2.protocols.calibration.figures import CH_BANDS, plot_x_calibration, plot_y_calibration

from plot_style import COLORS, PALETTE
from status_utils import CALCITE, PARACETAMOL, POLYSTYRENE
from utils import average_spe, calibrate_sample, get_figure_sample

# True: the curve is dashed beyond the first and the last matched line, where it is extrapolated.
# False: one solid line.
DASHED_EXTRAPOLATION = True


def plot_neon_calibration(model_ne, title=None, si_peak=None):
    """plot_x_calibration of ramanchada2 with the setting above; returns the axes by name."""
    return plot_x_calibration(model_ne, title=title, si_peak=si_peak, dashed_extrapolation=DASHED_EXTRAPOLATION)


def corrected_sample(op_data, xcalmodel, ycal, tags):
    """The first of the samples that was measured, for plot_y_calibration.

    Returns:
        (tag, reference band, x-calibrated, x- and y-calibrated) or None. The band is that of
        LASER_COMPARISON, for other samples the strongest one.
    """
    if xcalmodel is None:
        return None
    for tag, sample in tags.items():
        spe = average_spe(op_data, tag)
        if spe is None:
            continue
        try:
            _, before, after = calibrate_sample(spe, xcalmodel, ycal)
        except Exception:
            traceback.print_exc()
            continue
        band = sample["band"] if sample else float(before.x[np.argmax(before.y)])
        return tag, band, before, after
    return None


def plot_intensity_calibration(ycal, title, op_data, xcalmodel, roles, config, key):
    """plot_y_calibration of ramanchada2 with a sample of this optical path.

    The sample is the one of "figure_sample" in the configuration, otherwise polystyrene, or paracetamol
    if that was not measured. The enlarged range is "zoom" of the configuration, otherwise the second
    range of the sample in LASER_COMPARISON (none for calcite), for other samples the C–H bands.

    Args:
        roles: tags by role, e.g. {"pst_tag": "PST"}, see LASER_COMPARISON
        config, key: the pipeline configuration and the participant
    Returns the axes by name.
    """
    samples = {tag: LASER_COMPARISON[role] for role, tag in roles.items()}
    chosen = get_figure_sample(config, key)
    order = [chosen.get("tag"), roles["pst_tag"], roles.get("apap_tag")]
    sample = corrected_sample(op_data, xcalmodel, ycal, {tag: samples.get(tag) for tag in order if tag})
    zoom = CH_BANDS
    if sample is not None:
        tag = sample[0]
        if tag in samples:
            zoom = (*samples[tag]["ranges"], None)[1]
        if "zoom" in chosen and tag == chosen.get("tag", roles["pst_tag"]):
            zoom = chosen["zoom"]
    return plot_y_calibration(ycal, title, sample, zoom=zoom)


LASER_COLORS = {532: PALETTE[5], 785: PALETTE[7]}
# How a sample is compared between the lasers, by its role in the configuration (pst_tag: polystyrene,
# apap_tag: paracetamol, calcite_tag: calcite). The tags themselves come from the configuration.
# All limits in cm-1.
#   band: height 1 in the figure, a strong band near 1000 cm-1, from the reference lists of status_utils
#   ranges: parts of the spectrum with bands, one panel each; the second one is also enlarged in the
#       figure of the intensity calibration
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


def plot_before_after_calibration(ax, before, after, right=None):
    """A sample before (left intensity axis) and after the calibration (right axis), without a legend.

    Returns the right axis. Pass it as ``right`` for the next sample in the same panel, so that the panel
    has only one.
    """
    before.plot(ax=ax, color=COLORS["measured"])
    if right is None:
        right = ax.twinx()
        right.grid(False)
    after.plot(ax=right, color=COLORS["calibrated"], linestyle="--", linewidth=1)
    ax.set_xlabel(RAMAN_SHIFT_LABEL)
    return right


def label_sample_panels(fig, panels, after):
    """Sample tags as panel titles and one legend for the figure, below the panels.

    Args:
        fig: figure with constrained layout and the panels of plot_before_after_calibration
        panels: list of (tag, axes); tags in the same axes are joined
        after: what the dashed line is, e.g. "x-calibrated"
    """
    titles = {}
    for tag, ax in panels:
        titles.setdefault(ax, []).append(tag)
    for ax, tags in titles.items():
        ax.set_title(", ".join(tags), fontsize=9)
    fig.legend(handles=[Line2D([], [], color=COLORS["measured"], label="original (left axis)"),
                        Line2D([], [], color=COLORS["calibrated"], linestyle="--", linewidth=1,
                               label=f"{after} (right axis)")],
               loc="outside lower center", ncol=2)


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
        ax.set_xlabel(RAMAN_SHIFT_LABEL)
    return axes
