"""Plans: a recipe, a workflow and a profile resolved into one record that stands on its own.

A plan is written once, as ``plans/<id>/<revision>.json``. An edit is a new revision, and
approval is of one revision, by the digest of what it holds. Everything a run needs is in
the plan, so it can be run after its bundle is gone.

A finding is ``{"level": "error" | "warning", "code", "message", "where"}``, where ``where``
lists ids of steps and preparations, or a part of the recipe. An error blocks approval.
The functions that make findings read resolved steps and preparations: the workflow's, with
overrides merged in and the defaults filled in.
"""

import uuid
from decimal import Decimal

from . import calc, jsonio, paths, workspace as workspaces
from .errors import DoughjoError
from .workspace import Workspace, is_unknown, unknown

SCHEMA_VERSION = 1
_SHARE_LEFT_OVER = Decimal("0.05")  # more of the ingredients than this unused is said


def _finding(level: str, code: str, message: str, where: list) -> dict:
    return {"level": level, "code": code, "message": message, "where": where}


def _errors_first(findings: list) -> list:
    return sorted(findings, key=lambda f: f["level"] != "error")


def _number(value) -> str:
    return f"{value:g}"


# --- resolving -------------------------------------------------------------------------

_DEFAULTS = {"equipment": [], "optional_equipment": [], "settings": {}}
_STEP_DEFAULTS = {**_DEFAULTS, "passive": False, "optional": False, "readiness": [],
                  "measurements": []}


def _duration(value) -> dict | None:
    if value is None:
        return None
    return {"earliest": value["min"], **value}


def _resolve(items: list, defaults: dict, changes: list) -> list:
    """The steps or preparations with each override in ``changes`` applied, in order."""
    resolved = []
    for item in items:
        merged = {key: type(value)(value) for key, value in defaults.items()} | item
        for overrides in changes:
            change = overrides.get(item["id"], {})
            if "settings" in change:
                merged["settings"] = merged["settings"] | change["settings"]
            for key in ("instruction", "duration_minutes"):
                if key in change:
                    merged[key] = change[key]
        resolved.append(merged)
    return resolved


# --- schedule --------------------------------------------------------------------------

def _offsets(steps: list) -> dict:
    """When each step starts, in minutes after the start of the first.

    A step without a duration adds nothing, and everything after it is only a lower bound.
    At the earliest, an optional step is left out.
    """
    starts, earliest, usual_min, usual_max, lower = {}, 0, 0, 0, False
    for step in steps:
        starts[step["id"]] = {"earliest": earliest, "usual_min": usual_min,
                              "usual_max": usual_max, "lower_bound": lower}
        duration = step["duration_minutes"]
        if duration is None:
            lower = True
            continue
        earliest += 0 if step["optional"] else duration["earliest"]
        usual_min += duration["min"]
        usual_max += duration["max"]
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
        offset = preparation["start_at"]["offset_minutes"]
        entries.append({
            "id": preparation["id"], "kind": "preparation",
            **{key: start[key] + offset for key in ("earliest", "usual_min", "usual_max")},
            "lower_bound": start["lower_bound"]})
    return {"entries": entries, "total": total,
            "steps_without_duration": [s["id"] for s in steps if s["duration_minutes"] is None]}


# --- findings --------------------------------------------------------------------------

def timing_findings(steps: list, preparations: list) -> list:
    """Preparations that cannot be ready in time, or are not set as their step needs."""
    starts = _offsets(steps)
    order = [step["id"] for step in steps]
    findings = []
    for preparation in preparations:
        ident, needed = preparation["id"], preparation["duration_minutes"]
        first = order.index(preparation["start_at"]["step"])
        served = order.index(preparation["before_step"])
        available = (starts[order[served]]["earliest"] - starts[order[first]]["earliest"]
                     - preparation["start_at"]["offset_minutes"])
        if needed > available:
            if any(step["duration_minutes"] is None for step in steps[first:served]):
                findings.append(_finding(
                    "warning", "preparation_timing_unknown",
                    f"{ident!r} takes {_number(needed)} minutes. Whether it is ready before "
                    f"{order[served]!r} cannot be told, because a step in between has no "
                    "duration", [ident]))
            else:
                findings.append(_finding(
                    "error", "preparation_too_late",
                    f"{ident!r} takes {_number(needed)} minutes, but {order[served]!r} can "
                    f"begin {_number(max(available, 0))} minutes after it is started; start "
                    "it earlier", [ident]))
        temperature = preparation["settings"].get("temperature_c")
        if temperature is None:
            continue
        # The first step from the one served on that uses the same things at a temperature.
        for step in steps[served:]:
            used = step["settings"].get("temperature_c")
            if used is None or not set(step["equipment"]) & set(preparation["equipment"]):
                continue
            if used != temperature:
                findings.append(_finding(
                    "warning", "preparation_temperature_differs",
                    f"{ident!r} is set to {_number(temperature)} °C, but step {step['id']!r} "
                    f"uses {_number(used)} °C", [ident, step["id"]]))
            break
    return findings


