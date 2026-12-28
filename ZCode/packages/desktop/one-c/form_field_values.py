"""Simple Designer values with nested XML for managed form fields."""

import json
import re
from xml.sax.saxutils import escape

import designer_xml
from language import tr
from xml_schema import Field


PICTURES = {"ChoiceButtonPicture", "ValuesPicture", "HeaderPicture", "FooterPicture", "RowsPicture",
            "MultipleValuesPicture", "BackPicture"}
NESTED = PICTURES | {"Border", "TypeLink"}
_CONTROL_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
_NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"
_BORDERS = {
    "WithoutBorder": tr.mark("Нет рамки"), "Single": tr.mark("Одинарная"),
    "Double": tr.mark("Двойная"), "Embossed": tr.mark("Выпуклая"),
    "Indented": tr.mark("Вдавленная"), "Underline": tr.mark("Подчеркивание"),
    "DoubleUnderline": tr.mark("Двойное подчеркивание"), "Rounded": tr.mark("Закругленная"),
    "Overline": tr.mark("Черта сверху"),
}
_DESIGNER_NAMES = {
    "DefaultItem", "DropListButton", "Wrap", "ChooseType", "HorizontalAlign",
    "GroupVerticalAlign", "GroupHorizontalAlign", "EnableStartDrag", "EnableDrag", "FileDragMode",
    "AutoMaxHeight", "AutoMaxWidth", "ExtendedEditMultipleValues", "ShowTitle", "AutoInsertNewRow",
}
_CONTROL_LABELS = {
    "Shape": tr.mark("Фигура"),
    "WidthInMonths": tr.mark("Ширина в месяцах"),
    "HeightInMonths": tr.mark("Высота в месяцах"),
    "VerticalAlign": tr.mark("Вертикальное положение"),
    "HeaderHorizontalAlign": tr.mark("Горизонтальное положение в шапке"),
    "FooterHorizontalAlign": tr.mark("Горизонтальное положение в подвале"),
    "ShowPercent": tr.mark("Отображать проценты"),
    "Edit": tr.mark("Редактирование"),
    "PagesRepresentation": tr.mark("Отображение страниц"),
    "AdditionSource": tr.mark("Источник"),
    "BlackAndWhiteView": tr.mark("Черно-белый просмотр"),
    "SelectionShowMode": tr.mark("Режим отображения выделения"),
    "ViewScalingMode": tr.mark("Режим масштабирования просмотра"),
    "VerticalScrollBar": tr.mark("Вертикальная полоса прокрутки"),
    "HorizontalScrollBar": tr.mark("Горизонтальная полоса прокрутки"),
    "SearchOnInput": tr.mark("Поиск при вводе"),
    "RowPictureDataPath": tr.mark("Путь к данным картинки строки"),
    "ButtonColor": tr.mark("Цвет фона кнопок"),
    "MarkingAppearance": tr.mark("Отображение разметки"),
    "Group": tr.mark("Группировка"),
}


def label(kind, key, mapping, fallback):
    if kind in ("UsualGroup", "Page"):
        if key == "HorizontalAlign":
            return tr.mark("Горизонтальное положение подчинённых")
        if key == "VerticalAlign":
            return tr.mark("Вертикальное положение подчинённых")
    if kind == "Table" and key == "Autofill":
        return tr.mark("Автозаполнение колонок")
    if kind == "Button" and key == "Type":
        return tr.mark("Вид")
    if kind.endswith(("Field", "Decoration", "Addition", "Group")) or kind in (
            "Page", "Pages", "Popup", "Button", "CommandBar", "AutoCommandBar", "Table"):
        if key in _DESIGNER_NAMES:
            return mapping.label
        return _CONTROL_LABELS.get(key, fallback)
    return fallback


def link_targets(root):
    result = {}
    for attr in root.findall("Attributes/Attribute"):
        name = attr.get("name", "")
        if not name.isidentifier() or attr.find("Columns") is not None:
            continue
        if any((t.text or "").split(":")[-1] in ("ValueTree", "ValueTable", "DynamicList")
               for t in attr.findall("Type/Type")):
            continue
        result[name] = name
    return result


def list_groups(root):
    lists = {attr.get("name") for attr in root.findall("Attributes/Attribute")
             if attr.findtext("Type/Type", "").split(":")[-1] == "DynamicList"}
    if not lists:
        return {}
    choices = {"": tr.mark("Не задано")}
    for group in root.findall("ChildItems//UsualGroup"):
        name = group.get("name", "")
        if name.isidentifier():
            choices[name] = name
    # dict.fromkeys 会让所有列表共享同一个可变选项字典，修改一个列表会影响其他列表。
    return {name: choices.copy() for name in lists}


def schema_for(item, schema, targets, groups, *, column):
    replacements = {}
    if item.tag == "Table" and "UserSettingsGroup" in schema and len(item.findall("DataPath")) == 1:
        choices = groups.get(item.findtext("DataPath"))
        if choices and len(item.findall("UserSettingsGroup")) <= 1:
            replacements["UserSettingsGroup"] = Field("choice", default="", choices=choices,
                                                       label=schema["UserSettingsGroup"].label)
    if item.tag in ("LabelField", "PictureField", "CalendarField", "PeriodField", "LabelDecoration",
                    "PictureDecoration", "ViewStatusAddition") and "Border" in schema:
        default = "Single" if item.tag in ("PictureField", "CalendarField", "PeriodField") else "WithoutBorder"
        replacements["Border"] = Field("choice", default=default, choices=_BORDERS, label=schema["Border"].label)
    if item.tag == "InputField" and "TypeLink" in schema and len(item.findall("DataPath")) <= 1:
        choices = {"": tr.mark("Не задано"), **targets}
        current = item.findtext("DataPath")
        if current:
            choices.pop(current, None)
        replacements["TypeLink"] = Field("choice", default="", choices=choices, label=schema["TypeLink"].label)
    for key in PICTURES.intersection(schema):
        if key == "HeaderPicture" and not column:
            continue
        replacements[key] = Field("picture", default="", label=schema[key].label)
    return schema | replacements if replacements else schema


