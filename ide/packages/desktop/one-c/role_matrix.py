"""Read a page of role assignments or publish the reviewed flags for one object."""
from uuid import uuid4
from xml.etree.ElementTree import ParseError

from language import tr
from metadata import existing_name, object_path, xml
import project_writes
from rights import DEPS, TYPES, Rights
import role_right_edits


def describe(model, key, path):
    allowed = model.mode and model.registered and key in model.objects
    if any(entry != key and entry.casefold() == key.casefold() for entry in model.assigned):
        raise ValueError(tr("Проверьте объект и обновите таблицу прав."))
    try:
        project_writes.inspect(path, True)
    except project_writes.Changed:
        allowed = False
    return dict(revision=model.revision(model.raw) if allowed else None,
                assigned=model.assigned.get(key, {}),
                restricted=[item["title"] for item in model.conditions if item["key"] == key])


def process(dump, body, preview):
    entries = body["roleMatrix"]
    rel = body["path"]
    if (dump.external or set(body) != {"path", "revision", "roleMatrix"}
            or not isinstance(entries, list) or not 1 <= len(entries) <= (20 if preview else 256)
            or not rel.endswith(".xml") or rel.count("/") != 1):
        raise ValueError(tr("Неверные данные таблицы прав"))
    cfg = dump.path("Configuration.xml")
    owner = dump.path(rel)
    config_raw, raw = cfg.read_bytes(), owner.read_bytes()
    configuration = xml(config_raw)
    obj = xml(raw)[0]
    name = existing_name(obj.findtext("Properties/Name"))
    key = f"{obj.tag}.{name}"
    if (not TYPES.get(obj.tag) or rel != object_path(obj.tag, name) or owner != dump.root / rel
            or cfg != dump.root / "Configuration.xml" or body["revision"] != project_writes.digest(raw)):
        raise project_writes.Changed(tr("Проверьте объект и обновите таблицу прав."))
    registered = {role.text for role in configuration[0].findall("ChildObjects/Role")}
    support = dump.support
    guards = {owner: project_writes.digest(raw), cfg: project_writes.digest(config_raw)}
    writes, rows, visited = {}, [], set()
    for row in entries:
        fields = {"name"} if preview else {"name", "revision", "changes"}
        if not isinstance(row, dict) or set(row) != fields:
            raise ValueError(tr("Неверные данные таблицы прав"))
        role = existing_name(row["name"])
        if role not in registered or role.casefold() in visited:
            raise ValueError(tr("Проверьте объект и обновите таблицу прав."))
        visited.add(role.casefold())
        location = f"Roles/{role}/Ext/Rights.xml"
        try:
            model = Rights(dump, location, configuration=configuration)
            path = dump.path(location)
            info = describe(model, key, path)
        except (OSError, ValueError, ParseError, IndexError):
            if not preview:
                raise
            rows.append(dict(name=role, revision=None, assigned={}, restricted=[], unavailable=True))
            continue
        if preview:
            rows.append(dict(name=role, **info))
            continue
        if not info["revision"] or info["revision"] != row["revision"]:
            raise project_writes.Changed(tr("Роль «{role}» изменена или недоступна для записи.", {"role": role}))
        if not isinstance(row["changes"], dict) or not row["changes"]:
            raise ValueError(tr("Неверные данные таблицы прав"))
        before = model.raw
        guards[model.owner] = project_writes.digest(model.source)
        role_right_edits.patch(model, [dict(objectFqn=key, right=right, value=value)
                                       for right, value in row["changes"].items()])
        if before != model.raw:
            writes[path] = before, model.raw
    if preview:
        return dict(rows=rows, rights=TYPES[obj.tag], deps=DEPS)

    def verify(_):
        if dump.support is not support or any(project_writes.fingerprint(file) != expected
                                              for file, expected in guards.items()):
            raise project_writes.Changed(tr("Правила поддержки или исходники изменены на диске."))

    # All revisions and dependencies are checked before the first publication.
    verify(None)
    project_writes.commit(writes, uuid4().hex, source=dump.root, held=True, guard=(verify, verify),
                          title=tr("Изменение прав ролей объекта"))
    return dict(saved=len(writes))
