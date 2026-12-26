"""Dynamic list settings in managed forms. Edit scalar children, never reserialize ListSettings."""

import re
from xml.sax.saxutils import escape

import creation
import extension_forms
from extension_fields import standards
from metadata import NAME, TYPE_NAMES, localized, type_summary
from properties import _spans
from standard_attributes import DEFAULTS

ORDER = ("ManualQuery", "DynamicDataRead", "QueryText", "Field", "CalculatedField", "Parameter", "KeyType", "KeyField",
         "MainTable", "AutoSaveUserSettings", "GetInvisibleFieldPresentations", "ListSettings")
KEYS = {"", "RowNumber", "FieldValue", "RowKey"}
TABLES = {kind.casefold(): kind for kind in DEFAULTS if kind != "TabularSection"}
for kind in tuple(TABLES.values()):
    label = TYPE_NAMES.get(kind + "Ref") or TYPE_NAMES.get(kind + "RecordSet")
    if label:
        TABLES[label.removesuffix("Ссылка").removesuffix("НаборЗаписей").replace("ё", "е").casefold()] = kind
TABLES["журналдокументов"] = "DocumentJournal"


def settings(attr):
    return dict(manual=attr.findtext("Settings/ManualQuery") == "true",
                read=attr.findtext("Settings/DynamicDataRead") != "false",
                query=attr.findtext("Settings/QueryText", ""), table=attr.findtext("Settings/MainTable", ""),
                keyType=attr.findtext("Settings/KeyType", ""), keys=[e.text or "" for e in attr.findall("Settings/KeyField")])


def source(dump, table):
    kind, _, name = table.partition(".")
    if not dump or kind not in TABLES.values() or not NAME.fullmatch(name):
        return None
    if getattr(dump, "base_dump", None):
        dump = extension_forms.Objects(dump, dump.base_dump)
    obj = dump.preview_object(name, kind)
    if obj is not None and obj.findtext("Properties/Name") == name:
        return obj
    return None


def values(spec, old, dump):
    if (not isinstance(spec, dict) or spec.keys() != old.keys()
            or not all(isinstance(spec[k], type(v)) for k, v in old.items())):
        raise ValueError("Проверьте настройки динамического списка")
    table, query = spec["table"], spec["query"].replace("\r\n", "\n").replace("\r", "\n")
    if table and table != old["table"] and source(dump, table) is None:
        raise ValueError("Основная таблица не найдена в конфигурации")
    if not table and not spec["manual"]:
        raise ValueError("Выберите основную таблицу")
    if not spec["manual"] and (old["manual"] or query != old["query"]):
        query = ""
    if spec["manual"] and not query.strip():
        raise ValueError("Введите текст запроса")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", query):
        raise ValueError("Недопустимый символ в тексте запроса")
    key, fields = spec["keyType"], spec["keys"]
    if (key not in KEYS or any(not isinstance(f, str) or not NAME.fullmatch(f) for f in fields)
            or len({f.casefold() for f in fields}) != len(fields)
            or table and (key or fields) or key == "RowNumber" and fields):
        raise ValueError("Проверьте тип и поля ключа")
    if key == "FieldValue" and len(fields) != 1:
        raise ValueError("Для ключа по значению выберите одно поле")
    if key == "RowKey" and not fields:
        raise ValueError("Укажите поля ключа строки")
    return dict(ManualQuery=[str(spec["manual"]).lower()], DynamicDataRead=[str(spec["read"]).lower()],
                QueryText=[query] if query else [], MainTable=[table] if table else [],
                KeyType=[key] if key else [], KeyField=fields)


