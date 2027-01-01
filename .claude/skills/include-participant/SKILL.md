---
name: include-participant
description: Add a participant's data folder to the VAMAS P6 x/y calibration pipeline - find folders that are not configured, repair the metadata template, add the config entry, run load / x-calibration / y-calibration / resolution as ploomber jobs, and debug the result (missing Ne lines, wrong matches, trimming, units, backgrounds). Use when asked to include, configure, debug or tune a P6 participant (keys like P6_0201).
---

# Include a participant in the calibration pipeline

One participant at a time, in this order. Everything runs from `src/` through `uv run`, with the user's
`env.yaml` and output folder: no temporary folders or env files, never the whole pipeline.
Data folder: `config_root` in `env.yaml`; config: `config_pipeline.json` in it.

`CHECK` below is `uv run python ../.claude/skills/include-participant/scripts/check_participant.py`. It only reads.

## 1. Find it

`CHECK coverage` lists folders without an entry. Before adding one, check that it is not an older copy of a
configured folder (same samples, file names and dates). Key: `P6_` + folder number, `02_1` -> `P6_0201`,
`11_1` -> `P6_01101`. The `tbd` section of the config may already name it. Read every readme and note in the folder.

## 2. Template

Never edit the participant's template; save a corrected copy next to it (`..._fixed.xlsx`, `..._OPfix.xlsx`).
Write it with Excel (`uv run --with pywin32`), openpyxl drops the dropdowns. Usual repairs:

- missing subfolders: if all files are in one folder, set it in `path` of the config entry, or in
  `subfolders.optical_paths` if there is one folder per optical path. If they are in several folders, add the
  subfolder to each file name in the template, relative to `path`
- file names that differ from the disk: correct them in the template after reading the participant's readme. Never
  match files by similar names: a background row may hold the name of the spectrum itself
- Neon or LED under an optical path without a laser wavelength: enter them under the optical path of the samples,
  if the grating and the spectral range are the same. Calibration works per laser wavelength + optical path
- wrong background flag, empty optical path, exposure time that contradicts the file name
- wrong sample label: check the spectrum (TiO2 bands 142/397/639 cm-1 -> `TiPS_Ti`; 1001 -> polystyrene)

Do not guess instrument details or times that no file states; leave them empty. List every correction in `notes`
of the config entry and in the report to the user.

## 3. Config entry

Copy a similar entry: `template`, `path`, `notes`, `exclude_cols`. Spectra are paired with their background by all
columns that are NOT in `exclude_cols`, so list whatever differs between the two (usually power, temperature,
humidity, overexposed) but keep `integration_time_ms`. Options are documented in `README_config.md`:
`units`, `intensity_units`, `preprocess.trim_axes`, `find_kw`, `prominence_coeff`, `neon_exclude`, `skip`, `skip_files`, `background.skip`.
Edit the JSON as text (keep the line endings and other entries) and compare the parsed result with the old one.
Add the key at the END of `dataset_key` and `calibration_key` in `env.yaml`: the
position in the list is part of the product file names.

Data that cannot be used stay in the config with a reason, `"skip": {"calibration": "no Neon spectra"}`, see
`README_config.md`. `P6_xxxx_old` with `"skip": {"all": ...}` is for an older copy and stays out of `env.yaml`.

`CHECK template KEY`: no missing files, no file used twice, nothing left on disk, optical paths have a wavelength.

## 4. Load

`uv run ploomber build --partially spectraframe_KEY --skip-upstream --force`

`--force` is needed after every config change, ploomber does not see `config_pipeline.json`.

`CHECK loaded KEY`: every sample has a background-subtracted spectrum and its known peaks. Look for
- **units**: peaks far from the reference -> axis in nm or pixels (`units`)
- **counts or counts per second**: compare two exposures of one sample. Counts grow with time; if not, `intensity_units: cps`
- **saturation**: maximum does not grow with exposure time. The HDR merge handles it for Neon if a short exposure exists
- **negative mean**: ramanchada2 may have read the wrong column of a multi-column text file; compare with the file

## 5. X-calibration

`uv run ploomber build --partially spectracal_KEY --skip-upstream --force --env--interpolator pchippolyinverse`

Run it also with `poly`; each combination has its own `processed_*` folder. `--env--fit_ne_peaks False` is quicker and
`--env--match_mode cluster` is the alternative matching. "no model" means that the calibration failed: read
`spectracal_KEY.log` and the html report.

`CHECK xcal KEY`: judge by the samples, not by the Neon lines. Neon residuals can be tiny while the samples get
worse. APAP, PST and CAL are independent; Si is not, it sets the laser zero. Peaks beyond the last Ne reference line
(785 nm: 966.5 nm, about 2390 cm-1) are extrapolated.

If it is not good, `CHECK neon KEY` compares options in memory:

| Seen | Cause | Option |
|---|---|---|
| strong lines lost, groups not converged | too many peaks in one fit | smaller `wlen` |
| many groups, slow, doubtful matches, or `Improper input ... N must not exceed M` | noise peaks are fitted, typical for finely sampled or HDR spectra | `prominence_coeff` 10-30 |
| a weak line is matched 2-5 cm⁻¹ off its neighbours (compare the offsets of adjacent lines) and bends the curve | noise or a blend taken for a reference line; it passes the outlier filter | `prominence_coeff` 30-100 |
| the same, but the peak is strong, e.g. 811.85 and 878.38 nm with 785 nm | a stronger neighbour is not resolved | `neon_exclude` |
| a side peak is matched instead of the strong line | one-pixel peak | `width` 2, only if real lines are wider than 2 points |
| a few wrong pairs where reference lines are close | common offset, laser not at its nominal wavelength | `cluster`, or remove the cause above |
| one Neon line has an impossible shape after the HDR merge | two spectra with the same exposure time and different intensity | `skip_files` for the weaker one |
| the task takes minutes after "Find & match calibrated Ne peaks" | noise is fitted in the silicon spectrum | `prominence_coeff` for `si` |
| after calibration silicon itself is not at 520.45 and all samples have the same offset | noise splits the silicon fit in two peaks | `prominence_coeff` 30 for `si` |
| distortion at the low end | axis not linear there | trim `neon` only |

`wlen` and `width` are in data points, so what works depends on the sampling. Change one option, rerun, check again,
and keep the simplest setting that works. The laser wavelength needs reference lines in `rc2const.NEON_WL`.

## 6. Y-calibration and resolution

With the chosen options: `spectracaly_KEY` and `spectrares_KEY`, same command as in 5.

- `CHECK ycal KEY`: corrected PST ratios should come closer to those of other participants (about 0.10-0.15 for
  621, 0.2-0.3 for 1602). The log says which certificate was used; LEDs have the serial number in the sample name
- `resolution_summary*.csv`: `calcite_center` close to 1085.9, otherwise the width is meaningless;
  `uniform_grid` True means that the vendor resampled the axis

- an optical path without LED or NIST SRM uses the one of another path with the same laser and grating
- "background is stronger than its spectrum" for the LED: its background was measured with the LED on, or swapped

## 7. Report

`uv run ploomber build --partially participants_status --skip-upstream --force --env--interpolator pchippolyinverse`
writes the table of all participants (what is good, the problems, what is needed for calibration and for twinning) to `assessment/participants_status` as html and Excel. Two
optical paths with the same numbers are a sign of copied files.

Say what was corrected in the template, which options were needed and why, sample errors before and after, and what
only the participant can confirm. A failed or skipped step is reported as such. If a fix needs pipeline code, make it a
config option with the old behaviour as default, add a pytest test and document it in `README_config.md`; never
write new calibration code. Commit and push only when asked.
