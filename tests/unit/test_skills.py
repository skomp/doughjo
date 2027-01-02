"""The skills, the shared knowledge and the documents, held against the real program.

What a coach is told to type is parsed by the real parser, and every input shown is given to the
real command in a temporary workspace. Words in capitals stand for values; ``VALUES`` has them.
"""

import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from doughjo import bundle, catalog, cli, page, picture
from doughjo.errors import EXIT_STATUS, DoughjoError
from tests import ROOT
from tests.unit.test_cli import run_main

NAMES = ("start", "setup", "catalog", "bundle", "plan", "bake", "resume", "review", "history",
         "learn", "status", "show", "export")
CONTRACT = "`doughjo guide coaching-contract`"
ONE_COMMAND = ("**Run each `doughjo` command in a call of its own, with nothing beside it:** no `;`, `&&`, "
               "`echo` or `cd`. The exit code is shown anyway.")
KNOWN_KEYS = {"description", "argument-hint", "user-invocable", "allowed-tools"}
# What may run without a prompt: it neither writes a record nor uses the network.
READING = {
    "workspace show", "profile get", "calc", "catalog list", "catalog status",
    "catalog discover --offline", "bundle list", "bundle inspect", "recipe list", "recipe get",
    "recipe validate", "plan list", "plan get", "plan validate", "run status", "review form",
    "review show", "findings list", "history list", "history compare", "bundle show",
    "bundle read", "guide"}
# These write down what the person reports, and nothing else. A prompt for each is in the way.
STEPPING = {"run advance", "run at", "run heat", "run prepare", "run note", "run reopen",
            "run changed", "run skip", "run pause", "run resume"}
# Each needs a yes of its own, and the text says so just before it.
ASKING = ("workspace init", "bundle install", "bundle update", "bundle select", "catalog add",
          "catalog remove", "plan approve", "run start", "run abandon", "export", "page RECIPE --share")
# What has a short command, by the type of the event.
SHORT_FORMS = {"step_completed", "reconciled", "step_reopened", "step_skipped",
               "preparation_started", "preparation_done", "deviation_reported"}
# These belong to a bundle. ``doughjo`` is one word and does not count.
PRODUCT = re.compile(
    r"\b(dough\w*|proof\w*|proving|knead\w*|scor(e[sd]?|ing)|ovens?|yeasts?|flours?|br(ö|oe)tchen|"
    r"rolls?|breads?|crumbs?|crusts?|trays?)\b", re.IGNORECASE)
PRODUCT_EXCEPTIONS = {"doughjo"}

SKILLS = {name: ROOT / "skills" / name / "SKILL.md" for name in NAMES}
RECORDING = ROOT / "knowledge/shared/measurement-and-provenance.md"
DURING = ROOT / "knowledge/shared/during-a-bake.md"
NO_MATCH = ROOT / "knowledge/shared/no-matching-bundle.md"
RECIPES = ROOT / "knowledge/shared/recipes-and-references.md"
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
    "PREPARATION": "heat-oven", "MEASUREMENT": "water_temperature", "PROPOSAL": "proposal-1",
    "EVENT": "event-1", "RECIPE": "baseline", "BUNDLE": "boil-and-bake", "ID": "boil-and-bake",
    "CATALOG": "mine", "C": "mine", "SOURCE": "local:/bundles/boil-and-bake",
    "VERSION": "0.1.0", "V": "0.1.0", "PREFIX": "0a1b", "QUESTION": "stove",
    "EQUIPMENT": "tray", "HEATED": "oven", "FIELD": "chew", "DIR": "out", "PATH": "bundles/x",
    "FILE": "photo.png", "INGREDIENT": "main", "ROLE": "flour",
}
_PROFILE = "doughjo profile update --expect-revision N --input -"
_EVENT = "doughjo run event RUN --input -"
# JSON in the running text, by its first key: the command it is for, and the input around it.
FRAGMENTS = {
    "language": (_PROFILE, "{%s}"),
    "$remove": (_PROFILE, '{"equipment": {"EQUIPMENT": %s}}'),
    "type": ("doughjo catalog add --input -", '{"id": "CATALOG", "source": %s}'),
    "masses": ("doughjo review save RUN --input -",
               '{"target": "x", "cooling_minutes": 60, "evaluation": {"FIELD": 3}, %s}'),
}
# In backticks, but not a name from an answer or an input.
OTHER_NAMES = {"doughjo", "git", "http", "bundle.json", "allow", "cat", "cd", "echo", "guide"}
# Values that need a rare situation, and two optional fields that the test bundle does not use.
# They are looked up in the program instead.
RARE = {
    "auth_failed", "choices", "clock_behind", "clock_contradicts", "conflict", "contradicted",
    "derived_from", "equipment_unavailable", "heat_left_on", "heat_reported_in_part", "in_pieces",
    "invalid", "late_heat_not_applied", "later_step_not_changed", "no_known_change", "not_asked",
    "not_counted_as_heat", "not_scaled", "out_of_range", "own_words", "own_words_of_bakes", "paused",
    "photo_missing", "photo_not_cleaned", "photo_not_shown", "photo_with_metadata", "photos_left_out", "pictures_left_out", "preparation_timing_unknown",
    "preparation_too_late", "proposal_exceeds_rating", "rating_implausible", "rating_kept",
    "rating_unknown", "readiness_unknown", "record_cut_off", "reference_missing",
    "removed", "report_not_applied", "review_damaged", "run_damaged", "several_changes", "single_change", "stale",
    "supported", "temperature_exceeds_rating", "unavailable", "user_confirmed", "user_reported",
    "warning", "workflow_changed"}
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
        with contextlib.redirect_stdout(io.StringIO()):
            cli._parser().parse_args(words)
    except DoughjoError as error:
        return error.message
    except SystemExit:
        pass  # --help
    return None


def _groups() -> dict:
    action = next(a for a in cli._parser()._actions if a.dest == "group")
    return action.choices


def fragments(text: str) -> list:
    """Every piece of JSON in the running text."""
    return [span for span in spans(text) if re.match(r'\{?"\$?\w+": ', span)]


def around(fragment: str) -> tuple:
    """``(command, input)`` with which ``fragment`` can be run."""
    command, frame = FRAGMENTS[re.search(r'"(\$?\w+)"', fragment)[1]]
    return command, frame.replace("%s", fragment)


def options_of(command: str) -> set:
    """The options that the real parser knows for the command that ``command`` begins with."""
    parser = cli._parser()
    for word in filled(command).split()[1:3]:
        choices = next((a.choices for a in parser._actions if isinstance(a.choices, dict)), {})
        parser = choices.get(word, parser)
    return {option for action in parser._actions for option in action.option_strings}


def unknown_options(text: str) -> list:
    """The options named on their own that no command shown in ``text`` has."""
    known = set().union(*(options_of(command) for command in commands(text)))
    named = [span.split()[0] for span in spans(text) if span.startswith("--")]
    return [option for option in named if option not in known]


def names_in(text: str) -> set:
    """The names in backticks, such as those of a field; a path counts as its parts."""
    whole = {span for span in spans(text) if re.fullmatch(r"[a-z]+(_[a-z]+)*(\.[a-z_]+)*", span)}
    return {part for span in whole - OTHER_NAMES for part in span.split(".")}


def words_of(value) -> set:
    """Every key and every string in ``value``, however deep."""
    if isinstance(value, dict):
        return set(value).union(*map(words_of, value.values()))
    if isinstance(value, list):
        return set().union(*map(words_of, value))
    return {value} if isinstance(value, str) else set()


def unquoted_paths(text: str) -> list:
    """The commands in which a path of the person stands without single quotes."""
    return [c for c in commands(text) if re.search(r"(?<!')\b(FILE|DIR)\b(?!')", c)]


def _command(line: str) -> str:
    return " ".join(line.split()[1:3])


def headings_of(text: str) -> list:
    return re.findall(r"^#+ (.*)$", _FENCE.sub("", text), re.MULTILINE)


def section(path: Path, heading: str) -> str:
    """The text below ``heading``, up to the next one of level two."""
    return path.read_text("utf-8").split(f"## {heading}\n")[1].split("\n## ")[0]


def sections_named(text: str) -> list:
    """The sections that ``text`` points to: ``see "X"``, ``with "X"`` or ``"X" in``."""
    text = " ".join(text.split())
    return re.findall(r'(?:[Ss]ee|with) "([A-Z][^"]*)"', text) + re.findall(
        r'"([A-Z][^".?!]*)" in (?:the|`doughjo guide)', text)


