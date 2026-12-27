"""Projection of a managed form into an extension. No file writes here."""

from language import tr
from pathlib import Path
from uuid import UUID
import re
from xml.dom import minidom
from xml.etree.ElementTree import ParseError

from data_types import ALL_GROUPS
from metadata import Dump, indexed, xml, localized, type_summary
from properties import inspect_xml


# Designer uses the same style: namespace for platform defaults and project items.
# Color identifiers follow the style palette in web/oneCColors.js.
PLATFORM_STYLES = frozenset("""
    FormBackColor FormTextColor ButtonBackColor ButtonTextColor FieldBackColor FieldTextColor
    FieldSelectionBackColor FieldSelectedTextColor FieldAlternativeBackColor ToolTipBackColor
    ToolTipTextColor SpecialTextColor NegativeTextColor BorderColor ReportHeaderBackColor
    ReportGroup1BackColor ReportGroup2BackColor ReportLineColor ButtonBorderColor
    TableHeaderBackColor TableHeaderTextColor TableFooterBackColor TableFooterTextColor
    ActivityColor AccentColor NavigationColor AuxiliaryNavigationColor ImportantColor
    TextFont SmallTextFont NormalTextFont LargeTextFont ExtraLargeTextFont
""".split())


def _main(root):
    return next((a for a in root.findall("Attributes/Attribute") if a.findtext("MainAttribute") == "true"), None)


def form_attribute_paths(source: Path) -> set[str]:
    """Logical object paths. The caller resolves only real metadata members."""
    root = xml(source)
    main = _main(root)
    return _attribute_paths(root, main) if main is not None else set()


ACCOUNTING_ARGUMENTS = r"(?:\s*\((?:[^()]|\([^()]*\))*\))?"


def _attribute_paths(root, main, *, virtual=False):
    name = main.get("name", "")
    paths = set()
    for e in root.iter():
        if not (e.tag.endswith("DataPath") or e.tag in ("Field", "field", "Selection")):
            continue
        value = (e.text or "").strip()
        if value.startswith(name + "."):
            paths.add(value[len(name) + 1:])
    for table in root.iter("Table"):
        if table.findtext("DataPath") == name:
            prefix = "Items." + table.get("name", "") + ".CurrentData."
            paths.update(e.text[len(prefix):] for e in root.iter("DataPath") if (e.text or "").startswith(prefix))
    settings = main.find("Settings")
    if settings is not None:
        main_table = settings.findtext("MainTable", "")
        accounting = main_table.startswith("AccountingRegister.")
        if virtual or main.findtext("MainAttribute") != "true" or accounting:
            for field in settings.findall("Field/field"):
                if field.text:
                    paths.add(field.text.removeprefix(name + "."))
        for section in ("Selection", "ListSettings"):
            for field in settings.findall(f".//{section}//field"):
                if field.text:
                    paths.add(field.text.removeprefix(name + "."))
        query = settings.findtext("QueryText", "")
        owner = main_table.partition(".")[2]
        if query and owner:
            # 限于动态列表主表自己的别名，连接的表可能有同名字段。
            query = re.sub(r'//[^\n]*|"(?:[^"]|"")*"', " ", query)
            table = re.escape(owner)
            if virtual:
                # В запросе имя виртуальной таблицы может быть русским, а в XML оно английское.
                # В параметрах оборотов встречается отбор "В (&Список)" перед псевдонимом таблицы.
                arguments = ACCOUNTING_ARGUMENTS if accounting else r"(?:\s*\([^)]*\))?"
                table = re.escape(owner.partition(".")[0]) + r"\.\w+" + arguments
            aliases = re.findall(r"\b\w+\." + table + r"\s+(?:КАК|AS)\s+(\w+)", query, re.I)
            for alias in aliases or [owner]:
                paths.update(re.findall(r"\b" + re.escape(alias) + r"\.(\w+)", query, re.I))
    return {path for path in paths if all(segment.isidentifier() for segment in path.split("."))}


ACCOUNTING_TABLES = {
    "Balance": "Остатки", "Turnovers": "Обороты", "BalanceAndTurnovers": "ОстаткиИОбороты",
    "DrCrTurnovers": "ОборотыДтКт", "RecordsWithExtDimensions": "ДвиженияССубконто",
}
REGISTER_TABLES = {
    "AccumulationRegister": {"Balance", "Turnovers", "BalanceAndTurnovers"},
    "AccountingRegister": ACCOUNTING_TABLES.keys(),
    "InformationRegister": {"SliceFirst", "SliceLast"},
}


