"""A signed selection from the working form, including its local picture files."""

from language import tr
import base64
import re
from xml.dom import minidom
from xml.sax.saxutils import quoteattr

import clipboard_data
import dynamic_list
import extension_forms
import form_commands
import form_controls
import form_rename
from data_types import ALL_GROUPS
from extension_forms import _children, _clean, _section, _text
from form_resources import valid_part, picture_path, picture_sources, safe_file
from metadata import xml
from properties import _ITEM_REFERENCES


def _name(node):
    return node.getAttribute("name")


def _items(root):
    for node in root.getElementsByTagName("*"):
        if node.parentNode.localName == "ChildItems" or node.localName in form_rename.PARTS:
            if _name(node):
                yield node


def _namespaces(node):
    result = {}
    while node.nodeType == node.ELEMENT_NODE:
        for key, value in node.attributes.items():
            if key.startswith("xmlns:"):
                result.setdefault(key, value)
        node = node.parentNode
    return result


def copy_items(dump, rel, raw, names, renames, pictures):
    if (not isinstance(names, list) or not names or not all(isinstance(n, str) and n for n in names)
            or len(set(names)) != len(names) or b"<!DOCTYPE" in raw or b"\0" in raw):
        raise ValueError(tr("Выберите элементы одной формы"))
    root = minidom.parseString(raw).documentElement
    if root.tagName != "Form":
        raise ValueError(tr("Выберите управляемую форму"))
    base = _section(root, "BaseForm")
    inherited = set()
    if base:
        inherited = {(n.tagName, n.getAttribute("id")) for n in _items(base)}
        root.removeChild(base)
    wanted = set(names)
    selected = [n for n in _items(root) if n.parentNode.tagName == "ChildItems" and _name(n) in wanted]
    if len(selected) != len(names) or {_name(n) for n in selected} != wanted:
        raise ValueError(tr("Состав формы изменился. Выберите элементы заново."))
    nested = {child for n in selected for child in _items(n)}
    sources = picture_sources(renames)
    errors, fragments, lines, files = [], [], [], []
    seen = set()
    remaining = 24 * 1024 * 1024  # base64 expands to the 32 MiB request limit
    for item in selected:
        if item in nested:
            continue
        _clean(item)
        for node in (item, *_items(item)):
            name = _name(node)
            if (node.tagName, node.getAttribute("id")) in inherited:
                errors.append(tr("{name} — элемент основной формы", {'name': name}))
            if name.casefold() in seen:
                errors.append(tr("{name} — имя неоднозначно", {'name': name}))
            seen.add(name.casefold())
            if node.parentNode.tagName == "ChildItems":
                lines.append(("" if node is item else "\t") + name)
            for prop in _children(node):
                if not prop.localName.endswith("Picture"):
                    continue
                for link in _children(prop):
                    if link.localName != "Abs":
                        continue
                    filename = _text(link)
                    try:
                        data = pictures.get((name, filename))
                        if data is None:
                            path = picture_path(rel, sources.get(name, name), filename)
                            with safe_file(dump.root, path).open("rb") as file:
                                data = file.read(remaining + 1)
                        if len(data) > remaining:
                            errors.append(tr("{name} — картинки занимают больше 24 МБ", {'name': name}))
                            continue
                        remaining -= len(data)
                        files.append((name, filename, base64.b64encode(data).decode("ascii")))
                    except (OSError, ValueError):
                        errors.append(tr("{name} — не удалось прочитать {filename}", {'name': name, 'filename': filename}))
        ancestor = item.parentNode
        while ancestor is not root and ancestor.tagName != "Table":
            ancestor = ancestor.parentNode
        path = _section(ancestor, "DataPath")
        fragments.append((item.toxml(), _namespaces(item), _text(path) if path else ""))
    if errors:
        raise ValueError(tr("Не удалось скопировать. {join}", {'join': (" · ".join(errors))}))
    data = dict(items=fragments, pictures=files, origin=clipboard_data.form_id(dump, rel), main=_main_type(xml(raw)))
    return dict(paste=clipboard_data.pack("form", data), text="\n".join(lines), kinds=[_kind(n) for n in selected if n not in nested])


