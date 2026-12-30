"""An append-only file of JSON records, one per line, that survives being cut off.

``read`` never raises for damage: it returns the records before it and says what is wrong.
A last line that is no complete record was never answered for, so it is the ``tail``, which the
next ``append`` moves to ``<name>.torn-<n>``. Records written together carry ``batch``, as
``[number, how many]``; while the last of them is missing, all of them belong to the tail.
"""

import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import jsonio
from .errors import DoughjoError


@dataclass(frozen=True)
class Journal:
    records: list
    tail: bytes = b""  # an incomplete last write
    damage: dict | None = None  # {"line", "problem"}: what follows the records is unreadable
    ends_open: bool = False  # the last record is complete, but its line has no end


def _open(path: Path, flags: int) -> int:
    try:
        return os.open(path, flags | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise DoughjoError("not_found", f"no such file: {path}") from None
    except OSError as error:
        raise DoughjoError("corrupt", f"cannot open {path}: {error.strerror}") from None


def _record(line: bytes) -> dict:
    record = jsonio.decode(line)
    if not isinstance(record, dict):
        raise DoughjoError("invalid", "the line is not an object")
    return record


def read(path) -> Journal:
    descriptor = _open(path, os.O_RDONLY)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise DoughjoError("corrupt", f"not a file: {path}")
        with open(descriptor, "rb", closefd=False) as stream:
            body = stream.read()
    except OSError as error:
        raise DoughjoError("corrupt", f"cannot read {path}: {error.strerror}") from None
    finally:
        os.close(descriptor)
    records, starts, at = [], [], 0
    while at < len(body):
        end = body.find(b"\n", at)
        try:
            record = _record(body[at:] if end < 0 else body[at:end])
        except DoughjoError as error:
            if end < 0:
                break
            return Journal(records, damage={"line": len(records) + 1, "problem": error.message})
        records.append(record)
        starts.append(at)
        at = len(body) if end < 0 else end + 1
    ends_open = at == len(body) and not body.endswith(b"\n") and bool(body)
    number, size = _batch(records[-1]) if records else (1, 1)
    if 1 <= number < size and number <= len(records):
        at = starts[-number]
        del records[-number:]
        ends_open = False
    return Journal(records, body[at:], ends_open=ends_open)


def _batch(record: dict) -> tuple:
    batch = record.get("batch")
    if isinstance(batch, list) and len(batch) == 2 and all(type(n) is int for n in batch):
        return batch
    return 1, 1


def append(path: Path, journal: Journal, records: list) -> Path | None:
    """Write ``records`` after those of ``journal``, which was read under the lock held now.

    All of them are on the disk when this returns, and none if it raises. The answer is the
    file that an incomplete last write was moved to, if there was one.
    """
    if journal.damage:
        raise DoughjoError("corrupt", f"{path} is damaged at line {journal.damage['line']}")
    body = b"".join(jsonio._utf8(jsonio.dumps(record)) + b"\n" for record in records)
    if journal.ends_open:
        body = b"\n" + body
    try:
        moved = _set_aside(path, journal.tail) if journal.tail else None
        _extend(path, len(journal.tail), body)
    except OSError as error:
        raise DoughjoError("internal", f"{path} could not be written, and nothing was recorded: "
                           f"{error.strerror}") from None
    return moved


def _extend(path: Path, cut: int, body: bytes) -> None:
    """Replace the last ``cut`` bytes of the file by ``body``; by nothing if that fails."""
    descriptor = _open(path, os.O_WRONLY | os.O_APPEND)
    try:
        size = os.fstat(descriptor).st_size - cut
        if cut:
            os.ftruncate(descriptor, size)
        try:
            while body:
                body = body[os.write(descriptor, body):]
            os.fsync(descriptor)
        except BaseException:
            os.ftruncate(descriptor, size)
            os.fsync(descriptor)
            raise
    finally:
        os.close(descriptor)


def _set_aside(path: Path, tail: bytes) -> Path:
    """Keep ``tail`` beside the journal, once even if the last attempt stopped after this."""
    number = 1
    while (kept := path.with_name(f"{path.stem}.torn-{number}")).exists():
        if kept.read_bytes() == tail:
            return kept
        number += 1
    write_bytes(kept, tail)
    return kept


def write_bytes(path: Path, body: bytes) -> None:
    """Create or replace ``path``, completely or not at all."""
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".write-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    jsonio._sync_directory(path.parent)
