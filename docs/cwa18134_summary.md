# CWA 18134:2024 — Raman instruments twinning protocol (summary)

*Reference summary for VAMAS TWA42 P6 agents. Source PDF: `cwa18134-1.pdf`
(repo root). CEN Workshop Agreement, September 2024, CHARISMA H2020
(GA 952921). Ideaconsult / Nina Jeliazkova is a listed contributor.*

> **Implementation status:** implemented in **ramanchada2**
> (`ramanchada2.protocols.twinning.TwinningComponent`) **and in the VAMAS P6
> pipeline** as `src/pipeline.twinning.yaml` + `src/twinning.py` /
> `src/twinning_utils.py`. It runs with x- and y-calibration (mode `xy`, as §6
> requires) and, for comparison, with x-calibration only (mode `x`).

## What it is (and how it differs from CWA 18133)

CWA 18134 is a **y-axis intensity harmonization** ("twinning") protocol, a
*separate* standard from CWA 18133. Where **18133 calibrates one instrument's
axes** (position + resolution + relative-intensity shape), **18134 twins two
already-18133-calibrated instruments so their spectra match in absolute Raman
intensity.** It is a **prerequisite chain**: 18134 requires that both
instruments have already had full x- and y-axis calibration (18133 is the
tested-against calibration).

The core idea: reduce *all* the intensity differences between two instruments
(spot size, power density, optical path, spectrometer, detector QE, …) to a
**single scalar Correction Factor (CF)**, obtained from how each instrument's
band intensity scales with laser power.

Boundaries (Table 1, adapted from 18133): 532 & 785 nm; no polarisation/
resonance; 180° backscatter only; Stokes only.

## The test sample (Annex A) — this is "TiPS"

A **composite of epoxy + 0.5 wt% anatase TiO₂ particles**, developed to meet
§5's requirements: high homogeneity (Raman response deviation < 3 %; the
example achieves ≤ 2.8 % over 50 points), strong scattering, temporal/thermal/
chemical stability, low-roughness polished surface (Sa ≈ 0.75 µm).

- **Reference Raman Band (RRB)** = the **TiO₂ 144 cm⁻¹** band (most intense);
  the **638 cm⁻¹** band works equivalently for instruments cutting off the low
  end. → This is why the **TiO₂ 144 cm⁻¹ band is usable for verification** in
  the P6 context.
- The test sample is covered by patent **EP23382469.7** (CSIC 50% / ELODIZ 50%,
  filed 2023-05-19) — relevant if the sample or its use is redistributed.

> In the P6 data, TiPS samples (`TiPS_Ti`, `TiPS_PS`) belong here, **not** to
> the 18133 x-calibration panel. They are **loaded normally** by the P6 loader
> into the `templates_read` HDF5 key (there is no `ignore_samples` filter —
> the earlier claim in this doc was wrong); `spectraframe_tips.py` displays
> them and `src/twinning.py` consumes them as the 18134 test material.

## Procedure (§6)

1. **Measure the test sample** in both instruments — the **reference** (RI_R)
   and the **instrument to be twinned** (RI_T) — at **≥ 5 laser powers**
   spanning ~5–100 % (e.g. 20/40/60/80/100 %), with a **calibrated power meter**
   (same meter ideally; < 5 % error). Single-point: ≥ 5 points averaged per
   power; mapping: ≥ 3 maps per power, matched area/resolution to the other
   instrument's illumination spot. **Background-corrected** (laser-off, same
   conditions). Fixed integration time per instrument across its 5 powers.
2. **Pre-process** (§6.3): **normalize** RI_T intensities to RI_R's laser power
   and integration time — `I_N = I_R · (LP_R/LP_T)` (Formula 1) then
   `I_N = I_R · (t_R/t_T)` (Formula 2) — then **remove baseline** with one
   consistent method across all spectra.
3. **Laser-power regression** (§6.4): quantify the RRB intensity (peak-fit with
   Lorentzian / Gaussian / Voigt / Pearson IV) vs laser power for each
   instrument → two linear regression lines. **CF = S_RIR / S_RIT** (ratio of
   slopes, Formula 3).
4. **Verify** (§6.5), three ways: (a) RRB_RIT × CF overlaps the RRB_RIR
   regression line across all powers; (b) full RI_T spectra × CF coincide with
   RI_R; (c) **quality factor** `Q_HI = 1 − |A_R − A_T| / A_R` (Formula 4,
   area-based) — **Q_HI = 1** ideal, **> 0.9** very good — averaged over power
   pairs. Recommended **validation** at 2 *additional* laser powers not used in
   fitting.

## Application (§7)

Harmonize any real (18133-calibrated) sample from RI_T by **multiplying its
spectrum by CF**, provided its laser power / integration time match (or are
normalized to) those used to derive CF. Output units: **a.u.c.** (arbitrary
units corrected). Worked example (Annex D): CF = 1.39 between two instruments.

## Key symbols

CF (correction factor) · RRB (reference Raman band, TiO₂ 144 cm⁻¹) ·
RI_R / RI_T (reference / to-be-twinned instrument) · S_RIR / S_RIT (regression
slopes) · Q_HI (quality of harmonization) · LP (laser power) · a.u.c.

