"""A plan written out for the kitchen."""

import json
import re
from unittest import mock

from doughjo import export, plan, sheet, workspace
from doughjo.errors import DoughjoError
from tests import ROOT
from tests.unit.test_run import RunCase
from tests.unit.test_workspace import BOIL

TIME_OF_DAY = re.compile(r"\d{1,2}:\d{2}|\d{4}-\d{2}-\d{2}")


class SheetCase(RunCase):
    def setUp(self):
        super().setUp()
        self.out = self.tmp / "out"
        self.made = 0

    def sheet(self, made, language="en", **options):
        """``(Markdown, record, answer)`` of the plan ``made``."""
        self.made += 1
        out = self.tmp / f"out{self.made}"
        told = export.export(self.ws, "plan", [made["id"]], out, language=language, **options)
        name = f"{made['id']}-{options.get('revision') or made['revision']}"
        self.assertEqual(told["files"], [f"{name}.json", f"{name}.md"])
        return ((out / f"{name}.md").read_text("utf-8"),
                json.loads((out / f"{name}.json").read_text("utf-8")), told)

    def parts(self, page):
        """``{heading of a step: its lines}``."""
        found = re.split(r"(?m)^### \d+\. (.*)\n", page)
        return dict(zip(found[1::2], found[2::2]))


