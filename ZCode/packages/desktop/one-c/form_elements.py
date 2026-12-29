"""Data-bound controls in a managed form. XML addresses are local to each draft step."""

from language import tr
import json
import re
from hashlib import sha256
from xml.sax.saxutils import escape

import choice_forms
import creation
import dynamic_list
import designer_xml
import extension_forms
import form_appearance
import form_clipboard
import form_commands
import form_composer
import form_controls
import form_events
import form_rename
import list_sections
import managed_forms
from attribute_removal import checked_patch
from data_types import attribute_source, description, form_object, read_types
from extension_fields import standards
from metadata import existing_name, localized, object_path, xml
from properties import _spans, inspect_xml, literal_choices, valid_choice
from xml_schema import form_fields


def form_owner(dump, rel, draft):
    base, sep, _ = rel.partition("/Forms/")
    if not sep:
        return None
    path = base + ".xml"
    file = dump.path(path)
    if not file.is_file():
        return None
    if not draft:
        return dump.preview_xml(file)[0]
    source = file.read_bytes()
    mode, _ = dump.permission(path, source, dump.support)
    if not mode:
        raise ValueError(tr("Нет доступа к изменению владельца формы"))
    return xml(creation.project(dump, source, draft, dump.support, mode, path))[0]


def paths(dump, rel, raw, draft=None):
    return owner_paths(dump, rel, raw, form_owner(dump, rel, draft))


def owner_paths(dump, rel, raw, owner):
    base = rel.partition("/Forms/")[0]
    root = xml(raw)
    available = data_paths(root, owner, dump)
    if owner is not None and "CHOICE" in managed_forms.purposes_for(owner.tag):
        reference = managed_forms.reference(owner, base.split("/")[1::2])
        choice_forms.mark_main(root, owner, reference, rel.split("/")[-3], available)
    return available


def base_types(types, dump, cache):
    """Resolve local type sets without changing the type declaration used for saving."""
    seen = set()
    while len(types) == 1 and dump and not dump.external:
        kind, _, name = types[0].split(":")[-1].partition(".")
        if kind != "DefinedType" or not name.isidentifier() or (kind, name) in seen:
            break
        seen.add((kind, name))
        if (kind, name) not in cache:
            file = dump.path(object_path(kind, name))
            obj = xml(file).find(kind) if file.is_file() else None
            cache[kind, name] = [t.text or "" for t in obj.findall("Properties/Type/*")
                                 if t.tag in ("Type", "TypeSet", "TypeId")] if (
                obj is not None and obj.findtext("Properties/Name") == name) else []
        if not cache[kind, name]:
            break
        types = cache[kind, name]
    return types


def data_paths(root, owner, dump=None, *, only=None):
    result = {}
    sources = {}
    if owner is not None:
        sources[owner.tag, owner.findtext("Properties/Name")] = owner

    def resolve(attr):
        key = attribute_source(attr)
        if key and key not in sources and dump and not dump.external and key[1].isidentifier():
            file = dump.path(object_path(*key))
            item = xml(file).find(key[0]) if file.is_file() else None
            sources[key] = item if item is not None and item.findtext("Properties/Name") == key[1] else None
        return sources.get(key)

    def declared_types(props):
        return [node.text or "" for node in props.findall("Type/*") if node.tag in ("Type", "TypeSet", "TypeId")]

    def add(path, props=None, *, table="", collection=False, member=False):
        if not path:
            return
        # 复合类型可能同时有 Type 和 TypeSet，只有单一布尔类型能生成复选框。
        types = declared_types(props) if props is not None else []
        title = (localized(props, "Synonym") or localized(props, "Title")) if props is not None else ""
        kind = "Table" if collection else "CheckBoxField" if types == ["xs:boolean"] else "InputField"
        result[path] = dict(kind=kind, title=title or path.split(".")[-1], table=table, member=member,
                            types=types, enum=len(types) == 1 and types[0].startswith("cfg:EnumRef."))

    def add_standard(prefix, obj, table=""):
        # 1С хранит в DataPath английские имена стандартных реквизитов.
        for field in standards(obj, ""):
            kind = "CheckBoxField" if field["dataType"] == "Булево" else "LabelField" if table else "InputField"
            result[prefix + "." + field["dataName"]] = dict(
                kind=kind, title=field["synonym"], table=table, member=False, enum=False, standard=True,
                dataType=field["dataType"], controlName=prefix.split(".")[-1][:60] + field["label"] if table else field["label"],
                alias=prefix + "." + field["label"])

    for attr in root.findall("Attributes/Attribute"):
        if only is not None and attr is not only:
            continue
        prefix = attr.get("name")
        if not prefix:
            continue
        types = declared_types(attr)
        datatype = types[0] if len(types) == 1 else ""
        columns = attr.findall("Columns/Column")
        # 表单所属对象和属性声明的对象可能不同，拖放与预览必须使用同一份类型声明。
        obj_type = resolve(attr)
        if obj_type is not None:
            add_standard(prefix, obj_type)
            for obj in obj_type.findall("ChildObjects/*"):
                if obj.tag not in ("Attribute", "Dimension", "Resource", "TabularSection"):
                    continue
                name = obj.findtext("Properties/Name")
                if not name:
                    continue
                path = prefix + "." + name
                add(path, obj.find("Properties"), collection=obj.tag == "TabularSection", member=True)
                for col in obj.findall("ChildObjects/Attribute/Properties"):
                    add(path + "." + col.findtext("Name", ""), col, table=path, member=True)
                if obj.tag == "TabularSection":
                    add_standard(path, obj, path)
                    # 配置器把附加列存到表单属性下，用完整路径区分同名的表体列。
                    for group in attr.findall("Columns/AdditionalColumns"):
                        if group.get("table") == path:
                            for col in group.findall("Column"):
                                add(path + "." + col.get("name", ""), col, table=path)
        if obj_type is None or attr.findtext("MainAttribute") != "true":
            collection = bool(columns) or datatype.split(":")[-1] in ("ValueTable", "ValueTree", "DynamicList")
            add(prefix, attr, collection=collection)
            if attr.find("Type") is None and not collection:
                result[prefix]["baseTypes"] = ["xs:string"]
        if datatype.split(":")[-1] == "SettingsComposer":
            result.update(form_composer.paths(prefix))
        if datatype.split(":")[-1] == "ValueListType":
            for key, title, value in (("Check", "Пометка", "xs:boolean"), ("Value", "Значение", None),
                                      ("Presentation", "Представление", "xs:string"), ("Picture", "Картинка", "v8ui:Picture")):
                result[prefix + "." + key] = dict(kind="CheckBoxField" if key == "Check" else "InputField",
                                                 table=prefix, member=False, enum=False, title=title,
                                                 types=[value] if value else [], controlName=prefix[:60] + title)
        if datatype.split(":")[-1] == "DynamicList":
            table = attr.findtext("Settings/MainTable", "")
            kind, _, name = table.partition(".")
            obj = sources.get((kind, name))
            if kind == "ExternalDataSource" and owner is not None and owner.tag == "Table" and (
                    name.partition(".Table.")[2] == owner.findtext("Properties/Name")):
                obj = owner
            if obj is None or obj.findtext("Properties/ObjectBelonging") == "Adopted":
                obj = dynamic_list.source(dump, table)
            fields, complete, implicit = dynamic_list.columns(attr, obj, dump)
            result[prefix].update(dynamic_list.bindings(root, attr, fields, complete, implicit, dump))
            result[prefix].update(dynamicList=True, mainTable=table, mainAttribute=attr.findtext("MainAttribute") == "true")
            if kind == "Document" and obj is not None:
                result[prefix]["posting"] = obj.findtext("Properties/Posting") == "Allow"
            dynamic_list.add_paths(result, prefix, fields)
            dynamic_list.add_settings_paths(result, prefix, attr)
        for col in columns:
            add(prefix + "." + col.get("name", ""), col, table=prefix)
    return describe_kinds(result, dump)