def group_step(dump, rel, raw, spec):
    """Place a saved group with the same paste step as the form editor."""
    if (not isinstance(spec, dict) or spec.keys() - {"element", "parent", "before"}
            or not all(isinstance(value, str) for value in spec.values()) or not spec.get("element")):
        raise ValueError("Укажите группу формы и место вставки")
    root = clipboard_data.checked_xml(raw)
    if root.tag != "Form":
        raise ValueError("Выберите управляемую форму")
    controls = form_controls.controls(root)
    source = form_controls.find(controls, spec["element"])
    parents = {child: node for node in root.iter() for child in node}
    section = parents[source]
    groups = ("UsualGroup", "InvisibleGroup", "Pages", "Page", "ColumnGroup", "ButtonGroup", "CommandBar", "Popup")
    if section.tag != "ChildItems" or source.tag not in groups:
        raise ValueError("Выберите группу элементов формы")
    owner = parents[section]
    parent = owner
    if "parent" in spec:
        parent = form_controls.find(controls, spec["parent"]) if spec["parent"] else root
    if parent in source.iter() or source.tag not in form_controls.KINDS.get(parent.tag, ()):
        raise ValueError("Укажите допустимое место вставки за пределами исходной группы")

    def table(node):
        while node is not root and node.tag != "Table":
            node = parents[node]
        return node

    if table(owner) is not table(parent):
        raise ValueError("Копия группы должна остаться в той же таблице")
    before = spec.get("before", "")
    if "parent" not in spec and "before" not in spec:
        siblings = list(section)
        before = next((n.get("name") for n in siblings[siblings.index(source) + 1:] if n.get("name")), "")
    if before and sum(n.get("name") == before for n in parent.findall("ChildItems/*")) != 1:
        raise ValueError("Элемент для вставки не найден в выбранной группе или его имя неоднозначно")
    data = copy_items(dump, rel, raw, [spec["element"]], [], {})
    destination = "" if parent is root else parent.get("name", "")
    return {"element": dict(paste=data["paste"], parent=destination, before=before)}


def _unpack(source, raw):
    target = _namespaces(minidom.parseString(raw).documentElement)
    items = []
    if not source["items"] or len(source["items"]) > 10000:
        raise ValueError(tr(clipboard_data.INVALID))
    seen = set()
    for fragment, namespaces, _ in source["items"]:
        if not all(re.fullmatch(r"xmlns:[\w.-]+", key) and isinstance(uri, str) for key, uri in namespaces.items()):
            raise ValueError(tr(clipboard_data.INVALID))
        # Preserve QName values too, e.g. xsi:type="xs:string".
        attrs = "".join(f" {key}={quoteattr(uri)}" for key, uri in namespaces.items())
        wrapped = f"<ChildItems{attrs}>{fragment}</ChildItems>"
        tree = clipboard_data.checked_xml(wrapped.encode())
        if len(tree) != 1:
            raise ValueError(tr(clipboard_data.INVALID))
        item = minidom.parseString(wrapped).documentElement.firstChild
        for node in (item, *_items(item)):
            name = _name(node)
            if (not valid_part(name) or name.casefold() in seen or len(name) > 256
                    or not re.fullmatch(r"-?\d{1,10}", node.getAttribute("id"))):
                raise ValueError(tr(clipboard_data.INVALID))
            seen.add(name.casefold())
        for key, uri in namespaces.items():
            if target.get(key) != uri:
                item.setAttribute(key, uri)
        items.append(item)
    return items


def _kind(node):
    if node.tagName == "LableDecoration":
        return "LabelDecoration"
    if node.tagName.endswith("Field"):
        return "InputField"
    if node.tagName in {tag for tag, _ in form_controls.ADDITIONS.values()}:
        return "FormItemAddition"
    return node.tagName


