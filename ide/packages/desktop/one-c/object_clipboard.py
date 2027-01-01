"""A Designer selection is self-contained. Only the recipient chooses paths and publishes files."""
import base64
import json
from pathlib import Path
import re
from uuid import uuid4

import clipboard_data
import creation
import git_restore
import object_links
import project_writes
import tree_edits
from extension_borrow import verify_adoption
from form_resources import picture_paths
from language import render, tr
from member_clipboard import free_name
from metadata import existing_name, indexed, validate_name, xml
from metadata_merge import CONFIG, UUID, accepted
from object_check import field_names
from object_kinds import GENERAL, KINDS, object_path
from project_writes import digest
from properties import _spans
from storage import checked, project_lock, workspace_method

PARTS = {"Form", "Template", "Command"}
# 1C rejects these own objects when it applies the extension in compatibility mode 8.5.1 or earlier.
EXTENSION_LIMIT = {"Language", "Interface", "CommonAttribute", "WebSocketClient", "SettingsStorage",
                   "Bot", "PaletteColor", "Sequence"}
CHANGED = tr.mark("Состав проекта изменился. Повторите вставку.")
INVALID = clipboard_data.INVALID


def settings(dump):
    cfg = xml(dump.path(CONFIG))
    props = cfg[0].find("Properties")
    mode = props.findtext("CompatibilityMode")
    script = props.findtext("ScriptVariant")
    if props.find("ConfigurationExtensionPurpose") is not None:
        mode = props.findtext("ConfigurationExtensionCompatibilityMode")
        if base := getattr(dump, "base_dump", None):
            main = xml(base.path(CONFIG))[0].find("Properties")
            mode = mode or main.findtext("CompatibilityMode")
            script = script or main.findtext("ScriptVariant")
    return dict(version=cfg.get("version"), mode=mode, script=script or "Russian")


def owner_data(dump, rel):
    if dump.external or not isinstance(rel, str) or not accepted(rel):
        raise ValueError(tr("Выберите конфигурацию или расширение."))
    raw = git_restore.read(dump.root, rel)
    if not raw:
        raise ValueError(tr(CHANGED))
    obj = xml(raw)[0]
    if rel != CONFIG:
        names = creation.owner_chain(dump, rel)
        if (names[-1] != obj.findtext("Properties/Name") or
                not rel.endswith("/" + object_path(obj.tag, names[-1])) and rel != object_path(obj.tag, names[-1])):
            raise ValueError(tr(CHANGED))
    elif obj.tag != "Configuration":
        raise ValueError(tr(CHANGED))
    return raw, obj


def child_path(rel, kind, name):
    return ("" if rel == CONFIG else rel[:-4] + "/") + object_path(kind, existing_name(name))


def check_binary(files):
    for path in files:
        if path.lower().endswith("module.bin") and path[:-4] + ".bsl" not in files:
            raise ValueError(tr("Нет текста модуля. Нельзя скопировать {path}", {"path": path}))


def command(raw, obj, name):
    for item, ref in indexed(obj, "0.0", "ChildObjects"):
        if item.tag == "Command" and item.findtext("Properties/Name") == name:
            spans = _spans(raw, {ref, "0.0"}, whole=True)
            start, end = spans["0.0"]
            return raw[:start] + raw[slice(*spans[ref])] + raw[end:]
    raise ValueError(tr(CHANGED))