def describe_kinds(result, dump):
    cache = {}
    for info in result.values():
        types = info.get("types", [])
        base = base_types(types, dump, cache)
        if base != types:
            info["baseTypes"] = base
            if base == ["xs:boolean"]:
                info["kind"] = "CheckBoxField"
        kinds = info["kinds"] = form_controls.kinds_for(info)
        if not kinds:
            info["kind"] = ""
        elif "Table" in kinds:
            info["kind"] = "Table"
        if kinds and info["kind"] not in kinds:
            info["kind"] = next(iter(kinds))
    return result


def list_reference(dump, rel, raw, draft, path, available=None):
    owner = form_owner(dump, rel, draft)
    if available is None:
        available = owner_paths(dump, rel, raw, owner)
    return describe_kinds(dynamic_list.reference_paths(dump, available, path, owner), dump)


def appearance_fields(dump, rel, raw, draft, source):
    fields = form_appearance.fields(dump, paths(dump, rel, raw, draft))
    if source:
        base, original = source
        inherited = form_appearance.fields(base, paths(base, rel, original))
        fields = inherited | fields
    return fields


def main_paths(dump, source, doc):
    if not source or not doc.get("baseFormAttributes") or doc.get("extensionForm", {}).get("minimal"):
        return
    root = xml(source[1])
    main = next((a for a in root.findall("Attributes/Attribute") if a.findtext("MainAttribute") == "true"), None)
    if main is None or not any(a["name"] == main.get("name") for a in doc["baseFormAttributes"]):
        return
    # 只列出扩展中已保存的字段，不能把原配置的所有字段都当作可用路径。
    prefix = main.get("name") + "."
    doc["mainPaths"] = {key: info for key, info in data_paths(root, None, dump, only=main).items() if key.startswith(prefix)}


def data_path(path, available):
    """Return the stored path for the Russian name of a standard attribute, other paths as they are."""
    return path if path in available else next((key for key, info in available.items() if info.get("alias") == path), path)


def insert(raw, root, parent, before, content, moving=(), section="ChildItems", preserve_lf=False):
    refs = {root: "0"}
    for node in root.iter():
        for i, child in enumerate(node):
            refs[child] = f"{refs[node]}.{i}"
    items = parent.find(section)
    wrap = items is None
    if wrap:
        if before:
            raise ValueError(tr("Нет элемента для вставки перед ним"))
        items = parent
        later = ("Attributes", "Commands", "Parameters", "CommandInterface", "BaseForm")
        if section in later:
            later = later[later.index(section) + 1:]
        anchor = next((e for e in parent if e.tag in later), None)
    else:
        anchor = next((e for e in items if e.get("name") == before), None) if before else None
        if section == "Attributes" and not before:
            anchor = items.find("ConditionalAppearance")
        if before and anchor is None:
            raise ValueError(tr("Элемент для вставки не найден в выбранной группе"))
    if not moving:
        if wrap:
            content = f"<{section}>{content}</{section}>"
        path = refs[items]
        index = list(items).index(anchor) if anchor is not None else None
        return creation.insert(raw, path, creation.formatted(content, path.count(".") + 1), index, container=items.tag,
                               preserve_lf=preserve_lf)
    ref = refs[items if anchor is None else anchor]
    # 同一份 XML 的偏移量必须一起计算。倒序修改可避免跨父组时目标位置发生偏移。
    spans = _spans(raw, {ref, *(refs[node] for node in moving)}, whole=True)
    start, end = spans[ref]
    cuts = [spans[refs[node]] for node in moving]
    fragment = b"".join(raw[a:b] for a, b in cuts)
    if wrap:
        fragment = b"<" + section.encode() + b">" + fragment + b"</" + section.encode() + b">"
    close = b"</" + items.tag.encode() + b">"
    if anchor is not None:
        end = start
    elif raw[end-2:end] == b"/>":
        start = end - 2
        fragment = b">" + fragment + close
    else:
        start = end = raw.rindex(close, start, end)
    edits = [(a, b, b"") for a, b in cuts]
    edits.append((start, end, fragment))
    result = bytearray(raw)
    for a, b, replacement in sorted(edits, reverse=True):
        result[a:b] = replacement
    return bytes(result)


def move(raw, spec, support, mode):
    if not isinstance(spec, dict):
        raise ValueError(tr("Укажите элементы для переноса"))
    names = spec.get("names")
    destination, before = spec.get("parent", ""), spec.get("before", "")
    if (not isinstance(names, list) or not names or not all(isinstance(n, str) and n for n in names)
            or len(set(names)) != len(names) or not isinstance(destination, str) or not isinstance(before, str)):
        raise ValueError(tr("Неверный набор элементов формы"))
    root = xml(raw)
    # 只遍历普通布局层级。表格列、命令栏和上下文菜单不属于这些容器。
    wanted = set(names)
    found = {}
    parents = {}
    pending = [root]
    while pending:
        owner = pending.pop()
        for child in owner.findall("ChildItems/*"):
            key = child.get("name")
            parents[child] = owner
            if key in wanted or key == destination:
                if key in found:
                    raise ValueError(tr("Имя элемента неоднозначно"))
                found[key] = child
            if child.tag in ("UsualGroup", "Pages", "Page"):
                pending.append(child)
    target = found.get(destination) if destination else root
    if target is None or target.tag not in ("Form", "UsualGroup", "Page") or not wanted <= found.keys():
        raise ValueError(tr("Выберите элементы и обычную группу, страницу или форму"))
    source = parents[found[names[0]]]
    if (source is target or source.tag not in ("Form", "UsualGroup", "Page")
            or any(parents[found[n]] is not source or found[n].tag == "Page" for n in names)):
        raise ValueError(tr("Переносить можно элементы одной группы в другую"))
    ancestor = target
    while ancestor is not root:
        if ancestor.get("name") in wanted:
            raise ValueError(tr("Нельзя перенести группу внутрь себя"))
        ancestor = parents[ancestor]
    if support.rules:
        nodes = inspect_xml(raw)["nodes"]
        support.annotate(nodes, mode)
        moved = tuple(n["id"] + "." for n in nodes if n.get("orderGroup") and n["name"] in wanted)
        affected = wanted | {destination, source.get("name")}
        if any(not n["support"] and (n["id"] == "0" or n["name"] in affected or n["id"].startswith(moved))
               for n in nodes):
            raise ValueError(tr("Перемещение запрещено правилами поддержки"))
    # 先前的排序和属性变更已经应用，按当前 XML 顺序搬移完整子树。
    moving = [child for child in source.findall("ChildItems/*") if child.get("name") in wanted]
    return insert(raw, root, target, before, "", moving)


