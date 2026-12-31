"""What is thought of a run once it is over, and what is learned from several.

A review is written once as ``runs/<id>/review-<n>.json``. It holds what the person said and,
worked out here, the comparison of the plan with what happened. ``findings.jsonl`` holds every
revision of every finding, the newest last.
"""

import re

from . import calc, journal, jsonio, paths, plan as plans, run as runs, schema
from . import state as states
from .errors import DoughjoError
from .events import invalid, text, warning
from .workspace import Workspace, _children, is_unknown

SCHEMA_VERSION = 1
CONFIDENCE = ("low", "medium", "high")
STATUSES = ("hypothesis", "supported", "contradicted")
MAX_HYPOTHESES = 3
_REVIEW_FILE = re.compile(r"review-([1-9][0-9]*)\.json")
_FINDINGS = "findings.jsonl"


# --- checking what is given ------------------------------------------------------------

def _texts(value, name: str, least: int = 0) -> list:
    if not isinstance(value, list) or len(value) < least:
        raise invalid(f"{name} must be a list of texts"
                       + (f", at least {least}" if least else ""))
    for item in value:
        text(item, f"each of {name}")
    return value


def _one_of(value, name: str, options: tuple) -> str:
    if value not in options:
        raise invalid(f"{name} must be one of {', '.join(options)}")
    return value


def _fields(value, name: str, required: tuple, optional: tuple = ()) -> dict:
    if not isinstance(value, dict):
        raise invalid(f"{name} must be an object")
    missing = [key for key in required if key not in value]
    if missing:
        raise invalid(f"{name} needs {', '.join(missing)}")
    other = sorted(set(value) - {*required, *optional})
    if other:
        raise invalid(f"{name} has no {other[0]!r:.80}; it may have "
                       f"{', '.join((*required, *optional))}")
    return value


def _hypothesis(value) -> dict:
    _fields(value, "a hypothesis", ("statement", "confidence", "support", "alternatives"))
    text(value["statement"], "statement")
    _one_of(value["confidence"], "confidence", CONFIDENCE)
    _texts(value["support"], "support")
    _texts(value["alternatives"], "alternatives")
    return value


_EXPERIMENT = ("change", "hypothesis", "predicted_effect", "judged_by")
_MASSES = ("input_g", "cooled_g", "input_cohort", "cooled_cohort")


def _said(run: runs.Run, given) -> dict:
    """The part of a review that the person gives, with what was left out filled in."""
    _fields(given, "a review", ("target", "evaluation", "cooling_minutes"),
            ("observations", "hypotheses", "next_experiment", "masses"))
    if not is_unknown(given["target"]):
        text(given["target"], "target")
    cooling = given["cooling_minutes"]
    if not is_unknown(cooling) and not (schema.is_number(cooling) and cooling >= 0):
        raise invalid('cooling_minutes must be a number of at least 0, or an unknown such as '
                       '{"value": null, "unknown_reason": "not_measured"}')
    faults = schema.validate(given["evaluation"], run.plan["evaluation_schema"])
    if faults:
        raise invalid(f"the evaluation has {len(faults)} fault(s), the first: {faults[0]}",
                       faults)
    hypotheses = given.get("hypotheses", [])
    if not isinstance(hypotheses, list) or len(hypotheses) > MAX_HYPOTHESES:
        raise invalid(f"hypotheses must be a list of at most {MAX_HYPOTHESES}")
    experiment = given.get("next_experiment")
    if experiment is not None:
        for key, value in _fields(experiment, "next_experiment", _EXPERIMENT).items():
            text(value, f"{key} of next_experiment")  # one text, so one change
    masses = given.get("masses")
    if masses is not None:
        _fields(masses, "masses", (), _MASSES)
    return {"target": given["target"], "evaluation": given["evaluation"],
            "cooling_minutes": cooling,
            "observations": _texts(given.get("observations", []), "observations"),
            "hypotheses": [_hypothesis(value) for value in hypotheses],
            "next_experiment": experiment, "masses": masses}


def _bake_loss(masses: dict | None) -> dict:
    missing = [key for key in _MASSES if (masses or {}).get(key) is None
               or is_unknown(masses[key])]
    if missing:
        return {"percent": None, "reason": f"not given: {', '.join(missing)}"}
    try:
        return {"percent": calc.bake_loss(**masses), "reason": None}
    except DoughjoError as error:
        return {"percent": None, "reason": error.message}


# --- plan and actual -------------------------------------------------------------------

def _against(planned: dict | None, minutes) -> str:
    if planned is None or minutes is None:
        return "unknown"
    if minutes < planned["min"]:
        return "shorter"
    return "longer" if minutes > planned["max"] else "within"


