"""Three-way update of Designer's working Form and its embedded BaseForm."""

from language import tr
from pathlib import Path
from collections import defaultdict
from difflib import SequenceMatcher
from xml.dom import minidom
from xml.parsers.expat import ExpatError

from extension_forms import _children, _clean, _project, _section, _text, empty_snapshot

ROOT = ("Form",)
GROUPS = {"ChildItems", "Attributes", "Commands", "Parameters", "Columns"}


def _signature(node):
    if node is None:
        return None
    return (node.tagName, tuple(sorted(node.attributes.items())),
            tuple(_signature(e) if e.nodeType == e.ELEMENT_NODE else e.toxml()
                  for e in node.childNodes if e.nodeType != e.COMMENT_NODE))


def _identity(node, parent):
    tag = node.tagName
    if tag in GROUPS:
        return parent + (tag,)
    ident = node.getAttribute("id")
    if not ident:
        return None
    if tag in ("Attribute", "Command", "Parameter"):
        return (tag, ident)
    if tag == "Column":
        return parent + (tag, ident)
    return ("control", ident)


class Tree:
    """Index movable nodes independently of their XML path. Anonymous lists stay with their owner."""

    def __init__(self, root):
        self.nodes, self.parent, self.paths = {}, {}, {}
        self.props, self.order = defaultdict(dict), defaultdict(list)
        self.visit(root, ROOT, None, "0")

    def visit(self, node, key, parent, ref):
        if key in self.nodes:
            raise ValueError(tr("Повторяется идентификатор элемента формы {value}", {'value': key[-1]}))
        self.nodes[key], self.parent[key], self.paths[ref] = node, parent, key
        for i, child in enumerate(_children(node)):
            if child.tagName == "BaseForm":
                continue
            subkey = _identity(child, key)
            if subkey is None:
                tag = child.tagName
                if tag not in self.props[key]:
                    self.order[key].append(tag)
                self.props[key].setdefault(tag, []).append(child)
            else:
                self.order[key].append(subkey)
                self.visit(child, subkey, key, f"{ref}.{i}")

    def label(self, key):
        return self.nodes[key].getAttribute("name") or self.nodes[key].tagName

    def state(self, key):
        item = self.nodes[key]
        attrs = {k: v for k, v in item.attributes.items() if not k.startswith("xmlns")}
        return (item.tagName if key != ROOT else "Form", attrs, self.parent[key],
                {k: _values(values) for k, values in self.props[key].items()})

    def changed(self, before):
        common = self.nodes.keys() & before.nodes.keys()
        changes = set(self.nodes.keys() - common)
        for key in common:
            if self.state(key) != before.state(key):
                changes.add(key)
            # Ignore index shifts caused only by inserting, removing or reparenting siblings.
            old = [k for k in before.order[key] if k in common and self.parent[k] == key]
            new = [k for k in self.order[key] if k in common and before.parent[k] == key]
            if old != new:
                for tag, _, _, start, stop in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
                    if tag in ("insert", "replace"):
                        changes.update(new[start:stop])
        return changes


def _values(nodes):
    return tuple(map(_signature, nodes or ()))


def _event_changes(before, now, key):
    def handlers(tree):
        result = defaultdict(list)
        for group in tree.props[key].get("Events", ()):
            for event in _children(group, "Event"):
                result[event.getAttribute("name")].append((event.getAttribute("callType") or "Before", _text(event)))
        return result

    old, current = handlers(before), handlers(now)
    return sorted(event for event in old.keys() | current.keys() if sorted(old[event]) != sorted(current[event]))


