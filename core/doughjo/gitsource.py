"""Read files out of Git repositories that nobody vouches for.

A repository is fetched into a bare cache and read with ``git ls-tree`` and ``git cat-file``.
Nothing is checked out, so no hook, filter, submodule or symlink of it can take effect.

A failed fetch raises ``source_error``, or ``invalid`` for what will not get better by
trying again. ``details["status"]`` is ``auth_failed``, ``unavailable``, ``timeout`` or
``invalid``.
"""

import fcntl
import hashlib
import os
import re
import selectors
import shlex
import signal
import subprocess
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .errors import DoughjoError

TIMEOUT = 60
CONNECT_TIMEOUT = 15
MAX_URL = 2000
MAX_OUTPUT = 8 * 1024 * 1024  # a listing; ends a tree that expands without end
_MAX_ERROR_OUTPUT = 64 * 1024

_USER = r"[A-Za-z0-9_][A-Za-z0-9._-]*"
_HOST = r"(?:[A-Za-z0-9][A-Za-z0-9._-]*|\[[0-9A-Fa-f:.]+\])"
_AUTHORITY = re.compile(rf"(?:({_USER})@)?({_HOST})(:[0-9]{{1,5}})?")
_SCP = re.compile(rf"({_USER})@({_HOST}):([^:-].*)")
_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# What a shell still acts on between quotes. A source string is passed back as an argument.
SHELL_ACTIVE = frozenset("`$'\"\\")

# Variables of the caller that say how to reach a server, not what Git works on.
_KEPT_VARIABLES = (
    "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_EXEC_PATH",
    "GIT_SSH", "GIT_SSH_COMMAND", "GIT_SSH_VARIANT", "GIT_SSL_CAINFO", "GIT_SSL_CAPATH",
    "GIT_SSL_CERT", "GIT_SSL_KEY",
)
_OPTIONS = (
    "core.hooksPath=/dev/null", "core.fsmonitor=false", "core.askPass=", "gc.auto=0",
    "maintenance.auto=false", "submodule.recurse=false", "credential.interactive=false",
)


@dataclass(frozen=True)
class Limits:
    max_files: int  # files and directories together
    max_bytes: int


# --- what may be asked for -------------------------------------------------------------

def redact(text: str) -> str:
    """``text`` without user names, passwords and query strings of the URLs in it."""
    def authority(match):
        scheme, userinfo = match[1], match[2]
        if scheme.lower() == "ssh://" and ":" not in userinfo:
            return match[0]  # the account on the server, not a secret
        return scheme

    # A match starts only where a word does and looks a bounded way ahead: the text of a
    # server may be long and hostile.
    text = re.sub(r"(?<![A-Za-z0-9+.-])([A-Za-z][A-Za-z0-9+.-]*://)([^/\s'\"]*)@",
                  authority, text)
    text = re.sub(r"(://[^\s'\"?]{0,2000})\?[^\s'\"]*", r"\1", text)
    return re.sub(r"(?<![^\s'\"])[^/@:\s'\"]+:[^/\s'\"]*@", "", text)


def canonical(url: str) -> str:
    """The form of ``url`` that is shown, trusted and recorded; ``invalid`` if refused."""
    def refuse(why):
        # A long one is not echoed: cutting it could cut a password loose from its URL.
        short = isinstance(url, str) and len(url) <= MAX_URL
        named = f" {redact(url)!r}" if short else ""
        raise DoughjoError("invalid", f"refused Git URL{named}: {why}", {"status": "invalid"})

    if not isinstance(url, str) or not url or len(url) > MAX_URL:
        refuse("it must be a text of at most 2000 characters")
    if any(not 32 < ord(char) < 127 for char in url):
        refuse("spaces, control characters and non-ASCII characters are not allowed")
    if url.startswith("-"):
        refuse("it starts with '-'")
    if SHELL_ACTIVE.intersection(url):
        refuse("quotes, '$', '`' and '\\' are not allowed")
    scheme, separator, rest = url.partition("://")
    if not separator:
        match = _SCP.fullmatch(url)
        if not match:
            refuse("use https://, ssh:// or user@host:path")
        user, host, path = match.groups()
        return f"{user}@{host.lower()}:{path.rstrip('/')}"
    scheme = scheme.lower()
    if scheme == "file" and os.environ.get("DOUGHJO_ALLOW_FILE_GIT") == "1":
        if not rest.startswith("/"):
            refuse("a file URL names an absolute path")
        return f"file://{rest.rstrip('/')}"
    if scheme not in ("https", "ssh"):
        refuse("use https://, ssh:// or user@host:path")
    if "?" in rest or "#" in rest:
        refuse("a query or fragment is not allowed")
    authority, _, path = rest.partition("/")
    match = _AUTHORITY.fullmatch(authority)
    if not match:
        refuse("the host or user is unusable; a password is never allowed")
    user, host, port = match.groups()
    if user and scheme == "https":
        refuse("an https URL may not name a user; use a credential helper")
    path = path.rstrip("/")
    if not path or path.startswith("-"):
        refuse("it names no repository path")
    user = f"{user}@" if user else ""
    return f"{scheme}://{user}{host.lower()}{port or ''}/{path}"


