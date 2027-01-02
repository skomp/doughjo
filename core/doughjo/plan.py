"""Plans: a recipe, a workflow and a profile resolved into one record that stands on its own.

A plan is written once, as ``plans/<id>/<revision>.json``. An edit is a new revision, and
approval is of one revision, by the digest of what it holds. Everything a run needs is in
the plan, so it can be run after its bundle is gone.

A finding is ``{"level": "error" | "warning", "code", "message", "where", "values"}``, where
``where`` lists ids of steps and preparations, or a part of the recipe. An error blocks
approval. ``message`` is an English sentence, and ``values`` holds what it names, as data:
``item`` (the equipment, step or preparation), ``rating`` and ``temperature`` in °C, ``step``,
``minutes`` and so on.
The functions that make findings read resolved steps and preparations: the workflow's, with
overrides merged in and the defaults filled in.

A command answers with ``view``, the part of a plan a person needs, in one language.
"""

import contextlib
import json
import uuid
from decimal import ROUND_HALF_UP, Decimal

from . import bundle, calc, jsonio, paths, workspace as workspaces
from .errors import DoughjoError
from .workspace import Workspace, is_unknown, unknown

SCHEMA_VERSION = 1
_SHARE_LEFT_OVER = Decimal("0.05")  # more of the ingredients than this unused is said
# Findings about the overrides, which only the workflow they were applied to can show.
_FROM_THE_WORKFLOW = ("setting_added", "preparation_shortened")


def _finding(level: str, code: str, message: str, where: list, **values) -> dict:
    return {"level": level, "code": code, "message": message, "where": where,
            "values": {key: _plain(value) for key, value in values.items()}}


def _errors_first(findings: list) -> list:
    return sorted(findings, key=lambda f: f["level"] != "error")


def _decimal(value) -> Decimal:
    return Decimal(str(value))


def _number(value) -> str:
    """``value`` with every digit it has and no exponent."""
    text = f"{_decimal(value):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def percent(value) -> str:
    """``value`` as a reader needs it: one decimal, or two below 1. What would round to nothing
    keeps its digits.
    """
    exact = _decimal(value)
    shown = exact.quantize(Decimal("0.01" if abs(exact) < 1 else "0.1"), ROUND_HALF_UP)
    return _number(shown if shown else exact)


def _plain(value):
    """A sum as the JSON number it is."""
    if not isinstance(value, Decimal):
        return value
    return int(value) if value == value.to_integral_value() else float(value)


def _text(value, language: str):
    """A language map in ``language``, else in English; a plain text as it is."""
    if not isinstance(value, dict):
        return value
    return value.get(language) or value.get(language.partition("-")[0]) or value["en"]


def settings_in_words(plan: dict, settings: dict, language: str) -> dict:
    """``{setting: {title, value, unit?}}`` for each of ``settings`` that the bundle has a title
    for. A value it has none for, such as one from an override, stays as it is.
    """
    shown = {}
    for key, value in settings.items():
        declared = plan.get("settings", {}).get(key)  # a plan from before has no such map
        if declared is None:
            continue
        said = declared.get("values", {}).get(value) if isinstance(value, str) else None
        shown[key] = {"title": _text(declared["title"], language),
                      "value": value if said is None else _text(said, language)}
        unit = "C" if key == "temperature_c" else declared.get("unit")
        if unit is not None:
            shown[key]["unit"] = unit
    return shown


def assumptions(recipe: dict, language: str) -> list:
    """What the formula of a recipe says, where the recipe has a title for it."""
    return [{"key": key, "title": _text(entry["title"], language),
             "value": recipe["formula"][key],
             **({"unit": entry["unit"]} if "unit" in entry else {})}
            for key, entry in recipe.get("formula_titles", {}).items()]


# --- resolving -------------------------------------------------------------------------

_DEFAULTS = {"equipment": [], "optional_equipment": [], "settings": {}}
_STEP_DEFAULTS = {**_DEFAULTS, "passive": False, "optional": False, "readiness": [],
                  "measurements": []}


def _duration(value) -> dict | None:
    if value is None:
        return None
    return {"earliest": value["min"], **value}


def _resolve(items: list, defaults: dict, changes: list) -> list:
    """The steps or preparations with each override in ``changes`` applied, in order. Their
    pictures stay in the bundle.
    """
    resolved = []
    for item in items:
        merged = {key: type(value)(value) for key, value in defaults.items()} | item
        merged.pop("pictures", None)
        for overrides in changes:
            change = overrides.get(item["id"], {})
            if "settings" in change:
                merged["settings"] = merged["settings"] | change["settings"]
            for key in ("instruction", "duration_minutes", "start_at"):
                if key in change:
                    merged[key] = change[key]
        resolved.append(merged)
    return resolved


# --- schedule --------------------------------------------------------------------------

