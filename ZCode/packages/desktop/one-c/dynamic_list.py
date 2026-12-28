"""Dynamic list settings in managed forms. Edit scalar children, never reserialize ListSettings."""

from language import tr
import re
from xml.sax.saxutils import escape

import creation
import extension_forms
from extension_fields import standards
from metadata import NAME, TYPE_NAMES, localized, type_summary
from properties import _spans
from standard_attributes import DEFAULTS

BAD_TEXT = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
FLAGS = {"autoFill": "AutoFillAvailableFields", "autoSave": "AutoSaveUserSettings",
         "getInvisible": "GetInvisibleFieldPresentations"}
ORDER = ("AutoFillAvailableFields", "ManualQuery", "DynamicDataRead", "QueryText", "Field", "CalculatedField", "Parameter", "KeyType", "KeyField",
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
                keyType=attr.findtext("Settings/KeyType", ""), keys=[e.text or "" for e in attr.findall("Settings/KeyField")],
                **{key: attr.findtext("Settings/" + tag) != "false" for key, tag in FLAGS.items()})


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


def apply_settings(old, patch):
    if (not isinstance(patch, dict) or patch.keys() - old.keys()
            or not all(isinstance(value, type(old[key])) for key, value in patch.items())):
        raise ValueError(tr("Проверьте настройки динамического списка"))
    spec = old | patch
    if old["manual"] and not spec["manual"] and "autoFill" not in patch:
        spec["autoFill"] = True
    if spec["table"] and spec["table"] != old["table"]:
        spec["keyType"] = patch.get("keyType", "")
        spec["keys"] = patch.get("keys", [])
    if patch.get("keyType") in ("", "RowNumber") and "keys" not in patch:
        spec["keys"] = []
    if not spec["manual"] and (old["manual"] or spec["query"] != old["query"]):
        spec["query"] = ""
    return spec


def check_key(key, fields, table):
    if (key not in KEYS or any(not isinstance(f, str) or not NAME.fullmatch(f) for f in fields)
            or len({f.casefold() for f in fields}) != len(fields)
            or table and (key or fields) or key in ("", "RowNumber") and fields):
        raise ValueError(tr("Проверьте тип и поля ключа"))
    if key == "FieldValue" and len(fields) != 1:
        raise ValueError(tr("Для ключа по значению выберите одно поле"))
    if key == "RowKey" and not fields:
        raise ValueError(tr("Укажите поля ключа строки"))


def values(spec, old, dump, create):
    changed = {key for key in spec if spec[key] != old[key]}
    table = spec["table"]
    if table and "table" in changed and source(dump, table) is None:
        raise ValueError(tr("Основная таблица не найдена в конфигурации"))
    if create or changed.intersection(("table", "manual", "query")):
        if not table and not spec["manual"]:
            raise ValueError(tr("Выберите основную таблицу"))
        if spec["manual"] and not spec["query"].strip():
            raise ValueError(tr("Введите текст запроса"))
        if BAD_TEXT.search(spec["query"]):
            raise ValueError(tr("Недопустимый символ в тексте запроса"))
    if create or changed.intersection(("table", "keyType", "keys")):
        check_key(spec["keyType"], spec["keys"], table)

    # В старых формах значения по умолчанию могут отсутствовать или быть записаны явно.
    parts = {tag: [] if spec[key] else ["false"] for key, tag in FLAGS.items() if key in changed}
    if create or "manual" in changed:
        parts["ManualQuery"] = [str(spec["manual"]).lower()]
    if create or "read" in changed or "table" in changed and not table:
        parts["DynamicDataRead"] = [str(bool(table) and spec["read"]).lower()]
    if "query" in changed:
        query = spec["query"].replace("\r\n", "\n").replace("\r", "\n")
        parts["QueryText"] = [query] if query else []
    if "table" in changed:
        parts["MainTable"] = [table] if table else []
    if "keyType" in changed:
        parts["KeyType"] = [spec["keyType"]] if spec["keyType"] else []
    if "keys" in changed:
        parts["KeyField"] = spec["keys"]
    return parts