def collect(dump, owner, selection, nested=(), *, local=False):
    raw, obj = owner_data(dump, owner)
    if not isinstance(selection, list) or not 1 <= len(selection) <= 512:
        raise ValueError(tr("Выберите до 512 объектов."))
    limit = project_writes.PASTE_LIMIT if local else 24 * 1024 * 1024
    items, left = [], limit
    for entry in selection:
        kind, name = entry["kind"], existing_name(entry["name"])
        if kind not in (KINDS.keys() | GENERAL if owner == CONFIG else PARTS):
            raise ValueError(tr("Выберите объекты одного проекта или части одного объекта."))
        file = child_path(owner, kind, name)
        folder = file[:-4] + "/"
        if any(Path(other).is_relative_to(dump.root / folder) for other in nested):
            raise ValueError(tr("В объекте есть другой проект рабочей области."))
        if kind != "Command" and not any(e.text == name for e in obj.findall("ChildObjects/" + kind)):
            raise ValueError(tr(CHANGED))
        files = git_restore.present_files(dump.root, file, folder, limit=limit)
        check_binary(files)
        if kind == "Command":
            files[file] = command(raw, obj, name)
        if file not in files:
            raise ValueError(tr("Нет описания объекта {name}", {"name": name}))
        left -= sum(map(len, files.values()))
        if left < 0:
            raise ValueError(tr("Объекты занимают больше {size} МБ.", {"size": limit // (1024 * 1024)}))
        if not local:
            files = {p: base64.b64encode(b).decode() for p, b in files.items()}
        items.append(dict(kind=kind, name=name, files=files))
    data = dict(settings=settings(dump), owner=owner, ownerKind=obj.tag, ownerName=obj.findtext("Properties/Name"),
                ownerId=obj.get("uuid"), items=items)
    if owner != CONFIG and any(item["kind"] == "Form" for item in items):
        fields = field_names(obj)
        base = getattr(dump, "base_dump", None)
        if base and obj.findtext("Properties/ObjectBelonging") == "Adopted" and base.path(owner).is_file():
            fields.update(field_names(xml(base.path(owner))[0]))
        data["ownerFields"] = sorted(fields)
    return data


def validate_files(item, file, version, seed, ids):
    files = item["files"]
    folder = file[:-4] + "/"
    if file not in files or len(files) > 5000:
        raise ValueError(tr(INVALID))
    check_binary(files)
    result = {}
    for path, data in files.items():
        if (not accepted(path) or path != file and not path.startswith(folder)
                or len(path.split("/")) > 40 or any(git_restore.RESERVED.fullmatch(p) for p in path.split("/"))):
            raise ValueError(tr("Недопустимый путь в буфере обмена."))
        raw = result[path] = data if isinstance(data, bytes) else base64.b64decode(data, validate=True)
        if path.endswith(".bsl"):
            raw.decode("utf-8-sig")
        if not path.endswith(".xml"):
            if "/Ext/" not in path:
                raise ValueError(tr(INVALID))
            continue
        root = clipboard_data.checked_xml(raw)
        if path == file and not git_restore.described(path):
            raise ValueError(tr(INVALID))
        if git_restore.described(path):
            if root.tag != "MetaDataObject" or len(root) != 1 or root.get("version") != version:
                raise ValueError(tr("Проверьте описание и версию XML файла {path}", {"path": path}))
            obj = root[0]
            name = existing_name(obj.findtext("Properties/Name"))
            if (not UUID.fullmatch(obj.get("uuid", "").lower()) or
                    not ("/" + path).endswith("/" + object_path(obj.tag, name)) or
                    path == file and (item["kind"], item["name"]) != (obj.tag, name)):
                raise ValueError(tr("Описание не соответствует имени объекта {path}", {"path": path}))
            if any(e.text == "Adopted" for e in obj.iter("ObjectBelonging")):
                raise ValueError(tr("Заимствованный объект нельзя скопировать. Выберите оригинал в основной конфигурации."))
            for child in obj.findall(".//ChildObjects/*"):
                existing_name(child.findtext("Properties/Name") or child.text)
        elif path.endswith("/Ext/Form.xml"):
            if root.tag != "Form" or root.get("version", version) != version:
                raise ValueError(tr("Проверьте формат формы {path}", {"path": path}))
            if lost := picture_paths(raw, path) - files.keys():
                raise ValueError(tr("Нет картинки формы {path}", {"path": min(lost)}))
        tree_edits._identifiers(root, seed, ids)
    return result


def allocate(dump, data, target, raw, obj, requested):
    top = data["owner"] == CONFIG
    if top:
        # The navigator also shows exported queues, which the wizard cannot create.
        allowed = creation.available(raw).keys() | (GENERAL - KINDS.keys())
    else:
        allowed = set(creation.SEPARATE.get(obj.tag, ())) | set(creation.EMBEDDED.get(obj.tag, ()))
    items = data["items"]
    if (not isinstance(items, list) or not 1 <= len(items) <= 512 or requested is not None and len(items) != 1
            or sum(len(item["files"]) for item in items) > 5000):
        raise ValueError(tr(INVALID))
    names, parts, chosen, used = {}, {}, [], {}
    seen = set()
    if not top and (not accepted(data["owner"]) or not data["owner"].endswith(".xml")
                    or "/Ext/" in data["owner"] or not UUID.fullmatch(data["ownerId"].lower())):
        raise ValueError(tr(INVALID))
    old = data["ownerKind"], data["ownerName"].casefold()
    if not top and old[0] == obj.tag:
        names[old] = obj.findtext("Properties/Name")
    prefix, owners = "", [obj]
    adopted = not top and obj.findtext("Properties/ObjectBelonging") == "Adopted"
    if adopted or top and obj.find("Properties/ConfigurationExtensionPurpose") is not None:
        cfg = obj if top else xml(dump.path(CONFIG))[0]
        prefix = cfg.findtext("Properties/NamePrefix", "")
        base = getattr(dump, "base_dump", None)
        if adopted and (not base or not base.path(target).is_file()):
            raise ValueError(tr('Подключите основную конфигурацию с объектом "{name}".',
                                {"name": obj.findtext("Properties/Name")}))
        if base:
            original = xml(base.path(target))[0]
            if adopted:
                verify_adoption(obj, original)
            owners.append(original)
    for item in items:
        kind, name = item["kind"], existing_name(item["name"])
        if (kind not in allowed or not top and kind not in PARTS or kind == "Form" and old[0] != obj.tag):
            raise ValueError(tr("Выберите подходящий вид объекта для вставки {name}", {"name": name}))
        if (kind, name.casefold()) in seen:
            raise ValueError(tr("В буфере повторяется объект {name}", {"name": name}))
        seen.add((kind, name.casefold()))
        if kind not in used:
            used[kind] = {(e.findtext("Properties/Name") or e.text or "").casefold()
                          for owner in owners for e in owner.findall("ChildObjects/" + kind)}
            folder = checked((dump.root / child_path(target, kind, name)).parent)
            if folder.is_dir():
                used[kind].update(p.name.removesuffix(".xml").casefold() for p in folder.iterdir())
        candidate = validate_name(requested) if requested is not None else name
        if not candidate.casefold().startswith(prefix.casefold()):
            if requested is not None:
                raise ValueError(tr("Начните имя копии с префикса расширения {prefix}", {"prefix": prefix}))
            candidate = prefix + candidate
        new = free_name(candidate, (), used[kind])
        if requested is not None and new != candidate:
            raise ValueError(tr("Объект с таким именем уже существует."))
        used[kind].add(new.casefold())
        if top:
            names[kind, name.casefold()] = new
        else:
            parts[*old, kind, name.casefold()] = new
        chosen.append(new)
    return names, parts, chosen


def add_command(raw, descriptor):
    part = descriptor[slice(*_spans(descriptor, {"0.0"}, whole=True)["0.0"])]
    owner = xml(raw)[0]
    return creation.insert(raw, "0.0." + str(list(owner).index(owner.find("ChildObjects"))), part.decode())


def mode_version(mode):
    if mode == "DontUse":
        return (float("inf"),)
    if not re.fullmatch(r"Version\d+(?:_\d+)+", mode):
        raise ValueError(tr("Неизвестный режим совместимости."))
    return tuple(map(int, mode[7:].split("_")))


def prepare(dump, data, target, requested=None, *, duplicate=False):
    current, source = settings(dump), data["settings"]
    if not source["version"] or source["version"] != current["version"]:
        raise ValueError(tr("Версии формата XML не совпадают. Приведите выгрузки к одной версии."))
    if source["script"] != current["script"]:
        raise ValueError(tr("В конфигурациях разные варианты встроенного языка."))
    if (source["mode"] and current["mode"] and source["mode"] != current["mode"]
            and mode_version(source["mode"]) > mode_version(current["mode"])):
        raise ValueError(tr("В проекте назначения более старый режим совместимости."))
    top = data["owner"] == CONFIG
    if top != (target == CONFIG):
        raise ValueError(tr("Выберите объект для вставки формы, макета или команды."))
    raw, obj = owner_data(dump, target)
    if obj.find("ChildObjects") is None or not dump.permission(target, raw)[0]:
        raise ValueError(tr("Состав объекта нельзя изменить по правилам поддержки."))
    names, parts, chosen = allocate(dump, data, target, raw, obj, requested)
    seed, ids, units, sources = uuid4(), {}, [], {}
    for item, new in zip(data["items"], chosen):
        kind = item["kind"]
        file = child_path(data["owner"], kind, item["name"])
        dst = child_path(target, kind, new)
        sources[dst] = item["name"]
        files = validate_files(item, file, current["version"], seed, ids)
        units.append((file, dst, files, kind, new))
    if not top and data["ownerId"]:
        ids[data["ownerId"].lower()] = obj.get("uuid")
    output, commands, updated = {}, [], raw
    for file, dst, files, kind, new in units:
        for path, content in files.items():
            if path.endswith(".xml"):
                if path == file:
                    content = tree_edits._rename(content, "0.0", xml(content)[0], new)
                    content = creation.fit_line_numbers(dump, content.decode()).encode()
                content = object_links.rename(tree_edits._remap(content, ids), names, parts)
            output[dst[:-4] + path[len(file) - 4:]] = content
        if kind == "Command":
            commands.append(dst)
        else:
            updated = creation.register(updated, kind, new)
    without_commands = updated
    for dst in commands:
        updated = add_command(updated, output[dst])
    links = object_links.Links(dump, {**output, target: updated}, target, sources, data.get("ownerFields"), duplicate)
    if top and links.check.extension and current["mode"] and mode_version(current["mode"]) <= (8, 5, 1):
        for item in data["items"]:
            if item["kind"] in EXTENSION_LIMIT:
                label = KINDS[item["kind"]]
                links.blocked.add(tr('{label} "{name}" нельзя добавить в расширение в режиме 8.5.1 и ниже.',
                                     {"label": tr(label), "name": item["name"]}))
    for path, content in output.items():
        if path.endswith(".xml"):
            output[path] = links.clean(path, content)
    updated = without_commands
    for dst in commands:
        updated = add_command(updated, output.pop(dst))
    xml(updated)
    writes = {p: (None, content) for p, content in output.items()}
    writes[target] = raw, updated
    return writes, dict(names=chosen, missing=sorted(links.missing), blocked=sorted(links.blocked),
                        removedColumns=sorted(links.removed_columns), publication=links.publication)


@workspace_method
def execute(workspace, body):
    dump, rel, scope = workspace.resolve(body["path"])
    project = scope[1:-1] if scope else "main"
    if dump.external or workspace.busy(project):
        raise ValueError(tr("Выберите свободную конфигурацию или расширение."))
    if body["op"] == "copy":
        data = collect(dump, rel, body["items"], workspace.nested(dump))
        return dict(paste=clipboard_data.pack("objects", data), text="\n".join(e["name"] for e in data["items"]))
    if body["op"] == "undo":
        entry = workspace.require(workspace.state["projects"], project)
        return project_writes.recover(workspace, entry, project_writes.folder_of(dump.root, body["token"]), undo=True, paste=True)
    if body["op"] not in ("preview", "paste"):
        raise ValueError(tr(INVALID))
    with project_lock(dump.root):
        if "duplicate" in body:
            data = collect(dump, rel, [body["duplicate"]], workspace.nested(dump), local=True)
            source = sorted((path, digest(raw)) for path, raw in data["items"][0]["files"].items())
        else:
            data = clipboard_data.unpack("objects", body["paste"])
            source = digest(body["paste"].encode())
        target = CONFIG if data["owner"] == CONFIG else rel
        writes, view = prepare(dump, data, target, body.get("name"), duplicate="duplicate" in body)
        if group := body.get("group"):
            if any(e["kind"] != group for e in data["items"]):
                raise ValueError(tr("Для вставки выберите группу нужного вида или конфигурацию."))
        return publish(workspace, dump, scope, target, writes, view, source,
                       preview=body["op"] == "preview", expected=body.get("digest"))


def publish(workspace, dump, scope, target, writes, view, source, *, preview, expected):
    project = scope[1:-1] if scope else "main"
    paths = {dump.root / p: pair for p, pair in writes.items()}
    git_restore.check_names(dump.root, writes)
    guard = git_restore.publication_guard(workspace, [dump.root], paths)
    git_restore.check(workspace, project, dump, writes, target, limit=project_writes.PASTE_LIMIT)
    view["path"] = scope + target
    view["digest"] = digest(json.dumps([digest(writes[target][0]), view, source]).encode())
    view["publication"] = render(view["publication"])
    if preview:
        return view
    if view["blocked"]:
        raise ValueError(tr("Вставка невозможна. {details}", {"details": "\n".join(view["blocked"])}))
    if expected != view["digest"]:
        raise ValueError(tr(CHANGED))
    token = uuid4().hex
    workspace.release_indexer(dump)
    project_writes.commit(paths, token, title=project_writes.PASTE_TITLE, source=dump.root, held=True,
                          guard=guard, parent=target, paste=True)
    return dict(view, token=token, paths=[scope + p for p in writes])
