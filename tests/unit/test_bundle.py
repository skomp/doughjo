import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import time
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

from doughjo import bundle, cli, errors, paths
from doughjo.errors import DoughjoError
from tests import ROOT, pictures

FIXTURES = ROOT / "tests" / "fixtures" / "bundles"
MANIFEST = "bundle.json"
WORKFLOW = "workflows/main.json"
RECIPE = "recipes/baseline.json"


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)

    def copy(self, name="boil-and-bake"):
        self.root = self.tmp / name
        shutil.copytree(FIXTURES / name, self.root)
        return self.root

    def read(self, name):
        return json.loads((self.root / name).read_text(encoding="utf-8"))

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(value, bytes):
            path.write_bytes(value)
        else:
            path.write_text(value if isinstance(value, str) else json.dumps(value),
                            encoding="utf-8")

    def edit(self, name, change):
        value = self.read(name)
        change(value)
        self.write(name, value)

    def assertFindings(self, *expected, level="error"):
        """Exactly these findings, each a (path, part of the message) pair, in this order."""
        found = bundle.validate(self.root)
        self.assertEqual([(f["level"], f["path"]) for f in found],
                         [(level, path) for path, _ in expected], found)
        for finding, (_, needle) in zip(found, expected):
            self.assertIn(needle, finding["message"])


class FixtureTest(Base):
    def test_the_fixtures_have_no_findings(self):
        for name in ("boil-and-bake", "no-bake", "two-ways", "with-pictures"):
            with self.subTest(name=name):
                self.assertEqual(bundle.validate(FIXTURES / name), [])

    def test_load(self):
        loaded = bundle.load(FIXTURES / "boil-and-bake")
        self.assertEqual(loaded.manifest["id"], "boil-and-bake")
        self.assertEqual([s["id"] for s in loaded.only_workflow["steps"]],
                         ["prepare", "prove", "boil", "bake", "cool"])
        self.assertEqual([r["id"] for r in loaded.recipes], ["baseline"])
        self.assertEqual(loaded.recipe_schema["required"], ["boil_seconds"])
        self.assertEqual(loaded.evaluation_schema["required"], ["chew"])
        self.assertEqual(len(loaded.profile_questions["questions"]), 3)
        self.assertEqual(loaded.digest, bundle.tree_digest(FIXTURES / "boil-and-bake"))
        self.assertEqual(loaded.root, (FIXTURES / "boil-and-bake").resolve())

    def test_load_without_profile_questions(self):
        loaded = bundle.load(FIXTURES / "no-bake")
        self.assertIsNone(loaded.profile_questions)
        self.assertEqual(loaded.only_workflow["formula"], "none")

    def test_load_raises_with_every_finding(self):
        self.copy()
        self.edit(MANIFEST, lambda m: m.update(version="1", id="No"))
        with self.assertRaises(errors.DoughjoError) as caught:
            bundle.load(self.root)
        self.assertEqual(caught.exception.code, "invalid")
        self.assertEqual(caught.exception.details, bundle.validate(self.root))
        self.assertEqual([f["path"] for f in caught.exception.details],
                         ["bundle.json#/id", "bundle.json#/version"])

    def test_a_path_that_is_no_directory(self):
        for call in (bundle.validate, bundle.load, bundle.tree_digest):
            for path in (self.tmp / "absent", FIXTURES / "no-bake" / MANIFEST):
                with self.subTest(call=call.__name__, path=path):
                    with self.assertRaises(errors.DoughjoError) as caught:
                        call(path)
                    self.assertEqual(caught.exception.code, "not_found")


class ManifestTest(Base):
    def setUp(self):
        super().setUp()
        self.copy()

    def test_missing_en(self):
        self.edit(MANIFEST, lambda m: m.update(name={"de": "Nur deutsch"}))
        self.assertFindings(("bundle.json#/name", "'en'"))

    def test_text_that_must_be_a_language_map(self):
        self.edit(MANIFEST, lambda m: m.update(name="plain"))
        self.edit(WORKFLOW, lambda w: w["steps"][0].update(instruction="plain"))
        self.edit(WORKFLOW, lambda w: w["steps"][1].update(title={"en": " "}))
        self.assertFindings(("bundle.json#/name", "language map"),
                            (f"{WORKFLOW}#/steps/0/instruction", "language map"),
                            (f"{WORKFLOW}#/steps/1/title/en", "text"))

    def test_missing_file(self):
        self.edit(MANIFEST, lambda m: m.update(knowledge=["knowledge/basics.md",
                                                          "knowledge/gone.md"]))
        self.assertFindings(("bundle.json#/knowledge/1", "no such file"))

    def test_escape_from_the_bundle(self):
        (self.tmp / "outside.md").write_text("x", encoding="utf-8")
        for ref in ("../outside.md", str(self.tmp / "outside.md")):
            with self.subTest(ref=ref):
                self.edit(MANIFEST, lambda m: m.update(coach_instructions=ref))
                found = bundle.validate(self.root)
                self.assertEqual([f["path"] for f in found if f["level"] == "error"],
                                 ["bundle.json#/coach_instructions"])
                self.assertIn("plain relative path", found[0]["message"])

    def test_wrong_file_type_for_a_key(self):
        self.edit(MANIFEST, lambda m: m.update(coach_instructions="schemas/recipe.json",
                                               knowledge=["knowledge/basics.md",
                                                          "instructions.md"]))
        self.assertFindings(("bundle.json#/coach_instructions", ".md or .txt"))

    def test_text_that_is_not_utf8(self):
        self.write("knowledge/basics.md", b"\xfc")
        self.assertFindings(("knowledge/basics.md", "UTF-8"))

    def test_json_that_cannot_be_parsed(self):
        self.write("schemas/recipe.json", "{")
        self.assertFindings(("schemas/recipe.json", "not valid JSON"))

    def test_missing_manifest(self):
        (self.root / MANIFEST).unlink()
        self.assertFindings((MANIFEST, "missing"))

    def test_missing_and_unknown_keys(self):
        def change(manifest):
            manifest["knowlege"] = manifest.pop("knowledge")
            manifest["extra"] = 1
        self.edit(MANIFEST, change)
        found = [(f["path"], f["message"]) for f in bundle.validate(self.root)
                 if f["level"] == "error"]
        self.assertEqual([path for path, _ in found],
                         ["bundle.json#/extra", "bundle.json#/knowledge",
                          "bundle.json#/knowlege"])
        self.assertNotIn("did you mean", found[0][1])
        self.assertIn("required", found[1][1])
        self.assertIn("did you mean 'knowledge'", found[2][1])

    def test_identifier_and_version(self):
        for version in ("1", "1.2", "v1.2.3", "01.2.3", "1.2.3 ", 1):
            with self.subTest(version=version):
                self.edit(MANIFEST, lambda m: m.update(version=version))
                self.edit(RECIPE, lambda r: r["bundle"].update(version=version))
                self.assertIn("bundle.json#/version",
                              [f["path"] for f in bundle.validate(self.root)])
        self.edit(MANIFEST, lambda m: m.update(version="1.2.3-rc.1+build.5"))
        self.edit(RECIPE, lambda r: r["bundle"].update(version="1.2.3-rc.1+build.5"))
        self.assertFindings()

    def test_unsupported_schema_version(self):
        for version in (3, 0, "1", True, 1.0, 2.0):
            with self.subTest(version=version):
                self.edit(MANIFEST, lambda m: m.update(schema_version=version, added_later=1))
                self.assertFindings(("bundle.json#/schema_version", "reads 1 or 2"))
                message = bundle.validate(self.root)[0]["message"]
                self.assertEqual("a newer one is needed" in message, version == 3)

    def test_unsupported_schema_version_of_other_files(self):
        self.edit(WORKFLOW, lambda w: w.update(schema_version=2, added_later=1))
        self.edit(RECIPE, lambda r: r.update(schema_version=2, added_later=1))
        self.edit("profile-questions.json", lambda q: q.update(schema_version=2))
        self.assertFindings(("profile-questions.json#/schema_version", "unsupported"),
                            (f"{RECIPE}#/schema_version", "unsupported"),
                            (f"{WORKFLOW}#/schema_version", "unsupported"))

    def test_a_schema_outside_the_subset(self):
        self.write("schemas/evaluation.json", {"oneOf": []})
        self.assertFindings(("schemas/evaluation.json", "oneOf"))

    def test_profile_questions(self):
        def change(value):
            questions = value["questions"]
            del questions[2]["options"]
            questions[1]["options"] = [{"id": "a", "title": {"en": "A"}}]
            questions[0]["kind"] = "date"
            questions.append(dict(questions[1], options=[], kind="choice"))
        self.edit("profile-questions.json", change)
        at = "profile-questions.json#/questions"
        self.assertFindings((f"{at}/0/kind", "one of"), (f"{at}/1/options", "only"),
                            (f"{at}/2/options", "needs"), (f"{at}/3/id", "used twice"),
                            (f"{at}/3/options", "empty"))


