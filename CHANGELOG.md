# Changelog

## `feature/cwa18134-twinning-pipeline` (unreleased, since `main`)

Adds the CWA 18134 twinning stage, a participants status table, more flexible loading and
calibration settings, and a shared publication-style figure setup.

### Added

- **Results site**: task `results_site` makes one self-contained folder of static pages, `processed_*/site`,
  with an overview table, one page per participant, the comparison figures, the full reports and the
  calibration files. All links are relative and nothing is loaded from the internet (checked after each build).
  It uses products of the other tasks only. The tasks save their figures as files with an index
  (product `figures` in `pipeline.yaml`).
- **Twinning site**: `twinning_site` does the same for the twinning, `processed_*/twinning/site`: a table of
  all pairs and one page per pair, both calibration modes, with the meaning of PASS and FAIL. The results
  site includes and links it.
- **Release pipeline**: `pipeline.release.yaml` makes both sites and copies the site to `release_folder/site`
  if `release_enable` is true. Run it after `pipeline.yaml` and `pipeline.twinning.yaml`; it stops if results
  are missing or the twinning is older than the calibration. These two make no site and no release any more.
- `calibration_verify_xy` shows the similarity of the spectra for all three stages: original, x-calibrated
  and with both corrections. The site shows only this figure, not that of `calibration_verify_x`, in full size and
  under a heading with the sample.
- The footer of the sites links the GitHub repositories of the pipeline and of ramanchada2. The twinning
  pages link back to the calibration results. On the comparison page each sample has a heading and a link to the
  top, and the peak errors are shown in full width.
- Each figure of the sites has a caption that explains it; the texts are in `site_templates/captions.yaml`.
- `release.py` copies only the site, to `release_folder/site`; other files there are not touched.
- The reports in the sites have no full local paths, only paths relative to the data and results folders.
- `spectraframe_load.xlsx` and `overview.xlsx` have the file names relative to `config_root`; the `.h5` files keep the full paths.
- The participants status names the samples by their tags in `env.yaml` in all texts.
- The error of each reference peak is one table of colours, instruments by reference peaks, instead of one
  small plot per peak with its own scale.
- **Twinning (CWA 18134)**
  - `pipeline.twinning.yaml` with `twinning` (grid `xy`, `x`), which reads the spectra and the calibration
    made by `pipeline.yaml` (run it first) and never calculates or writes them; implemented in `twinning.py` and `twinning_utils.py`
    (correction factor and Q_HI per reference/twinned pair).
  - Separate configuration in `env.twinning.example.yaml`, kept apart from `env.yaml`.
  - Twinning of instruments measured at different laser powers, also with the laser power in %.
  - Spectra are x-calibrated and y-calibrated with the code of `calibration_verify`, and the
    correction factor is applied to other samples.
  - Twinning with incomplete TiPS data; failed TiO2 peak fits are repeated.
  - Results in the folder of the calibration settings,
    `processed_{fit_ne_peaks}_{match_mode}_{interpolator}/twinning/{xy,x}/`.
  - Figures after CWA 18134 Figures 7 and 8 (`ramanchada2.protocols.twinning_figures`): spectra before and after the
    baseline removal, before and after the CF, power regression lines with the verification.
  - The baseline is removed once, after the calibration and the normalization (section 6.3), with
    the same criterion for all instruments; ALS or SNIP, configured with `twinning_baseline`.
  - The twinning itself is `TwinningComponent` of ramanchada2, with the settings of the pipeline
    (`twinning_utils.twinning_component`); the own subclass is removed. The intensity of the reference band is
    interpolated at its fitted position, not read at the next point: CF changes by up to 3 %, for
    one instrument with few points per band by 7 %.
  - Files that can not be used (maps, missing files) are named in one line per participant, with a
    warning only if no spectrum is left at a laser power. ASCII exports of WITec are read.
  - Tests: `tests/test_twinning.py`, `tests/test_twinning_stage.py`.
- **Participants status table** (`participants_status.py`, `status_utils.py`): what is needed
  for calibration and for twinning, skip flags, and reuse of intensity standards.
  Tests: `tests/test_participants_status.py`.
- **Skill `include-participant`** (`.claude/skills/include-participant/`) with a
  `check_participant.py` helper, for adding a participant folder to the pipeline.
- **Shared figure style** (`src/plot_style.py`, applied from `utils.py`):
  - one set of rcParams: fonts, sizes, thin lines, visible light-gray grid, 150 dpi for the
    reports and 300 dpi for saved files;
  - fixed-order, colorblind-safe palette and named colors for reference, measured and
    calibrated data;
  - `panel_figsize()` instead of hardcoded `figsize` values;
  - `legend_below()`, `combined_legend()` and `xaxis_label()` helpers.
- Relative paths in reports: `relative_path()` and `paths_relative_to_root()` in `utils.py`;
  the log output shown in the reports is made relative by `RelativePathFilter`
  (`init_logging(..., roots=[config_root])`). The log files keep the full paths.
