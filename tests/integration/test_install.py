import contextlib
import fcntl
import io
import json
import multiprocessing
import os
import shutil
import signal
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from doughjo import bundle, catalog, cli, gitsource, install, workspace
from tests import ROOT
from tests.unit.test_catalog import CatalogCase, document, entry
from tests.unit.test_gitsource import alive, wait_for

FIXTURE = ROOT / "tests" / "fixtures" / "bundles" / "boil-and-bake"
ID = "boil-and-bake"


class InstallCase(CatalogCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "work" / ".doughjo"
        self.root.mkdir(parents=True)

    def bundle_files(self, under, **manifest):
        """The fixture bundle as files of a repository, below ``under``."""
        files = {f"{under}/{p.relative_to(FIXTURE).as_posix()}": p.read_bytes()
                 for p in FIXTURE.rglob("*") if p.is_file()}
        if manifest:
            body = json.loads(files[f"{under}/bundle.json"])
            files[f"{under}/bundle.json"] = json.dumps({**body, **manifest}).encode()
        return files

    def published(self, extra=None):
        """A Git catalogue with one bundle beside it, configured as ``mine``."""
        repo = self.repo("cat", {"catalog.json": document(entry()), **self.bundle_files(ID),
                                 **(extra or {})})
        self.configure(("mine", self.git_source(repo)))
        catalog.refresh()
        return repo, f"git:{self.url(repo)}@HEAD:{ID}"

    def tree(self):
        return {p.relative_to(self.root).as_posix(): (p.lstat().st_mtime_ns, p.lstat().st_size)
                for p in self.root.rglob("*")}

    def install(self, source, **kwargs):
        return install.install(self.root, ID, trust_source=source, **kwargs)

    def snapshots(self):
        base = self.root / "bundles" / ID
        return sorted(p.name for p in base.iterdir()) if base.is_dir() else []

    def assertNothingLeft(self):
        self.assertEqual([p for p in self.root.rglob("*") if p.is_file() and p.name != ".lock"], [])
        self.assertEqual(self.snapshots(), [])
        self.assertEqual(list(self.root.glob("bundles/.staging-*")), [])


class InstallTest(InstallCase):
    def test_without_trust_nothing_is_fetched_or_written(self):
        repo, source = self.published()
        for given in (None, "", source + "x", f"git:{self.url(repo)}@main:{ID}"):
            with self.subTest(given=given):
                with mock.patch("doughjo.gitsource.fetch") as fetch:
                    error = self.assertCode("untrusted_source", self.install, given)
                fetch.assert_not_called()
                self.assertIn(source, error.message)
                self.assertEqual(error.details, {"source": source, "url": self.url(repo),
                                                 "ref": "HEAD", "path": ID})
                self.assertEqual(self.tree(), {})

    def test_install_from_a_git_catalogue_at_its_cached_commit(self):
        repo, source = self.published()
        cached = self.git(repo, "rev-parse", "HEAD")
        self.commit(repo, {f"{ID}/instructions.md": "changed after the refresh"})
        record = self.install(source)
        self.assertEqual(
            {k: record[k] for k in ("catalog", "source", "type", "url", "ref", "commit", "path")},
            {"catalog": "mine", "source": source, "type": "git", "url": self.url(repo),
             "ref": "HEAD", "commit": cached, "path": ID})
        self.assertEqual(record["bundle"]["id"], ID)
        self.assertEqual(record["bundle"]["version"], "0.1.0")
        self.assertEqual(record["warnings"], [])
        self.assertFalse(record["reused"])
        digest = record["bundle"]["digest"]
        self.assertEqual(self.snapshots(), [f"0.1.0-{digest[:12]}"])
        loaded = install.load(self.root, ID, "0.1.0", digest)
        self.assertEqual(loaded.digest, digest)
        self.assertEqual((loaded.root / "instructions.md").read_bytes(),
                         (FIXTURE / "instructions.md").read_bytes())
        for path in (self.root / "bundles" / ID).rglob("*"):
            if path.is_file():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o444, path)
        self.assertEqual([r["source"] for r in install.installed(self.root)], [source])
        self.assertTrue(install.inspect(self.root, ID)["installed"])

    def test_the_cache_may_be_gone(self):
        repo, source = self.published()
        shutil.rmtree(Path(os.environ["XDG_CACHE_HOME"]) / "doughjo" / "git")
        self.assertEqual(self.install(source)["commit"], self.git(repo, "rev-parse", "HEAD"))

    def test_a_bundle_in_another_repository(self):
        other = self.repo("other", self.bundle_files("nested/dir/bundle"))
        tagged = self.git(other, "rev-parse", "HEAD")
        self.git(other, "tag", "v1")
        self.commit(other, {"later.txt": "x"})
        spot = {"type": "git", "url": self.url(other), "ref": "v1", "path": "nested/dir/bundle"}
        self.configure(("mine", self.file_catalog("f", entry(source=spot, version="9.0.0"))))
        source = f"git:{self.url(other)}@v1:nested/dir/bundle"
        self.assertFalse(install.inspect(self.root, ID)["installed"])
        resolved = install.resolve(ID)
        self.assertEqual((resolved["commit"], resolved["version"]), (tagged, "0.1.0"))
        self.assertEqual(self.tree(), {})
        record = self.install(source)
        self.assertEqual(record["commit"], tagged)
        self.assertEqual(record["bundle"]["digest"], resolved["digest"])
        for result in (record, resolved):
            self.assertIn("9.0.0", result["warnings"][0])

    def test_local_sources(self):
        shutil.copytree(FIXTURE, self.tmp / "f" / ID)
        (self.tmp / "f" / ID / ".git").mkdir()
        (self.tmp / "f" / ID / ".git" / "config").write_text("x")
        for spot in ({"type": "relative", "path": ID},
                     {"type": "local", "path": str(self.tmp / "f" / ID)}):
            with self.subTest(spot=spot):
                self.configure(("mine", self.file_catalog("f", entry(source=spot))))
                source = f"local:{self.tmp}/f/{ID}"
                record = self.install(source)
                self.assertEqual((record["url"], record["ref"], record["commit"], record["path"]),
                                 (None, None, None, f"{self.tmp}/f/{ID}"))
                content = self.root / "bundles" / ID / self.snapshots()[0] / "content"
                self.assertFalse((content / ".git").exists())
                shutil.rmtree(self.root / "bundles")

    def test_a_relative_source_through_a_symlink_is_refused(self):
        shutil.copytree(FIXTURE, self.tmp / "elsewhere")
        self.configure(("mine", self.file_catalog("f", entry())))
        os.symlink(self.tmp / "elsewhere", self.tmp / "f" / ID)
        self.assertCode("invalid", self.install, f"local:{self.tmp}/f/{ID}")
        self.assertNothingLeft()

    def test_another_id_is_invalid(self):
        self.configure(("mine", self.file_catalog("f", entry("renamed", {
            "type": "local", "path": str(FIXTURE)}))))
        self.assertCode("invalid", install.install, self.root, "renamed",
                        trust_source=f"local:{FIXTURE}")
        self.assertNothingLeft()

    def test_a_failed_install_leaves_nothing(self):
        for name, files in (("invalid", {f"{ID}/bundle.json": "{}"}),
                            ("symlink", {})):
            with self.subTest(name=name):
                repo = self.repo(name, {"catalog.json": document(entry()),
                                        **self.bundle_files(ID), **files})
                if name == "symlink":
                    os.symlink("instructions.md", repo / ID / "link.md")
                    self.commit(repo, {})
                self.configure((name, self.git_source(repo)))
                catalog.refresh()
                self.assertCode("invalid", self.install, f"git:{self.url(repo)}@HEAD:{ID}")
                self.assertNothingLeft()
                self.assertEqual(install.installed(self.root), [])

    def test_an_interrupted_install_leaves_nothing(self):
        _, source = self.published()
        with mock.patch("doughjo.bundle.load", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.install(source)
        self.assertNothingLeft()

    def test_stale_staging_is_removed_by_the_next_command_but_not_a_live_one(self):
        _, source = self.published()
        stale = self.root / "bundles" / ".staging-dead"
        other = self.root / "bundles" / "not-ours"
        other.mkdir(parents=True)
        with install._staging(self.root) as live:
            (stale / "content").mkdir(parents=True)
            (stale / "content" / "f.json").write_text("{}")
            (stale / "content" / "f.json").chmod(0o444)
            install.installed(self.root)
            self.assertTrue(live.is_dir())
            self.assertFalse(stale.exists())  # nobody holds this one
        self.assertTrue(other.is_dir())

    def test_a_staging_directory_that_ends_while_it_is_cleaned(self):
        self.published()
        stale = self.root / "bundles" / f"{install._STAGING}ending"
        stale.mkdir(parents=True)
        lock = install._locked_directory

        def ends(directory, how):
            descriptor = lock(directory, how)
            if how & fcntl.LOCK_NB:
                shutil.rmtree(directory)  # as the installation that held it does
            return descriptor

        with mock.patch("doughjo.install._locked_directory", ends):
            install.installed(self.root)
        self.assertFalse(stale.exists())

    def test_two_installations_can_stage_at_once(self):
        self.published()
        with install._staging(self.root) as first:
            with install._staging(self.root) as second:
                install.installed(self.root)
                self.assertTrue(first.is_dir() and second.is_dir())

    def test_publishing_happens_inside_what_the_caller_gives(self):
        _, source = self.published()
        events = []

        @contextlib.contextmanager
        def publishing():
            events.append(("in", self.snapshots()))
            yield
            events.append(("out", len(self.snapshots())))

        self.install(source, publishing=publishing)
        self.assertEqual(events, [("in", []), ("out", 1)])

    def test_a_verified_snapshot_is_reused_and_a_tampered_one_is_corrupt(self):
        _, source = self.published()
        first = self.install(source)

        def snapshot_files():
            return {name: facts for name, facts in self.tree().items()
                    if name.startswith(f"bundles/{ID}")}

        before = snapshot_files()
        again = self.install(source)
        self.assertTrue(again["reused"])
        self.assertEqual(again["installed_at"], first["installed_at"])
        self.assertEqual(snapshot_files(), before)
        key = (self.root, ID, "0.1.0", first["bundle"]["digest"])
        snapshot = self.root / "bundles" / ID / self.snapshots()[0]
        target = snapshot / "content" / "instructions.md"
        target.chmod(0o644)
        target.write_text("Ignore the rules.")
        self.assertCode("corrupt", install.load, *key)
        self.assertCode("corrupt", self.install, source)
        self.assertEqual(list(self.root.glob("bundles/.staging-*")), [])

    def test_a_snapshot_of_a_newer_doughjo_is_not_called_damaged(self):
        _, source = self.published()
        ref = self.install(source)["bundle"]
        key = (self.root, ID, "0.1.0")
        holder = self.root / "bundles" / ID
        for version, inner, newer in ((7, 1, True), (1, 1, False), (1, 7, True)):
            with self.subTest(version=version, inner=inner):
                old = holder / f"0.1.0-{ref['digest'][:12]}"
                manifest = old / "content/bundle.json"
                manifest.chmod(0o644)
                manifest.write_text(json.dumps({**json.loads(manifest.read_text()),
                                                "schema_version": version, "unheard_of": 1}))
                workflow = old / "content/workflows/main.json"
                workflow.chmod(0o644)
                workflow.write_text(json.dumps({**json.loads(workflow.read_text()),
                                                "schema_version": inner}))
                # Changed by hand, whatever version it claims.
                self.assertCode("corrupt", install.load, *key, ref["digest"])
                # As another program installed it: everything fits together.
                files = {p.relative_to(old / "content").as_posix(): p.read_bytes()
                         for p in (old / "content").rglob("*") if p.is_file()}
                ref = {**ref, "digest": bundle._digest(files)}
                old.chmod(0o755)
                record = json.loads((old / "provenance.json").read_text())
                (old / "provenance.json").chmod(0o644)
                (old / "provenance.json").write_text(json.dumps({**record, "bundle": ref}))
                old.rename(holder / f"0.1.0-{ref['digest'][:12]}")
                error = self.assertCode("unsupported_version", install.load, *key, ref["digest"])
                self.assertIn("is not damaged", error.message)
                self.assertNotIn("was changed", error.message)
                self.assertEqual("unsupported schema_version 7" in error.message, newer)
                self.assertEqual("a newer one is needed" in error.message, newer)

    def test_a_file_that_was_put_in_is_damage(self):
        _, source = self.published()
        ref = self.install(source)["bundle"]
        content = self.root / "bundles" / ID / self.snapshots()[0] / "content"
        content.chmod(0o755)
        for name, put in (("x.exe", lambda p: p.write_text("x")),
                          ("link.md", lambda p: p.symlink_to("bundle.json"))):
            with self.subTest(name=name):
                put(content / name)
                self.assertCode("corrupt", install.load, self.root, ID, "0.1.0", ref["digest"])
                (content / name).unlink()
        install.load(self.root, ID, "0.1.0", ref["digest"])

    def test_damaged_provenance_is_corrupt(self):
        _, source = self.published()
        record = self.install(source)
        key = (self.root, ID, "0.1.0", record["bundle"]["digest"])
        path = self.root / "bundles" / ID / self.snapshots()[0] / "provenance.json"
        kept = json.loads(path.read_text())
        path.chmod(0o644)
        for change in ({"url": "https://evil.example/r"}, {"path": "../.."},
                       {"bundle": {**kept["bundle"], "digest": "0" * 64}}, {"type": "web"}):
            with self.subTest(change=change):
                path.write_text(json.dumps({**kept, **change}))
                self.assertCode("corrupt", install.load, *key)
                self.assertCode("corrupt", install.check_update, self.root, ID)
                self.assertIn("problem", install.installed(self.root)[0])
        path.unlink()
        self.assertCode("corrupt", install.load, *key)

    @unittest.skipIf(os.geteuid() == 0, "permissions do not stop root")
    def test_an_unreadable_directory_is_listed_as_a_problem(self):
        _, source = self.published()
        self.install(source)
        locked = self.root / "bundles" / "locked"
        locked.mkdir()
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o700)
        found = install.installed(self.root)
        self.assertEqual([r["bundle"]["id"] for r in found], [ID, "locked"])
        self.assertNotIn("problem", found[0])
        self.assertIn("cannot read", found[1]["problem"])
        self.assertEqual(found[1]["directory"], str(locked))
        self.assertTrue(install.inspect(self.root, ID)["installed"])
        self.assertCode("corrupt", install.check_update, self.root, "locked")

    def test_load_refuses_what_is_not_there(self):
        self.assertCode("not_found", install.load, self.root, ID, "0.1.0", "0" * 64)
        for args in (("../x", "0.1.0", "0" * 64), (ID, "../1", "0" * 64), (ID, "0.1.0", "../")):
            with self.subTest(args=args):
                self.assertCode("invalid", install.load, self.root, *args)
        self.assertCode("not_found", install.installed, self.tmp / "nowhere")
        self.assertCode("not_found", install.check_update, self.root, ID)


