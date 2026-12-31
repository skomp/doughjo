import json
import re
import unittest
from unittest import mock

from doughjo import export, history, review, run, workspace
from tests.unit.test_run import JPEG, STEPS, RunCase
from tests.unit.test_workspace import BOIL, NO_BAKE, files, unknown

GIVEN = {"target": "crisp", "evaluation": {"chew": 3}, "cooling_minutes": 40}
WORDS = "Grüße <b>x</b> [a](http://b.c) # `q` | www.d.de"


class ReviewCase(RunCase):
    # When each step ends in a run that keeps to the plan.
    PREPARED = (("started", "heat-oven", "10:15"), ("started", "heat-water", "10:30"),
                ("done", "heat-oven", "10:45"), ("done", "heat-water", "10:45"))
    ENDS = {"prepare": "10:12", "prove": "10:52", "boil": "10:54", "bake": "11:14",
            "cool": "11:44"}

    def bake(self, overrides=None, recipe="baseline", clock="10:00", ends=(), before=None,
             prepared=PREPARED):
        """A whole run, finished. ``ends`` changes when steps end; ``None`` is not known."""
        made = self.approved(overrides, recipe)
        self.at(clock)
        self.id = run.start(self.ws, made["id"], 1, occurred_at="now")["run_id"]
        if before:
            before()
        for step_id, end in {**self.ENDS, **dict(ends)}.items():
            if end is None:
                self.done_sometime(step_id)
            else:
                self.done(step_id, end)
            if step_id == "prepare":
                for kind, ident, at in prepared:
                    self.tell(f"preparation_{kind}", clock=at, occurred_at=at and "now",
                              data={"preparation_id": ident})
        self.tell("finished")
        return self.id

    def save(self, **changes):
        return review.save(self.ws, self.id, {**GIVEN, **changes})


class SaveTest(ReviewCase):
    def test_a_review_holds_what_was_said_and_the_comparison(self):
        self.bake(ends={"prove": "11:20", "boil": None, "bake": "11:50", "cool": "12:20"})
        saved = self.save()
        self.assertEqual((saved["number"], saved["created"], saved["run_id"]), (1, True, self.id))
        self.assertEqual(saved["said"], {
            **GIVEN, "observations": [], "hypotheses": [], "next_experiment": None,
            "masses": None})
        steps = {s["step_id"]: s for s in saved["comparison"]["steps"]}
        self.assertEqual({k: (s["actual"]["minutes"], s["duration"]) for k, s in steps.items()}, {
            "prepare": (12.0, "within"), "prove": (68.0, "longer"), "boil": (None, "unknown"),
            "bake": (None, "unknown"), "cool": (30.0, "unknown")})
        self.assertEqual(steps["prove"]["planned_minutes"], {"earliest": 25, "min": 30, "max": 60})
        self.assertEqual(saved["comparison"]["total"]["minutes"], 140.0)
        self.assertEqual([(p["preparation_id"], p["status"], p["planned_minutes"],
                           p["actual"]["minutes"]) for p in saved["comparison"]["preparations"]],
                         [("heat-water", "done", 15, 15.0), ("heat-oven", "done", 30, 30.0)])
        self.assertEqual(review.show(self.ws, self.id)["said"], saved["said"])

    def test_skipped_steps_and_deviations_are_compared(self):
        self.begin()
        change = {"step_id": "bake", "field": "settings.temperature_c", "to": 210}
        proposed = self.tell("deviation_proposed", data={"reason": "x", "changes": [change]})
        ident = proposed["recorded"][0]["id"]
        self.tell("deviation_approved", data={"proposal_id": ident, "statement": "ja"})
        self.tell("deviation_proposed", data={"reason": "open", "changes": [change]})
        told = self.tell("deviation_reported", data={"statement": "secret words"})
        self.tell("step_skipped", "prepare", data={"reason": "x"})
        self.tell("abandoned")
        compared = self.save()["comparison"]
        self.assertEqual(compared["deviations"], [
            {"event_id": ident, "status": "approved", "changes": [change]},
            {"event_id": told["recorded"][0]["id"], "status": "reported", "changes": []}])
        self.assertEqual((compared["skipped"], compared["not_done"]),
                         (["prepare"], list(STEPS[1:])))
        self.assertIsNone(compared["total"]["minutes"])
        self.assertEqual([p["status"] for p in compared["preparations"]], ["open", "open"])

    def test_the_same_review_twice_is_one(self):
        self.bake()
        first = self.save()
        before = files(self.ws.root)
        self.at("15:00")
        self.assertEqual(self.save(), {**first, "created": False})
        self.assertEqual(files(self.ws.root), before)
        self.assertEqual(self.save(target="soft")["number"], 2)
        self.assertEqual(review.show(self.ws, self.id)["said"]["target"], "soft")
        shown = review.show(self.ws, self.id, 1)
        self.assertEqual((shown["said"]["target"], shown["numbers"]), ("crisp", [1, 2]))
        self.assertCode("not_found", review.show, self.ws, self.id, 3)

    def test_only_a_run_that_is_over_is_reviewed(self):
        self.begin()
        self.assertCode("illegal_transition", self.save)
        self.tell("paused")
        self.assertCode("illegal_transition", self.save)
        self.tell("abandoned")
        self.assertCode("not_found", review.show, self.ws, self.id)
        self.assertEqual(self.save()["number"], 1)

    def test_what_is_given_is_checked(self):
        self.bake()
        idea = {"statement": "too cold", "confidence": "low", "support": ["22 °C"],
                "alternatives": ["old flour"]}
        plan_ = {"change": "longer", "hypothesis": "x", "predicted_effect": "y", "judged_by": "z"}
        before = files(self.ws.root)
        for changes in ({"evaluation": {"chew": 6}}, {"evaluation": {}}, {"evaluation": 5},
                        {"target": ""}, {"target": None}, {"cooling_minutes": None},
                        {"cooling_minutes": -1}, {"cooling_minutes": "long"}, {"extra": 1},
                        {"observations": "x"}, {"observations": [""]},
                        {"hypotheses": [idea] * 4}, {"hypotheses": [{**idea, "confidence": "?"}]},
                        {"hypotheses": [{k: idea[k] for k in ("statement", "confidence")}]},
                        {"next_experiment": {"change": "x"}},
                        {"next_experiment": {**plan_, "change": ["a", "b"]}},
                        {"masses": {"grams": 1}}):
            with self.subTest(changes=changes):
                self.assertCode("invalid", self.save, **changes)
        self.assertCode("invalid", review.save, self.ws, self.id, {"target": "x"})
        self.assertEqual(files(self.ws.root), before)
        kept = self.save(hypotheses=[idea] * 3, next_experiment=plan_, observations=["kräftig"],
                         cooling_minutes=unknown("not_measured"), target=unknown("not_asked"))
        self.assertEqual(kept["said"]["cooling_minutes"], unknown("not_measured"))

    def test_bake_loss_needs_both_masses_of_one_cohort(self):
        self.bake()
        whole = {"input_g": 760, "cooled_g": 646, "input_cohort": "all 8", "cooled_cohort": "all 8"}
        self.assertEqual(self.save(masses=whole)["bake_loss"], {"percent": 15.0, "reason": None})
        for masses, word in ((None, "input_g"),
                             ({k: v for k, v in whole.items() if k != "input_g"}, "input_g"),
                             ({**whole, "cooled_g": unknown("not_measured")}, "cooled_g"),
                             ({**whole, "cooled_cohort": "six"}, "cohorts"),
                             ({**whole, "cooled_g": 800}, "greater")):
            with self.subTest(masses=masses):
                loss = self.save(masses=masses)["bake_loss"]
                self.assertIsNone(loss["percent"])
                self.assertIn(word, loss["reason"])


