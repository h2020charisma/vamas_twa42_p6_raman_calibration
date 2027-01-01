"""Products of one pipeline for another: the calibration for the twinning, and both for the site and the release.

Ploomber does not follow dependencies between pipelines, so they are found and checked here. The paths
are read from the pipeline files.
"""
import json
from fnmatch import fnmatch
from pathlib import Path

import yaml

# tasks whose products are in the site
CALIBRATION = ["spectraframe_*", "spectracal_*", "spectrares_*", "spectracaly_*", "spectranexus_*",
               "calibration_verify_*", "calibration_analysis", "resolution_compare", "participants_status", "slides"]
TWINNING = ["twinning_*"]
# tasks of pipeline.yaml whose products the twinning reads
USED_BY_TWINNING = ["spectraframe_*", "spectracal_*", "spectracaly_*"]


def read_pipeline(pipeline, env_file, settings):
    """Products and upstream tasks of all tasks: {task: {"products": {name: path}, "upstream": [task]}}.

    settings: replace those of the env file, except config_output, which has to be the same.
    """
    from ploomber.spec import DAGSpec

    env = yaml.safe_load(Path(env_file).read_text(encoding="utf-8"))
    if Path(env["config_output"]) != Path(settings["config_output"]):
        raise ValueError(f"config_output of {env_file} is {env['config_output']}, not {settings['config_output']}")
    dag = DAGSpec(pipeline, env={**env, **settings}).to_dag()
    dag.render(show_progress=False)
    return {name: {"products": {k: str(v) for k, v in dag[name].product.to_json_serializable().items()},
                   "upstream": list(dag[name].upstream)} for name in dag}


def calibration_of(tasks, keys):
    """The tasks of pipeline.yaml that the twinning of these participants reads."""
    names = [pattern.replace("*", key) for key in dict.fromkeys(keys) for pattern in USED_BY_TWINNING]
    unknown = [name for name in names if name not in tasks]
    if unknown:
        raise ValueError(f"Not in pipeline.yaml: {', '.join(unknown)}. Add the participants to dataset_key and calibration_key of env.yaml")
    return {name: {**tasks[name], "upstream": [u for u in tasks[name]["upstream"] if u in names]} for name in names}


def with_calibration(twinning, calibration):
    """All tasks, those of the twinning with the calibration tasks they read as upstream: the age can be checked."""
    used = [name for name in calibration if any(fnmatch(name, p) for p in USED_BY_TWINNING)]
    return {**calibration, **{name: {**task, "upstream": [*task["upstream"], *used]} if any(fnmatch(name, p) for p in TWINNING)
                              else task for name, task in twinning.items()}}


def select(tasks, patterns):
    """Products as the `upstream` of a Ploomber task: {task: {name: path}}, a pattern has all its tasks."""
    def matching(pattern):
        return {name: task["products"] for name, task in tasks.items() if fnmatch(name, pattern)}
    return {p: matching(p) if "*" in p else tasks[p]["products"] for p in patterns}


def check(tasks, patterns):
    """Missing products, and tasks older than a task they use; two lists of texts."""
    missing, old = {}, []

    def some(names):
        return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")

    def made(name):
        report = Path(tasks[name]["products"]["nb"])
        return report.stat().st_mtime if report.exists() else None

    for name in (n for n in tasks if any(fnmatch(n, p) for p in patterns)):
        for product, path in tasks[name]["products"].items():
            if not Path(path).exists():
                missing.setdefault(product, []).append(name)
        newer = [u for u in tasks[name]["upstream"] if made(name) and made(u) and made(u) > made(name)]
        if newer:
            old.append(f"{name} is older than {some(newer)}")
    return [f"{product} of {some(names)}" for product, names in missing.items()], old


def load(path, pipeline, patterns):
    """What release_check.py found, as `upstream`; None if there is no such pipeline."""
    tasks = json.loads(Path(str(path)).read_text(encoding="utf-8"))[pipeline]
    return tasks and select(tasks, patterns)
