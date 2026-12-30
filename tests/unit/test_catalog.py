import json
import os
import re
import shutil
import time
import unittest
from pathlib import Path
from unittest import mock

from doughjo import catalog
from tests import ROOT
from tests.unit.test_gitsource import GitCase

BUILTIN_SOURCE = "git:https://github.com/skomp/doughjo-bundles.git@main:broetchen"


def entry(bundle_id="boil-and-bake", source=None, **changes):
    return {"id": bundle_id, "title": {"en": "Boil and bake"}, "version": "0.1.0",
            "source": source or {"type": "relative", "path": bundle_id}, **changes}


def document(*entries):
    return json.dumps({"catalog_version": 1, "bundles": list(entries)})


class CatalogCase(GitCase):
    def config_path(self):
        return Path(os.environ["XDG_CONFIG_HOME"]) / "doughjo" / "catalogs.json"

    def configure(self, *catalogs):
        self.config_path().parent.mkdir(parents=True, exist_ok=True)
        self.config_path().write_text(json.dumps(
            {"catalogs_version": 1, "catalogs": [
                {"id": ident, "source": source} for ident, source in catalogs]}))

    def file_catalog(self, name, *entries):
        path = self.tmp / name / "catalog.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(document(*entries))
        return {"type": "file", "path": str(path)}

    def git_source(self, repo, **changes):
        return {"type": "git", "url": self.url(repo), "ref": "HEAD", "path": "catalog.json",
                **changes}

    def statuses(self, result):
        return {source["id"]: source["status"] for source in result["sources"]}


