import fcntl
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from doughjo import errors, gitsource
from tests import CORE

LIMITS = gitsource.Limits(max_files=50, max_bytes=10_000)


def alive(pid):
    try:
        return "State:\tZ" not in Path(f"/proc/{pid}/status").read_text()
    except (FileNotFoundError, ProcessLookupError):  # it may go while being looked at
        return False


def wait_for(condition, seconds=20):
    until = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > until:
            raise AssertionError("gave up waiting")
        time.sleep(0.02)


class GitCase(unittest.TestCase):
    """A temporary home with its own Git configuration, and helpers to build repositories."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        home = self.tmp / "home"
        home.mkdir()
        self.config = home / ".gitconfig"
        self.config.write_text("[user]\n\tname = T\n\temail = t@example.invalid\n"
                               "[init]\n\tdefaultBranch = main\n")
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        for name in [n for n in os.environ if n.startswith(("GIT_", "DOUGHJO_", "SSH_"))]:
            del os.environ[name]
        os.environ.update(
            HOME=str(home), XDG_CONFIG_HOME=str(home / "config"),
            XDG_CACHE_HOME=str(home / "cache"), GIT_CONFIG_GLOBAL=str(self.config),
            GIT_CONFIG_NOSYSTEM="1", DOUGHJO_ALLOW_FILE_GIT="1")

    def git(self, repo, *args, input=None):
        done = subprocess.run(["git", "-C", str(repo), *args], input=input,
                              capture_output=True, check=True)
        return done.stdout.decode().strip()

    def repo(self, name, files=None):
        path = self.tmp / "repos" / name
        path.mkdir(parents=True)
        self.git(path, "init", "--quiet")
        if files is not None:
            self.commit(path, files)
        return path

    def commit(self, repo, files, message="change"):
        for name, body in files.items():
            target = repo / name
            if body is None:
                target.unlink()
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body if isinstance(body, bytes) else body.encode())
        self.git(repo, "add", "--all")
        self.git(repo, "commit", "--quiet", "--allow-empty", "-m", message)
        return self.git(repo, "rev-parse", "HEAD")

    def url(self, repo):
        return f"file://{repo}"

    def script(self, path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)
        return path

    def assertCode(self, code, call, *args, **kwargs):
        with self.assertRaises(errors.DoughjoError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code, caught.exception.message)
        return caught.exception


class CanonicalTest(GitCase):
    def test_accepted_forms(self):
        for url, expected in (
                ("https://Example.ORG/a/b.git", "https://example.org/a/b.git"),
                ("https://example.org:8443/a/", "https://example.org:8443/a"),
                ("ssh://git@example.org:22/a/b", "ssh://git@example.org:22/a/b"),
                ("ssh://example.org/~me/b", "ssh://example.org/~me/b"),
                ("git@GitHub.com:skomp/doughjo.git", "git@github.com:skomp/doughjo.git"),
                ("file:///srv/repo/", "file:///srv/repo")):
            with self.subTest(url=url):
                self.assertEqual(gitsource.canonical(url), expected)

    def test_refused_forms(self):
        for url in (
                "http://example.org/a", "git://example.org/a", "ftp://example.org/a",
                "ext::sh -c id", "ext::id", "fd::3", "x::https://example.org/a",
                "https://user@example.org/a", "https://user:secret@example.org/a",
                "ssh://user:secret@example.org/a", "user:secret@example.org:a",
                "-oProxyCommand=id", "ssh://-oProxyCommand=id/a", "ssh://-u@example.org/a",
                "-u@example.org:a", "git@-host:a", "git@example.org:-a", "git@example.org::a",
                "ssh://example.org/-a", "https://exa mple.org/a", "https://example.org/a\n",
                "https://example.org/a\x00", "https://example.org/a?token=secret",
                "https://example.org/a#x", "https://%2d@example.org/a", "https:///a",
                "https://example.org", "example.org:a", "/srv/repo", "../repo", "", None,
                "https://exämple.org/a", "file://host/srv/repo"):
            with self.subTest(url=url):
                error = self.assertCode("invalid", gitsource.canonical, url)
                self.assertNotIn("secret", error.message)

    def test_file_urls_need_the_switch(self):
        del os.environ["DOUGHJO_ALLOW_FILE_GIT"]
        self.assertCode("invalid", gitsource.canonical, "file:///srv/repo")

    def test_what_a_shell_would_run_inside_quotes_is_refused(self):
        """The source string is passed back as a shell argument, and authors write its parts."""
        for bad in ("$(id)", "`id`", "a'b", 'a"b', "a\\b"):
            with self.subTest(bad=bad):
                self.assertCode("invalid", gitsource.canonical, f"https://example.org/{bad}")
                self.assertCode("invalid", gitsource.canonical, f"git@example.org:{bad}")
                self.assertCode("invalid", gitsource.check_ref, f"v{bad}")
                self.assertCode("invalid", gitsource.check_path, f"dir/{bad}")

    def test_refs_and_paths(self):
        for ref in ("HEAD", "main", "v1.0.0", "feature/x", "a" * 40):
            self.assertEqual(gitsource.check_ref(ref), ref)
        for ref in ("-x", "--upload-pack=id", "a b", "a\n", "a..b", "a:b", "a^", "+a", "a*",
                    "a~1", "a@b", "a\\b", "/a", "a/", "", None):
            with self.subTest(ref=ref):
                self.assertCode("invalid", gitsource.check_ref, ref)
        for given, expected in (("", "."), (".", "."), ("a/b/", "a/b"), ("./a", "a")):
            self.assertEqual(gitsource.check_path(given), expected)
        for path in ("..", "a/../b", "/a", "a\\b", "a\nb", "a@b", ".git", "a/.GIT/b",
                     "a\u202eb", None):
            with self.subTest(path=path):
                self.assertCode("invalid", gitsource.check_path, path)


class FetchExportTest(GitCase):
    def setUp(self):
        super().setUp()
        self.cache = self.tmp / "cache.git"

    def export(self, commit, subpath=".", limits=LIMITS):
        destination = Path(tempfile.mkdtemp(dir=self.tmp)) / "out"
        gitsource.export(self.cache, commit, subpath, destination, limits)
        return {p.relative_to(destination).as_posix(): p.read_bytes()
                for p in destination.rglob("*") if p.is_file()}

    def test_fetches_the_head_a_branch_a_tag_and_a_commit(self):
        repo = self.repo("r", {"a/b/f.txt": "one", "g.txt": "g"})
        first = self.git(repo, "rev-parse", "HEAD")
        self.git(repo, "tag", "-a", "v1", "-m", "v1")
        second = self.commit(repo, {"a/b/f.txt": "two"})
        for ref, expected in (("HEAD", second), ("main", second), ("v1", first), (first, first)):
            with self.subTest(ref=ref):
                self.assertEqual(gitsource.fetch(self.url(repo), ref, self.cache), expected)
        self.assertEqual(self.export(first, "a"), {"b/f.txt": b"one"})
        self.assertEqual(self.export(second), {"a/b/f.txt": b"two", "g.txt": b"g"})
        self.assertEqual(gitsource.read_file(self.cache, second, "a/b/f.txt", 100), b"two")
        self.assertFalse((self.cache / "a").exists(), "nothing is checked out")

    def test_missing_things(self):
        repo = self.repo("r", {"f.txt": "x"})
        commit = gitsource.fetch(self.url(repo), "HEAD", self.cache)
        for ref in ("no-such-branch", "0" * 40):
            with self.subTest(ref=ref):
                error = self.assertCode("source_error", gitsource.fetch,
                                        self.url(repo), ref, self.cache)
                self.assertEqual(error.details["status"], "unavailable")
        for subpath in ("nope", "f.txt"):
            with self.subTest(subpath=subpath):
                self.assertCode("invalid", self.export, commit, subpath)
        self.assertCode("invalid", gitsource.read_file, self.cache, commit, "nope.json", 100)

    def test_a_lock_left_by_a_killed_fetch_does_not_block(self):
        repo = self.repo("r", {"f.txt": "x"})
        gitsource.fetch(self.url(repo), "HEAD", self.cache)
        (self.cache / "shallow.lock").write_bytes(b"")
        commit = self.commit(repo, {"f.txt": "y"})
        self.assertEqual(gitsource.fetch(self.url(repo), "HEAD", self.cache), commit)

    def refuses(self, repo, needle, subpath="."):
        commit = gitsource.fetch(self.url(repo), "HEAD", self.cache)
        destination = self.tmp / "refused"
        error = self.assertCode("invalid", gitsource.export, self.cache, commit, subpath,
                                destination, LIMITS)
        self.assertIn(needle, error.message)
        self.assertFalse(destination.exists(), "nothing may be written")

    def test_symlink_entries(self):
        repo = self.repo("r")
        (self.tmp / "secret").write_text("private")
        (repo / "b").mkdir()
        os.symlink(self.tmp / "secret", repo / "b" / "link.md")
        self.commit(repo, {})
        # Control: a checkout would create the link and read through it.
        self.git(self.tmp, "clone", "--quiet", str(repo), "clone")
        self.assertEqual((self.tmp / "clone" / "b" / "link.md").read_text(), "private")
        self.refuses(repo, "symlink", "b")
        error = self.assertCode("invalid", gitsource.export, self.cache,
                                self.git(repo, "rev-parse", "HEAD"), "b/link.md",
                                self.tmp / "x", LIMITS)
        self.assertIn("directory", error.message)

    def test_submodule_and_executable_entries(self):
        repo = self.repo("sub", {"f.txt": "x"})
        head = self.git(repo, "rev-parse", "HEAD")
        self.git(repo, "update-index", "--add", "--cacheinfo", f"160000,{head},inner")
        self.git(repo, "commit", "--quiet", "-m", "submodule")
        self.refuses(repo, "submodule")
        other = self.repo("exe", {"f.txt": "x"})
        self.git(other, "update-index", "--chmod=+x", "f.txt")
        self.git(other, "commit", "--quiet", "-m", "executable")
        self.refuses(other, "executable")

    def tree(self, repo, *entries):
        """A tree object written as given, however malformed: (mode, name, object)."""
        body = b"".join(f"{mode} {name}".encode() + b"\0" + bytes.fromhex(oid)
                        for mode, name, oid in entries)
        return self.git(repo, "hash-object", "-t", "tree", "--literally", "-w", "--stdin",
                        input=body)

    def crafted(self, repo, tree):
        commit = self.git(repo, "commit-tree", tree, "-m", "crafted")
        self.git(repo, "update-ref", "refs/heads/main", commit)

    def test_paths_that_escape_or_collide(self):
        for number, (needle, names) in enumerate((
                ("path", [("100644", "..")]), ("path", [("100644", "../x")]),
                ("path", [("100644", "/etc")]), ("path", [("100644", ".GIT")]),
                ("path", [("100644", "a\\b")]), ("path", [("100644", "a\nb")]),
                ("case", [("100644", "A.md"), ("100644", "a.md")]))):
            with self.subTest(names=names):
                repo = self.repo(f"r{number}", {})
                blob = self.git(repo, "hash-object", "-w", "--stdin", input=b"x")
                self.crafted(repo, self.tree(repo, *((m, n, blob) for m, n in names)))
                shutil.rmtree(self.cache, ignore_errors=True)
                self.refuses(repo, needle)

    def test_directories_that_differ_only_in_case(self):
        repo = self.repo("r", {})
        blob = self.git(repo, "hash-object", "-w", "--stdin", input=b"x")
        one = self.tree(repo, ("100644", "f", blob))
        two = self.tree(repo, ("100644", "g", blob))
        self.crafted(repo, self.tree(repo, ("40000", "Dir", one), ("40000", "dir", two)))
        self.refuses(repo, "case")

    def test_names_that_are_too_long(self):
        for number, (needle, names) in enumerate((
                ("255", ["n" * 300]), ("255", ["\u00e4" * 128]),
                ("path", ["d" * 100, "e" * 100, "f" * 100]))):
            with self.subTest(names=[len(n) for n in names]):
                repo = self.repo(f"long{number}", {})
                oid = self.git(repo, "hash-object", "-w", "--stdin", input=b"x")
                mode = "100644"
                for name in reversed(names):
                    oid, mode = self.tree(repo, (mode, name, oid)), "40000"
                self.crafted(repo, oid)
                shutil.rmtree(self.cache, ignore_errors=True)
                self.refuses(repo, needle)

    def test_a_refused_entry_is_not_quoted_whole(self):
        for mode in ("120000", "100755", "100644"):
            with self.subTest(mode=mode):
                repo = self.repo(f"huge{mode}", {})
                blob = self.git(repo, "hash-object", "-w", "--stdin", input=b"x")
                name = "n" * 1_000_000 + ("" if mode != "100644" else chr(0x202e))
                self.crafted(repo, self.tree(repo, (mode, name, blob)))
                shutil.rmtree(self.cache, ignore_errors=True)
                commit = gitsource.fetch(self.url(repo), "HEAD", self.cache)
                error = self.assertCode("invalid", gitsource.export, self.cache, commit, ".",
                                        self.tmp / "huge-out", LIMITS)
                self.assertLess(len(error.message), 300)

    def test_limits_are_checked_before_content_is_read(self):
        many = self.repo("many", {f"f{n}.txt": "" for n in range(51)})
        big = self.repo("big", {"a.txt": "x" * 6000, "b.txt": "y" * 6000})
        for repo, needle in ((many, "files"), (big, "bytes")):
            with self.subTest(needle=needle):
                with mock.patch("doughjo.gitsource._read_blobs") as read:
                    self.refuses(repo, needle)
                read.assert_not_called()

    def test_a_tree_bomb_is_cut_off(self):
        repo = self.repo("bomb", {})
        blob = self.git(repo, "hash-object", "-w", "--stdin", input=b"")
        tree = self.tree(repo, ("100644", "f", blob))
        for _ in range(9):  # ten entries a level: a thousand million files
            tree = self.tree(repo, *(("40000", f"d{n}", tree) for n in range(10)))
        self.crafted(repo, tree)
        started = time.monotonic()
        self.refuses(repo, "files")
        self.assertLess(time.monotonic() - started, 30)


class DamagedCacheTest(GitCase):
    def setUp(self):
        super().setUp()
        self.cache = self.tmp / "cache.git"
        self.source = self.repo("r", {"a.txt": "one", "d/b.txt": "two"})

    def read(self, **kwargs):
        def files(commit):
            destination = Path(tempfile.mkdtemp(dir=self.tmp)) / "out"
            gitsource.export(self.cache, commit, ".", destination, LIMITS)
            return (destination / "a.txt").read_text()
        return gitsource.use(self.url(self.source), "HEAD", self.cache, files, **kwargs)

    def remove_object(self, spec):
        """Unpack the cache and delete one object of it."""
        oid = self.git(self.source, "rev-parse", spec)
        for pack in (self.cache / "objects" / "pack").glob("*.pack"):
            moved = self.tmp / pack.name
            pack.rename(moved)
            for other in pack.parent.glob(pack.stem + ".*"):
                other.unlink()
            self.git(self.cache, "unpack-objects", "-q", input=moved.read_bytes())
            moved.unlink()
        (self.cache / "objects" / oid[:2] / oid[2:]).unlink()

    def test_a_missing_or_broken_object_is_fetched_again(self):
        commit = self.git(self.source, "rev-parse", "HEAD")
        for spec in ("HEAD:a.txt", "HEAD:d", "HEAD^{tree}", "HEAD"):
            for pinned in (None, commit):
                with self.subTest(spec=spec, pinned=bool(pinned)):
                    shutil.rmtree(self.cache, ignore_errors=True)
                    gitsource.fetch(self.url(self.source), "HEAD", self.cache)
                    self.remove_object(spec)
                    self.assertEqual(self.read(commit=pinned), (commit, "one"))
                    self.assertEqual(
                        gitsource.fetch(self.url(self.source), "HEAD", self.cache), commit)

    def test_a_cache_that_is_no_repository_any_more_is_replaced(self):
        gitsource.fetch(self.url(self.source), "HEAD", self.cache)
        (self.cache / "config").write_text("[[[")
        self.assertEqual(self.read()[1], "one")

    def test_the_old_cache_stays_until_a_new_one_has_been_fetched(self):
        commit = gitsource.fetch(self.url(self.source), "HEAD", self.cache)
        self.remove_object("HEAD:a.txt")
        self.source.rename(self.tmp / "unreachable")
        error = self.assertCode("source_error", gitsource.fetch,
                                self.url(self.source), "HEAD", self.cache)
        self.assertEqual(error.details["status"], "unavailable")
        self.assertTrue(gitsource.has_commit(self.cache, commit))
        self.assertEqual(list(self.tmp.glob("cache.git.old*")), [])

    def test_a_swap_that_did_not_end_is_tidied_by_the_next_use(self):
        commit = gitsource.fetch(self.url(self.source), "HEAD", self.cache)
        kept = self.tmp / "kept"
        shutil.copytree(self.cache, kept)
        old = self.tmp / "cache.git.old"
        url = self.url(self.source)
        self.source.rename(self.tmp / "unreachable")
        for state in ("nothing in its place", "an empty repository in its place",
                      "the new one in its place"):
            with self.subTest(state=state):
                shutil.rmtree(self.cache, ignore_errors=True)
                shutil.copytree(kept, old)
                if state.startswith("an empty"):
                    self.git(self.tmp, "init", "--quiet", "--bare", str(self.cache))
                if state.startswith("the new"):
                    shutil.copytree(kept, self.cache)
                found, listed = gitsource.use(
                    url, "HEAD", self.cache,
                    lambda c: gitsource.read_file(self.cache, c, "a.txt", 100), commit)
                self.assertEqual((found, listed), (commit, b"one"))
                self.assertFalse(old.exists())

    def test_a_git_that_gives_no_verdict_leaves_both_caches(self):
        gitsource.fetch(self.url(self.source), "HEAD", self.cache)
        old = self.tmp / "cache.git.old"
        shutil.copytree(self.cache, old)
        shutil.rmtree(self.cache)
        self.git(self.tmp, "init", "--quiet", "--bare", str(self.cache))

        def listing():
            return sorted(str(p.relative_to(self.tmp)) for d in (self.cache, old)
                          for p in d.rglob("*"))

        kept = listing()
        hang = self.script(self.tmp / "hang" / "git",
                           'case "$*" in *for-each-ref*) exec sleep 30;; esac\n'
                           f'exec "{shutil.which("git")}" "$@"\n')
        killed = self.script(self.tmp / "killed" / "git",
                             'case "$*" in *for-each-ref*) kill -9 $$;; esac\n'
                             f'exec "{shutil.which("git")}" "$@"\n')
        empty = self.tmp / "empty"
        empty.mkdir()
        usual = os.environ["PATH"]
        for name, path, status in (("timeout", f"{hang.parent}:{usual}", "timeout"),
                                   ("killed", f"{killed.parent}:{usual}", "unavailable"),
                                   ("no git", str(empty), "unavailable")):
            with self.subTest(name):
                with mock.patch.dict(os.environ, PATH=path), \
                        mock.patch("doughjo.gitsource.TIMEOUT", 2.0):
                    error = self.assertCode("source_error", gitsource.fetch,
                                            self.url(self.source), "HEAD", self.cache,
                                            afresh=True)
                self.assertEqual(error.details["status"], status)
                self.assertEqual(listing(), kept)

    def test_what_is_wrong_is_said_when_fetching_again_does_not_help(self):
        def broken(commit):
            raise errors.DoughjoError("corrupt", "object 1234 is unreadable")
        with mock.patch("doughjo.gitsource.fetch", wraps=gitsource.fetch) as fetch:
            error = self.assertCode("corrupt", gitsource.use, self.url(self.source), "HEAD",
                                    self.cache, broken)
        self.assertIn("object 1234", error.message)
        self.assertIn("again", error.message)


class GitEnvironmentTest(GitCase):
    def setUp(self):
        super().setUp()
        self.cache = self.tmp / "cache.git"

    def fake_ssh(self, body):
        """A program named ssh that notes its arguments and environment, then runs ``body``."""
        log = self.tmp / "ssh.log"
        fake = self.script(self.tmp / "fake" / "ssh",
                           f'echo "$@" > "{log}"\nenv > "{log}.env"\n{body}\n')
        os.environ["GIT_SSH_COMMAND"] = f"{fake} -i mykey"
        return log

    def test_the_environment_of_git(self):
        log = self.fake_ssh("exit 255")
        os.environ.update(GIT_ASKPASS="/bin/echo", SSH_ASKPASS="/bin/echo", SSH_AUTH_SOCK="/s")
        self.assertCode("source_error", gitsource.fetch,
                        "ssh://git@example.invalid/r", "HEAD", self.cache)
        arguments = log.read_text()
        for needle in ("-i mykey", "-o BatchMode=yes", "-o ConnectTimeout="):
            self.assertIn(needle, arguments)
        env = dict(line.split("=", 1) for line in Path(f"{log}.env").read_text().splitlines()
                   if "=" in line)
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(env["GIT_ASKPASS"], "")
        self.assertNotIn("SSH_ASKPASS", env)
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "https:ssh:file")
        self.assertEqual(env["SSH_AUTH_SOCK"], "/s")

    def test_a_configured_ssh_command_is_kept(self):
        log = self.tmp / "configured.log"
        fake = self.script(self.tmp / "c" / "ssh", f'echo "$@" > "{log}"\nexit 255\n')
        with self.config.open("a") as handle:
            handle.write(f"[core]\n\tsshCommand = {fake} -i configured\n")
        self.assertCode("source_error", gitsource.fetch,
                        "git@example.invalid:r", "HEAD", self.cache)
        self.assertIn("-i configured", log.read_text())
        self.assertIn("BatchMode=yes", log.read_text())

    def test_the_callers_git_variables_are_ignored(self):
        repo = self.repo("r", {"f.txt": "x"})
        commit = self.git(repo, "rev-parse", "HEAD")
        os.environ.update(
            GIT_DIR=str(self.tmp / "elsewhere"), GIT_WORK_TREE=str(self.tmp / "tree"),
            GIT_OBJECT_DIRECTORY=str(self.tmp / "objects"), GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0=f"url.file:///nowhere/.insteadOf", GIT_CONFIG_VALUE_0="file://")
        # Control: plain Git obeys them.
        plain = subprocess.run(["git", "ls-remote", self.url(repo)], capture_output=True)
        self.assertNotEqual(plain.returncode, 0)
        self.assertEqual(gitsource.fetch(self.url(repo), "HEAD", self.cache), commit)
        self.assertFalse((self.tmp / "elsewhere").exists())
        self.assertFalse((self.tmp / "objects").exists())

    def test_hooks_do_not_run(self):
        repo = self.repo("r", {"f.txt": "x"})
        marker = self.tmp / "hook-ran"
        self.script(self.tmp / "hooks" / "reference-transaction", f'touch "{marker}"\n')
        with self.config.open("a") as handle:
            handle.write(f"[core]\n\thooksPath = {self.tmp / 'hooks'}\n")
        # Control: a plain fetch runs the hook.
        self.git(self.tmp, "init", "--quiet", "--bare", "control.git")
        self.git(self.tmp / "control.git", "fetch", "--quiet", self.url(repo), "HEAD:refs/x/y")
        self.assertTrue(marker.exists())
        marker.unlink()
        gitsource.fetch(self.url(repo), "HEAD", self.cache)
        self.assertFalse(marker.exists())

    def test_the_ext_transport_is_blocked_even_past_the_url_check(self):
        marker = self.tmp / "ext-ran"
        url = f"ext::touch {marker}"
        with self.config.open("a") as handle:
            handle.write('[protocol "ext"]\n\tallow = always\n')
        # Control: with this configuration plain Git runs the command.
        subprocess.run(["git", "ls-remote", url], capture_output=True)
        self.assertTrue(marker.exists())
        marker.unlink()
        self.assertCode("invalid", gitsource.fetch, url, "HEAD", self.cache)
        with mock.patch("doughjo.gitsource.canonical", lambda value: value):
            self.assertCode("invalid", gitsource.fetch, url, "HEAD", self.cache)
        self.assertFalse(marker.exists())

    def test_a_login_failure(self):
        for message in ("git@example.invalid: Permission denied (publickey).",
                        "Host key verification failed."):
            with self.subTest(message=message):
                self.fake_ssh(f"echo '{message}' >&2; exit 255")
                error = self.assertCode("source_error", gitsource.fetch,
                                        "git@example.invalid:r", "HEAD", self.cache)
                self.assertEqual(error.details["status"], "auth_failed")

    def test_not_found_may_mean_no_access(self):
        self.fake_ssh("echo 'ERROR: Repository not found.' >&2; exit 1")
        error = self.assertCode("source_error", gitsource.fetch,
                                "git@example.invalid:r", "HEAD", self.cache)
        self.assertEqual(error.details["status"], "unavailable")
        self.assertIn("does not exist", error.message)
        self.assertIn("no access", error.message)

    def test_credentials_in_error_text_are_removed(self):
        self.fake_ssh("echo 'fatal: https://me:hunter2@example.org/r?key=hunter3 broke' >&2; exit 1")
        error = self.assertCode("source_error", gitsource.fetch,
                                "git@example.invalid:r", "HEAD", self.cache)
        self.assertIn("https://[removed]@example.org/r?[removed] broke", error.message)
        self.assertNotIn("hunter", error.message + str(error.details))

    def test_the_wordings_of_a_refused_login(self):
        for text in (
                "fatal: unable to get password from user",
                "fatal: unable to get username from user",
                "fatal: could not read Username for 'https://github.com': terminal prompts disabled",
                "fatal: could not read Password for 'https://u@github.com': No such device",
                "fatal: Authentication failed for 'https://github.com/a/b.git/'",
                "error: RPC failed; HTTP 401 curl 22 The requested URL returned error: 401",
                "fatal: unable to access 'https://e/r/': The requested URL returned error: 403",
                "error: RPC failed; HTTP 403 curl 22",
                "git@github.com: Permission denied (publickey).",
                "Host key verification failed.",
                "Received disconnect: Too many authentication failures"):
            with self.subTest(text=text):
                self.assertEqual(gitsource._classify(text), "auth_failed")
        self.assertEqual(gitsource._classify("Could not resolve host: e"), "unavailable")

    def test_a_refused_login_says_what_is_needed(self):
        self.fake_ssh("echo 'fatal: unable to get password from user' >&2; exit 128")
        error = self.assertCode("source_error", gitsource.fetch,
                                "git@example.invalid:r", "HEAD", self.cache)
        self.assertEqual(error.details["status"], "auth_failed")
        for needle in ("private", "login"):
            self.assertIn(needle, error.message)

    def test_control_and_direction_characters_of_a_server_are_not_passed_on(self):
        self.fake_ssh("printf 'evil\\342\\200\\256txt\\302\\233\\033[2J\\n' >&2; exit 1")
        error = self.assertCode("source_error", gitsource.fetch,
                                "git@example.invalid:r", "HEAD", self.cache)
        self.assertIn("evil\\u202etxt\\u009b\\u001b[2J", error.message)
        for char in (0x202e, 0x9b, 0x1b):
            self.assertNotIn(chr(char), error.message)

    def test_ssh_never_forwards(self):
        log = self.fake_ssh("exit 255")
        self.assertCode("source_error", gitsource.fetch,
                        "git@example.invalid:r", "HEAD", self.cache)
        for needle in ("-o ForwardAgent=no", "-o ClearAllForwardings=yes"):
            self.assertIn(needle, log.read_text())

    def serve(self, repo, before):
        """An SSH URL that serves ``repo`` through a fake ssh, which first runs ``before``."""
        self.fake_ssh(f'{before}\nexec git-upload-pack "{repo}"')
        return "git@example.invalid:r"

    def test_a_child_that_ssh_leaves_behind_neither_delays_nor_blocks(self):
        repo = self.repo("r", {"f.txt": "x"})
        pid = self.tmp / "left.pid"
        url = self.serve(repo, f'sleep 30 & echo $! >> "{pid}"')  # holds stderr and the lock
        self.addCleanup(lambda: [os.kill(int(p), 9) for p in pid.read_text().split()
                                 if alive(int(p))])
        started = time.monotonic()
        with mock.patch("doughjo.gitsource.TIMEOUT", 20):
            for _ in range(2):
                gitsource.fetch(url, "HEAD", self.cache)
        self.assertLess(time.monotonic() - started, 15)

    def test_the_cache_stays_locked_while_git_lives(self):
        log = self.tmp / "git.pid"
        self.fake_ssh(f'echo $$ > "{log}"; exec sleep 30')
        child = subprocess.Popen(
            [sys.executable, "-c", "import sys; from doughjo import gitsource; "
             "gitsource.fetch('git@example.invalid:r', 'HEAD', sys.argv[1])", str(self.cache)],
            env={**os.environ, "PYTHONPATH": str(CORE)}, stderr=subprocess.DEVNULL)
        wait_for(lambda: log.exists() and log.read_text())
        child.kill()  # nothing of doughjo can clean up now
        child.wait()
        sleeper = int(log.read_text())
        self.addCleanup(lambda: alive(sleeper) and os.kill(sleeper, 9))
        with open(f"{self.cache}.lock", "ab") as lock:
            with self.assertRaises(BlockingIOError):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with mock.patch("doughjo.gitsource.TIMEOUT", 0.2):
            error = self.assertCode("source_error", gitsource.fetch,
                                    "git@example.invalid:r", "HEAD", self.cache)
        self.assertIn("in use", error.message)

    def test_an_interrupted_clean_up_leaves_the_lock_to_the_child(self):
        log = self.tmp / "git.pid"
        self.fake_ssh(f'echo $$ > "{log}"; exec sleep 30')
        started = []
        popen = subprocess.Popen

        def noted(*args, **kwargs):
            started.append(popen(*args, **kwargs))
            return started[-1]

        self.addCleanup(lambda: [(os.killpg(p.pid, 9), p.wait())
                                 for p in started if p.poll() is None])
        with mock.patch("doughjo.gitsource.subprocess.Popen", noted):
            with mock.patch("doughjo.gitsource.TIMEOUT", 1.0):
                with mock.patch("os.killpg", side_effect=KeyboardInterrupt):
                    with self.assertRaises(KeyboardInterrupt):
                        gitsource.fetch("git@example.invalid:r", "HEAD", self.cache)
        with open(f"{self.cache}.lock", "ab") as lock:
            with self.assertRaises(BlockingIOError):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_sha256(self):
        with self.config.open("a") as handle:
            handle.write("[init]\n\tdefaultObjectFormat = sha256\n")
        usual = self.tmp / "repos" / "sha1"
        self.git(self.tmp, "init", "--quiet", "--object-format=sha1", str(usual))
        commit = self.commit(usual, {"f.txt": "x"})
        self.assertEqual(gitsource.fetch(self.url(usual), "HEAD", self.cache), commit)
        other = self.repo("sha256", {"f.txt": "x"})
        self.assertEqual(len(self.git(other, "rev-parse", "HEAD")), 64)
        error = self.assertCode("invalid", gitsource.fetch, self.url(other), "HEAD",
                                self.tmp / "other.git")
        self.assertIn("SHA-256", error.message)

    def test_long_hostile_text_is_redacted_quickly(self):
        # Work per character must not grow with the text: a quadratic "://" takes many
        # seconds here, a linear one a few hundredths.
        for text in ("a" * 500_000, "://" * 100_000, "x://a?" * 50_000, "a:" * 250_000,
                     "a://b@" * 50_000, "x://" + "@" * 300_000):
            started = time.monotonic()
            gitsource.redact(text)
            self.assertLess(time.monotonic() - started, 2, text[:10])

    def test_nothing_of_a_credential_stays_however_long_the_word(self):
        long = "p" * 100_000
        for text, expected in (
            (f"https://user:{long}@host/r", "https://[removed]@host/r"),
            (f"https://host/{long}?token=s3cret", f"https://host/{long}?[removed]"),
            (f"user:{long}@host:path", "[removed]@host:path"),
            (f"fatal: 'https://u:s3@h/r?k=v' x://y z@a:b", "fatal: 'https://[removed]@h/r?[removed]' x://y z@a:b"),
            ("ssh://git@h/r ssh://git:pw@h/r SSH://git@h", "ssh://git@h/r ssh://[removed]@h/r SSH://git@h"),
            ("a://u@x://v@h/p", "a://[removed]@h/p"),
        ):
            with self.subTest(text=text[:40]):
                self.assertEqual(gitsource.redact(text), expected)

    def test_a_credential_with_characters_that_end_a_url_stays_hidden(self):
        for text, expected in (
            ("https://u:p/w@h/x", "https://[removed]@h/x"),
            ("https://me:s3c'ret@h/x", "https://[removed]@h/x"),
            ('https://me:s3c"ret@h/x', "https://[removed]@h/x"),
            ("https://me:s3c ret@h/x", "https://[removed]@h/x"),
            ("fatal: 'https://me:s3c ret@h/x' broke", "fatal: 'https://[removed]@h/x' broke"),
            ("https://me:a@s3c ret@h/x", "https://[removed]@h/x"),
            ("ssh://git:s3c/ret@h/x", "ssh://[removed]@h/x"),
            ("https://u:s3c?ret@h/x", "https://[removed]@h/x"),
            ("https://u:s3c://ret@h/x", "https://[removed]@h/x"),
            ("https://h?token=ab@cd", "https://h?[removed]"),
            ("https://h/p?k=a:b@c end", "https://h/p?[removed] end"),
            ("https://tokenS3c@h:443/x", "https://[removed]@h:443/x"),
            ("https://h:443/x\nmail a@b", "https://h:443/x\nmail a@b"),
            ("git@host:path and https://h/r, git@host:o/r.git",
             "git@host:path and https://h/r, git@host:o/r.git"),
            ("git@host:path", "git@host:path"),
        ):
            with self.subTest(text=text):
                self.assertEqual(gitsource.redact(text), expected)

    def test_what_was_cut_is_marked(self):
        for text, expected in (
            ("https://tok/en@h/x", "https://[removed]@h/x"),
            ("fatal: 'https://tok/en@h/x/' broke", "fatal: 'https://[removed]@h/x/' broke"),
            ("ssh://tok/en@h/x", "ssh://[removed]@h/x"),
            ("ssh://git@h/x", "ssh://git@h/x"),
            ("unable to access 'https://h/r.git/': no (ask admin@z)",
             "unable to access 'https://[removed]@z)"),
        ):
            with self.subTest(text=text):
                self.assertEqual(gitsource.redact(text), expected)
                self.assertEqual(gitsource.redact(expected), expected)

    def test_a_refused_url_that_may_hold_a_secret_is_not_echoed(self):
        for url in ("https://u:p/w@h/x", "https://me:s3c'ret@h/x", "https://me:s3c ret@h/x",
                    "https://h?token=s3cret", "s3c ret@h:x", "http://s3cret@h/x"):
            with self.subTest(url=url):
                error = self.assertCode("invalid", gitsource.canonical, url)
                for part in ("s3c", "p/w", url):
                    self.assertNotIn(part, error.message)
        self.assertIn("http://h/x",
                      self.assertCode("invalid", gitsource.canonical, "http://h/x").message)

    def test_a_timeout_kills_the_whole_process_group(self):
        pid = self.tmp / "sleeper.pid"
        self.fake_ssh(f'sleep 30 &\necho $! > "{pid}"\nwait')
        started = time.monotonic()
        with mock.patch("doughjo.gitsource.TIMEOUT", 1.0):
            error = self.assertCode("source_error", gitsource.fetch,
                                    "git@example.invalid:r", "HEAD", self.cache)
        self.assertEqual(error.details["status"], "timeout")
        self.assertLess(time.monotonic() - started, 15)
        sleeper = int(pid.read_text())
        wait_for(lambda: not alive(sleeper), 5)


if __name__ == "__main__":
    unittest.main()