def missing_guides(text: str) -> list:
    """The guides named in ``text`` that the program cannot print."""
    return [name for name in re.findall(r"doughjo guide ([\w-]+)", text)
            if not (ROOT / "knowledge/shared" / f"{name}.md").is_file()]


def needless_json(text: str) -> list:
    """What is shown as JSON although a short command records the same."""
    events = [line for language, body in blocks(text) if language == "jsonl"
              for line in body.splitlines()] + [body for _, body in heredocs(text)]
    found = []
    for event in (e for shown in events for e in _listed(json.loads(shown))):
        data = event.get("data", {})
        things = event.get("equipment")
        if set(event) == {"statement"}:
            found.append("statement")
        if isinstance(things, dict) and all(
                set(thing) <= {"available", "max_temperature_c"} for thing in things.values()):
            found.append("equipment")
        if event.get("type") in SHORT_FORMS or (
                event.get("type") == "observation" and data.get("kind") != "correction"):
            found.append(event["type"])
    return found


def _listed(value) -> list:
    return value if isinstance(value, list) else [value]


def joined(text: str) -> list:
    """The lines in shell blocks that do more than one ``doughjo`` command."""
    lines = [line.strip() for language, block in blocks(text) if language == "sh"
             for line in _HEREDOC.sub(r"\1", block).splitlines() if line.strip()]
    return [line for line in lines if not line.startswith("doughjo ")
            or re.search(r"&&|;|\|", re.sub(r"'[^']*'", "", line))]


def unasked(text: str) -> list:
    """The commands in ``ASKING`` without a yes in the 250 characters before them, or before the
    block they stand in, and below the same heading."""
    fences = [(m.start(), m.end()) for m in _FENCE.finditer(text)]
    found = []
    for command in re.finditer(r"doughjo (%s)\b" % "|".join(ASKING), text):
        start = next((a for a, b in fences if a < command.start() < b), command.start())
        before = re.split(r"^#+ .*$", text[:start], flags=re.MULTILINE)[-1]
        if not re.search(r"\byes\b", before[-250:]):
            found.append(command[1])
    return found


class CheckersTest(unittest.TestCase):
    """The checks below find what they are there to find."""

    def test_a_command_without_a_yes_is_found(self):
        self.assertEqual(unasked("Ask. After a yes: `doughjo catalog add --input -`."), [])
        self.assertEqual(unasked("Then `doughjo catalog add --input -` after a yes."), ["catalog add"])
        self.assertEqual(unasked("A yes.\n\n## Next\n\n`doughjo export plan PLAN`"), ["export"])
        block = "```sh\n%sdoughjo run start --at now\n```" % ("# a line\n" * 50)
        self.assertEqual(unasked("After a yes:\n\n" + block), [])
        self.assertEqual(unasked("Then:\n\n" + block), ["run start"])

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

    def test_a_missing_guide_is_found(self):
        self.assertEqual(missing_guides("`doughjo guide none` `doughjo guide coaching-contract`"),
                         ["none"])

    def test_a_reference_to_a_section_is_found(self):
        self.assertEqual(sections_named('see\n"A change". Begin with "Coming back" in the guide.'),
                         ["A change", "Coming back", "Coming back"])

    def test_needless_json_and_joined_commands_are_found(self):
        text = ("```jsonl\n{\"type\": \"reconciled\"}\n{\"type\": \"deviation_proposed\"}\n```\n"
                "```sh\ndoughjo run status; echo $?\ndoughjo run note RUN --text 'a; b'\n```\n")
        self.assertEqual(needless_json(text), ["reconciled"])
        self.assertEqual(joined(text), ["doughjo run status; echo $?"])
        text = "```sh\ndoughjo plan approve PLAN --input - <<'JSON'\n%s\nJSON\n```\n"
        for data, found in (('{"statement": "yes"}', ["statement"]),
                            ('{"equipment": {"x": {"available": true}}}', ["equipment"]),
                            ('{"equipment": {"x": {"note": "old"}}}', []),
                            ('{"BUNDLE": {"QUESTION": "x"}}', [])):
            with self.subTest(data):
                self.assertEqual(needless_json(text % data), found)

    def test_a_wrong_option_is_found(self):
        text = "`doughjo run start --plan PLAN --revision N`, or `--minutes-back 5`, `--at now`"
        self.assertEqual(unknown_options(text), ["--minutes-back"])

    def test_json_in_the_text_is_found(self):
        self.assertEqual(fragments('`"late": true` `{"$remove": true}` `x` "a": 1'),
                         ['"late": true', '{"$remove": true}'])

    def test_names_are_found(self):
        self.assertEqual(names_in("`can_finish` `elapsed.minutes` `git` `run-x` `a b`"),
                         {"can_finish", "elapsed", "minutes"})

    def test_a_path_without_quotes_is_found(self):
        self.assertEqual(unquoted_paths("`doughjo run attach RUN FILE`"),
                         ["doughjo run attach RUN FILE"])
        self.assertEqual(unquoted_paths("`doughjo run attach RUN 'FILE'`"), [])

    def test_a_product_word_is_found(self):
        self.assertTrue(PRODUCT.search("Knead the dough"))
        self.assertFalse(PRODUCT.search("bake, heat and time"))


