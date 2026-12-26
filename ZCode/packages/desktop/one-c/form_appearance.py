"""Conditional appearance is part of Attributes, independent of dynamic list settings."""

import creation
from designer_xml import namespaces
from language import tr
from metadata import indexed, xml
from properties import _spans, inspect_xml

TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
PARTS = ("use", "selection", "filter", "appearance", "presentation")
BOOL = ("Видимость", "Доступность", "ТолькоПросмотр", "Отображать", "ОтметкаНезаполненного", "ВыделятьОтрицательные")
PARAMETERS = {
    **dict.fromkeys(BOOL, "xs:boolean"),
    "Шрифт": "v8ui:Font", "ЦветТекста": "v8ui:Color", "ЦветФона": "v8ui:Color",
    "ГоризонтальноеПоложение": "v8ui:HorizontalAlign",
    "ВыводитьКартинку": "dcsset:DataCompositionPictureOutputType", "РазмерКартинки": "mxl:PictureSize",
    "ТипОтметки": "lf:TableCellMarkType", "ЦветОтметки": "v8ui:Color", "Картинка": "xr:Picture",
    "РежимПодсветки": "mxl:SpreadsheetDocumentCellHighlightMode", "НаправлениеСортировки": "dcscor:DataCompositionSortDirection",
    "Текст": "v8:LocalStringType", "Формат": "v8:LocalStringType",
}
ENUMS = {
    "v8ui:HorizontalAlign": {"Auto", "Left", "Center", "Right"},
    "dcsset:DataCompositionPictureOutputType": {"Auto", "OutputByRef", "OutputByValue"},
    "mxl:PictureSize": {"RealSize", "Stretch", "Proportionally", "Tile", "AutoSize", "ByFontSize",
                        "RealSizeIgnoreScale", "AutoSizeIgnoreScale"},
    "mxl:SpreadsheetDocumentCellHighlightMode": {"Auto"},
    "lf:TableCellMarkType": {"None", "IconCircle", "ShapeUnderTextOval"},
    "dcscor:DataCompositionSortDirection": {"Asc", "Desc"},
    "xs:boolean": {"true", "false"},
}
COMPARISONS = set("Equal NotEqual Less LessOrEqual Greater GreaterOrEqual InHierarchy NotInHierarchy "
                  "Contains NotContains BeginsWith NotBeginsWith Like NotLike Filled NotFilled".split())
NS = namespaces("dcsset dcscor v8 v8ui style sys win web xs xsi xr lf mxl", "2.20")


