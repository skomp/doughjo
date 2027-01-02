"""The words a bundle has for its settings and for what the formula of a recipe assumes."""

import copy
import json
import shutil

from doughjo import bundle, export, jsonio, plan, run, status, workspace
from doughjo.errors import DoughjoError
from tests.unit.test_bundle import FIXTURES, Base
from tests.unit.test_run import RunCase
from tests.unit.test_workspace import BOIL

MODE = {"title": {"en": "Heat", "de": "Heizart"},
        "values": {"top-bottom": {"en": "top and bottom heat", "de": "Ober- und Unterhitze"}}}
WORKFLOW, RECIPE = "workflows/main.json", "recipes/baseline.json"


class SettingsMapTest(Base):
    def setUp(self):
        super().setUp()
        self.copy()

    def fresh(self):
        shutil.rmtree(self.root)
        self.copy()

    def settings(self, change):
        self.edit(WORKFLOW, lambda w: change(w["settings"]))

    def test_the_fixture_has_one_and_needs_none(self):
        self.assertEqual(set(self.read(WORKFLOW)["settings"]), {"mode", "temperature_c"})
        self.assertFindings()
        self.edit(WORKFLOW, lambda w: w.pop("settings"))
        self.edit(RECIPE, lambda r: r.pop("formula_titles"))
        self.assertFindings()

    def test_every_setting_used_must_be_in_it(self):
        self.settings(lambda s: s.pop("mode"))
        self.assertFindings((f"{WORKFLOW}#/steps/3/settings/mode", "no title for 'mode'"))
        self.settings(lambda s: (s.pop("temperature_c"), s.update(mode=MODE)))
        self.assertFindings(*((f"{WORKFLOW}#/{at}/settings/temperature_c", "'temperature_c'")
                              for at in ("preparations/0", "preparations/1", "steps/2",
                                         "steps/3")))

    def test_every_text_value_must_have_a_title(self):
        at = f"{WORKFLOW}#/steps/3/settings/mode"
        self.settings(lambda s: s["mode"].update(values={}))
        self.assertFindings((at, "no title for the value 'top-bottom'"))
        self.settings(lambda s: s["mode"].pop("values"))
        self.assertFindings((at, "no title for the value 'top-bottom'"))
        self.edit(WORKFLOW, lambda w: w["steps"][3]["settings"].update(mode=True))
        self.assertFindings()  # only a text needs one
        self.edit(WORKFLOW, lambda w: w["steps"][3]["settings"].update(mode="Any Text, really"))
        self.settings(lambda s: s["mode"].update(values={"Any Text, really": {"en": "x"}}))
        self.assertFindings()

    def test_what_nothing_uses_is_fine(self):
        """An override may use it."""
        self.settings(lambda s: s.update(shelf={"title": {"en": "Shelf"}}))
        self.settings(lambda s: s["mode"]["values"].update(fan={"en": "Fan"}))
        self.assertFindings()

    def test_its_form(self):
        at = f"{WORKFLOW}#/settings/mode"
        for change, path, words in (
                ({"title": "Heat"}, "/title", "language map"),
                ({"unit": ""}, "/unit", "non-empty text"),
                ({"value": {}}, "/value", "did you mean 'values'"),
                ({"values": ["top-bottom"]}, "/values", "must be an object"),
                ({"values": {"top-bottom": "Heat"}}, "/values/top-bottom", "language map"),
                ({"values": {"top-bottom": {"en": "x"}, " ": {"en": "x"}}}, "/values/ ",
                 "non-empty text")):
            with self.subTest(change=change):
                self.fresh()
                self.settings(lambda s: s["mode"].update(change))
                self.assertFindings((at + path, words))
        self.fresh()
        self.settings(lambda s: s["temperature_c"].update(unit="F"))
        self.assertFindings((f"{WORKFLOW}#/settings/temperature_c/unit", "C"))
        self.edit(WORKFLOW, lambda w: w.update(settings=[]))
        self.assertFindings((f"{WORKFLOW}#/settings", "must be an object"))


class EmergencyTest(Base):
    def test_its_form(self):
        self.copy()
        at = f"{WORKFLOW}#/emergency"
        for value, path, words in (([], "", "must not be empty"), ("x", "", "must be a list"),
                                   (["x"], "/0", "language map"), ([{"de": "x"}], "/0", "'en'")):
            self.edit(WORKFLOW, lambda w: w.update(emergency=value))
            self.assertFindings((at + path, words))
        self.edit(WORKFLOW, lambda w: w.pop("emergency"))
        self.assertFindings()