## P6 pipeline implementation

Implemented as `src/pipeline.twinning.yaml` (run from `src/`:
`uv run ploomber build -e pipeline.twinning.yaml`; env keys in
`src/env.twinning.example.yaml`):

- The pipeline reads the loaded spectra and the x- and y-calibration made by
  `pipeline.yaml` (run it first; `src/twinning_inputs.py` finds them), then one `twinning` task per mode (`src/twinning.py`, helpers in
  `src/twinning_utils.py`) wraps ramanchada2's `TwinningComponent`
  (`twinning_utils.twinning_component` has the settings).
- Per configured reference participant (`twinning_reference_key`) ×
  twinned participant, per laser wavelength / optical path, it: selects the
  TiPS rows (sample tag `tips_sample_tag`), applies the
  x-cal and, in mode `xy`, the y-cal models saved by the calibration tasks with the
  code `calibration_verify.py` uses (`utils.trim_sample`, `utils.calibrate_sample`:
  pedestal, x, trim to the certified range, y, without baseline removal), averages replicates, aligns
  the two frames on paired laser powers, then normalizes (power + integration
  time), removes the baseline (`twinning_baseline`: ALS or SNIP of
  ramanchada2, calculated at 1 cm⁻¹ per point to have the same criterion for all instruments, §6.3), fits the TiO₂ RRB
  (`twinning_rrb`, 144 cm⁻¹; `twinning_rrb_ycal`, 638 cm⁻¹ in mode `xy`), regresses vs power and computes
  **CF** (Formula 3) and **Q_HI** per power pair + mean (Formula 4).
- The normalized RI_T intensities are regressed against the **reference** laser
  power, because after Formula 1 that is the power they correspond to ("shall
  have equivalent laser power", §6.3). Using RI_T's own power would scale CF by
  LP_T / LP_R, as ramanchada2 up to 1.5.0 did.
- **144 cm⁻¹ and y-calibration exclude each other in practice.** The certified
  range of the intensity standards starts at 150 cm⁻¹ (532 nm) or 200 cm⁻¹
  (785 nm), so there is no certified correction at the band the CWA uses in its
  example. Mode `xy` therefore uses 638 cm⁻¹, which Annex A allows. The two modes
  give different CF values by construction (different band, and y-calibrated
  intensities are relative to the intensity standard): compare their Q_HI, not CF.
- Areas (Q_HI) are compared only over the range that both instruments, and in mode
  `xy` both certificates, cover.
- CF is applied to `twinning_samples` (§7). If the reference measured the same
  sample, the spectra are normalized to its laser power and time and Q_HI is given.
- Outputs under `{{config_output}}/processed_{{fit_ne_peaks}}_{{match_mode}}_{{interpolator}}/twinning/<mode>/`: `twinning_results.csv`/`.xlsx`
  (slopes, CF, Q_HI mean/min, PASS/FAIL/not_twinable/skipped/error verdicts +
  reasons),
  figures (`plots/`) after CWA 18134 Figures 7 (`_baseline.png`) and 8 (`_spectra.png`,
  `_evaluation.png` with the §6.5 verification: CF-corrected points and Q_HI), and `twinning_harmonized.h5` (CF-multiplied TiPS spectra).
- Spectra with subtracted background are used where there are some. At laser powers
  without a background the spectra are used as measured, with a note in the results: the
  baseline is removed anyway, but not the fixed pattern of the detector. If a participant
  gives averaged maps as `<tag>_avg`, these are used instead of the map files.
- The verdict is PASS if the mean Q_HI is above 0.9, otherwise FAIL. The CWA calls values above 0.9 very good and
  gives no limit below which a twinning is not acceptable: FAIL does not mean that the calibration is wrong.
- `pipeline.release.yaml` makes the pages of all pairs (`twinning/site`, included in the results site). It stops
  if the twinning is older than the calibration.
- At least `twinning_min_powers` distinct power levels with calibrated-power-meter
  measured `laser_power_mW` (§5/§6.2) are needed. The CWA requires 5; pairs with fewer
  have a note. Everything else is reported as
  `not_twinable`/`skipped` with a reason instead of failing the DAG.
  Optional §6.5 validation at `twinning_validation_powers` (2 extra powers).
- One reference for each laser wavelength: `twinning_reference_key` is a participant or a
  list (for each wavelength the first one that has it), optionally limited to
  `twinning_reference_optical_paths`. Choose it by the peak error after calibration, and
  check that the TiO₂ bands are reproducible between replicates and linear with laser
  power: where single points hit TiO₂ agglomerates, the TiO₂ to epoxy band ratio differs
  between instruments and no single CF can harmonize the spectra.
- The two instruments may use different laser powers (§6.2). `twinning_power_pairing:
  "order"` pairs the lowest with the lowest ... the highest with the highest measured mW;
  if one instrument has more powers, evenly spread ones are used. `"percent"` pairs only
  equal `laser_power_percent`. Missing percentages are calculated from the mW.

Results in P6, the choices where the CWA is open and the limitations: [`twinning_summary.md`](twinning_summary.md).