def content_change(value):
    # В выгрузке 1С true соответствует снятому флажку "РазрешитьИзменениеСостава".
    return {"false": "true", "true": "false"}.get(value, value)


# Для этих свойств нет редактора, который мог бы построить новый узел с нужным типом.
# В существующем узле можно менять текст, сохраняя структуру, атрибуты и пространства имён.
_STORED_VALUES = {
    "AvailableTypes", "Parameter", "RowFilter", "ChoiceForm", "ChoiceParameters", "ChoiceParameterLinks",
    "MinValue", "MaxValue", "TopLevelParent", "Period", "UserSettingsGroup", "BeginOfRepresentationPeriod",
    "EndOfRepresentationPeriod", "AssociatedTableElementId", "CollapsedRepresentationItem", "TitleDataPath",
    "HeaderDataPath", "FooterDataPath", "IconSaveColorsKey", "ShapeSaveColorsKey", "MultipleValueDataPath",
    "MultipleValuePictureDataPath", "MultipleValuePresentDataPath",
}


def stored_value(field, spec, ids):
    """Проекция уже заданного значения, без ввода произвольной разметки XML."""
    if spec is not None:
        if spec.kind != "readonly" or field.tag not in _STORED_VALUES:
            return None
    elif field.tag in {"Name", "ID", "UUID", "Handler", "Action", "Event", "BaseForm", "DataPath",
                       "CommandName", "CommandSet", "ChoiceList", "UserVisible", "Picture", "TypeLink"}:
        return None
    if any((len(node) and (node.text or "").strip()) or (node is not field and (node.tail or "").strip())
           for node in field.iter()):
        return None

    def target(node):
        return ids[node], node.get(_CONTROL_TYPE, "").strip().split(":")[-1]

    # Показываем все значения, но один xsi:nil запрещает правку и сброс всего свойства.
    locked = any(node.get(_NIL, "").strip() in ("true", "1") for node in field.iter())
    leaves = [node for node in field.iter() if not len(node)]
    if len(leaves) == 1:
        return leaves[0].text or "", None if locked else target(leaves[0])
    parts = {f"{i}.{node.tag}": node for i, node in enumerate(leaves)}
    value = json.dumps({key: node.text or "" for key, node in parts.items()}, ensure_ascii=False, indent=2)
    return value, None if locked else {key: target(node) for key, node in parts.items()}


def stored_parts(value, paths):
    if isinstance(paths, tuple):
        return {paths: value}
    try:
        parts = json.loads(value)
    except ValueError:
        parts = None
    if not isinstance(parts, dict) or parts.keys() != paths.keys() or not all(isinstance(v, str) for v in parts.values()):
        raise ValueError(tr("Сохраните ключи объекта JSON и укажите значения строками."))
    return {target: parts[key] for key, target in paths.items()}


def set_importance(raw, start, end, value):
    # Изменяем только атрибут открывающего тега, сохраняя кавычки и содержимое элемента.
    opening = re.compile(rb"""<(?:"[^"]*"|'[^']*'|[^"'>])*>""").match(raw, start, end)
    if not opening:
        raise ValueError(tr("Не найдено начало элемента XML"))
    for match in re.finditer(rb"""(\s+)([^\s=]+)\s*=\s*(["'])(.*?)\3""", opening[0], re.S):
        if match[2] == b"DisplayImportance":
            left, right = match.span(4 if value else 0)
            return raw[:start + left] + value.encode() + raw[start + right:]
    at = opening.end() - (2 if opening[0].endswith(b"/>") else 1)
    return raw[:at] + b' DisplayImportance="' + value.encode() + b'"' + raw[at:]


def read(field):
    if (field.text or "").strip() or any(len(child) or (child.tail or "").strip() for child in field):
        return None
    if field.tag == "Border":
        if (field.attrib == {"width": "1"} and len(field) == 1 and field[0].tag == "style"
                and field[0].attrib == {_CONTROL_TYPE: "v8ui:ControlBorderType"}):
            return field[0].text
    elif field.tag == "TypeLink" and not field.attrib and not any(child.attrib for child in field):
        if [child.tag for child in field] == ["DataPath"] or (
                [child.tag for child in field] == ["DataPath", "LinkItem"] and field[1].text == "0"):
            return field[0].text
    return None


def render(key, value):
    if key == "Border":
        ns = designer_xml.namespaces("xsi v8ui", "2.20")
        return (f'<Border{ns} width="1"><v8ui:style xsi:type="v8ui:ControlBorderType">'
                f'{escape(value)}</v8ui:style></Border>').encode()
    ns = designer_xml.namespaces("xr", "2.20")
    return (f'<TypeLink{ns}><xr:DataPath>{escape(value)}</xr:DataPath>'
            '<xr:LinkItem>0</xr:LinkItem></TypeLink>').encode()
