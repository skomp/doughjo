import contextlib
import io
import json
import os
import shutil
import stat
import sys
import unittest
from pathlib import Path
from unittest import mock

from doughjo import catalog, cli, install
from tests import ROOT
from tests.unit.test_catalog import CatalogCase, document, entry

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
            self.assertTrue(stale.is_dir())  # somebody is installing: touch nothing
        install.installed(self.root)
        self.assertFalse(stale.exists())
        self.assertTrue(other.is_dir())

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

    def test_load_refuses_what_is_not_there(self):
        self.assertCode("not_found", install.load, self.root, ID, "0.1.0", "0" * 64)
        for args in (("../x", "0.1.0", "0" * 64), (ID, "../1", "0" * 64), (ID, "0.1.0", "../")):
            with self.subTest(args=args):
                self.assertCode("invalid", install.load, self.root, *args)
        self.assertCode("not_found", install.installed, self.tmp / "nowhere")
        self.assertCode("not_found", install.check_update, self.root, ID)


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

    def test_without_a_workspace(self):
        self.root.rmdir()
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
