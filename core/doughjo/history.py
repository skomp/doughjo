"""The runs of a workspace beside each other.

``compare`` lists what was different, not what it means. A variable is something that may have
caused a difference in the result: a mass, a setting, a duration, a fact about the kitchen.
What nobody knows of either run is a difference that cannot be ruled out, so it is listed apart
and never taken for equal.
"""

from . import calc, plan as plans, review as reviews, run as runs, state as states
from .errors import DoughjoError
from .workspace import Workspace, is_unknown, unknown

_ABSENT = None  # shown for what one of the runs does not have


def _review(ws: Workspace, run: runs.Run) -> dict | None:
    kept = reviews.numbers(run)
    return reviews._read(ws, run, kept[-1]) if kept else None


def history_list(ws: Workspace) -> dict:
    """Every run, oldest first; one that is damaged is named among the ``damaged``."""
    found, damaged = runs.load_all(ws)
    return {"runs": [{
        "run_id": run.id, "status": run.state["status"],
        "bundle": {key: run.plan["bundle"][key] for key in ("id", "version")},
        "recipe": {key: run.plan["recipe"][key] for key in ("id", "revision", "title")},
        "plan": {key: run.plan[key] for key in ("id", "revision")},
        "started": states.moment(run.state["started"]),
        "ended": run.state["ended"] and states.moment(run.state["ended"]),
        "reviews": reviews.numbers(run)} for run in found], "damaged": damaged}


def _leaves(value, at: str = "") -> dict:
    """``{path: value}`` of everything in nested objects; an unknown and a list are one value."""
    if not isinstance(value, dict) or is_unknown(value):
        return {at: value}
    found = {}
    for key, item in value.items():
        found |= _leaves(item, f"{at}.{key}" if at else key)
    return found


