"""Per-component version index and immutable ZIP input for one 1C update."""

from language import tr
import json
import os
import re
import subprocess
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass, field, replace
from hashlib import sha256
from html import unescape
from itertools import chain
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from form_resources import picture_paths, safe_file, valid_form
from incoming import EMPTY_MODULES, SINGLE_XML
from merge_support import RULES, changed_outside, edited_delivery
from metadata import xml
from module_slots import ROOT_MODULES, SLOTS
from object_kinds import LABELS, object_path, plural
from reader_core import core
from restructure_rules import SUPPORT_CHANGED
from storage import checked
from templates import RESOURCE as TEMPLATE_RESOURCE

FOLDERS = {plural(kind): kind for kind in LABELS}
# Parts of an object that live only in the XML of their owner.
EMBEDDED = {"Attribute", "TabularSection", "Dimension", "Resource", "EnumValue", "Command", "Column", "AddressingAttribute",
            "AccountingFlag", "ExtDimensionAccountingFlag", "URLTemplate", "Method", "Operation", "Parameter"}
# Parts with descriptions of their own, the owner only names them.
LINKED = {"Form", "Template", "Subsystem"}
# Files with a version of their own in ConfigDumpInfo.xml. Pages and pictures lie next to the first three.
COMPANIONS = {"Help", "Picture", "Template"}
RESOURCES = SINGLE_XML | COMPANIONS | {"CommandModule", "Package", "HomePageWorkArea", "MainSectionCommandInterface",
                                       "ClientApplicationInterface"}
# Rights, help, pictures and templates always hold something, and there can be thousands of them: they are not read for this.
MAY_BE_BLANK = RESOURCES - COMPANIONS - {"Rights"}
SUFFIXES = {"CommandModule": ".bsl", "Package": ".bin"}
COMPANION = re.compile(r"(.+/Ext/(?:" + "|".join(sorted(COMPANIONS)) + r"))(?:\.xml|(?<=Template)\.(?:bin|txt)|(/).+)")


def read_xml(root, rel):
    try:
        return xml(checked(root / rel))
    except ET.ParseError as exc:
        raise broken_xml(rel, exc) from exc


def broken_xml(rel, exc):
    # The position alone does not tell which of the thousands of sources is broken.
    return ValueError(tr.shared("Ошибка XML в файле {rel} · {exc}", {"rel": rel, "exc": str(exc)}))


def blank_xml(root, rel):
    """No text and no attributes below the root. Reading stops at the first of them."""
    top = None
    try:
        with checked(root / rel).open("rb") as source:
            for event, item in ET.iterparse(source, ("start", "end")):
                if top is None:
                    top = item
                elif event == "end" and item is not top and (item.attrib or (item.text or "").strip()):
                    return False
    except ET.ParseError as exc:
        raise broken_xml(rel, exc) from exc
    return True


def type_ids(item):
    return [(node.text or "").strip().lower() for generated in item.iter("GeneratedType") for node in generated]


@dataclass(frozen=True)
class FullPlan:
    reason: str


@dataclass
class PartialPlan:
    files: list[str]
    existing: set[str]
    added: dict[str, str]
    new_modules: set[str] = field(default_factory=set)
    dependencies: set[str] = field(default_factory=set)
    new_resources: set[str] = field(default_factory=set)
    # Команды, которые появились в описании владельца, исчезли из него или сменили имя.
    commands: set[str] = field(default_factory=set)
    # Формы, макеты и подсистемы, которые владелец называет, а база ещё не знает.
    unknown: set[str] = field(default_factory=set)
    # 1С не хранит ресурс без содержимого, поэтому у пустых загруженных файлов записи после загрузки может не быть.
    optional: set[str] = field(default_factory=set)
    # UUID новых объектов и частей с полными именами, идентификаторы их типов и типов из всех прочитанных описаний.
    identifiers: dict[str, str] = field(default_factory=dict)
    new_types: dict[str, str] = field(default_factory=dict)
    types: Counter = field(default_factory=Counter)
    repeated: str = ""
    # Files that must be in the base before the others: new support rules and what goes with them.
    rules: set[str] = field(default_factory=set)
    # Full names of the objects, forms, templates, subsystems and commands that the project no longer has.
    deleted: set[str] = field(default_factory=set)

    def loads(self):
        """1C checks a module, a form or a template by the rules that were in the base before the load, see #238.
        Descriptions of objects alone are accepted together with the new rules."""
        rest = [rel for rel in self.files if rel not in self.rules]
        if not self.rules or not any("Ext/" in rel for rel in rest):
            return [self]
        parts = {rel for rel in self.dependencies - self.rules if "/Ext/" in rel}
        return [replace(self, files=[rel for rel in self.files if rel in self.rules], dependencies=self.dependencies - parts),
                replace(self, files=rest, dependencies=parts)]

    def claim(self, item, name):
        """Identifiers and types of a new object or part. A part copied by hand may keep those of the original."""
        uid = item.get("uuid").lower()
        tail = "." + ".".join(name.split(".")[1::2])
        copied = uid in self.identifiers
        self.identifiers[uid] = name
        for generated in item.findall("InternalInfo/GeneratedType"):
            copied |= not generated.get("name", tail).endswith(tail)
            # У типа списка бывает идентификатор самого объекта, это не повтор.
            self.new_types.update((value, name) for value in type_ids(generated) if value != uid)
        if copied:
            self.repeated = self.repeated or name

    def verify_added(self, result):
        if self.deleted:
            # A command has no row of its own, it is listed with its owner.
            names = chain((name for name, _ in result.rows.values()), *(children.values() for children in result.children.values()))
            if left := next((name for name in names if name and erased(name, self.deleted)), None):
                raise ValueError(tr("Платформа не подтвердила удаление · {left}", {'left': left}))
        for rel in sorted(self.new_modules - result.modules.keys()):
            raise ValueError(tr("Платформа не подтвердила добавление модуля · {rel}", {'rel': rel}))
        for uid, name in self.added.items():
            if result.rows.get(uid, (None,))[0] != name:
                raise ValueError(tr("Платформа не подтвердила добавление объекта · {name}", {'name': name}))
        names = {name for name, _ in result.rows.values()} if self.new_resources else set()
        for name in sorted(self.new_resources - self.optional - names):
            raise ValueError(tr("Платформа не подтвердила загрузку · {name}", {'name': name}))


