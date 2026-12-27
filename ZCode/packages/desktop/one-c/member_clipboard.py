"""Snapshots of Designer members between editor windows."""
from language import tr
from xml.sax.saxutils import escape
from uuid import uuid5

import clipboard_data
from designer_xml import namespaces
from data_types import GROUPS, adopted_types, description, read_types
from metadata import existing_name, indexed, object_path, type_summary, xml
from properties import _LABELS, _STANDARD_NAMES, _spans
from standard_attributes import DEFAULTS
from xml_schema import REGISTERS, SECTIONS, initial_xml

_OWNERS = SECTIONS | REGISTERS | {"Enum"}
_FIELDS = {"Attribute", "Dimension", "Resource"}


def check_owner(dump, rel, owner):
    if (dump.external or owner.tag not in _OWNERS
            or rel != object_path(owner.tag, existing_name(owner.findtext("Properties/Name")))):
        raise ValueError(tr("Выберите объект конфигурации или расширения"))


def copy_members(dump, rel, raw, refs):
    owner = xml(raw)[0]
    check_owner(dump, rel, owner)
    if not isinstance(refs, list) or not refs or not all(isinstance(r, str) for r in refs) or len(set(refs)) != len(refs):
        raise ValueError(tr("Выберите элементы одного объекта"))
    members = {ref: el for el, ref in indexed(owner, "0.0", "ChildObjects")}
    tables = {}
    for ref, el in list(members.items()):
        if el.tag == "TabularSection":
            for col, r in indexed(el, ref, "ChildObjects"):
                members[r] = col
                tables[r] = el.findtext("Properties/Name")
    if set(refs) - members.keys():
        raise ValueError(tr("Состав объекта изменился. Повторите копирование."))
    spans = _spans(raw, {p for ref, el in members.items() for _, p in indexed(el, ref, "Properties")}, whole=True)
    lines = []
    errors = []

    def capture(el, ref, column=False):
        kind = el.tag
        if kind not in (_FIELDS | {"TabularSection", "EnumValue"}) or column and kind != "Attribute":
            raise ValueError(tr("Этот элемент нельзя скопировать"))
        props = el.find("Properties")
        name = existing_name(props.findtext("Name"))
        record = dict(kind=kind, name=name, values={
            field.tag: raw[slice(*spans[key])].decode() for field, key in indexed(el, ref, "Properties")
            if field.tag not in ("Name", "ObjectBelonging", "ExtendedConfigurationObject", "Type")
        })
        summary = type_summary(props)
        lines.append(("\t" if column else "") + name + (" — " + summary if summary else ""))
        if kind == "TabularSection":
            record["columns"] = [capture(c, r, True) for c, r in indexed(el, ref, "ChildObjects")]
        elif kind in _FIELDS:
            field = props.find("Type")
            types = None
            if field is not None:
                types = adopted_types(el, field) if props.findtext("ObjectBelonging") == "Adopted" else read_types(field)
            if not types:
                label = tables[ref] + "." + name if ref in tables else name
                errors.append(label + " — " + (summary or tr("тип не указан")))
                return record
            for entry in types:
                entry.pop("mode", None)
            record["types"] = types
        return record

    items = []
    for ref in refs:
        record = capture(members[ref], ref)
        record["owner"] = owner.tag + "." + owner.findtext("Properties/Name")
        record["table"] = tables.get(ref)
        items.append(dict(kind=record["kind"], paste=clipboard_data.pack("member", record)))
    if errors:
        raise ValueError(tr("Не удалось прочитать типы полей. Снимите с них выделение: {join}", {'join': (", ".join(errors))}))
    return dict(items=items, text="\n".join(lines))


