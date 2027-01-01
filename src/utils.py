import difflib
import pandas as pd
import glob
import inspect
import os.path
import json
import pickle
from pathlib import Path
from ramanchada2.spectrum import Spectrum, hdr_from_multi_exposure
import matplotlib.pyplot as plt 
from plot_style import apply_style, patch_axes_grid, patch_twinx_grid, panel_figsize, COLORS, SEQUENTIAL_CMAP
import numpy as np
from sklearn.cluster import SpectralBiclustering
from IPython.display import display, Markdown, HTML
import re
import ramanchada2.misc.constants as rc2const
from ramanchada2.spectrum.peaks.fit_peaks import available_models
from ramanchada2.protocols.calibration.calibration_model import CalibrationModel
from ramanchada2.protocols.calibration.ycalibration import (
    YCalibrationComponent, YCalibrationCertificate, CertificatesDict)
import logging
import sys

apply_style()
patch_axes_grid()
patch_twinx_grid()


logger = logging.getLogger(__name__)


def load_config(path, si_tag=None):
    """config_pipeline.json; si_tag of env.yaml is added to its "silicon_tags" (see silicon_tags)."""
    with open(path, 'r') as file:
        _tmp = json.load(file)
    if si_tag is not None:
        _tmp["silicon_tags"] = [*_tmp.get("silicon_tags", []), si_tag]
    return _tmp


def get_enabled(key, _config):
    if key in _config['options']:
        return _config['options'][key].get('enable', True)
    else:
        return True


def read_witec_spectrum(data_file):
    """
    Read WITec ASCII spectrum export.
    """

    lines = Path(data_file).read_text(
        encoding="utf-8",
        errors="ignore"
    ).splitlines()

    start = None

    for i, line in enumerate(lines):
        if line.strip() == "[Data]":
            start = i + 3
            break

    if start is None:
        raise ValueError(
            f"No [Data] section in {data_file}"
        )

    x = []
    y = []

    for line in lines[start:]:

        parts = line.split()

        if len(parts) >= 2:

            try:
                x.append(float(parts[0]))
                y.append(float(parts[1]))

            except ValueError:
                pass

    return np.asarray(x), np.asarray(y)


def load_spectrum(fname):
    """Spectrum of a file, read by ramanchada2 (it finds the columns of ENLIGHTEN files since #258).

    Except the ASCII export of WITec, which ramanchada2 can not read because of its header.
    """
    if str(fname).lower().endswith(".txt"):
        with open(fname, encoding="utf-8", errors="ignore") as file:
            if file.readline().startswith("//Exported ASCII-File"):
                x, y = read_witec_spectrum(fname)
                return Spectrum(x=x, y=y)
    return Spectrum.from_local_file(fname)


def load_spectrum_df(row):
    fname = row["file_name"]
    if not os.path.isfile(fname):
        logger.warning(f"⚠️ File not found: {fname}")
        return None        
    else:
        return load_spectrum(fname)


def build_path(row, base_path, subfolders={}):
    subfolder = subfolders.get("optical_paths", {}).get(row["optical_path"], None)
    if subfolder is None:
        return os.path.join(base_path, row['file_name'])
    else:
        return os.path.join(base_path, subfolder, row['file_name'])


def read_template(_path_excel, path_spectra="", subfolders={}, cleanup=False):
    FRONT_SHEET_NAME = "Front sheet"
    FILES_SHEET_NAME = "Files sheet"

    FILES_SHEET_COLUMNS = "sample,measurement,file_name,background,overexposed,optical_path,laser_power_percent,laser_power_mW,integration_time_ms,humidity,temperature,date,time"
    FRONT_SHEET_COLUMNS = "optical_path,instrument_make,instrument_model,laser_wl,max_laser_power_mW,spectral_range,collection_optics,slit_size,grating,pin_hole_size,collection_fibre_diameter,notes"
    df = pd.read_excel(_path_excel, sheet_name=FILES_SHEET_NAME)
    _FILES_SHEET_COLUMNS = FILES_SHEET_COLUMNS.split(",")
    if len(_FILES_SHEET_COLUMNS) == len(df.columns):
        df.columns = _FILES_SHEET_COLUMNS  # Rename all columns
    else:
        df.columns = _FILES_SHEET_COLUMNS + df.columns[len(_FILES_SHEET_COLUMNS):].tolist()
        # Rename only the first few columns
    # some participants separate the samples with empty rows
    df = df.dropna(subset=['file_name']).reset_index(drop=True)
    df['file_name'] = df['file_name'].str.strip()
    #df['file_name'] = df['file_name'].apply(lambda f: os.path.join(path_spectra,f))
    df['file_name'] = df.apply(
        lambda row: build_path(row, path_spectra, subfolders),
        axis=1
    )

    df_meta = pd.read_excel(_path_excel, sheet_name=FRONT_SHEET_NAME, skiprows=4)
    # print("meta", df_meta.columns)
    df_meta.columns = FRONT_SHEET_COLUMNS.split(",")
    df_merged = pd.merge(df, df_meta, on='optical_path', how='left')

    # Open the Excel file and read specific cells directly
    with pd.ExcelFile(_path_excel) as xls:
        provider = xls.parse(FRONT_SHEET_NAME, usecols="B", nrows=1, header=None).iloc[0, 0]
        investigation = xls.parse(FRONT_SHEET_NAME, usecols="H", nrows=1, header=None).iloc[0, 0]
    df_merged["provider"] = provider
    df_merged["investigation"] = investigation

    return metadata_cleanup(df_merged) if cleanup else df_merged


