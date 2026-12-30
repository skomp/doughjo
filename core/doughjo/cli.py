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

from . import bundle, calc, catalog, install, jsonio
from .errors import EXIT_STATUS, DoughjoError


class _Parser(argparse.ArgumentParser):
    """Reports a usage error as a ``DoughjoError`` instead of printing and exiting."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def error(self, message):
        raise DoughjoError("usage", f"{self.prog}: {message}")


def read_input(args, required=(), optional=()) -> dict:
    """The object given by ``--input``, holding only the named fields.

    An absent required field is returned as ``None``, for the callee to name.
    """
    if args.input == "-":
        data = jsonio.decode(sys.stdin.buffer.read(jsonio.DEFAULT_MAX_BYTES + 1))
    else:
        data = jsonio.load(args.input)
    if not isinstance(data, dict):
        raise DoughjoError("invalid", "input must be a JSON object")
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


def _root(args) -> Path:
    """The ``.doughjo`` directory of the workspace; parent directories are never searched."""
    return Path(args.workspace or os.environ.get("DOUGHJO_WORKSPACE") or ".") / ".doughjo"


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

    command("list", lambda args: {"bundles": install.installed(_root(args))},
            "installed bundles", bundle_id=False)
    command("inspect", lambda args: install.inspect(_root(args), args.id, args.catalog),
            "a catalogue entry, without fetching", catalog_option=True)
    command("resolve", lambda args: install.resolve(args.id, args.catalog),
            "fetch and check without installing", catalog_option=True)
    command("install", lambda args: install.install(
        _root(args), args.id, catalog_id=args.catalog, trust_source=args.trust_source),
        "install from a trusted source", catalog_option=True, trust=True)
    command("check-update", lambda args: install.check_update(_root(args), args.id),
            "what the recorded source has changed")
    command("update", lambda args: install.update(
        _root(args), args.id, trust_source=args.trust_source),
        "install the newer version beside the old one", trust=True)


GROUPS = (_register_calc, _register_catalog, _register_bundle)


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
