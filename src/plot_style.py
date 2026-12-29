"""Shared publication-style matplotlib settings for all pipeline figures.

Importing ``utils`` calls :func:`apply_style`, so every pipeline stage gets the same look.
Use :func:`panel_figsize` instead of hardcoded ``figsize`` values, and :data:`PALETTE` /
:data:`COLORS` instead of literal colors.
"""
import matplotlib as mpl
from cycler import cycler

# Categorical palette, fixed order, never cycled by rank (dataviz reference palette,
# light surface; adjacent-pair CVD separation validated). Use the first three slots when
# all pairs are on screen at once (scatter / overlays).
PALETTE = [
    "#257de0",  # blue
    "#f47230",  # orange
    "#00b894",  # aqua
    "#f2a600",  # yellow
    "#ee7fac",  # magenta
    "#008a17",  # green
    "#6a4ce2",  # violet
    "#ec4647",  # red
]

# Semantic roles so plots do not hardcode ad-hoc colors.
COLORS = {
    "reference": "#191919",   # reference / target data (near black)
    "measured": PALETTE[0],
    "calibrated": PALETTE[1],
    "fit": PALETTE[7],
    "ok": PALETTE[0],         # e.g. monotonic segment
    "warn": PALETTE[7],       # e.g. non-monotonic segment
    "neutral": "#666666",
    "grid": "#c4c4c4",
}

SEQUENTIAL_CMAP = "viridis"

PANEL_WIDTH = 3.6   # inches per panel
PANEL_HEIGHT = 3.2
MAX_WIDTH = 10.8    # keeps text readable once the HTML report scales the image


def panel_figsize(n_cols=1, n_rows=1, height=PANEL_HEIGHT, width=PANEL_WIDTH):
    """Figure size from the panel grid instead of a hardcoded ``(15, 3)``."""
    return (min(width * n_cols, MAX_WIDTH), height * n_rows)


def apply_style():
    """Set rcParams once; safe to call repeatedly."""
    mpl.rcParams.update({
        # fonts
        # Arial has no U+207B (superscript minus, used in "cm⁻¹"); DejaVu Sans is the per-glyph fallback
        "font.family": ["Arial", "DejaVu Sans"],
        "font.size": 9,
        "axes.titlesize": 10,
        "axes.titleweight": "regular",
        "axes.labelsize": 9,
        "xtick.labelsize": 8,
        "ytick.labelsize": 8,
        "legend.fontsize": 8,
        "figure.titlesize": 11,
        "axes.unicode_minus": True,
        "mathtext.default": "regular",
        # axes: recessive frame and grid, thin marks
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.linewidth": 0.8,
        "axes.edgecolor": "#444444",
        "axes.labelcolor": "#191919",
        "text.color": "#191919",
        "xtick.color": "#444444",
        "ytick.color": "#444444",
        "xtick.direction": "out",
        "ytick.direction": "out",
        "xtick.major.width": 0.8,
        "ytick.major.width": 0.8,
        "axes.grid": True,
        "grid.color": COLORS["grid"],
        "grid.linewidth": 0.6,
        "grid.linestyle": "-",
        "grid.alpha": 1.0,
        # minor ticks stay off: ramanchada2 plots call ax.grid(which="both", ...), which would
        # add a dense second (minor) grid on top of the major one
        "xtick.minor.visible": False,
        "ytick.minor.visible": False,
        "xtick.minor.width": 0.5,
        "ytick.minor.width": 0.5,
        "xtick.major.size": 3.5,
        "ytick.major.size": 3.5,
        "xtick.minor.size": 2.0,
        "ytick.minor.size": 2.0,
        "axes.axisbelow": True,
        "lines.linewidth": 1.4,
        "lines.markersize": 4.5,
        "patch.linewidth": 0.6,
        "errorbar.capsize": 0,  # ramanchada2 Spectrum.plot draws via errorbar(): caps would show as "+" on every point
        "axes.prop_cycle": cycler(color=PALETTE),
        # legend
        "legend.frameon": False,
        "legend.handlelength": 1.6,
        # images / heatmaps
        "image.cmap": SEQUENTIAL_CMAP,
        # layout and output: 150 dpi for embedding in HTML, 300 for saved files
        "figure.facecolor": "white",
        "figure.dpi": 150,
        "savefig.dpi": 300,
        "savefig.bbox": "tight",
        "savefig.facecolor": "white",
        "pdf.fonttype": 42,
        "svg.fonttype": "none",
    })