class FormTest(ReviewCase):
    def evaluated(self, schema):
        self.edit(BOIL, "schemas/evaluation.json", lambda kept: (kept.clear(), kept.update(schema)))
        self.new_version(BOIL, "0.2.0")
        workspace.select_bundle(self.ws, BOIL, "0.2.0")

    def test_the_fields_can_be_asked_one_at_a_time(self):
        self.evaluated({
            "title": "Judge it", "type": "object", "required": ["match", "cooled"],
            "properties": {
                "match": {"$ref": "#/$defs/fit"},
                "cooled": {"title": "Once cooled", "description": "After an hour",
                           "type": "object", "required": ["colour"], "properties": {
                               "colour": {"enum": ["pale", "dark", None], "title": "Colour"},
                               "liked_most": {"type": "array", "items": {"enum": ["a", "b"]}}}},
                "again": {"type": ["boolean", "null"]}, "notes": {"type": "string"}},
            "$defs": {"fit": {"description": "1 is far, 5 is near", "type": ["integer", "null"],
                              "minimum": 1, "maximum": 5}}})
        self.bake()
        form = review.form(self.ws, self.id)
        self.assertEqual(form["fields"], [
            {"path": ["match"], "title": "Match", "description": "1 is far, 5 is near",
             "types": ["integer"], "minimum": 1, "maximum": 5, "required": True,
             "null_if_unknown": True},
            {"path": ["cooled", "colour"], "title": "Colour", "types": ["string"],
             "choices": ["pale", "dark"], "required": True, "null_if_unknown": True,
             "group": {"title": "Once cooled", "description": "After an hour",
                       "required": True}},
            {"path": ["cooled", "liked_most"], "title": "Liked most", "types": ["array"],
             "choices": ["a", "b"], "required": False, "null_if_unknown": False,
             "group": {"title": "Once cooled", "description": "After an hour",
                       "required": True}},
            {"path": ["again"], "title": "Again", "types": ["boolean"], "required": False,
             "null_if_unknown": True},
            {"path": ["notes"], "title": "Notes", "types": ["string"], "required": False,
             "null_if_unknown": False}])

    def asked(self, properties, **more):
        self.evaluated({"type": "object", "properties": properties, **more})
        self.begin()
        self.tell("abandoned")
        return review.form(self.ws, self.id)["fields"]

    def test_a_definition_inside_itself_is_an_object(self):
        fields = self.asked({"root": {"$ref": "#/$defs/node"}, "all": {
            "type": "array", "items": {"$ref": "#/$defs/node"}}}, **{"$defs": {"node": {
                "type": "object", "properties": {
                    "name": {"type": "string"}, "child": {"$ref": "#/$defs/node"},
                    "more": {"type": "array", "items": {"$ref": "#/$defs/node"}}}}}})
        self.assertEqual([(f["path"], f["types"]) for f in fields], [
            (["all"], ["array"]), (["root", "child"], ["object"]), (["root", "more"], ["array"]),
            (["root", "name"], ["string"])])
        self.assertEqual([f["path"] for f in fields[0]["items"]["fields"]],
                         [["child"], ["more"], ["name"]])
        self.assertEqual(fields[2]["items"], {"types": ["object"]})

    def test_a_list_inside_itself_stays_a_list(self):
        field, = self.asked({"tree": {"$ref": "#/$defs/tree"}}, **{"$defs": {
            "tree": {"type": "array", "items": {"$ref": "#/$defs/tree"}}}})
        self.assertEqual((field["types"], field["items"]), (["array"], {"types": ["array"]}))

    def test_a_form_has_an_end(self):
        defs = {f"d{n}": {"type": "object", "properties": {
            side: {"$ref": f"#/$defs/d{n + 1}"} for side in "abcd"}} for n in range(12)}
        self.evaluated({"type": "object", "properties": {"x": {"$ref": "#/$defs/d0"}},
                        "$defs": {**defs, "d12": {"type": "string"}}})
        self.begin()
        self.tell("abandoned")
        self.assertIn("fields", self.assertCode("invalid", review.form, self.ws, self.id).message)

    def test_lists_inside_lists_have_an_end_too(self):
        def inside(key):
            return {f"d{n}": {"type": ["object", "array"], "items": {"$ref": f"#/$defs/d{n + 1}"},
                              key: {"$ref": f"#/$defs/d{n + 1}"}} for n in range(9)}
        self.evaluated({"type": "object", "properties": {"x": {"$ref": "#/$defs/d0"}},
                        "$defs": {**inside("additionalProperties"), "d9": {"type": "string"}}})
        self.begin()
        self.tell("abandoned")
        self.assertIn("500", self.assertCode("invalid", review.form, self.ws, self.id).message)

    def test_names_of_ones_own_beside_those_asked_for(self):
        self.asked({"look": {"title": "Its look", "type": "object",
                             "properties": {"colour": {"type": "string"}},
                             "additionalProperties": {"type": "integer", "maximum": 5}},
                    "marks": {"type": "array", "items": {
                        "type": "object", "properties": {"a": {"type": "string"}},
                        "additionalProperties": True}},
                    "closed": {"type": "object", "properties": {"a": {"type": "string"}},
                               "additionalProperties": False}}, additionalProperties=True)
        form = review.form(self.ws, self.id)
        anything = {"types": ["object", "array", "string", "number", "boolean"]}
        self.assertEqual(form["other_names"], [
            {"path": [], "values": anything},
            {"path": ["look"], "values": {"types": ["integer"], "maximum": 5}}])
        self.assertEqual(next(f for f in form["fields"] if f["path"] == ["marks"])[
            "items"]["values"], anything)

    def test_every_limit_that_save_enforces(self):
        fields = self.asked({
            "code": {"type": "string", "pattern": "^[a-z]+$", "minLength": 2},
            "agreed": {"const": True}, "none": {"const": None}, "free": {"minimum": 3},
            "parts": {"type": "array", "minItems": 1, "items": {
                "type": "object", "required": ["name"], "properties": {
                    "name": {"type": "string", "pattern": "x"}, "mass": {"type": "number"}}}},
            "marks": {"type": "array", "items": {"type": "integer", "maximum": 5}},
            "by_name": {"type": "object", "additionalProperties": {"type": "integer"}},
        }, required=["undescribed"])
        found = {f["path"][0]: {k: v for k, v in f.items() if k not in ("path", "title")}
                 for f in fields}
        anything = ["object", "array", "string", "number", "boolean"]
        rest = {"required": False, "null_if_unknown": False}
        self.assertEqual(found, {
            "undescribed": {"types": anything, "required": True, "null_if_unknown": True},
            "code": {"types": ["string"], "pattern": "^[a-z]+$", "minLength": 2, **rest},
            "agreed": {"types": ["boolean"], "const": True, **rest},
            "none": {"types": [], "const": None, "required": False, "null_if_unknown": True},
            "free": {"types": anything, "minimum": 3, "required": False, "null_if_unknown": True},
            "parts": {"types": ["array"], "minItems": 1, **rest, "items": {
                "types": ["object"], "fields": [
                    {"path": ["name"], "title": "Name", "types": ["string"], "pattern": "x",
                     "required": True, "null_if_unknown": False},
                    {"path": ["mass"], "title": "Mass", "types": ["number"], **rest}]}},
            "marks": {"types": ["array"], **rest, "items": {"types": ["integer"], "maximum": 5}},
            "by_name": {"types": ["object"], **rest, "values": {"types": ["integer"]}}})

    def test_the_kinds_of_observation_and_which_have_a_value(self):
        def before():
            self.tell("observation", data={"kind": "mass", "value": {
                "value": None, "unknown_reason": "not_measured"}})
            self.tell("observation", data={"kind": "water_temperature", "value": 98})
        self.bake(before=before)

        def kinds():
            return [(k["kind"], k["title"], k["unit"], k["has_value"])
                    for k in review.form(self.ws, self.id)["kinds"]]
        self.assertEqual(kinds(), [("mass", "Mass", "g", False),
                                   ("water_temperature", "Water temperature", "C", True)])
        self.tell("observation", data={"kind": "weight", "value": 640})
        self.assertFalse(kinds()[0][3])
        self.tell("observation", data={"kind": "mass", "value": 0})
        self.assertTrue(kinds()[0][3])

    def test_the_target_and_what_was_measured(self):
        def before():
            self.tell("observation", data={"kind": "mass", "value": 790, "note": "wet"})
            self.tell("observation", data={"kind": "look", "note": "no measurement"})
        self.bake(before=before)
        self.tell("observation", clock="12:00", data={"kind": "mass", "value": 640},
                  occurred_at="now")
        wrong = run.load(self.ws, self.id).records[-1]["id"]
        self.tell("observation", data={"kind": "correction", "corrects": wrong,
                                       "note": "it was 650"})
        form = review.form(self.ws, self.id, "de")
        self.assertEqual((form["run_id"], form["language"], form["target"]), (
            self.id, "de", "Synthetic test data for Doughjo. It is not a recipe to make."))
        first, second = form["measurements"]
        self.assertEqual({k: first[k] for k in ("kind", "title", "value", "unit", "note",
                                                "occurred_at")},
                         {"kind": "mass", "title": "Mass", "value": 790, "unit": "g",
                          "note": "wet", "occurred_at": None})
        self.assertEqual((second["value"], second["after_run"], second["corrections"],
                          second["occurred_at"]),
                         (640, True, ["it was 650"], self.time("12:00")))

    def test_a_run_that_goes_on_has_no_form(self):
        self.begin()
        self.assertCode("illegal_transition", review.form, self.ws, self.id)
        self.tell("abandoned")
        self.assertCode("invalid", review.form, self.ws, self.id, "x!")