def _list_table(value):
    kind, _, tail = value.partition(".")
    name, dot, table = tail.partition(".")
    if kind.isidentifier() and name.isidentifier() and (not dot or table in REGISTER_TABLES.get(kind, ())):
        return kind, name, table


def list_field_paths(base):
    """Only lists included in the borrowed layout, including a single selected attribute."""
    for attr in base.findall("Attributes/Attribute"):
        table = _list_table(attr.findtext("Settings/MainTable", ""))
        if not table or attr.findtext("Type/Type") != "cfg:DynamicList":
            continue
        kind, name, virtual = table
        if not virtual and attr.findtext("MainAttribute") == "true":
            continue  # The ordinary main table follows the form's Form/All mode.
        paths = _attribute_paths(base, attr, virtual=bool(virtual))
        yield kind, name, virtual, attr, {tuple(p.split(".")) for p in paths}


def form_dependencies(raw: bytes, declared: set[tuple[str, str]] | None = None) -> set[tuple[str, str]]:
    result = set()
    root = xml(raw)
    base = root.find('BaseForm')
    form = base if base is not None else root
    for option in form.findall(".//FunctionalOptions/Item"):
        kind, _, name = (option.text or "").strip().partition(".")
        if kind == "FunctionalOption" and name.isidentifier():
            result.add((kind, name))
    for node in form.iter():
        value = (node.text or "").strip()
        if node.get("kind") == "StyleItem":
            value = node.get("ref", value).strip()
        if node.tag == "Ref" and value.startswith("CommonPicture."):
            result.add(("CommonPicture", value.partition(".")[2]))
        elif value.startswith("style:") and value[6:].isidentifier():
            name = value[6:]
            if name not in PLATFORM_STYLES or (declared and ("StyleItem", name) in declared):
                result.add(("StyleItem", name))
        elif node.tag in ("Type", "TypeSet") and value.startswith("cfg:"):
            kind, _, name = value[4:].partition(".")
            if kind in ALL_GROUPS and name.isidentifier():
                result.add((ALL_GROUPS[kind], name))
        elif node.tag == "MainTable" and (table := _list_table(value)):
            result.add(table[:2])
    return result


# DOM keeps the source QName prefixes and namespace declarations, including prefixes
# occurring only inside typed values. Do not shift indents in multiline query strings.
def _children(parent, tag=None):
    return [n for n in parent.childNodes if n.nodeType == n.ELEMENT_NODE and (not tag or n.tagName == tag)]


def _text(node):
    return "".join(n.data for n in node.childNodes if n.nodeType in (n.TEXT_NODE, n.CDATA_SECTION_NODE)).strip()


def _section(parent, tag):
    return next(iter(_children(parent, tag)), None)


def _clean(node):
    for child in list(node.childNodes):
        # ibcmd 也会在空容器内部保留一个换行缩进节点，不能把它当作表单变更。
        if child.nodeType == child.TEXT_NODE and not child.data.strip() and (
                len(node.childNodes) > 1 or node.tagName in (
                    "Attributes", "Commands", "ChildItems", "AutoCommandBar", "Columns", "Parameters", "CommandSet")):
            node.removeChild(child)
        elif child.nodeType == child.ELEMENT_NODE:
            _clean(child)


def _controls(root):
    controls = {(n.tagName, n.getAttribute("id")): n for part in _children(root)
                if part.tagName in ("AutoCommandBar", "ChildItems")
                for n in [part, *part.getElementsByTagName("*")] if n.hasAttribute("id")}
    controls[("Form", "")] = root
    return controls


def _linked(path, selected, tables):
    value = _text(path)
    first, _, rest = value.partition(".")
    return first in selected or first == "Items" and rest.partition(".")[0] in tables


LINKS = {"ChoiceParameterLinks", "TypeLink", "LinkByType"}
REPORT_PATHS = {"ReportResult", "DetailsData"}
# These commands are still available without the dynamic list.
FORM_COMMANDS = {"Close", "CustomizeForm", "Help"}


def _main_list(attr):
    return (any(_text(e) == "true" for e in _children(attr, "MainAttribute"))
            and any(_text(e) == "cfg:DynamicList" for t in _children(attr, "Type") for e in _children(t)))


