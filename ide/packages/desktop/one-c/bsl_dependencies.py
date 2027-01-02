"""Per-language-server dependency candidates. Only the analyzer decides whether a call is valid."""
from collections import defaultdict
from itertools import islice
import re
import threading

from module_methods import TOKEN
from reader_core import core
from storage import in_workspace


def interface(text):
    """Ignore bodies, offsets, whitespace and comments. Retain overloads in conditional branches."""
    from usages import HEAD

    result = defaultdict(list)
    for head in HEAD.finditer(text):
        signature = []
        # Start at the declaration, not at the beginning of the module. In particular a
        # quoted default may contain // or a closing parenthesis.
        for match in TOKEN.finditer(text, head.start()):
            word = match[0].lower()
            if word.startswith("//"):
                continue
            if word in ("экспорт", "export"):
                result[head[1].lower()].append(tuple(signature))
                break
            if match.start() >= head.end() and signature and signature[-1] == ")":
                break
            if word == ";" or (match.start() >= head.end() and word == "("):
                break
            signature.append(word)
    for decl in re.finditer(r"^[^\S\n]*(?:перем|var)\s+([^;\r\n/]+)", text, re.I | re.M):
        for name in re.findall(r"(\w+)\s+(?:экспорт|export)\b", decl[1], re.I):
            result[name.lower()].append(("var",))
    return dict(result)


class PythonCalls:
    """Same candidates in source checkouts without the native reader."""
    def __init__(self):
        self.files = {}

    def add(self, path, text):
        keys = self.files[path] = set()
        previous, receiver, bare = "", None, False
        for token in TOKEN.finditer(text):
            word = token[0]
            if word.startswith(("//", "#")):
                continue
            if word.isidentifier() or word.isdecimal():
                previous = word.lower()
                bare = receiver is None
                if not bare:
                    keys.add((".", previous))
                    if receiver:
                        keys.add((receiver, previous))
                receiver = None
                continue
            if word == "." and previous:
                keys.add((previous, ""))
            elif word == "(" and previous and bare:
                keys.add(("", previous))
            receiver = previous if word == "." else None
            previous = ""

    def extend(self, files):
        for path, file in files:
            try:
                self.add(path, file.read_text("utf-8-sig"))
            except (OSError, UnicodeError):
                continue

    def find(self, names):
        return [path for path, keys in self.files.items() if not keys.isdisjoint(names)]


CallIndex = getattr(core, "CallIndex", PythonCalls)
COMMON = re.compile(r"CommonModules/([^/]+)/Ext/Module\.bsl", re.I)
DESCRIPTOR = re.compile(r"CommonModules/([^/]+)\.xml", re.I)


