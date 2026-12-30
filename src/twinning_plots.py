"""Figures of the twinning, after the example figures of CWA 18134:2024.

- ``plot_baseline``: Figure 7 (Annex C), spectra before and after the baseline removal.
- ``plot_harmonization``: Figure 8 a) and b) (Annex D), spectra before and after applying the CF, with
  the fingerprint range enlarged below.
- ``plot_evaluation``: Figure 8 c), laser power regression lines, and the verification of section 6.5
  (Figure 5): corrected intensities on the line of the reference instrument, and Q_HI.

As in the CWA: the reference instrument RI_R solid, the twinned one RI_T dashed, one color for each
laser power; in the regression RI_R black squares and RI_T red circles.
"""
import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle

from calibration_plots import LIGHT_GRID, RAMAN_SHIFT
from plot_style import COLORS, SEQUENTIAL_CMAP

# laser power, mW, that the intensities refer to after Formula 1 (section 6.3): the measured one of the
# reference instrument, for the twinned one that of its pair
NORMALIZED_MW = "laser_power_mW_normalized"

RI_R, RI_T = COLORS["reference"], COLORS["fit"]
ZOOM = (600, 1300)  # cm-1, the range enlarged in Figure 8 of the CWA
SCALE_FROM = 200  # cm-1; below it are the edge of the laser filter and the strongest band, cut as in Figure 8
QHI_VERY_GOOD = 0.9  # section 6.5
WIDTH = 7.2  # inches, two columns of a journal


def _panel(ax, letter, title):
    # a fixed height above the exponent of the axis, so that the titles of a row are in line
    ax.set_title(f"({letter}) {title}", loc="left", fontsize=9, y=1, pad=15)
    ax.grid(True, **LIGHT_GRID)
    ax.ticklabel_format(axis="y", style="sci", scilimits=(-2, 4), useMathText=True)


def power_colors(n):
    """One color for each laser power, dark for the lowest one; a single spectrum has the color of RI_T."""
    if n == 1:
        return [RI_T]
    return [mpl.colormaps[SEQUENTIAL_CMAP](v) for v in np.linspace(0, 0.85, n)]


def instrument(frame):
    """Participant and maker, e.g. "P6_0601 Thermo Scientific"; device_id also has the laser."""
    return str(frame["device_id"].iloc[0]).rsplit(" ", 1)[0].replace(" ?", "")


def _spectra(ax, spectra, colors, linestyle):
    for spe, color in zip(spectra, colors):
        ax.plot(spe.x, spe.y, linestyle=linestyle, color=color, linewidth=0.8)


def _limits(ax, *groups, window=None):
    """Range of the spectra; the height without what is below SCALE_FROM."""
    spectra = [spe for group in groups for spe in group]
    lo, hi = window or (min(spe.x.min() for spe in spectra), max(spe.x.max() for spe in spectra))
    ax.set_xlim(lo, hi)
    y = [spe.y[(spe.x >= max(lo, SCALE_FROM)) & (spe.x <= hi)] for spe in spectra]
    y = np.concatenate([part for part in y if len(part)] or [np.array([0.0, 1.0])])
    top = np.nanmax(y)
    if np.isfinite(top) and top > 0:
        ax.set_ylim(min(-0.03 * top, max(np.nanmin(y), -0.2 * top)), 1.06 * top)


def _spectra_legend(fig, reference, twinned, labels, colors, title):
    handles = [Line2D([], [], color=color, linewidth=1.6, label=label) for color, label in zip(colors, labels)]
    if reference is not None:
        handles.insert(0, Line2D([], [], color=RI_R, linewidth=1, label=f"RI$_R$ {instrument(reference)}"))
    handles.insert(len(handles) - len(labels),
                   Line2D([], [], color=RI_R, linewidth=1, linestyle="--", label=f"RI$_T$ {instrument(twinned)}"))
    fig.legend(handles=handles, loc="outside lower center", ncol=4, fontsize=7, title_fontsize=7,
               title=f"{int(twinned['laser_wl'].iloc[0])} nm, colors: {title}")