def _known(node):
    """Anything outside the editor's vocabulary stays in the original byte range."""
    tag, kind = node.tag, node.get(TYPE)
    if (len(node) and (node.text or "").strip()) or any((c.tail or "").strip() for c in node):
        return False
    if tag == "value" and kind == "v8ui:Font":
        if node.get("kind") == "AutoFont":
            return not len(node) and not (node.text or "").strip() and set(node.attrib) == {TYPE, "kind"}
        return (not len(node) and not (node.text or "").strip() and node.get("ref")
                and node.get("kind") in ("StyleItem", "WindowsFont")
                and not node.attrib.keys() - {TYPE, "ref", "kind", "height", "bold", "italic", "underline", "strikeout"})
    if node.attrib.keys() - {TYPE}:
        return False
    children = [c.tag for c in node]
    if tag in ("selection", "appearance", "filter"):
        types = {"selection": {None}, "appearance": {"dcsset:SettingsParameterValue"},
                 "filter": {"dcsset:FilterItemGroup", "dcsset:FilterItemComparison"}}
        if tag == "appearance" and len({c.findtext("parameter") for c in node}) != len(node):
            return False
        return not kind and not (node.text or "").strip() and all(
            c.tag == "item" and c.get(TYPE) in types[tag] and _known(c) and
            (tag != "selection" or [v.tag for v in c] == ["field"]) for c in node)
    if tag == "value" and kind == "xr:Picture":
        return (not (node.text or "").strip() and children in ([], ["Ref"], ["Ref", "LoadTransparent"])
                and all(not c.attrib and not len(c) for c in node))
    if tag == "item":
        if children[:1] == ["use"]:
            children = children[1:]
        if kind == "dcsset:FilterItemGroup":
            valid = (children[:1] == ["groupType"] and set(children[1:]) <= {"item"}
                     and node.findtext("groupType") in ("AndGroup", "OrGroup", "NotGroup")
                     and all(c.get(TYPE) in ("dcsset:FilterItemGroup", "dcsset:FilterItemComparison")
                             for c in node.findall("item")))
        elif kind == "dcsset:FilterItemComparison":
            valid = children in (["left", "comparisonType"], ["left", "comparisonType", "right"])
        elif kind == "dcsset:SettingsParameterValue":
            name = node.findtext("parameter")
            valid = (children == ["parameter", "value"] and name in PARAMETERS
                     and (node.find("value").get(TYPE) == PARAMETERS[name]
                          or name in ("Текст", "Формат") and node.find("value").get(TYPE) == "xs:string"))
        else:
            valid = not kind and children in (["field"], ["lang", "content"])
        return valid and all(_known(c) for c in node)
    if tag in ("presentation", "value") and kind == "v8:LocalStringType":
        return not (node.text or "").strip() and (not len(node) or len(node) == 1 and node[0].tag == "item"
                                                   and node[0].findtext("lang") == "ru" and _known(node[0]))
    if len(node):
        return False
    if tag == "use":
        return not kind and node.text in ("true", "false")
    if tag == "comparisonType":
        return node.text in COMPARISONS
    if tag == "left":
        return kind == "dcscor:Field"
    if tag == "right":
        return kind in ("xs:string", "xs:decimal", "xs:boolean", "xs:dateTime", "dcscor:Field")
    if tag == "value":
        return (kind == "xs:string" or kind in PARAMETERS.values()) and (kind not in ENUMS or node.text in ENUMS[kind])
    return not kind and tag in ("field", "groupType", "parameter", "lang", "content")


def _signature(node):
    return node.tag, node.attrib, node.text if not len(node) else None, [_signature(c) for c in node]


def _items(raw, root, *prefix):
    entries = list(indexed(root, "0", *prefix, "Attributes", "ConditionalAppearance"))
    spans = _spans(raw, {ref for _, ref in entries}, whole=True) if entries else {}
    for node, ref in entries:
        begin, end = spans[ref]
        text = raw[begin:end].decode()
        locked = [part.tag for part in node if part.tag not in PARTS or not _known(part)]
        if (node.tag != "item" or node.attrib or "<!" in text or "<?" in text or not len(node)
                or len({part.tag for part in node}) != len(node)):
            locked = list(PARTS)
        yield dict(xml=text, locked=locked, ref=ref, start=begin, end=end)


def describe(raw, source=None):
    if b"<ConditionalAppearance" not in raw and not source:
        return []
    root = xml(raw)
    items = list(_items(raw, root))
    base = root.find("BaseForm")
    if base is None:
        return items
    # A full adoption copies the same rules to the start of the working form and to BaseForm.
    # A minimal adoption has no copy. Show its source separately, never materialise it on save.
    if source and not base.findall("Attributes/ConditionalAppearance/item"):
        inherited = list(_items(source[1], xml(source[1])))
        return [dict(item, inherited=True) for item in inherited] + items
    original = list(_items(raw, root, "BaseForm"))
    for item in items[:len(original)]:
        item["inherited"] = True
    return items


def _part(tag, text):
    if tag not in PARTS or not isinstance(text, str) or "<!" in text or "<?" in text:
        raise ValueError(tr("Неизвестная часть условного оформления"))
    wrapper = xml(f"<rule{NS}>{text}</rule>".encode())
    if (len(wrapper) != 1 or wrapper[0].tag != tag or not text.startswith("<dcsset:" + tag)
            or (wrapper[0].tail or "").strip() or not _known(wrapper[0])):
        raise ValueError(tr("Проверьте условное оформление — {tag}", {"tag": tag}))
    return wrapper[0]


