from pathlib import Path
import pandas as pd
from ramanchada2.protocols.calibration.calibration_model import CalibrationModel
from ramanchada2.protocols.calibration.serialization import export_cwa_x
from ramanchada2.protocols.calibration.xcalibration import match_peaks, fit_peaks, exclude_reference_lines
import ramanchada2.misc.constants as rc2const
from ramanchada2.misc.utils.ramanshift_to_wavelength import shift_cm_1_to_abs_nm
import matplotlib.pyplot as plt
import traceback
from plot_style import panel_figsize, COLORS
from utils import (find_peaks, plot_si_peak, plot_fit, get_config_units, get_config_si_profile,
                   load_config, get_config_findkw, get_config_prominence_coeff, get_skip_reason, get_neon_exclude,
                   init_logging, toc_heading, average_spe)
from matched_peaks_analysis import (
    analyze_peak_matching_quality,
    compare_before_after_calibration,
    analyze_systematic_vs_random_errors,
    plot_calibration_analysis
)
import os.path
import numpy as np
from IPython.display import display


# + tags=["parameters"]
product = None
config_templates = None
config_root = None
key = None
neon_tag = None
si_tag = None
pst_tag = None
apap_tag = None
calcite_tag = None
fit_neon_peaks = None
match_mode = None
interpolator = None
test_offset = 0
# -


logger = init_logging(Path(product["nb"]).parent , f"spectracal_{key}.log", roots=[config_root])

def get_calibration_boundaries(model_ne):
    model = model_ne.model
    return (model.x.min(), model.x.max())


def plot_calibration(model_ne, xmin_nm, xmax_nm, npoints=2000, ax=None):
    try:
        model = model_ne.model
        x_range = np.linspace(xmin_nm, xmax_nm, npoints)
        predicted_y = model(x_range)
        diffs = np.diff(predicted_y)
        is_nonmonotonic = diffs < 0  # True where decreasing     
        nonmonotonic_count = np.count_nonzero(is_nonmonotonic)        
        if np.any(is_nonmonotonic):
            logger.debug(f"*** Number of non-monotonic points: {nonmonotonic_count} ****")

        # Plot monotonic and non-monotonic segments
        # one line for the monotonic part, one masked overlay for the decreasing steps
        y_ok = np.where(np.append(~is_nonmonotonic, True), predicted_y, np.nan)
        ax.plot(x_range, y_ok, color=COLORS["ok"], label="monotonic")
        if nonmonotonic_count > 0:
            # a step i is decreasing: mark both of its end points
            bad = np.zeros(len(x_range), dtype=bool)
            bad[:-1] |= is_nonmonotonic
            bad[1:] |= is_nonmonotonic
            ax.plot(x_range, np.where(bad, predicted_y, np.nan), color=COLORS["warn"], linewidth=2.0,
                    label="non-monotonic")
            ax.legend(loc="upper left")
        # ax.scatter(x_range, predicted_y)
        ax.set_ylabel("Calibrated wavelength / nm")
        ax.set_xlabel("Wavelength / nm")
        if nonmonotonic_count > 0:
            ax.set_title(f"Number of non-monotonic points: {nonmonotonic_count} ")
    except Exception as err:
        logger.error(err)


def test_shift(spe):
    if test_offset == 0:
        return spe
    else:
        spe_shifted = spe.set_new_xaxis(spe.x + test_offset)
        # print(f"{min(spe.x)}->{min(spe_shifted.x)}")
        return spe_shifted


def clip_nm_window(spe, win_lo_nm, win_hi_nm):
    # normalize window
    win_lo, win_hi = sorted([win_lo_nm, win_hi_nm])

    x = spe.x
    x_lo, x_hi = min(x), max(x)

    # intersection
    clip_lo = max(win_lo-10, x_lo)
    clip_hi = min(win_hi+10, x_hi)

    # detect no-overlap
    if clip_lo >= clip_hi:
        return spe 
    return spe.trim_axes(method='x-axis',  boundaries=(clip_lo, clip_hi))