def _compare_properties(before, now, nodes):
    """Compare projected properties, including schema defaults and separate localized values."""
    from properties import inspect_xml

    common = {now.paths[n["id"]]: n for n in nodes if n.get("extensionChanged") and
              now.paths.get(n["id"]) in before.nodes and n.get("extensionOrigin") in ("borrowed", "extension")}
    if not common:
        return
    # Reuse the form inspector so an omitted field has exactly the same default as in the editor.
    shell = now.nodes[ROOT].cloneNode(False)
    for name, value in before.nodes[ROOT].attributes.items():
        if name == "xmlns" or name.startswith("xmlns:"):
            shell.setAttribute(name, value)
    for child in _children(before.nodes[ROOT]):
        shell.appendChild(child.cloneNode(True))
    baseline = inspect_xml(shell.toxml(encoding="utf-8"))["nodes"]
    for original in baseline:
        key = before.paths.get(original["id"])
        if key not in common:
            continue
        current = common[key]
        source = {(p["key"], p["label"]): p for p in original["props"]}
        changed = {k for k in before.props[key].keys() | now.props[key].keys()
                   if _values(before.props[key].get(k)) != _values(now.props[key].get(k))}
        current["changedProperties"] = sorted(changed)
        if "Events" in changed:
            current["changedEvents"] = _event_changes(before, now, key)
        for prop in current["props"]:
            name = prop["key"]
            if name in ("BaseForm", "Event"):
                continue
            old = source.get((name, prop["label"]))
            value = old["value"] if old else prop.get("default", "")
            if value != prop["value"]:
                prop["baseValue"] = value
            elif prop["kind"] == "readonly" and name in changed and not prop.get("implicit"):
                # The display string can hide changes inside a nested type or composite property.
                prop["extensionChanged"] = True


def _parse(raw):
    if b"<!DOCTYPE" in raw:
        raise ValueError(tr("Требуется XML формы без DTD"))
    try:
        root = minidom.parseString(raw).documentElement
    except ExpatError as error:
        raise ValueError(tr("Не удалось прочитать XML формы")) from error
    if root.tagName != "Form":
        raise ValueError(tr("Нужна управляемая форма"))
    _clean(root)
    return root


def _snapshot(source, before):
    form = _parse(source)
    attrs = _section(before, "Attributes")
    names = {n.getAttribute("name"): n.getAttribute("id") for n in _children(attrs, "Attribute")} if attrs else {}
    _project(form, "", "", set(names))
    # Designer appends attributes in adoption order, independently of their source order.
    # Keep that order and the assigned ids, but compare the current source definitions.
    projected = _section(form, "Attributes")
    current = {n.getAttribute("name"): n for n in _children(projected, "Attribute")}
    appearance = _section(projected, "ConditionalAppearance")
    for name, ident in names.items():
        if name in current:
            current[name].setAttribute("id", ident)
            projected.insertBefore(current[name], appearance)
    base = form.ownerDocument.createElement("BaseForm")
    base.setAttribute("version", form.getAttribute("version"))
    for child in _children(form):
        base.appendChild(child)
    return base


def describe_changes(raw, source, nodes):
    info = dict(available=False, outdated=False, removed=[], changedCount=0, reason="")
    for node in nodes:
        node["extensionChanged"] = node.get("extensionOrigin") == "own"
    try:
        working = _parse(raw)
        base = _section(working, "BaseForm")
        before, now = Tree(base), Tree(working)
        changes = now.changed(before)
        for node in nodes:
            node["extensionChanged"] = now.paths.get(node["id"]) in changes
        _compare_properties(before, now, nodes)
        info["removed"] = [dict(kind=node.tagName, name=before.label(key))
                           for key, node in before.nodes.items() if key not in now.nodes and node.hasAttribute("name")
                           and node.tagName not in ("ContextMenu", "ExtendedTooltip")]
        info["changedCount"] = sum(node["extensionChanged"] for node in nodes) + len(info["removed"])
        if not source:
            info["reason"] = tr("Исходная форма недоступна или изменился её идентификатор")
        else:
            fresh = _snapshot(source, base)
            info.update(available=True, outdated=_signature(base) != _signature(fresh))
            if empty_snapshot(base) and not empty_snapshot(fresh):
                info["minimal"] = True
    except ValueError as error:
        info["reason"] = str(error)
    return info


