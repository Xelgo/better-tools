"""Simple Designer values with nested XML for managed form fields."""

from xml.sax.saxutils import escape

import designer_xml
from language import tr
from xml_schema import Field


PICTURES = {"ChoiceButtonPicture", "ValuesPicture", "HeaderPicture", "RowsPicture"}
NESTED = PICTURES | {"Border", "TypeLink"}
_CONTROL_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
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
    "AutoMaxHeight", "AutoMaxWidth",
}


def label(kind, key, mapping, fallback):
    if kind in ("InputField", "LabelField", "RadioButtonField", "PictureField", "HTMLDocumentField", "TextDocumentField"):
        if key == "VerticalAlign":
            return tr.mark("Вертикальное положение")
        if key in _DESIGNER_NAMES:
            return mapping.label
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
    if item.tag in ("LabelField", "PictureField") and "Border" in schema:
        default = "Single" if item.tag == "PictureField" else "WithoutBorder"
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
