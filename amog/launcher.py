"""Running AMOG under its own name, so Task Manager shows AMOG instead of python.

Windows names a process after its program file, and Python can't change that from inside. So runtime/ holds renamed
copies of Python, which run the same code with the same packages. They're left exactly as Python made them, signature
included: Smart App Control refuses a program whose signature no longer matches, so writing AMOG's name or icon into
them would stop them running. Task Manager's Details tab shows their names; its Processes tab still says Python, because
that label is inside the file. Nothing here may stop AMOG from starting: if the copies can't be made or run, it just
runs under plain Python.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

RUNTIME = Path(__file__).resolve().parent.parent / "runtime"
# With a console, for `python web.py`, and without, for the window and scheduled tasks.
VISIBLE, HIDDEN = "visible", "hidden"
PROGRAMS = {VISIBLE: ("AMOG",), HIDDEN: ("AMOG", "AMOG Window", "AMOG Market Watch")}
SOURCE_PROGRAM = {VISIBLE: "python.exe", HIDDEN: "pythonw.exe"}
SUPPORT_FILES = ("python3*.dll", "vcruntime140*.dll")
DESIGN = 2  # raise this to rebuild the copies after changing how they're made


def source_details():
    """What the copies are made from: when this changes, as after a Python upgrade, they're made again."""
    python = Path(sys.base_prefix) / "python.exe"
    info = python.stat()
    return {"design": DESIGN, "python": str(python), "size": info.st_size, "modified": info.st_mtime_ns}


def build(folder):
    """Make every copy in `folder`, which mustn't exist yet."""
    base = Path(sys.base_prefix)
    for kind, programs in PROGRAMS.items():
        target = folder / kind
        target.mkdir(parents=True)
        for pattern in SUPPORT_FILES:
            for file in base.glob(pattern):
                shutil.copy2(file, target)
        (target / "pyvenv.cfg").write_text(f"home = {base}\ninclude-system-site-packages = true\n", encoding="utf-8")
        for name in programs:
            program_file = target / f"{name}.exe"
            shutil.copy2(base / SOURCE_PROGRAM[kind], program_file)
    (folder / "build.json").write_text(json.dumps(source_details()), encoding="utf-8")


def is_current(root):
    try:
        return json.loads((root / "build.json").read_text(encoding="utf-8")) == source_details()
    except (OSError, ValueError):
        return False


def ensure_runtime(root=RUNTIME):
    """Make the copies if they're missing or out of date. False if that can't be done."""
    if sys.platform != "win32":
        return False
    try:
        if is_current(root):
            return True
        new, old = root.with_name(root.name + ".new"), root.with_name(root.name + ".old")
        shutil.rmtree(new, ignore_errors=True)
        shutil.rmtree(old, ignore_errors=True)
        build(new)
        if root.exists():
            root.rename(old)  # a copy already running carries on; if Windows refuses, nothing has changed
        new.rename(root)
        shutil.rmtree(old, ignore_errors=True)
        return True
    except (OSError, ValueError):
        shutil.rmtree(root.with_name(root.name + ".new"), ignore_errors=True)
        return False


def program_path(name, kind=HIDDEN, root=RUNTIME):
    """The named copy, or None if it can't be used."""
    if not ensure_runtime(root):
        return None
    path = root / kind / f"{name}.exe"
    return path if path.is_file() else None


def scheduled_runner(name):
    """What a Windows task should run: the named copy, or plain hidden Python if there isn't one."""
    return program_path(name) or Path(sys.base_prefix) / "pythonw.exe"


def already_named(root=RUNTIME):
    return Path(sys.executable).resolve().is_relative_to(root.resolve())


def relaunch(name, kind=VISIBLE, *, wait=True):
    """Start this script again under AMOG's name, and don't come back if that worked. Otherwise carry on here."""
    if already_named():
        return
    path = program_path(name, kind)
    if not path:
        return
    command = [str(path), str(Path(sys.argv[0]).resolve()), *sys.argv[1:]]
    try:
        process = subprocess.Popen(command, cwd=os.getcwd())
    except OSError:  # a security tool refusing the copy, say
        return
    if wait:  # this terminal stays attached, so its messages and Ctrl+C still work
        try:
            raise SystemExit(process.wait())
        except KeyboardInterrupt:
            raise SystemExit(process.wait()) from None
    raise SystemExit(0)