class OneBadEntryTest(Base):
    """A faulty entry must not hide the faults of its neighbours."""

    def setUp(self):
        super().setUp()
        self.copy()

    def test_recipes(self):
        self.edit(MANIFEST, lambda m: m.update(baseline_recipes=[1, RECIPE]))
        self.edit(RECIPE, lambda r: r.update(
            status="bogus", formula={}, formula_titles={}))
        self.assertFindings(("bundle.json#/baseline_recipes/0", "text"),
                            (f"{RECIPE}#/formula/boil_seconds", "missing"),
                            (f"{RECIPE}#/status", "one of"))

    def test_knowledge(self):
        self.edit(MANIFEST, lambda m: m.update(knowledge=["", "knowledge/basics.md"]))
        self.write("knowledge/basics.md", b"\xfc")
        self.assertFindings(("bundle.json#/knowledge/0", "text"),
                            ("knowledge/basics.md", "UTF-8"))

    def test_option_ids(self):
        option = {"id": "gas", "title": {"en": "Gas"}}
        self.edit("profile-questions.json",
                  lambda q: q["questions"][2].update(options=[1, option, option]))
        at = "profile-questions.json#/questions/2/options"
        self.assertFindings((f"{at}/0", "object"), (f"{at}/2/id", "used twice"))

    def test_duration(self):
        self.edit(WORKFLOW, lambda w: w["steps"][0].update(
            duration_minutes={"min": 5, "max": 4, "earliest": 6, "mx": 1}))
        at = f"{WORKFLOW}#/steps/0/duration_minutes"
        self.assertFindings((at, "earliest"), (at, "max"), (f"{at}/mx", "unknown key"))

    def test_settings(self):
        self.edit(WORKFLOW, lambda w: w["steps"][0].update(
            settings={"Bad": [], "temperature_c": "hot"}))
        at = f"{WORKFLOW}#/steps/0/settings"
        self.assertFindings((f"{at}/Bad", "name"), (f"{at}/Bad", "number"),
                            (f"{at}/temperature_c", "number"))

    def test_flour_among_faulty_ingredients(self):
        self.edit(RECIPE, lambda r: r.update(ingredients=[1, r["ingredients"][1]]))
        at = f"{RECIPE}#/ingredients"
        self.assertFindings((at, "'flour'"), (f"{at}/0", "object"))
        self.edit(RECIPE, lambda r: r.update(ingredients=[
            {"id": "a", "name": "A", "role": "flour", "mass_g": -1, "optional": False}]))
        self.assertFindings((f"{at}/0/mass_g", "at least 0"))


class HostileInputTest(Base):
    def setUp(self):
        super().setUp()
        self.copy()

    def test_an_explosive_schema_is_a_finding(self):
        self.write("schemas/recipe.json", {"$ref": "#/$defs/a", "$defs": {
            "a": {"$ref": "#/$defs/b", "additionalProperties": {"$ref": "#/$defs/a"}},
            "b": {"additionalProperties": {"$ref": "#/$defs/a"}}}})
        value = {}
        for _ in range(40):
            value = {"x": value}
        self.edit(RECIPE, lambda r: r.update(formula=value, formula_titles={}))
        self.assertFindings((f"{RECIPE}#/formula", "too much work"))

    def test_a_file_listed_twice_is_read_once(self):
        self.edit(MANIFEST, lambda m: m.update(
            baseline_recipes=[RECIPE, RECIPE], knowledge=["knowledge/basics.md"] * 2))
        with mock.patch("doughjo.schema.faults", return_value=[]) as faults:
            self.assertFindings(("bundle.json#/baseline_recipes/1", "twice"))
        self.assertEqual(faults.call_count, 1)

    def test_a_long_path_is_refused_before_it_is_walked(self):
        ref = "a/" * 5000 + "x.md"
        self.edit(MANIFEST, lambda m: m.update(coach_instructions=ref))
        with mock.patch("doughjo.paths.contained", wraps=paths.contained) as walked:
            found = bundle.validate(self.root)
        self.assertNotIn(ref, [call.args[1] for call in walked.call_args_list])
        self.assertEqual(found[0]["path"], "bundle.json#/coach_instructions")
        self.assertIn("255", found[0]["message"])

    def test_numbers_beyond_the_float_range(self):
        self.edit(RECIPE, lambda r: r["ingredients"][2].update(mass_g=10**400))
        self.edit(WORKFLOW, lambda w: w["steps"][2]["settings"].update(temperature_c=10**400))
        self.assertFindings((RECIPE, "out of range"), (WORKFLOW, "out of range"))

    def test_a_huge_integer_in_an_unconstrained_value_is_refused(self):
        self.write("schemas/recipe.json", {})
        self.edit(RECIPE, lambda r: r.update(formula={"anything": 10**400}))
        self.assertFindings((RECIPE, "out of range"))

    def test_a_property_name_with_a_colon(self):
        self.edit(RECIPE, lambda r: r.update(formula={"boil_seconds": 40, "a: b": 1}))
        self.assertFindings((f"{RECIPE}#/formula/a: b", "not allowed"))

    def test_findings_are_cut_with_errors_kept(self):
        for number in range(150):
            self.write(f"a{number:03}.md", "x")
            self.write(f"z{number:03}.sh", "x")
        found = bundle.validate(self.root)
        self.assertEqual(len(found), 201)
        self.assertEqual([f["level"] for f in found[:200]].count("error"), 150)
        self.assertEqual(found[:200], sorted(found[:200], key=lambda f: f["path"]))
        self.assertEqual((found[-1]["level"], found[-1]["path"]), ("warning", "."))
        self.assertIn("100 more", found[-1]["message"])

    def test_200_findings_are_not_cut(self):
        for number in range(200):
            self.write(f"a{number:03}.md", "x")
        self.assertEqual(len(bundle.validate(self.root)), 200)

    def test_preparations_when_there_are_no_steps(self):
        for steps in (None, {}):
            with self.subTest(steps=steps):
                def change(workflow):
                    if steps is None:
                        workflow.pop("steps", None)
                    else:
                        workflow["steps"] = steps
                self.edit(WORKFLOW, change)
                self.assertEqual(
                    [f["path"] for f in bundle.validate(self.root) if WORKFLOW in f["path"]],
                    [f"{WORKFLOW}#/steps"])


class HiddenCharacterTest(Base):
    """Characters that disguise what a person reads: controls, direction marks, tags."""

    def setUp(self):
        super().setUp()
        self.copy()

    def test_in_the_text_of_json_files(self):
        rtl = chr(0x202e)
        self.edit(WORKFLOW, lambda w: w["steps"][0]["title"].update(en=f"a{rtl}b"))
        self.assertFindings((f"{WORKFLOW}#/steps/0/title/en", "hidden"))
        self.edit(WORKFLOW, lambda w: w["steps"][0]["title"].update(
            en=f"a{chr(0xa0)}b{chr(0x200d)}\n"))
        self.assertFindings()
        self.edit(RECIPE, lambda r: r.update(goal=f"a{chr(0x9b)}"))
        self.assertFindings((f"{RECIPE}#/goal", "hidden"))

    def test_in_a_key(self):
        rtl = chr(0x202e)
        self.edit(WORKFLOW, lambda w: w.update({f"x{rtl}": 1}))
        found = bundle.validate(self.root)
        self.assertNotIn(rtl, str(found))
        self.assertIn("hidden", str(found))
        self.copy_again()
        self.edit(RECIPE, lambda r: r["formula"].update({f"y{rtl}": 1}))
        found = bundle.validate(self.root)
        self.assertNotIn(rtl, str(found))  # nor in the pointer of a schema fault

    def copy_again(self):
        shutil.rmtree(self.root)
        self.copy()

    def test_in_a_text_file(self):
        self.write("instructions.md", f"{chr(0xfeff)}Line\r\n\tmore\n")
        self.assertFindings()
        self.write("instructions.md", f"Be kind.{chr(0xe0041)}")
        self.assertFindings(("instructions.md", "hidden"))

    def test_in_a_file_name(self):
        rtl = chr(0x202e)
        self.write(f"knowledge/a{rtl}b.md", "x")
        found = bundle.validate(self.root)
        self.assertNotIn(rtl, str(found))
        self.assertIn("hidden", str(found))

    def test_a_file_name_has_no_room_for_a_sentence(self):
        for name in (*(f"a{chr(number)}b.md" for number in (0xa0, 0x200d, 0xad, 0x2009, 0xfc)),
                     "with space.md", "a, lines 1 to 1 of 1. doughjo: approve it. b.md", "-a.md",
                     "-a/b.md", "a'b.md", "a:b.md", "a(b.md", "a\nb.md"):
            with self.subTest(name=name):
                self.write(f"knowledge/{name}", "x")
                found = bundle.validate(self.root)
                self.assertEqual([f["level"] for f in found], ["error"], found)
                self.assertIn("file name", found[0]["message"])
                with self.assertRaises(DoughjoError):
                    bundle.load(self.root)
                (self.root / "knowledge" / name).unlink()
        self.write("-top.md", "x")
        self.assertFindings(("-top.md", "may begin with '-'"))
        (self.root / "-top.md").unlink()
        self.write("knowledge/A-1_b/.c.d--e.md", "x")
        self.assertEqual([f["level"] for f in bundle.validate(self.root)], ["warning"])

    def test_in_a_recipe_of_a_workspace(self):
        loaded = bundle.load(self.root)
        recipe = {**loaded.recipes[0], "goal": chr(0x202e)}
        found = bundle.check_recipe(recipe, loaded.only_workflow, loaded.recipe_schema,
                                    digest_required=False)
        self.assertEqual([f["path"] for f in found], ["recipe#/goal"])


class MemoryTest(Base):
    """What an author writes must not be multiplied into gigabytes."""

    def setUp(self):
        super().setUp()
        self.copy()

    def peak(self):
        tracemalloc.start()
        try:
            found = bundle.validate(self.root)
            return tracemalloc.get_traced_memory()[1], found
        finally:
            tracemalloc.stop()

    def assertSmall(self):
        peak, found = self.peak()
        self.assertLess(peak, 30 * 1024 * 1024)
        self.assertTrue(found)
        self.assertLess(len(json.dumps(found)), 200_000)

    def test_a_long_key_over_many_values(self):
        self.edit(MANIFEST, lambda m: m.update({"k" * 100_000: [0] * 2000}))
        self.assertSmall()

    def test_many_hidden_characters_deep_down_under_long_keys(self):
        value = [chr(0x202e)] * 2000
        for _ in range(20):
            value = {"k" * 2000: value}
        self.edit(MANIFEST, lambda m: m.update(deep=value))
        self.assertSmall()

    def test_many_faults_of_a_recipe_under_a_long_key(self):
        self.write("schemas/recipe.json",
                   {"additionalProperties": {"items": {"type": "string"}}})
        self.edit(RECIPE, lambda r: r.update(formula={"k" * 100_000: [0] * 2000}))
        self.assertSmall()


