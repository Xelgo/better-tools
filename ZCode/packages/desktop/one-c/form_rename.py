"""Rename a placed form control and review references in the form's own module."""

import re
from contextlib import contextmanager

import extension_forms
import form_commands
import form_controls
from form_resources import picture_path, safe_file
from metadata import validate_name, xml
from module_methods import TOKEN, line_end, line_number, line_start
from properties import _ITEM_REFERENCES, _spans, inspect_xml
from storage import checked, move_verified

KEYWORDS = set("""
если тогда иначеесли иначе конецесли для каждого из по цикл конеццикла пока прервать продолжить
процедура конецпроцедуры функция конецфункции перем экспорт знач возврат попытка исключение
конецпопытки вызватьисключение выполнить перейти новый добавитьобработчик удалитьобработчик
и или не истина ложь неопределено null
if then elsif else endif for each in to do enddo while break continue procedure endprocedure
function endfunction var export val return try except endtry raise execute goto new addhandler
removehandler and or not true false undefined
""".split())
PARTS = {tag for tag, _ in (*form_controls.TABLE, *form_controls.ADDITIONS.values())}
PARTS.update(("SelectedItemsActionsPanel", "RowActionsPanel"))


def name_edit(raw, start, end, new_name):
    match = re.match(rb"""<[^\s>]+(?:\s+[^\s=]+\s*=\s*(?:"[^"]*"|'[^']*'))*?\s+name\s*=\s*(["'])(.*?)\1""",
                     raw[start:end])
    if not match:
        raise ValueError("Не найдено имя узла в XML")
    return start + match.start(2), start + match.end(2), new_name.encode()


def controls(root):
    # Event/@name and other named properties are outside the namespace of form items.
    placed = set(root.iterfind(".//ChildItems/*"))
    return [n for n in form_controls.controls(root) if n.tag in PARTS or n in placed]


def replacements(root, name, new, source):
    items = controls(root)
    target = form_controls.find(items, name)
    if target not in root.iterfind(".//ChildItems/*"):
        raise ValueError("Эта часть формы меняет имя вместе с владельцем")
    if target in extension_forms.borrowed_items(root):
        raise ValueError("Элемент принадлежит основной форме. Переименовать его можно в основной конфигурации.")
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
        raise ValueError("Имя элемента неоднозначно")
    reserved = set(form_controls.reserved_names(target.tag, new)) | set(changes.values())
    for candidate in reserved:
        if candidate.casefold() in taken:
            raise ValueError("Имя элемента уже занято — " + candidate)
    return changes


def reference(parent, node, names):
    value = (node.text or "").strip()
    if not value or len(node):
        return
    if (parent.tag == "AdditionSource" and node.tag == "Item") or node.tag in _ITEM_REFERENCES:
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
    if not isinstance(spec, dict) or spec.keys() - {"name", "newName", "moduleRevision", "selected"}:
        raise ValueError("Укажите элемент формы и новое имя")
    name, new = validate_name(spec.get("name")), validate_name(spec.get("newName"))
    if new.casefold() in KEYWORDS:
        raise ValueError("Укажите имя, которое не совпадает с ключевым словом 1С")
    root = xml(raw)
    source = extension_forms.original(dump, rel) if root.find("BaseForm") is not None else None
    changes = replacements(root, name, new, source)
    names = {node.get("name").casefold(): value for node, value in changes.items()}
    ids, links = {root: "0"}, {}
    for parent in root.iter():
        if parent not in ids:
            continue
        for i, node in enumerate(parent):
            if node.tag == "BaseForm":
                continue
            ids[node] = f"{ids[parent]}.{i}"
            value = reference(parent, node, names)
            if value:
                links[ids[node]] = value.encode()
    attrs = {ids[node]: value for node, value in changes.items()}
    if support.rules:
        nodes = inspect_xml(raw)["nodes"]
        support.annotate(nodes, mode)
        if any(not n["support"] and any(ref == n["id"] or ref.startswith(n["id"] + ".") for ref in attrs.keys() | links.keys())
               for n in nodes):
            raise ValueError("Переименование запрещено правилами поддержки")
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
    tokens = [m for m in TOKEN.finditer(text) if not m.group().startswith(("//", "#"))]
    words = [m.group().casefold() for m in tokens]

    def collection(i):
        if i < 0 or words[i] not in ("items", "элементы"):
            return False
        if i == 0 or words[i - 1] != ".":
            return True
        return (i >= 2 and words[i - 2] in ("этотобъект", "thisobject", "этаформа", "thisform")
                and (i == 2 or words[i - 3] != "."))

    for i, token in enumerate(tokens):
        word = words[i]
        if word in names and i >= 2 and words[i-1] == "." and collection(i-2) and words[i+1:i+2] != ["("]:
            yield token.start(), token.end(), names[word], True
        elif word.startswith(('"', '|')):
            indexed = i >= 2 and words[i-1] == "[" and collection(i-2) and words[i+1:i+2] == ["]"]
            for match in re.finditer(r"\w+", token.group()):
                key = match.group().casefold()
                if key in names:
                    yield token.start() + match.start(), token.start() + match.end(), names[key], indexed and word == f'"{key}"'


def module_edits(dump, rel, steps, support, revision, preview):
    address, path, old = form_commands.module(dump, rel)
    locked = not dump.permission(address, old, support)[0]
    updated = old
    for spec, changes in steps:
        stamp = revision(updated) if updated is not None else "missing"
        text = (updated or b"").decode("utf-8")
        hits = list(occurrences(text, {name.casefold(): new for name, new in changes.items()}))
        if preview and spec is steps[-1][0] and "selected" not in spec:
            rows = [dict(line=line_number(text, a), before=text[line_start(text, a):a].lstrip("\ufeff \t"),
                         name=text[a:b], after=text[b:line_end(text, b)], newName=new, certain=certain)
                    for a, b, new, certain in hits]
            return dict(rows=rows, locked=locked, revision=stamp)
        if spec.get("moduleRevision") != stamp:
            raise ValueError("Модуль изменился. Отмените переименование и повторите его.")
        selected = spec.get("selected")
        if not isinstance(selected, list) or any(type(i) is not int or not 0 <= i < len(hits) for i in selected):
            raise ValueError("Проверьте выбранные места в модуле")
        if selected:
            if locked:
                raise ValueError("Модуль формы заблокирован правилами поддержки")
            for i in sorted(set(selected), reverse=True):
                a, b, new, _ = hits[i]
                text = text[:a] + new + text[b:]
            updated = text.encode()
    return address, path, old, updated


def move_folder(old, new):
    if new.exists() and old.name.casefold() == new.name.casefold() and old.samefile(new):
        old.rename(new)
    else:
        move_verified(old, new)


@contextmanager
def pictures(root, rel, steps):
    moved = []
    try:
        for _, changes in steps:
            for name, new in changes.items():
                old = checked(root / picture_path(rel, name, "Picture.png")).parent
                if not old.exists():
                    continue
                target = checked(root / picture_path(rel, new, "Picture.png")).parent
                for file in old.iterdir():
                    safe_file(root, picture_path(rel, name, file.name))
                move_folder(old, target)
                moved.append((target, old))
        yield
    except BaseException:
        for current, previous in reversed(moved):
            move_folder(current, previous)
        raise
