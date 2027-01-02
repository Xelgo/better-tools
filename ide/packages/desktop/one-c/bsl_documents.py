"""LSP document buffers, editor requests and checks of saved files."""
from bisect import bisect_right
from collections import Counter
from concurrent.futures import Future, wait
from contextlib import contextmanager
from hashlib import sha256
import re
import threading
import time

from bsl_dependencies import DESCRIPTOR
from language import tr


class StaleCheck(TimeoutError):
    """An obsolete pull request needs the same LSP cancellation as an expired one."""


def method_range(text, name):
    from module_methods import Module, line_number
    if not isinstance(name, str) or not name.strip():
        raise ValueError(tr("Укажите имя метода в method."))
    module = Module(text)
    start, end = module.lines(module.one(name))
    return dict(startLine=line_number(text, start), endLine=line_number(text, end))


def signature(item):
    return item["range"]["start"]["line"], item.get("code"), item.get("severity"), item["message"]


def mark_new(before, after, previous, items):
    from module_edits import matching_lines
    blocks = list(matching_lines(before.split("\n"), after.split("\n")))

    def key(row, side):
        line, *details = row
        block = blocks[bisect_right(blocks, line, key=lambda b: b[side]) - 1]
        offset = line - block[side]
        # Inside a replacement only the multiset is reliable. Elsewhere keep the exact occurrence.
        return (block[1] + offset if offset < block[2] else None, *details)

    left = Counter(key(row, 0) for row in previous)
    for index, item in enumerate(items):
        match = key(signature(item), 1)
        if left[match]:
            left[match] -= 1
        else:
            items[index] = dict(item, new=True)


class SavedCheck:
    """One deadline for startup, the disk read and the LSP report after a write."""

    def __init__(self, body, path):
        remaining = body["checkDeadline"] / 1000 - time.time()
        self.deadline = time.monotonic() + min(20, remaining)
        self.path = path
        self.revision = body["revision"]
        self.before = body.get("before")
        self.stamp = self.file_stamp()

    def file_stamp(self):
        try:
            stat = self.path.stat()
        except OSError as exc:
            raise StaleCheck from exc
        return stat.st_ino, stat.st_mtime_ns, stat.st_size

    def remaining(self):
        seconds = self.deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError
        if self.file_stamp() != self.stamp:
            raise StaleCheck
        return seconds

    def result(self, future):
        # Even an editor save or a write without check=true supersedes this report.
        while not future.done():
            wait([future], timeout=min(0.2, self.remaining()))
        self.remaining()
        return future.result()