def _offsets(steps: list) -> dict:
    """When each step starts, in minutes after the start of the first, as exact sums.

    A step without a duration adds nothing, and everything after it is only a lower bound.
    At the earliest, an optional step is left out.
    """
    starts, lower = {}, False
    earliest = usual_min = usual_max = Decimal(0)
    for step in steps:
        starts[step["id"]] = {"earliest": earliest, "usual_min": usual_min,
                              "usual_max": usual_max, "lower_bound": lower}
        duration = step["duration_minutes"]
        if duration is None:
            lower = True
            continue
        earliest += 0 if step["optional"] else _decimal(duration["earliest"])
        usual_min += _decimal(duration["min"])
        usual_max += _decimal(duration["max"])
    starts[None] = {"earliest": earliest, "usual_min": usual_min, "usual_max": usual_max,
                    "lower_bound": lower}  # the end of the last step
    return starts


def schedule(steps: list, preparations: list) -> dict:
    """The earliest and usual start of every step and preparation, and of the end."""
    starts = _offsets(steps)
    total = starts.pop(None)
    entries = [{"id": ident, "kind": "step", **start} for ident, start in starts.items()]
    for preparation in preparations:
        start = starts[preparation["start_at"]["step"]]
        offset = _decimal(preparation["start_at"]["offset_minutes"])
        entries.append({
            "id": preparation["id"], "kind": "preparation",
            **{key: start[key] + offset for key in ("earliest", "usual_min", "usual_max")},
            "lower_bound": start["lower_bound"]})
    return {"entries": [{key: _plain(v) for key, v in entry.items()} for entry in entries],
            "total": {key: _plain(v) for key, v in total.items()},
            "steps_without_duration": [s["id"] for s in steps if s["duration_minutes"] is None]}


# --- findings --------------------------------------------------------------------------

def _heated(name: str, declared: dict) -> bool:
    return declared.get(name, {}).get("heated", True)


def _way_to_be_ready(starts: dict, steps: list, served: int, ident: str, needed,
                     overrides: dict) -> tuple:
    """``(sentence, start_at, overrides)``: what to do about a preparation that comes too late.

    ``start_at`` is the latest start that works at the earliest times, in whole minutes after
    a step; ``None`` if no step begins early enough. The ``overrides`` returned are those
    given with that start put in, since the overrides of a new revision replace the old ones.
    """
    order = [step["id"] for step in steps]
    latest = starts[order[served]]["earliest"] - needed
    before = [s for s in order[:served + 1] if starts[s]["earliest"] <= latest]
    if not before:
        return (f"No step is early enough for that, so the steps before {order[served]!r} "
                "would have to take longer", None, None)
    start_at = {"step": before[-1],
                "offset_minutes": int(latest - starts[before[-1]]["earliest"])}
    changes = overrides.get("step_overrides", {})
    overrides = {**overrides, "step_overrides": {
        **changes, ident: {**changes.get(ident, {}), "start_at": start_at}}}
    return ("Start it earlier, as these overrides do: "
            f"{json.dumps(overrides, ensure_ascii=False)}", start_at, overrides)


def timing_findings(steps: list, preparations: list, declared: dict | None = None,
                    overrides: dict | None = None) -> list:
    """Preparations that cannot be ready in time, or are not set as their step needs.

    ``overrides`` are those the plan was made with, as ``create`` takes them.
    """
    starts, declared = _offsets(steps), declared or {}
    order = [step["id"] for step in steps]
    findings = []
    for preparation in preparations:
        ident, needed = preparation["id"], preparation["duration_minutes"]
        first = order.index(preparation["start_at"]["step"])
        served = order.index(preparation["before_step"])
        available = (starts[order[served]]["earliest"] - starts[order[first]]["earliest"]
                     - _decimal(preparation["start_at"]["offset_minutes"]))
        if _decimal(needed) > available:
            # A step that may be left out cannot be counted on to give more time.
            if any(step["duration_minutes"] is None and not step["optional"]
                   for step in steps[first:served]):
                findings.append(_finding(
                    "warning", "preparation_timing_unknown",
                    f"{ident!r} takes {_number(needed)} minutes. Whether it is ready before "
                    f"{order[served]!r} cannot be told, because a step in between has no "
                    "duration", [ident], item=ident, step=order[served], minutes=needed))
            else:
                way, start_at, proposed = _way_to_be_ready(
                    starts, steps, served, ident, _decimal(needed), overrides or {})
                available = max(available, Decimal(0))
                findings.append(_finding(
                    "error", "preparation_too_late",
                    f"{ident!r} takes {_number(needed)} minutes, but {order[served]!r} can "
                    f"begin {_number(available)} minutes after it is started. {way}",
                    [ident], item=ident, step=order[served], minutes=needed,
                    available_minutes=available, start_at=start_at,
                    overrides=proposed))
        temperature = preparation["settings"].get("temperature_c")
        if temperature is None:
            continue
        shared = {name for name in preparation["equipment"] if _heated(name, declared)}
        # The first step from the one served on that uses the same things at a temperature.
        for step in steps[served:]:
            used = step["settings"].get("temperature_c")
            if used is None or not set(step["equipment"]) & shared:
                continue
            if used != temperature:
                findings.append(_finding(
                    "warning", "preparation_temperature_differs",
                    f"{ident!r} is set to {_number(temperature)} °C, but step {step['id']!r} "
                    f"uses {_number(used)} °C", [ident, step["id"]], item=ident,
                    temperature=temperature, step=step["id"], step_temperature=used))
            break
    return findings