class ContentTest(SheetCase):
    def test_the_whole_plan_in_order(self):
        made = self.approved()
        page, record, _ = self.sheet(made)
        self.assertEqual((record["kind"], record["plan"]["steps"], record["findings"]),
                         ("plan", made["steps"], made["findings"]))
        self.assertTrue(page.startswith("# Synthetic baseline\n"))
        for text in ("- Revision 1, approved\n", "- Goal: Synthetic test data",
                     "- [ ] Flour: **500 g** (100 %)\n", "- [ ] Water: **290 g** (58 %)\n",
                     "- [ ] Salz: **10 g** (2 %), optional\n", "- Together: 800 g\n",
                     "- Water, all of it: 290 g (58 %)\n", "- Pieces: 8 of 95 g each\n",
                     "- [ ] oven\n"):
            self.assertIn(text, page)
        titles = [step["title"]["en"] + " (optional)" * step["optional"]
                  for step in made["steps"]]
        self.assertEqual(list(self.parts(page)), titles)
        self.assertEqual(re.findall(r"(?m)^### (\d+)\.", page), ["1", "2", "3", "4", "5"])
        for step in made["steps"]:
            part = self.parts(page)[step["title"]["en"] + " (optional)" * step["optional"]]
            self.assertIn(step["instruction"]["en"], part)
            for sign in step["readiness"]:
                self.assertIn(f"  - {sign['en']}\n", part)
            self.assertRegex(part, r"\nBegan at _+ Ended at _+\n")

    def test_the_time_and_what_is_set(self):
        parts = self.parts(self.sheet(self.approved())[0])
        self.assertIn("- Takes: 30 to 60 min, look for the first time after 25 min\n",
                      parts["Prove"])
        self.assertIn("- **Temperature: 220 °C**\n", parts["Bake"])

    def test_a_preparation_where_it_has_to_begin(self):
        page, *_ = self.sheet(self.approved({"step_overrides": {
            "heat-water": {"start_at": {"step": "prove", "offset_minutes": 10}}}}))
        parts = self.parts(page)
        self.assertIn("- [ ] **Begin now: Heat the oven** (takes 30 min, must be ready before "
                      "step 4 (Bake))\n", parts["Prepare"] + parts["Prove"])
        self.assertIn("- [ ] **Begin 10 min after the start of this step: Heat the water** "
                      "(takes 15 min, must be ready before step 3 (Boil))\n", parts["Prove"])
        self.assertIn("  - **Temperature: 220 °C**\n", parts["Prepare"] + parts["Prove"])
        self.assertNotIn("temperature c", page)
        self.assertEqual(page.count("Heat the oven"), 1)
        self.assertEqual(page.count("Heat the water"), 1)

    def test_preparations_of_one_step_in_the_order_of_their_time(self):
        page, *_ = self.sheet(self.approved({"step_overrides": {
            "heat-water": {"start_at": {"step": "prepare", "offset_minutes": 9}},
            "heat-oven": {"start_at": {"step": "prepare", "offset_minutes": 2}}}}))
        part = self.parts(page)["Prepare"]
        self.assertLess(part.index("Heat the oven"), part.index("Heat the water"))

    def test_an_override_takes_the_place_of_the_original(self):
        made = self.approved({"step_overrides": {
            "prove": {"instruction": "Put it by the window.",
                      "duration_minutes": {"min": 200, "max": 270, "earliest": 150}},
            "bake": {"settings": {"temperature_c": 210, "shelf": "one from the top",
                                  "fan": False}},
            "heat-oven": {"settings": {"temperature_c": 210}}}})
        page, *_ = self.sheet(made)
        parts = self.parts(page)
        self.assertIn("Put it by the window.", parts["Prove"])
        self.assertNotIn("Leave", parts["Prove"].partition("Put it")[0])
        self.assertIn("- Takes: 3 h 20 min to 4 h 30 min, look for the first time after "
                      "2 h 30 min\n", parts["Prove"])
        self.assertIn("**Temperature: 210 °C**", parts["Bake"])
        self.assertIn("shelf: one from the top", parts["Bake"])
        self.assertIn("fan: no", parts["Bake"])
        self.assertNotIn("220 °C", page)

    def test_numbers(self):
        made = self.approved({"step_overrides": {
            "cool": {"duration_minutes": {"min": 1.5, "max": 1.5, "earliest": 0.5}},
            "prove": {"duration_minutes": {"min": 40, "max": 200}}}})
        for language, first, second in (
                ("en", "Takes: 1.5 min, look for the first time after 0.5 min\n",
                 "Takes: 40 min to 3 h 20 min\n"),
                ("de", "Dauer: 1,5 min, zum ersten Mal nachsehen nach 0,5 min\n",
                 "Dauer: 40 min bis 3 h 20 min\n")):
            page, *_ = self.sheet(made, language)
            self.assertIn(first, page)
            self.assertIn(second, page)

    def test_a_step_without_a_duration(self):
        page, *_ = self.sheet(self.approved())
        self.assertIn("- Takes: not known; go by the signs\n", self.parts(page)["Cool (optional)"])
        self.assertIn("All steps together: at least 59 min,", page)

    def test_nothing_that_only_a_program_knows(self):
        made = self.approved({"step_overrides": {"bake": {"settings": {
            "heat_mode": "top_and_bottom"}}}})
        for language in ("en", "de"):
            page, *_ = self.sheet(made, language)
            self.assertNotRegex(page, TIME_OF_DAY)
            self.assertNotRegex(page, r"[{}]|[a-z]_[a-z]|plan-|sha|[0-9a-f]{12}")
            for ident in (*(i["id"] for i in made["preparations"]), "boil-and-bake"):
                self.assertNotIn(ident, page)
            self.assertIn("heat mode: top and bottom", page)

    def test_in_german(self):
        page, *_ = self.sheet(self.approved(), "de-AT")
        for text in ("- Revision 1, freigegeben\n", "## Zutaten\n", "- [ ] Mehl: **500 g**",
                     "- Dauer: 30 bis 60 min, zum ersten Mal nachsehen nach 25 min\n",
                     "- Fertig, wenn:\n", "**Temperatur: 220 °C**", "Jetzt beginnen: ",
                     "Begonnen um ____________ Fertig um ____________\n"):
            self.assertIn(text, page)

    def test_the_words_are_the_same_in_every_language(self):
        def fields(text):
            return sorted(re.findall(r"\{(\w+)\}", text))
        for table in (sheet._WORDS, sheet._WARNINGS):
            for words in table.values():
                self.assertEqual({key: fields(text) for key, text in words.items()},
                                 {key: fields(text) for key, text in table["en"].items()})


