"""Static pages with all results of one pipeline run (pipeline.release.yaml).

The folder is self-contained: every link is relative and leads to a file in it, and nothing is loaded
from the internet. `check_links` verifies this after each build.
"""
import os
import re
import shutil
import subprocess
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from urllib.parse import unquote

import pandas as pd
import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup

from figure_files import read_index
from utils import without_local_paths

TEMPLATES = Path(__file__).parent / "site_templates"
CAPTIONS = yaml.safe_load((TEMPLATES / "captions.yaml").read_text(encoding="utf-8"))  # text of a figure by its kind
NAV = [("Instruments", "index.html"), ("Comparison", "comparison.html"), ("Reports and files", "reports.html")]
BACK = Markup("<!-- calibration results -->")  # in the twinning pages, `build` puts the link to its own site here
MARKER = "site.txt"  # a folder without it was not made here and is not emptied
REPOSITORIES = {"pipeline": "https://github.com/h2020charisma/vamas_twa42_p6_raman_calibration",
                "ramanchada2": "https://github.com/h2020charisma/ramanchada2"}
STATUS_ID = ["Participant", "Laser, nm", "Optical path"]

# reports of a participant: task, file name in the site, name shown
REPORTS = [("spectraframe", "load", "Loaded spectra"), ("spectracal", "wavenumber", "Wavenumber calibration"),
           ("spectracaly", "intensity", "Relative intensity calibration"),
           ("spectrares", "resolution", "Resolution"), ("spectranexus", "nexus", "NeXus export")]
# figures of an optical path in the order of the page: heading, kinds
FIGURES = {"Wavenumber calibration": ["neon", "laser_zeroing", "silicon", "samples_x"],
           "Relative intensity calibration": ["intensity", "intensity_standards"],
           "Samples before and after the calibration": ["samples"], "Resolution": ["resolution"]}
FOLDED = {"laser_zeroing", "silicon", "samples_x"}
ASSESSMENT = [("calibration_verify_*", "Comparison of the calibrated spectra"),
              ("calibration_analysis", "Analysis of the peak errors"),
              ("resolution_compare", "Resolution of all instruments"),
              ("participants_status", "Status of the data"), ("slides", "Slides, statistics")]
COMPARISON = [("lasers", "Do the lasers agree after the intensity correction?"),
              ("similarity", "Similarity of the spectra"), ("peak_errors", "Peak errors"),
              ("peak_stability", "Error of each reference peak"), ("resolution_bars", "Spectral resolution"),
              ("resolution_curves", "Resolution curves"), ("sped_sres", "Spectral distribution and resolution"),
              ("heatmap", "All spectra"), ("spectra", "Each spectrum")]


def number_of(key):
    """P6_0701 before P6_01001: participant number, then instrument."""
    digits = re.sub(r"\D", "", str(key).split("_")[-1])
    return (int(digits[:-2] or 0), int(digits[-2:] or 0), str(key))


def clean(value):
    """Text of a table cell: empty for missing values, 532 and not 532.0."""
    if value is None or pd.isna(value):
        return ""
    if isinstance(value, float):
        return f"{value:.0f}" if value.is_integer() or abs(value) >= 1000 else f"{value:.3g}"
    return str(value)


