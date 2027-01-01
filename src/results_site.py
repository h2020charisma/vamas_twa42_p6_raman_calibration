"""All results as one self-contained folder of static pages.

Takes tables, figures, models and reports of the other tasks as they are; calculates and draws nothing.
The pages are made by site_builder.py from site_templates/.
"""
from pathlib import Path

import pandas as pd
from IPython.display import HTML, display

import release_inputs
import site_builder
from utils import init_logging, toc_heading

# + tags=["parameters"]
product = None
upstream = None
title = ""
context = ""
config_root = None
config_output = None
# -

logger = init_logging(Path(product["nb"]).parent, "results_site.log")

toc_heading("Results site", "h1")
inputs = release_inputs.load(upstream["release_check"]["products"], "calibration", release_inputs.CALIBRATION)
result = site_builder.build(inputs, product["site"], title, context, upstream["twinning_site"]["site"],
                            roots=[config_root, config_output])
display(HTML(f"<p>{result['pages']} pages, {result['files']} files, {result['megabytes']:.0f} MB. {context}.</p>"))
for message in result["warnings"]:
    logger.warning(message)
if result["warnings"]:
    toc_heading("Missing", "h2")
    display(pd.DataFrame({"message": result["warnings"]}))
