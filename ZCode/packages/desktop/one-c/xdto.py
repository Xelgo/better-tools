"""Read the XML in Package.bin and edit known nodes without rebuilding foreign extensions."""
from language import tr
from hashlib import sha256
from pathlib import Path
import re
from xml.dom import minidom
from xml.parsers.expat import ExpatError
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from metadata import xml
from properties import _spans
from xdto_schema import BUILTINS, CORE, CHILDREN, FIELDS, REFS, XS, XSI, XDTO, schema, split, validate

ENTERPRISE = "http://v8.1c.ru/8.1/data/enterprise"
CONFIG = ENTERPRISE + "/current-config"
DCS = "http://v8.1c.ru/8.1/data-composition-system/settings"
PLATFORM = {
    CORE: ("UUID Type TypeDescription ValueStorage Null Undefined BinaryData FormattedString UniqueIdentifier",
           "Array FixedArray Structure FixedStructure Map FixedMap ValueTable ValueTree ValueList"),
    ENTERPRISE: ("", "JobSchedule"),
    DCS: ("", "Filter"),
}


def matches(path):
    return len(path.parts) == 4 and path.parts[0] == "XDTOPackages" and path.parts[-2:] == ("Ext", "Package.bin")


def read(raw):
    if b"<!DOCTYPE" in raw or b"\0" in raw:
        raise ValueError(tr("Пакет XDTO должен быть XML в UTF-8 без DTD"))
    try:
        dom = minidom.parseString(raw)
    except ExpatError as exc:
        raise ValueError(tr("Ошибка XML пакета XDTO, строка {lineno}: {exc}", {'lineno': format(exc.lineno), 'exc': format(exc)})) from exc
    root = dom.documentElement
    if root.localName != "package" or root.namespaceURI != XDTO:
        raise ValueError(tr("Неизвестный формат Package.bin"))
    own = root.getAttribute("targetNamespace")
    nodes = {}

    def visit(el, namespaces, parent="", depth=0):
        if depth > 90:
            raise ValueError(tr("Слишком глубокая вложенность определений XDTO"))
        kind = el.localName
        if kind == "typeDef":
            kind = {"ObjectType": "objectType", "ValueType": "valueType"}.get(
                el.getAttributeNS(XSI, "type").split(":")[-1])
        if el.namespaceURI != XDTO or kind not in FIELDS or parent and kind not in CHILDREN.get(parent, ()):
            return None
        scope = dict(namespaces)
        for key, value in el.attributes.items():
            if key.startswith("xmlns:"):
                scope[key[6:]] = value

        def canonical(token):
            if token.startswith("{"):
                ns, name = split(token, own)
            elif ":" in token:
                prefix, name = token.split(":", 1)
                ns = scope.get(prefix)
                if not ns:
                    return token
            else:
                return token
            return name if ns == own else "xs:" + name if ns == XS else "{" + ns + "}" + name

        values = {}
        for key in FIELDS[kind].split():
            if key == "value":
                value = "".join(c.data for c in el.childNodes if c.nodeType in (c.TEXT_NODE, c.CDATA_SECTION_NODE))
            elif key == "qualified" and el.hasAttributeNS(XDTO, key):
                value = el.getAttributeNS(XDTO, key)
            elif el.hasAttribute(key):
                value = el.getAttribute(key)
            else:
                continue
            if key in REFS:
                value = canonical(value)
            if key == "memberTypes":
                value = " ".join(map(canonical, value.split()))
            values[key] = value
        ref = str(len(nodes))
        result = dict(id=ref, kind=kind, values=values, children=[])
        nodes[ref] = (el, result)
        for child in el.childNodes:
            if child.nodeType == child.ELEMENT_NODE:
                row = visit(child, scope, kind, depth+1)
                if row:
                    result["children"].append(row)
        return result

    return visit(root, {}), nodes