def main(df, _config, _ne_units, _si_units, test_offset=0):
    # now try calibration 
    df_bkg_substracted = df.loc[df["background"] == "BACKGROUND_SUBTRACTED"]
    #print(df_bkg_substracted.shape)
    grouped_df = df_bkg_substracted.groupby(["laser_wl", "optical_path"], dropna=False)
    matched_peaks = None
    for group_keys, op_data in grouped_df:
        _success = False
        fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=panel_figsize(3), layout="constrained")
        laser_wl = int(group_keys[0])
        optical_path = group_keys[1]

        ax1.set_title(f"{key} {laser_wl}nm {optical_path}")
        
        if (op_data["sample"] == neon_tag).sum() == 0:
            logger.warning(f"{key} {laser_wl}nm {optical_path}: no {neon_tag} spectrum, not calibrated")
            plt.close(fig)
            continue
        # Check if a row with "sample" == "Neon" and "overexposed" == "HDR_MERGE" exists
        matching_row = op_data.loc[(op_data["sample"] == neon_tag) & (op_data["overexposed"] == "HDR_MERGE")]
        if not matching_row.empty:
            logger.info("Using HDR merge")
            spe_neon = matching_row["spectrum"].iloc[0]
        else:
            spe_neon = op_data.loc[op_data["sample"] == neon_tag]["spectrum"].iloc[0]

        spe_neon = test_shift(spe_neon)

        try:
            spe_sil = average_spe(op_data, si_tag)
            if spe_sil is None:
                raise ValueError(f"{key} {laser_wl}nm {optical_path}: no {si_tag} spectrum")
        except Exception as err:
            logger.warning(err)
            continue
        spe_sil = test_shift(spe_sil)

        spe_sil.plot(ax=ax2, label=si_tag)
        ax2.set_xlabel(_si_units)

        if _si_units == "cm-1":
            spe_sil = spe_sil.trim_axes(method='x-axis', boundaries=(520.45-100, 520.45+100))
           

        # remove pedestal
        spe_sil.y = spe_sil.y - np.min(spe_sil.y)
        spe_sil = spe_sil.subtract_baseline_rc1_snip(niter=40)
        #spe_sil.plot(label="Si")
             
        spe_neon.plot(ax=ax1, label=neon_tag)
        ax1.set_xlabel(_ne_units)
        #spe_sil.plot(ax=ax2, label=si_tag)

        # False should be used for testing only . Fitting may take a while .

        if laser_wl not in rc2const.NEON_WL:
            logger.warning(f"{key} {optical_path}: no reference Ne lines for {laser_wl} nm, not calibrated")
            continue
        neon_exclude = get_neon_exclude(_config, key)
        # the reference lines the model is derived from, also used to match the calibrated Ne spectrum
        neon_wl = exclude_reference_lines(rc2const.NEON_WL[laser_wl], neon_exclude, "nm", laser_wl)
        logger.debug(f"{key} {optical_path}: Ne lines left out {neon_exclude}")
        # these are reference Ne peaks

        try:
            #find_kw = {"wlen": 200, "width": 1}
            find_kw = get_config_findkw(_config, key, "ne")
            logger.debug(find_kw)
            # options for finding peaks    
            fit_peaks_kw = {}
            # options for fitting peaks

            calmodel1 = CalibrationModel(laser_wl)
            calmodel1.nonmonotonic = "drop"
            # create CalibrationModel class. it does not derive a curve at this moment!
            calmodel1.prominence_coeff = get_config_prominence_coeff(_config, key, "ne")
            find_kw["prominence"] = spe_neon.y_noise_MAD() * calmodel1.prominence_coeff

            model_neon1 = calmodel1.derive_model_curve(
                spe=spe_neon,
                ref=None,  # the Ne lines of ramanchada2 for this laser
                exclude_lines=neon_exclude,
                spe_units=_ne_units,
                ref_units="nm",
                find_kw=find_kw,
                fit_peaks_kw=fit_peaks_kw,
                should_fit=fit_neon_peaks,
                name="Neon calibration",
                match_method="argmin2d" if match_mode is None else match_mode,
                interpolator_method="pchip" if interpolator is None else interpolator,
                extrapolate=True
            )
            # now derive_model_curve finds peaks, fits peaks, matches peaks and derives the calibration curve
            # and model_neon.process() could be applied to Si or other spectra
            logger.info(model_neon1.model)
            model_neon1.model.plot(ax=ax3)
            
            model_neon1.matched_peaks["sample"] = "Ne"
            model_neon1.matched_peaks["optical_path"] = optical_path
            model_neon1.matched_peaks["laser_wl"] = laser_wl
            model_neon1.matched_peaks["before_after"] = "1.original"
            if matched_peaks is None:
                matched_peaks = model_neon1.matched_peaks
            else:
                matched_peaks = pd.concat([matched_peaks, model_neon1.matched_peaks])
            plt.show()
            _success = True 
        except Exception:
            _success = False
            traceback.print_exc()

        if not _success:
            continue

        # The second step of the X calibration - Laser zeroing

        try:
            fig, (ax, ax1) = plt.subplots(1, 2, figsize=panel_figsize(2, width=4.5), layout="constrained")
            find_kw = get_config_findkw(_config, key, "si")
            logger.debug(find_kw)
            # options for finding peaks    
            fit_peaks_kw = {}
            # options for fitting peaks       

            spe_sil_resampled = spe_sil

            spe_sil_ne_calib = model_neon1.process(
                spe_sil_resampled, spe_units=_si_units, convert_back=False
            )
            spe_sil_ne_calib.plot(ax=ax, label="Si [Ne calibrated only] len={}".
                                format(len(spe_sil_ne_calib.x)), fmt='+-')
            ax.set_xlabel("Wavelength/nm")
            #ay = ax.twiny()
            #ay.set_xlabel(_si_units)
            #spe_sil_resampled.plot(ax = ay, label="original", color="red")

            ne_calib = model_neon1.process(
                spe_neon, spe_units=_ne_units, convert_back=False
            )        
            logger.info("Find & match calibrated Ne peaks")
            ne_fit_res, ne_spe_pos_dict = fit_peaks(
                ne_calib, find_kw, fit_peaks_kw, profile="Gaussian", should_fit=fit_neon_peaks)
            logger.info(ne_spe_pos_dict)
            _x, _ref, _, _, df_ne_calib = match_peaks(
                ne_spe_pos_dict, neon_wl, spe_units ="nm", match_method=match_mode) 

            df_ne_calib["sample"] = "Ne"
            df_ne_calib["optical_path"] = optical_path
            df_ne_calib["laser_wl"] = laser_wl
            df_ne_calib["before_after"] = "2.Ne_clbr"
            display(df_ne_calib)
            if matched_peaks is None:
                matched_peaks = df_ne_calib
            else:
                matched_peaks = pd.concat([matched_peaks, df_ne_calib])            
            #elf.spe_pos_dict = spe_pos_dict
            #self.fit_res = fit_res
            #return self.fit_res.to_dataframe_peaks()


            # ne_calib.plot(ax=ax1, label="Ne calib")
            # spe_sil_ne_calib.plot(ax=ax1, label="Si")
            plot_calibration(model_neon1, min(ne_calib.x), max(ne_calib.x), ax=ax1)


            calmodel1.prominence_coeff = get_config_prominence_coeff(_config, key, "si")
            # in case there are nans from the calibration curve extrapolation
            spe_sil_ne_calib = spe_sil_ne_calib.dropna()
            find_kw["prominence"] = (
                spe_sil_ne_calib.y_noise_MAD() * calmodel1.prominence_coeff
            )

            lo_nm = shift_cm_1_to_abs_nm(520.45-100, laser_wl)
            hi_nm = shift_cm_1_to_abs_nm(520.45+100, laser_wl)
            si_peak_nm_left, si_peak_nm_right = sorted([lo_nm, hi_nm])
            spe_sil_ne_calib = clip_nm_window(spe_sil_ne_calib, si_peak_nm_left, si_peak_nm_right )

            model_si = calmodel1.derive_model_zero(
                spe=spe_sil_ne_calib,
                ref={520.45: 1},
                spe_units=model_neon1.model_units,
                ref_units="cm-1",
                find_kw=find_kw,
                fit_peaks_kw=fit_peaks_kw,
                should_fit=True,
                name="Si calibration",
                profile=get_config_si_profile(_config, key)
            )
            ax.axvline(x=model_si.model, color=COLORS["reference"], linestyle='--', linewidth=1.0, label="Peak found {:.3f} nm".format(model_si.model))
            logger.info(model_si)
            plot_fit(model_si.fit_res, ax, linestyle='--')
            ax.legend()
            # print("fit_res", model_si.fit_res)
            logger.debug(len(spe_sil_ne_calib.x))
            display(model_si.peaks)
        except Exception:
            _success = False
            traceback.print_exc()

        if not _success:
            continue
        else:
            calmodel1.save(os.path.join(product["calmodels"],
                                    f"calmodel_{laser_wl}_{optical_path}.pkl"))
            # portable formats (CWA 18133 §8): full model as JSON + calibration curve as CSV
            try:
                _base = os.path.join(product["calmodels"],
                                     f"calmodel_{laser_wl}_{optical_path}")
                calmodel1.save(_base + ".json")
                if _ne_units == "cm-1":
                    _range = (float(np.min(spe_neon.x)), float(np.max(spe_neon.x)))
                else:  # nm/pixel neon axis: use the CWA-typical Raman shift range
                    _range = (100.0, 3500.0)
                export_cwa_x(calmodel1, _base + "_cwa", spectral_range=_range,
                             metadata={"key": key, "optical_path": optical_path,
                                       "laser_wl": int(laser_wl),
                                       "match_method": match_mode,
                                       "interpolator": interpolator})
            except Exception:
                traceback.print_exc()

            calmodel1.plot()
        # let's check the Si peak of the calibrated spectrum
        si_peak = 520.45
        spe_sil_calibrated = calmodel1.apply_calibration_x(spe_sil, spe_units=_si_units)
        #has_nan = np.any(np.isnan(spe_sil_calibrated.x))
        _w = 50
        spe_test = spe_sil_calibrated.dropna().trim_axes(method='x-axis', boundaries=(si_peak-_w, si_peak+_w))
        # print(spe_test.x, spe_test.y)
        fitres, cand = find_peaks(spe_test,
                                profile=get_config_si_profile(_config, key),
                                find_kw=get_config_findkw(_config, key, "si"),
                                vary_baseline=False,
                                prominence_coeff=get_config_prominence_coeff(_config, key, "si"))
        if len(fitres) > 0:
            plot_si_peak(spe_sil, spe_test, fitres)

        tags = [neon_tag, si_tag, pst_tag, apap_tag, calcite_tag]


        # Calculate subplot grid dimensions
        n_plots = len(tags)
        n_cols = min(3, n_plots)  # Maximum 3 columns
        n_rows = int(np.ceil(n_plots / n_cols))

        fig, axes = plt.subplots(n_rows, n_cols, figsize=(3.6*n_cols, 3.0*n_rows), layout="constrained")

        # Flatten axes array for easy iteration
        axes = np.array(axes).flatten()

        for idx, (ax, tag) in enumerate(zip(axes[:n_plots], tags)):
            try:
                spe = average_spe(op_data, tag)
                if spe is None:
                    continue
                spe = test_shift(spe)
                spe.y = spe.y - np.min(spe.y)
                spe_units=get_config_units(_config, key, 
                                                    tag="si" if tag in ["S0B","S0N"] else "ne" if tag in ["Neon"] else tag.lower())
                spe_cal = calmodel1.apply_calibration_x(
                    spe, spe_units=spe_units)
                if spe_units == "pixel":
                    spe.plot(label=f"{tag} [{spe_units}]", ax=ax.twinx())
                else:
                    spe.plot(label=tag, ax=ax)
                spe_cal.plot(label=f"calibrated {tag}", ax=ax, linestyle='--', color=COLORS["calibrated"])
                ax.legend()
                ax.set_title(tag)
            except Exception as err:
                traceback.print_exc()
                logger.error(f"Error processing {tag}: {err}")

        # Hide any unused subplots
        for idx in range(n_plots, len(axes)):
            axes[idx].set_visible(False)

        plt.show()
    matched_peaks["key"] = key
    matched_peaks["match_mode"] = match_mode

    matched_peaks.to_csv(product["matched_peaks"], index=False)
    

