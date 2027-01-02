"""Argument parsing and JSON output.

A command is ``doughjo [--workspace DIR] <group> <command>``; only ``guide`` and ``page`` have no
commands below them. Each group has a ``register(subparsers)`` function listed in ``GROUPS``; each
command sets ``handler``, a function of the parsed arguments that returns the ``data`` of the
answer, or a ``_Text``, which is printed as it is.
"""

import argparse
import contextlib
import json
import math
import os
import signal
import sys
import threading
from pathlib import Path

from . import (bundle, calc, catalog, export, history, install, jsonio, page, plan, reading,
               review, run, status, workspace)
from .deviation import heat_first
from .errors import EXIT_STATUS, DoughjoError
from .events import warning


class _Parser(argparse.ArgumentParser):
    """Reports a usage error as a ``DoughjoError`` instead of printing and exiting."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        kwargs.setdefault("formatter_class", argparse.RawDescriptionHelpFormatter)
        super().__init__(*args, **kwargs)

    def error(self, message):
        raise DoughjoError("usage", f"{self.prog}: {message}")


def _takes_input(parser, example, *, required=True, text="JSON object, or - for standard input"):
    """Add ``--input``, and below the help an ``example`` of what it may hold."""
    parser.add_argument("--input", required=required, metavar="FILE", help=text)
    def said(value):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(example, dict):
        lines = [f"{said(key)}: {said(value)}" for key, value in example.items()]
    else:
        lines = [said(value) for value in example]
    opening, closing = "{}" if isinstance(example, dict) else "[]"
    inner = ",\n ".join(lines)
    parser.epilog = f"example of --input:\n{opening}{inner}{closing}"


def _shows(parser, *examples):
    """Add ``examples`` of the whole command below the help."""
    parser.epilog = "examples:\n" + "\n".join(f"  doughjo {example}" for example in examples)


MAX_TEXT = 1000
# Options for words or a figure of a person. What follows one is its value, even if it begins
# with "-".
_FREE_TEXT = ("--text", "--statement", "--reason", "--note", "--value", "--temperature",
              "--max-temperature-c")


def _with_free_text(argv: list[str]) -> list[str]:
    """``argv`` with each free text joined to its option, so that none is read as an option."""
    joined, words = [], iter(argv)
    for word in words:
        value = next(words, None) if word in _FREE_TEXT else None
        joined.append(word if value is None else f"{word}={value}")
    return joined


def _one_line(value: str | None, option: str) -> str | None:
    """A text given as ``option``: one line, not too long, with nothing hidden in it."""
    if value is None:
        return None
    if not value.strip():
        raise DoughjoError("invalid", f"{option} is empty")
    if len(value) > MAX_TEXT:
        raise DoughjoError("invalid", f"{option} has {len(value)} characters; {MAX_TEXT} are "
                           "the most. Say it shorter, or make two notes")
    if value.splitlines() != [value]:
        raise DoughjoError("invalid", f"{option} must be one line, without a line break")
    for char in value:
        if jsonio.has_hidden(char):
            raise DoughjoError("invalid", f"{option} has a control or invisible character, "
                               f"U+{ord(char):04X}: leave it out")
    return value


def _number(value: str):
    """A number given as an option; what is wrong with it is said with the right form."""
    def read(text):
        try:
            number = float(text)
        except ValueError:
            return None
        return number if math.isfinite(number) else None

    number = read(value)
    if number is None:
        meant = value.replace(",", ".")
        raise argparse.ArgumentTypeError(
            f"{value!r:.80} is not a number: write it with digits and a decimal point, such as "
            f"{'24.5' if read(meant) is None else meant}")
    return int(number) if number.is_integer() else number


def _number_or_unknown(value: str):
    if value == "unknown":
        return workspace.unknown("not_known")
    try:
        return _number(value)
    except argparse.ArgumentTypeError as error:
        raise argparse.ArgumentTypeError(f"{error}, or 'unknown'") from None


def _input_value(args):
    """What ``--input`` gives, of whatever type."""
    if args.input == "-":
        return jsonio.decode(sys.stdin.buffer.read(jsonio.DEFAULT_MAX_BYTES + 1))
    return jsonio.load(args.input)


def _input_object(args) -> dict:
    """The object given by ``--input``, whatever its fields."""
    data = _input_value(args)
    if not isinstance(data, dict):
        raise DoughjoError("invalid", "input must be a JSON object")
    return data


def read_input(args, required=(), optional=()) -> dict:
    """The object given by ``--input``, holding only the named fields.

    An absent required field is returned as ``None``, for the callee to name.
    """
    data = _input_object(args)
    unknown = sorted(set(data) - set(required) - set(optional))
    if unknown:
        raise DoughjoError("invalid", f"unknown input field: {', '.join(unknown)}")
    return {**dict.fromkeys(required), **data}


def _percentages(args):
    return calc.bakers_percentages(**read_input(args, ["ingredients"]))


def _hydration(args):
    return calc.hydration(**read_input(args, ["ingredients"]))


def _scale(args):
    data = read_input(args, ["ingredients"],
                      ["flour_g", "dough_g", "pieces", "piece_g", "rounding_g"])
    return calc.scale(data.pop("ingredients"), **data)


def _bake_loss(args):
    data = read_input(args, ["input_g", "cooled_g", "input_cohort", "cooled_cohort"])
    percent = calc.bake_loss(**data)
    return {"bake_loss_percent": percent, "cohort": data["input_cohort"],
            "input_g": data["input_g"], "cooled_g": data["cooled_g"]}


def _water_temperature(args):
    return calc.water_temperature(
        **read_input(args, ["target_c", "flour_c", "room_c", "friction_c"]))


def _convert_yeast(args):
    return calc.convert_yeast(
        **read_input(args, ["mass_g", "source", "target", "factor", "factor_source"]))


_FLOUR_AND_WATER = [{"id": "flour", "role": "flour", "mass_g": 500},
                    {"id": "water", "role": "water", "mass_g": 300}]
_SALT = {"id": "salt", "role": "salt", "mass_g": 10}


def _register_calc(subparsers):
    group = subparsers.add_parser("calc", help="calculations; nothing is stored")
    commands = group.add_subparsers(dest="command", metavar="command", required=True)
    for name, handler, summary, example in (
        ("percentages", _percentages, "baker's percentages of ingredients",
         {"ingredients": [*_FLOUR_AND_WATER, _SALT]}),
        ("hydration", _hydration, "water over flour", {"ingredients": _FLOUR_AND_WATER}),
        ("scale", _scale, "scale ingredients to flour_g, dough_g, or pieces of piece_g each",
         {"ingredients": _FLOUR_AND_WATER, "pieces": 6, "piece_g": 80, "rounding_g": 1}),
        ("bake-loss", _bake_loss, "mass lost in baking by one cohort",
         {"input_g": 800, "cooled_g": 680, "input_cohort": "all 8", "cooled_cohort": "all 8"}),
        ("water-temperature", _water_temperature, "water temperature for a target",
         {"target_c": 25, "flour_c": 20, "room_c": 22, "friction_c": 6}),
        ("convert-yeast", _convert_yeast, "convert between yeast types by a stated factor",
         {"mass_g": 10, "source": "fresh", "target": "instant", "factor": 0.33,
          "factor_source": "the label"}),
    ):
        command = commands.add_parser(name, help=summary)
        _takes_input(command, example)
        command.set_defaults(handler=handler)


def _validate_bundle(args):
    loaded, findings = bundle.examine(args.path)
    if loaded is None:
        raise bundle.refusal(findings)
    return {"id": loaded.manifest["id"], "version": loaded.manifest["version"],
            "digest": loaded.digest, "findings": findings}


def _directory(args) -> Path:
    """The workspace directory; its parents are never searched."""
    return Path(args.workspace or os.environ.get("DOUGHJO_WORKSPACE") or ".")


def _open(args) -> workspace.Workspace:
    return workspace.open(_directory(args))


def _selected(opened: workspace.Workspace, bundle_id: str) -> dict | None:
    selected = opened.selected()
    return selected if selected and selected["id"] == bundle_id else None


def _check_update(args):
    opened = _open(args)
    return install.check_update(opened.root, args.id, _selected(opened, args.id))


def _install(args):
    opened = _open(args)
    return install.install(opened.root, args.id, catalog_id=args.catalog,
                           trust_source=args.trust_source, publishing=opened.lock)


def _update(args):
    opened = _open(args)
    return install.update(opened.root, args.id, trust_source=args.trust_source,
                          selected=_selected(opened, args.id), publishing=opened.lock)


def _installed_bundle(opened: workspace.Workspace, args) -> tuple:
    """``(reference, bundle)`` for an ID, a plan or a run, with its files checked."""
    if args.revision is not None and args.plan is None:
        raise DoughjoError("usage", "--revision is that of a plan: give it with --plan")
    if args.run is not None:
        used = run.load(opened, args.run).plan["bundle"]
    elif args.plan is not None:
        used = plan.get(opened, args.plan, args.revision)["plan"]["bundle"]
    else:
        used = install._current(opened.root, args.id, _selected(opened, args.id))["bundle"]
    reference = {key: used[key] for key in ("id", "version", "digest")}
    return reference, workspace.snapshot(opened, reference)


def _show_bundle(args):
    opened = _open(args)
    reference, loaded = _installed_bundle(opened, args)
    return {**reference, "path": str(loaded.root.resolve()),
            "selected": reference == opened.selected(),
            "workflows": [{"id": ident, "title": workflow["title"], "recipes": list(dict.fromkeys(
                recipe["id"] for recipe in loaded.recipes
                if loaded.only_workflow or recipe["workflow"] == ident))}
                          for ident, workflow in loaded.workflows.items()],
            "references": [{key: reference[key] for key in ("id", "title", "publisher")}
                           for reference in loaded.references.values()]}


def _read_bundle(args):
    names = list(args.names)
    args.id = None
    if args.plan is None and args.run is None:
        if not names:
            raise DoughjoError("usage", "name the bundle: an ID, --plan or --run")
        args.id = names.pop(0)
    if len(names) > 1:
        raise DoughjoError("usage", "bundle read prints one file at a time")
    reference, loaded = _installed_bundle(_open(args), args)
    if not names:
        return {**reference, **reading.files(loaded)}
    return _Text(reading.read(loaded, names[0], args.first))


def _catalog_add(args):
    data = read_input(args, ["id", "source"])
    return catalog.add(data["id"], data["source"])


def _register_catalog(subparsers):
    group = subparsers.add_parser("catalog", help="catalogues of bundles")
    commands = group.add_subparsers(dest="command", metavar="command", required=True)

    def command(name, handler, summary):
        parser = commands.add_parser(name, help=summary)
        parser.set_defaults(handler=handler)
        return parser

    _takes_input(command("add", _catalog_add, "add a catalogue and refresh it"), {
        "id": "mine", "source": {"type": "file", "path": "/path/to/catalog.json"}})
    command("remove", lambda args: catalog.remove(args.id), "remove a catalogue").add_argument(
        "id", metavar="ID")
    command("list", lambda args: catalog.list(), "the configured catalogues")
    command("status", lambda args: catalog.status(), "what the last refresh found")
    command("refresh", lambda args: catalog.refresh(args.id), "fetch catalogues").add_argument(
        "id", metavar="ID", nargs="?")
    command("discover", lambda args: catalog.discover(args.offline),
            "refresh and list the bundles on offer").add_argument(
        "--offline", action="store_true", help="fetch nothing")


def _register_bundle(subparsers):
    group = subparsers.add_parser("bundle", help="product bundles")
    commands = group.add_subparsers(dest="command", metavar="command", required=True)
    command = commands.add_parser("validate", help="check a bundle directory")
    command.add_argument("path", metavar="PATH", help="directory that holds bundle.json")
    command.set_defaults(handler=_validate_bundle)

    def command(name, handler, summary, *, bundle_id=True, catalog_option=False, trust=False):
        parser = commands.add_parser(name, help=summary)
        parser.set_defaults(handler=handler)
        if bundle_id:
            parser.add_argument("id", metavar="ID")
        if catalog_option:
            parser.add_argument("--catalog", metavar="C", help="the catalogue that lists it")
        if trust:  # not required here: without it the answer states the string to pass
            parser.add_argument("--trust-source", metavar="SOURCE",
                                help="the source string that 'bundle inspect' prints")
        return parser

    command("list", lambda args: {"bundles": install.installed(_open(args).root)},
            "installed bundles", bundle_id=False)
    command("inspect", lambda args: install.inspect(_open(args).root, args.id, args.catalog),
            "a catalogue entry, without fetching", catalog_option=True)
    command("resolve", lambda args: install.resolve(args.id, args.catalog),
            "fetch and check without installing", catalog_option=True)
    command("install", _install, "install from a trusted source",
            catalog_option=True, trust=True)
    command("check-update", _check_update, "what the recorded source has changed")
    command("update", _update, "install the newer version beside the old one", trust=True)
    select = command("select", lambda args: workspace.select_bundle(
        _open(args), args.id, args.version, args.digest),
        "use an installed snapshot and its recipes")
    select.add_argument("--version", metavar="V")
    select.add_argument("--digest", metavar="PREFIX", help="the start of the digest")
    show = command("show", _show_bundle, "the folder, workflows and references of an installed "
                   "bundle, or of the one that a plan or run uses", bundle_id=False)
    which = show.add_mutually_exclusive_group(required=True)
    which.add_argument("id", metavar="ID", nargs="?", help="the selected version, else the newest")
    which.add_argument("--plan", metavar="PLAN")
    which.add_argument("--run", metavar="RUN")
    show.add_argument("--revision", type=int, metavar="N", help="of the plan; default: the latest")
    read = command("read", _read_bundle, "list the text files of an installed bundle, or of the "
                   "one that a plan or run uses, or print one of them", bundle_id=False)
    read.usage = ("%(prog)s [-h] (ID | --plan PLAN [--revision N] | --run RUN) [FILE] "
                  "[--from N]")
    read.add_argument("names", metavar="ID, FILE", nargs="*",
                      help="the bundle, unless --plan or --run is given, and one of its files")
    which = read.add_mutually_exclusive_group()
    which.add_argument("--plan", metavar="PLAN")
    which.add_argument("--run", metavar="RUN")
    read.add_argument("--revision", type=int, metavar="N", help="of the plan; default: the latest")
    read.add_argument("--from", dest="first", type=int, default=1, metavar="N",
                      help="the line to begin with")
    _shows(read, "bundle read bundle-id", "bundle read bundle-id knowledge/first.md",
           "bundle read --run 2027-01-02-1 instructions.md --from 241")


def _register_guide(subparsers):
    parser = subparsers.add_parser("guide", help="print what a coach has to know")
    parser.add_argument("name", metavar="NAME", nargs="?", help="without it the names are listed")
    parser.set_defaults(handler=lambda args: (
        reading.guides() if args.name is None else _Text(reading.guide(args.name))))
    _shows(parser, "guide", "guide coaching-contract")


def _group(subparsers, name, summary):
    """A group of commands; returns the function that adds one."""
    group = subparsers.add_parser(name, help=summary)
    commands = group.add_subparsers(dest="command", metavar="command", required=True)

    def command(name, handler, summary, *, example=None):
        """``example`` is given for a command that needs ``--input``."""
        parser = commands.add_parser(name, help=summary)
        parser.set_defaults(handler=handler)
        if example is not None:
            _takes_input(parser, example)
        return parser

    return command


def _register_workspace(subparsers):
    command = _group(subparsers, "workspace", "the directory that holds your records")
    init = command("init", lambda args: workspace.init(
        _directory(args), args.language, args.timezone), "create .doughjo here")
    init.add_argument("--language", metavar="CODE", help="such as en or de")
    init.add_argument("--timezone", metavar="AREA/CITY")
    command("show", lambda args: _open(args).info, "the workspace")


# Few things in a kitchen are made for more than 300 °C, and those that are, such as stone or
# steel, are only asked about once. A limit in °F is usually between 350 and 550, so a higher
# threshold would let most of those pass.
_PLAUSIBLE_LIMIT_C = 300


def _limit_warnings(patch: dict, after: dict) -> list:
    """What to look at again in the temperature limits that ``patch`` set or left as they were."""
    said, equipment = [], patch.get("equipment", {})
    for name, facts in equipment.items():
        if not isinstance(facts, dict) or name not in after.get("equipment", {}):
            continue
        limit = after["equipment"][name].get("max_temperature_c")
        if limit is None or workspace.is_unknown(limit):
            continue
        if "max_temperature_c" not in facts:
            if facts.get("available") is True:
                said.append(warning(
                    "rating_kept", f"{name!r} still counts as standing up to {limit:g} °C, which "
                    "was recorded before. If it is another one now, record its own limit with "
                    f"'doughjo profile equipment {name} --max-temperature-c', or 'unknown'",
                    equipment=name, max_temperature_c=limit))
        elif limit > _PLAUSIBLE_LIMIT_C:
            celsius = math.floor((limit - 32) * 5 / 9)
            said.append(warning(
                "rating_implausible", f"{limit:g} °C is recorded for {name!r}, which is more than "
                f"most things can stand. Is it °F on the label? {limit:g} °F is {celsius} °C: "
                "record that then", equipment=name, max_temperature_c=limit,
                if_fahrenheit_c=celsius))
    return said


def _register_profile(subparsers):
    command = _group(subparsers, "profile", "what is known about you and your kitchen")
    command("get", lambda args: workspace.profile_get(_open(args)), "the current profile")

    def update(args):
        patch = _input_object(args)
        record = workspace.profile_update(_open(args), patch, args.expect_revision)
        return {**record, "warnings": _limit_warnings(patch, record["data"])}
    command("update", update,
        "apply a JSON merge patch", example={"equipment": {
            "tray": {"available": True, "max_temperature_c": 230}}}).add_argument(
        "--expect-revision", type=int, metavar="N", help="the revision the patch changes")

    available = {"yes": True, "no": False, "unknown": workspace.unknown("not_known")}

    def equipment(args):
        facts = {} if args.available is None else {"available": available[args.available]}
        if args.max_temperature_c is not None:
            facts["max_temperature_c"] = args.max_temperature_c
        if not facts:
            raise DoughjoError("usage", "say what is known: --available, --max-temperature-c "
                               "or both")
        opened = _open(args)
        known = plan.equipment_of_bundle(opened)
        patch = {"equipment": {args.id: facts}}
        record = workspace.profile_update(opened, patch, args.expect_revision)
        said = _limit_warnings(patch, record["data"])
        return {**record, "warnings": said if known is None or args.id in known else [warning(
            "equipment_not_in_bundle", f"it is kept, but the selected bundle uses no {args.id!r}, "
            f"so its plans do not look at it. It uses: {', '.join(known) or 'nothing'}",
            equipment=args.id, known=known), *said]}

    one = command("equipment", equipment, "what is known of one thing in your kitchen; the rest "
                  "of the profile stays")
    one.add_argument("id", metavar="ID", help="its name in the bundle")
    one.add_argument("--available", choices=tuple(available))
    one.add_argument("--max-temperature-c", type=_number_or_unknown, metavar="N",
                     help="the highest temperature it can stand in °C, or 'unknown'")
    one.add_argument("--expect-revision", type=int, metavar="R",
                     help="the revision of the profile this changes")
    _shows(one, "profile equipment tray --available yes --max-temperature-c 230 "
           "--expect-revision 1", "profile equipment tray --max-temperature-c unknown "
           "--expect-revision 2")


_RECIPE = {
    "schema_version": 1, "id": "my-own", "revision": 1, "parent_revision": None,
    "bundle": {"id": "bundle-id", "version": "0.1.0", "digest": "as 'recipe get' shows it"},
    "title": "My own", "goal": "a crisper crust", "status": "hypothesis",
    "hypothesis": "more water helps", "changes": ["more water"], "ingredients": [
        {"id": "water", "name": "Water", "role": "water", "mass_g": 310, "optional": False}],
    "pieces": {"count": 8, "target_mass_g": 95}, "formula": {}, "step_overrides": {},
    "sources": ["my notes"]}


def _register_recipe(subparsers):
    command = _group(subparsers, "recipe", "recipes and their revisions")
    command("list", lambda args: {"recipes": workspace.recipe_list(_open(args))},
            "every stored revision")
    get = command("get", lambda args: workspace.recipe_get(
        _open(args), args.id, args.revision, args.bundle), "one recipe")
    get.add_argument("id", metavar="ID")
    get.add_argument("--revision", type=int, metavar="N", help="default: the latest")
    get.add_argument("--bundle", metavar="ID", help="the bundle it belongs to")
    command("create", lambda args: workspace.recipe_create(_open(args), _input_object(args)),
            "store a new recipe or revision; begin with what 'recipe get' shows",
            example=_RECIPE)
    command("validate", lambda args: workspace.recipe_validate(_open(args), _input_object(args)),
            "check a recipe without storing it", example=_RECIPE)


def _register_plan(subparsers):
    command = _group(subparsers, "plan", "plans and their approval")

    def shown(args, opened, made, findings=None, **more):
        """A plan as one command answers with it: compact, or with --full the stored one."""
        language = plan.language_of(opened, args.language)
        if args.full:
            if findings is None:
                return {"plan": made, **more} if more else made
            return {"plan": made, "findings": findings, **more}
        return {**plan.view(opened, made["id"], made["revision"], language, findings), **more}

    def create(args):
        opened = _open(args)
        plan.language_of(opened, args.language)  # refused before anything is written
        made = plan.create(
            opened, args.recipe, args.revision,
            None if args.input is None else _input_object(args),
            bundle_id=args.bundle, plan_id=args.plan)
        return shown(args, opened, made)

    def get(args):
        opened = _open(args)
        record = plan.get(opened, args.id, args.revision)
        approval = record["approval"]
        return shown(args, opened, record["plan"], approved=approval is not None,
                     approval=approval)

    def validate(args):
        opened = _open(args)
        language = plan.language_of(opened, args.language)
        checked = plan.validate(opened, args.id, args.revision, language)
        made = plan.get(opened, args.id, checked["revision"])["plan"]
        return shown(args, opened, made, checked["findings"],
                     approved=checked["approved"], profile_revision=checked["profile_revision"])

    def answering(name, handler, summary):
        parser = command(name, handler, summary)
        parser.add_argument("--language", metavar="CODE", help="default: the profile's, else en")
        parser.add_argument("--full", action="store_true", help="the stored plan")
        return parser

    made = answering("create", create, "resolve a recipe into a plan")
    made.add_argument("--recipe", required=True, metavar="ID")
    made.add_argument("--revision", type=int, metavar="N", help="of the recipe; default: latest")
    made.add_argument("--bundle", metavar="ID", help="the bundle of the recipe")
    made.add_argument("--plan", metavar="PLAN", help="write the next revision of this plan")
    _takes_input(made, {"step_overrides": {"prepare": {"duration_minutes": {
        "min": 10, "max": 20}}}, "note": "guests come at four"}, required=False)
    for name, handler, summary in (("get", get, "a plan and its approval"),
                                   ("validate", validate, "its findings as of now")):
        parser = answering(name, handler, summary)
        parser.add_argument("id", metavar="PLAN")
        parser.add_argument("--revision", type=int, metavar="N", help="default: the latest")

    def approve(args):
        said = _one_line(args.statement, "--statement")
        if said is None:
            said = read_input(args, ["statement"])["statement"]
        return plan.approve(_open(args), args.id, args.revision, said)

    approved = command("approve", approve, "record that the user agreed")
    words = approved.add_mutually_exclusive_group(required=True)
    words.add_argument("--statement", metavar="TEXT", help="what the user said, in their words")
    _takes_input(words, {"statement": "yes, just like that"}, required=False)
    _shows(approved, "plan approve plan-id --revision 1 --statement 'yes, just like that'")
    approved.epilog += f"\n\n{words.epilog}"
    approved.add_argument("id", metavar="PLAN")
    approved.add_argument("--revision", type=int, required=True, metavar="N")

    def listed(args):
        opened = _open(args)
        return run.plan_list(opened, plan.language_of(opened, args.language))
    command("list", listed, "every plan, the newest first, and the runs of it").add_argument(
        "--language", metavar="CODE", help="default: the profile's, else en")


def _register_run(subparsers):
    command = _group(subparsers, "run", "what happens while a plan is carried out")

    def shown(opened, args, run_id, result=None):
        """The status of a run, with what the command did and has to say."""
        answer = status.status(opened, run_id, language=args.language, full=args.full)
        result = dict(result or {})
        said = result.pop("warnings", [])
        # What the status says too is said once, in the language of the answer.
        again = [(entry["code"], entry["values"]) for entry in answer["warnings"]]
        answer["warnings"] = heat_first([entry for entry in said if (
            entry["code"], entry["values"]) not in again] + answer["warnings"])
        return {**answer, **result}

    def opened_for(args):
        opened = _open(args)
        if args.language is not None:
            plan.language_of(opened, args.language)  # refused before anything is written
        return opened

    def given_by(args, **more) -> dict:
        """The object of ``--input`` and the options that stand for fields of it."""
        given = {} if getattr(args, "input", None) is None else _input_object(args)
        options = {"occurred_at": args.at, "time_precision": args.precision,
                   "minutes_ago": args.minutes_ago, **more}
        for key, value in options.items():
            if value is not None:
                if key in given:
                    raise DoughjoError("usage", f"{key} is given in --input and as an option")
                given[key] = value
        return given

    def start(args):
        opened = opened_for(args)
        given = given_by(args, event_id=args.event_id)
        other = sorted(set(given) - {"event_id", "occurred_at", "time_precision",
                                     "minutes_ago"})
        if other:
            raise DoughjoError("invalid", f"unknown input field: {', '.join(other)}")
        result = run.start(opened, args.plan, args.revision, **given)
        return shown(opened, args, result["run_id"], result)

    def record(args):
        opened, given = opened_for(args), _input_value(args)
        for event in given if isinstance(given, list) else [given]:
            kind = event.get("type") if isinstance(event, dict) else None
            for ending, name in (("finished", "finish"), ("abandoned", "abandon")):
                if kind == ending:  # so that leave to take notes is not leave to end a run
                    raise DoughjoError("invalid", f"a run is not ended by an event: use 'doughjo "
                                       f"run {name} {args.run}'. Nothing was recorded")
        result = run.append(opened, args.run, given, args.expect_version)
        return shown(opened, args, args.run, result)

    def short_form(kind):
        def handler(args):
            opened = opened_for(args)
            step = getattr(args, "step", None)
            event = given_by(args, id=args.event_id, step_id=step, type=kind)
            if kind == "abandoned":
                result = run.abandon(opened, args.run, event, args.expect_version)
                if result.get("damaged"):
                    return result
            else:
                if kind == "step_completed":
                    data = event.get("data", {})
                    if isinstance(data, dict):  # if not, it is refused with the rest
                        event["data"] = {"basis": args.basis, **data}
                result = run.append(opened, args.run, event, args.expect_version)
            return shown(opened, args, args.run, result)
        return handler

    def noted(event_of):
        """A handler that records what ``event_of`` makes of the arguments, without any JSON."""
        def handler(args):
            opened = opened_for(args)
            event = {**given_by(args, id=args.event_id), **event_of(args)}
            if getattr(args, "late", False):
                event["late"] = True
            result = run.append(opened, args.run, event, args.expect_version)
            return shown(opened, args, args.run, result)
        return handler

    def words(args, name) -> dict:
        """``{name: text}`` of a free text, or nothing if it was not given."""
        value = _one_line(getattr(args, name), f"--{name}")
        return {} if value is None else {name: value}

    not_said = workspace.unknown("not_asked")

    def at(args):
        kind = "beginning_corrected" if args.correct else "reconciled"
        return {"type": kind, "step_id": args.step,
                "data": {"reason": not_said, **words(args, "reason")}}

    def changed(args):
        return {"type": "deviation_reported", "data": words(args, "statement"),
                **({} if args.step is None else {"step_id": args.step})}

    def skip(args):
        return {"type": "step_skipped", "step_id": args.step, "data": words(args, "reason")}

    def heat(args):
        now = {"off": True} if args.off else {"temperature_c": args.temperature}
        return {"type": "deviation_reported", "data": {
            "statement": not_said, **words(args, "statement"),
            "heat": {"equipment": args.equipment, **now}}}

    def prepare(args):
        return {"type": f"preparation_{args.what}", "data": {
            "preparation_id": args.preparation, **words(args, "note")}}

    def note(args):
        data = {"kind": _one_line(args.kind, "--kind"), "note": _one_line(args.text, "--text")}
        if args.value is not None:
            data["value"] = args.value
        return {"type": "observation", "data": data,
                **({} if args.step is None else {"step_id": args.step})}

    def reopen(args):
        return {"type": "step_reopened", "step_id": args.step, "data": words(args, "reason")}

    def attach(args):
        opened = opened_for(args)
        given = {} if args.input is None else _input_object(args)
        result = run.attach(opened, args.run, args.file, given, args.expect_version)
        return shown(opened, args, args.run, result)

    def answering(name, handler, summary, *, run_id=True, writes=True, timed=False,
                  late=False, example=None, examples=()):
        """``example`` is that of ``--input``; ``examples`` are what follows the run in a command
        that takes no JSON."""
        parser = command(name, handler, summary)
        if run_id:
            parser.add_argument("run", metavar="RUN")
        parser.add_argument("--language", metavar="CODE", help="default: the profile's, else en")
        parser.add_argument("--full", action="store_true", help="with the plan and every event")
        if writes:
            parser.add_argument("--expect-version", type=int, metavar="N",
                                help="the state_version this is based on")
        if timed:
            parser.add_argument("--at", metavar="TIME", help="'now', or a time with its offset")
            parser.add_argument("--precision", choices=("exact", "approximate"),
                                help="needed with a time of --at")
            parser.add_argument("--minutes-ago", type=float, metavar="N")
            parser.add_argument("--event-id", metavar="ID", help="makes a repeat harmless")
        if late:
            parser.add_argument("--late", action="store_true", help="it was so earlier, and other "
                                "things were recorded since; needs the time")
        if examples:
            _shows(parser, *(f"run {name} 2027-01-02-1 {example}" for example in examples))
        elif timed:
            _takes_input(parser, example, required=False,
                         text="other fields of the event as JSON, or - for standard input")
        return parser

    begun = answering("start", start, "begin a run of an approved plan", run_id=False,
                      writes=False, timed=True,
                      example={"minutes_ago": 5})
    begun.add_argument("--plan", required=True, metavar="ID")
    begun.add_argument("--revision", required=True, type=int, metavar="N")
    answering("status", lambda args: shown(opened_for(args), args, args.run),
              "where a run is and what is due", run_id=False, writes=False).add_argument(
        "run", metavar="RUN", nargs="?", help="default: the one that is not finished")
    _takes_input(answering("event", record, "record an event, or a list of them as one"), [
        {"type": "observation", "occurred_at": "now", "data": {
            "kind": "surface", "note": "smooth"}},
        {"type": "observation", "data": {"kind": "room", "value": 21}}],
        text="JSON, or - for standard input")
    advanced = answering("advance", short_form("step_completed"), "the current step is done",
                         timed=True, example={"data": {"note": "a little sticky"}})
    advanced.add_argument("--step", required=True, metavar="ID", help="the step that is done")
    advanced.add_argument("--basis", required=True, choices=("user_confirmed", "user_reported"),
                          help="whether they were asked and said yes, or told it themselves")
    parser = answering("at", noted(at), "they are at this step already, and those before it "
                       "are over; the time is when it began", timed=True, examples=(
                           "--step prepare --minutes-ago 5",
                           "--step prepare --reason 'We began while we talked'",
                           "--step prepare --correct --minutes-ago 20"))
    parser.add_argument("--correct", action="store_true",
                        help="the step is the current one already, and only the time it began was "
                        "wrong; without a time it is then not known")
    parser.add_argument("--step", required=True, metavar="ID", help="the step they are at")
    parser.add_argument("--reason", metavar="TEXT", help="in their words, if they said why")
    parser = answering("heat", noted(heat), "what a thing is set to now, or that it is off",
                       timed=True, late=True, examples=(
                           "--equipment tray --temperature 220 --at now",
                           "--equipment tray --off --at now --statement 'I turned it off'"))
    parser.add_argument("--equipment", required=True, metavar="ID")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--temperature", type=_number, metavar="N", help="in °C")
    which.add_argument("--off", action="store_true")
    parser.add_argument("--statement", metavar="TEXT", help="in their words")
    parser = answering("changed", noted(changed), "something was done in another way than "
                       "planned; for another temperature use heat", timed=True, late=True,
                       examples=("--statement 'I added two spoons of flour' --at now",
                                 "--statement 'Half the salt' --step prepare"))
    parser.add_argument("--statement", required=True, metavar="TEXT", help="in their words")
    parser.add_argument("--step", metavar="ID", help="default: the current one")
    parser = answering("skip", noted(skip), "the current step is left out", timed=True, examples=(
        "--step prepare --reason 'It was done already' --at now",))
    parser.add_argument("--step", required=True, metavar="ID", help="the step that is left out")
    parser.add_argument("--reason", required=True, metavar="TEXT")
    parser = answering("prepare", noted(prepare), "a preparation was started or is done",
                       timed=True, late=True, examples=(
                           "--preparation preheat --started --at now",
                           "--preparation preheat --done --at now --note 'The light went out'"))
    parser.add_argument("--preparation", required=True, metavar="ID")
    which = parser.add_mutually_exclusive_group(required=True)
    for what in ("started", "done"):
        which.add_argument(f"--{what}", dest="what", action="store_const", const=what)
    parser.add_argument("--note", metavar="TEXT")
    parser = answering("note", noted(note), "what was seen or measured", timed=True, late=True,
                       examples=("--text 'It is still sticky' --at now",
                                 "--text 'By the window' --kind room_temperature --value 21.5"))
    parser.add_argument("--text", required=True, metavar="TEXT",
                        help=f"one line of at most {MAX_TEXT} characters")
    parser.add_argument("--kind", default="note", metavar="KIND",
                        help="a measurement of the plan, or a word of your own; default: note")
    parser.add_argument("--value", type=_number, metavar="N", help="in the unit of the plan")
    parser.add_argument("--step", metavar="ID", help="default: the current one")
    parser = answering("reopen", noted(reopen), "a step was recorded as over by mistake",
                       timed=True, examples=("--step prepare --reason 'I had meant another'",))
    parser.add_argument("--step", required=True, metavar="ID", help="the step that goes on")
    parser.add_argument("--reason", required=True, metavar="TEXT")
    for name, kind, summary, key in (
        ("pause", "paused", "pause the conversation; time goes on", "note"),
        ("resume", "resumed", "go on after a pause", "note"),
        ("finish", "finished", "every step is over", "note"),
        ("abandon", "abandoned", "give a run up, a damaged one too", "reason"),
    ):
        answering(name, short_form(kind), summary, timed=True,
                  example={"data": {key: "the phone rang"}})
    attached = answering("attach", attach, "keep a picture with the run")
    attached.add_argument("file", metavar="FILE", help="jpg, png, heic or webp")
    _takes_input(attached, {"note": "from the side", "step_id": "prepare"}, required=False)
    command("rebuild", lambda args: run.rebuild(_open(args), args.run),
            "write the snapshot of a run again").add_argument("run", metavar="RUN")


def _register_review(subparsers):
    command = _group(subparsers, "review", "what is thought of a run that is over")
    save = command("save", lambda args: review.save(_open(args), args.run, _input_object(args)),
                   "keep a review", example={
        "target": "a crisp crust", "evaluation": {"as 'review form' asks": 4},
        "cooling_minutes": 40, "observations": ["paler than last time"],
        "hypotheses": [{"statement": "it was too short", "confidence": "low",
                        "support": ["it was pale"], "alternatives": ["too cool"]}]})
    save.add_argument("run", metavar="RUN")
    form = command("form", lambda args: review.form(_open(args), args.run, args.language),
                   "what to ask for a review, and what was measured")
    form.add_argument("run", metavar="RUN")
    form.add_argument("--language", metavar="CODE", help="default: the profile's, else en")
    show = command("show", lambda args: review.show(_open(args), args.run, args.number),
                   "a review")
    show.add_argument("run", metavar="RUN")
    show.add_argument("--number", type=int, metavar="N", help="default: the newest")


def _register_findings(subparsers):
    command = _group(subparsers, "findings", "what several runs have shown")
    command("add", lambda args: review.finding_add(_open(args), _input_object(args)),
            "keep a finding, or with its id a new revision", example={
                "statement": "longer is crisper", "status": "hypothesis", "confidence": "low",
                "bundle_id": "bundle-id", "conditions": ["a kitchen at 22 °C"],
                "runs": ["2027-01-02-1"]})
    command("list", lambda args: review.finding_list(_open(args), args.all),
            "the newest revision of each").add_argument(
        "--all", action="store_true", help="every revision")


def _register_history(subparsers):
    command = _group(subparsers, "history", "the runs so far")
    command("list", lambda args: history.history_list(_open(args)), "every run")
    compare = command("compare", lambda args: history.compare(_open(args), args.a, args.b),
                      "what was different between two runs")
    compare.add_argument("a", metavar="RUN_A")
    compare.add_argument("b", metavar="RUN_B")


def _register_export(subparsers):
    command = _group(subparsers, "export", "records as Markdown and JSON in a new directory")
    for kind, what in (("recipe", "recipes, their latest revisions"), ("run", "runs"),
                       ("plan", "a plan, as a sheet to follow on paper"),
                       ("review", "the newest reviews of runs"), ("profile", "the profile")):
        parser = command(kind, lambda args, kind=kind: export.export(
            _open(args), kind, getattr(args, "ids", []), args.to,
            getattr(args, "include_personal", False), args.language,
            getattr(args, "revision", None)), what)
        if kind == "plan":
            parser.add_argument("ids", metavar="PLAN", nargs=1)
            parser.add_argument("--revision", type=int, metavar="N", help="default: the latest")
            _shows(parser, "export plan plan-id --revision 2 --to sheet --language de")
        elif kind != "profile":
            parser.add_argument("ids", metavar="ID" if kind == "recipe" else "RUN", nargs="+")
        parser.add_argument("--to", required=True, metavar="DIR", help="a directory to be made")
        parser.add_argument("--language", metavar="CODE", help="default: the profile's, else en")
        if kind in ("run", "plan"):
            parser.add_argument("--include-personal", action="store_true",
                                help="with the profile and all free notes"
                                + (", and the pictures" if kind == "run" else ""))


def _register_page(subparsers):
    parser = subparsers.add_parser("page", help="a recipe with its steps and pictures as one "
                                   "HTML file")
    parser.set_defaults(handler=lambda args: page.make(
        _open(args), args.id, args.revision, bundle_id=args.bundle, language=args.language,
        share=args.share, with_bakes=args.with_bakes, to=args.to, show=args.open))
    parser.add_argument("id", metavar="RECIPE")
    parser.add_argument("--revision", type=int, metavar="N", help="default: the latest")
    parser.add_argument("--bundle", metavar="ID", help="the bundle it belongs to")
    parser.add_argument("--language", metavar="CODE", help="default: the profile's, else en")
    parser.add_argument("--share", action="store_true", help="without your bakes, photos and "
                        "ratings; needs --to")
    parser.add_argument("--with-bakes", action="store_true", help="with --share: with them, and "
                        "without the metadata of the photos")
    parser.add_argument("--to", metavar="FILE", help="a new file; default: the page kept in the "
                        "workspace, which is replaced")
    parser.add_argument("--open", action="store_true", help="show it in the browser")
    _shows(parser, "page recipe-id --open", "page recipe-id --share --to recipe.html")


GROUPS = (_register_workspace, _register_profile, _register_calc, _register_catalog,
          _register_bundle, _register_guide, _register_recipe, _register_plan, _register_run,
          _register_review, _register_findings, _register_history, _register_export,
          _register_page)


def _parser() -> _Parser:
    parser = _Parser(prog="doughjo")
    parser.add_argument("--workspace", metavar="DIR", help="workspace directory")
    subparsers = parser.add_subparsers(dest="group", metavar="group", required=True)
    for register in GROUPS:
        register(subparsers)
    return parser


class _Text(str):
    """An answer to be printed as it is, not as JSON."""


def _emit(answer) -> None:
    # Bytes, so the locale has no say. An argument that was not UTF-8 is escaped.
    text = answer if isinstance(answer, _Text) else jsonio.dumps(answer) + "\n"
    sys.stdout.flush()
    sys.stdout.buffer.write(text.encode("utf-8", "backslashreplace"))
    sys.stdout.buffer.flush()


_STOPPING = (signal.SIGTERM, signal.SIGHUP)


class _Stopped(BaseException):
    """A signal to end, raised so that what is running is cleaned up on the way out."""


def _ignore_stopping() -> None:
    """A second signal must not cut the clean-up or the answer short."""
    if threading.current_thread() is threading.main_thread():
        for number in _STOPPING:
            signal.signal(number, signal.SIG_IGN)


def _stop(number, frame):
    _ignore_stopping()
    raise _Stopped(signal.Signals(number).name)


@contextlib.contextmanager
def _stoppable():
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    # What the caller ignores stays ignored, as SIGHUP is under nohup.
    previous = {number: signal.signal(number, _stop) for number in _STOPPING
                if signal.getsignal(number) != signal.SIG_IGN}
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def _fail(code, message, details=None) -> int:
    _ignore_stopping()
    _emit({"ok": False, "error": {"code": code, "message": message, "details": details}})
    return EXIT_STATUS[code]


def main(argv: list[str]) -> int:
    with _stoppable():
        try:
            args = _parser().parse_args(_with_free_text(argv))
            data = args.handler(args)
            _ignore_stopping()
            _emit(data if isinstance(data, _Text) else {"ok": True, "data": data})
        except SystemExit as stop:  # --help has printed its text
            return stop.code
        except DoughjoError as error:
            return _fail(error.code, error.message, error.details)
        except _Stopped as stop:
            return _fail("internal", f"stopped by {stop}; nothing was left half done")
        except Exception as error:
            return _fail("internal", f"unexpected fault: {type(error).__name__}: {error}")
        return 0