def _validate(record, column=False):
    kind = record["kind"]
    if kind not in (_FIELDS | {"TabularSection", "EnumValue"}) or column and kind != "Attribute":
        raise ValueError(tr(clipboard_data.INVALID))
    existing_name(record["name"])
    if not column:
        group, _, name = record["owner"].partition(".")
        if group not in _OWNERS:
            raise ValueError(tr(clipboard_data.INVALID))
        existing_name(name)
        if record["table"] is not None:
            existing_name(record["table"])
    if kind == "TabularSection":
        for child in record["columns"]:
            _validate(child, True)
    elif kind in _FIELDS:
        for entry in record["types"]:
            if "reference" in entry:
                existing_name(entry["reference"])
    attrs = namespaces("app cfg v8 v8ui xr xs xsi style sys web win pal", "2.21")
    for key, fragment in record["values"].items():
        item = clipboard_data.checked_xml(f"<Properties{attrs}>{fragment}</Properties>".encode())
        if len(item) != 1 or item[0].tag != key or key in ("Name", "ObjectBelonging", "ExtendedConfigurationObject", "Type"):
            raise ValueError(tr(clipboard_data.INVALID))


def unpack(spec, owner):
    if set(spec) != {"paste", "kind", "parent", "token"} or not spec["token"]:
        raise ValueError(tr("Данные буфера изменились. Скопируйте элементы заново."))
    source = clipboard_data.unpack("member", spec["paste"])
    _validate(source)
    if source["kind"] != spec["kind"] and not (
            source["kind"] == "Attribute" and owner.tag in REGISTERS and spec["kind"] in ("Dimension", "Resource")):
        raise ValueError(tr("В эту группу нельзя вставить выбранный элемент"))
    return source


def base_names(dump, rel, owner, parent):
    if parent.findtext("Properties/ObjectBelonging") != "Adopted":
        return set()
    from extension_borrow import verify_adoption
    base = getattr(dump, "base_dump", None)
    if not base:
        raise ValueError(tr("Свяжите расширение с основной конфигурацией"))
    original = xml(base.path(rel))[0]
    verify_adoption(owner, original)
    if owner is not parent:
        original = next((t for t in original.findall("ChildObjects/TabularSection")
                         if t.findtext("Properties/Name") == parent.findtext("Properties/Name")), None)
        if original is None:
            raise ValueError(tr("В основной конфигурации нет такой табличной части"))
        verify_adoption(parent, original)
    return {e.findtext("Properties/Name", "").casefold() for e in original.findall("ChildObjects/*")}


def standard_names(kind):
    keys = set(DEFAULTS.get(kind, ()))
    if kind == "TabularSection":
        keys.add("Ref")
    names = {key.casefold() for key in keys}
    names.update(_STANDARD_NAMES[key].casefold().replace("ё", "е").replace(" ", "").replace("-", "") for key in keys)
    if "SentNo" in keys:
        # The labels of these two are longer than their names.
        names.update(("номеротправленного", "номерпринятого"))
    return names


def free_name(name, children, reserved):
    used = reserved | {e.findtext("Properties/Name", "").casefold() for e in children}
    result, number = existing_name(name), 0
    while result.casefold() in used:
        number += 1
        result = name[:80 - len(str(number))] + str(number)
    return result


def field_type(source, kind, cfg, owner, dump):
    for entry in source["types"]:
        ref = entry.get("reference")
        if ref and not any(e.text == ref for e in cfg.findall("ChildObjects/" + GROUPS[entry["type"]])):
            raise ValueError(tr("В проекте нет типа {value}.{ref}", {'value': format(entry["type"]), 'ref': format(ref)}))
        if kind == "Dimension":
            if entry.get("length") == 0:
                raise ValueError(tr("Строка неограниченной длины не может быть измерением"))
            if entry["type"] == "ValueStorage":
                raise ValueError(tr("Хранилище значения не может быть измерением"))
    return description(source, cfg, kind == "Resource" and owner.tag != "InformationRegister", dump=dump)