def equipment_findings(steps: list, preparations: list, equipment: dict) -> list:
    """What is missing, unknown or too weak, with at most one finding of a kind per item.

    ``equipment`` is that of a profile. An optional item counts only if the profile has it.
    """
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
        facts = equipment.get(name, {})
        available = facts.get("available", unknown("not_asked"))
        rating = facts.get("max_temperature_c", unknown("not_asked"))
        everywhere = list(dict.fromkeys(ident for ident, _ in places))
        heated = [(ident, value) for ident, value in places if value is not None]
        if available is False:
            if needed:
                findings.append(_finding(
                    "error", "equipment_unavailable",
                    f"{name!r} is needed, and the profile says it is not there", everywhere))
            continue
        if needed and is_unknown(available):
            and_rating = heated and is_unknown(rating)
            findings.append(_finding(
                "warning", "equipment_unknown",
                f"it is not known whether you have {name!r}"
                + (", nor what temperature it can stand" if and_rating else ""), everywhere))
            if and_rating:
                continue
        if not heated:
            continue
        if is_unknown(rating):
            if available is True:
                findings.append(_finding(
                    "warning", "rating_unknown",
                    f"the highest temperature {name!r} can stand is not known; this plan uses "
                    f"it at up to {_number(max(v for _, v in heated))} °C",
                    [ident for ident, _ in heated]))
            continue
        too_hot = [(ident, value) for ident, value in heated if value > rating]
        if too_hot:
            way_out = ("" if needed else "; it is optional, and is left out if the profile "
                       "says it is not there")
            findings.append(_finding(
                "error", "temperature_exceeds_rating",
                f"{name!r} can stand {_number(rating)} °C, and this plan uses it at up to "
                f"{_number(max(v for _, v in too_hot))} °C{way_out}",
                [ident for ident, _ in too_hot]))
    return _errors_first(findings)


def _total(ingredients: list) -> Decimal:
    return sum((Decimal(str(i["mass_g"])) for i in ingredients), Decimal(0))


def _computed(recipe: dict, formula: str) -> dict:
    ingredients, pieces = recipe["ingredients"], recipe["pieces"]
    computed = {"formula": formula, "total_g": float(_total(ingredients)), "pieces": None}
    if pieces:
        total = pieces["count"] * Decimal(str(pieces["target_mass_g"]))
        computed["pieces"] = {**pieces, "total_g": float(total)}
    if formula == "bakers_percent":
        percentages = calc.bakers_percentages(ingredients)
        computed["flour_g"] = percentages["flour_g"]
        computed["bakers_percentages"] = percentages["percentages"]
        if any(i["role"] == "water" for i in ingredients):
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
    wanted = count * Decimal(str(mass))
    said = (f"{count} pieces of {_number(mass)} g are {_number(float(wanted))} g, and the "
            f"ingredients are {_number(float(total))} g")
    if wanted > total:
        return [_finding("error", "pieces_exceed_total", f"{said}: there is not enough",
                         ["recipe.pieces"])]
    if total - wanted > total * _SHARE_LEFT_OVER:
        return [_finding("warning", "pieces_below_total", f"{said}: more than 5% is left over",
                         ["recipe.pieces"])]
    return []


def _findings(plan: dict, equipment: dict) -> list:
    """Every finding about the content of ``plan`` with the equipment of a profile."""
    steps, preparations = plan["steps"], plan["preparations"]
    return _errors_first(_piece_findings(plan["recipe"])
                         + timing_findings(steps, preparations)
                         + equipment_findings(steps, preparations, equipment))


def _current_findings(plan: dict, profile: dict) -> list:
    """``_findings`` of a stored plan, which nothing has vouched for before approval."""
    try:
        return _findings(plan, profile["data"].get("equipment", {}))
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
        raise DoughjoError("corrupt", f"revision {plan['revision']} of {plan['id']!r} is "
                           "damaged; make a new revision") from None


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


