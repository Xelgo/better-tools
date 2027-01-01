"""Compare Designer exports. Only server-derived paths and byte spans are writable."""

from language import localized, tr
from codecs import BOM_UTF8
import os
import re
from storage import temporary_directory
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from itertools import islice
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET

from configuration_fields import FORMS
from form_resources import picture_paths, safe_file, valid_form
from metadata import EXTRAS, GENERAL, LABELS, MODULES, NO_DELIVERIES, indexed, object_path, plural, xml
from merge_support import ABSENT_RULES, ComparedDump, DatabaseRules, RULES, link_choices
from project_writes import STALE, commit
from properties import _LABELS, _spans
from reader_core import core
from sources import METADATA_DIRS, configuration_descriptor, inventory
from storage import checked

DIR_LABEL = {plural(k): v for k, v in LABELS.items()}
GENERAL_DIRS = {plural(k) for k in GENERAL}
CONFIG = "Configuration.xml"
DESCRIPTION = "configuration-description"
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
PROPERTY_LABELS = {**_LABELS, "DefaultLanguage": "Основной язык", **FORMS}


def foreign(rel):
    """File manager caches, including names from older snapshots."""
    return rel.rpartition("/")[2].lower() in {"thumbs.db", "desktop.ini", ".ds_store"}


def changed_files(previous, current):
    """Filter only the differences, including files that disappeared since the snapshot."""
    # 快照保留原始哈希，只有变更计划把零供应商记录与缺失文件视为等价。
    empty = previous.get(RULES) in ABSENT_RULES and current.get(RULES) in ABSENT_RULES
    for rel, value in current.items():
        if rel == RULES and empty:
            continue
        if previous.get(rel) != value and not foreign(rel):
            yield rel
    for rel in previous.keys() - current.keys():
        if not (rel == RULES and empty) and not foreign(rel):
            yield rel


def accepted(rel):
    parts = rel.split("/")
    return rel == CONFIG or (
        len(parts) > 1
        and not foreign(rel)
        and parts[0].lower() in METADATA_DIRS
        and not any(
            not p
            or p.startswith(".")
            or p.endswith((" ", "."))
            or re.search(r'[\\:<>"|?*\x00-\x1f]', p)
            or getattr(os.path, "isreserved", lambda _: False)(p)
            for p in parts
        )
        and not rel.lower().startswith("ext/parentconfigurations/")
    )


def scoped_files(root, only):
    files = {}
    for rel in only:
        if not accepted(rel):
            raise ValueError(tr("Недопустимый путь сравнения · {rel}", {'rel': rel}))
        path = checked(root / rel)
        if path.is_file():
            files[rel] = (path.stat().st_size,)
    return files


def same_contents(rel, left, right):
    return left == right or (
        left and right and rel.lower().endswith((".xml", ".bsl"))
        and left.removeprefix(BOM_UTF8).replace(b"\r\n", b"\n")
        == right.removeprefix(BOM_UTF8).replace(b"\r\n", b"\n")
    )


def different_files(root, other, names, local, incoming, progress):
    # Bound both the number and size of in-flight batches. Consume in path order
    # so that the change IDs are independent of thread scheduling.
    def batches():
        chunk, size = [], 0
        for rel in names:
            cost = local.get(rel, (0,))[0] + incoming.get(rel, (0,))[0]
            if chunk and (size + cost > 4 * 1024 * 1024 or len(chunk) >= 48):
                yield chunk
                chunk, size = [], 0
            chunk.append(rel)
            size += cost
            if cost > 4 * 1024 * 1024:
                yield chunk
                chunk, size = [], 0
        if chunk:
            yield chunk

    def load(base, rel):
        with open(base + rel, "rb", buffering=0) as f:
            return f.read()

    @localized
    def inspect(chunk):
        if core:
            return core.different(root, other, [(rel, rel in local, rel in incoming) for rel in chunk])
        changed = []
        for rel in chunk:
            a = load(left_base, rel) if rel in local else None
            b = load(right_base, rel) if rel in incoming else None
            if not same_contents(rel, a, b):
                changed.append((rel, a, b))
        return changed

    left_base, right_base = str(root) + os.sep, str(other) + os.sep
    workers = min(8, os.cpu_count() or 4)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        chunks = batches()
        pending = deque((len(c), pool.submit(inspect, c)) for c in islice(chunks, workers * 2))
        done = 0
        while pending:
            count, future = pending.popleft()
            changed = future.result()
            chunk = next(chunks, None)
            if chunk:
                pending.append((len(chunk), pool.submit(inspect, chunk)))
            yield from changed
            done += count
            if progress:
                progress(done, len(names))


def tree_path(rel):
    parts = rel.split("/")
    path = [tr("Общие")] if parts[0] in GENERAL_DIRS else []
    for i, part in enumerate(parts[:-1]):
        if part == "Form" and i and parts[i - 1] == "Ext":
            path.append(tr("Форма"))
        elif part != "Ext":
            path.append(tr(DIR_LABEL[part]) if i % 2 == 0 and part in DIR_LABEL else part)
    name = Path(rel).stem
    if rel == CONFIG:
        return [tr("Конфигурация")]
    if len(parts) == 2 and parts[0] == "Ext":
        path.append(tr("Конфигурация"))
    if "Ext" not in parts:
        return path + [name]
    if parts[-1] == "Form.xml":
        return path + [tr("Форма"), tr("Содержимое формы")]
    label = MODULES.get(name) or EXTRAS.get(name)
    return path + [tr(label) if label else parts[-1]]


def summary(el):
    return (" ".join(t.strip() for t in el.itertext() if t.strip()) or "∅")[:180]


def digest(raw):
    return sha256(raw).digest() if raw is not None else None


def file_size(raw):
    return "—" if raw is None else tr("{size} Б", {"size": f"{len(raw):,}".replace(",", " ")})


def matches_loaded(rel, raw, checksum, expected):
    """1C may export the same XML or BSL with other line endings or a BOM."""
    if raw is None or expected is None:
        return raw is None and expected is None
    if checksum.hex() == expected:
        return True
    if not rel.lower().endswith((".xml", ".bsl")):
        return False
    lf = raw.removeprefix(BOM_UTF8).replace(b"\r\n", b"\n")
    return any(sha256(prefix + text).hexdigest() == expected
               for text in (lf, lf.replace(b"\n", b"\r\n")) for prefix in (b"", BOM_UTF8))


def line_endings(fragment, target):
    """The text in the prevailing line ending of the project file."""
    fragment = fragment.replace(b"\r\n", b"\n")
    if target.count(b"\r\n") * 2 > target.count(b"\n"):
        fragment = fragment.replace(b"\n", b"\r\n")
    return fragment


# An element with nothing but spaces inside comes first and stays: they can be its value.
XML_GAPS = re.compile(rb"<([\w:.]+)(?:\s[^<>]*)?(?<!/)>\s*</\1>|(?:^|(?<=>))\s+(?=<|$)")


def xml_endings(fragment, newline):
    """Only the line breaks between the tags. 1C keeps those inside of values as they are,
    so another ending there would be a change of the value."""
    def convert(gap):
        if gap[1]:
            return gap[0]
        return gap[0].replace(b"\r\n", b"\n").replace(b"\n", newline)

    return XML_GAPS.sub(convert, fragment)


def normalized(el):
    return (
        el.tag,
        el.attrib,
        el.text if not len(el) or (el.text or "").strip() else "",
        [normalized(c) for c in el],
    )


def has_lock(el, rules):
    return any(not rules.mode(item.get("uuid", "").lower()) for item in el.iter() if "uuid" in item.attrib)