Path(product["calmodels"]).mkdir(parents=True, exist_ok=True)

try:
    df = pd.read_hdf(upstream["spectraframe_*"][f"spectraframe_{key}"]["h5"], key="templates_read")
    _config = load_config(os.path.join(config_root, config_templates))
    _ne_units = get_config_units(_config, key, tag="neon")
    _si_units = get_config_units(_config, key, tag="si")
    _skip = get_skip_reason(_config, key)
    if _skip:
        toc_heading(f"Not calibrated: {_skip}", "h2")
        logger.warning(f"{key}: calibration skipped, {_skip}")
        # empty products, so that the later tasks can run
        pd.DataFrame(columns=["spe", "reference", "sample", "optical_path", "laser_wl", "before_after",
                              "key", "match_mode"]).to_csv(product["matched_peaks"], index=False)
    else:
        main(df, _config, _ne_units, _si_units, test_offset)
except Exception as err:
    traceback.print_exc()

try:
    matched_peaks = pd.read_csv(product["matched_peaks"])
    if not matched_peaks.empty:
        # Run analyses
        summary = analyze_peak_matching_quality(matched_peaks)
        display(summary)
        comparison = compare_before_after_calibration(matched_peaks)
        display(comparison)
        systematic_analysis = analyze_systematic_vs_random_errors(matched_peaks)
        display(systematic_analysis)
        # Visualize
        fig = plot_calibration_analysis(
            matched_peaks,
            output_path=os.path.join(Path(product["nb"]).parent, 'calibration_analysis_comprehensive.png'))
        plt.show()
except Exception as err:
    traceback.print_exc()