class _Comparison:
    def __init__(self, first: runs.Run, second: runs.Run):
        self.runs = (first, second)
        self.plans = (first.plan, second.plan)
        self.variables, self.unknown, self.not_counted = [], [], []

    def _add(self, found: list, kind: str, item: str, values: tuple, where=()):
        for entry in found:  # one setting changed alike in several places is one change
            if where and (entry["kind"], entry["item"], entry["a"], entry["b"]) == (
                    kind, item, *values):
                entry["where"] += where
                return
        found.append({"kind": kind, "item": item, "a": values[0], "b": values[1],
                      **({"where": list(where)} if where else {})})

    def check(self, kind: str, item: str, values: tuple, where=()):
        """One thing of both runs: equal, different, or not known of one of them."""
        if any(is_unknown(value) for value in values):
            self._add(self.unknown, kind, item, values, where)
        elif _differ(values):
            self._add(self.variables, kind, item, values, where)

    def pairs(self, a: dict, b: dict, absent=_ABSENT):
        for key in dict.fromkeys((*a, *b)):
            yield key, (a.get(key, absent), b.get(key, absent))

    # --- the recipe --------------------------------------------------------------------

    def recipe(self):
        for item, values in (
            ("bundle_version", tuple(p["bundle"]["version"] for p in self.plans)),
            ("recipe", tuple(p["recipe"]["id"] for p in self.plans)),
            ("recipe_revision", tuple(p["recipe"]["revision"] for p in self.plans)),
        ):
            if _differ(values):  # names; what they stand for is compared below
                self._add(self.not_counted, "recipe", item, values)
        self.check("workflow", "workflow", tuple(p["workflow"]["id"] for p in self.plans))
        self.ingredients()
        self.check("pieces", "pieces", tuple(p["recipe"]["pieces"] for p in self.plans))
        formulas = [_leaves(p["recipe"]["formula"]) for p in self.plans]
        for item, values in self.pairs(*formulas):
            if _differ(values) and all(_follows_from_masses(p, item, v)
                                       for p, v in zip(self.plans, values)):
                self._add(self.not_counted, "formula", item, values)
            else:
                self.check("formula", item, values)

    def ingredients(self):
        listed = [{i["id"]: i for i in p["recipe"]["ingredients"]} for p in self.plans]
        masses = [{ident: i["mass_g"] for ident, i in items.items()} for items in listed]
        shares = [plan["computed"].get("bakers_percentages") for plan in self.plans]
        for item, values in self.pairs(*listed):
            if _ABSENT not in values:
                self.check("ingredient_name", item, tuple(i["name"] for i in values))
                self.check("ingredient_in_pieces", item, tuple(map(calc.counts, values)))
        counted = [{ident: mass for ident, mass in of_plan.items() if calc.counts(items[ident])}
                   for of_plan, items in zip(masses, listed)]
        if _differ(counted) and shares[0] is not None and not _differ(shares):
            # Every mass that counts was multiplied alike.
            self.check("batch_size", "total_g", tuple(
                p["computed"]["total_g"] for p in self.plans))
            masses = [{ident: mass for ident, mass in of_plan.items() if ident not in counted[0]}
                      for of_plan in masses]
        for item, values in self.pairs(*masses):
            self.check("ingredient", item, values)

    # --- what was done -----------------------------------------------------------------

    def steps(self):
        changed = [plans.with_changes(run.plan, run.state["changes"]) for run in self.runs]
        actual = [{s["step_id"]: s for s in reviews.comparison(run)["steps"]}
                  for run in self.runs]
        for ident, (a, b) in self.pairs(*({s["id"]: s for s in steps} for steps, _ in changed)):
            done = tuple(entries[ident]["status"] if ident in entries else _ABSENT
                         for entries in actual)
            if _differ(done):
                self.check("step", ident, done)
            if done != ("completed", "completed"):
                continue
            self.settings(ident, a, b)
            self.durations(ident, a, b, *(entries[ident] for entries in actual))
        for ident, (a, b) in self.pairs(*({p["id"]: p for p in ps} for _, ps in changed)):
            if a is None or b is None:
                self.check("preparation", ident, tuple(x and x["id"] for x in (a, b)))
                continue
            self.settings(ident, a, b)
            for key in ("duration_minutes", "start_at", "before_step"):
                self.check(f"planned_{key}", ident, (a[key], b[key]))
            served = [entries[item["before_step"]] for entries, item in zip(actual, (a, b))]
            if all(entry["status"] == "completed" for entry in served):
                self.preparation(ident)

    def preparation(self, ident: str):
        """Whether it was done, and how long it took. One not recorded may have been done."""
        entries = [next(p for p in reviews.comparison(run)["preparations"]
                        if p["preparation_id"] == ident) for run in self.runs]
        done = tuple("done" if entry["status"] == "done" else unknown("not_known")
                     for entry in entries)
        self.check("preparation", ident, done)
        if done != ("done", "done"):
            return
        minutes = tuple(entry["actual"]["minutes"] for entry in entries)
        if None in minutes:
            self._add(self.unknown, "duration", ident, _or_unknown(minutes))
        elif _differ(minutes):
            # A plan names no range for these, so only moments are taken for the same.
            apart = abs(minutes[0] - minutes[1]) * 60 > states.TOLERANCE.total_seconds()
            self._add(self.variables if apart else self.not_counted, "duration", ident, minutes)

    def settings(self, ident: str, a: dict, b: dict):
        for key, values in self.pairs(a["settings"], b["settings"]):
            self.check("setting", key, values, [ident])
        self.check("instruction", ident, (a.get("instruction"), b.get("instruction")))

    def durations(self, ident: str, a: dict, b: dict, *actual):
        planned = (a["duration_minutes"], b["duration_minutes"])
        self.check("planned_duration_minutes", ident, planned)
        minutes = tuple(entry["actual"]["minutes"] for entry in actual)
        if None in minutes:
            self._add(self.unknown, "duration", ident, _or_unknown(minutes))
        elif _differ(minutes) and not _differ(planned):
            # As planned both times is no change of the procedure.
            both_within = all(reviews._against(planned[0], m) == "within" for m in minutes)
            self._add(self.not_counted if both_within else self.variables,
                      "duration", ident, minutes)

    def deviations(self):
        """What people report having done that no step, setting or duration above shows."""
        said = []
        for run in self.runs:
            shown = {change["deviation"] for change in run.state["changes"]}
            said.append({_words(entry): _words(entry)
                         for ident, entry in run.state["deviations"].items()
                         if entry["status"] == "reported" and ident not in shown
                         and not _as_planned(run.plan, entry)})
        for _, values in self.pairs(*said):
            self.check("deviation", "reported", values)

    # --- the kitchen -------------------------------------------------------------------

    def equipment(self):
        facts = [_equipment(plan) for plan in self.plans]
        for item, values in self.pairs(*facts):
            if _ABSENT not in values:  # used in one of them only: a step or setting shows it
                self.check("equipment", item, values)

    def profile(self, ws: Workspace):
        facts = []
        for plan in self.plans:
            revision = plan["profile"]["revision"]
            record = {"data": {}}
            if revision:
                record = ws.read(f"profile-history/{revision}.json")
            if not isinstance(record, dict) or not isinstance(record.get("data"), dict):
                self._add(self.unknown, "profile", f"revision {revision}",
                          (unknown("unavailable"),) * 2)
                return
            facts.append(_leaves({key: value for key, value in record["data"].items()
                                  if key not in ("equipment", "language")}))
        for item, values in self.pairs(*facts, absent=unknown("not_asked")):
            if item:
                self.check("profile", item, values)

    # --- what came of it ---------------------------------------------------------------

    def results(self, ws: Workspace) -> dict:
        kept = [_review(ws, run) for run in self.runs]
        evaluations = [_leaves(r["said"]["evaluation"]) if r else {} for r in kept]
        measured = []
        for run in self.runs:
            measured.append({r["data"]["kind"]: r["data"]["value"] for r in run.records
                             if r["type"] == "observation"
                             and r["data"]["kind"] in run.plan["measurements"]})
        return {
            "reviews": [r and r["number"] for r in kept],
            "evaluation": [{"item": item, "a": a, "b": b} for item, (a, b)
                           in self.pairs(*evaluations) if _differ((a, b))],
            "cooling_minutes": [r and r["said"]["cooling_minutes"] for r in kept],
            "bake_loss_percent": [r and r["bake_loss"]["percent"] for r in kept],
            "measurements": [{"item": item, "a": a, "b": b} for item, (a, b)
                             in self.pairs(*measured) if _differ((a, b))]}