def update(raw, root, node, spec, dump):
    attr = root
    for index in node["id"].split(".")[1:]:
        attr = attr[int(index)]
    types = [e.text for e in attr.findall("Type/*") if e.tag in ("Type", "TypeSet", "TypeId")]
    box = attr.find("Settings")
    if (len(types) != 1 or (types[0] or "").split(":")[-1] != "DynamicList" or len(attr.findall("Settings")) > 1
            or box is not None and box.get("{http://www.w3.org/2001/XMLSchema-instance}type", "DynamicList").split(":")[-1] != "DynamicList"):
        raise ValueError(tr("Выберите реквизит типа ДинамическийСписок"))
    if spec is None and box is not None:
        return raw
    old = settings(attr)
    spec = apply_settings(old, spec)
    parts = values(spec, old, dump, box is None or not old["manual"] and not old["table"])
    if not spec["autoFill"]:
        prefix = attr.get("name", "").casefold() + "."
        paths = (e.text or "" for e in root.findall("ChildItems//DataPath"))
        changed_key = spec["keys"] != old["keys"] or spec["keyType"] != old["keyType"]
        if (spec["keys"] and (old["autoFill"] or changed_key)
                or old["autoFill"] and (attr.findall("UseAlways/Field") or any(p.casefold().startswith(prefix) for p in paths))):
            raise ValueError(tr("Включите автозаполнение доступных полей для колонок списка и полей ключа"))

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
            raise ValueError(tr("Сложное свойство списка доступно только для чтения"))
        if found:
            index = tags.index(tag)
            if len(found) == len(parts[tag]) == 1:
                path = f"{ref}.{index}"
                start, end, left, right = _spans(raw, {path})[path]
                raw = raw[:start] + left + escape(parts[tag][0]).encode() + right + raw[end:]
                continue
            refs = {f"{ref}.{i}" for i, key in enumerate(tags) if key == tag}
            for start, end in sorted(_spans(raw, refs, whole=True).values(), reverse=True):
                if b"<!" in raw[start:end] or b"<?" in raw[start:end]:
                    raise ValueError(tr("Сложное свойство списка доступно только для чтения"))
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
        if obj.tag == "Table" and obj.findtext("Properties/TableDataType") == "ObjectData":
            source_fields["Ref"] = ("Ссылка", tr("Ссылка"), "")
        for item in standards(obj, ""):
            source_fields[item["dataName"]] = (item["label"], item["synonym"], item["dataType"])
        for child in obj.findall("ChildObjects/*"):
            if child.tag in ("Attribute", "Dimension", "Resource", "AddressingAttribute", "Column",
                             "Field", "AccountingFlag"):
                props = child.find("Properties")
                if props is not None and (name := props.findtext("Name")):
                    source_fields[name] = (name, localized(props, "Synonym") or name, type_summary(props))
    return source_fields


def sections(obj):
    if obj is None:
        return set()
    return {e.text.casefold() for e in obj.findall("ChildObjects/TabularSection/Properties/Name") if e.text}


def select_query(attr):
    """Return the last query without SELECT modifiers, comments or string contents."""
    # Mask literals before splitting the batch. Keep a token for an unnamed string expression.
    text = re.sub(r'//[^\r\n]*|"[^"]*"', lambda m: " " if m[0].startswith("//") else "?",
                  attr.findtext("Settings/QueryText", ""))
    if '"' in text:
        return ""
    query = next((part.strip() for part in reversed(text.split(";")) if part.strip()), "")
    start = re.match(r"(?:ВЫБРАТЬ|SELECT)\b\s*(?:(?:РАЗЛИЧНЫЕ|DISTINCT|РАЗРЕШЕННЫЕ|ALLOWED|"
                     r"(?:ПЕРВЫЕ|TOP)\s+\d+)\b\s*)*", query, re.I)
    if not start or re.search(r"\b(?:ПОМЕСТИТЬ|INTO)\b", query, re.I):
        return ""
    return query[start.end():]


