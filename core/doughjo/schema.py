"""Validator for the JSON Schema subset in docs/architecture.md.

An unknown keyword is an error. ``$defs`` is accepted at the root only, as the target of
``$ref``. ``title``, ``description`` and ``$schema`` are annotations with no effect.
``integer`` means a JSON integer: neither ``true`` nor ``1.0``. A number outside the range of
a float is neither a number nor an integer. In ``pattern``, every ``$`` outside a character
class matches only at the end of the text. Schemas come from outside authors, so a pattern is
short and the work of one validation is bounded.
"""

import functools
import math
import re
import reprlib

from . import jsonio
from .errors import DoughjoError

_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and is_number(v),
    "number": lambda v: is_number(v),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}

_REF_PREFIX = "#/$defs/"
_ANNOTATIONS = ("title", "description", "$schema")


MAX_PATTERN = 200
MAX_KEY = 80  # how much of a property name, and of a whole pointer, a fault quotes
MAX_POINTER = 400
MAX_STEPS = 100_000

_shown = reprlib.Repr()
_shown.maxstring = _shown.maxother = 80
_shown.maxlist = _shown.maxdict = 20


@functools.lru_cache(maxsize=256)
def _compile(pattern: str) -> re.Pattern:
    """``pattern`` with each "$" as "\\Z": Python's "$" also matches before a final newline."""
    verbose = re.compile(pattern).flags & re.VERBOSE
    parts, at, in_class = [], 0, False
    while at < len(pattern):
        end, part = at + 1, pattern[at]
        if part == "\\":
            end = at + 2
            part = pattern[at:end]
        elif in_class:
            in_class = part != "]"
        elif part == "[":
            # A "]" straight after "[" or "[^" is a character of the class.
            end = re.compile(r"\[\^?\]?").match(pattern, at).end()
            part, in_class = pattern[at:end], True
        elif pattern.startswith("(?#", at) or (verbose and part == "#"):
            closing = pattern.find(")" if part == "(" else "\n", at)
            end = len(pattern) if closing < 0 else closing + 1
            part = pattern[at:end]
        elif part == "$":
            part = r"\Z"
        parts.append(part)
        at = end
    return re.compile("".join(parts))


def is_number(value) -> bool:
    """A JSON number that a float can hold: not ``true``, not NaN, not ``10**400``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _is_count(value) -> bool:
    return _TYPES["integer"](value) and value >= 0


def _is_type_keyword(value) -> bool:
    names = value if isinstance(value, list) else [value]
    return bool(names) and all(isinstance(name, str) and name in _TYPES for name in names)


# Keywords whose value is not itself a schema, with the test their value must pass.
_PLAIN_KEYWORDS = {
    "type": _is_type_keyword,
    "required": lambda v: isinstance(v, list) and all(isinstance(name, str) for name in v),
    "enum": lambda v: isinstance(v, list) and bool(v),
    "const": lambda v: True,
    "minimum": is_number,
    "maximum": is_number,
    "exclusiveMinimum": is_number,
    "minLength": _is_count,
    "minItems": _is_count,
    "pattern": lambda v: isinstance(v, str),
    "$ref": lambda v: isinstance(v, str) and v.startswith(_REF_PREFIX),
}


def check_schema(schema) -> None:
    """Raise ``invalid`` unless ``schema`` stays inside the subset."""
    defs = schema.get("$defs", {}) if isinstance(schema, dict) else {}
    if not isinstance(defs, dict):
        _refuse("#/$defs", "must be an object")
    try:
        _check(schema, "#", defs, root=True)
        for name, sub in defs.items():
            _check(sub, _REF_PREFIX + name, defs)
    except RecursionError:
        _refuse("#", "is nested too deeply")
    # $ref is the only keyword that applies a schema to the same value again.
    ending = set()  # definitions whose chain of $ref is known to end
    for name in defs:
        chain = set()
        while name is not None and name not in ending:
            if name in chain:
                _refuse(_REF_PREFIX + name, "$ref leads back to itself")
            chain.add(name)
            ref = defs[name].get("$ref")
            name = None if ref is None else ref[len(_REF_PREFIX):]
        ending |= chain


def _refuse(where, problem):
    raise DoughjoError("invalid", f"schema {where}: {problem}")


def _check(schema, where, defs, root=False):
    if not isinstance(schema, dict):
        _refuse(where, "must be an object")
    for keyword, value in schema.items():
        here = f"{where}/{keyword}"
        if keyword == "properties":
            if not isinstance(value, dict):
                _refuse(here, "must be an object")
            for name, sub in value.items():
                _check(sub, f"{here}/{name}", defs)
        elif keyword == "items":
            _check(value, here, defs)
        elif keyword == "additionalProperties":
            if not isinstance(value, bool):
                _check(value, here, defs)
        elif keyword in _ANNOTATIONS or (keyword == "$defs" and root):
            continue
        elif keyword in _PLAIN_KEYWORDS:
            if not _PLAIN_KEYWORDS[keyword](value):
                _refuse(here, f"unusable value {value!r}")
            if keyword == "pattern":
                if len(value) > MAX_PATTERN:
                    _refuse(here, f"a pattern has at most {MAX_PATTERN} characters")
                try:
                    _compile(value)
                except (re.error, OverflowError) as error:
                    _refuse(here, f"not a regular expression: {error}")
            if keyword == "$ref" and value[len(_REF_PREFIX):] not in defs:
                _refuse(here, f"nothing is defined at {value}")
        else:
            _refuse(here, f"unknown keyword {keyword!r}")


def validate(instance, schema) -> list[str]:
    """Messages of the form ``<JSON pointer>: <problem>``; empty when the instance is valid."""
    return [f"{pointer or '(root)'}: {problem}" for pointer, problem in faults(instance, schema)]


def faults(instance, schema) -> list[tuple[str, str]]:
    """``(JSON pointer, problem)`` pairs; the pointer of the whole instance is ``""``.

    Raises ``invalid`` if the schema is outside the subset or validating takes too much work.
    """
    check_schema(schema)
    found: list[tuple[str, str]] = []
    steps = 0
    texts: dict[tuple[int, str], str] = {}

    def shown(node, keyword):
        """The keyword's value as text, built once per schema node however many items fail."""
        key = id(node), keyword
        if key not in texts:
            texts[key] = _shown.repr(node[keyword])
        return texts[key]

    def spend(count):
        nonlocal steps
        steps += count
        if steps > MAX_STEPS:
            raise DoughjoError(
                "invalid", f"validating this value takes too much work (over {MAX_STEPS} steps)")

    try:
        _validate(instance, schema, "", schema.get("$defs", {}), found, spend, shown)
    except RecursionError:
        raise DoughjoError("invalid", "value is nested too deeply to validate") from None
    return found


