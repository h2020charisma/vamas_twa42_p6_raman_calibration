# VAMAS TWA42 P6 twinning pipeline vs CWA 18134:2024 — implementation summary

*Status: 2027-01-01, branch `feature/cwa18134-twinning-pipeline`. Dataset: VAMAS P6 round robin, test sample epoxy + TiO₂
(`TiPS_Ti`) at 532 and 785 nm, one reference instrument for each laser.*

> The protocol itself is summarized in [`cwa18134_summary.md`](cwa18134_summary.md), the calibration that the twinning
> needs in [`summary.md`](summary.md). Settings: [`env.twinning.example.yaml`](../src/env.twinning.example.yaml).

## 1. What the implementation covers, mapped to the CWA

| CWA 18134:2024 clause | Implementation | Status |
|---|---|---|
| §6 Both instruments calibrated after CWA 18133 | The twinning reads the x- and y-calibration of `pipeline.yaml` and never calculates it. Mode `xy` uses both, mode `x` only the wavenumber calibration, for comparison | ✅ |
| §6.2 At least 5 laser powers, measured with a power meter | Checked for each pair; 4 powers are accepted with a note | ⚠️ depends on the data |
| §6.2 Background measured and subtracted | Used where there is one, otherwise a note in the results | ⚠️ depends on the data |
| §6.3 Normalization to laser power and exposure time (Formulas 1 and 2) | `TwinningComponent` of ramanchada2 | ✅ |
| §6.3 One baseline removal for all spectra | Once, after calibration and normalization, ALS or SNIP | ✅ |
| §6.4 TiO₂ band against laser power, CF as ratio of the slopes (Formula 3) | Fit of the band and linear regression | ✅ |
| §6.5 Verification with the regression line, the spectra and Q_HI (Formula 4) | Figures after CWA Figures 7 and 8, Q_HI for each laser power and the mean | ✅ |
| §6.5 Validation at 2 more laser powers | `twinning_validation_powers` | ✅ implemented, not used in P6: no powers to spare |
| §7 CF applied to other samples | `twinning_samples`, with Q_HI if the reference measured the same sample | ✅ |

## 2. Results

Run of 31 December 2026, calibration with `polyinverse`; median (min – max) over the twinned pairs:

| | 532 nm, mode `xy` | 785 nm, mode `xy` | 532 nm, mode `x` | 785 nm, mode `x` |
|---|---|---|---|---|
| Twinned pairs | 9 | 7 | 8 | 7 |
| TiO₂ band, cm⁻¹ | 638 | 638 | 144 | 144 |
| R² of the regression, twinned instrument | 0.99 (0.14 – 1.00) | 0.98 (0.87 – 1.00) | 0.97 (0.51 – 1.00) | 0.98 (0.63 – 1.00) |
| Mean Q_HI of a pair | 0.46 (−4.43 – 0.89) | 0.70 (−0.74 – 0.84) | 0.23 (−0.49 – 0.77) | 0.56 (−0.48 – 0.92) |
| Pairs with mean Q_HI above 0.9 (PASS) | 0 | 0 | 0 | 1 |
| Pairs with mean Q_HI above 0.8 | 1 | 2 | 0 | 1 |
| Pairs with negative mean Q_HI | 3 | 1 | 2 | 1 |

- **PASS means a mean Q_HI above 0.9**, which the CWA calls very good. The CWA gives no limit below which a twinning is not
  acceptable: FAIL does not mean that the calibration is wrong. Q_HI is negative if the corrected area is more than twice that
  of the reference.
- **The intensity calibration helps, but not always:** Q_HI is higher in mode `xy` for 10 of the 15 pairs twinned in both modes.
  The modes use different TiO₂ bands, so the difference is not only due to the intensity calibration, and their CF can not be compared.
- **CF differs by orders of magnitude** between instruments (0.001 to 3.2 in mode `xy`), because it contains all differences in
  optics, detector and intensity units. Its size says nothing about the quality.
- **Not twinned in mode `xy`:** 8 optical paths. Three have no wavenumber calibration, two have too few laser powers, one has no usable
  spectra, one has a TiO₂ band that does not stand out from the noise, and one laser (660 nm) has no reference instrument.

## 3. Steps that the CWA leaves open

