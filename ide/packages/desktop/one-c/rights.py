"""Designer role rights. Patch only addressed spans of the original XML."""

from language import tr
import codecs
import re
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from xml.etree.ElementTree import ParseError
from xml.sax.saxutils import escape

from metadata import LABELS, object_path, xml
from properties import _spans
import standard_attributes

NS = "http://v8.1c.ru/8.2/roles"
FLAGS = dict(setForNewObjects=False, setForAttributesByDefault=True, independentRightsOfChildObjects=False)
CRUD = "Read Insert Update Delete View Edit InputByString InteractiveInsert InteractiveDelete InteractiveSetDeletionMark InteractiveClearDeletionMark"
PREDEFINED = "InteractiveDeletePredefinedData InteractiveSetDeletionMarkPredefinedData InteractiveClearDeletionMarkPredefinedData InteractiveDeleteMarkedPredefinedData"
HISTORY = "ReadDataHistory UpdateDataHistory UpdateDataHistorySettings UpdateDataHistoryVersionComment ViewDataHistory EditDataHistoryVersionComment SwitchToDataHistoryVersion"
MISSING = "ReadDataHistoryOfMissingData UpdateDataHistoryOfMissingData"
TYPES = {
    "Configuration": "Administration DataAdministration UpdateDataBaseConfiguration ConfigurationExtensionsAdministration ActiveUsers EventLog ExclusiveMode ThinClient ThickClient WebClient MobileClient ExternalConnection Automation Output SaveUserData TechnicalSpecialistMode InteractiveOpenExtDataProcessors InteractiveOpenExtReports AnalyticsSystemClient CollaborationSystemInfoBaseRegistration MainWindowModeNormal MainWindowModeWorkplace MainWindowModeEmbeddedWorkplace MainWindowModeFullscreenWorkplace MainWindowModeKiosk ExclusiveModeTerminationAtSessionStart",
    "Document": f"{CRUD} InteractiveDeleteMarked Posting UndoPosting InteractivePosting InteractivePostingRegular InteractiveUndoPosting InteractiveChangeOfPosted {HISTORY} {MISSING}",
    "Catalog": f"{CRUD} InteractiveDeleteMarked {PREDEFINED} {HISTORY} {MISSING}",
    "ExchangePlan": f"{CRUD} InteractiveDeleteMarked {HISTORY} {MISSING}",
    "ChartOfAccounts": f"{CRUD} {PREDEFINED} {HISTORY} {MISSING}",
    "ChartOfCharacteristicTypes": f"{CRUD} InteractiveDeleteMarked {PREDEFINED} {HISTORY} {MISSING}",
    "ChartOfCalculationTypes": f"{CRUD} {PREDEFINED}",
    "BusinessProcess": f"{CRUD} Start InteractiveStart InteractiveActivate {HISTORY} {MISSING}",
    "Task": f"{CRUD} Execute InteractiveExecute InteractiveActivate",
    "Constant": f"Read Update View Edit {HISTORY}",
    "InformationRegister": f"Read Update View Edit TotalsControl {HISTORY} {MISSING}",
    "AccumulationRegister": "Read Update View Edit TotalsControl",
    "AccountingRegister": "Read Update View Edit TotalsControl",
    "CalculationRegister": "Read Update View",
    "DocumentJournal": "Read View",
    "Sequence": "Read Update",
    "Report": "Use View",
    "DataProcessor": "Use View",
    "SessionParameter": "Get Set",
    "ExternalDataSource": "Administration",
    "CommonAttribute": "View Edit",
    **dict.fromkeys("CommonCommand CommonForm FilterCriterion Subsystem Command".split(), "View"),
    **dict.fromkeys(
        "Attribute StandardAttribute TabularSection StandardTabularSection Dimension Resource AddressingAttribute AccountingFlag ExtDimensionAccountingFlag".split(),
        "View Edit",
    ),
    **dict.fromkeys(["Operation", "Method", "IntegrationServiceChannel"], "Use"),
    "HTTPService": "",
    "WebService": "",
    "IntegrationService": "",
}
TYPES = {k: v.split() for k, v in TYPES.items()}
DEPS = {
    "Update": ["Read"],
    "Delete": ["Read"],
    "InteractiveInsert": ["Insert"],
    "InteractiveDelete": ["Delete"],
    "InteractiveDeleteMarked": ["Delete"],
    "InteractiveDeletePredefinedData": ["Delete"],
    "InteractiveDeleteMarkedPredefinedData": ["Delete"],
    "InteractiveStart": ["Start"],
    "InteractiveExecute": ["Execute"],
    "InteractivePosting": ["Posting"],
    "InteractivePostingRegular": ["Posting"],
    "InteractiveUndoPosting": ["UndoPosting"],
}