def form_field(nodes, parent, kind, name, support, mode):
    matches = [n for n in nodes if n["parent"] == parent and n["kind"] == kind and n["name"] == name]
    if len(matches) != 1:
        raise ValueError(tr("Не удалось однозначно определить реквизит формы"))
    if support.rules:
        support.annotate(nodes, mode)
        if not matches[0]["support"]:
            raise ValueError(tr("Изменение реквизита запрещено правилами поддержки"))
    return matches[0]


def check_name(name, siblings):
    reserved = {"элементы", "команды", "параметры", "этаформа", "этотобъект",
                "items", "commands", "parameters", "thisform", "thisobject"}
    if name.casefold() in reserved or any(s.casefold() == name.casefold() for s in siblings):
        raise ValueError(tr("Имя реквизита уже занято — {name}", {'name': name}))


CURRENT_ROW = re.compile(r"(?:Items|Элементы)\.(\w+)\.(?:CurrentData|ТекущиеДанные)", re.I)
FIELD_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
DATA_PATHS = {
    "DataPath", "FooterDataPath", "HeaderDataPath", "TitleDataPath", "RowPictureDataPath",
    "MultipleValueDataPath", "MultipleValuePictureDataPath", "MultipleValuePresentDataPath",
    "ReportResult", "DetailsData", "VariantAppearance",
}


def attribute_references(root, target, name, table, remove):
    # 当前行路径用控件名，只有表格的数据源指向目标表时才能改列名。
    sources = {}
    if table:
        for item in root.iterfind("ChildItems//Table"):
            path = item.findtext("DataPath", "").strip().lstrip("~")
            sources[item.get("name", "").casefold()] = re.sub(r"\[[^]]*\]", "", path).casefold()

    # Путь к табличной части объекта состоит из двух имён, индекс может стоять после каждого.
    prefix = "".join(rf"{part}(?:\[[^]]*\])*\." for part in table.split(".")) if table else ""
    suffix = rf"(?P<name>{name})(?=\.|\[|$)"
    direct = re.compile(r"\s*~*" + prefix + suffix, re.I)
    current = re.compile(r"\s*~*" + CURRENT_ROW.pattern + r"\." + suffix, re.I) if sources else None

    def matches(path):
        match = direct.match(path)
        if match or not current:
            return match
        if match := current.match(path):
            source = sources.get(match[1].casefold(), "")
            seen = set()
            while source not in seen and (row := CURRENT_ROW.fullmatch(source)):
                seen.add(source)
                source = sources.get(row[1], "")
            if source == table.casefold():
                return match

    conditions = set(root.iterfind("Attributes/ConditionalAppearance//*"))
    ids = {root: "0"}
    owners = {root: ""}
    for parent in root.iter():
        if parent not in ids:
            continue
        for index, item in enumerate(parent):
            ref = f"{ids[parent]}.{index}"
            if item.tag == "BaseForm" or remove and ref == target:
                continue
            if len(item):
                ids[item] = ref
                if remove:
                    owners[item] = item.get("name") or owners[parent]
            attribute = parent.tag == "Columns" and item.tag == "AdditionalColumns"
            if attribute:
                value, place = item.get("table", ""), tr("дополнительные колонки")
            elif item.tag in DATA_PATHS:
                value, place = item.text, item.tag
            elif parent.tag in ("Save", "UseAlways") and item.tag == "Field":
                value, place = item.text, parent.tag
            elif item.tag in ("left", "right", "value") and item in conditions and item.get(FIELD_TYPE, "").split(":")[-1] == "Field":
                value, place = item.text, tr("условное оформление")
            else:
                continue
            if match := matches((value or "").rstrip()):
                if remove:
                    if owner := owners[parent]:
                        place = f'"{owner}", {place}'
                    raise ValueError(tr("Реквизит используется на форме ({place}) — {path}",
                                        {"place": place, "path": value.strip()}))
                yield ref, attribute, match


def column_parent(nodes, table, support, mode, available, proposed=None):
    parts = [existing_name(p) for p in table.split(".", 2)] if isinstance(table, str) else []
    if len(parts) not in (1, 2):
        raise ValueError(tr("Укажите таблицу реквизита формы"))
    owner = form_field(nodes, "0", "Attribute", parts[0], support, mode)
    if len(parts) == 1:
        if not any(p.get("canAddColumn") for p in owner["props"]):
            raise ValueError(tr("Нужна таблица или дерево значений"))
        return owner
    info = (available or {}).get(table, {})
    if not info.get("member") or info["kind"] != "Table":
        raise ValueError(tr("Табличная часть не найдена — {table}", {"table": table}))
    if proposed:
        check_name(proposed, (path.split(".")[-1] for key, field in available.items()
                              if field["table"] == table for path in (key, field.get("alias", key))))
    if any(n["parent"] == owner["id"] and n["kind"] == "AdditionalColumns" and n["name"] == table for n in nodes):
        return form_field(nodes, owner["id"], "AdditionalColumns", table, support, mode)
    return None