class OnlyThisPlanTest(SheetCase):
    """What a recipe says in words may name a value that the plan has changed."""

    WORDS = ("The tests stay green.", "Synthetic test data", "Boiling time")

    def words_on(self, made):
        page, *_ = self.sheet(made)
        return [word for word in self.WORDS if word in page]

    def test_without_and_with_overrides(self):
        self.assertEqual(self.words_on(self.approved()), list(self.WORDS[1:]))
        self.assertEqual(self.words_on(self.approved({"step_overrides": {
            "bake": {"settings": {"temperature_c": 200}},
            "heat-oven": {"settings": {"temperature_c": 200}}}})), [])

    def test_a_recipe_of_a_person_with_steps_changed(self):
        """Its goal is often still that of the recipe it was made from."""
        def own(**changes):
            stored = workspace.recipe_get(self.ws, "baseline")
            return {**stored, "derived_from": {"id": "baseline", "revision": 1},
                    "parent_revision": None, **changes}
        workspace.recipe_create(self.ws, own(id="my-one"))
        self.assertEqual(self.words_on(self.approved(recipe="my-one")), list(self.WORDS[1:]))
        workspace.recipe_create(self.ws, own(id="my-two", step_overrides={
            "prove": {"duration_minutes": {"min": 40, "max": 70}}}))
        self.assertEqual(self.words_on(self.approved(recipe="my-two")), [])


class PercentTest(SheetCase):
    def test_no_more_digits_than_a_reader_needs(self):
        for value, shown in ((61.976, "62"), (58.25, "58.3"), (0.6587, "0.66"), (0.5, "0.5"),
                             (0.996, "1"), (100, "100"), (0, "0"), (0.0042, "0.0042")):
            self.assertEqual(plan.percent(value), shown, value)
        masses = {"water": 303.12, "salt": 3.2935}
        recipe = self.personal(parent_revision=None)
        for item in recipe["ingredients"]:
            item["mass_g"] = masses.get(item["id"], item["mass_g"])
        recipe["pieces"] = None
        workspace.recipe_create(self.ws, recipe)
        page, record, _ = self.sheet(self.approved(recipe="my-baseline"), "de")
        self.assertIn("**303,12 g** (60,6 %)\n", page)
        self.assertIn("**3,2935 g** (0,66 %)", page)
        self.assertIn(": 303,12 g (60,6 %)\n", page)
        exact = {"water": 60.624, "salt": 0.6587}
        shares = record["plan"]["computed"]["bakers_percentages"]
        self.assertEqual({key: shares[key] for key in exact}, exact)
        export.export(self.ws, "recipe", ["my-baseline"], self.tmp / "r", language="de")
        page = (self.tmp / "r/recipe-my-baseline-1.md").read_text("utf-8")
        self.assertIn(" g (60\\.6 %)\n", page)
        self.assertIn(" g (0\\.66 %)", page)
        record = json.loads((self.tmp / "r/recipe-my-baseline-1.json").read_text("utf-8"))
        self.assertEqual(record["bakers_percentages"], shares)