def references(element):
    # Inline attributes and tabular sections occupy XML spans too. Keep their
    # positions stable when a form reference is inserted before them.
    keys = []
    inline = 0
    for item in element:
        name = (item.text or "").strip()
        if item.tag.rpartition("}")[2] == "Command" and item.findtext("{*}Properties/{*}Name"):
            keys.append(object_path("Command", item.findtext("{*}Properties/{*}Name")))
        elif len(item) or not name:
            keys.append(f"#{inline}")
            inline += 1
        else:
            keys.append(object_path(item.tag.split("}")[-1], name))
    return keys


def separate_references(x, y, key):
    if x.tag != y.tag or x.attrib != y.attrib:
        return False
    old, new = references(x), references(y)
    if len(set(new)) != len(new) or len(set(old)) != len(old):
        return False
    changed = set(old) ^ set(new)
    # Keep fine-grained command edits (including a pure rename) and single inline edits.
    if changed and all(k.startswith("Commands/") for k in changed):
        if len(changed) == 1 or [key(c, True) for c in x] == list(map(key, y)):
            return False
    common = set(old) & set(new)
    previous = dict(zip(old, x))
    return not any(k.startswith("#") for k in changed) and all(
        normalized(previous[k]) == normalized(c) for k, c in zip(new, y) if k in common
    )


def reference_changes(x, y, pos, config, locked, inline_lock=False):
    old, new = references(x), references(y)
    before, after = set(old), set(new)
    for rel in sorted(before ^ after):
        value = Path(rel).stem
        yield (
            tree_path(rel) + [tr("В составе конфигурации") if config else tr("В составе объекта")],
            (pos, rel),
            value if rel in before else "—",
            value if rel in after else "—",
            locked or (inline_lock and rel.startswith("Commands/")),
        )
    if [k for k in old if k in after] != [k for k in new if k in before]:
        yield [tr("Порядок")], (pos, ""), summary(x), summary(y), locked


def composition_position(obj):
    positions = [i for i, child in enumerate(obj) if child.tag.rpartition("}")[2] == "ChildObjects"]
    return f"0.0.{positions[0]}" if len(positions) == 1 else None


def replacement_rows(a, b, rel, foreign_root=False):
    if len(a) != 1 or len(b) != 1 or a.tag != b.tag or a.tag.rpartition("}")[2] != "MetaDataObject":
        return
    x, y = a[0], b[0]
    ids = [item.get("uuid", "").lower() for item in (x, y)]
    name, kind = x.findtext("{*}Properties/{*}Name"), x.tag.rpartition("}")[2]
    if (x.tag != y.tag or not name or (not foreign_root and name != y.findtext("{*}Properties/{*}Name"))
            or ids[0] == ids[1] or not all(UUID.fullmatch(uid) for uid in ids)):
        return
    # UUID 与平台导出的描述一起替换。扩展的成员表仍然按用户选择合并。
    if rel == CONFIG:
        pos = composition_position(x)
        if kind != "Configuration" or not pos or pos != composition_position(y):
            return
        old, new = (item[int(pos.rsplit(".", 1)[1])] for item in (x, y))
        if any(len(c) or c.attrib or not (c.text or "").strip() for c in (*old, *new)):
            return
        yield [tr("Описание")], DESCRIPTION, ids[0], ids[1], foreign_root
        members = list(reference_changes(old, new, pos, True, foreign_root))
        if members:
            yield from members
        elif normalized(old) != normalized(new):
            yield [tr("Состав и порядок")], pos, summary(old), summary(new), foreign_root
    elif Path(rel).parts[-2:] == Path(object_path(kind, name)).parts:
        yield [tr("Описание")], None, ids[0], ids[1], False


def fragments(left, right, rules, supplier, replacement=None):
    """Descend matching objects by UUID. Replace whole properties (including types) without reserializing XML."""
    a, b = ET.fromstring(left), ET.fromstring(right)
    if replacement or (len(a) and a[0].tag.rpartition("}")[2] == "Configuration" and not supplier):
        rows = list(replacement_rows(a, b, replacement or CONFIG, not replacement))
        if rows:
            yield from rows
            return
    paths = core.xml_changes(left, right) if core else None
    changed = set(paths) if paths is not None else None

    def same(x, y, pos):
        return pos not in changed if changed is not None else normalized(x) == normalized(y)

    def tag(el):
        return el.tag.split("}")[-1]

    def key(el, local=False):
        uid = el.get("uuid", "").lower()
        return el.tag, rules.parent_ids.get(uid, uid) if local and supplier else uid

    def visit(x, y, pos, trail, locked):
        if same(x, y, pos):
            return
        name = tag(x)
        uid = x.get("uuid", "").lower()
        locked = locked or not rules.mode(uid)
        config = tag(a[0]) == "Configuration"
        if name == "ChildObjects" and pos.count(".") == 2 and (
            (config and all(not len(c) and c.text and c.text.strip() for c in (*x, *y)))
            or (not config and separate_references(x, y, key))
        ):
            protected = not config and (has_lock(x, rules) or has_lock(y, rules))
            rows = list(reference_changes(x, y, pos, config, locked, protected))
            if rows:
                yield from rows
                return
        if name in ("MetaDataObject", "Properties", "ChildObjects") or uid:
            attrs = dict(x.attrib)
            if name == "MetaDataObject" and "version" in y.attrib:
                # 平台版本变化不应让所有属性合并成整份文档替换。
                attrs["version"] = y.attrib["version"]
            if supplier and uid in rules.parent_ids:
                attrs["uuid"] = rules.parent_ids[uid]
            if (
                x.tag == y.tag
                and attrs == y.attrib
                and len(x)
                and [key(c, True) for c in x] == list(map(key, y))
            ):
                for i, (u, v) in enumerate(zip(x, y)):
                    child = pos + "." + str(i)
                    if changed is not None and child not in changed:
                        continue
                    sub = trail.copy()
                    if name == "Properties":
                        sub += [tr("Свойства"), tr(PROPERTY_LABELS.get(tag(u), tag(u)))]
                    elif name == "ChildObjects":
                        sub += [
                            tr(LABELS.get(tag(u), tag(u))),
                            u.findtext("./{*}Properties/{*}Name") or u.text or tag(u),
                        ]
                    elif tag(u) not in ("ChildObjects", "Properties") and name != "MetaDataObject":
                        sub += [tr("Служебные данные") if tag(u) == "InternalInfo" else tag(u)]
                    yield from visit(u, v, child, sub, locked)
                return
        label = {"ChildObjects": tr("Состав и порядок"), "Properties": tr("Свойства")}.get(name)
        yield (
            trail + ([label] if label else []) or [tr("Описание")],
            pos,
            summary(x),
            summary(y),
            locked
            or has_lock(x, rules)
            or has_lock(y, rules)
            or (uid and uid != y.get("uuid", "").lower())
            or (pos == "0" and key(a[0]) != key(b[0])),
        )

    if tag(a) != "MetaDataObject":
        if not same(a, b, "0"):
            yield [], None, tr("Изменено"), tr("Изменено"), False
        return
    yield from visit(a, b, "0", [], False)


def read(root, rel):
    path = checked(root / rel)
    if not path.exists():
        return None
    if path.stat().st_nlink != 1:
        raise ValueError(tr("Файл имеет несколько ссылок · {rel}", {'rel': rel}))
    return path.read_bytes()


