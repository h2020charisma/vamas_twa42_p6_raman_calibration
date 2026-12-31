"""All results as one self-contained folder of static pages.

Takes tables, figures, models and reports of the other tasks as they are; calculates and draws nothing.
The pages are made by site_builder.py from site_templates/.
"""
from pathlib import Path

import pandas as pd
from IPython.display import HTML, display

import site_builder
from utils import init_logging, toc_heading

# + tags=["parameters"]
product = None
upstream = None
title = ""
context = ""
config_root = None
config_output = None
twinning_site = None
# -

logger = init_logging(Path(product["nb"]).parent, "results_site.log")

toc_heading("Results site", "h1")
result = site_builder.build(upstream, product["site"], title, context, twinning_site,
                            roots=[config_root, config_output])
display(HTML(f"<p>{result['pages']} pages, {result['files']} files, {result['megabytes']:.0f} MB. {context}.</p>"))
for message in result["warnings"]:
    logger.warning(message)
if result["warnings"]:
    toc_heading("Missing", "h2")
    display(pd.DataFrame({"message": result["warnings"]}))
