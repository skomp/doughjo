"""Bundles for other products: what they do, and how it is made safe, comes from the bundle."""

import json
import re

from doughjo import bundle, plan, workspace
from tests import ROOT
from tests.unit.test_sheet import SheetCase
from tests.unit.test_workspace import FIXTURES

# bundle -> (order of the steps, what heats, the step it serves, its temperature)
PRODUCTS = {
    "bagels": (["mix", "shape", "prove", "boil", "bake", "cool"], "heat-water", "boil", 100),
    "berliner": (["mix", "rise", "shape", "prove", "fry", "cool", "fill"], "heat-fat", "fry", 170),
}
# What has to be read before and while something is hot: in the box, at the heating, at the step.
WARNINGS = {
    ("bagels", "en"): ("cool running water", "turn the handles away", "its steam scald"),
    ("bagels", "de"): ("kühlem fließendem Wasser", "dreh die Griffe", "sein Dampf verbrühen"),
    ("berliner", "en"): ("never put water on it", "stay with it", "can catch fire"),
    ("berliner", "de"): ("niemals Wasser darauf", "bleib ab jetzt dabei", "kann Feuer fangen"),
}


def workflow_of(name):
    """The one workflow of a fixture, in a bundle of either version."""
    [workflow] = bundle.load(FIXTURES / name).workflows.values()
    return workflow


class FixtureTest(SheetCase):
    def test_valid_and_untested(self):
        for name in PRODUCTS:
            with self.subTest(name):
                self.assertEqual(bundle.validate(FIXTURES / name), [])
                self.assertEqual([r["status"] for r in bundle.load(FIXTURES / name).recipes],
                                 ["hypothesis"])
                for page in ("README.md", "instructions.md", "knowledge/safety.md"):
                    self.assertIn("Untested test fixture",
                                  (FIXTURES / name / page).read_text("utf-8"))

    def test_safety_names_its_sources_and_the_day(self):
        for name, publisher in (("bagels", "NHS"), ("berliner", "London Fire Brigade")):
            text = (FIXTURES / name / "knowledge/safety.md").read_text("utf-8")
            _, sources = text.split("## Sources, read on 2027-01-02\n")
            self.assertRegex(sources, rf"(?s){publisher}.{{0,80}}<https://[^>\s]+>")

    def test_a_burn_is_treated_as_the_source_says(self):
        for name in PRODUCTS:
            [burn] = [text for text in workflow_of(name)["emergency"] if "burnt" in text["en"]]
            for language, *words in (
                    ("en", "20 minutes", "clothing and jewellery", "unless it sticks",
                     "face, genitals or bottom"),
                    ("de", "20 Minuten", "Kleidung und Schmuck", "außer was an der Haut klebt",
                     "im Gesicht, an den Genitalien oder am Po")):
                for word in words:
                    self.assertIn(word, burn[language])
            text = " ".join((FIXTURES / name / "knowledge/safety.md").read_text("utf-8").split())
            source = text.split("conditions/burns-and-scalds/>")[1].split("<https")[0]
            self.assertIn("clothing and jewellery", source)
            self.assertIn("face, genitals or bottom", source)

    def test_what_is_hot_is_switched_off_after_its_last_step(self):
        """The hob by the step after the boiling, the oven and the fryer by the last one or after."""
        for name, step, en, de in (
                ("bagels", "bake", "Switch off the hob", "Schalte die Herdplatte aus"),
                ("bagels", "cool", "Switch off the oven", "Schalte den Backofen aus"),
                ("berliner", "fry", "Switch the fryer off", "Schalte die Fritteuse")):
            [told] = [s["instruction"] for s in workflow_of(name)["steps"] if s["id"] == step]
            self.assertIn(en, told["en"])
            self.assertIn(de, told["de"])

    def test_both_points_on_which_the_sources_differ_are_named(self):
        text = (FIXTURES / "berliner/knowledge/safety.md").read_text("utf-8")
        differ = " ".join(text.split("The sources differ on ")[1].split("\n\n")[0].split())
        for words in ("two points", "a lid", "off the hob", "not to move"):
            self.assertIn(words, differ)

    def test_every_text_is_there_in_both_languages(self):
        def maps(value):
            if isinstance(value, dict):
                if "en" in value:
                    yield value
                else:
                    for item in value.values():
                        yield from maps(item)
            elif isinstance(value, list):
                for item in value:
                    yield from maps(item)
        for name in PRODUCTS:
            loaded = bundle.load(FIXTURES / name)
            found = list(maps([loaded.manifest, loaded.recipes, list(loaded.workflows.values())]))
            self.assertGreater(len(found), 30)
            self.assertEqual([text for text in found if set(text) != {"en", "de"}], [])

    def test_who_waits_while_fat_heats_is_told_to_stay(self):
        workflow = workflow_of("berliner")
        [heating] = workflow["preparations"]
        steps = {s["id"]: s for s in workflow["steps"]}
        waiting = steps[heating["start_at"]["step"]]
        self.assertTrue(waiting["passive"])
        self.assertIn("stay with it", waiting["instruction"]["en"])
        self.assertIn("bleib dabei", waiting["instruction"]["de"])

    def test_the_core_does_not_know_the_products(self):
        core = "".join(p.read_text("utf-8") for p in (ROOT / "core/doughjo").rglob("*.py"))
        self.assertIsNone(re.search(r"(?i)bagel|berliner|\bfry|fritt|skimmer|piping", core))