def _pick(old, local, fresh, label, key=lambda v: v):
    if key(local) == key(old):
        return fresh
    if key(fresh) in (key(old), key(local)):
        return local
    raise ValueError(tr("Конфликт обновления формы — {label}", {'label': label}))


def _sequence(old, local, fresh, wanted, label):
    # Merge the surviving order first, then anchor additions to the closest surviving sibling.
    common = set(old) & set(local) & set(fresh) & wanted
    orders = [[k for k in seq if k in common] for seq in (old, local, fresh)]
    result = _pick(*orders, tr("{label} · порядок", {'label': label}))[:]
    for seq in (fresh, local):
        cursor = 0
        for i, item in enumerate(seq):
            if item not in wanted:
                continue
            if item in result:
                cursor = result.index(item) + 1
            else:
                if not cursor:
                    anchor = next((n for n in seq[i+1:] if n in result), None)
                    cursor = result.index(anchor) if anchor is not None else len(result)
                result.insert(cursor, item)
                cursor += 1
    return result


def _renumber(old, local, fresh):
    conflicts = (local.nodes.keys() & fresh.nodes.keys()) - old.nodes.keys()
    ids = [k for k in conflicts if k[0] == "control" and len(k) == 2]
    if not ids:
        return local
    maximum = max(int(k[1]) for k in local.nodes.keys() | fresh.nodes.keys()
                  if k[0] == "control" and len(k) == 2)
    for index, key in enumerate(sorted(ids), maximum + 1):
        node = local.nodes[key]
        if node.getAttribute("name") == fresh.nodes[key].getAttribute("name"):
            raise ValueError(tr("Совпали имена новых элементов — {label}", {'label': (local.label(key))}))
        if any(e.firstChild and e.firstChild.nodeValue == key[1]
               for e in local.nodes[ROOT].getElementsByTagName("*") if e.tagName.lower().endswith("id")):
            raise ValueError(tr("Нельзя перенумеровать элемент со ссылками — {label}", {'label': (local.label(key))}))
        node.setAttribute("id", str(index))
    return Tree(local.nodes[ROOT])