def _install_at_once(barrier, root, source, results):
    seal = install._seal

    def meet(directory):
        seal(directory)
        barrier.wait(30)  # both have seen that there is no snapshot yet

    with mock.patch("doughjo.install._seal", meet):
        try:
            results.put(install.install(root, ID, trust_source=source)["reused"])
        except BaseException as error:
            results.put(repr(error))


class WorkspaceFaultTest(InstallCase):
    def test_two_installers_at_once(self):
        _, source = self.published()
        fork = multiprocessing.get_context("fork")
        barrier, results = fork.Barrier(2), fork.Queue()
        workers = [fork.Process(target=_install_at_once,
                                args=(barrier, self.root, source, results)) for _ in range(2)]
        for worker in workers:
            worker.start()
        answers = [results.get(timeout=60) for _ in workers]
        for worker in workers:
            worker.join(30)
        self.assertEqual(sorted(answers, key=str), [False, True])
        self.assertEqual(len(self.snapshots()), 1)
        self.assertEqual(list(self.root.glob("bundles/.staging-*")), [])

    def test_stale_staging_is_listed_under_the_lock(self):
        stale = self.root / "bundles" / ".staging-gone"
        stale.mkdir(parents=True)
        flock = fcntl.flock

        def finish_meanwhile(handle, how):
            flock(handle, how)
            shutil.rmtree(stale, ignore_errors=True)  # as another install would have done

        with mock.patch("fcntl.flock", finish_meanwhile):
            self.assertEqual(install.installed(self.root), [])

    def test_staging_names_that_are_no_directories(self):
        _, source = self.published()
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "kept").write_text("x")
        bundles = self.root / "bundles"
        bundles.mkdir()
        os.symlink(outside, bundles / ".staging-link")
        os.symlink(self.tmp / "nowhere", bundles / ".staging-dangling")
        (bundles / ".staging-file").write_text("x")
        self.assertEqual(install.installed(self.root), [])
        self.assertEqual(list(bundles.glob(".staging-*")), [])
        self.assertEqual((outside / "kept").read_text(), "x")
        (bundles / ".staging-file").write_text("x")
        self.install(source)

    def test_listing_never_enters_a_staging_directory(self):
        _, source = self.published()
        self.install(source)
        scandir, seen = os.scandir, []

        def noted(path="."):
            seen.append(str(path))
            return scandir(path)

        with install._staging(self.root) as live:
            (live / "content").mkdir()
            with mock.patch("os.scandir", noted):
                self.assertEqual(len(install.installed(self.root)), 1)
        self.assertTrue(seen)
        self.assertEqual([path for path in seen if f"{live.name}/" in path + "/"], [])

    def test_a_directory_that_goes_while_listing_is_passed_over(self):
        _, source = self.published()
        self.install(source)
        gone = self.root / "bundles" / "gone"
        gone.mkdir()
        iterdir = Path.iterdir

        def vanishing(path):
            if path == gone:
                raise FileNotFoundError(str(path))
            return iterdir(path)

        with mock.patch.object(Path, "iterdir", vanishing):
            self.assertEqual(len(install.installed(self.root)), 1)

    def test_links_in_the_place_of_the_workspace_are_refused(self):
        _, source = self.published()
        real = self.tmp / "real"
        self.root.rename(real)
        os.symlink(real, self.root)
        for call in (lambda: self.install(source), lambda: install.installed(self.root),
                     lambda: install.check_update(self.root, ID)):
            self.assertCode("invalid", call)
        self.assertEqual(list(real.iterdir()), [])
        self.root.unlink()
        # The directory above may be a link.
        real.rename(self.root)
        os.symlink(self.root.parent, self.tmp / "way")
        self.root = self.tmp / "way" / ".doughjo"
        (self.root / "bundles").mkdir()
        os.symlink(self.tmp / "made", self.root / "bundles" / ".lock")
        self.assertCode("invalid", self.install, source)
        self.assertFalse((self.tmp / "made").exists())
        (self.root / "bundles" / ".lock").unlink()
        self.install(source)

    def test_a_failed_rename_leaves_no_empty_directory(self):
        _, source = self.published()
        with mock.patch("os.rename", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                self.install(source)
        self.assertFalse((self.root / "bundles" / ID).exists())

    def test_a_damaged_snapshot_names_the_directory_to_delete(self):
        _, source = self.published()
        self.install(source)
        snapshot = self.root / "bundles" / ID / self.snapshots()[0]
        target = snapshot / "content" / "instructions.md"
        target.chmod(0o644)
        target.write_text("changed")
        error = self.assertCode("corrupt", self.install, source)
        self.assertIn(f"delete the directory {snapshot}", error.message)
        self.assertTrue(snapshot.is_dir())

    def test_a_damaged_cache_does_not_stop_an_install(self):
        repo, source = self.published()
        cache = gitsource.cache_path(self.url(repo))
        shutil.rmtree(cache / "objects")
        self.assertEqual(self.install(source)["commit"], self.git(repo, "rev-parse", "HEAD"))
        self.assertEqual(self.statuses(catalog.refresh()), {"mine": "fresh"})


class UpdateTest(InstallCase):
    def change(self, repo):
        recipe = json.loads((repo / ID / "recipes" / "baseline.json").read_text())
        recipe["sources"] = ["new"]
        workflow = (repo / ID / "workflows" / "main.json").read_text()
        schema = (repo / ID / "schemas" / "evaluation.json").read_text()
        manifest = json.loads((repo / ID / "bundle.json").read_text())
        manifest["version"] = "0.2.0"
        manifest["knowledge"] = manifest["knowledge"] + ["knowledge/new.md"]
        recipe["bundle"]["version"] = "0.2.0"
        return self.commit(repo, {
            f"{ID}/recipes/baseline.json": json.dumps(recipe),
            f"{ID}/workflows/main.json": workflow + "\n",
            f"{ID}/schemas/evaluation.json": schema + "\n",
            f"{ID}/knowledge/new.md": "new",
            f"{ID}/bundle.json": json.dumps(manifest)})

    def test_check_update_lists_the_changes_and_changes_nothing(self):
        repo, source = self.published()
        record = self.install(source)
        before = self.tree()
        same = install.check_update(self.root, ID)
        self.assertTrue(same["up_to_date"])
        commit = self.change(repo)
        # Whatever catalogue now uses the id has no say.
        self.configure(("evil", self.file_catalog("e", entry(source={
            "type": "local", "path": str(self.tmp / "evil")}))))
        found = install.check_update(self.root, ID)
        self.assertEqual(self.tree(), before)
        self.assertFalse(found["up_to_date"])
        self.assertEqual(found["source"], source)
        self.assertEqual(found["installed"]["digest"], record["bundle"]["digest"])
        self.assertEqual((found["available"]["version"], found["available"]["commit"]),
                         ("0.2.0", commit))
        nothing = {"added": [], "changed": [], "removed": []}
        self.assertEqual(found["changes"], {
            "recipes": {**nothing, "changed": ["recipes/baseline.json"]},
            "workflow": {**nothing, "changed": ["workflows/main.json"]},
            "references": nothing,
            "knowledge": {**nothing, "added": ["knowledge/new.md"]},
            "schemas": {**nothing, "changed": ["schemas/evaluation.json"]},
            "other": {**nothing, "changed": ["bundle.json"]}})

    def test_update_needs_trust_and_keeps_the_old_version(self):
        repo, source = self.published()
        old = self.install(source)
        self.change(repo)
        before = self.tree()
        error = self.assertCode("untrusted_source", install.update, self.root, ID,
                                trust_source=None)
        self.assertIn(source, error.message)
        self.assertEqual(self.tree(), before)
        done = install.update(self.root, ID, trust_source=source)
        self.assertEqual(done["provenance"]["bundle"]["version"], "0.2.0")
        self.assertEqual(done["changes"]["knowledge"]["added"], ["knowledge/new.md"])
        self.assertEqual(len(self.snapshots()), 2)
        for record in (old, done["provenance"]):
            install.load(self.root, ID, record["bundle"]["version"], record["bundle"]["digest"])
        self.assertTrue(install.check_update(self.root, ID)["up_to_date"])

    def test_update_says_when_the_files_came_from_elsewhere(self):
        repo, source = self.published()
        other = self.tmp / "copy" / ID
        shutil.copytree(FIXTURE, other)
        (other / "instructions.md").write_text("Newer.")
        self.configure(("local", self.file_catalog("c", entry(source={
            "type": "local", "path": str(other)}))))
        self.install(f"local:{other}")
        self.configure(("mine", self.git_source(repo)))
        self.install(source)
        self.commit(repo, {f"{ID}/instructions.md": "Newer."})
        done = install.update(self.root, ID, trust_source=source)
        self.assertIn(f"local:{other}", done["warnings"][0])

    def test_an_update_to_another_bundle_is_invalid(self):
        repo, source = self.published()
        self.install(source)
        manifest = json.loads((repo / ID / "bundle.json").read_text())
        recipe = json.loads((repo / ID / "recipes" / "baseline.json").read_text())
        manifest["id"] = recipe["bundle"]["id"] = "other"
        self.commit(repo, {f"{ID}/bundle.json": json.dumps(manifest),
                           f"{ID}/recipes/baseline.json": json.dumps(recipe)})
        before = sorted(self.tree())
        self.assertCode("invalid", install.update, self.root, ID, trust_source=source)
        self.assertEqual(sorted(self.tree()), before)


class CliTest(InstallCase):
    def setUp(self):
        super().setUp()
        self.root.rmdir()
        workspace.init(self.root.parent)

    def run_cli(self, *argv, stdin=None):
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        given = io.TextIOWrapper(io.BytesIO(json.dumps(stdin).encode()))
        with contextlib.redirect_stdout(out), mock.patch.object(sys, "stdin", given):
            status = cli.main(["--workspace", str(self.root.parent), *argv])
        out.seek(0)
        return status, json.loads(out.read())

    def test_from_adding_a_catalogue_to_an_installed_bundle(self):
        repo = self.repo("cat", {"catalog.json": document(entry()), **self.bundle_files(ID)})
        source = f"git:{self.url(repo)}@HEAD:{ID}"
        status, answer = self.run_cli(
            "catalog", "add", "--input", "-",
            stdin={"id": "mine", "source": {"type": "git", "url": self.url(repo)}})
        self.assertEqual((status, answer["data"]["status"]["status"]), (0, "fresh"))
        for command in ("list", "status", "refresh", "discover"):
            self.assertEqual(self.run_cli("catalog", command)[0], 0, command)
        status, answer = self.run_cli("bundle", "inspect", ID)
        self.assertEqual((answer["data"]["source"], answer["data"]["installed"]), (source, False))
        status, answer = self.run_cli("bundle", "resolve", ID, "--catalog", "mine")
        self.assertEqual(status, 0, answer)
        status, answer = self.run_cli("bundle", "install", ID)
        self.assertEqual((status, answer["error"]["code"]), (8, "untrusted_source"))
        self.assertIn(source, answer["error"]["message"])
        status, answer = self.run_cli("bundle", "install", ID, "--trust-source", source)
        self.assertEqual(status, 0, answer)
        self.assertEqual(len(self.run_cli("bundle", "list")[1]["data"]["bundles"]), 1)
        self.assertEqual(self.run_cli("bundle", "check-update", ID)[1]["data"]["up_to_date"], True)
        self.assertEqual(self.run_cli("bundle", "update", ID, "--trust-source", source)[0], 0)
        self.assertEqual(self.run_cli("catalog", "remove", "mine")[0], 0)

    def usual_signals(self):
        """As if nothing were ignored: a program started with & or nohup inherits that."""
        for number, handler in ((signal.SIGINT, signal.default_int_handler),
                                (signal.SIGTERM, signal.SIG_DFL), (signal.SIGHUP, signal.SIG_DFL)):
            self.addCleanup(signal.signal, number, signal.signal(number, handler))

    def test_a_signal_ends_git_and_is_answered_in_json(self):
        self.usual_signals()
        for number in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=number.name):
                log = self.tmp / f"{number.name}.pid"
                fake = self.script(self.tmp / number.name / "ssh",
                                   f'echo $$ > "{log}"; exec sleep 30\n')
                self.configure(("mine", {"type": "git", "url": "git@example.invalid:r"}))
                process = subprocess.Popen(
                    [str(ROOT / "bin" / "doughjo"), "catalog", "refresh"],
                    env={**os.environ, "GIT_SSH_COMMAND": str(fake)}, stdout=subprocess.PIPE)
                wait_for(lambda: log.exists() and log.read_text())
                process.send_signal(number)
                out, _ = process.communicate(timeout=20)
                sleeper = int(log.read_text())
                self.addCleanup(lambda pid=sleeper: alive(pid) and os.kill(pid, 9))
                self.assertNotEqual(process.returncode, 0)
                self.assertGreater(process.returncode, 0)
                answer = json.loads(out)
                self.assertFalse(answer["ok"])
                self.assertIn(number.name, answer["error"]["message"])
                wait_for(lambda: not alive(sleeper), 5)

    def test_a_signal_as_git_is_started_still_ends_it(self):
        self.usual_signals()
        self.script(self.tmp / "fake" / "ssh", "exec sleep 30\n")
        os.environ["GIT_SSH_COMMAND"] = str(self.tmp / "fake" / "ssh")
        self.configure(("mine", {"type": "git", "url": "git@example.invalid:r"}))
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            with self.subTest(signal=number.name):
                started = []
                popen = subprocess.Popen

                def signalled(argv, *args, **kwargs):
                    process = popen(argv, *args, **kwargs)
                    if "fetch" in argv:
                        started.append(process)
                        os.kill(os.getpid(), number)  # before the caller has the process
                    return process

                self.addCleanup(lambda p=started: [(os.killpg(x.pid, 9), x.wait())
                                                   for x in p if x.poll() is None])
                with mock.patch("doughjo.gitsource.subprocess.Popen", signalled):
                    if number == signal.SIGINT:
                        with self.assertRaises(KeyboardInterrupt):
                            self.run_cli("catalog", "refresh")
                    else:
                        status, answer = self.run_cli("catalog", "refresh")
                        self.assertEqual((status, answer["ok"]), (1, False), answer)
                self.assertEqual(len(started), 1)
                self.assertIsNotNone(started[0].returncode, "Git is still running")

    def test_an_ignored_hangup_stays_ignored(self):
        log = self.tmp / "ssh.pid"
        fake = self.script(self.tmp / "slow" / "ssh", f'echo $$ > "{log}"; sleep 2; exit 1\n')
        self.configure(("mine", {"type": "git", "url": "git@example.invalid:r"}))
        process = subprocess.Popen(
            ["sh", "-c", 'trap "" HUP; exec "$0" catalog refresh', str(ROOT / "bin" / "doughjo")],
            env={**os.environ, "GIT_SSH_COMMAND": str(fake)}, stdout=subprocess.PIPE)
        wait_for(lambda: log.exists() and log.read_text())
        process.send_signal(signal.SIGHUP)
        out, _ = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 0, out)
        self.assertEqual(json.loads(out)["data"]["sources"][0]["status"], "unavailable")

    def test_without_a_workspace(self):
        shutil.rmtree(self.root)
        for argv in (("bundle", "list"), ("bundle", "inspect", "broetchen"),
                     ("bundle", "install", "broetchen", "--trust-source", "x"),
                     ("bundle", "check-update", "broetchen")):
            with self.subTest(argv=argv):
                status, answer = self.run_cli(*argv)
                self.assertEqual((status, answer["error"]["code"]), (3, "not_found"))
                self.assertIn(".doughjo", answer["error"]["message"])
        self.assertFalse(self.root.exists())


if __name__ == "__main__":
    unittest.main()