def update_attribute(raw, spec, remove, support, mode, available=None):
    keys = {"name", "table"} if remove else {"name", "table", "newName"}
    if not isinstance(spec, dict) or spec.keys() - keys:
        raise ValueError(tr("Укажите реквизит формы"))
    name = existing_name(spec.get("name"))
    new_name = None if remove else creation.validate_name(spec.get("newName"))
    table = spec.get("table")  # column_parent 分段校验表单属性和表体名称。
    nodes = inspect_xml(raw)["nodes"]
    if table:
        proposed = new_name if new_name and new_name.casefold() != name.casefold() else None
        parent = column_parent(nodes, table, support, mode, available, proposed)
        if not parent:
            raise ValueError(tr("Дополнительная колонка не найдена"))
        node = form_field(nodes, parent["id"], "Column", name, support, mode)
    else:
        node = form_field(nodes, "0", "Attribute", name, support, mode)
        if remove and any(p["key"] == "MainAttribute" and p["value"] == "true" for p in node["props"]):
            raise ValueError(tr("Нельзя удалить основной реквизит формы"))
    if new_name:
        check_name(new_name, (n["name"] for n in nodes if n["parent"] == node["parent"]
                              and n["kind"] == node["kind"] and n is not node))
    target = node["id"]
    links = list(attribute_references(xml(raw), target, name, table, remove))
    whole = {target, *(ref for ref, attr, _ in links if attr)}
    spans = _spans(raw, whole.union(ref for ref, _, _ in links), whole=whole)
    start, end = spans[target]
    if remove:
        if table and "." in table:
            columns = xml(raw).find(f"Attributes/Attribute[@name='{table.split('.')[0]}']/Columns")
            group = columns.find(f"AdditionalColumns[@table='{table}']")
            if len(group) == 1 and group.attrib.keys() == {"table"}:
                ref = node["parent"]
                if len(columns) == 1 and not columns.attrib:
                    ref = ref.rsplit(".", 1)[0]
                left, right = _spans(raw, {ref}, whole=True)[ref]
                if b"<!" not in raw[left:right] and b"<?" not in raw[left:right]:
                    start, end = left, right
        return raw[:start] + raw[end:], table
    edits = [form_rename.name_edit(raw, start, end, new_name)]
    for ref, attribute, match in links:
        a, b = spans[ref][:2]
        if attribute:
            a, b, _ = form_rename.name_edit(raw, a, b, new_name, b"table")
        # 只替换标识符，保留路径的大小写、索引、空白和 XML 转义。
        prefix = match[0].encode()
        if raw.startswith(prefix, a, b):
            end = a + len(prefix)
            start = end - len(match["name"].encode())
        else:
            # Each XML reference and each CRLF represents one character in the parsed path.
            chars = re.findall(r"&[^;]+;|\r\n|.", raw[a:b].decode(), re.S)
            left, right = match.span("name")
            start = a + len("".join(chars[:left]).encode())
            end = start + len("".join(chars[left:right]).encode())
        edits.append((start, end, new_name.encode()))
    result = bytearray(raw)
    for a, b, value in sorted(edits, reverse=True):
        result[a:b] = value
    return bytes(result), new_name


def value_types(raw, table, name):
    path = f"Attributes/Attribute[@name='{(table or name).split('.')[0]}']"
    if table:
        group = f"/AdditionalColumns[@table='{table}']" if "." in table else ""
        path += f"/Columns{group}/Column[@name='{name}']"
    return {(e.text or "").strip().split(":")[-1] for e in xml(raw).findall(path + "/Type/*") if not e.tag.endswith("Qualifiers")}


def drop_lost_fields(raw, table, name, available, *, lost_always=None):
    """1C refuses a form whose lists keep fields of an earlier type, so they go with the change of the type."""
    known = {p.casefold() for key, info in available.items() for p in (key, info.get("alias", key))}
    prefix = (f"{table}.{name}." if table else name + ".").casefold()
    root = xml(raw)
    ids = {root: "0"}
    for parent in root.iter():
        ids.update((child, f"{ids[parent]}.{i}") for i, child in enumerate(parent))
    cuts = set()
    for attr in root.findall("Attributes/Attribute"):
        if attr.get("name") != (table or name).split(".")[0]:
            continue
        boxes = attr.findall("UseAlways")
        if lost_always is None:
            boxes += attr.findall("Save")
        for box in boxes:
            if lost_always is not None:
                lost = [field for field in box.findall("Field") if field.text in lost_always]
            else:
                lost = [field for field in box.findall("Field")
                        if (path := (field.text or "").strip().casefold()).startswith(prefix) and path not in known]
            # A list without fields leaves no element, as the Designer writes it.
            if lost:
                cuts.update(ids[x] for x in ([box] if len(lost) == len(box) else lost))
    if cuts:
        for start, end in sorted(_spans(raw, cuts, whole=True).values(), reverse=True):
            raw = raw[:len(raw[:start].rstrip())] + raw[end:]
    return raw


def attribute_step(raw, spec, cfg, editing, support, mode, available=None, dump=None):
    if not isinstance(spec, dict) or not ("types" in spec or "type" in spec):
        raise ValueError(tr("Выберите тип реквизита формы"))
    keys = {"types"} if "types" in spec else {"type", "reference", "length", "digits", "fraction", "allowedLength", "sign"}
    if spec.keys() - keys - {"name", "table"}:
        raise ValueError(tr("Неизвестные параметры реквизита формы"))
    name = existing_name(spec.get("name")) if editing else creation.validate_name(spec.get("name"))
    datatype = description(spec, cfg, form=True)
    table = spec.get("table")
    types = xml(datatype.encode())
    declared = [t.text for t in types if t.tag in ("Type", "TypeSet", "TypeId")]
    if "cfg:DynamicList" in declared and (table or len(declared) != 1):
        raise ValueError(tr("Динамический список можно создать только как отдельный реквизит формы"))
    root = xml(raw)
    parent, section, kind, parent_id = root, "Attributes", "Attribute", "0"
    if declared == ["cfg:DynamicList"] and (not editing or not any(
            t.text == "cfg:DynamicList" for t in root.findall(f"Attributes/Attribute[@name='{name}']/Type/Type"))):
        datatype += managed_forms.list_settings("")
    if table or editing:
        nodes = inspect_xml(raw)["nodes"]
    if table:
        owner = column_parent(nodes, table, support, mode, available, None if editing else name)
        parent = root.find(f"Attributes/Attribute[@name='{table.split('.')[0]}']")
        section, kind, parent_id = "Columns", "Column", owner and owner["id"]
        if owner and owner["kind"] == "AdditionalColumns":
            section += f"/AdditionalColumns[@table='{table}']"
    if editing:
        node = form_field(nodes, parent_id, kind, name, support, mode)
        field = next((p for p in node["props"] if p["key"] == "Type" and p.get("types") is not None), None)
        if not field:
            raise ValueError(tr("Тип реквизита формы недоступен для изменения"))
        # 已绑定的控件和新建控件使用同一套类型约束。
        if any(p["key"] == "MainAttribute" and p["value"] == "true" for p in node["props"]):
            if not form_object(read_types(types, form=True)):
                raise ValueError(tr("Выберите один тип объекта для основного реквизита"))
        path = table + "." + name if table else name
        values = [t.text or "" for t in types if t.tag in ("Type", "TypeSet", "TypeId")]
        allowed = form_controls.kinds_for(dict(kind="InputField", table=table, types=base_types(values, dump, {})))
        for node in nodes:
            kind = node["kind"]
            if (kind in form_controls.FIELDS or kind == "Table") and kind not in allowed and any(
                    p["key"] == "DataPath" and p["value"].casefold() == path.casefold() for p in node["props"]):
                raise ValueError(tr("Поле «{name}» не поддерживает выбранный тип", {"name": node["name"]}))
        ref = field["id"]
        start, end = _spans(raw, {ref}, whole=True)[ref]
        return raw[:start] + creation.formatted(datatype, ref.count(".")).encode() + raw[end:], name
    attrs = parent.findall(section + "/" + kind) if parent_id else []
    check_name(name, (a.get("name", "") for a in attrs))
    ids = [int(a.get("id")) for a in attrs if a.get("id", "").isdigit()]
    if not table and root.find("BaseForm") is not None:
        ids.append(1000000)
        ids.extend(int(a.get("id")) for a in root.findall("BaseForm/Attributes/Attribute") if a.get("id", "").isdigit())
    index = 1 + max(ids, default=0)
    content = f'<{kind} name="{name}" id="{index}">{datatype}</{kind}>'
    if not parent_id:
        content = f'<AdditionalColumns table="{table}">{content}</AdditionalColumns>'
    return insert(raw, root, parent, "", content, section=section), name


