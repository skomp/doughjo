"""Strict JSON loading, canonical dumping, atomic writes and digests. Always UTF-8."""

import hashlib
import json
import math
import os
import tempfile
import unicodedata
from pathlib import Path

from .errors import DoughjoError

DEFAULT_MAX_BYTES = 4 * 1024 * 1024
# Invisible characters that writing needs: both joiners and the soft hyphen.
_WRITTEN = (chr(0x200C), chr(0x200D), chr(0xAD))
# Controls, format characters such as direction marks and tags, lone surrogates and the
# line and paragraph separators.
_HIDDEN = ("Cc", "Cf", "Cs", "Zl", "Zp")


def _is_hidden(char: str) -> bool:
    return unicodedata.category(char) in _HIDDEN and char not in _WRITTEN


def has_hidden(text: str, allowed: str = "") -> bool:
    """Whether a character of ``text``, other than ``allowed``, would disguise what is shown."""
    # Each distinct character is looked at once, which is quick for however long a text.
    return any(_is_hidden(char) and char not in allowed for char in set(text))


def has_hidden_in_name(text: str) -> bool:
    """The stricter rule for names: nothing invisible, and no space but the ordinary one."""
    return any(char != " " and unicodedata.category(char)[0] in "CZ" for char in set(text))


def visible(text: str, allowed: str = "") -> str:
    """``text`` with what ``has_hidden`` finds written out as escapes."""
    escapes = {ord(char): f"\\u{ord(char):04x}" for char in set(text)
               if _is_hidden(char) and char not in allowed}
    return text.translate(escapes) if escapes else text


def load(path, max_bytes: int = DEFAULT_MAX_BYTES):
    try:
        with open(path, "rb") as handle:
            body = handle.read(max_bytes + 1)
    except FileNotFoundError:
        raise DoughjoError("not_found", f"no such file: {path}") from None
    except OSError as error:
        raise DoughjoError("invalid", f"cannot read {path}: {error.strerror}") from None
    return decode(body, max_bytes, str(path))


def decode(body: bytes, max_bytes: int = DEFAULT_MAX_BYTES, source: str = "input"):
    """Parse bytes read from ``source``, with the same limits as ``load``."""
    if len(body) > max_bytes:
        raise DoughjoError("invalid", f"{source} is larger than {max_bytes} bytes")
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        raise DoughjoError("invalid", f"{source} is not UTF-8") from None
    return loads(text)


def loads(text: str):
    try:
        value = json.loads(
            text,
            parse_constant=_refuse_constant,
            parse_float=_finite_float,
            parse_int=_float_range_int,
            object_pairs_hook=_unique_keys,
        )
        # An escaped lone surrogate parses, but could never be written back.
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        raise DoughjoError("invalid", "JSON text contains a lone surrogate") from None
    except RecursionError:
        raise DoughjoError("invalid", "JSON is nested too deeply") from None
    except ValueError as error:
        raise DoughjoError("invalid", f"not valid JSON: {error}") from None
    return value


def _refuse_constant(name):
    raise ValueError(f"{name} is not allowed")


def _finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"number is out of range: {text[:40]}")
    return value


def _float_range_int(text):
    value = int(text)
    try:
        float(value)
    except OverflowError:
        raise ValueError(f"number is out of range: {text[:40]}") from None
    return value


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key: {key!r:.80}")
        result[key] = value
    return result


def dumps(obj) -> str:
    """The canonical form: one line, sorted keys, non-ASCII kept as it is."""
    return _dump(obj, separators=(",", ":"))


def _dump(obj, **layout) -> str:
    try:
        return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True, **layout)
    except (TypeError, ValueError, RecursionError) as error:
        raise DoughjoError("invalid", f"cannot be written as JSON: {error}") from None


def _utf8(text: str) -> bytes:
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        raise DoughjoError("invalid", "text contains a lone surrogate") from None


def digest(obj) -> str:
    """SHA-256 of the canonical form, as hex."""
    return hashlib.sha256(_utf8(dumps(obj))).hexdigest()


def write_atomic(path, obj) -> None:
    """Replace ``path`` so that a reader or a crash sees the old body or the new one."""
    path = Path(path)
    body = _utf8(_dump(obj, indent=2) + "\n")
    if len(body) > DEFAULT_MAX_BYTES:
        raise DoughjoError("invalid", f"record is larger than {DEFAULT_MAX_BYTES} bytes")
    _make_directories(path.parent)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".write-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    _sync_directory(path.parent)


def _make_directories(path: Path) -> None:
    """Create ``path`` and what is missing above it, so that each survives a crash."""
    if path.is_dir():
        return
    _make_directories(path.parent)
    path.mkdir(exist_ok=True)
    _sync_directory(path.parent)


def _sync_directory(path: Path) -> None:
    directory = os.open(path, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def write_once(path, obj) -> None:
    """Write a record that is never edited. The caller holds the lock of what it writes.

    The same body again has no effect; a different body is a ``conflict``.
    """
    try:
        existing = load(path)
    except DoughjoError as error:
        if error.code == "not_found":
            write_atomic(path, obj)
            return
        raise DoughjoError("corrupt", f"existing record is unreadable: {error.message}") from None
    if dumps(existing) != dumps(obj):
        raise DoughjoError("conflict", f"{path} already exists with different content")
