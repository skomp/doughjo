"""Checks for identifiers and for paths that must stay inside a directory."""

import os
import re
from pathlib import Path, PurePosixPath

from .errors import DoughjoError

_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def check_id(value, what: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise DoughjoError(
            "invalid",
            f"{what} must be 1 to 64 of a-z, 0-9 and '-', not starting with '-': {value!r}",
        )
    return value


def contained(root, relative: str) -> Path:
    """``root / relative``, refused unless it stays below ``root`` without any symlink.

    ``root`` is the caller's own choice and is not checked.
    """
    refusal = DoughjoError("invalid", f"not a plain relative path: {relative!r}")
    if not isinstance(relative, str) or "\\" in relative or "\0" in relative:
        raise refusal
    pure = PurePosixPath(relative)
    if pure.is_absolute() or not pure.parts or ".." in pure.parts:
        raise refusal
    path = Path(root)
    for part in pure.parts:
        path = path / part
        if os.path.islink(path):
            raise DoughjoError("invalid", f"path goes through a symlink: {relative!r}")
    return path
