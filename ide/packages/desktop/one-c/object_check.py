"""Errors in the XML of a metadata object and a managed form, found without 1C. Nothing is written.

Data paths, companions in the item id space, names of standard attributes, method and subscription references
are adapted from BSLEdit 8e1558cf (object-check.mjs and form-validate.js, the latter a port of cc-1c-skills
form-validate 1.19). Both are under MIT: licenses/BSLEdit/LICENSE, licenses/cc-1c-skills/LICENSE.
"""
from language import current as ui_language, tr
from collections import defaultdict
from difflib import get_close_matches
from hashlib import sha256
import re
from stat import S_ISREG
from unicodedata import normalize
from xml.etree import ElementTree as ET
from xml.parsers import expat

import dcs_expressions
import dynamic_list
from creation import GENERATED
from data_types import ALL_GROUPS, FORM_VALUES, NAMESPACES, PRIMITIVES, attribute_source
from extension_borrow import missing_language
from extension_forms import borrowed_items, original
from form_events import CATALOG, definitions, form_types, table_source
from metadata import EXTERNAL_FORMATS
from module_methods import ENDINGS, Module, line_number
from module_rules import builtin_conflicts, conflict_message
from module_slots import SLOTS, builtin_methods
from object_kinds import KINDS, LABELS, object_path, plural
from properties import _STANDARD_NAMES
from rights import TYPES as RIGHTS
from subscriptions import source_types
from usages import KIND_BY_NAME, identifier
from xml_schema import SECTIONS

TEXT_LIMIT = 160
PAGE = 1000
GUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
HEAD = 8192
HEAD_UUIDS = re.compile(rb"""(?:\buuid=["']|<(?:\w+:)?(?:Type|Value)Id>)([0-9a-fA-F-]{36})""")
IDENTIFIER = re.compile(r"[^\W\d]\w*")
ACTION = re.compile(r"\.(?:Действие|Action)\s*=", re.IGNORECASE)
REFERENCE = re.compile(r"\w+(?:\.\w+)+")
XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
PREFIXES = {uri: prefix for prefix, uri in NAMESPACES.items()}
SIMPLE = {"string", "decimal", "boolean", "dateTime", "base64Binary"}
# Metadata objects by the names of their types: CatalogRef, InformationRegisterRecordSet.
TYPE_OWNERS = {kind + suffix: kind for kind, suffixes in GENERATED.items() for suffix in suffixes.split()}
TYPE_OWNERS.update({kind + part: kind for kind in SECTIONS for part in ("TabularSection", "TabularSectionRow")})
TYPE_OWNERS.update(ALL_GROUPS)
PLAIN_TYPES = {"AnyIBRef", "AnyRef", "ConstantsSet", "DynamicList", "ReportBuilder", "ReportObject",
               *(name.split(":")[1] for name in FORM_VALUES.values() if name.startswith("cfg:"))}
NESTED_TYPES = ("ExternalDataSource", "ExternalDataProcessor", "ExternalReport", "Recalculation", "IntegrationServiceChannel")
FILED = {"Form", "Template", "Subsystem", "Table", "Cube", "DimensionTable", "Recalculation"}
# Members of one owner that share a set of names. Other kinds have their own sets.
FIELDS = {"Attribute", "TabularSection", "Dimension", "Resource", "AddressingAttribute", "AccountingFlag", "Field"}
STANDARD = {key.casefold() for key in _STANDARD_NAMES} | {identifier(name).casefold() for name in _STANDARD_NAMES.values()}
STANDARD.update("""dataversion presentation pointintime valuetype actionperiodisbasic extdimensiontypes
leadingcalculationtypes displacingcalculationtypes basecalculationtypes rowscount registerrecords
версияданных представление моментвремени типзначения видысубконто количествострок движения""".split())
RESERVED = {
    "Catalog": dict(ссылка="", пометкаудаления="", предопределенный="", имяпредопределенныхданных="", версияданных="",
                    код="CodeLength", наименование="DescriptionLength"),
    "Document": dict(ссылка="", пометкаудаления="", версияданных="", номер="NumberLength", дата="", проведен=""),
}
TEXTS = {"Name", "Comment", "content", "lang", "Handler", "MethodName"}
FORM_REFERENCES = {"MainTable", "CommandName", "Command", "Ref"}
OWN_HANDLERS = {"Method": "Handler", "Operation": "ProcedureName"}
CLIENT = {"наклиенте", "atclient", "наклиентенасерверебезконтекста", "atclientatservernocontext"}
CONTEXTS = {"НаКлиенте": CLIENT, "НаСервере": {"насервере", "atserver", ""},
            "НаСервереБезКонтекста": {"насерверебезконтекста", "atservernocontext"}}
DIRECTIVES = frozenset().union(*CONTEXTS.values())
EVENT_OWNERS = {owner for row in CATALOG["Form"].values() for owner in row[4].split(", ")}


class Tree:
    """Elements without namespaces, as metadata.xml reads them, with lines and the namespaces of type names."""

    def __init__(self, raw):
        self.lines, self.uris = {}, {}
        scopes = defaultdict(list)
        builder = ET.TreeBuilder()
        parser = expat.ParserCreate(None, "}")
        parser.buffer_text = True

        def start(tag, attrs):
            attrs = {"{" + key if "}" in key else key: value for key, value in attrs.items()}
            self.lines[builder.start(tag.rpartition("}")[2], attrs)] = parser.CurrentLineNumber

        def end(tag):
            node = builder.end(tag.rpartition("}")[2])
            if node.tag in ("Type", "TypeSet") and not len(node) and ":" in (node.text or ""):
                scope = scopes[node.text.strip().partition(":")[0]]
                self.uris[node] = scope[-1] if scope else None

        parser.StartElementHandler, parser.EndElementHandler = start, end
        parser.CharacterDataHandler = builder.data
        parser.StartNamespaceDeclHandler = lambda prefix, uri: scopes[prefix].append(uri)
        parser.EndNamespaceDeclHandler = lambda prefix: scopes[prefix].pop()
        parser.Parse(raw, True)
        self.root = builder.close()
        self.ids = {}

    def address(self, node):
        """The same element indices as in the property editor, only for trees with findings."""
        if not self.ids:
            self.ids[self.root] = "0"
            for parent in self.root.iter():
                self.ids.update((child, f"{self.ids[parent]}.{i}") for i, child in enumerate(parent))
        return self.ids[node]


def short(value):
    value = " ".join(str(value).split())
    return value if len(value) <= TEXT_LIMIT else value[:TEXT_LIMIT] + "…"


