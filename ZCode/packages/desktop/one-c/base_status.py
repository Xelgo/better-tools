"""Local estimate of the changes the next update would load into each base.

The calculation compares source hashes with the confirmed snapshot of the base. It never starts 1C and writes only
its own cache of descriptions.
"""

import threading
from pathlib import Path
from time import monotonic, time
from xml.etree import ElementTree as ET

from base_changes import ChangeList
from infobase_sync import Update, confirmed, database_address
from restructure import Forecast, StructureCache, described, outline
from storage import in_workspace, open_shared


def update_mode(base):
    """The tool an update chooses by the saved properties. Every one but a batch Designer needs exclusive access."""
    if base["kind"] == "file" and base.get("useStandalone"):
        return "ibsrv" if base.get("keepConnection") else "ibcmd"
    return "agent" if base.get("keepConnection") else "designer"


def source_uuid(root):
    # Достаточно начала файла: корневой элемент конфигурации идёт первым.
    with open_shared(root / "Configuration.xml") as stream:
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


def changed_objects(saved, current):
    """Changed files by the description of their top-level object."""
    objects = {}
    for path in [*(path for path, digest in current.items() if saved.get(path) != digest),
                 *(saved.keys() - current.keys())]:
        objects.setdefault(descriptor(path), []).append(path)
    return objects