def has_hidden_characters(text: str) -> bool:
    """Control, format and separator characters, which would disguise what is shown."""
    return any(char != " " and unicodedata.category(char)[0] in "CZ" for char in text)


def check_ref(ref: str) -> str:
    """``HEAD``, a branch, a tag or a full commit hash.

    ``@`` is refused so that a source string ``git:url@ref:path`` can be read in one way only.
    """
    if (not isinstance(ref, str) or not ref or len(ref) > 255 or " " in ref
            or has_hidden_characters(ref) or ref[0] in "-+/" or ref.endswith("/")
            or ".." in ref or SHELL_ACTIVE.intersection(ref) or any(char in ref for char in ":^~?*[@")):
        raise DoughjoError("invalid", f"not a branch, tag or commit: {ref!r}",
                           {"status": "invalid"})
    return ref


def check_path(path: str) -> str:
    """A directory or file inside a repository, ``.`` for its root."""
    refusal = DoughjoError("invalid", f"not a path inside a repository: {path!r}",
                           {"status": "invalid"})
    if (not isinstance(path, str) or len(path) > 1000 or path.startswith("/")
            or has_hidden_characters(path) or SHELL_ACTIVE.intersection(path) or "@" in path):
        raise refusal
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if any(part == ".." or part.casefold() == ".git" for part in parts):
        raise refusal
    return "/".join(parts) or "."


def cache_path(url: str) -> Path:
    """Where ``url`` is cached."""
    return cache_home() / "git" / f"{hashlib.sha256(url.encode()).hexdigest()[:32]}.git"


def cache_home() -> Path:
    base = os.environ.get("XDG_CACHE_HOME", "")
    base = Path(base) if os.path.isabs(base) else Path.home() / ".cache"
    return base / "doughjo"


# --- running Git -----------------------------------------------------------------------

def _environment() -> dict:
    env = {name: value for name, value in os.environ.items()
           if not name.startswith("GIT_") or name in _KEPT_VARIABLES}
    env.pop("SSH_ASKPASS", None)
    protocols = "https:ssh"
    if env.get("DOUGHJO_ALLOW_FILE_GIT") == "1":
        protocols += ":file"
    env.update(
        GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="", SSH_ASKPASS_REQUIRE="never",
        GCM_INTERACTIVE="never", GIT_ALLOW_PROTOCOL=protocols, GIT_NO_REPLACE_OBJECTS="1",
        GIT_NO_LAZY_FETCH="1", LC_ALL="C")
    return env


def _ssh_command(env: dict) -> str:
    """The user's own way of running SSH, told never to ask."""
    command = env.get("GIT_SSH_COMMAND")
    if not command:
        configured = subprocess.run(
            ["git", "config", "--get", "core.sshCommand"], env=env, cwd="/",
            stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
        command = os.fsdecode(configured.stdout).strip()
    if not command:
        command = shlex.quote(env["GIT_SSH"]) if env.get("GIT_SSH") else "ssh"
    return f"{command} -o BatchMode=yes -o ConnectTimeout={CONNECT_TIMEOUT}"


class _Failed(Exception):
    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _git(*args, input: bytes = b"", max_output: int = MAX_OUTPUT) -> bytes:
    """The output of one Git command; ``_Failed`` if it does not succeed in time."""
    argv = ["git"]
    for option in _OPTIONS:
        argv += ["-c", option]
    env = _environment()
    try:
        env["GIT_SSH_COMMAND"] = _ssh_command(env)
    except FileNotFoundError:
        raise _Failed("unavailable", "the git command is not installed") from None
    deadline = time.monotonic() + TIMEOUT
    out, errors = bytearray(), bytearray()
    with tempfile.TemporaryFile() as stdin:
        stdin.write(input)
        stdin.seek(0)
        # A session of its own: no terminal to ask at, and one group to kill.
        process = subprocess.Popen(
            argv + list(args), stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env, cwd="/", start_new_session=True)
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ, out)
                selector.register(process.stderr, selectors.EVENT_READ, errors)
                while selector.get_map():
                    left = deadline - time.monotonic()
                    if left <= 0:
                        raise subprocess.TimeoutExpired(argv, TIMEOUT)
                    for key, _ in selector.select(left):
                        chunk = os.read(key.fd, 65536)
                        if not chunk:
                            selector.unregister(key.fileobj)
                        key.data.extend(chunk)
                    if len(out) > max_output:
                        raise _Failed("invalid", "too many files or too much data to read")
                    del errors[:-_MAX_ERROR_OUTPUT]
            process.wait(timeout=max(0, deadline - time.monotonic()))
        except BaseException as error:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            if isinstance(error, subprocess.TimeoutExpired):
                raise _Failed("timeout", f"Git did not finish within {TIMEOUT} seconds") from None
            raise
        finally:
            process.stdout.close()
            process.stderr.close()
    if process.returncode:
        text = redact(errors.decode("utf-8", "replace")).strip()
        raise _Failed(_classify(text), text[-2000:] or f"git exited with {process.returncode}")
    return bytes(out)


