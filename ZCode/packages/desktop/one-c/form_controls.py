"""Typed ChildItems and the auxiliary XML emitted by the managed form designer."""
from language import tr
from xml.sax.saxutils import escape

import choice_forms
import form_composer
from data_types import FORM_GROUPS
from creation import validate_name
from designer_xml import namespaces


LAYOUT = ("UsualGroup", "InvisibleGroup", "Pages", "CommandBar", "InputField", "Button", "Table",
          "LabelDecoration", "PictureDecoration", "FormItemAddition")
PANELS = {"AutoCommandBar", "CommandBar", "ContextMenu", "ButtonGroup", "Popup", "SearchControlAddition"}
KINDS = {
    **dict.fromkeys(("Form", "UsualGroup", "Page"), LAYOUT),
    **dict.fromkeys(sorted(PANELS), ("ButtonGroup", "Popup", "Button", "FormItemAddition")),
    **dict.fromkeys(("Table", "ColumnGroup"), ("ColumnGroup", "InputField")),
    "Pages": ("Page",),
}
NAMES = {
    "UsualGroup": "Группа", "InvisibleGroup": "Группа", "Pages": "Группа", "CommandBar": "Группа",
    "Page": "Страница", "InputField": "Поле", "Button": "Кнопка", "Table": "Таблица",
    "LabelDecoration": "Декорация", "PictureDecoration": "Декорация", "FormItemAddition": "ДополнениеЭлементаФормы",
    "ColumnGroup": "Группа", "Popup": "Подменю", "ButtonGroup": "ГруппаКнопок",
}
ADDITIONS = {
    "SearchStringRepresentation": ("SearchStringAddition", "СтрокаПоиска"),
    "ViewStatusRepresentation": ("ViewStatusAddition", "СостояниеПросмотра"),
    "SearchControl": ("SearchControlAddition", "УправлениеПоиском"),
}
MENU = ("ContextMenu", "КонтекстноеМеню")
TIP = ("ExtendedTooltip", "РасширеннаяПодсказка")
TABLE = (MENU, ("AutoCommandBar", "КоманднаяПанель"), TIP)

FIELDS = {
    "InputField": tr.mark("Поле ввода"), "LabelField": tr.mark("Поле надписи"), "CheckBoxField": tr.mark("Поле флажка"),
    "RadioButtonField": tr.mark("Поле переключателя"), "PictureField": tr.mark("Поле картинки"),
    "HTMLDocumentField": tr.mark("Поле HTML документа"), "TextDocumentField": tr.mark("Поле текстового документа"),
    "SpreadSheetDocumentField": tr.mark("Поле табличного документа"),
    "FormattedDocumentField": tr.mark("Поле форматированного документа"), "PDFDocumentField": tr.mark("Поле PDF документа"),
    "CalendarField": tr.mark("Поле календаря"), "PeriodField": tr.mark("Поле периода"),
    "ProgressBarField": tr.mark("Поле индикатора"), "TrackBarField": tr.mark("Поле полосы регулирования"),
    "ChartField": tr.mark("Поле диаграммы"), "GanttChartField": tr.mark("Поле диаграммы Ганта"),
    "DendrogramField": tr.mark("Поле дендрограммы"), "GraphicalSchemaField": tr.mark("Поле графической схемы"),
    "GeographicalSchemaField": tr.mark("Поле географической схемы"), "PlannerField": tr.mark("Поле планировщика"),
}
DECORATIONS = {"LabelDecoration": tr.mark("Надпись"), "PictureDecoration": tr.mark("Картинка")}
_FIXED_KINDS = {
    "UsualGroup": tr.mark("Обычная группа"), "Page": tr.mark("Страница"), "Pages": tr.mark("Страницы"),
    "CommandBar": tr.mark("Командная панель"), "Popup": tr.mark("Подменю"),
    "ButtonGroup": tr.mark("Группа кнопок"), "ColumnGroup": tr.mark("Группа колонок"),
    "SearchStringAddition": tr.mark("Отображение строки поиска"),
    "ViewStatusAddition": tr.mark("Отображение состояния просмотра"),
    "SearchControlAddition": tr.mark("Управление поиском"),
}
_LEGACY = {"LableField": "LabelField", "LableDecoration": "LabelDecoration"}
ELEMENT_TYPES = {
    **dict.fromkeys(FIELDS, tr.mark("Поле")), **dict.fromkeys(DECORATIONS, tr.mark("Декорация")),
    **dict.fromkeys(("UsualGroup", "Pages", "Page", "CommandBar", "AutoCommandBar", "ButtonGroup",
                     "ColumnGroup", "Popup", "ContextMenu"), "Группа"),
    **dict.fromkeys((tag for tag, _ in ADDITIONS.values()), tr.mark("Дополнение элемента формы")),
    "Button": tr.mark("Кнопка"), "Table": tr.mark("Таблица"),
}
_SPECIALIZED = {
    "SpreadsheetDocument": "SpreadSheetDocumentField", "TextDocument": "TextDocumentField",
    "FormattedDocument": "FormattedDocumentField", "PDFDocument": "PDFDocumentField",
    "Picture": "PictureField", "Chart": "ChartField", "GanttChart": "GanttChartField",
    "Dendrogram": "DendrogramField", "FlowchartContextType": "GraphicalSchemaField",
    "GeographicalSchema": "GeographicalSchemaField", "Planner": "PlannerField",
}
_COLUMNS = {"InputField", "LabelField", "CheckBoxField", "PictureField", "ProgressBarField"}
_PRIMITIVE_KINDS = {
    "string": ("RadioButtonField", "PictureField", "HTMLDocumentField", "TextDocumentField"),
    "decimal": ("CheckBoxField", "RadioButtonField", "PictureField", "ProgressBarField", "TrackBarField"),
    "dateTime": ("CalendarField",),
    "boolean": ("CheckBoxField", "PictureField"),
    "StandardPeriod": ("PeriodField",),
    "Color": (), "Font": (), "Null": (), "Border": (), "TypeDescription": (),
    "StandardBeginningDate": (), "ValueListType": (), "Field": (),
}