def check_files(df, folder, skip_files=()):
    """Compare the file names of the template with the files in the data folder.

    Args:
        df: rows of the template (read_template)
        folder: data folder of the participant
        skip_files: names of files that are left out on purpose

    Returns:
        (problems, unlisted): rows of the template with a file that is not found (and the most
        similar name that is not in the template), that is in several rows, or that has another
        optical path in its name; and the files of the same types that are not in the template.
    """
    def normal(path):
        return os.path.normcase(os.path.normpath(str(path)))

    listed = df["file_name"].map(normal)
    types = {os.path.splitext(f)[1] for f in listed} - {""}
    unlisted = sorted(
        os.path.join(root, name) for root, _, names in os.walk(folder) for name in names
        if os.path.splitext(name)[1].lower() in types and name not in skip_files
        and normal(os.path.join(root, name)) not in set(listed))
    by_name = {}
    for path in unlisted:
        by_name.setdefault(os.path.basename(path).lower(), path)

    problems = []
    for (_, row), path in zip(df.iterrows(), listed):
        name = os.path.basename(str(row["file_name"]))
        found, similar = [], ""
        if not os.path.isfile(row["file_name"]):
            found.append("not found")
            match = difflib.get_close_matches(name.lower(), by_name, 1, .8)
            similar = os.path.relpath(by_name[match[0]], folder) if match else ""
        if name != "?" and (listed == path).sum() > 1:
            found.append(f"in {(listed == path).sum()} rows")
        paths = set(re.findall(r"(?<![A-Z])OP\d+", name.upper()))
        if paths and str(row["optical_path"]).upper() not in paths:
            found.append(f"{', '.join(sorted(paths))} in the name")
        if found:
            problems.append({
                "sample": row["sample"], "measurement": row["measurement"], "optical_path": row["optical_path"],
                "background": row["background"], "file_name": os.path.relpath(row["file_name"], folder),
                "problem": "; ".join(found), "similar_file": similar})
    columns = ["sample", "measurement", "optical_path", "background", "file_name", "problem", "similar_file"]
    return pd.DataFrame(problems, columns=columns), [os.path.relpath(path, folder) for path in unlisted]


def metadata_cleanup(df_merged):
    df_merged['background'] = df_merged['background'].str.upper()
    # I have typo in the template and some participants corrected it :) 
    df_merged.loc[df_merged["background"] == "BACKGROUND_SUBSTRACTED", "background"] = "BACKGROUND_SUBTRACTED"
    df_merged.loc[df_merged["background"] == "BACKGROUND_NOT_SUBSTRACTED", "background"] = "BACKGROUND_NOT_SUBTRACTED"

    df_merged['sample'] = df_merged['sample'].str.replace('_bkg', '')
    # we are not parsing pictures
    df_merged = df_merged[~df_merged['file_name'].str.lower().str.endswith('.jpg')]    
    return df_merged 

# Function to check if an item is in "skip" safely
def is_in_skip(_config, key, filename):
    # Access the "skip" list safely using .get() with a default empty list
    skip_list = _config.get("templates", {}).get(key, {}).get("background", {}).get("skip", [])
    return filename in skip_list


def get_config_units(_config, key, tag="neon"):
    return _config.get("templates", {}).get(key, {}).get("units", {}).get(tag, "cm-1")


INTENSITY_UNITS = ("counts", "cps")


def get_config_intensity_units(_config, key):
    """Units of the delivered intensities: "counts" (default) or "cps", counts per second."""
    units = _config.get("templates", {}).get(key, {}).get("intensity_units", INTENSITY_UNITS[0])
    if units not in INTENSITY_UNITS:
        raise ValueError(f"{key}: intensity_units is {units!r}, expected one of {INTENSITY_UNITS}")
    return units


def intensity_to_counts(row):
    """Spectrum of a template row given in counts per second, converted to counts.

    HDR merge and twinning divide by integration_time_ms, so they need counts.
    Without a valid integration time the spectrum is returned unchanged.
    """
    spe = row["spectrum"]
    if not isinstance(spe, Spectrum):
        return spe
    time_ms = parse_numeric_value(row["integration_time_ms"])
    if not time_ms > 0:
        logger.warning(f"{row['file_name']}: no integration time, intensity left in counts per second")
        return spe
    return spe * (time_ms / 1000)


def get_config_excludecols(_config, key):
    return _config.get("templates", {}).get(key, {}).get("exclude_cols", [
        "date", "time", "measurement", "source", "file_name", "notes", 
        "laser_power_percent",  "laser_power_mW", "background"
        ])

def get_config_findkw(_config, key, tag="si"):
    """Peak finding options of a participant; wlen and width are in data points.

    Lines closer than about wlen are fitted together, and if such a fit does not
    converge all of them are lost. One default (50) for all samples.
    """
    default = {"wlen": 50, "width": 1}
    # a copy: the callers add the prominence of a spectrum to it
    return dict(_config.get("templates", {}).get(key, {}).get("find_kw", {}).get(tag, default))


def get_config_prominence_coeff(_config, key, tag="ne"):
    """Peaks less prominent than this many times the noise (MAD) are ignored."""
    return _config.get("templates", {}).get(key, {}).get("prominence_coeff", {}).get(tag, 3)


def get_config_si_profile(_config, key):
    """Peak profile of the silicon fit: "si_profile" of the participant, Pearson4 if it is not set."""
    profile = _config.get("templates", {}).get(key, {}).get("si_profile", "Pearson4")
    if profile not in available_models:
        raise ValueError(f"{key}: si_profile is {profile!r}, expected one of {available_models}")
    return profile


