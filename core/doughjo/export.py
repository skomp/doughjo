"""Records written out as Markdown and JSON, into a new directory that the user names.

The export of a run leaves out what is about the person rather than the run: the profile, the
pictures and whatever was said in free words for it. It says in ``left_out`` what that was. The
recipe of the run stays as it is, a personal one too, for without it the run says nothing.
A recipe, a review and a profile are exported whole, since they are what was asked for by name.
A plan keeps what its overrides say, for they are what has to be done, and its warnings, which may
name a rating from the profile; the profile, its note and the words of the approval are left out.
Text from people and bundles is written so that Markdown shows it and does nothing with it.
"""

import os
import re
import shutil
import tempfile
from pathlib import Path

from . import journal, jsonio, paths, plan as plans, review as reviews, run as runs
from . import calc, schema, sheet, state as states, workspace as workspaces
from .errors import DoughjoError
from .workspace import Workspace, is_unknown

KINDS = ("recipe", "plan", "run", "review", "profile")
FORMAT = 1

# --- Markdown --------------------------------------------------------------------------

# Entities, for what could open a tag or a link: they mean the character in every place, while
# a backslash is no help in front of HTML.
_ACTIVE = str.maketrans({char: f"\\{char}" for char in "\\`*_[]|~#!$"}
                        | {"&": "&amp;", "<": "&lt;", ">": "&gt;", "@": "&#64;"})
# What makes a list or a heading, but only where a line or a list item begins.
_AT_THE_START = re.compile(r"^([-+=]|\d+(?=[.)]))")
# Many readers make links of these without any markup.
_AUTOLINK = re.compile(r"(?i):(?=//)|(?<=www)\.")


def escape(text: str) -> str:
    """``text`` in one line, as Markdown that shows just these characters."""
    line = jsonio.visible(" ".join(str(text).split()))
    line = _AT_THE_START.sub(lambda m: m[1] + "\\" if m[1].isdigit() else "\\" + m[1],
                             line.translate(_ACTIVE))
    return _AUTOLINK.sub(lambda m: f"&#{ord(m[0])};", line)


_WORDS = {
    "en": {},
    "de": {
        "Recipe": "Rezept", "Goal": "Ziel", "Hypothesis": "Hypothese", "Hypotheses": "Hypothesen",
        "Changes": "Änderungen", "Ingredients": "Zutaten", "Pieces": "Stücke",
        "Settings of steps": "Vorgaben für Schritte", "Sources": "Quellen", "Run": "Durchgang",
        "Status": "Status", "Started": "Begonnen", "Steps": "Schritte", "planned": "geplant",
        "actual": "tatsächlich", "Records": "Aufzeichnungen", "Left out": "Weggelassen",
        "Review": "Auswertung", "Evaluation": "Bewertung", "Cooling, minutes": "Abkühlen, Minuten",
        "Observations": "Beobachtungen", "Next experiment": "Nächster Versuch",
        "Bake loss, percent": "Backverlust, Prozent", "Profile": "Profil", "unknown": "unbekannt",
        "Plan and actual": "Plan und Verlauf", "Revision": "Revision", "Bundle": "Bundle",
        "min": "min", "yes": "ja", "no": "nein", "optional": "optional", "support": "dafür spricht",
        "alternatives": "andere Erklärungen", "nothing": "nichts", "Note": "Notiz",
        "Process": "Ablauf", "Based on": "Beruht auf", "read on": "gelesen am",
        "extra, not counted in the total": "extra, zählt nicht zur Gesamtmenge",
    },
}


