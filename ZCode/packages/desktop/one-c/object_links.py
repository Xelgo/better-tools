"""Retarget Designer references without serializing XML or changing code and captions."""
import re
from functools import cache

import creation
from extension_forms import PLATFORM_STYLES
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
_LISTS = {"Content", "BasedOn", "Owners", "RegisterRecords", "FunctionalOptions", "Characteristics",
          "Documents", "References", "Use", "ChoiceList", "ChoiceParameters", "UserVisible", "UserEnabled",
          "AvailableTypes", "BaseCalculationTypes", "InputByString", "DefaultRoles"}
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
    def __init__(self, dump, files, owner):
        self.check = check = Check(dump)
        self.missing, self.blocked = set(), set()
        for rel, raw in files.items():
            if rel.endswith(".xml") and "/Ext/" not in rel:
                check.trees[rel] = Tree(raw)
        cfg = check.trees["Configuration.xml"].root[0]
        for item in cfg.findall("ChildObjects/*"):
            if item.text:
                check.objects[item.tag, item.text.casefold()] = [item.text]
        self.exists = cache(self._exists)
        self.nested = owner != "Configuration.xml"
        if not self.nested:
            # Only a new document can register a new register. Paste never edits existing documents.
            objects = [tree.root[0] for rel, tree in check.trees.items() if rel.count("/") == 1]
            recorded = {item.text for obj in objects if obj.tag == "Document"
                        for item in obj.findall("Properties/RegisterRecords/Item")}
            for obj in objects:
                if (obj.tag in ("AccumulationRegister", "AccountingRegister", "CalculationRegister")
                        or obj.findtext("Properties/WriteMode") == "RecorderSubordinate"):
                    name = obj.tag + "." + obj.findtext("Properties/Name")
                    if name not in recorded:
                        self.blocked.add(name + " — добавьте документ-регистратор")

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
        root = xml(raw)
        edits, required = {}, {}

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
            if len(stack) > 1 and (node.tag in ("Type", "TypeSet") or stack[-2][0].tag == "RegisteredDocuments"):
                parent, pos = stack[-2]
                required.setdefault((parent, pos), {})[key] = label
                edits[key] = b""
            else:
                self.blocked.add(label)

        def visit(node, path, stack):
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
            tags = ("Item",) if parent.tag == "RegisteredDocuments" else ("Type", "TypeSet")
            if not any(c.tag in tags and path not in removed for c, path in indexed(parent, pos)):
                if parent.tag == "CommandParameterType":
                    edits[pos] = b"<CommandParameterType/>"
                else:
                    self.blocked.update(removed.values())
        result = apply(raw, edits)
        if edits:
            xml(result)
        if self.nested and rel.endswith("/Ext/Form.xml") and root.tag == "Form":
            # A field path can look local while its second component belongs to the new owner.
            check = self.check
            check.trees[rel] = Tree(result)
            FormCheck(check, rel, check.trees[rel].root, rel).run()
            self.blocked.update(row["message"] for row in check.findings
                                if row["code"] == "data-path" and row["severity"] == "error")
        return result
