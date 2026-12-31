import os
import pandas as pd
from IPython.display import display
import matplotlib.pyplot as plt
from ramanchada2.protocols.calibration.xcalibration import match_peaks4analysis
import ramanchada2.misc.constants as rc2const
from calibration_plots import (LASER_COMPARISON, label_sample_panels, laser_band_areas, plot_before_after_calibration,
                               plot_intensity_calibration, plot_laser_comparison, plot_neon_calibration)
from figure_files import FigureFiles
from plot_style import panel_figsize, COLORS, SEQUENTIAL_CMAP
from utils import (get_verify_find_kw, get_verify_prominence_coeff, get_max_match_distance, get_boundaries, silicon_tags, find_peaks, plot_si_peak, load_config, unicode_unit,
                   get_config_findkw, get_config_prominence_coeff, get_config_si_profile, get_si_window, plot_biclustering, plot_spectra_heatmaps)
from sklearn.metrics.pairwise import cosine_similarity
import numpy as np
import warnings
import traceback
from utils import (
    toc, toc_anchor, toc_entry, toc_link, toc_heading, toc_collapsible,
    get_config_units, init_logging,
    load_calmodel_file, load_ycalibration_models, trim_sample, calibrate_sample, average_spe
    )
from pathlib import Path



# + tags=["parameters"]
product = None
config_templates = None
config_root = None
validation_tag = None
test_tags = None
si_tag = None
pst_tag = None
calcite_tag = None
mode = None
match_mode = None
interpolator = None
fit_peaks = None
# common grid of the spectra (cm-1, number of bins): the same for all participants, the similarity
# of spectra is calculated on it
resample_range = (300, 3 * 1024 + 300)
resample_bins = 3 * 1024
# -

logger = init_logging(Path(product["nb"]).parent , f"calibration_verify_{mode}.log", roots=[config_root])
figures = FigureFiles(product.get("figures"), mode=mode)
_config = load_config(os.path.join(config_root, config_templates), si_tag)
silicon = silicon_tags(_config)
warnings.filterwarnings('ignore')


SI_CM1 = {520.45: 1}  # CWA 18133 Table 6
# PST bands used for the verification: the ramanchada2 list without the 3054 cm-1 band,
# which lies outside the measured range of most instruments
PST_CM1 = {cm1: weight for cm1, weight in rc2const.PST_RS_dict.items() if cm1 != 3054.3}


def get_reference_peaks(tag):
    """Reference bands (cm-1: weight) of a sample tag, None for other samples."""
    if tag in silicon:
        return SI_CM1
    return {pst_tag: PST_CM1, calcite_tag: rc2const.calcite_cwa_dict}.get(tag, None)

def get_profile(tag, entry):
    return get_config_si_profile(_config, entry) if tag in silicon else "Gaussian"

def plot_model(calmodel, entry, laser_wl, optical_path, spe_sils=None, spe_units=None):
    logger.debug(f"{modelfile} {tags}")
    axes = plot_neon_calibration(calmodel.components[0], title=f"[{entry}] {laser_wl}nm {optical_path}",
                                 si_peak=calmodel.components[1].model)
    if spe_sils is not None:
        for spe_sil in spe_sils:
            sil_calibrated = calmodel.apply_calibration_x(spe_sil, spe_units=spe_units )
            try:
                fitres, cand = find_peaks(sil_calibrated,
                                          profile=get_config_si_profile(_config, entry),
                                          find_kw=get_config_findkw(_config, 
                                                                    entry, "si"),
                                          prominence_coeff=get_config_prominence_coeff(_config, entry, "si")
                                          )
            except Exception as err:
                fitres = None
                logger.error(err)
            plot_si_peak(spe_sil, sil_calibrated, fitres=fitres, ax=axes["silicon"])
    legend = axes["silicon"].get_legend()
    if legend is not None:  # below the plot, it covered the peak
        axes["silicon"].legend(legend.legend_handles, [text.get_text() for text in legend.get_texts()],
                               loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=2, fontsize=7)


