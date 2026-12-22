"""Read-only field tree for object attributes of a linked adopted form."""

from collections import defaultdict
from xml.etree.ElementTree import ParseError

from data_types import attribute_source
from metadata import TYPE_NAMES, group, indexed, localized, node, object_path, type_summary, xml
from properties import _STANDARD_NAMES

MEMBERS = {"Attribute", "Dimension", "Resource", "TabularSection", "AddressingAttribute", "AccountingFlag",
           "ExtDimensionAccountingFlag"}
DEFAULTS = {
    "Catalog": ("Ref", "Code", "Description", "Owner", "Parent", "IsFolder", "DeletionMark", "Predefined",
                "PredefinedDataName"),
    "Document": ("Ref", "Number", "Date", "Posted", "DeletionMark"),
    "TabularSection": ("LineNumber",),
}


def standard_type(owner, props, key):
    if key in ("Ref", "Parent"):
        return TYPE_NAMES.get(owner.tag + "Ref", owner.tag) + "." + props.findtext("Name", "")
    if key == "Owner":
        return ", ".join(TYPE_NAMES.get(item.text.partition(".")[0] + "Ref", "") + "." + item.text.partition(".")[2]
                         for item in props.findall("Owners/Item") if item.text)
    if key in ("Code", "Number"):
        return "Число" if props.findtext(key + "Type") == "Number" else "Строка"
    if key in ("LineNumber", "Order", "PeriodAdjustment"):
        return "Число"
    if key in ("Description", "PredefinedDataName", "DataVersion"):
        return "Строка"
    if key in ("Date", "Period", "BegOfPeriod", "EndOfPeriod"):
        return "Дата"
    if key in ("Posted", "DeletionMark", "IsFolder", "Predefined", "Active", "Executed", "OffBalance", "TurnoversOnly"):
        return "Булево"
    return {"Recorder": "ДокументСсылка", "RecordType": "ВидДвиженияНакопления"}.get(key, "")


def standards(obj, owner):
    props = obj.find("Properties")
    if props is None:
        return []
    items = dict.fromkeys(DEFAULTS.get(obj.tag, ()))
    items.update({e.get("name"): e for e in props.findall("StandardAttributes/StandardAttribute") if e.get("name")})
    rows = []
    for key, item in items.items():
        if key in ("Parent", "IsFolder") and props.findtext("Hierarchical") != "true":
            continue
        if key == "IsFolder" and props.findtext("HierarchyType") == "HierarchyOfItems":
            continue
        if key == "Owner" and props.find("Owners/Item") is None:
            continue
        if key in ("Code", "Description", "Number", "LineNumber") and props.findtext(key + "Length") == "0":
            continue
        if key == "Period" and props.findtext("InformationRegisterPeriodicity") == "Nonperiodical":
            continue
        label = _STANDARD_NAMES.get(key, key)
        identifier = "".join(w[:1].upper() + w[1:] for w in label.split()).replace("ё", "е")
        rows.append(node(identifier, "StandardAttribute", standard=True, dataName=key, owner=owner,
                         ref="standard-" + key, synonym=(localized(item, "Synonym") if item is not None else "") or label,
                         dataType=standard_type(obj, props, key), length=props.findtext(key + "Length", ""),
                         required=item is not None and item.findtext("FillChecking") == "ShowError",
                         extensionOrigin="source", extensionChanged=False))
    return rows