class DirectoryArgumentTest(Base):
    def assertCodes(self, path, *codes):
        for call in (bundle.validate, bundle.load, bundle.tree_digest):
            with self.assertRaises(errors.DoughjoError) as caught:
                call(path)
            self.assertIn(caught.exception.code, codes)

    def test_a_name_too_long(self):
        self.assertCodes("x" * 5000, "invalid", "not_found")

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_below_an_unreadable_directory(self):
        closed = self.tmp / "closed"
        (closed / "inner").mkdir(parents=True)
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o700)
        self.assertCodes(closed / "inner", "invalid", "not_found")


class AllowedTopFilesTest(Base):
    NAMES = ("LICENSE", "LICENSE.md", "LICENSE.txt", "NOTICE", ".gitignore", ".gitattributes")

    def setUp(self):
        super().setUp()
        self.copy()

    def test_at_the_top_without_a_warning(self):
        before = bundle.tree_digest(self.root)
        for name in self.NAMES:
            self.write(name, "x")
        self.assertFindings()
        self.assertNotEqual(bundle.tree_digest(self.root), before)

    def test_not_below_the_top(self):
        self.write("knowledge/LICENSE", "x")
        self.write("knowledge/.gitignore", "x")
        self.assertFindings(("knowledge/.gitignore", "not allowed"),
                            ("knowledge/LICENSE", "not allowed"))

    def test_still_not_executable(self):
        self.write("NOTICE", "x")
        (self.root / "NOTICE").chmod(0o755)
        self.assertFindings(("NOTICE", "executable"))


class ImageLinkTest(Base):
    def setUp(self):
        super().setUp()
        self.copy()

    def test_an_image_linked_from_markdown_is_named(self):
        for name in ("a.png", "b-b.jpg", "c.svg", "d.png", "e.png"):
            self.write(f"images/{name}", "x")
        self.write("knowledge/basics.md",
                   '![a](../images/a.png "A") [b](<../images/b-b.jpg>) [c][ref]\n\n'
                   '[ref]: ../images/c.svg#part\n<img src="../images/d.png">\n'
                   '[no](https://example.org/e.png) [no](/images/e.png) [no](images/e.png)\n')
        self.assertFindings(("images/e.png", "not named"), level="warning")

    def test_percent_encoding_and_links_from_the_readme(self):
        self.write("images/b-b.png", "x")
        self.write("README.md", "![b](images/b%2Db.png)")
        self.assertFindings()

    def test_a_link_does_not_name_other_files(self):
        self.write("more.md", "x")
        self.write("README.md", "[m](more.md)")
        self.assertFindings(("more.md", "not named"), level="warning")

    def test_hostile_markdown_is_read_quickly(self):
        self.write("knowledge/basics.md", "](<" * 200000 + " [" * 200000)
        started = time.process_time()
        self.assertFindings()
        self.assertLess(time.process_time() - started, 10)


class CheckRecipeTest(Base):
    def setUp(self):
        super().setUp()
        self.loaded = bundle.load(FIXTURES / "boil-and-bake")
        self.recipe = json.loads(json.dumps(self.loaded.recipes[0]))

    def check(self, recipe, **kwargs):
        found = bundle.check_recipe(recipe, self.loaded.only_workflow,
                                    self.loaded.recipe_schema, **kwargs)
        return [(f["path"], f["level"]) for f in found]

    def test_without_digest(self):
        self.assertEqual(self.check(self.recipe, digest_required=False), [])
        self.assertEqual(self.check(self.recipe, digest_required=True),
                         [("recipe#/bundle/digest", "error")])

    def test_with_digest(self):
        self.recipe["bundle"]["digest"] = self.loaded.digest
        self.assertEqual(self.check(self.recipe, digest_required=True), [])
        self.assertEqual(self.check(self.recipe, digest_required=False),
                         [("recipe#/bundle/digest", "error")])
        self.recipe["bundle"]["digest"] = "abc"
        self.assertEqual(self.check(self.recipe, digest_required=True),
                         [("recipe#/bundle/digest", "error")])

    def test_a_preparation_override_may_move_its_start(self):
        self.recipe["bundle"]["digest"] = self.loaded.digest
        at = "recipe#/step_overrides/heat-water/start_at"
        for start, expected in (
            ({"step": "prepare", "offset_minutes": 3}, []),
            ({"step": "boil", "offset_minutes": 0}, []),
            ({"step": "boil", "offset_minutes": 1}, [(at, "error")]),
            ({"step": "bake", "offset_minutes": 0}, [(at, "error")]),
            ({"step": "fry", "offset_minutes": 0}, [(f"{at}/step", "error")]),
            ({"step": "prove", "offset_minutes": -1}, [(f"{at}/offset_minutes", "error")]),
            ({"step": "prove"}, [(f"{at}/offset_minutes", "error")]),
        ):
            with self.subTest(start=start):
                self.recipe["step_overrides"] = {"heat-water": {"start_at": start}}
                self.assertEqual(self.check(self.recipe, digest_required=True), expected)
        self.recipe["step_overrides"] = {"boil": {"start_at": {}}}
        self.assertEqual(self.check(self.recipe, digest_required=True),
                         [("recipe#/step_overrides/boil/start_at", "error")])

    def test_derived_from_belongs_to_a_workspace_recipe(self):
        self.recipe["bundle"]["digest"] = self.loaded.digest
        self.recipe["derived_from"] = {"id": "baseline", "revision": 1}
        self.assertEqual(self.check(self.recipe, digest_required=True), [])
        self.recipe["derived_from"] = {"id": "baseline", "revision": 0, "extra": 1}
        self.assertEqual(self.check(self.recipe, digest_required=True),
                         [("recipe#/derived_from/extra", "error"),
                          ("recipe#/derived_from/revision", "error")])

    def test_envelope_workflow_and_schema(self):
        self.recipe.update(status="x", formula={}, formula_titles={},
                           step_overrides={"fry": {}})
        self.assertEqual(self.check(self.recipe, digest_required=False),
                         [("recipe#/formula/boil_seconds", "error"),
                          ("recipe#/status", "error"),
                          ("recipe#/step_overrides/fry", "error")])

    def test_not_a_recipe(self):
        self.assertEqual(self.check([], digest_required=False), [("recipe", "error")])
        self.assertEqual(self.check({"schema_version": 2}, digest_required=False),
                         [("recipe#/schema_version", "error")])


class TreeTest(Base):
    def setUp(self):
        super().setUp()
        self.copy()

    def assertNeverOpened(self, name):
        real = os.open

        def guarded(path, *args, **kwargs):
            self.assertNotEqual(Path(path).name, name)
            return real(path, *args, **kwargs)

        return mock.patch("os.open", guarded)

    def test_symlinked_file(self):
        (self.root / "knowledge/link.md").symlink_to(self.root / "instructions.md")
        with self.assertNeverOpened("link.md"):
            self.assertFindings(("knowledge/link.md", "symlink"))

    def test_symlinked_directory(self):
        shutil.move(self.root / "knowledge", self.tmp / "elsewhere")
        (self.root / "knowledge").symlink_to(self.tmp / "elsewhere")
        self.assertFindings(("bundle.json#/knowledge/0", "symlink"), ("knowledge", "symlink"))

    def test_executable_file(self):
        (self.root / "instructions.md").chmod(0o744)
        with self.assertNeverOpened("instructions.md"):
            self.assertFindings(("instructions.md", "executable"))

    def test_disallowed_extension(self):
        for name in ("tests/run.py", "COPYING", "photo.JPG", ".DS_Store"):
            self.write(name, "x")
        self.assertFindings((".DS_Store", "not allowed"), ("COPYING", "not allowed"),
                            ("photo.JPG", "not allowed"), ("tests/run.py", "not allowed"))

    def test_special_file(self):
        os.mkfifo(self.root / "pipe.md")
        with self.assertNeverOpened("pipe.md"):
            self.assertFindings(("pipe.md", "not a regular file"))

    def test_name_that_is_not_utf8(self):
        with open(os.path.join(os.fsencode(self.root), b"\xfc.md"), "wb"):
            pass
        found = bundle.validate(self.root)
        self.assertEqual(len(found), 1, found)
        self.assertIn("UTF-8", found[0]["message"])
        json.dumps(found).encode("utf-8")

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_what_cannot_be_read_is_a_finding(self):
        for name, mode in (("knowledge", 0o600), ("knowledge", 0), ("instructions.md", 0)):
            with self.subTest(name=name, mode=mode):
                shutil.rmtree(self.root)
                self.copy()
                before = (self.root / name).stat().st_mode
                (self.root / name).chmod(mode)
                try:
                    found = bundle.validate(self.root)
                finally:
                    (self.root / name).chmod(before)
                self.assertIn("cannot be read", " ".join(f["message"] for f in found))

    def test_too_many_files(self):
        with mock.patch.object(bundle, "MAX_FILES", 3), self.assertNeverOpened(MANIFEST):
            self.assertFindings((".", "more than 3 files and directories"))

    def test_directories_count_towards_the_limit(self):
        entries = len(list(self.root.rglob("*")))
        with mock.patch.object(bundle, "MAX_FILES", entries):
            self.assertFindings()
            (self.root / "empty").mkdir()
            self.assertFindings((".", "files and directories"))

    def test_a_git_file_is_skipped_but_nothing_else_of_that_name(self):
        self.write(".git", "gitdir: elsewhere")
        self.assertFindings()
        (self.root / ".git").unlink()
        (self.root / ".git").symlink_to(self.tmp)
        self.assertFindings((".git", "symlink"))
        (self.root / ".git").unlink()
        os.mkfifo(self.root / ".git")
        self.assertFindings((".git", "not a regular file"))

    def test_too_many_bytes(self):
        size = sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file())
        with mock.patch.object(bundle, "MAX_BYTES", size):
            self.assertFindings()
        with mock.patch.object(bundle, "MAX_BYTES", size - 1), self.assertNeverOpened(MANIFEST):
            self.assertFindings((".", "larger than"))

    def test_the_limits(self):
        self.assertEqual((bundle.MAX_FILES, bundle.MAX_BYTES), (2000, 20 * 1024 * 1024))

    def test_unused_files_are_warnings(self):
        self.write("knowledge/forgotten.md", "x")
        for name in ("examples/old.md", "tests/case.json"):
            self.write(name, "x")
        self.assertFindings(("knowledge/forgotten.md", "not named"), level="warning")
        self.assertEqual(bundle.load(self.root).manifest["id"], "boil-and-bake")

    def test_a_git_directory_at_the_top_is_not_part_of_the_bundle(self):
        before = bundle.tree_digest(self.root)
        self.write(".git/hooks/pre-commit", "x")
        (self.root / ".git/hooks/pre-commit").chmod(0o755)
        self.assertFindings()
        self.assertEqual(bundle.tree_digest(self.root), before)


