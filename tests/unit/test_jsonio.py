import hashlib
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from doughjo import errors, jsonio
from tests import CORE

GERMAN = 'Brötchen "süß"'


class TempDir(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def assertCode(self, code, call, *args, **kwargs):
        with self.assertRaises(errors.DoughjoError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception


class ErrorsTest(unittest.TestCase):
    def test_exit_status_per_code(self):
        self.assertEqual(
            errors.EXIT_STATUS,
            {
                "internal": 1,
                "usage": 2,
                "invalid": 2,
                "not_found": 3,
                "conflict": 4,
                "illegal_transition": 5,
                "not_approved": 5,
                "source_error": 6,
                "corrupt": 7,
                "unsupported_version": 7,
                "untrusted_source": 8,
            },
        )

    def test_unknown_code_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            errors.DoughjoError("oops", "no such code")


class LoadsTest(TempDir):
    def test_parses(self):
        self.assertEqual(jsonio.loads('{"a": [1, 2.5, null]}'), {"a": [1, 2.5, None]})

    def test_refuses_non_finite_numbers(self):
        for text in ("NaN", "Infinity", "-Infinity", '{"a": NaN}', "1e999", "-1e999"):
            with self.subTest(text=text):
                self.assertCode("invalid", jsonio.loads, text)

    def test_refuses_integers_beyond_the_float_range(self):
        huge = "1" + "0" * 400
        for text in (huge, "-" + huge, '{"a": [' + huge + "]}"):
            with self.subTest(text=text[:10]):
                self.assertCode("invalid", jsonio.loads, text)
        self.assertEqual(jsonio.loads("1" + "0" * 300), 10**300)

    def test_refuses_duplicate_keys(self):
        self.assertCode("invalid", jsonio.loads, '{"a": 1, "a": 2}')

    def test_refuses_lone_surrogate(self):
        backslash = chr(92)
        for text in (f'"{backslash}ud800"', f'{{"{backslash}udcff": 1}}'):
            with self.subTest(text=text):
                self.assertCode("invalid", jsonio.loads, text)

    def test_refuses_broken_and_too_deep_text(self):
        for text in ("{", "", "[" * 100000, "1" * 10000):
            with self.subTest(text=text[:10]):
                self.assertCode("invalid", jsonio.loads, text)


class LoadTest(TempDir):
    def test_missing_file(self):
        self.assertCode("not_found", jsonio.load, self.dir / "none.json")

    def test_size_limit(self):
        path = self.dir / "a.json"
        path.write_bytes(b'"12345678"')
        self.assertEqual(jsonio.load(path, max_bytes=10), "12345678")
        self.assertCode("invalid", jsonio.load, path, max_bytes=9)

    def test_refuses_bytes_that_are_not_utf8(self):
        path = self.dir / "a.json"
        path.write_bytes(b'"\xfc"')
        self.assertCode("invalid", jsonio.load, path)

    def test_directory_is_invalid(self):
        self.assertCode("invalid", jsonio.load, self.dir)


class HiddenTest(unittest.TestCase):
    def test_a_long_text_is_looked_through_quickly(self):
        text = ("abc " + chr(0xfc) + chr(0x4e00)) * 1_700_000
        started = time.monotonic()
        self.assertFalse(jsonio.has_hidden(text))
        self.assertEqual(jsonio.visible(text), text)
        self.assertTrue(jsonio.has_hidden(text + chr(0x202e)))
        self.assertLess(time.monotonic() - started, 3)


class DumpsTest(TempDir):
    def test_canonical_form(self):
        self.assertEqual(jsonio.dumps({"b": 1, "a": "ü"}), '{"a":"ü","b":1}')

    def test_refuses_nan_and_unserialisable(self):
        for value in (float("nan"), float("inf"), {"a": float("-inf")}, object()):
            with self.subTest(value=value):
                self.assertCode("invalid", jsonio.dumps, value)

    def test_digest_is_sha256_of_canonical_utf8(self):
        expected = hashlib.sha256('{"a":"ü","b":1}'.encode("utf-8")).hexdigest()
        self.assertEqual(jsonio.digest({"b": 1, "a": "ü"}), expected)


class WriteTest(TempDir):
    def test_write_atomic_round_trip_and_replace(self):
        path = self.dir / "deep" / "er" / "a.json"
        jsonio.write_atomic(path, {"name": GERMAN})
        jsonio.write_atomic(path, {"name": GERMAN, "n": 2})
        self.assertEqual(jsonio.load(path), {"name": GERMAN, "n": 2})
        self.assertIn("süß".encode("utf-8"), path.read_bytes())
        self.assertTrue(path.read_bytes().endswith(b"\n"))
        self.assertEqual(os.listdir(path.parent), ["a.json"])

    def test_write_atomic_syncs_file_then_replaces_then_syncs_directory(self):
        calls = []
        real_fsync, real_replace = os.fsync, os.replace

        def fsync(fd):
            calls.append("fsync-dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "fsync-file")
            real_fsync(fd)

        def replace(source, target):
            calls.append("replace")
            self.assertEqual(Path(source).parent, Path(target).parent)
            real_replace(source, target)

        with mock.patch("os.fsync", fsync), mock.patch("os.replace", replace):
            jsonio.write_atomic(self.dir / "a.json", 1)
        self.assertEqual(calls, ["fsync-file", "replace", "fsync-dir"])

    def test_each_new_directory_is_synced_into_its_parent(self):
        synced = []
        real_fsync = os.fsync

        def fsync(fd):
            synced.append(os.fstat(fd).st_ino)
            real_fsync(fd)

        with mock.patch("os.fsync", fsync):
            jsonio.write_atomic(self.dir / "a" / "b" / "c.json", 1)
        parents = [self.dir, self.dir / "a"]
        self.assertEqual(synced[:2], [path.stat().st_ino for path in parents])
        self.assertEqual(synced[-1], (self.dir / "a" / "b").stat().st_ino)
        self.assertEqual(len(synced), 4)

    def test_failed_write_leaves_old_content_and_no_temporary_file(self):
        path = self.dir / "a.json"
        jsonio.write_atomic(path, 1)
        with mock.patch("os.replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                jsonio.write_atomic(path, 2)
        self.assertCode("invalid", jsonio.write_atomic, path, float("nan"))
        self.assertEqual(jsonio.load(path), 1)
        self.assertEqual(os.listdir(self.dir), ["a.json"])

    def test_nothing_is_written_that_load_would_refuse(self):
        path = self.dir / "a.json"
        fits = "x" * (jsonio.DEFAULT_MAX_BYTES - 3)  # plus two quotes and a newline
        jsonio.write_once(path, fits)
        jsonio.write_once(path, fits)
        self.assertCode("invalid", jsonio.write_atomic, path, fits + "x")
        self.assertEqual(jsonio.load(path), fits)

    def test_write_once(self):
        path = self.dir / "a.json"
        jsonio.write_once(path, {"a": 1, "b": 2})
        before = path.stat()
        jsonio.write_once(path, {"b": 2, "a": 1})
        self.assertEqual(path.stat().st_ino, before.st_ino)
        self.assertEqual(path.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertCode("conflict", jsonio.write_once, path, {"a": 1, "b": 3})
        self.assertEqual(jsonio.load(path), {"a": 1, "b": 2})

    def test_write_once_over_a_damaged_file_is_corrupt(self):
        path = self.dir / "a.json"
        path.write_bytes(b"{")
        self.assertCode("corrupt", jsonio.write_once, path, {"a": 1})
        self.assertEqual(path.read_bytes(), b"{")

    def test_round_trip_in_an_ascii_locale(self):
        # UTF-8 mode is switched off, so the locale encoding really is ASCII.
        path = self.dir / "a.json"
        script = (
            "import locale, sys; sys.path.insert(0, sys.argv[1]);"
            "assert 'UTF' not in locale.getpreferredencoding(False).upper();"
            "from doughjo import jsonio;"
            "name = bytes.fromhex(sys.argv[3]).decode('utf-8');"
            "jsonio.write_once(sys.argv[2], {'name': name});"
            "assert jsonio.load(sys.argv[2]) == {'name': name}"
        )
        env = {"PATH": os.environ["PATH"], "HOME": str(self.dir), "LC_ALL": "C",
               "PYTHONCOERCECLOCALE": "0"}
        subprocess.run(
            [sys.executable, "-X", "utf8=0", "-c", script, str(CORE), str(path),
             GERMAN.encode("utf-8").hex()],
            env=env, check=True,
        )
        self.assertEqual(jsonio.load(path), {"name": GERMAN})


if __name__ == "__main__":
    unittest.main()
