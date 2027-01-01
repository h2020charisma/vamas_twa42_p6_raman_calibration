# VAMAS Project 06 – Raman Calibration Data Analysis Pipeline

[Home](README.md) | [Tasks](README_pipeline.md) | [Input Files](README_input.md) 

This repository contains a [Ploomber](https://ploomber.io/)-based analysis pipeline for [VAMAS TWA 42 Project 6](https://www.vamas.org/twa42/documents/2024_vamas_twa42_p6_raman_calibration.pdf).

## ⚙️ Configuration File env.yaml

Defines global runtime parameters:

- Paths: `config_templates`, `config_root`, `config_output`
- Sample categorization tags: `ne_tag`, `si_tag`, `pst_tag`, `apap_tag`, `calcite_tag`, `tips_tag`, `ti_tag`, etc.: the names of the samples in the templates. `config_pipeline.json` has the settings of a sample under its tag in lower case (`pst`, `cal`), except `neon`, `ne` and `si`, so rename them there too.
- Matching: `match_mode` = `cluster` or `argmin2d`
- Interpolation: `interpolator` = `pchip`
- Execution flags: `fit_ne_peaks` = `True ` enables Neon peak detection (slower)

These are injected into `pipeline.yaml` using [Ploomber](https://ploomber.io/)’s Jinja-style templating.

## ⚙️ Configuration File config_pipeline.json

Maps datasets to: Metadata template file and data directory

```json
{
    "version": "2",
    "templates": {
        "KEY": {
            "template": "folder/Template Raman Reporting_CHARISMA.xlsx",
            "path": "folder/data/",
            "notes": "Neon_5 is overexposed 1000ms. Neon_7 says not overexposed, but it is  (5000ms)",
            "background" : {
                "skip" : ["CAL_2_OP1.csv","APAP_2_OP1.csv","PST_2_OP1.csv"]
            },
            "units" : {
                "neon" : "nm"
            },
            "intensity_units" : "counts",
            "find_kw" : {
                "si" :  {"wlen": 10, "width": 1} 
            },            
            "preprocess" : {
                "trim_axes" : {
                    "method": "x-axis",
                    "boundaries": [100, 3400]
                  }
            }            
            "exclude_cols" : ["date", "time", "measurement", "source", "file_name", "notes", "laser_power_percent",  "laser_power_mW", "background"]
            
        }
        ...
    }
}
```

- **Metadata template file**: Defines the structure and expected content of metadata for consistent parsing.
- **Data directory**: Where raw and intermediate data files are stored.
- **Notes**: Provides context on data quality, missing or inconsistent files, and special handling instructions.
- **Excluded metadata columns**: Specifies columns to ignore during analysis to avoid irrelevant or noisy data.
- **Intensity units** (`intensity_units`): `counts` (default) or `cps` if the instrument software has already divided the spectra by the exposure time. `cps` spectra are multiplied by `integration_time_ms`/1000 in `spectraframe_load.py`, because the HDR merge and the twinning divide by the integration time themselves. `integration_time_ms` has to be the total over all accumulations; `5000, 2 acc` is read as 10000. To check a dataset, compare two exposures of the same sample: counts grow with the exposure time, `cps` do not.
- **Folder prefix** (`path`, `subfolders`): `path` is put before all file names of the template; `{"optical_paths": {"OP1": "OP1_532nm_Data"}}` in `subfolders` adds one folder per optical path. If the files of an optical path are in several folders, the subfolder has to be in the file names of the template.
- **Skipped participants** (`skip`): keep the entry and give the reason instead of leaving it out. `{"calibration": "no Neon spectra"}` loads the data, but the calibration tasks write empty results (the key can stay in `calibration_key`); `{"optical_paths": {"OP3": "reason"}}` ignores one optical path; `{"all": "reason"}` is for an entry that is not used at all (not in the keys of `env.yaml`).
- **Repeated spectra** (`merge_repeats`, default `true`): `spectraframe_load.py` makes one spectrum from the repeated spectra of a sample with the same laser, optical path and laser power (within 15 %; not compared for the lamps Neon and LED). Spectra with the same exposure time, or without one, are averaged; different exposure times are merged (HDR): the longest exposure is used, and shorter ones where it is saturated. The merged row has `overexposed` = `HDR_MERGE` and is used by all next steps instead of the single spectra. Of TiPS only replicates with the same exposure time and laser power (the value in % or mW as given) are averaged, because twinning needs the exposure times; overexposed spectra are left out. With `false` nothing is merged: the next steps use the first Neon spectrum and the mean of all spectra of the other samples, whatever their exposure time.
- **Laser power not measured** (`relative_laser_power`): `true` lets the twinning use the laser power in % if a participant gives no mW at all. The laser powers must then be proportional to the %. Q_HI does not depend on the unit, but the correction factor (CF) of this instrument is in arbitrary units; the results have a note. CWA 18134 requires the measured power.
- **Files not used** (`skip_files`): list of file names (without folders) in the template that are ignored, e.g. one of two Neon spectra with the same exposure time and different intensity, which cannot be merged. The report of `spectraframe_load.py` starts with a check of the file names: files that are not found (with the most similar name in the folder), files in several rows, another optical path in the name, and files that are not in the template.
- **Preferred intensity standard** (`intensity_standard`): certificate id of the standard used for the y calibration if an optical path has more than one, e.g. `"NIST785_SRM2241"`, or `{"optical_paths": {"OP4": "NIST785_SRM2241"}}` for single optical paths. Without it the first one by name is used (`LED...`, then `NIR...`, then `NIST...`). All standards are always calibrated and compared in the report of `spectracaly_[[key]]`; see [docs/ycalibration.md](docs/ycalibration.md). Run `spectracaly_[[key]]` again after a change.
- **Fit of the intensity standard** (`intensity_fit`): `"log"` fits a polynomial to the logarithm of the measured standard, or `{"optical_paths": {"OP3": "log"}}` for single optical paths. The fitted curve then can not reach zero, which helps if the signal of the standard is very weak at the end of the range. It does not reduce the noise there. Without it (or `"certificate"`) the equation of the certificate is fitted. It applies to all standards of the optical path and needs a ramanchada2 with `model_method="log"`. Run `spectracaly_[[key]]` again after a change.
- **Sample in the figure of the intensity calibration** (`figure_sample`): `{"tag": "APAP", "zoom": [1540, 1670]}` shows this sample before and after the correction and enlarges the range `zoom` (cm⁻¹, `null` for no enlarged panel). It can be set for a participant or, next to `templates`, for all. Without it polystyrene (`pst_tag`) is shown, or paracetamol (`apap_tag`) if there is none, also if the sample of `tag` was not measured. Without `zoom` the C–H bands (2800–3100) are enlarged, for calcite nothing; `zoom` without `tag` is for polystyrene. The spectra are normalized to the band of the sample in `LASER_COMPARISON` (`calibration_plots.py`), for other samples to the strongest one.
- **Preprocessing actions**: `preprocess.trim_axes` cuts the spectra to `boundaries` (cm⁻¹) in `spectraframe_load.py`, before the HDR merge and the calibration. A range `[100, 3400]` applies to all samples; `{"neon": [300, 3500]}` (lower case sample names, as in `units`) only to the samples listed. `"optical_paths": {"OP1": {"neon": [300, 3500]}}` next to or instead of `boundaries` does the same for a single optical path. Without either, nothing is trimmed; spectra with an axis in other `units` are not trimmed.
- **Calibration tweaks**: `find_kw` sets the peak finding options per sample (`ne`, `si`, ...). `wlen` (window) and `width` (minimum peak width) are in data points, not cm⁻¹. Defaults: `wlen` 50 for all samples, `width` 1. Peaks within one window are fitted together; if that fit does not converge, all its lines are dropped, so a smaller `wlen` helps when strong Neon lines are missing. `"prominence_coeff": {"ne": 30}` ignores peaks below 30 times the noise (default 3); it helps when noise peaks are fitted together with the lines, typically for finely sampled spectra. It can be set for `si` too, when the silicon fit takes minutes, and for `pst` and `cal`, which are used to verify the calibration (the same `find_kw` keys apply; without an entry the defaults of ramanchada2 are used for them, `wlen` 200 and `width` 2; silicon is always verified with the settings of the calibration). `"si_window": 100` is the range of the silicon spectrum, in cm⁻¹ to both sides of 520.45 (default 50), used for the laser zeroing and for its verification; `{"optical_paths": {"OP1": 100}}` sets it for single optical paths. A wide range has more background, which can pull the fitted peak; a narrow one leaves few points if the spectrum is sampled coarsely. `si_tag` and the tags `Si`, `S0B`, `S0N`, `S0P`, `S1N` are silicon; `"silicon_tags": ["S2B"]`, next to `templates`, adds others. `"max_match_distance": 10` (cm⁻¹, default 10, `null` for no bound) is the largest distance between a found peak and its reference for a pair to count; a farther pair stays in the matched peaks table but is marked as an outlier, so a missing peak is not paired with a distant neighbour. `"neon_exclude": [811.85, 878.38]` leaves out these Neon reference lines (nm), for lines that are weak or overlap with a stronger neighbour, so that the neighbour is matched instead. `"si_profile": "Gaussian"` sets the peak profile of the silicon fit for the x calibration (laser zeroing) and for its verification (default `Pearson4`; any profile of ramanchada2 `fit_peak_multimodel` except `Skewed Gaussian` and `Skewed Voigt`, which give no peak height, so the laser zeroing stops with an error). Use it if Pearson4 does not converge, typically for a silicon band of only a few points with a flat top: then `expon` runs to its limit of 1000 and the errors are huge. Run `spectracal_[[key]]` and the later tasks again after a change.

### 🔑 Role of key in the Pipeline

In the [Ploomber pipeline](README_pipeline.md), the key values defined in the grid section of each task correspond directly to dataset identifiers found in the config_pipeline.json file. These keys (e.g., `0101`, `0401`, etc.) are used to parameterize and parallelize the pipeline over multiple datasets. Here's how this works:

Each key represents a unique dataset entry defined in the JSON configuration (config_pipeline.json). These entries include:

- A metadata template (Excel file),
- A path to raw data (e.g., .txt, .csv, .spa files),
- Optional notes, unit conventions, columns to exclude, and preprocessing settings.

```json
"0601": {
    "template": "...",
    "path": "...",
    "notes": "Spectra in .spa are in pixels...",
    "exclude_cols": [...],
    "preprocess": {
        "trim_axes": {
            "method": "x-axis",
            "boundaries": [100, 3400]
        }
    }
}

```

### 🔁 Role of exclude_cols in Context
In this pipeline, spectra are grouped to identify and link them with the correct background files. This grouping is based on shared metadata attributes, such as sample ID, optical path, or measurement conditions.

However, some metadata fields (e.g., timestamp, filename, laser power, etc.) vary between measurements even when the underlying condition is the same. Including them would unnecessarily fragment the grouping.

To address this, the pipeline constructs the grouping keys as:
```
groupby_cols = [start_col] + [col for col in df.columns if col not in exclude_cols and col != start_col]
```

#### ✅ What exclude_cols does:
- Ensures consistent grouping of related spectra.
- Prevents over-fragmentation of groups caused by inconsequential differences (e.g., timestamp or file name).
- Supports correct association between BACKGROUND_NOT_SUBTRACTED spectra and BACKGROUND_ONLY files.

#### ❌ What exclude_cols does not do:
- It does not exclude columns from analysis, calibration, or plotting.
- It does not drop the fields from the DataFrame — they're still available for later use.

#### 🔧 Example

Suppose you have the following metadata:

| file\_name       | sample\_id | OP  | background                  | date       | laser\_power\_percent |
| ---------------- | ---------- | --- | --------------------------- | ---------- | --------------------- |
| sample1\_OP1.txt | S1         | OP1 | BACKGROUND\_NOT\_SUBTRACTED | 2024-01-01 | 10                    |
| bg1\_OP1.txt     | S1         | OP1 | BACKGROUND\_ONLY            | 2024-01-01 | 10                    |


You define:

```json
"exclude_cols": ["file_name", "date", "laser_power_percent"]
```

Then the grouping is done using just `sample_id` and `OP`, leading to the correct association of the two rows and enabling assignment of the background file.


This structured setup ensures reproducibility and flexibility when processing diverse datasets within the pipeline.