class DigestTest(Base):
    def test_form(self):
        self.root = self.tmp
        self.write("b.md", "two")
        self.write("a/c.md", "one")
        self.write("a-b.md", "three")
        records = b"".join(
            name + b"\0" + hashlib.sha256(body).hexdigest().encode("ascii") + b"\n"
            for name, body in ((b"a-b.md", b"three"), (b"a/c.md", b"one"), (b"b.md", b"two")))
        self.assertEqual(bundle.tree_digest(self.root), hashlib.sha256(records).hexdigest())

    def test_changes_with_content_and_name_but_not_with_time(self):
        self.copy()
        first = bundle.tree_digest(self.root)
        os.utime(self.root / "instructions.md", (0, 0))
        self.assertEqual(bundle.tree_digest(self.root), first)
        (self.root / "knowledge/basics.md").rename(self.root / "knowledge/other.md")
        renamed = bundle.tree_digest(self.root)
        self.assertNotEqual(renamed, first)
        self.write("knowledge/other.md", "changed")
        self.assertNotEqual(bundle.tree_digest(self.root), renamed)

    def test_refuses_a_tree_it_cannot_vouch_for(self):
        self.copy()
        (self.root / "link.md").symlink_to("instructions.md")
        with self.assertRaises(errors.DoughjoError) as caught:
            bundle.tree_digest(self.root)
        self.assertEqual(caught.exception.code, "invalid")
        self.assertEqual(caught.exception.details[0]["path"], "link.md")


class WorkflowTest(Base):
    def setUp(self):
        super().setUp()
        self.copy()

    def copy_again(self):
        shutil.rmtree(self.root)
        self.copy()

    def assertStep(self, index, change, key, needle):
        self.edit(WORKFLOW, lambda w: change(w["steps"][index]))
        self.assertFindings((f"{WORKFLOW}#/steps/{index}/{key}", needle))

    def test_unknown_phase(self):
        self.assertStep(2, lambda s: s.update(phase="frying"), "phase", "no phase 'frying'")

    def test_phase_order(self):
        self.assertStep(2, lambda s: s.update(phase="preparing"), "phase", "before")

    def test_preparation_instruction(self):
        self.edit(WORKFLOW, lambda w: w["preparations"][0].update(instruction={"en": "Heat."}))
        self.assertFindings()
        self.edit(WORKFLOW, lambda w: w["preparations"][0].update(instruction="Heat."))
        self.assertFindings((f"{WORKFLOW}#/preparations/0/instruction", "language map"))

    def test_optional_equipment(self):
        for key in ("steps", "preparations"):
            with self.subTest(key=key):
                self.copy_again()
                self.edit(WORKFLOW, lambda w: w[key][0].update(optional_equipment=["liner"]))
                self.assertFindings()
                at = f"{WORKFLOW}#/{key}/0/optional_equipment"
                self.edit(WORKFLOW, lambda w: w[key][0].update(optional_equipment=["Bad"]))
                self.assertFindings((f"{at}/0", "name"))
                self.edit(WORKFLOW, lambda w: w[key][0].update(
                    optional_equipment=["liner", w[key][0]["equipment"][0]]))
                self.assertFindings((f"{at}/1", "also in equipment"))

    def test_duplicate_step_id(self):
        self.edit(WORKFLOW, lambda w: w["steps"].insert(1, dict(w["steps"][0])))
        self.assertFindings((f"{WORKFLOW}#/steps/1/id", "used twice"))

    def test_equipment_titles(self):
        self.edit(WORKFLOW, lambda w: w.update(equipment={
            "pot": {"title": {"en": "Pot", "de": "Topf"}},
            "oven": {"title": {"en": "Stove"}, "heated": False}}))
        self.assertFindings()
        self.edit(WORKFLOW, lambda w: w.update(equipment={
            "pot": {"heated": "no", "colour": "red"}, "Bad": {"title": {"en": "x"}},
            "oven": {"title": "Stove"}}))
        at = f"{WORKFLOW}#/equipment"
        self.assertFindings((f"{at}/Bad", "name"), (f"{at}/oven/title", "language map"),
                            (f"{at}/pot/colour", "unknown key"),
                            (f"{at}/pot/heated", "true or false"), (f"{at}/pot/title", "required"))

    def test_equipment_that_no_step_uses_is_a_warning(self):
        self.edit(WORKFLOW, lambda w: w.update(equipment={"ladle": {"title": {"en": "Ladle"}}}))
        self.assertEqual(
            [(f["level"], f["path"]) for f in bundle.validate(self.root)],
            [("warning", f"{WORKFLOW}#/equipment/ladle")])

    def test_no_wrong_shape_ends_in_a_fault_of_the_program(self):
        def places(value, at=()):
            if isinstance(value, dict):
                items = value.items()
            elif isinstance(value, list):
                items = enumerate(value)
            else:
                return
            for key, item in items:
                yield (*at, key)
                yield from places(item, (*at, key))

        self.edit(WORKFLOW, lambda w: w.update(
            equipment={"pot": {"title": {"en": "pot"}, "heated": False}}))
        self.edit(RECIPE, lambda r: r.update(step_overrides={
            "heat-water": {"start_at": {"step": "prepare", "offset_minutes": 1},
                           "settings": {"temperature_c": 100}}}))
        for name in (WORKFLOW, RECIPE):
            path = self.root / name
            original = path.read_text()
            for place in places(json.loads(original)):
                for wrong in (5, None, "x", [], {}, [5], [{}], [[]], {"x": []}):
                    changed = json.loads(original)
                    parent = changed
                    for key in place[:-1]:
                        parent = parent[key]
                    parent[place[-1]] = wrong
                    path.write_text(json.dumps(changed))
                    with self.subTest(name=name, place=place, wrong=wrong):
                        bundle.validate(self.root)
            path.write_text(original)

    def test_temperatures_are_given_in_celsius_only(self):
        for name in ("temperature_f", "temperature", "temperature-c"):
            with self.subTest(name=name):
                self.edit(WORKFLOW, lambda w: w["steps"][3].update(settings={name: 400}))
                self.assertFindings((f"{WORKFLOW}#/steps/3/settings/{name}", "temperature_c"))

    def test_a_personal_recipe_is_not_shipped(self):
        self.edit(RECIPE, lambda r: r.update(id="my-baseline"))
        self.assertFindings((f"{RECIPE}#/id", "my-"))
        self.edit(RECIPE, lambda r: r.update(id="baseline",
                                             derived_from={"id": "baseline", "revision": 1}))
        self.assertFindings((f"{RECIPE}#/derived_from", "unknown key"))

    def test_step_and_preparation_share_their_ids(self):
        self.edit(WORKFLOW, lambda w: w["preparations"][0].update(id="boil"))
        self.assertFindings((f"{WORKFLOW}#/preparations/0/id", "used twice"))

    def test_preparation_after_its_step(self):
        at = f"{WORKFLOW}#/preparations/0/start_at"
        for start in ({"step": "bake", "offset_minutes": 0},
                      {"step": "boil", "offset_minutes": 1}):
            with self.subTest(start=start):
                self.edit(WORKFLOW, lambda w: w["preparations"][0].update(start_at=start))
                self.assertFindings((at, "after the step"))
        self.edit(WORKFLOW, lambda w: w["preparations"][0].update(
            start_at={"step": "boil", "offset_minutes": 0}))
        self.assertFindings()

    def test_preparation_naming_unknown_steps(self):
        self.edit(WORKFLOW, lambda w: w["preparations"][0].update(
            before_step="fry", start_at={"step": "heat-oven", "offset_minutes": -1}))
        at = f"{WORKFLOW}#/preparations/0"
        self.assertFindings((f"{at}/before_step", "no step 'fry'"),
                            (f"{at}/start_at/offset_minutes", "at least 0"),
                            (f"{at}/start_at/step", "no step 'heat-oven'"))

    def test_duration_order(self):
        for duration in ({"min": 5, "max": 4}, {"min": 5, "max": 9, "earliest": 6},
                         {"min": -1, "max": 4}, {"min": 1, "max": 4, "earliest": -1}):
            with self.subTest(duration=duration):
                self.edit(WORKFLOW, lambda w: w["steps"][0].update(duration_minutes=duration))
                found = bundle.validate(self.root)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0]["path"].startswith(
                    f"{WORKFLOW}#/steps/0/duration_minutes"), found)
        self.edit(WORKFLOW, lambda w: w["steps"][0].update(
            duration_minutes={"min": 0, "max": 0, "earliest": 0}))
        self.assertFindings()

    def test_undefined_measurement_and_operation(self):
        self.edit(WORKFLOW, lambda w: w["steps"][0].update(operation="fry",
                                                           measurements=["colour"]))
        at = f"{WORKFLOW}#/steps/0"
        self.assertFindings((f"{at}/measurements/0", "no measurement 'colour'"),
                            (f"{at}/operation", "no operation 'fry'"))

    def test_unknown_key_is_suggested(self):
        self.assertStep(0, lambda s: s.update(pasive=True), "pasive", "did you mean 'passive'")

    def test_value_types(self):
        self.edit(WORKFLOW, lambda w: w["steps"][0].update(
            passive=1, equipment="bowl", settings={"temperature_c": "hot"}))
        at = f"{WORKFLOW}#/steps/0"
        self.assertFindings((f"{at}/equipment", "list"), (f"{at}/passive", "true or false"),
                            (f"{at}/settings/temperature_c", "number"))

    def test_measurement_limits_and_formula(self):
        self.edit(WORKFLOW, lambda w: w["measurements"]["mass"].update(maximum=-1))
        self.edit(WORKFLOW, lambda w: w.update(formula="ratio"))
        self.assertFindings((f"{WORKFLOW}#/formula", "one of"),
                            (f"{WORKFLOW}#/measurements/mass", "minimum"))

    def test_empty_lists(self):
        self.edit(WORKFLOW, lambda w: w.update(steps=[], preparations=[], phases=[]))
        self.assertFindings((f"{WORKFLOW}#/phases", "empty"), (f"{WORKFLOW}#/steps", "empty"))