class _Page:
    escape = staticmethod(escape)

    def __init__(self, language: str):
        self.language = language
        self.words = _WORDS.get(language.partition("-")[0], {})
        self.lines = []

    def word(self, word: str) -> str:
        return self.words.get(word, word)

    def text(self, value) -> str:
        """Any value as escaped text; a language map in the language of the page."""
        if is_unknown(value):
            return f"{self.word('unknown')} ({self.escape(value['unknown_reason'])})"
        if value is None:
            return self.word("unknown")
        if isinstance(value, bool):
            return self.word("yes" if value else "no")
        if schema.is_number(value):
            return self.escape(plans._number(value))
        if isinstance(value, dict) and isinstance(value.get("en"), str):
            value = plans._text(value, self.language)
        return self.escape(value if isinstance(value, str) else jsonio.dumps(value))

    def address(self, url: str) -> str:
        return self.text(url)

    def reference(self, reference: dict) -> str:
        """What a recipe is based on, in one line."""
        where = ", ".join((self.address if key == "url" else self.text)(reference[key])
                          for key in ("publisher", "source", "url") if key in reference)
        return (f"{self.text(reference['title'])} ({where}), {self.word('read on')} "
                f"{self.text(reference['read_on'])}")

    def origin(self, record: dict):
        """The workflow and the source that the recipe of ``record`` names, if it does."""
        recipe, reference = record["recipe"], record.get("reference")
        if "workflow" in recipe:
            known = record.get("workflow")
            self.item(self.word("Process"), known["title"] if known else recipe["workflow"])
        if "based_on" in recipe:
            self.lines.append(f"- {self.word('Based on')}: " + (
                self.reference(reference) if reference else self.text(recipe["based_on"])))

    def heading(self, level: int, word: str, value=None):
        shown = self.word(word) + ("" if value is None else f": {self.text(value)}")
        self.lines += ["", f"{'#' * level} {shown}", ""]

    def item(self, name: str, value, depth: int = 0):
        """``- name: value``, with a list below it for an object."""
        nested = (isinstance(value, dict) and value and not is_unknown(value)
                  and not isinstance(value.get("en"), str))
        self.lines.append(f"{'  ' * depth}- {name}:" + ("" if nested else f" {self.text(value)}"))
        if nested:
            for key, inner in value.items():
                self.item(escape(key), inner, depth + 1)

    def items(self, values: list):
        self.lines += [f"- {self.text(value)}" for value in values]

    def body(self) -> bytes:
        return ("\n".join(self.lines).strip("\n") + "\n").encode("utf-8")


def _recipe_part(page: _Page, recipe: dict, percentages: dict) -> None:
    page.heading(2, "Ingredients")
    for item in recipe["ingredients"]:
        share = percentages.get(item["id"])
        page.lines.append(
            f"- {page.text(item['name'])}: {page.text(item['mass_g'])} g"
            + ("" if share is None else f" ({escape(plans.percent(share))} %)")
            + (f", {page.word('optional')}" if item["optional"] else "")
            + ("" if calc.counts(item) else f", {page.word('extra, not counted in the total')}"))
    if recipe["pieces"]:
        page.lines.append(f"- {page.word('Pieces')}: {page.text(recipe['pieces']['count'])} × "
                          f"{page.text(recipe['pieces']['target_mass_g'])} g")


def _recipe_page(page: _Page, record: dict) -> None:
    recipe = record["recipe"]
    page.heading(1, "Recipe", recipe["title"])
    page.item("ID", f"{recipe['id']}")
    page.item(page.word("Revision"), recipe["revision"])
    page.item(page.word("Bundle"), f"{recipe['bundle']['id']} {recipe['bundle']['version']}")
    page.origin(record)
    page.item(page.word("Status"), recipe["status"])
    page.item(page.word("Goal"), recipe["goal"])
    if recipe["hypothesis"] is not None:
        page.item(page.word("Hypothesis"), recipe["hypothesis"])
    _recipe_part(page, recipe, record["bakers_percentages"])
    for name, key in (("Changes", "changes"), ("Sources", "sources")):
        if recipe[key]:
            page.heading(2, name)
            page.items(recipe[key])
    if recipe["step_overrides"]:
        page.heading(2, "Settings of steps")
        for step_id, change in recipe["step_overrides"].items():
            page.item(escape(step_id), change)


def _range(page: _Page, planned: dict | None) -> str:
    if planned is None:
        return page.word("unknown")
    return f"{page.text(planned['min'])}–{page.text(planned['max'])} {page.word('min')}"


def _comparison_part(page: _Page, comparison: dict, titles: dict) -> None:
    page.heading(2, "Plan and actual")
    for number, step in enumerate(comparison["steps"], 1):
        minutes = step["actual"]["minutes"]
        actual = page.word("unknown") if minutes is None else (
            f"{page.text(minutes)} {page.word('min')}")
        page.lines.append(
            f"{number}. {page.text(titles[step['step_id']])}: {escape(step['status'])}, "
            f"{page.word('actual')} {actual}, {page.word('planned')} "
            f"{_range(page, step['planned_minutes'])}")


def _run_page(page: _Page, record: dict) -> None:
    recipe = record["recipe"]
    page.heading(1, "Run", record["run_id"])
    page.item(page.word("Recipe"), recipe["title"])
    page.item(page.word("Bundle"), f"{record['bundle']['id']} {record['bundle']['version']}")
    page.origin(record)
    page.item(page.word("Status"), record["status"])
    page.item(page.word("Started"), record["started"]["occurred_at"])
    if record.get("note"):
        page.item(page.word("Note"), record["note"])
    _recipe_part(page, recipe, record["bakers_percentages"])
    _comparison_part(page, record["comparison"],
                     {step["id"]: step["title"] for step in record["steps"]})
    page.heading(2, "Records")
    for event in record["events"]:
        at = event["occurred_at"] or f"{page.word('unknown')}"
        page.item(f"{escape(at)}, {escape(event['type'])}, {escape(event['step_id'] or '-')}",
                  event["data"] or "-")
    page.heading(2, "Left out")
    page.items([f"{entry['what']} ({entry['count']})" for entry in record["left_out"]]
               or [page.word("nothing")])