def _read_plan(ws: Workspace, plan_id: str, revision: int) -> dict:
    stored = _revisions(ws, plan_id)
    if type(revision) is not int or revision not in stored:
        raise DoughjoError("not_found", f"there is no revision {revision!r} of {plan_id!r}")
    plan = ws.read(_path(ws, plan_id, revision))
    parts = {"recipe": dict, "steps": list, "preparations": list, "findings": list}
    if not (isinstance(plan, dict) and plan.get("id") == plan_id
            and plan.get("revision") == revision
            and all(isinstance(plan.get(key), kind) for key, kind in parts.items())):
        raise DoughjoError("corrupt", f"revision {revision} of {plan_id!r} is damaged")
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


def create(ws: Workspace, recipe_id: str, recipe_revision: int | None = None,
           overrides=None, *, bundle_id: str | None = None, plan_id: str | None = None) -> dict:
    """Write a plan for a recipe: a new one, or the next revision of ``plan_id``."""
    changes, note = _overrides(overrides)
    with ws.lock():
        recipe = workspaces.recipe_get(ws, recipe_id, recipe_revision, bundle_id)
        loaded = workspaces.snapshot(ws, recipe["bundle"])
        workspaces.check_against(recipe, loaded)
        # The overrides of a plan have the form of a recipe's, so are checked as one's.
        try:
            workspaces.check_against({**recipe, "step_overrides": changes}, loaded)
        except DoughjoError as error:
            first = error.details[0]
            raise DoughjoError("invalid", f"the overrides have {len(error.details)} fault(s), "
                               f"the first at {first['path']}: {first['message']}",
                               error.details) from None
        workflow = loaded.workflow
        layers = [recipe["step_overrides"], changes]
        steps = _resolve(workflow["steps"], _STEP_DEFAULTS, layers)
        for step in steps:
            step["duration_minutes"] = _duration(step.get("duration_minutes"))
        preparations = _resolve(workflow["preparations"], _DEFAULTS, layers)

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
            "created_at": ws.now(),
            "bundle": {**recipe["bundle"], "name": loaded.manifest["name"]},
            "workflow": {key: workflow[key] for key in ("id", "title", "formula")},
            "recipe": recipe, "overrides": changes, "note": note,
            "phases": workflow["phases"], "operations": workflow["operations"],
            "measurements": workflow["measurements"],
            "evaluation_schema": loaded.evaluation_schema,
            "steps": steps, "preparations": preparations,
            "profile": {"revision": profile["revision"],
                        "equipment": _equipment_facts(steps, preparations, equipment)},
            "computed": _computed(recipe, workflow["formula"]),
            "schedule": schedule(steps, preparations),
        }
        plan["findings"] = _findings(plan, equipment)
        selected = ws.selected()
        reference = recipe["bundle"]
        if selected and selected["id"] == reference["id"] and selected != reference:
            plan["findings"].append(_finding(
                "warning", "recipe_bundle_not_selected",
                f"this recipe was written for {reference['id']} {reference['version']}, and "
                f"this plan follows that; {selected['version']} (digest "
                f"{selected['digest'][:12]}) is selected", ["recipe.bundle"]))
        directory = ws.directory(f"plans/{plan_id}")
        jsonio.write_once(directory / f"{revision}.json", plan)
    return plan


def show(ws: Workspace, plan_id: str, revision: int | None = None) -> dict:
    if revision is None:
        revision = _revisions(ws, plan_id)[-1]
    plan = _read_plan(ws, plan_id, revision)
    return {"plan": plan, "approval": _read_approval(ws, plan)}


def validate(ws: Workspace, plan_id: str, revision: int | None = None) -> dict:
    """The findings of a plan with the equipment the profile names now."""
    record = show(ws, plan_id, revision)
    plan = record["plan"]
    profile = workspaces.profile_get(ws)
    return {"id": plan_id, "revision": plan["revision"],
            "approved": record["approval"] is not None,
            "profile_revision": profile["revision"],
            "findings": _current_findings(plan, profile)}


def approve(ws: Workspace, plan_id: str, revision: int, statement) -> dict:
    """Record that the user agreed to this revision, in their own words.

    It is refused if the plan has an error, or has one with the equipment the profile names
    now. ``findings`` of the answer are the warnings as of now.
    """
    if not isinstance(statement, str) or not statement.strip():
        raise DoughjoError("invalid", "statement must be what the user said, not empty")
    with ws.lock():
        plan = _read_plan(ws, plan_id, revision)
        profile = workspaces.profile_get(ws)
        current = _current_findings(plan, profile)
        errors = [f for f in current if f["level"] == "error"]
        errors += [f for f in plan["findings"] if f["level"] == "error" and f not in errors]
        if errors:
            raise DoughjoError(
                "illegal_transition", f"the plan cannot be approved: {errors[0]['message']}. "
                f"Change what is wrong, then make a new revision with --plan {plan_id}", errors)
        record = _read_approval(ws, plan)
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