def text(node):
    return (node.text or "").strip()


def member_name(node):
    return (node.findtext("Properties/Name") or "").strip() if node.find("Properties") is not None else text(node)


def field_names(obj):
    return {member_name(m).casefold() for m in obj.findall("ChildObjects/*") if m.tag in FIELDS or m.tag == "Column"}


def labelled(node, label):
    """Every node with the nearest form item, attribute or command around it."""
    if node.get("name") and (node.get("id") or node.tag == "Parameter"):
        label = f'{node.tag} "{node.get("name")}"'
    yield node, label
    for child in node:
        yield from labelled(child, label)


def methods(source):
    """Headers by name. A conditional compilation block may declare a method twice."""
    module, result = Module(source), defaultdict(list)
    tokens = module.tokens
    places = {token.start: i for i, token in enumerate(tokens)}
    for method in module.methods:
        i = places[method.start]
        while tokens[i].word not in ENDINGS:
            i += 1
        i = module.closing(i + 2, ")")
        contexts = {a.strip("& \t").casefold() for a in method.annotations} & DIRECTIVES or {""}
        result[method.name.casefold()].append(dict(contexts=contexts, export=module.word(i) in ("экспорт", "export"),
                                                  start=method.start))
    return result


def folded(name):
    """macOS may keep a file name with a separate breve or diaeresis: "й" and "ё" take two characters there."""
    return normalize("NFC", name).casefold()