def count_changes(objects, saved, current):
    counts = dict(added=0, changed=0, deleted=0)
    for path in objects:
        before, after = path in saved, path in current
        counts["changed" if before == after else "added" if after else "deleted"] += 1
    return counts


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
        self.outlines = {}

    def current_stamp(self):
        return file_stamp(self.update.snapshot_file(self.name))

    def load(self, stamp, current):
        self.files, self.outlines = None, {}
        data = self.update.saved(self.name) if stamp else {}
        if confirmed(data):
            # Совпавшие строки берём из индекса исходников: копии для каждой базы не нужны.
            saved = data["files"]
            files = {path: digest if saved[path] == digest else saved[path]
                     for path, digest in current.items() if path in saved}
            files.update((path, saved[path]) for path in saved.keys() - files.keys())
            self.files = files
        self.stamp = stamp

    def recall(self, paths):
        """Take what the 1C index knows about descriptions that were changed before the first calculation."""
        paths = [path for path in paths if path not in self.outlines]
        if not paths:
            return
        index = self.update.saved(self.name).get("index")
        for path in paths:
            uid = index and index.descriptors.get(path)
            self.outlines[path] = outline(uid, index.children.get(uid, {})) if uid else None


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
        self.lists = {}
        self.snapshots = {}
        self.structure = None
        self.descriptions = {}
        self.worker = threading.Thread(target=in_workspace(self.run), name="base-status", daemon=True)
        self.worker.start()
        self.changed()

    def changed(self, project=None, updated=True):
        """Queue the bases that include the project. An unchanged index matters only to those already waiting."""
        with self.wake:
            apps = self.workspace.state["apps"]
            keys = {a["id"] for a in apps if project is None or project in a["updates"]}
            if not updated:
                keys &= self.calculating
            # Удалённую базу тоже ставим в очередь: перед расчётом prune() забудет её результат и список.
            gone = (self.results.keys() | self.calculating) - {a["id"] for a in apps}
            keys |= gone
            if self.stopped or not keys:
                return
            self.last = monotonic()
            if not self.dirty:
                self.first = self.last
            self.dirty |= keys
            if gone or not keys <= self.calculating:
                self.calculating |= keys
                self.revision += 1
            self.wake.notify()

    def view(self):
        with self.wake:
            return {"revision": self.revision, "bases": [
                dict(self.results.get(a["id"]) or {"state": "unknown", "mode": update_mode(a["base"]), "groups": []},
                     applicationId=a["id"], calculating=a["id"] in self.calculating)
                for a in self.workspace.state["apps"]]}

    def changes(self, key, project, version, kind, owner, offset, limit):
        """One page of the diagram. Pages of different calculations are never mixed."""
        with self.wake:
            found = self.lists.get(key, {}).get(project)
        if not found or found.version != version:
            return dict(outdated=True)
        return found.page(kind, owner, offset, limit)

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
        self.structure = StructureCache(self.workspace.runtime / "base-status")
        try:
            while keys := self.batch():
                self.prune()
                sources = {}
                for key in keys:
                    if self.stopped:
                        return
                    self.refresh(key, sources)
                self.learn(sources)
        finally:
            self.structure.close()

    def learn(self, sources):
        """Remember current descriptions before they change. A waiting calculation goes first, then this continues."""
        for project, settled in sources.items():
            if settled and settled[1] is not None:
                self.descriptions[project] = {path: digest for path, digest in settled[1].items() if described(path)}
        roots = {p["id"]: Path(p["path"]) for p in self.workspace.state["projects"]}
        count = 0
        for project, files in self.descriptions.items():
            for path, digest in files.items():
                if self.stopped or self.dirty:
                    self.structure.commit()
                    return
                if digest in self.structure.known or project not in roots:
                    continue
                try:
                    self.structure.read(roots[project], path, digest)
                except ValueError:
                    # Файл занят, повреждён или уже изменился. Следующий расчёт попробует снова.
                    continue
                count += 1
                if not count % 100:
                    self.structure.commit()
                    with self.wake:
                        self.wake.wait_for(lambda: self.stopped or self.dirty, 0.02)
        self.structure.commit()
        saved = [self.snapshots.get((app["id"], project)) for app in self.workspace.state["apps"]
                 for project in app["updates"]]
        if saved and all(item and (item.files is not None or not item.stamp) for item in saved):
            needed = {digest for files in self.descriptions.values() for digest in files.values()}
            for item in saved:
                needed.update(digest for path, digest in (item.files or {}).items() if described(path))
            self.structure.prune(needed)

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
        lists = {group["project"]: group.pop("changes") for group in groups if "changes" in group}
        result = dict(state=self.summary(groups), mode=update_mode(app["base"]), groups=groups,
                      counts={kind: sum(g["counts"][kind] for g in groups if "counts" in g)
                              for kind in ("added", "changed", "deleted", "restructure")},
                      calculatedAt=time())
        current = self.current(key, state, guard, groups, sources)
        with self.wake:
            if self.stopped or key in self.dirty:
                return
            if current:
                self.results[key], self.lists[key] = result, lists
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
            self.lists = {key: value for key, value in self.lists.items() if key in apps}
            self.calculating &= apps.keys()
        self.snapshots = {(key, project): value for (key, project), value in self.snapshots.items()
                          if project in apps.get(key, ())}
        targets = {project for updates in apps.values() for project in updates}
        self.descriptions = {key: value for key, value in self.descriptions.items() if key in targets}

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
        if any(g.get("reasonsTotal") for g in groups):
            return "restructure"
        if "changed" in states:
            return "pending"
        return "none" if states == {"none"} else "unknown"

    def compare(self, app, project, guard, hashes, state):
        group = dict(project=project["id"], state="unknown")
        if hashes is None:
            return dict(group, problem="failed")
        try:
            saved = self.snapshot(app, project, guard, hashes, state)
            if saved.files is None:
                return dict(group, problem="invalid" if saved.stamp else "missing")
            objects = changed_objects(saved.files, hashes)
            extension = project["kind"] == "extension"
            forecast = Forecast(self.structure, saved, hashes, Path(project["path"]), extension,
                                lambda: self.stopped or app["id"] in self.dirty)
            result = forecast.result(objects)
            if objects:
                changes = ChangeList(objects, saved.files, hashes, forecast, extension)
                result.update(changes=changes, version=changes.version, kinds=changes.kinds)
        except Exception as error:
            # Любая ошибка чтения оставляет состояние неизвестным. Поток нужен остальным базам.
            return dict(group, problem="failed", details=str(error))
        return dict(group, state="changed" if objects else "none", files=sum(map(len, objects.values())),
                    counts=dict(count_changes(objects, saved.files, hashes), restructure=len(forecast.objects)),
                    baselineAt=saved.stamp[1] / 1e9, **result)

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