def git_version(folder):
    """Commit of the code in this folder, with "-dirty" for local changes; empty if unknown."""
    try:
        return subprocess.run(["git", "-C", str(folder), "describe", "--always", "--dirty", "--exclude", "*"],
                              capture_output=True, text=True, check=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def versions():
    import ramanchada2
    return {"pipeline": git_version(Path(__file__).parent),
            "ramanchada2": f"{version('ramanchada2')} {git_version(Path(ramanchada2.__file__).parent)}".strip()}


def without_scripts_from_internet(html):
    """nbconvert loads require.js and MathJax from a CDN; the reports have neither widgets nor formulas."""
    return re.sub(r'<script[^>]*\ssrc="https?://[^"]*"[^>]*>\s*</script>', "", html)


def publish(site, folder):
    """Replace the folder `site` in the release folder by this one; nothing else there is touched."""
    source, target = Path(str(site)), Path(str(folder)) / "site"
    if not (source / MARKER).is_file():
        raise ValueError(f"{source} is not a site made by build")
    if target.is_dir() and any(target.iterdir()) and not (target / MARKER).is_file():
        raise ValueError(f"{target} has files that are not from a release, it is not overwritten")
    if target.is_dir():
        shutil.rmtree(target)
    shutil.copytree(source, target)
    return target


def check_links(folder):
    """Links that lead to no file of the folder, and pages, scripts or images loaded from elsewhere."""
    folder, problems = Path(folder).resolve(), []
    for page in sorted(folder.rglob("*.html")):
        text = re.sub(r"base64,[^\"')]*", "", page.read_text(encoding="utf-8"))
        text = re.sub(r"(<script\b[^>]*>).*?</script>", r"\1", text, flags=re.S)  # code is not a link
        for tag, name, link in re.findall(r"<(\w+)\b[^>]*?\s(src|href)=[\"']([^\"']*)[\"']", text):
            where = f"{page.relative_to(folder).as_posix()}: {link}"
            if link.startswith(("data:", "#", "mailto:")) or not link:
                continue
            if re.match(r"(https?:)?//", link):
                if tag != "a":  # an ordinary link to another site is fine
                    problems.append(f"loaded from the internet, {where}")
                continue
            target = (page.parent / unquote(re.split(r"[?#]", link)[0])).resolve()
            if not target.is_relative_to(folder) or not target.exists():
                problems.append(f"no such file, {where}")
    return problems


class Site:
    def __init__(self, upstream, folder, title, context, nav=NAV, roots=(), back=""):
        code = Path(__file__).parent
        self.roots = [*roots, code]
        for root in filter(None, roots):  # some reports show the path from the folder of the code
            if Path(root).anchor.lower() == code.anchor.lower():
                self.roots.append(os.path.relpath(root, code))
        self.upstream, self.folder, self.warnings = upstream, Path(str(folder)), []
        self.env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=True, undefined=StrictUndefined,
                               trim_blocks=True, lstrip_blocks=True)
        self.env.filters["clean"] = clean
        self.common = {"title": title, "nav": nav, "context": context, "versions": versions(), "repositories": REPOSITORIES, "back": back,
                       "date": f"{datetime.now():%Y-%m-%d %H:%M}"}

    def prepare(self):
        if self.folder.is_dir() and any(self.folder.iterdir()):
            if not (self.folder / MARKER).is_file():
                raise ValueError(f"{self.folder} has files that are not from this task, it is not overwritten")
            for item in self.folder.iterdir():
                shutil.rmtree(item) if item.is_dir() else item.unlink()
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / MARKER).write_text(
            "\n".join([self.common["title"], self.common["date"], self.common["context"],
                       *(f"{k} {v}" for k, v in self.common["versions"].items())]) + "\n", encoding="utf-8")
        shutil.copytree(TEMPLATES / "assets", self.folder / "assets")

    def products(self, task, key=None):
        """Products of a task, {} if the participant has none."""
        if key is None:
            return self.upstream[task]
        return (self.upstream[f"{task}_*"] or {}).get(f"{task}_{key}") or {}

    def copy(self, source, target):
        """Copy a file; returns its path in the site, None if there is no such file."""
        source, path = Path(str(source)), self.folder / target
        if not source.is_file():
            self.warnings.append(f"{source.name} is missing, not in the site ({target})")
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix in (".html", ".csv", ".json"):
            with open(source, encoding="utf-8", newline="") as f:
                text = without_local_paths(f.read(), self.roots)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(without_scripts_from_internet(text) if path.suffix == ".html" else text)
        else:
            shutil.copy2(source, path)
        return target

    def figures(self, products, target):
        """Copy the figures of a task; returns its index with the paths in the site."""
        folder = products.get("figures")
        index = read_index(folder) if folder is not None else read_index("")
        index["path"] = [self.copy(Path(str(folder)) / name, f"{target}/{name}") for name in index["file"]]
        return index[index["path"].notna()].astype({"laser_wl": "Float64"})

    def page(self, template, target, **values):
        path = self.folder / target
        path.parent.mkdir(parents=True, exist_ok=True)
        root = "../" * target.count("/")
        path.write_text(self.env.get_template(template).render(root=root, **self.common, **values), encoding="utf-8")

    def finish(self):
        """Check the links; returns the number of pages and files, the size and the warnings."""
        self.warnings += check_links(self.folder)
        everything = [f for f in self.folder.rglob("*") if f.is_file()]
        return {"pages": sum(f.suffix == ".html" for f in everything), "files": len(everything),
                "megabytes": sum(f.stat().st_size for f in everything) / 1e6, "warnings": self.warnings}

    def instrument(self, key, tables, verified):
        """Page of one participant, with its figures, reports and files."""
        figures = pd.concat([self.figures(self.products(task, key), f"figures/{key}")
                             for task in ("spectracal", "spectracaly", "spectrares")]
                            + [verified[verified["key"] == key]], ignore_index=True)
        standards = self.products("spectracaly", key).get("ycalmodels")
        standards = Path(str(standards)) / "intensity_standards.csv" if standards else None
        standards = pd.read_csv(standards) if standards and standards.is_file() else None
        reports = []
        for task, name, shown in REPORTS:
            nb = self.products(task, key).get("nb")
            path = nb and self.copy(nb, f"reports/{key}/{name}{Path(str(nb)).suffix}")
            if path:
                reports.append((shown, path))
        paths = []
        for row in tables["Status"][tables["Status"]["Participant"] == key].to_dict("records"):
            laser, optical_path = row["Laser, nm"], row["Optical path"]
            mine = figures[(figures["laser_wl"] == laser) & (figures["optical_path"] == optical_path)]
            paths.append({"status": row, "numbers": self.row(tables["Numbers"], row), "samples": self.row(tables["Samples"], row),
                          "snr": self.row(tables["Signal to noise"], row),
                          "figures": self.sections(mine, standards, laser, optical_path),
                          "files": self.downloads(key, laser, optical_path)})
        notes = tables["Notes"][tables["Notes"]["Participant"] == key]["Notes"]
        self.page("instrument.html", f"instruments/{key}.html", key=key, paths=paths, reports=reports,
                  notes=[clean(n) for n in notes if clean(n)])

    @staticmethod
    def row(table, status):
        """The values of this optical path in another table of the status task."""
        same = table[(table["Participant"] == status["Participant"]) & (table["Optical path"] == status["Optical path"])
                     & (table["Laser, nm"] == status["Laser, nm"])]
        skip = {*STATUS_ID, "Provider"}
        return {} if same.empty else {k: clean(v) for k, v in same.iloc[0].items() if k not in skip and clean(v)}

    @staticmethod
    def sections(figures, standards, laser, optical_path):
        """Figures of an optical path under their headings; standards that are not used are marked."""
        used = set()
        if standards is not None:
            same = (standards["laser_wl"] == laser) & (standards["optical_path"] == optical_path) & standards["used"]
            used = set(standards.loc[same, "certificate"])
        sections = {heading: [] for heading in FIGURES}
        for heading, kind in ((h, k) for h, kinds in FIGURES.items() for k in kinds):
            rows = figures[figures["kind"] == kind].to_dict("records")
            if kind == "samples":  # those after both corrections, if there are any
                rows = sorted(rows, key=lambda r: r["mode"] != "xy")[:1]
            rows.sort(key=lambda r: r["certificate"] not in used)
            for r in rows:
                caption = r["title"]
                if kind == "intensity":
                    caption += f", {r['certificate']}: " + ("used" if r["certificate"] in used else "measured, not used")
                sections[heading].append({"path": r["path"], "caption": caption, "text": CAPTIONS[kind],
                                          "folded": kind in FOLDED})
        return {heading: found for heading, found in sections.items() if found}

    def downloads(self, key, laser, optical_path):
        """Calibration of this optical path in portable formats; pickles are not published."""
        if pd.isna(laser):
            return []
        name = f"{laser:.0f}_{optical_path}"
        found = []
        for task, product, patterns in (
                ("spectracal", "calmodels", [f"calmodel_{name}.json", f"calmodel_{name}_cwa.*"]),
                ("spectracaly", "ycalmodels", [f"ycalmodel_{name}_*_cwa.*"]),
                ("spectranexus", "nexus", [f"*_{name}_*.nxs"])):
            folder = self.products(task, key).get(product)
            for pattern in patterns if folder else []:
                found += [f for f in sorted(Path(str(folder)).glob(pattern)) if f.suffix in (".json", ".csv", ".nxs")]
        return [(f.name, self.copy(f, f"downloads/{key}/{f.name}")) for f in found]

    def comparison(self, verified):
        """Figures and reports of all participants together."""
        figures = pd.concat([verified[verified["key"].isna()]]
                            + [self.figures(self.products(task), "figures/comparison")
                               for task in ("calibration_analysis", "resolution_compare")], ignore_index=True)
        sections = []
        for kind, heading in COMPARISON:
            rows = figures[figures["kind"] == kind]
            if kind == "similarity":  # the figure of xy has the x-calibrated spectra too
                rows = rows[(rows["mode"] == "xy") | ~rows["sample"].isin(rows.loc[rows["mode"] == "xy", "sample"])]
            rows = rows.to_dict("records")
            if rows:
                sections.append({"id": kind, "heading": heading, "figures": [
                    {"path": r["path"], "text": CAPTIONS[kind], "folded": kind in ("heatmap", "spectra"),
                     "size": {"similarity": "tall", "peak_errors": "full"}.get(kind, ""),
                     "heading": "" if kind in ("heatmap", "spectra") else clean(r["sample"]),
                     "caption": ", ".join(p for p in (clean(r["sample"]), r["title"],
                                                      "" if pd.isna(r["laser_wl"]) else f"{r['laser_wl']:.0f} nm") if p)}
                    for r in rows]})
        self.page("comparison.html", "comparison.html", sections=sections)

    def assessment(self):
        """Reports and tables of the whole study; returns them for the page with the reports."""
        reports = []
        for task, shown in ASSESSMENT:
            tasks = self.upstream[task].items() if task.endswith("*") else [(task, self.upstream[task])]
            for name, products in tasks:
                suffix = f" ({name.split('_')[-1]})" if task.endswith("*") else ""
                nb = Path(str(products["nb"]))
                reports.append((shown + suffix, self.copy(nb, f"reports/assessment/{name}{nb.suffix}")))
        slides = self.upstream["slides"]
        for product, shown in (("deck", "Slides"), ("poster", "Poster")):
            source = Path(str(slides[product]))
            reports.append((shown, self.copy(source, f"reports/assessment/{source.name}")))
        for figure in sorted((Path(str(slides["deck"])).parent / "figures").glob("*.png")):
            self.copy(figure, f"reports/assessment/figures/{figure.name}")
        tables = []
        for task, product, shown in (("participants_status", "data", "Status, samples and numbers of all instruments"),
                                     ("calibration_analysis", "matched_peaks", "Matched peaks of all instruments"),
                                     ("resolution_compare", "summary", "Resolution of all instruments"),
                                     ("resolution_compare", "envelope", "Common resolution of all instruments"),
                                     ("slides", "stats", "Statistics quoted in the slides")):
            source = Path(str(self.upstream[task][product]))
            tables.append((shown, self.copy(source, f"downloads/{source.name}")))
        return [r for r in reports if r[1]], [t for t in tables if t[1]]


