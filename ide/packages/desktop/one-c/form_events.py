"""Managed form event signatures for 1C 8.3.20 through 8.5, adapted from cc-1c-skills form-compile."""

# MIT License
#
# Copyright (c) 2025-2026 Nick Shirokov
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.


from language import tr
import json
import re
from pathlib import Path

# form_events.json is derived from form-compile, cc-1c-skills 5d658188.
CATALOG = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf8"))
DOCUMENT_ORDER = CATALOG.pop("documentOrder")


FORMATS = {"8.3.20": (2, 13), "8.3.23": (2, 16), "8.3.24": (2, 17), "8.5": (2, 21)}
UNBOUND_TABLE_EVENTS = {"OnChange", "DragCheck", "DragStart", "Drag", "DragEnd"}
CALL_TYPES = {"Before": "before", "After": "after", "Override": "instead"}
OWNER_KINDS = {
    "ExternalDataProcessorObject": "DataProcessor", "ExternalReportObject": "Report",
    "InformationRegisterRecordManager": "InformationRegisterRecord",
    "ConstantsSet": "Constants", "DynamicList": "List",
}


def form_types(root, source):
    """Only a verified original supplies missing attributes. It never supplies event handlers."""
    attrs = root.findall("Attributes/Attribute")
    table_paths = {}
    snapshot = root.find("BaseForm")
    if source is not None and snapshot is not None:
        if isinstance(source, tuple):
            source = source[1]
        if isinstance(source, bytes):
            from metadata import xml
            source = xml(source)
        # The platform omits DataPath when the form attribute was not adopted.
        baseline = {t.get("id"): t.get("name") for t in snapshot.iter("Table")
                    if t.get("id") and t.find("DataPath") is None}
        table_paths = {t.get("id"): t.findtext("DataPath", "") for t in source.iter("Table")
                       if t.get("name") and baseline.get(t.get("id")) == t.get("name")}
        own = {a.get("name", "").casefold() for a in attrs}
        attrs.extend(a for a in source.findall("Attributes/Attribute") if a.get("name", "").casefold() not in own)
    owner = ""
    types = {}
    for attr in attrs:
        kind = attr.findtext("Type/Type", "").strip().split(".")[0].split(":")[-1]
        types[attr.get("name", "").casefold()] = kind
        if not owner and attr.findtext("MainAttribute", "").strip().lower() in ("true", "1"):
            owner = OWNER_KINDS.get(kind, kind.removesuffix("Object"))
    return owner, types, table_paths


def owner_kind(root, source=None):
    return form_types(root, source)[0]


def target(root, ref):
    if not isinstance(ref, str) or not re.fullmatch(r"0(?:\.\d+)*", ref):
        raise ValueError(tr("Неверный адрес элемента"))
    item = root
    for part in ref.split(".")[1:]:
        if int(part) >= len(item) or item.tag in ("BaseForm", "Attributes", "Commands", "CommandInterface"):
            raise ValueError(tr("Элемент формы недоступен"))
        item = item[int(part)]
    if item.tag not in CATALOG or (item.tag == "Form" and item is not root):
        raise ValueError(tr("Для элемента нет обработчиков"))
    return item


def definitions(root, kind, owner):
    version = tuple(int(v) for v in root.get("version", "2.20").split("."))
    records = CATALOG[kind]
    names = list(records)
    if owner == "Document" and kind == "Form":
        names = list(dict.fromkeys(DOCUMENT_ORDER + names))
    for key in names:
        if key not in records:
            continue
        name, context, args, since, owners = records[key]
        if since and version < FORMATS[since]:
            continue
        if kind == "Table" and owner == "Unbound" and key not in UNBOUND_TABLE_EVENTS:
            continue
        if owners and owner not in owners.split(", "):
            continue
        row = dict(event=key, name=name, context=context, args=args)
        if isinstance(args, list):
            # 旧处理器保留原有参数，新过程使用当前版本的签名。
            variants = [params for platform, params in zip(args[::2], args[1::2]) if version >= FORMATS[platform]]
            row["args"] = variants[-1] if variants else args[1]
            row["alternatives"] = variants[:-1]
        yield row


def table_source(item, types, table_paths):
    if item.tag == "Table":
        path = item.findtext("DataPath", table_paths.get(item.get("id"), "")).split(".")[0].strip().casefold()
        if not path:
            return "Unbound"
        if types.get(path) == "DynamicList":
            return "DynamicList"
    return ""


def bindings(item):
    result = {}
    for event in item.findall("Events/Event"):
        name = event.get("name")
        if name:
            result.setdefault(name, []).append(dict(callType=CALL_TYPES.get(event.get("callType"), ""),
                                                    handler=event.text or ""))
    return result


def events_for(root, item, kind):
    by_event = bindings(item)
    result = []
    for row in definitions(root, item.tag, kind):
        current = by_event.get(row["event"], [])
        result.append(dict(row, handler=current[0]["handler"] if current else "", bindings=current))
    return result


def available(root, item=None, source=None):
    if item is None:
        item = root
    owner, types, paths = form_types(root, source)
    return events_for(root, item, owner if item is root else table_source(item, types, paths))


def describe_events(root, source=None):
    owner, attributes, paths = form_types(root, source)
    types, targets = {}, {}

    def visit(item, ref):
        if item.tag in ("BaseForm", "Attributes", "Commands", "CommandInterface"):
            return
        if item is not root and item.tag in CATALOG and item.get("name"):
            origin = table_source(item, attributes, paths)
            key = item.tag + (":" + origin if origin else "")
            if key not in types:
                types[key] = list(definitions(root, item.tag, origin))
            if types[key]:
                current = bindings(item)
                targets[ref] = dict(type=key, name=item.get("name"), bindings=current,
                                    handlers={name: rows[0]["handler"] for name, rows in current.items()})
        for index, child in enumerate(item):
            if len(child) or child.tag in CATALOG:
                visit(child, f"{ref}.{index}")
    visit(root, "0")
    result = dict(events=events_for(root, root, owner), eventTypes=types, eventTargets=targets, ownerKind=owner)
    # Основной реквизит нужен в модуле даже у формы без доступных путей привязки.
    for attr in root.findall("Attributes/Attribute"):
        if attr.findtext("MainAttribute", "").strip().lower() in ("true", "1"):
            result["mainAttribute"] = dict(name=attr.get("name", ""), types=[
                (t.text or "").strip() for t in attr.findall("Type/*") if t.tag in ("Type", "TypeSet", "TypeId")
            ])
            break
    return result
