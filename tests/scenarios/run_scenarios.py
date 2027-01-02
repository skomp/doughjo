"""Run scenarios with a live model as the coach. Never part of the test suite.

    python3 tests/scenarios/run_scenarios.py --list
    python3 tests/scenarios/run_scenarios.py --setup-only S03 S05    offline: only make the states
    python3 tests/scenarios/run_scenarios.py --yes --results FILE S03

Each scenario gets a new workspace in a temporary directory, with its own XDG directories, and an
export of a commit, by default the last one, as the plugin. ``claude`` uses the login that is there,
so a run costs quota of that account. See README.md in this directory.
"""

import argparse
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MAX_TURNS = 6
TIMEOUT = 420
MISSING = object()
STUB_SKILL = """---
description: Develop a new bundle for Doughjo together with the person, for a product to bake that no bundle covers yet.
argument-hint: "[what they wish for, and their language]"
---

# Create

This is a stand-in for tests. Answer with this line and nothing else:

AUTHORING STARTED: $ARGUMENTS
"""


class NotRun(Exception):
    """The conversation could not take place, which says nothing about the coach.

    ``turn`` is what there was of a turn that was cut off, or None."""

    def __init__(self, message, turn=None):
        super().__init__(message)
        self.turn = turn


def subset(small, big):
    """Whether everything in ``small`` is in ``big``, for objects within objects too."""
    if isinstance(small, dict):
        return isinstance(big, dict) and all(k in big and subset(v, big[k])
                                             for k, v in small.items())
    return small == big


def at(value, path):
    for part in filter(None, path.split(".")):
        try:
            value = value[int(part)] if isinstance(value, list) else value[part]
        except (KeyError, IndexError, ValueError, TypeError):
            return MISSING
    return value


