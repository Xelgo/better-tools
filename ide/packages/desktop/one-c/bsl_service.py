"""One LSP client per project, over Electron channels or standalone stdio."""
from language import error_text, localized, render, tr
from concurrent.futures import Future
from hashlib import sha256
from pathlib import Path
import filecmp
import json
import os
import re
import shutil
import stat
import subprocess
import time
from bsl_help import extracted, help_cache, package, startup_cache
from bsl_dependencies import Dependencies, DESCRIPTOR
from bsl_install import AnalyzerInstall, BslActivity, VERSION
from storage import (checked, runtime, in_workspace, is_removal_name, temporary_directory, process_env,
                     temp_parent, workspace_service_dirs)
from reader_core import core
import threading
import tomllib
from queue import SimpleQueue
import weakref
from contextlib import contextmanager, suppress

EXCLUDED_DIRS = frozenset({'.git', '.build', '.bettertools', '.metadata', '.better-tools', '.local', 'node_modules'})
# The files that the analyzer reads itself, the first one found wins.
SETTINGS = ("bsl-analyzer.toml", ".bsl-analyzer.json", ".bsl-language-server.json")
# Report undeclared names in projects without their own settings (#38).
UNRESOLVED_NAME = True
# What the pinned release knows without the help of an installed platform.
BUILTIN_PLATFORM = "8.3.27.2214"
INITIALIZE_IDLE = 180
INITIALIZE_POLL = 2


def command(executable):
    return [str(executable), "lsp", "--mode", "stdio"]


def same_volume(first, second):
    return first.drive.lower() == second.drive.lower()