def added_object_files(names, local, incoming):
    """Only a new descriptor can supply permissions for its own new files."""
    added = (names - local.keys()) & incoming.keys()
    owners = {}
    for descriptor in added:
        if not descriptor.endswith(".xml"):
            continue
        base = descriptor[:-4]
        parent = Path(base).parent
        if parent == Path("CommonModules"):
            module = base + "/Ext/Module.bsl"
        elif parent.name in ("Forms", "CommonForms"):
            layout = base + "/Ext/Form.xml"
            if layout not in added:
                continue
            owners[layout] = descriptor
            module = base + "/Ext/Form/Module.bsl"
        else:
            continue
        owners[descriptor] = descriptor
        if module in added:
            owners[module] = descriptor
    return owners


def descriptor_path(rel):
    """The descriptor that an Ext file belongs to. A command is described inside its object."""
    base = rel.rpartition("/Ext/")[0]
    if not base:
        return CONFIG if rel.startswith("Ext/") else rel
    parts = base.rsplit("/", 2)
    return (parts[0] if len(parts) == 3 and parts[1] == "Commands" else base) + ".xml"


def command_module(owner, name):
    folder = (owner.with_suffix("") / object_path("Command", name)).with_suffix("")
    return folder / "Ext/CommandModule.bsl"


def removed_folders(deleted):
    """Only paths that held deleted files beneath a removed descriptor, parents first for commit."""
    folders = set()
    for root, rel in deleted:
        branch = []
        for folder in rel.parents:
            if len(folder.parts) < 2:
                break
            branch.append(root / folder)
            if "Ext" not in folder.parts and (root, folder.with_name(folder.name + ".xml")) in deleted:
                folders.update(branch)
    return sorted(folders, key=lambda folder: len(folder.parts))


def default_target(path, obj, prop):
    value = (prop.text or "").strip()
    if obj.tag == "Configuration" and (prop.tag == "DefaultLanguage" or prop.tag in FORMS):
        kind, _, name = value.partition(".")
        if name and kind in ("Language", "CommonForm"):
            return path.parent / object_path(kind, name)
    elif (prop.tag.startswith("Default") and prop.tag.endswith("Form")
          and value.startswith(f"{obj.tag}.{path.stem}.Form.")):
        return path.with_suffix("") / object_path("Form", value.rsplit(".", 1)[1])
    return None


def structure_parts(path, obj, positions, extension):
    """Index records by the path they own. Keep XML positions, never translated labels."""
    records, defaults = {}, {}
    if obj is None:
        return records, defaults
    base = path.parent if obj.tag == "Configuration" else path.with_suffix("")
    if not extension:
        for prop, pos in indexed(obj, "0.0", "Properties"):
            target = default_target(path, obj, prop)
            if target:
                defaults[prop.tag] = target.as_posix(), pos
    for item, pos in indexed(obj, "0.0", "ChildObjects"):
        if item.tag == "Command":
            for prop, child in indexed(item, pos, "Properties"):
                if prop.tag == "Name" and prop.text:
                    module = command_module(path, prop.text)
                    entry = (pos.rpartition(".")[0], object_path("Command", prop.text))
                    records[module.as_posix()] = item.get("uuid", "").lower(), entry if entry in positions else child
        elif not len(item) and (item.text or "").strip():
            rel = object_path(item.tag, item.text.strip())
            entry = (pos.rpartition(".")[0], rel)
            records[(base / rel).as_posix()] = "", entry if entry in positions else pos
    return records, defaults


class Structure:
    """Index file moves before reading differences. An unchanged owner has no row of its own."""

    def __init__(self, dump, source, local, incoming, only, extension):
        self.dump, self.incoming, self.only = dump, incoming, only
        self.source = source
        self.form_issues = {}
        self.extension = extension
        self.groups = defaultdict(set)
        self.blocked = {}
        self.requires = []
        self.moves = defaultdict(set)
        self.moved = local.keys() ^ incoming.keys()
        for target in self.moved:
            parts = target.split("/")
            if "Ext" not in parts and target.endswith(".xml") and len(parts) >= 2:
                parent = CONFIG if len(parts) == 2 else "/".join(parts[:-2]) + ".xml"
                self.moves[parent].add(target)
            elif "/Commands/" in target and target.endswith("/Ext/CommandModule.bsl"):
                self.moves[descriptor_path(target)].add(target)

    def present(self, target):
        # A delta inherits paths outside its scope from the project.
        if self.only is not None and target not in self.only:
            # Dump.path only opens text forms. The binary body participates in the inventory too.
            if target.endswith("/Ext/Form.bin"):
                return valid_form(target[:-3] + "xml") and checked(self.dump.root / target).is_file()
            return self.dump.has(target)
        return target in self.incoming

    def form_issue(self, target):
        if not target.endswith(".xml") or not (target.startswith("CommonForms/") or "/Forms/" in target):
            return ""
        if target not in self.form_issues:
            issue = ""
            body = target[:-4] + "/Ext/Form"
            if self.present(target) and not self.present(body + ".xml") and not self.present(body + ".bin"):
                root = self.source if target in self.incoming else self.dump.root
                obj = xml(read(root, target))[0]
                if obj.findtext("Properties/FormType", "Managed") == "Managed":
                    issue = tr("В источнике нет содержимого формы · {name}", {"name": body + ".xml"})
            self.form_issues[target] = issue
        return self.form_issues[target]

    def inspect(self, rel, left, right, positions):
        def row(pos):
            while pos and pos not in positions:
                pos = pos.rpartition(".")[0]
            return positions.get(pos or None, positions.get(DESCRIPTION))

        def missing_target(target):
            if not self.present(target):
                return missing_descriptor(target)
            return tr('В источнике нет записи об объекте "{name}".', {"name": target})

        old, before = structure_parts(Path(rel), left, positions, self.extension)
        new, after = structure_parts(Path(rel), right, positions, self.extension)
        changed = old.keys() ^ new.keys()
        # Two commands can trade names without changing the set of module paths.
        changed.update(k for k in old.keys() & new.keys() if old[k][0] != new[k][0])
        moved = self.moves.pop(rel, set())
        command_ids = {}
        touched = changed | moved
        for target in touched:
            if target in changed:
                for records in (old, new):
                    if target in records:
                        index = row(records[target][1])
                        if index is not None:
                            self.groups[target].add(index)
                            uid = records[target][0]
                            if uid:
                                self.groups[target].add(command_ids.setdefault(uid, index))
            # A command's module is optional. Only a descriptor must accompany a record.
            if target.endswith(".xml") and target.split("/")[-2].lower() not in METADATA_DIRS:
                self.blocked[target] = tr("Неизвестный вид метаданных {tag}", {"tag": target})
            elif target not in new and self.present(target):
                self.blocked[target] = missing_target(target)
            elif target in new and target.endswith(".xml") and not self.present(target):
                self.blocked[target] = missing_descriptor(target)
            elif target in new and (issue := self.form_issue(target)):
                self.blocked[target] = issue

        for prop in before.keys() | after.keys():
            previous, current = before.get(prop), after.get(prop)
            if previous and current and previous[0] == current[0]:
                target = current[0]
                if target in touched and (target not in new or target in moved and not self.present(target)):
                    self.blocked[target] = missing_target(target)
                continue
            index = row((current or previous)[1])
            if index is None:
                continue
            if previous and previous[0] in touched:
                # Removing A needs the switch. The switch never requires removing A.
                self.requires.append((previous[0], index))
            if current:
                target = current[0]
                if target not in new or not self.present(target):
                    self.blocked[index] = missing_target(target)
                elif target in touched:
                    self.requires.append((index, target))

    def finish(self, changes, rows):
        for parent in list(self.moves):
            raw = read(self.dump.root, parent)
            obj = xml(raw)[0] if raw else None
            self.inspect(parent, obj, obj, {})

        def index(key):
            return key if isinstance(key, int) else next(iter(self.groups[key]), None)

        for key, reason in self.blocked.items():
            i = index(key)
            if i is not None and not changes[i].locked:
                changes[i].locked = rows[i]["locked"] = True
                rows[i]["reason"] = reason
        for child, parent in self.requires:
            a, b = index(child), index(parent)
            if a is not None and b is not None and a != b:
                yield a, b