def plot_distances(pairwise_distances, identifiers):
    plt.figure(figsize=panel_figsize(1, width=6, height=5.2), layout="constrained")
    plt.imshow(pairwise_distances, cmap='YlGnBu', interpolation='nearest')
    plt.grid(False)
    plt.colorbar(label='Cosine similarity')
    plt.xticks(ticks=np.arange(len(identifiers)), labels=identifiers, rotation=90)
    plt.yticks(ticks=np.arange(len(identifiers)), labels=identifiers)
    plt.title('Cosine Distance Heatmap')
    plt.xlabel('Spectra')
    plt.ylabel('Spectra')
    plt.show()


toc_heading(f"Comparison of {mode} calibrated spectra","h1")

toc_heading("Calibration model diagnostics", "h2")

toc_heading("Calibration model fit for each entry, laser wavelength, and optical path.","p")
toc_heading("(Left panel) shows the calibration curve with all measured (blue) and reference (red) Ne peaks and lines between the matched ones; the dotted line marks the fitted silicon (Si) Raman peak position (in nm).","p")
toc_heading("(Middle panels) show the correction (reference − measured) and the residuals (reference − calibrated) of the matched Ne peaks.","p")
toc_heading("(Right panel) overlays the Si reference spectrum before and after x-axis calibration, illustrating peak alignment and fit quality.","p")
if mode == "xy":
    toc_heading("The second figure of each optical path is the relative intensity calibration used here: "
                "(a) certified curve, measured standard and the fit to it, with the deviation of the fit below; "
                "(b) correction factor; (c) a sample before and after the correction.", "p")

original = {}
xcalibrated = {}  # only for xy: before the intensity correction
calibrated = {}