def groups(base, extra, base_path, ext_path, base_ref="0.0", ext_ref="0.0"):
    by_kind = defaultdict(list)
    if base is not None:
        by_kind["StandardAttribute"] = standards(base, base_path)
    rows = [] if extra is None else list(indexed(extra, ext_ref, "ChildObjects"))
    linked = {n.findtext("Properties/ExtendedConfigurationObject", "").lower(): (n, ref) for n, ref in rows
              if n.tag in MEMBERS and n.findtext("Properties/ObjectBelonging") == "Adopted"}
    seen = set()

    def add(original, original_ref, adopted=None, adopted_ref=None):
        item = adopted if adopted is not None else original
        kind = item.tag
        props = item.find("Properties")
        name = props.findtext("Name", "")
        if not name or (kind, name.casefold()) in seen:
            return
        seen.add((kind, name.casefold()))
        source = original.find("Properties") if original is not None else None
        datatype = type_summary(props) or (type_summary(source) if source is not None else "")
        origin = "source" if adopted is None else "own" if original is None else "borrowed"
        changed = origin == "own" or (origin == "borrowed" and (
            datatype != type_summary(source) or adopted.find("InternalInfo/PropertyState") is not None))
        title = localized(props, "Synonym") or (localized(source, "Synonym") if source is not None else "")
        display = source if source is not None else props
        field = node(name, kind, dataType=datatype, synonym=title,
                     owner=ext_path if adopted is not None else base_path, ref=adopted_ref or original_ref,
                     extensionOrigin=origin, extensionChanged=changed,
                     required=display.findtext("FillChecking") == "ShowError",
                     length=display.findtext("Type/StringQualifiers/Length", ""),
                     digits=display.findtext("Type/NumberQualifiers/Digits", ""))
        if origin == "borrowed":
            changes = []
            if name != source.findtext("Name", ""):
                changes.append("Name")
            if title != localized(source, "Synonym"):
                changes.append("Title")
            if changed:
                changes.append("Type")
            field["changedProperties"] = changes
            field["extensionChanged"] = bool(changes)
        if kind == "TabularSection":
            parent = base if base is not None else extra
            prefix = TYPE_NAMES.get(parent.tag + "Object", parent.tag).removesuffix("Объект")
            field["dataType"] = prefix + "ТабличнаяЧасть." + parent.findtext("Properties/Name", "") + "." + name
            field["children"] = groups(original, adopted, base_path, ext_path, original_ref, adopted_ref)
            field["extensionChanged"] |= any(c["extensionChanged"] for g in field["children"] for c in g["children"])
        by_kind[kind].append(field)

    if base is not None:
        for n, ref in indexed(base, base_ref, "ChildObjects"):
            if n.tag not in MEMBERS:
                continue
            pair = linked.get(n.get("uuid", "").lower()) if n.get("uuid") else None
            add(n, ref, *(pair if pair and pair[0].tag == n.tag else ()))
    for n, ref in rows:
        if n.tag in MEMBERS and n.findtext("Properties/ObjectBelonging") != "Adopted":
            add(None, None, n, ref)
    return [group(kind, values) for kind, values in by_kind.items() if values]


def object_source(dump, base, kind, name):
    path = object_path(kind, name)
    original = xml(base.path(path))[0]
    if original.tag != kind or original.findtext("Properties/Name") != name:
        return None
    target = dump.path(path)
    extra = xml(target)[0] if target.is_file() else None
    if extra is not None and (extra.tag != kind or extra.findtext("Properties/ObjectBelonging") != "Adopted"
                              or extra.findtext("Properties/ExtendedConfigurationObject", "").lower()
                              != original.get("uuid", "").lower()):
        extra = None
    src = getattr(dump, "base_prefix", "") + path
    dst = getattr(dump, "project_prefix", "") + path
    return node(name, kind, path=dst if extra is not None else src, children=groups(original, extra, src, dst))


def annotate(dump, original, raw, doc):
    if original is None:
        return
    base, source = original
    objects = {}
    for data, nodes in ((source, doc.get("baseFormAttributes", [])), (raw, doc["nodes"])):
        fields = {item.get("name"): item for item in xml(data).findall("Attributes/Attribute")}
        for record in nodes:
            if record["kind"] != "Attribute" or record["parent"] != "0" or record["name"] not in fields:
                continue
            key = attribute_source(fields[record["name"]])
            if not key:
                continue
            if key not in objects:
                try:
                    objects[key] = object_source(dump, base, *key)
                except (OSError, ParseError, ValueError, IndexError):
                    objects[key] = None
            if objects[key] is not None:
                record["objectSource"] = objects[key]
