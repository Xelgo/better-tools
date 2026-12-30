"""Designer predefined data. Only the reader constructs XML and resolves the owner."""
from language import tr
import codecs
import re
from hashlib import sha256
from pathlib import Path
from uuid import UUID
from xml.dom import minidom
from xml.parsers.expat import ExpatError

from metadata import PREDEFINED, TYPE_NAMES, plural, xml

NS = "http://v8.1c.ru/8.3/xcf/predef"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
ACCOUNT = "ChartOfAccounts"
CHARACTERISTIC = "ChartOfCharacteristicTypes"
CALCULATION = "ChartOfCalculationTypes"


def matches(path):
    return path.name.lower() == "predefined.xml" and path.parent.name.lower() == "ext"


def owner_path(rel):
    parts = Path(rel).parts
    if len(parts) != 4 or not matches(Path(rel)) or ".." in parts:
        raise ValueError(tr("Неверный путь к предопределённым данным"))
    return f"{parts[0]}/{parts[1]}.xml"


def parse(raw):
    try:
        return minidom.parseString(raw).documentElement
    except ExpatError as exc:
        raise ValueError(tr("Не удалось прочитать XML: {exc}", {'exc': format(exc)})) from exc


def children(parent, name=None):
    return [n for n in parent.childNodes if n.nodeType == n.ELEMENT_NODE
            and (name is None or n.localName == name)]


def child(parent, name):
    return next(iter(children(parent, name)), None)


def text(node):
    return "".join(n.data for n in node.childNodes if n.nodeType in (n.TEXT_NODE, n.CDATA_SECTION_NODE))


def value(parent, name):
    node = child(parent, name)
    return text(node) if node else ""


def append(parent, name):
    return parent.appendChild(parent.ownerDocument.createElement(name))


def put(parent, name, content):
    node = child(parent, name) or append(parent, name)
    if text(node) != content:
        for old in list(node.childNodes):
            node.removeChild(old)
        if content:
            node.appendChild(parent.ownerDocument.createTextNode(content))
    return node


def pretty(node, depth=0):
    # Preserve whitespace in scalar values, including the padding of account order codes.
    if not children(node):
        return
    for sub in list(node.childNodes):
        if sub.nodeType == sub.TEXT_NODE and not sub.data.strip():
            node.removeChild(sub)
        elif sub.nodeType == sub.ELEMENT_NODE:
            pretty(sub, depth + 1)
            node.insertBefore(node.ownerDocument.createTextNode("\n" + "\t" * (depth + 1)), sub)
    node.appendChild(node.ownerDocument.createTextNode("\n" + "\t" * depth))


def type_label(node):
    kind, dot, name = text(node).split(":")[-1].partition(".")
    return TYPE_NAMES.get(kind, kind) + dot + name


def check_row(row, old, rules):
    name, code, desc = (row[k] for k in ("name", "code", "description"))
    if type(row["folder"]) is not bool or not all(isinstance(s, str) for s in (name, code, desc)):
        raise ValueError(tr("Неверные поля элемента"))
    if not re.fullmatch(r"[^\W\d]\w{0,79}", name) and name != old.get("name"):
        raise ValueError(tr("Имя должно начинаться с буквы или _ и содержать до 80 букв, цифр или _"))
    if row["folder"] and not rules["folders"] and not old.get("folder"):
        raise ValueError(tr("У объекта нет иерархии групп"))
    if old and row["folder"] != old["folder"]:
        raise ValueError(tr("Нельзя менять вид элемента"))
    if code != old.get("code"):
        if len(code) > rules["codeLength"]:
            raise ValueError(tr("Слишком длинный код у элемента «{name}»", {'name': format(name)}))
        if code and rules["numeric"] and not re.fullmatch("[0-9]+", code):
            raise ValueError(tr("Код должен состоять из цифр"))
    if desc != old.get("description") and len(desc) > rules["descriptionLength"]:
        raise ValueError(tr("Слишком длинное наименование у элемента «{name}»", {'name': format(name)}))


