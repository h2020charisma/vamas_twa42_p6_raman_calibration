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

The demo needs no data download — one participant (`CSIC_ICV`) ships in `examples/ploomber_demo`.

👉 **New here?** Start with the [minimal worked example](docs/minimal_example.md). It lists what
to run, what numbers to expect, and which two choices must not change. To do the same steps by
hand, one call each, open
[`examples/notebook/calibration_resolution_minimal.ipynb`](examples/notebook/calibration_resolution_minimal.ipynb) —
it ends by printing its own values next to the pipeline values.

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
ti_tags: "TiPS_PS,TiPS_Ti"

match_mode: "qargmin2d"
interpolator: "poly"

```

⚠️ Use paths relevant to your local or server environment. Do not use example paths as-is.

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

## 📚 Protocol and method reference

Definitions, formulas, and where each calculation lives in the code.

- [Minimal worked example](docs/minimal_example.md) — what to run, what to expect, what not to change
- [CWA 18133 summary](docs/cwa18133_summary.md) — calibration and verification protocols
- [CWA 18134 summary](docs/cwa18134_summary.md)
- [Wavenumber (x) calibration](docs/xcalibration.md) — CWA 18133 §2
- [Relative intensity (y) calibration](docs/ycalibration.md)
- [Resolution curves](docs/resolution_curves.md) — CWA 18133 §3–4 (SpeD, PRC, SRes, SRC)
- [Implementation summary vs CWA 18133](docs/summary.md) — what the pipeline does and does not implement
- [NeXus export plan](docs/nexus_export_plan.md)

## 🧪 Worked examples

- [`examples/notebook/calibration_resolution_minimal.ipynb`](examples/notebook/calibration_resolution_minimal.ipynb)
  — one x-calibration and one resolution measurement by hand, with a comparison against the
  pipeline products. See [docs/minimal_example.md](docs/minimal_example.md) before you run it.
- `examples/ploomber_demo/` — the demo participant, its template, and the `pipeline.demo.yaml` inputs.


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