def kinds_for(info):
    """Keep Designer order. XML prefixes for platform types can be generated per document."""
    if info.get("listPart"):
        return {"Table": tr("Таблица"), "InputField": tr("Поле ввода")}
    types = info.get("baseTypes", info.get("types", ()))
    if info["kind"] == "Table" and not (len(types) == 1 and types[0].split(":")[-1] == "ValueListType"):
        return {"Table": tr("Таблица")}
    value = types[0].split(":")[-1] if len(types) == 1 else {
        "Дата": "dateTime", "Строка": "string", "Число": "decimal", "Булево": "boolean",
    }.get(info.get("dataType"))
    kind = (value or "").partition(".")[0]
    if value in ("SettingsComposer", "ConstantsSet") or (kind.endswith("Object") and kind in FORM_GROUPS):
        return {}
    if value in ("ValueTable", "ValueTree", "DynamicList", "Filter"):
        return {} if info.get("table") else {"Table": tr("Таблица")}
    if value in ("FormattedString", "UUID", "Type"):
        kinds = ["LabelField"]
    elif value in _SPECIALIZED:
        kinds = [_SPECIALIZED[value]]
    elif len(types) > 1 or (not types and not info.get("dataType")) or (
            value and (value.endswith("Ref") or value.startswith("Characteristic."))):
        kinds = ["InputField", "LabelField"]
    else:
        if not value and info["kind"] == "CheckBoxField":
            value = "boolean"
        kinds = ["InputField", "LabelField", *_PRIMITIVE_KINDS.get(value, ("RadioButtonField",))]
    result = {key: tr(FIELDS[key]) for key in kinds if not info.get("table") or key in _COLUMNS}
    if info.get("table") and value == "decimal" and not info.get("listField"):
        result.pop("ProgressBarField", None)
    if value == "ValueListType" and not info.get("table"):
        result["Table"] = tr("Таблица")
    return result


def allowed_kinds(info):
    # 延迟展开的引用列没有快照中的 kinds，放置和粘贴必须使用同一套类型规则。
    return info["kinds"] if "kinds" in info else kinds_for(info)


def choice_types(path, available):
    values = ("xs:string", "xs:decimal", "xs:boolean", "xs:dateTime")
    if not path:
        return values
    data = available.get(path, {})
    types = data.get("baseTypes") or data.get("types") or [{"Строка": "xs:string", "Булево": "xs:boolean",
                                    "Число": "xs:decimal", "Дата": "xs:dateTime"}.get(data.get("dataType"))]
    return tuple(t for t in values if t in types)