class Predefined:
    def __init__(self, dump, rel):
        self.path = dump.path(rel)
        self.owner = dump.path(owner_path(rel))
        if self.path != dump.root / rel or self.owner != dump.root / owner_path(rel):
            raise ValueError(tr("Путь не должен содержать ссылок"))
        self.source = self.owner.read_bytes()
        root = xml(self.source)
        obj = root[0]
        self.kind = obj.tag
        if self.kind not in PREDEFINED or plural(self.kind) != Path(rel).parts[0]:
            raise ValueError(tr("Объект не поддерживает предопределённые данные"))
        self.raw = self.path.read_bytes() if self.path.exists() else None
        self.support = dump.support
        self.mode, self.uid = dump.permission(rel, support=self.support)
        props = obj.find("Properties")
        self.version = root.get("version", "2.20")
        hierarchy = props.findtext("Hierarchical") == "true"
        self.types = []
        if self.kind == CHARACTERISTIC:
            owner = parse(self.source)
            self.type_node = child(child(child(owner, self.kind), "Properties"), "Type")
            if self.type_node:
                self.types = [n for n in children(self.type_node) if n.localName in ("Type", "TypeSet", "TypeId")]
        self.rules = dict(
            kind=self.kind, types=[type_label(n) for n in self.types],
            folders=hierarchy and props.findtext("HierarchyType") != "HierarchyOfItems",
            hierarchy=hierarchy or self.kind == ACCOUNT,
            levels=int(props.findtext("LevelCount", "0")) if props.findtext("LimitLevelCount") == "true" else 0,
            codeLength=int(props.findtext("CodeLength", "9")),
            descriptionLength=int(props.findtext("DescriptionLength", "100")),
            orderLength=int(props.findtext("OrderLength", "0")) if props.findtext("AutoOrderByCode") != "true" else 0,
            uniqueCodes=props.findtext("CheckUnique") == "true",
            perParent=props.findtext("CodeSeries") in ("WithinSubordination", "WithinOwnerSubordination"),
            numeric=props.findtext("CodeType") == "Number",
        )
        self.root = self.read(self.raw)
        self.nodes = {}
        self.rows = list(self.walk(self.root))

    def read(self, raw):
        expected = PREDEFINED[self.kind]
        root = parse(raw if raw is not None else "<PredefinedData/>")
        if (root.tagName != "PredefinedData" or root.namespaceURI not in (None, NS)
                or root.getAttributeNS(XSI, "type").split(":")[-1] not in ("", expected)):
            raise ValueError(tr("Формат Predefined.xml не соответствует объекту"))
        # 空集合可能没有声明命名空间。首次添加带类型的字段时必须补齐前缀。
        bindings = {"xmlns": NS, "xmlns:v8": "http://v8.1c.ru/8.1/data/core",
                    "xmlns:xr": "http://v8.1c.ru/8.3/xcf/readable",
                    "xmlns:xs": "http://www.w3.org/2001/XMLSchema", "xmlns:xsi": XSI}
        for name, uri in bindings.items():
            if not root.hasAttribute(name):
                root.setAttribute(name, uri)
        if not root.hasAttributeNS(XSI, "type"):
            root.setAttribute("xsi:type", expected)
        if not root.hasAttribute("version"):
            root.setAttribute("version", self.version)
        return root

    def walk(self, parent, parent_id=""):
        for item in children(parent, "Item"):
            key = item.getAttribute("id")
            if not key or key in self.nodes:
                raise ValueError(tr("Отсутствует или повторяется идентификатор элемента"))
            self.nodes[key] = item
            row = dict(id=key, parent=parent_id, name=value(item, "Name"), code=value(item, "Code"),
                       description=value(item, "Description"), folder=value(item, "IsFolder") == "true")
            if self.kind == ACCOUNT:
                row.update(account=value(item, "AccountType"), offBalance=value(item, "OffBalance") == "true",
                           order=value(item, "Order"))
            if self.kind == CHARACTERISTIC and child(item, "Type"):
                row["typeLabel"] = ", ".join(type_label(n) for n in children(child(item, "Type"))
                                             if n.localName in ("Type", "TypeSet", "TypeId"))
            yield row
            for nested in children(item, "ChildItems"):
                yield from self.walk(nested, key)

    def revision(self, raw):
        return sha256(sha256(self.source).digest() + (b"0" if raw is None else b"1" + raw)).hexdigest()

    def document(self):
        return dict(revision=self.revision(self.raw), support=self.mode, supportId=self.uid,
                    predefined=dict(**self.rules, exists=self.raw is not None, rows=self.rows))

    def set_type(self, item, selection):
        # Choose from the owner's types only. Carry over its qualifiers and QName bindings.
        if selection != "all" and (type(selection) != int or not 0 <= selection < len(self.types)):
            raise ValueError(tr("Выберите допустимый тип значения"))
        dst = child(item, "Type") or append(item, "Type")
        for n in list(dst.childNodes):
            dst.removeChild(n)
        if not self.types:
            return
        chosen = self.types if selection == "all" else [self.types[selection]]
        qualifiers = {"xs:string": "StringQualifiers", "xs:decimal": "NumberQualifiers",
                      "xs:dateTime": "DateQualifiers", "v8:ValueStorage": "BinaryDataQualifiers"}
        allowed = {qualifiers.get(text(n)) for n in chosen}
        for n in children(self.type_node):
            if selection == "all" or n in chosen or n.localName in allowed:
                dst.appendChild(dst.ownerDocument.importNode(n, True))
        fragment = dst.toxml()
        for name, uri in self.type_node.ownerDocument.documentElement.attributes.items():
            if name.startswith("xmlns:") and name[6:] + ":" in fragment and not self.root.hasAttribute(name):
                dst.setAttribute(name, uri)

    def update(self, row, old):
        item = self.nodes.get(row["id"]) or self.root.ownerDocument.createElement("Item")
        item.setAttribute("id", row["id"])
        put(item, "Name", row["name"])
        code = put(item, "Code", row["code"])
        if self.kind == "Catalog" and self.rules["numeric"] and old.get("code") != row["code"]:
            if row["code"]:
                code.setAttribute("xsi:type", "xs:decimal")
            elif code.hasAttribute("xsi:type"):
                code.removeAttribute("xsi:type")
        put(item, "Description", row["description"])
        if self.kind == CHARACTERISTIC:
            if row["folder"] and not old:
                append(item, "Type")
            elif not row["folder"] and (not old or "typeIndex" in row):
                self.set_type(item, row.get("typeIndex", "all"))
        if self.kind in ("Catalog", CHARACTERISTIC):
            put(item, "IsFolder", str(row["folder"]).lower())
        elif self.kind == ACCOUNT:
            if row["account"] not in ("Active", "Passive", "ActivePassive") or type(row["offBalance"]) != bool:
                raise ValueError(tr("Проверьте вид счёта"))
            put(item, "AccountType", row["account"])
            put(item, "OffBalance", str(row["offBalance"]).lower())
            if row["order"] != old.get("order") and len(row["order"]) > self.rules["orderLength"]:
                raise ValueError(tr("Проверьте длину порядка счёта"))
            put(item, "Order", row["order"])
            if not old:
                append(item, "AccountingFlags")
                append(item, "ExtDimensionTypes")
        elif self.kind == CALCULATION and not old:
            put(item, "ActionPeriodIsBase", "false")
        return item

    def patch(self, rows):
        if not isinstance(rows, list) or (not rows and self.raw is None):
            raise ValueError(tr("Нужен список предопределённых данных"))
        original = {r["id"]: r for r in self.rows}
        by_id, names, items, codes = {}, set(), {}, {}
        for row in rows:
            key = row["id"]
            if str(UUID(key)) != key.lower() or key.lower() in items:
                raise ValueError(tr("Неверный или повторный идентификатор"))
            old = original.get(key, {})
            check_row(row, old, self.rules)
            if row["name"].casefold() in names:
                raise ValueError(tr("Имя «{value}» уже используется", {'value': format(row["name"])}))
            names.add(row["name"].casefold())
            if self.rules["uniqueCodes"] and row["code"]:
                code = row["code"].casefold()
                if self.rules["numeric"]:
                    code = code.lstrip("0") or "0"
                series = (row["parent"] if self.rules["perParent"] else "", code)
                # 旧配置可能已有重码。只拦截本次新增的冲突，避免阻止无关字段的修改。
                unchanged = old.get("code") == row["code"] and (
                    not self.rules["perParent"] or old.get("parent") == row["parent"])
                if series in codes and not (unchanged and codes[series]):
                    raise ValueError(tr("Код «{value}» уже используется", {'value': format(row["code"])}))
                codes[series] = unchanged
            by_id[key] = row
            items[key.lower()] = self.update(row, old)
        for item in self.nodes.values():
            item.parentNode.removeChild(item)
            for group in children(item, "ChildItems"):
                item.removeChild(group)
        for key, row in by_id.items():
            parent = row["parent"]
            target = self.root
            if parent:
                if (not self.rules["hierarchy"] or parent not in by_id
                        or self.rules["folders"] and not by_id[parent]["folder"]):
                    raise ValueError(tr("Неверный родитель элемента"))
                seen = {key}
                depth = 0 if self.rules["folders"] and not row["folder"] else 1
                ancestor = parent
                while ancestor:
                    if ancestor in seen:
                        raise ValueError(tr("Цикл в иерархии"))
                    depth += 1
                    if depth > (self.rules["levels"] or 128):
                        raise ValueError(tr("Превышена глубина иерархии"))
                    seen.add(ancestor)
                    ancestor = by_id[ancestor]["parent"]
                parent_node = items[parent.lower()]
                target = child(parent_node, "ChildItems") or append(parent_node, "ChildItems")
            target.appendChild(items[key.lower()])
        pretty(self.root)
        out = '<?xml version="1.0" encoding="UTF-8"?>\n' + self.root.toxml()
        if self.raw is None or b"\r\n" in self.raw:
            out = out.replace("\n", "\r\n")
        bom = codecs.BOM_UTF8 if self.raw is None or self.raw.startswith(codecs.BOM_UTF8) else b""
        self.raw = bom + out.encode("utf8")
        self.root = self.read(self.raw)
        self.nodes = {}
        self.rows = list(self.walk(self.root))
        return self.document()
