"""A recipe with its steps and pictures as one HTML page, to read, to print or to give away.

The page is a copy and no record. It has no script, and its policy lets a browser load nothing:
pictures are inside it. Whatever a bundle or a person wrote goes through ``_Html.text``, which
escapes it. What is the person's own, such as their bakes, is on a page to share only if they
asked for it, and metadata is taken out of their photos.
"""

import base64
import contextlib
import hashlib
import html
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath

from . import bundle, calc, export, history, journal, jsonio, paths, picture, plan as plans
from . import review as reviews, run as runs, schema, sheet, state as states
from . import workspace as workspaces
from .errors import DoughjoError
from .events import warning
from .workspace import Workspace, is_personal, is_unknown

MAX_PHOTOS = 6
MAX_BYTES = 20 * 1024 * 1024  # of all pictures and photos on a page
_WAIT = 3  # seconds, for what opens the page to fail

_WORDS = {
    "en": {
        "hypothesis": "Untested: nobody has shown yet that this recipe works.",
        "tested": "Tested: whoever wrote this recipe says that it was tried and that it works.",
        "historical": "Historical: this recipe is kept to look things up.",
        "no_plan": "This is a recipe and not an approved plan: nobody has checked that it fits "
                   "your kitchen.",
        "steps_count": "Steps were changed for this recipe. Where the goal says something else, "
                       "the steps count.",
        "never": "Baked so far: never.",
        "baked": "Baked so far: {count} ×, the last time: {day}.",
        "baked_before": "Baked so far: not in this revision. Another one: {count} ×, the last "
                        "time: {day}.",
        "shipped": "Recipe from the bundle “{bundle}” {version}, revision {revision}",
        "own": "Your own recipe, for the bundle “{bundle}” {version}, revision {revision}",
        "own_shared": "A personal recipe, for the bundle “{bundle}” {version}, revision "
                      "{revision}",
        "made_from": "Made from: {title}, revision {revision}",
        "process": "Process", "grams": "Grams", "percent_short": "Percent",
        "signs": "The times are a guide; the signs decide.",
        "changes": "Changes", "changes_since": "Changes since revision {revision}",
        "sources": "Sources", "credits": "Pictures", "licence": "licence",
        "of_origin": "Picture of the recipe that this one was made from",
        "too_large": "A picture is left out, since the page would be too large: {alt}",
        "bakes": "Your own bakes", "bakes_shared": "Own bakes",
        "apart": "These photos are from the bakes themselves. They do not come from the bundle.",
        "recorded": "recorded on {day}", "target": "Target", "of_most": "{value} of {most}",
        "bake": "{day}, revision {revision}",
        "photo": "Photo {number} of the bake, {day}",
        "heic": "A photo is in the format HEIC, which most browsers cannot show. It is in the "
                "folder .doughjo/attachments, and its name begins with {start}.",
        "more_photos": "Photos that are not on this page: {count}",
    },
    "de": {
        "hypothesis": "Ungetestet: Noch hat niemand gezeigt, dass dieses Rezept gelingt.",
        "tested": "Getestet: Wer das Rezept geschrieben hat, sagt, dass es ausprobiert wurde und "
                  "gelingt.",
        "historical": "Historisch: Dieses Rezept wird zum Nachschlagen aufbewahrt.",
        "no_plan": "Das ist ein Rezept und kein freigegebener Plan: Niemand hat geprüft, ob es "
                   "zu deiner Küche passt.",
        "steps_count": "Für dieses Rezept wurden Schritte geändert. Wo das Ziel etwas anderes "
                       "sagt, gelten die Schritte.",
        "never": "Bisher gebacken: noch nie.",
        "baked": "Bisher gebacken: {count} ×, zuletzt: {day}.",
        "baked_before": "Bisher gebacken: nicht in dieser Revision. Eine andere: {count} ×, "
                        "zuletzt: {day}.",
        "shipped": "Rezept aus dem Bundle „{bundle}“ {version}, Revision {revision}",
        "own": "Dein eigenes Rezept, für das Bundle „{bundle}“ {version}, Revision {revision}",
        "own_shared": "Ein persönliches Rezept, für das Bundle „{bundle}“ {version}, Revision "
                      "{revision}",
        "made_from": "Entstanden aus: {title}, Revision {revision}",
        "process": "Ablauf", "grams": "Gramm", "percent_short": "Prozent",
        "signs": "Die Zeiten sind ein Anhalt, die Anzeichen entscheiden.",
        "changes": "Änderungen", "changes_since": "Änderungen seit Revision {revision}",
        "sources": "Quellen", "credits": "Bilder", "licence": "Lizenz",
        "of_origin": "Bild des Rezepts, aus dem dieses entstanden ist",
        "too_large": "Ein Bild fehlt, weil die Seite sonst zu groß wäre: {alt}",
        "bakes": "Selbst gebacken", "bakes_shared": "Selbst gebacken",
        "apart": "Diese Fotos zeigen, was beim Backen herauskam. Sie stammen nicht aus "
                 "dem Bundle.",
        "recorded": "aufgezeichnet am {day}", "target": "Ziel", "of_most": "{value} von {most}",
        "bake": "{day}, Revision {revision}",
        "photo": "Foto {number} vom Backen, {day}",
        "heic": "Ein Foto hat das Format HEIC, das die meisten Browser nicht zeigen können. Es "
                "liegt im Ordner .doughjo/attachments, und sein Name beginnt mit {start}.",
        "more_photos": "Fotos, die nicht auf dieser Seite sind: {count}",
    },
}
# Where the words of the sheet speak of a plan.
_WARNINGS = {
    "en": {
        "setting_added": "“{item}” has a setting that this recipe adds and that nothing checked: "
                         "{settings}.",
        "preparation_shortened": "This recipe shortens “{item}” to {minutes} min; "
                                 "{workflow_minutes} min are usual.",
        "recipe_from_other_version": "The recipe was made for version {recipe_version} of the "
                                     "instructions, and the steps are those of {plan_version}.",
        "workflow_changed": "The recipe was written for version {recipe_version} of the "
                            "instructions, which has another process than version "
                            "{plan_version}, the one the steps are from.",
    },
    "de": {
        "setting_added": "„{item}“ hat eine Einstellung, die dieses Rezept hinzufügt und die "
                         "nichts geprüft hat: {settings}.",
        "preparation_shortened": "Dieses Rezept kürzt „{item}“ auf {minutes} min; üblich sind "
                                 "{workflow_minutes} min.",
        "recipe_from_other_version": "Das Rezept wurde für Version {recipe_version} der "
                                     "Anleitung gemacht, die Schritte sind die von "
                                     "{plan_version}.",
        "workflow_changed": "Das Rezept wurde für Version {recipe_version} der Anleitung "
                            "geschrieben. Die hat einen anderen Ablauf als Version "
                            "{plan_version}, aus der die Schritte sind.",
    },
}