def build(upstream, folder, title, context, twinning=None, roots=()):
    """Make the site; returns the number of pages and files, the size and the warnings.

    twinning: folder of the site made by `build_twinning`. If it is there, it is copied and linked from the table.
    roots: folders of the data and the results; paths in the reports are shown relative to them.
    """
    has_twinning = twinning is not None and (Path(str(twinning)) / MARKER).is_file()
    nav = [*NAV, ("Twinning", "twinning/index.html")] if has_twinning else NAV
    site = Site(upstream, folder, title, context, nav=nav, roots=roots)
    tables = pd.read_excel(str(upstream["participants_status"]["data"]), sheet_name=None)
    site.prepare()
    verified = pd.concat([site.figures(products, "figures/comparison")
                          for products in upstream["calibration_verify_*"].values()], ignore_index=True)
    if has_twinning:
        copied = site.folder / "twinning"
        shutil.copytree(twinning, copied)
        for page in [copied / "index.html", *(copied / "pairs").glob("*.html")]:
            link = "../" * len(page.relative_to(site.folder).parts[:-1]) + "index.html"
            text = page.read_text(encoding="utf-8").replace(BACK, f'<a href="{link}">Calibration results</a> ')
            page.write_text(text, encoding="utf-8")
    status = tables["Status"]
    keys = sorted(status["Participant"].unique(), key=number_of)
    for key in keys:
        site.instrument(key, tables, verified)
    site.comparison(verified)
    reports, files = site.assessment()
    site.page("reports.html", "reports.html", reports=reports, tables=files,
              instruments=[(k, sorted(p.name for p in (site.folder / "reports" / k).glob("*"))) for k in keys])
    numbers = tables["Numbers"].drop(columns=["Provider"])
    rows = status.merge(numbers, on=STATUS_ID, how="left").to_dict("records")
    site.page("index.html", "index.html", twinning=has_twinning, rows=sorted(rows, key=lambda r: number_of(r["Participant"])),
              lasers=[clean(x) for x in sorted(status["Laser, nm"].dropna().unique())],
              states=list(status["Overall"].dropna().unique()))
    return site.finish()


