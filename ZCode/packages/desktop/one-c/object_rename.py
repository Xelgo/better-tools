"""Review direct Designer references and publish a top-level rename with its owned files."""

from collections import defaultdict
from pathlib import Path
import re
from uuid import UUID, uuid4

from attribute_rename import Plan, STALE, elements, location
from git_restore import check_names, present_files
from language import tr
from metadata import existing_name, xml
from object_links import link_text, reference
from properties import _spans, inspect_xml
import project_writes as writes
import usages
from module_methods import line_start, line_end


# Work on the original opening tag only. Never substitute inside a caption, comment or unrelated attribute.
ATTRIBUTE = re.compile(rb"""([\w:.-]+)\s*=\s*(["'])(.*?)\2""", re.S)
ATTRS = {"name": "name", "ref": "ref", "from": "from",
         "xsi:type": "{http://www.w3.org/2001/XMLSchema-instance}type"}


class ObjectPlan(Plan):
    def __init__(self, workspace, dump, project, fqn, new, *, wizard, review=None):
        kind, self.name = fqn.split(".")
        existing_name(self.name)
        self.setup(workspace, dump, project, fqn, new, (kind, self.name), wizard)
        if workspace.require(workspace.state["projects"], project)["kind"] != "configuration":
            raise ValueError(tr("Выберите редактируемый объект конфигурации"))
        objects = usages.registered(dump)
        self.target = usages.Object(dump, fqn, objects, [dump], set())
        self.rel = self.target.rel
        self.destination = usages.object_path(kind, self.new)
        if self.target.fqn != fqn:
            raise writes.Changed(STALE)
        if new is not None:
            reserved = {new.casefold(), new.casefold() + ".xml"}
            if ((kind, new.casefold()) in objects or
                    any(p.name.casefold() in reserved for p in self.local(self.rel).parent.iterdir())):
                raise ValueError(tr("Объект с таким именем уже существует"))
        folder = self.rel[:-4] + "/"
        if any(Path(p).is_relative_to(dump.root / folder) for p in self.nested):
            raise ValueError(tr("В объекте есть другой проект рабочей области."))
        self.owned = present_files(dump.root, self.rel, folder, limit=writes.PASTE_LIMIT)
        if self.rel not in self.owned:
            raise writes.Changed(STALE)
        raw = self.owned[self.rel]
        root = xml(raw)[0]
        if (root.tag != kind or root.findtext("Properties/Name") != self.name
                or root.findtext("Properties/ObjectBelonging") == "Adopted"):
            raise writes.Changed(STALE)
        self.uid = str(UUID(root.get("uuid", "")))
        self.revision = writes.digest(raw)
        for rel, data in self.owned.items():
            file = self.local(rel)
            writes.inspect(file, True)
            self.expected[file] = writes.digest(data)
        self.target.words = [self.name]
        self.scanner = usages.Search(self.target, [(dump, "", True)], {}, [], workspace)
        self.collect(raw, review)
        if self.local(writes.CONFIG) not in self.pairs:
            raise writes.Changed(STALE)
        self.verify()

    def matches_snapshot(self, expected):
        # A moved directory must still contain all its original assets, including binary templates.
        return super().matches_snapshot(expected) and all(
            file in self.expected or digest is None or not self.target.own(file.relative_to(self.dump.root).as_posix())
            for file, digest in expected.items()
        )

    def reference_offset(self, value):
        ref = reference(value)
        if ref and ref[0] == self.target.kind and ref[1].casefold() == self.target.key:
            return len(value) - len(ref[1]) - len(ref[2])
        return None

    def xml_edits(self, rel, raw):
        root = xml(raw)
        edits = defaultdict(list)
        declarations = 0
        for node, ref, parents in elements(root):
            if node.tag == "condition" and rel.endswith("/Ext/Rights.xml"):
                continue
            value = link_text(node)
            declaration = (rel == self.rel and parents == ("MetaDataObject", self.target.kind, "Properties")
                           and node.tag == "Name")
            registration = (rel == writes.CONFIG and parents == ("MetaDataObject", "Configuration", "ChildObjects")
                            and node.tag == self.target.kind and value.casefold() == self.target.key)
            if declaration or registration:
                if node.text != self.name:
                    raise writes.Changed(STALE)
                declarations += 1
                edits[ref].append((None, self.name, 0))
            elif value and (pos := self.reference_offset(value)) is not None:
                edits[ref].append((None, value, pos))
            for key, attr in ATTRS.items():
                value = node.get(attr)
                if value and (pos := self.reference_offset(value)) is not None:
                    edits[ref].append((key, value, pos))
        if rel in (self.rel, writes.CONFIG) and declarations != 1:
            raise writes.Changed(STALE)
        return edits

    def stage(self, rel, raw, text, candidates):
        file = self.local(rel)
        writes.inspect(file, True)
        for owner in writes.dependencies([rel]):
            self.watch(self.local(owner))
        mode, _ = self.dump.permission(rel, raw, self.support)
        if not mode:
            raise ValueError(tr("Переименование запрещено правилами поддержки"))
        if self.support.rules and raw.find(b"<MetaDataObject") >= 0:
            nodes = inspect_xml(raw)["nodes"]
            self.support.annotate(nodes, mode)
            if any(not n["support"] and any(ref.startswith(n["id"] + ".") for ref in candidates) for n in nodes):
                raise ValueError(tr("Переименование запрещено правилами поддержки"))

        leaves = {ref for ref, edits in candidates.items() if any(not key for key, _, _ in edits)}
        attrs = {ref for ref, edits in candidates.items() if any(key for key, _, _ in edits)}
        content = _spans(raw, leaves) if leaves else {}
        tags = _spans(raw, attrs, whole=True) if attrs else {}
        positions = []
        for ref, edits in candidates.items():
            for key, value, offset in edits:
                if key:
                    start, stop = tags[ref]
                    end = raw.index(b">", start, stop)
                    found = [m.start(3) for m in ATTRIBUTE.finditer(raw, start, end)
                             if m[1] == key.encode() and m[3] == value.encode()]
                    if len(found) != 1:
                        raise writes.Changed(STALE)
                    start = found[0]
                else:
                    start, end, *_ = content[ref]
                    if raw[start:end].strip() != value.encode():
                        raise writes.Changed(STALE)
                    start = raw.index(value.encode(), start, end)
                positions.append((start + len(value[:offset].encode()), value[offset:offset + len(self.name)],
                                  rel == self.rel and not key and offset == 0))
        chunks, covered, previous, cursor = [], [], 0, 0
        for start, before, declaration in sorted(positions):
            cursor += len(raw[previous:start].decode("utf-8" if previous else "utf-8-sig"))
            if text[cursor:cursor + len(before)] != before:
                raise writes.Changed(STALE)
            covered.append((cursor, cursor + len(before)))
            kind = "имя объекта" if declaration else "ссылка метаданных"
            end = cursor + len(before)
            self.changes.append(location(rel, text, cursor, before, kind=kind, part=0,
                                         left=text[max(cursor - 64, line_start(text, cursor)):cursor],
                                         right=text[end:min(end + 80, line_end(text, end))]))
            chunks.extend((raw[previous:start], self.new.encode()))
            cursor += len(before)
            previous = start + len(before.encode())
        updated = b"".join([*chunks, raw[previous:]])
        xml(updated)
        self.pairs[file] = raw, updated
        return covered

    def publish(self):
        additions, removals, modes, folders = {}, {}, {}, set()
        base = self.local(self.rel).parent
        for rel, raw in self.owned.items():
            old = self.local(rel)
            dest = self.local(self.destination[:-4] + rel.removeprefix(self.rel[:-4]))
            self.expected[dest] = None
            modes[dest] = writes.inspect(old, True)
            additions[dest] = None, self.pairs.pop(old, (raw, raw))[1]
            removals[old] = raw, None
            parent = old.parent
            while parent != base:
                folders.add(parent)
                parent = parent.parent
        self.pairs = {**additions, **self.pairs, **removals}
        check_names(self.dump.root, [p.relative_to(self.dump.root).as_posix() for p in self.pairs])
        writes.commit(self.pairs, uuid4().hex, source=self.dump.root, held=True, modes=modes,
                      title=tr("Переименование объекта {fqn}", {"fqn": self.fqn}),
                      remove=sorted(folders, key=lambda p: len(p.parts)))
        return dict(previousFqn=self.fqn, fqn=self.new_fqn, destination=self.destination,
                    revision=writes.digest(additions[self.local(self.destination)][1]),
                    files={p.relative_to(self.dump.root).as_posix(): writes.digest(after)
                           for p, (_, after) in self.pairs.items()})