# ink is on paper, card, note and alarm; soft and link are on paper and card.
LIGHT = {"paper": "#faf6ef", "card": "#ffffff", "ink": "#2b241c", "soft": "#665a4b",
         "link": "#8a4510", "line": "#e0d5c4", "note": "#fbeecb", "alarm": "#fbe3dc"}
DARK = {"paper": "#1b1815", "card": "#26211d", "ink": "#f0e8dc", "soft": "#b9ab98",
        "link": "#f0b070", "line": "#453c33", "note": "#40341a", "alarm": "#4a2820"}


def _colours(palette: dict) -> str:
    return ":root{" + "".join(f"--{name}:{value};" for name, value in palette.items()) + "}"


_STYLE = f"""{_colours(LIGHT)}
@media screen and (prefers-color-scheme: dark) {{{_colours(DARK)}}}
""" + """
* { box-sizing: border-box; }
html { color-scheme: light dark; -webkit-text-size-adjust: 100%; }
body { margin: 0; background: var(--paper); color: var(--ink);
  font: 1.0625rem/1.55 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  overflow-wrap: anywhere; }
main { max-width: 46rem; margin: 0 auto; padding: 1.25rem 1rem 3rem; }
h1, h2, h3, h4 { line-height: 1.25; text-wrap: balance; }
h1 { font-size: 2rem; margin: 1rem 0 .5rem; }
h2 { font-size: 1.4rem; margin: 2.5rem 0 .75rem; }
h3 { font-size: 1rem; margin: 1.75rem 0 .5rem; color: var(--soft); }
h4 { font-size: 1.15rem; margin: 0 0 .5rem; }
p, ul, dl { margin: .5rem 0; }
ul { padding-left: 1.25rem; }
a { color: var(--link); }
.unseen { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
.goal { font-size: 1.15rem; }
.soft, figcaption { color: var(--soft); font-size: .9375rem; }
.note, .alarm { padding: .75rem 1rem; border-radius: .5rem; margin: 1rem 0; }
.note { background: var(--note); }
.alarm { background: var(--alarm); }
.note p, .alarm ul, .alarm h2 { margin: 0; }
.alarm h2 { font-size: 1.15rem; margin-bottom: .35rem; }
table { width: 100%; border-collapse: collapse; }
th, td { padding: .4rem .5rem .4rem 0; border-bottom: 1px solid var(--line); text-align: left;
  vertical-align: top; font-weight: normal; }
thead th { color: var(--soft); font-size: .9375rem; }
th + td, td + td, thead th + th { text-align: right; white-space: nowrap; padding-right: 0;
  padding-left: .75rem; font-variant-numeric: tabular-nums; }
tfoot th, tfoot td { font-weight: 600; border-bottom: 0; }
article { background: var(--card); border: 1px solid var(--line); border-radius: .75rem;
  padding: 1rem; margin: .75rem 0; }
article h3 { margin-top: 0; }
article > :last-child, .before > :last-child, div > figure:last-child { margin-bottom: 0; }
.before { border-left: .25rem solid var(--link); padding-left: .75rem; margin: 0 0 1rem; }
figure { margin: 1rem 0; }
img { display: block; max-width: 100%; height: auto; max-height: 32rem; border-radius: .5rem; }
figcaption { margin-top: .35rem; }
.several { display: grid; gap: 0 1rem;
  grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr)); }
@media print {
  @page { margin: 16mm; }
  html { font-size: 9.5pt; }
  body { background: none; }
  main { max-width: none; padding: 0; }
  h1:first-child { margin-top: 0; }
  h2, h3, h4, h2 + p { break-after: avoid; }
  tfoot { display: table-row-group; }  /* once, not at the end of each sheet */
  article, figure, table, ul, .note, .alarm { break-inside: avoid; }
  article { padding: .6rem .75rem; }
  img { max-height: 70mm; }
  article img { max-height: 50mm; }
}
"""
# The hash allows this one style and no other.
_POLICY = ("default-src 'none'; img-src data:; base-uri 'none'; form-action 'none'; style-src "
           f"'sha256-{base64.b64encode(hashlib.sha256(_STYLE.encode()).digest()).decode()}'")