class SkillsTest(unittest.TestCase):
    def test_there_are_exactly_these_skills(self):
        self.assertEqual({path.name for path in (ROOT / "skills").iterdir()}, set(NAMES))

    def test_frontmatter(self):
        for name, path in SKILLS.items():
            with self.subTest(name):
                head = frontmatter(path.read_text("utf-8"))
                self.assertLessEqual(set(head), KNOWN_KEYS)
                self.assertNotIn("disable-model-invocation", head)

    def test_every_description_says_when(self):
        """Everyday language starts a skill, and the description is all that Claude sees of it."""
        for name, path in SKILLS.items():
            with self.subTest(name):
                description = frontmatter(path.read_text("utf-8"))["description"]
                self.assertIn("Use when", description)
                self.assertIn("Doughjo", description)
                self.assertLessEqual(len(description), 400)

    def test_the_sentences_in_a_description_are_about_baking(self):
        """One that a programmer could say as well would start the skill in a program's folder."""
        baking = re.compile(r"\bbak(e|ing)|\bback[a-z-]|gebäck|gebacken|küche|knusprig|\bbowl", re.IGNORECASE)
        for name, path in SKILLS.items():
            description = frontmatter(path.read_text("utf-8"))["description"]
            sentences = re.findall(r'"([^"]+)"', description)
            self.assertGreater(len(sentences), 1, name)
            for sentence in sentences:
                with self.subTest(name, sentence=sentence):
                    self.assertRegex(sentence, baking)

    def test_a_sentence_that_could_mean_a_program_starts_nothing(self):
        """In live conversations, "What did I change last time?" in a program's folder did."""
        for name in ("bundle", "plan", "review", "history", "status", "show", "export"):
            with self.subTest(name):
                description = frontmatter(SKILLS[name].read_text("utf-8"))["description"]
                self.assertIn("Use when the person speaks of baking and ", description)
                self.assertIn("could as well mean code, files or a project", description)

    def test_what_needs_a_yes_asks_for_it_just_before(self):
        seen = set()
        for path in (*SKILLS.values(), *KNOWLEDGE):
            text = path.read_text("utf-8")
            seen |= {name for name in ASKING if f"doughjo {name}" in text}
            with self.subTest(path.relative_to(ROOT)):
                self.assertEqual(unasked(text), [])
        self.assertEqual(seen, set(ASKING))

    def test_a_page_for_others_is_not_the_one_for_themselves(self):
        """``--share`` leaves the personal things out; without it they are on the page."""
        others = section(SKILLS["show"], "To pass on")
        for command in commands(others):
            if command.startswith("doughjo page"):
                self.assertIn("--share", command)
        text = " ".join(others.split())
        self.assertIn("**Photos and ratings** only if the person asks for them and says a clear yes", text)
        self.assertIn("never pass on the page made for themselves", text)
        self.assertLess(text.index("doughjo review show RUN"), text.index("`--with-bakes`"))
        self.assertNotIn("--with-bakes", section(SKILLS["show"], "For themselves"))

    def test_a_readable_recipe_is_made_in_one_place(self):
        for path in (*SKILLS.values(), *KNOWLEDGE):
            with self.subTest(path.relative_to(ROOT)):
                shown = [c for c in commands(path.read_text("utf-8")) if c.startswith("doughjo page")]
                self.assertEqual(bool(shown), path == SKILLS["show"])
        self.assertIn("/doughjo:show", SKILLS["export"].read_text("utf-8"))
        self.assertIn("/doughjo:export", SKILLS["show"].read_text("utf-8"))

    def test_every_warning_about_a_page_is_explained(self):
        table = section(SKILLS["show"], "Warnings and errors")
        codes = {code for row in re.findall(r"^\| (`.*?) \|", table, re.MULTILINE)
                 for code in re.findall(r"`([a-z_]+)`", row)}
        core = (ROOT / "core/doughjo/page.py").read_text("utf-8")
        self.assertGreater(len(codes), 5)
        self.assertEqual(codes, set(re.findall(
            r'"((?:own|photos?|pictures|review|run)_\w+)",', core)))

    def test_no_recipe_is_given_instead_of_a_bundle(self):
        ban = " ".join(section(NO_MATCH, "No recipe instead").split())
        self.assertIn("**Give no recipe, no amount, no temperature and no procedure for the wish:**", ban)
        self.assertIn("without the plugin", ban)
        self.assertIn("Only a clear yes to developing one is a yes", section(NO_MATCH, "Offer, and wait"))
        self.assertIn("Give no recipe and no procedure", SKILLS["start"].read_text("utf-8"))

    def test_the_contract_names_all_that_needs_a_yes(self):
        rule = section(ROOT / "knowledge/shared/coaching-contract.md", "Yes means yes")
        rule = " ".join(rule.split("\n- ")[1].split())
        for word in ("folder", "source", "catalogue", "plan", "start", "giving up", "export",
                     "page to pass on"):
            with self.subTest(word):
                self.assertIn(word, rule)
        self.assertIn("clear yes", rule)

    def test_no_match_is_said_in_one_place(self):
        for name, path in SKILLS.items():
            text = " ".join(path.read_text("utf-8").split())
            with self.subTest(name):
                self.assertNotIn("not supported yet", text)
                if name in ("start", "setup", "catalog"):
                    self.assertIn("`doughjo guide no-matching-bundle`", text)

    def test_the_guide_for_no_match_covers_every_status(self):
        text = NO_MATCH.read_text("utf-8")
        self.assertLessEqual({"fresh", "stale", "unavailable", "invalid", "auth_failed",
                              "warnings"}, names_in(text))
        self.assertIn("doughjo-authoring:create", text)

    def test_a_published_recipe_is_not_what_is_made(self):
        ban = " ".join(section(RECIPES, "What a published recipe is").split())
        for words in ("Never: - present the published recipe as the one that is made",
                      "- call a recipe tested because its original was published",
                      "- fill in what the source does not state, not even with a usual value"):
            self.assertIn(words, ban)
        self.assertLessEqual({"not_stated", "ingredients", "parameters", "changes"}, names_in(ban))
        change = " ".join(section(RECIPES, "Another process").split())
        self.assertIn("Never put in another `workflow` without saying so and getting a yes", change)

    def test_what_is_said_about_another_process_has_no_word_of_the_files(self):
        table = section(RECIPES, "Another process").split("|---|")[-1]
        said = re.findall(r'"([^"]+)"', table)
        self.assertGreater(len(said), 3)
        for sentence in said:
            self.assertNotRegex(sentence, r"(?i)workflow|reference|release|revision|snapshot|_")

    def test_one_recipe_needs_no_further_guide(self):
        """Only the contract names the guide, with its condition, so nothing gets longer else."""
        guide = "`doughjo guide recipes-and-references`"
        for path in (*SKILLS.values(), *KNOWLEDGE):
            text = " ".join(path.read_text("utf-8").split())
            with self.subTest(path.relative_to(ROOT)):
                self.assertEqual(guide in text, path.name == "coaching-contract.md")
                if guide in text:
                    self.assertIn("If `bundle.json` has more than one of `baseline_recipes`, or any "
                                  f"`references`, read {guide}", text)
                    # A bundle with one recipe can bring these as well.
                    self.assertIn("Read it also when a finding is `workflow_changed` or "
                                  "`reference_missing`, or an error has the path "
                                  "`recipe#/workflow`", text)

    def test_looking_for_a_product_writes_nothing(self):
        """``start`` works without a workspace and makes none."""
        for path in (SKILLS["start"], NO_MATCH):
            for command in commands(path.read_text("utf-8")):
                with self.subTest(path.relative_to(ROOT), command=command):
                    self.assertTrue(any(
                        command.removeprefix("doughjo ").startswith(reading)
                        for reading in READING | {"catalog discover", "catalog refresh"}))

    def test_what_runs_without_a_prompt(self):
        for name, path in SKILLS.items():
            for rule in frontmatter(path.read_text("utf-8"))["allowed-tools"].split(", "):
                with self.subTest(name, rule=rule):
                    match = re.fullmatch(r"Bash\(doughjo ([^*()]+?)( \*)?\)", rule)
                    self.assertIsNotNone(match)
                    allowed = (STEPPING if name in ("bake", "resume") else
                               {"run note", "run heat"} if name == "review" else set())
                    self.assertIn(match[1], READING | allowed)

    def test_every_skill_reads_the_contract_first_and_does_not_repeat_it(self):
        for name, path in SKILLS.items():
            with self.subTest(name):
                body = path.read_text("utf-8").split("---\n", 2)[2]
                first = next(line for line in body.splitlines()
                             if line and not line.startswith("#"))
                self.assertIn("First read", first)
                self.assertIn(CONTRACT, first)
                opening = " ".join(body.split("\n\n")[1].split())
                self.assertIn(ONE_COMMAND, opening)  # the first call comes before the contract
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

    def test_the_warnings_named_for_a_bake_exist(self):
        table = DURING.read_text("utf-8").split("## Warnings")[1].split("\n## ")[0]
        codes = [code for row in re.findall(r"^\| (`.*?) \|", table, re.MULTILINE)
                 for code in re.findall(r"`([a-z_]+)`", row)][1:]
        core = "".join(p.read_text("utf-8") for p in (ROOT / "core/doughjo").glob("*.py"))
        self.assertGreater(len(codes), 5)
        self.assertEqual([code for code in codes if f'"{code}"' not in core], [])

    def test_no_product_words(self):
        for path in (*SKILLS.values(), *KNOWLEDGE):
            for number, line in enumerate(path.read_text("utf-8").splitlines(), 1):
                found = {match[0].lower() for match in PRODUCT.finditer(line)}
                with self.subTest(f"{path.relative_to(ROOT)}:{number}"):
                    self.assertEqual(found - PRODUCT_EXCEPTIONS, set())


def anchors(text):
    """The names GitHub gives to the headings of a Markdown text."""
    return {re.sub(r"[^\w\- ]", "", heading.lower()).strip().replace(" ", "-")
            for heading in re.findall(r"^#+ (.+)$", text, re.M)}