def _project_roles(node):
    roles = [e for e in _children(node) if e.localName == "Value" and e.getAttribute("name").startswith("Role.")]
    for value in roles:
        node.removeChild(value)
    if roles and all(e.localName == "Common" and _text(e) == "true" for e in _children(node)):
        node.parentNode.removeChild(node)


def _project(form, mode, attribute, previous):
    attrs = _section(form, "Attributes")
    if attrs is None:
        attrs = form.appendChild(form.ownerDocument.createElement("Attributes"))
    fields = _children(attrs, "Attribute")
    by_name = {n.getAttribute("name"): n for n in fields}
    main = next((key for key, n in by_name.items() if any(_text(e) == "true" for e in _children(n, "MainAttribute"))), "")
    if attribute and attribute not in by_name:
        raise ValueError(tr("Реквизит отсутствует в основной форме"))
    selected = previous.intersection(by_name)
    if attribute:
        selected.add(attribute)
    if mode and main:
        selected.add(main)
        if not attribute:
            selected.update(_text(n).partition(".")[0] for n in form.getElementsByTagName("*")
                            if (n.tagName.endswith("DataPath") or n.tagName in REPORT_PATHS)
                            and _text(n).partition(".")[0] in by_name)
    tables = {n.getAttribute("name") for n in form.getElementsByTagName("Table")
              if any(_text(p) in selected for p in _children(n, "DataPath"))}
    main_tables = {n.getAttribute("name") for n in form.getElementsByTagName("Table")
                   if main and main in selected and any(_text(p) == main for p in _children(n, "DataPath"))}
    index = 1000001
    for node in fields:
        if node.getAttribute("name") in selected:
            for field in [node, *node.getElementsByTagName("Column")]:
                for prop in _children(field):
                    if prop.tagName in ("View", "Edit"):
                        _project_roles(prop)
            node.setAttribute("id", str(index))
            index += 1
        else:
            attrs.removeChild(node)
    for child in _children(form):
        if (child.tagName in ("Commands", "Parameters", "CommandInterface", "Events")
                or child.tagName in REPORT_PATHS and not _linked(child, selected, tables)):
            form.removeChild(child)
        elif child.tagName == "CommandSet" and main and main not in selected and _main_list(by_name[main]):
            for command in _children(child, "ExcludedCommand"):
                if _text(command) not in FORM_COMMANDS:
                    child.removeChild(command)
            if not _children(child):
                form.removeChild(child)
    for group in _children(form):
        if group.tagName not in ("AutoCommandBar", "ChildItems"):
            continue
        for node in list(group.getElementsByTagName("*")):
            tag = node.tagName
            if tag in ("UserVisible", "UserEnabled"):
                _project_roles(node)
            elif tag == "CommandName":
                while node.firstChild:
                    node.removeChild(node.firstChild)
                node.appendChild(form.ownerDocument.createTextNode("0"))
            elif (tag == "Events" or tag == "CommandSet" and node.parentNode.getAttribute("name") not in main_tables
                  or tag.endswith("DataPath") and not node.prefix and not _linked(node, selected, tables)):
                node.parentNode.removeChild(node)
            elif tag in LINKS:
                if any(not _linked(path, selected, tables) for path in node.getElementsByTagName("xr:DataPath")):
                    node.parentNode.removeChild(node)


def _merge_bindings(source, original, current, bindings, adding_list):
    for path in bindings:
        tag = path.tagName
        before = _section(original, tag)
        if before is not None:
            # The root set may already exclude commands such as Close. Keep local edits.
            if adding_list and tag == "CommandSet":
                local = _section(current, tag)
                if local is not None and [_text(c) for c in _children(local)] == [_text(c) for c in _children(before)]:
                    current.replaceChild(path.cloneNode(True), local)
                original.replaceChild(path.cloneNode(True), before)
            continue
        siblings = _children(source)
        following = {n.tagName for n in siblings[siblings.index(path) + 1:]}
        for dest in (original, current):
            if dest is not None and _section(dest, tag) is None:
                anchor = next((n for n in _children(dest) if n.tagName in following), None)
                dest.insertBefore(path.cloneNode(True), anchor)