_MIME = {"jpg": "jpeg", "png": "png", "webp": "webp"}  # everything else of a bundle is SVG


class _Html(export._Page):
    @staticmethod
    def escape(text) -> str:
        return html.escape(jsonio.visible(" ".join(str(text).split())))

    def address(self, url) -> str:
        """A link, but only to what the format allows as an address."""
        shown = self.text(url)
        if not (isinstance(url, str) and bundle._URL.fullmatch(url)):
            return shown
        return f'<a href="{shown}" rel="noopener noreferrer">{shown}</a>'


class _Recipe(sheet._Sheet):
    """A recipe in the words of a kitchen sheet, as HTML."""

    def __init__(self, page: _Html, parts: dict, shared: bool):
        super().__init__(page, parts)
        code = page.language.partition("-")[0]
        self.code = code if code in _WORDS else "en"
        self.words = self.words | _WORDS[self.code]
        self.warnings = self.warnings | _WARNINGS[self.code]
        self.shared, self.room = shared, MAX_BYTES
        self.credits = {}  # file -> what is said of it
        self.too_large = 0

    def strong(self, text: str) -> str:
        return f"<strong>{text}</strong>"

    def add(self, *lines):
        self.lines += lines

    def heading(self, word: str, **values):
        self.add(f"<h2>{self.say(word, **values)}</h2>")

    def items(self, values: list):
        if values:
            self.add("<ul>", *(f"<li>{value}</li>" for value in values), "</ul>")

    # --- pictures ----------------------------------------------------------------------

    def figures(self, shown: list):
        """``(body, alt, caption)`` of each; texts are escaped already."""
        several = ' class="several"' if len(shown) > 1 else ""
        if shown:
            self.add(f"<div{several}>")
        for body, alt, caption in shown:
            mime = _MIME.get(picture.kind(body), "svg+xml")
            said = f"<figcaption>{caption}</figcaption>" if caption else ""
            self.add(f'<figure><img alt="{alt}" src="data:image/{mime};base64,'
                     f'{base64.b64encode(body).decode()}">{said}</figure>')
        if shown:
            self.add("</div>")

    def pictures(self, listed: list, files: dict, note: str = ""):
        """Those of a bundle, as far as there is room; ``files`` are its contents."""
        shown = []
        for entry in listed:
            name = PurePosixPath(entry["file"]).as_posix()  # "./a//b" is the file a/b too
            body, alt = files[name], self.page.text(entry["alt"])
            if len(body) > self.room:
                self.too_large += 1
                self.add(f'<p class="soft">{self.say("too_large", alt=alt)}</p>')
                continue
            self.room -= len(body)
            caption = self.page.text(entry["caption"]) if "caption" in entry else ""
            shown.append((body, alt, ". ".join(filter(None, (caption, note)))))
            self.credits.setdefault(name, ", ".join((
                f"{caption or alt}: {self.page.text(entry['credit'])}",
                f"{self.words['licence']}: {self.page.text(entry['licence'])}",
                *([self.page.address(entry["source"])] if "source" in entry else []))))
        self.figures(shown)

    # --- the parts ---------------------------------------------------------------------

    def origin(self, made_from: dict | None) -> list:
        recipe, parts = self.plan["recipe"], self.plan
        word = "shipped"
        if is_personal(recipe["id"]):
            word = "own_shared" if self.shared else "own"
        lines = [self.say(word, bundle=self.page.text(parts["bundle"]["name"]),
                          version=self.page.text(recipe["bundle"]["version"]),
                          revision=self.number(recipe["revision"]))]
        if made_from:
            lines.append(self.say("made_from", title=self.page.text(made_from["title"]),
                                  revision=self.number(made_from["revision"])))
        if "reference" in parts:
            lines.append(self.say("adapted", source=self.page.reference(parts["reference"])))
        if "workflows" in parts:
            lines.append(f"{self.words['process']}: {self.page.text(parts['workflow']['title'])}")
        return lines

    def top(self, made_from: dict | None, baked: str):
        recipe = self.plan["recipe"]
        facts = [self.say("pieces", count=self.number(recipe["pieces"]["count"]),
                          mass=self.number(recipe["pieces"]["target_mass_g"]))
                 ] if recipe["pieces"] else []
        facts.append(self.whole())
        if not self.changed():
            facts += [f"{self.page.text(entry['title'])}: "
                      f"{self.value(entry['value'], entry.get('unit'))}"
                      for entry in plans.assumptions(recipe, self.page.language)]
        self.add(f"<h1>{self.page.text(recipe['title'])}</h1>",
                 f'<p class="goal">{self.page.text(recipe["goal"])}</p>',
                 *([f"<p>{self.words['steps_count']}</p>"] if self.changed() else []),
                 f'<div class="note"><p>{self.strong(self.words[recipe["status"]])}</p>',
                 f"<p>{self.words['no_plan']}</p>", *([f"<p>{baked}</p>"] if baked else []),
                 "</div>", '<div class="soft">')
        self.items(self.origin(made_from))
        self.add("</div>")
        self.items(facts)

    def ingredients(self):
        computed = self.plan["computed"]
        shares = computed.get("bakers_percentages", {})
        self.heading("ingredients")

        def row(name, mass, share):
            percent = "" if share is None else f"{self.percent(share)} %"
            self.add(f'<tr><th scope="row">{name}</th><td>{self.number(mass)} g</td>'
                     + (f"<td>{percent}</td>" if shares else "") + "</tr>")

        self.add(f'<table><thead><tr><th scope="col">'
                 f'<span class="unseen">{self.words["ingredients"]}</span></th>'
                 f'<th scope="col">{self.words["grams"]}</th>'
                 + (f'<th scope="col">{self.words["percent_short"]}</th>' if shares else "")
                 + "</tr></thead><tbody>")
        for item in self.plan["recipe"]["ingredients"]:
            marks = [self.words["optional"]] * item["optional"] + [
                self.words["extra"]] * (not calc.counts(item))
            row(self.page.text(item["name"]) + (
                f' <span class="soft">({", ".join(marks)})</span>' if marks else ""),
                item["mass_g"], shares.get(item["id"]))
        self.add("</tbody><tfoot>")
        row(self.words["total"], computed["total_g"], None)
        if schema.is_number(computed.get("hydration_percent")):
            row(self.words["water" + self.counted], computed["water_g"],
                computed["hydration_percent"])
        self.add("</tfoot></table>")
        if shares:
            self.add(f'<p class="soft">{self.words["percent" + self.counted]}</p>')

    def things(self):
        needed, helpful = self.needed()
        if needed or helpful:
            self.heading("things")
            self.items([self.thing(name) for name in needed] + (
                [f"{self.words['if_there']}: {', '.join(map(self.thing, helpful))}"]
                if helpful else []))

    def safety(self):
        self.add(f'<section class="alarm"><h2>{self.words["emergency"]}</h2>')
        self.items(self.emergency())
        self.add("</section>")

    def told(self, item: dict, pictures: dict, files: dict, lines: list):
        """What a step and a preparation have both."""
        if item.get("instruction") is not None:
            self.add(f"<p>{self.page.text(item['instruction'])}</p>")
        self.items(lines + self.set_to(item["settings"]))
        if item.get("readiness"):
            self.add(f"<p>{self.strong(self.words['ready'] + ':')}</p>")
            self.items([self.page.text(sign) for sign in item["readiness"]])
        self.pictures(pictures.get(item["id"], []), files)

    def steps(self, pictures: dict, files: dict):
        self.heading("steps")
        self.add(f"<p>{self.words['signs']}</p>")
        for phase in self.plan["phases"]:
            steps = [step for step in self.plan["steps"] if step["phase"] == phase["id"]]
            if steps:
                self.add(f"<h3>{self.page.text(phase['title'])}</h3>")
            for step in steps:
                optional = f" ({self.words['optional']})" if step["optional"] else ""
                self.add(f"<article><h4>{self.numbers[step['id']]}. "
                         f"{self.page.text(step['title'])}{optional}</h4>")
                for item in self.starting(step):
                    self.add(f'<div class="before"><p>{self.begins(item)}</p>')
                    self.told(item, pictures, files, [])
                    self.add("</div>")
                self.told(step, pictures, files, [self.takes(step)])
                self.add("</article>")

    def bakes(self, bakes: list, hidden: int):
        self.heading("bakes_shared" if self.shared else "bakes")
        if any(bake["shown"] for bake in bakes):
            self.add(f"<p>{self.words['apart']}</p>")
        for bake in bakes:
            day = self.day(bake)
            title = self.say("bake", day=day, revision=self.number(bake["revision"]))
            self.add(f"<article><h3>{title}</h3>")
            # The goal may be one of an older revision, which the person has changed since: only
            # their own page may fall back to it.
            target = bake["target"] or (None if self.shared else bake["goal"])
            self.items(([f"{self.words['target']}: {self.page.text(target)}"] if target else [])
                       + self.ratings(bake))
            self.figures([(body, self.say("photo", number=number, day=day), "")
                          for number, body in enumerate(bake["shown"], 1)])
            self.add(*(f'<p class="soft">{self.say("heic", start=self.page.text(name[:12]))}</p>'
                       for name in bake["heic"]), "</article>")
        if hidden:
            self.add(f'<p class="soft">{self.say("more_photos", count=hidden)}</p>')

    def day(self, bake: dict) -> str:
        day = self.page.text(bake["day"])
        return day if bake["known"] else self.say("recorded", day=day)

    def ratings(self, bake: dict) -> list:
        """What the person answered, in the order and with the titles of the bundle."""
        if bake["evaluation"] is None:
            return []
        titles = {}
        with contextlib.suppress(DoughjoError):  # more fields than a form can have
            titles = {".".join(field["path"]): field for field in reviews._Form(
                bake["schema"], self.page.language).all()}
        given = history._leaves(bake["evaluation"])
        lines = []
        for key in dict.fromkeys((*titles, *sorted(given))):
            value, field = given.get(key), titles.get(key, {})
            if value in (None, "", [], {}) or is_unknown(value):
                continue
            shown = ", ".join(map(self.page.text, value)) if isinstance(value, list) else (
                self.value(value) if schema.is_number(value) else self.page.text(value))
            if schema.is_number(value) and schema.is_number(field.get("maximum")):
                shown = self.say("of_most", value=shown, most=self.number(field["maximum"]))
            title = self.page.text(field["title"]) if field else self.spoken(
                key.rpartition(".")[2])
            lines.append(f"{title}: {shown}")
        return lines

    def texts(self, word: str, values: list, **said):
        if values:
            self.heading(word, **said)
            self.items(values)

    def whole_page(self) -> bytes:
        title = self.page.text(self.plan["recipe"]["title"])
        return "\n".join((
            f'<!doctype html>\n<html lang="{self.code}">\n<head>\n<meta charset="utf-8">',
            f'<meta http-equiv="Content-Security-Policy" content="{_POLICY}">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            f"<title>{title}</title>\n<style>{_STYLE}</style>\n</head>\n<body>\n<main>",
            *self.lines, "</main>\n</body>\n</html>\n")).encode("utf-8")


