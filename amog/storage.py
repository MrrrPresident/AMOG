"""Where AMOG's data lives, reading and writing it, and moving it to a new place."""

import filecmp
import json
import os
import shutil
from pathlib import Path

from amog import config

# Where the data lives can change (see /moveto); use_data_dir() sets these four paths at startup.
LOCATION_FILE = config.BASE / "data_location.txt"
DATA_ITEMS = ("memory.json", "feeds.json", "knowledge", "knowledge_index.sqlite", "predictions.jsonl", "simulation")
STORAGE_WARN_BYTES = 5 * 1024**3  # suggest a move when the data passes this size...
LOW_DISK_BYTES = 5 * 1024**3  # ...or when the drive has less than this left


def load_json(path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print(f"(Warning: {path.name} is damaged, starting fresh.)")
    return default


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def find_data_dir():
    """The folder holding the data. Stops if it has gone missing: starting empty would look like lost memories."""
    if not LOCATION_FILE.exists():
        return config.BASE
    folder = Path(LOCATION_FILE.read_text(encoding="utf-8").strip())
    if not folder.is_dir():
        raise SystemExit(
            f"AMOG's data is in {folder}, which can't be found. Reconnect that drive and start again.\n"
            f"(To really start fresh, delete {LOCATION_FILE}.)"
        )
    return folder


class DataPaths:
    """Where each piece of data is now. It changes as one, because /moveto moves all of it."""

    def use(self, folder):
        self.data_dir = folder
        self.memory_file = folder / "memory.json"
        self.feeds_file = folder / "feeds.json"
        self.knowledge_dir = folder / "knowledge"  # drop files here; AMOG's own notes go in knowledge/notes
        self.knowledge_index = folder / "knowledge_index.sqlite"  # safe to delete: it is rebuilt from the folder


paths = DataPaths()


def use_data_dir(folder):
    paths.use(folder)


def item_size(path):
    if path.is_dir():
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return path.stat().st_size if path.exists() else 0


def data_size():
    return sum(item_size(paths.data_dir / item) for item in DATA_ITEMS)


def human_size(bytes_):
    for unit in ("bytes", "KB", "MB", "GB"):
        if bytes_ < 1024:
            return f"{bytes_:,.0f} {unit}" if unit == "bytes" else f"{bytes_:,.1f} {unit}"
        bytes_ /= 1024
    return f"{bytes_:,.1f} TB"


def same_contents(source, copy):
    """Every file of `source` exists in `copy` with identical bytes."""
    files = [source] if source.is_file() else [f for f in source.rglob("*") if f.is_file()]
    return all(
        (copy if source.is_file() else copy / f.relative_to(source)).is_file()
        and filecmp.cmp(f, copy if source.is_file() else copy / f.relative_to(source), shallow=False)
        for f in files
    )


def move_data(target):
    """Move all the data to `target`: copy, check, switch, and only then delete the old copy. Raises
    ValueError/OSError."""
    target = Path(target).expanduser().resolve()
    if (config.BASE / "market_watch.lock").exists():
        raise ValueError("the market watch is working on this data right now. Try again in a few minutes")
    items = [paths.data_dir / item for item in DATA_ITEMS if (paths.data_dir / item).exists()]
    if target == paths.data_dir.resolve():
        raise ValueError("the data is already there")
    if target.is_relative_to(paths.knowledge_dir.resolve()):
        raise ValueError("that folder is inside the knowledge folder being moved")
    clashes = [item.name for item in items if (target / item.name).exists()]
    if clashes:
        raise ValueError(f"{target} already has {', '.join(clashes)}, and I won't overwrite it. Pick an empty folder")
    target.mkdir(parents=True, exist_ok=True)
    needed = sum(item_size(item) for item in items)
    if shutil.disk_usage(target).free < needed:
        raise ValueError(f"not enough free space there for {human_size(needed)}")
    copies = []
    try:
        for item in items:
            copy = target / item.name
            copies.append(copy)
            shutil.copytree(item, copy) if item.is_dir() else shutil.copy2(item, copy)
            if not same_contents(item, copy):
                raise ValueError(f"the copy of {item.name} doesn't match the original")
        # Written and renamed in one step, so a crash leaves either the old location or the new one, never half a path.
        temporary = LOCATION_FILE.with_suffix(".tmp")
        temporary.write_text(str(target), encoding="utf-8")
        os.replace(temporary, LOCATION_FILE)
    except Exception:
        for copy in copies:  # only what this move created; nothing old has been touched
            shutil.rmtree(copy, ignore_errors=True) if copy.is_dir() else copy.unlink(missing_ok=True)
        raise
    use_data_dir(target)
    left_behind = []
    for item in items:
        try:
            shutil.rmtree(item) if item.is_dir() else item.unlink()
        except OSError:  # a file open elsewhere: the move still worked, and the leftover does no harm
            left_behind.append(str(item))
    return left_behind


use_data_dir(find_data_dir())
