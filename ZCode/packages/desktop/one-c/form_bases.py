"""Both consumers of BasedOn share reads, but their XML rules differ."""
from dataclasses import dataclass
from itertools import islice
import re
from threading import Lock
from xml.etree import ElementTree as ET

from metadata_defaults import DESCRIPTORS
from object_kinds import object_path, plural
import reader_core
from storage import checked


def fragment(raw):
    return b"\n".join(re.findall(rb"<BasedOn>.*?</BasedOn>", raw.partition(b"<ChildObjects>")[0], re.S))


@dataclass(frozen=True, slots=True)
class Entry:
    stamp: list | None
    size: int
    refs: frozenset
    links: bytes


def project(kind, stamp, size, raw):
    refs = frozenset()
    if b"</BasedOn>" in raw:
        from metadata import xml
        try:
            items = xml(raw).findall(kind + "/Properties/BasedOn/Item")
            refs = frozenset((ref.text or "").strip() for ref in items)
        except (ValueError, ET.ParseError, LookupError):
            pass  # The preview still needs the original fragment even for malformed XML.
    return Entry(stamp, size, refs, fragment(raw))


# The renderer also reads classes whose current schema has no BasedOn property.
_CLASSES = {"Document", "Catalog", "BusinessProcess", "Task", "ChartOfCharacteristicTypes",
            "ChartOfAccounts", "ChartOfCalculationTypes", "ExchangePlan"}
_EDITABLE = {kind for kind, props in DESCRIPTORS.items() if "BasedOn" in props}
DIRECTORIES = {plural(kind): kind for kind in _CLASSES | _EDITABLE}


class Index:
    def __init__(self):
        self.lock = Lock()
        self.entries = {}
        self.indexed_configuration = None

    def _fallback(self, dump, rel, kind, stamp, limit):
        file = dump.path(rel)
        before = stamp(str(file)) if stamp else None
        old = self.entries.get(rel)
        if before and old and old.stamp == before:
            return old
        if limit is not None:
            if (size := file.stat().st_size) > limit:
                return None
            with file.open("rb") as stream:
                raw = stream.read(size + 1)
            if len(raw) != size:
                return None
        else:
            raw = file.read_bytes()
        if before and (len(raw) != before[2] or stamp(str(file)) != before):
            return None
        return project(kind, before, len(raw), raw)

    def read(self, dump, objects, stop=None, *, limit=None):
        """Only definitive file stamps allow reuse. Never cache absence or a failed read."""
        from sync_hashes import stamp_reader

        probe = getattr(reader_core.core, "form_bases", None)
        stamp = stamp_reader(dump.root)
        paths = iter(objects)
        result = {}
        with self.lock:
            while batch := list(islice(paths, 256)):
                if stop and stop():
                    return None
                native = probe if stamp and (limit is None or limit >= 4 * 1024 * 1024) else None
                if native:
                    try:
                        for folder in {rel.partition("/")[0] for rel in batch}:
                            checked(dump.root / folder)
                    except (ValueError, OSError, RuntimeError):
                        native = None
                if native:
                    rows = native(dump.root, [(rel, self.entries[rel].stamp if rel in self.entries else None)
                                              for rel in batch])
                else:
                    rows = [None] * len(batch)
                for rel, row in zip(batch, rows, strict=True):
                    kind = objects[rel]
                    if row is None:
                        try:
                            entry = self._fallback(dump, rel, kind, stamp, limit)
                        except (OSError, ValueError, RuntimeError):
                            entry = None
                    else:
                        current, data = row
                        entry = self.entries[rel] if data is None else project(kind, current, current[2], bytes(data))
                    if entry and entry.stamp:
                        self.entries[rel] = entry
                    else:
                        if limit is None:
                            self.entries.pop(rel, None)
                    result[rel] = entry
        return result

    def snapshot(self, dump, stop=None):
        if dump.external or not dump.path("Configuration.xml").is_file():
            return set(), {}
        config = dump.preview_configuration()
        objects = {object_path(kind, name): kind for kind, name in config.objects
                   if (kind in _EDITABLE or kind in _CLASSES) and name.isidentifier()}
        entries = self.read(dump, objects, stop)
        if entries is None:
            return None
        refs = set()
        for rel, item in entries.items():
            if item and objects[rel] in _EDITABLE:
                refs.update(item.refs)
        # Individual packets and cancelled scans do not prime the whole index.
        self.indexed_configuration = config if self.entries else None
        return refs, entries