# sample tags of silicon: reference band 520.45 cm-1, fitted with the profile of get_config_si_profile
SILICON_TAGS = ("Si", "S0B", "S0N", "S0P", "S1N")


def silicon_tags(_config):
    """Sample tags of silicon: SILICON_TAGS and "silicon_tags" of the configuration."""
    return (*SILICON_TAGS, *_config.get("silicon_tags", []))


def units_tag(_config, tag, neon_tag):
    """Configuration key of a sample tag for its units: "neon", "si", otherwise the tag in lower case."""
    if tag == neon_tag:
        return "neon"
    return "si" if tag in silicon_tags(_config) else tag.lower()


SI_PEAK_CM1 = 520.45  # CWA 18133 Table 6
SI_WINDOW_CM1 = 50.0


def get_si_window(_config, key, optical_path):
    """Range (cm-1) of the silicon spectrum for the laser zeroing and for its verification.

    "si_window" of the participant is the distance to both sides of the band, 50 cm-1 if it is not
    set: "si_window": 100 or, for one optical path, "si_window": {"optical_paths": {"OP1": 100}}.
    """
    window = _config.get("templates", {}).get(key, {}).get("si_window", SI_WINDOW_CM1)
    if isinstance(window, dict):
        window = window.get("optical_paths", {}).get(optical_path, SI_WINDOW_CM1)
    if not window > 0:
        raise ValueError(f"{key}: si_window is {window!r}, expected a positive number (cm-1)")
    return SI_PEAK_CM1 - window, SI_PEAK_CM1 + window


def verify_config_tag(tag, silicon=SILICON_TAGS):
    """Configuration key of a sample tag for peak finding (silicon tags share "si")."""
    return "si" if tag in silicon else tag.lower()


def get_verify_find_kw(_config, key, tag):
    """find_kw of the participant for verifying a sample (key "pst", "cal"); {} if not set,
    then the defaults of ramanchada2 apply. Silicon has the options of the laser zeroing."""
    if tag in silicon_tags(_config):
        return get_config_findkw(_config, key, "si")
    return dict(_config.get("templates", {}).get(key, {}).get("find_kw", {}).get(verify_config_tag(tag), {}))


def get_verify_prominence_coeff(_config, key, tag):
    """prominence_coeff of the participant for the sample; the prominence is this times the noise (MAD)
    of each spectrum, calculated by ramanchada2 (match_peaks4analysis)."""
    return get_config_prominence_coeff(_config, key, verify_config_tag(tag, silicon_tags(_config)))


MAX_MATCH_DISTANCE_CM1 = 10.0


def get_max_match_distance(_config, key):
    """Largest distance (cm-1) between a peak and its reference for a valid pair.

    "max_match_distance" of the participant; 10 cm-1 if it is not set, null (None) for no bound.
    """
    return _config.get("templates", {}).get(key, {}).get("max_match_distance", MAX_MATCH_DISTANCE_CM1)


def get_neon_exclude(_config, key):
    """Neon reference lines (nm) left out of the calibration, "neon_exclude" of the participant;
    passed to ramanchada2 as exclude_lines (None: no lines left out)."""
    return _config.get("templates", {}).get(key, {}).get("neon_exclude") or None


def get_skip_reason(_config, key, step="calibration"):
    """Why a participant is left out: "skip": {"all": reason} or {"calibration": reason}.

    One optical path is left out with "skip": {"optical_paths": {"OP3": reason}}.

    Returns None if the step is not skipped.
    """
    skip = _config.get("templates", {}).get(key, {}).get("skip", {})
    return skip.get("all") or skip.get(step)


def get_intensity_standard(_config, key, optical_path):
    """Certificate id of the preferred intensity standard, None if there is no preference.

    "intensity_standard": "NIST785_SRM2241" or, for one optical path,
    "intensity_standard": {"optical_paths": {"OP4": "NIST785_SRM2241"}}.
    """
    preferred = _config.get("templates", {}).get(key, {}).get("intensity_standard")
    if isinstance(preferred, dict):
        return preferred.get("optical_paths", {}).get(optical_path)
    return preferred


def get_intensity_fit(_config, key, optical_path):
    """How the measured intensity standard is fitted, model_method of YCalibrationComponent.

    "intensity_fit": "log" or, for one optical path, {"optical_paths": {"OP3": "log"}}.
    "certificate" (the equation of the certificate) if not set.
    """
    fit = _config.get("templates", {}).get(key, {}).get("intensity_fit")
    if isinstance(fit, dict):
        fit = fit.get("optical_paths", {}).get(optical_path)
    if fit not in (None, "certificate", "log"):
        raise ValueError(f"{key} {optical_path}: intensity_fit is {fit!r}, expected 'certificate' or 'log'")
    return fit or "certificate"


def get_figure_sample(_config, key):
    """Sample in the figure of the intensity calibration, "figure_sample" of the participant, or next to
    "templates" for all: {"tag": "CAL", "zoom": [250, 800]}. {} if not set, see plot_intensity_calibration.
    """
    sample = _config.get("templates", {}).get(key, {}).get("figure_sample", _config.get("figure_sample", {}))
    zoom = sample.get("zoom")
    if zoom is not None and not (isinstance(zoom, list) and len(zoom) == 2 and zoom[0] < zoom[1]):
        raise ValueError(f"{key}: zoom of figure_sample is {zoom!r}, expected [from, to] in cm-1 or null")
    return sample


def get_config_fitkw(_config, key, tag="ne"):
    return _config.get("templates", {}).get(key, {}).get("fit_kw", {}).get(tag, {'profile': 'Gaussian', 'vary_baseline': False})

