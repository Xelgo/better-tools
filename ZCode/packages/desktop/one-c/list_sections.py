"""Edit independent dynamic-list sections without serializing the form or the DCS settings."""

from datetime import datetime
import re
from xml.etree.ElementTree import SubElement
from xml.sax.saxutils import escape

import choice_forms
import creation
from designer_xml import formatted, namespaces
from dynamic_list import BAD_TEXT, ORDER
from form_appearance import COMPARISONS, PRIMITIVES, TYPE
from language import tr
from metadata import NAME, xml
from properties import _spans


# Path to the container, repeating element and its place among siblings.
LAYOUT = {
    "always": (("UseAlways",), "Field", ()),
    "functionalOptions": (("FunctionalOptions",), "Item", ()),
    "fields": (("Settings",), "Field", ORDER),
    "calculated": (("Settings",), "CalculatedField", ORDER),
    "parameters": (("Settings",), "Parameter", ORDER),
    "dataParameters": (("Settings", "ListSettings", "dataParameters"), "item", ("item", "viewMode", "userSettingID")),
    "filter": (("Settings", "ListSettings", "filter"), "item", ("item", "viewMode", "userSettingID")),
    "order": (("Settings", "ListSettings", "order"), "item", ("item", "viewMode", "userSettingID")),
    "appearance": (("Settings", "ListSettings", "conditionalAppearance"), "item", ("item", "viewMode", "userSettingID")),
    "groups": (("Settings", "ListSettings"), "item", ("item", "itemsViewMode", "itemsUserSettingID")),
}
# 1С 回写时将参数值放在筛选之后、排序之前，修改任一分区时都要遵守此顺序。
LIST_ORDER = ("filter", "dataParameters", "order", "conditionalAppearance", "item", "itemsViewMode", "itemsUserSettingID")
NS = namespaces("dcsset dcscor dcssch v8 v8ui xsi xs", "2.20")
ZERO = "0001-01-01T00:00:00"
COLORS = {"ЦветФона", "ЦветТекста"}


def require(condition):
    if not condition:
        raise ValueError(tr("Проверьте поля и значения настроек списка"))


def text(value):
    require(isinstance(value, str) and not BAD_TEXT.search(value))
    return escape(value)


def field(value):
    require(isinstance(value, str) and all(NAME.fullmatch(key) for key in value.split(".")))
    return value