class FormulaTitlesTest(Base):
    def setUp(self):
        super().setUp()
        self.copy()
        self.loose = {"type": "object"}
        self.write("schemas/recipe.json", self.loose)

    def recipe(self, titles, **formula):
        def change(recipe):
            recipe["formula"], recipe["formula_titles"] = formula, titles
        self.edit(RECIPE, change)

    def test_what_can_be_shown(self):
        title = {"title": {"en": "Room"}, "unit": "C"}
        for value in (22, 0, "warm", False, {"min": 20, "max": 25}):
            self.recipe({"room": title}, room=value, other=[1])
            self.assertFindings()
        for value in ([22], {"min": 20}, {"min": 1, "max": 2, "usual": 1}, None,
                      {"min": "a", "max": "b"}):
            self.recipe({"room": title}, room=value)
            self.assertFindings((f"{RECIPE}#/formula_titles/room", "min and max"))

    def test_only_what_is_there(self):
        self.recipe({"rom": {"title": {"en": "Room"}}}, room=22)
        self.assertFindings((f"{RECIPE}#/formula_titles/rom", "no 'rom' in formula"))

    def test_its_form(self):
        for entry, path, words in (("Room", "", "must be an object"),
                                   ({"unit": "C"}, "/title", "missing"),
                                   ({"title": {"de": "Raum"}}, "/title", "needs 'en'"),
                                   ({"title": {"en": "Room"}, "unit": 5}, "/unit", "text")):
            self.recipe({"room": entry}, room=22)
            self.assertFindings((f"{RECIPE}#/formula_titles/room{path}", words))