def _pair_figure(reference, twinned, panels, zoom=None, labels=None, reference_colors=None):
    """Two panels (title, spectra of RI_R, spectra of RI_T), with zoom two more below them."""
    colors = power_colors(len(twinned))
    zooms = [zoom] if zoom else []
    fig, axes = plt.subplots(1 + len(zooms), 2, figsize=(WIDTH, 3.1 + 2.1 * len(zooms)), layout="constrained",
                             squeeze=False)
    for ax, letter, (title, spectra_r, spectra_t) in zip(axes[0], "ab", panels):
        _panel(ax, letter, title)
        below = axes[1:, axes[0].tolist().index(ax)]
        for part, window in zip((ax, *below), (None, *zooms)):
            _spectra(part, spectra_r, reference_colors or colors, "-")
            _spectra(part, spectra_t, colors, "--")
            _limits(part, spectra_r, spectra_t, window=window)
        if len(below):
            below[0].grid(True, **LIGHT_GRID)
            below[0].ticklabel_format(axis="y", style="sci", scilimits=(-2, 4), useMathText=True)
            (lo, hi), (bottom, top) = below[0].get_xlim(), below[0].get_ylim()
            bottom, top = max(bottom, 0.8 * ax.get_ylim()[0]), min(top, 0.99 * ax.get_ylim()[1])
            ax.add_patch(Rectangle((lo, bottom), hi - lo, top - bottom, fill=False, linestyle=(0, (4, 2)),
                                   edgecolor=COLORS["neutral"], linewidth=0.9, zorder=4))
    for ax in axes[-1]:
        ax.set_xlabel(RAMAN_SHIFT)
    for ax in axes[:, 0]:
        ax.set_ylabel("Intensity / a.u.")
    _spectra_legend(fig, reference, twinned, *(labels or (
        [f"{power:.3g} mW" for power in twinned[NORMALIZED_MW]], colors, "laser power of RI$_R$")))
    return fig


def plot_baseline(reference, twinned, raw_reference, raw_twinned, corrected=False):
    """CWA 18134 Figure 7. raw_*: spectra before the baseline removal, one for each row of the frames.

    Those of the twinned instrument are drawn with Formulas 1 and 2 applied, like the processed ones.
    corrected: the processed spectra are also corrected for the relative intensity (y-calibration).
    """
    factors = twinned["laser_power_ratio"] * twinned["time_ratio"]
    after = "after baseline removal" + (" and intensity correction" if corrected else "")
    return _pair_figure(reference, twinned, [
        ("before baseline removal", raw_reference, [spe * float(f) for spe, f in zip(raw_twinned, factors)]),
        (after, reference["spe_processed"], twinned["spe_processed"])])


def plot_harmonization(reference, twinned, cf, tag=None):
    """CWA 18134 Figure 8 a) and b). tag: another sample (section 7), at one laser power of RI_R or none."""
    panels = [("before applying the CF", twinned["spe_processed"]),
              (f"after applying the CF ({cf:.3g})", twinned["spectrum_harmonized"])]
    spectra_r = [] if reference is None else list(reference["spe_processed"])
    panels = [(f"{tag} {title}" if tag else title, spectra_r, spectra_t) for title, spectra_t in panels]
    if tag is None:
        lo, hi = panels[0][1][0].x.min(), panels[0][1][0].x.max()
        return _pair_figure(reference, twinned, panels, zoom=ZOOM if lo < ZOOM[0] and hi > ZOOM[1] else None)
    labels = [f"{power:.3g} mW" for power in twinned["laser_power_mW"].astype(float)]
    return _pair_figure(reference, twinned, panels, reference_colors=[RI_R] * len(spectra_r),
                        labels=(labels, power_colors(len(twinned)), "laser power of RI$_T$"))