def add_command(raw, name, title):
    """A new command of the form. 1C shows its button even before the handler is assigned."""
    root = xml(raw)
    commands = root.findall("Commands/Command") + root.findall("BaseForm/Commands/Command")
    if any(c.get("name", "").casefold() == name.casefold() for c in commands):
        return raw
    # Own commands of a borrowed form are numbered like its own attributes.
    first = 1000000 if root.find("BaseForm") is not None else 0
    index = 1 + max((int(c.get("id")) for c in commands if c.get("id", "").isdigit()), default=0)
    index = max(index, first + 1)
    content = (f'<Command name="{name}" id="{index}"><Title xmlns:v8="http://v8.1c.ru/8.1/data/core"><v8:item><v8:lang>ru</v8:lang>'
               f'<v8:content>{escape(title or name)}</v8:content></v8:item></Title></Command>')
    return insert(raw, root, root, "", content, section="Commands")


def place(raw, spec, available, source_names=()):
    root = xml(raw)
    if isinstance(spec, dict) and isinstance(spec.get("dataPath"), str):
        spec = dict(spec, dataPath=data_path(spec["dataPath"].strip(), available))
    parent, content, name = form_controls.template(root, spec, available, source_names)
    raw = insert(raw, root, parent, spec.get("before", ""), content)
    if spec.get("command"):
        raw = add_command(raw, spec["command"], spec.get("title"))
    return raw, name


def check_conversion(root, item, kind):
    """Never carry an incompatible property or handler into the new control."""
    version = root.get("version", "2.20")
    old, new = (form_fields(version, tag) for tag in (item.tag, kind))
    if not old or not new:
        raise ValueError(tr("Неизвестный формат элемента формы"))
    unsupported = [p.tag for p in item if p.tag not in ("ContextMenu", "ExtendedTooltip", "Events")
                   and (p.tag not in old or p.tag not in new or old[p.tag].kind != new[p.tag].kind)]
    if item.find("Events") is not None:
        owner = form_events.owner_kind(root)
        signatures = [{row["event"]: (row["context"], row["args"])
                       for row in form_events.definitions(root, tag, owner)} for tag in (item.tag, kind)]
        for event in item.findall("Events/*"):
            key = event.get("name", "")
            if event.tag != "Event" or key not in signatures[0] or signatures[0][key] != signatures[1].get(key):
                unsupported.append(key or event.tag)
    if unsupported:
        raise ValueError(tr("Новый вид не поддерживает свойства или события: {names}",
                            {"names": ", ".join(unsupported)}))


def editable_control(raw, name, support, mode):
    name = existing_name(name)
    root = xml(raw)
    working = form_rename.controls(root)
    item = form_controls.find(working, name)
    if item in extension_forms.borrowed_items(root):
        raise ValueError(tr("Заимствованный элемент принадлежит основной форме"))
    refs = {root: "0"}
    parents = {}
    for parent in root.iter():
        for i, child in enumerate(parent):
            refs[child] = f"{refs[parent]}.{i}"
            parents[child] = parent
    ref = refs[item]
    if not mode or parents[item].tag != "ChildItems" or len(item.findall("DataPath")) > 1:
        raise ValueError(tr("Элемент формы недоступен для изменения"))
    if support.rules:
        nodes = inspect_xml(raw)["nodes"]
        support.annotate(nodes, mode)
        if any(not n["support"] and (n["id"] == ref or n["id"].startswith(ref + ".")) for n in nodes):
            raise ValueError(tr("Изменение запрещено правилами поддержки"))
    return root, item, ref, parents[parents[item]], working


def write_control_property(raw, root, item, ref, key, text):
    fields = form_fields(root.get("version", "2.20"), item.tag)
    if key not in fields or len(item.findall(key)) > 1:
        raise ValueError(tr("Элемент формы недоступен для изменения"))
    field = item.find(key)
    content = creation.formatted(text, ref.count(".") + 1)
    if field is None:
        if not text:
            return raw
        ranks = {tag: i for i, tag in enumerate(fields)}
        index = next((i for i, child in enumerate(item) if ranks.get(child.tag, len(fields)) > ranks[key]), None)
        return creation.insert(raw, ref, content, index, container=item.tag)
    address = f"{ref}.{list(item).index(field)}"
    start, end = _spans(raw, {address}, whole=True)[address]
    if b"<!" in raw[start:end] or b"<?" in raw[start:end]:
        raise ValueError(tr("Сложное содержимое свойства доступно только для просмотра"))
    if not text:
        start = len(raw[:start].rstrip())
    if b"\r\n" not in raw:
        content = content.replace("\r\n", "\n")
    return raw[:start] + content.encode() + raw[end:]


def visibility_roles(dump):
    try:
        source = getattr(dump, "sheet_configuration", None) if dump.external else dump
        return list(source.preview_configuration().roles) if source else []
    except OSError:
        return []


def read_visibility(field, roles):
    if field is None:
        return dict(common=True, roles={})
    if (field.attrib or (field.text or "").strip() or not len(field) or field[0].tag != "Common" or field[0].attrib
            or any(len(child) or child.text not in ("true", "false") or (child.tail or "").strip() for child in field)):
        return
    overrides = {}
    for child in field[1:]:
        prefix, _, role = child.get("name", "").partition(".")
        if (child.tag != "Value" or set(child.attrib) != {"name"} or prefix != "Role"
                or role not in roles or role in overrides):
            return
        overrides[role] = child.text == "true"
    return dict(common=field[0].text == "true", roles=overrides)


_PRINT = ("Print", "PrintImmediately", "PageSetup", "Preview")
_FORMAT = ("CopyToClipboard", "PasteFromClipboard", "SelectAll", "Undo", "Redo",
           "Bold", "Italic", "Underline", "TextColor", "BackColor", "Font", "SaveAs")