class ShownTest(RunCase):
    def shown(self, view, ident):
        return next(i for i in (*view["steps"], *view["preparations"]) if i["id"] == ident)

    def view(self, made, language):
        return plan.view(self.ws, made["id"], made["revision"], language)

    def test_the_plan_view(self):
        made = self.approved({"step_overrides": {"bake": {"settings": {"lid": "half-open"}},
                                                 "prove": {"settings": {"mode": "fan_1"}}}})
        step = self.shown(self.view(made, "de"), "bake")
        self.assertEqual(step["settings"],
                         {"temperature_c": 220, "mode": "top-bottom", "lid": "half-open"})
        self.assertEqual(step["settings_in_words"], {
            "temperature_c": {"title": "Temperatur", "value": 220, "unit": "C"},
            "mode": {"title": "Heizart", "value": "Ober- und Unterhitze"}})
        # What an override says that the bundle has no words for stays as it is.
        self.assertEqual(self.shown(self.view(made, "en"), "prove")["settings_in_words"],
                         {"mode": {"title": "Heat", "value": "fan_1"}})
        self.assertNotIn("settings_in_words", self.shown(self.view(made, "en"), "cool"))
        self.assertEqual(self.view(made, "de")["assumptions"], [
            {"key": "boil_seconds", "title": "Kochzeit je Stück", "value": 40, "unit": "s"}])

    def test_a_temperature_is_in_degrees_even_if_the_bundle_does_not_say_so(self):
        declared = {"settings": {"temperature_c": {"title": {"en": "Heat"}},
                                 "layers": {"title": {"en": "Layers"}}}}
        self.assertEqual(plan.settings_in_words(declared, {"temperature_c": 5, "layers": 2}, "de"),
                         {"temperature_c": {"title": "Heat", "value": 5, "unit": "C"},
                          "layers": {"title": "Layers", "value": 2}})

    def test_the_status(self):
        self.begin("10:00")
        self.done("prepare")
        self.done("prove")
        self.done("boil")
        told = self.tell("deviation_proposed", data={"reason": "too dark", "changes": [
            {"step_id": "bake", "field": "settings.mode", "to": "top-bottom"},
            {"step_id": "bake", "field": "settings.temperature_c", "to": 200},
            {"step_id": "bake", "field": "settings.lid", "to": "on"},
            {"step_id": "bake", "field": "instruction", "to": "Look."}]})
        shown = status.status(self.ws, self.id, language="de")
        self.assertEqual(shown["current_step"]["settings"],
                         {"temperature_c": 220, "mode": "top-bottom"})
        self.assertEqual(shown["current_step"]["settings_in_words"]["mode"],
                         {"title": "Heizart", "value": "Ober- und Unterhitze"})
        self.assertEqual(shown["plan"]["assumptions"][0]["title"], "Kochzeit je Stück")
        changes = {c["field"]: c for c in shown["open_deviations"][0]["changes"]}
        self.assertEqual(changes["settings.mode"], {
            "step_id": "bake", "field": "settings.mode", "from": "top-bottom",
            "to": "top-bottom", "in_words": {"title": "Heizart", "from": "Ober- und Unterhitze",
                                             "to": "Ober- und Unterhitze"}})
        self.assertEqual(changes["settings.temperature_c"]["in_words"],
                         {"title": "Temperatur", "from": 220, "to": 200, "unit": "C"})
        self.assertNotIn("in_words", changes["settings.lid"])
        self.assertNotIn("in_words", changes["instruction"])
        self.tell("deviation_approved", data={"proposal_id": told["recorded"][0]["id"],
                                              "statement": "yes"})
        step = status.status(self.ws, self.id, language="de")["current_step"]
        self.assertEqual(step["settings_in_words"]["temperature_c"]["value"], 200)

    def sheet(self, made, language):
        self.count = getattr(self, "count", 0) + 1
        out = self.tmp / f"sheet{self.count}"
        export.export(self.ws, "plan", [made["id"]], out, language=language)
        return next(out.glob("*.md")).read_text("utf-8")

    def test_the_sheet(self):
        made = self.approved({"step_overrides": {
            "bake": {"settings": {"lid": "half_open"}}, "prove": {"settings": {"mode": "fan"}}}})
        page = self.sheet(made, "de")
        for text in ("- **Temperatur: 220 °C**\n",
                     "- Einstellungen: lid: half open, Heizart: Ober- und Unterhitze\n",
                     "- Einstellungen: Heizart: fan\n",
                     "nichts geprüft hat: Heizart."):
            self.assertIn(text, page)
        self.assertIn("- Settings: lid: half open, Heat: top and bottom heat\n",
                      self.sheet(made, "en"))

        self.assertIn("\n- Kochzeit je Stück: 40 s\n", self.sheet(self.approved(), "de"))

    def test_a_range_and_other_values_on_the_sheet(self):
        def change(recipe):
            recipe["formula"].update(room={"min": 20, "max": 25.5}, warm=True, kind="*new_kind*")
            recipe["formula_titles"] = {
                "room": {"title": {"en": "Room", "de": "Küche"}, "unit": "C"},
                "warm": {"title": {"en": "Warm"}}, "kind": {"title": {"en": "Kind"}}}
        self.edit(BOIL, "schemas/recipe.json", lambda s: s.pop("additionalProperties"))
        self.new_version(BOIL, "0.2.0", lambda r: (change(r), r.update(
            revision=2, parent_revision=1)))
        workspace.select_bundle(self.ws, BOIL, "0.2.0")
        page = self.sheet(self.approved(), "de")
        self.assertIn("\n- Kind: \\*new\\_kind\\*\n- Küche: 20 bis 25,5 °C\n- Warm: ja\n", page)

    def test_a_plan_and_a_bundle_without_them(self):
        """Such as every plan that was stored before there were any."""
        made = self.approved()
        with_words = self.view(made, "de")
        old = copy.deepcopy(made)
        del old["settings"], old["recipe"]["formula_titles"]
        shown = plan._view(old, "de")
        self.assertNotIn("assumptions", shown)
        self.assertNotIn("settings_in_words", json.dumps(shown))
        for step in with_words["steps"] + with_words["preparations"]:
            step.pop("settings_in_words", None)
        del with_words["assumptions"]
        self.assertEqual(shown, {key: with_words[key] for key in shown})

    def test_a_stored_plan_from_before_is_still_what_was_approved(self):
        """It has none of the three keys, not even empty ones."""
        made = plan.create(self.ws, "baseline")
        del made["settings"], made["emergency"], made["recipe"]["formula_titles"]
        path = self.ws.root / "plans" / made["id"] / "1.json"
        path.write_bytes(jsonio.dumps(made).encode())
        plan.approve(self.ws, made["id"], 1, "yes")
        self.assertIsNotNone(plan.load_approved(self.ws, made["id"], 1))
        self.id = run.start(self.ws, made["id"], 1, occurred_at="now")["run_id"]
        shown = self.see(language="de", full=True)
        self.assertNotIn("assumptions", shown["plan"])
        self.assertEqual(shown["emergency"], [])
        export.export(self.ws, "plan", [made["id"]], self.tmp / "o", language="de")
        page = next((self.tmp / "o").glob("*.md")).read_text("utf-8")
        self.assertIn("- Einstellungen: mode: top bottom", page)
        self.assertIn("**Temperatur: 220 °C**", page)

    def test_titles_added_to_a_known_recipe_need_a_new_revision(self):
        """As the authoring guide says: a workspace has what the recipe said before."""
        titles = {"boil_seconds": {"title": {"en": "Other words"}}}
        self.new_version(BOIL, "0.2.0", lambda r: r.update(formula_titles=titles))
        with self.assertRaises(DoughjoError) as caught:
            workspace.select_bundle(self.ws, BOIL, "0.2.0")
        self.assertEqual(caught.exception.code, "conflict")
        self.new_version(BOIL, "0.3.0", lambda r: r.update(revision=2, parent_revision=1))
        workspace.select_bundle(self.ws, BOIL, "0.3.0")
        shown = self.view(plan.create(self.ws, "baseline"), "en")
        self.assertEqual(shown["assumptions"][0]["title"], "Other words")

    def test_a_run_exports_them(self):
        self.begin()
        self.tell("abandoned")
        told = export.export(self.ws, "run", [self.id], self.tmp / "o")
        record = json.loads((self.tmp / "o" / f"run-{self.id}.json").read_text("utf-8"))
        self.assertIn("boil_seconds", record["recipe"]["formula_titles"])
        self.assertEqual(told["left_out"], [
            {"what": "profile", "count": 1},
            {"what": "free notes", "count": 1}])  # the words of the approval


class PersonalRecipeTest(Base):
    def test_it_may_have_them_too(self):
        loaded = bundle.load(FIXTURES / BOIL)
        recipe = copy.deepcopy(loaded.recipes[0])
        recipe["bundle"]["digest"] = loaded.digest
        recipe["formula_titles"]["nothing"] = {"title": {"en": "x"}}
        found = bundle.check_recipe(recipe, loaded.only_workflow, loaded.recipe_schema,
                                    digest_required=True)
        self.assertEqual([f["path"] for f in found], ["recipe#/formula_titles/nothing"])
