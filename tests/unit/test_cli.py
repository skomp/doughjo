import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from doughjo import cli
from tests import ROOT

BIN = ROOT / "bin" / "doughjo"
FLOUR_AND_WATER = {"ingredients": [
    {"id": "mehl", "name": 'Brötchen "süß"', "role": "flour", "mass_g": 500},
    {"id": "wasser", "role": "water", "mass_g": 300},
]}


def run_main(argv, stdin=b""):
    """Call cli.main with an ASCII stdout, as a badly configured locale would give."""
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="ascii")
    with mock.patch("sys.stdout", out), mock.patch("sys.stdin", io.TextIOWrapper(io.BytesIO(stdin))):
        status = cli.main(argv)
        out.flush()
    return status, raw.getvalue().decode("utf-8")


class MainTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def call(self, argv, data=None):
        stdin = b"" if data is None else json.dumps(data, ensure_ascii=False).encode("utf-8")
        status, out = run_main(argv, stdin)
        self.assertTrue(out.endswith("\n"))
        self.assertEqual(out.count("\n"), 1)
        return status, json.loads(out)

    def assertError(self, status, code, result):
        self.assertEqual(result[0], status, result[1])
        self.assertIs(result[1]["ok"], False)
        self.assertEqual(result[1]["error"]["code"], code)
        self.assertEqual(sorted(result[1]["error"]), ["code", "details", "message"])

    def test_scale_keeps_german_text(self):
        status, out = self.call(["calc", "scale", "--input", "-"],
                                dict(FLOUR_AND_WATER, flour_g=1000))
        self.assertEqual((status, out["ok"]), (0, True))
        self.assertEqual(out["data"]["ingredients"][0]["name"], 'Brötchen "süß"')
        self.assertEqual(out["data"]["ingredients"][1]["mass_g"], 600.0)

    def test_workspace_option_comes_before_the_group(self):
        status, out = self.call(
            ["--workspace", str(self.dir), "calc", "hydration", "--input", "-"], FLOUR_AND_WATER)
        self.assertEqual((status, out["data"]["percent"]), (0, 60.0))

    def test_every_calc_command_from_a_file(self):
        cases = [
            ("percentages", FLOUR_AND_WATER, lambda d: d["percentages"]["wasser"], 60.0),
            ("hydration", FLOUR_AND_WATER, lambda d: d["percent"], 60.0),
            ("bake-loss",
             {"input_g": 100, "cooled_g": 80, "input_cohort": "a", "cooled_cohort": "a"},
             lambda d: (d["bake_loss_percent"], d["cohort"]), (20.0, "a")),
            ("water-temperature", {"target_c": 25, "flour_c": 20, "room_c": 20, "friction_c": 10},
             lambda d: d["water_c"], 25.0),
            ("convert-yeast", {"mass_g": 10, "source": "fresh", "target": "instant",
                               "factor": 0.5, "factor_source": "label"},
             lambda d: d["mass_g"], 5.0),
        ]
        for command, data, pick, expected in cases:
            with self.subTest(command=command):
                path = self.dir / "in.json"
                path.write_text(json.dumps(data), encoding="utf-8")
                status, out = self.call(["calc", command, "--input", str(path)])
                self.assertEqual(status, 0, out)
                self.assertEqual(pick(out["data"]), expected)

    def test_usage_errors_are_one_json_object(self):
        for argv in ([], ["calc"], ["nonsense"], ["calc", "nonsense"], ["calc", "scale"],
                     ["calc", "scale", "--inp", "-"], ["calc", "scale", "--input", "-", "extra"]):
            with self.subTest(argv=argv):
                self.assertError(2, "usage", self.call(argv))

    def test_input_errors(self):
        self.assertError(3, "not_found",
                         self.call(["calc", "scale", "--input", str(self.dir / "no.json")]))
        status, out = run_main(["calc", "scale", "--input", "-"], b"{")
        self.assertEqual((status, json.loads(out)["error"]["code"]), (2, "invalid"))
        self.assertError(2, "invalid", self.call(["calc", "scale", "--input", "-"], [1]))

    def test_missing_and_unknown_fields_are_named(self):
        data = {"target_c": 25, "flour_c": 20, "room_c": 20}
        result = self.call(["calc", "water-temperature", "--input", "-"], data)
        self.assertError(2, "invalid", result)
        self.assertIn("friction_c", result[1]["error"]["message"])
        result = self.call(["calc", "water-temperature", "--input", "-"],
                           dict(data, friction_c=1, frction_c=1))
        self.assertError(2, "invalid", result)
        self.assertIn("frction_c", result[1]["error"]["message"])

    def test_unexpected_fault(self):
        with mock.patch("doughjo.calc.hydration", side_effect=RuntimeError("boom")):
            result = self.call(["calc", "hydration", "--input", "-"], FLOUR_AND_WATER)
        self.assertError(1, "internal", result)

    def test_help_is_plain_text(self):
        status, out = run_main(["--help"])
        self.assertEqual(status, 0)
        self.assertIn("calc", out)


class WrapperTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def run_wrapper(self, command, data=None, cwd=None, path=None):
        env = {"PATH": path or os.environ["PATH"], "HOME": str(self.dir),
               "XDG_CONFIG_HOME": str(self.dir / "config"),
               "XDG_CACHE_HOME": str(self.dir / "cache"), "LC_ALL": "C",
               "PYTHONPATH": str(self.dir)}
        done = subprocess.run(
            command, input=None if data is None else json.dumps(data).encode("utf-8"),
            cwd=cwd or self.dir, env=env, capture_output=True)
        return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8")

    def assertHydrates(self, result):
        status, out, err = result
        self.assertEqual((status, err), (0, ""), out)
        self.assertEqual(json.loads(out)["data"]["percent"], 60.0)

    def test_runs_from_another_directory_despite_a_hostile_module(self):
        for name in ("json.py", "argparse.py", "doughjo.py"):
            (self.dir / name).write_text("raise SystemExit('hijacked')\n", encoding="utf-8")
        self.assertHydrates(self.run_wrapper(
            [str(BIN), "calc", "hydration", "--input", "-"], FLOUR_AND_WATER))

    def test_runs_through_a_chain_of_symlinks(self):
        (self.dir / "a").mkdir()
        (self.dir / "b").mkdir()
        os.symlink(BIN, self.dir / "a" / "first")
        os.symlink("../a/first", self.dir / "b" / "doughjo")
        self.assertHydrates(self.run_wrapper(
            ["b/doughjo", "calc", "hydration", "--input", "-"], FLOUR_AND_WATER))

    def test_non_ascii_output_in_an_ascii_locale(self):
        status, out, err = self.run_wrapper(
            [str(BIN), "calc", "scale", "--input", "-"], dict(FLOUR_AND_WATER, flour_g=500))
        self.assertEqual(status, 0, out + err)
        self.assertIn('Brötchen \\"süß\\"', out)

    def test_exit_status_passes_through(self):
        status, out, _ = self.run_wrapper([str(BIN), "calc"])
        self.assertEqual((status, json.loads(out)["error"]["code"]), (2, "usage"))

    def fake_path(self, python_script=None):
        tools = self.dir / "tools"
        tools.mkdir()
        for tool in ("sh", "dirname", "readlink"):
            os.symlink(f"/usr/bin/{tool}", tools / tool)
        if python_script:
            (tools / "python3").write_text(python_script, encoding="utf-8")
            (tools / "python3").chmod(0o755)
        return str(tools)

    def assertNeedsPython(self, result):
        status, out, _ = result
        self.assertEqual(status, 7)
        self.assertIn("Python 3.11", json.loads(out)["error"]["message"])

    def test_no_python(self):
        self.assertNeedsPython(self.run_wrapper([str(BIN), "calc"], path=self.fake_path()))

    def test_old_python(self):
        path = self.fake_path("#!/bin/sh\nexit 1\n")
        self.assertNeedsPython(self.run_wrapper([str(BIN), "calc"], path=path))


if __name__ == "__main__":
    unittest.main()
