"""Rename a placed form control and review references in the form's own module."""

import json
from language import tr
import re
from collections import Counter

import extension_forms
import form_commands
import form_controls
import form_resources
from metadata import existing_name, validate_name, xml
from module_methods import TOKEN, line_end, line_number, line_start
from properties import _ITEM_REFERENCES, _spans, inspect_xml, item_links

PARTS = {tag for tag, _ in (*form_controls.TABLE, *form_controls.ADDITIONS.values())}
PARTS.update(("SelectedItemsActionsPanel", "RowActionsPanel"))


def name_edit(raw, start, end, new_name, attribute=b"name"):
    match = re.match(rb"""<[^\s>]+(?:\s+[^\s=]+\s*=\s*(?:"[^"]*"|'[^']*'))*?\s+""" + attribute + rb"""\s*=\s*(["'])(.*?)\1""",
                     raw[start:end])
    if not match:
        raise ValueError(tr("Не найдено имя узла в XML"))
    return start + match.start(2), start + match.end(2), new_name.encode()


def controls(root):
    # Event/@name and other named properties are outside the namespace of form items.
    placed = set(root.iterfind(".//ChildItems/*"))
    return [n for n in form_controls.controls(root) if n.tag in PARTS or n in placed]


def replacements(root, name, new, source):
    items = controls(root)
    target = form_controls.find(items, name)
    if target not in root.iterfind(".//ChildItems/*"):
        raise ValueError(tr("Эта часть формы меняет имя вместе с владельцем"))
    if target in extension_forms.borrowed_items(root):
        raise ValueError(tr("Элемент принадлежит основной форме. Переименовать его можно в основной конфигурации."))
    changes = {target: new}
    for owner in target.iter():
        if owner not in changes:
            continue
        for part in owner:
            old = part.get("name", "")
            if part.tag in PARTS and old.casefold().startswith(name.casefold()):
                changes[part] = new + old[len(name):]
    base = root.find("BaseForm")
    others = [n for n in items if n not in changes]
    if base is not None:
        others.extend(controls(base))
    if source:
        others.extend(controls(xml(source[1])))
    taken = {n.get("name").casefold() for n in others}
    names = {n.get("name").casefold() for n in changes}
    if len(names) != len(changes) or names.intersection(taken):
        raise ValueError(tr("Имя элемента неоднозначно"))
    reserved = set(form_controls.reserved_names(target.tag, new)) | set(changes.values())
    for candidate in reserved:
        if candidate.casefold() in taken:
            raise ValueError(tr("Имя элемента уже занято — {candidate}", {'candidate': candidate}))
    return changes


def reference(parent, node, names, links):
    value = (node.text or "").strip()
    if not value or len(node):
        return
    if node in links or (parent.tag == "AdditionSource" and node.tag == "Item") or node.tag in _ITEM_REFERENCES:
        return names.get(value.casefold())
    parts = value.split(".")
    if node.tag == "CommandName" and parts[:2] == ["Form", "Item"]:
        index = 2
    elif node.tag == "CommandSource" and parts[0] == "Item":
        index = 1
    elif node.tag.endswith("DataPath") and parts[0].lstrip("~") in ("Items", "Элементы"):
        index = 1
    else:
        return
    if len(parts) > index and parts[index].casefold() in names:
        parts[index] = names[parts[index].casefold()]
        return ".".join(parts)


def rename(dump, rel, raw, spec, support, mode):
    if not isinstance(spec, dict) or spec.keys() - {"name", "newName", "moduleRevision", "selected", "reviewRevision"}:
        raise ValueError(tr("Укажите элемент формы и новое имя"))
    name, new = existing_name(spec.get("name")), validate_name(spec.get("newName"))
    if "reviewRevision" in spec and name == new:
        raise ValueError("Укажите новое имя группы")
    root = xml(raw)
    source = extension_forms.original(dump, rel) if root.find("BaseForm") is not None else None
    changes = replacements(root, name, new, source)
    names = {node.get("name").casefold(): value for node, value in changes.items()}
    fields = item_links(root)
    ids, links = {root: "0"}, {}
    for parent in root.iter():
        if parent not in ids:
            continue
        for i, node in enumerate(parent):
            if node.tag == "BaseForm":
                continue
            ids[node] = f"{ids[parent]}.{i}"
            value = reference(parent, node, names, fields)
            if value:
                links[ids[node]] = value.encode()
    attrs = {ids[node]: value for node, value in changes.items()}
    if support.rules:
        nodes = inspect_xml(raw)["nodes"]
        support.annotate(nodes, mode)
        if any(not n["support"] and any(ref == n["id"] or ref.startswith(n["id"] + ".") for ref in attrs.keys() | links.keys())
               for n in nodes):
            raise ValueError(tr("Переименование запрещено правилами поддержки"))
    edits = []
    for ref, (start, end) in _spans(raw, attrs, whole=True).items():
        edits.append(name_edit(raw, start, end, attrs[ref]))
    if links:
        edits.extend((a, b, links[ref]) for ref, (a, b, _, _) in _spans(raw, links).items())
    result = bytearray(raw)
    for start, end, value in sorted(edits, reverse=True):
        result[start:end] = value
    return bytes(result), {node.get("name"): value for node, value in changes.items()}