def equation(intercept, slope):
    """Regression line, e.g. "y = 3119·LP - 436"."""
    def number(value):
        if value != 0 and not 0.01 <= abs(value) < 1e5:
            mantissa, exponent = f"{value:.2e}".split("e")
            return f"{mantissa}·10$^{{{int(exponent)}}}$"
        return f"{value:.0f}" if abs(value) >= 100 else f"{value:.3g}"
    return f"y = {number(slope)}·LP {'−' if intercept < 0 else '+'} {number(abs(intercept))}"


def plot_evaluation(cmp):
    """CWA 18134 Figure 8 c) and the verification of section 6.5, of a QhiTwinningComponent.

    Returns the axes: regression lines, corrected intensities on the line of RI_R, Q_HI.
    """
    reference, twinned = cmp.reference, cmp.twinned
    power = reference[NORMALIZED_MW].to_numpy(dtype=float)
    line = np.array([0, power.max() * 1.05])
    corrected = twinned["peak_intensity"].astype(float) * cmp.correction_factor

    def points(ax, y, color, marker, label, **style):
        ax.plot(power, y.astype(float), marker, color=color, markersize=5, zorder=3, label=label, **style)

    def regression(ax, coefficients, color):
        intercept, slope = coefficients
        ax.plot(line, intercept + slope * line, "-", color=color, linewidth=1)

    fig, axes = plt.subplots(1, 3, figsize=(WIDTH, 3.2), layout="constrained")
    ax = axes[0]
    _panel(ax, "a", "Power regression lines")
    points(ax, reference["peak_intensity"], RI_R, "s",
           f"RI$_R$: {equation(*cmp.linreg_reference)}\nR² = {cmp._r2(reference):.3f}")
    points(ax, twinned["peak_intensity"], RI_T, "o",
           f"RI$_T$: {equation(*cmp.linreg_twinned)}\nR² = {cmp._r2(twinned):.3f}")
    regression(ax, cmp.linreg_reference, RI_R)
    regression(ax, cmp.linreg_twinned, RI_T)
    ax.set_ylabel(f"Intensity at {cmp.reference_band_nm:g} cm⁻¹ / a.u.")

    ax = axes[1]
    _panel(ax, "b", f"RI$_T$ × CF, CF = {cmp.correction_factor:.3g}")
    points(ax, reference["peak_intensity"], RI_R, "s", "RI$_R$")
    regression(ax, cmp.linreg_reference, RI_R)
    points(ax, corrected, RI_T, "o", "RI$_T$ corrected (× CF)", markerfacecolor="none", markeredgewidth=1.2)

    ax = axes[2]
    qhi = 1 - (reference["area"] - twinned["area_harmonized"]).abs() / reference["area"]
    _panel(ax, "c", f"Q$_{{HI}}$, mean {qhi.mean():.2f}".replace("-", "−"))
    ax.ticklabel_format(axis="y", style="plain")
    ax.plot(power, qhi, "D-", color=COLORS["neutral"], markersize=5, linewidth=0.8, label="Q$_{HI}$, whole spectrum")
    ax.axhline(QHI_VERY_GOOD, color=RI_R, linestyle="--", linewidth=1, label=f"{QHI_VERY_GOOD}, very good above it")
    ax.set_ylim(min(0, 1.1 * qhi.min()), 1.05)
    ax.set_ylabel("Q$_{HI}$")
    for ax in axes:
        ax.set_xlim(0, line[1])
        ax.set_xlabel("Laser power of RI$_R$ / mW")
        # below the panel: the points and lines take the whole panel
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), fontsize=7)
    for ax in axes[:2]:
        ax.set_ylim(bottom=min(0, ax.get_ylim()[0]))
    fig.suptitle(f"RI$_R$ {instrument(reference)}, RI$_T$ {instrument(twinned)}, "
                 f"{int(reference['laser_wl'].iloc[0])} nm", fontsize=9)
    return axes
