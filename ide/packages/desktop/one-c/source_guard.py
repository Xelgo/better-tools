"""Background verification and scoped source notifications for a single workspace."""

from language import localized, tr, current
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from queue import Empty, Queue
from uuid import uuid4

from process_log import ProcessLog
from reader_core import SOURCE_WATCH, core
from reader_processes import OperationStopped
from sources import METADATA_DIRS, inventory
from storage import checked, in_workspace, process_env
from sync_hashes import project_hashes, stamp_reader, verified_digest
from workspace_mcp import DEFAULT_HASH_THREADS, sources_changed


def watcher_command(rust=True):
    if sys.platform == "win32":
        if rust and os.getenv("BT_DISABLE_RUST") != "1" and SOURCE_WATCH.is_file():
            return [str(SOURCE_WATCH)]
        # For sources without a build and a blocked program. Remove it two releases after the Rust program, see #116.
        return [sys.executable, "-I", "-S", "-X", "utf8", str(Path(__file__).with_name("windows_source_watch.py"))]
    # The packages have no separate Node.js: their program works as one.
    node = os.environ.get("ONEC_NODE") or shutil.which("node")
    if node:
        return [node, str(Path(__file__).with_name("sourceGuard.mjs"))]


@dataclass
class Scan:
    key: str
    paths: set[str] | None
    marker: str | None = None
    language: str = field(default_factory=current.get)


class ProjectIndex:
    def __init__(self, project, stopped):
        self.project = project
        self.root = Path(project["path"])
        self.external = project["kind"] == "external"
        self.stopped = stopped
        self.native = False
        self.initialized = threading.Event()
        self.hashes = None
        self.modules = core.ModuleIndex() if hasattr(core, "ModuleIndex") else None
        self.reusable = False
        self.working = False
        self.version = 0

    def accepts(self, rel):
        parts = rel.split("/")
        if (any(not p or p.startswith(".") or "\\" in p or ":" in p for p in parts)
                or Path(rel).anchor):
            return False
        if self.external:
            return rel == self.root.name or parts[0] == self.root.stem
        return rel == "Configuration.xml" or parts[0].lower() in METADATA_DIRS

    def update(self, paths, activity, threads):
        """Only the worker mutates the in-memory map. Reconcile moved subtrees locally."""
        activity.step(tr("Обновление кеша изменённых файлов"))
        stamp = stamp_reader(self.root)
        files, removed, replaced = set(), set(), set()
        for rel in paths:
            activity.control.check()
            path = checked(self.root / rel)
            known = rel in self.hashes
            if not known:
                replaced.add(rel)
            if path.is_file():
                files.add(rel)
                continue
            if known:
                removed.add(rel)
            if path.is_dir():
                files.update(inventory(path, full_copy=True, prefix=rel + "/", stop=activity.control.stopped))
        # An indexed file has nothing below it. Everything below the other paths is found in one pass.
        if replaced:
            for name in self.hashes:
                end = name.rfind("/")
                while end > 0 and name[:end] not in replaced:
                    end = name.rfind("/", 0, end)
                if end > 0:
                    removed.add(name)
        for rel in removed:
            del self.hashes[rel]

        def read(rel):
            activity.control.check()
            return rel, verified_digest(str(self.root / rel), stamp, stop=activity.control.stopped)

        if files:
            with ThreadPoolExecutor(max_workers=threads) as pool:
                for count, (rel, (digest, info, _)) in enumerate(pool.map(localized(read), files), 1):
                    activity.files(count, len(files))
                    self.hashes[rel] = digest
                    if info is None:
                        self.reusable = False
        return (removed | files) - paths


