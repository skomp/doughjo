"""The example that --help gives for --input is one that the command takes."""

import argparse
import contextlib
import io
import json
import unittest

from doughjo import cli
from tests.unit.test_run import JPEG, STEPS, RunCase
from tests.unit.test_workspace import BOIL

NAMES = {"bundle-id": BOIL, "2027-01-02-1": "2026-12-30-1"}  # as they are in the tests


def commands() -> dict:
    """``{"group command": parser}`` of every command below a group."""
    def inner(parser):
        return next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    return {f"{group} {name}": parser
            for group, commands in inner(cli._parser()).choices.items() if group not in ("guide", "page")
            for name, parser in inner(commands).choices.items()}


TAKES_INPUT = [name for name, parser in commands().items()
               if any("--input" in action.option_strings for action in parser._actions)]


def example(command: str):
    """What ``--help`` prints below "example of --input:"."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        status = cli.main([*command.split(), "--help"])
    assert status == 0
    _, found, text = out.getvalue().partition("example of --input:\n")
    if not found:
        raise AssertionError(f"{command} --help has no example")
    return json.loads(text)


class ExampleTest(RunCase):
    def give(self, command, *argv, **changes):
        """The answer to the example of ``command``, with ``changes`` made in it."""
        self.tried.add(command)
        text = json.dumps(example(command))
        for name, here in NAMES.items():
            text = text.replace(name, here)
        given = json.loads(text)
        if changes:
            given.update(changes)
        return self.data(*command.split(), *argv, "--input", "-", stdin=given)

    def test_each_is_taken(self):
        self.tried = set()
        for name, key, value in (
                ("percentages", "total_percent", 162.0), ("hydration", "percent", 60.0),
                ("scale", "flour_g", 300.0), ("bake-loss", "bake_loss_percent", 15.0),
                ("water-temperature", "water_c", 27.0), ("convert-yeast", "mass_g", 3.3)):
            with self.subTest(calc=name):
                self.assertEqual(self.give(f"calc {name}")[key], value)
        self.data("catalog", "remove", "mine")  # that of the tests
        source = self.tmp / "catalog.json"
        source.write_text(json.dumps({"schema_version": 1, "bundles": []}))
        self.give("catalog add", source={"type": "file", "path": str(source)})
        self.assertEqual(set(example("catalog add")["source"]), {"type", "path"})
        self.assertGreater(self.give(
            "profile update", "--expect-revision", "1")["revision"], 1)
        # What a recipe must consist of is up to its bundle.
        kept = self.data("recipe", "get", "baseline")
        own = {"bundle": self.ref, "formula": kept["formula"], "ingredients": [
            *example("recipe create")["ingredients"], kept["ingredients"][0]]}
        self.assertEqual(self.give("recipe validate", **own), self.give("recipe create", **own))
        self.kitchen()
        made = self.give("plan create", "--recipe", "baseline")
        self.assertTrue(self.give("plan approve", made["id"], "--revision", "1"))
        self.give("run start", "--plan", made["id"], "--revision", "1")
        run_id = NAMES["2027-01-02-1"]
        self.give("run event", run_id)
        self.give("run advance", run_id, "--step", STEPS[0], "--basis", "user_confirmed")
        self.give("run pause", run_id)
        self.give("run resume", run_id)
        picture = self.tmp / "a.jpg"
        picture.write_bytes(JPEG)
        self.give("run attach", run_id, str(picture))
        for step_id in STEPS[1:]:
            self.data("run", "advance", run_id, "--step", step_id, "--basis", "user_confirmed")
        self.assertEqual(self.give("run finish", run_id)["status"], "finished")
        self.give("review save", run_id, evaluation={"chew": 3})
        self.give("findings add")
        self.data("run", "start", "--plan", made["id"], "--revision", "1")
        self.assertEqual(self.give("run abandon", "2026-12-30-2")["status"], "abandoned")
        self.assertEqual(self.tried, set(TAKES_INPUT))

    def test_an_example_is_short(self):
        for command in TAKES_INPUT:
            with self.subTest(command=command):
                self.assertLess(len(json.dumps(example(command))), 700)


if __name__ == "__main__":
    unittest.main()
