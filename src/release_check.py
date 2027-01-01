"""Find the products of pipeline.yaml and pipeline.twinning.yaml and check that the site can be made of them.

Stops if products are missing or if the twinning is older than the calibration it uses.
"""
import json
from pathlib import Path

import pandas as pd
from IPython.display import display

import release_inputs
from utils import init_logging, toc_heading

# + tags=["parameters"]
product = None
upstream = None
settings = None
started = None
# -

logger = init_logging(Path(product["nb"]).parent, "release_check.log")

toc_heading("Results for the site", "h1")
toc_heading(f"{started}, {settings}", "p")
calibration = release_inputs.read_pipeline("pipeline.yaml", "env.yaml", settings)
twinning = None
if Path("env.twinning.yaml").is_file():
    twinning = release_inputs.read_pipeline("pipeline.twinning.yaml", "env.twinning.yaml", settings)
else:
    logger.warning("no env.twinning.yaml, the site is made without the twinning")

stop = []
for pipeline, tasks, patterns in (("pipeline.yaml", calibration, release_inputs.CALIBRATION),
                                  ("pipeline.twinning.yaml", twinning and release_inputs.with_calibration(twinning, calibration),
                                   release_inputs.TWINNING)):
    if tasks is None:
        continue
    missing, old = release_inputs.check(tasks, patterns)
    for heading, found in (("missing", missing), ("older than the results they use", old)):
        toc_heading(f"{pipeline}, {heading}: {len(found) or 'none'}", "h2")
        if found:
            display(pd.DataFrame({"found": found}))
    if missing:
        stop.append(f"Products are missing, run {pipeline} first. " + "; ".join(missing))
    if old and pipeline == "pipeline.twinning.yaml":
        stop.append(f"The twinning is older than the calibration, run {pipeline} again. " + "; ".join(old))
    elif old:
        logger.warning(f"{pipeline}: " + "; ".join(old))
if stop:
    raise RuntimeError("\n".join(["The site is not made.", *stop]))

Path(product["products"]).write_text(json.dumps({"calibration": calibration, "twinning": twinning}, indent=1), encoding="utf-8")