def _classify(text: str) -> str:
    lowered = text.lower()
    if any(sign in lowered for sign in (
            "authentication failed", "could not read username", "could not read password",
            "terminal prompts disabled", "permission denied (", "host key verification failed",
            "returned error: 401", "returned error: 403", "access denied",
            "invalid username or password")):
        return "auth_failed"
    if "transport" in lowered and "not allowed" in lowered:
        return "invalid"
    return "unavailable"


def _error(failure: _Failed, what: str) -> DoughjoError:
    message = failure.message
    lowered = message.lower()
    if "repository" in lowered and "not found" in lowered:
        message += ("\nEither the repository does not exist or you have no access to it: "
                    "a host such as GitHub gives this answer for both.")
    code = "invalid" if failure.status == "invalid" else "source_error"
    return DoughjoError(code, f"{what}: {message}", {"status": failure.status})


# --- fetching and reading --------------------------------------------------------------

def fetch(url: str, ref: str, cache_dir) -> str:
    """Bring ``ref`` of ``url`` into the bare repository ``cache_dir``; the commit it is."""
    url, ref, cache = canonical(url), check_ref(ref), Path(cache_dir)
    what = f"cannot fetch {ref} of {url}"
    cache.parent.mkdir(parents=True, exist_ok=True)
    local = f"refs/doughjo/{hashlib.sha256(ref.encode()).hexdigest()[:32]}"
    with open(f"{cache}.lock", "ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # The cache is ours alone while locked, so a lock of Git is left from a killed run.
        for stale in cache.rglob("*.lock"):
            stale.unlink(missing_ok=True)
        try:
            _git("init", "--quiet", "--bare", "--template=", "--", str(cache))
            _git(f"--git-dir={cache}", "fetch", "--quiet", "--no-tags", "--depth=1", "--force",
                 "--no-recurse-submodules", "--", url, f"+{ref}:{local}")
            commit = _git(f"--git-dir={cache}", "rev-parse", "--verify",
                          f"{local}^{{commit}}").decode().strip()
        except _Failed as failure:
            raise _error(failure, what) from None
    if _COMMIT.fullmatch(ref) and commit != ref:
        raise DoughjoError("invalid", f"{what}: it is not that commit", {"status": "invalid"})
    return commit


def has_commit(cache_dir, commit: str) -> bool:
    try:
        _git(f"--git-dir={cache_dir}", "cat-file", "-e", f"{commit}^{{commit}}")
    except _Failed:
        return False
    return True


def _listing(cache_dir, commit: str, directory: str) -> list:
    """``(mode, type, object, size, path)`` of every entry below ``directory``, recursively."""
    if not _COMMIT.fullmatch(commit):
        raise DoughjoError("invalid", f"not a commit hash: {commit!r}")
    directory = check_path(directory)
    spec = f"{commit}^{{tree}}" if directory == "." else f"{commit}:{directory}"
    missing = DoughjoError("invalid", f"there is no directory {directory!r} at {commit}",
                           {"status": "invalid"})
    try:
        tree = _git(f"--git-dir={cache_dir}", "rev-parse", "--verify", "--quiet",
                    spec).decode().strip()
        if _git(f"--git-dir={cache_dir}", "cat-file", "-t", tree).strip() != b"tree":
            raise missing
    except _Failed as failure:
        if failure.status == "timeout":
            raise _error(failure, "cannot read the repository") from None
        raise missing from None
    try:
        body = _git(f"--git-dir={cache_dir}", "ls-tree", "-r", "-l", "-z", tree)
    except _Failed as failure:
        raise _error(failure, f"cannot list {directory!r}") from None
    entries = []
    for record in body.split(b"\0")[:-1]:
        facts, _, path = record.partition(b"\t")
        mode, kind, oid, size = facts.split()
        entries.append((mode.decode(), kind.decode(), oid.decode(),
                        None if size == b"-" else int(size), path))
    return entries


def _read_blobs(cache_dir, objects: dict) -> dict:
    """The content of each object in ``objects``, which maps it to its size."""
    wanted = "".join(f"{oid}\n" for oid in objects).encode()
    try:
        body = _git(f"--git-dir={cache_dir}", "cat-file", "--batch", input=wanted,
                    max_output=sum(objects.values()) + 200 * len(objects))
    except _Failed as failure:
        raise _error(failure, "cannot read the files") from None
    contents, at = {}, 0
    for oid, size in objects.items():
        end = body.find(b"\n", at)
        if body[at:end] != f"{oid} blob {size}".encode():
            raise DoughjoError("corrupt", f"the cache does not hold object {oid} as listed")
        contents[oid] = body[end + 1:end + 1 + size]
        at = end + size + 2
    return contents


_MODES = {"100755": "is executable", "120000": "is a symlink", "160000": "is a submodule"}


def _checked_files(entries: list, limits: Limits) -> list:
    """``(path, object, size)`` of the entries, refused as a whole if one is unusable."""
    def refuse(path, why):
        raise DoughjoError("invalid", f"the repository entry {path!r} {why}",
                           {"status": "invalid"})

    files, spellings = [], {}
    total = 0
    for mode, kind, oid, size, raw in entries:
        try:
            path = raw.decode("utf-8")
        except UnicodeDecodeError:
            refuse(raw, "has a path that is not UTF-8")
        if mode != "100644" or kind != "blob":
            refuse(path, _MODES.get(mode, "is not a plain file"))
        parts = path.split("/")
        if (any(part in ("", ".", "..") or part.casefold() == ".git" for part in parts)
                or "\\" in path or has_hidden_characters(path)):
            refuse(path, "has a path that is not allowed")
        for length in range(1, len(parts) + 1):
            name = "/".join(parts[:length])
            is_file = length == len(parts)
            folded = unicodedata.normalize("NFC", name).casefold()
            known = spellings.get(folded)
            if known is None:
                spellings[folded] = (name, is_file)
            elif is_file or known != (name, is_file):
                refuse(path, "collides with another path where case does not count")
        files.append((path, oid, size))
        total += size
        if len(spellings) > limits.max_files:
            raise DoughjoError("invalid", f"more than {limits.max_files} files and directories",
                               {"status": "invalid"})
    if total > limits.max_bytes:
        raise DoughjoError("invalid", f"the files are larger than {limits.max_bytes} bytes",
                           {"status": "invalid"})
    return files


def export(cache_dir, commit: str, subpath: str, destination, limits: Limits) -> None:
    """Write the files below ``subpath`` at ``commit`` into the new directory ``destination``.

    Everything is checked before the first file is read or written.
    """
    files = _checked_files(_listing(cache_dir, commit, subpath), limits)
    contents = _read_blobs(cache_dir, {oid: size for _, oid, size in files})
    destination = Path(destination)
    destination.mkdir()
    for path, oid, _ in files:
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "xb") as stream:
            stream.write(contents[oid])