def comparison(run: runs.Run) -> dict:
    """The approved plan beside what was recorded, step by step, without anyone's words."""
    plan, state = run.plan, run.state
    steps = []
    for step in plan["steps"]:
        entry = state["steps"][step["id"]]
        if entry["status"] == "completed":
            actual = states.between(states.began(state, plan, step["id"]), entry["ended"])
        else:
            actual = {"minutes": None, "precision": "unknown", "reason": {
                "skipped": "the step was skipped"}.get(entry["status"], "the step was not done")}
        steps.append({
            "step_id": step["id"], "status": entry["status"],
            "planned_minutes": step["duration_minutes"], "actual": actual,
            "duration": _against(step["duration_minutes"], actual["minutes"])})
    preparations = []
    for item in plan["preparations"]:
        entry = state["preparations"][item["id"]]
        preparations.append({
            "preparation_id": item["id"], "status": entry["status"],
            "planned_minutes": item["duration_minutes"],
            "actual": states.between(entry["started"] or states.UNKNOWN_TIME,
                                     entry["done"] or states.UNKNOWN_TIME)})
    ended = states.UNKNOWN_TIME
    done = [entry["ended"] for entry in state["steps"].values() if entry["ended"]]
    if done and all(entry["ended"] for entry in state["steps"].values()):
        ended = done[-1]
    return {
        "steps": steps, "total": states.between(state["started"], ended),
        "skipped": [s["step_id"] for s in steps if s["status"] == "skipped"],
        "not_done": [s["step_id"] for s in steps if s["status"] == "pending"],
        "preparations": preparations,
        "deviations": [{"event_id": ident, "status": entry["status"],
                        "changes": entry["changes"],
                        **({"heat": entry["heat"]} if "heat" in entry else {})}
                       for ident, entry in state["deviations"].items()
                       if entry["status"] in ("approved", "reported")]}


# --- reviews ---------------------------------------------------------------------------

def numbers(run: runs.Run) -> list:
    matches = (_REVIEW_FILE.fullmatch(entry.name) for entry in _children(run.path))
    return sorted(int(match[1]) for match in matches if match)


def _read(ws: Workspace, run: runs.Run, number: int) -> dict:
    record = ws.read(f"runs/{run.id}/review-{number}.json")
    if not (isinstance(record, dict) and record.get("number") == number
            and isinstance(record.get("said"), dict)
            and all(key in record for key in ("comparison", "bake_loss", "saved_at"))):
        raise DoughjoError("corrupt", f"review {number} of {run.id!r} is damaged")
    return record


def _run_to_review(ws: Workspace, run_id: str) -> runs.Run:
    run = runs.load(ws, run_id)
    if run.unfinished:
        raise DoughjoError("illegal_transition", f"the run {run_id!r} is "
                           f"{run.state['status']}: finish or abandon it before the review")
    return run


def save(ws: Workspace, run_id: str, given) -> dict:
    """Keep a review of a run that is over. The one kept last, given again, stays the last."""
    with ws.lock():
        run = _run_to_review(ws, run_id)
        said = _said(run, given)
        kept = numbers(run)
        if kept:
            last = _read(ws, run, kept[-1])
            if jsonio.dumps(last["said"]) == jsonio.dumps(said):
                return {**last, "created": False}
        number = kept[-1] + 1 if kept else 1
        record = {"schema_version": SCHEMA_VERSION, "run_id": run_id, "number": number,
                  "saved_at": ws.now(), "said": said, "bake_loss": _bake_loss(said["masses"]),
                  "comparison": comparison(run)}
        jsonio.write_once(run.path / f"review-{number}.json", record)
    return {**record, "created": True}


def form(ws: Workspace, run_id: str, language: str | None = None) -> dict:
    """What a review of a run that is over asks for, one field at a time.

    Texts are in the language asked for where the bundle has it. ``path`` says where in
    ``evaluation`` an answer goes. ``other_names`` says where the bundle lets the person add
    names of their own beside those asked for, and what their values may be. ``kinds`` are what
    the plan measures, for a value that is told only now.
    """
    language = plans.language_of(ws, language)
    run = _run_to_review(ws, run_id)
    plan = run.plan
    asked = _Form(plan["evaluation_schema"], language)
    fields = asked.all()
    return {"run_id": run_id, "language": language,
            "target": plans._text(plan["recipe"]["goal"], language),
            "fields": fields, "other_names": asked.other_names,
            "kinds": _kinds(run, language), "measurements": _measured(ws, run, language)}


_ANNOTATIONS = ("title", "description")
_LIMITS = ("const", "minimum", "maximum", "exclusiveMinimum", "minLength", "pattern", "minItems")
_ANYTHING = [name for name in schema._TYPES if name not in ("integer", "null")]
MAX_FIELDS = 500