# --- what is put on a page -------------------------------------------------------------

def _origin(ws: Workspace, recipe: dict) -> dict | None:
    """The shipped recipe that a person's own was made from, over any number of steps."""
    seen = set()
    while is_personal(recipe["id"]):
        try:
            before = recipe.get("derived_from") or {
                "id": recipe["id"], "revision": recipe["parent_revision"]}
            place = before["id"], before["revision"]
            if None in place or place in seen:
                return None
            seen.add(place)
            recipe = workspaces.recipe_get(ws, *place, recipe["bundle"]["id"])
        except (DoughjoError, KeyError, TypeError, AttributeError):  # damaged, or gone
            return None
    return recipe


def _pictures_of(ws: Workspace, shipped: dict | None, loaded: bundle.Bundle) -> tuple:
    """``(pictures, files)`` of a shipped recipe: as the release in use has it, else its own."""
    def found(release):
        return next((r for r in release.recipes if shipped and (r["id"], r["revision"]) == (
            shipped["id"], shipped["revision"])), None)

    release, recipe = loaded, found(loaded)
    if shipped and recipe is None:
        try:
            release = workspaces.snapshot(ws, shipped["bundle"])
            recipe = found(release)
        except DoughjoError:  # not installed any more
            pass
    listed = (recipe or {}).get("pictures", [])
    return listed, bundle.contents(release) if listed else {}