def equipment_findings(steps: list, preparations: list, equipment: dict,
                       declared: dict | None = None, language: str = "en") -> list:
    """What is missing, unknown or too weak, with at most one finding of a kind per item.

    ``equipment`` is that of a profile and ``declared`` that of a workflow, which gives titles
    and says what is not heated. An optional item counts only if the profile has it. What is
    needed keeps its known rating even if the profile says it is not there: it may yet turn up.
    """
    declared = declared or {}
    uses = {}  # name: [needed by any, [(id, temperature or None)]]
    for item in (*steps, *preparations):
        temperature = item["settings"].get("temperature_c")
        for kind in ("equipment", "optional_equipment"):
            for name in item[kind]:
                use = uses.setdefault(name, [False, []])
                use[0] = use[0] or kind == "equipment"
                use[1].append((item["id"], temperature))
    findings = []
    for name, (needed, places) in uses.items():
        called = repr(_text(declared[name]["title"], language) if name in declared else name)
        facts = equipment.get(name, {})
        available = facts.get("available", unknown("not_asked"))
        rating = facts.get("max_temperature_c", unknown("not_asked"))
        everywhere = list(dict.fromkeys(ident for ident, _ in places))
        heated = [(ident, value) for ident, value in places
                  if value is not None and _heated(name, declared)]
        if available is False:
            if not needed:
                continue
            findings.append(_finding(
                "error", "equipment_unavailable",
                f"{called} is needed, and the profile says it is not there", everywhere,
                item=name))
        if needed and is_unknown(available):
            and_rating = heated and is_unknown(rating)
            findings.append(_finding(
                "warning", "equipment_unknown",
                f"it is not known whether you have {called}"
                + (", nor what temperature it can stand" if and_rating else ""), everywhere,
                item=name,
                **({"temperature": max(v for _, v in heated)} if heated else {})))
            if and_rating:
                continue
        if not _heated(name, declared):
            # The bundle's word against a figure of the person's own is said, not believed.
            hotter = [] if is_unknown(rating) else [
                (ident, value) for ident, value in places
                if value is not None and value > rating]
            if hotter:
                findings.append(_finding(
                    "warning", "rating_below_unheated",
                    f"you recorded {_number(rating)} °C for {called}, and this plan uses it at "
                    f"up to {_number(max(v for _, v in hotter))} °C; the bundle says it does "
                    "not get that hot", [ident for ident, _ in hotter], item=name,
                    rating=rating, temperature=max(v for _, v in hotter)))
        if not heated:
            continue
        if is_unknown(rating):
            if available is True:
                findings.append(_finding(
                    "warning", "rating_unknown",
                    f"It is not known how hot {called} may get. Look at the manual or the "
                    "label, and record it.", [ident for ident, _ in heated], item=name,
                    temperature=max(v for _, v in heated)))
            continue
        too_hot = [(ident, value) for ident, value in heated if value > rating]
        if too_hot:
            way_out = ("" if needed else "; it is optional, and is left out if the profile "
                       "says it is not there")
            findings.append(_finding(
                "error", "temperature_exceeds_rating",
                f"{called} can stand {_number(rating)} °C, and this plan uses it at up to "
                f"{_number(max(v for _, v in too_hot))} °C{way_out}",
                [ident for ident, _ in too_hot], item=name, rating=rating,
                temperature=max(v for _, v in too_hot)))
    return _errors_first(findings)


def override_findings(workflow: dict, steps: list, preparations: list,
                      what: str = "an override", of: str = "the workflow") -> list:
    """What the overrides add to the workflow or take from it that nothing else checks.

    ``what`` made the change and ``of`` what, in the words of the messages.
    """
    original = {item["id"]: item for item in (*workflow["steps"], *workflow["preparations"])}
    findings = []
    for item in (*steps, *preparations):
        ident = item["id"]
        added = sorted(set(item["settings"]) - set(original[ident].get("settings", {})))
        if added:
            unchecked = [name for name in added if name != "temperature_c"]
            note = ""
            if unchecked:
                note = f". Nothing checks {'it' if unchecked == added else ', '.join(unchecked)}"
            findings.append(_finding(
                "warning", "setting_added",
                f"{what} gives {ident!r} a setting {of} does not have: "
                f"{', '.join(added)}{note}", [ident], item=ident, settings=added))
    for item in preparations:
        usual = original[item["id"]]["duration_minutes"]
        if item["duration_minutes"] < usual:
            findings.append(_finding(
                "warning", "preparation_shortened",
                f"{what} gives {item['id']!r} {_number(item['duration_minutes'])} minutes; "
                f"{of} says {_number(usual)}", [item["id"]], item=item["id"],
                minutes=item["duration_minutes"], workflow_minutes=usual))
    return findings


def _total(ingredients: list) -> Decimal:
    return sum((_decimal(i["mass_g"]) for i in ingredients if calc.counts(i)), Decimal(0))


def _computed(recipe: dict, formula: str) -> dict:
    ingredients, pieces = recipe["ingredients"], recipe["pieces"]
    computed = {"formula": formula, "total_g": float(_total(ingredients)), "pieces": None}
    if pieces:
        total = pieces["count"] * _decimal(pieces["target_mass_g"])
        computed["pieces"] = {**pieces, "total_g": float(total)}
    if formula == "bakers_percent":
        percentages = calc.bakers_percentages(ingredients)
        computed["flour_g"] = percentages["flour_g"]
        computed["bakers_percentages"] = percentages["percentages"]
        if any(i["role"] == "water" and calc.counts(i) for i in ingredients):
            water = calc.hydration(ingredients)
            computed["water_g"] = water["water_g"]
            computed["hydration_percent"] = water["percent"]
        else:
            computed["water_g"] = computed["hydration_percent"] = unknown("unavailable")
    return computed