class FindingTest(ReviewCase):
    def finding(self, **changes):
        return {"statement": "Longer is better", "status": "hypothesis", "confidence": "low",
                "bundle_id": BOIL, "conditions": ["22 °C kitchen"], "runs": [self.id], **changes}

    def add(self, **changes):
        return review.finding_add(self.ws, self.finding(**changes))

    def test_a_change_is_a_new_line_for_the_same_id(self):
        first, second = self.bake(), self.bake()
        self.assertEqual(self.add()["id"], "finding-1")
        body = (self.ws.root / "findings.jsonl").read_bytes()
        self.assertFalse(self.add()["created"])
        self.assertEqual((self.ws.root / "findings.jsonl").read_bytes(), body)
        changed = self.add(id="finding-1", status="supported", runs=[first, second])
        self.assertEqual((changed["revision"], changed["counter_evidence"]), (2, []))
        self.assertTrue((self.ws.root / "findings.jsonl").read_bytes().startswith(body))
        self.assertEqual(self.add(statement="other", counter_evidence=["one was pale"])["id"],
                         "finding-2")
        listed = review.finding_list(self.ws)["findings"]
        self.assertEqual([(f["id"], f["revision"], f["status"]) for f in listed],
                         [("finding-1", 2, "supported"), ("finding-2", 1, "hypothesis")])
        self.assertEqual(len(review.finding_list(self.ws, every=True)["findings"]), 3)

    def test_the_evidence_is_checked(self):
        self.bake()
        for changes, code in (({"runs": ["2026-01-01-1"]}, "not_found"), ({"runs": []}, "invalid"),
                              ({"status": "supported"}, "invalid"),
                              ({"status": "supported", "runs": [self.id] * 2}, "invalid"),
                              ({"status": "proven"}, "invalid"), ({"conditions": []}, "invalid"),
                              ({"confidence": 0.5}, "invalid"), ({"bundle_id": NO_BAKE}, "invalid"),
                              ({"id": "finding-9"}, "not_found"), ({"statement": " "}, "invalid"),
                              ({"extra": 1}, "invalid")):
            with self.subTest(changes=changes):
                self.assertCode(code, self.add, **changes)
        self.assertFalse((self.ws.root / "findings.jsonl").exists())

    def test_a_cut_line_is_moved_and_damage_is_not_written_over(self):
        self.bake()
        self.add()
        path = self.ws.root / "findings.jsonl"
        with path.open("ab") as stream:
            stream.write(b'{"id": "fin')
        self.assertEqual(self.codes(review.finding_list(self.ws)), ["record_cut_off"])
        told = self.add(statement="other")
        self.assertEqual((told["id"], self.codes(told)), ("finding-2", ["record_cut_off"]))
        self.assertEqual((self.ws.root / "findings.torn-1").read_bytes(), b'{"id": "fin')
        path.write_bytes(b"{}\n" + path.read_bytes())
        before = files(self.ws.root)
        self.assertCode("corrupt", self.add, statement="third")
        self.assertCode("corrupt", review.finding_list, self.ws)
        self.assertEqual(files(self.ws.root), before)


