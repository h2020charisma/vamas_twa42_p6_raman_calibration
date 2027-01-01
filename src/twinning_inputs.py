"""Find the loaded spectra and the calibration made by pipeline.yaml for the twinning.

Stops if products of a participant to twin are missing. Calculates nothing.
"""
import json
from pathlib import Path

import release_inputs
from utils import init_logging, toc_heading

# + tags=["parameters"]
product = None
upstream = None
settings = None
reference_key = None
twinned_keys = None
started = None
# -

logger = init_logging(Path(product["nb"]).parent, "calibration_products.log")

toc_heading("Calibration used by the twinning", "h1")
toc_heading(f"{started}, {settings}", "p")
references = [reference_key] if isinstance(reference_key, str) else list(reference_key)
calibration = release_inputs.calibration_of(
    release_inputs.read_pipeline("pipeline.yaml", "env.yaml", settings), [*references, *twinned_keys])
missing, old = release_inputs.check(calibration, release_inputs.USED_BY_TWINNING)
if missing:
    raise RuntimeError("Results of the calibration are missing, run pipeline.yaml first. " + "; ".join(missing))
if old:
    logger.warning("pipeline.yaml, older than the results they use: " + "; ".join(old))
    toc_heading("Older than the results they use: " + "; ".join(old), "p")

Path(product["products"]).write_text(json.dumps({"calibration": calibration}, indent=1), encoding="utf-8")
