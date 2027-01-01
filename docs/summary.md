# VAMAS TWA42 P6 x-calibration pipeline vs CWA 18133:2024 — implementation summary

*Status: 2027-01-01, branch `feature/cwa18134-twinning-pipeline`. Dataset: VAMAS P6 round robin, 18 participant keys,
23 calibrated optical paths at 532, 660 and 785 nm, Ne + Si + calcite (CAL) + polystyrene (PST) + APAP; assessment against
the reference peak positions.*

> **Standards references:** condensed summaries of the two CWA standards live
> alongside this file — [`cwa18133_summary.md`](cwa18133_summary.md) (x/y-axis
> calibration & verification, what this pipeline implements) and
> [`cwa18134_summary.md`](cwa18134_summary.md) (intensity *twinning*; the TiPS
> = epoxy+TiO₂ test sample; implemented in ramanchada2 and in
> `pipeline.twinning.yaml`, run after `pipeline.yaml`, whose calibration it reads). Note APAP is a held-out material here, not a CWA
> 18133 sample; TiPS belongs to CWA 18134.

## 1. What the implementation covers, mapped to the CWA

| CWA 18133:2024 clause | Implementation | Status |
|---|---|---|
| §6.1 Prerequisites A–E (Ne, Si, calcite, PS spectra, laser wavelength integer) | `spectraframe_load` → `spectraframe_calibrate`; NIST Ne lines and Si 520.45 cm⁻¹ from `ramanchada2.misc.constants` | ✅ |
| §6.2.1 Section 1 — Ne → wavelength x-axis, matched to NIST assignments | `CalibrationModel.derive_model_curve`: peak find/fit (Gaussian/Pearson IV per §6.1c), peak↔NIST matching (`qargmin2d` + robust filter), interpolator through matched anchors | ✅ (with additions the CWA does not specify — see §3) |
| §6.2.2 Section 2 — Si → laser zero → Raman-shift x-axis | `derive_model_zero`, Pearson IV fit of Si, laser wavelength solved from the Ne-calibrated Si position | ✅ |
| §6.2.3–6.2.4 Sections 3–4 — spectral distribution, pixel/spectral resolution, SpeD:SRes curves | `spectrares_[[key]]` (`spectraframe_resolution.py`): Ne FWHM vs position (Gaussian, NIST-line-matched), calcite ~1085.91 cm⁻¹ FWHM → ASTM E2529 spectral resolution, laser-effect-scaled resolution curve, SpeD:SRes ratio; `resolution_compare` aggregates per-laser-wavelength across instruments and derives a harmonization-target resolution envelope | ✅ |
| §6.2.5 Section 5 — **final adjustment** of the laser-zeroed axis using calcite + PS peak positions | The laser-zeroed axis is applied to CAL and PST and their peak positions are compared with the reference values (`calibration_verify`); the axis is **not adjusted** with the result, so both samples stay independent of the calibration | ⚠️ verification yes, adjustment no, see §4.1 |
| §7 y-axis relative intensity correction (SRM glass / LED) | `spectraframe_ycalibrate` (NIST SRM2242a / ELODIZ LED tags), applied after x-calibration as required; optional fit of the logarithm (`intensity_fit`), comparison of standards | ✅ |
| §8 Calibration files (portable point list + spline, Si position, calibrated laser wl) | Each calibration is written in open formats: **JSON** and **CSV** with the content of §8 (`*_cwa.json`, `*_cwa.csv`, x and y), the complete x-model as JSON (`calmodel_*.json`), and **NeXus** with the x- and y-calibration and the neon and silicon spectra (`spectranexus_[[key]]`, see [`nexus_export_plan.md`](nexus_export_plan.md)). The pickle files (`*.pkl`) only pass the models between the tasks of the pipeline | ✅ |
| §5.3 Data quality (SNR>8, spike removal, no pedestal, background subtraction) | Pedestal removal (`y − min`), SNIP baseline, HDR merge; spikes removed from the background only; `participants_status` reports the signal-to-noise ratio, **no automated SNR gate** | ⚠️ partial |
| §6.1d Polyharmonic spline for interpolation/extrapolation | `rbfinverse` implements the CWA recipe (thin-plate spline evaluated forward on a dense grid + monotone PCHIP inverse); `poly`, `pchip(inverse)`, `(pchip)polyinverse` provided as alternatives and compared empirically | ✅ + extensions |

