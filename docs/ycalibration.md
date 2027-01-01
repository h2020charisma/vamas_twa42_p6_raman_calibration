# Y-calibration — definitions and calculation

CWA 18133:2024 §7 — relative intensity (y-axis) correction. Unlike
x-calibration (wavelength/Raman-shift accuracy), y-calibration corrects the
spectrum's **intensity response**: every instrument has a wavelength- and
optical-path-dependent sensitivity curve, and y-calibration removes it by
comparing a measured spectrum of a certified broadband emitter against its
known true spectral response.

## Where the code lives

- [`ramanchada2/protocols/calibration/ycalibration.py`](https://github.com/h2020charisma/ramanchada2/blob/main/src/ramanchada2/protocols/calibration/ycalibration.py)
  — `YCalibrationCertificate` (a certified reference response function),
  `CertificatesDict` (loads all certificates from `config_certs.json`), and
  `YCalibrationComponent` (fits + applies the correction).
- [`ramanchada2/protocols/calibration/serialization.py`](https://github.com/h2020charisma/ramanchada2/blob/main/src/ramanchada2/protocols/calibration/serialization.py)
  — `export_cwa_y(ycal_component, ...)` writes the CWA §8 portable
  intensity-factor curve (CSV + JSON).

As with x-calibration and the resolution curves, this repo only selects
spectra and drives the shared implementation:

- [`src/spectraframe_ycalibrate.py`](../src/spectraframe_ycalibrate.py) —
  per-key, per-(laser, optical path), per-certificate task: builds
  `YCalibrationComponent` from the measured SRM/reference spectrum, saves
  `ycalmodel_<laser>_<path>_<cert>.pkl` (+ CWA CSV/JSON via `export_cwa_y`),
  and demonstrates applying the correction to PST/APAP spectra.

## Reference materials (CWA §7, ASTM E2911)

y-calibration uses a **certified broadband intensity reference**, not the
neon/silicon/calcite/PST panel used for x-calibration. Typical references: a NIST SRM
fluorescent glass (e.g. `NIST785_SRM2241`, `NIST532_SRM2242a`), a traceable
LED (ELODIZ), or a white-light source, each per ASTM E2911. Certificates are
looked up per laser wavelength via `CertificatesDict`, from
[`ramanchada2/protocols/calibration/config_certs.json`](https://github.com/h2020charisma/ramanchada2/blob/main/src/ramanchada2/protocols/calibration/config_certs.json).

### `YCalibrationCertificate`

Each certificate stores the reference's **true relative intensity response**
as an analytic function of Raman shift, defined by a formula string plus
named parameter values, e.g.:

```python
YCalibrationCertificate(
    id="NIST785_SRM2241",
    wavelength=785,
    params="A0 = 9.71937e-02, A1 = 2.28325e-04, ...",
    equation="A0 + A1 * x + A2 * x**2 + ...",
    raman_shift=(200, 3500),   # certified validity range
)
```

`cert.Y(x)` evaluates this equation at any Raman shift `x` — the ground
truth the measured reference spectrum is compared against. `raman_shift` is
the certificate's validity window; outside it there is no certified
response.

## Calculation (`YCalibrationComponent`)

Given the certificate and a measured spectrum of that same reference
material (already x-calibrated — see [`docs/xcalibration.md`](xcalibration.md)):

1. **Trim** the measured reference spectrum to the certificate's
   `raman_shift` range (`_trimmed_reference`) — no correction is defined
   outside it.
2. **Denoise the measured reference** (`_build_model` /
   `_fit_reference`): rather than interpolating the raw (noisy) measured
   points directly, `YCalibrationComponent` fits the measured spectrum with
   the **certificate's own functional form** — a polynomial of the
   certificate's order (linear least squares, `np.polyfit`) if the
   certificate is polynomial, or a nonlinear fit of the certificate's exact
   equation (`scipy.optimize.curve_fit`, seeded by the certificate's own
   parameter values) otherwise. This is an analytic denoise: it assumes the
   *measured* reference should have the same functional shape as the
   *certified* one, just with different (instrument-specific) coefficients.
   `fit_order` can force a specific polynomial order; `normalize=True`
   (default) scales the measured y to unit max before fitting for numerical
   stability. If the fit fails or produces non-finite values, it falls back
   to `CustomPChipInterpolator` — a raw interpolation of the measured
   points; the report and `intensity_standards.csv` then say `interpolation`.
   The measured standard is not smoothed before the fit.
   With `model_method="log"` (`intensity_fit` in the configuration, see
   [`README_config.md`](../README_config.md)) a polynomial is fitted to the
   *logarithm* of the measured reference instead, weighted with the square
   root of the intensity and without points below 0.5 % of the maximum. The
   curve is always positive, so the factor has no pole where the signal is
   weak; the noise there is still amplified, and additional light in the measured
   standard still distorts the curve. In P6 it is set for one participant at 785 nm, whose
   LED spectrum has an extra band at 1300–1900 cm⁻¹ and the curve fitted with the equation of
   the certificate came close to zero near 2800 cm⁻¹.
3. **Compute the per-wavelength intensity factor** (`safe_factor`): the
   ratio of the certificate's true response to the (denoised) measured
   response,

   ```python
   factor(x) = certificate.Y(x) / measured_reference_model(x)
   ```

   masked (`safe_mask`) to exclude points where the measured reference is
   at or below its noise floor (`y_noise_MAD()`) or outside the certificate's
   `raman_shift` range — outside that range the underlying PCHIP model
   would otherwise fall back to a unit-slope extrapolation meant for
   x-calibration curves, not a real intensity factor, so those points are
   excluded rather than trusted.
4. **Apply** (`process`): any spectrum to correct is multiplied by this
   factor, resampled onto its own x-axis:

   ```python
   spe_ycalibrated.y = spe_to_correct.y * factor(spe_to_correct.x)
   ```

   The factor is applied to the measured intensities, as in CWA 18133 §7: only the background
   measured with the laser off and the pedestal are subtracted before it (§5.3). The baseline is
   removed after the correction (`utils.calibrate_sample`), for the comparison and the peaks; the
   twinning removes it after its normalization (CWA 18134 §6.3).

## Combined with x-calibration

y-calibration is x-axis-position-dependent (the intensity factor is a
function of Raman shift), so the reference spectrum must already be on a
calibrated Raman-shift axis before fitting the y-model — VAMAS applies the
saved x-`CalibrationModel` (`calmodel.apply_calibration_x(...)`, see
[`docs/xcalibration.md`](xcalibration.md)) to the measured SRM/reference
spectrum first (`spectraframe_ycalibrate.py`'s `create_ycal`), *then* builds
`YCalibrationComponent` from the result. x- and y-calibration are otherwise
independent: x fixes Raman-shift accuracy, y fixes relative intensity — CWA
requires y-calibration **per optical path** (not shareable across optical
paths the way x-calibration sometimes is).

In P6 a measured standard (LED or NIST SRM) is nevertheless reused: if an
optical path has no standard of its own, `spectraframe_ycalibrate.py` takes the
one of another optical path with the same laser wavelength and grating
(`utils.find_intensity_standards`). The log, the plot title and
`standard_optical_path` in the exported `.json` name its optical path.
Differences between the objectives are then not corrected.

## Figure in the report

`ramanchada2.protocols.calibration.figures.plot_y_calibration` draws one figure per optical path and standard:

- **(a) Intensity standard**: the certified curve, the measured standard (x-calibrated) and the curve
  fitted to it, each on the same axis; below it measured − fit in % of the maximum, with its RMS. If
  the fit failed, the figure says that the measured spectrum is interpolated.
- **(b) Correction factor**: certified / fit, which is applied to the spectra, over certified /
  measured of each point; 1 at 1000 cm⁻¹. Where the measured standard is close to zero the factor is
  large, and noise is multiplied by it.
- **(c) Polystyrene** (paracetamol if there is no polystyrene) before and after the correction, both
  normalized to the band next to 1000 cm⁻¹, so that the change of the other bands is visible. The panel
  next to it enlarges the C–H bands (2800–3100 cm⁻¹); it is empty if the spectrum does not reach them.
  `figure_sample` in the configuration selects another sample and range (see
  [`README_config.md`](../README_config.md)).

## Do the lasers agree after the correction?

CWA 18133 has no verification step for the intensity correction, but names its purpose: to compare
relative intensities, especially between visible and NIR lasers (section 4). The report of
`calibration_verify` for `xy` shows this with polystyrene, paracetamol and calcite
(`calibration_plots.plot_laser_comparison`). The samples are found by `pst_tag`, `apap_tag` and
`calcite_tag` of `env.yaml`; the bands and ranges of each are in `LASER_COMPARISON`. It shows the
median and middle half of the optical paths per laser, before and after the correction, and the band
areas relative to a strong band near 1000 cm⁻¹ (`laser_band_areas`). The spectra should be closer to each
other after the correction, but not equal: the scattering depends on the laser wavelength, more for bands
at high Raman shift, and for crystals such as calcite on orientation and polarization. The relative
intensities of polystyrene in CWA 18133 Table 8 (from ASTM E1840) are not used as a target, because they
seem to have been measured without intensity correction (not checked in the ASTM standard itself).

## More than one intensity standard

If an optical path has several standards (e.g. an LED and a NIST SRM),
`spectraframe_ycalibrate.py` makes a model for each of them. The verification,
the twinning, the status table and the slides use **one**: the
`intensity_standard` of the participant in the pipeline configuration (see
[`README_config.md`](../README_config.md)), otherwise the first by name.

The report of the task compares the standards, and
`ycalmodels/intensity_standards.csv` has one row for each:

| Column | Meaning |
|---|---|
| `used` | the standard used by the next steps (read by `utils.load_ycalibration_models`) |
| `model` | `fitted curve`, or `interpolation` of the measured spectrum if the fit failed |
| `fit_deviation_percent` | rms difference between the measured spectrum and the curve fitted to it, relative to the maximum; empty for `interpolation` |
| `factor_<shift>` | correction factor at this Raman shift, relative to 1000 cm⁻¹ |
| `pst_1602_1001_before`, `_after` | polystyrene band ratio before and after the correction |

Two good standards give similar factors. A large fit deviation means that the
measured spectrum does not have the shape described by the certificate, e.g.
because of additional light. The fitted curve is then wrong over the whole
range and can come close to zero, where the correction turns noise into
peaks. In this case prefer the other standard and give the reason in `notes`.

## Persistence

- `pickle.dump(ycal, f)` — legacy full-object persistence (as used by
  `spectraframe_ycalibrate.py`).
- `export_cwa_y(ycal_component, base_path, spectral_range=None)` — writes
  the CWA §8 portable pair: `<base>.csv`
  (`calibrated_cm1,intensity_factor`, dense-evaluated over
  `spectral_range` or the certificate's own `raman_shift`) and
  `<base>.json` (metadata + certificate + model, optionally cross-referencing
  the x-calibration file via `x_calibration_ref`).

## Related docs

- [`docs/cwa18133_summary.md`](cwa18133_summary.md) — full CWA flow; §7 is
  y-axis-only, separate from the §6.2 x-axis steps.
- [`docs/xcalibration.md`](xcalibration.md) — the calibrated Raman-shift
  axis y-calibration is applied on top of.
- [`docs/resolution_curves.md`](resolution_curves.md) — CWA §3–4 curves,
  also x-axis-only (y-calibration is intentionally *not* applied there).