# figures of a pair in the order of the page: end of the file name, caption, as in twinning.py
PAIR_FIGURES = [("evaluation", "Laser power regression lines and verification: intensities of the twinned instrument "
                 "multiplied by the CF on the line of the reference, and Q_HI (as CWA 18134 Figure 8 c)"),
                ("spectra", "Spectra before and after applying the CF (as CWA 18134 Figure 8 a, b)"),
                ("baseline", "Calibrated spectra before and after the baseline removal (as CWA 18134 Figure 7)")]
PAIR = ["reference_key", "twinned_key", "laser_wl", "optical_path_ref", "optical_path_twin"]
MODES = {"xy": "x and y calibrated, as CWA 18134 requires", "x": "only x calibrated, for comparison"}


def stem_of(row):
    """Name of a pair, the start of its figure names in twinning.py."""
    return (f"{row['reference_key']}__{row['twinned_key']}_wl{row['laser_wl']:.0f}"
            f"_{row['optical_path_ref']}_{row['optical_path_twin']}")


def pair_mode(site, row, mode, products, sheets):
    """Figures and tables of a pair for one mode; a pair that is not twinned has only the reason."""
    figures, tables = [], []
    if pd.notna(row["CF"]):  # older figures of the pair may still be in the folder
        def mine(sheet):
            table = sheets[sheet]
            return table[(table[PAIR] == [row[c] for c in PAIR]).all(axis=1)] if set(PAIR) <= set(table) else table[:0]

        samples = mine("harmonized_samples")
        kinds = PAIR_FIGURES + [(tag, f"{tag} before and after applying the CF (CWA 18134 section 7)")
                                for tag in (samples["sample"].unique() if "sample" in samples else [])]
        for kind, caption in kinds:
            name = f"{stem_of(row)}_{kind}.png"
            path = site.copy(Path(str(products["plots"])) / name, f"figures/{mode}/{name}")
            if path:
                figures.append({"path": path, "caption": caption, "folded": False,
                                "text": CAPTIONS.get(f"twinning_{kind}", CAPTIONS["twinning_sample"])})
        for heading, table in (("Q_HI at each laser power", mine("qhi_by_power")), ("Other samples", samples)):
            if len(table):
                tables.append((heading, table.drop(columns=PAIR)))
    return {"mode": mode, "heading": MODES[mode], "row": row, "figures": figures, "tables": tables}


