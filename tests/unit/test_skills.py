"""The skills, the shared knowledge and the documents, held against the real program.

What a coach is told to type is parsed by the real parser, and every input shown is given to the
real command in a temporary workspace. Words in capitals stand for values; ``VALUES`` has them.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from doughjo import catalog, cli
from doughjo.errors import EXIT_STATUS, DoughjoError
from tests import ROOT
from tests.unit.test_cli import run_main

NAMES = ("setup", "catalog", "bundle", "plan", "bake", "resume", "review", "history", "learn",
         "status", "export")
ONLY_BY_HAND = {"setup", "catalog", "bundle", "plan", "review", "export"}
CONTRACT = "${CLAUDE_PLUGIN_ROOT}/knowledge/shared/coaching-contract.md"
KNOWN_KEYS = {"description", "argument-hint", "disable-model-invocation", "user-invocable",
              "allowed-tools"}
# What may run without a prompt: it neither writes a record nor uses the network.
READING = {
    "workspace show", "profile get", "calc", "catalog list", "catalog status",
    "catalog discover --offline", "bundle list", "bundle inspect", "recipe list", "recipe get",
    "recipe validate", "plan get", "plan validate", "run status", "review form", "review show",
    "findings list", "history list", "history compare"}
# These belong to a bundle. ``doughjo`` is one word and does not count.
PRODUCT = re.compile(
    r"\b(dough\w*|proof\w*|proving|knead\w*|scor(e[sd]?|ing)|ovens?|yeasts?|flours?|br(ö|oe)tchen|"
    r"rolls?|breads?|crumbs?|crusts?|trays?)\b", re.IGNORECASE)
PRODUCT_EXCEPTIONS = {"doughjo"}

SKILLS = {name: ROOT / "skills" / name / "SKILL.md" for name in NAMES}
KNOWLEDGE = sorted((ROOT / "knowledge").rglob("*.md"))
GUIDES = [ROOT / "README.md", ROOT / "CHANGELOG.md", ROOT / "docs" / "user-guide.md",
          ROOT / "docs" / "contributing.md"]
# brief.md is the original specification, with the names it was written under.
DOCUMENTS = [*GUIDES, *(ROOT / "docs" / name for name in (
    "architecture.md", "bundle-format.md", "catalog-format.md"))]
EVERYTHING = [*SKILLS.values(), *KNOWLEDGE, *DOCUMENTS]
# A pattern of a command, not one to type.
NOT_COMMANDS = {"doughjo [--workspace DIR] <group> <command> [args]"}

VALUES = {
    "RUN": "2026-01-31-1", "RUN_A": "2026-01-31-1", "RUN_B": "2026-01-31-2", "PLAN": "plan-1",
    "N": "1", "STEP": "prove", "LAST_STEP": "prepare", "LATER_STEP": "bake",
    "PREPARATION": "heat-water", "MEASUREMENT": "water_temperature", "PROPOSAL": "proposal-1",
    "EVENT": "event-1", "RECIPE": "baseline", "BUNDLE": "boil-and-bake", "ID": "boil-and-bake",
    "CATALOG": "mine", "C": "mine", "SOURCE": "local:/bundles/boil-and-bake",
    "VERSION": "0.1.0", "V": "0.1.0", "PREFIX": "0a1b", "QUESTION": "stove",
    "EQUIPMENT": "tray", "FIELD": "chew", "DIR": "out", "PATH": "bundles/x", "FILE": "photo.png",
}
_PLACEHOLDER = re.compile(r"\b(" + "|".join(sorted(VALUES, key=len, reverse=True)) + r")\b")
_FENCE = re.compile(r"^( *)```(\w*)\n(.*?)^\1```", re.MULTILINE | re.DOTALL)
_HEREDOC = re.compile(r"^(doughjo [^\n]*?) <<'(\w+)'\n(.*?)\n\2$", re.MULTILINE | re.DOTALL)


# --- reading the documents -------------------------------------------------------------

def frontmatter(text: str) -> dict:
    """The flat ``key: value`` lines between the first two ``---``."""
    head = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    if not head:
        raise AssertionError("no frontmatter")
    return dict(line.split(": ", 1) for line in head[1].splitlines())


def blocks(text: str) -> list:
    """``(language, body)`` of every fenced block, without its indentation."""
    return [(language, "".join(line.removeprefix(indent) for line in body.splitlines(True)))
            for indent, language, body in _FENCE.findall(text)]


def spans(text: str) -> list:
    """Every inline code span, on one line."""
    return [" ".join(span.split()) for span in re.findall(r"`([^`]+)`", _FENCE.sub("", text))]


def heredocs(text: str) -> list:
    """``(command, input)`` for every here-document given to doughjo."""
    return [(command, body) for language, block in blocks(text) if language == "sh"
            for command, _, body in _HEREDOC.findall(block)]


def _spelled_out(command: str) -> list:
    """The commands that a line such as ``x list | get [ID]`` stands for."""
    command = re.sub(r"\s+#.*", "", command).strip()
    first, *others = re.split(r"\s\|\s", command)
    prefix = " ".join(first.split()[:2])
    found = []
    for one in (first, *(f"{prefix} {other}" for other in others)):
        found += {re.sub(r"\[[^\]]*\]", "", one), one.replace("[", "").replace("]", "")}
    return found


def commands(text: str) -> list:
    """Every ``doughjo`` command that ``text`` shows, in a block or inline."""
    found = []
    for language, block in blocks(text):
        if language in ("sh", "bash"):
            block = _HEREDOC.sub(r"\1", block)
            found += [line.strip() for line in block.splitlines()
                      if re.match(r"\s*(\S*/)?doughjo ", line)]
    found += [span for span in spans(text) if span.startswith("doughjo ")]
    return [one for command in found if command not in NOT_COMMANDS
            for one in _spelled_out(command)]


def filled(text: str) -> str:
    return _PLACEHOLDER.sub(lambda match: VALUES[match[1]], text)


def fault_of(command: str) -> str | None:
    """What the real parser has against ``command``."""
    words = shlex.split(filled(command))[1:]
    if len(words) == 1 and words[0] in _groups():
        return None  # a group is named, not a command
    try:
        cli._parser().parse_args(words)
    except DoughjoError as error:
        return error.message
    return None


def _groups() -> dict:
    action = next(a for a in cli._parser()._actions if a.dest == "group")
    return action.choices


def missing_paths(text: str, root: Path) -> list:
    """The plugin paths named in ``text`` that are not files inside ``root``."""
    missing = []
    for path in re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/([^\s`\"')]+)", text):
        target = (root / path).resolve()
        if not (target.is_relative_to(root.resolve()) and target.is_file()):
            missing.append(path)
    return missing


class CheckersTest(unittest.TestCase):
    """The checks below find what they are there to find."""

    def test_a_broken_command_is_found(self):
        text = "Run\n\n   ```sh\n   doughjo run advance RUN --stp STEP\n   ```\nor `doughjo run\nstat`."
        self.assertEqual(len(commands(text)), 2)
        self.assertTrue(all(fault_of(command) for command in commands(text)))

    def test_a_good_command_is_not(self):
        text = "`doughjo run advance RUN --step STEP --basis user_confirmed --at now`"
        self.assertEqual([fault_of(command) for command in commands(text)], [None])

    def test_a_here_document_is_taken_apart(self):
        text = "  ```sh\n  doughjo profile update --input - <<'JSON'\n  {\"a\": 1}\n  JSON\n  ```\n"
        self.assertEqual(heredocs(text), [("doughjo profile update --input -", '{"a": 1}')])
        self.assertEqual(commands(text), ["doughjo profile update --input -"])

    def test_a_missing_file_and_a_way_out_are_found(self):
        text = "`${CLAUDE_PLUGIN_ROOT}/knowledge/none.md` `${CLAUDE_PLUGIN_ROOT}/../x`"
        self.assertEqual(missing_paths(text, ROOT), ["knowledge/none.md", "../x"])

    def test_a_product_word_is_found(self):
        self.assertTrue(PRODUCT.search("Knead the dough"))
        self.assertFalse(PRODUCT.search("bake, heat and time"))


class SkillsTest(unittest.TestCase):
    def test_there_are_exactly_the_eleven_skills(self):
        self.assertEqual({path.name for path in (ROOT / "skills").iterdir()}, set(NAMES))

    def test_frontmatter(self):
        for name, path in SKILLS.items():
            with self.subTest(name):
                head = frontmatter(path.read_text("utf-8"))
                self.assertLessEqual(set(head), KNOWN_KEYS)
                self.assertTrue(0 < len(head["description"]) <= 400)
                self.assertEqual(head.get("disable-model-invocation"),
                                 "true" if name in ONLY_BY_HAND else None)

    def test_only_reading_commands_run_without_a_prompt(self):
        for name, path in SKILLS.items():
            for rule in frontmatter(path.read_text("utf-8"))["allowed-tools"].split(", "):
                with self.subTest(name, rule=rule):
                    match = re.fullmatch(r"Bash\(doughjo ([^*()]+?)( \*)?\)", rule)
                    self.assertIsNotNone(match)
                    self.assertIn(match[1], READING)

    def test_every_skill_reads_the_contract_first_and_does_not_repeat_it(self):
        for name, path in SKILLS.items():
            with self.subTest(name):
                body = path.read_text("utf-8").split("---\n", 2)[2]
                first = next(line for line in body.splitlines()
                             if line and not line.startswith("#"))
                self.assertIn("First read", first)
                self.assertIn(CONTRACT, first)
                for label in ("**Do now:**", "**Check-in:**", "**Jetzt tun**"):
                    self.assertNotIn(label, body)

    def test_the_contract_has_the_form_in_both_languages(self):
        text = (ROOT / "knowledge/shared/coaching-contract.md").read_text("utf-8")
        for label in ("**Phase:**", "**Do now:**", "**Next:**", "**Check-in:**", "**Phase**",
                      "**Jetzt tun**", "**Als Nächstes**", "**Rückmeldung**"):
            self.assertIn(label, text)
        self.assertIn("exactly one question or request", text)

    def test_the_contract_explains_every_exit_status(self):
        text = (ROOT / "knowledge/shared/coaching-contract.md").read_text("utf-8")
        self.assertEqual({int(n) for n in re.findall(r"^\| (\d) \|", text, re.MULTILINE)},
                         {0, *EXIT_STATUS.values()})

    def test_the_warnings_named_in_bake_exist(self):
        table = SKILLS["bake"].read_text("utf-8").split("## Warnings")[1].split("\n## ")[0]
        codes = re.findall(r"`([a-z]+_[a-z_]+)`", re.sub(r"`deviation_reported`", "", table))
        core = "".join(p.read_text("utf-8") for p in (ROOT / "core/doughjo").glob("*.py"))
        self.assertGreater(len(codes), 5)
        self.assertEqual([code for code in codes if f'"{code}"' not in core], [])

    def test_no_product_words(self):
        for path in (*SKILLS.values(), *KNOWLEDGE):
            for number, line in enumerate(path.read_text("utf-8").splitlines(), 1):
                found = {match[0].lower() for match in PRODUCT.finditer(line)}
                with self.subTest(f"{path.relative_to(ROOT)}:{number}"):
                    self.assertEqual(found - PRODUCT_EXCEPTIONS, set())


class ReferencesTest(unittest.TestCase):
    def test_plugin_paths_exist_inside_the_plugin(self):
        for path in (*SKILLS.values(), *KNOWLEDGE):
            with self.subTest(path.relative_to(ROOT)):
                self.assertEqual(missing_paths(path.read_text("utf-8"), ROOT), [])

    def test_every_command_of_the_plugin_that_is_named_exists(self):
        for path in EVERYTHING:
            named = re.findall(r"/doughjo:(\w+)", path.read_text("utf-8"))
            with self.subTest(path.relative_to(ROOT)):
                self.assertEqual(set(named) - set(NAMES), set())

    def test_links_lead_to_files_and_headings(self):
        for path in GUIDES:
            for link in re.findall(r"\]\(([^)]+)\)", path.read_text("utf-8")):
                if link.startswith("https://"):
                    continue
                with self.subTest(path.relative_to(ROOT), link=link):
                    file, _, heading = link.partition("#")
                    target = (path.parent / file).resolve()
                    self.assertTrue(target.is_relative_to(ROOT) and target.is_file())
                    if heading:
                        self.assertIn(f"# {heading}", target.read_text("utf-8").lower())

    def test_the_marketplace_file_names_this_plugin(self):
        market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text("utf-8"))
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text("utf-8"))
        self.assertEqual([(p["name"], p["source"]) for p in market["plugins"]],
                         [(plugin["name"], "./")])
        for path in (ROOT / "README.md", ROOT / "docs/user-guide.md"):
            self.assertIn(f"{plugin['name']}@{market['name']}", path.read_text("utf-8"))


class CommandsTest(unittest.TestCase):
    def test_every_command_shown_is_understood(self):
        total = 0
        for path in EVERYTHING:
            for command in commands(path.read_text("utf-8")):
                total += 1
                with self.subTest(path.relative_to(ROOT), command=command):
                    self.assertIsNone(fault_of(command))
        self.assertGreater(total, 100)

    def test_every_skill_that_writes_shows_how(self):
        for name in ("setup", "catalog", "plan", "bake", "review"):
            with self.subTest(name):
                self.assertTrue(heredocs(SKILLS[name].read_text("utf-8")))

    def test_json_is_valid(self):
        for path in (*SKILLS.values(), *KNOWLEDGE, *GUIDES):
            text = path.read_text("utf-8")
            parts = [body for language, body in blocks(text) if language == "json"]
            parts += [line for language, body in blocks(text) if language == "jsonl"
                      for line in body.splitlines()]
            parts += [body for _, body in heredocs(text)]
            parts += [span for span in spans(text) if span.startswith('{"')]
            parts += [f"{{{span}}}" for span in spans(text) if span.startswith('"') and ": " in span]
            for part in parts:
                with self.subTest(path.relative_to(ROOT), part=part[:60]):
                    json.loads(part)

    def test_permission_rules_in_the_user_guide(self):
        text = (ROOT / "docs/user-guide.md").read_text("utf-8")
        settings = [json.loads(body) for language, body in blocks(text) if language == "json"]
        rules = [rule for entry in settings for rule in entry["permissions"]["allow"]]
        self.assertTrue(rules)
        for rule in rules:
            group, command = re.fullmatch(r"Bash\(doughjo (\w+) (\w+) \*\)", rule).groups()
            with self.subTest(rule):
                self.assertEqual("get" if group == "plan" else group,
                                 command if group == "plan" else "run")
                self.assertNotIn(command, ("start", "abandon", "approve"))


class InputsTest(unittest.TestCase):
    """Every input shown is accepted by the real command, in a workspace made for it."""

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.temp = Path(temp.name)
        cls.made = {name: cls.temp / name for name in ("active", "over")}
        cls.made["active"].mkdir()
        environment = {"HOME": temp.name, "XDG_CONFIG_HOME": f"{temp.name}/config",
                       "XDG_CACHE_HOME": f"{temp.name}/cache",
                       "DOUGHJO_WORKSPACE": str(cls.made["active"])}
        patch = mock.patch.dict(os.environ, environment)
        patch.start()
        cls.addClassCleanup(patch.stop)
        cls.values = dict(VALUES)
        cls._prepare()

    @classmethod
    def call(cls, *words, data=None):
        stdin = b"" if data is None else (
            data if isinstance(data, str) else json.dumps(data)).encode("utf-8")
        status, out = run_main(list(words), stdin)
        answer = json.loads(out)
        if status:
            raise AssertionError(f"{words}: exit {status}, {answer['error']}")
        return answer["data"]

    @classmethod
    def _prepare(cls):
        listed = cls.temp / "catalog.json"
        source = str(ROOT / "tests/fixtures/bundles/boil-and-bake")
        listed.write_text(json.dumps({"catalog_version": 1, "bundles": [{
            "id": "boil-and-bake", "title": {"en": "x"}, "version": "0.1.0",
            "source": {"type": "local", "path": source}}]}), "utf-8")
        cls.call("workspace", "init", "--language", "en", "--timezone", "Europe/Berlin")
        cls.call("catalog", "add", "--input", "-",
                 data={"id": "first", "source": {"type": "file", "path": str(listed)}})
        trust = cls.call("bundle", "inspect", "boil-and-bake")["source"]
        cls.call("bundle", "install", "boil-and-bake", "--trust-source", trust)
        cls.call("bundle", "select", "boil-and-bake")
        cls.call("profile", "update", "--input", "-", data={"equipment": {
            name: {"available": True, "max_temperature_c": 300}
            for name in ("pot", "oven", "tray", "bowl")}})
        recipe = cls.call("recipe", "list")["recipes"][0]["id"]
        approved = cls.call("plan", "create", "--recipe", recipe)["id"]
        cls.call("plan", "approve", approved, "--revision", "1", "--input", "-",
                 data={"statement": "yes"})
        waiting = cls.call("plan", "create", "--recipe", recipe)["id"]
        run = cls.call("run", "start", "--plan", approved, "--revision", "1",
                       "--minutes-ago", "60")["run_id"]
        cls.values.update(RECIPE=recipe, RUN=run, PLAN=waiting, DIR=str(cls.temp / "out"))
        cls.call("run", "event", run, "--input", "-", data=[
            {"type": "observation", "id": "event-1", "minutes_ago": 50,
             "data": {"kind": "water_temperature", "value": 24}},
            {"type": "step_completed", "step_id": "prepare", "minutes_ago": 40,
             "data": {"basis": "user_confirmed"}},
            {"type": "deviation_proposed", "id": "proposal-1", "data": {
                "reason": "x", "changes": [
                    {"step_id": "bake", "field": "settings.temperature_c", "to": 210}]}}])
        shutil.copytree(cls.made["active"], cls.made["over"])
        os.environ["DOUGHJO_WORKSPACE"] = str(cls.made["over"])
        cls.call("run", "event", run, "--input", "-", data=[
            {"type": "reconciled", "step_id": "cool", "data": {"reason": "x"}},
            {"type": "step_skipped", "step_id": "cool"}, {"type": "finished"}])

    def filled(self, text):
        text = _PLACEHOLDER.sub(lambda match: self.values[match[1]], text)
        # The time of an example lies outside of the run made here.
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return text.replace("2026-01-31T09:30:00+01:00", now)

    def give(self, command, data):
        """Run ``command`` with ``data`` in a fresh copy of the workspace that suits it."""
        words = shlex.split(self.filled(command))[1:]
        kind = "over" if words[0] in ("review", "findings") else "active"
        with tempfile.TemporaryDirectory() as fresh:
            shutil.copytree(self.made[kind], fresh, dirs_exist_ok=True)
            unreachable = {"failure": {"kind": "unavailable", "message": "no network in tests"}}
            with mock.patch.dict(os.environ, {"DOUGHJO_WORKSPACE": fresh,
                                              "XDG_CONFIG_HOME": f"{fresh}/config"}), \
                    mock.patch.object(catalog, "_fetch_git", lambda item: unreachable):
                return self.call(*words, data=self.filled(data))

    def test_every_here_document_is_accepted(self):
        for path in EVERYTHING:
            for command, data in heredocs(path.read_text("utf-8")):
                with self.subTest(path.relative_to(ROOT), command=command):
                    self.give(command, data)

    def test_every_event_in_the_list_is_accepted(self):
        path = ROOT / "knowledge/shared/measurement-and-provenance.md"
        lines = [line for language, body in blocks(path.read_text("utf-8"))
                 if language == "jsonl" for line in body.splitlines()]
        self.assertGreater(len(lines), 10)
        for line in lines:
            with self.subTest(line):
                self.give("doughjo run event RUN --input -", line)

    def test_the_example_of_the_contract_survives_a_real_shell(self):
        text = (ROOT / "knowledge/shared/coaching-contract.md").read_text("utf-8")
        script = next(body for language, body in blocks(text)
                      if language == "sh" and "<<'JSON'" in body)
        note = json.loads(heredocs(text)[0][1])["data"]["note"]
        for character in ('"', "$", "'", "\n"):
            self.assertIn(character, note)
        with tempfile.TemporaryDirectory() as fresh:
            shutil.copytree(self.made["active"], fresh, dirs_exist_ok=True)
            done = subprocess.run(
                ["sh", "-c", self.filled(script)], capture_output=True, text=True, timeout=60,
                env={**os.environ, "DOUGHJO_WORKSPACE": fresh,
                     "PATH": f"{ROOT / 'bin'}{os.pathsep}{os.environ['PATH']}"})
        answer = json.loads(done.stdout)
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(answer["data"]["recent_observations"][-1]["note"], note)


if __name__ == "__main__":
    unittest.main()
