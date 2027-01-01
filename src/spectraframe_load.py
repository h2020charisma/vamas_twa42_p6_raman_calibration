from utils import (
    read_template, load_config, is_in_skip, 
    get_config_excludecols, get_config_intensity_units, intensity_to_counts,
    metadata_cleanup, load_spectrum, load_spectrum_df,
    unicode_unit, get_xunit, trim_axes, numeric_column,
    check_files, merge_repeats, same_power, power_level, with_neon_tag, MERGED
)
from IPython.display import display, HTML
import os.path
from pathlib import Path
import matplotlib.pyplot as plt
from plot_style import panel_figsize, COLORS, xaxis_label, legend_below
import pandas as pd
from utils import (
    toc, toc_anchor, relative_path, paths_relative_to_root, table_for_excel, toc_entry, toc_link, toc_heading, toc_collapsible
    )
import numpy as np


# + tags=["parameters"]
product = None
config_templates = None
config_root = None
key = None
neon_tag = "Neon"
# -


import warnings
warnings.filterwarnings(
    "ignore",
    category=UserWarning,
    module="openpyxl.worksheet._reader"
)
warnings.filterwarnings("ignore", category=pd.errors.PerformanceWarning)

_config = load_config(os.path.join(config_root, config_templates))
print(key, _config["templates"].keys())

Path(os.path.dirname(product["h5"])).mkdir(parents=True, exist_ok=True)

entry = with_neon_tag(_config["templates"][key], neon_tag)
toc_heading(key, "h1")

entry

_path_excel = os.path.join(config_root, entry["template"])
df = read_template(_path_excel, path_spectra=os.path.join(config_root, entry["path"]), subfolders=entry.get("subfolders", {}))
df = metadata_cleanup(df)
skip_files = entry.get("skip_files", [])

toc_heading("Check of the file names", "h2")
file_problems, unlisted_files = check_files(df, os.path.join(config_root, entry["path"]), skip_files)
not_found = file_problems["problem"].str.contains("not found").sum()
toc_heading(f"{len(df)} rows in the template, {not_found} with a file that is not found, "
            f"{(file_problems['similar_file'] != '').sum()} of them with a similar name in the folder (mistyped?); "
            f"{len(file_problems) - not_found} rows to check for another reason; "
            f"{len(unlisted_files)} files of the same types are not in the template.", "p")
if len(file_problems):
    display(HTML(file_problems.to_html(index=False)))
if unlisted_files:
    toc_collapsible("Files not in the template", pd.DataFrame({"file": [relative_path(f, config_root) for f in unlisted_files]}).to_html(index=False))

if skip_files:
    toc_heading(f"Files not used: {skip_files}", "p")
    df = df[~df["file_name"].map(os.path.basename).isin(skip_files)].reset_index(drop=True)

for skip_path, reason in entry.get("skip", {}).get("optical_paths", {}).items():
    toc_heading(f"{skip_path} not used: {reason}", "p")
    df = df[df["optical_path"] != skip_path].reset_index(drop=True)

df["source"] = str(entry)

# this likely will need to be configurable
exclude_cols = get_config_excludecols(_config, key)

print(exclude_cols)

# Get columns to group by
start_col = 'optical_path'  # specify the column you want to start grouping with
groupby_cols = [start_col] + [col for col in df.columns if col not in exclude_cols and col != start_col]

print(groupby_cols)

df["background_file"] = None

grouped_df = df.groupby(groupby_cols, dropna=False)

# figure out background files

