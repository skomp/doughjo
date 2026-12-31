import os
import tempfile
import unittest
from pathlib import Path

from doughjo import errors, paths


class CheckIdTest(unittest.TestCase):
    def test_accepts(self):
        for value in ("a", "0", "boil-and-bake", "a" * 64):
            self.assertEqual(paths.check_id(value, "recipe id"), value)

    def test_refuses(self):
        for value in ("", "-a", "A", "a_b", "a/b", "..", "a\n", "ä", "a" * 65, 1, None):
            with self.subTest(value=value):
                with self.assertRaises(errors.DoughjoError) as caught:
                    paths.check_id(value, "recipe id")
                self.assertEqual(caught.exception.code, "invalid")
                self.assertIn("recipe id", caught.exception.message)


class ContainedTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "root"
        self.outside = Path(temp.name) / "outside"
        (self.root / "real").mkdir(parents=True)
        self.outside.mkdir()

    def assertRefused(self, relative):
        with self.assertRaises(errors.DoughjoError) as caught:
            paths.contained(self.root, relative)
        self.assertEqual(caught.exception.code, "invalid")

    def test_returns_the_path_below_root(self):
        self.assertEqual(paths.contained(self.root, "real/a.json"), self.root / "real" / "a.json")
        self.assertEqual(paths.contained(str(self.root), "new/b"), self.root / "new" / "b")

    def test_refuses_escapes(self):
        for relative in ("/etc/passwd", "..", "../a", "real/../../a", "real/..", "a\\b",
                         "", ".", "a\0b", None):
            with self.subTest(relative=relative):
                self.assertRefused(relative)

    def test_refuses_symlink_components(self):
        os.symlink(self.outside, self.root / "out")
        os.symlink(self.root / "real", self.root / "inside")
        os.symlink("nowhere", self.root / "real" / "dangling")
        for relative in ("out", "out/a", "inside/a", "real/dangling", "real/dangling/a"):
            with self.subTest(relative=relative):
                self.assertRefused(relative)


if __name__ == "__main__":
    unittest.main()