def _allocate(items, occupied):
    taken = {n.get("name").casefold() for n in occupied}
    highest = max((int(n.get("id")) for n in occupied if n.get("id", "").isdigit()), default=0)
    original = {n.getAttribute("id") for item in items for n in (item, *_items(item))}
    names = {}
    for item in items:
        for node in (item, *_items(item)):
            old = _name(node)
            stem = old
            parent = node.parentNode
            if parent.tagName != "ChildItems" and _name(parent).casefold() in names:
                owner = _name(parent)
                if old.casefold().startswith(owner.casefold()):
                    stem = names[owner.casefold()] + old[len(owner):]
            number = 0
            while True:
                suffix = str(number) if number else ""
                candidate = stem[:80-len(suffix)] + suffix if parent.tagName == "ChildItems" else stem + suffix
                reserved = form_controls.reserved_names(_kind(node), candidate)
                if all(key.casefold() not in taken for key in reserved):
                    break
                number += 1
            taken.add(candidate.casefold())
            names[old.casefold()] = candidate
            highest += 1
            while str(highest) in original:
                highest += 1
            node.setAttribute("id", str(highest))
        # Use the original parent names until all its descendants have been allocated.
        for node in (item, *_items(item)):
            node.setAttribute("name", names[_name(node).casefold()])
    return names


def _main_type(root):
    main = extension_forms._main(root)
    return main.findtext("Type/Type", "").removeprefix("cfg:").split(".")[0] if main is not None else ""


def _standard_command(command, main, source, same):
    if command in ("Close", "Help") or same and main and main == source:
        return True
    if command in ("Write", "WriteAndClose"):
        return main == "ConstantsSet" or (main.endswith(("Object", "RecordManager", "RecordSet"))
                                          and main not in ("ReportObject", "DataProcessorObject"))
    if command in ("Post", "PostAndClose", "UndoPosting"):
        return main == "DocumentObject"
    if command in ("Create", "CreateFolder", "Copy", "Change", "Delete"):
        return main == "DynamicList"
    return main == source


# Fields with standard commands of their own, such as printing the map of a business process.
_COMMAND_FIELDS = ("DocumentField", "GraphicalSchemaField")
_LISTS = ("ChoiceParameters", "ChoiceList", "UserVisible", "UserEnabled", "AvailableTypes")


def _missing_links(prop, exists):
    tag = prop.localName
    value = _text(prop)
    style = prop.getAttribute("ref") or (value if tag.endswith(("Color", "Font", "Border")) else "")
    if style.startswith("style:") and style[6:] not in extension_forms.PLATFORM_STYLES and not exists("StyleItem." + style[6:]):
        yield style
    if tag == "ChoiceForm" and value and not exists(value):
        yield value
    if prop.parentNode.localName in _LISTS:
        for node in (prop, *prop.getElementsByTagName("*")):
            ref = node.getAttribute("name")
            if ref.startswith("Role.") and not exists(ref):
                yield ref
            if node.getAttribute("xsi:type") in ("xr:DesignTimeRef", "xr:MDObjectRef"):
                ref = _text(node)
                if ref and not exists(ref):
                    yield ref
            if node.localName in ("Type", "TypeSet"):
                ref = _text(node)
                kind, _, name = ref.removeprefix("cfg:").partition(".")
                if kind in ALL_GROUPS and name and not exists(ALL_GROUPS[kind] + "." + name):
                    yield ref


