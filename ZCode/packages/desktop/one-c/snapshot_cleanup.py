"""Remove synchronization snapshots whose application or project has left the workspace.

The names tell the owners, so the contents stay unread. Identifiers are never used again: no update can miss a removed
snapshot. The others stay, also those of former database addresses and of older versions, whose names tell no owner.
Without them an update may load an extension that was deleted from the base, or fill an emptied base, without a question."""

from language import localized, tr
import json
import re
import threading
from contextlib import suppress

from storage import checked, exclusive_lock

OWNED = re.compile(r"(import|[a-f0-9]{32})-(main|[a-f0-9]{32})-[a-f0-9]{16}\.(?:json|apply)")
WINDOWS = 8


class SnapshotCleanup:
    def __init__(self, workspace):
        self.workspace = workspace
        self.folder = workspace.runtime / "sync"
        self.stopped = False
        self.worker = None
        # Замок профиля не виден IDE с другим профилем или на другом компьютере. Этот лежит рядом со снимками.
        self.number, self.lock = next(((n, lock) for n in range(WINDOWS) if (lock := self.occupy(n))), (None, None))

    def window(self, number):
        return self.folder / f"window-{number}.lock"

    def occupy(self, number):
        lock = exclusive_lock(self.window(number), tr("Рабочая область открыта в другом окне"))
        try:
            lock.__enter__()
        except (OSError, ValueError):
            return None
        return lock

    def alone(self):
        """Another window may still work with an application that this one has removed."""
        for number in range(WINDOWS):
            if number != self.number and self.window(number).exists():
                lock = self.occupy(number)
                if not lock:
                    return False
                lock.__exit__(None, None, None)
        return self.lock is not None

    def start(self):
        self.worker = threading.Thread(target=localized(self.run), name="snapshot-cleanup", daemon=True)
        self.worker.start()

    def run(self):
        # Снимки перечислены раньше, чем прочитан реестр: снимок нового приложения в этот перечень не попадёт.
        with self.workspace.guard:
            files = self.files()
            if self.stopped or not self.alone():
                return
            try:
                # Окно, которое уже закрыто, могло добавить приложение, неизвестное этому окну.
                saved = json.loads(checked(self.workspace.file).read_text("utf8"))
                known = {row["id"] for state in (saved, self.workspace.state) for row in state["apps"] + state["projects"]}
            except (OSError, ValueError, KeyError, TypeError):
                return
            for path, owners in files:
                if not known.issuperset(owners):
                    # Занятый файл дождётся следующего открытия.
                    with suppress(OSError, ValueError):
                        checked(path).unlink(missing_ok=True)

    def files(self):
        try:
            return [(path, set(match.groups()) - {"import"}) for path in self.folder.iterdir()
                    if (match := OWNED.fullmatch(path.name)) and path.is_file() and not path.is_symlink()]
        except OSError:
            return []

    def close(self):
        self.stopped = True
        if self.worker:
            self.worker.join(timeout=2)
        if self.lock:
            self.lock.__exit__(None, None, None)
            self.lock = None
