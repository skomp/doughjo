"""A recipe as one HTML page: what it says, what it must not say, and what it must not do."""

import base64
import hashlib
import json
import os
import re
import subprocess
import time
import warnings
from html.parser import HTMLParser
from unittest import mock

from doughjo import page, plan, review, run, workspace
from tests import ROOT, pictures
from tests.pictures import SECRET, jpeg, png, segment, svg, webp
from tests.unit.test_run import RunCase
from tests.unit.test_workspace import BOIL, files, unknown

ID, ROLLS, MAIN = "with-pictures", "recipes/rolls.json", "workflows/main.json"
HEIC = b"\0\0\0\x18ftypheic" + SECRET
HOSTILE = "\"'><script>alert(1)</script><img src=x onerror=alert(1)>&amp;{x}"
TAGS = {"html", "head", "meta", "title", "style", "body", "main", "h1", "h2", "h3", "h4", "p",
        "div", "section", "article", "ul", "li", "strong", "span", "a", "figure", "img",
        "figcaption", "table", "thead", "tbody", "tfoot", "tr", "th", "td"}
ATTRIBUTES = {"lang", "charset", "http-equiv", "content", "name", "class", "scope", "alt", "src",
              "href", "rel"}


class Parsed(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags, self.images, self.links, self.open, self.said = [], [], [], [], []
        self.comments, self.odd = [], []
        self.feed(text)
        self.close()
        self.text = " ".join(" ".join(self.said).split())

    def handle_starttag(self, tag, attributes):
        found = dict(attributes)
        self.tags.append(tag)
        if tag not in TAGS or found.keys() - ATTRIBUTES:
            self.odd.append((tag, found))
        if tag == "img":
            self.images.append((found["alt"], found["src"]))
        elif tag == "a":
            self.links.append(found["href"])
        if tag not in ("meta", "img"):
            self.open.append(tag)

    def handle_endtag(self, tag):
        if self.open.pop() != tag:
            self.odd.append(tag)

    def handle_data(self, data):
        if self.open and self.open[-1] != "style":
            self.said.append(data)

    def handle_comment(self, data):
        self.comments.append(data)


class PageCase(RunCase):
    def setUp(self):
        super().setUp()
        self.ref = self.selected(ID)
        workspace.profile_update(self.ws, {"equipment": {name: {
            "available": True, "max_temperature_c": 250} for name in ("bowl", "oven", "tray")}}, 1)

    def make(self, recipe="rolls", language="en", **options):
        """``(what is on the page, the answer)``; every page is looked at for what none may have."""
        told = page.make(self.ws, recipe, language=language, **options)
        with open(told["file"], encoding="utf-8") as stream:
            self.html = stream.read()
        parsed = Parsed(self.html)
        self.assertEqual((parsed.odd, parsed.comments, parsed.open), ([], [], []))
        self.assertIn("default-src 'none'; img-src data:;", self.html)
        for alt, src in parsed.images:
            self.assertTrue(alt)
            self.assertRegex(src, r"^data:image/(png|jpeg|webp|svg\+xml);base64,[A-Za-z0-9+/=]+$")
        for href in parsed.links:
            self.assertTrue(href.startswith("https://"), href)
        return parsed, told

    def bodies(self, parsed):
        return [base64.b64decode(src.partition(",")[2]) for _, src in parsed.images]

    def release(self, *changes):
        """Install and select a second release, with ``(file, change)``."""
        self.edit(ID, "bundle.json", lambda m: m.update(version="0.2.0"))
        self.edit(ID, ROLLS, lambda r: r["bundle"].update(version="0.2.0"))
        for name, change in changes:
            self.edit(ID, name, change)
        ref = self.install(ID)
        workspace.select_bundle(self.ws, ID, digest=ref["digest"])
        return ref

    def own(self, **changes):
        recipe = workspace.recipe_get(self.ws, "rolls")
        del recipe["revision"]
        recipe.update(id="my-rolls", parent_revision=None,
                      derived_from={"id": "rolls", "revision": 2}, **changes)
        return workspace.recipe_create(self.ws, recipe)

    def bake(self, *photos, recipe="rolls", rating=3, day="2026-12-30", note=None, end="finished",
             **said):
        self.clock = f"{day}T10:00:00+01:00"
        made = plan.create(self.ws, recipe, overrides=note and {"note": note})
        self.approve(made)
        self.id = run.start(self.ws, made["id"], 1, occurred_at="now")["run_id"]
        for step in ("mix", "rest", "bake"):
            self.done(step)
        for number, body in enumerate(photos):
            self.photo(body)
        self.tell(end)
        if rating is not None:
            review.save(self.ws, self.id, {"target": "crisp", "evaluation": {"crumb": rating},
                                           "cooling_minutes": 30, **said})
        return self.id

    def photo(self, body):
        path = self.tmp / "photo"
        path.write_bytes(body)
        run.attach(self.ws, self.id, path)


class ContentTest(PageCase):
    def test_everything_in_its_order(self):
        for language, words in (
                ("en", ("Rolls (synthetic) ", "It is not a recipe to make.", "Untested:",
                        "not an approved plan", "Baked so far: never.", "Recipe from the bundle “With",
                        "A recipe of its own, not the original.", "Overnight dough",
                        "Pieces: 4 of 200 g each", "55 to 75 min", "Ingredients", "Flour 500 g 100 %",
                        "Water 300 g 60 %", "Flour for the board (optional, extra, not counted in "
                        "the total) 20 g", "Together 810 g", "What you need", "Bowl", "Oven",
                        "If something goes wrong", "switch the oven off", "Steps", "Dough",
                        "1. Mix the dough", "Takes: 5 to 10 min", "2. Rest the dough",
                        "Begin now: Heat the oven", "Temperature: 220 °C",
                        "Heat: top and bottom heat", "Takes: 40 to 50 min", "It has relaxed.",
                        "Baking", "3. Bake", "Temperature: 220 °C", "The crust is golden.",
                        "Golden all over", "Changes since revision 1", "Longer rest", "Sources",
                        "Pictures", "Drawn for the tests of Doughjo, licence: CC0 1.0")),
                ("de", ("Brötchen (synthetisch) ", "Ungetestet:", "kein freigegebener Plan",
                        "Bisher gebacken: noch nie.", "Rezept aus dem Bundle „Mit", "Zutaten",
                        "Mehl 500 g 100 %", "Wenn etwas schiefgeht", "Schritte", "1. Teig mischen",
                        "Jetzt beginnen: Backofen vorheizen", "Ober-/Unterhitze",
                        "Die Kruste ist goldbraun.", "Änderungen seit Revision 1", "Quellen",
                        "Bilder", "Lizenz: CC0 1.0"))):
            with self.subTest(language=language):
                parsed, told = self.make(language=language)
                at = 0
                for word in words:
                    at = parsed.text.index(word, at) + 1
                self.assertIn(f'<html lang="{language}">', self.html)
                self.assertEqual((told["left_out"], told["warnings"]), ([], []))
                self.assertEqual(told["recipe"]["status"], "hypothesis")
        images = self.ws.root.glob(f"bundles/{ID}/*/content/images")
        kept = files(next(images))
        self.assertEqual(self.bodies(parsed), [kept[name] for name in (
            "baked.jpg", "fold.svg", "hot.webp", "crumb.png", "baked.jpg")])
        self.assertLess(self.html.index("<img"), self.html.index("<h1>"))
        self.assertEqual(parsed.text.count("Gezeichnet, nicht gebacken:"), 1)  # one credit a file
        self.assertEqual([int(tag[1]) for tag in parsed.tags if re.fullmatch("h[1-6]", tag)],
                         [1, 2, 2, 2, 2, 3, 4, 4, 3, 4, 2, 2, 2])

    def test_without_pictures_there_is_no_gap(self):
        self.ref = self.selected(BOIL)
        parsed, told = self.make("baseline")
        for word in ("<img", "<figure", "<div></div>", "<h2>Pictures"):
            self.assertNotIn(word, self.html)
        self.assertIn("Boil", parsed.text)

    def test_the_overrides_of_the_recipe_are_in_the_steps(self):
        self.own(title="Mine", step_overrides={
            "rest": {"instruction": "By the window."}, "bake": {"settings": {"temperature_c": 240}},
            "heat-oven": {"duration_minutes": 5}})
        parsed, told = self.make("my-rolls")
        self.assertIn("By the window.", parsed.text)
        self.assertIn("240 °C", parsed.text)
        self.assertNotIn("Cover the dough", parsed.text)
        self.assertEqual({w["code"] for w in told["warnings"]},
                         {"preparation_shortened", "preparation_temperature_differs"})
        self.assertIn("This recipe shortens “Heat the oven” to 5 min; 15 min are usual.",
                      parsed.text)
        self.assertNotIn("this plan", parsed.text)
        self.assertIn("Where the goal says something else, the steps count.", parsed.text)
        self.assertNotIn("the steps count", self.make()[0].text)

    def test_every_status_and_an_own_recipe_with_the_picture_of_its_origin(self):
        for status, word in (("hypothesis", "Untested"), ("tested", "Tested"),
                             ("historical", "Historical")):
            number = self.own(status=status)["revision"] if status == "hypothesis" else (
                workspace.recipe_create(self.ws, {
                    **workspace.recipe_get(self.ws, "my-rolls"), "revision": number + 1,
                    "parent_revision": number, "derived_from": {"id": "rolls", "revision": 2},
                    "status": status})["revision"])
            parsed, told = self.make("my-rolls")
            self.assertIn(f"{word}:", parsed.text)
            self.assertEqual(told["recipe"]["status"], status)
        self.assertIn("Your own recipe", parsed.text)
        self.assertIn("Made from: Rolls (synthetic), revision 2", parsed.text)
        self.assertIn("Drawn, not baked. Picture of the recipe that this one was made from",
                      parsed.text)

    def test_a_recipe_made_from_an_own_one_and_one_that_goes_in_a_circle(self):
        self.own()
        first = workspace.recipe_get(self.ws, "my-rolls")
        second = {**first, "id": "my-second", "derived_from": {"id": "my-rolls", "revision": 1}}
        workspace.recipe_create(self.ws, second)
        self.assertEqual(len(self.make("my-second")[0].images), 5)
        for origin in ({"id": "my-rolls", "revision": 1}, {"id": "my-gone", "revision": 1}):
            path = self.ws.root / f"recipes/{ID}/my-rolls/1.json"
            path.chmod(0o600)
            path.write_text(json.dumps({**first, "derived_from": origin}))
            self.assertEqual(len(self.make("my-second")[0].images), 4)

    def test_pictures_of_a_newer_release_and_of_an_older_revision(self):
        self.release((ROLLS, lambda r: r["pictures"].append(
            {**r["pictures"][0], "file": "images/crumb.png"})))
        self.assertEqual(len(self.make()[0].images), 6)
        # A release without this revision: it is shown as its own release has it.
        self.release((ROLLS, lambda r: r.update(revision=3, parent_revision=2, pictures=[])))
        self.assertEqual(len(self.make()[0].images), 4)
        self.assertEqual(len(self.make(revision=2)[0].images), 5)

    def test_a_path_that_is_written_in_another_way(self):
        self.release((ROLLS, lambda r: r["pictures"][0].update(file="./images//baked.jpg")))
        parsed, _ = self.make()
        self.assertEqual(len(parsed.images), 5)
        self.assertEqual(parsed.text.count("Drawn, not baked:"), 1)  # still one file

    def test_the_name_of_the_first_column_is_only_for_who_does_not_see_it(self):
        self.make()
        self.assertIn('<th scope="col"><span class="unseen">Ingredients</span></th>', self.html)
        self.assertRegex(self.html, r"\.unseen \{[^}]*clip-path")

    def test_the_policy_allows_the_one_style(self):
        self.make()
        style = re.search(r"<style>(.*?)</style>", self.html, re.S)[1]
        digest = base64.b64encode(hashlib.sha256(style.encode()).digest()).decode()
        self.assertIn(f"style-src 'sha256-{digest}'\"", self.html)
        self.assertNotRegex(style, r"url\(|@import|<")

    def test_contrast(self):
        def light(colour):
            parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            r, g, b = (p / 12.92 if p <= .04045 else ((p + .055) / 1.055) ** 2.4 for p in parts)
            return .2126 * r + .7152 * g + .0722 * b
        for palette in (page.LIGHT, page.DARK):
            for text, grounds in (("ink", ("paper", "card", "note", "alarm")),
                                  ("soft", ("paper", "card")), ("link", ("paper", "card"))):
                for ground in grounds:
                    low, high = sorted((light(palette[text]), light(palette[ground])))
                    self.assertGreaterEqual((high + .05) / (low + .05), 4.5, (text, ground))


class BakesTest(PageCase):
    def test_bakes_are_shown_apart(self):
        self.bake(png(8, 8), HEIC)
        self.bake(jpeg(8, 8), rating=5, day="2026-12-31")
        self.bake(rating=None, day="2027-01-01", end="abandoned")
        parsed, told = self.make()
        for word in ("Baked so far: 2 ×, the last time: 2026-12-31.", "Your own bakes",
                     "They do not come from the bundle.", "2026-12-31, revision 2",
                     "Target: crisp", "Crumb: 5 of 5", "2026-12-30, revision 2", "Crumb: 3 of 5"):
            self.assertIn(word, parsed.text)
        self.assertNotIn("2027-01-01", parsed.text)
        self.assertRegex(parsed.text, r"HEIC, .* in the folder \.doughjo/attachments, and its "
                         r"name begins with [0-9a-f]{12}\.")
        self.assertEqual([w["code"] for w in told["warnings"]], ["photo_not_shown"])
        named, = told["warnings"][0]["values"]["files"]
        self.assertTrue((self.ws.root / "attachments" / named).is_file())
        self.assertIn(f"begins with {named[:12]}.", parsed.text)
        self.assertEqual(self.bodies(parsed)[-2:], [jpeg(8, 8), png(8, 8)])
        self.assertEqual(parsed.images[-1][0], "Photo 1 of the bake, 2026-12-30")
        self.assertEqual(told["left_out"], [])

    def test_a_bake_of_another_revision_or_recipe_and_one_without_a_time(self):
        self.own()
        made = plan.create(self.ws, "my-rolls")
        self.approve(made)
        self.id = run.start(self.ws, made["id"], 1)["run_id"]
        for step in ("mix", "rest", "bake"):
            self.done_sometime(step)
        self.tell("finished")
        parsed, _ = self.make()
        self.assertIn("Baked so far: never.", parsed.text)
        workspace.recipe_create(self.ws, {**workspace.recipe_get(self.ws, "my-rolls"),
                                          "revision": 2, "parent_revision": 1})
        parsed, _ = self.make("my-rolls")
        self.assertIn("not in this revision. Another one: 1 ×, the last time: recorded "
                      "on 2026-12-30", parsed.text)

    def test_what_is_damaged_is_left_out_and_said(self):
        first = self.bake(png(8, 8))
        second = self.bake(png(9, 9), day="2026-12-31")
        (self.ws.root / "runs" / first / "events.jsonl").write_text("{")
        (self.ws.root / "runs" / second / "review-1.json").write_text("{}")
        for path in (self.ws.root / "attachments").iterdir():
            path.unlink()
        parsed, told = self.make()
        self.assertEqual([w["code"] for w in told["warnings"]],
                         ["run_damaged", "review_damaged", "photo_missing"])
        self.assertIn("Photos that are not on this page: 1", parsed.text)
        self.assertEqual(told["left_out"], [{"what": "photos", "count": 1}])

    def test_a_photo_named_outside_the_attachments(self):
        (self.ws.root / "secret.png").write_bytes(png(9, 9))
        bakes = [{"photos": ["../secret.png", "/etc/passwd", "x\0y"], "shown": [], "heic": []}]
        said = []
        self.assertEqual(page._photos(self.ws, bakes, 10 ** 6, False, said), 3)
        self.assertEqual((bakes[0]["shown"], said[0]["code"]), ([], "photo_missing"))

    def test_at_most_so_many_photos_the_newest_first(self):
        self.bake(*(png(8, n) for n in range(1, 6)))
        self.bake(*(png(9, n) for n in range(1, 5)), day="2026-12-31")
        parsed, told = self.make()
        self.assertEqual(self.bodies(parsed)[5:], [
            *(png(9, n) for n in range(1, 5)), png(8, 4), png(8, 5)])
        self.assertIn("Photos that are not on this page: 3", parsed.text)
        self.assertEqual((told["left_out"], told["warnings"][0]["code"]),
                         ([{"what": "photos", "count": 3}], "photos_left_out"))

    def test_the_size_of_all_pictures_is_bounded(self):
        big = png(8, 8, extra=pictures.chunk(b"IDAT", os.urandom(60_000)))
        self.bake(png(8, 8), big, day="2026-12-31")
        with mock.patch.object(page, "MAX_BYTES", 50_000):
            parsed, told = self.make()
            # The large picture is on the page once: a second time there is no room for it.
            self.assertEqual([len(body) < 50_000 for body in self.bodies(parsed)], [True] * 5)
            self.assertIn("A picture is left out, since the page would be too large: Six round",
                          parsed.text)
            self.assertEqual(self.bodies(parsed)[-1], png(8, 8))
            self.assertLess(len(self.html), 50_000 * 4 / 3 + 20_000)
        self.assertEqual(told["left_out"], [{"what": "photos", "count": 1},
                                            {"what": "pictures", "count": 1}])
        self.assertEqual({w["code"] for w in told["warnings"]},
                         {"photos_left_out", "pictures_left_out"})


class ShareTest(PageCase):
    def share(self, recipe="rolls", **options):
        self.target = self.tmp / "given.html"
        self.target.unlink(missing_ok=True)
        return self.make(recipe, share=True, to=self.target, **options)

    def personal(self):
        """A bake with a secret wherever a person can say something."""
        app1 = segment(0xE1, b"Exif\0\0" + pictures.exif())
        self.photos = (jpeg(8, 8, extra=app1, trailer=SECRET),
                       png(8, 8, extra=pictures.chunk(b"tEXt", b"a\0" + SECRET)),
                       webp(8, 8, parts=[(b"XMP ", SECRET)], flags=4), HEIC,
                       webp(8, 8, parts=[(b"ANMF", SECRET)], flags=2))
        workspace.profile_update(self.ws, {"name": "SECRET-NAME", "equipment": {
            "oven": {"note": "SECRET-OVEN", "max_temperature_c": 251}}}, 2)
        return self.bake(*self.photos, rating=2, note="SECRET-NOTE", target="SECRET-TARGET",
                         observations=["SECRET-SIGHT"])

    def test_nothing_personal_without_being_asked(self):
        before, _ = self.share()
        nothing = self.html
        self.personal()
        _, told = self.share()
        self.assertNotIn("Baked so far", before.text)
        self.assertEqual(self.html, nothing)  # not even that there is a bake
        self.assertEqual({entry["what"]: entry["count"] for entry in told["left_out"]}, {
            "bakes": 1, "photos": 5, "ratings": 1, "free notes": 2, "profile": 1})

    def test_with_bakes_the_photos_lose_their_metadata(self):
        self.personal()
        parsed, told = self.share(with_bakes=True)
        for body in self.bodies(parsed):
            self.assertNotIn(b"SECRET", body)
        self.assertNotRegex(self.html, "SECRET-(NAME|OVEN|NOTE|SIGHT)|251|heic")
        for word in ("SECRET-TARGET", "Crumb: 2 of 5", "2026-12-30", "Own bakes",
                     "Photos that are not on this page: 2"):
            self.assertIn(word, parsed.text)
        self.assertEqual(len(parsed.images), 5 + 3)
        self.assertEqual({entry["what"]: entry["count"] for entry in told["left_out"]}, {
            "photos": 2, "free notes": 2, "profile": 1})
        warning, words = told["warnings"]
        self.assertEqual(words["code"], "own_words_of_bakes")
        self.assertEqual((warning["code"], sorted(name[-5:] for name in warning["values"]["files"])),
                         ("photo_not_cleaned", [".heic", ".webp"]))

    def test_ones_own_page_shows_a_photo_that_cannot_be_cleaned(self):
        self.personal()
        parsed, told = self.make()
        self.assertIn(self.photos[-1], self.bodies(parsed))
        self.assertEqual([(w["code"], len(w["values"]["files"])) for w in told["warnings"]],
                         [("photo_not_shown", 1), ("photo_with_metadata", 1)])

    def test_a_bake_of_which_nothing_was_said_has_no_words(self):
        self.bake(rating=None)
        self.assertEqual(self.share(with_bakes=True)[1]["warnings"], [])

    def test_a_damaged_photo_is_on_no_page(self):
        self.bake(b"\xff\xd8\xff junk", png(8, 8)[:-3])
        for make in (self.make, lambda: self.share(with_bakes=True)):
            parsed, told = make()
            self.assertEqual(len(parsed.images), 5)
            self.assertEqual(told["left_out"][0], {"what": "photos", "count": 2})
            self.assertEqual(told["warnings"][0]["code"], "photo_missing")

    def test_the_words_of_an_own_recipe_stay_and_the_answer_says_so(self):
        self.own(title="From SECRET-PLACE")
        parsed, told = self.share("my-rolls")
        self.assertIn("From SECRET-PLACE", parsed.text)
        self.assertIn("A personal recipe", parsed.text)
        self.assertEqual([w["code"] for w in told["warnings"]], ["own_words"])

    def older(self, **said):
        """An own recipe whose first revision, which was baked, has a secret in every text."""
        made = self.own(title="OLD-TITLE", goal="OLD-GOAL", changes=["OLD-CHANGE"],
                        sources=["OLD-SOURCE"],
                        step_overrides={"mix": {"instruction": "OLD-INSTRUCTION"}},
                        ingredients=[{**item, "name": "OLD-NAME"} for item in
                                     workspace.recipe_get(self.ws, "rolls")["ingredients"]])
        self.bake(png(8, 8), recipe="my-rolls", **said)
        shipped = workspace.recipe_get(self.ws, "rolls")
        workspace.recipe_create(self.ws, {
            **workspace.recipe_get(self.ws, made["id"]), "revision": 2, "parent_revision": 1,
            "title": "Rolls", "goal": "Crisp", "changes": ["Shorter"], "sources": [],
            "step_overrides": {}, "ingredients": shipped["ingredients"]})

    def test_no_words_of_an_older_revision(self):
        self.older(rating=None)
        parsed, told = self.share("my-rolls", with_bakes=True)
        for word in ("TITLE", "GOAL", "CHANGE", "SOURCE", "INSTRUCTION", "NAME"):
            with self.subTest(word):
                self.assertNotIn(f"OLD-{word}", self.html)
        self.assertIn("2026-12-30, revision 1", parsed.text)  # the bake itself is there
        self.assertNotIn("Target:", parsed.text)
        self.assertNotIn("<ul>\n</ul>", self.html)
        self.assertNotIn(self.id, self.html)
        self.assertNotRegex(self.html, r"[0-9a-f]{64}\.png")  # how the photo is stored
        self.assertEqual([w["code"] for w in told["warnings"]], ["own_words"])
        self.assertIn("Target: OLD-GOAL", self.make("my-rolls")[0].text)

    def test_a_target_that_is_unknown_is_not_shared_and_one_that_was_said_is(self):
        self.older(target=unknown("not_measured"))
        parsed, _ = self.share("my-rolls", with_bakes=True)
        self.assertNotIn("OLD-", self.html)
        self.assertNotIn("Target:", parsed.text)
        self.assertIn("Crumb: 3 of 5", parsed.text)
        review.save(self.ws, self.id, {"target": "crisp as SAID", "cooling_minutes": 30,
                                       "evaluation": {"crumb": 3}})
        parsed, told = self.share("my-rolls", with_bakes=True)
        self.assertIn("Target: crisp as SAID", parsed.text)
        self.assertIn("own_words_of_bakes", [w["code"] for w in told["warnings"]])

    def test_what_sharing_needs(self):
        before = files(self.ws.root)
        self.assertCode("usage", page.make, self.ws, "rolls", share=True)
        self.assertCode("usage", page.make, self.ws, "rolls", with_bakes=True)
        self.assertEqual(files(self.ws.root), before)


class HostileTest(PageCase):
    def test_texts_of_a_bundle(self):
        both = {"en": HOSTILE, "de": HOSTILE}

        def workflow(w):
            w.update(title=both, emergency=[both])
            for thing in (*w["phases"], *w["steps"], *w["preparations"],
                          *w["equipment"].values(), *w["settings"].values()):
                thing["title"] = both
            for step in w["steps"]:
                step.update(instruction=both, readiness=[both])
                for one in step.get("pictures", []):
                    one.update(alt=both, caption=both, credit=HOSTILE, licence=HOSTILE,
                               source=f"https://a.b/{HOSTILE.replace(' ', '')}")
            w["settings"]["oven_mode"]["values"]["top_bottom_heat"] = both

        def recipe(r):
            r.update(revision=3, parent_revision=2, title=both, goal=both, changes=[both],
                     sources=[HOSTILE, "javascript:alert(1)", "https://a.b/c"],
                     formula_titles={"thickness_mm": {"title": both, "unit": HOSTILE}})
            for item in r["ingredients"]:
                item["name"] = both
        self.release((MAIN, workflow), (ROLLS, recipe),
                     ("bundle.json", lambda m: m.update(name=both)),
                     ("references/school.json", lambda r: r.update(
                         title=both, publisher=HOSTILE, source=HOSTILE,
                         url="https://a.b/?\"onclick=\"x")))
        for language in ("en", "de"):
            parsed, _ = self.make(language=language)
            self.assertGreater(parsed.text.count(" ".join(HOSTILE.split())), 30)
            self.assertNotIn("javascript:alert(1)", parsed.links)
            self.assertIn('https://a.b/?"onclick="x', parsed.links)

    def test_texts_of_a_person(self):
        self.own(title=HOSTILE, goal=HOSTILE, changes=[HOSTILE], sources=[HOSTILE],
                 step_overrides={"mix": {"instruction": HOSTILE,
                                         "settings": {"oven_mode": HOSTILE, "other": HOSTILE}}})
        made = self.bake(recipe="my-rolls", rating=None)
        review.save(self.ws, made, {"target": HOSTILE, "cooling_minutes": 1, "evaluation": {
            "crumb": 1, HOSTILE: HOSTILE, "list": [HOSTILE], "deep": {HOSTILE: {"x": HOSTILE}}}})
        parsed, _ = self.make("my-rolls")
        self.assertGreater(parsed.text.count(" ".join(HOSTILE.split())), 10)

    def test_an_address_that_is_none_is_no_link(self):
        for url in ("javascript:alert(1)", "http://a.b", "https://user@a.b", "data:text/html,x",
                    " https://a.b", "https://a.b/ c", 5):
            self.assertNotIn("href", page._Html("en").address(url))

    def test_hidden_characters_are_written_out(self):
        self.assertEqual(page._Html("en").text("a\u202eb"), "a\\u202eb")

    def test_an_svg_stays_an_image(self):
        drawn = svg("<text>&lt;script&gt;</text>")
        (self.tmp / "f" / ID / "images/fold.svg").write_bytes(drawn)
        self.release()
        parsed, _ = self.make()
        self.assertIn(drawn, self.bodies(parsed))
        self.assertNotIn("<svg", self.html)


class RecordsTest(PageCase):
    def test_nothing_but_the_page_is_written(self):
        self.bake(png(8, 8))
        before = files(self.ws.root)
        _, told = self.make()
        after = files(self.ws.root)
        self.assertEqual(after.keys() - before.keys(), {"pages/rolls.html"})
        self.assertEqual({name: after[name] for name in before}, before)
        self.assertEqual(told["file"], str(self.ws.root / "pages/rolls.html"))
        self.make(language="de")
        self.assertIn("Zutaten", (self.ws.root / "pages/rolls.html").read_text("utf-8"))

    def test_a_target(self):
        target = self.tmp / "mine.html"
        _, told = self.make(to=target)
        self.assertEqual(told["file"], str(target))
        self.assertFalse((self.ws.root / "pages").exists())
        body = target.read_bytes()
        link = self.tmp / "link.html"
        link.symlink_to(self.tmp / "nowhere")
        for path, code in ((target, "conflict"), (link, "conflict"), (self.tmp, "conflict"),
                           (self.tmp / "no/where.html", "not_found"),
                           (self.ws.root / "x.html", "invalid")):
            self.assertCode(code, page.make, self.ws, "rolls", to=path)
        self.assertEqual(target.read_bytes(), body)

    def test_a_target_that_cannot_be_written_leaves_nothing(self):
        target = self.tmp / "mine.html"
        with mock.patch("os.fsync", side_effect=OSError(28, "No space left on device")):
            error = self.assertCode("invalid", page.make, self.ws, "rolls", to=target)
        self.assertIn("No space", error.message)
        self.assertFalse(target.exists())

    def test_a_recipe_of_before_that_names_no_workflow(self):
        self.ref = self.selected(BOIL)
        self.assertNotIn("workflow", workspace.recipe_get(self.ws, "baseline"))
        parsed, _ = self.make("baseline")
        self.assertIn("1. Prepare", parsed.text)

    def test_a_process_that_is_gone(self):
        self.release((MAIN, lambda w: w.update(id="other")),
                     (ROLLS, lambda r: r.update(revision=3, parent_revision=2, workflow="other")))
        before = files(self.ws.root)
        error = self.assertCode("invalid", page.make, self.ws, "rolls", 2)
        self.assertIn("Select the release it was made for", error.message)
        self.assertEqual(files(self.ws.root), before)

    def test_a_damaged_recipe(self):
        path = self.ws.root / f"recipes/{ID}/rolls/2.json"
        whole = json.loads(path.read_text("utf-8"))
        for body, code in (("{", "corrupt"), ("[]", "corrupt"), (
                json.dumps({**whole, "ingredients": "x"}), "invalid"), (
                json.dumps({**whole, "status": HOSTILE}), "invalid")):
            path.write_text(body)
            before = files(self.ws.root)
            self.assertCode(code, page.make, self.ws, "rolls")
            self.assertEqual(files(self.ws.root), before)

    def test_what_is_not_there(self):
        self.assertCode("not_found", page.make, self.ws, "gone")
        self.assertCode("not_found", page.make, self.ws, "rolls", 9)
        self.assertCode("invalid", page.make, self.ws, "rolls", language="<b>")


class OpenTest(PageCase):
    def program(self, script):
        """A stand-in for what opens files; the answer, and what it was asked to open."""
        directory, asked = self.tmp / "bin", self.tmp / "asked"
        directory.mkdir(exist_ok=True)
        asked.unlink(missing_ok=True)
        for name in ("xdg-open", "open"):
            (directory / name).write_text(f'#!/bin/sh\necho "$1" > {asked}\necho noise\n{script}\n')
            (directory / name).chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{directory}:{os.environ['PATH']}",
                                          "DISPLAY": ":9"}):
            told = page.make(self.ws, "rolls", show=True)
        return told, asked.exists() and asked.read_text().strip()

    def test_opening(self):
        told, asked = self.program("exit 0")
        self.assertEqual((told["opened"], asked), (True, told["file"]))
        self.assertFalse(self.program("exit 3")[0]["opened"])
        answer = subprocess.run(  # which has nothing that the browser says
            [ROOT / "bin/doughjo", "--workspace", self.ws.path, "page", "rolls", "--open"],
            capture_output=True, text=True, env={
                **os.environ, "DISPLAY": ":9", "PATH": f"{self.tmp}/bin:{os.environ['PATH']}"})
        self.assertFalse(json.loads(answer.stdout)["data"]["opened"])

    def test_a_browser_that_stays(self):
        began = time.monotonic()
        with mock.patch.object(page, "_WAIT", .3), warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)  # that it is still running
            self.assertTrue(self.program("exec sleep 2")[0]["opened"])
        self.assertLess(time.monotonic() - began, 1.9)

    def test_where_there_is_no_screen_or_no_program(self):
        with mock.patch.dict(os.environ), mock.patch("sys.platform", "linux"):
            for name in ("DISPLAY", "WAYLAND_DISPLAY"):
                os.environ.pop(name, None)
            with mock.patch.object(subprocess, "Popen") as started:
                self.assertFalse(page._opened("x"))
            started.assert_not_called()
            os.environ.update(DISPLAY=":9", PATH=str(self.tmp))
            self.assertFalse(page._opened("x"))

    def test_the_command(self):
        told = self.data("page", "rolls", "--share", "--to", str(self.tmp / "a.html"),
                         "--language", "de")
        self.assertEqual(set(told), {"file", "language", "opened", "recipe", "left_out",
                                     "warnings"})
        self.assertEqual((told["language"], told["opened"]), ("de", False))
        self.assertEqual(self.data("page", "rolls", "--revision", "2", "--bundle", ID)["file"],
                         str(self.ws.root / "pages/rolls.html"))