def _piece_findings(recipe: dict) -> list:
    if not recipe["pieces"]:
        return []
    total = _total(recipe["ingredients"])
    count, mass = recipe["pieces"]["count"], recipe["pieces"]["target_mass_g"]
    wanted = count * _decimal(mass)
    said = (f"{count} pieces of {_number(mass)} g are {_number(wanted)} g, and the "
            f"ingredients {'' if all(map(calc.counts, recipe['ingredients'])) else 'that count '}"
            f"are {_number(total)} g")
    values = {"pieces": count, "piece_mass_g": mass, "pieces_total_g": wanted,
              "ingredients_total_g": total}
    if wanted > total:
        return [_finding("error", "pieces_exceed_total",
                         f"{said}: {_number(wanted - total)} g are missing", ["recipe.pieces"],
                         **values)]
    if total - wanted > total * _SHARE_LEFT_OVER:
        return [_finding("warning", "pieces_below_total",
                         f"{said}: {_number(total - wanted)} g are left over, more than 5%",
                         ["recipe.pieces"], **values)]
    return []


def _version_findings(plan: dict) -> list:
    """A person's own recipe that was made for another snapshot than the plan follows."""
    written, used = plan["recipe"]["bundle"], plan["bundle"]
    if (not workspaces.is_personal(plan["recipe"]["id"])
            or (written["version"], written["digest"]) == (used["version"], used["digest"])):
        return []
    return [_finding(
        "warning", "recipe_from_other_version",
        f"this recipe of yours was made for {used['id']} {written['version']} (digest "
        f"{written['digest'][:12]}), and this plan follows {used['version']} (digest "
        f"{used['digest'][:12]})", ["recipe.bundle"], item=plan["recipe"]["id"],
        recipe_version=written["version"], plan_version=used["version"])]


def _other_workflow(ws: Workspace, recipe: dict, workflow: dict) -> dict:
    """``{"recipe_workflow": id}`` if ``recipe`` names no workflow and its own release has
    another one than ``workflow``, else ``{}``. The same id with other steps is a correction.
    """
    try:
        before = workspaces.made_with(ws, recipe)
    except DoughjoError:  # not installed any more, so not known
        return {}
    return {} if before in (None, workflow["id"]) else {"recipe_workflow": before}


def _workflow_findings(plan: dict) -> list:
    """A recipe that names no workflow, planned with another one than it was written for."""
    if "recipe_workflow" not in plan:
        return []
    before, after = plan["recipe_workflow"], plan["workflow"]["id"]
    recipe, version = plan["recipe"], plan["bundle"]["version"]
    return [_finding(
        "warning", "workflow_changed",
        f"the recipe {recipe['id']!r} was written for the workflow {before!r} of "
        f"{recipe['bundle']['id']} {recipe['bundle']['version']}, and this plan follows "
        f"{after!r} of {version}: that is another process", ["recipe.bundle"],
        before=before, after=after, item=recipe["id"],
        recipe_version=recipe["bundle"]["version"], plan_version=version)]


def _reference_findings(plan: dict) -> list:
    """What a recipe says it is based on, where the release that the plan follows lacks it."""
    ident = plan["recipe"].get("based_on")
    if ident is None or "reference" in plan:
        return []
    version = plan["bundle"]["version"]
    return [_finding(
        "warning", "reference_missing", f"the recipe is based on the reference {ident!r}, and "
        f"{plan['bundle']['id']} {version} has none of that name", ["recipe.based_on"],
        reference=ident, plan_version=version)]


def reference_of(recipe: dict, loaded: bundle.Bundle) -> dict:
    """``{"reference": ...}`` with what ``loaded`` says of the source of ``recipe``, or ``{}``."""
    found = loaded.references.get(recipe.get("based_on"))
    return {} if found is None else {"reference": {
        key: found[key] for key in ("id", "title", "publisher", "source", "url", "read_on")
        if key in found}}


def _findings(plan: dict, equipment: dict | None, language: str = "en") -> list:
    """Every finding about ``plan`` with the equipment of a profile, or without one.

    Those of the overrides are the ones found when the plan was made.
    """
    steps, preparations = plan["steps"], plan["preparations"]
    declared = plan["equipment"]
    overrides = {"step_overrides": plan["overrides"]}
    if plan["note"] is not None:
        overrides["note"] = plan["note"]
    return _errors_first(
        _piece_findings(plan["recipe"])
        + timing_findings(steps, preparations, declared, overrides)
        + ([] if equipment is None else
           equipment_findings(steps, preparations, equipment, declared, language))
        + [f for f in plan["findings"] if f["code"] in _FROM_THE_WORKFLOW]
        + _version_findings(plan) + _workflow_findings(plan) + _reference_findings(plan))