class ReferencesTest(unittest.TestCase):
    def test_guides_named_exist_and_no_path_into_the_plugin_is_left(self):
        for path in (*SKILLS.values(), *KNOWLEDGE):
            text = path.read_text("utf-8")
            with self.subTest(path.relative_to(ROOT)):
                self.assertEqual(missing_guides(text), [])
                self.assertNotIn("CLAUDE_PLUGIN_ROOT", text)
                self.assertNotIn("bundle show", text)

    def test_sections_named_exist(self):
        """A rule that moves takes the references to it along."""
        texts = {path: path.read_text("utf-8") for path in (*SKILLS.values(), *KNOWLEDGE)}
        headings = {heading for text in texts.values() for heading in headings_of(text)}
        total = 0
        for path, text in texts.items():
            for name in sections_named(text):
                total += 1
                with self.subTest(path.relative_to(ROOT), section=name):
                    self.assertIn(name, headings)
        self.assertGreater(total, 6)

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
                    target = (path.parent / file).resolve() if file else path
                    self.assertTrue(target.is_relative_to(ROOT) and target.is_file())
                    if heading:
                        self.assertIn(heading, anchors(target.read_text("utf-8")))

    def test_the_version_is_the_same_everywhere(self):
        version = json.loads((ROOT / ".claude-plugin/plugin.json").read_text("utf-8"))["version"]
        newest = headings_of((ROOT / "CHANGELOG.md").read_text("utf-8"))[1]
        self.assertEqual(newest.split()[0], version)
        self.assertIn(f"version {version}.", (ROOT / "README.md").read_text("utf-8"))

    def test_the_marketplace_file_names_both_plugins(self):
        market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text("utf-8"))
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text("utf-8"))
        self.assertEqual([(p["name"], p["source"]) for p in market["plugins"]],
                         [(plugin["name"], "./"),
                          ("doughjo-authoring",
                           {"source": "github", "repo": "skomp/doughjo-authoring"})])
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

    def test_every_option_named_alone_belongs_to_a_command_of_the_same_file(self):
        for path in (*SKILLS.values(), *KNOWLEDGE, *GUIDES):
            with self.subTest(path.relative_to(ROOT)):
                self.assertEqual(unknown_options(path.read_text("utf-8")), [])

    def test_a_path_is_always_quoted(self):
        for path in (*SKILLS.values(), *KNOWLEDGE, *GUIDES):
            with self.subTest(path.relative_to(ROOT)):
                self.assertEqual(unquoted_paths(path.read_text("utf-8")), [])

    def test_every_skill_that_writes_shows_how(self):
        self.assertIn("doughjo plan approve PLAN --revision N --statement",
                      SKILLS["plan"].read_text("utf-8"))
        for name in ("setup", "catalog", "plan", "review"):
            with self.subTest(name):
                self.assertTrue(heredocs(SKILLS[name].read_text("utf-8")))

    def test_no_json_where_there_is_a_short_command(self):
        for path in (*SKILLS.values(), *KNOWLEDGE):
            with self.subTest(path.relative_to(ROOT)):
                self.assertEqual(needless_json(path.read_text("utf-8")), [])

    def test_every_call_is_one_command(self):
        for path in (*SKILLS.values(), *KNOWLEDGE):
            with self.subTest(path.relative_to(ROOT)):
                self.assertEqual(joined(path.read_text("utf-8")), [])

    def test_json_is_valid(self):
        for path in (*SKILLS.values(), *KNOWLEDGE, *GUIDES):
            text = path.read_text("utf-8")
            parts = [body for language, body in blocks(text) if language == "json"]
            parts += [line for language, body in blocks(text) if language == "jsonl"
                      for line in body.splitlines()]
            parts += [body for _, body in heredocs(text)]
            parts += [span if span[0] == "{" else f"{{{span}}}" for span in fragments(text)]
            for part in parts:
                with self.subTest(path.relative_to(ROOT), part=part[:60]):
                    json.loads(part)

    def test_permission_rules_in_the_user_guide(self):
        text = (ROOT / "docs/user-guide.md").read_text("utf-8")
        settings = [json.loads(body) for language, body in blocks(text) if language == "json"]
        rules = [rule for entry in settings for rule in entry["permissions"]["allow"]]
        self.assertTrue(rules)
        for rule in rules:
            with self.subTest(rule):
                skill = re.fullmatch(r"Skill\(doughjo:(\w+)\)", rule)
                if skill:
                    self.assertIn(skill[1], ("bake", "resume"))
                    continue
                command = re.fullmatch(r"Bash\(doughjo ([^*()]+?)( \*)?\)", rule)[1]
                self.assertIn(command, READING | STEPPING)
        guide = (ROOT / "knowledge/shared/fewer-questions.md").read_text("utf-8")
        self.assertEqual([json.loads(body) for language, body in blocks(guide)
                          if language == "json"], settings)
        lifted = {f"Bash(doughjo {command} *)" for command in STEPPING}
        self.assertLessEqual(lifted, set(rules))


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
        cls.given = {}
        cls._prepare()

    @classmethod
    def call(cls, *words, data=None):
        stdin = b"" if data is None else (
            data if isinstance(data, str) else json.dumps(data)).encode("utf-8")
        status, out = run_main(list(words), stdin)
        if not status and words[0] == "guide" or "read" in words[1:2] and not out.startswith("{"):
            return out  # a text, not JSON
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
        cls.values.update(RECIPE=recipe, RUN=run, RUN_A=run, RUN_B=f"{run[:-1]}2",
                          PLAN=waiting, DIR=str(cls.temp / "out"))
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
        for number in (1, 2):
            if number == 2:
                run = cls.call("run", "start", "--plan", approved, "--revision", "1")["run_id"]
            cls.call("run", "event", run, "--input", "-", data=[
                {"type": "reconciled", "step_id": "cool", "data": {"reason": "x"}},
                {"type": "step_skipped", "step_id": "cool"}])
            cls.call("run", "finish", run)
        cls._prepare_several()

    @classmethod
    def _prepare_several(cls):
        """A workspace with a bundle that has two workflows and a reference."""
        cls.made["several"] = cls.temp / "several"
        cls.made["several"].mkdir()
        cls.several = cls.temp / "two-ways"
        shutil.copytree(ROOT / "tests/fixtures/bundles/two-ways", cls.several)
        listed = cls.temp / "several.json"
        listed.write_text(json.dumps({"catalog_version": 1, "bundles": [{
            "id": "two-ways", "title": {"en": "x"}, "version": "0.1.0",
            "source": {"type": "local", "path": str(cls.several)}}]}), "utf-8")
        with mock.patch.dict(os.environ, {"DOUGHJO_WORKSPACE": str(cls.made["several"]),
                                          "XDG_CONFIG_HOME": str(cls.temp / "config-several")}):
            cls.call("workspace", "init", "--language", "en", "--timezone", "Europe/Berlin")
            cls.call("catalog", "add", "--input", "-",
                     data={"id": "first", "source": {"type": "file", "path": str(listed)}})
            cls.call("bundle", "install", "two-ways", "--trust-source", f"local:{cls.several}")
            cls.call("bundle", "select", "two-ways")

    def own(self, **changes):
        """A recipe of the person's own, made from the one that waits overnight."""
        recipe = self.call("recipe", "get", "slow")
        del recipe["revision"]
        recipe.update(id="my-slow", parent_revision=None,
                      derived_from={"id": "slow", "revision": 1}, **changes)
        return recipe

    def refused(self, *words, data=None):
        """The exit status and the paths in the details of a command that fails."""
        status, out = run_main(list(words), b"" if data is None else json.dumps(data).encode())
        details = json.loads(out)["error"]["details"]
        return status, [detail["path"] for detail in details]

    def test_what_is_said_about_another_process_answers_a_real_finding(self):
        table = section(RECIPES, "Another process")
        for text in ("`workflow_changed` when you check a recipe",
                     "`workflow_changed` in a plan", "`reference_missing` in a plan",
                     "exit 2, path `recipe#/workflow`, when you make a plan",
                     "exit 2, path `recipe#/workflow`, when you check or store a recipe",
                     "exit 3, path `recipe#/workflow`"):
            self.assertIn(f"| {text} |", table)
        with self.fresh("several") as folder:
            other = self.own(workflow="direct", step_overrides={})
            found = self.call("recipe", "validate", "--input", "-", data=other)["findings"]
            self.assertEqual([f["code"] for f in found], ["workflow_changed"])
            without = self.own()
            del without["workflow"]
            self.assertEqual(self.refused("recipe", "create", "--input", "-", data=without),
                             (2, ["recipe#/workflow"]))
            self.call("recipe", "create", "--input", "-", data=other)
            self.release("0.2.0", self.release_without_the_night)
            self.assertEqual(self.refused("plan", "create", "--recipe", "slow"),
                             (2, ["recipe#/workflow"]))
            found = self.call("plan", "create", "--recipe", "my-slow")["findings"]
            self.assertIn("reference_missing", [f["code"] for f in found])

    def release(self, version, change):
        """Install and select another release of the bundle with several processes."""
        root = Path(tempfile.mkdtemp(dir=self.temp))
        made = root / "bundle"
        shutil.copytree(self.several, made)
        change(made)
        listed = root / "listed.json"
        listed.write_text(json.dumps({"catalog_version": 1, "bundles": [{
            "id": "two-ways", "title": {"en": "x"}, "version": version,
            "source": {"type": "local", "path": str(made)}}]}), "utf-8")
        name = f"v{version.replace('.', '-')}"
        self.call("catalog", "add", "--input", "-",
                  data={"id": name, "source": {"type": "file", "path": str(listed)}})
        self.call("bundle", "install", "two-ways", "--catalog", name,
                  "--trust-source", f"local:{made}")
        self.call("bundle", "select", "two-ways", "--version", version)

    def older_form(self, folder):
        """A release of version 1, with the process that waits overnight."""
        for name, changes, gone in (
                ("bundle.json", {"version": "0.0.9", "schema_version": 1,
                                 "workflow": "workflows/overnight.json",
                                 "baseline_recipes": ["recipes/slow.json"]},
                 ("workflows", "references")),
                ("recipes/slow.json", {"id": "old", "bundle": {
                    "id": "two-ways", "version": "0.0.9"}}, ("workflow", "based_on"))):
            value = {**json.loads((folder / name).read_text("utf-8")), **changes}
            for key in gone:
                del value[key]
            (folder / name).write_text(json.dumps(value), "utf-8")
        for name in ("recipes/quick.json", "workflows/direct.json", "references/school.json"):
            (folder / name).unlink()

    def error(self, *words, data=None):
        status, out = run_main(list(words), b"" if data is None else json.dumps(data).encode())
        return status, json.loads(out)["error"]["message"]

    def test_the_way_out_of_a_lost_process_can_be_followed(self):
        """Word by word as the guide has it, from ``recipe get`` to a plan."""
        text = " ".join(section(RECIPES, "Another process").split())
        for rule in ("Start from `doughjo recipe get RECIPE`, as `/doughjo:plan` says",
                     "`bundle`: `selected_bundle` from `doughjo workspace show`",
                     "`workflow`: one of those the message lists",
                     "Leave out the keys that the message names for it",
                     "`step_overrides`: only steps that the new process has"):
            self.assertIn(rule, text)
        self.assertIn("Set `bundle` to `selected_bundle` from `doughjo workspace show`",
                      " ".join(SKILLS["plan"].read_text("utf-8").split()))
        for start, recipe in ((None, "slow"), (self.older_form, "old")):
            with self.subTest(recipe=recipe), self.fresh("several"):
                if start:
                    self.release("0.0.9", start)
                self.release("0.2.0", self.release_without_the_night)
                status, message = self.error("plan", "create", "--recipe", recipe)
                self.assertEqual(status, 2)
                new = self.call("recipe", "get", recipe)
                origin = {"id": recipe, "revision": new.pop("revision")}
                new.update(id=f"my-{recipe}", parent_revision=None, derived_from=origin)
                # As the circle began: with the version that the recipe still names.
                if start:
                    status, circle = self.error("recipe", "validate", "--input", "-",
                                                data={**new, "workflow": "direct"})
                    self.assertEqual((status, "unknown key" in circle), (2, True))
                new["bundle"] = self.call("workspace", "show")["selected_bundle"]
                [there] = re.findall(r"has only: ([\w, -]+)\.", message)
                new["workflow"] = there.split(", ")[0]
                for left_out in re.findall(r"leave out ([^;.]*)", message):
                    for key in re.findall(r"'(\w+)'", left_out):
                        new.pop(key)
                steps = [step["id"] for step in json.loads(
                    (self.several / "workflows/direct.json").read_text("utf-8"))["steps"]]
                new["step_overrides"] = {step: change for step, change
                                         in new["step_overrides"].items() if step in steps}
                found = self.call("recipe", "validate", "--input", "-", data=new)["findings"]
                self.assertEqual([f["code"] for f in found], ["workflow_changed"])
                self.call("recipe", "create", "--input", "-", data=new)
                made = self.call("plan", "create", "--recipe", new["id"])
                self.assertEqual({f["code"] for f in made["findings"]}, {"equipment_unknown"})

    def test_after_an_update_that_failed_the_older_version_is_still_in_use(self):
        text = " ".join((ROOT / "knowledge/shared/installing-a-bundle.md").read_text("utf-8").split())
        self.assertIn("Whatever was installed and selected before is still there and in use", text)
        with self.fresh("several"):
            broken = json.loads((self.several / "bundle.json").read_text("utf-8"))
            self.addCleanup((self.several / "bundle.json").write_text, json.dumps(broken), "utf-8")
            before = (self.call("bundle", "list"), self.call("workspace", "show"))
            for change in ({"schema_version": 9}, {"version": "0.2.0", "name": 5}):
                (self.several / "bundle.json").write_text(json.dumps({**broken, **change}), "utf-8")
                status, _ = self.error("bundle", "update", "two-ways",
                                       "--trust-source", f"local:{self.several}")
                self.assertEqual(status, 2)
                self.assertEqual((self.call("bundle", "list"), self.call("workspace", "show")),
                                 before)
            self.call("plan", "create", "--recipe", "slow")

    def test_the_guide_reads_a_bundle_with_one_process_and_several_recipes(self):
        text = " ".join(section(RECIPES, "Choose a recipe together").split())
        self.assertIn("`workflows` (or `workflow`)", text)
        self.assertIn("`in_selected_bundle` is false", text)

    def test_what_a_newer_program_installed_is_not_called_damaged(self):
        text = " ".join(section(ROOT / "knowledge/shared/coaching-contract.md",
                                "A damaged record").split())
        self.assertIn("If the message says that a newer Doughjo is needed, nothing is damaged", text)

    def test_an_update_to_another_process_warns_in_a_plan(self):
        """A bundle of version 1, with one recipe, whose next release has another process."""
        with self.fresh("over") as folder:
            newer = folder / "newer"
            shutil.copytree(ROOT / "tests/fixtures/bundles/boil-and-bake", newer)
            for name, change in (
                    ("bundle.json", lambda v: v.update(version="0.2.0")),
                    ("recipes/baseline.json", lambda v: v["bundle"].update(version="0.2.0")),
                    ("workflows/main.json", lambda v: v.update(id="another"))):
                value = json.loads((newer / name).read_text("utf-8"))
                change(value)
                (newer / name).write_text(json.dumps(value), "utf-8")
            listed = folder / "newer.json"
            listed.write_text(json.dumps({"catalog_version": 1, "bundles": [{
                "id": "boil-and-bake", "title": {"en": "x"}, "version": "0.2.0",
                "source": {"type": "local", "path": str(newer)}}]}), "utf-8")
            self.call("catalog", "add", "--input", "-",
                      data={"id": "newer", "source": {"type": "file", "path": str(listed)}})
            self.call("bundle", "install", "boil-and-bake", "--trust-source", f"local:{newer}")
            self.call("bundle", "select", "boil-and-bake", "--version", "0.2.0")
            found = self.call("plan", "create", "--recipe", self.values["RECIPE"])["findings"]
            [warning] = [f for f in found if f["code"] == "workflow_changed"]
            self.assertEqual((warning["level"], warning["values"]["recipe_version"]),
                             ("warning", "0.1.0"))

    @staticmethod
    def release_without_the_night(folder):
        for name, changes in (
                ("bundle.json", {"version": "0.2.0", "workflows": ["workflows/direct.json"],
                                 "baseline_recipes": ["recipes/quick.json"], "references": []}),
                ("recipes/quick.json", {"bundle": {"id": "two-ways", "version": "0.2.0"}})):
            value = json.loads((folder / name).read_text("utf-8"))
            (folder / name).write_text(json.dumps({**value, **changes}), "utf-8")
        for name in ("recipes/slow.json", "workflows/overnight.json", "references/school.json"):
            (folder / name).unlink()

    def filled(self, text):
        text = _PLACEHOLDER.sub(lambda match: self.values[match[1]], text)
        # The time of an example lies outside of the run made here.
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return text.replace("2026-01-31T09:30:00+01:00", now)

    def give(self, command, data):
        """Run ``command`` with ``data`` in a fresh copy of the workspace that suits it."""
        if (command, data) not in self.given:
            self.given[command, data] = self._give(command, data)
        return self.given[command, data]

    def _give(self, command, data):
        with self.fresh("over" if command.split()[1] in ("review", "findings") else "active"):
            return self.type(command, data)

    def type(self, command, data=None):
        return self.call(*shlex.split(self.filled(command))[1:],
                         data=None if data is None else self.filled(data))

    @contextlib.contextmanager
    def fresh(self, kind="active"):
        """A copy of a prepared workspace, in which commands can follow each other."""
        with tempfile.TemporaryDirectory() as fresh:
            shutil.copytree(self.made[kind], fresh, dirs_exist_ok=True)
            unreachable = {"failure": {"kind": "unavailable", "message": "no network in tests"}}
            with mock.patch.dict(os.environ, {"DOUGHJO_WORKSPACE": fresh,
                                              "XDG_CONFIG_HOME": f"{fresh}/config"}), \
                    mock.patch.object(catalog, "_fetch_git", lambda item: unreachable):
                yield Path(fresh)

    def in_a_shell(self, script, folder):
        """What ``script`` answers when a real shell runs it in ``folder``."""
        done = subprocess.run(
            ["sh", "-c", script], capture_output=True, text=True, timeout=60, cwd=folder,
            env={**os.environ, "PATH": f"{ROOT / 'bin'}{os.pathsep}{os.environ['PATH']}"})
        answer = json.loads(done.stdout)
        self.assertTrue(answer["ok"], answer)
        return answer["data"]

    def event_like(self, *words):
        """The one line in the list of events that has all ``words`` in it."""
        found = [line for line in self.event_lines() if all(word in line for word in words)]
        self.assertEqual(len(found), 1, words)
        return found[0]

    def event_lines(self):
        return [line for language, body in blocks(RECORDING.read_text("utf-8"))
                if language == "jsonl" for line in body.splitlines()]

    def shown(self, *words):
        """The first command in the blocks of the file on recording that has all ``words`` in it."""
        found = [line for language, body in blocks(RECORDING.read_text("utf-8"))
                 if language == "sh" for line in body.splitlines()
                 if all(word in line for word in words)]
        self.assertTrue(found, words)
        return found[0]

    def test_every_short_command_does_what_it_is_shown_for(self):
        """The commands of one block follow each other in one workspace."""
        ran = set()
        for path in (*SKILLS.values(), *KNOWLEDGE):
            for language, body in blocks(path.read_text("utf-8")):
                lines = [line for line in body.splitlines()
                         if language == "sh" and _command(line) in STEPPING]
                with self.subTest(path.relative_to(ROOT), lines=lines), self.fresh():
                    for line in lines:
                        self.type(line)
                        ran.add(_command(line))
        self.assertEqual(ran, STEPPING - {"run pause", "run resume"})

    def test_every_way_to_say_a_time_is_accepted(self):
        table = RECORDING.read_text("utf-8").split("| The person says")[1].split("\n\n")[0]
        times = [span for span in spans(table) if span.startswith("--")]
        self.assertEqual(len(times), 3)
        for time in times:
            with self.subTest(time), self.fresh():
                self.type(f"doughjo run note RUN --text 'x' {time}")

    def test_the_kitchen_sheet_is_made_as_shown(self):
        for name in ("plan", "bake"):
            command = next(c for c in commands(SKILLS[name].read_text("utf-8")) if " export " in c)
            with self.subTest(name), self.fresh() as folder:
                answer = self.in_a_shell(self.filled(command.replace("DIR", "Mein Zettel")), folder)
                self.assertTrue([f for f in answer["files"] if f.endswith(".md")])

    def test_every_here_document_is_accepted(self):
        for path in EVERYTHING:
            for command, data in heredocs(path.read_text("utf-8")):
                with self.subTest(path.relative_to(ROOT), command=command):
                    self.give(command, data)

    def test_a_page_is_made_as_shown(self):
        own, *_ = commands(section(SKILLS["show"], "For themselves"))
        share = next(c for c in commands(section(SKILLS["show"], "To pass on")) if " page " in c)
        with self.fresh("over") as folder:
            with mock.patch.object(page, "_opened", lambda path: False):  # no browser in tests
                answer = self.type(own)
            self.assertEqual((answer["opened"], answer["left_out"]), (False, []))
            self.assertEqual(Path(answer["file"]).parent, (folder / ".doughjo/pages").resolve())
            self.assertEqual(answer["recipe"]["status"], "hypothesis")
            answer = self.in_a_shell(self.filled(share.replace("FILE", "Mein Rezept.html")), folder)
            self.assertTrue((folder / "Mein Rezept.html").is_file())
            self.assertLessEqual({"bakes", "profile"}, {e["what"] for e in answer["left_out"]})
            status, _ = self.error(*shlex.split(self.filled(share.replace(
                "FILE", str(folder / "Mein Rezept.html"))))[1:])
            self.assertEqual(status, 4)
            self.call("page", self.values["RECIPE"], "--share", "--with-bakes",
                      "--to", str(folder / "with.html"))

    def test_the_pictures_in_the_guide_for_bundles_are_accepted(self):
        text = section(ROOT / "docs/bundle-format.md", "Pictures")
        [shown] = [body for language, body in blocks(text) if language == "json"]
        made = self.temp / "pictured"
        shutil.copytree(ROOT / "tests/fixtures/bundles/with-pictures", made)
        file = made / "recipes/rolls.json"
        recipe = {**json.loads(file.read_text("utf-8")), **json.loads(f"{{{shown}}}")}
        file.write_text(json.dumps(recipe), "utf-8")
        self.assertEqual(self.call("bundle", "validate", str(made))["findings"], [])
        keys = dict(re.findall(r"^\| `(\w+)` \|[^|]*\| (yes|no) \|", text, re.MULTILINE))
        self.assertEqual(set(keys), set(recipe["pictures"][0]))
        for key, needed in keys.items():
            with self.subTest(key):
                file.write_text(json.dumps({**recipe, "pictures": [{
                    k: v for k, v in recipe["pictures"][0].items() if k != key}]}), "utf-8")
                status, _ = run_main(["bundle", "validate", str(made)], b"")
                self.assertEqual(status, 2 if needed == "yes" else 0)
        for limit in (f"at most {bundle.MAX_PICTURES}", f"at most {picture.MAX_BYTES // 1024 ** 2} MiB",
                      f"{picture.MAX_PIXELS // 10 ** 6} million pixels",
                      f"{page.MAX_BYTES // 1024 ** 2} MiB of pictures"):
            self.assertIn(limit, " ".join(text.split()))

    def test_every_event_in_the_list_is_accepted(self):
        lines = self.event_lines()
        self.assertGreater(len(lines), 2)
        for line in lines:
            with self.subTest(line):
                self.give("doughjo run event RUN --input -", line)

    def test_the_example_of_the_contract_survives_a_real_shell(self):
        text = (ROOT / "knowledge/shared/coaching-contract.md").read_text("utf-8")
        script = next(body for language, body in blocks(text)
                      if language == "sh" and "--text" in body)
        note = re.search(r"--text '(.*)'", script)[1]
        for character in ('"', "$", "’"):
            self.assertIn(character, note)
        with self.fresh() as folder:
            answer = self.in_a_shell(self.filled(script), folder)
        self.assertEqual(answer["recent_observations"][-1]["note"], note)

    def test_json_in_the_running_text_is_accepted(self):
        total = 0
        for path in (*SKILLS.values(), *KNOWLEDGE):
            for fragment in fragments(path.read_text("utf-8")):
                if fragment == '"ok": true':
                    continue  # from an answer; every call here reads it
                total += 1
                with self.subTest(path.relative_to(ROOT), fragment=fragment):
                    self.give(*around(fragment))
        self.assertGreater(total, 3)

    def test_the_heat_of_a_thing_from_too_hot_to_off_and_on_again(self):
        """With the lines of the text only, while the step at hand uses no heat."""
        hot = self.shown("run heat", "--temperature 240")
        off = self.shown("run heat", "--off")
        with self.fresh():
            self.call("profile", "update", "--expect-revision", "1", "--input", "-",
                      data={"equipment": {"tray": {"max_temperature_c": 230}}})
            answer = self.type(hot)
            self.assertNotEqual(answer["current_step"]["id"], "bake")
            warning = self.warning(answer, "temperature_exceeds_rating")
            self.assertEqual((warning["item"], warning["temperature"]), ("tray", 240))
            self.assertEqual(self.heat(answer), {"oven": 240})
            answer = self.type(hot.replace("240", "220"))
            self.assertIsNone(self.warning(answer, "temperature_exceeds_rating"))
            answer = self.type(off)
            self.assertIn("bake", self.warning(answer, "heat_is_off")["needed_by"])
            self.assertEqual(self.heat(answer), {"oven": "off"})
            again = next(body for _, body in blocks(RECORDING.read_text("utf-8"))
                         if "On again" in body).splitlines()
            for line in again:
                answer = self.type(line)
            self.assertIsNone(self.warning(answer, "heat_is_off"))
            self.assertEqual(self.heat(answer), {"oven": 220})
            ready = {p["id"]: p["ready_in_minutes"] for p in answer["preparations_outstanding"]}
            self.assertIsNotNone(ready["heat-oven"])
            answer = self.type(self.shown("run at", "LATER_STEP"))
            self.assertEqual(answer["current_step"]["settings"]["temperature_c"], 220)
            self.assertIsNotNone(self.warning(answer, "preparation_not_ready"))
            self.type(off)
            answer = self.type(hot.replace("240", "220"))
            self.assertIsNotNone(self.warning(answer, "readiness_unknown"))
            answer = self.type(self.shown("run prepare", "--done"))
            self.assertIsNone(self.warning(answer, "readiness_unknown"))

    @staticmethod
    def warning(answer, code):
        return next((w["values"] for w in answer["warnings"] if w["code"] == code), None)

    @staticmethod
    def heat(answer):
        return {h["equipment"]: "off" if h.get("off") else h["temperature_c"]
                for h in answer["heat_now"]}

    def test_heat_told_afterwards_counts_without_a_time(self):
        """Something was recorded after it, so its time is refused; the text says what to do."""
        def without_now(command):
            return command.replace(" --at now", "")
        done, off = self.shown("run prepare", "--done"), self.shown("run heat", "--off")
        on = self.shown("run heat", "--temperature 220")
        with self.fresh():
            self.type(done)
            self.type(off)
            with self.assertRaisesRegex(AssertionError, "leave the time out"):
                self.type(f"{without_now(on)} --minutes-ago 10")
            answer = self.type(without_now(on))
            self.assertEqual(self.heat(answer), {"oven": 220})
            for code in ("heat_is_off", "late_heat_not_applied"):
                self.assertIsNone(self.warning(answer, code))
            answer = self.type(without_now(done))  # the text: without "now" it is not ready
            oven = next(p for p in answer["preparations_outstanding"] if p["id"] == "heat-oven")
            self.assertIsNone(oven["ready_in_minutes"])
            answer = self.type(done)
            self.assertNotIn("heat-oven", [p["id"] for p in answer["preparations_outstanding"]])
            self.assertEqual(self.heat(self.type(without_now(off))), {"oven": "off"})

    def test_after_the_end_the_review_does_not_go_back_to_the_bake(self):
        """A finished run has ``can_finish`` false too, so the status has to be asked first."""
        with self.fresh("over"):
            answer = self.type("doughjo run status")
        self.assertEqual((answer["status"], answer["can_finish"]), ("finished", False))
        first = SKILLS["review"].read_text("utf-8").split("\n1. ")[1].split("\n2. ")[0]
        unfinished, other = first.split("**Anything else:**")
        self.assertIn("**`active` or `paused`:**", unfinished)
        self.assertIn("/doughjo:bake", unfinished)
        self.assertNotIn("/doughjo:bake", other)
        self.assertNotIn("`can_finish`", other)

    def test_a_proposal_over_a_limit_is_put_away_without_words_of_the_person(self):
        propose = self.event_like("deviation_proposed").replace("200", "400")
        reject = self.event_like("deviation_rejected")
        self.assertNotIn("statement", reject)
        with self.fresh():
            self.type(_EVENT, reject)  # the one the workspace was made with
            answer = self.type(_EVENT, propose)
            self.assertIsNotNone(self.warning(answer, "proposal_exceeds_rating"))
            proposal = answer["open_deviations"][0]["id"]
            answer = self.type(_EVENT, reject.replace("PROPOSAL", proposal))
            self.assertIsNone(self.warning(answer, "proposal_exceeds_rating"))
            self.assertEqual(answer["open_deviations"], [])

    def test_a_wrong_beginning_is_corrected_although_something_was_recorded_after_it(self):
        correct = self.shown("run at", "--correct")
        with self.fresh():
            self.type(self.shown("run prepare", "--done"))
            answer = self.type(correct)
            self.assertEqual(answer["current_step"]["id"], self.values["STEP"])
            self.assertAlmostEqual(answer["elapsed"]["minutes"], 5, delta=1)
            impossible = correct.replace("--minutes-ago 5", "--minutes-ago 500")
            self.assertRaises(AssertionError, self.type, impossible)
            answer = self.type("doughjo run status")  # the text: the old time still stands
            self.assertAlmostEqual(answer["elapsed"]["minutes"], 5, delta=1)
            answer = self.type(correct.replace(" --minutes-ago 5", ""))
            self.assertEqual(answer["current_step"]["id"], self.values["STEP"])
            self.assertIsNone(answer["elapsed"]["minutes"])

    def test_coming_back_to_heat_that_nobody_reported(self):
        """Who follows the plan reports no heat, so the status shows it in the step only."""
        with self.fresh():
            self.type(self.shown("--started", "--at now"))
            answer = self.type(self.shown("run at", "LATER_STEP"))
        self.assertEqual(answer["heat_now"], [])
        self.assertIn("temperature_c", answer["current_step"]["settings"])
        named = names_in(section(DURING, "Coming back"))
        self.assertLessEqual({"heat_now", "settings"}, named)

    def test_coming_back_after_something_was_heated(self):
        """Between two hot steps the status shows no heat at all; only the plan does."""
        with self.fresh():
            answer = self.type(self.shown("run prepare", "--done"))
            plan = self.type("doughjo plan get PLAN")
        self.assertEqual(answer["heat_now"], [])
        self.assertNotIn("temperature_c", answer["current_step"].get("settings") or {})
        self.assertNotIn("heat-oven", [p["id"] for p in answer["preparations_outstanding"]])
        self.assertIn("temperature_c", words_of(
            next(p for p in plan["preparations"] if p["id"] == "heat-oven")))
        self.assertIn("doughjo plan get PLAN", commands(section(DURING, "Coming back")))

    def test_the_message_before_the_start(self):
        """In a live conversation it broke off, and what belongs in it came too late."""
        start = section(SKILLS["bake"], "Start")
        message = "\n".join(line.strip().removeprefix(">") for line in start.splitlines()
                            if line.strip().startswith(">")).strip()
        self.assertIn("/usage", message)
        self.assertIn("sheet", message)
        self.assertEqual((message.count("?"), message[-1]), (1, "?"))
        order = [start.index(part) for part in (
            "bundle read --plan", "profile get", message.split("\n")[0],
            "export plan", "run start")]
        self.assertEqual(order, sorted(order))

    def test_a_bundle_that_no_catalogue_lists_any_more_is_found(self):
        """``catalog discover`` does not show it, so the wish has to be compared with both."""
        with self.fresh():
            listed = [b["id"] for b in self.type("doughjo catalog discover")["bundles"]]
            here = [b["bundle"]["id"] for b in self.type("doughjo bundle list")["bundles"]]
        self.assertNotIn("boil-and-bake", listed)
        self.assertIn("boil-and-bake", here)
        for path in (SKILLS["start"], NO_MATCH):
            with self.subTest(path.relative_to(ROOT)):
                shown = commands(path.read_text("utf-8"))
                self.assertLess(shown.index("doughjo bundle list"),
                                shown.index("doughjo catalog discover"))

    def test_a_weight_told_in_a_review_is_found_by_the_comparison(self):
        shown = next(c for c in commands(SKILLS["review"].read_text("utf-8")) if " note " in c)
        with self.fresh("over"):
            kinds = [k["kind"] for k in self.type("doughjo review form RUN")["kinds"]]
            self.assertIn(self.values["MEASUREMENT"], kinds)
            other = self.type(shown.replace("MEASUREMENT", "weight"))
            self.assertEqual([k["kind"] for k in self.warning(other, "kind_not_in_plan")["kinds"]],
                             kinds)
            answer = self.type(shown.replace("702", "70"))
            self.assertIsNone(self.warning(answer, "kind_not_in_plan"))
            self.type(shown.replace("RUN", "RUN_B").replace("702", "71"))
            found = self.type("doughjo history compare RUN_A RUN_B")["results"]["measurements"]
        self.assertEqual([(m["item"], m["a"], m["b"]) for m in found],
                         [(self.values["MEASUREMENT"], 70, 71)])

    def test_danger_then_what_is_missing_then_the_status(self):
        """The skills and the guide must not give the same three things different orders."""
        for path in (SKILLS["bake"], SKILLS["resume"], DURING):
            text = " ".join(path.read_text("utf-8").split("\n## For each message")[-1].split())
            text = text.split("Follow them.")[-1]
            order = [re.search(word, text)
                     for word in (r"\bDanger", r"[Ss]end (it )?again", "run status")]
            with self.subTest(path.relative_to(ROOT)):
                self.assertNotIn(None, order)
                self.assertEqual(order, sorted(order, key=lambda found: found.start()))

    def test_the_bundle_that_counts_is_read(self):
        """Another version may be selected than the one the plan or the run was made with."""
        start = commands(section(SKILLS["bake"], "Start"))
        self.assertIn("doughjo bundle read --plan PLAN", start)
        during = commands(DURING.read_text("utf-8"))
        self.assertIn("doughjo bundle read --run RUN", during)
        self.assertNotIn("doughjo bundle read BUNDLE", start + during)
        for command in ("doughjo bundle read --plan PLAN", "doughjo bundle read --run RUN"):
            with self.fresh():
                self.assertTrue(self.type(command)["files"])

    def test_unknown_can_be_stored_where_a_limit_is_asked_for(self):
        """Without the form for it, a model takes null, which is refused, or the example."""
        for name in ("setup", "plan"):
            text = SKILLS[name].read_text("utf-8")
            shown = next(c for c in commands(text) if "profile equipment" in c)
            self.assertIn("unknown", " ".join(s for s in (shown, *spans(text)) if "--max" in s))
            for limit in (230, "unknown"):
                command = re.sub(r"(--max-temperature-c) \S+", rf"\1 {limit}", shown)
                with self.subTest(name, limit=limit), self.fresh():
                    self.assertEqual(self.type(command)["warnings"], [])
                    thing = self.type("doughjo profile get")["data"]["equipment"]["tray"]
                    self.assertIs(thing["available"], True)
                    stored = thing["max_temperature_c"]
                    self.assertEqual(stored if limit == 230 else stored["value"],
                                     limit if limit == 230 else None)
            with self.subTest(name, thing="stone"), self.fresh():
                answer = self.type(shown.replace("EQUIPMENT", "stone"))
                self.assertIn("tray", self.warning(answer, "equipment_not_in_bundle")["known"])
                self.assertLessEqual({"equipment_not_in_bundle", "known"}, names_in(text))

    def test_a_new_thing_does_not_keep_the_old_limit(self):
        for name in ("setup", "plan"):
            text = SKILLS[name].read_text("utf-8")
            self.assertIn("**Another thing than before,**", text)
            shown = next(c for c in commands(text) if "profile equipment" in c)
            bare = re.sub(r" --max-temperature-c \S+", "", shown)
            unknown = re.sub(r"(--max-temperature-c) \S+", r"\1 unknown", shown)
            hot = re.sub(r"(--max-temperature-c) \S+", r"\1 1500", shown)
            for command, code in ((bare, "rating_kept"), (hot, "rating_implausible")):
                with self.subTest(name, code=code), self.fresh():
                    self.assertIsNotNone(self.warning(self.type(command), code))
                    self.assertIn(code, names_in(text))
                    answer = self.type(unknown.replace(" N", " 2"))
                    self.assertEqual(answer["warnings"], [])

    def test_heat_that_is_still_on_after_the_end(self):
        """The run is over, the thing is hot, and only the warning says so."""
        off = next(c for c in commands(SKILLS["review"].read_text("utf-8")) if " heat " in c)
        with self.fresh():
            self.type(self.shown("run heat", "--temperature 220"))
            self.type(_EVENT, json.dumps([
                {"type": "reconciled", "step_id": "cool", "data": {"reason": "x"}},
                {"type": "step_skipped", "step_id": "cool"}]))
            self.assertTrue(self.type("doughjo run status")["can_finish"])
            for command in ("doughjo run finish RUN", "doughjo run status"):
                self.assertIsNotNone(self.warning(self.type(command), "heat_left_on"), command)
            self.assertIsNone(self.warning(self.type(off), "heat_left_on"))
            self.assertIsNone(self.warning(self.type("doughjo run status"), "heat_left_on"))
        for name in ("bake", "resume", "status", "review"):
            with self.subTest(name):
                self.assertIn("heat_left_on", names_in(SKILLS[name].read_text("utf-8")))

    def test_off_is_asked_before_the_end(self):
        for text in (section(DURING, "Pause, end, give up").split("**Last step done**")[1],
                     SKILLS["review"].read_text("utf-8")):
            self.assertLess(text.index("only whether it is off"), text.index("run finish"))

    def test_the_approval_shown_keeps_their_words(self):
        shown = next(c for c in commands(SKILLS["plan"].read_text("utf-8")) if " approve " in c)
        with self.fresh() as folder:
            self.in_a_shell(self.filled(shown), folder)
            plan = self.type("doughjo plan get PLAN --full")
        self.assertIn(re.search(r"--statement '(.*)'", shown)[1], words_of(plan))

    def test_a_path_with_a_space_survives_a_real_shell(self):
        attach = next(c for c in commands(DURING.read_text("utf-8")) if " attach " in c)
        export = next(c for c in commands(SKILLS["export"].read_text("utf-8")) if " recipe " in c
                      and " export " in c)
        with self.fresh() as folder:
            (folder / "Foto 1.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(16))
            self.in_a_shell(self.filled(attach.replace("FILE", "Foto 1.png")), folder)
            self.in_a_shell(self.filled(export.replace("DIR", "Mein Export")), folder)
            self.assertTrue((folder / "Mein Export").is_dir())

    def test_the_names_in_backticks_are_in_real_answers(self):
        core = "".join(p.read_text("utf-8") for p in (ROOT / "core/doughjo").rglob("*.py"))
        self.assertEqual([v for v in RARE if f'"{v}"' not in core], [])
        known = self.known_names() | RARE
        for path in (*SKILLS.values(), *KNOWLEDGE):
            with self.subTest(path.relative_to(ROOT)):
                self.assertEqual(sorted(names_in(path.read_text("utf-8")) - known), [])

    def known_names(self):
        """What real answers and accepted inputs have in them."""
        known = set()
        for command, data in [pair for path in (*SKILLS.values(), *KNOWLEDGE)
                              for pair in heredocs(path.read_text("utf-8"))]:
            known |= words_of(json.loads(data)) | words_of(self.give(command, data))
        for line in self.event_lines():
            known |= words_of(json.loads(line)) | words_of(self.give(_EVENT, line))
        for path in (*SKILLS.values(), *KNOWLEDGE):
            for fragment in set(fragments(path.read_text("utf-8"))) - {'"ok": true'}:
                known |= words_of(json.loads(filled(around(fragment)[1])))
        for language, body in blocks(RECORDING.read_text("utf-8")):
            with self.fresh():
                for line in body.splitlines():
                    if language == "sh" and _command(line) in STEPPING:
                        known |= words_of(self.type(line))
        with self.fresh():
            started = self.shown("--started", "--at now")
            for command in (started, self.shown("run at", "LATER_STEP"),
                            "doughjo run note RUN --kind other --value 1 --text x",
                            "doughjo profile equipment stone --available yes --expect-revision N"):
                known |= words_of(self.type(command))
            late = self.shown("run heat", "--temperature 240").replace("240", "200")
            answer = self.type(late.replace("--at now", "--late --minutes-ago 5"))
            self.assertIsNotNone(self.warning(answer, "late_heat_not_applied"))
            known |= words_of(answer)
        with self.fresh("over"):
            for command in ("review form RUN", "findings list", "history compare RUN_A RUN_B",
                            "export recipe RECIPE --to 'DIR'", "page RECIPE"):
                known |= words_of(self.type(f"doughjo {command}"))
        for kind in ("active", "over"):
            with self.fresh(kind):
                folder = Path(self.type("doughjo bundle show BUNDLE")["path"])
                known |= words_of(json.loads((folder / "bundle.json").read_text("utf-8")))
                for command in ("workspace show", "bundle list", "bundle show BUNDLE",
                                "bundle check-update BUNDLE", "catalog discover", "plan list",
                                "plan get PLAN", "plan get PLAN --full", "recipe get RECIPE",
                                "run status", "history list", "profile get"):
                    known |= words_of(self.type(f"doughjo {command}"))
        with self.fresh("several"):
            known |= words_of(self.call("plan", "create", "--recipe", "slow"))
            known |= words_of(self.call("recipe", "get", "slow"))
            known |= words_of(self.call("recipe", "list"))
        for name in ("bundle.json", "references/school.json"):
            known |= words_of(json.loads((self.several / name).read_text("utf-8")))
        return known


if __name__ == "__main__":
    unittest.main()