class EmergencyTest(SheetCase):
    def test_a_box_before_everything_else(self):
        for language, title, text in (
                ("en", "If something goes wrong", "Synthetic: switch the oven off."),
                ("de", "Wenn etwas schiefgeht", "Synthetisch: Schalte den Ofen aus.")):
            page, record, _ = self.sheet(self.approved(), language)
            self.assertIn(f"# Synthetic baseline\n\n> **{title}**\n>\n> - {text}\n> - ", page)
            self.assertLess(page.index(text), page.index("Revision 1"))
            self.assertEqual(len(record["plan"]["emergency"]), 2)

    def test_a_bundle_without_one(self):
        self.edit(BOIL, "workflows/main.json", lambda w: w.pop("emergency"))
        self.new_version(BOIL, "0.2.0")
        workspace.select_bundle(self.ws, BOIL, "0.2.0")
        made = self.approved()
        for language, text in (
                ("en", "If you cannot go on, switch off every source of heat."),
                ("de", "Wenn du nicht weitermachen kannst, schalte jede Hitzequelle aus.")):
            self.assertIn(f">\n> - {text}\n\n", self.sheet(made, language)[0])
        # A plan from before has no such key.
        stored = plan.get(self.ws, made["id"])
        del stored["plan"]["emergency"]
        with mock.patch.object(plan, "get", return_value=stored):
            self.assertIn("switch off every source of heat", self.sheet(made)[0])

    def test_its_text_stays_in_the_box(self):
        self.edit(BOIL, "workflows/main.json", lambda w: w.update(
            emergency=[{"en": "one\n\n# two <b>"}]))
        self.new_version(BOIL, "0.2.0")
        workspace.select_bundle(self.ws, BOIL, "0.2.0")
        self.assertIn("\n> - one \\# two &lt;b&gt;\n\n", self.sheet(self.approved())[0])

    def test_the_status_has_it_in_full(self):
        self.begin()
        full = self.data("run", "status", "--full", "--language", "de")
        self.assertEqual(full["emergency"][0], "Synthetisch: Schalte den Ofen aus.")
        self.assertNotIn("emergency", self.data("run", "status"))


class TitleTest(SheetCase):
    def test_what_is_needed_somewhere_is_not_only_helpful(self):
        made = self.approved()
        stored = plan.get(self.ws, made["id"])
        stored["plan"]["steps"][0]["optional_equipment"] = ["oven", "timer"]
        with mock.patch.object(plan, "get", return_value=stored), mock.patch.object(
                plan, "validate", return_value={"findings": []}):
            page, *_ = self.sheet(made)
        self.assertIn("- [ ] oven\n", page)
        self.assertIn("- Helpful, but not needed: timer\n", page)

    def test_a_thing_has_the_name_that_the_bundle_gives_it(self):
        made = self.approved()
        stored = plan.get(self.ws, made["id"])
        stored["plan"]["equipment"] = {"oven": {"title": {"en": "Big oven", "de": "Großer Ofen"}}}
        with mock.patch.object(plan, "get", return_value=stored):
            self.assertIn("- [ ] Großer Ofen\n", self.sheet(made, "de")[0])


class WarningTest(SheetCase):
    def test_every_finding_of_a_plan_has_words(self):
        source = (ROOT / "core/doughjo/plan.py").read_text("utf-8")
        codes = set(re.findall(r'_finding\(\s*"(?:error|warning)",\s*"(\w+)"', source))
        self.assertGreater(len(codes), 10)
        self.assertEqual(codes, set(sheet._WARNINGS["en"]) - {"equipment_unknown_heated"})

    def test_what_is_not_known_or_not_there(self):
        current = workspace.profile_get(self.ws)["revision"]
        workspace.profile_update(self.ws, {"equipment": {
            "oven": {"available": True, "max_temperature_c": workspace.unknown("not_asked")},
            "tray": {"available": workspace.unknown("not_asked"),
                     "max_temperature_c": workspace.unknown("not_asked")},
            "pot": {"available": False}}}, current)
        made = plan.create(self.ws, "baseline")
        page, record, _ = self.sheet(made)
        self.assertIn("NOT APPROVED", page)
        self.assertIsNone(record["approval"])
        self.assertIn("You said that you do not have this, and it is needed: pot.", page)
        self.assertIn("oven: look at the manual or the label whether it can stand 220 °C.", page)
        self.assertIn("can stand 220 °C: tray.", page)
        german, *_ = self.sheet(made, "de")
        self.assertIn("NICHT FREIGEGEBEN", german)
        self.assertNotIn("'", german.partition("## Zutaten")[0])

    def test_they_are_those_of_today(self):
        made = self.approved()
        current = workspace.profile_get(self.ws)["revision"]
        workspace.profile_update(self.ws, {"equipment": {
            "oven": {"available": True, "max_temperature_c": 200}}}, current)
        page, *_ = self.sheet(made)
        self.assertIn("oven can stand 200 °C, and the plan uses it at up to 220 °C.", page)

    def test_about_steps_and_settings(self):
        page, *_ = self.sheet(plan.create(self.ws, "baseline", overrides={"step_overrides": {
            "heat-water": {"duration_minutes": 5},
            "heat-oven": {"duration_minutes": 500},
            "bake": {"settings": {"temperature_c": 200, "top_shelf": True}}}}))
        for text in ("“Heat the water” was shortened to 5 min for this plan; 15 min are usual.",
                     "“Heat the oven” takes 500 min, but step 4 (Bake) can begin ",
                     "“Heat the oven” is set to 220 °C, but step 4 (Bake) needs 200 °C.",
                     "“Bake” has a setting that was added for this plan and that nothing checked: "
                     "top shelf."):
            self.assertIn(text, page)


