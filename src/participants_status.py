"""Table of the data of all participants: what is good, what is bad, what is missing.

Reads the products of the load, calibration and resolution tasks, calibrates nothing.
"""
import glob
import logging
import os.path
import traceback
from datetime import datetime
from html import escape
from pathlib import Path

import pandas as pd
from IPython.display import HTML, display
from ramanchada2.protocols.calibration.ycalibration import CertificatesDict

import status_utils
from utils import get_skip_reason, init_logging, load_config, toc_heading

# + tags=["parameters"]
product = None
upstream = None
config_templates = None
config_root = None
dataset_key = None
calibration_key = None
max_error = 1.0
context = ""
neon_tag = "Neon"
si_tag = "S0B"
pst_tag = "PST"
apap_tag = "APAP"
calcite_tag = "CAL"
tips_tag = "TiPS_PS"
ti_tag = "TiPS_Ti"
# -

logger = init_logging(Path(product["nb"]).parent, "participants_status.log", console_level=logging.WARNING, roots=[config_root])
_config = load_config(os.path.join(config_root, config_templates), si_tag)
sample_tags = {"Neon": neon_tag, "S0B": si_tag, "PST": pst_tag, "APAP": apap_tag, "CAL": calcite_tag,
               "TiPS_PS": tips_tag, "TiPS_Ti": ti_tag}
titles = status_utils.sample_titles(sample_tags)
certificates = CertificatesDict()


def products_of(task, key):
    """Products of a task for a participant, None if it is not calibrated."""
    return (upstream[f"{task}_*"] or {}).get(f"{task}_{key}") if key in calibration_key else None


def read_csv(products, name):
    path = None if products is None else str(products[name])
    return pd.read_csv(path) if path and os.path.isfile(path) else None


def select(df, optical_path, laser_wl):
    if df is None:
        return None
    return df[(df["optical_path"] == optical_path) & (df["laser_wl"] == laser_wl)]


rows, notes = [], []
for key in dataset_key:
    if get_skip_reason(_config, key, "all"):
        continue
    df = pd.read_hdf(str(upstream["spectraframe_*"][f"spectraframe_{key}"]["h5"]), key="templates_read")
    df = status_utils.standard_tags(df, sample_tags)
    xcal, ycal, res = (products_of(t, key) for t in ("spectracal", "spectracaly", "spectrares"))
    matched, summary = read_csv(xcal, "matched_peaks"), read_csv(res, "summary")
    calmodels = None if xcal is None else str(xcal["calmodels"])
    ycalmodels = None if ycal is None else str(ycal["ycalmodels"])
    calmodels, ycalmodels = (p if p and os.path.isdir(p) else None for p in (calmodels, ycalmodels))
    if matched is not None:
        matched = matched[matched["before_after"] == "2.Ne_clbr"]
    for (optical_path, laser_wl), _ in df.groupby(["optical_path", "laser_wl"]):
        certs = (list(certificates.get_certificates(wavelength=int(laser_wl)))
                 if str(int(laser_wl)) in certificates.config_certs else [])
        resolution = select(summary, optical_path, laser_wl)
        try:
            row = status_utils.optical_path_status(
                df, laser_wl, optical_path, certs, calmodels, ycalmodels,
                None if resolution is None or resolution.empty else resolution.iloc[0],
                select(matched, optical_path, laser_wl), status_utils.units_of(_config, key, sample_tags), float(max_error),
                get_skip_reason(_config, key),
                _config["templates"][key].get("relative_laser_power", False), titles)
            rows.append({"key": key, **row})
        except Exception:
            logger.error(f"{key} {laser_wl} {optical_path}")
            traceback.print_exc()
            raise
    models = glob.glob(os.path.join(calmodels, "*.pkl")) if calmodels else []
    notes.append({"key": key, "provider": df["provider"].iloc[0],
                  "calibrated on": f"{datetime.fromtimestamp(max(map(os.path.getmtime, models))):%Y-%m-%d}" if models else "",
                  "notes": _config["templates"][key].get("notes", "")})

status = status_utils.mark_supporting(pd.DataFrame(rows))
# entries skipped as a whole are only in the notes, they are not data of another participant
skipped = {k: r for k in _config["templates"] if (r := get_skip_reason(_config, k, "all"))}
unused = [{"key": k, "overall": status_utils.NOT_USED, "problems": "in the configuration, but not in dataset_key"}
          for k in _config["templates"] if k not in dataset_key and k not in skipped]
