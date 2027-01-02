"""The panel and headless scans publish to the same per-language-server inventory."""
from bisect import bisect_right
from collections import Counter, OrderedDict
from itertools import islice
import json
import threading
from typing import NamedTuple
from uuid import uuid4
import zlib

from language import localized, tr
from storage import in_workspace

LEVELS = ("error", "warning", "info", "hint")
BLOCK = 128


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

    def __init__(self, dump, reports, filters, revision=0, retired=0):
        from mcp_search import Filters

        self.filters = filters
        self.revision, self.retired = revision, retired
        self.compile = set(filters.get("compileCodes", ()))
        self.text = filters.get("text", "").casefold()
        selected = Filters(filters).selector(dump)
        self.blocks = []
        self.ends = []
        counts = dict.fromkeys(LEVELS, 0)
        codes = Counter()
        total = 0
        for path, report in reports.items():
            if not selected(path):
                continue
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


class ProjectProblems:
    def __init__(self, server):
        self.server = server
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

    def reset(self):
        with self.lock:
            self.reports.clear()
            self.tickets.clear()
            self.snapshots.clear()
            self.revision += 1
            self.retired = 0
            self.failure = None

    def forget(self, path):
        self.tickets.pop(path, None)
        report = self.reports.pop(path, None)
        if report:
            self.revision += 1
            self.retired += sum(map(len, report.blocks))
            # Bound history even when a whole project is replaced between pages.
            while self.snapshots and self.retired - next(iter(self.snapshots.values())).retired > 16 * 1024**2:
                self.snapshots.popitem(last=False)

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
        result = self.server._check_file(uri, rel, path)
        self.publish(ticket, result, scan=scan if background else 0)
        return result

    def files(self, nested):
        from bsl_service import project_files
        dump = self.server.dump
        if dump.support.error or dump.support.locked:
            raise ValueError(tr("Проверка отключена правилами поддержки"))
        if not dump.source_root.is_dir() or dump.source_root.resolve() != dump.source_root:
            raise ValueError(tr("Каталог проекта недоступен"))
        return {rel: stamp(dump.root / rel) for rel in sorted(project_files(dump, skip=nested))}

    def pending(self, files):
        return [p for p, s in files.items() if p not in self.reports or self.reports[p].stamp != s]

    def refresh(self, files, nested):
        try:
            if self.server.state == "starting":
                self.started.wait()
            if self.server.state != "ready" or not self.server.diagnostics:
                return
            if files is None:
                files = self.files(nested)
            if self.server.external_root:
                self.server._refresh_external()
            with self.lock:
                if self.inventory is None:
                    changed = {p for p in files if p in self.reports and self.reports[p].stamp != files[p]}
                else:
                    previous = self.inventory
                    changed = {p for p in previous.keys() | files.keys() if previous.get(p) != files.get(p)}
            for rel in sorted(changed):
                if self.server.state != "ready":
                    return
                if rel not in files and (self.server.dump.root / rel).exists():
                    continue  # No longer in scope (support rules or another project).
                self.server.assist(dict(action="dependents", path=rel), background=True)
            with self.lock:
                self.inventory = files
                for rel in self.reports.keys() - files.keys():
                    self.forget(rel)
                todo = self.pending(files)
                todo.sort(key=lambda p: p not in changed)
                self.progress = progress(len(files), len(todo))
            failed = False
            for rel in todo:
                if self.server.state != "ready" or self.server.skip_checks:
                    return
                try:
                    self.server.assist(dict(action="checkFile", path=rel), background=True)
                except (OSError, ValueError, RuntimeError, KeyError, TypeError):
                    failed = True
                with self.lock:
                    if rel in self.reports and self.reports[rel].stamp == files[rel]:
                        self.progress["checkedModules"] += 1
                        self.progress["uncheckedModules"] -= 1
            with self.lock:
                missing = self.pending(files)
                if missing:
                    self.failure = dict(state="failed" if failed else "stale", **progress(len(files), len(missing)),
                                        staleCount=len(missing), staleModules=sample(missing))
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
            return self.read(body, nested, filters)

    def read(self, body, nested, filters):
        status = self.server.status()
        if self.server.skip_checks:
            return dict(state="disabled")
        if status["state"] not in ("ready", "starting"):
            return dict(state=status["state"], reason=status["reason"])
        if status["state"] == "ready" and not status["diagnostics"]:
            return dict(state="unsupported")
        token = body.get("snapshot")
        if token or body.get("offset"):
            with self.lock:
                snapshot = self.snapshots.get(token)
                if not snapshot or snapshot.filters != filters:
                    return dict(state="expired")
            return snapshot.page(body, token, "snapshot")
        with self.lock:
            if self.worker:
                return self.running(status)
            if self.failure:
                failure, self.failure = self.failure, None
                return failure
            known = self.inventory is not None or bool(self.reports)
        try:
            files = self.files(nested) if known else None
        except (OSError, ValueError):
            return dict(state="failed", **progress(None, None))
        with self.lock:
            missing = self.pending(files) if files is not None else []
            if self.inventory is None and files is not None and not missing and self.reports.keys() == files.keys():
                self.inventory = files
            if files is None or files != self.inventory or missing:
                self.progress = progress(len(files), len(missing)) if files is not None else progress(None, None)
                self.scan += 1
                self.worker = threading.Thread(target=in_workspace(localized(self.refresh)), args=(files, nested),
                                               daemon=True)
                self.worker.start()
                return self.running(status)
            revision, retired = self.revision, self.retired
            cached = next(((key, item) for key, item in reversed(self.snapshots.items())
                           if item.revision == revision and item.filters == filters), None)
            if not cached:
                reports = {path: self.reports[path] for path in files}
        if cached:
            token, snapshot = cached
            return snapshot.page(body, token, "checked")
        snapshot = Snapshot(self.server.dump, reports, filters, revision, retired)
        token = uuid4().hex
        with self.lock:
            if self.revision != revision or self.server.state != "ready":
                return dict(state="stale", **progress(len(files), len(self.pending(files))))
            self.snapshots[token] = snapshot
            while len(self.snapshots) > 4:
                self.snapshots.popitem(last=False)
        return snapshot.page(body, token, "checked")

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