def _or_unknown(values: tuple) -> tuple:
    return tuple(unknown("not_known") if value is None else value for value in values)


def _differ(values) -> bool:
    a, b = values
    return a != b or isinstance(a, bool) != isinstance(b, bool)  # in JSON true is not 1


def _follows_from_masses(plan: dict, item: str, value) -> bool:
    """Whether a figure of the formula only repeats what the ingredients say already."""
    computed = plan["computed"]
    name = item.rpartition(".")[2]
    figures = [computed.get("bakers_percentages", {}).get(name),
               *(computed.get(key) for key in ("total_g", "flour_g", "water_g",
                                               "hydration_percent"))]
    return not isinstance(value, bool) and isinstance(value, (int, float)) and any(
        isinstance(figure, (int, float)) and abs(figure - value) < 0.05 for figure in figures)


def _words(reported: dict) -> str:
    """What was said, or if a heat was reported without words, that heat."""
    if isinstance(reported["statement"], str):
        return reported["statement"]
    heat = reported.get("heat")
    if heat is None:
        return "a change without words"
    return f"{heat['equipment']}: " + (
        "off" if "off" in heat else f"{plans._number(heat['temperature_c'])} °C")


def _as_planned(plan: dict, reported: dict) -> bool:
    """Whether a report only says that a thing is set to what the plan sets it to, was switched
    off when nothing needed it any more, or came after the end.
    """
    if "heat" not in reported or reported["changes"]:
        return False
    if reported["as_usual"] or "off" in reported["heat"]:
        return reported["as_usual"]
    users = states.heat_users(plan)[reported["heat"]["equipment"]]
    return {item["settings"]["temperature_c"] for item in users} == {
        reported["heat"]["temperature_c"]}


def _equipment(plan: dict) -> dict:
    """Whether each thing is there, and how hot it may get if the plan makes it hot."""
    facts = {}
    hot = {name for item in (*plan["steps"], *plan["preparations"])
           if "temperature_c" in item["settings"]
           for kind in ("equipment", "optional_equipment") for name in item[kind]
           if plans._heated(name, plan["equipment"])}
    for name, known in plan["profile"]["equipment"].items():
        facts[f"{name}.available"] = known["available"]
        if name in hot:
            facts[f"{name}.max_temperature_c"] = known["max_temperature_c"]
    return facts


def compare(ws: Workspace, first: str, second: str) -> dict:
    """What was different between two runs of one bundle.

    ``causal_note`` says how far a different result may be put down to one change:
    ``single_change``, ``several_changes``, ``unknown_differences`` or ``no_known_change``.
    """
    if first == second:
        raise DoughjoError("invalid", "a run is compared with another run")
    pair = [runs.load(ws, run_id) for run_id in (first, second)]
    bundles = [run.plan["bundle"]["id"] for run in pair]
    if bundles[0] != bundles[1]:
        raise DoughjoError("invalid", f"{first!r} is a run of {bundles[0]!r} and {second!r} one "
                           f"of {bundles[1]!r}; only runs of one bundle can be compared")
    found = _Comparison(*pair)
    found.recipe()
    found.steps()
    found.deviations()
    found.equipment()
    found.profile(ws)
    if len(found.variables) > 1:
        note = "several_changes"
    elif found.unknown:
        note = "unknown_differences"
    else:
        note = "single_change" if found.variables else "no_known_change"
    return {"a": first, "b": second, "variables": found.variables,
            "unknown": found.unknown, "not_counted": found.not_counted,
            "results": found.results(ws), "single_change": note == "single_change",
            "causal_note": note}