class DiscoveryTest(CatalogCase):
    def test_without_configuration_there_is_the_builtin_catalogue_and_no_fetch(self):
        with mock.patch("doughjo.gitsource.fetch") as fetch:
            found = catalog.discover()
        fetch.assert_not_called()
        self.assertEqual([(b["id"], b["catalog"], b["source"]) for b in found["bundles"]],
                         [("broetchen", "builtin", BUILTIN_SOURCE)])
        self.assertEqual(self.statuses(found), {"builtin": "fresh"})
        self.assertEqual(found["sources"][0]["warnings"], [])
        self.assertFalse(self.config_path().exists())

    def test_discovery_reads_the_catalogue_only(self):
        missing = f"file://{self.tmp}/repos/not-there"
        repo = self.repo("cat", {"sub/catalog.json": document(
            entry("far", {"type": "git", "url": missing, "ref": "v1",
                          "path": "nested/dir/bundle"}),
            entry("near", {"type": "relative", "path": "near"}))})
        self.configure(("mine", self.git_source(repo, path="sub/catalog.json")))
        found = catalog.discover()
        self.assertEqual([b["source"] for b in found["bundles"]],
                         [f"git:{missing}@v1:nested/dir/bundle",
                          f"git:{self.url(repo)}@HEAD:sub/near"])
        self.assertEqual(self.statuses(found), {"mine": "fresh"})
        self.assertEqual(found["sources"][0]["commit"], self.git(repo, "rev-parse", "HEAD"))
        self.assertNotIn("location", found["bundles"][0])

    def test_sources_of_a_file_catalogue(self):
        source = self.file_catalog(
            "local", entry("a"), entry("b", {"type": "local", "path": str(self.tmp / "b")}))
        self.configure(("files", source))
        self.assertEqual([b["source"] for b in catalog.discover()["bundles"]],
                         [f"local:{self.tmp}/local/a", f"local:{self.tmp}/b"])

    def test_one_id_twice_is_a_conflict(self):
        self.configure(("one", self.file_catalog("one", entry(), entry("other"))),
                       ("two", self.file_catalog("two", entry())))
        bundles = catalog.discover()["bundles"]
        self.assertEqual([(b["catalog"], b["id"], b["conflict"]) for b in bundles],
                         [("one", "boil-and-bake", True), ("one", "other", False),
                          ("two", "boil-and-bake", True)])
        error = self.assertCode("conflict", catalog.find, "boil-and-bake")
        self.assertEqual([item["catalog"] for item in error.details], ["one", "two"])
        self.assertEqual(catalog.find("boil-and-bake", "two")["source"],
                         f"local:{self.tmp}/two/boil-and-bake")
        self.assertCode("not_found", catalog.find, "boil-and-bake", "three")
        self.assertCode("not_found", catalog.find, "nothing")

    def test_a_failing_source_leaves_the_others_and_serves_what_it_had(self):
        repo = self.repo("cat", {"catalog.json": document(entry("kept"))})
        self.configure(("gone", self.git_source(repo)),
                       ("never", self.git_source(self.tmp / "repos" / "never")),
                       ("files", self.file_catalog("f", entry("here"))))
        first = catalog.discover()
        self.assertEqual(self.statuses(first),
                         {"gone": "fresh", "never": "unavailable", "files": "fresh"})
        shutil.rmtree(repo)
        later = catalog.discover()
        self.assertEqual(self.statuses(later),
                         {"gone": "stale", "never": "unavailable", "files": "fresh"})
        self.assertEqual([b["id"] for b in later["bundles"]], ["kept", "here"])
        self.assertEqual([b["status"] for b in later["bundles"]], ["stale", "fresh"])
        stale = later["sources"][0]
        self.assertEqual(stale["fetched_at"], first["sources"][0]["fetched_at"])
        self.assertEqual(stale["failure"]["kind"], "unavailable")
        with mock.patch("doughjo.gitsource.fetch") as fetch:
            offline = catalog.discover(offline=True)
            status = catalog.status()
        fetch.assert_not_called()
        self.assertEqual([b["id"] for b in offline["bundles"]], ["kept", "here"])
        self.assertEqual(offline["sources"], status["sources"])

    def test_invalid_content_is_not_replaced_by_the_cache(self):
        repo = self.repo("cat", {"catalog.json": document(entry())})
        self.configure(("mine", self.git_source(repo)))
        catalog.discover()
        for body in ("{", json.dumps({"catalog_version": 2, "bundles": []}), "[]",
                     json.dumps({"catalog_version": 1}), " " * (1024 * 1024 + 1)):
            with self.subTest(body=body[:40]):
                self.commit(repo, {"catalog.json": body})
                found = catalog.discover()
                self.assertEqual(self.statuses(found), {"mine": "invalid"})
                self.assertEqual(found["bundles"], [])

    def test_a_faulty_entry_is_skipped_with_a_warning(self):
        relative = {"type": "relative", "path": "x"}
        faulty = [
            entry("local", {"type": "local", "path": "/etc"}),
            entry("climbs", {"type": "relative", "path": "../x"}),
            entry("rooted", {"type": "relative", "path": "/x"}),
            entry("http", {"type": "git", "url": "http://example.org/r", "path": "x"}),
            entry("option", {"type": "git", "url": "https://example.org/r", "ref": "-x"}),
            entry("kind", {"type": "archive", "url": "https://example.org/r"}),
            entry("extra", {**relative, "hook": "x"}),
            entry("quoted", {"type": "relative", "path": "$(id)"}),
            entry("Bad Id", relative), entry("no-title", relative, title="x"),
            entry("version", relative, version="1"), {"id": "bare"}, 7,
        ]
        repo = self.repo("cat", {"catalog.json": document(*faulty, entry("good", colour="red"))})
        self.configure(("mine", self.git_source(repo)))
        found = catalog.discover()
        self.assertEqual([b["id"] for b in found["bundles"]], ["good"])
        warnings = found["sources"][0]["warnings"]
        self.assertEqual(len(warnings), len(faulty) + 1, warnings)

    def test_a_hostile_catalogue_cannot_break_the_others_or_flood_the_answer(self):
        deep = "[" * 900 + "]" * 900
        nested = ('{"catalog_version": 1, "bundles": [], "junk": [' + ",".join([deep] * 500)
                  + "]}")
        many = json.dumps({"catalog_version": 1, "bundles": [7] * 40_000 + [
            entry("u" + "x" * 200_000),
            entry("url", {"type": "git", "url": "a" * 500_000, "path": "x"})]})
        nested_repo = self.repo("nested", {"catalog.json": nested})
        many_repo = self.repo("many", {"catalog.json": many})
        self.configure(("nested", self.git_source(nested_repo)),
                       ("many", self.git_source(many_repo)),
                       ("files", self.file_catalog("f", entry("here"))))
        started = time.monotonic()
        found = catalog.discover()
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual([b["id"] for b in found["bundles"]], ["here"])
        self.assertEqual(self.statuses(found),
                         {"nested": "fresh", "many": "fresh", "files": "fresh"})
        self.assertLess(len(json.dumps(found)), 100_000)
        self.assertIn("more", found["sources"][1]["warnings"][-1])
        self.assertEqual(self.statuses(catalog.status()), self.statuses(found))

    def test_one_id_twice_in_one_catalogue_makes_it_invalid(self):
        self.configure(("one", self.file_catalog("one", entry(), entry())))
        self.assertEqual(self.statuses(catalog.discover()), {"one": "invalid"})


