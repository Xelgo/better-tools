"""The panel and headless scans publish to the same per-language-server inventory."""
from bisect import bisect_right
from collections import Counter, OrderedDict, deque
from concurrent.futures import FIRST_COMPLETED, Future, wait
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import islice
import json
from pathlib import Path
import threading
import time
from typing import NamedTuple
from uuid import uuid4
import zlib

import bsl_reload
from language import localized, tr
from storage import in_workspace

LEVELS = ("error", "warning", "info", "hint")
BLOCK = 128
IDLE = 300


def file_stamp(path):
    info = path.stat()
    return info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def stamp(path):
    try:
        return file_stamp(path)
    except OSError:
        return None


def position(item):
    start = item["range"]["start"]
    return start["line"], start["character"]


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def width(data):
    return len(compact(data))


def unpack(block):
    return json.loads(zlib.decompress(block))


@dataclass(slots=True)
class Report:
    stamp: tuple
    source: str
    blocks: tuple
    scan: int
    revision: str
    unchecked_names: bool | None = False


class Inventory(NamedTuple):
    files: dict
    metadata: dict
    head: tuple
    dependencies: dict


def branch(root):
    from git_command import worktree_root
    try:
        top = worktree_root(root)
    except ValueError:
        return None
    directory = top / ".git"
    if directory.is_file():
        directory = top / directory.read_text(encoding="utf8").removeprefix("gitdir: ").rstrip()
    return stamp(directory / "HEAD")


def inventory(server, nested):
    from bsl_service import _candidates
    dump = server.dump
    support = dump.support
    if support.error or support.locked:
        raise ValueError(tr("Проверка отключена правилами поддержки"))
    files, metadata, dependencies = {}, {}, {}
    roots = [dump, *server.dependencies]
    if server.base_dump:
        roots.append(server.base_dump)
    heads = []
    for source in roots:
        root = source.source_root
        if not root.is_dir() or root.resolve() != root:
            raise ValueError(tr("Каталог проекта недоступен"))
        heads.append(branch(root))
        skip = set(nested) | support.locked_folders(root) if source is dump else {str(dump.source_root)}
        for candidate in _candidates(root, skip, False, metadata=True):
            path = Path(candidate)
            if source is dump and path.suffix.lower() == ".bsl":
                rel = path.relative_to(dump.root).as_posix()
                if dump.permission(rel, support=support)[0]:
                    files[rel] = file_stamp(path)
            elif path.suffix.lower() == ".bsl":
                dependencies[path] = file_stamp(path)
            elif path.parent != root or path.name.lower() != "configdumpinfo.xml":
                metadata[path] = file_stamp(path)
    if dump.external:
        path = dump.path(dump.external)
        metadata[path] = file_stamp(path)
    return Inventory(dict(sorted(files.items())), metadata, tuple(heads), dependencies)


def selection(dump, filters, paths):
    from mcp_search import Filters
    selector = Filters(filters)
    selected = selector.selector(dump)
    matches = [path for path in paths if selected(path)]
    if hint := selector.hint(filters):
        raise ValueError(hint)
    return matches


def pack(items, draft):
    # Keep the original panel fields for a concurrent disk request, never a draft message.
    ordered = sorted(items, key=position)
    for index in range(0, len(ordered), BLOCK):
        chunk = ordered[index:index + BLOCK]
        if draft:
            chunk = [dict(range=item["range"], code=item.get("code"), severity=item.get("severity"),
                          message=None) for item in chunk]
        yield zlib.compress(compact(chunk).encode(), 1)


def severity(item):
    level = item.get("severity")
    return LEVELS[level - 1] if level in (1, 2, 3, 4) else "error"