def _resolve(dump, rel, root, parent, items, names, available, source, spec):
    cleared = []
    exists = clipboard_data.link_checker(dump)
    same = source["origin"] == clipboard_data.form_id(dump, rel)
    main = _main_type(root)
    commands = {c.get("name", "").casefold(): c.get("name") for c in root.findall("Commands/Command")}
    if "clearedHandlers" not in spec:
        events = {_text(n).casefold() for item in items for n in item.getElementsByTagName("Event")}
        if events:
            module = (form_commands.module(dump, rel)[2] or b"").decode("utf-8-sig")
            methods = {name.casefold() for kind, name in form_commands.DECL.findall(module)
                       if kind.casefold() in ("procedure", "процедура")}
            spec["clearedHandlers"] = sorted(events - methods)
    controls = form_rename.controls(root)
    targets = {n.get("name").casefold(): n.get("name") for n in controls} | names
    tables = {n.get("name"): n.findtext("DataPath", "") for n in controls if n.tag == "Table"}
    documents = {n.get("name") for n in controls if n.tag.endswith(_COMMAND_FIELDS)}
    attributes = {a.get("name", "").casefold() for a in root.findall("Attributes/Attribute")}
    paths = {key.casefold(): key for key in available}
    for key, info in available.items():
        if info.get("alias"):
            paths.setdefault(info["alias"].casefold(), key)

    def data_path(value):
        key = value.lstrip("~").casefold()
        if key in paths:
            return paths[key]
        prefix, _, field = key.rpartition(".")
        if field.startswith("total") and prefix + "." + field[5:] in paths:
            return value
        if field in available.get(paths.get(prefix), {}).get("implicitFields", ()):
            return value
        return None

    def known_missing(value):
        # A complete dynamic list can disprove a missing column, even in the original form.
        first, _, tail = value.lstrip("~").partition(".")
        first = first.partition("[")[0]  # A row of a value table, as in Товары[0].Цена.
        if first.casefold() not in attributes:
            return True
        info = available.get(first, {})
        return info.get("unchecked") is False and tail and not data_path(first + "." + tail.split(".")[0])

    container = next((tables[n.get("name")] for n in controls if n.tag == "Table" and parent in n.iter()), None)
    for item in items:
        for node in (item, *_items(item)):
            if node.tagName.endswith(_COMMAND_FIELDS):
                documents.add(_name(node))
            elif node.tagName == "Table":
                path = _section(node, "DataPath")
                value = _text(path) if path else ""
                key = data_path(value)
                if same:
                    tables[_name(node)] = "" if known_missing(value) else value
                else:
                    tables[_name(node)] = key if "Table" in available.get(key, {}).get("kinds", {}) else ""

    def item_link(parts, index, data=False):
        if len(parts) <= index:
            return None
        target = targets.get(parts[index].casefold())
        if not target:
            return None
        if not data and target not in documents and (target not in tables or index == 2 and not tables[target]):
            return None
        parts[index] = target
        if data and len(parts) >= 3 and parts[2].casefold() in ("currentdata", "текущиеданные"):
            if not tables.get(target) or not same and len(parts) > 3 and not data_path(tables[target] + "." + ".".join(parts[3:])):
                return None
        return ".".join(parts)

    def resolve(node, value, table):
        tag = node.localName
        parts = value.split(".")
        if tag == "CommandName":
            if parts[:2] == ["Form", "Item"]:
                return item_link(parts, 2)
            if parts[:2] == ["Form", "Command"]:
                command = commands.get(parts[-1].casefold())
                return "Form.Command." + command if command else None
            if parts[:2] == ["Form", "StandardCommand"]:
                return value if _standard_command(parts[-1], main, source["main"], same) else None
            if parts[0] == "CommonCommand" or len(parts) == 4 and parts[2] in ("Command", "StandardCommand"):
                ref = ".".join(parts[:2]) if "StandardCommand" in parts else value
                return value if exists(ref) else None
        if tag == "CommandSource" and parts[0] == "Item":
            # 1C has accepted the source in this form, whatever its kind.
            return item_link(parts, 1, same)
        if tag == "Item" and node.parentNode.localName == "AdditionSource":
            return targets.get(value.casefold())
        if tag == "AssociatedTableElementId":
            target = targets.get(value.casefold())
            return target if target in tables else None
        if tag in _ITEM_REFERENCES:
            return targets.get(value.casefold())
        if tag.endswith("DataPath"):
            key = data_path(value)
            if not key and parts[0].lstrip("~") in ("Items", "Элементы"):
                return item_link(parts, 1, True)
            if preserve and not known_missing(value):
                return value
            if not key:
                return None
            if key not in available or value.startswith("~"):
                return value
            info = available[key]
            if tag == "RowPictureDataPath" and info["table"] != table:
                return None
            if tag == "DataPath":
                kind = node.parentNode.localName
                if kind == "LableField":
                    kind = "LabelField"
                if kind in form_controls.FIELDS and info["table"] != (table or ""):
                    return None
                if (kind in form_controls.FIELDS or kind == "Table") and kind not in form_controls.allowed_kinds(info):
                    return None
            return key
        if tag == "Event" and value.casefold() in spec.get("clearedHandlers", ()):
            return None
        if tag == "Ref" and parts[0] == "CommonPicture" and not exists(value):
            return None
        return value

    def visit(node, owner, table):
        if node.localName == "Table":
            table = tables[_name(node)]
        if node.parentNode.localName == "ChildItems" or node.localName in form_rename.PARTS:
            owner = _name(node)
        for child in _children(node):
            if child.localName == "ConditionalAppearance":
                node.removeChild(child)
                continue
            missing = [] if same else list(_missing_links(child, exists))
            if missing:
                cleared.extend(f"{owner} — {link}" for link in missing)
                node.removeChild(child)
                continue
            if _children(child):
                visit(child, owner, table)
                continue
            value = _text(child)
            if not value:
                continue
            result = resolve(child, value, table)
            if result == value:
                continue
            if not result:
                cleared.append(f"{owner} — {value}")
                if child.localName == "CommandName":
                    result = "0"
                elif node.localName in ("Link", "TypeLink", "LinkByType", "AdditionSource") or node.localName.endswith("Picture"):
                    node.parentNode.removeChild(node)
                    return
                else:
                    node.removeChild(child)
                    continue
            child.replaceChild(child.ownerDocument.createTextNode(result), child.firstChild)
        if node.localName in ("Events", "ChoiceParameterLinks", *_LISTS) and not _children(node):
            node.parentNode.removeChild(node)

    for item, (_, _, table_path) in zip(items, source["items"]):
        preserve = same and table_path == (container or "")
        if item.tagName == "Button":
            style = _section(item, "Type")
            if style and _text(style) in ("UsualButton", "CommandBarButton"):
                style.firstChild.data = "CommandBarButton" if parent.tag in form_controls.PANELS else "UsualButton"
        visit(item, _name(item), container)
    return cleared


