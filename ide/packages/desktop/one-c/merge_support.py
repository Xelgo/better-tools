"""Support for an export obtained by Platform. Folder and Git comparisons never use it."""

from language import tr
import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from xml.etree import ElementTree as ET

from metadata import Dump, GENERAL, LABELS, NO_DELIVERIES, Support, xml
from storage import checked, project_data

RULES = "Ext/ParentConfigurations.bin"
DELIVERIES = "Ext/ParentConfigurations/"
MODES = (tr.mark("Не редактируется"), tr.mark("Редактируется с поддержкой"), tr.mark("Без поддержки"))
ABSENT_RULES = (None, *(sha256(data).hexdigest() for data in NO_DELIVERIES))


def matches_snapshot(raw, baseline):
    if not isinstance(baseline, dict):
        return False
    if raw is None or raw in NO_DELIVERIES:
        return baseline.get(RULES) in ABSENT_RULES
    return baseline.get(RULES) == sha256(raw).hexdigest()


def changed_modes(local, incoming):
    """Only single-rule edits are representable here, never a change of delivery."""
    if not local.rules or local.locked or incoming.locked or local.error or incoming.error:
        return {}
    if any(getattr(local, field) != getattr(incoming, field) for field in (
        "parent_id", "version_id", "vendor", "name", "version", "file_state", "store_mode",
        "new_warning_mode", "parent_ids",
    )):
        return {}
    changes = {}
    for uid, (mode, delivery, _) in local.rules.items():
        rule = incoming.rules.get(uid)
        if rule and rule[1] == delivery and delivery != 2 and rule[0] != mode:
            changes[uid] = rule[0]
    return changes


def edited_delivery(root, previous, current):
    """Prove that replaying the editor's mode changes produces the entire new file."""
    digest = previous.get(RULES)
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        return None
    try:
        raw = checked(project_data(root) / "support" / (digest + ".bin")).read_bytes()
        if not matches_snapshot(raw, previous):
            return None
        before = Support(raw)
        after = Support(checked(root / RULES).read_bytes())
        if (after.file_state != "Normal" or after.store_mode != "File" or not after.name.isidentifier()
                or after.revision != current[RULES]):
            return None
        delivery = f"Ext/ParentConfigurations/{after.name}.cf"
        if delivery not in previous or previous[delivery] != current.get(delivery):
            return None
        modes = changed_modes(before, after)
        return delivery if modes and before.rewrite(modes) == after.raw else None
    except (OSError, ValueError, csv.Error):
        return None


def changed_outside(root, previous, added, changed, removed):
    """The editor copies the rules before it writes them and never replaces or deletes a delivery."""
    if not any(rel == RULES or rel.startswith(DELIVERIES) for rel in added | changed | removed):
        return False
    if RULES not in changed or any(rel.startswith(DELIVERIES) for rel in changed | removed):
        return True
    try:
        return not (project_data(root) / "support" / f"{previous[RULES]}.bin").is_file()
    except (OSError, ValueError):
        return False


@dataclass
class FileSupport:
    labels: list[str]
    related: set[str]
    exact: bool


class ComparedDump(Dump):
    """One side of a comparison: an object's description is read once for all files of the object."""

    def __init__(self, root):
        super().__init__(root)
        self.owners = {}
        self.found = {}

    def has(self, descriptor):
        if descriptor not in self.found:
            self.found[descriptor] = self.path(descriptor).exists()
        return self.found[descriptor]

    def learn(self, rel, raw):
        """The compared description itself names the owners of the files that follow it."""
        try:
            obj = xml(raw)[0]
        except (ET.ParseError, IndexError):
            return ""
        uid = self.owners[rel[:-4]] = obj.get("uuid", "").lower()
        for command in obj.findall("ChildObjects/Command"):
            self.owners[f"{rel[:-4]}/Commands/{command.findtext('Properties/Name', '')}"] = command.get("uuid", "").lower()
        return uid

    def owner_id(self, rel, raw=None):
        folder, inside, _ = rel.rpartition("/Ext/")
        if not inside:
            return super().owner_id(rel, raw)
        if folder not in self.owners:
            self.owners[folder] = super().owner_id(rel)
        return self.owners[folder]