def _plot_spectrum_as_line(self, ax, *args, **kwargs):
    """Draw a spectrum as a plain line; use error bars only if the spectrum really has errors.

    ramanchada2's ``Spectrum._plot`` always calls ``ax.errorbar`` (with all-zero errors for
    measured spectra), which puts error-bar glyphs into legends and caps on every point.
    """
    x_err = getattr(self, "x_err", None)
    y_err = getattr(self, "y_err", None)
    has_err = any(e is not None and len(e) and e.any() for e in (x_err, y_err))
    if has_err:
        ax.errorbar(self.x, self.y, xerr=x_err, yerr=y_err, **kwargs)
    else:
        fmt = kwargs.pop("fmt", None)
        if fmt:
            ax.plot(self.x, self.y, fmt, **kwargs)
        else:
            ax.plot(self.x, self.y, **kwargs)


def patch_spectrum_plot():
    """Make ramanchada2 Spectrum.plot() draw error-free spectra as plain lines."""
    try:
        from ramanchada2.spectrum import Spectrum
    except ImportError:  # style module stays usable without ramanchada2
        return
    Spectrum._plot = _plot_spectrum_as_line


def patch_axes_grid():
    """Keep one grid style: ramanchada2 plots call ``ax.grid(which="both", linestyle="--", ...)``,
    which adds a dense minor grid in a different style on top of the house grid.
    Calls with ``which="both"`` become a plain major grid in the style set by :func:`apply_style`.
    """
    from matplotlib.axes import Axes
    if getattr(Axes.grid, "_house_style", False):
        return
    _orig = Axes.grid

    def grid(self, visible=None, which="major", axis="both", **kwargs):
        if which == "both":
            which, kwargs = "major", {}
            visible = True if visible is None else visible  # no kwargs would make grid() toggle
        return _orig(self, visible, which=which, axis=axis, **kwargs)

    grid._house_style = True
    Axes.grid = grid


def xaxis_label(unit):
    """Axis label with quantity and unit from the config x-unit ('cm-1', 'nm', ...)."""
    unit = (unit or "").strip()
    if unit in ("cm-1", "cm^-1", "1/cm"):
        return "Raman shift / cm⁻¹"
    if unit == "nm":
        return "Wavelength / nm"
    return unit or ""


def legend_below(fig, axes, ncol=3, fontsize=7):
    """One legend under the plots for all ``axes``, so it never covers the data.

    ``Spectrum.plot()`` adds an in-axes legend on every call; those are removed first.
    """
    handles, labels = [], []
    for ax in axes:
        h, l = ax.get_legend_handles_labels()
        handles += h
        labels += l
        if ax.get_legend() is not None:
            ax.get_legend().remove()
    if handles:
        fig.legend(handles, labels, loc="outside lower center", ncol=ncol, fontsize=fontsize)


def patch_twinx_grid():
    """A twin y-axis gets no grid of its own: with ``axes.grid`` on, its gridlines (other tick
    positions) would be drawn over the main axis' grid and look like a doubled grid."""
    from matplotlib.axes import Axes
    if getattr(Axes.twinx, "_house_style", False):
        return
    _orig = Axes.twinx

    def twinx(self, *args, **kwargs):
        twin = _orig(self, *args, **kwargs)
        twin.grid(False)
        return twin

    twinx._house_style = True
    Axes.twinx = twinx


def combined_legend(ax, ncol=3, fontsize=7):
    """One legend below ``ax`` for the axis and its twin axes (``Spectrum.plot()`` adds one per axis)."""
    handles, labels = [], []
    for sibling in ax.get_shared_x_axes().get_siblings(ax):
        h, l = sibling.get_legend_handles_labels()
        handles += h
        labels += l
        if sibling.get_legend() is not None:
            sibling.get_legend().remove()
    if handles:
        ax.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, -0.22),
                  ncol=ncol, fontsize=fontsize)