laser_spectra = {}  # sample: list of (laser, spectrum before, spectrum after the intensity correction)
matched_peaks = None
for key in upstream["spectracal_*"].keys():
    
    entry = key.replace("spectracal_","")
    key_frame = key.replace("spectracal","spectraframe")
    
    data_file = upstream["spectraframe_*"][key_frame]["h5"]
    spectra_frame = pd.read_hdf(data_file, key="templates_read")
    df_bkg_substracted = spectra_frame.loc[spectra_frame["background"] == "BACKGROUND_SUBTRACTED"]
    folder_path = upstream["spectracal_*"][key]["calmodels"]
    folder_path_ycal = upstream["spectracaly_*"][f"spectracaly_{entry}"]["ycalmodels"]
    pkl_files = [file for file in os.listdir(folder_path) if file.endswith(".pkl")]
    for modelfile in pkl_files:
        tags = os.path.basename(modelfile).replace(".pkl", "").split("_")
        optical_path = tags[2]
        laser_wl = int(tags[1])
        calmodel = load_calmodel_file(os.path.join(folder_path, modelfile))

        if mode == "xy":
            ycalmodels = load_ycalibration_models(laser_wl, optical_path, folder_path_ycal)
            logger.debug(f"[{key}] Number of relative intensity calibration models: {len(ycalmodels)}")
            if len(ycalmodels) == 0:
                continue
        else:
            ycalmodels = None

        op_data = df_bkg_substracted.loc[df_bkg_substracted["optical_path"] == optical_path]
        spe_sum = None
        spe_sil = average_spe(op_data, si_tag)
        if spe_sil is None:
            continue
        si_units = get_config_units(_config, key, tag="si")
        if si_units == "cm-1":
            spe_sil = trim_sample(spe_sil, si_tag, si_window=get_si_window(_config, entry, optical_path), silicon=silicon)

        try:
            plot_model(calmodel, entry, laser_wl, optical_path, [spe_sil],spe_units=si_units )
            if ycalmodels is not None:  # the first model is the one that is used
                plot_intensity_calibration(
                    ycalmodels[0], f"[{entry}] {laser_wl}nm {optical_path}, {ycalmodels[0].ref.id}", op_data, calmodel,
                    {"pst_tag": pst_tag, "apap_tag": validation_tag, "calcite_tag": calcite_tag}, _config, entry)
        except Exception as err:  # only a diagnostic figure, the verification goes on
            logger.exception(err)
        fig, (ax, ax1, ax2, ax3) = plt.subplots(1, 4, figsize=panel_figsize(4, width=3.0), layout="constrained")
        _id = f"[{entry}] {laser_wl}nm {optical_path}"
        fig.suptitle(_id)
        axes = {pst_tag: ax, validation_tag: ax1, calcite_tag: ax2,
                si_tag: ax3}
        for _tag in test_tags.split(","):
            if _tag not in [pst_tag, validation_tag, calcite_tag, si_tag]:
                axes[_tag] = ax3
        plotted = []
        right_axes = {}  # panel: its right axis, shared by the silicon samples
        for tag, axis in axes.items():
            try:
                bins = resample_bins
                #bins = 400
                strategy = "minmax"
                spline = "pchip"
                plot_resampled = True

                spe = average_spe(op_data, tag)
                if spe is None:
                    continue
                # range of the sample: preprocess.trim_axes of the participant, otherwise what was measured
                boundaries = get_boundaries(tag, optical_path, _config["templates"][entry])
                spe = trim_sample(spe, tag, boundaries, si_window=get_si_window(_config, entry, optical_path),
                                  silicon=silicon)
                boundaries = tuple(resample_range)

                logger.debug(f"{entry} {laser_wl} {optical_path} {tag} spe.y_noise_MAD() {spe.y_noise_MAD()}")
                # baseline, x calibration, y calibration
                spe, spe_xcalibrated, spe_calibrated = calibrate_sample(
                    spe, calmodel, None if ycalmodels is None else ycalmodels[0])

                spe_resampled = spe.resample_spline_filter(
                    x_range=boundaries, xnew_bins=bins, spline=spline)
                #spe_resampled = spe_resampled.subtract_baseline_rc1_snip(niter=40).normalize(strategy=strategy)
                spe_resampled = spe_resampled.normalize(strategy=strategy)

                spe_cal_resampled = spe_calibrated.resample_spline_filter(
                    x_range=boundaries, xnew_bins=bins, spline=spline)
                #spe_cal_resampled = spe_cal_resampled.subtract_baseline_rc1_snip(niter=40).normalize(strategy=strategy)

                if ycalmodels is not None:
                    spe_xcal_resampled = spe_xcalibrated.resample_spline_filter(
                            x_range=boundaries, xnew_bins=bins, spline=spline)                    
                    _spectra = [spe, spe_xcalibrated, spe_calibrated]
                    _stages = ["1.original","2.x-clbr","3.y-clbr"]
                else:
                    _spectra = [spe, spe_calibrated]
                    _stages = ["1.original","2.x-clbr"]
                # matched only for xy, which has the original and the x-calibrated stage as well; the later
                # tasks read the peaks of xy, and fitting them takes more than an hour
                _refs = get_reference_peaks(tag) if mode == "xy" else None
                if _refs is not None:       
                    logger.debug(f"{entry} {laser_wl} {optical_path} match_peaks4analysis {tag}")             
                    # prominence_coeff (noise of each spectrum) and max_distance come from the config
                    df_calib = match_peaks4analysis(
                        spectra=_spectra,
                        ref=_refs,
                        spe_units="cm-1",
                        find_kw=get_verify_find_kw(_config, entry, tag),
                        fit_peaks_kw={},
                        profile=get_profile(tag, entry),
                        should_fit=fit_peaks is not False,
                        match_method=match_mode,
                        stages=_stages,
                        auto_reduce_degree=True,
                        prominence_coeff=get_verify_prominence_coeff(_config, entry, tag),
                        max_distance=get_max_match_distance(_config, entry)
                    )
                else:
                    df_calib = None
                    
                if df_calib is not None:
                    df_calib["key"] = entry
                    df_calib["sample"] = tag
                    df_calib["optical_path"] = optical_path
                    df_calib["laser_wl"] = laser_wl
                    matched_peaks = df_calib if matched_peaks is None else pd.concat([matched_peaks, df_calib])

                before_after = (spe_resampled, spe_cal_resampled) if plot_resampled else (spe, spe_calibrated)
                right_axes[axis] = plot_before_after_calibration(axis, *before_after, right=right_axes.get(axis))
                plotted.append((tag, axis))

                spe_cal_resampled = spe_cal_resampled.normalize(
                    strategy=strategy)
                
                if ycalmodels is not None:
                    laser_spectra.setdefault(tag, []).append((laser_wl, spe_xcalibrated, spe_calibrated))

                if tag not in original:
                    original[tag] = {"y": [], "id": [], "x": spe_resampled.x}
                original[tag]["y"].append(spe_resampled.y)
                original[tag]["id"].append(_id)
                if ycalmodels is not None:
                    _stage = xcalibrated.setdefault(tag, {"y": [], "id": []})
                    _stage["y"].append(spe_xcal_resampled.normalize(strategy=strategy).y)
                    _stage["id"].append(_id)
                if tag not in calibrated:
                    calibrated[tag] = {"y": [], "id": []}
                calibrated[tag]["y"].append(spe_cal_resampled.y)
                calibrated[tag]["id"].append(_id)
            except Exception:
                traceback.print_exc()
        label_sample_panels(fig, plotted, f"{mode}-calibrated")
        figures.save(fig, "samples", f"Samples before and after the {mode} calibration",
                     key=entry, laser_wl=laser_wl, optical_path=optical_path)

