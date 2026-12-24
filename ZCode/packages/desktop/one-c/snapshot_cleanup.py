"""Remove synchronization snapshots that no application or project of the workspace can use any more.

The names tell the owners, so the contents stay unread. Without its snapshot an update compares the whole project."""

import re
import threading
from contextlib import suppress
from xml.etree import ElementTree as ET

from infobase_sync import Update
from storage import checked, exclusive_lock

OWNED = re.compile(r"(import|[a-f0-9]{32})-(main|[a-f0-9]{32})-[a-f0-9]{16}\.json")
# Имена прежних версий не называют владельца.
OLDER = re.compile(r"[a-f0-9]{64}\.json")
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
        lock = exclusive_lock(self.window(number), "Рабочая область открыта в другом окне")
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
        self.worker = threading.Thread(target=self.run, name="snapshot-cleanup", daemon=True)
        self.worker.start()

    def run(self):
        while not self.stopped:
            state = self.workspace.state
            # Адрес базы может быть сетевым, поэтому список готовится без блокировки рабочей области.
            unneeded = self.unneeded(state)
            with self.workspace.guard:
                if self.workspace.state is not state:
                    continue
                if unneeded and not self.stopped and self.alone():
                    for path in unneeded:
                        # Занятый файл дождётся следующего открытия.
                        with suppress(OSError, ValueError):
                            checked(path).unlink(missing_ok=True)
                return

    @staticmethod
    def files(folder, pattern):
        try:
            return [(path, match) for path in folder.iterdir()
                    if (match := pattern.fullmatch(path.name)) and path.is_file() and not path.is_symlink()]
        except OSError:
            return []

    def unneeded(self, state):
        apps = {a["id"]: a for a in state["apps"]}
        projects = {p["id"]: p for p in state["projects"]}
        result, kept = [], {}
        for path, match in self.files(self.folder, OWNED):
            app, project = match.groups()
            # Проект на отключённом диске остаётся в реестре, поэтому наличие его папки не проверяется.
            if project in projects and (app == "import" or app in apps):
                kept.setdefault((app, project), []).append(path)
            else:
                result.append(path)
        for (app, project), paths in kept.items():
            if app in apps and len(paths) > 1:
                current = self.current(apps[app], projects[project])
                # Нет снимка текущего адреса: диск отключён или обновления ещё не было. Прежний может пригодиться.
                if current in paths:
                    result.extend(path for path in paths if path != current)
        # Снимок прежней версии нужен, пока у кого-то нет своего.
        owners = {(a["id"], project) for a in state["apps"] for project in a["updates"]}
        bound = {project for _, project in owners}
        owners |= {("import", p["id"]) for p in state["projects"] if p["kind"] != "external" and p["id"] not in bound}
        if owners <= kept.keys():
            for folder in (self.folder, self.workspace.runtime / "legacy-sync" / self.workspace.file.parent.name):
                result.extend(path for path, _ in self.files(folder, OLDER))
        return result

    def current(self, app, project):
        try:
            update = Update(self.workspace, dict(app, updates=[project["id"]]), [project], {"command": "update"})
            name, = update.projects
            return update.state_file(name)
        except (OSError, ValueError, ET.ParseError):
            return None

    def close(self):
        self.stopped = True
        if self.worker:
            self.worker.join(timeout=2)
        if self.lock:
            self.lock.__exit__(None, None, None)
            self.lock = None