_COMMANDS = {
    "Table": ("Add", "Change", "Copy", "Delete", "MoveUp", "MoveDown", "Find", "OutputList"),
    "PDFDocumentField": ("Print",),
    "GraphicalSchemaField": _PRINT,
    "SpreadSheetDocumentField": _FORMAT + _PRINT + ("Find", "FindNext", "FindPrevious", "Save"),
    "FormattedDocumentField": _FORMAT + ("CutToClipboard", "Strikeout", "Print", "Preview"),
}


def command_options(kind, path, available):
    if kind == "Table":
        info = available.get(path, {})
        if info.get("dynamicList"):
            return dynamic_list.commands(info.get("mainTable", ""), info.get("posting"))
        if info.get("types") != ["v8:ValueTable"]:
            return ()
    return _COMMANDS.get(kind, ())


def read_commands(field, choices):
    if field is None:
        return []
    if field.attrib or (field.text or "").strip():
        return
    result = []
    for child in field:
        if (child.tag != "ExcludedCommand" or len(child) or child.attrib or (child.tail or "").strip()
                or child.text not in choices or child.text in result):
            return
        result.append(child.text)
    return result


def change_command_set(raw, spec, available, support, mode):
    if not isinstance(spec, dict) or spec.keys() != {"name", "excluded"}:
        raise ValueError(tr("Укажите элемент формы и новое значение"))
    root, item, ref, _, _ = editable_control(raw, spec["name"], support, mode)
    choices = command_options(item.tag, item.findtext("DataPath"), available)
    excluded = spec["excluded"]
    if not choices or read_commands(item.find("CommandSet"), choices) is None:
        raise ValueError(tr("Сложное содержимое свойства доступно только для просмотра"))
    if (not isinstance(excluded, list) or any(name not in choices for name in excluded)
            or len(set(excluded)) != len(excluded)):
        raise ValueError(tr("Проверьте состав команд элемента формы"))
    commands = "".join(f"<ExcludedCommand>{name}</ExcludedCommand>" for name in excluded)
    text = f"<CommandSet>{commands}</CommandSet>" if excluded else ""
    return write_control_property(raw, root, item, ref, "CommandSet", text), spec["name"]


def describe_control_settings(dump, raw, doc):
    doc["visibilityRoles"] = visibility_roles(dump)
    roles = set(doc["visibilityRoles"])
    explicit = {}
    for node in doc["nodes"]:
        if not node.get("orderGroup") or not node["support"] or node.get("extensionOrigin") in ("source", "borrowed"):
            continue
        if node["kind"] in _COMMANDS:
            commands = [p for p in node["props"] if p["key"] == "CommandSet"]
            paths = [p["value"] for p in node["props"] if p["key"] == "DataPath"]
            choices = command_options(node["kind"], paths[0] if paths else "", doc["formPaths"])
            if choices and len(commands) == 1 and len(paths) <= 1:
                prop = commands[0]
                if prop.get("implicit"):
                    prop.update(kind="commandSet", choices=list(choices), value="[]")
                else:
                    explicit[prop["id"]] = prop, choices
        fields = [p for p in node["props"] if p["key"] == "UserVisible"]
        if len(fields) != 1:
            continue
        field = fields[0]
        if field.get("implicit"):
            field.update(kind="userVisible", value='{"common":true,"roles":{}}')
        else:
            explicit[field["id"]] = field, None
    if explicit:
        root = xml(raw)
        for ref, (start, end) in _spans(raw, explicit, whole=True).items():
            if b"<!" in raw[start:end] or b"<?" in raw[start:end]:
                continue
            field = root
            for i in ref.split(".")[1:]:
                field = field[int(i)]
            prop, choices = explicit[ref]
            if choices:
                excluded = read_commands(field, choices)
                if excluded is not None:
                    prop.update(kind="commandSet", choices=list(choices), value=json.dumps(excluded))
            else:
                value = read_visibility(field, roles)
                if value:
                    prop.update(kind="userVisible", value=json.dumps(value, ensure_ascii=False))


def change_visibility(dump, raw, spec, support, mode):
    if not isinstance(spec, dict) or spec.keys() != {"name", "common", "roles"}:
        raise ValueError(tr("Укажите элемент формы и новое значение"))
    root, item, ref, _, _ = editable_control(raw, spec["name"], support, mode)
    allowed = set(visibility_roles(dump))
    roles, common = spec["roles"], spec["common"]
    if (not read_visibility(item.find("UserVisible"), allowed) or type(common) is not bool
            or not isinstance(roles, dict) or not roles.keys() <= allowed
            or not all(type(value) is bool for value in roles.values())):
        raise ValueError(tr("Проверьте пользовательскую видимость и роли конфигурации"))
    text = ""
    if not common or roles:
        values = "".join(f'<xr:Value name="Role.{role}">{str(value).lower()}</xr:Value>'
                         for role, value in roles.items())
        text = ('<UserVisible xmlns:xr="http://v8.1c.ru/8.3/xcf/readable">'
                f'<xr:Common>{str(common).lower()}</xr:Common>{values}</UserVisible>')
    return write_control_property(raw, root, item, ref, "UserVisible", text), spec["name"]


def _choice_caption(field, source, title):
    captions = {}
    if source is not None:
        for entry in field[source].find("Value/Presentation"):
            captions[entry[0].text] = entry[1].text or ""
    if title:
        captions["ru"] = title
    else:
        captions.pop("ru", None)
    if not captions:
        return "<Presentation/>"
    items = "".join(f"<v8:item><v8:lang>{escape(lang)}</v8:lang>"
                    f"<v8:content>{escape(text)}</v8:content></v8:item>" for lang, text in captions.items())
    return f"<Presentation>{items}</Presentation>".replace("\r", "&#13;")


