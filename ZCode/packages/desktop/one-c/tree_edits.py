"""Designer tree operations on registered objects and embedded members."""
from language import tr
import hashlib
import re
from pathlib import Path
from uuid import uuid4, uuid5

from metadata import indexed, object_path, validate_name, xml
from properties import _apply_order, _spans
from sources import inventory
from storage import checked


def reorder(dump, raw, edit, data):
    cfg = xml(raw)[0]
    kind = edit.get("kind") if isinstance(edit, dict) else None
    if cfg.tag != "Configuration" or kind not in ("Catalog", "Document") or dump.external:
        raise ValueError(tr("Выберите документы или справочники конфигурации"))
    slots = [(item.text, path) for item, path in indexed(cfg, "0.0", "ChildObjects") if item.tag == kind]
    names = [label for label, path in slots]
    after = edit.get("after")
    if (not isinstance(after, list) or not all(isinstance(name, str) for name in after)
            or names != edit.get("before") or len(set(names)) != len(names) or sorted(names) != sorted(after)):
        raise ValueError(tr("Состав конфигурации изменился. Обновите дерево."))
    refs = dict(slots)
    moves = {}
    for name, (_, slot) in zip(after, slots):
        if refs[name] == slot:
            continue
        if not dump.permission(object_path(kind, validate_name(name)), support=data)[0]:
            raise ValueError(tr("Перемещение запрещено правилами поддержки"))
        moves[refs[name]] = slot
    return _apply_order(raw, [{"id": ref, "orderGroup": kind} for ref in refs.values()], moves)


def _rename(raw, ref, obj, name):
    props = obj.find("Properties")
    key = f"{ref}.{list(obj).index(props)}.{list(props).index(props.find('Name'))}"
    start, end, _, _ = _spans(raw, {key})[key]
    return raw[:start] + name.encode() + raw[end:]


def _identifiers(obj, seed, ids):
    for el in obj.iter():
        if el.tag in ("TypeId", "ValueId") and el.text:
            old = el.text
        elif el.tag == "AdditionalIndex" and el.get("id"):
            old = el.get("id")
        elif el.get("uuid"):
            old = el.get("uuid")
        else:
            continue
        ids[old.lower()] = str(uuid5(seed, old.lower()))


_UUID = re.compile(rb"(?i)[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")


def _remap(raw, ids):
    return _UUID.sub(lambda m: ids.get(m[0].decode().lower(), m[0].decode()).encode(), raw)


def clone_member(raw, source, ref, name, seed):
    if source.tag not in ("Attribute", "TabularSection") or source.findtext("Properties/ObjectBelonging") == "Adopted":
        raise ValueError(tr("Копировать можно собственный реквизит или табличную часть"))
    ids = {}
    _identifiers(source, seed, ids)
    updated = _rename(raw, ref, source, name)
    start, end = _spans(updated, {ref}, whole=True)[ref]
    result = _remap(updated[start:end], ids).decode()
    if source.tag == "TabularSection":
        old = source.findtext("Properties/Name")
        result = re.sub(r'(\bname="[^"]+\.)' + re.escape(old) + r'"', lambda m: m[1] + name + '"', result)
        result = result.replace(".TabularSection." + old + ".", ".TabularSection." + name + ".")
    return result