@contextlib.contextmanager
def _reading(plan: dict):
    """A stored plan that nothing has vouched for may not be what it should."""
    try:
        yield
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        raise _damaged(plan["id"], plan["revision"]) from None


def _checked_findings(plan: dict, equipment: dict, workflow: dict | None,
                      language: str = "en") -> list:
    """``_findings`` of a stored plan whose totals and times are still those of its content.

    With the ``workflow`` it was made from, what its overrides changed is found again, not
    taken from the file.
    """
    with _reading(plan):
        recipe, used = plan["recipe"], plan["workflow"]["id"]
        whole = recipe.get("workflow", used) == used
        if "reference" in plan:
            ident, *_ = (plan["reference"][key] for key in (
                "id", "title", "publisher", "source", "read_on"))
            whole = whole and ident == recipe["based_on"]
        if not whole:
            raise _damaged(plan["id"], plan["revision"])
        if workflow is not None:
            plan = {**plan, "findings": override_findings(
                workflow, plan["steps"], plan["preparations"])}
        figures = (_computed(plan["recipe"], plan["workflow"]["formula"]),
                   schedule(plan["steps"], plan["preparations"]))
        if jsonio.dumps(figures) != jsonio.dumps((plan["computed"], plan["schedule"])):
            raise _damaged(plan["id"], plan["revision"])
        return _findings(plan, equipment, language)


def _workflow_of(ws: Workspace, plan: dict) -> dict:
    """The workflow of the snapshot ``plan`` was made from; ``not_found`` without it."""
    loaded = workspaces.snapshot(ws, plan["bundle"])
    with _reading(plan):
        return loaded.workflows[plan["workflow"]["id"]]


def equipment_of_bundle(ws: Workspace) -> list | None:
    """The things that the selected bundle uses; ``None`` if there is none to look at."""
    selected = ws.selected()
    if selected is None:
        return None
    try:
        workflows = workspaces.snapshot(ws, selected).workflows.values()
    except DoughjoError:
        return None
    return sorted({name for workflow in workflows for name in (*workflow.get("equipment", {}), *(
        name for item in (*workflow["steps"], *workflow.get("preparations", []))
        for kind in ("equipment", "optional_equipment") for name in item.get(kind, [])))})


def _damaged(plan_id: str, revision: int) -> DoughjoError:
    return DoughjoError("corrupt", f"revision {revision} of {plan_id!r} is damaged; make a "
                        "new revision")


def _equipment_facts(steps: list, preparations: list, equipment: dict) -> dict:
    """What the profile says about each thing the plan names, unknowns written out."""
    names = sorted({name for item in (*steps, *preparations)
                    for kind in ("equipment", "optional_equipment") for name in item[kind]})
    absent = {"available": unknown("not_asked"), "max_temperature_c": unknown("not_asked")}
    return {name: absent | equipment.get(name, {}) for name in names}


# --- records ---------------------------------------------------------------------------

def _path(ws: Workspace, plan_id: str, revision: int, suffix: str = ".json") -> str:
    return f"plans/{plan_id}/{revision}{suffix}"


def _revisions(ws: Workspace, plan_id: str) -> list:
    paths.check_id(plan_id, "a plan id")
    stored = workspaces.revisions(ws, f"plans/{plan_id}")
    if not stored:
        raise DoughjoError("not_found", f"there is no plan {plan_id!r}")
    return stored


def stored(ws: Workspace) -> list:
    """``(id, revision)`` of every plan."""
    return [(entry.name, revision)
            for entry in workspaces._children(paths.contained(ws.root, "plans"))
            if paths._ID.fullmatch(entry.name) and entry.is_dir() and not entry.is_symlink()
            for revision in workspaces.revisions(ws, f"plans/{entry.name}")]


def _read_plan(ws: Workspace, plan_id: str, revision: int) -> dict:
    stored = _revisions(ws, plan_id)
    if type(revision) is not int or revision not in stored:
        raise DoughjoError("not_found", f"there is no revision {revision!r} of {plan_id!r}")
    plan = ws.read(_path(ws, plan_id, revision))
    parts = {"recipe": dict, "bundle": dict, "steps": list, "preparations": list,
             "findings": list, "equipment": dict}
    if not (isinstance(plan, dict) and plan.get("id") == plan_id
            and plan.get("revision") == revision
            and all(isinstance(plan.get(key), kind) for key, kind in parts.items())
            and isinstance(plan["recipe"].get("id"), str)
            and all(isinstance(ref, dict)
                    and all(isinstance(ref.get(key), str) for key in ("id", "version", "digest"))
                    for ref in (plan["bundle"], plan["recipe"].get("bundle")))):
        raise _damaged(plan_id, revision)
    return plan


def _read_approval(ws: Workspace, plan: dict) -> dict | None:
    """The approval of ``plan``; ``corrupt`` unless it is one of exactly this plan."""
    record = ws.read(_path(ws, plan["id"], plan["revision"], ".approval.json"))
    if record is None:
        return None
    if not (isinstance(record, dict)
            and all(isinstance(record.get(key), str)
                    for key in ("plan_digest", "statement", "approved_at"))):
        raise DoughjoError("corrupt", f"the approval of {plan['id']!r} is damaged")
    if record["plan_digest"] != jsonio.digest(plan):
        raise DoughjoError("corrupt", f"revision {plan['revision']} of {plan['id']!r} was "
                           "changed after it was approved; make a new revision")
    return record


