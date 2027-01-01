"""Retarget Designer references without serializing XML or changing code and captions."""
import re
from functools import cache

import creation
from data_types import attribute_source
from extension_forms import PLATFORM_STYLES
from language import tr, using
from member_clipboard import free_name
from metadata import indexed, xml
from xml.sax.saxutils import escape
from object_check import Check, FormCheck, Tree, TYPE_OWNERS
from object_kinds import GENERAL, KINDS, object_path
from properties import _spans

_TYPES = {**TYPE_OWNERS, **{key: key for key in KINDS.keys() | GENERAL}, "RecalculationsManager": "CalculationRegister"}
for group, (prefix, suffixes) in creation.NESTED_TYPES.items():
    for suffix in suffixes.split():
        _TYPES[prefix + suffix] = ("CalculationRegister" if group == "Recalculation" else
                                   "IntegrationService" if group == "IntegrationServiceChannel" else "ExternalDataSource")
_TYPES["ExternalDataSourceCubeDimensionsTablesManager"] = "ExternalDataSource"
for role in creation.GENERATED["ChartOfCalculationTypes"].split():
    if role.endswith(("CalculationTypes", "CalculationTypesRow")):
        _TYPES[role] = "ChartOfCalculationTypes"
_TEXT = {"Comment", "content", "Name", "Description", "QueryText", "query", "Text", "Expression", "Title"}
_LISTS = {"Content", "BasedOn", "RegisterRecords", "Owners", "FunctionalOptions", "Characteristics", "AvailableTypes",
          "Use", "ChoiceList", "ChoiceParameters", "UserVisible", "UserEnabled", "InputByString", "DefaultRoles"}
_REQUIRED = {("DocumentJournal", "RegisteredDocuments"), ("FunctionalOptionsParameter", "Use"),
             ("ChartOfCalculationTypes", "BaseCalculationTypes"), ("Sequence", "Documents")}
_PUBLICATION = {"HTTPService": ("RootURL", "", tr.mark("Корневой URL")),
                "WebService": ("DescriptorFileName", ".1cws", tr.mark("Файл публикации"))}
_OPTIONAL = {"ChoiceForm", "ChoiceParameterLinks", "LinkByType", "TypeLink", "FillValue", "UnfilledParentValue",
             "Numerator", "CommandName", "AuxiliaryForm", "DefaultForm", "CharacteristicExtValues"}
_REF = re.compile(r"(?:(\w+):)?(\w+)\.(\w+)((?:\.\w+)*)")
_XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
_ATTRS = {"name": "name", "ref": "ref", "from": "from", "xsi:type": _XSI_TYPE}
_ATTRIBUTE = re.compile(r"""(\s(?:%s)\s*=\s*["'])([\w.:]+)(["'])""" % "|".join(_ATTRS))


def link_text(node):
    if len(node) or node.tag in _TEXT:
        return ""
    # A choice link's DataPath is also an xs:string, but names a metadata field.
    if node.tag in ("Value", "value", "FillValue", "UnfilledParentValue") and node.get(_XSI_TYPE) == "xs:string":
        return ""
    return (node.text or "").strip()


def reference(value):
    match = _REF.fullmatch(value)
    if match and match[2] in _TYPES:
        return _TYPES[match[2]], match[3], match[4]
    if value.startswith("style:") and value[6:].isidentifier() and value[6:] not in PLATFORM_STYLES:
        return "StyleItem", value[6:], ""
    return None


def rename(raw, names, parts):
    """Both ends of a link may belong to the same selection."""
    def update(value):
        ref = reference(value)
        if not ref:
            return value
        kind, name, tail = ref
        new = names.get((kind, name.casefold()), name)
        suffix = tail.split(".")
        if len(suffix) >= 3:
            suffix[2] = parts.get((kind, name.casefold(), suffix[1], suffix[2].casefold()), suffix[2])
        return value[:len(value) - len(name) - len(tail)] + new + ".".join(suffix)

    return rewrite(raw, update)


def rewrite(raw, update):
    def change(match):
        return match[1] + update(match[2]) + match[3]

    # Only metadata leaves and attributes. A caption can itself be "Catalog.Name".
    raw = re.sub(r"<[\w:.-]+\s+[^<>]+>", lambda tag: _ATTRIBUTE.sub(change, tag[0]), raw.decode()).encode()
    edits = {}

    def visit(node, path):
        if value := link_text(node):
            new = update(value)
            if new != value:
                edits[path] = escape(new).encode()
        for child, key in indexed(node, path):
            visit(child, key)

    visit(xml(raw), "0")
    return apply(raw, edits, whole=False)


def apply(raw, edits, whole=True):
    if not edits:
        return raw
    spans = _spans(raw, edits, whole=whole)
    result, end = [], 0
    for ref, (start, stop, *_) in sorted(spans.items(), key=lambda item: item[1][0]):
        if start >= end:
            result.extend((raw[end:start], edits[ref]))
            end = stop
    return b"".join([*result, raw[end:]])