for group_keys, sample_data in grouped_df:
    toc_collapsible(f"{sample_data.shape} {group_keys[0]} {group_keys[1]}", paths_relative_to_root(sample_data, config_root).to_html(index=False) + f"<p>{group_keys}</p>")    

    try:
        _spe = sample_data.apply(load_spectrum_df, axis=1)
    except Exception as err:
        print(err)
        continue
    fig, ax = plt.subplots(1, 1, figsize=(15, 3.4), layout="constrained")
    ax.set_title("{} {}".format(group_keys[0], group_keys[1]))
    x_unit = get_xunit(sample_data["sample"].unique()[0], entry)
    sample_data["spectrum"] = _spe
    try:
        sample_data.apply(lambda row: None if row["spectrum"] is None else row["spectrum"].plot(
            ax=ax, label="{} {} {}".format(
                os.path.basename(row["file_name"]), 
                row["background"],
                "" if row["overexposed"] == "NO" else "overexp")),
            axis=1)
        
        ax.set_xlabel(xaxis_label(x_unit))
        ax.set_ylabel("Intensity / a.u.")
        legend_below(fig, [ax])  # below the plot, so the spectra keep the full width
        #plt.xlabel(f"Wavenumber ({unicode_unit(unit)})")
    except Exception as err:
        print(err)
    display(fig)   # Forces Jupyter to render figure immediately
    plt.close(fig) # optional cleanup        
    if sample_data.shape[0] < 2:
        continue
    background_only_file = sample_data.loc[sample_data["background"] == "BACKGROUND_ONLY", "file_name"]
    if not background_only_file.empty:
        if sample_data[sample_data["background"] == "BACKGROUND_NOT_SUBTRACTED"].empty:
            print("No rows found with 'BACKGROUND_NOT_SUBTRACTED'.")
        else:
            # Assign the first "Background_Only" file_name to rows where background is "Background_Not_Subtracted"
            df.loc[
                (df["file_name"].isin(sample_data["file_name"])) &
                (df["background"] == "BACKGROUND_NOT_SUBTRACTED"), 
                "background_file"
            ] = background_only_file.iloc[0]

            print(relative_path(background_only_file.iloc[0], config_root))
    else:
        print("No rows found with 'BACKGROUND_ONLY'.")

df.to_hdf(product["h5"], key='templates_read', mode='w')
table_for_excel(df, config_root).to_excel(product["xlsx"], sheet_name='templates_read', index=False)    

df_bkg_subtracted = df.loc[df["background"] == "BACKGROUND_SUBTRACTED"]
for index, row in df_bkg_subtracted.iterrows():
    spe = load_spectrum(row["file_name"])
    df.loc[df["file_name"] == row["file_name"], "spectrum"] = spe

df_bkg_notsubtracted = df.loc[df["background"] == "BACKGROUND_NOT_SUBTRACTED"]

toc_heading("Load, plot , substract background", "h2")
toc_heading("Each row is assigned a background file","p")

root = Path(config_root)
new_rows = []
for index, row in df_bkg_notsubtracted.iterrows():
    if row["background_file"] is None:
        continue
    toc_collapsible(f"{row['sample']} ({row['optical_path']}) : {Path(row['file_name']).relative_to(root)}",
                    Path(row["background_file"]).relative_to(root))
    fig, (ax, tax) = plt.subplots(2, 1, figsize=(15, 4.4), sharex=True, layout="constrained")
    ax.set_title(os.path.basename(row["file_name"]))
    ax.set_ylabel("Intensity / a.u.")
    tax.set_ylabel("Background / a.u.")

    new_row = row.copy()
    if os.path.isfile(row["background_file"]):
        spe_bkg = load_spectrum(row["background_file"])
        spe_bkg.plot(label="BACKGROUND_ONLY", ax=tax, linestyle='-', linewidth=0.8, color=COLORS["measured"])
        spe_bkg_nospikes = spe_bkg.recover_spikes()
        spe_bkg_nospikes.plot(label="Background_only_nospikes", ax=tax, linestyle='--', linewidth=0.8, color=COLORS["calibrated"])
    else:
        spe_bkg_nospikes = None
    if not os.path.isfile(row["file_name"]):
        print("⚠️ File not found: {}".format(relative_path(row["file_name"], config_root)))
        ax.title.set_text("⚠️ File not found: {}".format(os.path.basename(row["file_name"]))) 
        continue
    spe = load_spectrum(row["file_name"])
    spe.plot(label="not subtracted", ax=ax, linewidth=1.0, color=COLORS["measured"])    

    new_spe = spe if is_in_skip(_config, key, filename=os.path.basename(row["background_file"])) or spe_bkg_nospikes is None else spe - spe_bkg_nospikes
    
    # new_spe.y[new_spe.y < 0] = 0
    # remove pedestal
    if min(new_spe.y)>0:
        # remove pedestal
        new_spe.y = new_spe.y - np.min(new_spe.y)

    # new_spe = new_spe.recover_spikes()

    new_row["spectrum"] = new_spe
    new_spe.plot(label="background subtracted", ax=ax, linestyle='--', linewidth=1.0, color=COLORS["calibrated"])
    tax.set_xlabel(xaxis_label(get_xunit(row['sample'], entry)))
    legend_below(fig, [ax, tax], ncol=4)
    new_row["background"] = "BACKGROUND_SUBTRACTED"
    new_rows.append(new_row)
    display(fig)
    plt.close(fig)