def _overrides(value) -> tuple:
    """``(step_overrides, note)`` of the input of ``create``."""
    value = {} if value is None else value
    if not isinstance(value, dict) or set(value) - {"step_overrides", "note"}:
        raise DoughjoError("invalid", "overrides are an object with step_overrides and note")
    note = value.get("note")
    if note is not None and not isinstance(note, str):
        raise DoughjoError("invalid", "note must be a text")
    return value.get("step_overrides", {}), note


_KEYS_OF_AN_OVERRIDE = {
    "step": "instruction, duration_minutes, settings",
    "preparation": "instruction, duration_minutes, settings, start_at",
}


def _override_faults(findings: list, workflow: dict) -> list:
    """The findings about overrides, naming the step and what may be changed in it."""
    kinds = {item["id"]: kind for kind, key in (("step", "steps"),
                                                ("preparation", "preparations"))
             for item in workflow[key]}
    faults = []
    for finding in findings:
        _, _, pointer = finding["path"].partition("#/step_overrides")
        ident, _, inside = pointer.lstrip("/").partition("/")
        where = [ident] if ident else []
        if not ident:
            message = "step_overrides must be an object from a step id to what changes"
        elif ident not in kinds:
            message = (f"there is no step or preparation {ident!r}; there are "
                       f"{', '.join(map(repr, kinds))}")
        else:
            message = (f"{kinds[ident]} {ident!r}{f', {inside}' if inside else ''}: "
                       f"{finding['message']}; a {kinds[ident]} override may set "
                       f"{_KEYS_OF_AN_OVERRIDE[kinds[ident]]}")
        faults.append({"level": finding["level"], "message": message, "where": where})
    return faults


def _check_overrides(recipe: dict, changes, loaded: bundle.Bundle, workflow: dict) -> None:
    """The overrides of a plan have the form of a recipe's, so are checked as one's."""
    try:
        workspaces.check_against({**recipe, "step_overrides": changes}, loaded, workflow)
    except DoughjoError as error:
        faults = _override_faults(error.details, workflow)
        raise DoughjoError("invalid", f"the overrides have {len(faults)} fault(s), the first: "
                           f"{faults[0]['message']}", faults) from None


def _snapshot_for(ws: Workspace, recipe: dict) -> tuple:
    """``(reference, bundle, workflow)`` to plan ``recipe`` with: the selected snapshot of its
    bundle, or without one the snapshot the recipe names.
    """
    written, selected = recipe["bundle"], ws.selected()
    used = selected if selected and selected["id"] == written["id"] else written
    loaded = workspaces.snapshot(ws, used)
    workflow = workspaces.workflow_of(ws, recipe, loaded)
    try:
        workspaces.check_against(recipe, loaded, workflow)
    except DoughjoError as error:
        if used == written:
            raise
        raise DoughjoError(
            "invalid", f"the recipe {recipe['id']!r}, made for {written['id']} "
            f"{written['version']}, does not fit the selected {used['version']}: "
            + "; ".join(f"{f['path']}: {f['message']}" for f in error.details)
            + ". Change the recipe, or select the version it was made for",
            error.details) from None
    return used, loaded, workflow


def worked_out(ws: Workspace, recipe: dict, changes=None, note: str | None = None) -> tuple:
    """``(parts, bundle, workflow)``: what a plan says of ``recipe`` before it has a number and a
    kitchen, and what it was made from. ``findings`` are those about the overrides.
    """
    changes = {} if changes is None else changes
    used, loaded, workflow = _snapshot_for(ws, recipe)
    _check_overrides(recipe, changes, loaded, workflow)
    layers = [recipe["step_overrides"], changes]
    steps = _resolve(workflow["steps"], _STEP_DEFAULTS, layers)
    for step in steps:
        step["duration_minutes"] = _duration(step.get("duration_minutes"))
    preparations = _resolve(workflow["preparations"], _DEFAULTS, layers)
    return {
        "bundle": {**used, "name": loaded.manifest["name"]},
        "workflow": {key: workflow[key] for key in ("id", "title", "formula")},
        **({"workflows": [*loaded.workflows]} if len(loaded.workflows) > 1 else {}),
        "recipe": recipe, **reference_of(recipe, loaded),
        **_other_workflow(ws, recipe, workflow), "overrides": changes, "note": note,
        "phases": workflow["phases"], "operations": workflow["operations"],
        "measurements": workflow["measurements"],
        "equipment": workflow.get("equipment", {}),
        "settings": workflow.get("settings", {}),
        "emergency": workflow.get("emergency", []),
        "evaluation_schema": loaded.evaluation_schema,
        "steps": steps, "preparations": preparations,
        "computed": _computed(recipe, workflow["formula"]),
        "schedule": schedule(steps, preparations),
        "findings": override_findings(workflow, steps, preparations),
    }, loaded, workflow