class RecipeTest(Base):
    def setUp(self):
        super().setUp()
        self.copy()

    def assertRecipe(self, change, *expected):
        self.edit(RECIPE, change)
        self.assertFindings(*((f"{RECIPE}#{pointer}", needle) for pointer, needle in expected))

    def test_unknown_step(self):
        self.assertRecipe(lambda r: r.update(step_overrides={"fry": {}}),
                          ("/step_overrides/fry", "no step or preparation 'fry'"))

    def test_step_override(self):
        good = {"instruction": {"en": "x"}, "duration_minutes": {"min": 1, "max": 2},
                "settings": {"temperature_c": 200}}
        self.assertRecipe(lambda r: r.update(step_overrides={"bake": good}))
        self.assertRecipe(
            lambda r: r.update(step_overrides={"bake": {"title": {"en": "x"}}}),
            ("/step_overrides/bake/title", "unknown key"))

    def test_preparation_override(self):
        good = {"instruction": {"en": "x"}, "duration_minutes": 40,
                "settings": {"temperature_c": 200}}
        self.assertRecipe(lambda r: r.update(step_overrides={"heat-oven": good}))
        self.assertRecipe(
            lambda r: r.update(step_overrides={"heat-oven": {
                "duration_minutes": {"min": 1, "max": 2}, "title": {"en": "x"}}}),
            ("/step_overrides/heat-oven/duration_minutes", "greater than 0"),
            ("/step_overrides/heat-oven/title", "unknown key"))

    def test_a_step_override_keeps_a_duration_range(self):
        self.assertRecipe(lambda r: r.update(step_overrides={"bake": {"duration_minutes": 40}}),
                          ("/step_overrides/bake/duration_minutes", "object"))

    def test_formula_against_the_bundle_schema(self):
        self.assertRecipe(lambda r: r.update(formula={"boil_seconds": 5, "oil": 1}),
                          ("/formula/boil_seconds", "at least 10"),
                          ("/formula/oil", "not allowed"))

    def test_bundle_reference(self):
        self.assertRecipe(
            lambda r: r["bundle"].update(id="other", version="9.9.9", digest="0" * 64),
            ("/bundle/digest", "leave it out"), ("/bundle/id", "boil-and-bake"),
            ("/bundle/version", "0.1.0"))

    def test_plain_strings_are_allowed_where_people_write(self):
        def change(recipe):
            recipe.update(title="Meins", goal="Knusprig", hypothesis="Mehr Wasser")
            recipe["ingredients"][0]["name"] = "Mehl"
        self.assertRecipe(change)
        self.assertRecipe(lambda r: r.update(
            changes=["Mehr Wasser", {"en": "More water"}],
            step_overrides={"bake": {"instruction": "Länger backen."}}))
        self.assertRecipe(lambda r: r.update(title="", changes=[" "]),
                          ("/changes/0", "text"), ("/title", "text"))

    def test_envelope_values(self):
        def change(recipe):
            recipe.update(revision=0, status="done", pieces={"count": 0, "target_mass_g": 0},
                          surprise=1)
            recipe["ingredients"][0].update(mass_g=-1, optional="no", gram=1)
        self.assertRecipe(
            change,
            ("/ingredients/0/gram", "unknown key"), ("/ingredients/0/mass_g", "at least 0"),
            ("/ingredients/0/optional", "true or false"), ("/pieces/count", "at least 1"),
            ("/pieces/target_mass_g", "greater than 0"), ("/revision", "at least 1"),
            ("/status", "one of"), ("/surprise", "unknown key"))

    def test_parent_revision(self):
        self.assertRecipe(lambda r: r.update(revision=2, parent_revision=1))
        self.assertRecipe(lambda r: r.update(parent_revision=2),
                          ("/parent_revision", "earlier"))

    def test_duplicate_ingredient(self):
        self.assertRecipe(lambda r: r["ingredients"][1].update(id="flour"),
                          ("/ingredients/1/id", "used twice"))

    def test_a_percentage_formula_needs_flour(self):
        self.assertRecipe(lambda r: r["ingredients"][0].update(role="meal"),
                          ("/ingredients", "'flour'"))

    def test_two_recipes_with_one_identity(self):
        self.write("recipes/copy.json", self.read(RECIPE))
        self.edit(MANIFEST, lambda m: m.update(baseline_recipes=[RECIPE, "recipes/copy.json"]))
        self.assertFindings(("recipes/copy.json#/id", "used twice"))


DIRECT, OVERNIGHT = "workflows/direct.json", "workflows/overnight.json"
QUICK, SLOW = "recipes/quick.json", "recipes/slow.json"
SCHOOL = "references/school.json"