class SourceGuard:
    def __init__(self, projects, folder, events, *, threads=DEFAULT_HASH_THREADS, on_hashes=None, workspace=None):
        self.threads = threads
        self.on_hashes = on_hashes
        self.workspace = workspace
        self.token = uuid4().hex
        self.stopped = threading.Event()
        self.folder = folder
        self.events = events
        self.projects = {p["id"]: ProjectIndex(p, self.stopped) for p in projects}
        self.lock = threading.Lock()
        self.revision = 0
        self.history = deque(maxlen=128)
        self.work = Queue()
        self.pending = {}
        self.requests = {}
        self.pipe_lock = threading.Lock()
        self.cache = None
        self.activity = None
        self.process = None
        self.worker = threading.Thread(target=in_workspace(localized(self.run)), name="source-index", daemon=True)
        self.listener = threading.Thread(target=in_workspace(localized(self.observe)), name="source-events", daemon=True)
        if projects:
            self.worker.start()
            self.listener.start()

    def cache_progress(self):
        with self.lock:
            return self.cache

    def stop_cache(self, token):
        with self.lock:
            if not self.activity or self.activity.control.token != token:
                return False
            self.activity.control.stop()
            self.cache = dict(self.cache, stopping=True)
            return True

    def _publish_cache(self, process):
        with self.lock:
            self.cache = dict(self.cache, process=process)

    def observe(self):
        try:
            command = watcher_command()
            if not command:
                return
            heard, reason = self.listen(command)
            fallback = watcher_command(rust=False)
            if not heard and fallback != command and not self.stopped.is_set():
                self.events.add("warning", "SHA-256", tr("Программа слежения не запустилась, работает запасная"), reason)
                _, reason = self.listen(fallback)
            raise OSError(reason)
        except (OSError, ValueError, KeyError) as error:
            if not self.stopped.is_set():
                self.events.add("warning", "SHA-256", tr("Наблюдение недоступно, включена периодическая сверка"), str(error))
        finally:
            if not self.stopped.is_set():
                for key, item in self.projects.items():
                    item.native = False
                    self.notify(key, None)

    def listen(self, command):
        """Handle messages until the watcher ends. Returns whether there were any and why it ended."""
        heard, proc = False, None
        try:
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, encoding="utf8",
                                  env=process_env(dict(os.environ, ELECTRON_RUN_AS_NODE="1")),
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
                self.process = proc
                try:
                    if self.stopped.is_set():
                        return heard, ""
                    roots = [{k: item.project[k] for k in ("id", "path", "kind")} for item in self.projects.values()]
                    proc.stdin.write(json.dumps(roots) + "\n")
                    proc.stdin.flush()
                    for line in proc.stdout:
                        if self.stopped.is_set():
                            break
                        message = json.loads(line)
                        heard = True
                        key = message["id"]
                        item = self.projects[key]
                        if message.get("ready"):
                            item.native = True
                            self.enqueue(key, None)
                        elif message.get("failed"):
                            item.native = False
                            self.notify(key, None)
                        elif "barrier" in message:
                            self.enqueue(key, None, message["barrier"])
                        else:
                            paths = message["paths"]
                            if paths is None:
                                self.notify(key, None)
                            else:
                                self.notify(key, {p for p in paths if item.accepts(p)})
                finally:
                    if not self.stopped.is_set():
                        # The output closes just before the process ends. Keep its own exit code.
                        with suppress(subprocess.TimeoutExpired):
                            proc.wait(1)
                    if proc.poll() is None:
                        proc.terminate()
        except OSError as error:
            if proc is None:
                return heard, str(error)
        return heard, tr("Код завершения: {returncode}", {'returncode': format(proc.returncode)})

    def publish(self, key, paths, *, from_cache=False):
        if paths is not None and not paths:
            return
        if self.workspace:
            sources_changed(self.workspace, self.workspace.dumps.get(key), paths)
        if from_cache and paths and len(paths) > 1024:
            paths = None
        with self.lock:
            self.revision += 1
            self.history.append((self.revision, key, paths))

    def notify(self, key, paths):
        if paths is not None and not paths:
            return
        self.publish(key, paths)
        self.enqueue(key, paths)

    def enqueue(self, key, paths, marker=None):
        with self.lock:
            # 同一项目只合并尚未开始的检查。快照标记封住前一批，不能跨标记合并。
            if marker:
                self.pending.pop(key, None)
                self.work.put(Scan(key, None, marker))
                return
            batch = self.pending.get(key)
            if batch is None:
                batch = Scan(key, None if paths is None else set(paths))
                self.pending[key] = batch
                self.work.put(batch)
            elif batch.paths is not None:
                if paths is not None:
                    batch.paths.update(paths)
                if paths is None or len(batch.paths) > 1024:
                    batch.paths = None

    def changes(self, after, token):
        with self.lock:
            reset = bool(token and token != self.token) or bool(self.history and after < self.history[0][0] - 1)
            paths, roots = set(), set()
            for revision, key, changed in self.history:
                if revision <= after:
                    continue
                if changed is None:
                    roots.add(key)
                else:
                    prefix = "" if key == "main" else "@" + key + "/"
                    paths.update(prefix + p for p in changed)
            return {"token": self.token, "revision": self.revision, "reset": reset, "roots": sorted(roots),
                    "cacheRunning": self.activity is not None, "paths": sorted(paths),
                    "polling": any(not item.native for item in self.projects.values())}

    def version(self, key):
        item = self.projects.get(key)
        return item.version if item else None

    def settled(self, project):
        """Current version and hashes without a barrier, or None while the index is being updated.

        The hashes are None after a failed check. An event still on its way changes the version later.
        """
        item = self.projects.get(project["id"])
        with self.lock:
            if (not item or item.project["path"] != project["path"] or self.stopped.is_set() or item.working
                    or project["id"] in self.pending or not item.initialized.is_set()):
                return None
            # Пока working снят под этой блокировкой, рабочий поток не меняет словарь.
            return item.version, item.hashes.copy() if item.hashes is not None else None

    def snapshot(self, project, control=None):
        item = self.projects.get(project["id"])
        if not item or item.external or item.project["path"] != project["path"] or self.stopped.is_set():
            return None
        # 只等待工作线程的初始校验，避免更新命令同时启动第二次全量计算。
        if item.native and not item.initialized.is_set():
            while not item.initialized.wait(0.05 if control else None):
                control.check()
        # FSEvents reports changes with a delay, so on macOS a barrier can overtake a write made before it.
        if sys.platform == "darwin" or not item.native or not item.reusable or self.stopped.is_set():
            return None
        # Synchronize with the native watcher over its pipe without touching the project.
        done = threading.Event()
        result = []
        token = uuid4().hex
        with self.lock:
            self.requests[token] = (done, result)
        try:
            with self.pipe_lock:
                process = self.process
                if not process or process.poll() is not None:
                    return None
                process.stdin.write(json.dumps(dict(id=project["id"], barrier=token)) + "\n")
                process.stdin.flush()
            deadline = time.monotonic() + 2
            while not done.wait(0.05):
                if control:
                    control.check()
                if time.monotonic() >= deadline:
                    return None
            if item.native and not self.stopped.is_set():
                return result[0]
        except (OSError, ValueError):
            return None
        finally:
            with self.lock:
                self.requests.pop(token, None)

    def run(self):
        next_scan = time.monotonic() + 15
        while not self.stopped.is_set():
            if time.monotonic() >= next_scan:
                for key, item in self.projects.items():
                    if not item.native and not item.external:
                        self.enqueue(key, None)
                next_scan = time.monotonic() + 15
            try:
                batch = self.work.get(timeout=max(0, next_scan - time.monotonic()))
            except Empty:
                continue
            if batch is None or self.stopped.is_set():
                return
            key = batch.key
            item = self.projects[key]
            with self.lock:
                paths, marker = batch.paths, batch.marker
                if self.pending.get(key) is batch:
                    del self.pending[key]
                item.working = not item.external and not marker
            if item.external:
                item.initialized.set()
                continue
            if marker:
                with self.lock:
                    request = self.requests.pop(marker, None)
                if request:
                    done, result = request
                    result.append(item.hashes.copy() if item.reusable and item.hashes is not None else None)
                    done.set()
                continue
            token = current.set(batch.language)
            title = tr("Кеш · {value}", {'value': item.project["label"]})
            activity = ProcessLog(self._publish_cache, title, 1)
            with self.lock:
                if self.stopped.is_set():
                    return
                self.activity = activity
                self.cache = {"chainId": activity.control.token, "cache": True, "state": "running",
                              "message": title, "process": activity.snapshot()}
            outcome = "done"
            updated = True
            try:
                if paths and item.hashes is not None:
                    nested = item.update(paths, activity, self.threads)
                    activity.control.commit()
                    if nested:
                        self.publish(key, nested, from_cache=True)
                    continue
                item.reusable = False
                previous, observed = item.hashes, item.native
                hashes = project_hashes(item.project, self.folder, activity, threads=self.threads, background=item)
                activity.control.commit()
                item.hashes = hashes
                updated = previous != hashes
                if previous is not None and previous != item.hashes:
                    changed = previous.keys() ^ item.hashes.keys()
                    changed.update(p for p, value in previous.items() if item.hashes.get(p) != value)
                    self.publish(key, changed, from_cache=True)
                elif previous is None and not observed and self.workspace:
                    # Nobody watched before these hashes, so a change made meanwhile has no other trace.
                    sources_changed(self.workspace, self.workspace.dumps.get(key), None)
            except (OSError, ValueError, RuntimeError, OperationStopped) as error:
                item.hashes = None
                item.reusable = False
                outcome = "cancelled" if activity.control.stopped.is_set() else "error"
                if outcome == "error" and not self.stopped.is_set():
                    self.events.add("warning", "SHA-256", tr("Не удалось проверить файлы проекта"), str(error))
            finally:
                with self.lock:
                    self.activity = None
                    if outcome == "done":
                        self.cache = None
                    else:
                        message = tr("Расчёт кеша остановлен") if outcome == "cancelled" else tr("Не удалось проверить файлы проекта")
                        self.cache = dict(self.cache, state=outcome, process=activity.finish(outcome),
                                          stopping=False, message=message)
                    item.working = False
                    item.version += updated
                item.initialized.set()
                if self.on_hashes:
                    self.on_hashes(key, updated)
                current.reset(token)

    def close(self):
        self.stopped.set()
        with self.lock:
            if self.activity:
                self.activity.control.stopped.set()
        for item in self.projects.values():
            item.initialized.set()
        self.work.put(None)
        proc = self.process
        if proc and proc.poll() is None:
            proc.terminate()
        for thread in (self.listener, self.worker):
            if thread.is_alive():
                thread.join(timeout=2)