def change_choices(raw, spec, available, support, mode, dump=None, owner=None):
    if not isinstance(spec, dict) or spec.keys() != {"name", "items"} or not isinstance(spec["items"], list):
        raise ValueError(tr("Укажите элемент формы и новое значение"))
    root, item, ref, _, _ = editable_control(raw, spec["name"], support, mode)
    available = dynamic_list.with_references(dump, available, [item.findtext("DataPath")], owner)
    allowed = form_controls.choice_types(item.findtext("DataPath"), available)
    field = item.find("ChoiceList")
    existing = [] if field is None else literal_choices(field)
    if (item.tag not in ("InputField", "RadioButtonField") or not allowed or existing is None
            or any(row["type"] not in allowed for row in existing)):
        raise ValueError(tr("Сложное содержимое свойства доступно только для просмотра"))
    rows = []
    for index, row in enumerate(spec["items"], 1):
        source = row.get("sourceIndex") if isinstance(row, dict) else None
        if (not isinstance(row, dict) or row.keys() - {"sourceIndex"} != {"type", "value", "title"}
                or ("sourceIndex" in row and (type(source) is not int or not 0 <= source < len(existing)))
                or not all(isinstance(v, str) and len(v) <= 65535 and not re.search(
                    r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", v)
                    for v in (row["type"], row["value"], row["title"]))
                or row["type"] not in allowed or not valid_choice(row["type"], row["value"])):
            raise ValueError(tr("Проверьте тип и значение в строке {index} списка выбора", {"index": index}))
        caption = _choice_caption(field, source, row["title"])
        value = escape(row["value"]).replace("\r", "&#13;")
        rows.append('<xr:Item><xr:Presentation/><xr:CheckState>0</xr:CheckState>'
                    f'<xr:Value xsi:type="FormChoiceListDesTimeValue">{caption}'
                    f'<Value xsi:type="{row["type"]}">{value}</Value></xr:Value></xr:Item>')
    ns = designer_xml.namespaces("xr v8 xs xsi", root.get("version", "2.20"))
    text = f'<ChoiceList{ns}>{"".join(rows)}</ChoiceList>' if rows else ""
    return write_control_property(raw, root, item, ref, "ChoiceList", text), spec["name"]


def change_control(raw, spec, key, available, support, mode, dump=None, owner=None):
    if not isinstance(spec, dict) or spec.keys() != {"name", key} or not isinstance(spec[key], str) or not spec[key]:
        raise ValueError(tr("Укажите элемент формы и новое значение"))
    name = spec["name"]
    root, item, ref, parent, working = editable_control(raw, name, support, mode)
    field = item.tag in form_controls.FIELDS
    if not field and (key == "dataPath" or item.tag not in form_controls.DECORATIONS):
        raise ValueError(tr("Выберите поле или декорацию формы"))
    kind = spec.get("kind", item.tag)
    path = spec.get("dataPath", item.findtext("DataPath", "")).strip()
    available = dynamic_list.with_references(dump, available, [path], owner)
    path = data_path(path, available)
    if kind not in (form_controls.FIELDS if field else form_controls.DECORATIONS) or key == "dataPath" and not path:
        raise ValueError(tr("Вид элемента не подходит к типу данных"))
    form_controls.check_placement(working, parent, available, path, kind,
                                  borrowed=root.find("BaseForm") is not None)
    if key == "dataPath":
        if item.find("ChoiceList") is not None and path != item.findtext("DataPath"):
            existing = literal_choices(item.find("ChoiceList"))
            allowed = form_controls.choice_types(path, available)
            if existing is None or any(row["type"] not in allowed for row in existing):
                raise ValueError(tr("Список выбора не соответствует новому пути к данным"))
        binding = item.find("DataPath")
        if binding is None:
            text = f"<DataPath>{escape(path)}</DataPath>"
            return creation.insert(raw, ref, text, 0 if len(item) else None, container=item.tag), name
        if binding.attrib:
            raise ValueError(tr("Сложное содержимое свойства доступно только для просмотра"))
        address = f"{ref}.{list(item).index(binding)}"
        start, end, prefix, suffix = _spans(raw, {address})[address]
        return raw[:start] + prefix + escape(path).encode() + suffix + raw[end:], name
    if kind == item.tag:
        return raw, name
    if item.find("CommandSet") is not None:
        choices = command_options(kind, path, available)
        if not choices or read_commands(item.find("CommandSet"), choices) is None:
            raise ValueError(tr("Проверьте состав команд элемента формы"))
    check_conversion(root, item, kind)
    # 仅替换首尾的标签名，保留原始命名空间前缀、属性、注释和内部节点。
    start, end = _spans(raw, {ref}, whole=True)[ref]
    fragment = raw[start:end]
    opening = re.match(rb"<([^\s/>]+)", fragment)
    qname = opening[1]
    target = qname[:-len(item.tag)] + kind.encode()
    if not fragment.endswith(b"/>"):
        closing = fragment.rindex(b"</") + 2
        fragment = fragment[:closing] + target + fragment[closing + len(qname):]
    return raw[:start + 1] + target + fragment[opening.end():] + raw[end:], name


def project(dump, rel, raw, structure, draft, support, mode, renames=None, pictures=None):
    if pictures is None:
        pictures = {}
    steps = structure.get("formSteps") if isinstance(structure, dict) else None
    if not isinstance(steps, list) or not steps or len(steps) > 128:
        raise ValueError(tr("От 1 до 128 структурных изменений формы за одно сохранение"))
    owner = form_owner(dump, rel, draft)
    available = owner_paths(dump, rel, raw, owner)
    original = source = None
    source_names = ()
    if b"<BaseForm" in raw and any(isinstance(s, dict) and ("element" in s or "editCommand" in s) for s in steps):
        source = extension_forms.original(dump, rel)
        if source:
            original = xml(source[1])
            if extension_forms.empty_snapshot(xml(raw).find("BaseForm")):
                source_names = {n.get("name").casefold() for n in form_rename.controls(original)}
    cfg = None
    for step in steps:
        if not isinstance(step, dict):
            raise ValueError(tr("Неверные параметры добавления"))
        changes, orders, removed = step.get("changes", {}), step.get("orders", {}), step.get("removed", [])
        if not isinstance(changes, dict) or not isinstance(orders, dict) or not isinstance(removed, list):
            raise ValueError(tr("Неверные изменения формы"))
        if changes or orders or removed:
            if not all(isinstance(s, str) for s in removed):
                raise ValueError(tr("Неверные элементы для удаления"))
            raw = checked_patch(raw, changes, orders, support, mode, removed, dump=dump)
        if len(step.keys() & {"move", "purpose", "attribute", "attributeType", "removeAttribute", "renameAttribute",
                              "dynamicList", "appearance", "renameItem", "element", "changeKind", "changeDataPath",
                              "changeVisibility", "changeChoices", "changeCommandSet", "editCommand"}) != 1:
            raise ValueError(tr("За один шаг можно выполнить только одну операцию формы"))
        if b"<BaseForm" in raw:
            if "purpose" in step:
                raise ValueError(tr("Назначение заимствованной формы определено основной конфигурацией"))
            spec = step.get("attribute", step.get("renameAttribute"))
            if isinstance(spec, dict) and not spec.get("table"):
                check_name(creation.validate_name(spec.get("newName", spec.get("name"))),
                           (n["name"] for n in extension_forms.base_attributes(dump, rel, xml(raw))))
        if "attribute" in step or "attributeType" in step:
            if cfg is None:
                cfg = creation.type_owner(dump)
            editing = "attributeType" in step
            before = raw
            raw, name = attribute_step(raw, step["attributeType" if editing else "attribute"], cfg, editing, support, mode, available, dump)
            available = owner_paths(dump, rel, raw, owner)
            if editing:
                table = step["attributeType"].get("table")
                # The IDE does not know all fields of a type: with the same type they all stay.
                if value_types(before, table, name) != value_types(raw, table, name):
                    raw = drop_lost_fields(raw, table, name, available)
        elif "changeKind" in step or "changeDataPath" in step:
            key = "kind" if "changeKind" in step else "dataPath"
            spec = step["changeKind" if key == "kind" else "changeDataPath"]
            raw, name = change_control(raw, spec, key, available, support, mode, dump, owner)
        elif "changeVisibility" in step:
            raw, name = change_visibility(dump, raw, step["changeVisibility"], support, mode)
        elif "editCommand" in step:
            raw, name = form_commands.edit(raw, step["editCommand"], support, mode, original)
        elif "changeCommandSet" in step:
            raw, name = change_command_set(raw, step["changeCommandSet"], available, support, mode)
        elif "changeChoices" in step:
            raw, name = change_choices(raw, step["changeChoices"], available, support, mode, dump, owner)
        elif "appearance" in step:
            appearance_source = extension_forms.original(dump, rel) if b"<BaseForm" in raw else None
            spec = step["appearance"]
            parts = spec.get("parts") if isinstance(spec, dict) else None
            fields = appearance_fields(dump, rel, raw, draft, appearance_source) if isinstance(parts, dict) and "filter" in parts else None
            raw = form_appearance.update(raw, spec, support, mode, appearance_source, fields)
            name = None
        elif "dynamicList" in step:
            spec = step["dynamicList"]
            if (not isinstance(spec, dict) or not mode or "name" not in spec or len(spec) < 2
                    or spec.keys() != {"name", "removeAlways"} and (
                        spec.keys() - {"name", "settings", "sections", "userSettings"}
                        or not all(isinstance(v, dict) for k, v in spec.items() if k != "name"))):
                raise ValueError(tr("Настройки списка недоступны для изменения"))
            name = existing_name(spec["name"])
            node = form_field(inspect_xml(raw)["nodes"], "0", "Attribute", name, support, mode)
            added_paths = set()
            if "removeAlways" in spec:
                available = owner_paths(dump, rel, raw, owner)
                lost = available.get(name, {}).get("lostAlways")
                if not lost or lost != spec["removeAlways"]:
                    raise ValueError(tr("Состав полей изменился. Проверьте список заново."))
                raw = drop_lost_fields(raw, None, name, available, lost_always=lost)
            else:
                root = xml(raw)
                attr = list_sections.locate(root, node["id"])
                previous_key = attr.findtext("Settings/KeyType")
                raw = dynamic_list.update(raw, root, node, spec.get("settings"), dump)
                if "sections" in spec:
                    raw = list_sections.update(raw, node["id"], spec["sections"], dump)
                    if "always" in spec["sections"]:
                        # Общий реквизит или поле сложного запроса может отсутствовать в дереве.
                        added_paths = set(spec["sections"]["always"]).difference(e.text for e in attr.findall("UseAlways/Field"))
                if "userSettings" in spec:
                    raw = list_sections.set_user_settings(raw, node["id"], spec["userSettings"])
                if "groups" in spec.get("sections", {}) or "keyType" in spec.get("settings", {}):
                    list_sections.check_grouping(raw, node["id"], previous_key, spec.get("sections", {}))
            available = owner_paths(dump, rel, raw, owner)
            current = dynamic_list.with_references(dump, available, added_paths, owner)
            for path in added_paths:
                if current.get(path, {}).get("table") != name or current[path].get("listParameter"):
                    raise ValueError(tr("Колонка не принадлежит этой таблице"))
        elif "removeAttribute" in step or "renameAttribute" in step:
            remove = "removeAttribute" in step
            raw, name = update_attribute(raw, step["removeAttribute" if remove else "renameAttribute"], remove, support, mode, available)
            available = owner_paths(dump, rel, raw, owner)
        elif "renameItem" in step:
            spec = step["renameItem"]
            raw, renamed = form_rename.rename(dump, rel, raw, spec, support, mode)
            for picture_owner, filename in list(pictures):
                if picture_owner in renamed:
                    pictures[renamed[picture_owner], filename] = pictures.pop((picture_owner, filename))
            if renames is not None:
                renames.append((spec, renamed))
            name = spec["newName"]
        elif "move" in step:
            raw = move(raw, step["move"], support, mode)
            name = None
        elif "purpose" in step:
            parts = rel.split("/")
            if (dump.external or len(parts) != 6 or parts[0] != "Documents" or parts[2] != "Forms"
                    or "element" in step):
                raise ValueError(tr("Нужна форма документа"))
            creation.owner_chain(dump, "/".join(parts[:4]) + ".xml")
            saved_owner = form_owner(dump, rel, None) if draft else owner
            if saved_owner is None or saved_owner.findtext("Properties/Name") != parts[1]:
                raise ValueError(tr("Неверный владелец формы"))
            raw = managed_forms.change_document_purpose(raw, saved_owner, step["purpose"])
            available = owner_paths(dump, rel, raw, owner)
            name = None
        else:
            element = step["element"]
            if "borrowMain" in step:
                main = creation.validate_name(step["borrowMain"])
                if (not source or original is None or extension_forms.empty_snapshot(xml(raw).find("BaseForm"))
                        or not any(a.get("name") == main and a.findtext("MainAttribute") == "true"
                                   for a in original.findall("Attributes/Attribute"))):
                    raise ValueError(tr("Проверьте главный реквизит и обновите заимствованную форму"))
                raw = extension_forms.borrowed_form_xml(source[0].path(rel), "Form", raw, main)
                available = owner_paths(dump, rel, raw, owner)
            command = element.get("command") if isinstance(element, dict) else None
            if command and original is not None:
                own, main = ({c.get("name", "").casefold() for c in part.findall("Commands/Command")}
                             for part in (xml(raw), original))
                if str(command).casefold() in main - own:
                    raise ValueError(tr("Команда \"{command}\" принадлежит основной форме. Укажите другое имя.", {'command': format(command)}))
            if support.rules and isinstance(element, dict) and element.get("parent"):
                nodes = inspect_xml(raw)["nodes"]
                support.annotate(nodes, mode)
                if any(n["kind"] in form_controls.KINDS and n["name"] == element["parent"] and not n["support"] for n in nodes):
                    raise ValueError(tr("Размещение в этом контейнере запрещено правилами поддержки"))
            if isinstance(element, dict) and "paste" in element:
                if not mode:
                    raise ValueError(tr("Форма доступна только для чтения"))
                root, parent, content, name = form_clipboard.paste(dump, rel, raw, element, available, pictures)
                raw = insert(raw, root, parent, element.get("before", ""), content, preserve_lf=True)
            else:
                requested = []
                if isinstance(element, dict):
                    requested.append(element.get("dataPath"))
                    for key in ("columns", "dataPaths"):
                        if isinstance(element.get(key), list):
                            requested.extend(element[key])
                current = dynamic_list.with_references(dump, available, requested, owner)
                raw, name = place(raw, element, current, source_names)
        # Later property and selection IDs are positional. Owner edits can change generated columns.
        if "previewRevision" in step and step["previewRevision"] != sha256(raw).hexdigest():
            raise ValueError(tr("Состав реквизитов изменился. Отмените добавление элемента и повторите его."))
    return raw, name, available
