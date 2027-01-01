"""Figures of a task saved as files, with an index, so that other tasks can use them.

The index `figures.csv` says what each picture shows; nobody has to guess it from the file name or
from the position in a report.
"""
import logging
import re
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

INDEX = "figures.csv"
COLUMNS = ["file", "kind", "key", "laser_wl", "optical_path", "sample", "certificate", "mode", "title"]
DPI = 150


class FigureFiles:
    """Folder with the figures of one task.

    Args:
        folder: the "figures" product of the task; None (a pipeline without this product): nothing is saved
        defaults: columns of the index that are the same for all figures, e.g. key="P6_0701"
    """

    def __init__(self, folder, **defaults):
        self.folder = None if folder is None else Path(str(folder))
        self.defaults = defaults
        self.rows = []
        if self.folder is not None:
            self.folder.mkdir(parents=True, exist_ok=True)
            # figures of the last run, only those written by this class
            for name in read_index(self.folder)["file"]:
                (self.folder / name).unlink(missing_ok=True)
            self._write_index()

    def save(self, fig, kind, title="", **columns):
        """Save a figure; call it before plt.show(). A failure is logged, the task goes on."""
        if self.folder is None:
            return None
        row = {**self.defaults, **{k: v for k, v in columns.items() if v is not None}, "kind": kind, "title": title}
        unknown = set(row) - set(COLUMNS)
        if unknown:
            raise ValueError(f"unknown columns {sorted(unknown)}, expected {COLUMNS}")
        parts = [row.get(c) for c in ("key", "laser_wl", "optical_path", "kind", "sample", "certificate", "mode")]
        name = re.sub(r"[^\w.-]+", "-", "_".join(str(p) for p in parts if p is not None)) + ".png"
        if name in [r["file"] for r in self.rows]:
            logger.error(f"{name} is saved already, the second figure is left out")
            return None
        try:
            fig.savefig(self.folder / name, dpi=DPI)
        except Exception as err:
            logger.exception(err)
            return None
        self.rows.append({**row, "file": name})
        self._write_index()
        return name

    def _write_index(self):
        pd.DataFrame(self.rows, columns=COLUMNS).to_csv(self.folder / INDEX, index=False)


def read_index(folder):
    """Index of a folder with figures, empty if there is none."""
    path = Path(str(folder)) / INDEX
    return pd.read_csv(path) if path.is_file() else pd.DataFrame(columns=COLUMNS)