def paste(dump, rel, raw, spec, available, pictures):
    if spec.keys() - {"paste", "parent", "before", "clearedHandlers"}:
        raise ValueError(tr("Проверьте место вставки"))
    if "clearedHandlers" in spec and not isinstance(spec["clearedHandlers"], list):
        raise ValueError(tr("Скопируйте элементы заново."))
    source = clipboard_data.unpack("form", spec["paste"])
    items = _unpack(source, raw)
    root = xml(raw)
    controls = form_rename.controls(root)
    parent = form_controls.find(controls, spec["parent"]) if spec.get("parent") else root
    invalid = [_name(n) for n in items if _kind(n) not in form_controls.KINDS.get(parent.tag, ())]
    if invalid:
        raise ValueError(tr("В это место нельзя вставить {join}", {'join': (", ".join(invalid))}))
    base = root.find("BaseForm")
    if base is not None:
        controls.extend(form_rename.controls(base))
        original = extension_forms.original(dump, rel)
        if original:
            controls.extend(form_rename.controls(xml(original[1])))
    names = _allocate(items, controls)
    bindings = (_text(node) for item in items for node in item.getElementsByTagName("*") if node.localName.endswith("DataPath"))
    available = dynamic_list.with_references(dump, available, bindings)
    cleared = _resolve(dump, rel, root, parent, items, names, available, source, spec)
    for old, filename, encoded in source["pictures"]:
        name = names[old.casefold()]
        picture_path(rel, name, filename)
        pictures[name, filename] = base64.b64decode(encoded, validate=True)
    content = "".join(n.toxml() for n in items)
    content = re.sub(r">[^<]*<", lambda m: m[0].replace("&quot;", '"'), content)
    return root, parent, content, dict(names=[_name(n) for n in items], cleared=cleared)