# assignment/monotonic matchers name the column "distance" (singular)
if matched_peaks is not None and "distances" not in matched_peaks.columns and "distance" in matched_peaks.columns:
    matched_peaks = matched_peaks.rename(columns={"distance": "distances"})
_has_distances = matched_peaks is not None and "distances" in matched_peaks.columns
# always write the product so the pipeline task does not fail on a missing file; with no
# matches write just the header, so pd.read_csv downstream gets an empty frame, not an error
_MATCHED_PEAKS_COLUMNS = ["spe", "reference", "distances", "inlier_mask", "match_mode",
                          "before_after", "key", "sample", "optical_path", "laser_wl"]
(matched_peaks if matched_peaks is not None else pd.DataFrame(columns=_MATCHED_PEAKS_COLUMNS)
 ).to_csv(product["matched_peaks"], index=False)

if not _has_distances:
    if mode == "xy":
        logger.warning("matched_peaks is missing or has no 'distances' column; "
                       "skipping the matched peak distances summary")
else:
    toc_heading("Matched sample peak distances: calibration effect summary", "h2")
    toc_heading("Robust statistics per stage: |distance| pairs above 20 cm⁻¹ are matching artifacts "
                "(present before AND after calibration) and are excluded from the means, so a few "
                "artifacts cannot mask or fake a regression. Median is reported alongside the mean "
                "because a single bad optical path dominates a plain mean.", "p")
    _mp = matched_peaks.copy()
    _mp["absd"] = _mp["distances"].abs()
    _ok = _mp[_mp["absd"] <= 20]
    _overall = _ok.groupby("before_after")["absd"].agg(
        robust_mean="mean", median="median", n="count").round(3)
    display(_overall)
    _per_op = _ok.groupby(["key", "optical_path", "laser_wl", "before_after"])["absd"].agg(
        robust_mean="mean", median="median", n="count").round(2)
    _piv = _per_op["robust_mean"].unstack("before_after")
    if "1.original" in _piv.columns and "2.x-clbr" in _piv.columns:
        _worse = _piv[_piv["2.x-clbr"] > _piv["1.original"] + 1.0]
        toc_heading("Optical paths where x-calibration WORSENS the robust mean by > 1 cm⁻¹ "
                    "(empty table = calibration helps or is neutral everywhere):", "p")
        display(_worse)
    toc_heading("Per optical path (robust mean / median / n):", "p")
    display(_per_op.unstack("before_after"))