def module_descriptor(rel):
    parts = rel.split("/")
    if len(parts) != 4 or parts[2] != "Ext" or not parts[3].endswith(".bsl"):
        return None
    folder, name, _, filename = parts
    if any(kind in LABELS and plural(kind) == folder and filename[:-4] in slots
           for kind, slots in SLOTS.items()):
        return f"{folder}/{name}.xml"


def record_name(rel, configuration):
    """Name of the ConfigDumpInfo.xml record that holds the version of this file."""
    if rel == "Configuration.xml":
        return configuration
    parts = rel.split("/")
    names = []
    while len(parts) > 1 and parts[0] in FOLDERS:
        names += FOLDERS[parts[0]], parts[1].removesuffix(".xml")
        parts = parts[2:]
    if len(parts) > 1 and parts[0] == "Ext":
        names = (names or [configuration]) + [parts[1].partition(".")[0]]
    elif parts:
        return ""
    return ".".join(names)


def record_folder(name):
    """Folder with the files of this object, form, template, subsystem or command."""
    parts = name.split(".")
    return "".join(f"{plural(kind)}/{item}/" for kind, item in zip(parts[::2], parts[1::2]))


def erased(name, deleted):
    """A deleted object goes with its forms, modules and other parts."""
    parts = name.split(".")
    return any(".".join(parts[:size]) in deleted for size in range(2, len(parts) + 1, 2))


def mentioned(root, current, names):
    """1C refuses the whole project while something in it still names a deleted object. A partial load of the same project
    passes: 1C erases the mention in the base without a word and leaves the version of its owner as it was, see #252."""
    # The kind before the name of an object varies: Catalog, CatalogRef, style. A part is always named in full.
    words = {name if name.count(".") > 1 else name.split(".")[1]: name.count(".") > 1 for name in names}
    needles = [word.encode() for word in words]
    pattern = re.compile("|".join((r"(?<!\w)" if part else "(?<=[.:])") + re.escape(word) + r"(?!\w)" for word, part in words.items()))
    for rel in current:
        if rel.endswith(".xml"):
            raw = checked(root / rel).read_bytes()
            if b"&#" in raw:
                # Other programs may write letters as their numbers.
                raw = unescape(raw.decode("utf-8-sig", "replace")).encode()
            if any(needle in raw for needle in needles) and pattern.search(raw.decode("utf-8-sig", "replace")):
                return True
    return False


def template_groups(paths, current):
    groups = {}
    for rel in paths:
        if "/Templates/" not in rel:
            continue
        parts = rel.split("/", 4)
        if len(parts) < 4 or parts[2] != "Templates":
            continue
        if len(parts) == 4 and rel.endswith(".xml"):
            prefix = rel[:-4]
        elif match := TEMPLATE_RESOURCE.fullmatch(rel):
            prefix = match["base"]
        else:
            continue
        groups[prefix] = {prefix + ".xml"}
    if not groups:
        return groups
    # HTML 模板还包含各语言的页面，必须从同一份快照中一起选取。
    for rel in current:
        if "/Templates/" in rel:
            prefix = rel.rpartition("/Ext/")[0]
            if prefix in groups and TEMPLATE_RESOURCE.fullmatch(rel):
                groups[prefix].add(rel)
    return groups


def module_plan(previous, current):
    """A confirmed generation and unchanged owner files suffice for standalone BSL."""
    if previous.keys() - current.keys():
        return None
    files = sorted(rel for rel, digest in current.items() if previous.get(rel) != digest)
    for rel in files:
        owner = "Configuration.xml" if rel in ROOT_MODULES else module_descriptor(rel)
        if not owner or owner not in previous or previous[owner] != current[owner]:
            return None
    # Индекса базы ещё нет, поэтому после загрузки в нём должны найтись все эти модули.
    return PartialPlan(files, set(), {}, {rel for rel in files if current[rel] not in EMPTY_MODULES})


