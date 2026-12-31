"""Make the files of this example again, with the command line program and nothing else.

    python3 examples/synthetic-demo/make.py           write them anew
    python3 examples/synthetic-demo/make.py --check   compare a new run with what is here

Nobody baked this. The bundle is the synthetic one from the tests and every answer is made up.
The workspace is made in a fixed place, so that no path of your computer gets into the files.
Ids and times differ from run to run. ``--check`` disregards them.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ID = "boil-and-bake"
PLACE = Path("/tmp/doughjo-synthetic-demo")


class Demo:
    def __init__(self):
        PLACE.mkdir(mode=0o700)  # fails if it is there: it may be somebody else's
        self.work, self.out = PLACE / "baking", PLACE / "out"
        for name in ("baking", "out", "out/status", "home"):
            (PLACE / name).mkdir()
        self.env = {"PATH": os.environ["PATH"], "HOME": str(PLACE / "home"), "LC_ALL": "C.UTF-8",
                    "XDG_CONFIG_HOME": str(PLACE / "home/config"),
                    "XDG_CACHE_HOME": str(PLACE / "home/cache")}

    def do(self, *args, given=None):
        done = subprocess.run([str(ROOT / "bin/doughjo"), *map(str, args)], cwd=self.work,
                              env=self.env, capture_output=True, text=True,
                              input="" if given is None else json.dumps(given))
        if done.returncode:
            raise SystemExit(f"doughjo {' '.join(map(str, args))}: {done.stdout}{done.stderr}")
        return json.loads(done.stdout)["data"]

    def keep(self, name, answer):
        (self.out / name).write_text(json.dumps(answer, indent=2, ensure_ascii=False) + "\n")

    def tell(self, run, *events):
        return self.do("run", "event", run, "--input", "-", given=list(events))

    def make(self):
        self.install()
        plan = self.do("plan", "create", "--recipe", "baseline")["id"]
        self.do("plan", "approve", plan, "--revision", 1, "--input", "-",
                given={"statement": "Synthetic: yes, like this"})
        run = self.do("run", "start", "--plan", plan, "--revision", 1, "--minutes-ago", 100,
                      "--event-id", "demo-start")["run_id"]
        self.bake(run)
        self.review(run)
        self.do("export", "run", run, "--to", self.out / "export")
        shutil.copytree(self.work / ".doughjo", self.out / "workspace",
                        ignore=shutil.ignore_patterns(".gitignore", "lock", ".lock"))
        return self.out

    def install(self):
        # A copy at the fixed place, so that the recorded source names no path of a checkout.
        shutil.copytree(ROOT / "tests/fixtures/bundles" / ID, PLACE / "bundles" / ID)
        listed = {"catalog_version": 1, "bundles": [{
            "id": ID, "title": {"en": "Synthetic"}, "description": {"en": "Not a product"},
            "version": "0.1.0", "subjects": ["synthetic"],
            "source": {"type": "relative", "path": ID}}]}
        (PLACE / "bundles/catalog.json").write_text(json.dumps(listed))
        self.do("workspace", "init", "--language", "en", "--timezone", "Etc/UTC")
        self.do("catalog", "remove", "builtin")
        self.do("catalog", "add", "--input", "-", given={
            "id": "demo", "source": {"type": "file", "path": str(PLACE / "bundles/catalog.json")}})
        source = self.do("bundle", "inspect", ID)["source"]
        self.do("bundle", "install", ID, "--trust-source", source)
        self.do("bundle", "select", ID)
        self.do("profile", "update", "--input", "-", given={
            ID: {"nickname": "Synthetic rings"},
            "equipment": {"oven": {"available": True, "max_temperature_c": 250},
                          "tray": {"available": True, "max_temperature_c": 230},
                          "pot": {"available": True, "max_temperature_c": 200},
                          "bowl": {"available": True}}})

    def bake(self, run):
        done = {"basis": "user_reported"}
        self.tell(run, {"id": "demo-weighed", "type": "observation", "minutes_ago": 95,
                        "data": {"kind": "mass", "value": 798}},
                  {"id": "demo-prepared", "type": "step_completed", "step_id": "prepare",
                   "minutes_ago": 88, "data": done},
                  {"id": "demo-water", "type": "preparation_started", "minutes_ago": 80,
                   "data": {"preparation_id": "heat-water"}},
                  {"id": "demo-oven", "type": "preparation_started", "minutes_ago": 75,
                   "data": {"preparation_id": "heat-oven"}},
                  {"id": "demo-look", "type": "observation", "minutes_ago": 60,
                   "data": {"kind": "note", "note": "Synthetic: grown a little, still firm"}})
        self.keep("status/1-while-it-proves.json", self.do("run", "status"))
        self.tell(run, {"id": "demo-idea", "type": "deviation_proposed", "data": {
            "reason": "Synthetic: browned too fast before", "impact": "Takes a little longer",
            "changes": [{"step_id": "bake", "field": "settings.temperature_c", "to": 210}]}})
        self.tell(run, {"id": "demo-agreed", "type": "deviation_approved", "data": {
            "proposal_id": "demo-idea", "statement": "Synthetic: yes, do that"}})
        self.tell(run, {"id": "demo-proved", "type": "step_completed", "step_id": "prove",
                        "minutes_ago": 45, "data": {"basis": "user_confirmed"}},
                  {"id": "demo-boiled", "type": "step_completed", "step_id": "boil", "data": done})
        # When the boiling ended is not known, so neither is how long it has been baking.
        self.keep("status/2-in-the-oven-at-another-heat.json", self.do("run", "status"))
        self.tell(run, {"id": "demo-baked", "type": "step_completed", "step_id": "bake",
                        "minutes_ago": 22, "data": done},
                  {"id": "demo-cooled", "type": "step_completed", "step_id": "cool",
                   "minutes_ago": 2, "data": done})
        self.do("run", "finish", run, "--at", "now", "--event-id", "demo-end")
        self.keep("status/3-over.json", self.do("run", "status", run))

    def review(self, run):
        self.do("review", "save", run, "--input", "-", given={
            "target": "Synthetic: chewy", "evaluation": {"chew": 2}, "cooling_minutes": 20,
            "observations": ["Synthetic: softer than wanted"],
            "masses": {"cooled_g": 650, "cooled_cohort": "all eight"},
            "hypotheses": [{"statement": "Synthetic: boiled too briefly", "confidence": "low",
                            "support": ["soft"], "alternatives": ["baked too briefly"]}],
            "next_experiment": {"change": "Boil for 60 seconds", "hypothesis": "Chewier",
                                "predicted_effect": "A firmer bite", "judged_by": "Biting"}})
        self.keep("review.json", self.do("review", "show", run))


def plain(text):
    """``text`` without what differs from run to run."""
    text = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?([+-]\d\d:\d\d|Z)", "TIME", text)
    text = re.sub(r"plan-[0-9a-f]{12}", "PLAN", text)
    text = re.sub(r"\d{4}-\d\d-\d\d-\d+", "RUN", text)
    text = re.sub(r"\d{4}-\d\d-\d\d( \d\d:\d\d)?", "DATE", text)
    text = re.sub(r"\b\d\d:\d\d\b", "CLOCK", text)
    text = re.sub(r"(plan\\_digest: )[0-9a-f]{64}", r"\1ID", text)
    text = re.sub(r'("(?:id|plan_digest)": ?")[0-9a-f]{32,64}"', r'\1ID"', text)
    return re.sub(r"\b(\d+)\\?\.\d+(?= min)|(?<=minutes\":)( ?\d+)\.\d+", r"\1\2", text)


def files(root, names):
    return {plain(p.relative_to(root).as_posix()): plain(p.read_text())
            for name in names for p in ([root / name] if (root / name).is_file()
                                        else sorted((root / name).rglob("*"))) if p.is_file()}


def main():
    names = ("workspace", "status", "review.json", "export")
    try:
        out = Demo().make()
        if sys.argv[1:] == ["--check"]:
            old, new = files(HERE, names), files(out, names)
            other = sorted(n for n in old.keys() | new.keys() if old.get(n) != new.get(n))
            print("\n".join(["different:", *other]) if other else f"the same: {len(new)} files")
            return bool(other)
        for name in names:
            if (HERE / name).is_dir():
                shutil.rmtree(HERE / name)
            (shutil.copytree if (out / name).is_dir() else shutil.copy)(out / name, HERE / name)
        return 0
    except FileExistsError as error:
        if error.filename == str(PLACE):
            raise SystemExit(f"{PLACE} exists. Look at it, and remove it if it is a leftover.")
        raise
    finally:
        if "out" in locals():
            shutil.rmtree(PLACE)


if __name__ == "__main__":
    sys.exit(main())
