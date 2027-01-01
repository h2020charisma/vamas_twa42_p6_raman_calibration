# VAMAS Project 06 – Raman Calibration Data Analysis Pipeline

This repository contains a [Ploomber](https://ploomber.io/)-based analysis pipeline for [VAMAS TWA 42 Project 6](https://www.vamas.org/twa42/documents/2024_vamas_twa42_p6_raman_calibration.pdf).

- implementation of [CWA18133 Raman instruments calibration and verification protocols](https://static1.squarespace.com/static/5fabfc06f012f739139f5df2/t/66ebcf55aa76f94840f51f97/1726730081110/cwa18133-1.pdf) 
- using open source [ramanchada2](https://github.com/h2020charisma/ramanchada2) library [[doi:10.1002/jrs.6789](https://doi.org/10.1002/jrs.6789)].

- [Overview](README_overview.md) describes the aims and structure of this program. 

---

```mermaid
flowchart TD
    A[Start: configuration of input raw Raman spectra + metadata] --> B[Settings env.yaml - participants, options]
    B --> C{For each of the 25 participants}
    C -->|Participant P6_0101 | D1[spectraframe_load_P6_0101<br>parse + preprocess data]
    C -->|Provider P6_01201| D2[spectraframe_load_P6_01201<br>parse + preprocess data]
    C -->|Provider P6_01002| D3[spectraframe_load_P6_01002<br>parse + preprocess data]

    D1 --> E1[spectraframe_calibrate_P6_0101<br>wavenumber calibration]
    D2 --> E2[spectraframe_calibrate_P6_01201]
    D3 --> E3[spectraframe_calibrate_P6_01002]

    E1 --> F1[spectraframe_ycalibrate_P6_0101<br>intensity calibration]
    E2 --> F2[spectraframe_ycalibrate_P6_01201]
    E3 --> F3[spectraframe_ycalibrate_P6_01002]

    F1 --> G1[Output: calibrated data P6_0101]
    F2 --> G2[Output: calibrated data P6_01201]
    F3 --> G3[Output: calibrated data P6_01002]

    G1 & G2 & G3 --> H[calibration_verify<br>compare provider results<br>generate reports & QA]
    H --> I[Copy the files to the online repo spectra.adma.ai/calibration]
```

## 📁 Repository Structure

```
src/
├── pipeline.yaml # Defines the Ploomber workflow
├── spectraframe_load.py # Parses metadata and spectra files, substracts background and stores data in dataframe
├── spectraframe_calibrate.py # Wavenumber calibration
├── spectraframe_ycalibrate.py # Relative intensity calibration
├── calibration_verify.py # Generates summary outputs
pyproject.toml
LICENSE
README.md
```
---
## Folder structure for analysis



```
Codebase (after cloning this repo to a folder)
       |-src
              | -env.yaml                 << contains config params
                   config_root : location of folder which has json file
                   config_output : location of folder where we generate output
                   <there are other config options which need to be set as per the analysis>
 
```
The command `uv run ploomber build` is to be run while in the src folder.
The other folder is a super-directory with following suggested structure.

```
main_dir (this is the directory whose full path is defined in env.yaml under the `config_root` tag)
  |-config_pipeline.json
  |-info.xlsx (an excel file with spectra information)
  |data/
       |-file1.csv
       |-file2.csv 

 
```
Check [this visual description](img/description_.jpg) for details on how to prepare your directories.

Summary:  `env.yaml` reads `config_pipeline.json`. The json file reads the excel file, and then recognizes what is spectra and what is background. This is followed by analysis as defined in Ramanchada2 repo.

Refer to the structure of `config_pipeline.json` [here](README_config.md#%EF%B8%8F-configuration-file-config_pipelinejson).

---


> Going through the [overview](README_overview.md) is highly recommended.
> Background on [Ploomber pipeline.yaml](README_ploomber.md#pipelineyaml).


---


## 📦 Quick start

Install [uv](https://github.com/astral-sh/uv). On Linux, use your preferred package manager, e.g., for Arch, use `pacman -Syu uv`. On Windows, open **PowerShell** as a **regular user** and run:
```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Either clone the repo with Git...
```sh
git clone https://github.com/h2020charisma/vamas_twa42_p6_raman_calibration.git
```
```sh
cd vamas_twa42_p6_raman_calibration
```
...or download the [latest ZIP archive](https://github.com/h2020charisma/vamas_twa42_p6_raman_calibration/archive/refs/heads/main.zip), extract it, and open the extracted directory in a PowerShell, Command Prompt, or other suitable terminal, e.g., in Visual Studio Code.

Setup the Python environment:
```sh
uv sync
```

Run a quick demo with:
```sh
cd src
```
```sh
uv run ploomber build -e pipeline.demo.yaml
```

## 🚀 Usage

### Step 1: Set up configuration

Create or modify `env.yaml` with:

```yaml
config_templates: "config_pipeline.json"
config_root: "path/to/your/data"
config_output: "path/to/output"

fit_ne_peaks: True

ne_tag: "Neon"
si_tag: "S0B"
pst_tag: "PST"
test_tags: "S0N,CAL"
apap_tag: "APAP"
calcite_tag: "CAL"
ti_tags: "TiPS_PS,TiPS_Ti"
tips_tag: "TiPS_PS"
ti_tag: "TiPS_Ti"

match_mode: "qargmin2d"
interpolator: "poly"

```

⚠️ Use paths relevant to your local or server environment. Do not use example paths as-is.

### Twinning (CWA 18134)

[CWA 18134:2024](docs/cwa18134_summary.md) "twins" two instruments in absolute Raman intensity. The TiPS test sample (epoxy + anatase TiO₂) is measured at ≥5 laser powers on both; a TiO₂ reference band is fitted and regressed against laser power. The **Correction Factor CF = S_ref / S_twin** (Formula 3) harmonizes the spectra of the twinned instrument, and the quality factor **Q_HI** (Formula 4; ideal 1, >0.9 very good) verifies the result. The CF is then applied to other samples of the twinned instrument (§7).

The twinning pipeline runs in two modes and writes both, so they can be compared:

| Mode | Calibration | Reference band | |
|---|---|---|---|
| `xy` | x and y (CWA 18133) | 638 cm⁻¹ | what CWA 18134 §6 requires |
| `x` | x only | 144 cm⁻¹ | for comparison, not CWA conformant |

`xy` cannot use 144 cm⁻¹: the 532 and 785 nm intensity certificates start at 150 and 200 cm⁻¹. Annex A allows the 638 cm⁻¹ band instead.

Copy `src/env.twinning.example.yaml` to `src/env.twinning.yaml` (Ploomber picks it up by name, your `env.yaml` is not used) and set the paths and participants:

```yaml
twinning_reference_key: ["P6_0601", "P6_0702"]   # 532 and 785 nm: well calibrated, reproducible TiPS spectra
twinning_reference_optical_paths: []  # optical paths of the reference, empty for all
twinning_power_pairing: "order"      # lowest power with lowest ...; "percent": only equal %
twinning_min_powers: 4               # the CWA requires 5, fewer are noted in the results
twinning_keys:                       # participants to twin (MUST include the references)
  - "P6_0701"
  - "P6_0601"
  - "P6_0702"
tips_sample_tag: "TiPS_Ti"
twinning_samples: ["TiPS_PS", "PST", "S0N"]   # other samples to harmonize
```

```sh
cd src
# after pipeline.yaml
uv run ploomber build -e pipeline.twinning.yaml
```

It reads the loaded spectra and the calibration made by `pipeline.yaml` and never changes them, also not with `--force`; it stops with a message if they are missing. The participants have to be in `dataset_key` and `calibration_key` of `env.yaml`. The twinning is calculated again in every run.

Outputs land under `twinning/xy/` and `twinning/x/` in the folder of the calibration settings, `config_output/processed_{fit_ne_peaks}_{match_mode}_{interpolator}/`: the report, `twinning_results` `.csv`/`.xlsx` (slopes, CF, Q_HI, PASS/FAIL/not_twinable/skipped/error + reasons), the figures and the harmonized spectra (`.h5`).

### Site and release

```sh
# after pipeline.yaml and pipeline.twinning.yaml; takes minutes, calculates nothing
uv run ploomber build -e pipeline.release.yaml
```

Makes one self-contained folder of static pages with all results, `processed_*/site`, and copies it to `release_folder/site` if `release_enable: true` in `env.yaml`. It stops with a message if results are missing or the twinning is older than the calibration. Without `env.twinning.yaml` the site is made without the twinning.

### Step 2: Run pipeline

```sh
uv run ploomber build
```

To run a specific task:

```sh
uv run ploomber task spectraframe_0101 
```

Outputs will be saved under the directory specified in `config_output`.

> Background on [Ploomber pipeline.yaml](README_ploomber.md#pipelineyaml) on task names, grid parameters, and configuraiton keys.

To verify task structure and dependencies without executing:

```sh
uv run ploomber status  # Show task status
```
```sh
uv run ploomber build --dry-run  # Show what would run
```

### Presentation deck

The `slides` task reads the assessment outputs (`calibration_verify_xy`, `calibration_analysis`, `resolution_compare`, `spectrares_*`, `spectracaly_*`, `overview`) and writes a self-contained results deck, so it always reflects the run that produced it. Build it on its own once the upstream tasks have run:

```sh
uv run ploomber task slides --force
```

Outputs land in `<config_output>/processed_<fit_ne_peaks>_<match_mode>_<interpolator>/assessment/`:

- `slides_deck.html` — open in a browser or present from it directly
- `slides_stats.csv` — every number quoted in the deck, as a flat table
- `figures/` — the plots and any configured screenshots the deck references

## ✅ Testing

Tests live under `tests/` at the repository root (not `src/tests/`, which holds standalone reproduction scripts, some with side effects on import). Run the full suite from the repository root:

```sh
uv run pytest tests/ -q
```

Run just the presentation-deck tests:

```sh
uv run pytest tests/test_slides_content.py tests/test_pipeline_yaml.py -v
```

## 🔄 Pipeline Overview

- [Tasks](README_pipeline.md)
- [Configuration Files](README_config.md)
- [Input Files](README_input.md)


## 🤝 Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).


## 🔗 References

- [VAMAS TWA 42 Project 6](https://www.vamas.org/twa42/documents/2024_vamas_twa42_p6_raman_calibration.pdf) Project 06
Protocols for Raman instrument calibration and harmonisation of Raman data
- [CWA18133](https://static1.squarespace.com/static/5fabfc06f012f739139f5df2/t/66ebcf55aa76f94840f51f97/1726730081110/cwa18133-1.pdf)  Raman instruments calibration and verification protocols 
- [ramanchada2](https://github.com/h2020charisma/ramanchada2): Raman spectrum I/O and processing tools
- Georgiev, G., Coca-Lopez, N., Lellinger, D., Iliev, L., Marinov, E., Tsoneva, S., Kochev, N., Bañares, M. A., Portela, R. and Jeliazkova, N. (2025), Open Source for Raman Spectroscopy Data Harmonization. J Raman Spectrosc. https://doi.org/10.1002/jrs.6789
- [Ploomber](https://ploomber.io/): Python-native workflow orchestrator

## Acknowledgement

🇪🇺 This project has received funding from the European Union’s Horizon 2020 research and innovation program under grant agreement [No. 952921](https://cordis.europa.eu/project/id/952921).
