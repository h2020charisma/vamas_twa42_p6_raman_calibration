import pandas as pd
import os.path
from pathlib import Path
from calibration_plots import LASER_COMPARISON, plot_intensity_calibration
from figure_files import FigureFiles
from plot_style import panel_figsize, COLORS
from utils import (load_config, load_calibration_model)
from ramanchada2.protocols.calibration.serialization import export_cwa_y
from ramanchada2.protocols.calibration.ycalibration import (
    YCalibrationComponent, CertificatesDict)
import matplotlib.pyplot as plt
import traceback
import pickle
import warnings
from utils import (
    toc_heading, get_config_units, init_logging, find_intensity_standards, get_skip_reason,
    get_intensity_standard, get_intensity_fit, calibrate_sample, trim_sample, average_spe, INTENSITY_STANDARDS_FILE
    )
from status_utils import compare_intensity_standards, intensity_factor
from IPython.display import display
import numpy as np

# + tags=["parameters"]
product = None
config_templates = None
config_root = None
key = None
upstream = None
pst_tag = None
apap_tag = None
calcite_tag = None
# -


logger = init_logging(Path(product["nb"]).parent , f"spectracaly_{key}.log", roots=[config_root])
figures = FigureFiles(product.get("figures"), key=key)

_config = load_config(os.path.join(config_root, config_templates))
warnings.filterwarnings('ignore')

toc_heading(f"Relative intensity calibration {key}")


def create_ycal(spe_srm, xcalmodel=None, cert_srm=None, window_length=0, fit="certificate"):
    if cert_srm is None:
        return None, spe_srm
    srm = spe_srm.trim_axes(method="x-axis", boundaries=cert_srm.raman_shift)
    if xcalmodel is not None:
        srm_calibrated = xcalmodel.apply_calibration_x(srm)
    else:
        srm_calibrated = srm
    if window_length > 0:
        # smoothing modifies amplitude !
        maxy = max(srm_calibrated.y)
        srm_calibrated = srm_calibrated.smoothing_RC1(
            method="savgol", window_length=window_length, polyorder=3)
        srm_calibrated.y = maxy*srm_calibrated.y/max(srm_calibrated.y)
    ycal = YCalibrationComponent(cert_srm.wavelength, srm_calibrated, cert_srm, model_method=fit)
    # a ramanchada2 without this fit interpolates and says nothing
    if fit == "log" and not getattr(ycal.model, "equation", "").startswith("np.exp("):
        logger.warning(f"{cert_srm.id}: the logarithm was not fitted (too few points, or ramanchada2 without "
                       "this fit), the measured spectrum is interpolated")
    return ycal, srm_calibrated


def reference_band(tag):
    """Strongest band next to 1000 cm-1, where the factor is about 1."""
    return {pst_tag: LASER_COMPARISON["pst_tag"]["band"], apap_tag: LASER_COMPARISON["apap_tag"]["band"]}[tag]


def plot_standards(op_data, xcalmodel, ycalmodels, used, title, laser_wl, optical_path):
    """Correction curves and corrected samples of all standards of one optical path."""
    fig, axes = plt.subplots(1, 3, figsize=panel_figsize(3, height=3.4), layout="constrained")
    fig.suptitle(title)
    axes[0].set_title("Correction factor, 1 at 1000 cm⁻¹")
    axes[0].set_yscale("log")
    for cert, ycal in ycalmodels.items():
        x = np.linspace(*ycal.ref.raman_shift, 500)
        x = x[(x >= min(ycal.spe.x)) & (x <= max(ycal.spe.x))]
        axes[0].plot(x, intensity_factor(ycal, x), label=cert + (" (used)" if cert == used else ""))
    axes[0].legend()
    for ax, tag in zip(axes[1:], [pst_tag, apap_tag]):
        ax.set_title(f"{tag}, 1 at the reference band")
        rows = op_data.loc[op_data["sample"] == tag]
        if rows.empty or xcalmodel is None:
            continue
        band = reference_band(tag)
        for i, (cert, ycal) in enumerate(ycalmodels.items()):
            try:
                _, spe_x, spe_xy = calibrate_sample(
                    average_spe(rows, tag), xcalmodel, ycal)
            except Exception:
                traceback.print_exc()
                continue
            for spe, name in ([(spe_x, "x only")] if i == 0 else []) + [(spe_xy, cert)]:
                height = np.max(spe.y[np.abs(spe.x - band) < 10])
                ax.plot(spe.x, spe.y / height, label=name, color=COLORS["reference"] if name == "x only" else f"C{i}", linewidth=1.0)
        ax.legend()
    for ax in axes:
        ax.set_xlabel("Raman shift / cm⁻¹")
    figures.save(fig, "intensity_standards", "Comparison of the intensity standards",
                 laser_wl=laser_wl, optical_path=optical_path)
    plt.show()


def report_standards(op_data, laser_wl, optical_path, xcalmodel, ycalmodels, preferred):
    """Choose the standard used by the next steps and compare it with the others.

    The choice is the preferred one (intensity_standard in the configuration), otherwise
    the first by name.

    Returns:
        DataFrame with one row per standard
    """
    used = preferred if preferred in ycalmodels else sorted(ycalmodels)[0]
    if preferred is not None and preferred != used and f"{laser_wl}_" in str(preferred):
        logger.warning(f"{laser_wl} {optical_path}: preferred standard {preferred} not available, using {used}")
    table = compare_intensity_standards(op_data, xcalmodel, ycalmodels)
    table.insert(0, "used", table["certificate"] == used)
    table.insert(0, "optical_path", optical_path)
    table.insert(0, "laser_wl", laser_wl)
    if len(ycalmodels) > 1:
        toc_heading(f"Comparison of intensity standards {laser_wl}nm {optical_path}", "h2")
        toc_heading(f"Used by the next steps: {used}" + (" (preferred in the configuration)" if used == preferred else
                    " (first by name, no preference in the configuration)"), "p")
        display(table.round(3))
        plot_standards(op_data, xcalmodel, ycalmodels, used, f"[{key}] {laser_wl}nm {optical_path}",
                       laser_wl, optical_path)
    return table