def _review_page(page: _Page, record: dict) -> None:
    review, said = record["review"], record["review"]["said"]
    page.heading(1, "Review", review["run_id"])
    page.item(page.word("Goal"), said["target"])
    page.item(page.word("Cooling, minutes"), said["cooling_minutes"])
    loss = review["bake_loss"]["percent"]
    page.item(page.word("Bake loss, percent"), None if loss is None else plans.percent(loss))
    page.item(page.word("Evaluation"), said["evaluation"])
    _comparison_part(page, review["comparison"], record["step_titles"])
    if said["observations"]:
        page.heading(2, "Observations")
        page.items(said["observations"])
    if said["hypotheses"]:
        page.heading(2, "Hypotheses")
        for entry in said["hypotheses"]:
            page.lines.append(f"- {page.text(entry['statement'])} ({entry['confidence']})")
            for key in ("support", "alternatives"):
                page.lines += [f"  - {page.word(key)}: {page.text(text)}" for text in entry[key]]
    if said["next_experiment"]:
        page.heading(2, "Next experiment")
        for key, value in said["next_experiment"].items():
            page.item(escape(key), value)


def _profile_page(page: _Page, record: dict) -> None:
    page.heading(1, "Profile")
    page.item(page.word("Revision"), record["profile"]["revision"])
    for key, value in record["profile"]["data"].items():
        page.item(escape(key), value)


# --- what is written out ---------------------------------------------------------------

# What the export of a run may hold without anyone's free words. What is not named here is left
# out, so that something new is not let through by mistake.
_OF_A_RECIPE = ("schema_version", "id", "revision", "parent_revision", "derived_from", "bundle",
                "title", "goal", "status", "hypothesis", "changes", "ingredients", "pieces",
                "formula", "formula_titles", "step_overrides", "sources", "workflow", "based_on")
_OF_AN_ITEM = ("id", "phase", "operation", "title", "duration_minutes", "start_at", "before_step",
               "passive", "optional", "readiness", "check_in", "measurements", "equipment",
               "optional_equipment")  # and, looked at one by one, instruction and settings
_OF_AN_EVENT = ("id", "seq", "type", "recorded_at", "occurred_at", "time_precision", "step_id",
                "late", "after_run", "time_given", "batch")
_OF_AN_APPROVAL = ("plan_id", "revision", "plan_digest", "approved_at")
_OF_A_MOMENT = ("occurred_at", "time_precision", "time_given")
_OF_DATA = {  # by type; changes, times, approval and observations are looked at one by one
    "step_completed": ("basis",), "preparation_started": ("preparation_id",),
    "preparation_done": ("preparation_id",), "deviation_approved": ("proposal_id",),
    "deviation_rejected": ("proposal_id",),
}