def _merge(form, working):
    base = _section(working, "BaseForm")
    if base is None:
        raise ValueError(tr("Нельзя заменить собственную форму расширения заимствованной"))
    attrs, before = (_section(part, "Attributes") for part in (working, base))
    if attrs is None or before is None:
        raise ValueError(tr("Нет секции реквизитов заимствованной формы"))

    def names(section):
        return {e.getAttribute("name").casefold() for e in _children(section, "Attribute")}

    adopted = names(before)
    additions = [n for n in _children(_section(form, "Attributes"), "Attribute")
                 if n.getAttribute("name").casefold() not in adopted]
    if not additions:
        return False
    occupied = names(attrs)
    if any(n.getAttribute("name").casefold() in occupied for n in additions):
        raise ValueError(tr("Одноимённый реквизит уже добавлен в расширении"))
    # 保留两个版本的独立编辑，只向两边补缺少的数据绑定。
    for key, value in form.attributes.items():
        if key.startswith("xmlns"):
            if working.hasAttribute(key) and working.getAttribute(key) != value:
                raise ValueError(tr("Изменилось пространство имён исходной формы"))
            working.setAttribute(key, value)
    last = max([1000000] + [int(n.getAttribute("id")) for part in (attrs, before)
                            for n in _children(part, "Attribute")])
    for index, n in enumerate(additions, last + 1):
        n.setAttribute("id", str(index))
        for section in (attrs, before):
            section.insertBefore(n.cloneNode(True), _section(section, "ConditionalAppearance"))
    adding_list = any(_main_list(n) for n in additions)
    original = _controls(base)
    current = _controls(working)
    for key, node in _controls(form).items():
        bindings = [p for p in _children(node) if p.tagName.endswith("DataPath") or p.tagName in REPORT_PATHS
                    or p.tagName == "CommandSet" or p.tagName in LINKS]
        if not bindings:
            continue
        if key not in original or node.getAttribute("name") != original[key].getAttribute("name"):
            raise ValueError(tr("Состав основной формы изменился. Проверьте заимствованные элементы."))
        _merge_bindings(node, original[key], current.get(key), bindings, node is form and adding_list)
    return True


def empty_snapshot(base):
    if base is None:
        return False
    if isinstance(base, minidom.Element):
        parts = [(p.tagName, len(_children(p))) for p in _children(base)]
    else:
        parts = [(p.tag, len(p)) for p in base]
    return parts == [("AutoCommandBar", 0), ("Attributes", 0)]


def borrowed_form_xml(source: Path, mode: str = "", existing: bytes | None = None, form_attribute: str = "",
                      *, minimal=False) -> bytes:
    if mode not in ("", "Form", "All"):
        raise ValueError(tr("Неизвестный режим заимствования формы"))
    raw = source.read_bytes()
    if b"<!DOCTYPE" in raw or existing is not None and b"<!DOCTYPE" in existing:
        raise ValueError(tr("Поддерживается XML формы без DTD"))
    doc = minidom.parseString(raw)
    form = doc.documentElement
    if form.tagName != "Form" or _section(form, "BaseForm"):
        raise ValueError(tr("Требуется управляемая форма основной конфигурации"))
    dest = minidom.parseString(existing).documentElement if existing is not None else None
    previous = set()
    if dest is not None:
        base = _section(dest, "BaseForm")
        if empty_snapshot(base):
            # First merge the missing controls with local edits, then add the requested bindings.
            existing = refresh(source, existing)
            dest = minidom.parseString(existing).documentElement
            base = _section(dest, "BaseForm")
        attrs = _section(base, "Attributes") if base else None
        if attrs:
            previous.update(n.getAttribute("name") for n in _children(attrs, "Attribute"))
    if minimal:
        bar = _section(form, "AutoCommandBar")
        form = form.cloneNode(False)
        empty = form.appendChild(doc.createElement("AutoCommandBar"))
        empty.setAttribute("name", bar.getAttribute("name") if bar else "ФормаКоманднаяПанель")
        empty.setAttribute("id", "-1")
        form.appendChild(doc.createElement("Attributes"))
    else:
        _project(form, mode, form_attribute, previous)
    if dest is not None:
        if not _merge(form, dest):
            return existing
        form = dest
    else:
        base = doc.createElement("BaseForm")
        base.setAttribute("version", form.getAttribute("version"))
        for node in _children(form):
            base.appendChild(node.cloneNode(True))
        form.appendChild(base)
    _clean(form)
    return b'\xef\xbb\xbf<?xml version="1.0" encoding="UTF-8"?>\r\n' + form.toprettyxml(
        indent="\t", newl="\r\n", encoding="utf-8").rstrip()