def occurrences(text, names):
    """Only a direct access to this form's collection is checked by default."""
    from usages import Code, SELF

    code = Code(text.replace("\ufeff", " ", 1) if text.startswith("\ufeff") else text)
    tokens = [m for m in TOKEN.finditer(text) if not m.group().startswith(("//", "#"))]
    words = [m.group().casefold() for m in tokens]

    def direct(i):
        if words[i] not in ("items", "элементы"):
            return False
        if i == 0 or words[i - 1] != ".":
            return not code.shadowed(tokens[i].start(), words[i])
        return i >= 2 and words[i - 2] in SELF and (i == 2 or words[i - 3] != ".")

    for i, token in enumerate(tokens):
        word = words[i]
        if (word in names and i >= 2 and words[i-1] == "." and words[i+1:i+2] != ["("]
                and words[i-2] in ("items", "элементы", "childitems", "подчиненныеэлементы")):
            yield token.start(), token.end(), names[word], direct(i-2)
        elif word.startswith(('"', '|')):
            indexed = i >= 2 and words[i-1] == "[" and direct(i-2) and words[i+1:i+2] == ["]"]
            for match in re.finditer(r"\w+", token.group()):
                key = match.group().casefold()
                if key in names:
                    yield token.start() + match.start(), token.start() + match.end(), names[key], indexed and word == f'"{key}"'


def review_keys(rows, revision):
    # Ignore shifted line numbers. Don't guess which duplicate survived a deletion.
    keys = [revision("\0".join((r["before"], r["name"], r["after"], str(r["certain"]))).encode()) for r in rows]
    counts, seen = Counter(keys), Counter()
    for row, key in zip(rows, keys):
        seen[key] += 1
        yield [row["line"], row["name"], f"{key}:{seen[key]}:{counts[key]}"]


def module_edits(dump, rel, steps, support, revision, preview, skipped, *, form_revision, conflict):
    address, path, old = form_commands.module(dump, rel)
    locked = not dump.permission(address, old, support)[0]
    updated = old
    for spec, changes in steps:
        text = (updated or b"").decode("utf-8")
        hits = list(occurrences(text, {name.casefold(): new for name, new in changes.items()}))
        rows = [dict(line=line_number(text, a), before=text[line_start(text, a):a].lstrip("\ufeff \t"),
                     name=text[a:b], after=text[b:line_end(text, b)], newName=new, certain=certain)
                for a, b, new, certain in hits]
        stamp = list(review_keys(rows, revision))
        if "reviewRevision" in spec:
            if len(steps) != 1:
                raise ValueError("Проверьте переименование отдельно от других изменений")
            resources = form_resources.rename_stamps(dump.root, rel, changes)
            review = revision(json.dumps(
                [str(dump.root), rel, form_revision, spec["name"], spec["newName"],
                 revision(old) if old is not None else None, locked, rows, resources], sort_keys=True
            ).encode())
            if preview:
                return dict(rows=rows, locked=locked, reviewRevision=review)
            if spec["reviewRevision"] != review:
                raise conflict("Форма, модуль или ресурсы изменились. Повторите обзор ссылок.")
            original = stamp
        elif preview and spec is steps[-1][0] and "selected" not in spec:
            return dict(rows=rows, locked=locked, revision=stamp)
        else:
            original = spec.get("moduleRevision")
        selected = spec.get("selected")
        if (not isinstance(original, list) or not isinstance(selected, list)
                or any(type(i) is not int or not 0 <= i < len(original) for i in selected)):
            raise ValueError(tr("Проверьте выбранные места в модуле"))
        positions = {key: i for i, (_, _, key) in enumerate(stamp)}
        found = set()
        for i in sorted(set(selected)):
            row = original[i]
            if not isinstance(row, list) or len(row) != 3 or not isinstance(row[2], str):
                raise ValueError(tr("Проверьте выбранные места в модуле"))
            line, name, key = row
            if key in positions:
                found.add(positions[key])
            else:
                skipped.append(tr("\"{name}\" (строка {line})", {'name': format(name), 'line': format(line)}))
        if found:
            if locked:
                raise ValueError(tr("Модуль формы заблокирован правилами поддержки"))
            for i in sorted(found, reverse=True):
                a, b, new, _ = hits[i]
                text = text[:a] + new + text[b:]
            updated = text.encode()
    return address, path, old, updated
