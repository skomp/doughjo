"""Makes this folder with the program of 0.1.0. It was run once and is not part of the tests.

    git archive b8caed0 core | tar -x -C /tmp/doughjo-0.1.0
    python3 make.py /tmp/doughjo-0.1.0/core

Only the clock is a made-up one. The bundle is the fixture ``two-ways`` as a release before it
had several workflows: the workflow ``direct``, with another time for ``bake``.
"""

import contextlib
import io
import json
import os
import shutil
import sys
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
WORK = Path("/tmp/doughjo-made-by-0.1.0")
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir()
os.environ.update(HOME=str(WORK), XDG_CONFIG_HOME=str(WORK / "config"),
                  XDG_CACHE_HOME=str(WORK / "cache"), XDG_DATA_HOME=str(WORK / "data"))
sys.path.insert(0, sys.argv[1])
from doughjo import cli, workspace  # noqa: E402

KITCHEN = WORK / "kitchen"
clock = ["10:00"]
workspace.Workspace.now = lambda ws: f"2026-12-30T{clock[0]}:00+01:00"


def raw(*argv, given=None):
    out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(given).encode()))
    with contextlib.redirect_stdout(out), mock.patch.object(sys, "stdin", stdin):
        status = cli.main(["--workspace", str(KITCHEN), *map(str, argv)])
    out.seek(0)
    return status, json.loads(out.read())


def do(*argv, given=None):
    status, answer = raw(*argv, *(() if given is None else ("--input", "-")), given=given)
    assert status == 0, (argv, answer)
    return answer["data"]


def release():
    """The bundle as 0.1.0 knew it."""
    source = WORK / "two-ways"
    shutil.copytree(HERE.parents[1] / "bundles" / "two-ways", source)

    def edit(name, change):
        value = json.loads((source / name).read_text("utf-8"))
        change(value)
        (source / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), "utf-8")

    def manifest(value):
        del value["workflows"], value["references"]
        value.update(schema_version=1, workflow="workflows/direct.json",
                     baseline_recipes=["recipes/quick.json"])
    edit("bundle.json", manifest)
    edit("recipes/quick.json", lambda r: r.pop("workflow", None))
    edit("workflows/direct.json", lambda w: w["steps"][2].update(
        duration_minutes={"min": 8, "max": 12}))
    for name in ("recipes/slow.json", "workflows/overnight.json", "references/school.json"):
        (source / name).unlink()
    (source / "references").rmdir()
    return source


def bake(recipe, statement, overrides=None):
    made = do("plan", "create", "--recipe", recipe, given=overrides)
    do("plan", "approve", made["id"], "--revision", 1, "--statement", statement)
    return made["id"]


source = release()
KITCHEN.mkdir()
(WORK / "catalog.json").write_text(json.dumps({"catalog_version": 1, "bundles": [{
    "id": "two-ways", "title": {"en": "Two ways"}, "version": "0.1.0",
    "source": {"type": "local", "path": str(source)}}]}))
do("workspace", "init", "--language", "en", "--timezone", "Europe/Berlin")
do("catalog", "remove", "builtin")
do("catalog", "add", given={"id": "mine", "source": {
    "type": "file", "path": str(WORK / "catalog.json")}})
do("bundle", "install", "two-ways", "--trust-source", do("bundle", "inspect", "two-ways")["source"])
do("bundle", "select", "two-ways")
do("profile", "update", given={"equipment": {
    "bowl": {"available": True}, "oven": {"available": True, "max_temperature_c": 250},
    "tray": {"available": True, "max_temperature_c": 230}}})

recipe = do("recipe", "get", "quick")
own = {**recipe, "id": "my-quick", "title": "Mine", "derived_from": {"id": "quick", "revision": 1},
       "changes": ["A longer rest"],
       "step_overrides": {"rest": {"duration_minutes": {"min": 45, "max": 50}}}}
del own["revision"]
do("recipe", "create", given=own)
do("recipe", "create", given={**own, "parent_revision": 1, "changes": ["More water"],
                              "hypothesis": "A softer crumb"})

names = {"first": bake("quick", "yes, bake it"), "second": bake("my-quick", "ja, los"),
         "waiting": bake("my-quick", "yes, tomorrow", {"note": "for the guests"}),
         "open": do("plan", "create", "--recipe", "quick", given={"step_overrides": {
             "bake": {"settings": {"temperature_c": 210}},
             "heat-oven": {"settings": {"temperature_c": 210}, "duration_minutes": 20}}})["id"]}

run = do("run", "start", "--plan", names["first"], "--revision", 1, "--at", "now")["run_id"]
for clock[0], step in (("10:10", "mix"), ("10:50", "rest"), ("11:05", "bake")):
    do("run", "advance", run, "--step", step, "--basis", "user_confirmed",
       "--at", "now")
do("run", "finish", run, "--at", "now")
do("review", "save", run, given={
    "target": "a soft crumb", "evaluation": {"crumb": 3}, "cooling_minutes": 40,
    "observations": ["a little dry"], "hypotheses": []})

clock[0] = "14:00"
now = do("run", "start", "--plan", names["second"], "--revision", 1, "--at", "now")["run_id"]
clock[0] = "14:10"
do("run", "advance", now, "--step", "mix", "--basis", "user_confirmed", "--at", "now")
do("run", "event", now, given=[
    {"type": "deviation_proposed", "id": "cooler", "data": {
        "reason": "Browns too fast", "impact": "Takes longer",
        "changes": [{"step_id": "bake", "field": "settings.temperature_c", "to": 210}]}},
    {"type": "deviation_approved", "data": {"proposal_id": "cooler", "statement": "yes"}}])

clock[0] = "14:20"
answers = [[list(argv), *raw(*argv)] for argv in (
    ("recipe", "get", "quick"), ("recipe", "get", "my-quick"),
    ("recipe", "get", "my-quick", "--revision", "1"), ("plan", "list"), ("history", "list"),
    ("history", "compare", run, now), ("review", "show", run),
    *(("run", "status", ident, *more) for ident in (run, now) for more in ((), ("--full",))),
    *(("plan", command, ident, *more) for ident in names.values()
      for command in ("get", "validate") for more in ((), ("--full",), ("--language", "de"))))]
exported = {}
for name, argv in {"recipe": ["recipe", "my-quick"], "run": ["run", run, now],
                   "run-whole": ["run", run, now, "--include-personal"],
                   "review": ["review", run],
                   **{f"plan-{key}": ["plan", ident] for key, ident in names.items()}}.items():
    do("export", *argv, "--to", WORK / name)
    exported[name] = {"argv": argv, "files": {
        p.name: p.read_text("utf-8") for p in sorted((WORK / name).iterdir())}}

for name in ("workspace", "expected.json"):
    shutil.rmtree(HERE / name, ignore_errors=True)
shutil.copytree(KITCHEN / ".doughjo", HERE / "workspace",
                ignore=shutil.ignore_patterns(".gitignore", "lock"))
(HERE / "expected.json").write_text(json.dumps(
    {"clock": clock[0], "plans": names, "finished": run, "running": now, "answers": answers,
     "exported": exported}, ensure_ascii=False) + "\n", "utf-8")