def create(ws: Workspace, recipe_id: str, recipe_revision: int | None = None,
           overrides=None, *, bundle_id: str | None = None, plan_id: str | None = None) -> dict:
    """Write a plan for a recipe: a new one, or the next revision of ``plan_id``."""
    changes, note = _overrides(overrides)
    with ws.lock():
        recipe = workspaces.recipe_get(ws, recipe_id, recipe_revision, bundle_id)
        parts, _, _ = worked_out(ws, recipe, changes, note)

        if plan_id is None:
            plan_id, revision = f"plan-{uuid.uuid4().hex[:12]}", 1
        else:
            revision = _revisions(ws, plan_id)[-1] + 1
            before = _read_plan(ws, plan_id, revision - 1)["recipe"]
            if (before["bundle"]["id"], before["id"]) != (recipe["bundle"]["id"], recipe["id"]):
                raise DoughjoError("invalid", f"{plan_id!r} is a plan for another recipe")

        profile = workspaces.profile_get(ws)
        equipment = profile["data"].get("equipment", {})
        plan = {
            "schema_version": SCHEMA_VERSION, "id": plan_id, "revision": revision,
            "created_at": ws.now(), **parts,
            "profile": {"revision": profile["revision"], "equipment": _equipment_facts(
                parts["steps"], parts["preparations"], equipment)},
        }
        plan["findings"] = _findings(plan, equipment)
        directory = ws.directory(f"plans/{plan_id}")
        jsonio.write_once(directory / f"{revision}.json", plan)
    return plan


def get(ws: Workspace, plan_id: str, revision: int | None = None) -> dict:
    if revision is None:
        revision = _revisions(ws, plan_id)[-1]
    plan = _read_plan(ws, plan_id, revision)
    return {"plan": plan, "approval": _read_approval(ws, plan)}


def validate(ws: Workspace, plan_id: str, revision: int | None = None,
             language: str = "en") -> dict:
    """The findings of a plan with the equipment the profile names now.

    Those about the overrides of an approved plan are the ones it was made with, since its
    digest protects them; so are those of a plan whose bundle is gone.
    """
    record = get(ws, plan_id, revision)
    plan = record["plan"]
    profile = workspaces.profile_get(ws)
    workflow = None
    if record["approval"] is None:
        try:
            workflow = _workflow_of(ws, plan)
        except DoughjoError as error:
            if error.code != "not_found":
                raise
    findings = _checked_findings(plan, profile["data"].get("equipment", {}), workflow, language)
    return {"id": plan_id, "revision": plan["revision"],
            "approved": record["approval"] is not None,
            "profile_revision": profile["revision"], "findings": findings}


def language_of(ws: Workspace, language: str | None = None) -> str:
    """The language to answer in: the one asked for, else the profile's, else the
    workspace's, else English.
    """
    if language is not None:
        if not bundle._LANGUAGE.fullmatch(language):
            raise DoughjoError("invalid", f"not a language code such as 'en' or 'de': "
                               f"{language!r:.40}")
        return language
    preferred = workspaces.profile_get(ws)["data"].get("language")
    for choice in (preferred, ws.info["language"]):
        if isinstance(choice, str):
            return choice
    return "en"


def view(ws: Workspace, plan_id: str, revision: int, language: str,
         findings: list | None = None) -> dict:
    """What a person needs of a plan to agree to it, in one language.

    Without ``findings`` they are those of the plan, with the equipment it was made with.
    """
    record = get(ws, plan_id, revision)
    plan = record["plan"]
    with _reading(plan):
        if findings is None:
            findings = _findings(plan, plan["profile"]["equipment"], language)
        return {**_view(plan, language), "findings": findings,
                "approved": record["approval"] is not None, "approval": record["approval"]}


def _view(plan: dict, language: str) -> dict:
    def said(value):
        return _text(value, language)

    def item(entry, *keys):
        shown = {"id": entry["id"], "title": said(entry["title"])}
        for key in keys:
            value = entry.get(key)
            if key == "instruction" and value is not None:
                value = said(value)
            if key == "readiness":
                value = [said(sign) for sign in value]
            if value not in (None, [], {}, False):
                shown[key] = value
                if key == "settings" and (words := settings_in_words(plan, value, language)):
                    shown["settings_in_words"] = words
        return shown

    recipe, computed = plan["recipe"], plan["computed"]
    percentages = computed.get("bakers_percentages", {})
    declared, assumed = plan["equipment"], assumptions(recipe, language)
    reference = plan.get("reference")
    return {
        "id": plan["id"], "revision": plan["revision"], "language": language,
        "bundle": {key: plan["bundle"][key] for key in ("id", "version", "digest")},
        "recipe": {"bundle": recipe["bundle"]["id"], "id": recipe["id"],
                   "revision": recipe["revision"]},
        **({"workflow": {"id": plan["workflow"]["id"], "title": said(plan["workflow"]["title"])}}
           if "workflows" in plan else {}),
        "title": said(recipe["title"]), "goal": said(recipe["goal"]),
        "hypothesis": said(recipe["hypothesis"]),
        "changes": [said(change) for change in recipe["changes"]],
        **({"reference": {**reference, "title": said(reference["title"])}} if reference else {}),
        "note": plan["note"], **({"assumptions": assumed} if assumed else {}),
        "ingredients": [
            {"id": i["id"], "name": said(i["name"]), "mass_g": i["mass_g"],
             **({"percent": percentages[i["id"]]} if i["id"] in percentages else {}),
             "optional": i["optional"], **({} if calc.counts(i) else {"in_pieces": False})}
            for i in recipe["ingredients"]],
        "pieces": computed["pieces"],
        "totals": {key: value for key, value in computed.items()
                   if key not in ("pieces", "bakers_percentages")},
        "equipment": {
            name: {"title": said(declared.get(name, {}).get("title", name)), **facts,
                   **({} if _heated(name, declared) else {"heated": False})}
            for name, facts in plan["profile"]["equipment"].items()},
        "schedule": plan["schedule"],
        "steps": [item(s, "instruction", "duration_minutes", "settings", "equipment",
                       "optional_equipment", "readiness", "passive", "optional")
                  for s in plan["steps"]],
        "preparations": [item(p, "instruction", "duration_minutes", "start_at", "before_step",
                              "settings", "equipment", "optional_equipment")
                         for p in plan["preparations"]],
    }


