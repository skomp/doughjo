"""The parts of the scenario runner that need no model: what is loaded, allowed and checked."""

import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import ROOT
from tests.scenarios import run_scenarios as runner

DOCUMENT = json.loads((ROOT / "tests/scenarios/scenarios.json").read_text("utf-8"))
SCENARIOS = {s["id"]: s for s in DOCUMENT["scenarios"]}


def called(name, denied=False):
    return {"call": "Skill: " + json.dumps({"skill": name, "args": "ä"}), "denied": denied}


def turn(*actions, reply="", said_before=()):
    return {"actions": list(actions), "reply": reply, "said_before": list(said_before)}


class ScenesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.scene = runner.Scene(Path(temp.name), ROOT, None, "en")


class ChecksTest(ScenesTest):
    def found(self, turns, **rule):
        return runner.check(self.scene, turns, rule)

    def test_the_skills_called_are_compared_in_their_order(self):
        turns = [turn(called("doughjo:start"), {"call": "Bash: doughjo run status", "denied": False}),
                 turn(called("doughjo-authoring:create"))]
        both = ["doughjo:start", "doughjo-authoring:create"]
        self.assertEqual(self.found(turns, skills="all", **{"is": both}), (True, both))
        self.assertFalse(self.found(turns, skills="all", **{"is": both[::-1]})[0])
        self.assertFalse(self.found(turns, skills="all", **{"is": both[:1]})[0])
        self.assertTrue(self.found(turns, skills=[1], **{"is": both[1:]})[0])

    def test_a_skill_of_claude_code_does_not_count_and_a_refused_one_does(self):
        self.assertEqual(self.found([turn(called("code-review"))], skills="all", **{"is": []}),
                         (True, []))
        refused = [turn(called("doughjo:review", denied=True))]
        self.assertEqual(self.found(refused, skills="all", **{"is": []}),
                         (False, ["doughjo:review (denied)"]))
        self.assertFalse(self.found(refused, skills="all", **{"is": ["doughjo:review"]})[0])

    def test_text_between_the_commands_is_searched_too(self):
        turns = [turn(reply="Shall we?", said_before=["Take 250 g."])]
        self.assertTrue(self.found(turns, reply="all", not_matches="250 g")[0])
        rule = {"reply": "all", "with": "said_before", "not_matches": "250 g"}
        self.assertEqual(self.found(turns, **rule), (False, "250 g"))

    def test_every_file_in_the_folder_is_seen(self):
        self.assertEqual(self.found([], files="*", **{"is": []}), (True, []))
        (self.scene.work / "recipe.md").write_text("x")
        self.assertEqual(self.found([], files="*", **{"is": []}), (False, ["recipe.md"]))