def _bakes(ws: Workspace, recipe: dict, warnings: list) -> list:
    """Every finished bake of ``recipe`` in any of its revisions, the newest first."""
    found, damaged = runs.load_all(ws)
    if damaged:
        warnings.append(warning(
            "run_damaged", "these runs are damaged, so nobody can tell whether they are bakes of "
            f"this recipe: {', '.join(entry['run_id'] for entry in damaged)}",
            runs=[entry["run_id"] for entry in damaged]))
    bakes = []
    for run in reversed(found):
        made = run.plan["recipe"]
        if run.state["status"] != states.FINISHED or (made["bundle"]["id"], made["id"]) != (
                recipe["bundle"]["id"], recipe["id"]):
            continue
        said, number = {}, reviews.numbers(run)[-1:]
        try:
            said = reviews._read(ws, run, *number)["said"] if number else {}
        except DoughjoError as error:
            warnings.append(warning("review_damaged", f"{error.message}; the bake is shown "
                                    "without it", run=run.id))
        began = run.state["started"]["occurred_at"]
        target, rated = said.get("target"), said.get("evaluation")
        notes = [run.plan.get("note"), *(said.get("observations") or ()), *(
            record["data"].get("note") for record in run.records)]
        bakes.append({
            "known": began is not None, "day": (began or run.records[0]["recorded_at"])[:10],
            "revision": made["revision"], "schema": run.plan["evaluation_schema"],
            "target": None if is_unknown(target) else target, "goal": made["goal"],
            "said": bool(said), "evaluation": rated if isinstance(rated, dict) else None,
            "notes": sum(note is not None for note in notes),
            "photos": list(dict.fromkeys(str(r["data"]["attachment"]["file"])
                                         for r in run.records if "attachment" in r["data"])),
            "shown": [], "heic": []})
    return bakes