def literal(kind, value):
    require(kind in PRIMITIVES and isinstance(value, str))
    if kind == "xs:dateTime":
        try:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}", value):
                raise ValueError
            datetime.fromisoformat(value)
        except ValueError:
            raise ValueError(tr("Проверьте дату в настройках списка")) from None
    if kind == "xs:decimal":
        require(re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", value))
    if kind == "xs:boolean":
        require(value in ("true", "false"))
    return text(value)


def parameter(row, *, setting=False):
    require(row.keys() == {"name", "type", "value"} and isinstance(row["name"], str) and NAME.fullmatch(row["name"]))
    name, kind = row["name"], row["type"]
    value = literal(kind, row["value"])
    if setting:
        return ('<dcscor:item xsi:type="dcsset:SettingsParameterValue">'
                f'<dcscor:parameter>{name}</dcscor:parameter><dcscor:value xsi:type="{kind}">{value}</dcscor:value>'
                '</dcscor:item>')
    qualifiers = {
        "xs:string": "<v8:StringQualifiers><v8:Length>0</v8:Length><v8:AllowedLength>Variable</v8:AllowedLength></v8:StringQualifiers>",
        "xs:decimal": "<v8:NumberQualifiers><v8:Digits>0</v8:Digits><v8:FractionDigits>0</v8:FractionDigits>"
                      "<v8:AllowedSign>Any</v8:AllowedSign></v8:NumberQualifiers>",
        "xs:dateTime": "<v8:DateQualifiers><v8:DateFractions>DateTime</v8:DateFractions></v8:DateQualifiers>",
    }
    return (f'<Parameter><dcssch:name>{name}</dcssch:name><dcssch:title xsi:type="v8:LocalStringType">'
            f'<v8:item><v8:lang>ru</v8:lang><v8:content>{name}</v8:content></v8:item></dcssch:title>'
            f'<dcssch:valueType><v8:Type>{kind}</v8:Type>{qualifiers.get(kind, "")}</dcssch:valueType>'
            f'<dcssch:value xsi:type="{kind}">{value}</dcssch:value>'
            '<dcssch:useRestriction>true</dcssch:useRestriction></Parameter>')


def with_usage(row, build):
    """1C omits the flag for an enabled item. Keep an explicit flag when one was supplied."""
    if not isinstance(row, dict) or "use" not in row:
        return build(row)
    require(isinstance(row["use"], bool))
    body = build({k: v for k, v in row.items() if k != "use"})
    flag = "true" if row["use"] else "false"
    return body.replace(">", f"><dcsset:use>{flag}</dcsset:use>", 1)


def comparison(row):
    require(isinstance(row, dict) and row.keys() == {"field", "comparison", "type", "value"})
    op, kind = row["comparison"], row["type"]
    require(isinstance(op, str) and op in COMPARISONS)
    right = ""
    if op not in ("Filled", "NotFilled"):
        value = field(row["value"]) if kind == "dcscor:Field" else literal(kind, row["value"])
        right = f'<dcsset:right xsi:type="{kind}">{value}</dcsset:right>'
    else:
        require(not row["value"] and not kind)
    return ('<dcsset:item xsi:type="dcsset:FilterItemComparison">'
            f'<dcsset:left xsi:type="dcscor:Field">{field(row["field"])}</dcsset:left>'
            f'<dcsset:comparisonType>{op}</dcsset:comparisonType>{right}</dcsset:item>')


def condition(row):
    return with_usage(row, condition_body)


def condition_body(row):
    if isinstance(row, dict) and "group" in row:
        require(row.keys() == {"group", "items"} and row["group"] in ("AndGroup", "OrGroup", "NotGroup")
                and isinstance(row["items"], list) and 0 < len(row["items"]) <= 1000)
        children = "".join(with_usage(child, comparison) for child in row["items"])
        return ('<dcsset:item xsi:type="dcsset:FilterItemGroup">'
                f'<dcsset:groupType>{row["group"]}</dcsset:groupType>{children}</dcsset:item>')
    return comparison(row)


def appearance(row):
    require(row.keys() == {"field", "parameter", "value", "filter"} and isinstance(row["filter"], list))
    prop, value = row["parameter"], row["value"]
    require(isinstance(prop, str) and prop in COLORS and isinstance(value, str) and re.fullmatch("#[0-9A-Fa-f]{6}", value))
    require(isinstance(row["field"], str))
    selection = ""
    if row["field"]:
        selection = f'<dcsset:item><dcsset:field>{field(row["field"])}</dcsset:field></dcsset:item>'
    conditions = "".join(condition(c) for c in row["filter"])
    return (f'<dcsset:item><dcsset:selection>{selection}</dcsset:selection><dcsset:filter>{conditions}</dcsset:filter>'
            '<dcsset:appearance><dcscor:item xsi:type="dcsset:SettingsParameterValue">'
            f'<dcscor:parameter>{prop}</dcscor:parameter><dcscor:value xsi:type="v8ui:Color">{value}</dcscor:value>'
            '</dcscor:item></dcsset:appearance></dcsset:item>')


def render(key, row):
    if key in ("order", "appearance"):
        return with_usage(row, lambda value: render_body(key, value))
    return render_body(key, row)


def render_body(key, row):
    if key == "always":
        return f"<Field>{field(row)}</Field>"
    require(isinstance(row, dict))
    if key == "functionalOptions":
        require(row.keys() == {"name"} and isinstance(row["name"], str) and NAME.fullmatch(row["name"]))
        return f'<Item>FunctionalOption.{row["name"]}</Item>'
    if key in ("parameters", "dataParameters"):
        return parameter(row, setting=key == "dataParameters")
    if key == "filter":
        return condition(row)
    if key == "appearance":
        return appearance(row)
    if key == "calculated":
        require(row.keys() == {"name", "expression"} and isinstance(row["name"], str)
                and NAME.fullmatch(row["name"]) and row["expression"])
        return (f'<CalculatedField><dcssch:dataPath>{row["name"]}</dcssch:dataPath>'
                f'<dcssch:expression>{text(row["expression"])}</dcssch:expression></CalculatedField>')
    path = field(row.get("field"))
    if key == "fields":
        require(row.keys() == {"path", "field"})
        return ('<Field xsi:type="dcssch:DataSetFieldField">'
                f'<dcssch:dataPath>{field(row["path"])}</dcssch:dataPath><dcssch:field>{path}</dcssch:field></Field>')
    if key == "order":
        require(row.keys() == {"field", "direction"} and row["direction"] in ("Asc", "Desc"))
        return (f'<dcsset:item xsi:type="dcsset:OrderItemField"><dcsset:field>{path}</dcsset:field>'
                f'<dcsset:orderType>{row["direction"]}</dcsset:orderType></dcsset:item>')
    require(key == "groups" and row.keys() == {"field"})
    return ('<dcsset:item xsi:type="dcsset:StructureItemGroup"><dcsset:groupItems>'
            f'<dcsset:item xsi:type="dcsset:GroupItemField"><dcsset:field>{path}</dcsset:field>'
            '<dcsset:groupType>Items</dcsset:groupType><dcsset:periodAdditionType>None</dcsset:periodAdditionType>'
            f'<dcsset:periodAdditionBegin xsi:type="xs:dateTime">{ZERO}</dcsset:periodAdditionBegin>'
            f'<dcsset:periodAdditionEnd xsi:type="xs:dateTime">{ZERO}</dcsset:periodAdditionEnd>'
            '</dcsset:item></dcsset:groupItems></dcsset:item>')


def read(key, item):
    row = read_body(key, item)
    if key in ("filter", "comparison", "order", "appearance") and item.find("use") is not None:
        row["use"] = item.findtext("use") == "true"
    return row


def read_body(key, item):
    def value(path):
        return item.findtext(path, "")

    if key == "always":
        return item.text or ""
    if key == "functionalOptions":
        return dict(name=(item.text or "").removeprefix("FunctionalOption."))
    if key == "fields":
        return dict(path=value("dataPath"), field=value("field"))
    if key == "calculated":
        return dict(name=value("dataPath"), expression=value("expression"))
    if key == "parameters":
        return dict(name=value("name"), type=value("valueType/Type"), value=value("value"))
    if key == "dataParameters":
        data = item.find("value")
        return dict(name=value("parameter"), type=data.get(TYPE, "") if data is not None else "", value=value("value"))
    if key == "filter" and item.get(TYPE) == "dcsset:FilterItemGroup":
        return dict(group=value("groupType"), items=[read("comparison", c) for c in item.findall("item")])
    if key in ("filter", "comparison"):
        right = item.find("right")
        return dict(field=value("left"), comparison=value("comparisonType"),
                    type=right.get(TYPE, "") if right is not None else "", value=value("right"))
    if key == "appearance":
        return dict(field=value("selection/item/field"), parameter=value("appearance/item/parameter"),
                    value=value("appearance/item/value"), filter=[read("filter", c) for c in item.findall("filter/item")])
    if key == "order":
        return dict(field=value("field"), direction=value("orderType"))
    return dict(field=value("groupItems/item/field"))


def shape(node):
    return (node.tag, node.attrib, node.text if not len(node) else (node.text or "").strip(),
            [(shape(child), (child.tail or "").strip()) for child in node])


def rows(attr, key):
    """A section is writable only if all its rows can be represented without losing data."""
    path, tag, _ = LAYOUT[key]
    parent = attr
    for name in path:
        matches = parent.findall(name)
        if not matches:
            return []
        if len(matches) > 1:
            return None
        parent = matches[0]
    result = []
    for item in parent.findall(tag):
        row = read(key, item)
        try:
            sample = xml(f"<Sample{NS}>{render(key, row)}</Sample>".encode())[0]
        except ValueError:
            return None
        if shape(item) != shape(sample):
            if key != "appearance" or row["field"]:
                return None
            # Конфигуратор может оставить одну пустую строку в списке оформляемых полей.
            SubElement(SubElement(sample.find("selection"), "item"), "field")
            if shape(item) != shape(sample):
                return None
        result.append(row)
    return result


def describe(attr):
    return {key: rows(attr, key) for key in LAYOUT}


def rank(parent, tag, order):
    later = order[order.index(tag) + 1:] if tag in order else ()
    return next((i for i, item in enumerate(parent) if item.tag in later), None)


def locate(root, ref):
    item = root
    for index in ref.split(".")[1:]:
        item = item[int(index)]
    return item


def qualify(content):
    tag, rest = content.split(">", 1)
    return tag + NS + ">" + rest


USER_IDS = {
    "filter": choice_forms.SETTINGS["filter"],
    "order": choice_forms.SETTINGS["order"],
    "appearance": choice_forms.SETTINGS["conditionalAppearance"],
    "groups": choice_forms.ITEMS_ID,
}


def user_path(key):
    return (*LAYOUT[key][0], "itemsUserSettingID" if key == "groups" else "userSettingID")


def included(attr, key):
    node = attr
    for tag in user_path(key):
        children = node.findall(tag)
        if not children:
            return False
        if len(children) != 1:
            return None
        node = children[0]
    return True if not len(node) and not node.attrib and (node.text or "").strip() else None


def user_settings(attr):
    return {key: included(attr, key) for key in USER_IDS}


def insert_missing(raw, ref, parent, path, index, content):
    for wrapper in reversed(path[index:]):
        tag = "dcsset:" + wrapper if wrapper in LIST_ORDER else wrapper
        content = f"<{tag}>{content}</{tag}>"
    sequence = ("UseAlways", "Save", "FunctionalOptions", "Settings") if index == 0 else ORDER if index == 1 else LIST_ORDER
    before = rank(parent, path[index], sequence)
    return creation.insert(raw, ref, formatted(qualify(content), ref.count(".") + 1), before, container=parent.tag)


def set_user_settings(raw, ref, changes):
    require(changes.keys() <= USER_IDS.keys())
    for key, enabled in changes.items():
        parent = locate(xml(raw), ref)
        current = included(parent, key)
        require(isinstance(enabled, bool) and current is not None)
        # У существующего раздела может быть собственный идентификатор. Меняем только сам флажок.
        if current == enabled:
            continue
        *path, tag = user_path(key)
        address = ref
        content = f"<dcsset:{tag}>{USER_IDS[key]}</dcsset:{tag}>"
        for i, name in enumerate(path):
            child = parent.find(name)
            if child is None:
                raw = insert_missing(raw, address, parent, path, i, content)
                break
            address += "." + str(list(parent).index(child))
            parent = child
        else:
            if enabled:
                start, end = _spans(raw, {address}, whole=True)[address]
                container = re.match(rb"<([^\s/>]+)", raw[start:end])[1].decode()
                raw = creation.insert(raw, address, qualify(content), container=container)
            else:
                target = address + "." + str(list(parent).index(parent.find(tag)))
                start, end = _spans(raw, {target}, whole=True)[target]
                require(b"<!" not in raw[start:end] and b"<?" not in raw[start:end])
                raw = raw[:start] + raw[end:]
    return raw


def replace(raw, ref, key, values):
    attr = locate(xml(raw), ref)
    path, tag, order = LAYOUT[key]
    old = rows(attr, key)
    if old is None:
        raise ValueError(tr("Сложное свойство списка доступно только для чтения"))
    require(isinstance(values, list) and len(values) <= 1000)
    if values == old:
        return raw
    parts = [render(key, row) for row in values]
    if key not in ("filter", "appearance"):
        names = [v if isinstance(v, str) else v.get("name") or v.get("path") or v["field"] for v in values]
        require(len(names) == len({name.casefold() for name in names}))
    parent = attr
    for i, name in enumerate(path):
        child = parent.find(name)
        if child is None:
            return insert_missing(raw, ref, parent, path, i, "".join(parts))
        ref += "." + str(list(parent).index(child))
        parent = child

    indices = [i for i, child in enumerate(parent) if child.tag == tag]
    addresses = [f"{ref}.{i}" for i in indices]
    spans = _spans(raw, {*addresses, ref}, whole=True)
    level = ref.count(".") + 1
    line = b"\r\n" if b"\r\n" in raw else b"\n"
    if key in ("always", "functionalOptions") and not parts:
        start, end = spans[ref]
        require(not parent.attrib and len(parent) == len(indices) and not (parent.text or "").strip()
                and b"<!" not in raw[start:end] and b"<?" not in raw[start:end])
        return raw[:start] + raw[end:]
    if len(parts) > len(indices):
        extra = "".join(qualify(part) for part in parts[len(indices):])
        before = rank(parent, tag, order)
        # Only a self-closing element needs the original namespace prefix for the closing tag.
        start, end = spans[ref]
        opening = re.match(rb"<([^\s/>]+)", raw[start:end])
        raw = creation.insert(raw, ref, formatted(extra, level), before, container=opening[1].decode())
    for i in reversed(range(len(indices))):
        if i < len(values) and old[i] == values[i]:
            continue
        start, end = spans[addresses[i]]
        if b"<!" in raw[start:end] or b"<?" in raw[start:end]:
            raise ValueError(tr("Сложное свойство списка доступно только для чтения"))
        content = formatted(qualify(parts[i]), level).encode().replace(b"\r\n", line) if i < len(parts) else b""
        raw = raw[:start] + content + raw[end:]
    return raw


def check_grouping(raw, ref, previous_key, sections):
    # 行号键的分组在加载配置时通过，但瘦客户端刷新列表时找不到分组字段。
    if previous_key == "RowNumber" and "groups" not in sections:
        return
    settings = locate(xml(raw), ref).find("Settings")
    if (settings is not None and not settings.findtext("MainTable") and settings.findtext("KeyType") == "RowNumber"
            and settings.find("ListSettings/item") is not None):
        raise ValueError(tr("Для группировки выберите ключ по полю или уберите группировку списка"))


def update(raw, ref, sections, dump):
    require(isinstance(sections, dict) and sections.keys() <= LAYOUT.keys())
    for key, values in sections.items():
        raw = replace(raw, ref, key, values)
        if key == "functionalOptions":
            for row in values:
                if dump.preview_object(row["name"], "FunctionalOption") is None:
                    raise ValueError(tr("Функциональная опция не найдена в проекте"))
    return raw