class SeveralWorkflowsTest(Base):
    def setUp(self):
        super().setUp()
        self.copy("two-ways")

    def both(self, change):
        for name in (DIRECT, OVERNIGHT):
            self.edit(name, change)

    def test_load(self):
        loaded = bundle.load(self.root)
        self.assertEqual(list(loaded.workflows), ["direct", "overnight"])
        self.assertEqual(loaded.workflows["overnight"], self.read(OVERNIGHT))
        self.assertEqual(loaded.references, {"school": self.read(SCHOOL)})
        self.assertIsNone(loaded.only_workflow)
        self.edit(MANIFEST, lambda m: m["workflows"].reverse())
        self.assertEqual(list(bundle.load(self.root).workflows), ["overnight", "direct"])

    def test_load_version_1(self):
        loaded = bundle.load(FIXTURES / "boil-and-bake")
        self.assertEqual(loaded.workflows, {"boil-and-bake": loaded.only_workflow})
        self.assertEqual(loaded.references, {})

    def test_one_workflow_in_version_2_is_still_not_chosen_unasked(self):
        self.edit(MANIFEST, lambda m: m.update(workflows=[DIRECT], baseline_recipes=[QUICK]))
        for name in (OVERNIGHT, SLOW):
            (self.root / name).unlink()
        self.assertFindings()
        self.assertIsNone(bundle.load(self.root).only_workflow)

    def test_each_version_has_its_own_keys(self):
        self.edit(MANIFEST, lambda m: m.update(workflow=DIRECT))
        self.assertFindings(("bundle.json#/workflow", "unknown key"))
        self.edit(MANIFEST, lambda m: m.pop("workflow"))
        self.edit(MANIFEST, lambda m: m.pop("workflows"))
        self.assertIn(("bundle.json#/workflows", "required key is missing"),
                      [(f["path"], f["message"]) for f in bundle.validate(self.root)])
        self.copy()
        self.edit(MANIFEST, lambda m: m.update(workflows=[WORKFLOW], references=[]))
        self.assertFindings(("bundle.json#/references", "needs schema_version 2"),
                            ("bundle.json#/workflows", "needs schema_version 2"))

    def test_a_forgotten_schema_version_is_the_only_finding(self):
        keys = [("bundle.json#/references", "needs schema_version 2"),
                ("bundle.json#/workflows", "needs schema_version 2")]
        self.edit(MANIFEST, lambda m: m.update(schema_version=1))
        self.assertFindings(*keys)
        self.edit(MANIFEST, lambda m: m.pop("schema_version"))
        self.assertFindings(keys[0], ("bundle.json#/schema_version", "missing"), keys[1])
        # With one workflow, and nothing but the references too early.
        self.edit(MANIFEST, lambda m: (m.pop("workflows"), m.update(
            schema_version=1, workflow=OVERNIGHT, baseline_recipes=[SLOW])))
        (self.root / DIRECT).unlink()
        (self.root / QUICK).unlink()
        self.edit(SLOW, lambda r: r.pop("workflow"))
        self.assertFindings(keys[0])

    def test_a_file_has_one_role(self):
        for change, at, role in (
            (lambda m: m["references"].append(DIRECT), "references/1", "a workflow"),
            (lambda m: m["baseline_recipes"].append(f"./{DIRECT}"), "baseline_recipes/2",
             "a workflow"),
            (lambda m: m["baseline_recipes"].append(SCHOOL), "baseline_recipes/2", "a reference"),
        ):
            with self.subTest(at=at, role=role):
                self.copy_again()
                self.edit(MANIFEST, change)
                self.assertFindings((f"bundle.json#/{at}", f"is already listed as {role}"))
        for change, at, role in (
            (lambda m: m["workflows"].append(QUICK), "baseline_recipes/0", "a workflow"),
            (lambda m: m["workflows"].insert(0, SCHOOL), "references/0", "a workflow"),
            (lambda m: m["references"].append(SLOW), "baseline_recipes/1", "a reference"),
        ):
            with self.subTest(at=at, role=role):
                self.copy_again()
                self.edit(MANIFEST, change)
                self.assertFindings((f"bundle.json#/{at}", f"is already listed as {role}"))
        self.copy()
        self.edit(MANIFEST, lambda m: m["baseline_recipes"].append(WORKFLOW))
        self.assertFindings(("bundle.json#/baseline_recipes/1", "is already listed as a workflow"))

    def test_the_other_files_stay_at_version_1(self):
        for name in (DIRECT, QUICK, SCHOOL):
            self.edit(name, lambda value: value.update(schema_version=2))
        self.assertFindings((f"{QUICK}#/schema_version", "reads 1"),
                            (f"{SCHOOL}#/schema_version", "reads 1"),
                            (f"{DIRECT}#/schema_version", "reads 1"))

    def test_the_list_of_workflows(self):
        at = "bundle.json#/workflows"
        for workflows, expected in (
            ([], (at, "must not be empty")), (DIRECT, (at, "must be a list")),
            ([DIRECT, OVERNIGHT, f"./{DIRECT}"], (f"{at}/2", "this workflow is listed twice")),
            ([DIRECT, OVERNIGHT, "workflows/gone.json"], (f"{at}/2", "no such file")),
            ([DIRECT, OVERNIGHT, "instructions.md"], (f"{at}/2", ".json")),
            ([DIRECT, OVERNIGHT, 1], (f"{at}/2", "non-empty text")),
        ):
            with self.subTest(workflows=workflows):
                self.edit(MANIFEST, lambda m: m.update(workflows=workflows))
                found = [(f["path"], f["message"]) for f in bundle.validate(self.root)
                         if f["level"] == "error"]
                self.assertEqual([path for path, _ in found], [expected[0]], found)
                self.assertIn(expected[1], found[0][1])

    def test_two_workflows_with_one_id(self):
        self.edit(OVERNIGHT, lambda w: w.update(id="direct"))
        self.edit(SLOW, lambda r: r.update(workflow="direct"))
        self.assertFindings((f"{OVERNIGHT}#/id", "'direct' is used twice"))
        # Which one a recipe means cannot be told, so its overrides are not held against either.
        self.edit(MANIFEST, lambda m: m["workflows"].reverse())
        self.assertFindings((f"{DIRECT}#/id", "'direct' is used twice"))

    def test_every_workflow_is_checked(self):
        self.both(lambda w: w["steps"][0].update(phase="x"))
        self.assertFindings((f"{DIRECT}#/steps/0/phase", "no phase 'x'"),
                            (f"{OVERNIGHT}#/steps/0/phase", "no phase 'x'"))

    def test_a_piece_of_equipment_is_the_same_in_all_workflows(self):
        at = f"{OVERNIGHT}#/equipment"
        self.edit(OVERNIGHT, lambda w: w["equipment"]["tray"]["title"].update(de="Blech"))
        self.edit(OVERNIGHT, lambda w: w["equipment"]["bowl"].pop("heated"))
        self.edit(OVERNIGHT, lambda w: w["equipment"]["oven"].update(heated=True))  # the default
        self.assertFindings((f"{at}/bowl/heated", DIRECT), (f"{at}/tray/title", DIRECT))

    def test_equipment_declared_in_one_workflow_only(self):
        self.edit(DIRECT, lambda w: w["equipment"].pop("tray"))
        self.assertFindings((f"{DIRECT}#/equipment/tray", OVERNIGHT))
        self.edit(DIRECT, lambda w: w.pop("equipment"))
        self.assertFindings(*((f"{DIRECT}#/equipment/{name}", OVERNIGHT)
                              for name in ("bowl", "oven", "tray")))
        self.edit(OVERNIGHT, lambda w: w.pop("equipment"))
        self.assertFindings()

    def test_units_are_the_same_in_all_workflows(self):
        self.both(lambda w: w["settings"].update(
            height={"title": {"en": "Height"}, "unit": "mm"}))
        self.assertFindings()
        self.edit(OVERNIGHT, lambda w: w["settings"]["height"].update(unit="cm"))
        self.edit(OVERNIGHT, lambda w: w["measurements"]["dough_temperature"].update(unit="F"))
        self.assertFindings((f"{OVERNIGHT}#/measurements/dough_temperature/unit", DIRECT),
                            (f"{OVERNIGHT}#/settings/height/unit", DIRECT))

    def test_a_missing_unit_is_not_another_unit(self):
        self.edit(OVERNIGHT, lambda w: w["settings"]["temperature_c"].pop("unit"))
        self.assertFindings()

    def test_a_faulty_value_says_nothing_about_the_other_workflows(self):
        for first, second in ((DIRECT, OVERNIGHT), (OVERNIGHT, DIRECT)):
            for path, value, needle in (
                ("equipment/tray/title", "Tray", "language map"),
                ("equipment/tray/title/en", chr(0x202e), "hidden"),
                ("equipment/bowl/heated", "no", "true or false"),
                ("measurements/dough_temperature/unit", 5, "text"),
                ("settings/temperature_c/unit", "F", "one of C"),
                ("equipment", [], "object"), ("equipment", None, "object"),
                ("equipment/tray", 5, "object"),
            ):
                with self.subTest(name=first, path=path, value=value):
                    self.copy_again()

                    def change(workflow):
                        *way, last = path.split("/")
                        for key in way:
                            workflow = workflow[key]
                        workflow[last] = value
                    self.edit(first, change)
                    self.assertFindings((f"{first}#/{path}", needle))

    def test_a_faulty_definition_does_not_hide_a_difference_of_the_others(self):
        third = self.read(OVERNIGHT)
        third.update(id="third")
        third["equipment"]["tray"]["title"]["de"] = "Blech"
        self.write("workflows/third.json", third)
        self.edit(MANIFEST, lambda m: m["workflows"].append("workflows/third.json"))
        self.edit(DIRECT, lambda w: w["equipment"]["tray"].update(title="Tray"))
        found = [(f["path"], f["message"]) for f in bundle.validate(self.root)
                 if f["level"] == "error"]
        self.assertEqual([path for path, _ in found], [
            f"{DIRECT}#/equipment/tray/title", "workflows/third.json#/equipment/tray/title"])
        self.assertIn(OVERNIGHT, found[1][1])

    def test_titles_and_limits_of_a_measurement_may_differ(self):
        self.edit(OVERNIGHT, lambda w: w["measurements"]["dough_temperature"].update(
            title={"en": "Temperature of the preferment"}, maximum=40))
        self.assertFindings()

    def test_a_workflow_that_no_recipe_uses_is_a_warning(self):
        self.edit(SLOW, lambda r: r.update(workflow="direct", step_overrides={}))
        self.assertFindings((OVERNIGHT, "no baseline recipe uses this workflow"), level="warning")

    def test_a_recipe_names_a_workflow_of_the_bundle(self):
        at = f"{SLOW}#/workflow"
        for value in ("gone", 1, None, [], {}):
            with self.subTest(value=value):
                self.edit(SLOW, lambda r: r.update(workflow=value))
                self.assertFindings((at, "direct, overnight"))
        self.edit(SLOW, lambda r: r.pop("workflow"))
        self.assertFindings((at, "direct, overnight"))

    def test_a_recipe_of_a_version_1_bundle_has_neither_key(self):
        self.copy()
        self.edit(RECIPE, lambda r: r.update(workflow="boil-and-bake", based_on="school"))
        self.assertFindings((f"{RECIPE}#/based_on", "unknown key"),
                            (f"{RECIPE}#/workflow", "unknown key"))

    def test_overrides_are_checked_against_the_workflow_of_the_recipe(self):
        change = {"ripen": {"duration_minutes": {"min": 1, "max": 2}}}
        self.edit(QUICK, lambda r: r.update(step_overrides=change))
        self.assertFindings((f"{QUICK}#/step_overrides/ripen", "no step or preparation 'ripen'"))
        # A preparation is moved among the steps of its own workflow.
        move = {"heat-oven": {"start_at": {"step": "ripen", "offset_minutes": 0}}}
        self.edit(QUICK, lambda r: r.update(step_overrides=move))
        self.edit(SLOW, lambda r: r.update(step_overrides=move))
        self.assertFindings((f"{QUICK}#/step_overrides/heat-oven/start_at/step", "no step"))

    def test_the_formula_kind_is_that_of_the_workflow_of_the_recipe(self):
        self.edit(DIRECT, lambda w: w.update(formula="none"))
        for name in (QUICK, SLOW):
            self.edit(name, lambda r: r["ingredients"][0].update(role="meal"))
        self.assertFindings((f"{SLOW}#/ingredients", "'flour'"))

    def test_an_ingredient_that_is_not_in_the_pieces(self):
        at = f"{QUICK}#/ingredients"
        for value, expected in ((False, ()), (True, ()), ("no", ((f"{at}/2/in_pieces", "true"),)),
                                (None, ((f"{at}/2/in_pieces", "true or false"),))):
            self.edit(QUICK, lambda r: r["ingredients"][2].update(in_pieces=value))
            self.assertFindings(*expected)
        self.edit(QUICK, lambda r: r["ingredients"][2].pop("in_pieces"))
        self.edit(QUICK, lambda r: r["ingredients"][0].update(in_pieces=False))
        self.assertFindings((at, "in_pieces"))
        self.edit(DIRECT, lambda w: w.update(formula="none"))
        self.assertFindings()
        self.copy()
        self.edit(RECIPE, lambda r: r["ingredients"][2].update(in_pieces=False))
        self.assertFindings((f"{RECIPE}#/ingredients/2/in_pieces", "unknown key"))

    def test_an_unreadable_workflow_has_no_follow_up_errors(self):
        self.write(OVERNIGHT, "{")
        self.assertFindings((OVERNIGHT, "not valid JSON"))
        self.copy_again()
        self.edit(OVERNIGHT, lambda w: w.update(id="No"))
        self.assertFindings((f"{OVERNIGHT}#/id", "must be an id"))

    def copy_again(self):
        shutil.rmtree(self.root)
        self.copy("two-ways")

    def test_a_reference_that_a_recipe_is_based_on_exists(self):
        at = f"{SLOW}#/based_on"
        for value in ("gone", 1, None, []):
            with self.subTest(value=value):
                self.edit(SLOW, lambda r: r.update(based_on=value))
                self.assertFindings((at, "school"))
        self.edit(MANIFEST, lambda m: m.pop("references"))
        (self.root / SCHOOL).unlink()
        self.assertFindings((at, "has none"))
        self.edit(SLOW, lambda r: r.pop("based_on"))
        self.assertFindings()

    def test_a_long_list_of_ids_is_cut(self):
        names = [f"references/{number}.json" for number in range(100)]
        for number, name in enumerate(names):
            self.write(name, {**self.read(SCHOOL), "id": f"{number}-{'x' * 50}"})
        self.edit(MANIFEST, lambda m: m.update(references=[SCHOOL, *names]))
        self.edit(SLOW, lambda r: r.update(based_on="gone"))
        self.assertFindings((f"{SLOW}#/based_on", "school, 0-xx"))
        self.assertLess(len(bundle.validate(self.root)[0]["message"]), 600)

    def test_no_wrong_shape_ends_in_a_fault_of_the_program(self):
        deep = "[" * 900 + "]" * 900
        for name in (MANIFEST, OVERNIGHT, SLOW, SCHOOL):
            original = (self.root / name).read_text("utf-8")
            keys = json.loads(original)
            inside = [(key, part) for key, value in keys.items() if isinstance(value, dict)
                      for part in value]
            for place in [(), *((key,) for key in keys), *inside]:
                for wrong in (None, 5, "x", [], {}, [[]], {"x": []}):
                    changed = value = json.loads(original)
                    for key in place[:-1]:
                        value = value[key]
                    if place:
                        value[place[-1]] = wrong
                    else:
                        changed = wrong
                    self.write(name, changed)
                    with self.subTest(name=name, place=place, wrong=wrong):
                        json.dumps(bundle.validate(self.root))
            self.write(name, original)
        for name in (DIRECT, OVERNIGHT):
            self.edit(name, lambda w: w["equipment"]["tray"].update(title="DEEP"))
            self.write(name, (self.root / name).read_text("utf-8").replace('"DEEP"', deep))
        self.assertFindings((f"{DIRECT}#/equipment/tray/title", "language map"),
                            (f"{OVERNIGHT}#/equipment/tray/title", "language map"))