class GuideTest(CatalogCase):
    def test_the_worked_catalogue_in_the_guide_lists_without_a_warning(self):
        guide = (ROOT / "docs" / "catalog-format.md").read_text(encoding="utf-8")
        body = re.search(r"<!-- file: catalog.json -->\n```json\n(.*?)\n```", guide, re.S)[1]
        path = self.tmp / "catalog.json"
        path.write_text(body)
        self.configure(("guide", {"type": "file", "path": str(path)}))
        found = catalog.discover()
        self.assertEqual([b["id"] for b in found["bundles"]], ["flatbread", "crispbread"])
        self.assertEqual(found["sources"][0]["warnings"], [])


class ConfigurationTest(CatalogCase):
    def test_add_keeps_builtin_after_the_users_entries(self):
        repo = self.repo("cat", {"catalog.json": document(entry())})
        added = catalog.add("first", {"type": "git", "url": self.url(repo)})
        self.assertEqual(added["catalog"]["source"], self.git_source(repo))
        self.assertEqual(added["status"]["status"], "fresh")
        os.chdir(self.tmp)
        self.file_catalog("rel", entry("x"))
        catalog.add("second", {"type": "file", "path": "rel/catalog.json"})
        listed = catalog.list()["catalogs"]
        self.assertEqual([item["id"] for item in listed], ["first", "second", "builtin"])
        self.assertEqual(listed[1]["source"]["path"], f"{self.tmp}/rel/catalog.json")

    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())

    def test_a_failed_refresh_keeps_the_entry(self):
        added = catalog.add("lost", {"type": "git", "url": f"file://{self.tmp}/none"})
        self.assertEqual(added["status"]["status"], "unavailable")
        self.assertEqual([c["id"] for c in catalog.list()["catalogs"]], ["lost", "builtin"])

    def test_what_add_refuses_is_not_stored(self):
        for ident, source in (
                ("builtin", {"type": "bundled"}), ("Bad", {"type": "bundled"}),
                ("x", {"type": "git", "url": "ext::sh"}), ("x", {"type": "git"}),
                ("x", {"type": "git", "url": "https://u:p@example.org/r"}),
                ("x", {"type": "git", "url": "https://example.org/r", "ref": "a..b"}),
                ("x", {"type": "git", "url": "https://example.org/r", "path": "../c"}),
                ("x", {"type": "file"}), ("x", {"type": "web"}), ("x", "file"),
                ("x", {"type": "file", "path": "c", "url": "u"})):
            with self.subTest(ident=ident, source=source):
                with self.assertRaises(Exception) as caught:
                    catalog.add(ident, source)
                self.assertIn(caught.exception.code, ("invalid", "conflict"))
        self.assertFalse(self.config_path().exists())

    def test_remove(self):
        catalog.add("mine", self.file_catalog("f", entry()))
        self.assertCode("not_found", catalog.remove, "other")
        catalog.remove("mine")
        catalog.remove("builtin")
        self.assertEqual(catalog.list()["catalogs"], [])
        self.assertEqual(catalog.discover(), {"bundles": [], "sources": []})

    def test_an_unusable_configuration_does_not_fall_back(self):
        self.config_path().parent.mkdir(parents=True)
        for body, code in (("{", "invalid"), ('{"catalogs_version": 2}', "unsupported_version"),
                           ('{"catalogs_version": 1, "catalogs": [{"id": "x"}]}', "invalid")):
            with self.subTest(body=body):
                self.config_path().write_text(body)
                self.assertCode(code, catalog.discover)
                self.assertCode(code, catalog.add, "y", {"type": "bundled"})
                self.assertEqual(self.config_path().read_text(), body)


if __name__ == "__main__":
    unittest.main()