| CWA 18134 | What the pipeline does | Why | Setting |
|---|---|---|---|
| Choice of the reference instrument | One for each laser, chosen by a low peak error after the calibration, a TiO₂ band linear with the power and reproducible replicates | All pairs depend on it; an instrument that meets single TiO₂ agglomerates can not be a reference | `twinning_reference_key` |
| Annex A, TiO₂ band | 638 cm⁻¹ with intensity calibration, 144 cm⁻¹ without | The certificates of the intensity standards start at 150 (532 nm) or 200 cm⁻¹ (785 nm): 144 cm⁻¹ has no certified correction | `twinning_rrb_ycal`, `twinning_rrb` |
| §6.2 Different laser powers of the two instruments | Lowest with lowest ... highest with highest, by the measured mW | §6.2 allows different powers; pairing by equal percentages only would leave out the powers that are not equal | `twinning_power_pairing` |
| §6.4 Laser power on the axis of the regression | Both instruments against the power of the **reference** | After Formula 1 the intensities correspond to that power; with the own power of the twinned instrument CF is wrong by the ratio of the powers | |
| §6.3 Method of the baseline removal | ALS, at 1 cm⁻¹ per point for all instruments | With an intense background CF changes several times with the window of SNIP, much less with the stiffness of ALS. Equal point distance gives the same criterion for all instruments | `twinning_baseline` |
| §6.3 Order of calibration and baseline | Calibration, normalization, then the baseline, once | The intensity correction applies to the measured intensity; a second removal changes the band | |
| §6.4 Intensity of the band | Interpolated at the fitted position | The next measured point is too low for instruments with few points on the band, which changes CF | |
| §6.4 Weak TiO₂ band | Peaks above 10 × noise; a failed fit is repeated in narrower ranges, then with a lower threshold | With a low threshold every noise maximum was fitted, and the fit of the weaker 638 cm⁻¹ band stopped | |
| §6.5 Range of the area in Q_HI | The part that both instruments and both certificates cover | Otherwise the areas are of different ranges | `twinning_boundaries` |
| §5, §6.2 Fewer than 5 laser powers | 4 are accepted, with a note | Otherwise more participants would be left out | `twinning_min_powers` |
| §6.2 Laser power known only in % | Accepted if set for the participant; CF is then in arbitrary units, Q_HI does not depend on the unit | The power in mW was not reported | `relative_laser_power` |
| §6.2 No background measured | The spectra are used as measured | The baseline removal takes out a smooth background, but not the fixed pattern of the detector | |

## 4. Reasons for a low Q_HI

CF comes from one TiO₂ band, but Q_HI compares the area of the whole spectrum, which is dominated by the epoxy. If the ratio of
TiO₂ to epoxy is different in the two instruments, no single factor can match both.

- **Small laser spot:** it can meet single TiO₂ agglomerates; the ratio then depends on the position on the sample.
- **Polystyrene in the spectrum:** the spectra of the TiO₂ part of some participants are dominated by bands of the polystyrene part.
- **Background:** what the baseline removal leaves is part of the area, for example the rise at the edge of the laser filter.
- **Intensity standard:** an error of the measured standard goes directly into CF and Q_HI.
- **Not linear with the laser power:** for 4 of 16 pairs R² is below 0.9; CF is then only an average, or has no meaning.
- **Weak spectra at the lowest power:** the relative error is largest there and lowers the mean.

The result also depends on the baseline: with the stiffest ALS baseline tested (`lam` 10⁷) the best pair in mode `xy` just reaches 0.90.

## 5. Suggestions for the protocol (CWA revision input)

1. **Specify the baseline removal**, method and settings, or require that they are reported with CF and Q_HI.
2. **Resolve the conflict of the 144 cm⁻¹ band with the intensity calibration:** recommend 638 cm⁻¹, or intensity standards
   certified below 144 cm⁻¹.
3. **Check the ratio of TiO₂ to epoxy** before the twinning. The 5 points of §6.2 may
   not be enough for an instrument with a small laser spot.
4. **Require a linearity check** of the band against the laser power, with a limit for R².
5. **Report Q_HI for each laser power**, not only the mean, state its spectral range, and give a limit for an acceptable twinning.
6. **State the laser power of the regression** for the twinned instrument after Formula 1, and how different powers are paired.
7. **Give a procedure for the choice of the reference instrument.**

## 6. Limitations

- One test sample and one reference instrument for each laser; the results depend on the reference.
- The validation at two more laser powers (§6.5) was not done: no twinned instrument was measured at more than five powers.
- Missing backgrounds, and laser powers in %, can not be recovered from the data; the results have a note.