class ProductTest(SheetCase):
    """What holds for each product, with a kitchen that has all it needs."""

    def each(self):
        for name, facts in PRODUCTS.items():
            self.selected(name)
            self.rate(name)
            yield name, *facts

    def rate(self, name, **ratings):
        workflow = workflow_of(name)
        workspace.profile_update(self.ws, {"equipment": {
            thing: {"available": True, "max_temperature_c": ratings.get(thing, 250)}
            for thing in workflow["equipment"]}}, workspace.profile_get(self.ws)["revision"])

    def test_a_plan_in_the_order_of_the_workflow(self):
        for _, steps, *_ in self.each():
            made = plan.create(self.ws, "baseline")
            self.assertEqual([s["id"] for s in made["steps"]], steps)
            self.assertEqual(made["findings"], [])

    def test_what_stands_less_heat_blocks_the_plan(self):
        for name, _, heating, hot, temperature in self.each():
            workflow = workflow_of(name)
            used = {item["id"]: item["equipment"] for item in
                    (*workflow["steps"], *workflow["preparations"]) if "equipment" in item}
            for thing in used[hot]:
                self.rate(name, **{thing: temperature - 1})
                made = plan.create(self.ws, "baseline")
                [finding] = made["findings"]
                self.assertEqual((finding["level"], finding["code"], finding["values"]["item"]),
                                 ("error", "temperature_exceeds_rating", thing))
                self.assertEqual(finding["where"],
                                 [i for i in (hot, heating) if thing in used[i]])
                self.assertCode("illegal_transition", self.approve, made)
                self.rate(name, **{thing: temperature})
                self.assertEqual(plan.create(self.ws, "baseline")["findings"], [])

    def test_the_heating_hangs_on_an_earlier_step(self):
        for _, steps, heating, hot, temperature in self.each():
            made = plan.create(self.ws, "baseline")
            [item] = [p for p in made["preparations"] if p["id"] == heating]
            first = item["start_at"]["step"]
            self.assertEqual(item["before_step"], hot)
            self.assertLess(steps.index(first), steps.index(hot))
            self.assertEqual(item["settings"]["temperature_c"], temperature)
            # Ready in time as planned, and not if the step it hangs on is shorter.
            short = {"step_overrides": {first: {"duration_minutes": {"min": 5, "max": 10}}}}
            codes = [(f["level"], f["code"])
                     for f in plan.create(self.ws, "baseline", overrides=short)["findings"]]
            self.assertIn(("error", "preparation_too_late"), codes)

    def test_the_sheet_in_both_languages(self):
        for name, steps, heating, hot, temperature in self.each():
            made = plan.create(self.ws, "baseline")
            self.approve(made)
            [item] = [p for p in made["preparations"] if p["id"] == heating]
            for language in ("en", "de"):
                page, *_ = self.sheet(made, language)
                titles = {s["id"]: s["title"][language] for s in made["steps"]}
                parts = self.parts(page)
                self.assertEqual(list(parts), [titles[ident] for ident in steps])
                box, at_heating, at_step = WARNINGS[name, language]
                self.assertIn(box, page.split("\n- ")[0])  # all that stands above the first list
                begins = parts[titles[item["start_at"]["step"]]]
                self.assertIn(item["title"][language], begins)
                self.assertIn(at_heating, begins)
                self.assertIn(at_step, parts[titles[hot]])
                self.assertIn(f"{temperature} °C", parts[titles[hot]])

    def test_what_is_not_in_the_pieces_is_listed_and_not_counted(self):
        self.selected("berliner")
        self.rate("berliner")
        made = plan.create(self.ws, "baseline")
        self.assertEqual([i["id"] for i in made["recipe"]["ingredients"]
                          if i.get("in_pieces") is False], ["jam", "frying-fat"])
        self.assertEqual(made["computed"]["total_g"], 928)
        self.assertEqual(made["findings"], [])  # 14 pieces of 66 g, and nothing left over
        # A change of the plan does not take the amount off the sheet.
        changed = plan.create(self.ws, "baseline", overrides={"step_overrides": {
            "rise": {"duration_minutes": {"min": 70, "max": 80}}}})
        for language, words in (("en", "Fat for frying"), ("de", "Fett zum Frittieren")):
            self.assertRegex(self.sheet(changed, language)[0],
                             rf"(?m)^- \[ \] {words}[^*\n]*: \*\*2000 g\*\*, extra")