def _photos(ws: Workspace, bakes: list, room: int, shared: bool, warnings: list) -> int:
    """Put the newest photos into ``bakes``; the answer is how many are not shown."""
    left, over, lost, unclean, kept = MAX_PHOTOS, 0, [], [], []
    for bake in bakes:
        for name in reversed(bake["photos"]):
            if name.endswith(".heic"):
                (unclean if shared else bake["heic"]).append(name)
                continue
            if not left:
                over += 1
                continue
            try:
                with paths.contained(ws.root, f"attachments/{name}").open("rb") as stream:
                    body = stream.read(room + 1)
            except (DoughjoError, OSError):
                lost.append(name)
                continue
            if len(body) > room:
                over += 1
                continue
            clean = picture.without_metadata(body)
            if clean is None:
                whole = picture.is_whole(body)
                (lost if not whole else unclean if shared else kept).append(name)
                if shared or not whole:
                    continue
            body = clean or body
            left, room = left - 1, room - len(body)
            bake["shown"].insert(0, body)
    for code, names, said in (
            ("photo_missing", lost, "are gone or damaged, so they are left out"),
            ("photo_not_shown", [name for bake in bakes for name in bake["heic"]],
             "are in the format HEIC, which most browsers cannot show; the page says so"),
            ("photo_with_metadata", kept, "are on the page with their metadata, such as a place, "
             "which cannot be taken out of this kind of file: do not give the page away, make one "
             "with --share"),
            ("photo_not_cleaned", unclean, "may hold metadata such as a place, which cannot be "
             "taken out of this kind of file, so they are left out")):
        if names:
            warnings.append(warning(code, f"these photos {said}: {', '.join(names)}", files=names))
    if over:
        warnings.append(warning(
            "photos_left_out", f"a page has at most {MAX_PHOTOS} photos, and at most "
            f"{MAX_BYTES // 1024 ** 2} MiB of pictures in all. Not on it: {over}", count=over))
    return over + len(lost) + len(unclean)