class _WithoutWords:
    """Parts of a run without free words; ``words`` counts those that were left out."""

    def __init__(self, plan: dict):
        self.plan, self.words = plan, 0

    def only(self, value: dict, allowed: tuple) -> dict:
        # Where nobody said anything, nothing is left out.
        self.words += sum(key not in allowed and not is_unknown(value[key]) for key in value)
        return {key: value[key] for key in value if key in allowed}

    def item(self, item: dict) -> dict:
        """A step or preparation; the recipe's words for those an override of the plan gave."""
        given = self.plan["overrides"].get(item["id"], {})
        recipe = self.plan["recipe"]["step_overrides"].get(item["id"], {})
        kept = {key: item[key] for key in item if key in _OF_AN_ITEM}
        texts = {key: value for key, value in given.get("settings", {}).items()
                 if isinstance(value, str)}
        kept["settings"] = self.replaced(item["settings"], texts, recipe.get("settings", {}))
        told = {key: item[key] for key in ("instruction",) if key in item}
        kept |= self.replaced(told, {key: given[key] for key in told if key in given}, recipe)
        self.words += len(set(item) - set(_OF_AN_ITEM) - {"instruction", "settings"})
        return kept

    def replaced(self, values: dict, given: dict, original: dict) -> dict:
        """``values`` with those of ``given`` as in ``original``, or left out."""
        kept = {}
        for key, value in values.items():
            if key not in given or value == original.get(key):
                kept[key] = value
                continue
            self.words += 1
            if key in original:
                kept[key] = original[key]
        return kept

    def change(self, change: dict) -> dict:
        kept = {key: change[key] for key in ("step_id", "field")}
        to = change["to"]
        if change["field"] == "duration_minutes" or isinstance(to, bool) or schema.is_number(to):
            kept["to"] = to
        else:
            self.words += 1
        return kept

    def event(self, record: dict) -> dict:
        kept = self.only(record, (*_OF_AN_EVENT, "data"))
        return {**kept, "data": self.data(record["type"], record["data"])}

    def data(self, kind: str, data: dict) -> dict:
        if kind == "observation":
            data = {key: value for key, value in data.items() if key != "attachment"}
            allowed = ("corrects",)
            if data["kind"] in self.plan["measurements"]:
                allowed = ("corrects", "kind", "value", "unit")
            elif data["kind"] in ("correction", "photo"):
                allowed = ("corrects", "kind")
            return self.only(data, allowed)
        looked_at = {}
        if "changes" in data:
            looked_at["changes"] = [self.change(change) for change in data["changes"]]
        if "times" in data:
            looked_at["times"] = {step_id: self.only(value, _OF_A_MOMENT)
                                  for step_id, value in data["times"].items()}
        if "heat" in data:  # an id of the plan and a number
            looked_at["heat"] = data["heat"]
        if "approval" in data:
            looked_at["approval"] = self.only(data["approval"], _OF_AN_APPROVAL)
        rest = {key: value for key, value in data.items() if key not in looked_at}
        return self.only(rest, _OF_DATA.get(kind, ())) | looked_at


def _origin(recipe: dict, workflow: dict, found: dict) -> dict:
    """The titles behind the ids in ``recipe``; nothing for one that names no workflow."""
    return {**({"workflow": {key: workflow[key] for key in ("id", "title")}}
               if "workflow" in recipe else {}),
            **({"reference": found["reference"]} if "reference" in found else {})}


def _of_run(ws: Workspace, run_id: str, personal: bool) -> tuple:
    run = runs.load(ws, run_id)
    plan, events, left_out = run.plan, run.records, []
    recipe, steps, preparations = plan["recipe"], plan["steps"], plan["preparations"]
    comparison = reviews.comparison(run)
    pictures = [r["data"]["attachment"]["file"] for r in events if "attachment" in r["data"]]
    if not personal:
        clean = _WithoutWords(plan)
        recipe = clean.only(recipe, _OF_A_RECIPE)
        steps, preparations = ([clean.item(item) for item in items]
                               for items in (steps, preparations))
        events = [clean.event(record) for record in events]
        words = clean.words + (plan["note"] is not None)
        for deviation in comparison["deviations"]:  # counted with the events already
            deviation["changes"] = [clean.change(change) for change in deviation["changes"]]
        left_out = [{"what": what, "count": count} for what, count in (
            ("profile", 1), ("attachments", len(pictures)), ("free notes", words)) if count]
        pictures = []
    record = {
        "run_id": run_id, "status": run.state["status"],
        "bundle": {key: plan["bundle"][key] for key in ("id", "version", "digest", "name")},
        "started": states.moment(run.state["started"]),
        "ended": run.state["ended"] and states.moment(run.state["ended"]),
        "recipe": recipe, **_origin(recipe, plan["workflow"], plan),
        "steps": steps, "preparations": preparations,
        "bakers_percentages": plan["computed"].get("bakers_percentages", {}),
        **({"profile": plan["profile"], "note": plan["note"]} if personal else {}),
        "events": events, "comparison": comparison, "left_out": left_out}
    return f"run-{run_id}", record, _run_page, pictures


def _of_plan(ws: Workspace, plan_id: str, revision: int | None, personal: bool,
             language: str) -> tuple:
    stored = plans.get(ws, plan_id, revision)
    plan, approval, left_out = stored["plan"], stored["approval"], []
    # With the equipment of today, and checked to be what was planned.
    findings = plans.validate(ws, plan_id, plan["revision"], language)["findings"]
    if not personal:
        words = (plan["note"] is not None) + (approval is not None)
        left_out = [{"what": "profile", "count": 1}] + (
            [{"what": "free notes", "count": words}] if words else [])
        plan = {key: value for key, value in plan.items() if key not in ("profile", "note")}
        approval = approval and {key: approval[key] for key in _OF_AN_APPROVAL}
    return (f"{plan_id}-{plan['revision']}",
            {"plan": plan, "approval": approval, "findings": findings, "left_out": left_out},
            sheet.fill, [])