def original(dump, rel):
    """The folder alone is not identity. A replacement form may have the same path."""
    folder = getattr(dump, "base_configuration", None)
    if not folder or dump.external or not rel.endswith("/Ext/Form.xml"):
        return None
    try:
        base = getattr(dump, "base_dump", None)
        if base is None or base.root != Path(folder):
            base = Dump(folder)
        desc = rel.removesuffix("/Ext/Form.xml") + ".xml"
        own, source = (xml(project.path(desc))[0] for project in (dump, base))
        if (own.tag not in ("Form", "CommonForm") or own.tag != source.tag
                or own.findtext("Properties/ObjectBelonging") != "Adopted"
                or own.findtext("Properties/Name") != source.findtext("Properties/Name")
                or UUID(own.findtext("Properties/ExtendedConfigurationObject", "")) != UUID(source.get("uuid", ""))):
            return None
        raw = base.path(rel).read_bytes()
        if b"<!DOCTYPE" in raw or b"<BaseForm" in raw or xml(raw).tag != "Form":
            return None
        return base, raw
    except (IndexError, OSError, ValueError, ParseError, LookupError):
        return None


def base_attributes(dump, rel, root, source=..., nodes=None):
    """Expose inherited fields as a read-only palette, never as editable draft nodes."""
    if root.find("BaseForm") is None:
        return []
    source = original(dump, rel) if source is ... else source
    if source is None:
        return []
    if nodes is None:
        nodes = inspect_xml(source[1])["nodes"]
    return _inherited_members(root, nodes, {"Attribute": "Attributes"})


def _inherited_members(root, nodes, sections):
    taken = {kind: {item.get("name", "").casefold() for item in root.findall(f"{section}/{kind}")}
             for kind, section in sections.items()}
    result = []
    for node in nodes:
        kind = node["kind"]
        if node["parent"] != "0" or kind not in taken or node["name"].casefold() in taken[kind]:
            continue
        key = "source-" + node["id"]
        props = [dict(id=key + "@" + p["id"], key=p["key"], label=p["label"], value=p["value"],
                      group=p["group"], kind="readonly") for p in node["props"]]
        result.append(dict(id=key, name=node["name"], kind=node["kind"], parent="0", support=0,
                           props=props, extensionOrigin="source"))
    return result


def _project_links(nodes, original, base):
    """Show original read-only links omitted by Designer without writing them to the extension."""
    def identity(node):
        ident = next((p["value"] for p in node["props"] if p["key"] == "ID"), None)
        return node["kind"], ident

    source = {identity(n): n for n in original}
    snapshot = _controls_by_id(base)
    for node in nodes:
        if node.get("extensionOrigin") != "borrowed":
            continue
        key = identity(node)
        old, src = snapshot.get(key), source.get(key)
        if old is None or src is None or old.get("name") != src["name"]:
            continue
        for field in src["props"]:
            name = field["key"]
            if not (name.endswith("DataPath") or name == "CommandName") or not field["value"]:
                continue
            missing = "0" if name == "CommandName" else ""
            if old.findtext(name, "") != missing:
                continue
            prop = next((p for p in node["props"] if p["key"] == name), None)
            if not prop:
                if missing:
                    continue
                prop = dict(field, id=node["id"] + "@" + name, implicit=True)
                node["props"].append(prop)
            elif prop["value"] != missing:
                continue
            prop.update(kind="readonly", value=field["value"], inheritedLink=True)


def borrowed_items(root):
    base = root.find("BaseForm")
    if base is None:
        return set()
    keys = {(item.tag, item.get("id")) for item in base.iter() if item.get("id")}
    return {root} | {item for item in root.iter() if (item.tag, item.get("id")) in keys}


def check_items(raw, removed, moved):
    """The source of a move matters. Inserting an own item shifts its neighbours too."""
    if b"<BaseForm" not in raw:
        return
    root = xml(raw)
    inherited = borrowed_items(root)
    refs = {root: "0"}
    selected = set(removed)
    for parent in root.iter():
        for i, item in enumerate(parent):
            ref = refs[item] = f"{refs[parent]}.{i}"
            if item in inherited and (ref in selected or ref == moved):
                raise ValueError(tr("Элемент \"{get}\" принадлежит основной форме. Удалять и перемещать его нельзя.", {'get': format(item.get("name"))}))