def matches(path):
    return path.name.lower() == "rights.xml" and path.parent.name.lower() == "ext"


def owner_path(rel):
    p = Path(rel)
    if not matches(p) or len(p.parts) != 4 or p.parts[0] != "Roles" or ".." in p.parts:
        raise ValueError(tr("Неверный путь прав роли"))
    return object_path("Role", p.parts[1])


def fields(dump, rel):
    """Read child names on demand instead of parsing every object on opening a role."""
    obj = xml(dump.path(rel))[0]
    name = obj.findtext("Properties/Name")
    if not name or rel != object_path(obj.tag, name):
        raise ValueError(tr("Не найдено описание объекта"))
    result = []

    def collect(node, base, path):
        attrs = node.find("Properties/StandardAttributes")
        names = (standard_attributes.defaults(node) if attrs is None else
                 [attr.get("name") for attr in attrs.findall("StandardAttribute")])
        result.extend(base + ".StandardAttribute." + name for name in names if name)
        for el in node.findall("ChildObjects/*"):
            title = el.findtext("Properties/Name") or (el.text or "").strip()
            if not title or (el.tag not in TYPES and el.tag != "URLTemplate"):
                continue
            key = f"{base}.{el.tag}.{title}"
            if el.tag in TYPES:
                result.append(key)
            if el.tag == "Subsystem":
                nested = path[:-4] + "/" + object_path("Subsystem", title)
                try:
                    child = xml(dump.path(nested)).find("Subsystem")
                except (FileNotFoundError, ParseError, LookupError, ValueError):
                    continue
                if child is not None and child.findtext("Properties/Name") == title:
                    collect(child, key, nested)
            else:
                collect(el, key, path)

    collect(obj, f"{obj.tag}.{name}", rel)
    return result


def boolean(node):
    if node is None or node.text not in ("true", "false"):
        raise ValueError(tr("Ожидалось логическое значение в файле прав"))
    return node.text == "true"


def empty(version):
    if not re.fullmatch(r"\d+\.\d+", version):
        raise ValueError(tr("Неизвестная версия выгрузки"))
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<Rights xmlns="{NS}" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:type="Rights" version="{version}">',
    ]
    lines.extend(f"\t<{k}>{str(v).lower()}</{k}>" for k, v in FLAGS.items())
    return codecs.BOM_UTF8 + "\r\n".join([*lines, "</Rights>"]).encode()


class ProtectedRight(ValueError):
    def __init__(self, addr, *, markup=False):
        self.addr = addr
        self.markup = markup
        super().__init__(tr("Нельзя удалить право с комментариями") if markup else
                         tr("Нельзя убрать запись с ограничениями. Укажите явное значение."))


