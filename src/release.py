"""Copy the site with all results (task results_site) to the release folder, as its subfolder `site`.

The previous `site` there is replaced, everything else in the release folder stays as it is.
"""
from pathlib import Path

from IPython.display import HTML, display

import site_builder

# + tags=["parameters"]
product = None
upstream = None
release_folder = None
enable = None
# -

site = Path(upstream["results_site"]["site"])
files = [f for f in site.rglob("*") if f.is_file()]
size = f"{len(files)} files, {sum(f.stat().st_size for f in files) / 1e6:.0f} MB"
about = "<br>".join((site / site_builder.MARKER).read_text(encoding="utf-8").splitlines())

if enable:
    target = site_builder.publish(site, release_folder)
    display(HTML(f"<h3>Released to {target}</h3><p>{size}</p><p>{about}</p>"))
else:
    display(HTML(f"<h3>Nothing copied, release_enable is false</h3><p>{size} ready in {site}</p><p>{about}</p>"))