def _left_out(**counts) -> list:
    return [{"what": what.replace("_", " "), "count": count}
            for what, count in counts.items() if count]


def make(ws: Workspace, recipe_id: str, revision: int | None = None, *,
         bundle_id: str | None = None, language: str | None = None, share: bool = False,
         with_bakes: bool = False, to=None, show: bool = False) -> dict:
    """Write the page of a recipe, and with ``show`` open it. Nothing else is stored."""
    if share and to is None:
        raise DoughjoError("usage", "a page to share needs --to, the file to write")
    if with_bakes and not share:
        raise DoughjoError("usage", "--with-bakes is for --share; your own page has them anyway")
    language = plans.language_of(ws, language)
    target = None if to is None else export.new_target(ws, to, "file")
    recipe = workspaces.recipe_get(ws, recipe_id, revision, bundle_id)
    parts, loaded, workflow = plans.worked_out(ws, recipe)
    findings = plans._findings(parts, None, language)
    warnings = [warning(f["code"], f["message"], **f["values"]) for f in findings]
    own, origin = is_personal(recipe["id"]), _origin(ws, recipe)
    if share and own:
        warnings.append(warning(
            "own_words", "this is a recipe of your own: everything you wrote in it, such as its "
            "goal, changes and sources, is on the page"))

    page = _Recipe(_Html(language), parts, share)
    with_own = with_bakes or not share
    said = []  # what there is to say about bakes that are not on the page
    bakes = _bakes(ws, recipe, warnings if with_own else said)
    listed, files = _pictures_of(ws, origin, loaded)
    page.pictures(listed, files, page.words["of_origin"] if own else "")
    page.top(origin if own else None, _baked(page, recipe, bakes) if with_own else "")
    if findings:
        page.texts("warnings", [page.warning(finding) for finding in findings])
    page.ingredients()
    page.things()
    page.safety()
    of_items = {item["id"]: item["pictures"] for item in (
        *workflow["steps"], *workflow["preparations"]) if item.get("pictures")}
    page.steps(of_items, bundle.contents(loaded) if of_items else {})
    hidden = 0
    if with_own and bakes:
        hidden = _photos(ws, bakes, page.room, share, warnings)
        page.bakes(bakes, hidden)
        if share and any(bake["said"] for bake in bakes):
            warnings.append(warning(
                "own_words_of_bakes", "what you said of your bakes, their target and rating, is on "
                "the page in your words"))
    parent = recipe["parent_revision"]
    page.texts("changes" if parent is None else "changes_since",
               [page.page.text(text) for text in recipe["changes"]], revision=parent)
    page.texts("sources", [page.page.text(text) for text in recipe["sources"]])
    page.texts("credits", list(page.credits.values()))
    if page.too_large:
        warnings.append(warning(
            "pictures_left_out", f"a page has at most {MAX_BYTES // 1024 ** 2} MiB of pictures. "
            f"Left out: {page.too_large}", count=page.too_large))

    left_out = _left_out(
        bakes=0 if with_own else len(bakes),
        photos=hidden if with_own else sum(len(bake["photos"]) for bake in bakes),
        ratings=0 if with_own else sum(bake["evaluation"] is not None for bake in bakes),
        free_notes=sum(bake["notes"] for bake in bakes) if share else 0,
        profile=int(share), pictures=page.too_large)
    written = _write(ws, recipe_id, target, page.whole_page())
    return {"file": written, "language": language, "opened": show and _opened(written),
            "recipe": {"bundle": recipe["bundle"]["id"], "id": recipe_id,
                       "revision": recipe["revision"], "status": recipe["status"],
                       "title": plans._text(recipe["title"], language)},
            "left_out": left_out, "warnings": warnings}