class Rights:
    def __init__(self, dump, rel, *, configuration=None):
        self.dump = dump
        self.owner = dump.path(owner_path(rel))
        path = dump.path(rel)
        if path != dump.root / rel or self.owner != dump.root / owner_path(rel):
            raise ValueError(tr("Путь роли содержит ссылку"))
        self.source = self.owner.read_bytes()
        desc = xml(self.source)
        if desc[0].tag != "Role" or desc[0].findtext("Properties/Name") != self.owner.stem:
            raise ValueError(tr("Проверьте описание роли"))
        self.support = dump.support
        self.mode, self.uid = dump.permission(rel, support=self.support)
        cfg = configuration if configuration is not None else xml(dump.path("Configuration.xml"))
        self.registered = any(
            (role.text or "").strip() == self.owner.stem for role in cfg[0].findall("ChildObjects/Role")
        )
        self.version = desc.get("version", cfg.get("version", ""))
        self.objects = ["Configuration." + cfg[0].findtext("Properties/Name", "")]
        self.objects.extend(
            f"{e.tag}.{e.text.strip()}"
            for e in cfg[0].findall("ChildObjects/*")
            if e.tag in TYPES and e.text
        )
        self.read(path.read_bytes() if path.exists() else None)

    def revision(self, raw):
        return sha256(sha256(self.source).digest() + (b"0" if raw is None else b"1" + raw)).hexdigest()

    def read(self, raw):
        self.raw = raw
        self.buffer = empty(self.version) if raw is None else raw
        self.root = xml(self.buffer)
        if (
            self.root.tag != "Rights"
            or b"<!DOCTYPE" in self.buffer
            or not re.search(rb"<Rights[\s>]", self.buffer)
        ):
            raise ValueError(tr("Неподдерживаемый формат Rights.xml"))
        self.paths = {}
        self.cells = {}
        self.blocks = {}
        self.conditions = []
        self.assigned = {}

        def walk(node, p):
            self.paths[node] = p
            for i, sub in enumerate(node):
                walk(sub, f"{p}.{i}")

        walk(self.root, "0")
        for flag in FLAGS:
            self.cells["@" + flag] = self.root.find(flag)
        for obj in self.root.findall("object"):
            key = obj.findtext("name")
            if not key or key in self.blocks or "/" in key:
                raise ValueError(tr("Пустой или повторный объект прав — {key}", {'key': format(key)}))
            self.blocks[key] = obj
            self.assigned[key] = {}
            for rt in obj.findall("right"):
                right = rt.findtext("name")
                if not right or right in self.assigned[key]:
                    raise ValueError(tr("Повторное право в {key}", {'key': key}))
                val = rt.find("value")
                self.cells[key + "/" + right] = val
                self.assigned[key][right] = boolean(val)
                for cond in rt.findall("restrictionByCondition/condition"):
                    self.condition(cond, key, right)
        for tpl in self.root.findall("restrictionTemplate"):
            cond = tpl.find("condition")
            if cond is not None:
                self.condition(cond, "", tpl.findtext("name", ""))

    def condition(self, el, key, title):
        id = "#" + str(len(self.conditions))
        self.cells[id] = el
        self.conditions.append(dict(id=id, key=key, title=title, text=el.text or ""))

    def document(self):
        return dict(
            revision=self.revision(self.raw),
            support=self.mode,
            supportId=self.uid,
            exists=self.raw is not None,
            roleRegistered=self.registered,
            rights=dict(
                objects=self.objects,
                types=TYPES,
                labels={
                    **{kind: tr(label) for kind, label in LABELS.items()},
                    "Configuration": tr("Конфигурация"),
                    "StandardAttribute": tr("Стандартные реквизиты"),
                },
                assigned=self.assigned,
                conditions=self.conditions,
                deps=DEPS,
                flags={k: boolean(self.cells["@" + k]) for k in FLAGS},
            ),
        )

    def patch(self, changes):
        if not isinstance(changes, dict) or not changes:
            raise ValueError(tr("Нет изменений прав"))
        known = set(self.objects) | set(self.blocks)
        expanded = set()
        values = {}
        additions = defaultdict(list)
        remove = {}
        for addr, value in changes.items():
            el = self.cells.get(addr)
            if addr.startswith("#"):
                if el is None or not isinstance(value, str) or not value.strip() or len(el):
                    raise ValueError(tr("Проверьте текст ограничения доступа"))
                values[self.paths[el]] = escape(value.replace("\r\n", "\n").replace("\r", "\n"))
                continue
            if addr.startswith("@") and el is not None and type(value) is bool:
                values[self.paths[el]] = str(value).lower()
                continue
            key, sep, right = addr.partition("/")
            parts = key.split(".")
            if not sep or len(parts) < 2 or len(parts) % 2:
                raise ValueError(tr("Неверный адрес права"))
            parent = ".".join(parts[:2])
            if key not in known and parent in known and parent not in expanded:
                known.update(fields(self.dump, object_path(*parts[:2])))
                expanded.add(parent)
            # A trailing slash denotes membership, independent of the object's rights.
            if not right and key in known and len(parts) == 2:
                if value is True and key not in self.blocks:
                    additions.setdefault(key, [])
                elif value is None and key in self.blocks:
                    block = self.blocks[key]
                    if any(child.startswith(key + ".") for child in self.blocks):
                        raise ValueError(tr("У объекта есть отдельные права подчинённых данных"))
                    if (
                        block.attrib
                        or any(node.tag not in ("name", "right") for node in block)
                        or any(
                            rt.attrib or [n.tag for n in rt] != ["name", "value"]
                            for rt in block.findall("right")
                        )
                    ):
                        raise ValueError(tr("Нельзя убрать объект с ограничениями или дополнительными данными"))
                    remove[self.paths[block]] = addr
                else:
                    raise ValueError(tr("Проверьте состав роли"))
                continue
            if key not in known or (el is None and right not in TYPES.get(parts[-2], ())):
                raise ValueError(tr("Неизвестный объект или право — {addr}", {'addr': addr}))
            if value is None and el is not None:
                entry = next(x for x in self.blocks[key].findall("right") if x.find("value") is el)
                if (entry.attrib or [x.tag for x in entry] != ["name", "value"]
                        or (entry.text or "").strip()
                        or any(x.attrib or len(x) or (x.tail or "").strip() for x in entry)):
                    raise ProtectedRight(addr)
                remove[self.paths[entry]] = addr
                continue
            if type(value) is not bool:
                raise ValueError(tr("Проверьте значение права"))
            if el is not None:
                values[self.paths[el]] = str(value).lower()
            else:
                additions[key].append(
                    f"<right><name>{right}</name><value>{str(value).lower()}</value></right>"
                )

        # Existing XML, including unknown siblings, RLS and whitespace, stays byte-for-byte intact.
        raw = self.buffer
        newline = "\r\n" if b"\r\n" in raw else "\n"
        inserts = defaultdict(list)
        new_objects = []
        for key, entries in additions.items():
            if key in self.blocks:
                inserts[self.paths[self.blocks[key]]].extend(entries)
            else:
                inner = (newline + "\t\t").join([f"<name>{escape(key)}</name>", *entries])
                new_objects.append("<object>" + newline + "\t\t" + inner + newline + "\t</object>")
        edits = []
        for p, (start, end, left, right) in _spans(raw, values).items() if values else ():
            edits.append((start, end, left + values[p].replace("\n", newline).encode() + right))
        targets = remove.keys() | inserts.keys()
        first = self.root.find("restrictionTemplate")
        anchor = self.paths[first] if first is not None else "0"
        if new_objects:
            targets.add(anchor)
        if targets:
            spans = _spans(raw, targets, whole=True)
            for p, addr in remove.items():
                start, end = spans[p]
                if raw.find(b"<!--", start, end) >= 0 or raw.find(b"<?", start, end) >= 0:
                    raise ProtectedRight(addr, markup=True)
                edits.append((start, end, b""))
            for p, entries in inserts.items():
                start, end = spans[p]
                pos = raw.rindex(b"</", start, end)
                text = "\t" + (newline + "\t\t").join(entries) + newline + "\t"
                edits.append((pos, pos, text.encode()))
            if new_objects:
                start, end = spans[anchor]
                pos = start if first is not None else raw.rindex(b"</", start, end)
                text = (newline + "\t").join(new_objects)
                text = text + newline + "\t" if first is not None else "\t" + text + newline
                edits.append((pos, pos, text.encode()))
        pieces = []
        last = 0
        for start, end, content in sorted(edits):
            if start < last:
                raise ValueError(tr("Пересекающиеся изменения прав"))
            pieces.extend([raw[last:start], content])
            last = end
        self.read(b"".join([*pieces, raw[last:]]))
        return self.document()