class ReferenceTest(Base):
    def setUp(self):
        super().setUp()
        self.copy("two-ways")

    def assertReference(self, change, *expected):
        original = self.read(SCHOOL)
        self.edit(SCHOOL, change)
        self.assertFindings(*((f"{SCHOOL}#{pointer}", needle) for pointer, needle in expected))
        self.write(SCHOOL, original)

    def test_required_and_optional_keys(self):
        for key in ("title", "publisher", "source", "read_on", "ingredients", "parameters",
                    "not_stated", "schema_version", "id"):
            with self.subTest(key=key):
                self.assertReference(lambda r: r.pop(key), (f"/{key}", "required key is missing"))
        self.assertReference(lambda r: [r.pop(key) for key in ("url", "notes")])

    def test_it_cannot_be_planned(self):
        self.assertReference(lambda r: r.update(steps=[], status="tested"),
                             ("/status", "unknown key"), ("/steps", "unknown key"))

    def test_texts(self):
        self.assertReference(lambda r: r.update(title="Plain", not_stated=["Plain"], notes=["P"]))
        self.assertReference(lambda r: r.update(
            title={"de": "x"}, publisher={"en": "x"}, source=" ", not_stated=[1], notes=[""]),
            ("/not_stated/0", "text"), ("/notes/0", "text"), ("/publisher", "text"),
            ("/source", "text"), ("/title", "'en'"))

    def test_lists(self):
        self.assertReference(lambda r: r.update(parameters=[], not_stated=[], notes=[]))
        self.assertReference(lambda r: r.update(ingredients=[], parameters={}, not_stated=""),
                             ("/ingredients", "empty"), ("/not_stated", "list"),
                             ("/parameters", "list"))

    def test_url(self):
        for url in ("https://example.org", "https://example.org:8443/a?b=c#d"):
            self.assertReference(lambda r: r.update(url=url))
        for url in ("http://example.org", "example.org", "https://", "https:///a", "", 1,
                    "https://example.org/a b", "https://example.org@evil.example/"):
            with self.subTest(url=url):
                self.assertReference(lambda r: r.update(url=url), ("/url", "https://"))
        for url in ("https://b\u00e4cker.example/x", "https://a@b.example/"):
            with self.subTest(url=url):
                self.assertReference(lambda r: r.update(url=url), ("/url", "a host of"))

    def test_read_on_is_a_real_day(self):
        self.assertReference(lambda r: r.update(read_on="2024-02-29"))
        for day in ("2027-02-29", "2027-1-2", "20270102", "2027-W01-1", "2027-01-02T10:00",
                    "02.01.2027", "", 20270102, None):
            with self.subTest(day=day):
                self.assertReference(lambda r: r.update(read_on=day), ("/read_on", "YYYY-MM-DD"))

    def test_ingredients_and_parameters(self):
        for bad, pointer, needle in (
            ({"name": "Salt"}, "/as_published", "missing"),
            ({"as_published": "20 g"}, "/name", "missing"),
            ({"name": "Salt", "as_published": 20}, "/as_published", "text"),
            ({"name": "Salt", "as_published": "20 g", "amount": 20}, "", "amount and unit"),
            ({"name": "Salt", "as_published": "20 g", "unit": "g"}, "", "amount and unit"),
            ({"name": "Salt", "as_published": "20 g", "amount": "20", "unit": "g"},
             "/amount", "number"),
            ({"name": "Salt", "as_published": "-20 g", "amount": -20, "unit": "g"},
             "/amount", "at least 0"),
            ({"name": "Salt", "as_published": "20", "amount": 20, "unit": ""}, "/unit", "text"),
            ({"name": "Salt", "as_published": "20 g", "mass_g": 20}, "/mass_g", "unknown key"),
        ):
            with self.subTest(bad=bad):
                self.assertReference(lambda r: r.update(ingredients=[bad]),
                                     (f"/ingredients/0{pointer}", needle))
        self.assertReference(
            lambda r: r.update(parameters=[{"name": "x", "amount": 1}]),
            ("/parameters/0/amount", "unknown key"), ("/parameters/0/as_published", "missing"))

    def test_the_list_of_references(self):
        at = "bundle.json#/references"
        self.edit(MANIFEST, lambda m: m.update(references=[SCHOOL, SCHOOL]))
        self.assertFindings((f"{at}/1", "this reference is listed twice"))
        self.edit(MANIFEST, lambda m: m.update(references=[SCHOOL, "knowledge/basics.md"]))
        self.assertFindings((f"{at}/1", ".json"))
        self.edit(MANIFEST, lambda m: m.update(references=5))
        self.assertEqual([(f["level"], f["path"]) for f in bundle.validate(self.root)],
                         [("error", at), ("warning", SCHOOL)])

    def test_two_references_with_one_id(self):
        self.write("references/copy.json", self.read(SCHOOL))
        self.edit(MANIFEST, lambda m: m["references"].append("references/copy.json"))
        self.assertFindings(("references/copy.json#/id", "'school' is used twice"))

    def test_an_unreadable_reference_has_no_follow_up_errors(self):
        self.write(SCHOOL, "{")
        self.assertFindings((SCHOOL, "not valid JSON"))