class Snapshot:
    """One prefix count per matching block. Pages keep references, not copies of the rows."""

    def __init__(self, dump, reports, filters, revision=0, retired=0, *, files=None):
        self.filters = filters
        self.revision, self.retired = revision, retired
        self.compile = set(filters.get("compileCodes", ()))
        self.text = filters.get("text", "").casefold()
        self.blocks = []
        self.ends = []
        counts = dict.fromkeys(LEVELS, 0)
        codes = Counter()
        total = 0
        matches = selection(dump, filters, files if files is not None else reports)
        name_checks = 0
        for path in matches:
            if path not in reports:
                continue
            report = reports[path]
            name_checks += report.unchecked_names
            for block in report.blocks:
                before = total
                for _, level, code in self.matches(block):
                    counts[level] += 1
                    codes[code] += 1
                    total += 1
                if total > before:
                    self.ends.append(total)
                    self.blocks.append((path, report.source, block))
        self.summary = dict(total=total, bySeverity=counts, byCode={}, checkedModules=len(reports),
                            nameCheckModules=name_checks,
                            matchedModules=len(matches), matchedComplete=all(p in reports for p in matches),
                            uncheckedModules=0, draftModules=sum(r.source == "draft" for r in reports.values()))
        budget = 9000
        for code, count in codes.most_common(1000):
            budget -= width(code) + 12
            if budget < 0:
                break
            self.summary["byCode"][code] = count
        if len(codes) > len(self.summary["byCode"]):
            self.summary["omittedCodes"] = len(codes) - len(self.summary["byCode"])

    def matches(self, block):
        for item in unpack(block):
            level = severity(item)
            code = str(item["code"]) if item.get("code") is not None else ""
            if self.filters.get("important") and not (
                    level in ("error", "warning") or level == "info" and code in self.compile):
                continue
            if level != self.filters.get("severity", level) or code != self.filters.get("code", code):
                continue
            if self.text and self.text not in (item["message"] or "").casefold():
                continue
            yield item, level, code

    def page(self, body, token, state):
        result = dict(self.summary, state=state, snapshot=token)
        if body.get("summaryOnly"):
            return result
        offset = body.get("offset", 0)
        index = bisect_right(self.ends, offset)
        skip = offset - (self.ends[index - 1] if index else 0)
        rows = []
        budget = 19500 - width(result)
        for number in range(index, len(self.blocks)):
            path, source, block = self.blocks[number]
            for item, level, code in islice(self.matches(block), skip, None):
                line, column = position(item)
                row = dict(modulePath=path, source=source, severity=level, code=code, message=item["message"],
                           line=line + 1, column=column + 1)
                for key, size in (("message", 2000), ("code", 256)):
                    if len(row[key] or "") > size:
                        row[key], row["truncated"] = row[key][:size], True
                budget -= width(row) + 1
                if budget < 0 and rows:
                    break
                if budget < 0:
                    row.update(message=None, truncated=True)
                rows.append(row)
                if len(rows) >= body.get("limit", 100):
                    break
            if budget < 0 or len(rows) >= body.get("limit", 100):
                break
            skip = 0
        end = offset + len(rows)
        return dict(result, diagnostics=rows, shown=len(rows), nextOffset=end if end < result["total"] else None)


class YieldCheck(TimeoutError):
    """Cancel an in-flight pull without recording a module failure."""


class BackgroundCheck:
    preview = None
    timeout = 60

    def __init__(self, scan):
        self.scan = scan
        self.cancel = Future()

    def remaining(self):
        if self.cancel.done():
            raise YieldCheck

    def result(self, future):
        until = time.monotonic() + self.timeout
        while not future.done():
            self.remaining()
            timeout = min(until, self.scan.deadline) - time.monotonic()
            if timeout <= 0:
                if self.scan.deadline <= until:
                    raise YieldCheck
                raise TimeoutError
            wait([future, self.cancel], timeout=timeout, return_when=FIRST_COMPLETED)
        self.remaining()
        return future.result(0)