def _inherit_properties(host, props):
    # Explicit local settings win. Keep translations separate.
    def key(p):
        return p["key"], p.get("language")

    local = {key(p) for p in host["props"] if not p.get("implicit")}
    added = [p for p in props if p["key"] not in ("Name", "ID", "Event") and key(p) not in local]
    replaced = {key(p) for p in added}
    host["props"] = [p for p in host["props"] if key(p) not in replaced]
    host["props"].extend(dict(p, inheritedLink=True) for p in added)


def _source_controls(nodes, fields):
    """Keep the extension's XML addresses intact, including when both forms use id=1."""
    bar = next((n for n in nodes if n["parent"] == "0" and n["kind"] == "AutoCommandBar"), None)
    parents = {"0": nodes[0]}
    controls = []
    for node in fields:
        if node["id"] == "0":
            host = nodes[0]
        elif node["parent"] == "0" and node["kind"] == "AutoCommandBar" and bar:
            host = bar
        elif node["parent"] in parents and node["group"] in ("Элементы", "Командная панель"):
            host = None
        else:
            continue
        for prop in node["props"]:
            prop.update(id="source-" + prop["id"], kind="readonly")
            if prop.get("choices"):
                prop["display"] = prop.pop("choices").get(prop["value"], prop["value"])
        if host:
            _inherit_properties(host, node["props"])
        else:
            host = dict(id="source-" + node["id"], name=node["name"], kind=node["kind"], group=node["group"],
                        parent=parents[node["parent"]]["id"], props=node["props"], support=0, extensionOrigin="source")
            controls.append(host)
        parents[node["id"]] = host
    start = nodes.index(bar) + 1 if bar else 1
    nodes[start:start] = controls


def describe(dump, rel, raw, doc):
    if b"<BaseForm" not in raw:
        return
    root = xml(raw)
    base = root.find("BaseForm")
    if base is None:
        return
    doc.pop("documentPurpose", None)
    source = original(dump, rel)
    inherited = borrowed_items(root)
    for node in doc["nodes"]:
        item = root
        for pos in node["id"].split(".")[1:]:
            item = item[int(pos)]
        if item is root:
            node["extensionOrigin"] = "extension"
        elif item.get("id"):
            node["extensionOrigin"] = "borrowed" if item in inherited else "own"
    if source is not None or hasattr(dump, "project_prefix") or adopted(dump, rel):
        from extension_form_merge import describe_changes
        doc["extensionForm"] = describe_changes(raw, source[1] if source else None, doc["nodes"])
    minimal = doc.get("extensionForm", {}).get("minimal", False)
    fields = inspect_xml(source[1], explicit=minimal)["nodes"] if source else []
    doc["baseFormAttributes"] = base_attributes(dump, rel, root, source, fields)
    doc["baseFormMembers"] = _inherited_members(root, fields, {"Command": "Commands", "Parameter": "Parameters"})
    if minimal:
        _source_controls(doc["nodes"], fields)
    elif fields:
        _project_links(doc["nodes"], fields, base)
    return source


def refresh(source: Path, existing: bytes) -> bytes:
    from extension_form_merge import refresh as merge
    return merge(source, existing)


def adopted(dump, rel):
    if not getattr(dump, "base_configuration", None):
        return False
    try:
        path = rel.removesuffix("/Ext/Form.xml") + ".xml"
        props = xml(dump.path(path))[0]
        return props.tag in ("Form", "CommonForm") and props.findtext("Properties/ObjectBelonging") == "Adopted"
    except (OSError, ValueError, IndexError, ParseError, LookupError):
        return False


def _controls_by_id(root):
    return {(e.tag, e.get("id")): e for section in root if section.tag in ("ChildItems", "AutoCommandBar")
            for e in section.iter() if e.get("id")}