class Check:
    def __init__(self, dump, ide=False, cache=None):
        self.ide = ide
        self.dump = dump
        self.cache = {} if cache is None else cache
        self.findings, self.seen = [], set()
        self.schema_revisions = {}
        self.trees, self.broken, self.files, self.uuids, self.texts = {}, {}, set(), {}, {}
        self.shared = set()
        self.objects, self.extension, self.base = None, False, None
        if not dump.external and dump.root not in self.cache:
            tree = self.load("Configuration.xml")
            objects = defaultdict(list)
            if tree is not None and len(tree.root):
                for entry in tree.root[0].findall("ChildObjects/*"):
                    objects[entry.tag, text(entry).casefold()].append(text(entry))
                self.cache[dump.root] = objects, tree.root[0].find("Properties/ConfigurationExtensionPurpose") is not None
            else:
                self.cache[dump.root] = None, False
        if not dump.external:
            self.objects, self.extension = self.cache[dump.root]
            if self.objects is None:
                raise ValueError(tr("Configuration.xml не читается, объект не проверен."))
        if self.extension and (base := getattr(dump, "base_dump", None)) is not None:
            try:
                self.base = Check(base, cache=self.cache)
            except ValueError:
                pass
        # An extension may name what it has not borrowed. Only the platform knows if that is allowed there.
        self.missing = "warning" if self.extension else "error"

    def add(self, severity, code, rel, node, element, message, line=None, module=None, start=0, dcs=None):
        # Only incomplete reads are actionable warnings in the IDE. MCP also reports uncertain references,
        # repeated form item names and ids, and other constructs accepted by the platform.
        if self.ide and severity == "warning" and code not in ("unread", "module", "language", "dcs-partial"):
            return
        tree = self.trees.get(rel)
        if tree and node is not None:
            line = tree.lines.get(node)
        row = dict(severity=severity, code=code, path=rel, line=line, element=short(element), message=message)
        if self.ide:
            if dcs:
                row["dcs"] = dcs
            elif module:
                row["module"] = module
                row["moduleLine"] = line_number(self.texts.get(module, ""), start)
            elif tree and node is not None:
                row["ref"] = tree.address(node)
        key = (rel, code, row["element"], message)
        if key not in self.seen:
            self.seen.add(key)
            self.findings.append(row)

    def load(self, rel, label=None):
        """A parse error is reported only for the files of the checked object, when label is given."""
        if rel not in self.trees:
            self.trees[rel] = None
            try:
                raw = self.dump.path(rel).read_bytes()
                self.trees[rel] = Tree(raw)
                if self.ide and self.trees[rel].root.tag == "DataCompositionSchema":
                    # Match the document revision using the exact bytes that the checker saw.
                    self.schema_revisions[rel] = sha256(raw).hexdigest()
            except expat.ExpatError as error:
                reason = expat.errors.messages.get(error.code, error)
                self.broken[rel] = "error", "xml", tr("Файл не читается как XML: {reason}.", {'reason': format(reason)}), error.lineno
            except FileNotFoundError:
                self.broken[rel] = "error", "missing-file", tr("Файл не найден."), None
            except (OSError, ValueError) as error:
                self.broken[rel] = ("warning", "unread",
                                    tr("Файл не проверен, его не удалось прочитать: {short}.", {'short': format(short(getattr(error, 'strerror', None) or error))}), None)
        if label is not None:
            self.files.add(rel)
            if rel in self.broken:
                severity, code, message, line = self.broken[rel]
                self.add(severity, code, rel, None, label, message, line)
        return self.trees[rel]

    def exists(self, rel):
        try:
            return S_ISREG(self.dump.path(rel).stat().st_mode)
        except (FileNotFoundError, NotADirectoryError, ValueError):
            return False
        except OSError:
            # The file is there, but it is busy or closed for reading. load() reports that.
            return True

    # Names, identifiers and files of a metadata object

    def target(self, fqn):
        """The descriptor by the address, its kind, name and full label."""
        parts = fqn.split(".") if isinstance(fqn, str) else []
        if len(parts) < 2 or len(parts) % 2 or not all(IDENTIFIER.fullmatch(p) for p in parts):
            raise ValueError(tr("Укажите объект или форму: Catalog.Имя или Catalog.Имя.Form.ИмяФормы."))
        kind, name = parts[:2]
        if self.dump.external:
            root = self.load(self.dump.external)
            own = root.root[0] if root and len(root.root) else None
            if own is None or own.tag not in EXTERNAL_FORMATS or (kind, name.casefold()) != (
                    own.tag, member_name(own).casefold()):
                known = tr(" В проекте есть {tag}.{member_name}.", {'tag': format(own.tag), 'member_name': format(member_name(own))}) if own is not None else ""
                raise ValueError(tr("Объект не найден: {short}.{known}", {'short': format(short(fqn)), 'known': format(known)}))
            name, rel = member_name(own), self.dump.external
        else:
            kind = KIND_BY_NAME.get(kind.casefold().replace("ё", "е"), kind)
            if kind not in KINDS:
                raise ValueError(tr("Неизвестный вид объекта: {kind}. Виды перечислены в get_metadata_catalog.",
                                    {"kind": short(kind)}))
            names = self.objects.get((kind, name.casefold()), [])
            name = names[0] if names else name
            rel = object_path(kind, name)
            if not names and not self.exists(rel):
                near = get_close_matches(name.casefold(), [n for k, n in self.objects if k == kind], 3)
                if near:
                    message = tr.mark("Объект не найден: {fqn}. Похожие: {names}. Список объектов даёт get_metadata_objects.")
                else:
                    message = tr.mark("Объект не найден: {fqn}. Список объектов даёт get_metadata_objects.")
                raise ValueError(tr(message, {"fqn": short(fqn), "names": ", ".join(self.objects[kind, n][0] for n in near)}))
            if len(names) != 1:
                self.add("error", "duplicate-name" if names else "unregistered", "Configuration.xml", None,
                         f"{kind}.{name}", tr("Объект указан в составе конфигурации несколько раз.") if names else
                         tr("Файл объекта есть, но в составе конфигурации он не указан: 1С загрузит выгрузку без него."))
        label = f"{kind}.{name}"
        for tag, item in zip(parts[2::2], parts[3::2]):
            tree = self.load(rel)
            if tree is None:
                raise ValueError(f"{rel}: {self.broken[rel][2]}")
            owner = tree.root[0] if len(tree.root) else None
            found = self.member(owner, tag, item) if owner is not None else None
            if tag not in FILED or found is None:
                raise ValueError(tr("Не найдено: {short}. Укажите объект или его форму из состава объекта.", {'short': format(short(fqn))}))
            name, kind = member_name(found), tag
            rel = rel[:-4] + "/" + object_path(tag, name)
            label += f".{tag}.{name}"
        return rel, kind, name, label

    @staticmethod
    def member(owner, tag, name):
        return next((e for e in owner.findall("ChildObjects/" + tag) if member_name(e).casefold() == name.casefold()), None)

    def descriptor(self, rel, kind, name, label):
        tree = self.load(rel, label)
        if tree is None:
            return
        root = tree.root
        if root.tag != "MetaDataObject" or len(root) != 1 or root[0].tag != kind or root[0].find("Properties") is None:
            self.add("error", "structure", rel, root, label, tr("В файле нет описания {kind}.", {'kind': format(kind)}))
            return
        obj = root[0]
        own = member_name(obj)
        if own.casefold() != name.casefold():
            self.add("error", "name-mismatch", rel, obj.find("Properties/Name"), label,
                     tr("Имя в описании \"{short}\" не совпадает с именем файла \"{name}\".", {'short': format(short(own)), 'name': format(name)}))
        self.members(rel, obj, label, rel[:-4])
        if kind in ("Form", "CommonForm"):
            self.form(rel, obj, label)
        if kind in ("Template", "CommonTemplate") and obj.findtext("Properties/TemplateType") == "DataCompositionSchema":
            self.calculated_fields(rel[:-4] + "/Ext/Template.xml", label)
        if kind == "Role":
            self.rights(rel[:-4] + "/Ext/Rights.xml", label)
        if kind == "ExchangePlan" and self.exists(content := rel[:-4] + "/Ext/Content.xml"):
            tree = self.load(content, label)
            for item in tree.root.iter("Metadata") if tree else ():
                self.reference(text(item), content, item, label)
        if self.exists(predefined := rel[:-4] + "/Ext/Predefined.xml"):
            self.predefined(predefined, label)
        self.methods(rel, obj, label)
        # IDE 模块检查使用实时缓冲区，避免再用磁盘版本重复报告。
        if not self.ide:
            self.builtin_names(rel, kind, label)

    def calculated_fields(self, rel, label):
        tree = self.load(rel, label)
        if tree is None:
            return
        if tree.root.tag != "DataCompositionSchema":
            self.add("error", "structure", rel, tree.root, label, tr("Ожидалась схема компоновки данных"))
            return
        fields = tree.root.findall("calculatedField")
        if not fields:
            return
        names = dcs_expressions.available(tree.root)
        for index, field in enumerate(fields):
            expression = field.findtext("expression", "")
            finding = dcs_expressions.check(expression, names)
            if not finding:
                continue
            path = field.findtext("dataPath", "")
            place = f"{label} → {tr('Вычисляемые поля')} → {path or index + 1}"
            severity = "warning" if finding["code"] == "dcs-partial" else "error"
            self.add(severity, finding["code"], rel, field, place, finding["message"],
                     dcs=dict(index=index, field=path, start=finding["start"], length=finding["length"]))

    def builtin_names(self, descriptor, kind, label):
        slots = ("ObjectModule",) if kind in EXTERNAL_FORMATS else SLOTS.get(kind, ())
        for slot in slots:
            rel = f"{descriptor[:-4]}/Ext/{slot}.bsl"
            names = builtin_methods(rel, self.dump)
            if not names or not self.exists(rel):
                continue
            try:
                source = self.texts.get(rel)
                if source is None:
                    source = self.dump.path(rel).read_text(encoding="utf-8-sig")
            except (ValueError, OSError) as error:
                self.add("warning", "module", rel, None, label, str(error))
                continue
            for start, _, name in builtin_conflicts(source, names):
                self.add("error", "BuiltinMethodConflict", rel, None, label, conflict_message(name),
                         line=line_number(source, start))

    def unique(self, value, rel, node, label, what="UUID", owner=None):
        if not GUID.fullmatch(value):
            self.add("error", "uuid", rel, node, label, tr("{what} \"{short}\" не задан или записан неверно.", {'what': format(what), 'short': format(short(value))}))
        elif (other := self.uuids.setdefault(value.lower(), (label, rel)))[0] != label or other[1] != rel:
            # 1C loads one attribute with the UUID of its owner. The next one repeats the UUID of that attribute.
            severity = "warning" if other == owner and value.lower() not in self.shared else "error"
            self.shared.add(value.lower())
            self.add(severity, "duplicate-uuid", rel, node, label, tr("{what} {value} уже занят: {value3}.", {'what': format(what), 'value': format(value), 'value3': format(other[0])}))

    def members(self, rel, obj, label, base, owner=None):
        """An object or its member described in the same file, then everything inside it."""
        self.unique(obj.get("uuid", ""), rel, obj, label, owner=owner)
        for number, node in enumerate(obj.findall("InternalInfo/GeneratedType/*")):
            # The type of a list may have the identifier of the object itself, 1C accepts it.
            if node.tag in ("TypeId", "ValueId") and text(node).lower() != obj.get("uuid", "").lower():
                self.unique(text(node), rel, node, f"{label} ({node.tag} {number // 2 + 1})", node.tag)
        for prop in obj.find("Properties"):
            for node in prop.iter():
                self.value(node, rel, f"{label}: {prop.tag}", TEXTS)
        reserved = self.reserved(obj, label)
        names = {}
        for child in obj.findall("ChildObjects/*"):
            name = member_name(child)
            place = f"{label}.{child.tag}.{name}"
            if not IDENTIFIER.fullmatch(name):
                self.add("error", "name", rel, child, place,
                         tr("Имя должно начинаться с буквы или _ и состоять из букв, цифр и _."))
                continue
            key = "field" if child.tag in FIELDS else child.tag, name.casefold()
            if key in names:
                self.add("error", "duplicate-name", rel, child, place, tr("Имя уже занято в этом объекте ({value}).", {'value': format(names[key])}))
            names.setdefault(key, child.tag)
            if child.tag in FIELDS and name.casefold() in reserved:
                self.add("error", "reserved-name", rel, child, place, tr("Имя совпадает с именем стандартного реквизита."))
            if child.find("Properties") is not None:
                self.members(rel, child, place, base, (label, rel) if child.tag == "Attribute" else None)
            elif child.tag in FILED:
                path = base + "/" + object_path(child.tag, name)
                if not self.exists(path):
                    self.files.add(path)
                    self.add("error", "missing-file", rel, child, place, tr("Указано в составе объекта, но нет файла {path}.", {'path': format(path)}))
                elif self.ide or obj.tag != "Subsystem":
                    self.descriptor(path, child.tag, name, place)
        if obj.tag != "Subsystem" and obj is self.trees[rel].root[0]:
            for kind in ("Form", "Template"):
                for file in sorted((self.dump.root / base / plural(kind)).glob("*.xml")):
                    if (kind, folded(file.stem)) not in names:
                        self.add("warning", "unregistered", rel, obj, f"{label}.{kind}.{file.stem}",
                                 tr("Файл описания есть, но в составе объекта он не указан: 1С его не загрузит."))

    @staticmethod
    def reserved(obj, label):
        if obj.tag == "TabularSection":
            return {"номерстроки", "ссылка"} if label.startswith(("Catalog.", "Document.")) else {"номерстроки"}
        return {name for name, length in RESERVED.get(obj.tag, {}).items()
                if not length or obj.findtext("Properties/" + length) != "0"}

    def headers(self, kind):
        """A copied object keeps the UUIDs of its source, an object of the same kind. Those of the object and
        its types stand at the start of the file. The rest is not read: documents alone may take 90 MB."""
        index = defaultdict(list)
        for file in sorted((self.dump.root / plural(kind)).glob("*.xml")):
            try:
                with file.open("rb") as stream:
                    raw = stream.read(HEAD)
            except OSError:
                continue
            for uid in dict.fromkeys(m.decode().lower() for m in HEAD_UUIDS.findall(raw)):
                index[uid].append(file.stem)
        return index

    def siblings(self, rel, kind):
        key = self.dump.root, kind
        if key not in self.cache:
            self.cache[key] = self.headers(kind)
        own = folded(self.dump.path(rel).stem)
        for uid, (label, path) in self.uuids.items():
            for name in self.cache[key].get(uid, ()):
                if folded(name) != own:
                    self.add("error", "duplicate-uuid", path, None, label, tr("UUID {uid} уже занят: {kind}.{name}.", {'uid': format(uid), 'kind': format(kind), 'name': format(name)}))

    # Types and references

    def value(self, node, rel, label, skip=()):
        content = text(node)
        if not content or len(node) or node.tag in skip:
            return
        if node.tag in ("Type", "TypeSet"):
            self.type(content, rel, node, label)
        elif node.get(XSI_TYPE) != "xs:string":
            self.reference(content, rel, node, label)

    def type(self, content, rel, node, label):
        prefix, colon, name = content.partition(":")
        if not colon:
            if content in SIMPLE or content.partition(".")[0] in TYPE_OWNERS:
                self.add("error", "type", rel, node, label, tr("У типа \"{short}\" нет префикса пространства имён.", {'short': format(short(content))}))
            return
        uri = self.trees[rel].uris.get(node)
        if uri is None:
            self.add("error", "type", rel, node, label,
                     tr("Тип \"{short}\": префикс \"{short2}\" не объявлен в файле.", {'short': format(short(content)), 'short2': format(short(prefix))}))
        space = PREFIXES.get(uri, prefix)
        key, _, reference = name.partition(".")
        if space == "xs" and name not in SIMPLE or space == "cfg" and not (
                key in TYPE_OWNERS or key in PLAIN_TYPES or key.startswith(NESTED_TYPES)):
            self.add("error", "type", rel, node, label, tr("Неизвестный тип \"{short}\".", {'short': format(short(content))}))
        elif space == "cfg" and reference and self.objects is not None and key in TYPE_OWNERS:
            self.registered(TYPE_OWNERS[key], reference.split(".")[0], content, rel, node, label)

    def registered(self, kind, name, content, rel, node, label):
        found = self.objects.get((kind, name.casefold()))
        if not found:
            severity = self.missing
            message = (tr.mark('"{short}": в расширении (возможно, объект не заимствован) нет {kind}.{name}.')
                       if self.extension else tr.mark('"{short}": в конфигурации нет {kind}.{name}.'))
            if self.base:
                known = self.base.objects.get((kind, name.casefold()))
                severity = "warning" if known else "error"
                message = (tr.mark('"{short}": в расширении (в основной конфигурации есть) нет {kind}.{name}.')
                           if known else tr.mark('"{short}": в расширении и в основной конфигурации нет {kind}.{name}.'))
            self.add(severity, "reference", rel, node, label,
                     tr(message, {"short": short(content), "kind": kind, "name": name}))
        return found and found[0]

    def reference(self, content, rel, node, label):
        """Kind.Name with pairs of a member kind and name after it."""
        if self.objects is None or not REFERENCE.fullmatch(content):
            return
        kind, name, *rest = content.split(".")
        if kind not in KINDS or not self.registered(kind, name, content, rel, node, label):
            return
        if lost := self.lost(kind, name, rest):
            severity = self.missing
            message = tr.mark('"{short}": нет {tag} "{name}".')
            if self.base:
                known = self.base.objects.get((kind, name.casefold())) and not self.base.lost(kind, name, rest)
                severity = "warning" if known else "error"
                message = (tr.mark('"{short}": в расширении нет {tag} "{name}".') if known else
                           tr.mark('"{short}": в расширении и в основной конфигурации нет {tag} "{name}".'))
            self.add(severity, "reference", rel, node, label,
                     tr(message, {"short": short(content), "tag": lost[0], "name": short(lost[1])}))

    def lost(self, kind, name, rest):
        """The first member of a registered object that is not described."""
        path, owner = object_path(kind, self.objects[kind, name.casefold()][0]), None
        for tag, item in zip(rest[::2], rest[1::2]):
            if tag not in LABELS:
                return None
            if owner is None:
                tree = self.load(path)
                if tree is None or not len(tree.root):
                    return None
                owner = tree.root[0]
            child = self.member(owner, tag, item)
            if child is None:
                return None if tag == "Attribute" and ("CommonAttribute", item.casefold()) in self.objects else (tag, item)
            owner = child
            if child.find("Properties") is None:
                path, owner = path[:-4] + "/" + object_path(tag, member_name(child)), None
        return None

    def rights(self, rel, label):
        if not self.exists(rel):
            return
        tree = self.load(rel, label)
        for obj in tree.root.findall("object") if tree else ():
            name = (obj.findtext("name") or "").strip()
            parts = name.split(".")
            # Members are left out: a role of a large configuration names thousands of descriptors.
            if len(parts) > 1 and parts[0] in KINDS and not self.objects.get((parts[0], parts[1].casefold())):
                self.add("warning", "reference", rel, obj, label, tr("Права на \"{short}\": такого объекта нет.", {'short': format(short(name))}))
            known = RIGHTS.get(parts[-2] if len(parts) > 1 else "")
            for right in obj.findall("right") if known else ():
                if (value := (right.findtext("name") or "").strip()) not in known:
                    self.add("warning", "right", rel, right, label, tr("Права на \"{short}\": неизвестное право \"{short2}\".", {'short': format(short(name)), 'short2': format(short(value))}))

    def predefined(self, rel, label):
        tree = self.load(rel, label)
        names, ids = set(), set()
        for item in tree.root.iter("Item") if tree else ():
            name, uid = (item.findtext("Name") or "").strip(), item.get("id", "").lower()
            place = tr("{label}: предопределённый элемент \"{name}\"", {'label': format(label), 'name': format(name)})
            if not IDENTIFIER.fullmatch(name):
                self.add("error", "name", rel, item, place, tr("Неверное имя предопределённого элемента."))
            elif name.casefold() in names:
                self.add("error", "duplicate-name", rel, item, place, tr("Имя предопределённого элемента повторяется."))
            if not GUID.fullmatch(uid):
                self.add("error", "uuid", rel, item, place, tr("Идентификатор \"{short}\" не задан или записан неверно.", {'short': format(short(uid))}))
            elif uid in ids:
                self.add("error", "duplicate-uuid", rel, item, place, tr("Идентификатор {uid} повторяется.", {'uid': format(uid)}))
            names.add(name.casefold())
            ids.add(uid)

    # Handlers

    def module(self, rel, owner, label):
        """None means that the text is not available, so nothing is known about its methods."""
        if not self.exists(rel):
            return None if (self.dump.root / rel).with_suffix(".bin").is_file() else {}
        try:
            self.texts[rel] = self.dump.path(rel).read_text(encoding="utf-8-sig")
            return methods(self.texts[rel])
        except (OSError, ValueError) as error:
            self.add("warning", "module", owner, None, label,
                     tr("Обработчики не проверены, модуль {rel} не разобран: {short}", {'rel': format(rel), 'short': format(short(error))}), module=rel)
            return None

    def methods(self, rel, obj, label):
        base = rel[:-4]
        own = [(node, tag) for tag in OWN_HANDLERS for node in obj.iter(tag) if node.find("Properties") is not None]
        found = self.module(base + "/Ext/Module.bsl", rel, label) if own else None
        for node, tag in own:
            field = node.find("Properties/" + OWN_HANDLERS[tag])
            if found is not None and field is not None and text(field):
                self.handler(text(field), found, None, rel, field, f"{label}.{tag}.{member_name(node)}", tr("модуле объекта"))
        if obj.tag in ("ScheduledJob", "EventSubscription") and self.objects is not None:
            field = obj.find("Properties/" + ("MethodName" if obj.tag == "ScheduledJob" else "Handler"))
            if field is not None and text(field):
                self.common_method(rel, obj, field, label)

    def common_method(self, rel, obj, field, label):
        content = text(field)
        parts = content.split(".")
        if len(parts) != 3 or parts[0] != "CommonModule":
            self.add("error", "handler", rel, field, label,
                     tr("\"{short}\": ожидается CommonModule.Модуль.Метод.", {'short': format(short(content))}))
            return
        name = self.registered("CommonModule", parts[1], content, rel, field, label)
        module = f"CommonModules/{name}/Ext/Module.bsl"
        found = self.module(module, rel, label) if name else None
        if self.base and found is not None and ("CommonModule", name.casefold()) in self.base.objects:
            # A borrowed module has only the changed methods.
            original = self.base.module(module, rel, label)
            if parts[2].casefold() not in found:
                module = None
            found = None if original is None else {**original, **found}
        if obj.tag == "EventSubscription":
            self.subscription(rel, obj, field, label, name)
        if found is not None:
            self.handler(parts[2], found, None, rel, field, label, tr("общем модуле {name}", {'name': name}), export=True, module=module)

    def subscription(self, rel, obj, field, label, name):
        if name:
            path = object_path("CommonModule", name)
            tree = self.load(path)
            if tree and tree.root.findtext("CommonModule/Properties/ObjectBelonging") == "Adopted":
                tree = self.base and self.base.load(path)
            props = tree and tree.root.find("CommonModule/Properties")
            # In a file database the thick client may call the handler in its own context.
            clients = ("ClientManagedApplication", "ClientOrdinaryApplication")
            if (props is not None and props.findtext("Server", "").strip() in ("false", "0")
                    and not any(props.findtext(key, "").strip() in ("true", "1") for key in clients)):
                self.add("warning", "handler-context", rel, field, label,
                         tr('У общего модуля "{name}" выключено свойство "Сервер". Тонкий клиент не найдёт обработчик.',
                            {"name": name}))
        event = obj.findtext("Properties/Event", "").strip()
        sources = {text(n).partition(":")[2].partition(".")[0] for n in obj.findall("Properties/Source/*")}
        known = source_types()
        resolved = sources & known.keys()
        missing = {s for s in resolved if not any(e["alias"] == event for e in known[s]["events"])}
        if event and missing:
            node = obj.find("Properties/Event")
            if missing == sources:
                self.add("error", "event", rel, node, label,
                         tr('У источника подписки нет события "{short}".', {"short": short(event)}))
            elif missing != resolved:
                types = ", ".join(sorted(missing if ui_language.get() == "en" else (known[s]["label"] for s in missing)))
                self.add("warning", "event", rel, node, label,
                         tr('У следующих источников подписки нет события "{event}": {types}.',
                            {"event": short(event), "types": short(types)}))

    def handler(self, name, found, context, rel, node, label, where, export=False, module=None):
        """The number of parameters is free: 1C drops the values that have no parameter and fills extra ones with Undefined."""
        rows = found.get(name.casefold())
        if not rows:
            severity = self.missing if export and not self.base else "error"
            self.add(severity, "handler", rel, node, label, tr("Обработчика \"{short}\" нет в {where}.", {'short': format(short(name)), 'where': format(where)}))
            return
        if export and not any(row["export"] for row in rows):
            self.add("error", "handler", rel, node, label, tr("У метода \"{name}\" в {where} нет слова Экспорт.", {'name': format(name), 'where': format(where)}),
                     module=module, start=rows[0]["start"])
        if context and not any(row["contexts"] & CONTEXTS[context] for row in rows):
            self.add("warning", "handler-context", rel, node, label,
                     tr("Обработчик \"{name}\" должен выполняться с директивой &{context}.", {'name': format(name), 'context': format(context)}))

    # Managed form

    def form(self, descriptor, obj, label):
        rel = descriptor[:-4] + "/Ext/Form.xml"
        if not self.exists(rel):
            adopted = obj.findtext("Properties/ObjectBelonging") == "Adopted"
            if not adopted and not (self.dump.root / rel).with_suffix(".bin").is_file():
                self.add("warning", "missing-file", descriptor, obj, label, tr("Нет содержимого формы {rel}.", {'rel': format(rel)}))
            return
        tree = self.load(rel, label)
        if tree is None:
            return
        if tree.root.tag != "Form":
            self.add("error", "structure", rel, tree.root, label, tr("Корневой элемент файла формы не Form."))
            return
        FormCheck(self, rel, tree.root, label).run()

    def result(self, project, fqn, offset, limit):
        rows = sorted(self.findings, key=lambda r: (r["severity"] != "error", r["path"], r["line"] or 0))
        errors = sum(r["severity"] == "error" for r in rows)
        end = offset + limit
        result = dict(project=project, fqn=fqn, state="checked", files=len(self.files), total=len(rows), errors=errors,
                      warnings=len(rows) - errors, findings=rows[offset:end], nextOffset=end if end < len(rows) else None)
        if self.schema_revisions:
            result["schemaRevisions"] = self.schema_revisions
        return result


