"""Telling the user about AMOG's own state: storage, knowledge folder and waiting lessons."""

import json
import shutil

from amog import knowledge, storage


class UpkeepMixin:
    def mention_lessons(self):
        """A lesson only matters once you've seen it, so say so when one is waiting."""
        try:
            waiting = sum(
                lesson["status"] == "pending"
                for lesson in json.loads(
                    (storage.paths.data_dir / "simulation" / "lessons.json").read_text(encoding="utf-8")
                )
            )
        except (OSError, ValueError, KeyError, TypeError):
            return
        if waiting:
            print(
                f"bot> {waiting} lesson(s) from my practice portfolios are waiting for your approval. Type /lessons "
                f"to see them."
            )

    def warn_about_storage(self):
        """Suggest a new place for the data once, when it has grown large or its drive is nearly full."""
        if self.storage_warned:
            return
        size = storage.data_size()
        free = shutil.disk_usage(storage.paths.data_dir).free
        if size > storage.STORAGE_WARN_BYTES or free < storage.LOW_DISK_BYTES:
            self.storage_warned = True
            print(
                f"bot> My data has reached {storage.human_size(size)} and its drive has {storage.human_size(free)} "
                f"free. "
                "To give it a new place, use /moveto <folder>, for example /moveto O:\\AMOG-data"
            )

    def show_storage(self):
        print(f"bot> My data is in: {storage.paths.data_dir}")
        for item in storage.DATA_ITEMS:
            print(f"  {item}: {storage.human_size(storage.item_size(storage.paths.data_dir / item))}")
        print(
            f"  Total: {storage.human_size(storage.data_size())}, with "
            f"{storage.human_size(shutil.disk_usage(storage.paths.data_dir).free)} free on that drive"
        )
        print("  Use /moveto <folder> to give it a new place.")

    def move_storage(self, arg):
        arg = arg.strip().strip("\"'")
        if not arg:
            print("bot> Usage: /moveto <folder>, for example /moveto O:\\AMOG-data")
            return
        print(f"bot> Copying my data to {arg} and checking every file...")
        try:
            left_behind = storage.move_data(arg)
        except (ValueError, OSError) as e:
            print(f"bot> I didn't move anything, and your data is safe where it was: {e}")
            return
        print(f"bot> Done. My data is now in {storage.paths.data_dir}, and I'll use it from now on.")
        if left_behind:
            print(f"bot> I couldn't delete the old copy of: {', '.join(left_behind)}. You can delete it yourself.")

    def show_knowledge(self):
        db = knowledge.open_knowledge()
        try:
            count = knowledge.sync_knowledge(db)
        finally:
            db.close()
        print(f"bot> {count} file(s) in my knowledge folder: {storage.paths.knowledge_dir}")
