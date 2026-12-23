"""Local estimate of the changes the next update would load into each base.

The calculation compares source hashes with the confirmed snapshot of the base. It never starts 1C and writes nothing.
"""

import threading
from pathlib import Path
from time import monotonic, time
from xml.etree import ElementTree as ET

from infobase_sync import Update, confirmed, database_address
from storage import in_workspace


def update_mode(base):
    """The tool an update chooses by the saved properties. Every one but a batch Designer needs exclusive access."""
    if base["kind"] == "file" and base.get("useStandalone"):
        return "ibsrv" if base.get("keepConnection") else "ibcmd"
    return "agent" if base.get("keepConnection") else "designer"


def source_uuid(root):
    # Достаточно начала файла: корневой элемент конфигурации идёт первым.
    with (root / "Configuration.xml").open("rb") as stream:
        for _, node in ET.iterparse(stream, events=("start",)):
            if node.tag.endswith("Configuration"):
                return node.get("uuid", "").lower()
    return ""


def descriptor(path):
    """Main file of the top-level object that owns the source file."""
    folder, _, rest = path.partition("/")
    if not rest or folder.lower() == "ext":
        return "Configuration.xml"
    return folder + "/" + rest.partition("/")[0].removesuffix(".xml") + ".xml"


def count_changes(saved, current):
    files = [path for path, digest in current.items() if saved.get(path) != digest]
    files.extend(saved.keys() - current.keys())
    counts = dict(added=0, changed=0, deleted=0)
    for path in {descriptor(path) for path in files}:
        before, after = path in saved, path in current
        counts["changed" if before == after else "added" if after else "deleted"] += 1
    return counts, len(files)