class FormCheck:
    def __init__(self, check, rel, root, label, *, local_owner=None, source_fields=None):
        self.check, self.rel, self.root, self.label = check, rel, root, label
        self.local_owner = local_owner
        self.source_fields = set(source_fields or ())
        if local_owner and source_fields is None and check.base:
            original = check.base.load(object_path(*local_owner))
            if original:
                self.source_fields = field_names(original.root[0])
        # A changed form of an extension keeps a copy of the original in BaseForm.
        self.inherited = borrowed_items(root)
        self.borrowed = bool(self.inherited)
        self.items, self.attributes, self.commands = {}, {}, {}

    def add(self, severity, code, node, element, message):
        self.check.add(severity, code, self.rel, node, f"{self.label}: {element}", message)

    def run(self):
        root = self.root
        if not re.fullmatch(r"\d+\.\d+", root.get("version", "")):
            self.add("error", "structure", root, "Form", tr("Неверная версия формата \"{short}\".", {'short': format(short(root.get("version", "")))}))
            root.set("version", "2.20")
        sections = [s for s in root if s.tag in ("AutoCommandBar", "ChildItems")]
        direct = {item for section in sections for box in section.iter("ChildItems") for item in box}
        nodes = [n for section in sections for n in section.iter()
                 if n in direct or n.get("id") is not None and n.get("name") is not None]
        attributes = root.findall("Attributes/Attribute")
        commands = root.findall("Commands/Command")
        self.items = self.identify(nodes, direct)
        self.attributes = self.identify(attributes)
        self.commands = self.identify(commands)
        for attr in attributes:
            self.identify(attr.findall("Columns/Column"), inside=tr(" реквизита \"{get}\"", {'get': format(attr.get("name"))}))
        self.identify(root.findall("Parameters/Parameter"), numbered=False)
        main = [a for a in attributes if a.findtext("MainAttribute", "").strip() == "true"]
        if len(main) > 1:
            self.add("error", "main-attribute", main[1], self.name(main[1]), tr("Основной реквизит формы может быть только один."))
        self.references()
        fields = {}
        for node in nodes:
            self.data_paths(node, fields)
            if node.tag == "Button":
                self.button(node)
            source = node.find("AdditionSource/Item")
            if source is not None and text(source).casefold() not in self.items:
                self.add("error", "reference", source, self.name(node), tr("Нет элемента формы \"{short}\".", {'short': format(short(text(source)))}))
        for attr in attributes:
            self.saved_fields(attr, fields)
        self.handlers(nodes, commands)

    @staticmethod
    def name(node):
        return f'{node.tag} "{node.get("name", "")}"'

    def identify(self, nodes, named=None, numbered=True, inside=""):
        """Unique names and ids. Companions share the ids with the items they belong to."""
        names, companions, ids = {}, {}, {}
        # 1C loads a form with repeated names or identifiers of items, /CheckConfig is silent.
        repeated = "error" if named is None else "warning"
        for node in nodes:
            name, uid, label = node.get("name", ""), node.get("id"), self.name(node) + inside
            if not IDENTIFIER.fullmatch(name):
                if name or named is None or node in named:
                    self.add("error", "name", node, label, tr("Имя не задано или содержит недопустимые символы."))
            elif named is not None and node not in named:
                # 1C itself gives all additions of tables and their companions the names Addition and ContextMenu.
                companions.setdefault(name.casefold(), node)
            elif name.casefold() in names:
                # The platform itself repeats names in dumps of borrowed forms.
                self.add("warning" if self.borrowed else repeated, "duplicate-name", node, label,
                         tr("Имя уже занято: {name}.", {'name': format(self.name(names[name.casefold()]))}))
            else:
                names[name.casefold()] = node
            if not numbered:
                continue
            if not re.fullmatch(r"-?[0-9]+", uid or ""):
                self.add("error", "id", node, label, tr("Идентификатор id=\"{short}\" не задан или не число.", {'short': format(short(uid or ""))}))
            elif uid != "-1" and uid in ids:
                self.add(repeated, "duplicate-id", node, label, tr("id={uid} уже занят: {name}.", {'uid': format(uid), 'name': format(self.name(ids[uid]))}))
            else:
                ids[uid] = node
        return {**companions, **names}

    def references(self):
        for section in self.root:
            if section.tag == "BaseForm":
                continue
            for node, label in labelled(section, section.tag):
                if node.tag in ("Type", "TypeSet") or node.tag in FORM_REFERENCES:
                    self.check.value(node, self.rel, f"{self.label}: {label}")
                elif node.tag == "FunctionalOptions":
                    for item in node:
                        self.check.value(item, self.rel, f"{self.label}: {label}")

    def button(self, node):
        field = node.find("CommandName")
        content = text(field) if field is not None else ""
        parts = content.split(".")
        if content in ("", "0") and not self.borrowed:
            self.add("warning", "command", node, self.name(node), tr("У кнопки нет команды."))
        elif parts[:2] == ["Form", "Command"] and ".".join(parts[2:]).casefold() not in self.commands:
            self.add(self.check.missing, "command", field, self.name(node), tr("\"{short}\": в форме нет такой команды.", {'short': format(short(content))}))
        elif parts[:2] == ["Form", "Item"] and len(parts) > 2 and parts[2].casefold() not in self.items:
            self.add(self.check.missing, "command", field, self.name(node), tr("\"{short}\": в форме нет такого элемента.", {'short': format(short(content))}))

    def data_paths(self, node, fields):
        # Original items of a borrowed form may show attributes that the extension has not borrowed.
        if node in self.inherited:
            return
        for path in node:
            content = text(path) if path.tag.endswith("DataPath") else ""
            # A number instead of a name is a system field that Designer writes this way.
            if content and not re.fullmatch(r"\d+(?:/\d+:[0-9a-fA-F-]+)?", content):
                self.data_path(content, path, f"{self.name(node)}, {path.tag}", fields)

    @staticmethod
    def split(path):
        return re.sub(r"\[[^\]]*\]", "", path).lstrip("~").split(".")

    def data_path(self, content, node, label, fields):
        parts = self.split(content)
        for _ in range(10):
            # Some dumps keep the Russian names.
            if parts[0] not in ("Items", "Элементы"):
                break
            if len(parts) < 3 or parts[2] not in ("CurrentData", "ТекущиеДанные"):
                self.add("warning", "data-path", node, label, tr("\"{short}\": ожидается Items.Таблица.CurrentData.", {'short': format(short(content))}))
                return
            table = self.items.get(parts[1].casefold())
            if table is None or table.tag != "Table":
                self.add("error", "data-path", node, label, tr("\"{short}\": в форме нет таблицы \"{short2}\".", {'short': format(short(content)), 'short2': format(short(parts[1]))}))
                return
            source = table.findtext("DataPath", "").strip()
            if not source:
                return
            parts = self.split(source) + parts[3:]
        else:
            return
        if re.match(r"\d+/", content):
            self.add("warning", "data-path", node, label, tr("\"{short}\": ссылка на удалённый реквизит.", {'short': format(short(content))}))
            return
        attr = self.attributes.get(parts[0].casefold())
        if attr is None:
            self.add(self.check.missing, "data-path", node, label,
                     tr("\"{short}\": в форме нет реквизита \"{short2}\".", {'short': format(short(content)), 'short2': format(short(parts[0]))}))
        elif len(parts) > 1:
            if attr not in fields:
                fields[attr] = self.fields(attr)
            if fields[attr]:
                severity, *known = fields[attr]
                if lost := self.lost(attr, parts[1:], *known):
                    self.missing_field(severity, node, label, content, lost)

    def missing_field(self, severity, node, label, content, lost):
        if self.local_owner and self.check.base and ("CommonAttribute", lost.casefold()) in self.check.base.objects:
            message = tr('В форме заимствованного объекта недоступен общий реквизит по пути "{path}".',
                         {"path": short(content)})
        elif self.local_owner:
            message = tr('Для пути "{path}" сначала заимствуйте поле "{field}".',
                         {"path": short(content), "field": short(lost)})
        else:
            message = tr('"{short}": не найдено поле "{short2}".', {"short": short(content), "short2": short(lost)})
        self.add(severity, "data-path", node, label, message)

    def saved_fields(self, attr, fields):
        """1C refuses a form whose list of saved data has a field which the type does not have."""
        types = [t for t in attr.findall("Type/*") if not t.tag.endswith("Qualifiers")]
        # Values of these types have no parts.
        plain = types and all(text(t) in PRIMITIVES.values() for t in types)
        for node in attr.findall("Save/Field"):
            content = text(node)
            name, *parts = self.split(content)
            if not parts or name.casefold() != attr.get("name", "").casefold():
                continue
            severity, lost = "error", parts[0] if plain else None
            if not plain:
                if attr not in fields:
                    fields[attr] = self.fields(attr)
                if fields[attr]:
                    severity, *known = fields[attr]
                    # A borrowed object without the main configuration does not tell all its fields.
                    if severity == "error" or not attribute_source(attr):
                        lost = self.lost(attr, parts, *known)
            if lost:
                self.missing_field(severity, node, f"{self.name(attr)}, Save", content, lost)

    def fields(self, attr):
        """The severity of a missing field, names inside an attribute, columns of its tables and whether it may
        have properties of the platform. 1C refuses a form with a wrong path, so it is an error where all fields
        of an object are known."""
        types = [text(t) for t in attr.findall("Type/*")]
        if len(types) == 1 and types[0].endswith((":ValueTable", ":ValueTree")):
            return "warning", {c.get("name", "").casefold() for c in attr.findall("Columns/Column")}, {}, False
        source = attribute_source(attr)
        collection = False
        if self.local_owner and len(types) == 1:
            # A custom query can define aliases unrelated to fields of the borrowed owner.
            kind, name = self.local_owner
            datatype = types[0].split(":")[-1]
            if (datatype == f"{kind}RecordSet.{name}" or datatype == "DynamicList"
                    and attr.findtext("Settings/ManualQuery") != "true"
                    and attr.findtext("Settings/MainTable") == f"{kind}.{name}"):
                source = self.local_owner
                collection = True
        if not source or self.check.objects is None and source[0] not in EXTERNAL_FORMATS:
            return None
        kind, name = source
        if kind in EXTERNAL_FORMATS:
            rel = self.check.dump.external
        else:
            names = self.check.objects.get((kind, name.casefold()))
            rel = names and object_path(kind, names[0])
        tree = self.check.load(rel) if rel else None
        if tree is None or not len(tree.root):
            return None
        if collection:
            names = field_names(tree.root[0])
            if datatype == "DynamicList":
                columns, _, implicit = dynamic_list.columns(attr, tree.root[0], self.check.dump)
                names.update(key.casefold() for key in columns)
                names.update(implicit)
            return "error", names, {}, False, True
        members = tree.root[0].findall("ChildObjects/*")
        complete = True
        if self.check.extension and not self.local_owner:
            # An extension describes only what it has borrowed, the rest is in the main configuration.
            base = self.check.base
            names = base and base.objects.get((kind, name.casefold()))
            original = base.load(object_path(kind, names[0])) if names else None
            if original and len(original.root):
                members += original.root[0].findall("ChildObjects/*")
            else:
                adopted = tree.root[0].findtext("Properties/ObjectBelonging") == "Adopted"
                complete = base is not None and not adopted
        tables = defaultdict(set)
        for member in members:
            if member.tag == "TabularSection":
                tables[member_name(member).casefold()].update(
                    member_name(c).casefold() for c in member.findall("ChildObjects/Attribute"))
        return ("error" if complete else "warning", {member_name(m).casefold() for m in members if m.tag in FIELDS},
                tables, kind in ("Report", "DataProcessor", *EXTERNAL_FORMATS))

    def lost(self, attr, path, names, tables, own, collection=False):
        if collection:
            # 列表和记录集还有平台生成的列。只有源对象中确实存在的字段才需要借用。
            key = path[0].casefold()
            if key in names:
                return None
            if key in self.source_fields or self.check.base and ("CommonAttribute", key) in self.check.base.objects:
                return path[0]
            return None
        sources = () if self.local_owner else (self.check, self.check.base)
        common = [c.objects for c in sources if c and c.objects is not None]

        def known(name, group):
            # The footer of a table shows TotalСумма.
            keys = {name.casefold(), name.casefold().removeprefix("total")}
            return bool(keys & group or keys & STANDARD or own and name.isascii() and not keys & self.source_fields
                        or any(("CommonAttribute", key) in objects for objects in common for key in keys))

        if not known(path[0], names):
            return path[0]
        columns = tables.get(path[0].casefold())
        if columns is None or len(path) == 1:
            return None
        place = f"{attr.get('name')}.{path[0]}".casefold()
        extra = {c.get("name", "").casefold() for group in attr.findall("Columns/AdditionalColumns")
                 if group.get("table", "").casefold() == place for c in group.findall("Column")}
        return None if known(path[1], columns | extra) else path[1]

    def handlers(self, nodes, commands):
        module = self.rel[:-4] + "/Module.bsl"
        found = self.check.module(module, self.rel, self.label)
        assigned = ACTION.search(self.check.texts.get(module, ""))
        source = original(self.check.dump, self.rel) if self.borrowed else None
        owner, types, paths = form_types(self.root, source)
        events = {}
        for node in [self.root, *nodes]:
            label = "Form" if node is self.root else self.name(node)
            for event in node.findall("Events/Event"):
                # Own items have ordinary handlers even in a borrowed form.
                if node in self.inherited and not event.get("callType"):
                    continue
                key = event.get("name", "")
                kind = owner if node is self.root else table_source(node, types, paths)
                context = None
                if node.tag in CATALOG:
                    if (node.tag, kind) not in events:
                        events[node.tag, kind] = {d["event"]: d for d in definitions(self.root, node.tag, kind)}
                    known = events[node.tag, kind].get(key)
                    if known:
                        context = known["context"]
                    elif key not in CATALOG[node.tag] or node is not self.root or kind in EVENT_OWNERS:
                        self.add("warning", "event", event, label, tr("Событие \"{short}\" здесь неизвестно.", {'short': format(short(key))}))
                self.bound(event, found, context, tr("{label}, событие {key}", {'label': format(label), 'key': format(key)}))
        shown = {node.findtext("CommandName", "").strip().casefold() for node in nodes
                 if node.tag == "Button" and node.findtext("Visible", "").strip() != "false"}
        for command in commands:
            if "form.command." + command.get("name", "").casefold() not in shown:
                continue
            actions = [a for a in command.findall("Action") if a.get("callType") or command not in self.inherited]
            if command not in self.inherited and not any(text(a) for a in actions):
                if not assigned:
                    self.add("warning", "handler", command, self.name(command), tr("Команда есть на кнопке, но обработчик не задан."))
                continue
            for action in actions:
                self.bound(action, found, "НаКлиенте", self.name(command))

    def bound(self, node, found, context, label):
        if not text(node):
            self.add("error", "handler", node, label, tr("Не задано имя обработчика."))
        elif found is not None:
            self.check.handler(text(node), found, context, self.rel, node, f"{self.label}: {label}", tr("модуле формы"))