class Documents:
    @contextmanager
    def _buffers(self, *, wait=True):
        # Different documents normally run in parallel. Only the temporary old text needs isolation.
        if not self.buffer_gate.acquire(blocking=wait):
            yield False
            return
        self.buffer_users += 1
        self.buffer_gate.release()
        try:
            yield True
        finally:
            with self.buffer_gate:
                self.buffer_users -= 1

    def _sync(self, uri, text, *, force=False, collect=True):
        version, previous = self.versions.get(uri, (0, None))
        if not force and text == previous:
            return
        opened = version != 0
        # 关闭再打开同一路径时不能复用旧版本号，否则迟到的诊断可能覆盖新草稿。
        with self.requests:
            self.reports.pop((uri, version), None)
            self.document_serial += 1
            version = self.document_serial
            if collect and not self.pull:
                self.reports[uri, version] = Future()
        doc = dict(uri=uri, version=version)
        if not opened:
            self._send(method='textDocument/didOpen', params=dict(
                textDocument=dict(**doc, languageId='bsl', text=text)))
        else:
            self._send(method='textDocument/didChange', params=dict(
                textDocument=doc, contentChanges=[dict(text=text)]))
        self.versions[uri] = (version, text)

    def _close_document(self, uri):
        previous = self.versions.pop(uri, None)
        if previous:
            with self.requests:
                self.reports.pop((uri, previous[0]), None)
            self._send(method='textDocument/didClose', params=dict(textDocument=dict(uri=uri)))

    def _fixable(self, uri, items):
        if not items or not self.quick_fixes:
            return set()
        end = max((item['range']['end'] for item in items), key=lambda p: (p['line'], p['character']))
        try:
            actions = self._request('textDocument/codeAction', dict(
                textDocument=dict(uri=uri), range=dict(start=dict(line=0, character=0), end=end),
                context=dict(only=['quickfix'], diagnostics=items)))
        except (RuntimeError, TimeoutError):
            # A missing code action must not invalidate the diagnostic report.
            return set()
        return {self._key(d) for action in actions or []
                if action.get('kind') == 'quickfix' and not action.get('disabled')
                for d in (action.get('diagnostics') or [])}

    @staticmethod
    def _key(d):
        start, end = d['range']['start'], d['range']['end']
        return (d.get('code'), start['line'], start['character'], end['line'], end['character'])

    def _diagnose(self, uri, rel, text, saved_check=None):
        severity = self.severity
        result = self._collect_diagnostics(uri, rel, text, saved_check)
        for item in result["items"]:
            if item.get("code") in severity:
                item["severity"] = severity[item["code"]]
        return result

    def _collect_diagnostics(self, uri, rel, text, saved_check):
        from module_rules import check
        from module_slots import filter_diagnostics
        if self.skip_analyzer:
            return dict(items=check(text, rel, self.dump, disabled=self.disabled))
        if self.pull:
            report = self._request('textDocument/diagnostic', dict(textDocument=dict(uri=uri)), 60, check=saved_check)
            items = report.get('items') if isinstance(report, dict) else None
        else:
            version, _ = self.versions[uri]
            future = self.reports[uri, version]
            items = saved_check.result(future) if saved_check else future.result(60)
        if not isinstance(items, list):
            raise RuntimeError('Incomplete diagnostic report')
        # Do not send related document URIs or code actions to the renderer.
        items = [item for item in filter_diagnostics(rel, text, items, self.dump)
                 if item.get("code") not in self.disabled]
        # Neither report after a write needs code actions.
        fixes = set() if saved_check else self._fixable(uri, items)
        if saved_check:
            saved_check.remaining()
        # The analyzer has no quick fixes for our own rules.
        return dict(items=[dict({k: d[k] for k in ('range','severity','message','code','tags') if k in d},
                                quickFix=self._key(d) in fixes) for d in items + check(text, rel, self.dump, disabled=self.disabled, existing=items)])

    def _baseline(self, uri, rel, text, check):
        cached = self.last_reports.get(uri)
        if cached and cached[:3] == (check.before["revision"], self.disabled, self.severity):
            return cached[3]
        with self.buffer_gate:
            # Leave time to restore the buffer and return the already checked revision.
            if self.buffer_users != 1 or check.remaining() <= 1:
                return None
            with self._preview_buffer(uri, not self.skip_analyzer):
                check.deadline -= 1
                try:
                    if not self.skip_analyzer:
                        self._sync(uri, text, force=True)
                    return [signature(item) for item in self._diagnose(uri, rel, text, check)["items"]]
                except StaleCheck:
                    raise
                except (RuntimeError, OSError):
                    return None
                finally:
                    check.deadline += 1

    def _remember_report(self, uri, revision, items):
        # Only disk reports carry an exact revision. Project checks may visit thousands of files.
        report = (revision, self.disabled, self.severity, [signature(item) for item in items])
        with self.requests:
            self.last_reports.pop(uri, None)
            self.last_reports[uri] = report
            if len(self.last_reports) > 32:
                self.last_reports.pop(next(iter(self.last_reports)))

    def _check_file(self, uri, rel, path, saved=False, saved_check=None, method=None):
        """MCP checks disk under the document lock. The last LSP buffer may lag even a clean tab."""
        def lines(value):
            return value.replace('\r\n', '\n').replace('\r', '\n')

        version, draft = self.versions.get(uri, (0, None))
        if version and not saved:
            return dict(open=True)
        raw = path.read_bytes()
        revision = sha256(raw).hexdigest()
        if saved_check and saved_check.revision != revision:
            raise StaleCheck
        text = normalized = lines(raw.decode('utf-8-sig'))
        bounds = method_range(text, method) if method is not None else None
        if not saved:
            self.callers.remember(rel, text)
        if version and lines(draft) == text:
            text = draft
        # The last report may be older than changes in other modules.
        if saved_check:
            saved_check.remaining()
        if not self.skip_analyzer:
            self._sync(uri, text, force=True)
        try:
            result = dict(self._diagnose(uri, rel, text, saved_check), revision=revision, platform=self.platform)
            if bounds:
                result["methodRange"] = bounds
            if saved_check:
                saved_check.remaining()
                before = saved_check.before
                if before:
                    old = lines(before["text"])
                    previous = self._baseline(uri, rel, old, saved_check)
                    result["baseline"] = previous is not None
                    if previous is not None:
                        mark_new(old, normalized, previous, result["items"])
                    saved_check.remaining()
            self._remember_report(uri, revision, result["items"])
            if saved:
                result["textHash"] = sha256(normalized.encode()).hexdigest()
                result["lineCount"] = normalized.count("\n") + 1
                result.update(self.json_warnings)
                if self.disabled:
                    result["disabledByIDE"] = sorted(self.disabled)
            return result
        finally:
            if not self.skip_analyzer and not version:
                self._close_document(uri)
            elif not self.skip_analyzer and draft != text:
                self._sync(uri, draft)

    def _check_write(self, body, uri, path, lock):
        # A bounded write response must not leave workers queued behind the editor or another check.
        if not lock.acquire(blocking=False):
            return dict(state="busy")
        try:
            check = SavedCheck(body, path)
            check.remaining()
            if self.external_root:
                self._refresh_external()
            with self._buffers(wait=False) as available:
                if not available:
                    return dict(state="busy")
                return self._check_file(uri, body["path"], path, True, check)
        except StaleCheck:
            return dict(state="stale")
        except TimeoutError:
            return dict(state="timeout")
        except (RuntimeError, OSError):
            return dict(state="failed")
        finally:
            lock.release()

    def receiver_types(self, path, text, positions):
        """Read hovers from one saved module without replacing an editor draft."""
        uri = path.as_uri()
        with self.requests:
            lock = self.documents.setdefault(uri, threading.Lock())
        with lock, self._buffers():
            _, draft = self.versions.get(uri, (0, None))
            if draft is not None and draft.replace("\r\n", "\n") != text.replace("\r\n", "\n"):
                return {}
            if draft is None:
                self._sync(uri, text)
            try:
                result = {}
                for index, position in positions:
                    reply = self._request("textDocument/hover", dict(textDocument=dict(uri=uri), position=position))
                    if not reply or reply.get("range", {}).get("start") != position:
                        continue
                    contents = reply.get("contents")
                    value = contents.get("value", "") if isinstance(contents, dict) else ""
                    match = re.search(r"^\*\*(?:Тип|Type):\*\* +([^\r\n]+)$", value, re.M)
                    if match:
                        result[index] = match[1].strip()
                return result
            finally:
                if draft is None:
                    self._close_document(uri)

    @contextmanager
    def _preview_buffer(self, uri, preview):
        # 预览和普通编辑器共用 URI。只在文档锁内临时切换文本，异常时也要恢复编辑器的草稿。
        if not preview:
            yield
            return
        _, draft = self.versions.get(uri, (0, None))
        try:
            yield
        finally:
            if draft is None:
                self._close_document(uri)
            else:
                self._sync(uri, draft)

    def assist(self, body):
        action = body['action']
        if action == 'status':
            return self.status()
        if self.skip_checks and action == 'checkFile' and body.get('saved'):
            return dict(skipped=True, reason=tr("Проверки выключены в настройках модулей BSL."))
        with self.lifecycle:
            if self.state != 'ready':
                return dict(state=self.state, **self._startup_status())
        if action in ('diagnostic', 'projectFiles', 'checkFile') and not self.diagnostics:
            return dict(state='unsupported')
        if action == 'projectFiles':
            from bsl_service import project_files
            if body.get('rebuild') and not self.skip_checks:
                self.callers._build(reset=True)
            return dict(paths=[] if self.skip_checks else sorted(project_files(self.dump)))
        path = self.dump.path(body['path'])
        if action == 'dependents' and (path.suffix.lower() == '.bsl' or DESCRIPTOR.fullmatch(body['path'])):
            if self.skip_checks or not self.diagnostics:
                return dict(paths=[])
            if self.external_root:
                self._refresh_external()
            elif not self.skip_analyzer:
                self._send(method='workspace/didChangeWatchedFiles', params=dict(
                    changes=[dict(uri=path.as_uri(), type=2 if path.is_file() else 3)]))
            return dict(paths=self.callers.dependents(body['path']))
        if (action not in ('completion','signatureHelp','hover','documentHighlight','close','diagnostic','checkFile')
                or path.suffix.lower() != '.bsl'):
            raise ValueError(tr('Неверный запрос редактора'))
        if action != 'close' and not path.is_file():
            from module_slots import missing
            missing(self.dump,body['path'])
        document = self.external_root / path.relative_to(self.dump.root) if self.external_root else path
        uri = document.as_uri()
        if self.skip_checks and (action == 'diagnostic' or action == 'checkFile' and not body.get('saved')):
            return dict(skipped=True, items=[])
        # Serialize the open/change/request/close sequence per file. A project
        # check must not hold up completion in an unrelated editor.
        with self.requests:
            lock = self.documents.setdefault(uri, threading.Lock())
        if action == 'checkFile' and body.get('saved') and 'checkDeadline' in body:
            return self._check_write(body, uri, path, lock)
        if self.external_root and action in ('close','checkFile'):
            self._refresh_external()
        if (action == 'diagnostic' or action == 'checkFile' and not body.get('saved')) and not self.dump.permission(
                path.relative_to(self.dump.root))[0]:
            return dict(skipped=True,items=[])
        preview = body.get('preview') is True and action in (
            'diagnostic', 'hover', 'signatureHelp', 'documentHighlight')
        with lock, self._buffers(), self._preview_buffer(uri, preview):
            if action == 'close':
                self._close_document(uri)
                if body.get('track'):
                    text = path.read_text('utf-8-sig') if path.is_file() else ''
                    return dict(paths=self.callers.close(body['path'], text))
                self.callers.close(body['path'])
                return {}
            if action == 'checkFile':
                if not body.get('saved'):
                    return self._check_file(uri, body['path'], path)
                if not path.is_file():
                    raise ValueError(tr('У модуля ещё нет файла, проверять нечего'))
                try:
                    return self._check_file(uri, body['path'], path, True, method=body.get("method"))
                except (RuntimeError, OSError):
                    return dict(state='failed')
            text = body['text']
            if not isinstance(text,str):
                raise ValueError(tr('Неверный текст модуля'))
            if action == 'diagnostic':
                if not self.skip_analyzer:
                    # In push mode an unchanged buffer otherwise reuses the previous report,
                    # even when the called module has a different public interface.
                    self._sync(uri, text, force=not self.pull and body.get('force') is True)
                result = self._diagnose(uri, body['path'], text)
                if not preview and body.get('track'):
                    result['paths'] = self.callers.draft(body['path'], text, body.get('initial'))
                return result
            line, char = body['line'], body['character']
            if not all(isinstance(n,int) and n>=0 for n in (line,char)):
                raise ValueError(tr('Неверная позиция'))
            self._sync(uri, text, collect=not preview)
            params = dict(textDocument=dict(uri=uri), position=dict(line=line,character=char))
            if action == 'completion':
                params['context']=dict(triggerKind=1)
            return dict(result=self._request('textDocument/'+action,params))