def command_line_plan(plan):
    """Only ibcmd takes the files as arguments, everything else reads them from a list file."""
    if isinstance(plan, PartialPlan) and len(subprocess.list2cmdline(plan.files)) > 24000:
        return FullPlan(tr("список файлов превышает лимит в 24 000 символов"))
    return plan


def version_entries(text):
    if core and isinstance(text, str):
        rows = core.versions(text)
        if rows is not None:
            yield from rows
            return
    root = ET.fromstring(text)
    entries = root.find("{*}ConfigVersions")
    if entries is None or root.tag.split("}")[-1] != "ConfigDumpInfo":
        raise ValueError(tr("Платформа не вернула версии конфигурации"))
    for item in entries:
        children = None
        if len(item):
            children = {child.get("id"): child.get("name") for child in item.iterfind(".//{*}Metadata")}
        yield item.get("name"), item.get("id"), item.get("configVersion"), children


class VersionIndex:
    def __init__(self, text):
        self.text = text
        self.rows = {}
        self.modules = {}
        self.descriptors = {}
        self.configuration = None
        self.forms = {}
        self.children = {}
        self.subsystems = {}
        self.linked = {}
        root_modules = {}
        values = []
        for name, uid, version, children in version_entries(text):
            if not name or not uid or not version or uid in self.rows:
                raise ValueError(tr("Неполная или повторная запись версии метаданных"))
            self.rows[uid] = (name, version)
            if children is not None:
                self.children[uid] = children
            values.append((name, uid, version))
            parts = name.split(".")
            size = len(parts)
            if size == 2 and parts[0] == "Configuration":
                self.configuration = (uid, name)
            if size == 4 and parts[2] == "Form":
                self.forms[f"{plural(parts[0])}/{parts[1]}/Forms/{parts[3]}"] = uid
            if size == 2 and parts[0] == "CommonForm":
                self.forms[f"CommonForms/{parts[1]}"] = uid
            if size == 2 and parts[0] in LABELS and parts[0] != "Configuration":
                self.descriptors[f"{plural(parts[0])}/{parts[1]}.xml"] = uid
            if parts[0] == "Subsystem" and size > 3 and set(parts[::2]) == {"Subsystem"}:
                self.subsystems["/".join("Subsystems/" + part for part in parts[1::2]) + ".xml"] = uid
            if size > 3 and size % 2 == 0 and parts[-2] in LINKED:
                self.linked.setdefault(".".join(parts[:-2]), set()).add(name)
            if size == 3 and parts[0] == "Configuration" and parts[2] in ROOT_MODULES.values():
                root_modules[name] = uid
            elif size == 3 and parts[2] in SLOTS.get(parts[0], ()):
                kind, obj, slot = parts
                self.modules[f"{plural(kind)}/{obj}/Ext/{slot}.bsl"] = uid
        # 根模块位于 Ext，版本 ID 独立于配置 UUID，且索引行的顺序不固定。
        if self.configuration:
            for rel, slot in ROOT_MODULES.items():
                uid = root_modules.get(self.configuration[1] + "." + slot)
                if uid:
                    self.modules[rel] = uid
        # Preserve the previous fingerprint for workspaces created before per-object sync.
        self.version = sha256(json.dumps(sorted(values)).encode()).hexdigest() if values else "empty"

    @classmethod
    def read(cls, directory):
        return cls((directory / "ConfigDumpInfo.xml").read_text("utf-8-sig"))

    def differences(self, other):
        return {key for key in self.rows.keys() | other.rows.keys()
                if self.rows.get(key) != other.rows.get(key) or self.children.get(key) != other.children.get(key)}

    def removed_from(self, other):
        return bool(self.rows.keys() - other.rows.keys()) or any(
            children.keys() - other.children.get(uid, {}).keys() for uid, children in self.children.items()
        )

    def described(self, rel):
        return self.descriptors.get(rel) or self.subsystems.get(rel)

    def same_descriptor(self, root, rel, *, plan=None):
        uid = self.described(rel)
        if not uid:
            return False
        descriptor = read_xml(root, rel)
        if len(descriptor) != 1 or descriptor[0].get("uuid") != uid:
            return False
        obj = descriptor[0]
        name = self.rows[uid][0]
        if name.split(".")[-2:] != [obj.tag, obj.findtext("Properties/Name", "")]:
            return False
        children = {}
        parts = []
        nested = []
        pending = [(obj, name)]
        while pending:
            parent, prefix = pending.pop()
            for child in parent.findall("ChildObjects/*"):
                if not child.get("uuid"):
                    if child.tag not in LINKED or not child.text:
                        return False
                    linked = f"{rel[:-4]}/{object_path(child.tag, child.text.strip())}"
                    if not checked(root / linked).is_file():
                        return False
                    nested.append(f"{prefix}.{child.tag}.{child.text.strip()}")
                    if plan is not None and "Configuration.xml" in plan.files:
                        self.add_linked(root, linked, plan)
                    continue
                child_id = child.get("uuid")
                child_name = child.findtext("Properties/Name")
                if not child_name or child_id in children or child_id in self.rows:
                    return False
                full = prefix + "." + child.tag + "." + child_name
                children[child_id] = full
                parts.append((child, full))
                pending.append((child, full))
        # Файл может лежать в проекте без регистрации, поэтому состав сверяется с базой.
        names, known = set(nested), self.linked.get(name, set())
        if len(names) != len(nested) or known - names - (plan.deleted if plan else set()):
            return False
        if names - known:
            if plan is None:
                return False
            plan.unknown |= names - known
        previous = self.children.get(uid, {})
        if plan is not None:
            plan.types.update(type_ids(obj))
            for item, full in parts:
                if item.get("uuid").lower() not in previous:
                    plan.claim(item, full)
        if children == previous:
            return True
        # 内嵌属性随所有者 XML 一起写入，无需单独上传或在成功后再次核对。
        if plan is None or len(set(children.values())) != len(children):
            return False
        for _, path in children.items() ^ previous.items():
            if not path or not path.startswith(name + ".") or path.split(".")[-2] not in EMBEDDED:
                return False
            if path.split(".")[-2] == "Command":
                plan.commands.add(path)
        return True

    def add_linked(self, root, rel, plan):
        plan.dependencies.add(rel)
        if rel.split("/")[-2] == "Subsystems" and checked(root / rel).is_file():
            for child in read_xml(root, rel).findall("./Subsystem/ChildObjects/Subsystem"):
                self.add_linked(root, f"{rel[:-4]}/{object_path('Subsystem', (child.text or '').strip())}", plan)

    def register_new(self, root, rel, name, plan):
        descriptor = read_xml(root, rel)
        if len(descriptor) != 1:
            return False
        obj = descriptor[0]
        uid = obj.get("uuid")
        if not uid or uid in self.rows or uid in plan.added:
            return False
        kind, expected = name.split(".")[-2:]
        if obj.tag != kind or obj.findtext("Properties/Name") != expected:
            return False
        plan.added[uid] = name
        plan.types.update(type_ids(obj))
        pending = [(obj, name)]
        while pending:
            item, full = pending.pop()
            plan.claim(item, full)
            pending += [(child, f"{full}.{child.tag}.{child.findtext('Properties/Name', '')}")
                        for child in item.findall("ChildObjects/*") if child.get("uuid")]
        return True

    def repeated(self, plan):
        """The new part whose identifier is taken. 1C refuses it in a full load, but lets it into the base in a partial one."""
        if plan.repeated:
            return plan.repeated
        if copy := next((name for value, name in plan.new_types.items() if plan.types[value] > 1), None):
            return copy
        new = plan.identifiers.keys()
        for known in (self.rows, *self.children.values()) if new else ():
            if not known.keys().isdisjoint(new):
                return plan.identifiers[min(known.keys() & new)]

    def deleted(self, root, current, removed, changed, by_name):
        """Full names of what has left the project with all its files, its registration and every mention, else None."""
        records = {record_name(rel, "") for rel in removed}
        names = {record_name(rel, "") for rel in removed if "Ext/" not in rel} & by_name.keys()
        # A command lives in the description of its owner, only its module is a file.
        names |= {record.rpartition(".")[0] for record in records if record.endswith(".CommandModule")}
        names -= {name for name in names if erased(name.rpartition(".")[0], names)}
        if not all(erased(record, names) for record in records):
            return None
        for name in names:
            owner, kind, item = ("." + name).rsplit(".", 2)
            rel = record_folder(owner[1:])[:-1] + ".xml" if owner else "Configuration.xml"
            if rel not in changed or any((child.text or "").strip() == item or child.findtext("Properties/Name") == item
                                         for child in read_xml(root, rel).findall("./*/ChildObjects/" + kind)):
                return None
        folders = tuple(map(record_folder, names))
        if any(rel.startswith(folders) for rel in current) or mentioned(root, current, names):
            return None
        return names

    def new_objects(self, root, previous, added, plan, by_name):
        # 新对象需要同时提交配置中的注册项和对象文件，不能仅凭新增路径判定整库加载。
        cfg = read_xml(root, "Configuration.xml").find("Configuration")
        if cfg is None:
            return None
        uid = cfg.get("uuid")
        if self.rows.get(uid, (None,))[0] != "Configuration." + cfg.findtext("Properties/Name", ""):
            return None
        plan.existing.add(uid)
        registered = {}
        for child in cfg.findall("ChildObjects/*"):
            name = (child.text or "").strip()
            if child.tag not in LABELS or not name:
                # У незнакомого вида нельзя найти файлы, но новым для базы он быть не должен.
                if name and f"{child.tag}.{name}" not in by_name:
                    return None
                continue
            path = f"{plural(child.tag)}/{name}.xml"
            if path in registered:
                return None
            registered[path] = child.tag + "." + name
        gone = {record_folder(name)[:-1] + ".xml" for name in plan.deleted}
        if (self.descriptors.keys() & previous.keys()) - registered.keys() - gone:
            return None
        # Файл объекта мог лежать в проекте без регистрации, поэтому новое определяется по базе.
        new = registered.keys() - self.descriptors.keys()
        if not new <= added:
            return None
        for rel in new:
            if not self.register_new(root, rel, registered[rel], plan):
                return None
        return {rel[:-4] for rel in new}

    def new_subsystems(self, root, added, changed, plan):
        for rel in sorted(added):
            prefix, _, name = rel.rpartition("/Subsystems/")
            owner = prefix + ".xml"
            if not prefix or "/" in name or not name.endswith(".xml"):
                continue
            full = record_name(owner, "")
            if not (owner in changed and self.described(owner) or full in plan.added.values()):
                continue
            links = read_xml(root, owner).findall("./Subsystem/ChildObjects/Subsystem")
            if [(link.text or "").strip() for link in links].count(name[:-4]) == 1 and self.register_new(root, rel, full + ".Subsystem." + name[:-4], plan):
                added.discard(rel)

    def expand_resources(self, root, added, changed, current, plan, by_name):
        """Rights, help, command modules and the like do not touch the XML of their owner."""
        selected = set()
        groups = set()
        configuration = self.configuration[1] if self.configuration else ""
        for rel in sorted(added | changed):
            name = record_name(rel, configuration)
            owner, _, resource = name.rpartition(".")
            if resource not in RESOURCES or rel in self.modules:
                continue
            match = COMPANION.fullmatch(rel)
            # Рядом бывают файлы других программ, например Predefined.xml.orig.
            if not (match if resource in COMPANIONS else rel.endswith("Ext/" + resource + SUFFIXES.get(resource, ".xml"))):
                continue
            parts = owner.split(".")
            command = parts.pop() if len(parts) == 4 and parts[2] == "Command" else ""
            uid = by_name.get(".".join(parts[:2]) if command else owner)
            if not uid:
                continue
            if name in by_name:
                plan.existing.add(by_name[name])
            else:
                # 1С не выгружает пустые ресурсы, поэтому у первого содержимого ещё нет своей версии.
                path = object_path(*parts[:2])
                if path not in changed and not self.same_descriptor(root, path):
                    continue
                commands = read_xml(root, path).findall("./*/ChildObjects/Command")
                if command and command not in [item.findtext("Properties/Name") for item in commands]:
                    continue
                plan.new_resources.add(name)
            plan.existing.add(uid)
            selected.add(rel)
            if match:
                groups.add(match[1])
        added.difference_update(selected)
        changed.difference_update(selected)
        if groups:
            files = {rel: match for rel in current if (match := COMPANION.fullmatch(rel)) and match[1] in groups}
            # Страницы и картинки 1С читает вместе с основным файлом, в списке загрузки их быть не должно.
            plan.dependencies.update(rel for rel, match in files.items() if match[2])
            main = {rel: match[1] for rel, match in files.items() if not match[2]}
            if lost := groups - set(main.values()):
                return FullPlan(tr("нет основного файла {min}", {'min': (min(lost))}))
            selected.update(main)
        return selected

    def new_forms(self, root, pending, changed, plan):
        forms = set()
        for rel in sorted(pending):
            parts = rel.split("/")
            if len(parts) != 4 or parts[2] != "Forms" or not rel.endswith(".xml"):
                continue
            owner = "/".join(parts[:2]) + ".xml"
            if owner not in changed or owner not in self.descriptors:
                return FullPlan(tr("не подтверждён владелец новой формы {rel}", {'rel': rel}))
            if rel[:-4] + "/Ext/Form.xml" not in pending:
                return FullPlan(tr("нет разметки новой формы {rel}", {'rel': rel}))
            obj = read_xml(root, owner)[0]
            form = parts[3][:-4]
            if form not in [child.text for child in obj.findall("ChildObjects/Form")]:
                return FullPlan(tr("у владельца не зарегистрирована форма {rel}", {'rel': rel}))
            name = self.rows[self.descriptors[owner]][0] + ".Form." + form
            if not self.register_new(root, rel, name, plan):
                return FullPlan(tr("не подтверждены имя или UUID новой формы {rel}", {'rel': rel}))
            forms.update([rel, rel[:-4] + "/Ext/Form.xml", rel[:-4] + "/Ext/Form/Module.bsl"])
        unknown = pending - forms
        if unknown:
            return FullPlan(tr("не удалось сопоставить новый файл с объектом · {min}", {'min': (min(unknown))}))

    def expand_forms(self, root, added, changed, current, plan, by_name):
        selected = set()
        for prefix, uid in self.forms.items():
            descriptor = prefix + ".xml"
            layout = prefix + "/Ext/Form.xml"
            module = prefix + "/Ext/Form/Module.bsl"
            group = {descriptor, layout, module}
            if not (group & changed or module in added):
                continue
            if descriptor not in current or layout not in current:
                return FullPlan(tr("нет описания или разметки формы {prefix}", {'prefix': prefix}))
            obj = read_xml(root, descriptor)[0]
            name = self.rows[uid][0]
            if obj.get("uuid") != uid or obj.tag + "." + obj.findtext("Properties/Name", "") != ".".join(name.split(".")[-2:]):
                return FullPlan(tr("изменено имя или UUID формы {descriptor}", {'descriptor': descriptor}))
            resource = by_name.get(name + ".Form")
            if not resource:
                return FullPlan(tr("в индексе базы нет разметки формы {layout}", {'layout': layout}))
            plan.existing.update([uid, resource])
            selected.update(group & current.keys())
            changed.difference_update(group)
            added.discard(module)
        return selected

    def expand_templates(self, root, added, changed, current, plan, by_name):
        # 1С 分别记录模板描述和内容的版本。新增模板时还要提交所有者的注册项。
        registrations = {}
        selected = set()
        for prefix, group in sorted(template_groups(added | changed, current).items()):
            descriptor = prefix + ".xml"
            parent, _, template = prefix.rpartition("/Templates/")
            owner = parent + ".xml"
            if owner not in current or owner not in self.descriptors:
                return FullPlan(tr("не подтверждён владелец макета {descriptor}", {'descriptor': descriptor}))
            if descriptor not in current or not any(path.startswith(prefix + "/Ext/Template.") for path in group):
                return FullPlan(tr("нет описания или содержимого макета {prefix}", {'prefix': prefix}))
            if owner not in registrations:
                links = read_xml(root, owner).findall("./*/ChildObjects/Template")
                registrations[owner] = Counter((link.text or "").strip() for link in links)
            if registrations[owner][template] != 1:
                return FullPlan(tr("у владельца не зарегистрирован макет {descriptor}", {'descriptor': descriptor}))
            name = self.rows[self.descriptors[owner]][0] + ".Template." + template
            if descriptor in added:
                if owner not in changed or not group <= added or name in by_name:
                    return FullPlan(tr("не подтверждена регистрация нового макета {descriptor}", {'descriptor': descriptor}))
                if not self.register_new(root, descriptor, name, plan):
                    return FullPlan(tr("не подтверждены имя или UUID нового макета {descriptor}", {'descriptor': descriptor}))
            else:
                uid = by_name.get(name)
                resource = by_name.get(name + ".Template")
                obj = read_xml(root, descriptor)
                if (not uid or len(obj) != 1 or obj[0].tag != "Template" or obj[0].get("uuid") != uid
                        or obj[0].findtext("Properties/Name") != template):
                    return FullPlan(tr("изменено имя или UUID макета {descriptor}", {'descriptor': descriptor}))
                if not resource:
                    return FullPlan(tr("в индексе базы нет содержимого макета {prefix}", {'prefix': prefix}))
                plan.existing.update((uid, resource))
            selected.update(group)
        added.difference_update(selected)
        changed.difference_update(selected)
        return selected

    def partial(self, root, previous, current) -> PartialPlan | None:
        """Return only an eligible partial upload. Use plan() for the full ZIP reason."""
        result = self.plan(root, previous, current)
        return result if isinstance(result, PartialPlan) else None

    def moved_pictures(self, root, previous, current, added, changed, removed):
        """Match unchanged pictures moved between controls of the same changed form."""
        def keys(paths, hashes):
            for path in paths.copy():
                form, sep, item = path.partition("/Ext/Form/Items/")
                if not sep or form not in self.forms or form + "/Ext/Form.xml" not in changed:
                    continue
                try:
                    safe_file(root, path)
                except ValueError:
                    continue
                yield path, (form, item.rpartition("/")[2], hashes[path])

        if removed:
            destinations = {}
            for path, key in keys(added, current):
                destinations.setdefault(key, []).append(path)
            for path, key in keys(removed, previous):
                # 1С получает оставшиеся картинки формы и при замене без переноса.
                removed.remove(path)
                if destinations.get(key):
                    added.remove(destinations[key].pop())

    def plan(self, root, previous, current) -> PartialPlan | FullPlan:
        removed = previous.keys() - current.keys()
        added = current.keys() - previous.keys()
        changed = {k for k in previous.keys() - removed if current[k] != previous[k]}
        if changed_outside(root, previous, added, changed, removed):
            return FullPlan(tr('изменены настройки поддержки не в окне "Поддержка"'))
        self.moved_pictures(root, previous, current, added, changed, removed)
        by_name = {name: uid for uid, (name, _) in self.rows.items()}
        deleted = self.deleted(root, current, removed, changed, by_name) if removed else set()
        if deleted is None:
            return FullPlan(tr("удалён файл {min}", {'min': (min(removed))}))
        plan = PartialPlan([], set(), {}, deleted=deleted)
        if not added and not changed:
            return plan
        forms = self.expand_forms(root, added, changed, current, plan, by_name)
        if isinstance(forms, FullPlan):
            return forms
        # 1С читает и другие свойства, например HeaderPicture поля.
        if forms:
            for item in current:
                prefix, sep, _ = item.partition("/Ext/Form/Items/")
                if sep and prefix + "/Ext/Form.xml" in forms:
                    plan.dependencies.add(item)
            # New local pictures travel with the form, without a version of their own.
            for layout in {p.partition("/Ext/Form/Items/")[0] + "/Ext/Form.xml" for p in added & plan.dependencies}:
                added.difference_update(picture_paths(safe_file(root, layout).read_bytes(), layout))
        selected = added | changed | forms
        if RULES in changed:
            # 1С 按旧锁检查单独的对象。把根和规则放在同一份清单中，供应商 CF 只作为依赖。
            delivery = edited_delivery(root, previous, current)
            rules = [uid for uid, (name, _) in self.rows.items()
                     if self.configuration and name == self.configuration[1] + ".ParentConfigurations"]
            if not delivery or len(rules) != 1 or "Configuration.xml" not in previous:
                return FullPlan(tr(SUPPORT_CHANGED))
            plan.existing.update((self.configuration[0], rules[0]))
            plan.dependencies.add(delivery)
            changed.remove(RULES)
            selected.add("Configuration.xml")
            # New objects are registered in Configuration.xml and have no rules yet.
            plan.rules = {rel for rel in selected if rel in (RULES, "Configuration.xml") or not rel.startswith("Ext/")
                          and "/".join(rel.split("/")[:2]).removesuffix(".xml") + ".xml" not in previous}
        # 1С 部分加载根模块时也会更新配置本身的版本，不能误判为其他对象被修改。
        roots = (added | changed) & ROOT_MODULES.keys()
        if roots and self.configuration:
            plan.existing.add(self.configuration[0])
            for rel in sorted(roots):
                if rel in self.modules:
                    plan.existing.add(self.modules[rel])
                elif rel in added:
                    plan.new_modules.add(rel)
                else:
                    return FullPlan(tr("в индексе базы нет версии модуля {rel}", {'rel': rel}))
            added -= roots
            changed -= roots
        if "Configuration.xml" in changed:
            folders = self.new_objects(root, previous, added, plan, by_name)
            if folders is None:
                # An object that keeps its UUID under another name.
                return FullPlan(tr("удалён файл {min}", {'min': (min(removed))}) if removed else tr("не удалось подтвердить состав объектов в Configuration.xml"))
            changed.remove("Configuration.xml")
            added = {rel for rel in added if "/".join(rel.split("/")[:2]).removesuffix(".xml") not in folders}
        templates = self.expand_templates(root, added, changed, current, plan, by_name)
        if isinstance(templates, FullPlan):
            return templates
        self.new_subsystems(root, added, changed, plan)
        resources = self.expand_resources(root, added, changed, current, plan, by_name)
        if isinstance(resources, FullPlan):
            return resources
        plan.files = sorted((selected | templates | resources) - plan.dependencies)
        # 1С 不导出空模块。首次写入代码时按已有对象的描述和允许的模块类型确认归属。
        for rel in sorted(added):
            owner = module_descriptor(rel)
            if (owner in previous and owner in self.descriptors and rel not in self.modules
                    and (owner in changed or self.same_descriptor(root, owner))):
                plan.existing.add(self.descriptors[owner])
                plan.new_modules.add(rel)
                added.remove(rel)
        if added:
            fallback = self.new_forms(root, added, changed, plan)
            if fallback:
                return fallback
        for rel in sorted(changed):
            if rel in self.modules:
                plan.existing.add(self.modules[rel])
                owner = rel.split("/Ext/")[0] + ".xml"
                if owner in self.descriptors:
                    plan.existing.add(self.descriptors[owner])
            elif self.same_descriptor(root, rel, plan=plan):
                plan.existing.add(self.described(rel))
            elif self.described(rel):
                return FullPlan(tr("изменено имя, UUID или состав объекта {rel}", {'rel': rel}))
            else:
                return FullPlan(tr("частичная загрузка не поддерживается для {rel}", {'rel': rel}))
        if copy := self.repeated(plan):
            return FullPlan(tr("повторяются идентификаторы · {copy}", {'copy': copy}))
        if missing := plan.unknown - set(plan.added.values()):
            return FullPlan(tr("файлы лежали в проекте до регистрации · {min}", {'min': (min(missing))}))
        if early := self.unregistered(previous, plan):
            return FullPlan(tr("файлы лежали в проекте до регистрации · {early}", {'early': early}))
        for rel in plan.files:
            kind = rel.rpartition("/")[2].removesuffix(".xml")
            if current[rel] in EMPTY_MODULES or rel in resources and kind in MAY_BE_BLANK and blank_xml(root, rel):
                plan.optional.add(record_name(rel, self.configuration[1] if self.configuration else ""))
                plan.new_modules.discard(rel)
        plan.dependencies.difference_update(plan.files)
        return plan

    def unregistered(self, previous, plan):
        """A file of an owner that the base does not know. No earlier update has loaded it, and it is not a change now."""
        names = [*plan.added.values(), *plan.commands - plan.deleted]
        paths = sorted(previous) if names else []
        for folder in map(record_folder, names):
            place = bisect_left(paths, folder)
            if place < len(paths) and paths[place].startswith(folder):
                return paths[place]

    def verify_partial(self, plan, result):
        plan.verify_added(result)
        new_ids = {result.modules[rel] for rel in plan.new_modules} - self.rows.keys()
        added = set(plan.added.values())
        first = plan.new_resources | plan.optional
        linked = {record_name(rel, "") for rel in plan.dependencies} if "Configuration.xml" in plan.files else set()
        for key in self.differences(result) - new_ids:
            if key in result.rows:
                name = result.rows[key][0]
                if key in self.rows and self.rows[key][0] == name:
                    if key in plan.existing:
                        continue
                    # 连同配置根导入时，平台也会重新生成所附表单、模板和下级子系统描述的版本。
                    if name in linked:
                        continue
                if key not in self.rows and (key in plan.added or name in first
                                             or name.rpartition(".")[0] in added
                                             or ".".join(name.split(".")[:2]) in added):
                    continue
            elif (name := self.rows.get(key, ("",))[0]) in plan.optional or erased(name, plan.deleted):
                continue
            raise ValueError(tr("Во время частичной загрузки в базе изменились другие объекты. Повторите сравнение."))


