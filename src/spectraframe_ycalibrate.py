import pandas as pd
import os.path
from pathlib import Path
from utils import (load_config, load_calibration_model)
from ramanchada2.protocols.calibration.serialization import export_cwa_y
from ramanchada2.protocols.calibration.ycalibration import (
    YCalibrationComponent, CertificatesDict)
import matplotlib.pyplot as plt
import traceback
import pickle
import warnings
from utils import (
    toc_heading, get_config_units, init_logging, find_intensity_standards, get_skip_reason
    )

# + tags=["parameters"]
product = None
config_templates = None
config_root = None
key = None
upstream = None
pst_tag = None
apap_tag = None
# -


logger = init_logging(Path(product["nb"]).parent , f"spectracaly_{key}.log")

_config = load_config(os.path.join(config_root, config_templates))
warnings.filterwarnings('ignore')

toc_heading(f"Relative intensity calibration {key}")


def create_ycal(spe_srm, xcalmodel=None, cert_srm=None, window_length=0):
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
    ycal = YCalibrationComponent(cert_srm.wavelength, srm_calibrated, cert_srm)
    return ycal, srm_calibrated


def main(df, calmodel_path, config):
    certificates = CertificatesDict()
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
            fig, axes = plt.subplots(1, 3, figsize=(15, 3))
            for i in [0, 1, 2]:
                axes[i].grid()
                axes[i].set_xlabel('Wavenumber/cm⁻¹')
            axes[0].set_title(f"[{key}] {laser_wl}nm {optical_path}"
                              + ("" if srm_optical_path == optical_path else f", standard of {srm_optical_path}"))
            certs[cert].plot(ax=axes[0], color='pink')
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
            ycal, srm_calibrated = create_ycal(
                srm_spe, xcalmodel=xcalmodel, cert_srm=certs[cert], window_length=0)
            # save y model
            with open(os.path.join(product["ycalmodels"],
                                    f"ycalmodel_{laser_wl}_{optical_path}_{cert}.pkl"), "wb") as f:
                pickle.dump(ycal, f)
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
        
            srm_spe.plot(ax=axes[0].twinx(), label='measured')
            srm_calibrated.plot(ax=axes[0].twinx(),
                                color='green', fmt='--')
            for index, tag in enumerate([pst_tag, apap_tag]):
                matching_row = op_data.loc[(op_data["sample"] == tag)]
                if matching_row.empty:
                    continue
                axes[index+1].set_title(tag)                
                spe_to_correct = matching_row["spectrum"].iloc[0]
                spe_to_correct = spe_to_correct.trim_axes(method="x-axis", boundaries=certs[cert].raman_shift)
                spe_to_correct.plot(ax=axes[index+1], label='original')
                spe_to_correct = spe_to_correct.subtract_baseline_rc1_snip(niter=40)
                spe_to_correct.plot(ax=axes[index+1],  fmt='--', color = "green", label='baseline')

                spe_ycalibrated = ycal.process(spe_to_correct)
                spe_ycalibrated.plot(ax=axes[index+1].twinx(), fmt='--', color='orange', label='y-calibrated')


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
        main(df, calmodel_path, _config)
except Exception:
    traceback.print_exc()