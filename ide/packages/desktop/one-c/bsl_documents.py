"""LSP document buffers, editor requests and checks of saved files."""
from bisect import bisect_right
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, Future, wait
from contextlib import ExitStack, contextmanager
import filecmp
from hashlib import sha256
from pathlib import Path
import re
import shutil
import time

from bsl_corpus import supported as supported_help
from bsl_dependencies import DESCRIPTOR
from bsl_problems import BackgroundCheck, YieldCheck, inputs_changed, reloading
from language import tr


class StaleCheck(TimeoutError):
    """An obsolete pull request needs the same LSP cancellation as an expired one."""


MANAGERS = {
    "Catalogs": "СправочникМенеджер", "Enums": "ПеречислениеМенеджер",
    "ChartsOfAccounts": "ПланСчетовМенеджер", "ChartsOfCharacteristicTypes": "ПланВидовХарактеристикМенеджер",
    "ChartsOfCalculationTypes": "ПланВидовРасчетаМенеджер", "AccumulationRegisters": "РегистрНакопленияМенеджер",
    "AccountingRegisters": "РегистрБухгалтерииМенеджер",
}


# These types normally match without additions. A different archive may still
# fail the analyzer's exact check, or predate all of its attestations.
OTHER_MANAGERS = {
    "Documents": "Документ", "DataProcessors": "Обработка", "Reports": "Отчет",
    "InformationRegisters": "РегистрСведений", "CalculationRegisters": "РегистрРасчета",
    "ExchangePlans": "ПланОбмена", "BusinessProcesses": "БизнесПроцесс", "Tasks": "Задача", "Constants": "Константа",
}
FORM_EXTENSIONS = {
    "Catalog": "catalogs", "Document": "documents", "ChartOfCharacteristicTypes": "chart of characteristics types",
    "BusinessProcess": "business processes", "Task": "tasks", "DataProcessor": "processings", "Report": "reports",
    "Constants": "constants", "List": "dynamic lists", "DataCompositionSettingsComposer": "settings composer",
    "InformationRegisterRecord": "information register records",
}


def unchecked_form(dump, rel, incomplete):
    extensions = {name.partition(" form extension for ")[2] for name in incomplete if " form extension for " in name}
    ordinary = any(name == "Form" or name.endswith(" form extension") for name in incomplete)
    if not extensions and not ordinary:
        return False
    from form_events import owner_kind
    from metadata import xml
    from xml.etree.ElementTree import ParseError
    try:
        root = xml(dump.path(rel.removesuffix("/Module.bsl") + ".xml"))
    except (OSError, ValueError, ParseError):
        return True
    kind = owner_kind(root)
    if not kind:
        return root.find("BaseForm") is not None
    if kind.endswith("RecordSet"):
        return "record set" in extensions
    if kind in FORM_EXTENSIONS:
        return FORM_EXTENSIONS[kind] in extensions
    # An opaque main attribute makes every managed extension a candidate.
    return bool(extensions)


def unchecked_names(server, rel):
    form = rel.endswith("/Ext/Form/Module.bsl")
    obj = rel.endswith("/Ext/ObjectModule.bsl")
    if server.dump.external and (form or obj) and server.base_dump is None:
        return True
    if not server.platform or server.platform.get("source") != "installed":
        return False
    group = rel.partition("/")[0]
    version = server.platform.get("version")
    # Without a corrected package, warn for known gaps. Below the analyzer's
    # minimum even the usually complete manager and record set lists are ignored.
    check_all = server.corpus is not None or (version and not supported_help(version))
    if form:
        return (not server.corpus or "ClientApplicationForm" in server.corpus.incomplete
                or unchecked_form(server.dump, rel, server.corpus.incomplete))
    elif obj and server.dump.external:
        if not server.corpus:
            return True
        if not server.corpus.incomplete & {"ExternalDataProcessor", "ExternalReport"}:
            return False
        from metadata import external_object
        try:
            owner = external_object(server.dump.path(server.dump.external)).tag
        except (ValueError, OSError):
            return True
    elif obj:
        owner = {"DataProcessors": "ОбработкаОбъект", "Reports": "ОтчетОбъект"}.get(group)
    elif rel.endswith("/Ext/ManagerModule.bsl"):
        owner = MANAGERS.get(group)
        if check_all and group in OTHER_MANAGERS:
            owner = OTHER_MANAGERS[group] + "Менеджер"
    elif check_all and rel.endswith("/Ext/RecordSetModule.bsl") and group.endswith("Registers"):
        kind = MANAGERS.get(group, "").removesuffix("Менеджер") or OTHER_MANAGERS.get(group)
        owner = kind and kind + "НаборЗаписей"
    elif rel.endswith("/Ext/ValueManagerModule.bsl"):
        owner = "КонстантаМенеджерЗначения"
    else:
        return False
    return bool(owner and (not server.corpus or owner in server.corpus.incomplete))