class Links:
    def __init__(self, dump, files, owner, sources, source_fields=None, duplicate=False):
        self.check = check = Check(dump)
        self.source_fields = source_fields
        self.missing, self.blocked = set(), set()
        self.removed_columns, self.journal_edits = [], {}
        for rel, raw in files.items():
            if rel.endswith(".xml") and "/Ext/" not in rel:
                check.trees[rel] = Tree(raw)
        cfg = check.trees["Configuration.xml"].root[0]
        for item in cfg.findall("ChildObjects/*"):
            if item.text:
                check.objects[item.tag, item.text.casefold()] = [item.text]
        self.exists = cache(self._exists)
        self.nested = owner != "Configuration.xml"
        self.adopted = None
        parent = check.trees[owner].root[0]
        if self.nested and parent.findtext("Properties/ObjectBelonging") == "Adopted":
            self.adopted = parent.tag, parent.findtext("Properties/Name")
        self.service_edits = {}
        self.publication = ""
        self.ownerless = set()
        if not self.nested:
            # Only a new document can register a new register. Paste never edits existing documents.
            objects = {rel: tree.root[0] for rel, tree in check.trees.items() if rel.count("/") == 1}
            for kind in _PUBLICATION:
                services = {rel: obj for rel, obj in objects.items() if obj.tag == kind}
                if services:
                    self.services(kind, services, sources, duplicate)
            recorded = {link_text(item).casefold() for obj in objects.values() if obj.tag == "Document"
                        for item in obj.findall("Properties/RegisterRecords/Item")}
            for rel, obj in objects.items():
                if obj.tag == "DocumentJournal":
                    self.journal(rel, obj)
                if obj.tag == "Catalog":
                    owners = obj.findall("Properties/Owners/Item")
                    if owners and not any(self.exists(*ref) for item in owners if (ref := reference(link_text(item)))):
                        self.ownerless.add(obj.findtext("Properties/Name"))
                if (obj.tag in ("AccumulationRegister", "AccountingRegister", "CalculationRegister")
                        or obj.findtext("Properties/WriteMode") == "RecorderSubordinate"):
                    name = obj.findtext("Properties/Name")
                    if (obj.tag + "." + name).casefold() not in recorded:
                        self.blocked.add(tr('Скопируйте регистр "{name}" вместе с документом, который делает по нему движения.',
                                            {"name": sources[rel]}))

    def services(self, kind, services, sources, duplicate):
        # The main configuration and its extensions publish services together.
        prop, suffix, label = _PUBLICATION[kind]
        used = set()
        for check in (self.check, self.check.base):
            if not check:
                continue
            for (tag, _), names in check.objects.items():
                if tag != kind:
                    continue
                path = object_path(tag, names[0])
                if check is self.check and path in services:
                    continue
                if tree := check.load(path):
                    used.add(tree.root.findtext(f"{kind}/Properties/{prop}", "").casefold())
        for rel, obj in services.items():
            field = obj.find("Properties/" + prop)
            if field is None or not field.text:
                continue
            value = field.text
            if value.casefold() in used and (duplicate or value == sources[rel] + suffix):
                name = obj.findtext("Properties/Name")
                if duplicate:
                    # 原服务仍占用手填的地址，副本的默认地址也可能已被其他服务使用。
                    name = free_name(name, (), {v.removesuffix(suffix) for v in used if v.endswith(suffix)})
                    # Keep the original text in the preview digest until the response is ready.
                    with using("ru"):
                        self.publication = tr.shared('{label} "{address}"',
                                                     {"label": tr.shared(label), "address": name + suffix})
                value = name + suffix
                self.service_edits[rel] = {self.check.trees[rel].address(field): value.encode()}
            if value.casefold() in used:
                self.blocked.add(tr('{kind} "{name}". {label} "{value}" уже используется.',
                                    {"kind": tr(KINDS[kind]), "name": sources[rel], "label": tr(label), "value": value}))
            used.add(value.casefold())

    def check_owner(self, rel, form):
        # 1C 允许清空所有者列表，但失去最后一个所有者后无法加载使用 Owner 的表单。
        attrs = {}
        for attr in form.findall("Attributes/Attribute"):
            source = attribute_source(attr)
            if not source and attr.findtext("Settings/ManualQuery") != "true":
                source = attr.findtext("Settings/MainTable", "").split(".")
            if source and len(source) == 2 and source[0] == "Catalog" and source[1] in self.ownerless:
                attrs[attr.get("name", "").casefold()] = source[1]
        for node in form.iter():
            if node.text and (node.tag.endswith("DataPath") or node.tag == "Field"):
                parts = FormCheck.split(node.text.strip())
                if len(parts) > 1 and parts[0].casefold() in attrs and parts[1].casefold() in ("owner", "владелец"):
                    catalog = attrs[parts[0].casefold()]
                    self.blocked.add(tr('Форма "{form}" использует путь "{path}". '
                                        'Скопируйте хотя бы одного владельца справочника "{catalog}".',
                                        {"form": rel.split("/")[-3], "path": node.text, "catalog": catalog}))

    def journal(self, rel, obj):
        """Prune the staged tree first so other objects cannot retain links to a removed column."""
        tree = self.check.trees[rel]
        edits = self.journal_edits[rel] = {}
        name = obj.findtext("Properties/Name")
        docs = {link_text(n).casefold() for n in obj.findall("Properties/RegisteredDocuments/Item")}
        if not any(docs):
            self.blocked.add(tr('Укажите документы журнала "{name}".', {"name": name}))
        for column in obj.findall("ChildObjects/Column"):
            label = name + "." + column.findtext("Properties/Name")
            items = column.findall("Properties/References/Item")
            if not items:
                self.blocked.add(tr('Укажите ссылки графы "{label}".', {"label": label}))
                continue
            for item in items:
                value = link_text(item)
                ref = reference(value)
                if ref and ".".join(ref[:2]).casefold() in docs and self.exists(*ref):
                    continue
                self.missing.add(value or label)
                edits[tree.address(item)] = b""
            if all(tree.address(n) in edits for n in items):
                self.removed_columns.append(label)
                edits[tree.address(column)] = b""
                obj.find("ChildObjects").remove(column)

    def _exists(self, kind, name, tail):
        check = self.check
        known = check.objects.get((kind, name.casefold()))
        if not known:
            return False
        rel = object_path(kind, known[0])
        if rel not in check.trees and not check.exists(rel):
            return False
        if not tail:
            return True
        parts = tail[1:].split(".")
        if len(parts) == 2 and parts[0] in ("Form", "Template"):
            child = rel[:-4] + "/" + object_path(*parts)
            if child not in check.trees and not check.exists(child):
                return False
        return check.lost(kind, name, parts) is None

    def clean(self, rel, raw):
        if rel in self.service_edits:
            raw = apply(raw, self.service_edits[rel], whole=False)
        root = xml(raw)
        edits, required = self.journal_edits.get(rel, {}), {}

        def missing(value, stack):
            ref = reference(value)
            if not ref or self.exists(*ref):
                return
            node, key = stack[-1]
            label = value.removeprefix("cfg:")
            self.missing.add(label)
            if root.tag == "Form" and value.startswith("style:") and node.tag.endswith(("Color", "Font", "Border")):
                edits[key] = b""
                return
            for i in reversed(range(len(stack))):
                prop, path = stack[i]
                tag = prop.tag
                if tag == "Item" and i >= 2 and stack[i - 2][0].tag == "CommandInterface":
                    edits[path] = b""
                    return
                if i >= 2 and i + 1 < len(stack) and (stack[i - 2][0].tag, tag) in _REQUIRED:
                    entry = stack[i + 1][1]
                    required.setdefault((prop, path), {})[entry] = label
                    edits[entry] = b""
                    return
                if tag in _LISTS and i + 1 < len(stack):
                    edits[stack[i + 1][1]] = b""
                    return
                if tag.endswith("Picture") or tag in _OPTIONAL or tag.startswith(("Default", "Auxiliary")) and tag.endswith("Form"):
                    if tag in ("FillValue", "UnfilledParentValue"):
                        edits[path] = f'<{tag} xsi:nil="true"/>'.encode()
                    elif tag == "CommandName" and root.tag == "Form":
                        edits[path] = b"<CommandName>0</CommandName>"
                    elif root.tag == "Form":
                        edits[path] = b""
                    else:
                        edits[path] = f"<{tag}/>".encode()
                    return
                if tag == "object" and root.tag == "Rights" or tag == "Item" and root.tag == "ExchangePlanContent":
                    edits[path] = b""
                    return
            if len(stack) > 1 and node.tag in ("Type", "TypeSet"):
                parent, pos = stack[-2]
                required.setdefault((parent, pos), {})[key] = label
                edits[key] = b""
            else:
                self.blocked.add(label)

        def visit(node, path, stack):
            if path in edits:
                return
            stack.append((node, path))
            if value := link_text(node):
                missing(value, stack)
            for key in _ATTRS.values():
                if node.get(key) and node.tag != "GeneratedType":
                    missing(node.get(key), stack)
            for child, key in indexed(node, path):
                visit(child, key, stack)
            stack.pop()

        visit(root, "0", [])
        for (parent, pos), removed in required.items():
            if not any(c.tag in ("Item", "Object", "Type", "TypeSet") and link_text(c) and path not in removed
                       for c, path in indexed(parent, pos)):
                if parent.tag == "CommandParameterType":
                    edits[pos] = b"<CommandParameterType/>"
                else:
                    self.blocked.update(removed.values())
        result = apply(raw, edits)
        if edits:
            xml(result)
        if self.ownerless and rel.endswith("/Ext/Form.xml") and root.tag == "Form":
            self.check_owner(rel, root)
        if self.nested and rel.endswith("/Ext/Form.xml") and root.tag == "Form":
            # A field path can look local while its second component belongs to the new owner.
            check = self.check
            check.trees[rel] = Tree(result)
            FormCheck(check, rel, check.trees[rel].root, rel, local_owner=self.adopted,
                      source_fields=self.source_fields).run()
            self.blocked.update(row["message"] for row in check.findings
                                if row["code"] == "data-path" and row["severity"] == "error")
        return result