if new_rows:  # Only concatenate if there are new rows to add
    new_df = pd.DataFrame(new_rows)  # Convert list of rows to DataFrame
    df = pd.concat([df, new_df], ignore_index=True)  # Append all at once

# After the background subtraction, because a background may have another integration time
if get_config_intensity_units(_config, key) == "cps" and "spectrum" in df.columns:
    toc_heading("Intensity converted from counts per second to counts", "p")
    df["spectrum"] = df.apply(intensity_to_counts, axis=1)

if "trim_axes" in entry.get("preprocess", {}) and "spectrum" in df.columns:
    toc_heading(f"Spectra trimmed: {entry['preprocess']['trim_axes']}", "p")
    df["spectrum"] = df.apply(trim_axes, axis=1, config=entry)

df.to_hdf(product["h5"], key='templates_read', mode='w')
table_for_excel(df, config_root).to_excel(product["xlsx"], sheet_name='templates_read', index=False)    

toc_heading("Merge of repeated spectra", "h2")
toc_heading("One spectrum of each sample measured several times (same laser, optical path and laser power): "
            "the mean of spectra with the same exposure time, and an HDR merge of different exposure times. "
            "The next steps use it instead of the single spectra. "
            "Of TiPS only replicates with the same exposure time are averaged, twinning needs the exposures.", "p")

df_repeats = df.loc[df["background"] == "BACKGROUND_SUBTRACTED"] if entry.get("merge_repeats", True) else df[:0]
merged_rows = []
for (laser_wl, optical_path, sample), rows in df_repeats.groupby(["laser_wl", "optical_path", "sample"], dropna=False):
    rows = rows[rows["spectrum"].map(lambda spe: hasattr(spe, "x"))]
    if str(sample).lower().startswith("tips"):
        rows = rows[~rows["overexposed"].astype(str).str.upper().isin(["YES", "TRUE"])]
        groups = rows.groupby([power_level(rows), same_power(rows), numeric_column(rows, "integration_time_ms")])
    elif str(sample).upper().startswith((neon_tag.upper(), "LED", "NIR")):
        groups = [(None, rows)]  # lamps: the laser is off, its power in the template has no meaning
    else:
        groups = rows.groupby(same_power(rows))
    for _, op_data in groups:
        if len(op_data) < 2:
            continue
        merged = merge_repeats(op_data, saturated=True if sample == neon_tag else None)
        times = numeric_column(op_data, "integration_time_ms")
        merged_row = op_data.loc[times.idxmax() if times.notna().any() else op_data.index[0]].copy()
        merged_row["spectrum"] = merged
        merged_row["overexposed"] = MERGED
        power = numeric_column(op_data, "laser_power_mW")
        if power.notna().any():
            merged_row["laser_power_mW"] = power.mean()
        merged_rows.append(merged_row)

        fig, axes = plt.subplots(2, 1, figsize=(15, 5.6), sharex=True, layout="constrained")
        axes[0].set_title(f"{key} [{laser_wl}nm] {optical_path} {sample}: {len(op_data)} spectra")
        for time, spe in zip(times, op_data["spectrum"]):
            spe.plot(ax=axes[0], fmt='--', linewidth=0.8, label=f"{time:g} ms")
        merged.plot(ax=axes[1], color=COLORS["reference"], linewidth=0.8, label='merged')
        for _ax in axes:
            _ax.set_ylabel("Intensity / a.u.")
        axes[1].set_xlabel(xaxis_label(get_xunit(sample, entry)))
        legend_below(fig, list(axes), ncol=5)
        display(fig)
        plt.close(fig)

if merged_rows:
    print(f"{len(merged_rows)} merged spectra added")
    df = pd.concat([df, pd.DataFrame(merged_rows)], ignore_index=True)
    df.to_hdf(product["h5"], key='templates_read', mode='w')
    table_for_excel(df, config_root).to_excel(product["xlsx"], sheet_name='templates_read', index=False)