def method_range(text, name):
    from module_methods import Module, line_number
    if not isinstance(name, str) or not name.strip():
        raise ValueError(tr("Укажите имя метода в method."))
    module = Module(text)
    start, end = module.lines(module.one(name))
    return dict(startLine=line_number(text, start), endLine=line_number(text, end))


MEASUREMENTS = {"MethodSize", "CognitiveComplexity", "CyclomaticComplexity"}


def signature(item):
    start = item["range"]["start"]
    end = item["range"].get("end", start)
    code = item.get("code")
    detail = code, item.get("severity"), None if code in MEASUREMENTS else item["message"]
    return start["line"], end["line"], start["character"], end["character"], detail


def mark_new(before, after, previous, items, line_map=None):
    from module_edits import matching_lines
    if line_map is None:
        line_map = matching_lines(before.split("\n"), after.split("\n"))
    # A multi-line diagnostic must fit in one continuous run on both sides of the edit.
    blocks = []
    for old, new, size in line_map:
        if not size:
            continue
        shift = old - new
        if blocks and blocks[-1][1:] == (new, shift):
            new_start = blocks.pop()[0]
        else:
            new_start = new
        blocks.append((new_start, new + size, shift))
    left = Counter(previous)
    known = {row[-1] for row in left}
    for index, item in enumerate(items):
        first, last, column, end, detail = signature(item)
        pos = bisect_right(blocks, first, key=lambda b: b[0]) - 1
        if pos >= 0 and last < blocks[pos][1]:
            shift = blocks[pos][2]
            match = first + shift, last + shift, column, end, detail
            if left[match]:
                left[match] -= 1
                continue
        elif detail in known:
            # A familiar message on an edited range is neither safely old nor provably new.
            items[index] = dict(item, changed=True)
            continue
        items[index] = dict(item, new=True)


class SavedCheck:
    """One deadline for startup, the disk read and the LSP report after a write."""

    def __init__(self, body, path):
        remaining = body["checkDeadline"] / 1000 - time.time()
        self.deadline = time.monotonic() + min(20, remaining)
        self.path = path
        self.revision = body["revision"]
        self.before = body.get("before")
        self.cancel = None
        self.preview = None
        self.stamp = self.file_stamp()

    def file_stamp(self):
        try:
            stat = self.path.stat()
        except OSError as exc:
            raise StaleCheck from exc
        return stat.st_ino, stat.st_mtime_ns, stat.st_size

    def remaining(self):
        seconds = self.deadline - time.monotonic()
        if seconds <= 0 or self.cancel and self.cancel.done():
            raise TimeoutError
        if self.file_stamp() != self.stamp:
            raise StaleCheck
        return seconds

    def result(self, future):
        # Even an editor save or a write without check=true supersedes this report.
        while not future.done():
            timeout = min(0.2, self.remaining())
            if self.cancel:
                wait([future, self.cancel], timeout=timeout, return_when=FIRST_COMPLETED)
            else:
                wait([future], timeout=timeout)
        self.remaining()
        return future.result()


class DocumentQueue:
    """Only buffer_gate touches the queue. One batch of editors can pass the oldest check."""

    def __init__(self):
        self.active = False
        self.editors = []
        self.checks = []
        self.batch = None

    def locked(self):
        return self.active

    def next_request(self):
        if self.active:
            return None
        if self.editors and (not self.checks or self.batch != 0):
            return self.editors[0]
        return self.checks[0] if self.checks else None

    def enter(self, editor):
        self.active = True
        if editor and self.checks:
            if self.batch is None:
                self.batch = len(self.editors)
            self.batch -= 1
        else:
            self.batch = None


