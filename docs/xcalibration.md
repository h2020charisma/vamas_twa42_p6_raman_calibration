# X-calibration — definitions and calculation

CWA 18133:2024 §6.2, steps 1–2 (of five; steps 3–5 are the resolution curves
and the final calcite/PST adjustment, covered separately). X-calibration
turns the raw, uncalibrated x-axis (pixel, nm, or an approximate cm⁻¹ grid)
into a **wavelength-accurate, laser-zeroed Raman-shift axis**, using neon
emission lines and the silicon 520.45 cm⁻¹ band.

## Where the code lives

- [`ramanchada2/protocols/calibration/xcalibration.py`](https://github.com/h2020charisma/ramanchada2/blob/main/src/ramanchada2/protocols/calibration/xcalibration.py)
  — `XCalibrationComponent` (neon → wavelength axis) and
  `LazerZeroingComponent` (silicon → laser-zeroed Raman shift), plus the
  shared `match_peaks` / `fit_peaks` helpers.
- [`ramanchada2/protocols/calibration/calibration_model.py`](https://github.com/h2020charisma/ramanchada2/blob/main/src/ramanchada2/protocols/calibration/calibration_model.py)
  — `CalibrationModel.derive_model_x(...)` (or the older
  `calibration_model_factory`) chains the two components into one model;
  `apply_calibration_x(spe)` applies both in sequence to any spectrum.
- [`ramanchada2/protocols/calibration/interpolators.py`](https://github.com/h2020charisma/ramanchada2/blob/main/src/ramanchada2/protocols/calibration/interpolators.py)
  — the interpolator/extrapolator families the neon curve can be built from
  (`poly`, `pchip`, `polyinverse`, `pchipinverse`, `rbfinverse`, ...).
  `CustomPChipInterpolator.__call__` documents the unit-slope
  constant-correction extrapolation used beyond the neon-line span.
- [`ramanchada2/protocols/calibration/serialization.py`](https://github.com/h2020charisma/ramanchada2/blob/main/src/ramanchada2/protocols/calibration/serialization.py)
  — `export_cwa_x(calmodel, ...)` writes the CWA §8 portable calibration
  file: `uncalibrated_cm1,calibrated_cm1` curve CSV + JSON metadata.

This repo only selects spectra and drives the shared implementation — it
does not reimplement the matching/fitting math:

- [`src/spectraframe_calibrate.py`](../src/spectraframe_calibrate.py) —
  per-key, per-(laser, optical path) task: builds the neon calibration
  curve, applies it to silicon, derives the laser-zeroing model, saves
  `calmodel_<laser>_<path>.pkl` / `.json` (+ CWA CSV/JSON via
  `export_cwa_x`), and plots diagnostics (matched-peak overlays, calibration
  curve monotonicity, Si peak fit).
- `ramanchada2.protocols.calibration.figures.plot_x_calibration` — the diagnostic
  figure of the neon curve (options in [`src/calibration_plots.py`](../src/calibration_plots.py)): matched, rejected and unmatched peaks, the
  correction (reference − measured) and the residuals (reference − calibrated).
- [`src/matched_peaks_analysis.py`](../src/matched_peaks_analysis.py) —
  peak-matching quality / systematic-vs-random error analysis consumed at
  the end of `spectraframe_calibrate.py`.

## Step 1 — wavelength x-axis from neon (`XCalibrationComponent`)

**CWA §6.2 step 1.** Neon emission lines have precisely known NIST
wavelengths, which do not depend on the laser; `rc2const.NEON_WL[laser_wl]` has the
lines of the CWA 18133 list in the range measured with this laser. Matching the
instrument's neon peaks to those NIST positions gives the mapping
"uncalibrated x → true wavelength (nm)".

1. **Find & fit neon peaks** (`fit_peaks`): peak-find on the raw neon
   spectrum (`find_peak_multipeak`, prominence set from
   `spe.y_noise_MAD() * prominence_coeff`), then Gaussian-fit each candidate
   group (`fit_peak_multimodel`). The peaks are
   fitted in all normal runs (`fit_ne_peaks: True` in `env.yaml`).
   `fit_ne_peaks: False` is only for quick tests: it skips the fit and uses the
   measured maxima, so the positions are limited by the distance between the
   data points. It also switches off the fit of the sample peaks in
   `calibration_verify_xy`, which takes hours.
2. **Match to NIST lines** (`match_peaks`, `xcalibration.py`): pairs each
   found peak with a reference neon line. Several `match_method` strategies
   are available (`qargmin2d` closest-pair default, `argmin2d`, `cluster`,
   `assignment` = Hungarian algorithm, `monotonic` = order-preserving DP);
   VAMAS configures this per key (`match_mode` parameter). All non-trivial
   methods finish with `qmatch.robust_poly_residual_filter` — a 3σ
   MAD-based outlier rejection against a low-order polynomial fit of
   matched pairs, so a mismatched peak does not distort the curve.
3. **Fit the calibration curve**: an interpolator (`interpolator_method`,
   see [Which curve](#which-curve-polyinverse-or-pchipinverse)) through the matched `(uncalibrated_x, nist_nm)`
   pairs — this *is* the x-calibration model, mapping any future
   uncalibrated x-value to a calibrated wavelength. With extrapolation
   enabled (`extrapolate=True`), points outside the neon-line span are
   extended by continuing the edge correction at constant (unit) slope,
   not by letting the interpolant run away (`CustomPChipInterpolator`
   and `CustomPolyInterpolator`) — important because neon lines don't reach as far as, e.g.,
   the CH-stretch region (~2900 cm⁻¹) or sometimes the Si peak itself.

## Step 2 — laser-zeroed Raman shift from silicon (`LazerZeroingComponent`)

**CWA §6.2 step 2.** The neon step gives an accurate wavelength axis, but
wavelength alone doesn't fix the Raman-shift **origin** — that depends on
the exact laser wavelength, which drifts from its nominal value
(532/785/...). The silicon 520.45 cm⁻¹ band is a certified reference
(Itoh CRM, CWA Table 6) used purely to anchor this zero point.

1. Apply the neon wavelength model to the raw silicon spectrum
   (`model_neon.process(spe_sil, ...)`) → silicon on a wavelength axis.
2. Fit the Si band (default profile `Pearson4`, `fit_peak_multimodel`) and
   take the highest-amplitude peak's position, `zero_peak_nm`.
3. Convert wavelength → Raman shift relative to that measured Si peak position,
   which is set to the certified 520.45 cm⁻¹. The laser wavelength itself is not needed:

   ```python
   def zero_nm_to_shift_cm_1(self, wl, zero_pos_nm, zero_ref_cm_1=520.45):
       return 1e7 * (1 / zero_pos_nm - 1 / wl) + zero_ref_cm_1
   ```

   i.e. `shift = 1e7·(1/λ_Si_peak − 1/λ_measured) + 520.45`. Applying this
   with `wl = old_spe.x` (the neon-calibrated wavelength axis) to *any*
   spectrum converts it from wavelength to a laser-zeroed Raman-shift axis
   in one step (`LazerZeroingComponent.process`). See
   [ELODIZ's calibration write-up](https://www.elodiz.com/calibration-and-validation-of-raman-instruments/),
   cited directly in the source, for the rationale.
4. The model doesn't *shift* the spectrum by a fitted offset; it re-derives
   Raman shift directly from the measured Si peak position each time,
   which is why only `zero_peak_nm` (a single float) needs to be persisted.

## Combined model (`CalibrationModel`)

`CalibrationModel.derive_model_x(spe_neon, ..., spe_sil, ...)` runs both
steps back-to-back and stores them as an ordered list of components
(`self.components`). `apply_calibration_x(spe)` then threads any spectrum
through each enabled component in turn (`model.process(...)`), converting
uncalibrated x → wavelength (nm) → laser-zeroed Raman shift (cm⁻¹). This is
the axis that [`docs/resolution_curves.md`](resolution_curves.md) and the
the evaluation with calcite and polystyrene are then built on. For CWA §6.2 step 5 their
peak positions are compared with the reference values; the axis is not changed with the
result, so both samples stay independent of the calibration.

`nonmonotonic` (`"error"` / `"nan"` / `"drop"`) controls what happens if the
fitted interpolator ever produces a non-increasing x-value (can happen near
the extrapolated edges of a poorly-conditioned curve) — VAMAS uses `"drop"`.

## Which curve: `polyinverse` or `pchipinverse`

- `polyinverse` is a polynomial of degree 2 to 4 through a dense, monotone curve of the matched
  lines. It averages over the lines, but can not follow an uneven axis.
- `pchipinverse` is a monotone interpolation that passes through every matched line. It follows an
  uneven axis, and also the error of every single line.

The results of P6 use `polyinverse`. In the runs of 31 December 2026 (both with `fit_ne_peaks: True`)
`pchipinverse` had the lower mean peak error for 15 of 23 optical paths, mostly by little, but was much
worse for a few: over all sample peaks the mean error is 0.72 cm⁻¹ with `polyinverse` and 0.95 cm⁻¹ with
`pchipinverse` (1.49 cm⁻¹ before the calibration; pairs above 20 cm⁻¹ left out). The matched line nearest
to silicon matters most, because an error there shifts the whole axis.

## Neon lines that are not resolved: `neon_exclude`

A reference line that the instrument does not separate from a neighbour is matched to a peak in the wrong
position. Such lines are left out for a participant with `neon_exclude` (nm) in the pipeline configuration,
see [`README_config.md`](../README_config.md). The reference list of CWA 18133 itself is not changed.

**811.85 nm at 785 nm excitation.** The neon spectra contain argon, which has a line at 811.53 nm
([NIST](https://physics.nist.gov/PhysRefData/Handbook/Tables/argontable2_a.htm)). Two of ten optical paths
show both lines; the others measure one peak with its maximum 0.2 to
0.4 nm below the neon line, which is 3 to 6 cm⁻¹. Silicon is next to it, at about 818.5 nm, in the gap between the neon lines at
813.64 and 830.03 nm. With `pchipinverse` this peak shifts silicon and the whole axis: two optical paths are
then worse than without calibration. `polyinverse` is hardly affected.

How to recognise argon: a peak at 810.37 nm, where the CWA list has no line (found for all ten optical paths
with 785 nm), or at 801.48, 842.46 and 912.30 nm.

## Known limitation: spectra joined from several windows

Some instruments record an extended range as several grating positions
("windows") and join them into one spectrum. If the windows do not line up,
the deviation of the Neon lines from their reference positions jumps at each
join. The calibration fits **one curve through all Neon lines** of an optical
path, so `poly` and `polyinverse` cannot follow a jump: peaks on both
sides of the join are shifted by part of it, and samples that were already
close to the reference can become worse. `pchip` and `pchipinverse` pass
through the lines and follow a jump, but also follow the error of each single
line.

How to recognise it: the number of windows may be given in the file header
(`WINDOWS` in LabSpec `.spc` files), the point spacing changes at the join, and
the Neon deviations before calibration (`matched_peaks`) form separate levels.

The windows are deliberately **not calibrated separately**: this is not part of
CWA 18133, and some windows have too few or no Neon lines. The affected
participants are marked in the `notes` of the pipeline configuration.

## Persistence

- `calmodel.save(path)` — `.json` → the portable CWA §8 representation
  (`to_dict()`: laser wavelength, components incl. matched-peak anchors,
  interpolator model); anything else → legacy pickle.
- `export_cwa_x(calmodel, base_path, spectral_range)` — writes the
  human-readable CWA calibration file pair: `<base>.csv`
  (`uncalibrated_cm1,calibrated_cm1`, sampled at `spectral_range` bounds)
  and `<base>.json` (metadata + full model).

## Related docs

- [`docs/cwa18133_summary.md`](cwa18133_summary.md) §6.2 — where
  x-calibration (steps 1–2) sits relative to the resolution curves
  (steps 3–4) and the final calcite/PST adjustment (step 5).
- [`docs/resolution_curves.md`](resolution_curves.md) — the CWA §3–4 curves
  built on top of this calibrated axis.