def selection(attr, obj, dump, implicit):
    """Return known columns and whether the selection is complete enough to reject other paths."""
    main = table_fields(obj)
    if attr.findtext("Settings/ManualQuery") != "true":
        implicit.update(sections(obj))
        return main, bool(main)
    main_name = attr.findtext("Settings/MainTable", "").casefold()
    query = select_query(attr)
    if not query:
        return {}, False
    query = re.split(r"\b(?:ОБЪЕДИНИТЬ|UNION)\b", query, maxsplit=1, flags=re.I)[0]
    complete = not re.search(r"\b(?:ВЫБРАТЬ|SELECT)\b", query, re.I) and query.count("(") == query.count(")")
    # The prefix of a virtual table or a tabular section is not its source.
    sources = re.search(r"\b(?:ИЗ|FROM)\b(.*?)(?:\b(?:ГДЕ|WHERE|СГРУППИРОВАТЬ|GROUP|УПОРЯДОЧИТЬ|ORDER)\b|$)", query, re.I | re.S)
    if (sources and "," in sources[1]) or re.search(r"\b(?:ИЗ|FROM|СОЕДИНЕНИЕ|JOIN)\s+\w+\s*\.\s*\w+\s*\.", query, re.I):
        complete = False
    tables = {}
    for prefix, name, alias in re.findall(
            r"\b(?:ИЗ|FROM|СОЕДИНЕНИЕ|JOIN)\s+(\w+)\s*\.\s*(\w+)(?:\s+(?:КАК|AS)\s+(\w+))?", query, re.I):
        kind = TABLES.get(prefix.casefold().replace("ё", "е"))
        if kind:
            table = kind + "." + name
            target = obj if table.casefold() == main_name else source(dump, table)
            tables[(alias or name).casefold()] = (target, main if target is obj else table_fields(target))
    # 1C supplies these fields only when the query does not select them from the main table.
    automatic = set()
    if obj is not None:
        automatic = {"Ref", "DeletionMark", "IsFolder", "Date", "Posted", "Period", "Recorder", "LineNumber"}.intersection(DEFAULTS.get(obj.tag, ()))
        automatic.update(e.text for e in obj.findall("ChildObjects/Dimension/Properties/Name"))
    elif main_name:
        complete = False
    result = {}
    used = set()

    def add(key, info):
        number = 0
        suffix = ""
        while (key + suffix).casefold() in used or (info[0] + suffix).casefold() in used:
            number += 1
            suffix = str(number)
        result[key + suffix] = (info[0] + suffix, info[1], info[2])
        used.update(((key + suffix).casefold(), (info[0] + suffix).casefold()))

    single = next(iter(tables.values())) if len(tables) == 1 else (None, {})
    for alias, field, owner in projection(query):
        target, fields = tables.get(owner, (None, {})) if owner else single
        if field == "*":
            # An unqualified star may also include temporary tables, which have no metadata.
            if not owner and len(tables) != len(re.findall(r"\b(?:ИЗ|FROM|СОЕДИНЕНИЕ|JOIN)\b", query, re.I)):
                complete = False
            groups = [(target, fields)] if owner else tables.values()
            if not groups or not all(group for _, group in groups) or not complete:
                complete = False
                continue
            for table_obj, group in groups:
                implicit.update(sections(table_obj))
                if group is main:
                    automatic.clear()
                for key, info in group.items():
                    add(key, info)
            continue
        key, info = next(((key, info) for key, info in fields.items()
                          if field.casefold() in (key.casefold(), info[0].casefold())), (field, None))
        if fields is main:
            automatic.discard(key)
        if fields and not info:
            for standard, label in (("DataVersion", "ВерсияДанных"), ("PointInTime", "МоментВремени")):
                if field.casefold() in (standard.casefold(), label.casefold()):
                    key, info = standard, (label, label, "")
        if alias and NAME.fullmatch(alias):
            if alias.casefold() in used:
                complete = False
            add(alias, (alias, info[1] if info and alias == info[0] else alias, info[2] if info else ""))
        elif info:
            add(key, info)
        else:
            complete = False
            if NAME.fullmatch(field):
                result[field] = (field, field, "")
    for key in automatic.intersection(main):
        implicit.update((key.casefold(), main[key][0].casefold()))
    return result, complete and bool(result)