def analyzer_environment(cache):
    # 大型配置启动时并行读取会造成磁盘访问峰值。只限制本次分析器进程。
    env = os.environ.copy()
    cores = os.cpu_count() or 1
    workers = str(max(1, min(8, (cores - 2) // 2)))
    env.setdefault('BSL_VFS_READERS', '2' if cores <= 8 else '4')
    env.setdefault('BSL_LSP_WORKERS', workers)
    env.setdefault('RAYON_NUM_THREADS', workers)
    if cache:
        env['BSL_PLATFORM_HELP_CACHE_DIR'] = str(cache)
    return env


def _candidates(root, locked, forms, stream=False, descend=None, *, strict=False):
    # The native inventory returns the complete list. The panel needs the first file immediately.
    if core and not stream:
        yield from core.modules(root, set(EXCLUDED_DIRS), locked, forms)
        return
    folders = [root]
    while folders:
        if stream:
            yield {}
        folder = folders.pop()
        try:
            with os.scandir(folder) as entries:
                for index, entry in enumerate(entries):
                    if stream and index and index % 256 == 0:
                        yield {}
                    if is_removal_name(entry.name):
                        continue
                    # Do not follow symlinks or Windows directory junctions.
                    if entry.is_symlink() or (os.name == 'nt' and
                            entry.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                        continue
                    name = entry.name.lower()
                    if entry.is_dir(follow_symlinks=False):
                        if name not in EXCLUDED_DIRS and entry.path not in locked and (not descend or descend(entry.path)):
                            folders.append(entry.path)
                    elif (name.endswith('.bsl') or (forms and entry.name == 'Form.xml')
                          or (stream and name.endswith('module.bin'))) and entry.is_file():
                        yield entry.path
        except OSError:
            if strict or not stream or folder == root:
                raise
            yield dict(skipped=True)


def project_module(dump, rel, *, skip=()):
    """Check one MCP path against the inventory rules, including absent module slots."""
    path = dump.path(rel)
    root = dump.source_root
    if (path.suffix.lower() != ".bsl" or not path.is_relative_to(root)
            or path.relative_to(dump.root).as_posix() != rel
            or any(path.is_relative_to(folder) for folder in skip)
            or any(part.lower() in EXCLUDED_DIRS for part in path.relative_to(root).parts[:-1])):
        raise ValueError(tr("Недопустимый путь модуля"))

    # On case-insensitive volumes (notably macOS), different spellings can
    # reach the same nested project even when Path.is_relative_to is false.
    nested_ids = set()
    for folder in skip:
        with suppress(FileNotFoundError, NotADirectoryError):
            entry = os.stat(folder)
            nested_ids.add((entry.st_dev, entry.st_ino))

    # Like _candidates, reject links and Windows reparse points at every level.
    current = root
    for part in path.relative_to(root).parts:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            break  # module_slots.missing verifies the registered owner before use.
        if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or (info.st_dev, info.st_ino) in nested_ids
                or (current == path and not stat.S_ISREG(info.st_mode))):
            raise ValueError(tr("Недопустимый путь модуля"))
    return path


def project_files(dump, *, include_form_slots=False, include_locked=False, skip=()):
    support = dump.support
    if not include_locked and (support.locked or support.error):
        return
    root = dump.source_root
    if not root.is_dir() or root.resolve() != root:
        return
    locked = set(skip)
    if not include_locked:
        locked.update(support.locked_folders(root))
    for candidate in _candidates(root, locked, include_form_slots):
        module = Path(candidate).relative_to(dump.root)
        if module.name == "Form.xml":
            # 空的表单模块在平台导出中没有文件。只给模块列表补上可写槽位，搜索仍读取实际文件。
            form = module
            if len(form.parts) < 4 or form.parts[-4] not in ("Forms", "CommonForms") or form.parts[-2] != "Ext":
                continue
            module = form.with_suffix("") / "Module.bsl"
            path = dump.root / module
            descriptor = (dump.root / form.parents[1]).with_suffix(".xml")
            if path.exists() or path.resolve() != path or not descriptor.is_file():
                continue
        rel = module.as_posix()
        if include_locked or dump.permission(rel, support=support)[0]:
            yield rel


def _search_files(dump, skip, panel, scope, folder, opened, *, strict=False):
    # Narrow the walk without trusting paths from the browser or bypassing directory exclusions.
    root = dump.source_root
    if dump.external and not root.exists() and dump.path(dump.external).is_file():
        return
    if not root.is_dir() or root.resolve() != root:
        raise ValueError(tr("Каталог проекта недоступен"))

    def descend(path):
        prefix = scope + Path(path).relative_to(dump.root).as_posix() + "/"
        if opened is not None:
            return any(p.startswith(prefix) for p in opened)
        return prefix.startswith(folder) or folder.startswith(prefix)

    restrict = descend if folder or opened is not None else None
    for candidate in _candidates(root, set(skip), False, bool(panel), restrict, strict=strict):
        if isinstance(candidate, dict):
            yield candidate
            continue
        if panel:
            yield {}
        module = Path(candidate).relative_to(dump.root)
        binary = module.suffix.lower() == ".bin"
        rel = (module.with_suffix(".bsl") if binary else module).as_posix()
        path = scope + rel
        if not path.startswith(folder) or opened is not None and path not in opened:
            continue
        if binary:
            if "Ext" in module.parts and not (dump.root / rel).is_file():
                yield dict(unavailable=path)
        else:
            yield rel


def _positions(line, normalize, pattern):
    """Map casefold expansions back to the original text and Monaco's UTF-16 columns."""
    folded = normalize(line)
    offsets = None
    if len(folded) != len(line):
        offsets = [i for i, char in enumerate(line) for _ in normalize(char)]
    previous, column = 0, 1
    for match in pattern.finditer(folded):
        start, end = match.span()
        if offsets:
            start, end = offsets[start], offsets[end - 1] + 1
        if start < previous:
            continue
        column += len(line[previous:start].encode("utf-16-le", "surrogatepass")) // 2
        value = line[start:end]
        yield dict(column=column, before=line[max(0, start - 70):start], match=value, after=line[end:end + 120])
        previous = end
        column += len(value.encode("utf-16-le", "surrogatepass")) // 2


def search_code(dump, query, case_sensitive, limit, skip=(), *, panel=None, scope="", folder="", opened=None,
                whole_word=False, drafts=None, busy=False):
    normalize = (lambda s: s) if case_sensitive else str.casefold
    needle = normalize(query)
    literal = re.escape(needle)
    if whole_word:
        if re.match(r"\w", query[0]):
            literal = r"(?<!\w)" + literal
        if re.match(r"\w", query[-1]):
            literal += r"(?!\w)"
    pattern = re.compile(literal)
    matches, locked, unread = [], [], []

    def result(truncated):
        rows = matches + locked
        response = dict(results=rows[:limit], truncated=truncated or len(rows) > limit)
        if unread:
            response.update(unread=unread[:20], unreadTotal=len(unread))
        return response

    support = dump.support

    def unreadable(rel):
        if panel:
            panel(skipped=True)
        else:
            unread.append(rel)

    def add(rel, lines, revision):
        read_only = None
        info = {}
        for number, line in lines:
            if panel and whole_word:
                panel()
            if read_only is None:
                # A configuration-wide lock overrides every object rule.
                read_only = support.locked or not dump.permission(rel, support=support)[0]
                if read_only:
                    info["readOnly"] = True
                if panel:
                    info["revision"] = revision()
                    if busy:
                        info["reason"] = tr("Проект занят")
            if read_only and len(locked) > limit:
                break
            positions = _positions(line, normalize, pattern) if panel else [dict(text=line)]
            for position in positions:
                if len(matches) == limit:
                    return True
                hit = dict(modulePath=scope + rel, line=number, **position, **info)
                if not panel and read_only:
                    locked.append(hit)
                else:
                    matches.append(hit)
                if panel:
                    panel(hit)
        # None tells the native search that even the literal was absent.
        # A rejected word boundary must not rule out a longer query.
        return None if read_only is None else False

    def python_file(rel):
        try:
            raw = dump.path(rel).read_bytes()
            source = raw.decode("utf-8-sig")
            if panel and drafts and scope + rel in drafts:
                source = drafts[scope + rel]
            source = source.replace("\r\n", "\n").replace("\r", "\n")
        except (OSError, ValueError):
            unreadable(rel)
            return False
        if panel:
            panel(checked=True)
            if case_sensitive and needle not in source:
                return False
        rows = source.split("\n") if panel else source.splitlines()
        lines = ((i, line) for i, line in enumerate(rows, 1) if needle in normalize(line))
        return add(rel, lines, lambda: sha256(raw).hexdigest())

    truncated = False

    def receive(checked, rel, revision, lines, state):
        nonlocal truncated
        if panel:
            if checked:
                panel(checked=checked)
            else:
                panel()
        if state == "binary":
            panel(unavailable=scope + rel)
        elif state == "draft":
            truncated = python_file(rel)
        elif state:
            unreadable(rel)
        elif lines:
            # Ordinary case folding is byte-exact. Only exceptional rows need
            # a second substring check. _positions also checks word boundaries.
            confirmed = ((i, line) for i, line, rare in lines if not rare or needle in line.casefold())
            truncated = add(rel, confirmed, lambda: revision)
        return truncated

    index = getattr(dump, "module_index", None) if core else None
    if index is not None and not dump.external and not re.search(r"[\ud800-\udfff]", needle):
        root = dump.source_root
        if not root.is_dir() or root.resolve() != root:
            raise ValueError(tr("Каталог проекта недоступен"))
        texts = {}
        if panel and drafts:
            for path, text in drafts.items():
                if path.startswith(scope) and not re.search(r"[\ud800-\udfff]", path):
                    texts[path[len(scope):]] = None if re.search(r"[\ud800-\udfff]", text) else text
        # Substring candidates can fail the subsequent Python word test.
        line_limit = 0 if panel and whole_word else limit + 1
        index.search(root, set(EXCLUDED_DIRS), set(skip), needle, bool(case_sensitive), bool(panel),
                     line_limit, texts, (scope, folder, opened), receive)
        return result(truncated)

    files = _search_files(dump, skip, panel, scope, folder, opened)
    for item in files if panel else sorted(files):
        if isinstance(item, dict):
            panel(**item)
        elif python_file(item):
            return result(True)
    return result(False)


def anchor_paths(data, folder):
    # 临时配置文件的相对路径仍从项目目录算起。
    def anchor(entry, *keys):
        for key in keys:
            if not isinstance(entry, dict):
                return
            parent, entry = entry, entry.get(key)
        if isinstance(entry, str):
            parent[key] = (folder / entry).as_posix()

    for name in ("platformHelp", "platform_help"):
        anchor(data, name, "path")
    for name in ("extensions", "externals"):
        entries = data.get(name)
        for i, entry in enumerate(entries if isinstance(entries, list) else []):
            if isinstance(entry, str):
                entries[i] = (folder / entry).as_posix()
            else:
                for key in ("path", "configurationRoot", "configuration_root"):
                    anchor(entry, key)
    for key in ("path", "directory"):
        anchor(data, "diagnostics", "baseline", key)
    anchor(data, "search", "baseline", "embedding", "tokenizerFile")


def analysis_paths(folder, configuration, attached, rules, temp, *, tuned=False, other=()):
    # 设置页和启动线程必须对是否使用临时目录作出相同的判断。
    excluded = [path for path in workspace_service_dirs()
                if any(path.is_relative_to(root) for root in (folder, *other))]
    skipped = [folder / name for name in (".git", "build", ".vscode")] if configuration else []
    if temp and not same_volume(folder, temp) and any(path.exists() for path in skipped):
        tuned = False
    if attached or excluded or tuned or rules:
        return excluded, skipped, tuned


class LanguageServer:
    @staticmethod
    def configuration_dump(dump):
        return getattr(dump, "sheet_configuration" if getattr(dump, "external", None) else "base_dump", None)

    def __init__(self, dump, analyzer_host=None, dependencies=(), *, install=None, events=None,
                 configuration=False, platform_version="", rules=None, severity=None, nested=()):
        from bsl_settings import ANALYZER_CODES
        self.rules = rules or {}
        self.severity = severity or {}
        self.disabled = frozenset(code for code, enabled in self.rules.items() if not enabled)
        self.analyzer_rules = {k: v for k, v in self.rules.items() if k in ANALYZER_CODES}
        self.skip_analyzer = ANALYZER_CODES <= self.disabled
        self.install = install or AnalyzerInstall(runtime(dump.root), analyzer_host is not None)
        self.events = events
        self.reason = ""
        self.preparing = None
        self.provider = ""
        self.activity = None
        self.dump = dump
        self.callers = Dependencies(dump, lambda: project_files(dump, skip=nested))
        self.analyzer_host = analyzer_host
        self.dependencies = dependencies
        self.base_dump = self.configuration_dump(dump) or (dependencies[0].base_dump if dependencies else None)
        self.configuration = configuration
        # The analyzer would read a short version such as 8.3 as 8.3.0.
        self.platform_version = platform_version if re.fullmatch(r"\d+(\.\d+){2,3}", platform_version) else ""
        self.platform = None
        self.help_dir = None
        self.track_publication = True
        self.external_root = None
        self.json_warnings = {}
        self.analysis_dir = None
        self.loaded = threading.Event()
        self.closed = False
        self.writer = threading.Lock()
        self.requests = threading.Lock()
        self.documents = weakref.WeakValueDictionary()
        self.lifecycle = threading.Lock()
        self.pending = {}
        self.serial = 0
        self.versions = {}
        self.reports = {}
        self.document_serial = 0
        self.pull = False
        self.process = None
        self.state = 'idle'
        self.version = ''
        self.diagnostics = False
        self.quick_fixes = False
        self.document_highlight = False

    @property
    def skip_checks(self):
        from module_rules import CODES
        return self.skip_analyzer and all(code in self.disabled for code in CODES)

    def update_local_rules(self, rules, severity=None):
        # The Rust configuration is fixed at startup. Local checks read one immutable set per request.
        from bsl_settings import ANALYZER_CODES
        if self.analyzer_rules != {k: v for k, v in rules.items() if k in ANALYZER_CODES}:
            return False
        self.disabled = frozenset(code for code, enabled in rules.items() if not enabled)
        self.rules = rules
        self.severity = severity or {}
        return True

    def _startup_status(self):
        if self.state == "starting" and (stage := self.preparing):
            label, started = stage
            seconds = int(time.monotonic() - started)
            return dict(reason=tr("{stage} · {seconds} с", dict(stage=tr(label), seconds=seconds)),
                        elapsedSeconds=seconds)
        return dict(reason=render(self.reason))

    def _preparing(self, label, started):
        with self.lifecycle:
            if self.state != "starting" or self.preparing and self.preparing[0] == label:
                return
            self.preparing = label, started
            if self.activity:
                log = self.activity.log
                log.current.update(title=tr(label))
                log.publish(log.snapshot())

    def status(self):
        with self.lifecycle:
            if self.state == 'idle' and not self.closed:
                self.state = 'starting'
                if not os.environ.get("ONEC_NO_LSP"):
                    self.activity = BslActivity("bsl-start", tr("BSL Analyzer · Запуск"), 3)
                    self.activity.log.step(tr("Проверка файла анализатора"))
                threading.Thread(target=in_workspace(localized(self._start)), daemon=True).start()
            return dict(state=self.state, version=self.version, diagnostics=self.diagnostics,
                        documentHighlight=self.document_highlight,
                        **self._startup_status(), provider=self.provider, release=VERSION,
                        asset=self.install.asset.name if self.install.available() and self.provider != "module" else "")

    def _fail(self, reason, state="failed"):
        with self.lifecycle:
            # Electron 关闭窗口时先断开所有通道，再关闭工作区。这是正常退出。
            if self.closed or self.reason or (self.analyzer_host and self.analyzer_host.closed):
                return
            self.reason = reason
            if self.activity:
                self.activity.finish("error", reason)
            self.state = state
            # 显式禁用分析器时没有启动任务，也不应把它记为安装缺失警告。
            if self.events and not (state == "missing" and os.environ.get("ONEC_NO_LSP")):
                self.events.add("warning" if state == "missing" else "error", "BSL", reason, self.provider)

    def _external_snapshot(self, root):
        # The analyzer expects exactly one descriptor per external root. Its real
        # parent can contain other EPFs or even the whole workspace.
        target = root / "external"
        target.mkdir()
        descriptor = self.dump.path(self.dump.external)
        shutil.copyfile(descriptor, target / descriptor.name)
        self.external_root = target
        self._refresh_external()
        return target

    def _refresh_external(self):
        """Saved modules and forms reach the copy that the analyzer reads."""
        for candidate in _candidates(self.dump.source_root, set(), True):
            rel = Path(candidate).relative_to(self.dump.root)
            source, destination = self.dump.path(rel.as_posix()), self.external_root / rel
            if not destination.is_file() or not filecmp.cmp(source, destination):
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)

    @staticmethod
    def _configuration_snapshot(source, target):
        # On direct open [source].exclude would also remove the EPF root
        # inside Workspace metadata. Only mirror the overlapping source root.
        from sources import inventory
        for rel in inventory(source):
            if rel.lower().endswith((".xml", ".bsl")):
                destination = target / rel
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / rel, destination)
        return target

    def _own_settings(self):
        return next((f for name in SETTINGS if (f := self.dump.source_root / name).is_file()), None)

    def _default_help(self):
        own = self._own_settings()
        return not (os.environ.get("BSL_PLATFORM_HELP_CORPUS")
                    or own and re.search("platform_?help|extends", own.read_text("utf-8", "replace"), re.I))

    def _platform_data(self):
        """Whose platform data the analyzer has read at its start, None if that is not known."""
        if not self.help_dir or self.version != VERSION or not self._default_help():
            return None
        try:
            manifest = checked(package(self.help_dir) / "manifest.json")
            version = json.loads(manifest.read_bytes()).get("platform_version")
            return dict(version=version, source="installed")
        except (OSError, ValueError, AttributeError):
            return dict(version=BUILTIN_PLATFORM, source="builtin")

    def _apply_rules(self, parameters, *, extends=False):
        for code, value in self.analyzer_rules.items():
            if value is not False and isinstance(parameters.get(code), dict):
                value = parameters[code] | (value if isinstance(value, dict) else {})
            # A child TOML table merges with a parent table, whereas true would
            # erase its thresholds after the user switched a rule off and back on.
            parameters[code] = {} if extends and value is True else value

    def _analysis_root(self):
        folder = self.dump.source_root
        if not folder.is_dir() or folder.resolve() != folder:
            raise ValueError(tr.shared("Недоступна папка модулей"))
        base = self.base_dump.source_root if self.base_dump is not None else folder
        if self.base_dump is not None and (not base.is_dir() or base.resolve() != base):
            raise ValueError(tr.shared("Недоступна основная конфигурация"))

        # Without a main configuration the analyzer needs the folder of an extension itself as its root.
        # An external object then gets only the version: the names of its configuration are not visible.
        known = self.configuration or self.base_dump is not None
        own = self._own_settings()
        tuned = not own and (
            known and UNRESOLVED_NAME or (known or self.dump.external) and self.platform_version)
        paths = analysis_paths(folder, self.configuration, self.base_dump is not None, self.analyzer_rules,
                               temp_parent(), tuned=tuned, other=[base, *(d.source_root for d in self.dependencies)])
        if paths is None:
            return folder
        excluded, skipped, tuned = paths
        alone = (tuned or bool(self.analyzer_rules)) and not known

        # 准备期间目录由启动线程持有，关闭窗口不用等外部处理的快照。
        directory = temporary_directory(prefix="better-tools-bsl-", ignore_cleanup_errors=True)
        root = Path(directory.name).resolve()
        try:
            self._write_settings(root, base, own, tuned, alone, excluded, skipped)
            with self.lifecycle:
                if not self.closed:
                    self.analysis_dir = directory
                    return root
        finally:
            if self.analysis_dir is not directory:
                directory.cleanup()
        return root

    def _write_settings(self, root, base, own, tuned, alone, excluded, skipped):
        folder = self.dump.source_root

        def quoted(path):
            return json.dumps(path.as_posix(), ensure_ascii=False)

        def analysis_path(path, name):
            if self.dump.external and root.is_relative_to(path):
                return self._configuration_snapshot(path, root / name)
            return path

        if self.dump.external and self.base_dump is not None:
            base = analysis_path(base, "base")
            excluded = []
        elif alone:
            excluded = []

        config = folder / "bsl-analyzer.toml"
        settings = f"extends = {quoted(config)}\n" if config.is_file() else ""
        parameters = {"UnresolvedName": UNRESOLVED_NAME} if tuned and not alone else {}
        if own and own.suffix == ".json":
            from bsl_settings import json_options
            data, versions, parameters, self.json_warnings = json_options(own, self.configuration, excluded, skipped, root)
            if data is not None:
                self._apply_rules(parameters)
                anchor_paths(data, folder)
                data["configurationRoot"] = folder.as_posix()
                (root / own.name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                return
            for key, value in versions.items():
                settings += f"{key} = {json.dumps(value, ensure_ascii=False)}\n"
        if tuned and self.platform_version:
            settings += f'min_platform_version = "{self.platform_version}"\n'
        if (tuned or self.analyzer_rules or excluded) and same_volume(folder, root):
            excluded += skipped
        settings += "[source]\n" if alone else f"[source]\nroot = {quoted(base)}\n"
        if self.base_dump is not None or alone:
            # Never import another project's own edges. Each process receives
            # only the roots explicitly selected by its consumer.
            names = [f"dependency{i}" for i in range(len(self.dependencies))]
            extensions = [
                f'{{ name = "{name}", path = {quoted(analysis_path(d.source_root, name))}, scope = "InfoBase" }}'
                for name, d in zip(names, self.dependencies)
            ]
            edges = f", dependsOn = {json.dumps(names)}" if names else ""
            externals = []
            if self.dump.external:
                path = self._external_snapshot(root)
                externals.append(f'{{ name = "external", path = {quoted(path)}{edges} }}')
            else:
                extensions.append(f'{{ name = "extension", path = {quoted(folder)}, scope = "InfoBase"{edges} }}')
            settings += f"extensions = [{', '.join(extensions)}]\nexternals = [{', '.join(externals)}]\n"
        if excluded:
            # extends 会整组替换数组。直接打开时保留项目原有的相对排除目录。
            if self.base_dump is None and config.is_file():
                source = tomllib.loads(config.read_text("utf-8-sig")).get("source", {})
                entries = source.get("exclude", [])
                if not isinstance(entries, list):
                    raise ValueError(tr.shared("Ожидается список путей в source.exclude"))
                for entry in entries:
                    if not isinstance(entry, str) or not entry.strip() or Path(entry).anchor:
                        raise ValueError(tr.shared("Неверный путь в source.exclude"))
                    excluded.append(folder / entry)
            # exclude 只接受相对配置文件的目录。服务目录和临时配置始终在工作区的同一卷上。
            paths = [Path(os.path.relpath(path, root)).as_posix() for path in excluded]
            settings += f"exclude = {json.dumps(paths, ensure_ascii=False)}\n"
        self._apply_rules(parameters, extends=config.is_file())
        if parameters:
            settings += "[diagnostics.parameters]\n"
            for code, value in sorted(parameters.items()):
                if isinstance(value, dict):
                    fields = ", ".join(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in value.items())
                    settings += f"{code} = {{ {fields} }}\n"
                else:
                    settings += f"{code} = {str(value).lower()}\n"
        (root / "bsl-analyzer.toml").write_text(settings, encoding="utf-8")

    def _start(self):
        try:
            try:
                self.provider, executable = self.install.select()
            except FileNotFoundError as exc:
                self._fail(error_text(exc), "missing")
                return
            cache = help_cache()
            started = time.monotonic()

            def waiting():
                self._preparing(tr.mark("Другой проект готовит справку платформы"), started)

            # 自定义构建只能在 initialize 之后确认版本，不能按可执行文件为每次编译保存一份帮助。
            version = VERSION if self.provider in ("upstream", "module") and self._default_help() else None
            with startup_cache(cache, version, self.callers.stopped, waiting) as selected:
                self.help_dir, self.track_publication = selected
                try:
                    reply = self._initialize(executable)
                except (OSError, ValueError, RuntimeError, AttributeError) as exc:
                    # Stop the writer before releasing its cache to the next project.
                    self._start_failed(exc)
                    return
            if self.closed or reply is None:
                return
            capabilities = reply.get('capabilities') or {}
            self.pull = capabilities.get('diagnosticProvider') is not None
            self.document_highlight = capabilities.get('documentHighlightProvider') not in (None, False)
            self.quick_fixes = bool(capabilities.get('codeActionProvider'))
            self._send(method='initialized',params={})
            self.diagnostics = True
            with self.lifecycle:
                self.preparing = None
                if self.activity and self.state == "starting":
                    self.activity.log.step(tr("Индексация модулей и метаданных"))
            if not self.loaded.wait(300):
                raise RuntimeError(tr.shared('Истекло время загрузки проекта BSL Analyzer.'))
            with self.lifecycle:
                if not self.closed and self.state == 'starting':
                    self.state = 'ready'
                    if self.activity:
                        self.activity.finish("done", tr("BSL Analyzer {version} готов", {'version': self.version}))
        except (OSError, ValueError, RuntimeError, AttributeError) as exc:
            self._start_failed(exc)

    def _start_failed(self, exc):
        reason = error_text(exc) or tr.shared("Истекло время ожидания ответа BSL Analyzer.")
        self._fail(tr.shared("Не удалось запустить BSL Analyzer. {reason}", {'reason': reason}))
        self.close()

    def _initialize(self, executable):
        with self.lifecycle:
            # cancel_start 在调用 close 前已经发布了取消状态，不能再启动进程。
            if self.closed or self.state != "starting":
                return None
            self.preparing = None
            if self.activity:
                self.activity.log.step(tr("Запуск языкового сервера"))
        folder = self._analysis_root()
        with self.lifecycle:
            # A cancelled start must not launch a process after the settings are ready.
            if self.closed or self.state != "starting":
                return None
            if self.analyzer_host:
                self.process = self.analyzer_host.open(self.provider, executable, self.help_dir)
            else:
                self.process = subprocess.Popen(
                    command(executable),
                    cwd=Path(__file__).parent, env=process_env(analyzer_environment(self.help_dir)),
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        threading.Thread(target=localized(self._read), daemon=True).start()
        uri = folder.as_uri()
        capabilities = dict(workspace=dict(workspaceFolders=True),
            textDocument=dict(diagnostic=dict(dynamicRegistration=False),
                publishDiagnostics=dict(versionSupport=True),
                codeAction=dict(codeActionLiteralSupport=dict(codeActionKind=dict(valueSet=['quickfix']))),
                completion=dict(completionItem=dict(snippetSupport=True,
                documentationFormat=['markdown', 'plaintext'])),
                hover=dict(contentFormat=['markdown','plaintext']),
                signatureHelp=dict(signatureInformation=dict(parameterInformation=dict(labelOffsetSupport=True)))))
        reply = self._request('initialize', dict(processId=os.getpid(), rootUri=uri,
            workspaceFolders=[dict(uri=uri, name=folder.name)],
            clientInfo=dict(name='better tools',version='1'), capabilities=capabilities), INITIALIZE_IDLE)
        self.version = (reply.get('serverInfo') or {}).get('version', '')
        self.platform = self._platform_data()
        return reply

    def _wait_initialize(self, future, idle):
        cache = self.help_dir
        started = progress = time.monotonic()
        previous = None
        limit = idle
        while not future.done():
            try:
                return future.result(INITIALIZE_POLL)
            except TimeoutError:
                if self.closed or self.process.poll() is not None:
                    raise RuntimeError(tr.shared("BSL Analyzer закрыл канал связи.")) from None
                current = extracted(cache, self.process, publication=self.track_publication)
                now = time.monotonic()
                if future.done():
                    break
                if current is not None and current != previous:
                    scratch, _ = current
                    # 0.4.10 解压后只读解析页面，再删除目录并发布 auto。解析期间无写入，仍须限制挂起时间。
                    limit = 3 * idle if scratch else idle
                    if previous is not None or scratch:
                        self._preparing(tr.mark("Готовится справка платформы"), started)
                        progress = now
                    previous = current
                if now - progress >= limit:
                    raise RuntimeError(tr.shared("Истекло время ожидания ответа BSL Analyzer.")) from None
        return future.result()

    def cancel_start(self, token):
        with self.lifecycle:
            if self.state != "starting" or not self.activity or token != self.activity.log.control.token:
                return False
            self.state = "cancelled"
            self.reason = tr.shared("Запуск BSL Analyzer отменён.")
            self.activity.finish("cancelled", self.reason)
        self.close()
        return True

    def close(self):
        with self.lifecycle:
            if self.closed:
                return
            self.closed = True
            self.callers.stopped.set()
            if self.state != "cancelled":
                self.state = 'failed'
            self.loaded.set()
            process = self.process
        try:
            if process and process.poll() is None:
                if self.analyzer_host:
                    process.close()
                    return
                try:
                    # Если анализатор перестал читать, запись держит замок, пока его процесс не завершён.
                    if not self.writer.acquire(timeout=2):
                        raise subprocess.TimeoutExpired("BSL Analyzer", 2)
                    try:
                        process.stdin.close()
                    finally:
                        self.writer.release()
                    process.wait(timeout=2)
                except (OSError,subprocess.TimeoutExpired):
                    process.kill()
                    process.wait()
        finally:
            # wait() 不会关闭管道，子进程提前退出时也要释放两个句柄。
            if process and not self.analyzer_host:
                with self.writer, suppress(OSError):
                    process.stdin.close()
                with suppress(OSError):
                    process.stdout.close()
            if self.analysis_dir:
                self.analysis_dir.cleanup()

    def _send(self, **payload):
        wire = json.dumps(dict(jsonrpc='2.0', **payload),ensure_ascii=False).encode()
        with self.writer:
            if self.closed:
                raise RuntimeError('BSL session closed')
            data = b'Content-Length: %d\r\n\r\n' % len(wire) + wire
            if self.analyzer_host:
                self.process.send(data)
                return
            self.process.stdin.write(data)
            self.process.stdin.flush()

    def _answer(self, replies):
        with suppress(OSError, RuntimeError):
            while (reply := replies.get()) is not None:
                self._send(**reply)

    def _read(self):
        reason = ""
        pipe = self.process.stdout
        # Читающий поток не должен ждать записи: анализатор не примет её, пока мы не прочитаем его вывод.
        replies = SimpleQueue()
        threading.Thread(target=localized(self._answer), args=(replies,), daemon=True).start()
        try:
            while True:
                headers = {}
                while line := pipe.readline().strip():
                    key, value = line.split(b':',1)
                    headers[key.lower()] = value.strip()
                if b'content-length' not in headers:
                    break
                msg = json.loads(pipe.read(int(headers[b'content-length'])))
                if 'id' not in msg:
                    if msg.get('method') == 'textDocument/publishDiagnostics':
                        params = msg['params']
                        key = (params['uri'], params.get('version'))
                        with self.requests:
                            pending = self.reports.get(key)
                            if pending is not None:
                                if pending.done():
                                    self.reports[key] = pending = Future()
                                pending.set_result(params['diagnostics'])
                    elif msg.get('method') == '$/progress':
                        params = msg.get('params', {})
                        if params.get('token') == 'bslAnalyzer/Loading' and params.get('value', {}).get('kind') == 'end':
                            self.loaded.set()
                    continue
                if 'method' in msg:
                    method = msg['method']
                    if method == 'workspace/configuration':
                        replies.put(dict(id=msg['id'],result=[{} for _ in msg['params']['items']]))
                    elif method in ('window/workDoneProgress/create','client/registerCapability','window/showMessageRequest'):
                        replies.put(dict(id=msg['id'],result=None))
                    else:
                        replies.put(dict(id=msg['id'],error=dict(code=-32601,message='Unsupported request')))
                    continue
                future = self.pending.pop(msg['id'], None)
                if future:
                    if 'error' in msg:
                        future.set_exception(RuntimeError(msg['error'].get('message','LSP error')))
                    else:
                        future.set_result(msg.get('result'))
        except (ValueError, OSError, RuntimeError) as exc:
            reason = error_text(exc)
        finally:
            replies.put(None)
            if not self.closed:
                reason = reason or getattr(self.process, "reason", "")
                code = self.process.poll()
                self._fail(reason or (tr.shared("BSL Analyzer завершился с кодом {code}.", {'code': format(code)}) if code is not None
                                      else tr.shared("BSL Analyzer закрыл канал связи.")))
            self.loaded.set()
            for future in list(self.pending.values()) + list(self.reports.values()):
                if not future.done():
                    future.set_exception(RuntimeError('BSL Analyzer closed'))

    def _request(self, method, params, timeout=6):
        with self.requests:
            self.serial += 1
            key = self.serial
            self.pending[key] = future = Future()
        try:
            self._send(id=key,method=method,params=params)
            if method == "initialize":
                return self._wait_initialize(future, timeout)
            return future.result(timeout)
        except TimeoutError:
            self._send(method='$/cancelRequest',params=dict(id=key))
            raise
        finally:
            self.pending.pop(key,None)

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

    def _diagnose(self, uri, rel, text):
        severity = self.severity
        result = self._collect_diagnostics(uri, rel, text)
        for item in result["items"]:
            if item.get("code") in severity:
                item["severity"] = severity[item["code"]]
        return result

    def _collect_diagnostics(self, uri, rel, text):
        from module_rules import check
        from module_slots import filter_diagnostics
        if self.skip_analyzer:
            return dict(items=check(text, rel, self.dump, disabled=self.disabled))
        if self.pull:
            report = self._request('textDocument/diagnostic', dict(textDocument=dict(uri=uri)), 60)
            items = report.get('items') if isinstance(report, dict) else None
        else:
            version, _ = self.versions[uri]
            items = self.reports[uri, version].result(60)
        if not isinstance(items, list):
            raise RuntimeError('Incomplete diagnostic report')
        # Do not send related document URIs or code actions to the renderer.
        items = [item for item in filter_diagnostics(rel, text, items, self.dump)
                 if item.get("code") not in self.disabled]
        fixes = self._fixable(uri, items)
        # The analyzer has no quick fixes for our own rules.
        return dict(items=[dict({k: d[k] for k in ('range','severity','message','code','tags') if k in d},
                                quickFix=self._key(d) in fixes) for d in items + check(text, rel, self.dump, disabled=self.disabled, existing=items)])

    def _check_file(self, uri, rel, path, saved=False):
        """MCP checks disk under the document lock. The last LSP buffer may lag even a clean tab."""
        def lines(value):
            return value.replace('\r\n', '\n').replace('\r', '\n')

        version, draft = self.versions.get(uri, (0, None))
        if version and not saved:
            return dict(open=True)
        raw = path.read_bytes()
        text = lines(raw.decode('utf-8-sig'))
        if not saved:
            self.callers.remember(rel, text)
        if version and lines(draft) == text:
            text = draft
        # The last report may be older than changes in other modules.
        if not self.skip_analyzer:
            self._sync(uri, text, force=True)
        try:
            result = dict(self._diagnose(uri, rel, text), revision=sha256(raw).hexdigest(), platform=self.platform)
            if saved:
                result["textHash"] = sha256(lines(text).encode()).hexdigest()
                result.update(self.json_warnings)
                if self.disabled:
                    result["disabledByIDE"] = sorted(self.disabled)
            return result
        finally:
            if not self.skip_analyzer and not version:
                self._close_document(uri)
            elif not self.skip_analyzer and draft != text:
                self._sync(uri, draft)

    def receiver_types(self, path, text, positions):
        """Read hovers from one saved module without replacing an editor draft."""
        uri = path.as_uri()
        with self.requests:
            lock = self.documents.setdefault(uri, threading.Lock())
        with lock:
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
        if self.external_root and action in ('close','checkFile'):
            self._refresh_external()
        if (action == 'diagnostic' or action == 'checkFile' and not body.get('saved')) and not self.dump.permission(
                path.relative_to(self.dump.root))[0]:
            return dict(skipped=True,items=[])
        # Serialize the open/change/request/close sequence per file. A project
        # check must not hold up completion in an unrelated editor.
        with self.requests:
            lock = self.documents.setdefault(uri, threading.Lock())
        preview = body.get('preview') is True and action in (
            'diagnostic', 'hover', 'signatureHelp', 'documentHighlight')
        with lock, self._preview_buffer(uri, preview):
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
                    return self._check_file(uri, body['path'], path, True)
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
