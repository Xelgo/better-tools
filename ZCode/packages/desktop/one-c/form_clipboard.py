"""A signed selection from the working form, including its local picture files."""

import base64
import hmac
import json
import secrets
from xml.dom import minidom
from xml.sax.saxutils import quoteattr

import extension_forms
import form_commands
import form_controls
import form_rename
from extension_forms import _children, _clean, _section, _text
from form_resources import picture_path, picture_sources, safe_file
from metadata import xml
from properties import _ITEM_REFERENCES

_KEY = secrets.token_bytes(32)


def _signature(payload):
    return hmac.digest(_KEY, payload.encode(), "sha256").hex()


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
        raise ValueError("Выберите элементы одной формы")
    root = minidom.parseString(raw).documentElement
    if root.tagName != "Form":
        raise ValueError("Выберите управляемую форму")
    base = _section(root, "BaseForm")
    inherited = set()
    if base:
        inherited = {(n.tagName, n.getAttribute("id")) for n in _items(base)}
        root.removeChild(base)
    wanted = set(names)
    selected = [n for n in _items(root) if n.parentNode.tagName == "ChildItems" and _name(n) in wanted]
    if len(selected) != len(names) or {_name(n) for n in selected} != wanted:
        raise ValueError("Состав формы изменился. Выберите элементы заново.")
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
                errors.append(name + " — элемент основной формы")
            if name.casefold() in seen:
                errors.append(name + " — имя неоднозначно")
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
                            errors.append(name + " — картинки занимают больше 24 МБ")
                            continue
                        remaining -= len(data)
                        files.append((name, filename, base64.b64encode(data).decode("ascii")))
                    except (OSError, ValueError):
                        errors.append(name + " — не удалось прочитать " + filename)
        fragments.append((item.toxml(), _namespaces(item)))
    if errors:
        raise ValueError("Не удалось скопировать. " + " · ".join(errors))
    payload = json.dumps(dict(items=fragments, pictures=files), ensure_ascii=False)
    return dict(paste=_signature(payload) + payload, text="\n".join(lines), kinds=[_kind(n) for n in selected if n not in nested])


def _unpack(value, raw):
    if not isinstance(value, str) or not hmac.compare_digest(value[:64].encode(), _signature(value[64:]).encode()):
        raise ValueError("Данные буфера изменились. Скопируйте элементы заново.")
    source = json.loads(value[64:])
    target = _namespaces(minidom.parseString(raw).documentElement)
    items = []
    for fragment, namespaces in source["items"]:
        # Preserve QName values too, e.g. xsi:type="xs:string".
        attrs = "".join(f" {key}={quoteattr(uri)}" for key, uri in namespaces.items())
        wrapped = f"<ChildItems{attrs}>{fragment}</ChildItems>"
        item = minidom.parseString(wrapped).documentElement.firstChild
        for key, uri in namespaces.items():
            if target.get(key) != uri:
                item.setAttribute(key, uri)
        items.append(item)
    return items, source["pictures"]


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


def _resolve(dump, rel, root, parent, items, names, available):
    cleared = []
    commands = {c.get("name", "").casefold(): c.get("name") for c in root.findall("Commands/Command")}
    methods = {name.casefold() for kind, name in form_commands.DECL.findall(
        (form_commands.module(dump, rel)[2] or b"").decode("utf-8-sig")) if kind.casefold() in ("procedure", "процедура")}
    controls = form_rename.controls(root)
    targets = {n.get("name").casefold(): n.get("name") for n in controls} | names
    tables = {n.get("name"): n.findtext("DataPath", "") for n in controls if n.tag == "Table"}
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

    container = next((tables[n.get("name")] for n in controls if n.tag == "Table" and parent in n.iter()), None)
    for item in items:
        for node in (item, *_items(item)):
            if node.tagName == "Table":
                path = _section(node, "DataPath")
                key = data_path(_text(path)) if path else None
                tables[_name(node)] = key if available.get(key, {}).get("kind") == "Table" else ""

    def item_link(parts, index, data=False):
        if len(parts) <= index:
            return None
        target = targets.get(parts[index].casefold())
        if not target:
            return None
        parts[index] = target
        if data and len(parts) >= 3 and parts[2].casefold() in ("currentdata", "текущиеданные"):
            if not tables.get(target) or len(parts) > 3 and not data_path(tables[target] + "." + ".".join(parts[3:])):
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
            if parts[0] == "CommonCommand" and dump.preview_properties(parts[-1], "CommonCommand") is None:
                return None
            if len(parts) == 4 and parts[2] == "Command" and parts[0] != "Form":
                obj = dump.preview_object(parts[1], parts[0])
                if obj is None or not any(c.text == parts[3] for c in obj.findall("ChildObjects/Command/Properties/Name")):
                    return None
        if tag == "CommandSource" and parts[0] == "Item":
            return item_link(parts, 1)
        if tag == "AssociatedTableElementId" or tag == "Item" and node.parentNode.localName == "AdditionSource":
            target = targets.get(value.casefold())
            return target if target in tables else None
        if tag in _ITEM_REFERENCES:
            return targets.get(value.casefold())
        if tag.endswith("DataPath"):
            key = data_path(value)
            if not key and parts[0].lstrip("~") in ("Items", "Элементы"):
                return item_link(parts, 1, True)
            if not key:
                return None
            if key not in available or value.startswith("~"):
                return value
            info = available[key]
            if tag == "RowPictureDataPath" and info["table"] != table:
                return None
            if tag == "DataPath" and node.parentNode.localName.endswith("Field") and (
                    info["table"] != (table or "") or info["kind"] == "Table"):
                return None
            if tag == "DataPath" and node.parentNode.localName == "Table" and info["kind"] != "Table":
                return None
            return key
        if tag == "Event" and value.casefold() not in methods:
            return None
        if tag == "Ref" and parts[0] == "CommonPicture" and dump.preview_properties(parts[-1], "CommonPicture") is None:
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
        if node.localName in ("Events", "ChoiceParameterLinks") and not _children(node):
            node.parentNode.removeChild(node)

    for item in items:
        if item.tagName == "Button":
            style = _section(item, "Type")
            if style and _text(style) in ("UsualButton", "CommandBarButton"):
                style.firstChild.data = "CommandBarButton" if parent.tag in form_controls.PANELS else "UsualButton"
        visit(item, _name(item), container)
    return cleared


def paste(dump, rel, raw, spec, available, pictures):
    if spec.keys() - {"paste", "parent", "before"}:
        raise ValueError("Проверьте место вставки")
    items, files = _unpack(spec["paste"], raw)
    root = xml(raw)
    controls = form_rename.controls(root)
    parent = form_controls.find(controls, spec["parent"]) if spec.get("parent") else root
    invalid = [_name(n) for n in items if _kind(n) not in form_controls.KINDS.get(parent.tag, ())]
    if invalid:
        raise ValueError("В это место нельзя вставить " + ", ".join(invalid))
    base = root.find("BaseForm")
    if base is not None:
        controls.extend(form_rename.controls(base))
        source = extension_forms.original(dump, rel)
        if source:
            controls.extend(form_rename.controls(xml(source[1])))
    names = _allocate(items, controls)
    cleared = _resolve(dump, rel, root, parent, items, names, available)
    for old, filename, encoded in files:
        name = names[old.casefold()]
        picture_path(rel, name, filename)
        pictures[name, filename] = base64.b64decode(encoded)
    return root, parent, "".join(n.toxml() for n in items), dict(names=[_name(n) for n in items], cleared=cleared)