class _Form:
    """The fields of an evaluation schema. A definition met again inside itself is not followed
    any further, and is asked for as the ``object`` it is.
    """

    def __init__(self, evaluation: dict, language: str):
        self.language = language
        self.defs = evaluation.get("$defs", {})
        self.evaluation, self.left, self.other_names = evaluation, MAX_FIELDS, []

    def all(self) -> list:
        self.others(self.evaluation, frozenset(), ())
        return self.fields(self.evaluation)

    def count(self):
        self.left -= 1
        if self.left < 0:
            raise invalid(f"the evaluation schema has more than {MAX_FIELDS} fields, too "
                          "many to ask for; look at it in the bundle")

    def others(self, rules: dict, inside: frozenset, path: tuple):
        """Note what the bundle says of names other than the ``properties`` at ``path``."""
        values = self.of_others(rules, inside)
        if values:
            self.other_names.append({"path": list(path), "values": values})

    def of_others(self, rules: dict, inside: frozenset) -> dict | None:
        extra = rules.get("additionalProperties")
        if extra is True:
            return {"types": _ANYTHING}
        return self.nested(extra, inside) if isinstance(extra, dict) else None

    def nested(self, entry: dict, inside: frozenset) -> dict:
        self.count()
        return self.shape(*self.followed(entry, inside))

    def fields(self, rules: dict, inside: frozenset = frozenset(), path: tuple = (), group=None):
        """Each property that is not an object with properties: what is required first, in that
        order, then by name. A plan does not keep the order in which its bundle wrote them.
        What is required of a ``group`` that is not required itself is so only if anything of
        it is given.
        """
        properties, required = rules.get("properties", {}), rules.get("required", [])
        others = rules.get("additionalProperties", {})
        others = others if isinstance(others, dict) else {}
        found = []
        for name in dict.fromkeys((*required, *sorted(properties))):
            entry, within, again = self.followed(properties.get(name, others), inside)
            said = {key: plans._text(entry[key], self.language)
                    for key in _ANNOTATIONS if key in entry}
            said = {"title": name.replace("_", " ").capitalize(), **said,
                    "required": name in required}
            at = (*path, name)
            if entry.get("properties") and not again:
                self.others(entry, within, at)
                found += self.fields(entry, within, at, said)
                continue
            self.count()
            found.append({
                "path": list(at), **said, **self.shape(entry, within, again),
                "null_if_unknown": not schema.validate(None, {**entry, "$defs": self.defs}),
                **({"group": group} if group else {})})
        return found

    def shape(self, entry: dict, inside: frozenset, again: bool = False) -> dict:
        """What a value has to be, apart from being null."""
        types = entry.get("type", "object" if "properties" in entry else None)
        if types is None:
            named = entry.get("enum", [entry["const"]] if "const" in entry else None)
            types = _ANYTHING if named is None else sorted({_type_of(value) for value in named})
        types = types if isinstance(types, list) else [types]
        shown = {"types": [kind for kind in types if kind != "null"]}
        if "enum" in entry:
            shown["choices"] = [choice for choice in entry["enum"] if choice is not None]
        shown |= {key: entry[key] for key in _LIMITS if key in entry}
        if again:
            return shown
        if isinstance(entry.get("items"), dict):
            shown["items"] = self.nested(entry["items"], inside)
        values = self.of_others(entry, inside)
        if values:
            shown["values"] = values
        if entry.get("properties"):
            shown["fields"] = self.fields(entry, inside)
        if set(shown.get("items", ())) == {"types", "choices"}:  # one list to choose from
            shown["choices"] = shown.pop("items")["choices"]
        return shown

    def followed(self, entry: dict, inside: frozenset) -> tuple:
        """``(entry, inside, again)``: ``entry`` with what its ``$ref`` leads to, its own words
        first, and the definitions it is inside of then. ``again`` if it was in one already.
        """
        again = False
        while "$ref" in entry:
            name = entry["$ref"].removeprefix(schema._REF_PREFIX)
            again = again or name in inside
            inside |= {name}
            entry = {**self.defs[name], **{k: v for k, v in entry.items() if k != "$ref"}}
        return entry, inside, again


def _type_of(value) -> str:
    return next(name for name, matches in schema._TYPES.items() if matches(value))


def _kinds(run: runs.Run, language: str) -> list:
    """What the plan measures, each with its unit and whether a value of it was recorded."""
    known = {record["data"]["kind"] for record in run.records if record["type"] == "observation"
             and "value" in record["data"] and not is_unknown(record["data"]["value"])}
    declared = run.plan["measurements"]
    return [{"kind": name, "title": plans._text(declared[name]["title"], language),
             "unit": declared[name]["unit"], "has_value": name in known}
            for name in sorted(declared)]