def missing_descriptor(target):
    return tr("В источнике нет описания объекта · {name}", {"name": target})


def support_reason(rules, *sources):
    for raw in sources:
        for item in xml(raw).iter():
            if "uuid" in item.attrib and not rules.mode(item.get("uuid").lower()):
                return tr('Правила поддержки запрещают менять "{kind} → {name}".',
                          {"kind": tr(LABELS.get(item.tag, item.tag)),
                           "name": item.findtext("Properties/Name") or item.get("uuid")})
    return ""


def other_owner(dump, source, rel):
    """A descriptor moves only together with the composition of its owner, which has another UUID here."""
    path = Path(rel)
    if "Ext" in path.parts:
        return False
    owner = CONFIG if len(path.parts) == 2 else path.parent.parent.as_posix() + ".xml"
    return dump.owner_id(owner) != source.owner_id(owner)


def writable(dump, source, rel, left, right, rules):
    """Files of an object or a command that the project does not have yet follow the incoming descriptor."""
    if left is None and not rel.startswith("Ext/"):
        owner = descriptor_path(rel)
        if owner == rel:
            uid = source.learn(rel, right)
            return bool(uid and rules.mode(uid))
        command = not rel.startswith(owner[:-4] + "/Ext/")
        # A new command also needs a writable object in the project.
        if not dump.has(owner) or (
                command and not dump.owner_id(rel) and dump.permission(owner, support=rules)[0]):
            uid = source.owner_id(rel)
            return bool(uid and rules.mode(uid))
    return bool(dump.permission(rel, left if left is not None else right, rules)[0])


def valid_added_owner(rel, raw):
    obj = xml(raw)
    kind = {"CommonModules": "CommonModule", "CommonForms": "CommonForm", "Forms": "Form"}[Path(rel).parent.name]
    return (
        obj.tag == "MetaDataObject" and len(obj) == 1 and obj[0].tag == kind
        and obj[0].findtext("Properties/Name") == Path(rel).stem
        and UUID.fullmatch(obj[0].get("uuid", "").lower()) is not None
    )


@dataclass
class Change:
    project: str
    rel: str
    position: str | tuple | None
    left: bytes | None
    right: bytes | None
    locked: bool
    rule_id: str = ""
    exact: bool = False
    source_rel: str = ""


def matched_files(changes, local, incoming):
    """Use only the two one-sided subtrees already inspected by the ordinary comparison."""
    files = defaultdict(dict)
    for change in changes:
        for prefix, side in ((local, "left"), (incoming, "right")):
            if change.rel != prefix + ".xml" and not change.rel.startswith(prefix + "/"):
                continue
            checksum = getattr(change, side)
            if change.position is not None or checksum is None or (change.left and change.right):
                raise ValueError(tr("Выберите два разных объекта одного вида из текущего сравнения."))
            files[change.rel[len(prefix):]][side] = checksum
    return sorted(files.items())


def match_obstacle(suffix, change, before, after, form_owners, dump, rules):
    if before is None or after is None:
        return tr("Файл есть только с одной стороны. Добавление и удаление в паре недоступны.")
    if not suffix.endswith(".bsl"):
        return tr("Описание, формы и ресурсы доступны для сравнения без замены.")
    direct = suffix.startswith("/Ext/") and suffix.count("/") == 2 and Path(change.rel).stem in MODULES
    form = suffix.endswith("/Ext/Form/Module.bsl") and suffix.removesuffix("/Ext/Form/Module.bsl") in form_owners
    if not direct and not form:
        return tr("Не подтверждено соответствие владельцев модуля. Проверьте описания и UUID.")
    if rules.error or rules.locked or not dump.permission(change.rel, before, rules)[0]:
        return tr("Объект закрыт правилами поддержки или его описание не найдено.")
    return ""