def _overlay(root, original_root):
    # 借用的 XML 省略未引入的数据路径并以 0 取代命令名。只在渲染副本的末尾追加，
    # 不插入到既有子节点之前，确保调色板的地址和拖放目标仍是扩展文件内的位置。
    snapshot = root.find("BaseForm")
    baseline = _controls_by_id(snapshot)
    original_controls = _controls_by_id(original_root)
    for key, node in _controls_by_id(root).items():
        base = baseline.get(key)
        src = original_controls.get(key)
        if base is None or src is None or base.get("name") != src.get("name"):
            continue
        for prop in src:
            if prop.tag == "CommandName":
                current = node.find(prop.tag)
                if current is not None and current.text == base.findtext(prop.tag) == "0":
                    current.text = prop.text
            elif (prop.tag.endswith("DataPath") or prop.tag in ("CommandSet", "Picture", "Title")):
                if node.find(prop.tag) is None and base.find(prop.tag) is None:
                    node.append(prop)
    for section, tag in (("Attributes", "Attribute"), ("Commands", "Command"), ("Parameters", "Parameter")):
        src = original_root.find(section)
        if src is None:
            continue
        current = root.find(section)
        if current is None:
            root.append(src)
            continue
        taken = {n.get("name") for e in (root, snapshot) for n in e.findall(section + "/" + tag)}
        current.extend(n for n in src.findall(tag) if n.get("name") not in taken)
    for key in ("CommandInterface", "CommandSet"):
        src = original_root.find(key)
        if root.find(key) is None and src is not None and snapshot.find(key) is None:
            root.append(src)
    snapshot.clear()


class Objects:
    """Resolve tables of a linked configuration together with fields from its extension."""

    def __init__(self, dump, base):
        self.dump, self.base = dump, base

    def preview_object(self, ref, kind):
        own = self.dump.preview_object(ref, kind)
        if own is not None and own.findtext("Properties/ObjectBelonging") != "Adopted":
            return own
        base = self.base.preview_object(ref, kind)
        if own is None:
            return base
        if base is None or own.findtext("Properties/ExtendedConfigurationObject", "").lower() != base.get("uuid", "").lower():
            return own
        target, source = own.find("Properties"), base.find("Properties")
        if target is not None and source is not None:
            for p in source:
                if target.find(p.tag) is None:
                    target.append(p)
        children = own.find("ChildObjects")
        if children is not None:
            used = {n.findtext("Properties/Name") for n in children}
            children.extend(n for n in base.findall("ChildObjects/*") if n.findtext("Properties/Name") not in used)
        return own


class Preview(Objects):
    """Resolve display-only assets and metadata through a verified source, preserving local edits."""

    def __init__(self, dump, source, root, minimal=False):
        super().__init__(dump, source[0])
        original_root = xml(source[1])
        _overlay(root, original_root)
        if minimal:
            self.original = original_root
            for child in original_root:
                if child.tag not in ("ChildItems", "Events") and root.find(child.tag) is None:
                    root.append(child)
            bar = root.find("AutoCommandBar")
            if bar is not None:
                for prop in original_root.findall("AutoCommandBar/*"):
                    if prop.tag != "ChildItems" and bar.find(prop.tag) is None:
                        bar.append(prop)

    def source_controls(self, layout, control):
        for key, path in (("children", ("ChildItems",)), ("bar", ("AutoCommandBar", "ChildItems"))):
            layout[key][:0] = [control(item, ref) for item, ref in indexed(self.original, "source-0", *path)]

    def preview_properties(self, ref, kind):
        obj = self.preview_object(ref, kind)
        return obj.find("Properties") if obj is not None else None

    def preview_picture(self, ref):
        return self.dump.preview_picture(ref) or self.base.preview_picture(ref)

    def preview_colors(self, refs):
        return self.base.preview_colors(refs) | self.dump.preview_colors(refs)

    def document_bases(self):
        return self.base.document_bases() | self.dump.document_bases()

    def important_commands(self):
        extra = {row[0]: row for row in self.dump.important_commands()}
        for row in self.base.important_commands():
            yield extra.pop(row[0], row)
        yield from extra.values()

    def owner(self, rel):
        path = rel[:-4] if rel.endswith(".xml") else rel
        for dump in (self.base, self.dump):
            try:
                file = dump.path(path + ".xml")
                if file.is_file():
                    return xml(file)
            except (OSError, ValueError, ParseError, LookupError):
                continue
        return None

    def inline_picture(self, rel, name, filename):
        return self.dump.inline_picture(rel, name, filename) or self.base.inline_picture(rel, name, filename)


def preview_attributes(attributes):
    return [dict(name=name, main=attr.findtext("MainAttribute") == "true", synonym=localized(attr, "Title"),
                 required=attr.findtext("FillCheck") == "ShowError", dataType=type_summary(attr),
                 length=attr.findtext("Type/StringQualifiers/Length", ""),
                 digits=attr.findtext("Type/NumberQualifiers/Digits", ""))
            for name, attr in attributes.items()]
