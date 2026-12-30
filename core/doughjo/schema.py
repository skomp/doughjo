"""Validator for the JSON Schema subset in docs/architecture.md.

An unknown keyword is an error. ``$defs`` is accepted at the root only, as the target of
``$ref``. ``title``, ``description`` and ``$schema`` are annotations with no effect.
``integer`` means a JSON integer: neither ``true`` nor ``1.0``. In ``pattern``, a final
``$`` matches only the end of the text.
"""

import math
import re

from .errors import DoughjoError

_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: _is_number(v),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}

_REF_PREFIX = "#/$defs/"
_ANNOTATIONS = ("title", "description", "$schema")


def _compile(pattern: str) -> re.Pattern:
    # Python's "$" also matches before a final newline; "\Z" does not.
    if pattern.endswith("$"):
        head = pattern[:-1]
        if (len(head) - len(head.rstrip("\\"))) % 2 == 0:  # the "$" is not escaped
            pattern = head + r"\Z"
    return re.compile(pattern)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isinstance(value, int) or math.isfinite(value)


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
    "minimum": _is_number,
    "maximum": _is_number,
    "exclusiveMinimum": _is_number,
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
    for name in defs:
        seen = set()
        while name is not None:
            if name in seen:
                _refuse(_REF_PREFIX + name, "$ref leads back to itself")
            seen.add(name)
            ref = defs[name].get("$ref")
            name = None if ref is None else ref[len(_REF_PREFIX):]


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
    check_schema(schema)
    messages: list[str] = []
    try:
        _validate(instance, schema, "", schema.get("$defs", {}), messages)
    except RecursionError:
        raise DoughjoError("invalid", "value is nested too deeply to validate") from None
    return messages


def _child(pointer, key) -> str:
    return f"{pointer}/{str(key).replace('~', '~0').replace('/', '~1')}"


def _equal(a, b) -> bool:
    """JSON equality: unlike ``==``, ``True`` is not ``1``."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_equal, a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_equal(a[key], b[key]) for key in a)
    return a == b


def _validate(value, schema, pointer, defs, messages):
    def report(problem, at=pointer):
        messages.append(f"{at or '(root)'}: {problem}")

    if "$ref" in schema:
        _validate(value, defs[schema["$ref"][len(_REF_PREFIX):]], pointer, defs, messages)
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_TYPES[name](value) for name in names):
            report(f"expected {' or '.join(names)}")
            return
    if "const" in schema and not _equal(value, schema["const"]):
        report(f"must be {schema['const']!r}")
    if "enum" in schema and not any(_equal(value, option) for option in schema["enum"]):
        report(f"must be one of {schema['enum']!r}")

    if _is_number(value):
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
                _validate(item, schema["items"], _child(pointer, index), defs, messages)
    elif isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value:
                report("required property is missing", _child(pointer, name))
        properties = schema.get("properties", {})
        for name, sub in properties.items():
            if name in value:
                _validate(value[name], sub, _child(pointer, name), defs, messages)
        extra = schema.get("additionalProperties", True)
        for name in value:
            if name in properties or extra is True:
                continue
            if extra is False:
                report("property is not allowed", _child(pointer, name))
            else:
                _validate(value[name], extra, _child(pointer, name), defs, messages)
