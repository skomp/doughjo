import json
import unittest

from doughjo import export, history, review, run, workspace
from tests.unit.test_run import JPEG, STEPS, RunCase
from tests.unit.test_workspace import BOIL, NO_BAKE, files, unknown

GIVEN = {"target": "crisp", "evaluation": {"chew": 3}, "cooling_minutes": 40}
WORDS = "Grüße <b>x</b> [a](http://b.c) # `q` | www.d.de"


class ReviewCase(RunCase):
    # When each step ends in a run that keeps to the plan.
    ENDS = {"prepare": "10:12", "prove": "10:52", "boil": "10:54", "bake": "11:14",
            "cool": "11:44"}

    def bake(self, overrides=None, recipe="baseline", clock="10:00", ends=(), before=None):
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
        self.assertEqual(saved["comparison"]["preparations_not_recorded"],
                         ["heat-water", "heat-oven"])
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

    def test_with_everything_personal(self):
        self.personal_run()
        told = export.export(self.ws, "run", [self.id], self.out, include_personal=True)
        self.assertEqual((told["left_out"], len(told["files"])), ([], 3))
        record = json.loads((self.out / f"run-{self.id}.json").read_text(encoding="utf-8"))
        self.assertEqual(record["events"], run.load(self.ws, self.id).records)
        self.assertEqual((self.out / "attachments" / next(
            p.name for p in (self.out / "attachments").iterdir())).read_bytes(), JPEG)
        page = (self.out / f"run-{self.id}.md").read_text(encoding="utf-8")
        self.assertIn("Grüße \\<b\\>x\\</b\\> \\[a\\](http:<!-- -->//b.c)", page)
        self.assertNotIn("<b>", page)

    def test_text_cannot_become_structure(self):
        for text, shown in (
            ("# a\n- b\n\n> c", "\\# a - b \\> c"), ("1. x", "1\\. x"), ("12) x", "12\\) x"),
            ("- x", "\\- x"), ("+ x", "\\+ x"), ("===", "\\==="), ("![a](b)", "\\!\\[a\\](b)"),
            ("*a* _b_", "\\*a\\* \\_b\\_"),
            ("<script>", "\\<script\\>"), ("a|b", "a\\|b"), ("&lt;", "\\&lt;"),
            ("https://a.de", "https:<!-- -->//a.de"),
            ("WWW.a.de", "WWW<!-- -->.a.de"), ("a@b.de", "a<!-- -->@b.de"),
            ("süß 🥖", "süß 🥖"), ("a\u202eb", "a\\u202eb"), ("~~~\nx", "\\~\\~\\~ x"),
        ):
            with self.subTest(text=text):
                self.assertEqual(export.escape(text).replace("\\\\", "\\"), shown)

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
                     "- \\<i\\>kräftig\\</i\\>", "- zu kalt (low)", "  - andere Erklärungen: a",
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