class Comparison:
    def __init__(self, revision, title):
        self.revision = revision
        self.title = title
        self.caption = None
        self.token = uuid4().hex
        self.temp = temporary_directory(prefix="bt-compare-")
        self.folder = Path(self.temp.name).resolve()
        self.targets = {}
        self.changes = []
        self.rows = []
        self.groups = []
        self.outgoing = []
        self.alerts = []
        self.warnings = []
        self.command_files = defaultdict(set)
        self.update = None
        self.database_rules = {}
        self.supplier_ids = {}
        self.extensions = set()
        self.form_pictures = {}
        self.other = None
        self.matched = self.unmatched = None
        self.match_guards = []

    @property
    def can_resume(self):
        return self.update is not None and self.update.mode != "compare"

    def close(self):
        self.temp.cleanup()

    def set_title(self, text, values):
        # Write history uses the original title, even when the comparison is in English.
        self.title = text.format_map(values)
        self.caption = tr(text, values)

    def view(self):
        return dict(
            token=self.token,
            moduleMerge=True,
            title=self.caption or self.title,
            rows=self.rows,
            groups=self.groups,
            matched=self.matched,
            outgoing=self.outgoing,
            database=self.can_resume,
            updateProjects=[p["id"] for p in self.update.projects.values()] if self.update else None,
            application=self.update.app["id"] if self.can_resume else "",
            alerts=self.alerts,
            other=dict(self.other, application=self.update.app["id"]) if self.other and self.update else None,
        )

    def show_other(self, project, base):
        """The base holds another configuration. Names may repeat, the UUID of the root may not."""
        names = [f'"{cfg.findtext("Properties/Name")}" {cfg.findtext("Properties/Version", "")}'.strip()
                 for cfg in (project, base)]
        text = tr("В базе другая конфигурация: {value}. В проекте {value2}.", {'value': format(names[1]), 'value2': format(names[0])})
        if names[0] == names[1]:
            text += tr(" Имя и версия совпадают, но идентификаторы разные.")
        self.other = dict(name=names[1], text=tr("{text} Проект и база не изменены.", {'text': text}))

    def show_outgoing(self, project, baseline, files, incoming):
        # 增量导出只包含数据库变更。未导出的本地改动没有可合并的右侧文本，
        # 因此单独展示，不分配可写的选择 ID，也不把它们当成库中已删除的文件。
        for rel in sorted(set(changed_files(baseline, files)) - incoming):
            if not accepted(rel):
                continue
            # 与比较树一致，add 表示仅在右侧，remove 表示仅在项目中。
            kind = "add" if rel not in files else "remove" if rel not in baseline else "edit"
            self.outgoing.append(dict(path=[project["label"], *tree_path(rel)], file=rel, kind=kind))

    def compare(self, project, other, supplier=False, baseline=None, progress=None, only=None, *,
                database=False, stop=None, skip_local=False):
        root = Path(project["path"])
        if root.resolve() != root or other == root:
            raise ValueError(tr("Выберите другую папку исходников"))
        _cfg, ext = configuration_descriptor(root)
        if only is not None and CONFIG not in only and not supplier:
            # При выгрузке изменений платформа может не повторять неизменённый корень.
            other_ext = ext
        else:
            ref, other_ext = configuration_descriptor(other)
        if ext != other_ext or ext != (project["kind"] == "extension"):
            raise ValueError(tr("Вид исходников не совпадает с видом проекта"))
        dump, source = ComparedDump(root), ComparedDump(other)
        rules = dump.support
        replace_identity = (database and ext and not supplier and not rules.rules and not rules.error
                            and not source.support.rules and not source.support.error
                            and ((only is not None and CONFIG not in only)
                                 or _cfg.findtext("Properties/Name") == ref.findtext("Properties/Name")))
        if supplier:
            if ext:
                raise ValueError(tr("Выберите основную конфигурацию"))
            name = ref.findtext("Properties/Name")
            version = ref.findtext("Properties/Version", "")
            vendor = ref.findtext("Properties/Vendor", "")
            if rules.rules and any(
                a and a != b
                for a, b in [(rules.name, name), (rules.version, version), (rules.vendor, vendor)]
            ):
                raise ValueError(tr("Имя, версия или поставщик не совпадают с правилами поддержки"))
            self.set_title(tr.mark("Типовая · {strip}"), {'strip': (f"{name} {version} {vendor}".strip())})
        key = project["id"]
        if ext:
            self.extensions.add(key)
        if supplier and rules.parent_ids:
            self.supplier_ids[key] = {parent.encode(): uid.encode() for uid, parent in rules.parent_ids.items()}
        support = None
        replaced = False
        if database and not supplier and not ext and _cfg.get("uuid"):
            if (only is not None and CONFIG not in only) or _cfg.get("uuid").lower() == ref.get("uuid", "").lower():
                support = DatabaseRules(dump, source, only, baseline)
                self.database_rules[key] = support
            else:
                replaced = True
                self.show_other(_cfg, ref)
        if progress:
            progress(0, 0)
        if only is None:
            with ThreadPoolExecutor(max_workers=2) as pool:
                local, incoming = pool.map(localized(lambda path: inventory(path, stop=stop)), (root, other))
        else:
            # 选择性导出只比较索引给出的路径，未导出的本地文件不表示删除。
            local, incoming = scoped_files(root, only), scoped_files(other, only)
        self.targets[key] = (dump, other, rules, None if database else local)
        names = local.keys() | incoming.keys()
        for rel in local:
            if rel.endswith("/Ext/CommandModule.bsl") and "/Commands/" in rel:
                self.command_files[root / descriptor_path(rel)].add(root / rel)
        if len({os.path.normcase(n) for n in names}) != len(names):
            raise ValueError(tr("Различается регистр имён файлов. Согласуйте имена перед объединением."))
        owners = added_object_files(names, local, incoming)
        structure = Structure(dump, other, local, incoming, only, ext)
        groups, moved = structure.groups, structure.moved
        renamed = defaultdict(dict)
        for rel, left, right in different_files(root, other, sorted(names), local, incoming, progress):
            if foreign(rel):
                continue
            if rel == RULES and left in (None, *NO_DELIVERIES) and right in (None, *NO_DELIVERIES):
                continue
            if ext and right and rel.endswith("/Ext/Form.xml") and valid_form(rel):
                # Partial database exports can place Items beside the selected XML without separate version IDs.
                try:
                    pictures = {}
                    for item in picture_paths(right, rel, borrowed_only=True):
                        if not safe_file(root, item).exists():
                            safe_file(other, item)
                            pictures[item] = digest(read(other, item))
                    if pictures:
                        self.form_pictures[key, rel] = pictures
                except (ValueError, OSError) as error:
                    # A broken resource in an unselected form must not block unrelated changes.
                    self.form_pictures[key, rel] = str(error)
            path = [project["label"], *tree_path(rel)]
            hashes = digest(left), digest(right)
            if skip_local and matches_loaded(rel, right, hashes[1], baseline.get(rel)):
                # В базе остался именно загруженный файл. Новая правка проекта пойдёт в следующий пакет.
                continue
            origin = ""
            if isinstance(baseline, dict):
                old = baseline.get(rel)
                if old == (hashes[0].hex() if hashes[0] else None):
                    origin = "База"
                elif old == (hashes[1].hex() if hashes[1] else None):
                    origin = "Проект"
                else:
                    origin = "Обе стороны"
            if support and rel == RULES:
                for uid, trail, a, b in support.descriptions():
                    index = len(self.changes)
                    support.groups[uid].append(index)
                    self.changes.append(Change(key, rel, None, *hashes, False, rule_id=uid))
                    self.rows.append(dict(id=index, path=[project["label"], *trail, tr("Поддержка")],
                                          kind="edit", left=a, right=b, locked=False, file=rel,
                                          origin=origin, rule=True))
                if support.modes and support.rewrite(support.modes) == right:
                    continue
                path = [project["label"], tr("Настройки поставки")]
            is_xml = rel.lower().endswith(".xml")
            is_bsl = rel.lower().endswith(".bsl")
            # Pictures, help, templates and packages are opaque: any file inside Ext is taken byte for byte.
            resource = not (is_xml or is_bsl) and rel.lower() != RULES.lower() and "Ext" in rel.split("/")[:-1]
            kind = "add" if left is None else "remove" if right is None else "edit"
            parts = rel.split("/")
            descriptor = is_xml and "Ext" not in parts
            invalid_owner = owners.get(rel) == rel and not valid_added_owner(rel, right)
            reason = ""
            if rel.lower() == RULES.lower():
                reason = (tr("Смена поставки или общих настроек требует отдельной проверки. "
                          "Правила других объектов останутся без изменений.")
                          if support else tr("Настройки поставки нельзя перенести из этого источника."))
            elif not (is_xml or is_bsl or resource):
                reason = tr("Файл лежит вне папки Ext, IDE не знает, к чему он относится.")
            elif replaced and is_xml and kind != "edit" and other_owner(dump, source, rel):
                reason = tr("Добавить или удалить объект нельзя: его владелец из другой конфигурации.")
            elif rules.error:
                reason = tr("Не удалось прочитать правила поддержки проекта.")
            elif rules.locked:
                reason = tr("Изменение конфигурации запрещено правилами поддержки.")
            elif invalid_owner:
                reason = tr("В описании нового объекта неверный вид, имя или идентификатор.")
            # 新对象的描述文件尚未写入本地，已有文件仍按本地所有者检查，避免用传入的 UUID 绕过限制。
            elif rules.rules and (not writable(dump, source, rel, left, right, rules)
                                  or is_xml and kind != "edit" and has_lock(ET.fromstring(left or right), rules)):
                reason = support_reason(rules, left or right) if descriptor else ""
                if not reason:
                    reason = rel + " · " + tr("Объект закрыт правилами поддержки или его описание не найдено.")
            modes = support.file(rel, left, right) if support and (is_xml or is_bsl or resource) else None
            exact = bool(modes and (modes.exact or resource) and not invalid_owner)
            if is_xml and kind == "edit" and not exact:
                replacement = rel if replace_identity and "Ext" not in rel.split("/") else None
                items = fragments(left, right, rules, supplier, replacement)
                if modes and not rules.error and not support.incoming.error:
                    items = list(items)
                    # A protected attribute belongs to the owner's XML. Accept only the
                    # complete platform file, never a synthetic edit of that attribute.
                    exact = any(item[-1] for item in items) and has_lock(ET.fromstring(left), rules)
            if exact or not is_xml or kind != "edit":
                if exact:
                    reason = ""

                items = [([], None, file_size(left), file_size(right), False)]
            owner = descriptor_path(rel)
            if not reason:
                reason = structure.form_issue(owner)
            if not reason and kind == "add" and "/Ext/" in rel and "/Commands/" not in rel:
                if not structure.present(owner):
                    reason = missing_descriptor(owner)
            if descriptor and kind == "remove" and not reason:
                # Hidden or unexported local files have no selectable row.
                for child in (root / rel[:-4]).rglob("*"):
                    item = child.relative_to(root).as_posix()
                    if (item not in local or item in incoming or foreign(item)) and child.is_file():
                        reason = tr("Остались файлы объекта · {name} · {as_posix}", {"name": Path(rel).name, "as_posix": item})
                        break
            positions = {}
            protected_reason = None
            different_id = (replaced and descriptor and kind == "edit"
                            and xml(left)[0].get("uuid") != xml(right)[0].get("uuid"))
            for trail, pos, a, b, protected in items:
                if not trail and "Ext" not in rel.split("/") and rel != CONFIG:
                    trail = [tr("Описание")]
                closed = reason
                if protected and not reason:
                    closed = (tr("Это описание из другой конфигурации.")
                              if different_id else
                              tr("Изменение закрыто правилами поддержки или описание принадлежит другому объекту."))
                    if descriptor and (isinstance(pos, str) and pos == composition_position(xml(left)[0])
                                       or isinstance(pos, tuple) and pos[1].startswith("Commands/")):
                        if protected_reason is None:
                            protected_reason = support_reason(rules, left, right)
                        closed = protected_reason or closed
                change = Change(key, rel, pos, *hashes, bool(closed), exact=exact)
                full = [project["label"], *trail] if rel == CONFIG and isinstance(pos, tuple) and pos[1] else path + trail
                index = len(self.changes)
                # Every descendant moves with a new or removed owner, including nested forms.
                if owner in moved:
                    groups[owner].add(index)
                if len(parts) > 2 and parts[0] != "Ext":
                    top = f"{parts[0]}/{parts[1]}.xml"
                    if top in moved:
                        groups[top].add(index)
                if "Ext" in parts:
                    # Picture.xml names the file in Picture/, Help.xml the pages in Help/, Form.xml its pictures.
                    folder = re.match(r"(?:.*/)?Ext/[^/]+(?=/)", rel) if resource and kind != "edit" else None
                    if folder:
                        groups[folder[0] + ".xml"].add(index)
                    elif is_xml or rel.endswith("/Ext/CommandModule.bsl"):
                        groups[rel].add(index)
                if modes:
                    for uid in modes.related:
                        support.groups[uid].append(index)
                self.rows.append(
                    dict(
                        id=len(self.changes),
                        path=full,
                        kind=kind,
                        left=a,
                        right=b,
                        locked=change.locked,
                        file=rel,
                        origin=origin,
                        modes=modes.labels if modes else None,
                        exact=exact,
                        reason=closed,
                    )
                )
                self.changes.append(change)
                positions[pos] = index
            if positions and descriptor:
                if kind != "edit":
                    # The descriptor already in memory gives both the rename UUID and its children's records.
                    try:
                        obj = xml(left or right)[0]
                    except (ET.ParseError, IndexError):
                        obj = None
                    uid = obj.get("uuid", "").lower() if obj is not None else ""
                    if len(parts) >= 2 and UUID.fullmatch(uid):
                        renamed[parts[-2], uid][kind] = positions[None]
                        if (not database and not supplier and not ext and only is None and len(parts) == 2
                                and obj.tag in LABELS and plural(obj.tag) == parts[0]
                                and obj.findtext("Properties/Name") == parts[1][:-4]):
                            self.rows[positions[None]]["candidate"] = dict(
                                type=obj.tag, name=parts[1][:-4], uuid=uid)
                    old, new = (obj, None) if right is None else (None, obj)
                else:
                    old, new = (xml(raw)[0] if b"ChildObjects" in raw or b"Default" in raw else None
                                for raw in (left, right))
                structure.inspect(rel, old, new, positions)
                if kind == "edit" and old is not None:
                    pos = composition_position(old)
                    if pos and pos in positions:
                        self.rows[positions[pos]]["composition"] = True

        pairs = []
        for pair in renamed.values():
            if len(pair) == 2:
                self.rows[pair["remove"]]["renamed"] = True
                pairs.append(list(pair.values()))
        needs = list(structure.finish(self.changes, self.rows))
        link_choices(self.changes, self.rows, [*pairs, *(list(g) for g in groups.values()),
                                              *(support.groups.values() if support else [])], self.groups, needs)

    def match_objects(self, target, source):
        """A separate review prevents ordinary remove/add groups from being selected with a pair."""
        error = tr("Выберите два разных объекта одного вида из текущего сравнения.")
        if (self.matched or self.update or len(self.targets) != 1
                or any(type(i) is not int or not 0 <= i < len(self.rows) for i in (target, source))):
            raise ValueError(error)
        left, right = self.rows[target], self.rows[source]
        a, b = left.get("candidate"), right.get("candidate")
        if (not a or not b or left["kind"] != "remove" or right["kind"] != "add"
                or a["type"] != b["type"] or a["uuid"] == b["uuid"]):
            raise ValueError(error)
        rows, changes, guards = self.compare_pair(left, right)
        self.unmatched = self.rows, self.changes, self.groups
        self.matched = dict(target=a, source=b)
        self.rows, self.changes, self.groups, self.match_guards = rows, changes, [], guards
        self.token = uuid4().hex  # IDs now refer to a different plan.
        return self.view()

    def compare_pair(self, left, right):
        local, incoming = left["file"][:-4], right["file"][:-4]
        project = self.changes[left["id"]].project
        dump, _, rules, _ = self.targets[project]
        rows, changes, guards = [], [], []
        form_owners = set()
        # A form descriptor sorts before the module in its directory.
        for suffix, hashes in matched_files(self.changes, local, incoming):
            rel = local + suffix
            change = Change(project, rel, None, hashes.get("left"), hashes.get("right"), True,
                            source_rel=incoming + suffix)
            before, after = self.pair(change)
            if suffix == ".xml":
                guards.append(change)
            elif (re.fullmatch(r"/Forms/[^/]+\.xml", suffix) and before and after
                  and valid_added_owner(rel, before) and valid_added_owner(change.source_rel, after)
                  and xml(before)[0].get("uuid").lower() == xml(after)[0].get("uuid").lower()):
                form_owners.add(suffix[:-4])
                guards.append(change)
            if same_contents(rel, before, after):
                continue
            reason = match_obstacle(suffix, change, before, after, form_owners, dump, rules)
            change.locked = bool(reason)
            path = [left["path"][0], *tree_path(rel)]
            if "/Ext/" not in rel:
                path.append(tr("Описание"))
            rows.append(dict(id=len(changes), path=path, file=rel, locked=change.locked, reason=reason,
                             kind="edit", left=file_size(before), right=file_size(after)))
            changes.append(change)
        return rows, changes, guards

    def unmatch_objects(self):
        if not self.unmatched:
            raise ValueError(tr("Сравнение устарело. Повторите его."))
        self.rows, self.changes, self.groups = self.unmatched
        self.matched = self.unmatched = None
        self.match_guards = []
        self.token = uuid4().hex
        return self.view()

    def pair(self, change):
        dump, other, rules, _ = self.targets[change.project]
        a, b = read(dump.root, change.rel), read(other, change.source_rel or change.rel)
        if (digest(a), digest(b)) != (change.left, change.right) or dump.support is not rules:
            raise ValueError(tr(STALE))
        return a, b

    def detail(self, index):
        if type(index) is not int or not 0 <= index < len(self.changes):
            raise ValueError(tr("Не выбрано различие"))
        change = self.changes[index]
        a, b = self.pair(change)
        if change.rule_id:
            return dict(left=self.rows[index]["left"], right=self.rows[index]["right"])

        def content(raw):
            if raw is None:
                return ""
            if not change.rel.lower().endswith((".xml", ".bsl")):
                return tr("{len} Б · SHA-256 {hexdigest}", {'len': format(len(raw)), 'hexdigest': format(sha256(raw).hexdigest())})
            if isinstance(change.position, tuple) and not change.position[1]:
                raw = raw[slice(*composition_span(raw))]
            elif isinstance(change.position, tuple):
                pos, rel = change.position
                names = references(xml(raw)[0].find("ChildObjects"))
                if rel not in names:
                    return ""
                child = f"{pos}.{names.index(rel)}"
                start, end = _spans(raw, {child}, True)[child]
                raw = raw[start:end]
            elif change.position == DESCRIPTION:
                start, end = composition_span(raw)
                raw = raw[:start] + raw[end:]
            elif change.position:
                start, end = _spans(raw, {change.position}, True)[change.position]
                raw = raw[start:end]
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError(tr("Фрагмент больше 8 МБ. Откройте файл отдельно."))
            return raw.decode("utf-8-sig")

        return dict(left=content(a), right=content(b))

    def module_results(self, selected, results):
        error = tr("Неверный результат объединения модуля")
        if not isinstance(results, list):
            raise ValueError(error)
        texts = {}
        for item in results:
            if not isinstance(item, dict):
                raise ValueError(error)
            i, text = item.get("index"), item.get("text")
            if type(i) is not int or i not in selected or i in texts:
                raise ValueError(error)
            change = self.changes[i]
            if (change.locked or change.exact or change.position is not None or change.right is None
                    or not change.rel.lower().endswith(".bsl")
                    or not isinstance(text, str) or "\x00" in text):
                raise ValueError(error)
            texts[i] = text
        return {(self.changes[i].project, self.changes[i].rel): text for i, text in texts.items()}

    def members(self, row):
        return self.groups[row["group"]]["members"] if "group" in row else [row["id"]]

    def selection(self, ids, module_results=None):
        if not isinstance(ids, list) or any(
            type(i) is not int or not 0 <= i < len(self.changes) for i in ids
        ):
            raise ValueError(tr("Неверный выбор изменений"))
        groups = defaultdict(list)
        selected = set(ids)
        results = {} if module_results is None else self.module_results(selected, module_results)
        seen = set()
        for i in selected:
            c = self.changes[i]
            if c.locked:
                raise ValueError(tr("Изменение недоступно · {rel} · {value}", {'rel': format(c.rel), 'value': format(self.rows[i]['reason'])}))
            key = self.rows[i].get("group")
            if key is not None and key not in seen:
                seen.add(key)
                group = self.groups[key]
                linked = group["members"] + [self.groups[k]["members"][0] for k in group["requires"]]
                missing = next((self.rows[j] for j in linked if j not in selected), None)
                if missing:
                    message = tr("Выберите все связанные изменения · {rel}", {"rel": c.rel})
                    raise ValueError(tr('{message} Отметьте строку "{label}" в разделе "{section}".',
                                        {"message": message, "label": missing["path"][-1],
                                         "section": " → ".join(missing["path"][:-1])}))
            groups[c.project, c.rel].append(c)
        return groups, results

    def include_form_pictures(self, groups, writes):
        for key in self.form_pictures.keys() & groups.keys():
            project, rel = key
            dump, other, rules, _ = self.targets[project]
            final = writes[dump.root / rel][1]
            if final is None:
                continue
            required = picture_paths(final, rel, borrowed_only=True)
            if not required:
                continue
            owner = rel.removesuffix("/Ext/Form.xml") + ".xml"
            path = dump.root / owner
            raw = writes[path][1] if path in writes else read(dump.root, owner)
            if not raw or not valid_added_owner(owner, raw) or xml(raw)[0].findtext(
                    "Properties/ObjectBelonging") != "Adopted":
                continue
            if not dump.permission(owner, raw, rules)[0]:
                raise ValueError(tr("Изменение недоступно · {owner}", {'owner': owner}))
            pictures = self.form_pictures[key]
            if isinstance(pictures, str):
                raise ValueError(pictures)
            for item in sorted(required):
                target = safe_file(dump.root, item)
                if target in writes:
                    continue
                if item not in pictures:
                    if not target.is_file():
                        raise ValueError(tr(STALE))
                    continue
                expected = pictures[item]
                if target.exists():
                    raise ValueError(tr(STALE))
                safe_file(other, item)
                payload = read(other, item)
                if digest(payload) != expected:
                    raise ValueError(tr(STALE))
                if payload is None:
                    raise ValueError(tr("Не найдена картинка входящей формы · {item}", {'item': item}))
                writes[target] = (None, payload)

    def apply(self, ids, module_results=None):
        return self.apply_selection(self.selection(ids, module_results))

    def apply_selection(self, selection, activity=None, writer=None, update_identities=None):
        groups, results = selection
        self.warnings.clear()
        if not groups:
            return 0
        writes = {}
        deleted = set()
        identities = {}
        if activity:
            activity.step(tr("Проверка правил поддержки"))
        if any(not support.verify(read) for support in self.database_rules.values()):
            raise ValueError(tr(STALE))
        # 数据库比较只重读所选文件，pair 和 commit 分别校验两侧内容和写入前的原文。
        for dump, _, rules, local in self.targets.values():
            if dump.support is not rules or (local is not None and inventory(dump.root) != local):
                raise ValueError(tr(STALE))
        if activity:
            activity.step(tr("Проверка выбранных файлов и объединение"))
        for owner in self.match_guards:
            self.pair(owner)
        for (project, rel), changes in groups.items():
            first = changes[0]
            a, b = self.pair(first)
            updated = b
            if first.rule_id:
                updated = self.database_rules[project].rewrite(c.rule_id for c in changes)
            elif (project, rel) in results:
                original = b if a is None else a
                text = results[project, rel].replace("\r\n", "\n").replace("\r", "\n")
                updated = line_endings(
                    text.encode("utf-8-sig" if original.startswith(BOM_UTF8) else "utf-8"), original)
                if len(updated) > 8 * 1024 * 1024:
                    raise ValueError(tr("Результат объединения модуля больше 8 МБ"))
            elif any(c.position == DESCRIPTION for c in changes):
                newline = line_endings(b"\n", a)
                refs = [c.position for c in changes if isinstance(c.position, tuple)]
                pos = composition_position(xml(a)[0])
                start, end = composition_span(b)
                old = composition_span(a)
                if refs:
                    contents = merge_references(a, b, pos, old, {rel for _, rel in refs}, newline)
                elif any(c.position == pos for c in changes):
                    contents = xml_endings(b[start:end], newline)
                else:
                    contents = a[slice(*old)]
                # Everything around the composition is the transferred description.
                updated = xml_endings(b[:start], newline) + contents + xml_endings(b[end:], newline)
                identities[project] = xml(b)[0].get("uuid").lower()
            elif first.position:
                newline = line_endings(b"\n", a)
                wanted = {c.position for c in changes if isinstance(c.position, str)}
                refs = [c.position for c in changes if isinstance(c.position, tuple)]
                if refs:
                    wanted.add(refs[0][0])
                left, right = _spans(a, wanted, True), _spans(b, wanted, True)
                updated = a
                for pos in sorted(wanted, key=left.get, reverse=True):
                    start, end = left[pos]
                    if refs and pos == refs[0][0]:
                        value = merge_references(a, b, pos, (start, end), {rel for _, rel in refs}, newline)
                    else:
                        value = xml_endings(b[slice(*right[pos])], newline)
                        # Keep the local IDs of all matched members, including nested columns.
                        if project in self.supplier_ids:
                            ids = self.supplier_ids[project]
                            value = re.sub(rb'(<[\w:.-]+\b[^<>]*?\suuid\s*=\s*["\'])([\da-fA-F-]{36})',
                                           lambda m: m[1] + ids.get(m[2].lower(), m[2]), value)
                    updated = updated[:start] + value + updated[end:]
            if updated is not None and rel.lower().endswith(".xml"):
                ET.fromstring(updated)
            if updated is not None and rel.lower().endswith(".bsl"):
                updated.decode("utf-8-sig")
            root = self.targets[project][0].root
            writes[root / rel] = (a, updated)
            if updated is None:
                deleted.add((root, Path(rel)))
            if activity:
                activity.files(len(writes), len(groups))
        self.include_form_pictures(groups, writes)

        warnings = {}
        for key, (dump, other, _, _) in self.targets.items():
            validate_structure(dump.root, writes, extension=key in self.extensions, warnings=warnings,
                               command_files=self.command_files, source=other)
        self.warnings.extend(warnings)
        if activity:
            for warning in self.warnings:
                activity.step(tr("Предупреждение · {warning}", {"warning": warning}))
            activity.step(tr("Запись файлов проекта и резервных копий"))
        # 仅提交阶段与文档读写互斥，等待平台和扫描目录不占用 HTTP 写锁。
        with writer if writer is not None else nullcontext():
            commit(writes, self.token, activity, update_identities, identities, title=self.title,
                   remove=removed_folders(deleted))
        return len(writes)