class DatabaseRules:
    def __init__(self, dump, source, only, baseline):
        self.dump = dump
        self.local = dump.support
        self.source = source
        self.inherited = only is not None and RULES not in only
        if self.inherited and (self.local.error or not matches_snapshot(self.local.raw, baseline)):
            raise ValueError(tr("Правила поддержки изменились. Повторите полное сравнение с базой."))
        self.incoming = self.local if self.inherited else self.source.support
        self.modes = changed_modes(self.local, self.incoming) if self.local.raw != self.incoming.raw else {}
        self.groups = defaultdict(list)

    def descriptions(self):
        if not self.modes:
            return
        names = {uid: name for data in (self.local, self.incoming) for name, uid in data.names.items()}
        if not self.modes.keys() <= names.keys():
            for uid, name, *_ in self.dump.support_details()["rows"]:
                if name:
                    names.setdefault(uid, name)
        for uid, mode in self.modes.items():
            parts = names.get(uid, uid).split(".")
            path = [tr(LABELS[part]) if i % 2 == 0 and part in LABELS else part for i, part in enumerate(parts)]
            if parts[0] == "Configuration":
                path = [tr("Конфигурация"), *path[2:]]
            elif parts[0] in GENERAL:
                path.insert(0, tr("Общие"))
            yield uid, path, tr(MODES[self.local.mode(uid)]), tr(MODES[mode])

    def rewrite(self, ids):
        raw = self.local.rewrite({uid: self.modes[uid] for uid in ids})
        Support(raw)
        return raw

    def file(self, rel, left, right):
        """Resolve Ext ownership even when the delta omitted the unchanged descriptor."""
        if not (self.local.rules or self.incoming.rules or self.local.error or self.incoming.error):
            return None
        old = self.dump.owner_id(rel, left) if left is not None else ""
        new = self.source.owner_id(rel, right) if right is not None else ""
        uid = new or old or self.dump.owner_id(rel) or self.source.owner_id(rel)
        if not uid or (new and old and new != old):
            return None
        related = {uid} if uid in self.modes else set()
        if self.modes and rel.endswith(".xml") and "Ext" not in rel.split("/"):
            for raw in (left, right):
                if raw:
                    related.update(item.get("uuid", "").lower() for item in ET.fromstring(raw).iter()
                                   if item.get("uuid", "").lower() in self.modes)
        a, b = self.local.mode(uid), self.incoming.mode(uid)
        labels = [tr("Неизвестно") if data.error else tr(MODES[mode])
                  for data, mode in ((self.local, a), (self.incoming, b))]
        return FileSupport(labels, related, bool(related or not a or not b))

    def verify(self, read):
        if not self.local.error and read(self.dump.root, RULES) != self.local.raw:
            return False
        return self.inherited or (
            self.source.support is self.incoming
            and (bool(self.incoming.error) or read(self.source.root, RULES) == self.incoming.raw)
        )


def link_choices(changes, rows, groups, table, needs):
    """A form and a support transition can share a file. Link their union once."""
    neighbors = defaultdict(set)
    for ids in groups:
        if len(ids) > 1:
            neighbors[ids[0]].update(ids[1:])
            for i in ids[1:]:
                neighbors[i].add(ids[0])
    for dependent, required in needs:
        neighbors.setdefault(dependent, set())
        neighbors.setdefault(required, set())
    start = len(table)
    for first in list(neighbors):
        if first not in neighbors:
            continue
        pending = {first}
        members = set()
        while pending:
            i = pending.pop()
            members.add(i)
            pending.update(neighbors.pop(i) - members)
        for i in members:
            rows[i]["group"] = len(table)
        table.append(dict(members=sorted(members), requires=[]))

    # A blocked prerequisite closes its dependents, never the other way around.
    dependents = defaultdict(set)
    for child, parent in needs:
        a, b = rows[child]["group"], rows[parent]["group"]
        if a != b and a not in dependents[b]:
            table[a]["requires"].append(b)
            dependents[b].add(a)
    causes = {}
    for key in range(start, len(table)):
        for i in table[key]["members"]:
            if changes[i].locked:
                causes[key] = rows[i]
                break
    pending = list(causes)
    while pending:
        key = pending.pop()
        cause = causes[key]
        for child in dependents.get(key, ()):
            if child not in causes:
                causes[child] = cause
                pending.append(child)
        for i in table[key]["members"]:
            if not changes[i].locked:
                rows[i]["reason"] = tr("Переносится только вместе с закрытым файлом {value}. {value2}",
                                       {"value": cause["file"] + " · " + cause["path"][-1], "value2": cause["reason"]})
                changes[i].locked = rows[i]["locked"] = True
