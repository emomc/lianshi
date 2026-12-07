import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent


PROJECT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == "win32" and shutil.which("gcc"), "Windows GCC is required")
class NativeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="lianshi native ")
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.executable = self.directory / "program.exe"

    def build(self, source):
        return subprocess.run(
            [sys.executable, "-B", "-m", "lianshi", "--build", "--output", str(self.executable), str(source)],
            cwd=PROJECT,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )

    def write_source(self, source):
        path = self.directory / "program.ls"
        path.write_text(dedent(source).lstrip("\n"), encoding="utf-8")
        return path

    def run_executable(self):
        return subprocess.run(
            [str(self.executable)],
            cwd=self.directory,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )

    def test_builds_and_runs_cart(self):
        built = self.build(PROJECT / "examples" / "cart.ls")
        self.assertEqual(built.returncode, 0, built.stderr)
        result = self.run_executable()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["68", "128"])

    def test_builds_circle_as_a_windows_executable(self):
        built = self.build(PROJECT / "examples" / "circle.ls")
        self.assertEqual(built.returncode, 0, built.stderr)
        binary = self.executable.read_bytes()
        self.assertEqual(binary[:2], b"MZ")
        pe_offset = int.from_bytes(binary[0x3C:0x40], "little")
        self.assertEqual(binary[pe_offset:pe_offset + 4], b"PE\0\0")

    def test_compiles_control_flow_lexical_scopes_and_lazy_formulas(self):
        source = self.write_source("""
            var index = 0;
            var zero = 0;
            derive twice = index * 2;
            derive invalid = 1 / zero;
            print(false && invalid == 0);
            print(true || invalid == 0);
            while index < 3 {
                if index == 2 {
                    print(twice + 10);
                } else {
                    print(twice);
                }
                index = index + 1;
            }
            {
                let index = 99;
                print(twice);
                print(index);
            }
            print(-7 / 3);
            print(-7 % 3);
            print(nil);
            let text = "联" + "式";
            print(text);
            print(len(text));
        """)
        built = self.build(source)
        self.assertEqual(built.returncode, 0, built.stderr)
        result = self.run_executable()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            ["false", "true", "0", "2", "14", "6", "99", "-2", "-1", "nil", "联式", "2"],
        )

    def test_checked_arithmetic_errors_fail_at_runtime(self):
        for program, diagnostic in (
            ("var value = 9223372036854775807;\nprint(value + 1);", "overflow"),
            ("var divisor = 0;\nprint(7 / divisor);", "division by zero"),
        ):
            with self.subTest(diagnostic=diagnostic):
                source = self.write_source(program)
                built = self.build(source)
                self.assertEqual(built.returncode, 0, built.stderr)
                result = self.run_executable()
                self.assertNotEqual(result.returncode, 0)
                self.assertRegex(result.stderr.lower(), r"\b2:\d+:.*" + diagnostic)

    def test_unavailable_features_report_source_location_and_emit_no_executable(self):
        for statement in ('fn f() { return 1; }', 'print([1]);', 'print("hi"[0]);'):
            with self.subTest(statement=statement):
                source = self.write_source(f"let value = 1;\n{statement}")
                result = self.build(source)
                self.assertNotEqual(result.returncode, 0)
                self.assertRegex(result.stderr, re.escape(str(source)) + r":2:\d+:")
                self.assertFalse(self.executable.exists())


if __name__ == "__main__":
    unittest.main()