- Documentation: CWA 18134 summary, x- and y-calibration notes, README sections for the
  new stages; `AGENTS.md` tells agents how to run the pipeline.

### Changed

- **Relative intensity calibration**: the factor is applied to the measured intensities, as in CWA 18133
  section 7. The baseline is removed after it, not before it.
- **Loading**
  - Counts-per-second intensities and 660 nm lasers are supported.
  - `preprocess.trim_axes` is applied when spectra are loaded; a trim range per sample is allowed.
  - Files listed in the configuration are ignored; empty template rows are ignored.
  - ENLIGHTEN files are read by their column names.
  - Repeated spectra of all samples are merged, and the file names are checked against the template.
- **Calibration**
  - Smaller default peak window for neon; configurable noise threshold for neon and silicon;
    option `neon_exclude` to leave out neon reference lines.
  - Preferred intensity standard (`intensity_standard` in the configuration).
  - Optional fit of the logarithm of the intensity standard (`intensity_fit` in the configuration).
  - Silicon is cut to the same range (`si_window`, default ±50 cm⁻¹, was ±100) and its peak is found
    with the same options in the laser zeroing and in `calibration_verify`.
  - The calibration models saved by the pipeline are loaded with pickle allowed.
- **Figures** (all stages): thin continuous lines for spectra with no markers or error-bar
  glyphs (`Spectrum.plot()` always called `errorbar`; error-free spectra are now drawn with
  `ax.plot`); legends below the plots instead of on top of the data; one grid per plot
  (no grid on twin axes; ramanchada2's `ax.grid(which="both")` calls give the house grid);
  axis labels with quantity and unit, for example "Raman shift / cm⁻¹"; Arial with a DejaVu
  Sans fallback so that `cm⁻¹` renders; constrained layout; x-calibration curve drawn as one
  line with the non-monotonic part overlaid. The `spectraframe_load` figures stay full width.
- **Neon calibration figure** (`plot_x_calibration` of ramanchada2), instead of the two separate plots of
  the calibration curve: all measured and reference peaks with lines between the matched ones,
  the correction (reference − measured) and the residuals (reference − calibrated). The
  extrapolated part of the curve is dashed (`DASHED_EXTRAPOLATION = False` switches it off).
  The same figure, with the silicon peak, is in the `calibration_verify` reports.
  Tests: `tests/test_calibration_plots.py`.
- **Relative intensity calibration figure** (`plot_y_calibration` of ramanchada2) in the `spectracaly` and
  `calibration_verify` (`xy`) reports, instead of the three panels
  with twin axes: the certified curve, the measured standard and the curve fitted to it with the
  deviation (measured − fit), the correction factor, and polystyrene (paracetamol if there is none)
  before and after the correction, normalized to the same band, with the C–H bands enlarged next to it.
  `figure_sample` in the configuration selects another sample and the enlarged range.
- **Comparison of the lasers** in the `calibration_verify` report for `xy`: polystyrene, paracetamol and
  calcite measured at 532 and 785 nm, before and after the intensity correction, with tables of band areas.
- `calibration_verify` matches the sample peaks only for `xy`; for `x` it repeated them for more than an
  hour. `matched_peaks_samples.csv` of `x` has only the header, no other task reads it.
- `calibration_verify` finds the reference bands of polystyrene and calcite by `pst_tag` and `calcite_tag` of
  `env.yaml`; with other tags than `PST` and `CAL` these samples were left out of the peak matching.
- The bands of polystyrene and calcite in `status_utils` come from ramanchada2. The calcite band at
  711.95 cm⁻¹ (CWA 18133 Table 7) was 711.8 there.
- The load, calibration, resolution comparison, participants status and TiPS tasks use the sample tags of
  `env.yaml` instead of typed ones (`Neon`, `S0B`, ...). `pipeline.yaml` needs `tips_tag` and `ti_tag` in
  `env.yaml`. `silicon_tags` in `config_pipeline.json` adds tags of silicon samples.
- Neon in the figure of all calibrated samples (`spectracal`) is read in the units of the participant; the
  key `ne` was looked up instead of `neon`, so spectra in nm were taken as cm⁻¹.
- **Calibration analysis figure**: size follows the number of labs, and the pairwise scatter has
  no legend for more than 6 labs (only the worst points are labeled).
- The similarity heatmaps keep the `YlGnBu` colormap.

### Removed

- `plot_spectra_heatmaps1()` in `utils.py`, an unused near-copy of `plot_spectra_heatmaps()`.

### Notes

- The processed output folder name is unchanged: `processed_{fit_ne_peaks}_{match_mode}_{interpolator}`.
- The new figure style shows in a report only after its stage reruns; existing HTML files keep
  the old look. For one participant, for example:
  `cd src && uv run ploomber task spectraframe_P6_0101 --force`.
- The changelog is summarized from the commit messages of the branch; the figure items are
  checked on synthetic data only, not on a full pipeline run.