_LIST_ONLY = frozenset("""
    AutoRefresh AutoRefreshPeriod Period ChoiceFoldersAndItems RestoreCurrentRow TopLevelParent
    ShowRoot AllowRootChoice AllowGettingCurrentRowURL UpdateOnDataChange UserSettingsGroup
""".split())
_OTHER_TABLES = frozenset("""
    ViewMode ComplexSettingsViewMode SettingsNamedItemDetailedRepresentation RowFilter TreeSpecialSearch
""".split())


def table_properties(node, paths):
    path = next((p["value"] for p in node["props"] if p["key"] == "DataPath"), "")
    info = paths.get(path)
    if not info:
        return
    types = info.get("baseTypes", info.get("types", ()))
    source = types[0].split(":")[-1] if len(types) == 1 else ""
    if info.get("dynamicList") or info.get("mainList") or source == "DynamicList":
        hidden = _OTHER_TABLES
    elif info.get("listPart") or source in ("ValueTable", "ValueTree", "ValueListType") or info.get("member"):
        hidden = _LIST_ONLY
    else:
        return
    # 按来源只过滤隐式属性。已写入 XML 的值必须可见，用户才能检查或重置它们。
    node["props"] = [p for p in node["props"] if not p.get("implicit") or p["key"] not in hidden]


def describe(doc):
    """Attach structural properties to the outgoing snapshot, never to the generic XML patcher."""
    doc["formFieldKinds"] = {key: tr(label) for key, label in FIELDS.items()}
    doc["formColumnKinds"] = {key: label for key, label in doc["formFieldKinds"].items() if key in _COLUMNS}
    nodes = {n["id"]: n for n in doc["nodes"]}
    for node in nodes.values():
        stored = node["kind"]
        kind = _LEGACY.get(stored, stored)
        if kind not in ELEMENT_TYPES:
            continue
        family = ELEMENT_TYPES[kind]
        node["elementType"] = tr(family, meaning="form" if family == "Группа" else None)
        if kind == "Table":
            table_properties(node, doc["formPaths"])
        editable = stored == kind and node["support"] and node.get("extensionOrigin") not in ("source", "borrowed")
        if kind in _FIXED_KINDS:
            choices = {kind: tr(_FIXED_KINDS[kind])}
        elif kind not in FIELDS and kind not in DECORATIONS:
            continue
        elif stored != kind:
            choices = {stored: tr((FIELDS | DECORATIONS)[kind])}
        elif kind in DECORATIONS:
            choices = {key: tr(label) for key, label in DECORATIONS.items()}
        else:
            paths = [p for p in node["props"] if p["key"] == "DataPath"]
            if len(paths) == 1 and editable:
                paths[0]["kind"] = "dataPath"
            path = paths[0]["value"] if paths else ""
            column = nodes.get(node["parent"], {}).get("kind") in ("Table", "ColumnGroup")
            if column:
                node["formColumn"] = True
            if path:
                choices = {k: label for k, label in doc["formPaths"].get(path, {}).get("kinds", {}).items()
                           if k in FIELDS}
            else:
                choices = doc["formColumnKinds" if column else "formFieldKinds"]
            if kind not in choices:
                choices = {kind: tr(FIELDS[kind]), **choices}
            if kind in ("InputField", "RadioButtonField") and editable and node.get("orderGroup"):
                lists = [p for p in node["props"] if p["key"] == "ChoiceList"]
                allowed = choice_types(path, doc["formPaths"])
                if len(lists) == 1 and allowed and len(paths) <= 1:
                    prop = lists[0]
                    rows = [] if prop.get("implicit") else prop.get("choiceItems")
                    if rows is not None and all(r["type"] in allowed for r in rows):
                        prop.update(kind="choiceList", choiceItems=rows, valueTypes=allowed)
        node["props"].insert(1, dict(id=node["id"] + ":ElementKind", key="ElementKind", label="Вид",
                                    group="Основные", value=stored, display=choices[stored], choices=choices,
                                    kind="choice" if editable and len(choices) > 1 else "readonly"))


def main_list_binding(path):
    # The form supplies the commands and search for its main list.
    return ("<Representation>List</Representation><CommandBarLocation>None</CommandBarLocation>"
            f"<DefaultItem>true</DefaultItem><DataPath>{escape(path)}</DataPath><ShowCommandBar>false</ShowCommandBar>")