def package(root, path, selected, hashes, activity):
    """Hash the same stream that goes to 1C. Never add files by walking the ZIP input directory."""
    with ZipFile(path, "x", compression=ZIP_DEFLATED, compresslevel=3) as archive:
        write_inputs(root, selected, hashes, activity, lambda rel: archive.open(rel, "w", force_zip64=True), "ZIP")


def write_inputs(root, selected, hashes, activity, open_target, kind):
    for number, rel in enumerate(selected, 1):
        digest = sha256()
        with checked(root / rel).open("rb") as source, open_target(rel) as dest:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                activity.control.check()
                digest.update(chunk)
                dest.write(chunk)
        if digest.hexdigest() != hashes[rel]:
            raise ValueError(tr("При подготовке {kind} файл изменился. Повторите обновление · {rel}", {'kind': format(kind), 'rel': format(rel)}))
        activity.files(number, len(selected))


def extension_pictures(root, name, files, hashes, activity):
    """Resolve only the borrowed layouts that this archive will import."""
    pictures = set()
    for rel in files:
        if not rel.endswith("/Ext/Form.xml") or rel.startswith("Ext/") or not valid_form(rel):
            continue
        activity.control.check()
        required = picture_paths(checked(root / rel).read_bytes(), rel, borrowed_only=True)
        missing = sorted(p for p in required if p not in hashes or not safe_file(root, p).is_file())
        if missing:
            form = rel.removesuffix("/Ext/Form.xml")
            items = ", ".join(p.removeprefix(form + "/Ext/Form/") for p in missing[:8])
            raise ValueError(
                tr("Расширение «{name}» · Для заимствованной формы {form} не хватает картинок в ZIP ({len}). В основной конфигурации повторите «Добавить в расширение» для этой формы. {items}{value}", {
                    'name': format(name),
                    'form': format(form), 'len': format(len(missing)), 'items': items, 'value': ("…" if len(missing) > 8 else "")})
            )
        pictures.update(required)
    return pictures