class Documents:
    @contextmanager
    def _buffers(self, uri=None, *, wait=True, editor=False, check=None, background=False):
        # Admit a document and a buffer user together. Never wait for one while holding the other.
        with self.buffer_gate:
            if background:
                self.problems.active.remaining()
            else:
                self.problems.interrupt()
            doc = self.documents.setdefault(uri, DocumentQueue())
            queue = doc.editors if editor else doc.checks
            ticket = object()
            queue.append(ticket)
            try:
                if editor:
                    if self.cancel_baseline is not None and not self.cancel_baseline.done():
                        self.cancel_baseline.set_result(None)
                    # A check of this document may itself be waiting for a comparison.
                    self.buffer_gate.notify_all()

                def available():
                    return self.cancel_baseline is None and doc.next_request() is ticket

                if not wait and not available():
                    yield False
                    return
                timeout = check.deadline - time.monotonic() if check else None
                if not available() and not self.buffer_gate.wait_for(available, timeout=timeout):
                    raise TimeoutError
                doc.enter(editor)
                self.buffer_users += 1
            finally:
                queue.remove(ticket)
                if not doc.active:
                    self.buffer_gate.notify_all()
        try:
            yield True
        finally:
            with self.buffer_gate:
                doc.active = False
                self.buffer_users -= 1
                self.buffer_gate.notify_all()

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

    def _fixable(self, uri, items, background=None):
        if not items or not self.quick_fixes:
            return set()
        end = max((item['range']['end'] for item in items), key=lambda p: (p['line'], p['character']))
        try:
            actions = self._request('textDocument/codeAction', dict(
                textDocument=dict(uri=uri), range=dict(start=dict(line=0, character=0), end=end),
                context=dict(only=['quickfix'], diagnostics=items)), check=background)
        except YieldCheck:
            raise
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
        from module_rules import compile_errors
        severity = self.severity
        result = self._collect_diagnostics(uri, rel, text, saved_check)
        compile_errors(text, result["items"])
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
        if saved_check and saved_check.preview:
            # Local rules can read other files. Release other editors as soon as the LSP has replied.
            saved_check.preview.close()
        if not isinstance(items, list):
            raise RuntimeError('Incomplete diagnostic report')
        # Do not send related document URIs or code actions to the renderer.
        items = [item for item in filter_diagnostics(rel, text, items, self.dump)
                 if item.get("code") not in self.disabled]
        # Neither report after a write needs code actions.
        if isinstance(saved_check, BackgroundCheck):
            saved_check.remaining()
            saved_check.timeout = 6
            fixes = self._fixable(uri, items, saved_check)
        else:
            fixes = set() if saved_check else self._fixable(uri, items)
        if saved_check:
            saved_check.remaining()
        # The analyzer has no quick fixes for our own rules.
        return dict(items=[dict({k: d[k] for k in ('range','severity','message','code','tags') if k in d},
                                quickFix=self._key(d) in fixes) for d in items + check(text, rel, self.dump, disabled=self.disabled, existing=items)])

    def _release_baseline(self):
        with self.buffer_gate:
            self.cancel_baseline = None
            self.buffer_gate.notify_all()

    def _reserve_baseline(self, uri, check, preview):
        with self.buffer_gate:
            doc = self.documents[uri]

            def available():
                # Let editors and requests woken by the last comparison enter first.
                return self.cancel_baseline is None and not any(
                    d.editors or d.next_request() for d in self.documents.values())

            if doc.editors or check.remaining() <= 1:
                return False
            if not available():
                # Keep our document, but let the other preview get exclusive access to the analyzer.
                self.buffer_users -= 1
                self.buffer_gate.notify_all()
                try:
                    if not self.buffer_gate.wait_for(lambda: doc.editors or available(),
                                                     timeout=min(3, check.remaining() - 1)):
                        return False
                finally:
                    self.buffer_users += 1
                if doc.editors or check.remaining() <= 1:
                    return False
            self.cancel_baseline = check.cancel = Future()
            preview.callback(self._release_baseline)
            # Let the active project check finish, without admitting the next file ahead of us.
            return self.buffer_gate.wait_for(lambda: self.buffer_users == 1 or check.cancel.done(),
                                             timeout=min(1, check.remaining() - 1))

    def _baseline(self, uri, rel, text, check):
        # A disk revision cannot certify the state of other modules and forms. Always recheck.
        deadline = check.deadline
        try:
            with ExitStack() as preview:
                if not self.skip_analyzer and not self._reserve_baseline(uri, check, preview):
                    return None
                if check.remaining() <= 1:
                    return None
                check.deadline = min(deadline - 1, time.monotonic() + 2)
                if not self.skip_analyzer:
                    check.preview = preview
                    preview.enter_context(self._preview_buffer(uri, True))
                    self._sync(uri, text, force=True)
                items = self._diagnose(uri, rel, text, check)["items"]
                check.remaining()
        except StaleCheck:
            raise
        except (RuntimeError, OSError):
            return None
        finally:
            check.deadline = deadline
            check.preview = check.cancel = None
        return [signature(item) for item in items]

    def _check_file(self, uri, rel, path, saved=False, saved_check=None, method=None, *, background=None):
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
        if background:
            background.remaining()
        if not self.skip_analyzer:
            self._sync(uri, text, force=True)
        try:
            settings = self.disabled, self.severity, self.platform
            result = dict(self._diagnose(uri, rel, text, saved_check or background), revision=revision, platform=self.platform)
            if bounds:
                result["methodRange"] = bounds
            if saved_check:
                saved_check.remaining()
                before = saved_check.before
                if before:
                    old = lines(before["text"])
                    previous = self._baseline(uri, rel, old, saved_check)
                    if settings != (self.disabled, self.severity, self.platform):
                        previous = None
                    result["baseline"] = previous is not None
                    if previous is not None:
                        mark_new(old, normalized, previous, result["items"], before.get("lineMap"))
                    saved_check.remaining()
            if saved:
                if unchecked_names(self, rel):
                    result["nameCheckWarning"] = tr("Анализатор может пропустить неизвестные имена и вызовы в этом модуле.")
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

    def _refresh_external(self, path=None):
        """A saved check also needs sibling modules in the analyzer's private copy."""
        from bsl_service import _candidates
        if path is None:
            files = set(map(Path, _candidates(self.dump.source_root, set(), True)))
            with self.problems.lock:
                self.problems.external_modules.update(p for p in files if p.suffix.lower() == ".bsl")
        else:
            with self.problems.lock:
                files = self.problems.external_modules | {path}
        for candidate in files:
            rel = candidate.relative_to(self.dump.root)
            source, destination = self.dump.path(rel.as_posix()), self.external_root / rel
            if source != candidate or not source.is_file():
                continue
            if not destination.is_file() or not filecmp.cmp(source, destination):
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)

    def _check_write(self, body, uri, path):
        try:
            check = SavedCheck(body, path)
            check.remaining()
            if self.external_root:
                self._refresh_external(path)
            # Keep the document free while waiting so its editor can interrupt the comparison.
            with self._buffers(uri, check=check):
                check.remaining()
                if self.state != "ready":
                    return dict(state="failed")
                return self._check_file(uri, body["path"], path, True, check)
        except StaleCheck:
            return dict(state="stale") if path.is_file() else inputs_changed()
        except FileNotFoundError:
            return inputs_changed()
        except TimeoutError:
            return dict(state="timeout")
        except (RuntimeError, OSError):
            return dict(state="failed")

    def receiver_types(self, path, text, positions):
        """Read hovers from one saved module without replacing an editor draft."""
        uri = path.as_uri()
        with self._buffers(uri, editor=True):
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

    def assist(self, body, *, background=False):
        action = body['action']
        if background or action == 'status':
            return self._assist(body, background)
        checks = action in ("projectFiles", "diagnostic", "checkFile") and self.diagnostics and not self.skip_checks
        metadata = self.problems.metadata
        saved = checks and action == "checkFile" and body.get("saved") and self.state == "ready"
        epoch = metadata.serial
        if saved and (pending := self.problems.prepare()):
            return pending
        if checks and metadata.dirty and self.problems.worker and (action != "diagnostic" or body.get("preview")):
            return reloading()
        with self.problems.priority():
            result = self._assist(body, False)
        if saved and metadata.changed.is_set() and (pending := self.problems.prepare()):
            return pending
        if checks and (metadata.dirty and self.problems.worker or epoch != metadata.serial):
            return reloading()
        return result

    def _assist(self, body, background):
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
            return dict(scanId=self.problems.panel_scan(), paths=[] if self.skip_checks else sorted(project_files(self.dump)))
        path = self.dump.path(body['path'])
        if action == 'dependents' and (path.suffix.lower() == '.bsl' or DESCRIPTOR.fullmatch(body['path'])):
            if self.skip_checks or not self.diagnostics:
                return dict(paths=[])
            if self.external_root and not background:
                self._refresh_external()
            elif not self.external_root and not self.skip_analyzer:
                self._send(method='workspace/didChangeWatchedFiles', params=dict(
                    changes=[dict(uri=path.as_uri(), type=2 if path.is_file() else 3)]))
            paths = self.callers.dependents(body['path'], background=background,
                                            created=background and body.get("created", False))
            self.problems.invalidate(paths)
            return dict(paths=paths)
        if (action not in ('completion','signatureHelp','hover','documentHighlight','close','diagnostic','checkFile')
                or path.suffix.lower() != '.bsl'):
            raise ValueError(tr('Неверный запрос редактора'))
        if action != 'close' and not path.is_file():
            files = self.problems.inventory
            if action == 'checkFile' and body.get("saved") and (
                    "checkDeadline" in body or files and body["path"] in files.files):
                return inputs_changed()
            from module_slots import missing
            missing(self.dump,body['path'])
        document = self.external_root / path.relative_to(self.dump.root) if self.external_root else path
        uri = document.as_uri()
        if self.skip_checks and (action == 'diagnostic' or action == 'checkFile' and not body.get('saved')):
            return dict(skipped=True, items=[])
        # Serialize the open/change/request/close sequence per file. A project
        # check must not hold up completion in an unrelated editor.
        if action == 'checkFile' and body.get('saved') and 'checkDeadline' in body:
            return self._check_write(body, uri, path)
        if self.external_root and not background and action in ('close','checkFile'):
            self._refresh_external(path if body.get("saved") else None)
        if (action == 'diagnostic' or action == 'checkFile' and not body.get('saved')) and not self.dump.permission(
                path.relative_to(self.dump.root))[0]:
            return dict(skipped=True,items=[])
        preview = body.get('preview') is True and action in (
            'diagnostic', 'hover', 'signatureHelp', 'documentHighlight')
        with self._buffers(uri, editor=action != "checkFile", background=background), self._preview_buffer(uri, preview):
            if action == 'close':
                self._close_document(uri)
                self.problems.drafts.pop(body['path'], None)
                self.problems.restore.discard(body['path'])
                self.problems.invalidate([body['path']])
                if body.get('track'):
                    text = path.read_text('utf-8-sig') if path.is_file() else ''
                    paths = self.callers.close(body['path'], text)
                    self.problems.invalidate(paths)
                    return dict(paths=paths)
                self.callers.close(body['path'])
                return {}
            if action == 'checkFile':
                if not body.get('saved'):
                    return self.problems.disk(uri, body, path, background)
                if not path.is_file():
                    raise ValueError(tr('У модуля ещё нет файла, проверять нечего'))
                try:
                    return self._check_file(uri, body['path'], path, True, method=body.get("method"))
                except FileNotFoundError:
                    return inputs_changed()
                except (RuntimeError, OSError):
                    return dict(state='failed')
            text = body['text']
            if not isinstance(text,str):
                raise ValueError(tr('Неверный текст модуля'))
            if action == 'diagnostic':
                if not preview:
                    self.problems.drafts[body['path']] = text
                    self.problems.restore.discard(body['path'])
                    ticket = self.problems.begin(body['path'], path)
                if not self.skip_analyzer:
                    # In push mode an unchanged buffer otherwise reuses the previous report,
                    # even when the called module has a different public interface.
                    self._sync(uri, text, force=not self.pull and body.get('force') is True)
                if not preview and self.problems.metadata.dirty and self.problems.worker:
                    # Keep edits made while the analyzer indexes XML, but discard its interim report.
                    self.problems.restore.add(body["path"])
                    return reloading()
                result = self._diagnose(uri, body['path'], text)
                if not preview and body.get('track'):
                    result['paths'] = self.callers.draft(body['path'], text, body.get('initial'))
                    self.problems.invalidate(result['paths'])
                if not preview:
                    self.problems.publish(ticket, result, text=text)
                return result
            line, char = body['line'], body['character']
            if not all(isinstance(n,int) and n>=0 for n in (line,char)):
                raise ValueError(tr('Неверная позиция'))
            self._sync(uri, text, collect=not preview)
            params = dict(textDocument=dict(uri=uri), position=dict(line=line,character=char))
            if action == 'completion':
                params['context']=dict(triggerKind=1)
            return dict(result=self._request('textDocument/'+action,params))