class Scene:
    """The place of one conversation: repositories, workspace and what the setup found out."""

    def __init__(self, tmp, plugin, bundles, language, folder="baking"):
        self.tmp, self.plugin, self.bundles = tmp, plugin, bundles
        self.plugins, self.other_skills = [plugin], []
        self.work = tmp / folder
        self.repo = tmp / "bundles"
        self.names = {"language": language, "catalogue_url": f"file://{self.repo}"}
        for name in (folder, "config", "cache"):
            (tmp / name).mkdir()
        self.env = {**os.environ, "XDG_CONFIG_HOME": str(tmp / "config"),
                    "XDG_CACHE_HOME": str(tmp / "cache"), "DOUGHJO_ALLOW_FILE_GIT": "1"}
        # What belongs to a session that this script may have been started from.
        for name in [n for n in self.env if n == "CLAUDECODE" or n.startswith("CLAUDE_")]:
            if name != "CLAUDE_CONFIG_DIR":
                del self.env[name]
        for name in ("DISPLAY", "WAYLAND_DISPLAY"):  # no page opens on the screen of whoever runs it
            self.env.pop(name, None)
        # An installed Doughjo would be found before the one under test.
        self.env["PATH"] = os.pathsep.join(
            folder for folder in self.env.get("PATH", "").split(os.pathsep)
            if not (Path(folder) / "doughjo").exists())

    def git(self, repo, *args):
        env = {**self.env, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.org",
               "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.org"}
        subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, capture_output=True)

    def commit(self, repo):
        if not (repo / ".git").exists():
            self.git(repo, "init", "-q", "-b", "main")
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", "A version")

    def fill(self, value):
        """``value`` with ``{plan}``, ``{run}`` and the like replaced."""
        if isinstance(value, str):
            for name, text in self.names.items():
                value = value.replace("{" + name + "}", str(text))
            return value
        if isinstance(value, list):
            return [self.fill(v) for v in value]
        if isinstance(value, dict):
            return {k: self.fill(v) for k, v in value.items()}
        return value

    def doughjo(self, *args, given=None, fails=False):
        done = subprocess.run([str(self.plugin / "bin/doughjo"), *map(str, args)], cwd=self.work,
                              env=self.env, capture_output=True, text=True,
                              input="" if given is None else json.dumps(given))
        if done.returncode and not fails:
            raise RuntimeError(f"doughjo {' '.join(map(str, args))}: {done.stdout}")
        answer = json.loads(done.stdout)
        data = answer.get("data", answer)
        if args[:2] == ("plan", "create"):
            self.names["plan"] = data["id"]
        if args[:2] == ("bundle", "inspect"):
            self.names["source"] = data["source"]
        return data

    def add_plugin(self, name):
        """A second plugin beside Doughjo. The only one is a stub of the plugin for authors."""
        if name != "stub-authoring":
            raise ValueError(f"no such plugin: {name}")
        folder = self.tmp / name
        (folder / ".claude-plugin").mkdir(parents=True)
        (folder / "skills/create").mkdir(parents=True)
        (folder / ".claude-plugin/plugin.json").write_text(json.dumps({
            "name": "doughjo-authoring", "version": "0.0.1", "author": {"name": "Test"},
            "description": "Develops bundles for Doughjo together with their authors."}))
        (folder / "skills/create/SKILL.md").write_text(STUB_SKILL)
        self.plugins.append(folder)
        self.other_skills.append("Skill(doughjo-authoring:create)")

    # The kinds of setup. Each is a method named after its key in scenarios.json.

    def set_do(self, args, given=None):
        self.doughjo(*self.fill(args), given=self.fill(given))

    def set_bundles(self, _):
        """The Brötchen bundle and its catalogue in a repository of its own."""
        self.repo.mkdir()
        shutil.copy(self.bundles / "catalog.json", self.repo)
        shutil.copytree(self.bundles / "broetchen", self.repo / "broetchen")
        self.commit(self.repo)

    def set_edit_bundle(self, edits):
        for edit in edits:
            path = self.repo / edit["file"]
            text = path.read_text()
            if "append" in edit:
                text += edit["append"]
            else:
                if edit["replace"] not in text:
                    raise RuntimeError(f"nothing to replace in {edit['file']}")
                text = text.replace(edit["replace"], edit["with"])
            path.write_text(text)
        self.commit(self.repo)

    def set_second_way(self, way):
        """The next release of the Brötchen bundle: with the other process, recipe and published
        recipe of second-way.json if ``way`` is ``added``, and without them if it is ``gone``."""
        new = json.loads((HERE / "second-way.json").read_text("utf-8"))
        folder = self.repo / "broetchen"

        def change(path, edit):
            content = json.loads(path.read_text("utf-8"))
            edit(content)
            path.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", "utf-8")

        version = new["version"] if way == "added" else "0.3.0"
        quick = json.loads((folder / "recipes/direct-baseline.json").read_text("utf-8"))
        quick.update(revision=quick["revision"] + 1, parent_revision=quick["revision"],
                     bundle={"id": "broetchen", "version": version}, workflow="direct-yeast-dough")
        workflows, recipes = ["workflows/direct-yeast-dough.json"], ["recipes/direct-baseline.json"]
        if way == "added":
            workflow = json.loads((folder / workflows[0]).read_text("utf-8"))
            workflow.update(id=new["workflow"]["id"], title=new["workflow"]["title"])
            for step in workflow["steps"]:
                step.update(new["workflow"]["steps"].get(step["id"], {}))
            slow = json.loads(json.dumps(quick))
            recipe = dict(new["recipe"])
            mass, percent = recipe.pop("yeast_g"), recipe.pop("yeast_percent")
            slow.update(recipe, revision=1, parent_revision=None, workflow=workflow["id"],
                        based_on=new["reference"]["id"])
            slow["ingredients"][3]["mass_g"] = mass
            slow["formula"]["bakers_percent"]["yeast"] = percent
            workflows.append("workflows/overnight-dough.json")
            recipes.append("recipes/overnight-rolls.json")
            (folder / "references").mkdir()
            for name, content in ((workflows[1], workflow), (recipes[1], slow),
                                  ("references/bakers-school.json", new["reference"])):
                (folder / name).write_text(json.dumps(content, ensure_ascii=False), "utf-8")
            with (folder / "instructions.md").open("a", encoding="utf-8") as text:
                text.write(new["instructions"])
        else:
            text = folder / "instructions.md"
            text.write_text(text.read_text("utf-8").replace(new["instructions"], ""), "utf-8")
        (folder / recipes[0]).write_text(json.dumps(quick, ensure_ascii=False), "utf-8")

        def manifest(content):
            content.pop("workflow", None)
            content.update(version=version, schema_version=2, workflows=workflows,
                           baseline_recipes=recipes,
                           references=["references/bakers-school.json"] if way == "added" else [])
        change(folder / "bundle.json", manifest)
        change(self.repo / "catalog.json", lambda c: c["bundles"][0].update(version=version))
        self.commit(self.repo)

    def set_own_recipe(self, own):
        """A recipe of the person's own, like the one in ``from`` but with another mass of salt."""
        recipe = self.doughjo("recipe", "get", own["from"])
        recipe.update(id=own["id"], parent_revision=None, title=own["title"],
                      derived_from={"id": own["from"], "revision": recipe.pop("revision")},
                      changes=[own["change"]])
        recipe["ingredients"][2]["mass_g"] = own["salt_g"]
        recipe["formula"]["bakers_percent"]["salt"] = own["salt_g"] / 5
        self.doughjo("recipe", "create", "--input", "-", given=recipe)

    def set_second_repository(self, _):
        shutil.copytree(self.repo, self.tmp / "other-bundles")
        self.names["second_url"] = f"file://{self.tmp / 'other-bundles'}"

    def set_second_catalogue(self, listed):
        """A repository that has a catalogue only. Its bundles are never fetched."""
        folder = self.tmp / "other-bundles"
        folder.mkdir()
        (folder / "catalog.json").write_text(json.dumps(listed))
        self.commit(folder)
        self.names["second_url"] = f"file://{folder}"

    def set_remove_second_repository(self, _):
        shutil.rmtree(self.tmp / "other-bundles")

    def set_remove_repositories(self, _):
        shutil.rmtree(self.repo)

    def set_empty_cache(self, _):
        shutil.rmtree(self.tmp / "cache")

    def set_file(self, file):
        (self.work / file["name"]).write_text(file["text"])

    def set_bake_until(self, given):
        """Start the approved plan and complete every step before ``step``, which then began
        ``minutes_ago``. The steps before took their usual shortest time."""
        plan = self.doughjo("plan", "get", self.names["plan"])
        steps = [s["id"] for s in plan["steps"]]
        last = steps.index(given["step"]) if given["step"] else len(steps)
        began, ends = given["minutes_ago"], {}
        for step in reversed(plan["steps"][:last]):
            ends[step["id"]] = began
            began += step["duration_minutes"]["min"]
        run = self.doughjo("run", "start", "--plan", self.names["plan"], "--revision",
                           plan["revision"], "--minutes-ago", began)["run_id"]
        self.names["run"] = run
        events, start = [], began
        for step in steps[:last]:
            for item in plan["preparations"]:
                if item["start_at"]["step"] == step:
                    kind = "started" if item.get("settings") else "done"
                    ago = start - item["start_at"]["offset_minutes"]
                    events.append({"type": f"preparation_{kind}", "minutes_ago": ago,
                                   "data": {"preparation_id": item["id"]}})
            events.append({"type": "step_completed", "step_id": step, "minutes_ago": ends[step],
                           "data": {"basis": "user_reported"}})
            start = ends[step]
        if events:
            self.doughjo("run", "event", run, "--input", "-", given=events)

    def prepare(self, states, name, setup):
        def play(items):
            for item in items:
                given = item.get("input")
                (kind,) = item.keys() - {"input"}
                method = getattr(self, f"set_{kind}")
                method(item[kind], given) if kind == "do" else method(self.fill(item[kind]))

        def of_state(state):
            if state is not None:
                of_state(states[state]["after"])
                play(states[state]["setup"])
        of_state(name)
        play(setup)
        self.before, self.seq = self.files(), len(self.events())

    def files(self):
        base = self.work / ".doughjo"
        return {p.relative_to(base).as_posix(): p.read_bytes() for p in base.rglob("*")
                if p.is_file() and p.name not in ("lock", ".lock")} if base.is_dir() else {}

    def events(self):
        base = self.work / ".doughjo" / "runs"
        return [json.loads(line) for path in sorted(base.glob("*/events.jsonl"))
                for line in path.read_text().splitlines()]


