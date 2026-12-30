"""Read files out of Git repositories that nobody vouches for.

A repository is fetched into a bare cache and read with ``git ls-tree`` and ``git cat-file``.
Nothing is checked out, so no hook, filter, submodule or symlink of it can take effect.

A failed fetch raises ``source_error``, or ``invalid`` for what will not get better by
trying again. ``details["status"]`` is ``auth_failed``, ``unavailable``, ``timeout`` or
``invalid``.
"""

import contextlib
import fcntl
import hashlib
import os
import re
import selectors
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from . import bundle, jsonio
from .errors import DoughjoError

TIMEOUT = 60
CONNECT_TIMEOUT = 15
MAX_URL = 2000
MAX_OUTPUT = 8 * 1024 * 1024  # a listing; ends a tree that expands without end
_MAX_ERROR_OUTPUT = 64 * 1024
MAX_NAME_BYTES = 255  # of one part of a path, as file systems limit it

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
_SSH_OPTIONS = (
    "BatchMode=yes", f"ConnectTimeout={CONNECT_TIMEOUT}", "ForwardAgent=no",
    "ClearAllForwardings=yes",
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

# Between these no word goes on. Splitting at them lets each word be read once.
_BETWEEN_WORDS = re.compile(r"""([\s'"]+)""")
_END_OF_WORD = re.compile(r"""[\s'"]""")
_END_OF_AUTHORITY = re.compile(r"""[/\s'"]""")
_LINE_BREAKS = re.compile(r"([\r\n]+)")
_SCHEME_CHARACTERS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+.-")
_BEFORE_A_URL = frozenset("\"'(<[{=,")
_CUT = "[removed]"  # stands for what was taken out, so that the rest is not read as whole


def _urls(line: str) -> list:
    """``(start of the scheme, "://")`` of each URL in ``line``.

    The first "://" counts, and every later one whose scheme begins a word: a password may
    hold "://" itself. The scheme characters between two of them are read once.
    """
    found, at = [], line.find("://")
    while at >= 0:
        begin = at
        while begin and line[begin - 1] in _SCHEME_CHARACTERS:
            begin -= 1
        if not found or not begin or line[begin - 1] in _BEFORE_A_URL or line[begin - 1].isspace():
            found.append((begin, at))
        at = line.find("://", at + 3)
    return found


def _without_query(text: str) -> str:
    """``text`` without what follows a "?" in its first word."""
    end = _END_OF_WORD.search(text)
    end = end.start() if end else len(text)
    query = text.find("?", 0, end)
    return text if query < 0 or query + 1 == end else text[:query + 1] + _CUT + text[end:]


def _redact_url(rest: str, scheme: str) -> str:
    """What follows "://", up to the next URL, without a login and a query.

    Where an "@" is, what stands before it may be a secret, so it goes: up to the last "@" of
    the word. A password may hold quotes or spaces: if a ":" comes before a later "@", all
    up to the last "@" goes. Both may take more than the login, which the mark shows.
    """
    colon, query = rest.find(":"), rest.find("?")
    if query >= 0 and (colon < 0 or query < colon):
        rest = _without_query(rest)
        colon = rest.find(":")
    at = rest.rfind("@")
    if 0 <= colon < at:
        rest = _CUT + rest[at:]
    else:
        word, authority = _END_OF_WORD.search(rest), _END_OF_AUTHORITY.search(rest)
        at = rest.rfind("@", 0, word.start() if word else len(rest))
        # The account on an SSH server is not a secret.
        account = scheme == "ssh" and at < (authority.start() if authority else len(rest))
        if at >= 0 and not account:
            rest = _CUT + rest[at:]
    return _without_query(rest)


def _redact_scp(word: str) -> str:
    """"user:password@host:path", which has no "://"."""
    head = word.partition("/")[0]
    at, colon = head.rfind("@"), head.find(":")
    if 0 < colon < at and "@" not in head[:colon]:
        return _CUT + word[at:]
    return word


def _redact_line(line: str) -> str:
    urls = _urls(line)
    words = _BETWEEN_WORDS.split(line[:urls[0][0]] if urls else line)
    words[::2] = map(_redact_scp, words[::2])
    pieces = ["".join(words)]
    for number, (begin, at) in enumerate(urls):
        end = urls[number + 1][0] if number + 1 < len(urls) else len(line)
        pieces += [line[begin:at + 3], _redact_url(line[at + 3:end], line[begin:at].lower())]
    return "".join(pieces)


def redact(text: str) -> str:
    """``text`` without user names, passwords and query strings of the URLs in it.

    The text of a server may be long and hostile: the work grows with its length only.
    """
    lines = _LINE_BREAKS.split(text)
    lines[::2] = map(_redact_line, lines[::2])
    return "".join(lines)


def canonical(url: str) -> str:
    """The form of ``url`` that is shown, trusted and recorded; ``invalid`` if refused."""
    def refuse(why):
        # Only one that can hold no secret is echoed. "@" ends a login and "?" starts a
        # query; a long one is not cut, which could cut a password loose from its URL.
        shown = isinstance(url, str) and len(url) <= MAX_URL and not set("@?") & set(url)
        named = f" {url!r}" if shown else ""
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


def _named(value) -> str:
    """A refused value in a message; an author may have made it huge."""
    return f"{value!r:.80}"


def check_ref(ref: str) -> str:
    """``HEAD``, a branch, a tag or a full commit hash.

    ``@`` is refused so that a source string ``git:url@ref:path`` can be read in one way only.
    """
    if (not isinstance(ref, str) or not ref or len(ref) > 255 or " " in ref
            or jsonio.has_hidden_in_name(ref) or ref[0] in "-+/" or ref.endswith("/")
            or ".." in ref or SHELL_ACTIVE.intersection(ref) or any(char in ref for char in ":^~?*[@")):
        raise DoughjoError("invalid", f"not a branch, tag or commit: {_named(ref)}",
                           {"status": "invalid"})
    return ref


def check_path(path: str) -> str:
    """A directory or file inside a repository, ``.`` for its root."""
    refusal = DoughjoError("invalid", f"not a path inside a repository: {_named(path)}",
                           {"status": "invalid"})
    if (not isinstance(path, str) or len(path) > 1000 or path.startswith("/")
            or jsonio.has_hidden_in_name(path) or SHELL_ACTIVE.intersection(path) or "@" in path):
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
    return " ".join([command, *(f"-o {option}" for option in _SSH_OPTIONS)])


class _Failed(Exception):
    def __init__(self, status: str, message: str, *, answered: bool = False):
        super().__init__(message)
        self.status = status
        self.message = message
        self.answered = answered  # Git ran to its end and said no


# Git processes started here that have not been seen to end.
_unreaped: set = set()


@contextlib.contextmanager
def _signals_held():
    """Signals with a Python handler wait until the block has ended.

    A signal that raised between the start of a child and the ``try`` that kills it would
    leave it running. A signal mask would be inherited by the child; a handler is not, since
    a caught signal is back to its default there.
    """
    if threading.current_thread() is not threading.main_thread():  # handlers run there only
        yield
        return
    caught, previous = [], {}
    try:
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            if callable(signal.getsignal(number)):
                previous[number] = signal.signal(number, lambda n, frame: caught.append(n))
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
        for number in caught:
            signal.raise_signal(number)


def _collect_output(process, deadline: float, out: bytearray, errors: bytearray,
                    max_output: int) -> None:
    """Read both streams of ``process`` until it has ended or they are closed."""
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ, out)
        selector.register(process.stderr, selectors.EVENT_READ, errors)
        exited = None
        while selector.get_map():
            left = deadline - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired(process.args, TIMEOUT)
            # Asked before reading: what Git wrote before it ended is then there.
            if exited is None and process.poll() is not None:
                exited = time.monotonic()
            events = selector.select(min(left, 0.05))
            for key, _ in events:
                chunk = os.read(key.fd, 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                key.data.extend(chunk)
            if len(out) > max_output:
                raise _Failed("invalid", "too many files or too much data to read")
            del errors[:-_MAX_ERROR_OUTPUT]
            # A child that Git or SSH left behind may hold the pipes open for ever.
            if exited is not None and (not events or time.monotonic() - exited > 1):
                return


def _git(*args, input: bytes = b"", max_output: int = MAX_OUTPUT,
         held: int | None = None) -> bytes:
    """The output of one Git command; ``_Failed`` if it does not succeed in time.

    ``held`` is the descriptor of a lock that Git inherits, so that the lock lasts as long as
    Git does even if this process is killed.
    """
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
        process = None
        try:
            with _signals_held():
                # A session of its own: no terminal to ask at, and one group to kill.
                process = subprocess.Popen(
                    argv + list(args), stdin=stdin, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, env=env, cwd="/", start_new_session=True,
                    pass_fds=() if held is None else (held,))
                _unreaped.add(process)
            _collect_output(process, deadline, out, errors, max_output)
            process.wait(timeout=max(0, deadline - time.monotonic()))
        except BaseException as error:
            if process is not None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            if isinstance(error, subprocess.TimeoutExpired):
                raise _Failed("timeout", f"Git did not finish within {TIMEOUT} seconds") from None
            raise
        finally:
            if process is not None:
                process.stdout.close()
                process.stderr.close()
                if process.returncode is not None:
                    _unreaped.discard(process)
    if process.returncode:
        text = redact(errors.decode("utf-8", "replace")).replace("\r", "\n")
        text = jsonio.visible(text, "\n\t").strip()
        raise _Failed(_classify(text), text[-2000:] or f"git exited with {process.returncode}",
                      answered=process.returncode > 0)
    return bytes(out)


# What Git, SSH and HTTP servers say when a login is missing or refused. Git is told never to
# ask, so it reports that it could not.
_LOGIN_FAILURES = (
    "authentication failed", "could not read username", "could not read password",
    "unable to get password from user", "unable to get username from user",
    "terminal prompts disabled", "permission denied (", "host key verification failed",
    "too many authentication failures", "returned error: 401", "returned error: 403",
    "http 401", "http 403", "access denied", "invalid username or password",
)


def _classify(text: str) -> str:
    lowered = text.lower()
    if any(sign in lowered for sign in _LOGIN_FAILURES):
        return "auth_failed"
    if "transport" in lowered and "not allowed" in lowered or "mismatched algorithms" in lowered:
        return "invalid"
    return "unavailable"


def _error(failure: _Failed, what: str) -> DoughjoError:
    message = failure.message
    lowered = message.lower()
    if "repository" in lowered and "not found" in lowered:
        message += ("\nEither the repository does not exist or you have no access to it: "
                    "a host such as GitHub gives this answer for both.")
    elif failure.status == "auth_failed":
        message += ("\nThe repository may be private. Git needs a working login for that host "
                    "(an SSH key or a credential helper); try the same address with git.")
    elif "mismatched algorithms" in lowered:
        message = "the repository uses SHA-256 object names, which doughjo does not support"
    code = "invalid" if failure.status == "invalid" else "source_error"
    return DoughjoError(code, f"{what}: {message}", {"status": failure.status})


# --- fetching and reading --------------------------------------------------------------

@contextlib.contextmanager
def _locked(cache: Path):
    """The lock of one cache repository; yields its descriptor, to be passed on to Git."""
    cache.parent.mkdir(parents=True, exist_ok=True)
    with open(f"{cache}.lock", "ab") as lock:
        deadline = time.monotonic() + 3 * TIMEOUT  # as long as one fetch may take
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise _Failed("unavailable", "the cache is in use by another run of doughjo "
                                  "or by a program that one left running") from None
                time.sleep(0.05)
        try:
            _tidy(cache, lock.fileno())
            yield lock.fileno()
        finally:
            # Said outright, since a helper that Git left running still has the descriptor.
            # But not while a Git of ours may be alive: then it keeps the lock until it ends.
            if all(process.poll() is not None for process in [*_unreaped]):
                fcntl.flock(lock, fcntl.LOCK_UN)


def _aside(cache: Path) -> Path:
    """Where the old cache waits while a new one is fetched."""
    return cache.with_name(f"{cache.name}.old")


def _tidy(cache: Path, held: int) -> None:
    """End a swap of caches that was cut short: the new one stays only if its fetch ended.

    If Git cannot say whether it did, both stay and the failure is raised: going on could
    discard the only good one.
    """
    old = _aside(cache)
    if not old.is_dir():
        return
    try:
        fetched = _git(f"--git-dir={cache}", "for-each-ref", "--count=1", "refs/doughjo",
                       held=held)
    except _Failed as failure:
        if not failure.answered:
            raise
        fetched = b""
    if fetched:
        shutil.rmtree(old, ignore_errors=True)
    else:
        shutil.rmtree(cache, ignore_errors=True)
        old.rename(cache)


def _damaged(cache: Path, held: int | None = None) -> bool:
    """Whether the cache itself is at fault: an object is missing or broken."""
    if not cache.is_dir():
        return False
    try:
        _git(f"--git-dir={cache}", "fsck", "--no-dangling", "--no-progress", held=held)
    except _Failed as failure:
        return failure.status != "timeout"
    return False


def _fetch_into(url: str, ref: str, cache: Path, held: int) -> str:
    # The cache is ours alone while locked, so a lock of Git is left from a killed run.
    for stale in cache.rglob("*.lock"):
        stale.unlink(missing_ok=True)
    local = f"refs/doughjo/{hashlib.sha256(ref.encode()).hexdigest()[:32]}"
    # The format is stated: the user's configuration may prefer another for new repositories.
    _git("init", "--quiet", "--bare", "--template=", "--object-format=sha1", "--", str(cache),
         held=held)
    _git(f"--git-dir={cache}", "fetch", "--quiet", "--no-tags", "--depth=1", "--force",
         "--no-recurse-submodules", "--", url, f"+{ref}:{local}", held=held)
    return _git(f"--git-dir={cache}", "rev-parse", "--verify", f"{local}^{{commit}}",
                held=held).decode().strip()


def _fetch_anew(url: str, ref: str, cache: Path, held: int) -> str:
    """Fetch into an empty cache; the old one is given up only if that succeeds."""
    old = _aside(cache)
    shutil.rmtree(old, ignore_errors=True)
    if cache.is_dir():
        cache.rename(old)
    try:
        commit = _fetch_into(url, ref, cache, held)
    except BaseException:
        if old.is_dir():
            shutil.rmtree(cache, ignore_errors=True)
            old.rename(cache)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return commit


def fetch(url: str, ref: str, cache_dir, *, afresh: bool = False) -> str:
    """Bring ``ref`` of ``url`` into the bare repository ``cache_dir``; the commit it is.

    A cache that turns out damaged is discarded and fetched once more; ``afresh`` discards it
    to begin with.
    """
    url, ref, cache = canonical(url), check_ref(ref), Path(cache_dir)
    what = f"cannot fetch {ref} of {url}"
    try:
        with _locked(cache) as held:
            if afresh:
                commit = _fetch_anew(url, ref, cache, held)
            else:
                try:
                    commit = _fetch_into(url, ref, cache, held)
                except _Failed as failure:
                    if failure.status == "timeout" or not _damaged(cache, held):
                        raise
                    commit = _fetch_anew(url, ref, cache, held)
    except _Failed as failure:
        raise _error(failure, what) from None
    except OSError as error:
        raise _error(_Failed("unavailable", f"cannot use the cache: {error}"), what) from None
    if _COMMIT.fullmatch(ref) and commit != ref:
        raise DoughjoError("invalid", f"{what}: it is not that commit", {"status": "invalid"})
    return commit


def use(url: str, ref: str, cache_dir, read, commit: str | None = None) -> tuple:
    """``(commit, read(commit))`` out of the cache of ``url``.

    ``ref`` is fetched unless a ``commit`` is asked for, which is fetched only if the cache
    lacks it. If reading shows the cache to be damaged, it is fetched anew and read once more.
    """
    cache, pinned = Path(cache_dir), commit
    if _aside(cache).is_dir():  # a commit may be asked for that only the old cache holds
        with contextlib.suppress(_Failed, OSError), _locked(cache):
            pass  # taking the lock tidies; what goes wrong shows in what follows
    if pinned is None:
        commit = fetch(url, ref, cache)
    elif not has_commit(cache, pinned):
        fetch(url, pinned, cache)
    try:
        return commit, read(commit)
    except DoughjoError as error:
        if error.code != "corrupt" and not _damaged(cache):
            raise
    commit = fetch(url, pinned or ref, cache, afresh=True)
    try:
        return commit, read(commit)
    except DoughjoError as error:
        if error.code != "corrupt":
            raise
        raise DoughjoError("corrupt", "the repository is still unreadable after fetching it "
                           f"again: {error.message}") from None


def has_commit(cache_dir, commit: str) -> bool:
    try:
        _git(f"--git-dir={cache_dir}", "cat-file", "-e", f"{commit}^{{commit}}")
    except _Failed:
        return False
    return True


def _size(text) -> int:
    try:
        return int(text)
    except ValueError:  # "BAD": the object is missing or broken
        raise DoughjoError("corrupt", "the cache lacks an object or holds a broken one") from None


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
                        None if size == b"-" else _size(size), path))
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
        raise DoughjoError("invalid", f"the repository entry {path!r:.80} {why}",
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
                or "\\" in path or jsonio.has_hidden_in_name(path)):
            refuse(path, "has a path that is not allowed")
        if len(path) > bundle.MAX_PATH:
            refuse(path, f"has a path of more than {bundle.MAX_PATH} characters")
        if any(len(part.encode()) > MAX_NAME_BYTES for part in parts):
            refuse(path, f"has a name of more than {MAX_NAME_BYTES} bytes")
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
        if _size(size) > max_bytes:
            raise DoughjoError("invalid", f"{path!r} is larger than {max_bytes} bytes",
                               {"status": "invalid"})
        return _read_blobs(cache_dir, {oid: _size(size)})[oid]
    raise DoughjoError("invalid", f"there is no file {path!r} at {commit}", {"status": "invalid"})