def _measured(ws: Workspace, run: runs.Run, language: str) -> list:
    """Every measurement of the run, with what was recorded as a correction of it."""
    observations = [r for r in run.records if r["type"] == "observation"]
    corrections = {}
    for record in observations:
        if record["data"]["kind"] == "correction" and "corrects" in record["data"]:
            corrections.setdefault(record["data"]["corrects"], []).append(record["data"]["note"])
    return [{
        "id": record["id"], "step_id": record["step_id"], **record["data"],
        "title": plans._text(run.plan["measurements"][record["data"]["kind"]]["title"], language),
        **states.moment(record), "after_run": record.get("after_run", False),
        "corrections": corrections.get(record["id"], [])}
        for record in observations if record["data"]["kind"] in run.plan["measurements"]]


def show(ws: Workspace, run_id: str, number: int | None = None) -> dict:
    """A review, the newest unless one is named, and the numbers of all."""
    run = runs.load(ws, run_id)
    kept = numbers(run)
    if number is None and kept:
        number = kept[-1]
    if number not in kept:
        which = "" if number is None else f" {number}"
        raise DoughjoError("not_found", f"there is no review{which} of {run_id!r}")
    return {**_read(ws, run, number), "numbers": kept}


# --- findings --------------------------------------------------------------------------

def _read_findings(ws: Workspace) -> journal.Journal:
    path = paths.contained(ws.root, _FINDINGS)
    if not path.exists():
        return journal.Journal([])
    read = journal.read(path)
    damage = read.damage
    for line, record in enumerate(read.records, 1):
        if damage is None and not (isinstance(record.get("id"), str)
                                   and type(record.get("revision")) is int):
            damage = {"line": line, "problem": "it is not a finding"}
    if damage:
        raise DoughjoError("corrupt", f"{path} is damaged at line {damage['line']}: "
                           f"{damage['problem']}. Nothing was changed; repair the line")
    return read


def _finding(ws: Workspace, given) -> dict:
    _fields(given, "a finding", ("statement", "status", "confidence", "bundle_id", "conditions",
                                 "runs"), ("id", "counter_evidence"))
    text(given["statement"], "statement")
    _one_of(given["status"], "status", STATUSES)
    _one_of(given["confidence"], "confidence", CONFIDENCE)
    paths.check_id(given["bundle_id"], "a bundle id")
    _texts(given["conditions"], "conditions", least=1)
    evidence = _texts(given["runs"], "runs", least=1)
    if len(set(evidence)) < len(evidence):
        raise invalid("a run is named twice in runs")
    for run_id in evidence:
        followed = runs.load(ws, run_id).plan["bundle"]["id"]
        if followed != given["bundle_id"]:
            raise invalid(f"the run {run_id!r} is one of {followed!r}, not of "
                           f"{given['bundle_id']!r}")
    if given["status"] == "supported" and len(evidence) < 2:
        raise invalid("a finding is supported by at least two runs; until then it is a "
                       "hypothesis")
    return {**given, "counter_evidence": _texts(given.get("counter_evidence", []),
                                                "counter_evidence")}


def _latest(records: list) -> dict:
    return {record["id"]: record for record in records}


def finding_add(ws: Workspace, given) -> dict:
    """Keep a finding, or with the ``id`` of one its next revision. Saying it again adds
    nothing.
    """
    with ws.lock():
        read = _read_findings(ws)
        finding = _finding(ws, given)
        latest = _latest(read.records)
        ident = finding.pop("id", None)
        if ident is not None and ident not in latest:
            raise DoughjoError("not_found", f"there is no finding {ident!r:.80}; leave the id "
                               "out for a new one")
        for old in latest.values():
            content = {key: value for key, value in old.items()
                       if key not in ("id", "revision", "recorded_at")}
            if ident in (None, old["id"]) and jsonio.dumps(content) == jsonio.dumps(finding):
                return {**old, "created": False, "warnings": []}
        record = {**finding, "id": ident or f"finding-{len(latest) + 1}",
                  "revision": latest[ident]["revision"] + 1 if ident else 1,
                  "recorded_at": ws.now()}
        path = ws.root / _FINDINGS
        if not path.exists():
            journal.write_bytes(path, b"")
        moved = journal.append(path, read, [record])
        warnings = [warning("record_cut_off", "the last finding was cut off before it was "
                                 f"complete; what there is of it is in {moved.name}",
                                 file=moved.name)] if moved else []
    return {**record, "created": True, "warnings": warnings}


def finding_list(ws: Workspace, every: bool = False) -> dict:
    """The newest revision of each finding, or every revision."""
    read = _read_findings(ws)
    warnings = [warning("record_cut_off", "the last finding was cut off before it was "
                             "complete, so it is not listed")] if read.tail else []
    return {"findings": read.records if every else list(_latest(read.records).values()),
            "warnings": warnings}