## 2. Results

Runs of 31 December 2026, `qargmin2d`, `fit_ne_peaks: True`. Absolute deviation of the peak positions from the reference
positions in cm⁻¹, over all peaks and optical paths, as median (min – max):

| | original | x-calibrated, `polyinverse` | x-calibrated, `pchipinverse` |
|---|---|---|---|
| CAL | 0.88 (0.00 – 8.10) | 0.38 (0.01 – 3.09) | 0.40 (0.01 – 7.81) |
| PST | 1.07 (0.00 – 8.01) | 0.69 (0.02 – 3.85) | 0.73 (0.00 – 6.86) |
| All materials | 1.02 (0.00 – 8.10) | 0.41 (0.00 – 3.85) | 0.49 (0.00 – 7.81) |
| All materials, mean | 1.49 | 0.72 | 0.95 |

Pairs more than 20 cm⁻¹ apart are wrong assignments and are left out: two of 304 before and one of 290 after the calibration, all
of CAL.
PST/CAL are not used for the calibration; "all materials" includes the silicon that sets the zero.
See [`xcalibration.md`](xcalibration.md) for the choice of the curve and the neon line at 811.85 nm, and
[`twinning_summary.md`](twinning_summary.md) for the twinning.

### How errors of the neon lines are limited

An error of the calibration curve at the silicon wavelength (547.15 nm with 532 nm excitation) is converted by the laser
zeroing (§6.2.2) into an error of the whole Raman shift axis. The pipeline therefore checks the matched lines and limits the curve:

| Cause of the error | What the pipeline does |
|---|---|
| Spurious or unresolved peaks matched to the nearest neon line | `robust_poly_residual_filter` leaves out pairs that do not follow the smooth trend of the others; if the pairs form two groups, the larger one is kept |
| Polynomial that follows the scatter of the peak positions | A higher degree is accepted only if it reduces the largest residual by more than 20 % |
| No neon lines at the end of the range, e.g. at the C–H bands | The correction of the last line is continued |
| No neon lines around silicon | Not corrected, a limitation of the data |
| Sample peaks matched to a wrong reference position | `calibration_verify` reports the median and the mean without pairs above 20 cm⁻¹, and lists the optical paths that are worse by more than 1 cm⁻¹ |

## 3. What we had to fight with (beyond the CWA's text)

- **Peak↔NIST matching is the hard problem and the CWA is silent on it.** §6.2.1 says
  "match the neon peaks to their NIST assignments" as if it were trivial. In practice, when the
  uncalibrated axis error approaches the local Ne line spacing, every matcher mis-assigns some
  peaks; spurious peaks (non-Ne emission, unresolved blends) grab the nearest NIST line.
  Most of the engineering effort of this pipeline (six match methods, RANSAC outlier filter,
  consensus band, bimodality handling) exists to solve a step the protocol devotes one sentence to.
- **Reference-line sparsity near the laser.** At 532 nm only a handful of usable Ne lines exist
  below the Si wavelength; one instrument measured none between 540–575 nm.
  The protocol assumes anchor coverage it does not require.
- **Blended Ne lines on low-resolution instruments** displace the peak centres
  — an accuracy floor no interpolator can beat, visible only
  in the scatter of the residuals.
- **Argon in the neon spectra.** At 785 nm excitation the listed line at 811.85 nm is not resolved from argon at
  811.53 nm by most instruments; the displaced peak is next to silicon. See [`xcalibration.md`](xcalibration.md).
- **The Si-zeroing lever arm.** Laser zeroing pins a single point; *any* model error at that one
  wavelength tilts the entire cm⁻¹ axis. This amplification is inherent to the §6.2.2 design and
  is why small errors of the matched lines matter.
- **Axes that are already accurate.** Where the mean peak error is about 0.5 cm⁻¹ before the calibration, neon and silicon do
  not improve it. The CWA's §6.2.5 final adjustment addresses such remaining differences (see §4.1).

## 4. Suggestions for the protocol (CWA revision input)