def build_twinning(upstream, folder, title, context, roots=()):
    """Make the site of the twinning (CWA 18134) from the products of twinning.py; returns the same as `build`.

    upstream: None if there is no twinning, then the folder stays empty and `build` does not link it.
    """
    site = Site(upstream, folder, title, context, nav=[("Pairs", "index.html")], roots=roots, back=BACK)
    site.prepare()
    if upstream is None:
        (site.folder / MARKER).unlink()
        shutil.rmtree(site.folder / "assets")
        return {"pages": 0, "files": 0, "megabytes": 0, "warnings": ["no twinning"]}
    products = {mode: upstream["twinning_*"][f"twinning_{mode}"] for mode in MODES}
    sheets = {mode: pd.read_excel(str(p["results_xlsx"]), sheet_name=None) for mode, p in products.items()}
    rows, others = sheets["xy"]["summary"], sheets["x"]["summary"].to_dict("records")
    index = []
    for row in rows.to_dict("records"):
        other = next((o for o in others if all(clean(o[c]) == clean(row[c]) for c in PAIR)), None)
        page = None
        if pd.notna(row["CF"]) or (other and pd.notna(other["CF"])):
            page = f"pairs/{stem_of(row)}.html"
            site.page("pair.html", page, pair=row, modes=[
                pair_mode(site, r, mode, products[mode], sheets[mode]) for mode, r in (("xy", row), ("x", other)) if r])
        index.append({**row, "page": page, "Q_HI_x": other["Q_HI_mean"] if other else None})
    files = []
    for mode, p in products.items():
        for product, shown in (("nb", "full report"), ("results_xlsx", "tables, Excel"), ("results", "summary, CSV")):
            source = Path(str(p[product]))
            path = site.copy(source, f"{'reports' if product == 'nb' else 'downloads'}/twinning_{mode}{source.suffix}")
            if path:
                files.append((f"{MODES[mode]}: {shown}", path))
    index.sort(key=lambda r: (number_of(r["twinned_key"]), clean(r["laser_wl"]), clean(r["optical_path_twin"])))
    site.page("twinning.html", "index.html", rows=index, files=files,
              lasers=[clean(float(x)) for x in sorted(rows["laser_wl"].dropna().unique())],
              states=sorted(rows["verdict"].dropna().unique()))
    return site.finish()
