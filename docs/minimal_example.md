# Minimal worked example — x-calibration and resolution

One page for a new colleague. It says what to run, what to expect, and which two
choices you must not change. It covers the x-axis only (CWA 18133:2024 sections
2–4). The y-axis (relative intensity) is [ycalibration.md](ycalibration.md).

Read the definitions first if the words are new:
[xcalibration.md](xcalibration.md) and [resolution_curves.md](resolution_curves.md).

## Terms used on this page

| Term | Meaning |
|---|---|
| **calibrant** | A sample with known spectral lines. Neon fixes the axis. Silicon fixes the origin. Calcite measures resolution. |
| **x-calibration** | Build the map from detector position to wavenumber. See CWA 18133 §2. |
| **laser zeroing** | Shift the axis so the silicon line sits at 520.45 cm⁻¹. Second step of x-calibration. |
| **calmodel** | The `CalibrationModel` object that holds both steps. The pipeline saves it as a product. |
| **SpeD** | Spectral distribution curve — cm⁻¹ per pixel of the calibrated axis. CWA §3.1.9. |
| **PRC** | Pixel resolution curve — fitted neon FWHM against position. CWA §3.1.5. |
| **SRes** | Spectral resolution at 1085.91 cm⁻¹, from the calcite FWHM by ASTM E2529. CWA §3.1.10. |
| **template** | The participant Excel sheet that names each sample and its file. |
| **HDR merge** | The combined high-dynamic-range measurement of one sample. The pipeline prefers it. |

## What to run

Three commands. The demo data is inside the repository, so no download is needed.

```sh
uv sync
cd src
uv run ploomber build -e pipeline.demo.yaml
```

Then open the report:

```
examples/ploomber_demo/rc2output/overview.html
```

To work by hand instead, run the notebook:

```
examples/notebook/calibration_resolution_minimal.ipynb
```

It repeats the same steps with one call each, and ends by printing the notebook
value next to the pipeline value for every quantity. The two must agree. If they
do not, the notebook and `src/spectraframe_resolution.py` have drifted apart.

## What each step does

| # | Step | Function you call | Pipeline stage | Product |
|---|---|---|---|---|
| 1 | Read a file | `Spectrum.from_local_file` | `spectraframe_load.py` | — |
| 2 | Read the loaded set | `pd.read_hdf(..., key="templates_read")` | `spectraframe_load.py` | `spectraframe_load-0.h5` |
| 3 | Neon axis | `CalibrationModel.derive_model_curve` | `spectraframe_calibrate.py` | `calmodels/calmodel_532_S3.pkl` |
| 4 | Silicon zero | `CalibrationModel.derive_model_zero` | `spectraframe_calibrate.py` | same `calmodels` product |
| 5 | Check the result | `CalibrationModel.apply_calibration_x` | `spectraframe_calibrate.py` | `matched_peaks.csv` |
| 6 | Resolution | `resolution_from_calibration` | `spectraframe_resolution.py` | `resolution_summary-0.csv` |

The demo participant is `CSIC_ICV`, laser 532 nm, optical path `S3`. The demo
runs one participant only; the full pipeline grids over all of them.

## Two rules you must not change

Both rules change the numbers. They are the most common way to get a result that
does not match the report.

**1. Keep the HDR merge for neon.** `templates_read` holds four rows with
`sample == "Neon"`. `spectraframe_resolution.py` has one helper,
`select_spectrum(..., prefer_hdr=True)`, that takes the row with
`overexposed == "HDR_MERGE"`. A plain name match takes the first row instead.
Measured on this dataset, that is not a small difference:

| Neon row chosen | `derive_model_curve` time | Neon lines matched |
|---|---|---|
| first plain `Neon` row | 119.1 s | 9 |
| `HDR_MERGE` row (correct) | 17.9 s | 17 |

The wrong row is almost seven times slower and matches about half as many reference lines.

**2. Keep only background-subtracted rows, in one group.** Filter on
`background == "BACKGROUND_SUBTRACTED"`, then on one `laser_wl` and one
`optical_path`. Both stages do this before they pick anything.

## Fit the peaks or not

`fit_ne_peaks` in `src/env.demo.yaml`, and `FIT_PEAKS` in the notebook, control
the same thing: whether every candidate peak gets a least-squares fit.

| Setting | Use it when | Cost |
|---|---|---|
| `True` | You want the real numbers. This is what the pipeline does. | Several minutes. |
| `False` | You are checking that the workflow runs. | Seconds. Fewer fitted neon peaks, so thinner resolution curves. |

Keep the two settings equal when you compare the notebook with the pipeline. The
output folder name carries the setting (`processed_<fit_ne_peaks>_<match_mode>_<interpolator>`),
so a mismatch means you are comparing against a different run.

## What you should see

Values below are from the demo run of `spectrares_CSIC_ICV`
(`processed_True_qargmin2d_poly/CSIC_ICV/resolution_summary-0.csv`). The notebook
prints these beside its own.

| Quantity | Expected | Note |
|---|---|---|
| `n_neon_peaks` | 26 | Above the `MIN_NEON_PEAKS` floor, so a curve is drawn. |
| `curve_ok` | True | |
| `curve_monotonic` | False | Non-monotonic points are dropped, not a failure. |
| `neon_fwhm_median` | 4.046 cm⁻¹ | |
| `calcite_center` | 1089.816 cm⁻¹ | Near the 1085.91 cm⁻¹ calcite line. |
| `calcite_fwhm` | 5.254 cm⁻¹ | Voigt fit. |
| `spectral_resolution` | 4.477 cm⁻¹ | SRes by ASTM E2529. |
| `sres_plausible` | **False** | See the caveat below. |
| `within_cwa_boundary` | True | Pixel resolution 0.228 nm, inside the CWA Table 1 limit of 0.8 nm. |
| `uniform_grid` | False | The axis is a real detector grid, not a vendor-resampled export. |

**Caveat on this dataset.** `sres_plausible` is False: the calcite-derived SRes
falls well below the neon-derived instrument function, so the code does not apply
the laser-effect rescale and draws no spectral resolution curve. The value is
still reported. Do not present `spectral_resolution` from this participant as a
passed result. `uniform_grid` and `sres_plausible` are the two columns to read
before you quote any resolution number.

## If it does not run

| Symptom | Cause and fix |
|---|---|
| `No load product` | Build the demo first. The notebook reads the load product, it does not parse raw files. |
| A cell runs for minutes then dies | Fitting is on. Set `FIT_PEAKS = False` for a quick pass, or raise the cell timeout. |
| `Key backend: 'Agg ' is not a valid value` | On Windows, `set MPLBACKEND=Agg &&` puts a trailing space in the value. Use `set "MPLBACKEND=Agg"&&`. |
| Notebook numbers differ from the report | Check both rules above, then check that `FIT_PEAKS` matches `fit_ne_peaks`. |
| No CSV for the comparison cell | The folder name encodes the run configuration. Match `fit_ne_peaks` to `FIT_PEAKS`. |

## Next steps

- Relative intensity (y) calibration: `src/spectraframe_ycalibrate.py`,
  [ycalibration.md](ycalibration.md).
- Cross-provider comparison: `src/calibration_verify.py`.
- Cross-instrument resolution: `src/resolution_compare.py`.
- Pipeline tasks and wiring: [README_pipeline.md](../README_pipeline.md).
- Configuration keys: [README_config.md](../README_config.md).