1. **Make Section 5 (calcite+PS final adjustment) normative and bounded.** Our deliberate
   deviation — using PST/CAL only for verification — shows that Ne+Si alone leaves mean peak errors
   above 1 cm⁻¹ for some instruments. Conversely an *unbounded* final
   adjustment would hide real Ne/Si failures. Recommend: apply the §6.2.5 adjustment, but require
   reporting the adjustment magnitude, and flag instruments where it exceeds a tolerance.
2. **Specify the matching step.** Require a robust (outlier-tolerant) assignment procedure, a
   documented rejection criterion, and a minimum surviving-anchor count; require reporting of
   anchor residual statistics (scatter, span, largest gap) as calibration quality indicators.
3. **Require anchor coverage around the Si wavelength**, or define the fallback when Si falls in
   an anchor gap / outside the span (our answer: never extrapolate a spline tail; extend the edge
   *correction* at unit slope, and warn).
4. **Define extrapolation behaviour explicitly.** §6.1d permits the spline to "extrapolate the
   rest of the x-axis"; polyharmonic/polynomial tails are not constrained by any line in the
   2800–3100 cm⁻¹ region. The protocol should mandate constant-correction (or clearly bounded)
   extrapolation and require flagging spectral regions outside anchor support.
5. **Require monotonicity of the calibration map.** A raw forward spline can fold the axis; the
   protocol should state the map must be strictly monotonic (our `rbfinverse` guarantees it via a
   monotone PCHIP through dense forward-evaluated points).
6. **Add acceptance metrics for verification.** The CWA prescribes verification samples but no
   statistic or threshold. Recommend: median and artifact-excluded mean |Δν̃| per stage, a
   per-optical-path regression table, and a pass criterion (e.g. calibrated median ≤ 1 cm⁻¹ and
   no path worsened by more than 1 cm⁻¹).
7. **Resolution-aware Ne line lists.** Provide curated NIST subsets per spectral-resolution class
   so unresolved doublets are excluded before matching instead of poisoning the anchor set. Use the line at
   811.85 nm only if it is resolved from argon at 811.53 nm, and ask for a check of the lamp for argon
   (810.37, 912.30 nm).
8. **Mandate a portable, language-neutral calibration file format in §8.** As written, §8 lists
   the required *content* (point list, Si position, calibrated laser wavelength) but not a
   format, which invites implementations to reach for a language-specific serialisation (e.g.
   Python pickle) that other tools and future code versions cannot reliably read back. This
   pipeline writes the same content as JSON, CSV and NeXus, from which the calibration can be
   applied without this software. Recommend the CWA require an open, self-describing format (JSON/CSV or
   NeXus/HDF5) for interchange, even if implementations keep a faster native cache internally.

## 5. Residual known limitations

Run of 31 December 2026, `polyinverse`; the values of each optical path are in the results site.

- **Axis already accurate:** where the mean peak error is about 0.5 cm⁻¹ before the calibration, the calibration does not improve it.
- **Joined detector windows:** a single curve can not correct them, see [`xcalibration.md`](xcalibration.md).
- **Few or no neon lines around silicon:** the silicon position is then interpolated over a wide gap or extrapolated, and the
  error remains on the whole axis.
- **No usable neon spectrum:** the optical path is not calibrated.
- **C–H bands (~2900 cm⁻¹)** are beyond the neon lines for several instruments; the correction of the last line is
  continued there.
- The axis is not adjusted with the PST/CAL positions (§6.2.5), see §4.1.

## 6. Changes of the CWA implementation since July 2026

Steps that the CWA leaves open or that were corrected, with the present defaults. The settings are in `config_pipeline.json`, for
each participant, see [`README_config.md`](../README_config.md).