def read_file(cache_dir, commit: str, path: str, max_bytes: int) -> bytes:
    """The content of one plain file at ``commit``."""
    directory, _, name = check_path(path).rpartition("/")
    if not _COMMIT.fullmatch(commit):
        raise DoughjoError("invalid", f"not a commit hash: {commit!r}")
    spec = f"{commit}:{directory}" if directory else f"{commit}^{{tree}}"
    try:
        body = _git(f"--git-dir={cache_dir}", "ls-tree", "-l", "-z", spec)
    except _Failed as failure:
        status = "timeout" if failure.status == "timeout" else "invalid"
        raise _error(_Failed(status, failure.message), f"cannot read {path!r}") from None
    for record in body.split(b"\0")[:-1]:
        facts, _, found = record.partition(b"\t")
        if found != name.encode():
            continue
        mode, _, oid, size = facts.decode().split()
        if mode != "100644":
            raise DoughjoError("invalid", f"{path!r} {_MODES.get(mode, 'is not a plain file')}",
                               {"status": "invalid"})
        if int(size) > max_bytes:
            raise DoughjoError("invalid", f"{path!r} is larger than {max_bytes} bytes",
                               {"status": "invalid"})
        return _read_blobs(cache_dir, {oid: int(size)})[oid]
    raise DoughjoError("invalid", f"there is no file {path!r} at {commit}", {"status": "invalid"})