def composition_span(raw):
    pos = composition_position(xml(raw)[0])
    return _spans(raw, {pos}, True)[pos]


def merge_references(a, b, pos, span, chosen, newline):
    old, new = [references(xml(raw)[0].find("ChildObjects")) for raw in (a, b)]
    before, after = set(old), set(new)
    # Weave new entries around the retained entries. Only the order row can move
    # two existing entries past each other. Keep local-only entries on either path.
    items = [k for k in old if k not in chosen or k in after]
    if "" in chosen:
        shared = iter(k for k in new if k in before)
        items = [next(shared) if k in after else k for k in items]
    index = 0
    result = []
    for item in new:
        if item in before:
            while index < len(items):
                result.append(items[index])
                index += 1
                if result[-1] == item:
                    break
        elif item in chosen:
            result.append(item)
    result.extend(items[index:])

    def chunks(raw, names):
        spans = _spans(raw, {f"{pos}.{i}" for i in range(len(names))}, True)
        return {name: raw[slice(*spans[f"{pos}.{i}"])] for i, name in enumerate(names)}

    parts = chunks(b, new)
    parts.update(chunks(a, old))
    element = a[slice(*span)]
    opening = element[: element.index(b">") + 1].replace(b"/>", b">")
    return (
        opening
        + b"".join(newline + b"\t\t\t" + parts[item] for item in result)
        + newline
        + b"\t\t</ChildObjects>"
    )