def approve(ws: Workspace, plan_id: str, revision: int, statement) -> dict:
    """Record that the user agreed to this revision, in their own words.

    It is refused if the plan has an error with the equipment the profile names now, and a
    plan not approved yet needs the bundle it was made from.
    ``findings`` of the answer are the warnings as of now.
    """
    if not isinstance(statement, str) or not statement.strip():
        raise DoughjoError("invalid", "statement must be what the user said, not empty")
    with ws.lock():
        plan = _read_plan(ws, plan_id, revision)
        profile = workspaces.profile_get(ws)
        record = _read_approval(ws, plan)
        workflow = _workflow_of(ws, plan) if record is None else None
        current = _checked_findings(plan, profile["data"].get("equipment", {}), workflow)
        errors = [f for f in current if f["level"] == "error"]
        if errors:
            raise DoughjoError(
                "illegal_transition", f"the plan cannot be approved: {errors[0]['message']}. "
                f"Change what is wrong; a change of the plan is a new revision with --plan "
                f"{plan_id}", errors)
        if record is None:
            record = {"plan_id": plan_id, "revision": revision,
                      "plan_digest": jsonio.digest(plan), "statement": statement,
                      "approved_at": ws.now()}
            jsonio.write_once(ws.directory(f"plans/{plan_id}") / f"{revision}.approval.json",
                              record)
        elif record["statement"] != statement:
            raise DoughjoError("conflict", f"revision {revision} of {plan_id!r} was approved "
                               "already, with other words")
    return {"approval": record, "findings": current}


def load_approved(ws: Workspace, plan_id: str, revision: int) -> dict:
    """The plan, if it is approved and is still what was approved."""
    plan = _read_plan(ws, plan_id, revision)
    if _read_approval(ws, plan) is None:
        raise DoughjoError("not_approved",
                           f"revision {revision} of {plan_id!r} has not been approved")
    return plan


# --- a plan while it is being run ------------------------------------------------------

def check_now(ws: Workspace, plan: dict) -> list:
    """The findings of an approved plan with the equipment the profile names now."""
    equipment = workspaces.profile_get(ws)["data"].get("equipment", {})
    return _checked_findings(plan, equipment, None)


def _as_overrides(changes: list) -> dict:
    overrides = {}
    for change in changes:
        step, field = overrides.setdefault(change["step_id"], {}), change["field"]
        if field.startswith("settings."):
            step.setdefault("settings", {})[field.removeprefix("settings.")] = change["to"]
        else:
            step[field] = change["to"]
    return overrides


CHANGEABLE = ("instruction", "duration_minutes")  # and settings.<key>


def check_changes(plan: dict, changes) -> list:
    """``changes`` if each is ``{"step_id", "field", "to"}`` as an override could make it."""
    if not isinstance(changes, list) or not changes:
        raise DoughjoError("invalid", "changes must be a list with at least one change")
    seen = set()
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"step_id", "field", "to"}:
            raise DoughjoError("invalid", "a change is an object with step_id, field and to")
        step_id, field = change["step_id"], change["field"]
        if not isinstance(step_id, str) or not isinstance(field, str) or not (
                field in CHANGEABLE or field.startswith("settings.")):
            raise DoughjoError("invalid", "a change names a step or preparation in step_id, and "
                               "its field is instruction, duration_minutes or settings.<key>")
        if (step_id, field) in seen:
            raise DoughjoError("invalid", f"{field} of {step_id!r} is changed twice")
        seen.add((step_id, field))
    workflow = {"id": plan["workflow"]["id"], "steps": plan["steps"],
                "preparations": plan["preparations"], "formula": "none"}
    faults = [f for f in bundle.check_recipe(
        {**plan["recipe"], "step_overrides": _as_overrides(changes)}, workflow, {},
        digest_required=True, version=2) if f["level"] == "error"]
    if faults:
        faults = _override_faults(faults, workflow)
        raise DoughjoError("invalid", f"a change does not fit: {faults[0]['message']}", faults)
    return changes


def with_changes(plan: dict, changes: list) -> tuple:
    """``(steps, preparations)`` of ``plan`` with ``changes`` made, later ones last."""
    layers = [_as_overrides([change]) for change in changes]
    steps = _resolve(plan["steps"], {}, layers)
    for step in steps:
        step["duration_minutes"] = _duration(step["duration_minutes"])
    return steps, _resolve(plan["preparations"], {}, layers)