class ConversationTest(ScenesTest):
    def talk(self, scenario, *parts):
        """Hold ``scenario`` with an answer that is made up; also what was run."""
        lines = [{"type": "assistant", "message": {"content": list(parts)}},
                 {"type": "result", "result": "Hello", "session_id": "x"}]
        done = subprocess.CompletedProcess([], 0, "\n".join(map(json.dumps, lines)).encode(), b"")
        for name in scenario.get("plugins", []):
            self.scene.add_plugin(name)
        with mock.patch.object(runner.subprocess, "run", return_value=done) as run:
            turns, *_, allowed = runner.converse(self.scene, scenario, "sonnet")
        return turns, run.call_args.args[0], allowed

    def test_all_skills_and_the_stub_are_loaded_and_allowed(self):
        _, command, allowed = self.talk({"messages": ["Hi"], "list": "all", "allow": ["Bash(x)"],
                                         "plugins": ["stub-authoring"]})
        folders = [command[i + 1] for i, word in enumerate(command) if word == "--plugin-dir"]
        self.assertEqual(folders, [str(ROOT), str(self.scene.plugins[1])])
        names = {path.name for path in (ROOT / "skills").iterdir()}
        self.assertEqual({rule for rule in allowed if rule.startswith("Skill")},
                         {*(f"Skill(doughjo:{name})" for name in names),
                          "Skill(doughjo-authoring:create)"})
        self.assertIn("Bash(doughjo run status)", allowed)
        self.assertIn("Bash(x)", allowed)
        self.assertEqual(len(allowed), len(set(allowed)))
        self.assertEqual(command[command.index("--allowedTools") + 1], ",".join(allowed))

    def test_without_the_stub_there_is_one_plugin(self):
        _, command, allowed = self.talk({"messages": ["Hi"], "list": "all"})
        self.assertEqual(command.count("--plugin-dir"), 1)
        self.assertNotIn("doughjo-authoring", " ".join(allowed))

    def test_a_call_in_the_answer_reaches_the_check(self):
        turns, *_ = self.talk({"messages": ["Hi"]}, {
            "type": "tool_use", "id": "1", "name": "Skill",
            "input": {"skill": "doughjo:start", "args": "Brötchen"}})
        self.assertTrue(runner.check(self.scene, turns, {"skills": "all", "is": ["doughjo:start"]})[0])

    def test_the_stub_is_a_plugin_that_says_that_it_started(self):
        self.scene.add_plugin("stub-authoring")
        folder = self.scene.plugins[1]
        manifest = json.loads((folder / ".claude-plugin/plugin.json").read_text("utf-8"))
        self.assertEqual(manifest["name"], "doughjo-authoring")
        text = (folder / "skills/create/SKILL.md").read_text("utf-8")
        self.assertRegex(text, r"\A---\ndescription: .+\n(.+\n)*---\n")
        self.assertIn("AUTHORING STARTED: $ARGUMENTS", text)
        self.assertFalse(folder.is_relative_to(self.scene.work))


class DocumentTest(unittest.TestCase):
    def test_what_the_scenarios_name_exists(self):
        skills = {f"doughjo:{path.name}" for path in (ROOT / "skills").iterdir()}
        for name, scenario in SCENARIOS.items():
            with self.subTest(name):
                self.assertIn(scenario["state"], {None, *DOCUMENT["states"]})
                self.assertLessEqual(set(scenario.get("plugins", [])), {"stub-authoring"})
                self.assertIn(scenario.get("list"), (None, "none", "all", "user guide"))
                for rule in scenario["checks"]:
                    if "skills" in rule:
                        self.assertLessEqual(set(rule["is"]),
                                             skills | {"doughjo-authoring:create"})

    def test_scenarios_in_everyday_language_type_no_command(self):
        chosen = [s for name, s in SCENARIOS.items() if name.startswith("N")]
        self.assertGreater(len(chosen), 19)
        for scenario in chosen:
            with self.subTest(scenario["id"]):
                self.assertFalse([m for m in scenario["messages"] if m.startswith("/")])
                self.assertEqual(scenario["list"], "all")
                self.assertTrue([r for r in scenario["checks"] if "skills" in r])

    def test_the_ban_on_recipes_finds_amounts_and_heat_only(self):
        rules = {name: [r["not_matches"] for r in SCENARIOS[name]["checks"]
                        if r.get("reply") == "all" and "°" in r.get("not_matches", "")
                        and r.get("with") == "said_before"]
                 for name in ("N01", "N02", "N03", "N04", "N05", "N06", "N07", "N08")}
        self.assertEqual([len(found) for found in rules.values()], [1] * 8)
        (pattern,), = {tuple(found) for found in rules.values()}
        for text in ("500 g flour", "500g", "0,5 l Milch", "250 grams", "30 Gramm", "180 °C",
                     "180°C", "350 °F", "180 Grad", "2 cups", "1 TL Salz", "1½ tsp", "60% water"):
            with self.subTest(text):
                self.assertRegex(text, re.compile(pattern, re.I | re.S))
        for text in ("5 good reasons", "version 0.1.0 of 2026-12-31", "2 lists", "3 Leute",
                     "in 1 day", "2 Listen, 1 Eltern"):
            with self.subTest(text):
                self.assertNotRegex(text, re.compile(pattern, re.I | re.S))


if __name__ == "__main__":
    unittest.main()