# the validation sample is paracetamol, validation_tag is the apap_tag of env.yaml
laser_samples = {"pst_tag": pst_tag, "apap_tag": validation_tag, "calcite_tag": calcite_tag} if mode == "xy" else {}
if laser_samples:
    toc_heading("Do the lasers agree after the intensity correction?", "h2")
    toc_heading("The relative intensity correction is needed especially to compare visible and NIR lasers "
                "(CWA 18133, section 4). The same sample, measured with each laser: median (line) and middle "
                "half (band) of the optical paths, before (top) and after (bottom) the correction. After it the "
                "spectra should be closer to each other. They can not be equal: the scattering itself depends on "
                "the laser wavelength, and for crystals such as calcite on orientation and polarization.", "p")
for role, tag in laser_samples.items():
    toc_heading(tag, "h3")
    spectra = laser_spectra.get(tag, [])
    lasers = sorted({item[0] for item in spectra})
    if len(lasers) < 2:
        found = f"only {lasers[0]} nm spectra" if lasers else "no spectra"
        toc_heading(f"Not compared: {found} with the tag {tag} ({role}) and an intensity calibration.", "p")
        logger.warning(f"{tag} ({role}): lasers not compared, {found}")
        continue
    try:
        plot_laser_comparison(spectra, role, tag)
        figures.save(plt.gcf(), "lasers", "Do the lasers agree after the intensity correction?", sample=tag)
        plt.show()
        toc_heading(f"Band areas relative to {LASER_COMPARISON[role]['reference'][0]}, median per laser. "
                    "Only optical paths that cover the band are used.", "p")
        display(laser_band_areas(spectra, role).round(2))
    except Exception as err:  # the comparison of the spectra goes on
        logger.exception(err)

toc_heading(f"Comparison of spectra before and after {mode}-calibration","h2")

toc_heading("Cosine similarity histograms of spectra","h3")

toc_heading("Distributions of pairwise cosine similarity values computed between spectra within each group (e.g., before and after calibration).","p")
toc_heading("From top to bottom: original spectra" + (", x-calibrated spectra, spectra with both corrections." if mode == "xy" else ", x-calibrated spectra."), "p")
toc_heading("Higher similarity (values closer to 1) indicates better spectral alignment and reproducibility.","p")
toc_heading("Reported summary values (min, median, max) quantify the overall calibration improvement.","p")

toc_heading("Cosine similarity biclustering heatmaps","h3")

toc_heading("Biclustered heatmaps of pairwise cosine similarity matrices, one row for each stage of the calibration.","p")
toc_heading("Rows and columns represent individual spectra identifiers.","p")
toc_heading("Clusters along the diagonal highlight groups of spectra that remain internally consistent after calibration.","p")
toc_heading("Improved block-like clustering patterns indicate enhanced reproducibility and inter-sample spectral alignment.","p")