def columns(attr, obj, dump):
    implicit = {"defaultpicture", "settingscomposer", "dataparameters", *(part.lower() for part in LIST_PARTS)}
    if attr.findtext("Settings/AutoFillAvailableFields") == "false":
        # 1С сохраняет UseAlways и для запроса с {ВЫБРАТЬ ...}. Состав полей неизвестен.
        result, complete = {}, False
    else:
        result, complete = selection(attr, obj, dump, implicit)
    for field in attr.findall("Settings/CalculatedField"):
        name = field.findtext("dataPath", "")
        if NAME.fullmatch(name):
            result[name] = (name, localized(field, "title") or name, "")
        else:
            complete = False
    return result, complete, implicit


def unknown_accounting_fields(attr, unknown):
    """Only report paths attributable to the register, independently of dependency collection."""
    spec = settings(attr)
    if not spec["query"].strip() and not spec["manual"]:
        calculated, _, implicit = columns(attr, None, None)
        return unknown.difference(implicit, (name.casefold() for name in calculated))

    # 列表路径可能是别名或连接表的列。只检查能明确归属到主表的选择字段。
    query = select_query(attr)
    if (not query or query.count("(") != query.count(")")
            or re.search(r"\b(?:ВЫБРАТЬ|SELECT|ОБЪЕДИНИТЬ|UNION)\b", query, re.I)):
        return set()
    name, _, virtual = spec["table"].partition(".")[2].partition(".")
    table = r"(?:AccountingRegister|РегистрБухгалтерии)\." + re.escape(name)
    if virtual:
        table += rf"\.(?:{virtual}|{extension_forms.ACCOUNTING_TABLES[virtual]})" + extension_forms.ACCOUNTING_ARGUMENTS
    aliases = re.findall(r"\b(?:FROM|ИЗ|JOIN|СОЕДИНЕНИЕ)\s+" + table + r"\s+(?:AS|КАК)\s+(\w+)", query, re.I)
    owners = {alias.casefold() for alias in aliases}
    return unknown.intersection(field.casefold() for _, field, owner in projection(query) if owner in owners)


def bindings(root, attr, fields, complete, implicit, dump):
    """Only the first field belongs to the selection. A reference may have further members."""
    name = attr.get("name").casefold()
    known = {value.casefold() for key, info in fields.items() for value in (key, info[0])}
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


def commands(table, posting):
    # Исключения сверены по CommandSet форм списка справочника и документа.
    common = ("FindByCurrentValue", "Find", "SearchHistory", "CancelSearch", "ListSettings",
              "LoadDynamicListSettings", "SaveDynamicListSettings", "DynamicListStandardSettings",
              "OutputList", "Refresh", "ShowMultipleSelection")
    changes = ("Create", "Copy", "Change", "SetDeletionMark", "Delete", "ChangeHistory", "GetURL")
    if table.startswith("Document."):
        common += ("SetDateInterval",)
        if posting:
            changes += ("Post", "UndoPosting")
    return common + (changes if table.startswith(("Catalog.", "Document.")) else ()) + (
        "CopyToClipboard", "SelectAll", "DeselectAll", "SearchEverywhere")


LIST_PARTS = {
    "Order": ("Порядок", tr.mark("ПорядокКомпоновкиДанных")),
    "Filter": ("Отбор", tr.mark("ОтборКомпоновкиДанных")),
    "Group": ("Группировка", tr.mark("ПоляГруппировкиКомпоновкиДанных")),
    "ConditionalAppearance": ("УсловноеОформление", tr.mark("УсловноеОформлениеКомпоновкиДанных")),
    "Parameters": ("Параметры", tr.mark("ЗначенияПараметровДанныхКомпоновкиДанных")),
}