class ProjectProblems:
    def __init__(self, server, nested=()):
        self.server = server
        self.nested = nested
        self.started = threading.Event()
        self.lock = threading.Lock()
        self.readers = threading.Lock()
        self.worker = None
        self.scan = 0
        self.reports = {}
        self.tickets = {}
        self.inventory = None
        self.disappeared = set()
        self.panel_head = None
        self.snapshots = OrderedDict()
        self.revision = 0
        self.retired = 0
        self.progress = {}
        self.failure = None
        self.failed = {}
        self.halted = None
        self.metadata = bsl_reload.Metadata(server)
        self.external_modules = set()
        self.drafts = {}
        self.restore = set()
        self.preferred = set()
        self.scanning = False
        self.active = None
        self.foreground = 0
        self.deadline = 0
        self.token = None

    def interrupt(self):
        if self.active and not self.active.cancel.done():
            self.active.cancel.set_result(None)

    @contextmanager
    def priority(self):
        gate = self.server.buffer_gate
        with gate:
            self.foreground += 1
            self.interrupt()
        try:
            yield
        finally:
            with gate:
                self.foreground -= 1
                gate.notify_all()

    def available(self):
        server = self.server
        return not (self.foreground or server.buffer_users or server.cancel_baseline or
                    any(d.editors or d.checks for d in server.documents.values()))

    def background(self, body):
        gate = self.server.buffer_gate
        interruptions = 0
        while True:
            with gate:
                while not self.available():
                    gate.wait(self.remaining())
                self.remaining()
                if self.metadata.dirty:
                    raise InterruptedError
                self.active = BackgroundCheck(self)
            try:
                return self.server.assist(body, background=True)
            except YieldCheck:
                interruptions += 1
                if body["action"] == "checkFile" and interruptions == 2:
                    raise
            finally:
                with gate:
                    self.active = None

    def remaining(self):
        seconds = self.deadline - time.monotonic()
        if seconds <= 0 or self.halted or self.server.state not in ("ready", "starting") or self.server.skip_checks:
            raise InterruptedError
        return seconds

    def stop(self, token=None):
        if self.server.closed:
            self.metadata.finished.set()
            self.metadata.changed.set()
        with self.lock:
            if not self.worker or token is not None and token != self.token:
                return False
            self.halted = "cancelled"
        with self.server.buffer_gate:
            self.interrupt()
            self.server.buffer_gate.notify_all()
        return True

    def reset(self):
        with self.lock:
            self.clear_reports()
            self.snapshots.clear()
            self.revision += 1
            self.retired = 0
            self.failure = None

    def clear_reports(self):
        self.reports.clear()
        self.failed.clear()
        self.tickets.clear()

    def metadata_changed(self, paths=()):
        # Watcher echoes of a service write can arrive even after its reload.
        stamps = {path: stamp(path) for path in paths}
        with self.lock:
            if not self.metadata.mark(stamps):
                return
        with self.server.buffer_gate:
            self.interrupt()
            self.server.buffer_gate.notify_all()

    def reopen(self):
        server = self.server
        for rel, text in self.drafts.copy().items():
            path = server.dump.path(rel)
            if not path.is_file():
                continue
            root = server.external_root or server.dump.root
            server._sync((root / rel).as_uri(), text)
            self.restore.add(rel)

    def forget(self, path):
        self.tickets.pop(path, None)
        if self.failed.pop(path, None):
            self.revision += 1
        report = self.reports.pop(path, None)
        if report:
            self.revision += 1
            self.retired += sum(map(len, report.blocks))
            # Bound history even when a whole project is replaced between pages.
            for token, snapshot in list(self.snapshots.items()):
                if self.retired - snapshot.retired > 16 * 1024**2:
                    del self.snapshots[token]

    def invalidate(self, paths):
        with self.lock:
            for path in paths:
                self.forget(path)

    def first_absence(self, rel):
        # Keep the old file stamp so the next scan can invalidate callers.
        with self.lock:
            if not self.inventory or rel not in self.inventory.files or rel in self.disappeared:
                return False
            self.disappeared.add(rel)
            return True

    def begin(self, rel, path):
        with self.lock:
            self.forget(rel)
            self.tickets[rel] = ticket = object()
        return rel, path, stamp(path), ticket

    def publish(self, ticket, result, *, text=None, scan=0):
        from bsl_documents import unchecked_names
        rel, path, before, key = ticket
        if before is None or "items" not in result:
            return
        draft = False
        if text is not None:
            try:
                draft = path.read_text("utf-8-sig") != text.replace("\r\n", "\n").replace("\r", "\n")
            except (OSError, UnicodeError):
                return
        if stamp(path) != before:
            return
        report = Report(before, "draft" if draft else "saved", tuple(pack(result["items"], draft)),
                        scan, result.get("revision"), unchecked_names(self.server, rel) if scan else None)
        with self.lock:
            if self.tickets.get(rel) is key:
                self.tickets.pop(rel)
                self.reports[rel] = report
                self.revision += 1

    def panel_scan(self):
        if self.inventory is None and self.panel_head is None:
            try:
                self.panel_head = (branch(self.server.dump.source_root),)
            except OSError:
                pass
        with self.lock:
            return self.scan if self.worker else self.scan + 1

    def observe(self, current):
        xml = current.metadata
        changed = {}
        if self.inventory is None:
            changed = {p: s for p, s in xml.items() if max(s[2:]) > self.metadata.since}
        elif self.inventory.metadata != xml:
            old = self.inventory.metadata
            changed = {p: xml.get(p) for p in old.keys() | xml.keys() if old.get(p) != xml.get(p)}
        if changed:
            self.metadata.mark(changed)
        self.metadata.requested = self.metadata.dirty

    def prepare(self):
        # Only a saved-file request can promote a notification to a reload here.
        with self.lock:
            if not self.metadata.dirty:
                return None
            if not self.worker and self.failure and self.failure.get("reason") == "metadataReloadFailed":
                failure, self.failure = self.failure, None
                return failure
            self.metadata.requested = True
            if not self.worker:
                self.deadline = time.monotonic() + IDLE
                self.launch(None, self.nested, False)
            return reloading()

    def reload(self, current, nested):
        while self.metadata.requested:
            self.metadata.changed.clear()
            if self.server.closed:
                raise InterruptedError
            if self.metadata.changed.wait(bsl_reload.QUIET):
                if current is not None:
                    current = inventory(self.server, nested)
                continue
            stable = inventory(self.server, nested) if current is not None else None
            if stable and (stable.metadata != current.metadata or self.metadata.changed.is_set()):
                current = stable
                continue
            since = time.time_ns()
            try:
                self.metadata.reload()
            except InterruptedError:
                raise
            except (RuntimeError, ValueError, OSError):
                with self.lock:
                    self.failure = dict(state="failed", reason="metadataReloadFailed")
                raise InterruptedError from None
            current = inventory(self.server, nested) if stable else None
            with self.lock:
                if self.metadata.changed.is_set() or stable and current.metadata != stable.metadata:
                    continue
                self.clear_reports()
                self.restore = set(self.drafts)
                self.revision += 1
                self.failure = None
                if self.inventory:
                    if current:
                        self.inventory = self.inventory._replace(metadata=current.metadata)
                    else:
                        # Advance only the XML baseline. Keep BSL stamps for caller invalidation.
                        for path, value in self.metadata.pending.items():
                            if value is None:
                                self.inventory.metadata.pop(path, None)
                            else:
                                self.inventory.metadata[path] = value
                self.metadata.loaded(since, current)
        return current

    def disk(self, uri, body, path, background):
        # Under the document lock, recheck what the other consumer just published.
        rel = body["path"]
        with self.lock:
            report = self.reports.get(rel)
            scan = self.scan
        if report and report.stamp == stamp(path):
            if background:
                return dict(cached=True)
            first = body.get("scanId")
            if type(first) is int and 0 < first <= report.scan and uri not in self.server.versions:
                return dict(items=[item for block in report.blocks for item in unpack(block)],
                            revision=report.revision, platform=self.server.platform)
        if background and rel in self.restore and rel in self.drafts:
            text = self.drafts[rel]
            ticket = self.begin(rel, path)
            if not self.server.skip_analyzer:
                self.server._sync(uri, text, force=True)
            result = self.server._diagnose(uri, rel, text, self.active)
            self.publish(ticket, result, text=text)
            self.restore.discard(rel)
            return result
        if uri in self.server.versions:
            return dict(open=True)
        ticket = self.begin(rel, path)
        result = self.server._check_file(uri, rel, path, background=self.active if background else None)
        self.publish(ticket, result, scan=scan if background else 0)
        return result

    def pending(self, files):
        return [p for p, s in files.items() if p not in self.reports or self.reports[p].stamp != s]

    def changes(self, current):
        files = current.files
        with self.lock:
            previous = self.inventory
            before = previous.files if previous else {p: r.stamp for p, r in self.reports.items()}
            changed = set()
            if before or previous:
                changed = {p for p in before.keys() | files.keys() if before.get(p) != files.get(p)}
            dependencies = previous.dependencies if previous else {}
            checkout = (previous.head != current.head if previous else
                        self.panel_head is not None and self.panel_head != current.head[:1])
            if checkout or previous and dependencies != current.dependencies:
                # A checkout can replace callers and callees together, including their saved signatures.
                for path in self.reports.keys() | self.tickets.keys():
                    self.forget(path)
        affected = set()
        if previous and dependencies != current.dependencies and not self.server.skip_analyzer:
            events = [dict(uri=p.as_uri(), type=3 if p not in current.dependencies else 2 if p in dependencies else 1)
                      for p in dependencies.keys() | current.dependencies.keys()
                      if dependencies.get(p) != current.dependencies.get(p)]
            self.server._send(method="workspace/didChangeWatchedFiles", params=dict(changes=events))
            affected.update(files)
        if self.server.external_root:
            self.server._refresh_external()
        for rel in sorted(changed):
            self.remaining()
            if rel not in files and (self.server.dump.root / rel).exists():
                continue  # No longer in scope (support rules or another project).
            try:
                reply = self.background(dict(action="dependents", path=rel, created=rel not in before))
                affected.update(reply["paths"])
            except InterruptedError:
                raise
            except (OSError, ValueError):
                # Without a readable interface the set of affected callers is unknown.
                affected.update(files)
        if affected:
            # The VFS queues notifications. Discard even panel reports produced in that window.
            if not self.server.skip_analyzer:
                self.server.callers.stopped.wait(1)
            self.invalidate(affected)
        with self.lock:
            if self.inventory != current:
                self.revision += 1
            self.inventory = current
            self.disappeared.clear()
            for rel in (self.reports.keys() | self.failed.keys()) - files.keys():
                self.forget(rel)
            for rel, (failed_stamp, _) in list(self.failed.items()):
                if failed_stamp != files[rel]:
                    self.forget(rel)
            missing = self.pending(files)
            self.progress = progress(len(files), len(missing))
            return sorted((p for p in missing if p not in self.failed), key=lambda p: p not in changed)

    def check(self, rel):
        try:
            body = dict(action="checkFile", path=rel)
            try:
                result = self.background(body)
            except RuntimeError as exc:
                if getattr(exc, "code", None) not in (-32801, -32800):
                    raise
                result = self.background(body)
        except (InterruptedError, YieldCheck):
            raise
        except TimeoutError:
            return "timeout"
        except UnicodeError:
            return "encoding"
        except FileNotFoundError:
            raise
        except OSError:
            return "unreadable"
        except (ValueError, RuntimeError, KeyError, TypeError):
            return "diagnostics"
        if result.get("open"):
            return "open"
        if "items" not in result and not result.get("cached"):
            return "diagnostics"

    def refresh(self, current, nested):
        try:
            with self.server.buffer_gate:
                while self.server.state == "starting":
                    self.server.buffer_gate.wait(self.remaining())
            if self.server.state != "ready" or not self.server.diagnostics:
                return
            current = self.reload(current, nested)
            if not self.scanning:
                return
            if current is None:
                current = inventory(self.server, nested)
                with self.lock:
                    self.observe(current)
                current = self.reload(current, nested)
            self.remaining()
            files = current.files
            todo = deque(self.changes(current))
            preferred = None
            timeouts = 0
            while todo:
                if preferred is not self.preferred:
                    preferred = self.preferred
                    todo = deque(sorted(todo, key=lambda p: p not in preferred))
                rel = todo.popleft()
                try:
                    reason = self.check(rel)
                except YieldCheck:
                    todo.append(rel)
                    continue
                with self.lock:
                    if rel in self.reports and self.reports[rel].stamp == files[rel]:
                        self.progress["checkedModules"] += 1
                        self.progress["uncheckedModules"] -= 1
                    elif stamp(self.server.dump.root / rel) is None:
                        self.failure = inputs_changed()
                        return
                    elif reason:
                        self.failed[rel] = files[rel], reason
                        self.revision += 1
                    timeouts = timeouts + 1 if reason == "timeout" else 0
                    if timeouts >= 3:
                        self.halted = "timeouts"
                        return
            with self.lock:
                missing = self.pending(files)
                stale = [p for p in missing if p not in self.failed]
                if stale and not self.metadata.dirty:
                    self.failure = dict(inputs_changed(), **progress(len(files), len(missing)),
                                        staleCount=len(stale), staleModules=sample(stale))
        except InterruptedError:
            pass  # User stop, idle deadline or shutdown. Keep published reports for the next scan.
        except OSError as exc:
            with self.lock:
                self.failure = input_error(exc)
        except Exception:
            # Do not put analyzer errors containing source text into an agent response.
            with self.lock:
                self.failure = dict(state="failed", **self.progress)
        finally:
            with self.lock:
                self.worker = None
                if (self.metadata.requested and not self.failure and not self.server.closed
                        and self.server.state == "ready" and self.server.diagnostics):
                    self.launch(None, nested, self.scanning)

    def launch(self, current, nested, scanning):
        self.scanning = scanning
        if current:
            files = current.files
            left = len(files) if self.metadata.dirty else len(self.pending(files))
            self.progress = progress(len(files), left)
        else:
            self.progress = progress(None, None)
        self.scan += 1
        self.token = uuid4().hex
        self.start_time = time.time()
        self.worker = threading.Thread(target=in_workspace(localized(self.refresh)), args=(current, nested),
                                       daemon=True)
        self.worker.start()

    def request(self, body, nested):
        filters = {k: body[k] for k in ("objects", "modulePath", "severity", "code", "important",
                                        "compileCodes", "text") if k in body}
        with self.readers:
            result = self.read(body, nested, filters)
            if result.get("reason") == "reportsChanged" and result.get("uncheckedModules") == 0:
                return self.read(body, nested, filters)
            return result

    def read(self, body, nested, filters):
        status = self.server.status()
        if self.server.skip_checks:
            return dict(state="disabled")
        if status["state"] not in ("ready", "starting"):
            return dict(state=status["state"], reason=status["reason"])
        if status["state"] == "ready" and not status["diagnostics"]:
            return dict(state="unsupported")
        self.deadline = time.monotonic() + IDLE
        token = body.get("snapshot")
        if token or body.get("offset"):
            with self.lock:
                snapshot = self.snapshots.get(token)
                if not snapshot or snapshot.filters != filters:
                    return dict(state="expired")
                self.snapshots.move_to_end(token)
            return snapshot.page(body, token, "snapshot")
        with self.lock:
            if not self.worker and self.failure:
                failure, self.failure = self.failure, None
                return failure
        try:
            current = inventory(self.server, nested)
        except OSError as exc:
            return input_error(exc)
        except ValueError:
            return dict(state="failed", **progress(None, None))
        files = current.files
        preferred = set(selection(self.server.dump, filters, files)) if "objects" in filters or "modulePath" in filters else set()
        with self.lock:
            self.observe(current)
            running = bool(self.worker)
            if not running or preferred and preferred != self.preferred:
                self.preferred = preferred
            if running:
                self.scanning = True
                if self.metadata.dirty or self.inventory != current or status["state"] == "starting":
                    return self.running(status)
            if not running and body.get("retry") is True:
                self.halted = None
                self.failed.clear()
                self.revision += 1
            if self.halted == "cancelled":
                return dict(state="cancelled", **self.progress)
            missing = self.pending(files)
            if (current != self.inventory or self.metadata.dirty) and self.halted:
                self.halted = None
            if not running and not self.halted and (status["state"] == "starting" or self.metadata.dirty or current != self.inventory or
                                                    any(p not in self.failed for p in missing)):
                self.launch(current, nested, True)
                return self.running(status)
            revision, retired = self.revision, self.retired
            cached = next(((key, item) for key, item in reversed(self.snapshots.items())
                           if item.revision == revision and item.filters == filters), None)
            if cached:
                token, snapshot = cached
                self.snapshots.move_to_end(token)
            else:
                reports = {p: self.reports[p] for p in files if p in self.reports and self.reports[p].stamp == files[p]}
                failures = [(p, self.failed[p][1]) for p in missing if p in self.failed]
                halted = self.halted
        state = "running" if running else "partial" if missing else "checked"
        if cached:
            return snapshot.page(body, token, state)
        # Only MCP needs this count. Never parse Form.xml on the editor or panel thread.
        from bsl_documents import unchecked_names
        for rel, report in reports.items():
            if report.unchecked_names is None:
                report.unchecked_names = unchecked_names(self.server, rel)
        snapshot = Snapshot(self.server.dump, reports, filters, -1 if running else revision, retired, files=files)
        try:
            verified = inventory(self.server, nested)
            if current != verified:
                with self.lock:
                    self.observe(verified)
                return inputs_changed()
        except OSError as exc:
            return input_error(exc)
        except ValueError:
            return dict(state="failed", **progress(None, None))
        if missing:
            details = dict(failedCount=len(failures), failedModules=sample(
                dict(modulePath=p, reason=reason) for p, reason in failures), uncheckedModules=len(missing))
            if halted:
                details["reason"] = halted
            if not reports:
                if running:
                    return dict(state="running", **progress(len(files), len(missing)))
                return dict(state="failed", checkedModules=0, **details)
            snapshot.summary.update(details)
        token = uuid4().hex
        with self.lock:
            if self.metadata.changed.is_set():
                return inputs_changed()
            if self.metadata.dirty:
                return self.running(status)
            if (not running and self.revision != revision) or self.server.state != "ready":
                return dict(state="stale", reason="reportsChanged", **progress(len(files), len(self.pending(files))))
            self.snapshots[token] = snapshot
            while len(self.snapshots) > 8:
                self.snapshots.popitem(last=False)
        return snapshot.page(body, token, state)

    def process(self, project):
        with self.lock:
            if not self.worker:
                return None
            done, left = self.progress["checkedModules"], self.progress["uncheckedModules"]
            started, token = self.start_time, self.token
        total = done + left if left is not None else 0
        message = tr("Проверено {done} из {total}", dict(done=done, total=total)) if total else tr("Поиск модулей")
        return dict(chainId="bsl-mcp-" + project["id"], operation=project["label"], bsl=True, state="running",
                    message=message, process=dict(title=tr("BSL · Проверка проекта через MCP"), modules=True,
                    stopToken=token, done=done, total=total, started=started,
                    steps=[dict(title=message, started=started, state="running")]))

    def running(self, status):
        if self.metadata.dirty:
            left = self.progress.get("uncheckedModules")
            return dict(**reloading(), checkedModules=0,
                        uncheckedModules=None if left is None else left + self.progress["checkedModules"])
        if status["state"] == "starting":
            return dict(state="starting", reason=status["reason"], **self.progress)
        return dict(state="running", **self.progress)


def reloading():
    return dict(state="running", reason="metadataReload", retryAfterSeconds=2,
                message=tr("BSL Analyzer обновляет метаданные. Повторите проверку."))


def input_error(error):
    if isinstance(error, PermissionError):
        return dict(state="failed", reason="permissionDenied", **progress(None, None))
    return inputs_changed()


def inputs_changed():
    return dict(state="stale", reason="inputsChanged", retryAfterSeconds=2, **progress(None, None),
                message=tr("Файлы проекта меняются. Повторите проверку через две секунды."))


def progress(total, unchecked):
    return dict(checkedModules=total - unchecked if total is not None else 0, uncheckedModules=unchecked)


def sample(paths):
    result = []
    budget = 4000
    for path in paths:
        budget -= width(path) + 1
        if budget < 0:
            break
        result.append(path)
    return result