def _merge(old, local, fresh):
    local = _renumber(old, local, fresh)
    local_changes, upstream_changes = local.changed(old), fresh.changed(old)
    parents, merged, props = {}, {}, defaultdict(dict)
    for k in local.nodes.keys() | fresh.nodes.keys():
        a, b, c = (tree.nodes.get(k) for tree in (old, local, fresh))
        if a is not None and (b is None or c is None):
            if k in local_changes or k in upstream_changes:
                raise ValueError(tr("Удаление изменённого элемента — {label}", {'label': (old.label(k))}))
            continue
        label = local.label(k) if b is not None else fresh.label(k)
        parents[k] = _pick(old.parent.get(k), local.parent.get(k), fresh.parent.get(k), tr("{label} · перемещение", {'label': label}))
        if b is None or c is None:
            source = local if b is not None else fresh
            merged[k], props[k] = source.nodes[k].cloneNode(False), source.props[k]
            continue
        if a is None and b.tagName not in GROUPS:
            raise ValueError(tr("Два новых элемента имеют одинаковый идентификатор — {label}", {'label': label}))
        merged[k] = b.cloneNode(False)
        if k != ROOT and a is not None:
            _pick(a.tagName, b.tagName, c.tagName, tr("{label} · вид элемента", {'label': label}))
            if b.tagName != c.tagName:
                raise ValueError(tr("Изменился вид элемента — {label}", {'label': label}))
            for attr in set(a.attributes.keys()) | set(b.attributes.keys()) | set(c.attributes.keys()):
                value = _pick(*(e.getAttribute(attr) if e.hasAttribute(attr) else None for e in (a, b, c)),
                              label + " · " + attr)
                if value is not None:
                    merged[k].setAttribute(attr, value)
                elif merged[k].hasAttribute(attr):
                    merged[k].removeAttribute(attr)
        for tag in old.props[k].keys() | local.props[k].keys() | fresh.props[k].keys():
            if k == ROOT and tag == "Title" and tag in local.props[k] and empty_snapshot(a):
                # A module-only snapshot has no source title to compare with a local one.
                props[k][tag] = local.props[k][tag]
                continue
            values = _pick(old.props[k].get(tag), local.props[k].get(tag), fresh.props[k].get(tag),
                           label + " · " + tag, _values)
            if values:
                props[k][tag] = values
    children = defaultdict(set)
    names = set()
    for key, parent in parents.items():
        if key != ROOT and parent not in merged:
            raise ValueError(tr("Удалён контейнер изменённого элемента — {getAttribute}", {'getAttribute': (merged[key].getAttribute("name"))}))
        children[parent].add(key)
        if len(key) == 2 and merged[key].hasAttribute("name"):
            ident = key[0], merged[key].getAttribute("name").casefold()
            if ident in names:
                raise ValueError(tr("Повторяется имя элемента формы — {value}", {'value': ident[1]}))
            names.add(ident)
    reached = set()

    def assemble(key):
        reached.add(key)
        node = merged[key]
        order = _sequence(old.order[key], local.order[key], fresh.order[key],
                          set(props[key]) | children[key], node.getAttribute("name") or node.tagName)
        for token in order:
            if isinstance(token, str):
                for entry in props[key][token]:
                    node.appendChild(entry.cloneNode(True))
            else:
                node.appendChild(assemble(token))
        return node

    result = assemble(ROOT)
    if reached != merged.keys():
        raise ValueError(tr("Конфликт перемещений образует цикл в иерархии формы"))
    return result


def _remove_repeated_namespaces(node, inherited):
    # 旧版添加按钮时会在标题上重复声明 v8。配置器导出时只保留有效作用域中的首个声明。
    scope = inherited.copy()
    for key, value in node.attributes.items():
        if key.startswith("xmlns:"):
            if scope.get(key) == value:
                node.removeAttribute(key)
            else:
                scope[key] = value
    for child in _children(node):
        _remove_repeated_namespaces(child, scope)


def refresh(source: Path, existing: bytes) -> bytes:
    working = _parse(existing)
    before = _section(working, "BaseForm")
    if before is None:
        raise ValueError(tr("Обновить можно только заимствованную форму"))
    raw = source.read_bytes()
    fresh = _snapshot(raw, before)
    if working.getAttribute("version") != fresh.getAttribute("version"):
        raise ValueError(tr("Версии XML основной формы и расширения различаются. Сначала приведите проекты к одной версии."))
    if _signature(before) == _signature(fresh):
        return existing
    result = _merge(Tree(before), Tree(working), Tree(fresh))

    def attributes(node):
        section = _section(node, "Attributes")
        return {a.getAttribute("name").casefold() for a in _children(section, "Attribute")} if section else set()

    removed = attributes(before) - attributes(result)
    if removed:
        for node in result.getElementsByTagName("*"):
            if node.tagName.endswith("DataPath") and _text(node).partition(".")[0].casefold() in removed:
                raise ValueError(tr("Удалённый реквизит ещё используется на форме — {value}", {'value': (_text(node))}))
    for key, value in _parse(raw).attributes.items():
        if key.startswith("xmlns"):
            if result.hasAttribute(key) and result.getAttribute(key) != value:
                raise ValueError(tr("Изменилось пространство имён исходной формы"))
            result.setAttribute(key, value)
    if empty_snapshot(before):
        _remove_repeated_namespaces(result, {})
    result.appendChild(fresh)
    return b'\xef\xbb\xbf<?xml version="1.0" encoding="UTF-8"?>\r\n' + result.toprettyxml(
        indent="\t", newl="\r\n", encoding="utf-8").rstrip()