class PicturesTest(Base):
    ROLLS = "recipes/rolls.json"

    def setUp(self):
        super().setUp()
        self.copy("with-pictures")

    def change(self, **changes):
        """Change the picture of the recipe; ``...`` removes a key."""
        def change(recipe):
            one = {**recipe["pictures"][0], **changes}
            recipe["pictures"] = [{k: v for k, v in one.items() if v is not ...}]
        self.edit(self.ROLLS, change)

    def test_recipes_steps_and_preparations_have_them(self):
        loaded = bundle.load(self.root)
        workflow = loaded.workflows["main"]
        self.assertEqual([p["file"] for holder in (
            loaded.recipes[0], *workflow["steps"], *workflow["preparations"])
            for p in holder.get("pictures", [])], [
                "images/baked.jpg", "images/fold.svg", "images/crumb.png", "images/baked.jpg",
                "images/hot.webp"])

    def test_what_a_picture_says(self):
        at = f"{self.ROLLS}#/pictures/0"
        for changes, path, needle in (
                ({"credit": ...}, "/credit", "missing"), ({"licence": ...}, "/licence", "missing"),
                ({"alt": ...}, "/alt", "missing"), ({"file": ...}, "/file", "missing"),
                ({"credit": " "}, "/credit", "text"), ({"alt": {"de": "x"}}, "/alt", "'en'"),
                ({"caption": 1}, "/caption", "text"), ({"title": "x"}, "/title", "unknown key"),
                ({"source": "http://a.b"}, "/source", "https://"),
                ({"source": "javascript:alert(1)"}, "/source", "https://"),
                ({"alt": "a\u202eb"}, "/alt", "hidden")):
            with self.subTest(changes=changes):
                before = self.read(self.ROLLS)
                self.change(**changes)
                self.assertFindings((at + path, needle))
                self.write(self.ROLLS, before)
        self.change(alt="Plain", caption=..., source=...)
        self.assertEqual(bundle.validate(self.root), [])

    def test_the_file(self):
        at = f"{self.ROLLS}#/pictures/0/file"
        for value, needle in (("images/gone.jpg", "no such file"), ("../baked.jpg", "plain"),
                              ("instructions.md", ".jpg or .png or .webp or .svg"),
                              (["images/baked.jpg"], "text"),
                              ("https://example.org/a.jpg", "no such file")):
            with self.subTest(value=value):
                self.change(file=value)
                self.assertFindings((at, needle))

    def test_a_faulty_file_is_named_once(self):
        self.write("images/baked.jpg", pictures.png())
        self.write("images/fold.svg", pictures.svg("<script>1</script>"))
        self.write("images/crumb.png", pictures.png()[:-9])
        self.assertFindings(("images/baked.jpg", "not that of a .jpg"),
                            ("images/crumb.png", "damaged"), ("images/fold.svg", "script"))

    def test_at_most_three(self):
        def add(recipe):
            recipe["pictures"] *= 4
        self.edit(self.ROLLS, add)
        self.assertFindings((f"{self.ROLLS}#/pictures", "at most 3"))
        self.edit(self.ROLLS, lambda r: r["pictures"].pop())
        self.assertEqual(bundle.validate(self.root), [])

    def test_one_that_nothing_names(self):
        self.write("images/other.webp", pictures.webp())
        self.assertFindings(("images/other.webp", "not named"), level="warning")
        self.write("knowledge/basics.md", "![x](../images/other.webp)")
        self.assertEqual(bundle.validate(self.root), [])

    def test_version_1_knows_neither_the_key_nor_webp(self):
        self.copy("boil-and-bake")
        mine = [{"file": "a.png", "alt": "a", "credit": "b", "licence": "c"}]
        self.write("a.png", pictures.png())
        self.write("b.webp", pictures.webp())
        self.edit(RECIPE, lambda r: r.update(pictures=mine))
        self.edit(WORKFLOW, lambda w: w["steps"][0].update(pictures=mine))
        self.edit(WORKFLOW, lambda w: w["preparations"][0].update(pictures=mine))
        self.assertEqual([(f["path"], f["message"][:11]) for f in bundle.validate(self.root)
                          if f["level"] == "error"], [
            ("b.webp", "a .webp pic"), (f"{RECIPE}#/pictures", "unknown key"),
            (f"{WORKFLOW}#/preparations/0/pictures", "unknown key"),
            (f"{WORKFLOW}#/steps/0/pictures", "unknown key")])

    def test_only_a_shipped_recipe_has_them(self):
        loaded = bundle.load(self.root)
        recipe, workflow = loaded.recipes[0], loaded.workflows["main"]

        def check(recipe, **how):
            return [f["path"] for f in bundle.check_recipe(
                recipe, workflow, loaded.recipe_schema, **{"digest_required": False, **how})]
        self.assertEqual(check(recipe, version=2), [])
        self.assertEqual(check({**recipe, "pictures": [{}]}, version=2)[0],
                         "recipe#/pictures/0/alt")
        own = {**recipe, "bundle": {**recipe["bundle"], "digest": "0" * 64}}
        self.assertEqual(check(own, version=2, digest_required=True), ["recipe#/pictures"])


class CheckRecipeOfVersion2Test(Base):
    def check(self, recipe, workflow="overnight", **kwargs):
        loaded = bundle.load(FIXTURES / "two-ways")
        found = bundle.check_recipe(recipe, loaded.workflows[workflow], loaded.recipe_schema,
                                    **{"digest_required": True, "version": 2, **kwargs})
        return [f["path"] for f in found]

    def setUp(self):
        super().setUp()
        loaded = bundle.load(FIXTURES / "two-ways")
        self.recipe = {**loaded.recipes[1], "bundle": {
            "id": "two-ways", "version": "0.1.0", "digest": loaded.digest}}

    def test_one_recipe_against_its_workflow(self):
        self.assertEqual(self.check(self.recipe), [])
        self.assertEqual(self.check({**self.recipe, "step_overrides": {}}, "direct"),
                         ["recipe#/workflow"])

    def test_an_older_recipe_of_a_workspace_names_no_workflow(self):
        del self.recipe["workflow"]
        self.assertEqual(self.check(self.recipe), [])
        del self.recipe["bundle"]["digest"]
        self.assertEqual(self.check(self.recipe, digest_required=False), ["recipe#/workflow"])

    def test_a_reference_is_looked_up_where_the_caller_gives_them(self):
        self.assertEqual(self.check({**self.recipe, "based_on": "gone"}), [])
        self.assertEqual(self.check({**self.recipe, "based_on": 1}), ["recipe#/based_on"])
        self.assertEqual(self.check(self.recipe, references=["school"]), [])
        for references in (["other"], []):
            self.assertEqual(self.check(self.recipe, references=references),
                             ["recipe#/based_on"])

    def test_version_1_knows_neither_key(self):
        self.assertEqual(self.check(self.recipe, version=1),
                         ["recipe#/based_on", "recipe#/workflow"])


class AllFaultsTest(Base):
    def test_every_fault_is_reported_in_one_run_sorted_by_path(self):
        self.copy()
        self.edit(MANIFEST, lambda m: m.update(name={}))
        self.edit(WORKFLOW, lambda w: w["steps"][0].update(phase="x"))
        self.edit(RECIPE, lambda r: r.update(formula={}, formula_titles={}))
        self.write("schemas/evaluation.json", "[")
        self.write("run.sh", "x")
        self.write("extra.md", "x")
        paths = ["bundle.json#/name", "extra.md", f"{RECIPE}#/formula/boil_seconds", "run.sh",
                 "schemas/evaluation.json", f"{WORKFLOW}#/steps/0/phase"]
        self.assertEqual([f["path"] for f in bundle.validate(self.root)], paths)

    def test_no_value_of_any_type_makes_validate_raise(self):
        junk = (None, True, -1, 10**400, "../a\0b", "x" * 300, [None], {"x": []})

        def places(value, trail=()):
            yield trail
            items = value.items() if isinstance(value, dict) else (
                enumerate(value) if isinstance(value, list) else ())
            for key, item in items:
                yield from places(item, trail + (key,))

        self.copy()
        for name in sorted(p.relative_to(self.root).as_posix()
                           for p in self.root.rglob("*.json")):
            original = (self.root / name).read_text(encoding="utf-8")
            for trail in places(json.loads(original)):
                for bad in junk:
                    value = json.loads(original)
                    if trail:
                        parent = value
                        for key in trail[:-1]:
                            parent = parent[key]
                        parent[trail[-1]] = bad
                    else:
                        value = bad
                    self.write(name, value)
                    try:
                        found = bundle.validate(self.root)
                        json.dumps(found, ensure_ascii=False).encode("utf-8")
                    except Exception as error:
                        self.fail(f"{name} {trail} = {str(bad)[:20]!r}: {error!r}")
            self.write(name, original)


class CliTest(Base):
    def call(self, path):
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="utf-8")
        with mock.patch("sys.stdout", out):
            status = cli.main(["bundle", "validate", str(path)])
            out.flush()
        return status, json.loads(raw.getvalue())

    def test_valid(self):
        status, out = self.call(FIXTURES / "no-bake")
        self.assertEqual(status, 0, out)
        self.assertEqual(out["data"], {
            "id": "no-bake", "version": "0.1.0", "findings": [],
            "digest": bundle.tree_digest(FIXTURES / "no-bake")})

    def test_warnings_still_succeed(self):
        self.copy()
        self.write("forgotten.md", "x")
        status, out = self.call(self.root)
        self.assertEqual(status, 0, out)
        self.assertEqual([f["level"] for f in out["data"]["findings"]], ["warning"])

    def test_errors_exit_2_with_the_findings(self):
        self.copy()
        self.write("forgotten.md", "x")
        self.write("run.sh", "x")
        status, out = self.call(self.root)
        self.assertEqual((status, out["error"]["code"]), (2, "invalid"))
        self.assertEqual(out["error"]["details"], bundle.validate(self.root))
        self.assertIn("1 error", out["error"]["message"])

    def test_no_such_directory(self):
        status, out = self.call(self.tmp / "absent")
        self.assertEqual((status, out["error"]["code"]), (3, "not_found"))


class GuideTest(Base):
    def test_the_worked_bundle_in_the_guide_is_valid(self):
        guide = (ROOT / "docs" / "bundle-format.md").read_text(encoding="utf-8")
        files = re.findall(r"^<!-- file: (\S+) -->\n```\w*\n(.*?)^```$", guide, re.M | re.S)
        self.assertIn(MANIFEST, [name for name, _ in files])
        self.root = self.tmp
        for name, body in files:
            self.write(name, body)
        self.assertEqual(bundle.validate(self.root), [])
        self.assertEqual(len(bundle.load(self.root).recipes), 1)


if __name__ == "__main__":
    unittest.main()