def validate_structure(root, writes, *, extension=None, warnings=None, command_files=None, source=None):
    """Linked choices are complete. Report incomplete exports, keep restore and borrowing strict."""

    owners = {}

    def refs(path, raw):
        if not raw:
            return ET.Element("empty"), set()
        obj = xml(raw)
        if obj.tag != "MetaDataObject" or not len(obj):
            raise ValueError(tr("Неверное описание метаданных · {name}", {'name': path.name}))
        base = root if path == root / CONFIG else path.with_suffix("")
        return obj[0], {
            base / object_path(item.tag, item.text.strip())
            for item in obj[0].findall("ChildObjects/*")
            if not len(item) and (item.text or "").strip()
        }

    def exists(path):
        return writes[path][1] is not None if path in writes else checked(path).is_file()

    def owner(path):
        if path not in owners:
            raw = writes[path][1] if path in writes else read(root, path.relative_to(root))
            owners[path] = refs(path, raw)
        return owners[path]

    def commands(obj):
        return {name.text for name in obj.findall("ChildObjects/Command/Properties/Name") if name.text}

    def check_defaults(path):
        obj, children = owner(path)
        for prop in obj.findall("Properties/*"):
            target = default_target(path, obj, prop)
            if not target or target in children and exists(target):
                continue
            if path != root / CONFIG:
                message = tr('Нет формы "{name}" у объекта "{owner}".', {"name": target.stem, "owner": path.stem})
            elif prop.tag == "DefaultLanguage":
                message = tr('Нет языка "{name}" в конфигурации.', {"name": target.stem})
            else:
                message = tr('Нет формы "{name}" в конфигурации.', {"name": target.stem})
            warnings[message] = None

    def orphan_module(path, name):
        warnings[tr('Нет команды "{name}" у объекта "{owner}".', {"name": name, "owner": path.stem})] = None

    def mismatch(path):
        if exists(path):
            message = tr('Нет записи о "{name}" в составе.', {"name": path.stem})
        else:
            message = tr('Нет описания объекта "{name}".', {"name": path.stem})
        warnings[message] = None

    defaults = set()
    for path, (old, new) in writes.items():
        if not path.is_relative_to(root):
            continue
        if path == root / RULES:
            continue
        parts = path.relative_to(root).parts
        if "Ext" in parts:
            idx = parts.index("Ext")
            command = parts[idx - 1] if idx >= 2 and parts[idx - 2] == "Commands" else None
            if command:
                idx -= 2
            parent = root.joinpath(*parts[:idx]).with_suffix(".xml") if idx else root / CONFIG
            if new is not None and not exists(parent):
                if warnings is None:
                    raise ValueError(tr("Выберите также описание объекта · {str}", {"str": str(parent)}))
                mismatch(parent)
            elif warnings is not None and new is not None and command and path.name == "CommandModule.bsl":
                if command not in commands(owner(parent)[0]):
                    orphan_module(parent, command)
            continue
        if path.suffix.lower() != ".xml":
            raise ValueError(tr("Неизвестный файл {name}", {"name": path.name}))
        _, a = refs(path, old)
        after, b = owners[path] = refs(path, new)
        defaults.add(path)
        if warnings is not None and new is not None:
            current = commands(after)
            for module in command_files.get(path, ()):
                name = module.parents[1].name
                if name not in current and exists(module):
                    orphan_module(path, name)
        for child in a ^ b:
            if exists(child) != (child in b):
                if warnings is None:
                    raise ValueError(tr("Согласуйте состав объекта и описание · {name}", {"name": child.name}))
                mismatch(child)
        if old is None or new is None:
            if len(parts) < 2:
                raise ValueError(tr("Нельзя удалить конфигурацию"))
            parent = root / CONFIG if len(parts) == 2 else path.parent.parent.with_suffix(".xml")
            defaults.add(parent)
            if (path in owner(parent)[1]) != (new is not None):
                if warnings is None:
                    raise ValueError(tr("Выберите также изменение состава · {name}", {"name": parent.name}))
                mismatch(path)
            rest = path.with_suffix("").rglob("*") if new is None else ()
            for left in rest:
                if left.is_file() and exists(left):
                    rel = left.relative_to(root).as_posix()
                    message = tr("Остались файлы объекта · {name} · {as_posix}", {"name": path.name, "as_posix": rel})
                    if warnings is None or not accepted(rel) or not checked(source / rel).is_file():
                        raise ValueError(message)
                    warnings[message] = None
    if extension is False:
        for path in sorted(defaults):
            check_defaults(path)