def add_settings_paths(result, prefix, attr):
    for item in attr.findall("Settings/Parameter"):
        name = item.findtext("name", "")
        if not NAME.fullmatch(name):
            continue
        value_types = [e.text for e in item.findall("valueType/Type") if e.text]
        kind = "CheckBoxField" if value_types == ["xs:boolean"] else "LabelField"
        alias = prefix + ".ПараметрыДанных." + name
        result.setdefault(prefix + ".DataParameters." + name, dict(
            kind=kind, table=prefix, member=False, enum=False, title="", types=value_types,
            dataType=", ".join(TYPE_NAMES.get(t.split(":")[-1], t) for t in value_types),
            listField=name, nested=True, listParameter=True,
            alias=alias, controlName=alias.replace(".", "")[:80]))
    for key, (label, datatype) in LIST_PARTS.items():
        result.setdefault(prefix + "." + key, dict(
            kind="Table", table="", member=False, enum=False, title="", listPart=key, standard=True,
            dataType=tr(datatype), alias=prefix + "." + label, controlName=(prefix + label)[:80]))


def reference_table(datatype):
    ref, _, name = datatype.partition(".")
    if ref.endswith("Ссылка") and NAME.fullmatch(name):
        kind = TABLES.get(ref.removesuffix("Ссылка").replace("ё", "е").casefold())
        if kind:
            return kind + "." + name
    return ""


def column(prefix, key, info, parent=""):
    label, title, datatype = info
    alias = parent + label
    field = dict(kind="CheckBoxField" if datatype == "Булево" else "LabelField",
                 table=prefix, title=title, dataType=datatype, listField=label,
                 controlName=(prefix + alias.replace(".", "").replace("-", ""))[:80])
    if parent or label != key:
        field["alias"] = prefix + "." + alias
    if parent:
        field["nested"] = True
    elif reference_table(datatype):
        field["reference"] = True
    return field


def add_paths(result, prefix, fields):
    for key, info in fields.items():
        result[prefix + "." + key] = column(prefix, key, info)
    if result[prefix].get("mainTable") and prefix + ".DefaultPicture" not in result:
        picture = column(prefix, "DefaultPicture", ("СтандартнаяКартинка", tr("Стандартная картинка"), "Картинка"))
        result[prefix + ".DefaultPicture"] = dict(picture, standard=True, kind="PictureField", types=["v8ui:Picture"])


def reference_paths(dump, available, path, owner=None):
    """Expand only a declared reference. A child cannot start another expansion."""
    field = available.get(path) if isinstance(path, str) else None
    if not field or not field.get("reference"):
        raise ValueError(tr("Колонка не принадлежит этой таблице"))
    table = reference_table(field["dataType"])
    if (owner is not None and owner.findtext("Properties/ObjectBelonging") != "Adopted"
            and table == owner.tag + "." + owner.findtext("Properties/Name", "")):
        target = owner
    else:
        target = source(dump, table)
    fields = table_fields(target)
    if target is not None and target.tag in ("Catalog", "Document"):
        fields["DataVersion"] = ("ВерсияДанных", tr("Версия данных"), "Строка")
    return {path + "." + key: column(field["table"], key, data, field["listField"] + ".")
            for key, data in fields.items() if key != "Ref"}


def with_references(dump, available, paths, owner=None):
    """Resolve paths used by one operation without adding them to the next snapshot."""
    parents = {path.strip().rsplit(".", 1)[0] for path in paths if isinstance(path, str) and path.count(".") == 2}
    if not parents:
        return available
    result = available.copy()
    for parent in parents:
        if parent not in available:
            parent = next((key for key, info in available.items() if info.get("alias") == parent), parent)
        if available.get(parent, {}).get("reference"):
            result.update(reference_paths(dump, available, parent, owner))
    return result
