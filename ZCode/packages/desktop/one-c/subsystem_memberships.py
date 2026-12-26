"""Edit direct subsystem references from the object card."""

from uuid import uuid4

import creation
from language import tr
from metadata import object_path, xml
import project_writes
from properties import inspect_xml


def reference(dump, rel, raw, cfg):
    if not dump.external:
        owner = xml(raw)[0]
        name = owner.findtext("Properties/Name", "")
        ref = f"{owner.tag}.{name}"
        if ref in creation.subsystem_refs(cfg) and rel == object_path(owner.tag, name):
            return ref
    raise ValueError(tr("Объект недоступен для включения в подсистему"))


def read(dump, rel):
    cfg = xml(dump.path("Configuration.xml"))[0]
    key = reference(dump, rel, dump.path(rel).read_bytes(), cfg).casefold()
    support = dump.support

    def describe(path, raw, owner, row):
        refs = [(e.text or "").strip().casefold() for e in owner.findall("Properties/Content/Item")]
        try:
            creation.content_refs(owner)
            file = dump.path(path)
            writable = (file == dump.root / path and project_writes.inspect(file, True)
                        and dump.permission(path, raw, support)[0])
        except ValueError:
            writable = False
        return dict(name=row["name"], path=path, direct=key in refs,
                    viaOwn=any(ref.startswith(key + ".") for ref in refs),
                    revision=project_writes.digest(raw) if writable else None)

    return dump.subsystems(describe)


def changes_by_path(changes):
    if not isinstance(changes, list) or not changes:
        raise ValueError(tr("Укажите изменённые подсистемы"))
    paths = {}
    for change in changes:
        if (not isinstance(change, dict) or set(change) != {"name", "include", "revision"}
                or not isinstance(change["name"], str) or type(change["include"]) is not bool
                or not isinstance(change["revision"], str)):
            raise ValueError(tr("Неверное изменение состава подсистемы"))
        parts = [creation.validate_name(name) for name in change["name"].split(".")]
        rel = "/".join(object_path("Subsystem", name).removesuffix(".xml") for name in parts) + ".xml"
        if rel in paths:
            raise ValueError(tr("Подсистема указана несколько раз"))
        paths[rel] = change
    return paths


def publish(dump, rel, raw, updated, changes, support, resources=()):
    cfg = dump.path("Configuration.xml")
    config_raw = cfg.read_bytes()
    ref = reference(dump, rel, raw, xml(config_raw)[0])
    key = ref.casefold()
    entries = changes_by_path(changes)
    dependencies = project_writes.dependencies(entries)
    guards = {dump.root / name: project_writes.fingerprint(dump.root / name)
              for name in dependencies if name != "Configuration.xml"}
    guards[cfg] = project_writes.digest(config_raw)
    owner_file = dump.path(rel)
    writes = {}
    for file, before, after in (*resources, (owner_file, raw, updated)):
        if before != after:
            writes[file] = before, after
        else:
            guards[file] = project_writes.digest(before)
    affected = []
    for path, change in entries.items():
        file = dump.path(path)
        if file != dump.root / path or not project_writes.inspect(file, True):
            raise project_writes.Changed(tr("Подсистема недоступна для записи. {path}", {"path": path}))
        old = file.read_bytes()
        if project_writes.digest(old) != change["revision"]:
            raise project_writes.Changed(tr("Подсистема изменена на диске. {path}", {"path": path}))
        name = creation.owner_chain(dump, path)[-1]
        owner = xml(old)[0]
        if owner.tag != "Subsystem" or owner.findtext("Properties/Name") != name:
            raise ValueError(tr("Требуется описание подсистемы"))
        if not dump.permission(path, old, support)[0]:
            raise ValueError(tr("Состав подсистемы недоступен по правилам поддержки. {path}", {"path": path}))
        refs = creation.content_refs(owner)
        existing = set(refs)
        include = change["include"]
        others = {value for value in existing if value.casefold() != key}
        if include == (others != existing):
            guards[file] = change["revision"]
            continue
        prop = next(p for p in inspect_xml(old)["nodes"][0]["props"] if p["key"] == "Content")
        new = creation.write_members(old, prop["id"], refs, others, [ref] if include else [])
        xml(new)
        writes[file] = old, new
        affected.append(dict(path=path))

    def verify(_):
        if (dump.support is not support or
                any(project_writes.fingerprint(file) != expected for file, expected in guards.items())):
            raise project_writes.Changed(tr("Правила поддержки или исходники изменены на диске."))

    verify(None)
    project_writes.commit(writes, uuid4().hex, source=dump.root, parent=rel, held=True,
                          title="Изменение подсистем объекта", guard=(verify, verify))
    return affected