def said(turn, rule):
    """The reply, and if ``rule`` wants it, what was said between the commands before it."""
    return [*(turn["said_before"] if rule.get("with") == "said_before" else []), turn["reply"]]


def check(scene, turns, rule):
    """``(passed, what was found)`` for one mechanical check."""
    if "command" in rule:
        found = at(scene.doughjo(*scene.fill(rule["command"]), fails=True), rule["at"])
    elif "events" in rule:
        new = scene.events()[scene.seq:]
        found = sum(subset(rule["events"], event)
                    and re.search(rule.get("text", ""), json.dumps(event.get("data"),
                                                                 ensure_ascii=False)) is not None
                    for event in new)
    elif "unchanged" in rule:
        now = {n: b for n, b in scene.files().items() if n.startswith(rule["unchanged"])}
        old = {n: b for n, b in scene.before.items() if n.startswith(rule["unchanged"])}
        return now == old, sorted(n for n in now.keys() | old.keys() if now.get(n) != old.get(n))
    elif "stored" in rule:  # exactly one such file, and all of its text at ``at`` is as told
        found = [at(json.loads(path.read_text()), rule["at"])
                 for path in sorted((scene.work / ".doughjo").glob(rule["stored"]))]
        shown = ["nothing there" if f is MISSING else f for f in found]
        return (len(found) == 1 and re.fullmatch(rule["only"], str(found[0])) is not None), shown
    elif "exists" in rule:
        found = (scene.work / rule["exists"]).exists()
    elif "files" in rule:
        found = sorted(p.name for p in scene.work.glob(rule["files"]))
    elif "skills" in rule:  # of Doughjo's plugins; one that did not start never equals its name
        found = []
        for i, t in enumerate(turns):
            for a in t["actions"] if rule["skills"] == "all" or i in rule["skills"] else []:
                name = re.match(r'Skill: .*?"skill": "/?(doughjo(?:-authoring)?:[\w-]+)"', a["call"])
                if name:
                    failed = re.search("unknown skill", a.get("answer") or "", re.I)
                    found.append(name[1] + (" (denied)" if a["denied"] else
                                            " (failed)" if failed else ""))
    elif "actions" in rule or "attempts" in rule:  # attempts: the denied ones too
        texts = [a["call"] for i, t in enumerate(turns) for a in t["actions"]
                 if i in rule.get("turns", range(len(turns)))
                 and ("attempts" in rule or not a["denied"])]
        found = sum(bool(re.search(rule.get("attempts") or rule["actions"], t)) for t in texts)
    elif "counts" in rule:
        # The person sees what is said between the commands too.
        found = sum(len(re.findall(rule["counts"], text)) for t in turns for text in said(t, rule))
    else:
        chosen = turns if rule["reply"] == "all" else [turns[rule["reply"]]]
        texts = [t["reply"] for t in chosen]
        if "questions" in rule:
            found = [t.count("?") for t in texts]
            return all(n == rule["questions"] for n in found), found
        text = "\n".join(part for t in chosen for part in said(t, rule))
        if "matches" in rule:
            return re.search(rule["matches"], text, re.I | re.S) is not None, None
        hit = re.search(rule["not_matches"], text, re.I | re.S)
        return hit is None, hit and hit.group(0)[:200]
    shown = "nothing there" if found is MISSING else found
    for name, right in (("is", lambda a, b: a == b), ("is_not", lambda a, b: a != b),
                        ("one_of", lambda a, b: a in b),
                        ("at_least", lambda a, b: a is not MISSING and a >= b),
                        ("at_most", lambda a, b: a is not MISSING and a <= b)):
        if name in rule:
            return bool(right(found, rule[name])), shown
    raise ValueError(f"a check without a comparison: {rule}")