def changed_names(dump, path, before, after):
    names = {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
    if not names:
        return set()
    common = COMMON.fullmatch(path)
    if not common:
        return {(".", name) for name in names}
    owner = common[1].lower()
    keys = {(owner, name) for name in names}
    try:
        descriptor = dump.path(f"CommonModules/{common[1]}.xml").read_text("utf-8-sig")
        is_global = re.search(r"<Global>\s*true\s*</Global>", descriptor, re.I)
    except (OSError, ValueError):
        is_global = True
    if is_global:
        keys.update(("", name) for name in names)
    return keys


class Dependencies:
    """Separate draft and disk baselines so a save after a live diagnosis still reaches closed files."""

    def __init__(self, dump, files):
        self.dump, self.files = dump, files
        self.drafts = {}
        self.saved = {}
        self.panel_before = {}
        self.live = CallIndex()
        self.checked = CallIndex()
        self.baseline = {}
        self.disk = None
        self.lock = threading.Lock()
        self.disk_lock = threading.RLock()
        self.stopped = threading.Event()
        self.started = False

    def _build(self, *, reset=False):
        # Never hold the editor lock while walking the dump. Watcher updates serialize
        # with this initial snapshot, including files first created during the walk.
        with self.disk_lock:
            if reset:
                self.disk = None
                self.panel_before.clear()
                with self.lock:
                    self.baseline.clear()
                    self.saved = {p: s for p, s in self.saved.items() if p in self.drafts}
                    self.checked = CallIndex()
            if self.disk is not None or self.stopped.is_set():
                return
            index, baseline = CallIndex(), {}
            files = iter(self.files())
            while batch := list(islice(files, 128)):
                if self.stopped.is_set():
                    return
                others = []
                for path in batch:
                    file = self.dump.root / path
                    if not COMMON.fullmatch(path):
                        others.append((path, file))
                        continue
                    try:
                        text = file.read_text("utf-8-sig")
                    except (OSError, UnicodeError):
                        continue
                    baseline[path] = interface(text)
                    index.add(path, text)
                index.extend(others)
            with self.lock:
                self.baseline = baseline
            self.disk = index

    def draft(self, path, text, initial=None):
        current = interface(text)
        with self.lock:
            if path not in self.drafts:
                self.saved.setdefault(path, interface(initial) if initial is not None else current)
            previous = self.drafts.get(path, self.saved[path])
            self.drafts[path] = current
            self.live.add(path, text)
            names = changed_names(self.dump, path, previous, current)
            if not self.started and current and CallIndex is not PythonCalls:
                self.started = True
                threading.Thread(target=in_workspace(self._build), daemon=True).start()
            return self._open(path, names, discarded=previous != self.saved[path])

    def _open(self, path, names, *, discarded=False):
        if not names:
            return []
        hits = {p for p in self.live.find(list(names)) if p in self.drafts}
        if discarded:
            hits.update(p for p in self.checked.find(list(names)) if p not in self.drafts)
        hits.discard(path)
        return sorted(hits)

    def close(self, path, text=None):
        with self.lock:
            previous = self.drafts.pop(path, None)
            if previous is None:
                return []
            self.live.add(path, "")
            if text is None:
                return []
            return self._open(path, changed_names(self.dump, path, previous, interface(text)), discarded=True)

    def remember(self, path, text):
        with self.lock:
            if any(signature != self.saved.get(p) for p, signature in self.drafts.items()):
                self.checked.add(path, text)
        if path not in self.saved:
            signature = interface(text)
            with self.lock:
                self.saved.setdefault(path, self.baseline.get(path, signature))

    def dependents(self, path, *, background=False, created=False):
        descriptor = DESCRIPTOR.fullmatch(path)
        file = self.dump.path(path)
        with self.disk_lock:
            if descriptor:
                names = {(descriptor[1].lower(), "")}
                # Changing Global also affects unqualified calls, in either direction.
                module = f"CommonModules/{descriptor[1]}/Ext/Module.bsl"
                source = self.dump.path(module)
                with self.lock:
                    exports = self.drafts.get(module, self.saved.get(module))
                if exports is None and source.is_file():
                    exports = interface(source.read_text("utf-8-sig"))
                names.update(("", name) for name in exports or ())
            else:
                text = file.read_text("utf-8-sig") if file.is_file() else ""
                current = interface(text)
                if self.disk is not None:
                    self.disk.add(path, text)
                with self.lock:
                    previous = self.saved.get(path, self.baseline.get(path))
                # A headless refresh must not consume the panel's next file notification.
                if background:
                    if created:
                        # The panel may already have remembered the new module's interface.
                        previous = None
                    self.panel_before.setdefault(path, previous)
                else:
                    previous = self.panel_before.get(path, previous)
                names = changed_names(self.dump, path, previous or {}, current)
                if previous is None:
                    if common := COMMON.fullmatch(path):
                        names.add((common[1].lower(), ""))
                if previous is None and self.disk is None and not background:
                    with self.lock:
                        hits = self._open(path, names, discarded=True)
                        self.saved[path] = current
                        self.panel_before.pop(path, None)
                        return hits
            if names:
                self._build()
                if self.disk is None:
                    return []
                hits = set(self.disk.find(list(names)))
            else:
                hits = set()
            with self.lock:
                hits.difference_update(self.drafts)
                if path not in self.drafts:
                    hits.update(self._open(path, names))
                if not descriptor:
                    self.saved[path] = current
                    if not background:
                        self.panel_before.pop(path, None)
        # Client/server availability can also change the checks of the module itself.
        if descriptor and source.is_file():
            hits.add(module)
        hits.discard(path)
        return sorted(hits)