def render(source, kind, name, uid, owner, cfg, dump, version, in_section, internal, errors, prefix=""):
    values = source["values"]
    info = kids = type_xml = ""
    if kind in _FIELDS:
        try:
            type_xml = field_type(source, kind, cfg, owner, dump)
        except ValueError as exc:
            errors.append(f"{prefix}{name} — {exc}")
    if kind == "TabularSection":
        info = internal(owner.tag, owner.findtext("Properties/Name") + "." + name, True, seed=uid)
        columns = []
        used = standard_names(kind)
        for column in source["columns"]:
            key = free_name(column["name"], (), used)
            used.add(key.casefold())
            columns.append(render(column, "Attribute", key, uuid5(uid, key), owner, cfg, dump, version, True,
                                  internal, errors, name + "."))
        kids = "<ChildObjects>" + "".join(columns) + "</ChildObjects>"
    props = f"<Name>{name}</Name>" + values.get("Synonym", "<Synonym/>") + values.get("Comment", "<Comment/>")
    props += initial_xml(kind, name, owner.tag, version=version, in_section=in_section, type_xml=type_xml,
                         copied=values)
    if kind == "TabularSection":
        props += values.get("StandardAttributes", "")
    return f'<{kind} uuid="{uid}">{info}<Properties>{props}</Properties>{kids}</{kind}>'


def resolve_links(raw, dump, cfg, owner, pastes, cleared):
    """Resolve after all additions, including later fields of the same paste."""
    target = owner.tag + "." + owner.findtext("Properties/Name")
    resets, paths = {}, {}

    exists = clipboard_data.link_checker(dump, cfg, owner)

    def resolve(value, source, table):
        parts = value.split(".")
        if len(parts) < 2 or not all(part.isidentifier() for part in parts):
            return None
        key, tail = ".".join(parts[:2]), ".".join(parts[2:])
        if key == source["owner"]:
            key = target
            old = source["name"] if source["kind"] == "TabularSection" else source["table"]
            if old and parts[2:4] == ["TabularSection", old]:
                tail = (f"TabularSection.{table}." if table else "") + ".".join(parts[4:])
        result = key + "." + tail if tail else key
        return result if exists(result) else None

    def check(field, ref, source, table, token):
        label = (table + "." if table else "") + field.findtext("Properties/Name")
        for prop, key in indexed(field, ref, "Properties"):
            if prop.tag == "Indexing" and owner.tag == "AccumulationRegister" and prop.text == "IndexWithAdditionalOrder":
                resets[key] = "<Indexing>DontIndex</Indexing>"
            elif prop.tag in ("ChoiceParameterLinks", "LinkByType", "ChoiceForm", "FillValue", "ChoiceParameters"):
                changes = {}
                for node, path in references(prop, key):
                    value = (node.text or "").strip()
                    if not value:
                        continue
                    result = resolve(value, source, table)
                    if result is None:
                        resets[key] = '<FillValue xsi:nil="true"/>' if prop.tag == "FillValue" else f"<{prop.tag}/>"
                        break
                    if result != value:
                        changes[path] = escape(result)
                else:
                    paths.update(changes)
            if key in resets and cleared is not None:
                cleared.setdefault(token, []).append(tr("{value} у {label}", {'value': tr(_LABELS[prop.tag]), 'label': label}))

    for source, parent, entry, ref, token in pastes:
        if entry.tag == "TabularSection":
            for col, path in indexed(entry, ref, "ChildObjects"):
                check(col, path, source, entry.findtext("Properties/Name"), token)
        else:
            check(entry, ref, source, parent.findtext("Properties/Name") if parent is not owner else None, token)
    edits = []
    for values, whole in ((resets, True), (paths, False)):
        if values:
            for key, (start, end, *_) in _spans(raw, values, whole=whole).items():
                edits.append((start, end, values[key].encode()))
    for start, end, value in sorted(edits, reverse=True):
        raw = raw[:start] + value + raw[end:]
    return raw


def references(node, path):
    if node.tag in ("DataPath", "ChoiceForm") or node.get("{http://www.w3.org/2001/XMLSchema-instance}type") in (
            "xr:DesignTimeRef", "xr:MDObjectRef"):
        yield node, path
    for child, ref in indexed(node, path):
        yield from references(child, ref)
