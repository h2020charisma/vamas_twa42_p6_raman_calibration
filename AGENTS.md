# AGENTS.md

Guidance for AI coding agents working in this repository.

## What this project is

A [Ploomber](https://ploomber.io/)-based data-analysis pipeline for **VAMAS TWA 42 Project 6**,
implementing the [CWA18133](https://static1.squarespace.com/static/5fabfc06f012f739139f5df2/t/66ebcf55aa76f94840f51f97/1726730081110/cwa18133-1.pdf)
Raman instrument calibration and verification protocols. It ingests raw Raman spectra + Excel
metadata from ~25 participants, performs wavenumber (x) and relative-intensity (y) calibration,
verifies and compares results across providers, and produces HTML/Excel reports.

Core Raman processing lives in the external [ramanchada2](https://github.com/h2020charisma/ramanchada2)
library (see `[tool.uv.sources]` in `pyproject.toml` — it can be pinned to an editable local checkout
for development; the path is machine-specific and should not be committed).

## Environment & commands

This project uses [`uv`](https://github.com/astral-sh/uv) for dependency and venv management. **Never
activate the venv or call `python`/`pip` directly — always go through `uv run`.**

```sh
uv sync                                  # install/refresh the environment
cd src && uv run ploomber build          # run the full pipeline (from src/)
cd src && uv run ploomber build -e pipeline.demo.yaml   # quick demo run
cd src && uv run ploomber status         # show task status without executing
cd src && uv run ploomber build --dry-run
cd src && uv run ploomber task spectraframe_P6_0101     # run one task
```

- **Run the pipeline as it is, as a ploomber job** through `uv`, from `src/`, with the user's `env.yaml` and
  its configured output folder. No stray scripts, no temporary env files, no temporary or extra output
  folders.
- **Do not run the whole pipeline unless asked; it takes hours.** For one participant run only its tasks:
  `uv run ploomber build --partially spectracal_P6_0602 --skip-upstream`, the same for `spectraframe_`
  (first), `spectracaly_` and `spectrares_`. For a faster test add `--env--fit_ne_peaks False` (no Ne peak
  fitting; results go to their own `processed_False_*` folder).
- Before running it for a new participant, add the participant to `config_pipeline.json` (in
  `config_root`) and to `dataset_key` / `calibration_key` in `env.yaml`.
- Ploomber commands must be run **from the `src/` directory** (that's where `pipeline.yaml` and
  `env.yaml` live).
- Testing/linting is aspirational: `CONTRIBUTING.md` documents `pytest`, `black`, `flake8`,
  `pre-commit`, but they are marked **WiP / not implemented**. Do not assume a test suite or hooks
  exist. `src/tests/` holds standalone reproduction/stress scripts, **not** a pytest suite.

## Repository layout

- `src/pipeline.yaml` — the Ploomber DAG (source of truth for task wiring, products, params).
  `src/pipeline.demo.yaml` is the reduced demo variant; `src/pipeline.twinning.yaml` is the
  CWA 18134 twinning (`twinning` with grid: `xy`, `x`), run after `pipeline.yaml`, whose calibration it only reads.
  `src/pipeline.release.yaml`, run after both, makes the site of all results and copies it to the
  release folder (`release_enable`).
- `src/env.yaml` / `src/env_example.yaml` — pipeline config: participant keys, tags, paths, options.
  `env.yaml` is machine-specific; **do not commit real local paths** — `env_example.yaml` shows the
  template with `CHANGEIT` placeholders.
- `src/*.py` pipeline stages (each is a **Ploomber notebook-script**, see below):
  - `overview.py` → participant/data overview report
  - `spectraframe_load.py` → parse metadata + spectra, subtract background, store to `.h5`/`.xlsx`
  - `spectraframe_calibrate.py` → wavenumber (x) calibration
  - `spectraframe_ycalibrate.py` → relative-intensity (y) calibration
  - `spectraframe_resolution.py` → spectral distribution / pixel / spectral resolution curves
  - `calibration_verify.py` → cross-provider comparison, QA reports (grid: `x`, `xy`)
  - `calibration_analysis.py`, `matched_peaks_analysis.py` → post-hoc analysis
  - `spectraframe_tips.py` → TiPS quick-look listing of loaded TiPS rows
  - `twinning.py`, `twinning_utils.py` → CWA 18134 twinning (CF + Q_HI per
    reference/twinned pair, with `ramanchada2.protocols.twinning.TwinningComponent`)
  - `qmatch.py`, `release.py` → matching QC, copy of the site to `release_folder/site`
  - `release_check.py`, `release_inputs.py` → find and check the products of the other two pipelines for `pipeline.release.yaml`
  - `results_site.py`, `twinning_site.py`, `site_builder.py`, `site_templates/` → all results as one self-contained folder of static
    pages (`processed_*/site`, `processed_*/twinning/site`); copies the products of the other tasks, calculates and draws nothing
  - `figure_files.py` → figures of a task saved as files with an index `figures.csv` (product `figures`)
- `src/utils.py` — shared helpers (template/config loading, plotting, TOC/HTML report helpers).
- `src/matchpeaks.py`, `src/qmatch.py`, `src/deepcal.py` — peak-matching / interpolation algorithms.
- `src/config_pipeline_example.json` — the `config_templates` JSON (per-participant template paths,
  units, peak-find/fit kwargs, skip lists). Real one is referenced via `config_templates` in env.
- `README_*.md` — deep-dive docs (`README_pipeline.md`, `README_config.md`, `README_input.md`,
  `README_ploomber.md`, `README_overview.md`, `README_template.md`).
- `docs/*.md` — CWA-protocol reference docs: `cwa18133_summary.md` / `cwa18134_summary.md` (protocol
  summaries), `xcalibration.md` / `ycalibration.md` / `resolution_curves.md` (definitions + calculation
  of the x/y-calibration models and the CWA §3–4 resolution curves, with pointers into ramanchada2).

## Working with the pipeline scripts

The `src/*.py` stages are **not plain scripts** — Ploomber executes them as parameterized notebooks
(papermill/ploomber-engine). Key conventions to respect when editing them:

- Each has a parameters cell marked with `# + tags=["parameters"]`, declaring injected globals
  (`product`, `config_root`, `config_templates`, `key`, tag params, …) initialized to `None`.
  Ploomber overwrites these at run time from `pipeline.yaml` `params` + `grid`. Do not remove them.
- They rely on module-level globals and `IPython.display` (`display`, `HTML`, `Markdown`) for report
  output — top-level code with side effects is expected, not a `main()` guard.
- `product` is a dict whose keys match the `product:` block for that task in `pipeline.yaml`
  (e.g. `product["h5"]`, `product["nb"]`). Adding/renaming an output means editing both.
- Grid tasks fan out over participant keys (`{{dataset_key}}` / `{{calibration_key}}`) and modes;
  task names use `[[key]]` / `[[mode]]` placeholders (e.g. `spectracal_[[key]]`).
- Imports like `from utils import ...` work because Ploomber runs with `src/` as the working dir —
  keep that in mind; these are not a package.

## Conventions & gotchas

- Wavenumbers/units in reports use unicode superscripts (see `unicode_unit`, `superscripts` in
  `utils.py`); reference Si peak is `520.45 cm⁻¹`.
- The `processed_{fit_ne_peaks}_{match_mode}_{interpolator}` output-folder pattern encodes the run
  configuration; several products live under it and are keyed off env values.
- Match modes: `match_mode` (e.g. `cluster`); interpolators: `pchip`, `rbf` (see `matchpeaks.py`).
- `pipeline.yaml` currently contains at least one **hardcoded absolute machine-specific path** (the
  `sample_peaks` param under `calibration_analysis`). Treat such paths as machine-specific; don't
  propagate them into new code or docs.

## Contribution etiquette (from CONTRIBUTING.md)

- **Never commit to `main` directly.** Use feature branches + pull requests.
- Prefer rebase over merge commits: `git config pull.rebase true`.
- When testing against a local `ramanchada2`, **do not commit** the resulting `pyproject.toml` /
  `uv.lock` changes — `git restore -- pyproject.toml uv.lock` before committing.
- Commit only when asked; when you do, branch off `main` first if on it.