def verify_tree(tree, nodes):
    seen = set()

    def visit(row, parent, originals, depth):
        if depth > 90 or not isinstance(row, dict):
            raise ValueError(tr("Неверная структура XDTO"))
        ref, kind, values, children = (row.get(k) for k in ("id", "kind", "values", "children"))
        if (not isinstance(ref, str) or ref in seen or not isinstance(kind, str)
                or kind not in CHILDREN.get(parent, ("package",) if not parent else ())
                or not isinstance(children, list) or not isinstance(values, dict)
                or values.keys() - set(FIELDS[kind].split())
                or any(not isinstance(v, str) or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", v) for v in values.values())):
            raise ValueError(tr("Некорректные свойства узла XDTO"))
        if ref in nodes:
            if ref not in originals or kind != nodes[ref][1]["kind"]:
                raise ValueError(tr("Изменился родитель или вид узла XDTO"))
        elif not parent or not re.fullmatch(r"n\d+", ref):
            raise ValueError(tr("Неизвестный узел XDTO"))
        seen.add(ref)
        old = {c["id"] for c in nodes[ref][1]["children"]} if ref in nodes else set()
        for child in children:
            visit(child, kind, old, depth+1)

    visit(tree, "", {"0"}, 0)


def serialize(tree, nodes, raw):
    root, before = nodes["0"]
    if tree == before:
        return raw
    doc = root.ownerDocument
    own = tree["values"]["targetNamespace"]
    previous = before["values"].get("targetNamespace")
    if previous and previous != own:
        for el, _ in nodes.values():
            for key, value in el.attributes.items():
                if key.startswith("xmlns:") and value == previous:
                    el.setAttribute(key, own)

    def update(row, parent, depth):
        kind = row["kind"]
        if row["id"] in nodes:
            el, old = nodes[row["id"]]
        else:
            inline = parent in ("property", "valueType") and kind in ("objectType", "valueType")
            tag = "typeDef" if inline else kind
            el = doc.createElementNS(XDTO, tag)
            if root.prefix:
                el.setAttribute("xmlns", XDTO)
            if inline or kind == "enumeration":
                el.setAttribute("xmlns:xsi", XSI)
                if kind == "enumeration":
                    el.setAttribute("xmlns:xs", XS)
                el.setAttributeNS(XSI, "xsi:type", "xs:string" if not inline else kind[0].upper()+kind[1:])
            old = dict(values={}, children=[])

        def encode(value, expanded=False):
            ns, name = split(value, own)
            if expanded:
                return "{" + ns + "}" + name
            number = 1
            prefix = "xs" if ns == XS else "d1p1"
            while el.hasAttribute("xmlns:"+prefix) and el.getAttribute("xmlns:"+prefix) != ns:
                number += 1
                prefix = f"d1p{number}"
            el.setAttribute("xmlns:"+prefix, ns)
            return prefix+":"+name

        for key in FIELDS[kind].split():
            value = row["values"].get(key)
            if value == old["values"].get(key) and not (key == "memberTypes" and previous != own and value):
                continue
            if key == "value":
                for child in list(el.childNodes):
                    if child.nodeType in (child.TEXT_NODE, child.CDATA_SECTION_NODE):
                        el.removeChild(child)
                el.appendChild(doc.createTextNode(value or ""))
                continue
            if key == "qualified" and el.hasAttributeNS(XDTO, key):
                el.removeAttributeNS(XDTO, key)
            if el.hasAttribute(key):
                el.removeAttribute(key)
            if value is None:
                continue
            if key in REFS:
                value = encode(value)
            if key == "memberTypes":
                value = " ".join(encode(token, True) for token in value.split())
            if key == "qualified":
                el.setAttribute("xmlns:xdto", XDTO)
                el.setAttributeNS(XDTO, "xdto:qualified", value)
            else:
                el.setAttribute(key, value)
        # Keep comments, unknown attributes, foreign children and namespace scopes on existing nodes.
        children = [update(child, kind, depth+1) for child in row["children"]]
        slots = [nodes[c["id"]][0] for c in old["children"]]
        if slots != children:
            markers = []
            for slot in slots:
                marker = doc.createComment("")
                el.replaceChild(marker, slot)
                markers.append(marker)
            for marker, child in zip(markers, children):
                el.replaceChild(child, marker)
            for marker in markers[len(children):]:
                el.removeChild(marker)
            for child in children[len(slots):]:
                el.appendChild(doc.createTextNode("\n" + "\t"*(depth+1)))
                el.appendChild(child)
            if len(children) > len(slots):
                el.appendChild(doc.createTextNode("\n" + "\t"*depth))
        return el

    update(tree, "", 0)
    start, end = _spans(raw, {"0"}, whole=True)["0"]
    body = root.toxml().encode()
    if b"\r\n" in raw:
        body = body.replace(b"\n", b"\r\n")
    return raw[:start] + body + raw[end:]


class PackageIndex:
    def __init__(self, dump, key=None):
        self.dump = dump
        self.packages = {}
        cfg = xml(dump.path("Configuration.xml"))
        self.members = [(e.tag, (e.text or "").strip()) for e in cfg.findall("Configuration/ChildObjects/*")]
        names = [name for kind, name in self.members if kind == "XDTOPackage"]
        if key and key not in names:
            raise ValueError(tr("Пакет XDTO не зарегистрирован"))
        for name in names:
            if name == key or not re.fullmatch(r"\w+", name):
                continue
            try:
                path = dump.path(f"XDTOPackages/{name}.xml")
                namespace = xml(path).findtext("XDTOPackage/Properties/Namespace")
                if namespace:
                    self.packages[namespace] = name if namespace not in self.packages else None
            except (OSError, ET.ParseError):
                continue

    def imports(self, tree):
        return self.resolve(row["values"].get("namespace") for row in tree["children"] if row["kind"] == "import")

    def resolve(self, namespaces):
        result = {}
        for ns in namespaces:
            key = self.packages.get(ns)
            if ns in result:
                continue
            if ns == XS:
                result[ns] = dict(type={n: "valueType" for n in BUILTINS}, property={})
                continue
            if ns in PLATFORM:
                simple, objects = PLATFORM[ns]
                types = dict.fromkeys(simple.split(), "valueType") | dict.fromkeys(objects.split(), "objectType")
                result[ns] = dict(type=types, property={})
                continue
            if ns == CONFIG:
                types = {}
                for tag, name in self.members:
                    if tag in ("Catalog","Document","Enum","ChartOfAccounts","ChartOfCharacteristicTypes",
                               "ChartOfCalculationTypes","Task","BusinessProcess","ExchangePlan"):
                        types[f"{tag}Ref.{name}"] = "valueType"
                        if tag != "Enum":
                            types[f"{tag}Object.{name}"] = "objectType"
                result[ns] = dict(type=types, property={})
                continue
            if not key:
                continue
            try:
                path = self.dump.path(f"XDTOPackages/{key}/Ext/Package.bin")
                raw = path.read_bytes()
                if b"<!DOCTYPE" in raw or b"\0" in raw:
                    continue
                data = ET.fromstring(raw)
                if data.get("targetNamespace") != ns or data.tag != f"{{{XDTO}}}package":
                    continue
                index = dict(type={}, property={}, xmlNames={}, forms={})
                for el in data:
                    if not el.tag.startswith(f"{{{XDTO}}}"):
                        continue
                    tag = el.tag.rpartition("}")[2]
                    if el.get("name") and tag in ("property", "valueType", "objectType"):
                        index["property" if tag == "property" else "type"][el.get("name")] = tag
                        if tag == "property":
                            index["xmlNames"][el.get("name")] = el.get("localName") or el.get("name")
                            index["forms"][el.get("name")] = el.get("form", "Element")
                result[ns] = index
            except (OSError, ET.ParseError):
                continue
        return result

    def service_options(self, props):
        references = {"XDTOPackage." + name: ns for ns, name in self.packages.items() if name}
        tokens = next((p["value"] for p in props if p["key"] == "XDTOPackages"), "").splitlines()
        types = self.resolve([XS, CORE, *(references.get(token, token) for token in tokens)])
        return dict(references=references, standard=[XS, CORE],
                    types={ns: list(index["type"]) for ns, index in types.items()})


class Package(PackageIndex):
    def __init__(self, dump, rel):
        if dump.external or not matches(Path(rel)) or Path(rel).as_posix() != rel:
            raise ValueError(tr("Неверный путь пакета XDTO"))
        self.dump, self.rel = dump, rel
        key = Path(rel).parts[1]
        self.descriptor = f"XDTOPackages/{key}.xml"
        self.path, self.owner = dump.path(rel), dump.path(self.descriptor)
        if self.path != dump.root / rel or self.owner != dump.root / self.descriptor:
            raise ValueError(tr("Недопустимая ссылка на пакет"))
        self.source = self.owner.read_bytes()
        self.raw = self.path.read_bytes()
        self.support = dump.support
        self.mode, self.uid = dump.permission(rel, support=self.support)
        self.tree, self.nodes = read(self.raw)
        self.revision = sha256(self.source).hexdigest() + ":" + sha256(self.raw).hexdigest()
        if xml(self.source).findtext("XDTOPackage/Properties/Name") != key:
            raise ValueError(tr("Пакет XDTO не зарегистрирован"))
        super().__init__(dump, key)

    def document(self):
        return dict(revision=self.revision, support=self.mode, supportId=self.uid, xdto=self.tree,
                    namespaces=sorted(set(self.packages) | set(PLATFORM) | {CONFIG, XS}), imports=self.imports(self.tree),
                    builtins=BUILTINS, exists=True)

    def check(self, changes, export=False):
        tree = changes.get("tree", self.tree)
        verify_tree(tree, self.nodes)
        imports = self.imports(tree)
        issues = validate(tree, self.packages, imports)
        result = dict(issues=issues, imports=imports)
        if export and not issues:
            result["xsd"] = schema(tree, imports)
        return result

    def save(self, changes, commit, conflict):
        if not self.mode or self.path.stat().st_nlink != 1 or self.owner.stat().st_nlink != 1:
            raise ValueError(tr("Пакет недоступен для записи"))
        problems = self.check(changes)["issues"]
        if problems:
            raise ValueError(problems[0]["message"])
        tree = changes["tree"]
        updated = serialize(tree, self.nodes, self.raw)
        read(updated)
        descriptor = xml(self.source)
        obj = descriptor.find("XDTOPackage")
        props = obj.find("Properties")
        field = props.find("Namespace")
        ns = tree["values"]["targetNamespace"]
        source = self.source
        if field is None or len(field):
            raise ValueError(tr("Не найдено простое свойство Namespace"))
        if ns != field.text:
            ref = f"0.{list(descriptor).index(obj)}.{list(obj).index(props)}.{list(props).index(field)}"
            start, end, prefix, suffix = _spans(source, {ref})[ref]
            source = source[:start] + prefix + escape(ns).encode() + suffix + source[end:]
        commit(self.dump, self.rel, self.path, self.raw, updated, self.support, conflict, self)
        try:
            commit(self.dump, self.descriptor, self.owner, self.source, source, self.support, conflict)
        except Exception:
            if updated != self.raw and self.path.read_bytes() == updated:
                commit(self.dump, self.rel, self.path, updated, self.raw, self.support, conflict)
            raise
        return Package(self.dump, self.rel).document()
