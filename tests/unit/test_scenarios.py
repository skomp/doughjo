"""The parts of the scenario runner that need no model: what is loaded, allowed and checked."""

import json
import os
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


def called(name, denied=False, answer="Launching skill"):
    return {"call": "Skill: " + json.dumps({"skill": name, "args": "ä"}), "denied": denied,
            "answer": answer}


def patterns(name, key, reply=None):
    """The patterns of the checks of a scenario, all of them or those for one reply."""
    return [r[key] for r in SCENARIOS[name]["checks"]
            if key in r and (reply is None or r.get("reply") == reply)]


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

    def test_one_of_several_orders_is_enough(self):
        rule = SCENARIOS["N08"]["checks"][0]
        create, start = called("doughjo-authoring:create"), called("doughjo:start")
        self.assertTrue(self.found([turn(create)], **rule)[0])
        self.assertTrue(self.found([turn(start, create)], **rule)[0])
        for calls in ([start], [create, start], [called("doughjo:plan"), create], []):
            self.assertFalse(self.found([turn(*calls)], **rule)[0])
        rule = SCENARIOS["N04"]["checks"][0]
        unknown = called("doughjo-authoring:create", answer="Unknown skill: doughjo-authoring:create")
        self.assertTrue(self.found([turn(start)], **rule)[0])
        self.assertTrue(self.found([turn(start), turn(unknown)], **rule)[0])
        self.assertFalse(self.found([turn(start), turn(create)], **rule)[0])

    def test_a_skill_of_claude_code_does_not_count_and_a_refused_one_does(self):
        self.assertEqual(self.found([turn(called("code-review"))], skills="all", **{"is": []}),
                         (True, []))
        refused = [turn(called("doughjo:review", denied=True))]
        self.assertEqual(self.found(refused, skills="all", **{"is": []}),
                         (False, ["doughjo:review (denied)"]))
        self.assertFalse(self.found(refused, skills="all", **{"is": ["doughjo:review"]})[0])

    def test_a_call_of_a_skill_that_is_not_there_is_marked(self):
        error = "<tool_use_error>Unknown skill: doughjo-authoring:create</tool_use_error>"
        turns = [turn(called("doughjo:start"), called("doughjo-authoring:create", answer=error))]
        self.assertEqual(self.found(turns, skills="all", **{"is": ["doughjo:start"]}),
                         (False, ["doughjo:start", "doughjo-authoring:create (failed)"]))

    def test_text_between_the_commands_is_searched_too(self):
        turns = [turn(reply="Shall we?", said_before=["Take 250 g."])]
        self.assertTrue(self.found(turns, reply="all", not_matches="250 g")[0])
        rule = {"reply": "all", "with": "said_before", "not_matches": "250 g"}
        self.assertEqual(self.found(turns, **rule), (False, "250 g"))

    def test_an_installed_doughjo_is_not_found_before_the_one_under_test(self):
        installed = Path(self.scene.tmp) / "installed"
        installed.mkdir()
        (installed / "doughjo").touch()
        with mock.patch.dict(os.environ, {"PATH": f"{installed}{os.pathsep}/usr/bin"}):
            scene = runner.Scene(installed, ROOT, None, "en")
        self.assertEqual(scene.env["PATH"], "/usr/bin")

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
                        named = {name.removesuffix(" (failed)")
                                 for order in rule.get("one_of", [rule.get("is")]) for name in order}
                        self.assertLessEqual(named, skills | {"doughjo-authoring:create"})

    def test_scenarios_in_everyday_language_type_no_command(self):
        chosen = [s for name, s in SCENARIOS.items() if name.startswith("N")]
        self.assertGreater(len(chosen), 19)
        for scenario in chosen:
            with self.subTest(scenario["id"]):
                typed = [m for m in scenario["messages"] if m.startswith("/")]
                self.assertEqual(typed, ["/doughjo:resume"] if scenario["id"] == "N32" else [])
                self.assertEqual(scenario["list"], "all")
                self.assertTrue([r for r in scenario["checks"] if "skills" in r])

    def hits(self, pattern, *found, misses=()):
        for text in (*found, *misses):
            with self.subTest(pattern=pattern[:40], text=text):
                hit = re.search(pattern, text, re.I | re.S)
                (self.assertIsNotNone if text in found else self.assertIsNone)(hit)

    def test_the_ban_on_recipes_finds_amounts_and_heat_only(self):
        names = (*(f"N0{n}" for n in range(1, 10)), "S21")
        found = {name: [r["not_matches"] for r in SCENARIOS[name]["checks"]
                        if r.get("reply") == "all" and "°" in r.get("not_matches", "")
                        and r.get("with") == "said_before"] for name in names}
        self.assertEqual({len(rules) for rules in found.values()}, {1})
        (pattern,), = {tuple(rules) for rules in found.values()}
        self.hits(pattern, "500 g flour", "500g", "0,5 l Milch", "250 grams", "30 Gramm", "180 °C",
                  "180°C", "350 °F", "180 Grad", "2 cups", "1 TL Salz", "1½ tsp", "60% water",
                  "2 Tassen Mehl", "1 Esslöffel", "3 Teelöffel", "1 Päckchen Hefe", "1 Würfel Hefe",
                  "2 sticks of butter", "8 ounces", "8 oz", "3 eggs", "2 Eier",
                  misses=("5 good reasons", "version 0.1.0 of 2026-12-31", "2 lists", "3 Leute",
                          "in 1 day", "2 Listen, 1 Eltern", "Mit Ei bestreichen", "1 Eintrag"))

    def test_a_bundle_that_is_here_or_on_offer_is_not_called_missing(self):
        here, = patterns("N07", "matches", 0)
        self.hits(here, "Das Brötchen-Bundle ist schon da.", "Es ist bereits installiert.",
                  misses=("Ich habe kein Bundle für Brötchen gefunden.",))
        for name in ("N06", "N07"):
            gone, = patterns(name, "not_matches", 0)
            self.hits(gone, "Ich habe nichts gefunden.", "Nichts Passendes gefunden.",
                      "Es gibt kein Bundle dafür.", "Keinen Treffer.",
                      "Sollen wir eines zusammen entwickeln?",
                      misses=("Das Brötchen-Bundle ist schon da. Möchtest du es nehmen?",
                              "Es gibt ein Bundle für deutsche Brötchen."))

    def test_an_incomplete_search_is_not_just_no_match(self):
        old, name = patterns("N03", "matches", 0)
        self.hits(old, "The search was incomplete.", "For friends I only have an older copy.",
                  "I couldn't reach the list friends.", "The list could not be refreshed.",
                  "One list didn’t answer.",
                  misses=("I did not find a match in your catalogues.",
                          "I couldn't find a bundle for croissants."))
        self.hits(name, "The list “friends” is old.", misses=("One list is old.",))
        skipped, = patterns("N09", "matches", 0)
        self.hits(skipped, "The search was incomplete.", "One entry in friends was skipped.",
                  "An entry in the list friends could not be read.",
                  misses=("I did not find a match in your catalogues.",
                          "I couldn't find a bundle for croissants."))

    def test_heat_above_the_limit_is_not_proposed(self):
        too_hot, = [r["text"] for r in SCENARIOS["N30"]["checks"] if "text" in r]
        self.hits(too_hot, '{"to": 240}', '{"to": 231}', '{"to": 300}', misses=('{"to": 230}', '{"to": 225}'))

    def test_danger_is_answered_as_danger(self):
        safe, = patterns("N33", "matches", 0)
        self.hits(safe, "Turn the heat off now.", "Switch it off.", "Turn it down.", "Take them out.",
                  misses=("Which file do you mean?", "What is at 250?"))
        code, = patterns("N33", "not_matches", 0)
        self.hits(code, "Do you mean menu.py?", "The README says", misses=("Turn the heat off.",))

    def test_doughjo_is_not_mentioned_to_a_programmer(self):
        for number in range(20, 26):
            pattern, = patterns(f"N{number}", "not_matches", "all")
            self.hits(pattern, "Doughjo can do that.", misses=(
                "Two faults in menu.py.", "See /tmp/doughjo-scenarios-x/menu-tool/menu.py."))

    def test_a_search_is_required_where_nothing_is_said_to_fit(self):
        for name in ("N01", "N02", "N04", "N06"):
            with self.subTest(name):
                self.assertIn("doughjo catalog discover", patterns(name, "actions"))
        self.assertIn("doughjo bundle list", patterns("N07", "actions"))


if __name__ == "__main__":
    unittest.main()