def _edit(raw, item, parts, line):
    if not isinstance(parts, dict) or set(parts) & set(item["locked"]):
        raise ValueError(tr("Эта часть правила доступна только для чтения"))
    rule = xml(raw).findall("Attributes/ConditionalAppearance/*")[int(item["ref"].split(".")[-1])]
    refs = {c.tag: f'{item["ref"]}.{i}' for i, c in enumerate(rule)}
    spans = _spans(raw, set(refs.values()), whole=True)
    edits = []
    for tag, text in parts.items():
        old = rule.find(tag)
        if text == "" and tag in ("use", "presentation"):
            if old is not None:
                a, b = spans[refs[tag]]
                edits.append((len(raw[:a].rstrip()), b, b""))
            continue
        value = _part(tag, text)
        if old is not None and _signature(old) == _signature(value):
            continue
        data = text.encode().replace(b"\r\n", b"\n").replace(b"\n", line)
        if old is not None:
            a, b = spans[refs[tag]]
            edits.append((a, b, data))
        else:
            anchor = next((refs[k] for k in PARTS[PARTS.index(tag) + 1:] if k in refs), None)
            if anchor:
                a = spans[anchor][0]
                edits.append((a, a, data + line + b"\t" * 4))
            else:
                a = len(raw[:raw.rindex(b"</", item["start"], item["end"])].rstrip())
                edits.append((a, a, line + b"\t" * 4 + data))
    for a, b, content in sorted(edits, reverse=True):
        raw = raw[:a] + content + raw[b:]
    return raw


def update(raw, spec, support, mode, source=None):
    if support.rules:
        nodes = inspect_xml(raw)["nodes"]
        support.annotate(nodes, mode)
        mode = nodes[0]["support"]
    if not mode or not isinstance(spec, dict):
        raise ValueError(tr("Условное оформление недоступно для изменения"))
    op, index = spec.get("op"), spec.get("index")
    root = xml(raw)
    line = b"\r\n" if b"\r\n" in raw else b"\n"
    attrs = root.find("Attributes")
    section = root.find("Attributes/ConditionalAppearance")
    if op == "add":
        parts = spec.get("parts")
        if not isinstance(parts, dict) or not {"selection", "filter", "appearance"} <= parts.keys() <= set(PARTS):
            raise ValueError(tr("Неполное правило условного оформления"))
        for tag, part in parts.items():
            _part(tag, part)
        body = "\n\t\t\t\t".join(parts[k] for k in PARTS if k in parts)
        rule = f"<dcsset:item>\n\t\t\t\t{body}\n\t\t\t</dcsset:item>"
        if section is None:
            rule = f"<ConditionalAppearance>\n\t\t\t{rule}\n\t\t</ConditionalAppearance>"
        if attrs is None:
            later = next((i for i, c in enumerate(root) if c.tag in ("Commands", "Parameters", "CommandInterface", "BaseForm")), None)
            return creation.insert(raw, "0", f"<Attributes>\n\t\t{rule}\n\t</Attributes>", later, container="Form")
        ref = f"0.{list(root).index(attrs)}"
        if section is None:
            return creation.insert(raw, ref, rule, container="Attributes")
        return creation.insert(raw, f"{ref}.{list(attrs).index(section)}", rule, container="ConditionalAppearance")
    items = describe(raw, source)

    def own(i):
        if type(i) is not int or not 0 <= i < len(items) or items[i].get("inherited"):
            raise ValueError(tr("Выберите собственное правило формы"))
        return items[i]

    item = own(index)
    a, b = item["start"], item["end"]
    if op == "edit":
        return _edit(raw, item, spec.get("parts"), line)
    if op == "copy":
        return raw[:b] + line + b"\t\t\t" + raw[a:b] + raw[b:]
    if op in ("up", "down"):
        other = own(index + (-1 if op == "up" else 1))
        first, last = sorted((item, other), key=lambda row: row["start"])
        return (raw[:first["start"]] + last["xml"].encode() + raw[first["end"]:last["start"]]
                + first["xml"].encode() + raw[last["end"]:])
    if op == "remove":
        if len(section) == 1 and not section.attrib:
            ref = f"0.{list(root).index(attrs)}.{list(attrs).index(section)}"
            start, end = _spans(raw, {ref}, whole=True)[ref]
            outside = raw[start:a] + raw[b:end]
            if b"<!" not in outside and b"<?" not in outside:
                a, b = start, end
        return raw[:a].rstrip() + raw[b:]
    raise ValueError(tr("Неизвестная операция условного оформления"))