def zip_steps(root, name, label, plan, hashes, autonomous, path, activity, *, agent=False):
    partial = isinstance(plan, PartialPlan)
    files = plan.files if partial else sorted(hashes)
    mode = tr("только изменения") if partial else tr("полная загрузка")
    reason = "" if partial else " · " + plan.reason
    kind = "XML" if agent else "ZIP"
    activity.step(tr("{label} · Подготовка {kind} · {mode}{reason}", {'label': format(label), 'kind': format(kind), 'mode': format(mode), 'reason': reason}))
    pictures = extension_pictures(root, name, files, hashes, activity) if name else set()
    # 同时加载 Configuration.xml 和所有者时，1С 还会读取未修改的子对象描述。
    # 它们只随包传输，不作为独立修改写入 listFile 或 ibcmd 参数。
    selected = files
    if partial and (pictures or plan.dependencies):
        missing = [rel for rel in plan.dependencies if rel not in hashes]
        if missing:
            raise ValueError(tr("В снимке проекта нет связанного файла · {min}", {'min': (min(missing))}))
        selected = sorted(set(files) | pictures | plan.dependencies)
        files = [rel for rel in files if rel not in pictures]
    if agent:
        staging = path.with_suffix("")
        staging.mkdir()

        def open_target(rel):
            target = checked(staging / rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            return target.open("xb")

        write_inputs(root, selected, hashes, activity, open_target, kind)
    else:
        package(root, path, selected, hashes, activity)
    title = tr("{label} · Импорт {kind} · {mode} · файлов {len}", {'label': format(label), 'kind': format(kind), 'mode': format(mode), 'len': format(len(selected))})
    if autonomous:
        opts = ["--extension=" + name] if name else []
        args = (["files", *opts, "--partial", "--archive=" + str(path), *files]
                if partial else [*opts, path])
        load = ["config", "import", *args]
    else:
        opts = ["-Extension", name] if name else []
        # 1С 将 -Archive 解释为目录名，必须在其前面传入目录参数。
        # Linux 版 1С 会丢弃空参数并把归档路径当作命令行开关，因此传入归档所在目录。
        source = "" if os.name == "nt" else path.parent
        load = (["/LoadConfigFromFiles", staging, *opts] if agent
                else ["/LoadConfigFromFiles", source, "-Archive", path, *opts])
        if partial:
            listing = path.with_suffix(".txt")
            listing.write_text("\n".join(files), encoding="utf-8-sig")
            load.extend(["-listFile", listing, "-Format", "Hierarchical", "-partial"])
    return [(title, load), apply_step(name, label, autonomous)]


def apply_step(name, label, autonomous):
    if autonomous:
        opts = ["--extension=" + name] if name else []
        flags = ["config", "apply", *opts, "--force"]
    else:
        flags = ["/UpdateDBCfg", "-Extension", name] if name else ["/UpdateDBCfg"]
    return tr("{label} · Применение к базе", {'label': label}), flags