class CompareTest(ReviewCase):
    def setUp(self):
        super().setUp()
        self.first = self.bake()

    def compared(self, **kwargs):
        second = self.bake(**kwargs)
        return history.compare(self.ws, self.first, second)

    def pairs(self, entries):
        return [(e["kind"], e["item"], e["a"], e["b"]) for e in entries]

    def note(self, result):
        return result["causal_note"], result["single_change"]

    def recipe(self, **changes):
        workspace.recipe_create(self.ws, self.personal(parent_revision=None, **changes))
        return "my-baseline"

    def test_the_same_again(self):
        result = self.compared()
        self.assertEqual((result["variables"], result["unknown"]), ([], []))
        self.assertEqual(self.note(result), ("no_known_change", False))

    def test_one_setting_in_several_places_is_one_change(self):
        cooler = {"settings": {"temperature_c": 200}}
        result = self.compared(overrides={"step_overrides": {"bake": cooler, "heat-oven": cooler}})
        self.assertEqual(result["variables"], [{
            "kind": "setting", "item": "temperature_c", "a": 220, "b": 200,
            "where": ["bake", "heat-oven"]}])
        self.assertEqual(self.note(result), ("single_change", True))

    def test_one_mass_and_the_figures_that_follow_from_it(self):
        ingredients = self.personal()["ingredients"]
        ingredients[1] = {**ingredients[1], "mass_g": 310}
        result = self.compared(recipe=self.recipe(ingredients=ingredients))
        self.assertEqual(self.pairs(result["variables"]), [("ingredient", "water", 290, 310)])
        self.assertEqual(self.pairs(result["not_counted"]),
                         [("recipe", "recipe", "baseline", "my-baseline")])
        self.assertEqual(self.note(result), ("single_change", True))

    def test_a_double_batch_is_one_change_and_its_pieces_another(self):
        recipe = self.personal()
        twice = [{**i, "mass_g": i["mass_g"] * 2} for i in recipe["ingredients"]]
        result = self.compared(recipe=self.recipe(
            ingredients=twice, pieces={"count": 16, "target_mass_g": 95}))
        self.assertEqual(self.pairs(result["variables"]), [
            ("batch_size", "total_g", 800, 1600),
            ("pieces", "pieces", {"count": 8, "target_mass_g": 95},
             {"count": 16, "target_mass_g": 95})])

    def test_every_changed_variable_is_reported(self):
        def report():
            self.tell("deviation_reported", data={"statement": "more salt"})
        result = self.compared(
            recipe=self.recipe(formula={"boil_seconds": 60}), before=report,
            overrides={"step_overrides": {"prove": {"duration_minutes": {"min": 35, "max": 60}}}},
            ends={"boil": "11:10", "bake": "11:30", "cool": "12:00"})
        self.assertEqual(self.pairs(result["variables"]), [
            ("formula", "boil_seconds", 40, 60),
            ("planned_duration_minutes", "prove", {"min": 30, "max": 60, "earliest": 25},
             {"min": 35, "max": 60, "earliest": 35}),
            ("duration", "boil", 2.0, 18.0), ("deviation", "reported", None, "more salt")])
        self.assertEqual(self.note(result), ("several_changes", False))

    def test_a_duration_within_the_plan_both_times_is_not_counted(self):
        result = self.compared(ends={"prove": "10:58", "boil": "11:00", "bake": "11:20",
                                     "cool": "11:50"})
        self.assertEqual(result["variables"], [])
        self.assertEqual(self.pairs(result["not_counted"]), [("duration", "prove", 40.0, 46.0)])

    def test_what_is_not_known_is_not_equal(self):
        result = self.compared(ends={"prove": None})
        self.assertEqual(self.pairs(result["unknown"]), [
            ("duration", "prove", 40.0, unknown("not_known")),
            ("duration", "boil", 2.0, unknown("not_known"))])
        self.assertEqual(self.note(result), ("unknown_differences", False))

    def test_a_preparation_that_was_not_recorded_is_an_unknown_difference(self):
        result = self.compared(prepared=self.PREPARED[1:2] + self.PREPARED[3:])
        self.assertEqual(self.pairs(result["unknown"]),
                         [("preparation", "heat-oven", "done", unknown("not_known"))])
        self.assertEqual(self.note(result), ("unknown_differences", False))

    def test_nor_is_one_that_neither_run_recorded_the_same(self):
        self.first = self.bake(prepared=())
        self.assertEqual(self.pairs(self.compared(prepared=())["unknown"]), [
            ("preparation", name, unknown("not_known"), unknown("not_known"))
            for name in ("heat-water", "heat-oven")])

    def test_how_long_a_preparation_took(self):
        water = self.PREPARED[1::2]
        result = self.compared(prepared=(
            ("started", "heat-oven", "10:20"), *water, ("done", "heat-oven", "10:46")))
        self.assertEqual(self.pairs(result["variables"]),
                         [("duration", "heat-oven", 30.0, 26.0)])
        # Moments apart are not counted, and an unknown start is a duration nobody knows.
        result = self.compared(prepared=(
            ("started", "heat-oven", "10:15"), *water, ("done", "heat-oven", "10:46")))
        self.assertEqual((result["variables"], self.pairs(result["not_counted"])),
                         ([], [("duration", "heat-oven", 30.0, 31.0)]))
        result = self.compared(prepared=(*water, ("done", "heat-oven", "10:46")))
        self.assertEqual(self.pairs(result["unknown"]),
                         [("duration", "heat-oven", 30.0, unknown("not_known"))])

    def version(self, change, version="9.0.0"):
        self.edit(BOIL, "workflows/main.json", change)
        self.new_version(BOIL, version)
        workspace.select_bundle(self.ws, BOIL, version)

    def other_steps(self, prepared, names, recipe="baseline"):
        """A run in which the steps are called ``names``."""
        made = self.approved(recipe=recipe)
        self.at("10:00")
        self.id = run.start(self.ws, made["id"], 1, occurred_at="now")["run_id"]
        for step_id, end in zip(names, self.ENDS.values()):
            self.done(step_id, end)
            if step_id == "prepare":
                for kind, ident, at in prepared:
                    self.tell(f"preparation_{kind}", clock=at, occurred_at="now",
                              data={"preparation_id": ident})
        self.tell("finished")
        return self.id

    def test_a_step_with_another_name_in_another_version(self):
        def rename(workflow):
            workflow["steps"][2]["id"] = workflow["preparations"][0]["before_step"] = "simmer"
        self.version(rename)
        prepared = self.PREPARED[:1] + (("started", "heat-water", "10:35"),) + self.PREPARED[2:]
        second = self.other_steps(prepared, ("prepare", "prove", "simmer", "bake", "cool"))
        both = {("step", "boil", "completed", None), ("step", "simmer", None, "completed"),
                ("planned_before_step", "heat-water", "boil", "simmer"),
                ("duration", "heat-water", 15.0, 10.0)}
        result = history.compare(self.ws, self.first, second)
        self.assertEqual(set(self.pairs(result["variables"])), both)
        result = history.compare(self.ws, second, self.first)
        self.assertEqual(set(self.pairs(result["variables"])),
                         {(kind, item, b, a) for kind, item, a, b in both})

    def test_what_only_one_version_has(self):
        def change(workflow):
            del workflow["steps"][4], workflow["phases"][4], workflow["operations"]["cool"]
            workflow["preparations"][1]["id"] = "warm-oven"
            del workflow["measurements"]["mass"], workflow["steps"][0]["measurements"]
        self.save(evaluation={"chew": 3, "old": {"a": 1}})
        self.tell("observation", data={"kind": "mass", "value": 640})
        self.version(change)
        ingredients = self.personal()["ingredients"]
        ingredients[2].update(id="sugar", role="sugar")
        second = self.other_steps(self.PREPARED[1::2], STEPS[:4],
                                  self.recipe(ingredients=ingredients))
        self.save(evaluation={"chew": 3, "new": 5})
        result = history.compare(self.ws, self.first, second)
        found = self.pairs(result["variables"])
        for expected in (("ingredient", "salt", 10, None), ("ingredient", "sugar", None, 10),
                         ("step", "cool", "completed", None),
                         ("preparation", "heat-oven", "heat-oven", None),
                         ("preparation", "warm-oven", None, "warm-oven")):
            self.assertIn(expected, found)
        self.assertEqual(result["results"]["evaluation"], [
            {"item": "old.a", "a": 1, "b": None}, {"item": "new", "a": None, "b": 5}])
        self.assertEqual(result["results"]["measurements"], [{"item": "mass", "a": 640, "b": None}])
        history.compare(self.ws, second, self.first)

    def test_the_kitchen(self):
        revision = workspace.profile_get(self.ws)["revision"]
        workspace.profile_update(self.ws, {
            "equipment": {"oven": {"max_temperature_c": 260}, "bowl": {
                "max_temperature_c": unknown("not_known")},
                "tray": {"max_temperature_c": unknown("not_known")}},
            "flour": {"brand": "A"}, "language": "de"}, revision)
        result = self.compared()
        self.assertEqual(self.pairs(result["variables"]),
                         [("equipment", "oven.max_temperature_c", 250, 260)])
        # How hot a bowl may get does not matter where nothing makes it hot.
        self.assertEqual(self.pairs(result["unknown"]), [
            ("equipment", "tray.max_temperature_c", 250, unknown("not_known")),
            ("profile", "flour.brand", unknown("not_asked"), "A")])
        # The same thing not known both times may still have been different.
        self.first = self.id
        self.assertEqual(self.pairs(self.compared()["unknown"]), [
            ("equipment", "tray.max_temperature_c", unknown("not_known"), unknown("not_known"))])

    def test_a_skipped_step_and_results(self):
        self.save()
        second = self.begin_and_skip()
        self.save(evaluation={"chew": 5}, cooling_minutes=60)
        result = history.compare(self.ws, self.first, second)
        self.assertIn(("step", "cool", "completed", "skipped"), self.pairs(result["variables"]))
        self.assertEqual(result["results"], {
            "reviews": [1, 1], "evaluation": [{"item": "chew", "a": 3, "b": 5}],
            "cooling_minutes": [40, 60], "bake_loss_percent": [None, None],
            "measurements": [{"item": "mass", "a": None, "b": 790}]})

    def begin_and_skip(self):
        self.begin()
        self.tell("observation", data={"kind": "mass", "value": 790})
        for step_id in STEPS[:4]:
            self.done(step_id)
        self.tell("step_skipped", "cool")
        self.tell("finished")
        return self.id

    def test_runs_of_different_bundles_are_not_compared(self):
        self.selected(NO_BAKE)
        self.kitchen(fridge={"available": True})
        made = self.approved()
        other = run.start(self.ws, made["id"], 1)["run_id"]
        self.assertCode("invalid", history.compare, self.ws, self.first, other)
        self.assertCode("invalid", history.compare, self.ws, self.first, self.first)
        self.assertCode("not_found", history.compare, self.ws, self.first, "2026-01-01-1")

    def test_the_list_names_a_damaged_run_and_goes_on(self):
        self.save()
        damaged = self.bake()
        self.journal().write_bytes(b"{\n" + self.journal().read_bytes())
        listed = history.history_list(self.ws)
        entry, = listed["runs"]
        self.assertEqual((entry["run_id"], entry["status"], entry["reviews"], entry["started"]), (
            self.first, "finished", [1],
            {"occurred_at": self.time("10:00"), "time_precision": "exact"}))
        self.assertEqual([(d["run_id"], d["may_be_active"]) for d in listed["damaged"]],
                         [(damaged, False)])