def _baked(page: _Recipe, recipe: dict, bakes: list) -> str:
    of_this = [bake for bake in bakes if bake["revision"] == recipe["revision"]]
    if not bakes:
        return page.words["never"]
    counted = of_this or bakes
    return page.say("baked" if of_this else "baked_before", count=len(counted),
                    day=page.day(counted[0]))


def _write(ws: Workspace, recipe_id: str, target: Path | None, body: bytes) -> str:
    """The path of the file: ``target``, which must be new, or the one kept for the recipe."""
    try:
        if target is None:
            with ws.lock():
                target = ws.directory("pages") / f"{recipe_id}.html"
                journal.write_bytes(target, body)
            return os.path.abspath(target)
        with target.open("xb") as stream:
            try:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException:
                target.unlink(missing_ok=True)
                raise
    except FileExistsError:
        raise DoughjoError("conflict", f"{target} exists already; name a new file") from None
    except OSError as error:
        raise DoughjoError("invalid", f"cannot write {target}: {error.strerror}") from None
    return os.path.abspath(target)


def _opened(path: str) -> bool:
    """Whether a browser was asked to show the file, as far as that can be told."""
    program = "open" if sys.platform == "darwin" else "xdg-open"
    if program == "xdg-open" and not (
            os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False  # it would look for a browser that runs in a terminal
    nothing = subprocess.DEVNULL
    try:
        opening = subprocess.Popen([program, path], stdin=nothing, stdout=nothing,
                                   stderr=nothing, start_new_session=True)
        return opening.wait(_WAIT) == 0
    except subprocess.TimeoutExpired:  # it is the browser itself, and goes on
        return True
    except OSError:
        return False