def settings_table_binding(path, part):
    tree = part in ("Filter", "Parameters")
    layout = "Tree" if tree else "List"
    parts = [f"<Representation>{layout}</Representation><Autofill>true</Autofill>"]
    if part == "ConditionalAppearance":
        parts.append("<RowSelectionMode>Row</RowSelectionMode>")
    elif part == "Parameters":
        parts.append("<Width>50</Width><SelectionMode>SingleRow</SelectionMode>")
    else:
        parts.append("<Width>60</Width>")
    if tree:
        parts.append("<InitialTreeView>ExpandAllLevels</InitialTreeView>")
    if part != "Parameters":
        parts.append("<EnableStartDrag>true</EnableStartDrag><EnableDrag>true</EnableDrag>")
    parts.append(f"<DataPath>{escape(path)}</DataPath><ShowCommandBar>auto</ShowCommandBar>")
    if part == "Filter":
        parts.append("<ViewMode>All</ViewMode>")
    if part in ("Filter", "ConditionalAppearance"):
        parts.append("<SettingsNamedItemDetailedRepresentation>false</SettingsNamedItemDetailedRepresentation>")
    return "".join(parts)


def list_table_defaults():
    return ('<AutoRefresh>false</AutoRefresh><AutoRefreshPeriod>60</AutoRefreshPeriod>'
            f'<Period{namespaces("v8 xsi", "2.20")}><v8:variant xsi:type="v8:StandardPeriodVariant">Custom</v8:variant>'
            '<v8:startDate>0001-01-01T00:00:00</v8:startDate><v8:endDate>0001-01-01T00:00:00</v8:endDate></Period>'
            '<ChoiceFoldersAndItems>Items</ChoiceFoldersAndItems><RestoreCurrentRow>false</RestoreCurrentRow>'
            f'<TopLevelParent{namespaces("xsi", "2.20")} xsi:nil="true"/><ShowRoot>true</ShowRoot>'
            '<AllowRootChoice>false</AllowRootChoice><UpdateOnDataChange>Auto</UpdateOnDataChange>'
            '<AllowGettingCurrentRowURL>true</AllowGettingCurrentRowURL>')


def table_command_bar(attrs, main_list):
    if main_list:
        return f"<AutoCommandBar {attrs}><Autofill>false</Autofill></AutoCommandBar>"
    return f"<AutoCommandBar {attrs}/>"


def controls(root):
    return [node for section in root if section.tag in ("AutoCommandBar", "ChildItems")
            for node in section.iter() if node.get("name")]


def find(items, name):
    found = [c for c in items if c.get("name") == name]
    if len(found) != 1:
        raise ValueError(tr("Элемент формы отсутствует или его имя неоднозначно · {name}", {'name': name}))
    return found[0]


def companions(kind):
    if kind == "Table":
        return TABLE
    if kind in FIELDS or kind in DECORATIONS or kind == "FormItemAddition":
        return (MENU, TIP)
    return (TIP,)


def reserved_names(kind, candidate):
    yield candidate
    for _, suffix in companions(kind):
        yield candidate + suffix
    if kind == "Table":
        for _, suffix in ADDITIONS.values():
            yield from reserved_names("FormItemAddition", candidate + suffix)


def check_placement(working, parent, available, path, kind, *, borrowed):
    info = available.get(path) if path else None
    if path and not info:
        message = tr("Путь к данным не найден. Проверьте имя и сохраните новые реквизиты объекта.")
        if borrowed:
            message += " " + tr("Чтобы добавить используемые поля, повторите borrow_metadata с mainAttribute=Form.")
        raise ValueError(message)
    if info:
        if kind not in allowed_kinds(info):
            raise ValueError(tr("Вид элемента не подходит к типу данных"))
        if info["table"]:
            if parent.tag not in ("Table", "ColumnGroup"):
                raise ValueError(tr("Разместите колонку в таблице с путём {value}", {'value': info["table"]}))
            table = next((c for c in working if c.tag == "Table" and parent in c.iter()), None)
            if table is None or table.findtext("DataPath") != info["table"]:
                raise ValueError(tr("Колонка не принадлежит этой таблице"))
        elif parent.tag in ("Table", "ColumnGroup"):
            raise ValueError(tr("В таблицу можно добавить только её колонки"))
    if parent.tag in ("Table", "ColumnGroup") and kind in FIELDS and kind not in _COLUMNS:
        raise ValueError(tr("Этот вид поля нельзя разместить в таблице"))
    placement = "InputField" if kind in FIELDS else kind
    if placement not in KINDS.get(parent.tag, ()):
        raise ValueError(tr("Элемент этого вида нельзя разместить в выбранном контейнере"))