unused += [{"key": k, "optical_path": path, "overall": status_utils.NOT_USED, "problems": reason,
            "needed_calibration": "the correct files of this optical path"}
           for k in dataset_key
           for path, reason in _config["templates"][k].get("skip", {}).get("optical_paths", {}).items()]
status = pd.concat([status, pd.DataFrame(unused)], ignore_index=True) if unused else status
notes += [{"key": u["key"], "notes": _config["templates"][u["key"]].get("notes", "")}
          for u in unused if u["key"] not in dataset_key]
notes += [{"key": k, "notes": f"Skipped: {r}. " + _config["templates"][k].get("notes", "")} for k, r in skipped.items()]
order = [status_utils.GOOD, status_utils.REMARKS, status_utils.NOT_CALIBRATED, status_utils.SUPPORTING, status_utils.NOT_USED]
status["_order"] = status["overall"].map(order.index)
status["_number"] = status["key"].str.extract(r"_(\d+)")[0].map(lambda n: (int(n[:-2]), int(n[-2:])))
status = status.sort_values(["_number", "key", "optical_path"]).reset_index(drop=True)
status["laser_wl"] = status["laser_wl"].astype("Int64")

ID = {"key": "Participant", "provider": "Provider", "laser_wl": "Laser, nm", "optical_path": "Optical path"}
summary_table = status[[*ID, "instrument", "overall", "wavenumber", "intensity", "resolution_state",
                        "twinning", "good", "problems", "needed_calibration", "needed_twinning"]].rename(columns={
                            **ID, "instrument": "Instrument", "overall": "Overall", "wavenumber": "Wavenumber",
                            "intensity": "Intensity", "resolution_state": "Resolution", "good": "What is good",
                            "problems": "Problems", "twinning": "Twinning", "needed_calibration": "Needed for calibration (CWA 18133)",
                            "needed_twinning": "Needed for twinning (CWA 18134)"})
samples_table = status[[*ID, *status_utils.SAMPLES]].rename(columns={**ID, **titles})
samples_table["Intensity standard"] = status.get("intensity_standard", pd.Series(dtype=str)).fillna("-")
snr_table = status[[*ID]].rename(columns=ID)
for sample in status_utils.SAMPLES:
    snr_table[titles[sample]] = status.get(f"snr_{sample}")
NUMBERS = {"error_before": "Mean peak error before, cm-1", "error_after": "Mean peak error after, cm-1",
           "neon_error_nm": "Median Ne error after, nm", "neon_width_nm": "Widest Ne line, nm", "resolution": "Spectral resolution, cm-1",
           "pst_ratio_before": f"{pst_tag} 1602/1001 before", "pst_ratio_after": f"{pst_tag} 1602/1001 corrected"}
numbers_table = status[[*ID, "grating"]].rename(columns={**ID, "grating": "Grating"})
for column, title in NUMBERS.items():
    numbers_table[title] = pd.to_numeric(status[column]).round(3) if column in status else None
notes_table = pd.DataFrame(notes).rename(columns={"key": "Participant", "provider": "Provider",
                                                  "calibrated on": "Calibrated on", "notes": "Notes"})

files_table = pd.DataFrame([(k, p, f) for k, p, files in zip(status["key"], status["optical_path"], status["files"])
                            if isinstance(files, list) for f in files],
                           columns=["Participant", "Optical path", "File in the template, not found"])

COLOURS = {
    **dict.fromkeys([status_utils.GOOD, status_utils.READY, "good", "within CWA limit", "yes"], "#d5efd8"),
    **dict.fromkeys([status_utils.REMARKS, status_utils.USABLE, status_utils.NOT_READY, "not verified", "not valid", "outside CWA limit", "no background"], "#fdeeba"),
    **dict.fromkeys([status_utils.NOT_CALIBRATED, "not calibrated", "poor", "no standard", "-"], "#f8d0cb"),
    **dict.fromkeys([status_utils.SUPPORTING, status_utils.NOT_USED, status_utils.NOT_POSSIBLE, "no certificate", "not available"], "#e8e8e8")}


def snr_colour(value):
    """CWA 18133 Table 3: at least 8, ideally more than 100."""
    if value < status_utils.SNR_MIN:
        return "#f8d0cb"
    return "#d5efd8" if value >= status_utils.SNR_IDEAL else "#fdeeba"


