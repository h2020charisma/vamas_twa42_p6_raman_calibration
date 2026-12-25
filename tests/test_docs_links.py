"""Documentation link regression tests — no data, milliseconds.

The docs pages under docs/ existed but nothing linked them, so a reader following
README.md never reached them. These tests keep the entry points linked and keep
relative links from rotting when files move.
"""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
NOTEBOOK = ROOT / "examples" / "notebook" / "calibration_resolution_minimal.ipynb"

LOCAL_LINK = re.compile(r"\]\((?!https?:|#)([^)#\s]+)")


def _tracked_docs():
    """Only files under version control.

    docs/ also holds untracked local notes (poster drafts, one-off CLI notes).
    A committed test must not fail or pass differently because of them.
    """
    out = subprocess.run(["git", "ls-files", "docs"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    return sorted(ROOT / line for line in out.splitlines() if line.endswith(".md"))


def _markdown_files():
    return [README, *_tracked_docs()]


def _broken_links(path):
    text = path.read_text(encoding="utf-8")
    return [target for target in LOCAL_LINK.findall(text)
            if not (path.parent / target).exists()]


def test_readme_links_the_minimal_example():
    text = README.read_text(encoding="utf-8")
    assert "docs/minimal_example.md" in text, (
        "README must link docs/minimal_example.md — it is the entry point for new users")


def test_readme_links_the_worked_example_notebook():
    text = README.read_text(encoding="utf-8")
    assert NOTEBOOK.name in text, (
        f"README must link {NOTEBOOK.name} so the worked example is discoverable")


def test_the_linked_notebook_exists():
    assert NOTEBOOK.is_file(), f"missing worked example: {NOTEBOOK}"
    assert NOTEBOOK.stat().st_size > 1000, "worked example looks empty"


def test_docs_reference_pages_are_all_linked_from_readme():
    """A docs page nobody links is invisible; the protocol docs were exactly that."""
    text = README.read_text(encoding="utf-8")
    not_linked = [p.name for p in _tracked_docs() if p.name not in text]
    assert not not_linked, f"docs pages not linked from README: {not_linked}"


def test_all_local_markdown_links_resolve():
    broken = {str(p.relative_to(ROOT)): _broken_links(p) for p in _markdown_files()}
    broken = {name: links for name, links in broken.items() if links}
    assert not broken, f"broken local links (file -> targets): {broken}"