class SecondExampleTest(SheetCase):
    """The bundle with two workflows in the guide, which is the first one with changes."""

    def test_it_is_valid_and_each_recipe_is_planned_with_its_workflow(self):
        guide = (ROOT / "docs/bundle-format.md").read_text("utf-8")
        root = self.tmp / "f" / "flatbread"

        def parts(marker):
            return re.findall(rf"^<!-- {marker}: (\S+) -->\n```\w*\n(.*?)^```$", guide, re.M | re.S)
        for name, body in [*parts("file"), *parts("second bundle, file")]:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            self.assertFalse(path.exists(), name)
            path.write_text(body, "utf-8")
        changed = parts("second bundle, keys of")
        self.assertEqual([name for name, _ in changed], ["bundle.json", "recipes/baseline.json"])
        for name, body in changed:
            value = {**json.loads((root / name).read_text("utf-8")), **json.loads(body)}
            if name == "bundle.json":
                del value["workflow"]
            (root / name).write_text(json.dumps(value), "utf-8")
        self.assertEqual(bundle.validate(root), [])
        loaded = bundle.load(root)
        self.assertEqual(list(loaded.workflows), ["pan", "overnight"])
        self.assertEqual(list(loaded.references), ["school"])
        self.assertEqual([(r["id"], r["workflow"], r.get("based_on")) for r in loaded.recipes],
                         [("baseline", "pan", None), ("overnight", "overnight", "school")])

        self.selected("flatbread")
        workspace.profile_update(self.ws, {"equipment": {
            thing: {"available": True, "max_temperature_c": 250}
            for thing in ("bowl", "pan", "fridge")}}, 1)
        for recipe, steps in (("baseline", ["mix", "rest", "cook"]),
                              ("overnight", ["mix", "chill", "rest", "cook"])):
            made = plan.create(self.ws, recipe)
            self.assertEqual([s["id"] for s in made["steps"]], steps)
            self.assertEqual(made["findings"], [])
