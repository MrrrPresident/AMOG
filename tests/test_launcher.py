"""Self-check of running under AMOG's name, no Ollama or internet needed:  python -m tests.test_launcher"""

import filecmp
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from amog import launcher

if sys.platform != "win32":
    assert launcher.ensure_runtime(Path(tempfile.mkdtemp()) / "runtime") is False
    print("ok (the copies are only made on Windows)")
    raise SystemExit

folder = Path(tempfile.mkdtemp())
root = folder / "runtime"
assert launcher.ensure_runtime(root), "couldn't make the copies"
base = Path(sys.base_prefix)
for kind, names in launcher.PROGRAMS.items():
    for name in names:
        path = root / kind / f"{name}.exe"
        # Byte for byte Python's own program, so its signature still holds and Smart App Control lets it run.
        assert filecmp.cmp(path, base / launcher.SOURCE_PROGRAM[kind], shallow=False), path
        assert launcher.program_path(name, kind, root) == path
assert launcher.program_path("Not A Program", launcher.HIDDEN, root) is None
# A copy really runs, under its own name, with the same packages and this code.
code = "import sys, requests, numpy; import amog.assistant.core; print(sys.executable)"
run = subprocess.run(
    [str(root / launcher.VISIBLE / "AMOG.exe"), "-c", code],
    capture_output=True,
    text=True,
    cwd=Path(__file__).parent.parent,
)
assert run.returncode == 0, run.stderr
assert Path(run.stdout.strip()) == root / launcher.VISIBLE / "AMOG.exe"
# Up to date: left alone. Python upgraded, or the way they're made changed: made again.
stamp_file = root / "build.json"
before = (root / "visible" / "AMOG.exe").stat().st_mtime_ns
assert launcher.is_current(root) and launcher.ensure_runtime(root)
assert (root / "visible" / "AMOG.exe").stat().st_mtime_ns == before
stale = json.loads(stamp_file.read_text(encoding="utf-8"))
stale["design"] -= 1
stamp_file.write_text(json.dumps(stale), encoding="utf-8")
assert not launcher.is_current(root) and launcher.ensure_runtime(root) and launcher.is_current(root)
assert not root.with_name("runtime.old").exists() and not root.with_name("runtime.new").exists()
# Nothing here may stop AMOG from starting.
for broken in (OSError("blocked by a security tool"), PermissionError("no")):

    def refuse(*args, broken=broken, **kwargs):
        raise broken

    real_copy, launcher.shutil.copy2 = launcher.shutil.copy2, refuse
    fresh = folder / "second"
    assert launcher.ensure_runtime(fresh) is False and launcher.program_path("AMOG", root=fresh) is None
    assert not fresh.exists() and not fresh.with_name("second.new").exists()
    launcher.shutil.copy2 = real_copy
real_path, launcher.program_path = launcher.program_path, lambda *a, **k: None
assert launcher.scheduled_runner("AMOG").name == "pythonw.exe"
launcher.relaunch("AMOG")  # no copy to use: it comes straight back, and the program carries on under Python
launcher.program_path = real_path
# An update while a copy is running: the running one carries on, and the new one is ready for next time.
running = subprocess.Popen([str(root / launcher.VISIBLE / "AMOG.exe"), "-c", "import time; time.sleep(30)"])
stale = json.loads(stamp_file.read_text(encoding="utf-8"))
stale["size"] += 1
stamp_file.write_text(json.dumps(stale), encoding="utf-8")
launcher.ensure_runtime(root)
assert running.poll() is None and (root / launcher.VISIBLE / "AMOG.exe").is_file()
running.kill()
running.wait()
shutil.rmtree(folder, ignore_errors=True)
print("ok")