def update(raw, root, node, spec, dump):
    attr = root
    for index in node["id"].split(".")[1:]:
        attr = attr[int(index)]
    types = [e.text for e in attr.findall("Type/*") if e.tag in ("Type", "TypeSet", "TypeId")]
    box = attr.find("Settings")
    if (len(types) != 1 or (types[0] or "").split(":")[-1] != "DynamicList" or len(attr.findall("Settings")) > 1
            or box is not None and box.get("{http://www.w3.org/2001/XMLSchema-instance}type", "DynamicList").split(":")[-1] != "DynamicList"):
        raise ValueError("Выберите реквизит типа ДинамическийСписок")
    parts = values(spec, settings(attr), dump)
    if box is None:
        body = "".join(f"<{tag}>{escape(v)}</{tag}>" for tag in ORDER for v in parts.get(tag, ()))
        content = ('<Settings xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:type="DynamicList">'
                   + body + "<ListSettings/></Settings>")
        return creation.insert(raw, node["id"], creation.formatted(content, 3), container="Attribute", preserve_lf=True)

    # Insert from the end. The positions of earlier children remain valid even if several keys disappear.
    ref = node["id"] + "." + str(list(attr).index(box))
    tags = [e.tag for e in box]
    for tag in reversed(ORDER):
        if tag not in parts:
            continue
        found = box.findall(tag)
        if [e.text or "" for e in found] == parts[tag]:
            continue
        if any(len(e) or e.attrib for e in found) or len(found) > 1 and tag != "KeyField":
            raise ValueError("Сложное свойство списка доступно только для чтения")
        if found:
            index = tags.index(tag)
            if tag == "QueryText" and parts[tag]:
                path = f"{ref}.{index}"
                start, end, left, right = _spans(raw, {path})[path]
                raw = raw[:start] + left + escape(parts[tag][0]).encode() + right + raw[end:]
                continue
            refs = {f"{ref}.{i}" for i, key in enumerate(tags) if key == tag}
            for start, end in sorted(_spans(raw, refs, whole=True).values(), reverse=True):
                raw = raw[:start].rstrip() + raw[end:]
            tags = [key for key in tags if key != tag]
        else:
            later = ORDER[ORDER.index(tag) + 1:]
            index = next((i for i, key in enumerate(tags) if key in later), len(tags))
        if parts[tag]:
            text = "\n\t\t\t\t".join(f"<{tag}>{escape(v)}</{tag}>" for v in parts[tag])
            raw = creation.insert(raw, ref, text, index if index < len(tags) else None, container="Settings",
                                  preserve_lf=tag == "QueryText")
            tags[index:index] = [tag] * len(parts[tag])
    return raw


def projection(query):
    """Read the outer SELECT. Never guess the name of an expression."""
    depth, fields = 0, [[]]
    for word in re.findall(r"\w+|\S", query):
        if word in ("(", "{"):
            if not depth and word == "(":
                fields[-1].append("()")
            depth += 1
        elif word in (")", "}"):
            depth -= 1
        elif not depth:
            if word.upper() in ("ИЗ", "FROM", "ОБЪЕДИНИТЬ", "UNION", "ПОМЕСТИТЬ", "INTO"):
                break
            if word == ",":
                fields.append([])
            else:
                fields[-1].append(word)
    for field in fields:
        alias = ""
        if len(field) > 2 and field[-2].upper() in ("КАК", "AS"):
            alias = field[-1]
            field = field[:-2]
        if len(field) == 3 and field[1] == ".":
            yield alias, field[2], field[0].casefold()
        else:
            yield alias, field[0] if len(field) == 1 else "", ""


def table_fields(obj):
    source_fields = {}
    if obj is not None:
        for item in standards(obj, ""):
            source_fields[item["dataName"]] = (item["label"], item["synonym"], item["dataType"])
        for child in obj.findall("ChildObjects/*"):
            if child.tag in ("Attribute", "Dimension", "Resource", "AddressingAttribute", "Column"):
                props = child.find("Properties")
                if props is not None and (name := props.findtext("Name")):
                    source_fields[name] = (name, localized(props, "Synonym") or name, type_summary(props))
    return source_fields


