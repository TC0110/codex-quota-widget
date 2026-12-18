"""Run the widget's full Windows verification from any working directory."""

import os
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
PARSE_SCRIPT = """
$ErrorActionPreference = 'Stop'
$tokens = $null
$errors = $null
[void][System.Management.Automation.Language.Parser]::ParseFile(
    $env:WIDGET_VERIFY_SCRIPT, [ref]$tokens, [ref]$errors)
foreach ($problem in $errors) { [Console]::Error.WriteLine($problem.ToString()) }
if ($errors.Count) { exit 1 }
"""


def main():
    if sys.platform != "win32" or sys.version_info < (3, 11):
        sys.exit("Verification requires Windows and Python 3.11+ with Tk.")

    os.chdir(ROOT)
    paths = subprocess.check_output([
        "git", "ls-files", "-z", "--cached", "--others", "--exclude-standard",
        "--", "*.py", "*.pyw", "*.ps1",
    ]).decode("utf-8").split("\0")

    for name in filter(None, paths):
        path = ROOT / name
        if path.suffix.lower() == ".ps1":
            subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", PARSE_SCRIPT],
                env={**os.environ, "WIDGET_VERIFY_SCRIPT": str(path)}, check=True,
            )
        else:
            compile(path.read_bytes(), name, "exec")
    print("Python compilation and PowerShell parsing passed.", flush=True)

    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    if not suite.countTestCases():
        sys.exit("Verification failed: no tests discovered.")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.skipped:
        sys.exit("Verification incomplete: one or more Windows tests were skipped.")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