def check(dump, body):
    offset, limit = body.get("offset", 0), body.get("limit", 100)
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= PAGE:
        raise ValueError(f"Укажите offset от 0 и limit от 1 до {PAGE}")
    return inspect_object(Check(dump, ide=body.get("ide") is True), body.get("fqn"), offset, limit)


def inspect_object(run, fqn, offset=0, limit=None):
    if run.extension and (not run.ide or fqn == "Configuration"):
        warning = missing_language(run.dump).get("languageWarning")
        if warning:
            run.add("warning", "language", "Configuration.xml", None, tr("Основной язык"), warning["message"])
            if run.ide:
                run.findings[-1]["name"] = warning["name"]
        if run.ide:
            return run.result("extension", fqn, 0, len(run.findings))
    rel, kind, name, label = run.target(fqn)
    run.descriptor(rel, kind, name, label)
    if not run.dump.external and rel.count("/") == 1:
        run.siblings(rel, kind)
    project = "external" if run.dump.external else "extension" if run.extension else "configuration"
    return run.result(project, label, offset, limit or len(run.findings))


def scan(dump, targets, revision):
    # 配置索引只在本次请求的同一版本内复用，单个对象的 XML 和模块随检查结束释放。
    cache, previous = {}, None
    for fqn in targets:
        current = revision()
        if previous != current:
            cache.clear()
            previous = current
        try:
            yield inspect_object(Check(dump, ide=True, cache=cache), fqn)
        except (ValueError, OSError) as error:
            yield {"error": str(error)}