def _child(pointer, key) -> str:
    key = str(key)
    if len(key) > MAX_KEY:
        key = f"{key[:MAX_KEY]}..."
    child = f"{pointer}/{jsonio.visible(key).replace('~', '~0').replace('/', '~1')}"
    return child if len(child) <= MAX_POINTER else f"{child[:MAX_POINTER]}..."


def _equal(a, b, spend) -> bool:
    """JSON equality: unlike ``==``, ``True`` is not ``1``."""
    spend(1)
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_equal(x, y, spend) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        spend(len(a))
        return a.keys() == b.keys() and all(_equal(a[key], b[key], spend) for key in a)
    return a == b


def _validate(value, schema, pointer, defs, found, spend, shown):
    def report(problem, at=pointer):
        found.append((at, problem))

    def descend(item, sub, at):
        _validate(item, sub, at, defs, found, spend, shown)

    spend(1)
    if "$ref" in schema:
        descend(value, defs[schema["$ref"][len(_REF_PREFIX):]], pointer)
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        spend(len(names))
        if not any(_TYPES[name](value) for name in names):
            report(f"expected {' or '.join(names)}")
            return
    if "const" in schema and not _equal(value, schema["const"], spend):
        report(f"must be {shown(schema, 'const')}")
    if "enum" in schema and not any(_equal(value, option, spend) for option in schema["enum"]):
        report(f"must be one of {shown(schema, 'enum')}")

    if is_number(value):
        if "minimum" in schema and value < schema["minimum"]:
            report(f"must be at least {schema['minimum']}")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            report(f"must be greater than {schema['exclusiveMinimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            report(f"must be at most {schema['maximum']}")
    elif isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            report(f"shorter than {schema['minLength']} characters")
        if "pattern" in schema and not _compile(schema["pattern"]).search(value):
            report(f"does not match pattern {schema['pattern']}")
    elif isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            report(f"fewer than {schema['minItems']} items")
        if "items" in schema:
            for index, item in enumerate(value):
                descend(item, schema["items"], _child(pointer, index))
    elif isinstance(value, dict):
        required = schema.get("required", [])
        properties = schema.get("properties", {})
        spend(len(required) + len(properties))
        for name in required:
            if name not in value:
                report("required property is missing", _child(pointer, name))
        for name, sub in properties.items():
            if name in value:
                descend(value[name], sub, _child(pointer, name))
        extra = schema.get("additionalProperties", True)
        for name in value:
            if name in properties or extra is True:
                continue
            if extra is False:
                report("property is not allowed", _child(pointer, name))
            else:
                descend(value[name], extra, _child(pointer, name))
