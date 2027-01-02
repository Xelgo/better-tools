"""The panel and headless scans publish to the same per-language-server inventory."""
from bisect import bisect_right
from collections import Counter, OrderedDict
from concurrent.futures import FIRST_COMPLETED, Future, wait
from contextlib import contextmanager
from itertools import islice
import json
from pathlib import Path
import threading
import time
from typing import NamedTuple
from uuid import uuid4
import zlib

from language import localized, tr
from storage import in_workspace

LEVELS = ("error", "warning", "info", "hint")
BLOCK = 128
IDLE = 300


def stamp(path):
    try:
        info = path.stat()
        return info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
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


class Report(NamedTuple):
    stamp: tuple
    source: str
    blocks: tuple
    scan: int
    revision: str


class Inventory(NamedTuple):
    files: dict
    metadata: dict
    head: tuple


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
    files, metadata = {}, {}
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
                    files[rel] = stamp(path)
            else:
                metadata[path] = stamp(path)
    if dump.external:
        path = dump.path(dump.external)
        metadata[path] = stamp(path)
    if None in files.values() or None in metadata.values():
        raise OSError
    return Inventory(dict(sorted(files.items())), metadata, tuple(heads))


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
        from mcp_search import Filters

        self.filters = filters
        self.revision, self.retired = revision, retired
        self.compile = set(filters.get("compileCodes", ()))
        self.text = filters.get("text", "").casefold()
        selector = Filters(filters)
        selected = selector.selector(dump)
        self.blocks = []
        self.ends = []
        counts = dict.fromkeys(LEVELS, 0)
        codes = Counter()
        total = 0
        matched = 0
        for path in files if files is not None else reports:
            if not selected(path):
                continue
            matched += 1
            if path not in reports:
                continue
            report = reports[path]
            for block in report.blocks:
                before = total
                for _, level, code in self.matches(block):
                    counts[level] += 1
                    codes[code] += 1
                    total += 1
                if total > before:
                    self.ends.append(total)
                    self.blocks.append((path, report.source, block))
        if hint := selector.hint(filters):
            raise ValueError(hint)
        self.summary = dict(total=total, bySeverity=counts, byCode={}, checkedModules=len(reports), matchedModules=matched,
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
        self.snapshots = OrderedDict()
        self.revision = 0
        self.retired = 0
        self.progress = {}
        self.failure = None
        self.failed = {}
        self.halted = None
        self.stale = False
        self.active = None
        self.foreground = 0
        self.deadline = 0
        self.token = None

    def prime(self):
        # Capture inputs before the analyzer loads the project, even if only the panel is open.
        try:
            initial = inventory(self.server, self.nested)
        except (OSError, ValueError):
            self.stale = True
            return
        with self.lock:
            if self.inventory is None:
                self.inventory = initial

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
        while True:
            with gate:
                while not self.available():
                    gate.wait(self.remaining())
                self.remaining()
                self.active = BackgroundCheck(self)
            try:
                return self.server.assist(body, background=True)
            except YieldCheck:
                # Return to the same file only after the foreground queue drains.
                continue
            finally:
                with gate:
                    self.active = None

    def remaining(self):
        seconds = self.deadline - time.monotonic()
        if seconds <= 0 or self.halted or self.server.state not in ("ready", "starting") or self.server.skip_checks:
            raise InterruptedError
        return seconds

    def stop(self, token=None):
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
            self.reports.clear()
            self.failed.clear()
            self.tickets.clear()
            self.snapshots.clear()
            self.revision += 1
            self.retired = 0
            self.failure = None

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

    def begin(self, rel, path):
        with self.lock:
            self.forget(rel)
            self.tickets[rel] = ticket = object()
        return rel, path, stamp(path), ticket

    def publish(self, ticket, result, *, text=None, scan=0):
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
                        scan, result.get("revision"))
        with self.lock:
            if self.tickets.get(rel) is key:
                self.tickets.pop(rel)
                self.reports[rel] = report
                self.revision += 1

    def panel_scan(self):
        if self.inventory is None and not self.worker:
            self.prime()
        with self.lock:
            return self.scan if self.worker else self.scan + 1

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
            if previous and previous.head != current.head:
                # A checkout can replace callers and callees together, including their saved signatures.
                for path in self.reports.keys() | self.tickets.keys():
                    self.forget(path)
            if (previous and previous.metadata != current.metadata or
                    self.server.external_root and before.keys() - files.keys()):
                # A watched-file notification has no acknowledgement. The analyzer may still
                # be reading old metadata, or using a private copy of an external object.
                self.stale = True
        if self.stale:
            if previous and not self.server.skip_analyzer and not self.server.external_root:
                events = [dict(uri=p.as_uri(), type=3 if p not in current.metadata else 2 if p in previous.metadata else 1)
                          for p in previous.metadata.keys() | current.metadata.keys()
                          if previous.metadata.get(p) != current.metadata.get(p)]
                if events:
                    self.server._send(method="workspace/didChangeWatchedFiles", params=dict(changes=events))
            return
        if self.server.external_root:
            self.server._refresh_external()
        for rel in sorted(changed):
            self.remaining()
            if rel not in files and (self.server.dump.root / rel).exists():
                continue  # No longer in scope (support rules or another project).
            try:
                self.background(dict(action="dependents", path=rel, created=rel not in before))
            except InterruptedError:
                raise
            except (OSError, ValueError):
                # Without a readable interface the set of affected callers is unknown.
                with self.lock:
                    for path in self.reports.keys() | self.tickets.keys():
                        self.forget(path)
        with self.lock:
            if self.inventory != current:
                self.revision += 1
            self.inventory = current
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
            result = self.background(dict(action="checkFile", path=rel))
        except InterruptedError:
            raise
        except TimeoutError:
            return "timeout"
        except UnicodeError:
            return "encoding"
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
            self.remaining()
            if current is None:
                current = inventory(self.server, nested)
            files = current.files
            todo = self.changes(current)
            if self.stale:
                return
            timeouts = 0
            for rel in todo:
                reason = self.check(rel)
                with self.lock:
                    if rel in self.reports and self.reports[rel].stamp == files[rel]:
                        self.progress["checkedModules"] += 1
                        self.progress["uncheckedModules"] -= 1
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
                if stale:
                    self.failure = dict(state="stale", **progress(len(files), len(missing)),
                                        staleCount=len(stale), staleModules=sample(stale))
        except InterruptedError:
            pass  # User stop, idle deadline or shutdown. Keep published reports for the next scan.
        except Exception:
            # Do not put analyzer errors containing source text into an agent response.
            with self.lock:
                self.failure = dict(state="failed", **self.progress)
        finally:
            with self.lock:
                self.worker = None

    def request(self, body, nested):
        filters = {k: body[k] for k in ("objects", "modulePath", "severity", "code", "important",
                                        "compileCodes", "text") if k in body}
        with self.readers:
            result = self.read(body, nested, filters)
            if result["state"] == "stale" and not result.get("reason") and result.get("uncheckedModules") == 0:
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
            if self.worker:
                return self.running(status)
            if self.failure:
                failure, self.failure = self.failure, None
                return failure
            known = bool(self.scan or self.reports or self.stale)
        try:
            current = inventory(self.server, nested) if known else None
        except (OSError, ValueError):
            return dict(state="failed", **progress(None, None))
        with self.lock:
            files = current.files if current else {}
            if self.stale:
                return dict(state="stale", **progress(len(files), len(files)), staleCount=len(files),
                            staleModules=sample(files), reason="reloadRequired")
            if body.get("retry") is True:
                self.halted = None
                self.failed.clear()
                self.revision += 1
            if self.halted == "cancelled":
                return dict(state="cancelled", **self.progress)
            missing = self.pending(files)
            if current != self.inventory and self.halted:
                self.halted = None
            if not self.halted and (current is None or current != self.inventory or
                                    any(p not in self.failed for p in missing)):
                self.progress = progress(len(files), len(missing)) if current else progress(None, None)
                self.scan += 1
                self.token = uuid4().hex
                self.start_time = time.time()
                self.worker = threading.Thread(target=in_workspace(localized(self.refresh)), args=(current, nested),
                                               daemon=True)
                self.worker.start()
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
        state = "partial" if missing else "checked"
        if cached:
            return snapshot.page(body, token, state)
        snapshot = Snapshot(self.server.dump, reports, filters, revision, retired, files=files)
        try:
            if current != inventory(self.server, nested):
                return dict(state="stale", **progress(None, None), reason="inputsChanged")
        except (OSError, ValueError):
            return dict(state="failed", **progress(None, None))
        if missing:
            details = dict(failedCount=len(failures), failedModules=sample(
                dict(modulePath=p, reason=reason) for p, reason in failures), uncheckedModules=len(missing))
            if halted:
                details["reason"] = halted
            if not reports:
                return dict(state="failed", checkedModules=0, **details)
            snapshot.summary.update(details)
        token = uuid4().hex
        with self.lock:
            if self.revision != revision or self.server.state != "ready":
                return dict(state="stale", **progress(len(files), len(self.pending(files))))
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
        if status["state"] == "starting":
            return dict(state="starting", reason=status["reason"], **self.progress)
        return dict(state="running", **self.progress)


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