class ExportTest(ReviewCase):
    def setUp(self):
        super().setUp()
        self.out = self.tmp / "out"

    def personal_run(self):
        photo = self.tmp / "a.jpg"
        photo.write_bytes(JPEG)

        def before():
            self.tell("observation", data={"kind": "mass", "value": 790, "note": WORDS})
            self.tell("observation", data={"kind": "private kind", "value": "private value"})
            run.attach(self.ws, self.id, photo, {"note": "private photo"})
            self.tell("paused", data={"note": "private pause"})
            self.tell("resumed")
            told = self.tell("deviation_proposed", data={"reason": "private reason", "changes": [
                {"step_id": "bake", "field": "instruction", "to": "private text"}]})
            self.tell("deviation_approved", data={
                "proposal_id": told["recorded"][0]["id"], "statement": "private yes"})
            self.tell("deviation_reported", data={"statement": "private deed"})
        return self.bake({"note": "private plan"}, before=before)

    def test_a_run_leaves_out_what_is_personal_and_says_so(self):
        self.personal_run()
        told = export.export(self.ws, "run", [self.id], self.out)
        self.assertEqual(told["files"], [f"run-{self.id}.json", f"run-{self.id}.md"])
        self.assertEqual(told["left_out"], [
            {"what": "profile", "count": 1}, {"what": "attachments", "count": 1},
            {"what": "free notes", "count": 11}])
        for body in files(self.out).values():
            for word in (b"private", "Grüße".encode(), b"yes, bake it", b"max_temperature_c"):
                self.assertNotIn(word, body)
        record = json.loads((self.out / f"run-{self.id}.json").read_text(encoding="utf-8"))
        self.assertEqual(record["left_out"], told["left_out"])
        self.assertEqual(record["events"][1]["data"], {"kind": "mass", "value": 790, "unit": "g"})
        self.assertEqual(record["comparison"]["steps"][1]["actual"]["minutes"], 40.0)
        page = (self.out / f"run-{self.id}.md").read_text(encoding="utf-8")
        self.assertIn("2. Prove: completed, actual 40 min, planned 30–60 min", page)
        self.assertIn("- free notes (11)", page)

    def test_words_that_nobody_said_are_not_counted(self):
        self.begin()
        self.data("run", "heat", self.id, "--equipment", "pot", "--temperature", "90")
        self.data("run", "at", self.id, "--step", "boil")
        self.tell("abandoned")
        told = export.export(self.ws, "run", [self.id], self.out)
        self.assertEqual(told["left_out"], [{"what": "profile", "count": 1},
                                            {"what": "free notes", "count": 1}])  # the approval

    def test_no_free_text_of_a_setting_or_an_override_slips_through(self):
        """Every text that comes from this run and not from its recipe says "private"."""
        def before():
            told = self.tell("deviation_proposed", data={"reason": "private", "changes": [
                {"step_id": "bake", "field": "settings.shelf", "to": "private shelf"},
                {"step_id": "bake", "field": "settings.temperature_c", "to": 210},
                {"step_id": "heat-oven", "field": "duration_minutes", "to": 31}]})
            self.tell("deviation_approved", data={
                "proposal_id": told["recorded"][0]["id"], "statement": "private yes"})
        workspace.recipe_create(self.ws, self.personal(parent_revision=None, step_overrides={
            "prove": {"instruction": "As the recipe says.", "settings": {"cover": "cloth"}},
            "boil": {"instruction": "Also the recipe."}}))
        self.bake({"step_overrides": {
            "prove": {"instruction": "private one", "settings": {"cover": "private two",
                                                                 "layers": 2}},
            "bake": {"instruction": {"en": "private three"}, "settings": {"mode": "private four"}},
            "heat-oven": {"instruction": "private five"},
            # The same as in the recipe, so nothing is left out.
            "boil": {"instruction": "Also the recipe."}}}, recipe="my-baseline", before=before)
        told = export.export(self.ws, "run", [self.id], self.out)
        # The words of the approval, five overrides, and of the deviation a setting, its reason
        # and the answer.
        self.assertEqual(told["left_out"], [{"what": "profile", "count": 1},
                                            {"what": "free notes", "count": 9}])
        for body in files(self.out).values():
            self.assertNotIn(b"private", body)
        record = json.loads((self.out / f"run-{self.id}.json").read_text(encoding="utf-8"))
        steps = {s["id"]: s for s in (*record["steps"], *record["preparations"])}
        self.assertEqual((steps["prove"]["instruction"], steps["prove"]["settings"]),
                         ("As the recipe says.", {"cover": "cloth", "layers": 2}))
        self.assertNotIn("instruction", steps["bake"])
        self.assertEqual(steps["bake"]["settings"], {"temperature_c": 220})
        self.assertEqual(steps["boil"]["instruction"], "Also the recipe.")
        self.assertEqual(steps["prepare"]["instruction"]["en"], "Put the parts together.")
        changes = [{"step_id": "bake", "field": "settings.shelf"},
                   {"step_id": "bake", "field": "settings.temperature_c", "to": 210},
                   {"step_id": "heat-oven", "field": "duration_minutes", "to": 31}]
        self.assertEqual([e["data"]["changes"] for e in record["events"]
                          if "changes" in e["data"]], [changes])
        self.assertEqual(record["comparison"]["deviations"][0]["changes"], changes)

    def test_only_what_is_known_to_be_no_words_is_exported(self):
        """A key that this version does not know is left out, not let through."""
        self.bake()
        found = run.load(self.ws, self.id)
        found.plan["steps"][0]["diary"] = found.plan["recipe"]["diary"] = "private"
        found.records[1]["diary"] = found.records[1]["data"]["diary"] = "private"
        with mock.patch("doughjo.run.load", return_value=found):
            export.export(self.ws, "run", [self.id], self.out)
        for body in files(self.out).values():
            self.assertNotIn(b"private", body)

    def test_with_everything_personal(self):
        self.personal_run()
        told = export.export(self.ws, "run", [self.id], self.out, include_personal=True)
        self.assertEqual((told["left_out"], len(told["files"])), ([], 3))
        record = json.loads((self.out / f"run-{self.id}.json").read_text(encoding="utf-8"))
        self.assertEqual(record["events"], run.load(self.ws, self.id).records)
        self.assertEqual((self.out / "attachments" / next(
            p.name for p in (self.out / "attachments").iterdir())).read_bytes(), JPEG)
        page = (self.out / f"run-{self.id}.md").read_text(encoding="utf-8")
        self.assertIn("Grüße &lt;b&gt;x&lt;/b&gt; \\[a\\](http&#58;//b.c)", page)
        self.assertNotIn("<b>", page)

    def test_text_cannot_become_structure(self):
        for text, shown in (
            ("# a\n- b\n\n> c", "\\# a - b &gt; c"), ("1. x", "1\\. x"), ("12) x", "12\\) x"),
            ("- x", "\\- x"), ("+ x", "\\+ x"), ("===", "\\==="), ("![a](b)", "\\!\\[a\\](b)"),
            ("*a* _b_", "\\*a\\* \\_b\\_"),
            ("<script>", "&lt;script&gt;"), ("a|b", "a\\|b"), ("&lt;", "&amp;lt;"),
            ("https://a.de", "https&#58;//a.de"),
            ("WWW.a.de", "WWW&#46;a.de"), ("a@b.de", "a&#64;b.de"),
            ("@x <img src=x onerror=alert(1)>", "&#64;x &lt;img src=x onerror=alert(1)&gt;"),
            ("süß 🥖", "süß 🥖"), ("a\u202eb", "a\\u202eb"), ("~~~\nx", "\\~\\~\\~ x"),
        ):
            with self.subTest(text=text):
                self.assertEqual(export.escape(text).replace("\\\\", "\\"), shown)

    NASTY = ("@x <img src=x onerror=alert(1)>", "a\n<!-- @", "\n\n    <b>\n```\n<i>\n",
             "\x00<\x1b>\x85@\u2028www.x.de", "]]><?php\r\n<a href='https://x.de'>", "1. <x>",
             "|<td>|@y", "`<b>` ``@`` www.x.de", "javascript://x &lt;b&gt;", "\\<b\\>\\@",
             "www\x00.x.de", "http:\x00//x.de", "&#60;b&#62;")

    def test_no_text_gives_a_tag_or_a_link_in_any_place(self):
        everything = " ".join(self.NASTY)
        changes = [*self.NASTY, everything]
        # What a recipe and a profile hold has no control characters.
        clean = [re.sub(r"[^\S\n ]|[\x00-\x09\x0b-\x1f]", "", text) for text in changes]
        personal = self.personal(
            parent_revision=None, title=clean[-1], goal=clean[0], hypothesis=clean[1],
            changes=clean, sources=clean, step_overrides={"bake": {
                "instruction": clean[-1], "settings": {"mode": clean[-1]}}})
        personal["ingredients"][0]["name"] = self.NASTY[0]
        workspace.recipe_create(self.ws, personal)

        def before():
            for text in changes:
                self.tell("observation", data={"kind": text, "value": text, "note": text})
        self.bake({"note": everything}, recipe="my-baseline", before=before)
        self.save(target=everything, observations=changes, hypotheses=[{
            "statement": text, "confidence": "low", "support": [text], "alternatives": [text]}
            for text in self.NASTY[:3]], next_experiment={
                key: everything for key in ("change", "hypothesis", "predicted_effect",
                                            "judged_by")})
        workspace.profile_update(self.ws, {"flour": {"brand": clean[-1], "kinds": clean}},
                                 workspace.profile_get(self.ws)["revision"])
        for kind, ids in (("run", [self.id]), ("review", [self.id]), ("recipe", ["my-baseline"]),
                          ("profile", [])):
            told = export.export(self.ws, kind, ids, self.tmp / kind,
                                 include_personal=kind == "run")
            page = (self.tmp / kind / told["files"][-1]).read_text(encoding="utf-8")
            with self.subTest(kind=kind):
                self.assertIn("&lt;img", page)
                self.assertIsNone(re.search(r"(?i)[<>@\x00-\x09\x0b-\x1f]|://|www\.", page))
                # Every "&" begins one of the entities written here.
                self.assertIsNone(re.search(r"&(?!amp;|lt;|gt;|#64;|#58;|#46;)", page))

    def test_a_recipe_in_the_language_asked_for(self):
        told = export.export(self.ws, "recipe", ["baseline"], self.out, language="de")
        self.assertEqual(told["files"], ["recipe-baseline-1.json", "recipe-baseline-1.md"])
        page = (self.out / "recipe-baseline-1.md").read_text(encoding="utf-8")
        for line in ("# Rezept: Synthetic baseline", "## Zutaten", "- Mehl: 500 g (100 %)",
                     "- Wasser: 290 g (58 %)", "- Salz: 10 g (2 %), optional",
                     "- Stücke: 8 × 95 g"):
            self.assertIn(line + "\n", page)
        record = json.loads((self.out / "recipe-baseline-1.json").read_text(encoding="utf-8"))
        self.assertEqual(record["recipe"], workspace.recipe_get(self.ws, "baseline"))

    def test_a_review_and_a_profile(self):
        self.bake()
        self.save(observations=["<i>kräftig</i>"], hypotheses=[{
            "statement": "zu kalt", "confidence": "low", "support": ["s"],
            "alternatives": ["a"]}])
        export.export(self.ws, "review", [self.id], self.out, language="de")
        page = (self.out / f"review-{self.id}-1.md").read_text(encoding="utf-8")
        for line in ("- Abkühlen, Minuten: 40", "- Backverlust, Prozent: unbekannt",
                     "- &lt;i&gt;kräftig&lt;/i&gt;", "- zu kalt (low)", "  - andere Erklärungen: a",
                     "  - chew: 3"):
            self.assertIn(line + "\n", page)
        export.export(self.ws, "profile", [], self.tmp / "p")
        record = json.loads((self.tmp / "p" / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(record["profile"], workspace.profile_get(self.ws))
        self.assertIn("  - oven:\n    - available: yes\n",
                      (self.tmp / "p" / "profile.md").read_text(encoding="utf-8"))

    def test_nothing_is_written_over(self):
        self.out.mkdir()
        self.assertCode("conflict", export.export, self.ws, "recipe", ["baseline"], self.out)
        new = self.tmp / "new"
        for args, code in ((("recipe", ["nope"], new), "not_found"), (("nope", [], new), "invalid"),
                           (("run", [], new), "invalid"), (("profile", ["x"], new), "invalid"),
                           (("profile", [], self.tmp / "no" / "x"), "not_found"),
                           (("profile", [], self.ws.root / "x"), "invalid")):
            with self.subTest(args=args[:2]):
                before = files(self.tmp)
                self.assertCode(code, export.export, self.ws, *args)
                self.assertEqual(files(self.tmp), before)
                self.assertFalse(new.exists())


class ReviewCliTest(ReviewCase):
    def test_the_commands(self):
        first, second = self.bake(), self.bake()
        asked = self.data("review", "form", first, "--language", "de")["fields"]
        self.assertEqual([field["path"] for field in asked], [["chew"]])
        saved = self.data("review", "save", first, "--input", "-", stdin=GIVEN)
        self.assertEqual(saved["number"], 1)
        self.assertEqual(self.data("review", "show", first, "--number", "1")["said"],
                         saved["said"])
        self.data("findings", "add", "--input", "-", stdin={
            "statement": "süß", "status": "supported", "confidence": "low", "bundle_id": BOIL,
            "conditions": ["here"], "runs": [first, second]})
        self.assertEqual(self.data("findings", "list", "--all")["findings"][0]["statement"], "süß")
        self.assertEqual([r["run_id"] for r in self.data("history", "list")["runs"]],
                         [first, second])
        self.assertEqual(self.data("history", "compare", first, second)["causal_note"],
                         "no_known_change")
        out = self.tmp / "out"
        told = self.data("export", "run", first, second, "--to", str(out), "--language", "de")
        self.assertEqual(len(told["files"]), 4)
        for kind, ids in (("recipe", ["baseline"]), ("review", [first]), ("profile", [])):
            self.data("export", kind, *ids, "--to", str(self.tmp / kind))
        code, answer = self.run_cli("export", "run", first, "--to", str(out))
        self.assertEqual((code, answer["error"]["code"]), (4, "conflict"))


if __name__ == "__main__":
    unittest.main()
