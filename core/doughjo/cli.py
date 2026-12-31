"""Argument parsing and JSON output.

A command is ``doughjo [--workspace DIR] <group> <command>``. Each group has a
``register(subparsers)`` function listed in ``GROUPS``; each command sets ``handler``,
a function of the parsed arguments that returns the ``data`` of the answer.
"""

import argparse
import contextlib
import os
import signal
import sys
import threading
from pathlib import Path

from . import (bundle, calc, catalog, export, history, install, jsonio, plan, review, run,
               status, workspace)
from .errors import EXIT_STATUS, DoughjoError


class _Parser(argparse.ArgumentParser):
    """Reports a usage error as a ``DoughjoError`` instead of printing and exiting."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def error(self, message):
        raise DoughjoError("usage", f"{self.prog}: {message}")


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


def _register_calc(subparsers):
    group = subparsers.add_parser("calc", help="calculations; nothing is stored")
    commands = group.add_subparsers(dest="command", metavar="command", required=True)
    for name, handler, summary in (
        ("percentages", _percentages, "baker's percentages of ingredients"),
        ("hydration", _hydration, "water over flour"),
        ("scale", _scale, "scale ingredients to a flour mass, dough mass or piece count"),
        ("bake-loss", _bake_loss, "mass lost in baking by one cohort"),
        ("water-temperature", _water_temperature, "water temperature for a target"),
        ("convert-yeast", _convert_yeast, "convert between yeast types by a stated factor"),
    ):
        command = commands.add_parser(name, help=summary)
        command.add_argument("--input", required=True, metavar="FILE",
                             help="JSON object, or - for standard input")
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

    command("add", _catalog_add, "add a catalogue and refresh it").add_argument(
        "--input", required=True, metavar="FILE",
        help='{"id": ..., "source": {...}} as JSON, or - for standard input')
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


def _group(subparsers, name, summary):
    """A group of commands; returns the function that adds one."""
    group = subparsers.add_parser(name, help=summary)
    commands = group.add_subparsers(dest="command", metavar="command", required=True)

    def command(name, handler, summary, *, takes_input=False):
        parser = commands.add_parser(name, help=summary)
        parser.set_defaults(handler=handler)
        if takes_input:
            parser.add_argument("--input", required=True, metavar="FILE",
                                help="JSON object, or - for standard input")
        return parser

    return command


def _register_workspace(subparsers):
    command = _group(subparsers, "workspace", "the directory that holds your records")
    init = command("init", lambda args: workspace.init(
        _directory(args), args.language, args.timezone), "create .doughjo here")
    init.add_argument("--language", metavar="CODE", help="such as en or de")
    init.add_argument("--timezone", metavar="AREA/CITY")
    command("show", lambda args: _open(args).info, "the workspace")


def _register_profile(subparsers):
    command = _group(subparsers, "profile", "what is known about you and your kitchen")
    command("get", lambda args: workspace.profile_get(_open(args)), "the current profile")
    command("update", lambda args: workspace.profile_update(
        _open(args), _input_object(args), args.expect_revision),
        "apply a JSON merge patch", takes_input=True).add_argument(
        "--expect-revision", type=int, metavar="N", help="the revision the patch changes")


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
            "store a new recipe or revision", takes_input=True)
    command("validate", lambda args: workspace.recipe_validate(_open(args), _input_object(args)),
            "check a recipe without storing it", takes_input=True)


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
    made.add_argument("--input", metavar="FILE",
                      help='{"step_overrides": ..., "note": ...}, or - for standard input')
    for name, handler, summary in (("get", get, "a plan and its approval"),
                                   ("validate", validate, "its findings as of now")):
        parser = answering(name, handler, summary)
        parser.add_argument("id", metavar="PLAN")
        parser.add_argument("--revision", type=int, metavar="N", help="default: the latest")

    def approve(args):
        data = read_input(args, ["statement"])
        return plan.approve(_open(args), args.id, args.revision, data["statement"])

    approved = command("approve", approve, "record that the user agreed", takes_input=True)
    approved.add_argument("id", metavar="PLAN")
    approved.add_argument("--revision", type=int, required=True, metavar="N")


def _register_run(subparsers):
    command = _group(subparsers, "run", "what happens while a plan is carried out")

    def shown(opened, args, run_id, result=None):
        """The status of a run, with what the command did and has to say."""
        answer = status.status(opened, run_id, language=args.language, full=args.full)
        result = dict(result or {})
        said = result.pop("warnings", [])
        known = [(entry["code"], entry["values"]) for entry in said]
        answer["warnings"] = said + [entry for entry in answer["warnings"]
                                     if (entry["code"], entry["values"]) not in known]
        return {**answer, **result}

    def opened_for(args):
        opened = _open(args)
        if args.language is not None:
            plan.language_of(opened, args.language)  # refused before anything is written
        return opened

    def given_by(args, **more) -> dict:
        """The object of ``--input`` and the options that stand for fields of it."""
        given = {} if args.input is None else _input_object(args)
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
        opened = opened_for(args)
        result = run.append(opened, args.run, _input_value(args), args.expect_version)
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

    def attach(args):
        opened = opened_for(args)
        given = {} if args.input is None else _input_object(args)
        result = run.attach(opened, args.run, args.file, given, args.expect_version)
        return shown(opened, args, args.run, result)

    def answering(name, handler, summary, *, run_id=True, writes=True, timed=False):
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
            parser.add_argument("--input", metavar="FILE",
                                help="other fields of the event as JSON, or - for standard input")
        return parser

    begun = answering("start", start, "begin a run of an approved plan", run_id=False,
                      writes=False, timed=True)
    begun.add_argument("--plan", required=True, metavar="ID")
    begun.add_argument("--revision", required=True, type=int, metavar="N")
    answering("status", lambda args: shown(opened_for(args), args, args.run),
              "where a run is and what is due", run_id=False, writes=False).add_argument(
        "run", metavar="RUN", nargs="?", help="default: the one that is not finished")
    answering("event", record, "record an event, or a list of them as one").add_argument(
        "--input", required=True, metavar="FILE", help="JSON, or - for standard input")
    advanced = answering("advance", short_form("step_completed"), "the current step is done",
                         timed=True)
    advanced.add_argument("--step", required=True, metavar="ID", help="the step that is done")
    advanced.add_argument("--basis", required=True, choices=("user_confirmed", "user_reported"),
                          help="whether they were asked and said yes, or told it themselves")
    for name, kind, summary in (
        ("pause", "paused", "pause the conversation; time goes on"),
        ("resume", "resumed", "go on after a pause"),
        ("finish", "finished", "every step is over"),
        ("abandon", "abandoned", "give a run up, a damaged one too"),
    ):
        answering(name, short_form(kind), summary, timed=True)
    attached = answering("attach", attach, "keep a picture with the run")
    attached.add_argument("file", metavar="FILE", help="jpg, png, heic or webp")
    attached.add_argument("--input", metavar="FILE", help='{"note": ..., "step_id": ...}')
    command("rebuild", lambda args: run.rebuild(_open(args), args.run),
            "write the snapshot of a run again").add_argument("run", metavar="RUN")


def _register_review(subparsers):
    command = _group(subparsers, "review", "what is thought of a run that is over")
    command("save", lambda args: review.save(_open(args), args.run, _input_object(args)),
            "keep a review", takes_input=True).add_argument("run", metavar="RUN")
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
            "keep a finding, or with its id a new revision", takes_input=True)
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
                       ("review", "the newest reviews of runs"), ("profile", "the profile")):
        parser = command(kind, lambda args, kind=kind: export.export(
            _open(args), kind, getattr(args, "ids", []), args.to,
            getattr(args, "include_personal", False), args.language), what)
        if kind != "profile":
            parser.add_argument("ids", metavar="ID" if kind == "recipe" else "RUN", nargs="+")
        parser.add_argument("--to", required=True, metavar="DIR", help="a directory to be made")
        parser.add_argument("--language", metavar="CODE", help="default: the profile's, else en")
        if kind == "run":
            parser.add_argument("--include-personal", action="store_true",
                                help="with the profile, the pictures and all free notes")


GROUPS = (_register_workspace, _register_profile, _register_calc, _register_catalog,
          _register_bundle, _register_recipe, _register_plan, _register_run,
          _register_review, _register_findings, _register_history, _register_export)


def _parser() -> _Parser:
    parser = _Parser(prog="doughjo")
    parser.add_argument("--workspace", metavar="DIR", help="workspace directory")
    subparsers = parser.add_subparsers(dest="group", metavar="group", required=True)
    for register in GROUPS:
        register(subparsers)
    return parser


def _emit(answer) -> None:
    # Bytes, so the locale has no say. An argument that was not UTF-8 is escaped.
    sys.stdout.flush()
    sys.stdout.buffer.write((jsonio.dumps(answer) + "\n").encode("utf-8", "backslashreplace"))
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
            args = _parser().parse_args(argv)
            data = args.handler(args)
            _ignore_stopping()
            _emit({"ok": True, "data": data})
        except SystemExit as stop:  # --help has printed its text
            return stop.code
        except DoughjoError as error:
            return _fail(error.code, error.message, error.details)
        except _Stopped as stop:
            return _fail("internal", f"stopped by {stop}; nothing was left half done")
        except Exception as error:
            return _fail("internal", f"unexpected fault: {type(error).__name__}: {error}")
        return 0
