"""Run every self-check, each in its own process:  python -m tests"""

import subprocess
import sys

NAMES = (
    "test_bot",
    "test_commands",
    "test_simulator",
    "test_technical",
    "test_web",
    "test_guests",
    "test_formatting",
    "test_launcher",
    "test_pages",
)
failed = [
    name for name in NAMES if subprocess.run([sys.executable, "-m", f"tests.{name}"], capture_output=True).returncode
]
print("Failed: " + ", ".join(failed) if failed else f"All {len(NAMES)} self-checks passed.")
sys.exit(bool(failed))