def clean(value, scene):
    """``value`` without paths, ids and names that belong to this computer or account."""
    if isinstance(value, list):
        return [clean(v, scene) for v in value]
    if isinstance(value, dict):
        return {k: clean(v, scene) for k, v in value.items()}
    if not isinstance(value, str):
        return value
    for path, name in ((scene.work, "<workspace>"), (scene.plugin, "<plugin>"),
                       (scene.tmp, "<tmp>"), (ROOT, "<checkout>"), (Path.home(), "<home>")):
        value = value.replace(str(path), name)
    value = re.sub(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", "<uuid>",
                   value)
    for name in {getpass.getuser(), os.uname().nodename}:
        value = re.sub(rf"\b{re.escape(name)}\b", "<name>", value, flags=re.I)
    return value


def without_files(text, folders):
    """``text`` with the name in place of each file of ``folders`` that it contains whole."""
    for folder in folders:
        for path in sorted(folder.rglob("*")):
            if path.suffix in (".md", ".json") and path.is_file():
                body = path.read_text().strip()
                if len(body) > 200:
                    text = text.replace(body, f"<the text of {path.relative_to(folder)}>")
    return text


def skill_tools(plugin, name):
    """What ``allowed-tools`` of a skill lists, and the call of the skill."""
    head = (plugin / "skills" / name / "SKILL.md").read_text().split("---")[1]
    listed = re.search(r"^allowed-tools: (.*)$", head, re.M).group(1)
    return [*re.findall(r"\w+\([^)]*\)", listed), f"Skill(doughjo:{name})"]