def selection(attr, main, dump):
    """Return known columns and whether the selection is complete enough to reject other paths."""
    if attr.findtext("Settings/ManualQuery") != "true":
        return main, bool(main)
    # Mask literals before splitting the batch. Keep a token for an unnamed string expression.
    text = re.sub(r'//[^\r\n]*|"[^"]*"', lambda m: " " if m[0].startswith("//") else "?",
                  attr.findtext("Settings/QueryText", ""))
    if '"' in text:
        return {}, False
    query = next((part.strip() for part in reversed(text.split(";")) if part.strip()), "")
    start = re.match(r"(?:ВЫБРАТЬ|SELECT)\b\s*(?:(?:РАЗЛИЧНЫЕ|DISTINCT|РАЗРЕШЕННЫЕ|ALLOWED|"
                     r"(?:ПЕРВЫЕ|TOP)\s+\d+)\b\s*)*", query, re.I)
    if not start or re.search(r"\b(?:ПОМЕСТИТЬ|INTO)\b", query, re.I):
        return {}, False
    query = query[start.end():]
    complete = not re.search(r"\b(?:ВЫБРАТЬ|SELECT)\b", query, re.I) and query.count("(") == query.count(")")
    tables = {}
    for prefix, name, alias in re.findall(
            r"\b(?:ИЗ|FROM|СОЕДИНЕНИЕ|JOIN)\s+(\w+)\s*\.\s*(\w+)(?:\s+(?:КАК|AS)\s+(\w+))?", query, re.I):
        kind = TABLES.get(prefix.casefold().replace("ё", "е"))
        if kind:
            table = kind + "." + name
            fields = main if table == attr.findtext("Settings/MainTable") else table_fields(source(dump, table))
            tables[(alias or name).casefold()] = fields
    result = {}
    single = next(iter(tables.values())) if len(tables) == 1 else None
    for alias, field, owner in projection(query):
        fields = tables.get(owner) if owner else single
        if field == "*":
            # An unqualified star may also include temporary tables, which have no metadata.
            if not owner and len(tables) != len(re.findall(r"\b(?:ИЗ|FROM|СОЕДИНЕНИЕ|JOIN)\b", query, re.I)):
                complete = False
            groups = [fields] if owner else tables.values()
            if not groups or not all(groups) or not complete:
                complete = False
                continue
            for group in groups:
                result.update(group)
            continue
        key, info = next(((key, info) for key, info in (fields or {}).items()
                          if field.casefold() in (key.casefold(), info[0].casefold())), (field, None))
        if alias and NAME.fullmatch(alias):
            result[alias] = (alias, info[1] if info and alias == info[0] else alias, info[2] if info else "")
        elif info:
            result[key] = info
        else:
            complete = False
            if NAME.fullmatch(field):
                result[field] = (field, field, "")
    return result, complete and bool(result)


def columns(attr, obj, dump):
    result, complete = selection(attr, table_fields(obj), dump)
    for field in attr.findall("Settings/CalculatedField"):
        name = field.findtext("dataPath", "")
        if NAME.fullmatch(name):
            result[name] = (name, localized(field, "title") or name, "")
        else:
            complete = False
    return result, complete


def bindings(root, attr, fields, complete, dump):
    """Only the first field belongs to the selection. A reference may have further members."""
    name = attr.get("name").casefold()
    known = {value.casefold() for key, info in fields.items() for value in (key, info[0])}
    implicit = {"defaultpicture", "settingscomposer", "filter", "order"}
    always = [e.text for e in attr.findall("UseAlways/Field") if e.text]

    def missing(path):
        parts = path.strip().casefold().split(".")
        return len(parts) > 1 and parts[0] == name and parts[1] not in known and parts[1] not in implicit

    if complete and dump and (attr.findtext("Settings/ManualQuery") != "true" or "*" in attr.findtext("Settings/QueryText", "")):
        # Common attributes live outside ChildObjects. Check only names actually used on this form.
        paths = always + [e.text for e in root.findall("ChildItems//*") if e.tag.endswith("DataPath") and e.text]
        for path in filter(missing, paths):
            field = path.strip().split(".")[1]
            if any(reader and reader.preview_object(field, "CommonAttribute") is not None
                   for reader in (dump, getattr(dump, "base_dump", None))):
                implicit.add(field.casefold())
    return dict(unchecked=not complete, implicitFields=sorted(implicit),
                lostAlways=list(filter(missing, always)) if complete else [],
                calculated=[e.text for e in attr.findall("Settings/CalculatedField/dataPath")])