def _of_recipe(ws: Workspace, recipe_id: str) -> tuple:
    recipe = workspaces.recipe_get(ws, recipe_id)
    percentages = {}
    if any(i["role"] == "flour" and i["mass_g"] > 0 and calc.counts(i)
           for i in recipe["ingredients"]):
        percentages = calc.bakers_percentages(recipe["ingredients"])["percentages"]
    origin = {}
    if "workflow" in recipe:
        try:
            loaded = workspaces.snapshot(ws, recipe["bundle"])
            origin = _origin(recipe, loaded.workflows[recipe["workflow"]],
                             plans.reference_of(recipe, loaded))
        except DoughjoError:  # without its release the ids have to do
            pass
        except (KeyError, TypeError):
            raise DoughjoError("corrupt", f"revision {recipe['revision']} of the recipe "
                               f"{recipe_id!r} is damaged: its release has no such workflow or "
                               "reference") from None
    return (f"recipe-{recipe_id}-{recipe['revision']}",
            {"recipe": recipe, **origin, "bakers_percentages": percentages}, _recipe_page, [])


def _of_review(ws: Workspace, run_id: str) -> tuple:
    review = reviews.show(ws, run_id)
    review.pop("numbers")
    titles = {step["id"]: step["title"] for step in runs.load(ws, run_id).plan["steps"]}
    return (f"review-{run_id}-{review['number']}", {"review": review, "step_titles": titles},
            _review_page, [])


def new_target(ws: Workspace, destination, what: str) -> Path:
    """Where a person wants a copy: a name that is free, and not among the records."""
    target = Path(destination)
    if os.path.lexists(target):
        raise DoughjoError("conflict", f"{target} exists already; name a new {what}")
    if not target.parent.is_dir():
        raise DoughjoError("not_found", f"no such directory: {target.parent}")
    if target.parent.resolve().is_relative_to(ws.root.resolve()):
        raise DoughjoError("invalid", f"an export does not go into {ws.root}")
    return target


def export(ws: Workspace, kind: str, ids: list, destination, include_personal: bool = False,
           language: str | None = None, revision: int | None = None) -> dict:
    """Write each record named as ``.md`` and ``.json`` into the new directory ``destination``.

    It appears completely or not at all, and nothing that exists is written over.
    """
    if kind not in KINDS:
        raise DoughjoError("invalid", f"kind must be one of {', '.join(KINDS)}")
    if kind == "profile" and ids or kind != "profile" and not ids:
        raise DoughjoError("invalid", "a profile has no id" if ids else
                           f"name the {kind} to export")
    if revision is not None and kind != "plan":
        raise DoughjoError("invalid", "only of a plan is a revision exported")
    language = plans.language_of(ws, language)
    target = new_target(ws, destination, "directory")
    if kind == "profile":
        records = [("profile", {"profile": workspaces.profile_get(ws)}, _profile_page, [])]
    elif kind == "run":
        records = [_of_run(ws, ident, include_personal) for ident in dict.fromkeys(ids)]
    elif kind == "plan":
        records = [_of_plan(ws, ident, revision, include_personal, language)
                   for ident in dict.fromkeys(ids)]
    else:
        read = _of_recipe if kind == "recipe" else _of_review
        records = [read(ws, ident) for ident in dict.fromkeys(ids)]
    try:
        names = _write(ws, target, kind, records, language)
    except OSError as error:
        raise DoughjoError("invalid", f"cannot write {target}: {error.strerror}") from None
    return {"directory": str(target), "files": names,
            "left_out": [entry for _, record, _, _ in records
                         for entry in record.get("left_out", [])]}


def _write(ws: Workspace, target: Path, kind: str, records: list, language: str) -> list:
    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.new-", dir=target.parent))
    try:
        for name, record, fill, pictures in records:
            jsonio.write_atomic(staging / f"{name}.json", {
                "doughjo_export": FORMAT, "kind": kind, "exported_at": ws.now(), **record})
            page = _Page(language)
            fill(page, record)
            journal.write_bytes(staging / f"{name}.md", page.body())
            for picture in pictures:
                (staging / "attachments").mkdir(exist_ok=True)
                source = paths.contained(ws.root, f"attachments/{picture}")
                shutil.copyfile(source, staging / "attachments" / picture)
        names = sorted(p.relative_to(staging).as_posix() for p in staging.rglob("*")
                       if p.is_file())
        os.rename(staging, target)  # fails on anything but an empty directory made meanwhile
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    jsonio._sync_directory(target.parent)
    return names