def main(df, calmodel_path, config):
    """Fit, save and compare the intensity models; returns the table of the standards."""
    certificates = CertificatesDict()
    tables = []
    df_bkg_substracted = df.loc[df["background"] == "BACKGROUND_SUBTRACTED"]
    grouped_df = df_bkg_substracted.groupby(["laser_wl", "optical_path"], dropna=False)
    for group_keys, op_data in grouped_df:
        laser_wl = group_keys[0]
        optical_path = group_keys[1]
        if str(laser_wl) not in certificates.config_certs:
            logger.warning(f"{laser_wl} {optical_path}: no intensity certificates for this wavelength")
            continue
        certs = certificates.get_certificates(wavelength=laser_wl)
        standards = find_intensity_standards(df_bkg_substracted, laser_wl, optical_path, certs)
        fit = get_intensity_fit(config, key, optical_path)
        ycalmodels = {}
        for cert in certs:
            if cert not in standards:
                logger.warning(f"{laser_wl} {optical_path} {cert} Not Found")
                continue
            srm_optical_path = standards[cert]["optical_path"]
            if srm_optical_path == optical_path:
                logger.info(f"{laser_wl} {optical_path} {cert} Found")
            elif load_calibration_model(laser_wl, optical_path, calmodel_path) is None:
                continue  # no x-calibration, there is nothing to correct
            else:
                logger.info(f"{laser_wl} {optical_path} {cert} measured on {srm_optical_path} (same laser and grating)")
            srm_spe = standards[cert]["spectrum"]
            try:
                xcalmodel = load_calibration_model(laser_wl, srm_optical_path, calmodel_path)
                if xcalmodel is None and srm_optical_path != optical_path:
                    xcalmodel = load_calibration_model(laser_wl, optical_path, calmodel_path)
            except Exception as err:
                traceback.print_exc()
                xcalmodel = None
            # No savgol pre-smoothing: YCalibrationComponent now fits the measured
            # reference with the certificate's own functional form, which denoises
            # analytically (and does not distort the amplitude as smoothing did).
            ycal, _ = create_ycal(
                srm_spe, xcalmodel=xcalmodel, cert_srm=certs[cert], window_length=0, fit=fit)
            # save y model
            with open(os.path.join(product["ycalmodels"],
                                    f"ycalmodel_{laser_wl}_{optical_path}_{cert}.pkl"), "wb") as f:
                pickle.dump(ycal, f)
            ycalmodels[cert] = ycal
            # portable formats (CWA 18133 §8): intensity-factor curve CSV + full model JSON
            try:
                export_cwa_y(
                    ycal,
                    os.path.join(product["ycalmodels"],
                                 f"ycalmodel_{laser_wl}_{optical_path}_{cert}_cwa"),
                    metadata={"key": key, "optical_path": optical_path,
                              "laser_wl": int(laser_wl), "certificate": cert,
                              "standard_optical_path": srm_optical_path},
                    x_calibration_ref=f"calmodel_{laser_wl}_{optical_path}.json",
                )
            except Exception:
                traceback.print_exc()

            title = f"[{key}] {laser_wl}nm {optical_path}"
            if srm_optical_path != optical_path:
                title += f", standard of {srm_optical_path}"
            try:
                plot_intensity_calibration(
                    ycal, title, op_data, load_calibration_model(laser_wl, optical_path, calmodel_path),
                    {"pst_tag": pst_tag, "apap_tag": apap_tag, "calcite_tag": calcite_tag}, config, key)
                figures.save(plt.gcf(), "intensity", "Relative intensity calibration",
                             laser_wl=laser_wl, optical_path=optical_path, certificate=cert)
                plt.show()
            except Exception as err:  # e.g. a wrong figure_sample, the model is saved already
                logger.exception(err)
        if ycalmodels:
            tables.append(report_standards(
                op_data, laser_wl, optical_path, load_calibration_model(laser_wl, optical_path, calmodel_path),
                ycalmodels, get_intensity_standard(config, key, optical_path)))
    return pd.concat(tables, ignore_index=True) if tables else None


Path(product["ycalmodels"]).mkdir(parents=True, exist_ok=True)
try:
    df = pd.read_hdf(upstream["spectraframe_*"][f"spectraframe_{key}"]["h5"], key="templates_read")
    _config = load_config(os.path.join(config_root, config_templates))
    calmodel_path = upstream["spectracal_*"][f"spectracal_{key}"]["calmodels"]
    _skip = get_skip_reason(_config, key)
    if _skip:
        toc_heading(f"Not calibrated: {_skip}", "h2")
        logger.warning(f"{key}: calibration skipped, {_skip}")
    else:
        _standards = main(df, calmodel_path, _config)
        if _standards is not None:
            _standards.to_csv(os.path.join(product["ycalmodels"], INTENSITY_STANDARDS_FILE), index=False)
except Exception:
    traceback.print_exc()