def file_stamp(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return str(path), info.st_mtime_ns, info.st_size, info.st_ino


class Snapshot:
    """File hashes of one confirmed snapshot. The 1C index stays on disk."""

    def __init__(self, source, update, root):
        self.source, self.update = source, update
        self.name, = update.projects
        self.uuid = source_uuid(root)
        self.stamp = self.files = None

    def current_stamp(self):
        return file_stamp(self.update.snapshot_file(self.name))

    def load(self, stamp, current):
        self.files = None
        data = self.update.saved(self.name) if stamp else {}
        if confirmed(data):
            # Совпавшие строки берём из индекса исходников: копии для каждой базы не нужны.
            saved = data["files"]
            files = {path: digest if saved[path] == digest else saved[path]
                     for path, digest in current.items() if path in saved}
            files.update((path, saved[path]) for path in saved.keys() - files.keys())
            self.files = files
        self.stamp = stamp


class BaseStatus:
    quiet, limit = 0.7, 3.0

    def __init__(self, workspace):
        self.workspace = workspace
        self.wake = threading.Condition()
        self.stopped = False
        self.revision = 0
        self.dirty = set()
        self.first = self.last = 0.0
        self.calculating = set()
        self.results = {}
        self.snapshots = {}
        self.worker = threading.Thread(target=in_workspace(self.run), name="base-status", daemon=True)
        self.worker.start()
        self.changed()

    def changed(self, project=None, updated=True):
        """Queue the bases that include the project. An unchanged index matters only to those already waiting."""
        with self.wake:
            keys = {a["id"] for a in self.workspace.state["apps"] if project is None or project in a["updates"]}
            if not updated:
                keys &= self.calculating
            if self.stopped or not keys:
                return
            self.last = monotonic()
            if not self.dirty:
                self.first = self.last
            self.dirty |= keys
            if not keys <= self.calculating:
                self.calculating |= keys
                self.revision += 1
            self.wake.notify()

    def view(self):
        with self.wake:
            return {"revision": self.revision, "bases": [
                dict(self.results.get(a["id"]) or {"state": "unknown", "mode": update_mode(a["base"]), "groups": []},
                     applicationId=a["id"], calculating=a["id"] in self.calculating)
                for a in self.workspace.state["apps"]]}

    def batch(self):
        with self.wake:
            while not self.stopped:
                delay = min(self.last + self.quiet, self.first + self.limit) - monotonic() if self.dirty else None
                if delay is not None and delay <= 0:
                    keys, self.dirty = self.dirty, set()
                    return keys
                self.wake.wait(delay)
        return None

    def run(self):
        while keys := self.batch():
            self.prune()
            sources = {}
            for key in keys:
                if self.stopped:
                    return
                self.refresh(key, sources)

    def occupied(self, base):
        address = database_address(base)
        return any(p.busy() and (not p.sync_app or database_address(p.sync_app["base"]) == address)
                   for p in self.workspace.platforms())

    def refresh(self, key, sources):
        state, guard = self.workspace.state, self.workspace.sources
        app = next((a for a in state["apps"] if a["id"] == key), None)
        if not app:
            return
        # Окончание операции с базой и сверки исходников снова поставит расчёт в очередь.
        if self.occupied(app["base"]):
            return
        groups = []
        for project in sorted(state["projects"], key=lambda p: bool(p["owner"])):
            if project["id"] not in app["updates"]:
                continue
            if project["id"] not in sources:
                sources[project["id"]] = guard.settled(project)
            if sources[project["id"]] is None:
                return
            groups.append(self.compare(app, project, guard, sources[project["id"]][1], state))
            if self.stopped:
                return
        result = dict(state=self.summary(groups), mode=update_mode(app["base"]), groups=groups,
                      counts={kind: sum(g["counts"][kind] for g in groups if "counts" in g)
                              for kind in ("added", "changed", "deleted")},
                      calculatedAt=time())
        current = self.current(key, state, guard, groups, sources)
        with self.wake:
            if self.stopped or key in self.dirty:
                return
            if current:
                self.results[key] = result
                self.calculating.discard(key)
                self.revision += 1
                return
        self.requeue(key)

    def requeue(self, key):
        with self.wake:
            if not self.dirty:
                self.first = monotonic()
            self.last = monotonic()
            self.dirty.add(key)

    def prune(self):
        apps = {a["id"]: a["updates"] for a in self.workspace.state["apps"]}
        with self.wake:
            self.results = {key: value for key, value in self.results.items() if key in apps}
            self.calculating &= apps.keys()
        self.snapshots = {(key, project): value for (key, project), value in self.snapshots.items()
                          if project in apps.get(key, ())}

    def current(self, key, state, guard, groups, sources):
        """Nothing the result depends on has changed since the calculation started."""
        if self.workspace.state is not state or self.workspace.sources is not guard:
            return False
        for group in groups:
            project = group["project"]
            if guard.version(project) != sources[project][0]:
                return False
            saved = self.snapshots.get((key, project))
            if saved and group.get("problem") != "failed" and saved.current_stamp() != saved.stamp:
                return False
        return True

    @staticmethod
    def summary(groups):
        states = {g["state"] for g in groups}
        if "changed" in states:
            return "pending"
        return "none" if states == {"none"} else "unknown"

    def compare(self, app, project, guard, hashes, state):
        group = dict(project=project["id"], state="unknown")
        if hashes is None:
            return dict(group, problem="failed")
        try:
            saved = self.snapshot(app, project, guard, hashes, state)
        except Exception as error:
            # Любая ошибка чтения оставляет состояние неизвестным. Поток нужен остальным базам.
            return dict(group, problem="failed", details=str(error))
        if saved.files is None:
            return dict(group, problem="invalid" if saved.stamp else "missing")
        counts, files = count_changes(saved.files, hashes)
        return dict(group, state="changed" if files else "none", counts=counts, files=files,
                    baselineAt=saved.stamp[1] / 1e9)

    def snapshot(self, app, project, guard, hashes, state):
        key = app["id"], project["id"]
        saved = self.snapshots.get(key)
        source = guard.token, hashes.get("Configuration.xml"), app["base"], project["path"]
        if not saved or saved.source != source:
            update = Update(self.workspace, dict(app, updates=[project["id"]]), state["projects"],
                            {"command": "update"})
            previous, saved = saved, Snapshot(source, update, Path(project["path"]))
            if previous and previous.uuid == saved.uuid:
                saved.stamp, saved.files = previous.stamp, previous.files
            self.snapshots[key] = saved
        stamp = saved.current_stamp()
        if stamp != saved.stamp:
            saved.load(stamp, hashes)
        return saved

    def close(self):
        with self.wake:
            self.stopped = True
            self.wake.notify()
        self.worker.join(timeout=2)