class RulesTest(SheetCase):
    def test_what_is_personal_is_left_out(self):
        made = self.approved({"note": "private note"})
        page, record, told = self.sheet(made)
        self.assertEqual(told["left_out"], [{"what": "profile", "count": 1},
                                            {"what": "free notes", "count": 2}])
        self.assertIn("\nNot on this sheet: the profile, free notes\n", page)
        body = json.dumps(record)
        self.assertNotIn("private", body + page)
        self.assertNotIn("yes, bake it", body)
        self.assertNotIn("profile", record["plan"])
        page, record, told = self.sheet(made, include_personal=True)
        self.assertEqual(told["left_out"], [])
        self.assertIn("- Note: private note\n", page)
        self.assertEqual((record["plan"], record["approval"]["statement"]),
                         (json.loads(json.dumps(made)), "yes, bake it"))

    def test_a_revision(self):
        first = self.approved()
        plan.create(self.ws, "baseline", plan_id=first["id"], overrides={
            "step_overrides": {"bake": {"instruction": "The second way."}}})
        self.assertNotIn("The second way.", self.sheet(first, revision=1)[0])
        self.assertIn("The second way.", self.sheet({**first, "revision": 2})[0])
        with self.assertRaises(DoughjoError):
            export.export(self.ws, "recipe", ["baseline"], self.out, revision=1)
        self.assertFalse(self.out.exists())

    def test_text_cannot_become_structure(self):
        page, *_ = self.sheet(self.approved({"step_overrides": {
            "bake": {"instruction": "# a\n\n- <b>x</b> [l](http://e.org) `c`",
                     "settings": {"shelf": "*top*\n# b"}}}}))
        self.assertIn("\\# a - &lt;b&gt;x&lt;/b&gt; \\[l\\]", page)
        self.assertIn("shelf: \\*top\\* \\# b", page)
        self.assertNotIn("<", page)
        self.assertNotIn("://", page)

    def test_a_code_without_words_still_says_something(self):
        made = self.approved()
        with mock.patch.object(plan, "validate", return_value={"findings": [
                {"level": "warning", "code": "new", "message": "a new one", "where": [],
                 "values": {}}]}):
            self.assertIn("- a new one\n", self.sheet(made)[0])

    def test_the_command(self):
        made = self.approved()
        told = self.data("export", "plan", made["id"], "--revision", "1", "--to", str(self.out),
                         "--language", "de")
        self.assertEqual(len(told["files"]), 2)
        self.assertIn("## Schritte", (self.out / f"{made['id']}-1.md").read_text("utf-8"))
        status, answer = self.run_cli("export", "plan", made["id"], "--to", str(self.out))
        self.assertEqual((status != 0, answer["error"]["code"]), (True, "conflict"))
        status, answer = self.run_cli("export", "plan", "nothing", "--to", str(self.tmp / "o"))
        self.assertEqual(answer["error"]["code"], "not_found")