def template(root, spec, available, source_names=()):
    if not isinstance(spec, dict) or not all(isinstance(v, str) for k, v in spec.items() if k not in ("dataPaths", "columns")):
        raise ValueError(tr("Проверьте параметры элемента формы"))
    working = controls(root)
    parent = find(working, spec["parent"]) if spec.get("parent") else root
    paths = spec.get("dataPaths")
    if "dataPaths" in spec:
        if (not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p for p in paths)
                or spec.keys() - {"dataPaths", "parent", "before"}):
            raise ValueError(tr("Проверьте пути к данным"))
    path = spec.get("dataPath", "").strip()
    available = choice_forms.for_placement(root, available, paths or [path])
    kind = spec.get("kind") or available.get(path, {}).get("kind")
    base = root.find("BaseForm")
    selected = spec.get("columns")
    if "columns" in spec:
        if not path and parent.tag in ("Table", "ColumnGroup") and not spec.keys() - {"columns", "parent", "before"}:
            table = next((c for c in working if c.tag == "Table" and parent in c.iter()), None)
            source_path = table.findtext("DataPath") if table is not None else None
            paths = selected
            if not paths:
                raise ValueError(tr("Проверьте колонки динамического списка"))
        else:
            source_path = path if kind == "Table" and not paths else None
        if (not available.get(source_path, {}).get("dynamicList") or not isinstance(selected, list)
                or not all(isinstance(p, str) and available.get(p, {}).get("table") == source_path for p in selected)
                or len(set(selected)) != len(selected)):
            raise ValueError(tr("Проверьте колонки динамического списка"))
    if not paths:
        check_placement(working, parent, available, path, kind, borrowed=base is not None)
    source = spec.get("source", "")
    addition = spec.get("additionType") or "SearchStringRepresentation"
    if kind == "FormItemAddition":
        if addition not in ADDITIONS or source and find(working, source).tag != "Table":
            raise ValueError(tr("Выберите тип дополнения и таблицу формы"))
    elif source or spec.get("additionType"):
        raise ValueError(tr("Источник дополнения доступен только для дополнения формы"))
    command = spec.get("command", "")
    if command:
        validate_name(command)
        if kind != "Button":
            raise ValueError(tr("Команда доступна только для кнопки"))
        command = next((c.get("name") for c in root.findall("Commands/Command")
                        if c.get("name", "").casefold() == command.casefold()), command)

    # Deleted inherited elements may still occupy names and IDs in the base snapshot.
    all_items = working + (controls(base) if base is not None else [])
    taken = {n.get("name").casefold() for n in all_items}
    taken.update(source_names)
    highest = max((int(e.get("id")) for e in all_items if e.get("id", "").isdigit()), default=0)

    def tag_name(key):
        nonlocal highest
        highest += 1
        return f'name="{key}" id="{highest}"'

    def unique(kind, name, field, key):
        stem = validate_name(name or field.get("controlName") or key.split(".")[-1]
                             or ("Поле" if kind in FIELDS else NAMES[kind]))
        number = 0 if name or key else 1
        while True:
            suffix = str(number) if number else ""
            candidate = stem[:80-len(suffix)] + suffix
            names = {value.casefold() for value in reserved_names(kind, candidate)}
            if taken.isdisjoint(names):
                taken.update(names)
                return candidate
            if name:
                raise ValueError(tr("Имя элемента уже занято — {name}", {'name': name}))
            number += 1

    def auxiliary(kind, name, main_list=False):
        return "".join(table_command_bar(tag_name(name + suffix), main_list) if tag == "AutoCommandBar"
                       else f'<{tag} {tag_name(name + suffix)}/>' for tag, suffix in companions(kind))

    def addition_source(table, mode):
        return f"<AdditionSource><Item>{escape(table)}</Item><Type>{mode}</Type></AdditionSource>"

    def build(kind, key="", name="", title=""):
        nonlocal highest
        field = available[key] if key else {}
        candidate = unique(kind, name, field, key)
        tag = {"InvisibleGroup": "UsualGroup", "FormItemAddition": ADDITIONS[addition][0]}.get(kind, kind)
        parts = [f"<{tag} {tag_name(candidate)}>"]
        main_list = field.get("mainList", False)
        # 保存后的主列表不一定保留向导标记，不能套用附加列表的选择设置。
        secondary = field.get("dynamicList") and not field.get("mainAttribute") and not main_list
        if field.get("choice"):
            parts.append(choice_forms.binding(key, field["choice"]))
        elif kind == "Table" and field.get("composerParent"):
            parts.append(form_composer.binding(key, root.get("version")))
        elif main_list:
            parts.append(main_list_binding(key))
        elif field.get("listPart"):
            if kind == "Table":
                parts.append(settings_table_binding(key, field["listPart"]))
            else:
                parts.append(f"<DataPath>{escape(key)}</DataPath><ExtendedEditMultipleValues>true</ExtendedEditMultipleValues>")
        elif secondary:
            parts.append("<UseAlternationRowColorBWA>true</UseAlternationRowColorBWA>"
                         f"<EnableStartDrag>true</EnableStartDrag><DataPath>{escape(key)}</DataPath>")
            if field["mainTable"]:
                parts.append(f"<RowPictureDataPath>{escape(key)}.DefaultPicture</RowPictureDataPath>")
        elif key:
            parts.append(f"<DataPath>{escape(key)}</DataPath>")
        if field.get("editOnInput"):
            parts.append("<EditMode>EnterOnInput</EditMode><AutoEditMode>true</AutoEditMode>")
        if field.get("defaultItem"):
            parts.append("<DefaultItem>true</DefaultItem>")
        if kind == "Button":
            style = "CommandBarButton" if parent.tag in PANELS else "UsualButton"
            parts.append(f"<Type>{style}</Type><CommandName>{'Form.Command.' + command if command else '0'}</CommandName>")
        if kind == "FormItemAddition" and source:
            parts.append(addition_source(source, addition))
        value = title or field.get("sourceTitle") or field.get("title") or (name if kind == "UsualGroup" else "")
        if kind == "LabelDecoration" and not value:
            value = candidate
        if len(value) > 4096:
            raise ValueError(tr("Слишком длинный заголовок"))
        if value:
            formatted = ' formatted="false"' if kind in ("LabelDecoration", "PictureDecoration") else ""
            parts.append(f'<Title{formatted} xmlns:v8="http://v8.1c.ru/8.1/data/core"><v8:item><v8:lang>ru</v8:lang>'
                         f'<v8:content>{escape(value)}</v8:content></v8:item></Title>')
        if kind in ("UsualGroup", "InvisibleGroup"):
            parts.append("<Group>Vertical</Group>")
        if kind == "InvisibleGroup":
            parts.append("<Representation>None</Representation><ShowTitle>false</ShowTitle>")
        if field.get("enum") and kind == "InputField":
            parts.append("<DropListButton>true</DropListButton><QuickChoice>true</QuickChoice>")
        if secondary:
            parts.append(list_table_defaults())
        parts.append(auxiliary(kind, candidate, main_list))
        if field.get("editOnInput"):
            highest += 1  # Designer leaves one ID between successive list columns.
        if kind == "Table":
            for mode, (child, suffix) in ADDITIONS.items():
                control = candidate + suffix
                parts.extend([f"<{child} {tag_name(control)}>", addition_source(candidate, mode),
                              auxiliary("FormItemAddition", control), f"</{child}>"])
            if key:
                keys = selected
                if field.get("dropList") and field.get("choice"):
                    highest += 8  # Designer reserves eight IDs after the search controls on drop.
                    if keys is None:
                        keys = field["choice"]["columns"]
                if keys is None:
                    keys = [col for col, meta in available.items() if meta["table"] == key and not meta.get("standard")
                            and not meta.get("nested") and meta.get("kinds", True)]
                columns = [build(available[col]["kind"], col)[0] for col in keys]
                if columns:
                    parts.extend(["<ChildItems>", *columns, "</ChildItems>"])
        parts.append(f"</{tag}>")
        return "".join(parts), candidate

    if paths:
        # One set of names and IDs for the entire insertion, including generated columns.
        fragments, names, skipped = [], [], []
        tables = set()
        for key in dict.fromkeys(paths):
            field = available.get(key, {})
            if field.get("table") in tables:
                continue
            try:
                check_placement(working, parent, available, key, field.get("kind"), borrowed=base is not None)
                fragment, name = build(field["kind"], key)
            except ValueError as error:
                if selected is not None:
                    raise
                skipped.append(f"{key} — {error}")
                continue
            fragments.append(fragment)
            names.append(name)
            if field["kind"] == "Table":
                tables.add(key)
        if not names:
            raise ValueError(tr("Не удалось добавить поля. {join}", {'join': (" · ".join(skipped))}))
        return parent, "".join(fragments), dict(names=names, skipped=skipped)

    content, name = build(kind, path, spec.get("name", ""), spec.get("title", ""))
    return parent, content, name