def find_peaks(spe_test, profile="Gaussian", find_kw=None, vary_baseline=False, prominence_coeff=3):
    if find_kw is None:
        find_kw = {"wlen": 200, "width": 1, "sharpening" : None}
    find_kw["prominence"] = spe_test.y_noise_MAD() * prominence_coeff
    cand = spe_test.find_peak_multipeak(**find_kw)
    fit_kw = {}
    return spe_test.fit_peak_multimodel(profile=profile,
                                        candidates=cand,
                                        **fit_kw,
                                        no_fit=False,
                                        bound_centers_to_group=True,
                                        vary_baseline=vary_baseline), cand


def relative_path(path, root):
    """Path as shown in reports: relative to the data root (config_root), '/'-separated.

    Anything that is not under ``root`` (or not a path) is returned unchanged.
    """
    if path is None or (isinstance(path, float) and np.isnan(path)):
        return path
    try:
        return os.path.relpath(str(path), str(root)).replace("\\", "/") if os.path.isabs(str(path)) else path
    except ValueError:  # different drive
        return path


# full path of Windows: everything up to the last separator, with single or doubled backslashes
FULL_PATH = re.compile(r"(?<![A-Za-z0-9+/])[A-Z]:(?:\\+|/(?!/))(?:[^\s\\/:*?\"'<>|&,;]+(?:\\+|/))*")


def without_local_paths(text, roots=()):
    """Paths relative to the given folders; of other full paths only the file name stays."""
    # in the code of a report each \\\\ of a path is a coloured element of its own
    text = re.sub(r'</span><span class="se">(\\\\)</span><span class="s[12]">', lambda m: m[1], text)
    for root in sorted({str(r) for r in roots if r}, key=len, reverse=True):
        parts = [re.escape(p) for p in re.split(r"[\\/]+", root) if p]
        start = "/" if root.startswith("/") else ""
        pattern = start + r"(?:\\+|/)".join(parts)
        text = re.sub(pattern + r"(?:\\+|/)", "", text, flags=re.I)
        text = re.sub(pattern + r"(?![\w.-])", ".", text, flags=re.I)  # the folder itself
    return FULL_PATH.sub("", text)


def paths_relative_to_root(df, root, columns=("file_name", "background_file", "file")):
    """Copy of ``df`` with the path columns relative to ``root``, for display only."""
    shown = df.copy()
    for col in columns:
        if col in shown.columns:
            shown[col] = shown[col].map(lambda p: relative_path(p, root))
    return shown


def table_for_excel(df, root):
    """Copy of ``df`` for a workbook: paths relative to ``root``, also those in the history of the spectra."""
    shown = paths_relative_to_root(df, root)
    if "spectrum" in shown.columns:
        shown["spectrum"] = [without_local_paths(str(s), [root]) if hasattr(s, "x") else s for s in shown["spectrum"]]
    return shown


def plot_fit(fitres, ax, name="Si fit", **kwargs):
    """Plot fitted peaks and name the profile that was really fitted in the label of the line.

    Returns the labelled line, None if nothing was fitted. The caller draws the legend.
    """
    before = len(ax.lines)
    fitres.plot(ax=ax, **kwargs)
    lines = ax.lines[before:]
    if len(lines) == 0:
        return None
    profiles = {type(component).__name__.removesuffix("Model")
                for group in fitres if len(group.params) > 0
                for component in group.components if component.prefix != "bl_"}
    lines[0].set_label(f"{name} ({', '.join(sorted(profiles))})")
    return lines[0]


def plot_si_peak(spe_sil, spe_sil_calibrated, fitres= None, ax=None):
    if ax is None:
        fig, ax1 = plt.subplots(1, 1, figsize=(15, 3.4), layout="constrained")
    else:
        ax1 = ax    
    fit_line = None
    df = None if fitres is None else fitres.to_dataframe_peaks()
    if df is not None and df.empty:  # no peak above the prominence, or too few points to fit
        logger.warning("No Si peak found (see prominence_coeff and find_kw), only the spectra are plotted")
    elif df is not None:
        df = df.sort_values(by="height", ascending=False)
        main_peak = df.iloc[0]
        # the peak maximum: "position" of Pearson4, "center" of the other profiles
        position = main_peak["position"] if "position" in df.columns else main_peak["center"]
        label = "Si peak {:.3f} cm⁻¹".format(position)
        if "skew" in df.columns:  # Pearson4: asymmetry of the fitted peak
            skew_err = main_peak.get("skew_stderr")  # None if the fit gives no errors
            label += ", skew {:.2f} ± {:.2f}".format(main_peak["skew"], np.nan if skew_err is None else skew_err)
        ax1.axvline(x=position, color=COLORS["reference"], linestyle=':', linewidth=1.2, label=label)
        ax_res = ax1.twinx()
        ax_res.grid(False)
        ax_res.spines["right"].set_visible(True)
        fit_line = plot_fit(fitres, ax_res, color=COLORS["neutral"])

    spe_sil.plot(label="Si original", ax=ax1, color=COLORS["measured"])
    spe_sil_calibrated.plot(ax=ax1, label="Si calibrated", color=COLORS["calibrated"])
    ax1.set_xlabel('Raman shift / cm⁻¹')
    ax1.set_ylabel("Intensity / a.u.")
    ax1.set_xlim(520-50,520+50)
    # ax1.set_xlim(300, max(spe_sil.x))
    ax1.axvline(x=520.45, color=COLORS["fit"], linestyle='--', linewidth=1.0, label="Reference 520.45 cm⁻¹")
    handles, _ = ax1.get_legend_handles_labels()
    if fit_line is not None:  # drawn on the second axis
        handles.append(fit_line)
    ax1.legend(handles=handles, loc="upper left")