def colour(value, is_snr=False):
    if isinstance(value, str):
        return COLOURS.get(value, "transparent")
    return snr_colour(value) if is_snr and isinstance(value, float) and pd.notna(value) else "transparent"


def show(table):
    head = "".join(f"<th>{escape(str(c))}</th>" for c in table.columns)
    body = ""
    is_snr = table is snr_table
    for values in table.itertuples(index=False):
        body += "<tr>" + "".join(
            f'<td style="background:{colour(v, is_snr)}">'
            f'{"" if pd.isna(v) else escape(str(v))}</td>' for v in values) + "</tr>"
    display(HTML("<style>.status{border-collapse:collapse;font-size:12px}.status th,.status td{border:1px solid #bbb;"
                 "padding:4px 6px;text-align:left!important;vertical-align:top;white-space:normal}"
                 ".status th{background:#eee}</style>"
                 f'<table class="status"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'))


toc_heading("Status of the participants' data", "h1")
display(HTML(f"<p>{escape(context)}. {status["key"].nunique()} data sets, {status["laser_wl"].notna().sum()} combinations of laser and "
             "optical path: " + ", ".join(f"{(status['overall'] == s).sum()} {s.lower()}" for s in order) + ".</p>"))
display(HTML(
    f"<p><b>Good</b>: the mean error of the {escape(', '.join(titles[s] for s in ('CAL', 'PST', 'APAP', 'S0B', 'S0N')))} peaks after calibration is at most "
    f"{float(max_error):g} cm⁻¹ (a limit chosen for this table, not one of the standard), the intensity correction works, the "
    "Ne lines are narrower than the CWA 18133 limit (0.8 nm), the signal to noise is above 8 and nothing is needed for the calibration. <b>Usable, with remarks</b>: calibrated, see the problems and "
    f"what is needed. <b>Not calibrated</b>: no {escape(neon_tag)} or {escape(si_tag)}, or the calibration failed. <b>Calibration spectra only</b>: "
    "the samples are measured and calibrated on another optical path. <b>Not used</b>: left out on purpose.</p>"
    f"<p><b>Twinning</b> does not count for the overall state. <b>Data complete</b>: {escape(ti_tag)} at {status_utils.MIN_POWERS} or more laser powers with "
    "background, power in mW and exposure time, and both calibrations work. <b>Usable, with remarks</b>: can be twinned with what is "
    f"there, without background or with only {status_utils.MIN_USABLE_POWERS} laser powers. The powers may differ between instruments.</p>"))
show(summary_table)
toc_heading("Samples", "h2")
show(samples_table)
toc_heading("Signal to noise", "h2")
display(HTML("<p>(S - B) / N as in Table 3 of CWA 18133: height of the main peak above its base, divided by the standard deviation "
             "of the noise between 1800 and 2600 cm⁻¹, where the samples have no peaks. For Neon, and for spectra that end below "
             "this region, the noise is estimated from the differences of neighbouring points. The CWA requires more than 8 and "
             "recommends more than 100. The value is for the spectrum used in the calibration (for Neon and TiPS the best one); weaker peaks have less.</p>"))
show(snr_table)
toc_heading("Numbers", "h2")
show(numbers_table)
toc_heading("Files named in the template that are not in the data folder", "h2")
show(files_table)
toc_heading("Notes", "h2")
show(notes_table)

with pd.ExcelWriter(product["data"], engine="openpyxl") as writer:
    from openpyxl.styles import Alignment, Font, PatternFill
    for name, table in {"Status": summary_table, "Samples": samples_table, "Signal to noise": snr_table, "Numbers": numbers_table,
                        "Missing files": files_table, "Notes": notes_table}.items():
        table.to_excel(writer, sheet_name=name, index=False)
        sheet = writer.sheets[name]
        sheet.freeze_panes = "E2" if "Laser, nm" in table else "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for column in sheet.columns:
            longest = max(len(str(c.value or "")) for c in column)
            sheet.column_dimensions[column[0].column_letter].width = min(max(longest + 2, 9), 50 if name != "Notes" else 110)
            for cell in column:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if cell.row == 1:
                    cell.font = Font(bold=True)
                elif cell.value in COLOURS:
                    cell.fill = PatternFill("solid", fgColor=COLOURS[cell.value].strip("#"))
                elif table is snr_table and cell.column > len(ID) and isinstance(cell.value, (int, float)):
                    cell.fill = PatternFill("solid", fgColor=snr_colour(cell.value).strip("#"))