for tag in original:
    toc_heading(tag, "h2")
    id_calibrated = calibrated[tag]["id"]
    if len(id_calibrated) <= 1:
        logger.warning(f"{tag}: At least 2 optical paths needed to compare calibration results, found {len(id_calibrated)}: {id_calibrated}")

    y_original = np.array(original[tag]["y"])
    y_calibrated = np.array(calibrated[tag]["y"])
    y_calibrated = np.nan_to_num(y_calibrated, nan=0)
    id_original = original[tag]["id"]
    wavelength = original[tag].get("x", np.arange(y_original.shape[1]))  # assume x-values stored here

    if len(y_original) != len(y_calibrated):
        logger.warning(f"Warning: {tag} - different number of spectra (original={len(y_original)}, calibrated={len(y_calibrated)})")

    stages = [("original", y_original, id_original), (f"{mode}-calibrated", y_calibrated, id_calibrated)]
    if tag in xcalibrated:
        stages.insert(1, ("x-calibrated", np.nan_to_num(np.array(xcalibrated[tag]["y"]), nan=0), xcalibrated[tag]["id"]))

    if len(id_calibrated) > 1:
        # one row for each stage: histogram and heatmap
        fig, stage_axes = plt.subplots(len(stages), 2, figsize=(10.8, 4.3 * len(stages)), layout="constrained")

        fig.suptitle(tag)

        for (label, y, ids), (ax_hist, ax_biclust) in zip(stages, stage_axes):
            try:
                cos_sim_matrix = cosine_similarity(y)
                upper_tri_indices = np.triu_indices_from(cos_sim_matrix, k=1)
                cos_sim_values = cos_sim_matrix[upper_tri_indices]

                bins = np.linspace(0, 1, num=50)
                ax_hist.hist(cos_sim_values, bins=bins, color=COLORS["measured"], edgecolor='white', linewidth=0.4)
                ax_hist.set_xlim(0, 1)
                ax_hist.set_xlabel("Cosine similarity")
                ax_hist.set_ylabel("Frequency")

                ax_hist.set_title(
                    f"{label} — Cosine similarity [min={np.min(cos_sim_values):.2f} | "
                    f"median={np.median(cos_sim_values):.2f} | max={np.max(cos_sim_values):.2f}]"
                )

                try:
                    plot_biclustering(cos_sim_matrix, ids, title=label, ax=ax_biclust)
                except Exception as e:
                    logger.error(f"Biclustering plot failed for {tag} ({label}): {e}")

            except Exception as e:
                logger.error(f"Error computing cosine similarity for tag {tag} ({label}): {e}")
                traceback.print_exc()
        figures.save(fig, "similarity", f"Similarity of the spectra before and after the {mode} calibration", sample=tag)

    toc_heading("Spectra overlay plot", "h3")
        # --- spectra overlay plot ---

    toc_heading("Overlay plots of representative spectra for each sample type (e.g., validation, PST, calcite, Si reference).","p")
    toc_heading("Each subplot shows the raw (solid blue) and calibrated (dashed orange) Raman spectra corresponding to different optical paths or laser wavelengths.","p")
    toc_heading("Axes: Raman shift (cm⁻¹) on the x-axis; intensity (a.u.) on the y-axis.","p")

    figures.save(plot_spectra_heatmaps(y_original, y_calibrated, wavelength, id_original, tag), "heatmap",
                 f"All spectra before and after the {mode} calibration", sample=tag)
    plt.show()
    toc_heading(f"Original vs {mode}-calibrated plots", "h3")
    try:
        # y_original and y_calibrated are [n_spectra × n_wavelengths]
        n_spectra = y_original.shape[0]
        ncols = min(n_spectra, 4)  # up to 6 spectra per row
        nrows = int(np.ceil(n_spectra / ncols))

        fig_spec, axes = plt.subplots(nrows, ncols, figsize=(3.4*ncols, 2.6*nrows + 0.6), sharex=True, sharey=True, layout="constrained")
        axes = np.atleast_1d(axes).flatten()

        for i in range(n_spectra):
            ax = axes[i]
            ax.plot(wavelength, y_original[i, :], color=COLORS["measured"], alpha=0.9, linewidth=1.0, label='original')
            ax.plot(wavelength, y_calibrated[i, :], color=COLORS["calibrated"], alpha=0.9, linewidth=1.0, label=f'{mode}-calibrated', linestyle="--")
            ax.set_title(id_original[i] if i < len(id_original) else f"Spectrum {i+1}", fontsize=8)
            if i % ncols == 0:
                ax.set_ylabel("Intensity / a.u.")
            if i >= (nrows - 1) * ncols:
                ax.set_xlabel(f"Raman shift / {unicode_unit('cm-1')}")

        # Hide any unused axes
        for j in range(i + 1, len(axes)):
            fig_spec.delaxes(axes[j])

        # Shared legend outside
        if len(axes) >1 :
            handles, labels_ = axes[0].get_legend_handles_labels()
            fig_spec.legend(handles, labels_, loc='outside upper right', ncol=2)
        else:
            fig_spec.legend()
        fig_spec.suptitle(f"{tag}")
        figures.save(fig_spec, "spectra", f"Each spectrum before and after the {mode} calibration", sample=tag)

        plt.show()

    except Exception as e:
        logger.error(f"Failed to plot spectra for {tag}: {e}")