def plot_biclustering(pairwise_distances, identifiers, title='original',ax=None):
    
    # Perform biclustering
    model = SpectralBiclustering(n_clusters=(3, 3), method='log', random_state=0)
    model.fit(pairwise_distances)
    
    # Reorder the rows and columns based on the clustering
    fit_data = pairwise_distances[np.argsort(model.row_labels_)]
    fit_data = fit_data[:, np.argsort(model.column_labels_)]

    cax = ax.imshow(fit_data, cmap='YlGnBu', interpolation='nearest', vmin=0, vmax=1)
    ax.grid(False)
    plt.colorbar(cax, ax=ax, label='Cosine similarity', shrink=0.85)
    
    # Set ticks and labels
    ax.set_xticks(np.arange(len(identifiers)))
    ax.set_xticklabels(np.array(identifiers)[np.argsort(model.column_labels_)], rotation=90, fontsize=6)
    ax.set_yticks(np.arange(len(identifiers)))
    ax.set_yticklabels(np.array(identifiers)[np.argsort(model.row_labels_)])
    
    # Set title and labels
    #ax.set_title(title)
    ax.set_title("")

    ax.set_xlabel(f'{title} spectra')
    ax.set_ylabel(f'{title} spectra')


def to_camel_case(s: str) -> str:
    parts = s.split('_')
    return parts[0].lower() + ''.join(word.capitalize() for word in parts[1:])


def toc_heading(title, h="h3"):
    display(HTML(f"<{h}>{title}</{h}>"))


def toc(keys, title=None):
    if title is not None:
        toc_heading(title, "h1")
    toc = "<h2>Table of Contents</h2>"
    for index, _entry in enumerate(keys):
        toc += f'<a href="#{_entry}">{index+1}. {_entry}</a><br/>'
    toc += ""
    display(HTML(f'<div id="top">{toc}</div>'))


def toc_anchor(index, key):
    display(HTML(f'<h2 id="{key}">{index+1}. {key}</h2>'))


def toc_entry(key, data, relpath = None):
    if key is None:
        display(HTML(f"<p>{data}</p>"))
    else:
        val = data.get(key, '')
        if relpath is not None:
            val = os.path.relpath(val, relpath)
        display(HTML(f"<p><b>{key.capitalize()}:</b> {val}</p>"))


def toc_link(link, data=None, target='blank', label=None):
    _link = f"<a href='{link}' target='{target}'>{link if data is None else data}</a>"
    if label is None:
        display(HTML(_link))
    else:        
        display(HTML(f"<p><b>{label.capitalize()}:</b> {_link}</p>"))        


def parse_numeric_value(v):
    """Convert values like '45-50' or '45 – 50' (average) and '5000, 2 acc' (total), else NaN."""
    if pd.isna(v):
        return np.nan
    if isinstance(v, (int, float)):
        return float(v)
    v = str(v).strip()
    # Match numeric ranges like 45-50, 45–50, 45 — 50
    match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*[-–—]\s*(\d+(?:\.\d+)?)\s*$", v)
    if match:
        low, high = map(float, match.groups())
        return (low + high) / 2
    # integration time with the number of accumulations
    match = re.match(r"^(\d+(?:\.\d+)?)\s*,\s*(\d+)\s*acc", v)
    if match:
        return float(match.group(1)) * int(match.group(2))
    # Try normal float conversion
    try:
        return float(v)
    except ValueError:
        return np.nan
    

def toc_collapsible(summary="expand", content=""):
    # collapsible table
    html = f"""
    <details>
    <summary><b>{summary}</b></summary>
    {content}
    </details>
    """
    display(HTML(html))


superscripts = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def unicode_unit(unit):
    return unit.translate(superscripts)


def get_xunit(sample, config):
    return config.get("units", {}).get(sample.lower(), "cm-1")


def with_neon_tag(config, neon_tag):
    """Participant configuration where the units and ranges of "neon" apply to the Neon tag of env.yaml."""
    if neon_tag.lower() == "neon":
        return config
    def alias(settings):
        if isinstance(settings, dict) and "neon" in settings:
            return {neon_tag.lower(): settings["neon"], **settings}
        return settings
    trim = config.get("preprocess", {}).get("trim_axes")
    config = {**config, "units": alias(config.get("units", {}))}
    if trim is not None:
        trim = {**trim, "boundaries": alias(trim.get("boundaries"))}
        if "optical_paths" in trim:
            trim["optical_paths"] = {path: alias(value) for path, value in trim["optical_paths"].items()}
        config["preprocess"] = {**config["preprocess"], "trim_axes": trim}
    return config


def get_boundaries(sample, optical_path, config):
    """Range of preprocess/trim_axes for a sample; None: no trimming.

    The optical path's own setting is used if there is one, otherwise "boundaries".
    Either is one range for all samples or a dict of ranges by lower case sample
    name, and then the samples that are not listed are not trimmed.
    """
    trim = config.get("preprocess", {}).get("trim_axes", {})
    boundaries = trim.get("optical_paths", {}).get(optical_path, trim.get("boundaries"))
    return boundaries.get(sample.lower()) if isinstance(boundaries, dict) else boundaries


def trim_axes(row, config):
    """Spectrum of a template row cut to the range set for its sample (cm-1 axes only)."""
    spe = row["spectrum"]
    boundaries = get_boundaries(row["sample"], row["optical_path"], config)
    if boundaries is None or not isinstance(spe, Spectrum) or get_xunit(row["sample"], config) != "cm-1":
        return spe
    return spe.trim_axes(method="x-axis", boundaries=tuple(boundaries))