| CWA 18133 | Before | Now | Why | Setting |
| --- | --- | --- | --- | --- |
| §6.2.1 finding neon peaks: window | `wlen` 200 points | `wlen` 50 points | Lines in one window are fitted together and all are lost if the fit fails; with 200 points strong neon lines were missing for several participants and the fits were slow | `find_kw` |
| §6.2.1–6.2.2 finding neon and silicon peaks: threshold | 3 × noise, fixed | 3 × noise, can be changed | Noise peaks were matched to neon lines and bent the curve, and silicon with noise was fitted as two peaks, which displaced the zero | `prominence_coeff` |
| §6.2.1 neon reference lines | all lines of the list | single lines can be left out, e.g. 811.85 nm next to argon | A line that is not resolved from its neighbour is matched to a displaced peak and bends the curve, most of all next to silicon | `neon_exclude` |
| §6.2.1 neon reference lines, 660 nm laser | none | lines of CWA Table 5 in this range; the CWA is not validated for 660 nm | One participant measured with 660 nm, and the calibration stopped without reference lines |  |
| §6.2.1 outliers of the matched lines | distance from a straight line | distance from a smooth curve, with a second, narrower limit | The relation of measured and reference wavelengths is slightly curved: a straight line rejected correct lines near the laser, and one wide limit accepted wrong pairs |  |
| §6.1 curve through the matched lines | `poly`, `pchip` and their inverse variants; the spline of the CWA could fold the axis | `polyinverse` is used for the results; `rbfinverse` is the spline of the CWA, kept monotonic; a higher polynomial degree only if it clearly reduces the largest residual | A curve through every line also follows the errors of single lines; a high polynomial degree followed the scatter of the peak positions; the forward spline is not always monotonic | `interpolator` in `env.yaml` |
| §6.1 beyond the last neon line | curve extrapolated | the correction of the last line is continued | No neon line constrains the curve there: it ran away by many nanometres, which affects the C–H bands |  |
| §6.2.2 silicon: range | 520.45 ± 100 cm⁻¹ | 520.45 ± 50 cm⁻¹, can be changed | A wide range has more background, which can pull the fitted peak; coarsely sampled spectra may need a wider one | `si_window` |
| §6.2.2 silicon: window for finding the peak | `wlen` 200 points | `wlen` 50 points, the same in the verification | Calibration and verification have to find the same silicon peak; one window for all samples of the calibration | `find_kw` |
| §6.2.2 silicon: profile | Pearson IV | Pearson IV, can be changed | If the silicon band has only a few points, the Pearson IV fit does not converge; a Gaussian does | `si_profile` |
| §6.2.4 spectral resolution from calcite | two constants of the ASTM E2529 formula exchanged | (FWHM − 0.684) / 1.0209 | Error in the code: the resolution values were too high |  |
| §6.2.5 verification with PST/CAL: peak position | parameter `center` of the fit | maximum of the fitted peak, which is different for asymmetric profiles | For an asymmetric profile `center` is only a parameter of the formula and is away from the maximum; the laser zeroing already used the maximum |  |
| §6.2.5 verification with PST/CAL: valid pairs | nearest peak at any distance | nearest peak within 10 cm⁻¹, others are marked | If a band was not found, its reference was paired with another peak tens of cm⁻¹ away, which looks like a calibration error | `max_match_distance` |
| §7 intensity standard | smoothed and interpolated | fitted with the equation of the certificate, or a polynomial fitted to its logarithm | Smoothing changed the intensities. The logarithm is for standards with a very weak signal at the end of the range, where the fitted curve came close to zero and the correction grew without limit | `intensity_fit` |
| §7 order of the steps | baseline removed before the correction | correction applied to the measured intensities, baseline removed after it | §7 corrects the measured intensity of each pixel; removing the baseline first changes what is corrected |  |
| §7 several standards | the first one by name | the preferred one can be set, otherwise the first by name; all are compared in the report | Some participants measured two or more standards for one optical path, and the corrections differ | `intensity_standard` |
| §5.3 repeated spectra | merged for neon only | merged for all samples: mean for equal exposure times, HDR for different ones | Participants repeated spectra of all samples, but only one of the repeated spectra was used | `merge_repeats` |
| §5.3 range of the spectra | documented, but not applied | applied when the spectra are loaded, before merging | Some spectra have large spikes or a distorted axis at the ends of the range | `preprocess.trim_axes` |

For PST/CAL the peak finding uses the defaults of ramanchada2 (`wlen` 200, `width` 2) if `find_kw` has no entry for them.

CWA 18134 (twinning) was added in this period, see [`twinning_summary.md`](twinning_summary.md).