def clone_object(dump, cfg, body):
    kind = body["kind"]
    old = validate_name(body.get("copyFrom"))
    if kind not in ("Document", "Catalog") or not any(el.text == old for el in cfg.findall("ChildObjects/" + kind)):
        raise ValueError(tr("Исходный объект отсутствует в конфигурации"))
    path = checked(dump.root / object_path(kind, old))
    raw = path.read_bytes()
    obj = xml(raw)[0]
    if (obj.tag != kind or obj.findtext("Properties/Name") != old or path.stat().st_nlink != 1
            or obj.findtext("Properties/ObjectBelonging") == "Adopted"
            or hashlib.sha256(raw).hexdigest() != body.get("sourceRevision")):
        raise ValueError(tr("Проверьте версию и принадлежность исходного объекта"))
    folder = checked(path.with_suffix(""))
    entries = inventory(folder, full_copy=True) if folder.exists() else {}
    if sum(info[0] for info in entries.values()) > 128 * 1024 * 1024:
        raise ValueError(tr("Объём вложенных файлов превышает 128 МБ"))
    seed, ids = uuid4(), {}
    _identifiers(obj, seed, ids)
    extra = {}
    for rel in entries:
        file = checked(folder / rel)
        if file.stat().st_nlink != 1 or not file.is_relative_to(folder):
            raise ValueError(tr("В составе объекта обнаружена ссылка"))
        content = extra[Path(rel)] = file.read_bytes()
        if file.suffix.lower() == ".xml" and file.parent.name in ("Forms", "Templates"):
            _identifiers(xml(content)[0], seed, ids)
        elif file == folder / "Ext" / "AdditionalIndexes.xml":
            _identifiers(xml(content), seed, ids)
    pattern = re.compile(r"(?<!\w)(" + kind + r"(?:Ref|Object|List|Manager|Selection|TabularSection(?:Row)?)?\.)"
                         + re.escape(old) + r"(?!\w)", re.I)

    def rewrite(content):
        return pattern.sub(lambda m: m[1] + body["name"], _remap(content, ids).decode()).encode()

    for rel, content in extra.items():
        if rel.suffix.lower() == ".xml":
            extra[rel] = rewrite(content)

    def verify():
        if path.read_bytes() != raw or (inventory(folder, full_copy=True) if folder.exists() else {}) != entries:
            raise ValueError(tr("Исходный объект изменился во время копирования"))

    return rewrite(_rename(raw, "0.0", obj, body["name"])), extra, verify


def links(dump, rel, ref):
    """Resolve explicit metadata names in an object or a single XML member."""
    from usages import PLURAL, SINGULAR, SUFFIXES

    path = dump.path(rel)
    if path != dump.root / rel or path.suffix != ".xml" or not re.fullmatch(r"0\.0(?:\.\d+)*", ref):
        raise ValueError(tr("Выберите объект или его реквизит"))
    raw = path.read_bytes()
    root = xml(raw)
    owner = root[0]
    known = {(e.tag, (e.text or "").strip().casefold()): (e.text or "").strip()
             for e in xml(dump.path("Configuration.xml"))[0].findall("ChildObjects/*") if e.tag in SINGULAR}
    here = owner.tag, owner.findtext("Properties/Name", "").casefold()
    if here not in known or rel != object_path(owner.tag, known[here]):
        raise ValueError(tr("Проверьте регистрацию объекта"))
    aliases = {name.casefold(): key for key in SINGULAR for name in (*SINGULAR[key], *PLURAL[key])}
    suffix = re.compile(r"(?:" + SUFFIXES + r")$", re.I)
    found = {}

    def scan(text, source):
        for match in re.finditer(r"(?<!\w)(\w+)\s*\.\s*(\w+)", text):
            tag = match[1].casefold()
            kind = aliases.get(tag) or aliases.get(suffix.sub("", tag))
            pair = kind, match[2].casefold()
            if pair in known and pair != here:
                found.setdefault(pair, set()).add(source)

    if ref != "0.0":
        span = _spans(raw, {ref}, whole=True).get(ref)
        if not span:
            raise ValueError(tr("Обновите состав объекта"))
        raw = raw[slice(*span)]
    scan(raw.decode("utf-8-sig"), rel)
    folder = checked(path.with_suffix(""))
    if ref == "0.0" and folder.is_dir():
        for file in inventory(folder):
            if file.lower().endswith((".xml", ".bsl")):
                source = checked(folder / file)
                scan(source.read_text("utf-8-sig"), source.relative_to(dump.root).as_posix())
    return [dict(kind=k, label=known[k, name], path=object_path(k, known[k, name]), files=sorted(files))
            for (k, name), files in sorted(found.items())]