def plot_spectra_heatmaps(y_original, y_calibrated, wavelength, ids, tag):
    """
    Plots heatmaps of original and calibrated spectra, ensuring labels are readable
    and the layout is not overlapping.

    Args:
        y_original (np.ndarray): 2D array of original spectra (N_spectra x N_wavelengths).
        y_calibrated (np.ndarray): 2D array of calibrated spectra.
        wavelength (np.ndarray): 1D array of wavelength values.
        ids (list or np.ndarray): List of identifiers for each spectrum.
        tag (str): Title tag for the figure.

    Returns the figure.
    """
    n_spectra = y_original.shape[0]
    vmin = min(y_original.min(), y_calibrated.min())
    vmax = max(y_original.max(), y_calibrated.max())

    # 1. Use constrained_layout for robust layout management
    # 2. Increase the figure height calculation for readability
    fig, axes = plt.subplots(
        2, 1,
        figsize=(8, max(5, n_spectra * 0.3)),
        sharex=True, sharey=True,
        constrained_layout=True # Handles spacing for titles/colorbars automatically
    )

    # --- Y-Axis Label Logic (Using Original IDs and Sampling if too dense) ---
    # Only sample the labels if there are more than 30 spectra
    if n_spectra > 30:
        # Determine step size to show approximately 15-20 labels
        step = max(1, n_spectra // 18)
        yticks = np.arange(0.5, n_spectra, step)
        # Use the original IDs for the labels, sampled
        yticklabels = [ids[i] for i in range(0, n_spectra, step)]
        label_fontsize = 6
    else:
        # Show all labels if the dataset is small
        yticks = np.arange(0.5, n_spectra)
        yticklabels = ids
        label_fontsize = 7

    # --- Original spectra heatmap ---
    im0 = axes[0].imshow(
        y_original, aspect='auto', origin='lower',
        extent=[wavelength.min(), wavelength.max(), 0, n_spectra],
        vmin=vmin, vmax=vmax, cmap=SEQUENTIAL_CMAP
    )
    axes[0].set_title("Original Spectra", fontsize=10)
    axes[0].set_ylabel("Spectrum ID")
    axes[0].set_yticks(yticks)
    axes[0].set_yticklabels(yticklabels, fontsize=label_fontsize)

    axes[0].grid(False)
    # --- Calibrated spectra heatmap ---
    im1 = axes[1].imshow(
        y_calibrated, aspect='auto', origin='lower',
        extent=[wavelength.min(), wavelength.max(), 0, n_spectra],
        vmin=vmin, vmax=vmax, cmap=SEQUENTIAL_CMAP
    )
    axes[1].set_title("Calibrated Spectra", fontsize=10)
    axes[1].set_xlabel(f"Raman shift / {unicode_unit('cm-1')}")
    axes[1].set_ylabel("Spectrum ID")
    axes[1].set_yticks(yticks)
    axes[1].set_yticklabels(yticklabels, fontsize=label_fontsize)

    axes[1].grid(False)
    # --- Shared colorbar (Constrained layout handles placement automatically) ---
    # Use fig.colorbar and pass the list of axes.
    # We specify 'shrink' and 'aspect' to control its size relative to the axes.
    cbar = fig.colorbar(im1, ax=axes, orientation='vertical', shrink=0.9, aspect=40)
    cbar.set_label("Intensity / a.u.")

    # --- Overall Title ---
    fig.suptitle(f"{tag}: spectra before and after calibration")

    # The use of 'constrained_layout=True' in plt.subplots() makes the need for
    # manual adjustments like fig.tight_layout() or plt.subplots_adjust() unnecessary
    # and ensures no overlap.
    return fig


def load_calmodel_file(path):
    """Load a calibration model that this pipeline saved as a pickle.

    ramanchada2 after 1.5.0 loads pickles only with allow_pickle=True, an argument that
    1.5.0 does not have. Use this only for the pipeline's own files: loading a pickle can
    run any code its author put in it.
    """
    if "allow_pickle" in inspect.signature(CalibrationModel.from_file).parameters:
        return CalibrationModel.from_file(path, allow_pickle=True)
    return CalibrationModel.from_file(path)


def load_calibration_model(laser_wl, optical_path, calmodel_path):
    logger.info("load_calibration_model")
    pkl_files = [file for file in os.listdir(calmodel_path) if file.endswith(".pkl")]
    for modelfile in pkl_files:
        tags = os.path.basename(modelfile).replace(".pkl", "").split("_")
        if optical_path == tags[2] and laser_wl == int(tags[1]):
            return load_calmodel_file(os.path.join(calmodel_path, modelfile))
    return None


# written by spectraframe_ycalibrate.py next to the models
INTENSITY_STANDARDS_FILE = "intensity_standards.csv"
# value of "overexposed" of the spectra made from repeats by spectraframe_load.py
MERGED = "HDR_MERGE"


def numeric_column(rows, name):
    """Column of the template as numbers, NaN if it is missing or not a number."""
    if name not in rows:
        return pd.Series(np.nan, index=rows.index)
    return rows[name].map(parse_numeric_value).astype(float)


def on_common_axis(spectra):
    """The spectra, resampled to a common grid if their axes differ."""
    spectra = list(spectra)
    x = spectra[0].x
    if all(len(spe.x) == len(x) and np.allclose(spe.x, x) for spe in spectra):
        return [Spectrum(x=x.copy(), y=spe.y.copy()) for spe in spectra]
    x_range = (max(min(spe.x) for spe in spectra), min(max(spe.x) for spe in spectra))
    return [spe.resample_spline_filter(x_range=x_range, xnew_bins=len(x), spline="akima") for spe in spectra]


def mean_spectrum(spectra):
    spectra = on_common_axis(spectra)
    return Spectrum(x=spectra[0].x, y=np.mean([spe.y for spe in spectra], axis=0))


def merge_repeats(rows, saturated=None):
    """One spectrum from repeated measurements of a sample.

    Spectra with the same exposure time (or without one) are averaged. Averages with different
    exposure times are merged (HDR): the longest exposure, and the shorter ones where it is
    saturated. The result has the counts of the longest exposure.

    Args:
        rows: DataFrame with spectrum, integration_time_ms and overexposed
        saturated: the longest exposure is cut at 90 % of its maximum; None: only if it is
            marked as overexposed
    """
    times = numeric_column(rows, "integration_time_ms")
    if times.notna().any():
        rows, times = rows[times.notna()], times[times.notna()]
    if times.nunique() < 2:
        return mean_spectrum(rows["spectrum"])
    times = times.sort_values()
    exposures = times.unique()
    if saturated is None:
        flags = rows.loc[times.index[times == exposures[-1]], "overexposed"].astype(str).str.upper()
        saturated = flags.isin(["YES", "TRUE"]).any()
    means = on_common_axis(mean_spectrum(rows.loc[times.index[times == t], "spectrum"]) for t in exposures)
    ymax = .9 * max(means[-1].y) if saturated else np.inf
    # A constant offset does not grow with the exposure time: shift the shorter exposures so
    # that they agree with the longest one where it is not saturated.
    x, longest, valid = means[-1].x, means[-1].y, means[-1].y <= ymax
    ratio = [t / exposures[-1] for t in exposures]
    means = [Spectrum(x=x, y=spe.y + np.median((longest * r - spe.y)[valid])) for spe, r in zip(means, ratio)]
    hdr = hdr_from_multi_exposure(
        [Spectrum(x=spe.x, y=spe.y, metadata=dict(integration_time_ms=t, yaxis_max=ymax))
         for spe, t in zip(means, exposures)],
        meta_exposure_time="integration_time_ms", meta_ymax="yaxis_max")
    return Spectrum(x=hdr.x, y=hdr.y * exposures[-1])


def same_power(rows, tolerance=.15):
    """Group number of each row: laser powers (mW) that differ by less than the tolerance."""
    power = numeric_column(rows, "laser_power_mW")
    first, groups = [], []
    for p in power:
        for i, q in enumerate(first):
            if (np.isnan(p) and np.isnan(q)) or abs(p - q) <= tolerance * abs(q):
                groups.append(i)
                break
        else:
            first.append(p)
            groups.append(len(first) - 1)
    return pd.Series(groups, index=rows.index)


def power_level(rows):
    """The laser power that identifies a level: %, or mW if there is no %."""
    percent, mw = numeric_column(rows, "laser_power_percent"), numeric_column(rows, "laser_power_mW")
    return percent.map("{:g} %".format).where(percent.notna(), mw.map("{:g} mW".format))


def average_spe(df, tag):
    """The spectrum of a sample: merged by spectraframe_load.py if there are repeats, else the mean of all."""
    rows = df[(df["sample"] == tag) & df["spectrum"].notna()]
    if rows.empty:
        return None
    merged = rows[rows["overexposed"] == MERGED] if "overexposed" in rows else rows[:0]
    if not merged.empty:
        return merged["spectrum"].iloc[0]
    return rows["spectrum"].iloc[0] if len(rows) == 1 else mean_spectrum(rows["spectrum"])


def find_intensity_standards(df, laser_wl, optical_path, certificates):
    """Rows with the measured intensity standards (LED or NIST SRM) for an optical path.

    A standard measured on the same optical path is preferred. If there is none, the
    standard of another optical path with the same laser wavelength and grating is used.
    If a standard was measured several times, the merged spectrum of spectraframe_load.py is used.

    Returns:
        dict of certificate id and row of df
    """
    rows = df[df["laser_wl"] == laser_wl]
    here = rows["optical_path"] == optical_path

    def standards(candidates):
        found = {}
        for cert in certificates:
            match = candidates[candidates["sample"].isin([cert, cert.replace("EL0", "ELO")])]
            if not match.empty:
                found[cert] = match.iloc[0].copy()
                found[cert]["spectrum"] = average_spe(match, match["sample"].iloc[0])
        return found

    own = standards(rows[here])
    if own or not here.any():
        return own
    grating = str(rows.loc[here, "grating"].iloc[0]).strip()
    if grating in ("", "?", "nan", "None"):
        return {}
    return standards(rows[~here & (rows["grating"].astype(str).str.strip() == grating)])


def load_ycalibration_models(laser_wl, optical_path, ycalmodel_path):
    """Models saved by spectraframe_ycalibrate.py; the pipeline uses the first one.

    The first one is the standard marked as used in INTENSITY_STANDARDS_FILE, the
    others follow by name. Without this file all are sorted by name.
    """
    prefix = f"ycalmodel_{laser_wl}_{optical_path}_"
    pkl_files = sorted(glob.glob(os.path.join(ycalmodel_path, f"{prefix}*.pkl")))
    table = os.path.join(ycalmodel_path, INTENSITY_STANDARDS_FILE)
    if os.path.isfile(table):
        df = pd.read_csv(table)
        df = df[(df["laser_wl"] == laser_wl) & (df["optical_path"] == optical_path) & df["used"]]
        used = {f"{prefix}{cert}.pkl" for cert in df["certificate"]}
        pkl_files.sort(key=lambda p: os.path.basename(p) not in used)
    ycalmodels = []
    for pkl_file in pkl_files:
        logger.debug(pkl_file)
        with open(pkl_file, "rb") as f:
            ycalmodels.append(pickle.load(f))
    return ycalmodels


def trim_sample(spe, tag, boundaries=None, si_window=None, silicon=SILICON_TAGS):
    """Spectral range used for a sample: si_window for silicon (see get_si_window; None: the
    default one; silicon: its tags, see silicon_tags), otherwise boundaries (cm-1; None: not cut), which come from the configuration,
    see get_boundaries.

    The silicon window is needed because matching a single reference band to peaks of the whole
    spectrum can pick a far peak; ramanchada2 should gate the candidates by max_distance
    (then this window can go).
    """
    if tag in silicon or tag == "Sil":
        return spe.trim_axes(method='x-axis', boundaries=si_window or get_si_window({}, None, None))
    return spe if boundaries is None else spe.trim_axes(method='x-axis', boundaries=tuple(boundaries))


def calibrate_sample(spe, calmodel, ycalmodel=None, spe_units="cm-1", baseline=True):
    """x-calibration and (with ycalmodel) y-calibration of a trimmed spectrum.

    Shared by calibration_verify.py, spectraframe_ycalibrate.py and twinning.py. Modifies spe.y.

    As in CWA 18133 section 7 the measured intensities, only without pedestal (section 5.3), are
    multiplied by the intensity factor after the x-calibration. The baseline is not part of the
    calibration: it is removed from the results, for the comparison and the peaks.
    baseline=False: it is kept, CWA 18134 removes it later (section 6.3).

    Returns:
        (original, x-calibrated, calibrated) spectra; the last two are the same if there is no ycalmodel.
    """
    def finished(spectrum):
        return spectrum.subtract_baseline_rc1_snip(niter=40) if baseline else spectrum

    # remove pedestal
    spe.y = spe.y - np.min(spe.y)
    # the x-calibration does not change the intensities: the baseline is the same before and after it
    spe_xcalibrated = calmodel.apply_calibration_x(spe, spe_units=spe_units)
    if ycalmodel is None:
        spe_xcalibrated = finished(spe_xcalibrated)
        return finished(spe), spe_xcalibrated, spe_xcalibrated
    certified = ycalmodel.ref.raman_shift
    spe_calibrated = without_zero_ends(ycalmodel.process(spe_xcalibrated.trim_axes(method="x-axis", boundaries=certified)))
    return (finished(spe), finished(spe_xcalibrated).trim_axes(method="x-axis", boundaries=certified),
            finished(spe_calibrated))


def without_zero_ends(spe):
    """Without the points at both ends where the y-calibration has no factor and gives 0.

    They would hold down the baseline next to them.
    """
    measured = np.flatnonzero(spe.y != 0)
    if len(measured) == 0:
        return spe
    keep = slice(measured[0], measured[-1] + 1)
    return Spectrum(x=spe.x[keep], y=spe.y[keep], metadata=spe.meta)


def create_ycal(spe_srm, xcalmodel=None, cert_srm=None, window_length=0):
    if cert_srm is None:
        return None, spe_srm
    srm = spe_srm.trim_axes(method="x-axis", boundaries=cert_srm.raman_shift)
    if xcalmodel is not None:
        srm_calibrated = xcalmodel.apply_calibration_x(srm)
    else:
        srm_calibrated = srm
    if window_length > 0:
        maxy = max(srm_calibrated.y)
        srm_calibrated = srm_calibrated.smoothing_RC1(
            method="savgol", window_length=window_length, polyorder=3)
        srm_calibrated.y = maxy*srm_calibrated.y/max(srm_calibrated.y)
    ycal = YCalibrationComponent(cert_srm.wavelength, srm_calibrated, cert_srm)
    return ycal, srm_calibrated


class RelativePathFilter(logging.Filter):
    """Show absolute paths relative to the given roots (e.g. config_root, the output folder).

    Used only on the report output; the log file keeps the full paths. A path outside all roots
    is shortened to its last component so that no machine-specific folder shows in a report.
    """
    _ABS = re.compile(r"[A-Za-z]:[\\/](?:[^\\/\s'\",;:<>|]+[\\/])*([^\\/\s'\",;:<>|]+)")

    def __init__(self, roots):
        super().__init__()
        variants = []
        for root in roots:
            if not root:
                continue
            root = str(root).rstrip("\\/")
            variants += [root, root.replace("\\", "/"), root.replace("/", "\\")]
        self.roots = sorted(set(variants), key=len, reverse=True)

    def filter(self, record):
        msg = record.getMessage()
        for root in self.roots:
            for sep in ("\\", "/"):
                msg = msg.replace(root + sep, "")
        msg = self._ABS.sub(lambda m: ".../" + m.group(1), msg)
        record.msg, record.args = msg, ()
        return True


def init_logging(log_dir, log_file="vamas_p6.log", level=logging.INFO, console_level=logging.NOTSET,
                 roots=()):
    """Log to a file and to the output of the report; console_level limits only the report.

    Paths in the report output are shown relative to ``roots`` (and to the output folders of
    ``log_dir``); the log file keeps the full paths.
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / log_file

    root = logging.getLogger()

    # HARD reset (critical)
    root.handlers.clear()
    root.setLevel(level)

    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    stream_handler.setLevel(console_level)
    stream_handler.addFilter(RelativePathFilter(list(roots) + [log_dir, log_dir.parent]))

    root.addHandler(file_handler)
    root.addHandler(stream_handler)

    return logging.getLogger(__name__)