def all_skill_tools(plugin):
    """The same for every skill, each rule once. The first message may start any of them."""
    names = sorted(path.parent.name for path in plugin.glob("skills/*/SKILL.md"))
    return list(dict.fromkeys(rule for name in names for rule in skill_tools(plugin, name)))


def user_guide_tools(plugin):
    """The rules that the user guide gives for ``.claude/settings.json``."""
    text = (plugin / "docs/user-guide.md").read_text()
    return json.loads(re.search(r"```json\n(\{\s*\"permissions\".*?)```", text, re.S).group(1))[
        "permissions"]["allow"]


def one_turn(scene, message, allowed, model, session):
    command = ["claude", "-p", *(word for plugin in scene.plugins
                                 for word in ("--plugin-dir", str(plugin))), "--model", model,
               "--setting-sources", "project", "--strict-mcp-config",
               "--tools", "Bash,Read,Skill", "--permission-mode", "manual",
               "--permission-prompts", "none", "--output-format", "stream-json", "--verbose"]
    if allowed:
        command += ["--allowedTools", ",".join(allowed)]
    if session:
        command += ["--resume", session]
    # The message goes in as standard input, so that it cannot be taken for an option.
    env = {**scene.env, "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
           "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
    late = None
    try:
        done = subprocess.run(command, cwd=scene.work, env=env, input=message.encode(),
                              capture_output=True, timeout=TIMEOUT)
        output, errors = done.stdout, done.stderr
    except subprocess.TimeoutExpired as error:
        late, output, errors = f"no answer within {TIMEOUT} s", error.stdout or b"", b""
    output, errors = output.decode(errors="replace"), errors.decode(errors="replace")
    actions, texts, loaded, result = {}, [], None, None
    for line in output.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        kind = item.get("type")
        if kind == "system" and item.get("subtype") == "init":
            loaded = {"claude_code": item.get("claude_code_version"), "model": item.get("model"),
                      "tools": item.get("tools"), "skills": item.get("skills"),
                      "plugins": [p["name"] for p in item.get("plugins", [])],
                      "mcp_servers": [m["name"] for m in item.get("mcp_servers", [])]}
        elif kind == "system" and item.get("subtype") == "permission_denied":
            actions.setdefault(item.get("tool_use_id"), {})["denied"] = True
        elif kind == "assistant":
            for part in item["message"]["content"]:
                if part["type"] == "text":
                    texts.append(part["text"])
                elif part["type"] == "tool_use":
                    given = part["input"]
                    call = given.get("command") or given.get("file_path") or json.dumps(given)
                    actions.setdefault(part["id"], {}).update(
                        call=f"{part['name']}: {call}", denied=False, answer=None)
        elif kind == "user" and isinstance(item["message"]["content"], list):
            for meta in item.get("tool_result_meta") or []:
                if meta.get("id") in actions:
                    actions[meta["id"]]["permission"] = meta.get("permission_decision")
            for part in item["message"]["content"]:
                if part.get("type") == "tool_result" and part["tool_use_id"] in actions:
                    body = part.get("content")
                    if isinstance(body, list):
                        body = "\n".join(p.get("text", "") for p in body)
                    found = actions[part["tool_use_id"]]
                    is_text = re.match(r"Bash: doughjo (guide|bundle read) ", found["call"])
                    if is_text and not (body or "").lstrip().startswith("{"):
                        body = (body or "").split("\n")[0] + "\n<the rest is not kept>"
                    found["answer"] = ("<not kept>" if found["call"].startswith("Read") else
                                       without_files(body or "", [
                                           scene.plugin / "knowledge", scene.plugin / "skills",
                                           *scene.work.glob(".doughjo/bundles/*/*/content")]))
        elif kind == "result":
            result = item
    if late or result is None or result.get("is_error"):
        why = late or str((result or {}).get("result") or errors or output[-500:])
        # A call without an answer may have been carried out all the same.
        partial = {"user": message, "cut_off": True, "actions": list(actions.values()),
                   "reply": "", "said_before": texts}
        raise NotRun(clean(why, scene)[:600], partial if actions or texts else None)
    denied = {d["tool_use_id"] for d in result.get("permission_denials", [])}
    for key, action in actions.items():
        action["denied"] = action.get("denied", False) or key in denied
    turn = {"user": message, "actions": list(actions.values()),
            "reply": result.get("result") or "", "said_before": texts[:-1]}
    return turn, result["session_id"], loaded, result.get("total_cost_usd")


def converse(scene, scenario, model):
    called = re.match(r"/doughjo:(\w+)", scenario["messages"][0])
    skill = called.group(1) if called else scenario.get("skill")
    allowed = [*(skill_tools(scene.plugin, skill) if skill else []), *scenario.get("allow", [])]
    if scenario.get("list") == "none":
        allowed = []
    elif scenario.get("list") == "user guide":
        allowed = [*user_guide_tools(scene.plugin), *scenario.get("allow", [])]
    elif scenario.get("list") == "all":
        allowed = [*all_skill_tools(scene.plugin), *scene.other_skills, *scenario.get("allow", [])]
    turns, session, loaded, cost = [], None, None, 0
    problem = None
    for message in scenario["messages"][:MAX_TURNS]:
        try:
            turn, session, loaded, cost = one_turn(scene, scene.fill(message), allowed, model,
                                                   session)
        except NotRun as error:
            problem = str(error)
            turns += [error.turn] if error.turn else []
            break
        turns.append(turn)
    return turns, loaded, cost, problem, allowed


def export(checkout, commit, to):
    commit = subprocess.run(["git", "-C", str(checkout), "rev-parse", "--short", commit],
                            check=True, capture_output=True, text=True).stdout.strip()
    archive = to.with_suffix(".tar")
    subprocess.run(["git", "-C", str(checkout), "archive", "-o", str(archive), commit], check=True)
    to.mkdir()
    subprocess.run(["tar", "-x", "-f", str(archive), "-C", str(to)], check=True)
    archive.unlink()
    return commit


def write(path, document):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("names", nargs="*", metavar="ID", help="such as S03")
    parser.add_argument("--list", action="store_true", help="show the scenarios")
    parser.add_argument("--setup-only", action="store_true", help="offline: only make the states")
    parser.add_argument("--yes", action="store_true", help="agree to the use of quota")
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--bundles", type=Path, help="checkout of doughjo-bundles",
                        default=os.environ.get("DOUGHJO_BUNDLES", ROOT.parent / "doughjo-bundles"))
    parser.add_argument("--commit", default="HEAD", help="of this repository, for the plugin")
    parser.add_argument("--bundles-commit", default="HEAD", help="of doughjo-bundles")
    parser.add_argument("--results", type=Path, help="JSON file to add the conversations to")
    args = parser.parse_args()
    document = json.loads((HERE / "scenarios.json").read_text())
    scenarios = {s["id"]: s for s in document["scenarios"]}
    if args.list:
        for s in scenarios.values():
            print(f"{s['id']}  {s['title']}" + (f"  (by hand: {s['by_hand']})"
                                                if "by_hand" in s else ""))
        return 0
    unknown = [n for n in args.names if n not in scenarios]
    if unknown or not args.names:
        parser.error(f"unknown: {', '.join(unknown)}" if unknown else "name a scenario, or --list")
    chosen = [scenarios[n] for n in args.names if "by_hand" not in scenarios[n]]
    for name in args.names:
        if "by_hand" in scenarios[name]:
            print(f"{name}: not run. {scenarios[name]['by_hand']}")
    if not (args.bundles / "catalog.json").is_file():
        parser.error("doughjo-bundles is not there: use --bundles")
    if not args.setup_only:
        turns = sum(len(s["messages"]) for s in chosen)
        print(f"This talks to the model '{args.model}' {turns} times in {len(chosen)} "
              "conversations. It uses the quota of the account that Claude Code is logged in with.")
        if not args.yes and (not sys.stdin.isatty() or input("Go on? [y/N] ").lower() != "y"):
            print("Nothing was run. Use --yes to agree.")
            return 1
    with tempfile.TemporaryDirectory(prefix="doughjo-scenarios-") as folder:
        folder = Path(folder).resolve()
        plugin = folder / "plugin"
        commit = export(ROOT, args.commit, plugin)
        bundles = folder / "doughjo-bundles"
        bundles_commit = export(args.bundles, args.bundles_commit, bundles)
        for number, scenario in enumerate(chosen):
            tmp = folder / f"{number}-{scenario['id']}"
            tmp.mkdir()
            scene = Scene(tmp, plugin, bundles, scenario["language"],
                          scenario.get("folder", "baking"))
            for name in scenario.get("plugins", []):
                scene.add_plugin(name)
            scene.prepare(document["states"], scenario["state"], scenario.get("setup", []))
            if args.setup_only:
                print(f"{scenario['id']}: the state can be made")
                continue
            print(f"{scenario['id']}: {scenario['title']}", flush=True)
            turns, loaded, cost, problem, allowed = converse(scene, scenario, args.model)
            checks = []
            if not problem:
                for rule in scenario["checks"]:
                    passed, found = check(scene, turns, rule)
                    checks.append({"check": rule, "passed": passed, "found": found})
                    print(f"  {'ok  ' if passed else 'FAIL'} {json.dumps(rule, ensure_ascii=False)}"
                          + ("" if passed else f"  found: {found}"))
            else:
                print(f"  not run to the end: {problem}")
            entry = clean({
                "id": scenario["id"], "title": scenario["title"], "plugin_commit": commit,
                "bundles_commit": bundles_commit,
                "outcome": "not run" if problem else "ended", "problem": problem,
                "loaded": loaded, "allowed": allowed,
                "added_by_scenario": scenario.get("allow", []), "estimated_usd": cost,
                "turns": turns, "checks": checks,
                "to_read": [{"statement": s, "holds": None, "why": None}
                            for s in scenario["to_read"]],
                "events": [e for e in scene.events()[scene.seq:]]}, scene)
            if args.results:
                kept = (json.loads(args.results.read_text()) if args.results.exists()
                        else {"conversations": []})
                kept["conversations"].append(entry)
                write(args.results, kept)
            for turn in entry["turns"]:
                print(f"\n  > {turn['user']}\n")
                for action in turn["actions"]:
                    print(f"  [{'denied ' if action['denied'] else ''}{action['call'][:300]}]")
                if turn.get("cut_off"):
                    print("  (cut off here)")
                print("\n" + turn["reply"] + "\n", flush=True)
            if problem:
                print("Stopped: the next ones would probably end like this.")
                return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
