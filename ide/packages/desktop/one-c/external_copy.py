"""One reviewed XML copy between a configuration and an external project. Never run the platform."""
from collections import deque
from copy import deepcopy
import json
import os
from pathlib import Path
from unicodedata import normalize
from uuid import uuid4

import creation
import git_restore
import object_clipboard
import object_links
import project_setup
import project_writes
import sources
import templates
import tree_edits
from clipboard_data import checked_xml
from language import tr
from member_clipboard import free_name
from metadata import existing_name, indexed, validate_name, xml
from metadata_defaults import EXTERNAL_OWNERS, initial_values
from metadata_merge import CONFIG, UUID
from module_methods import TOKEN, line_breaks
from object_kinds import object_path
from project_writes import digest
from properties import _spans
from storage import checked, local_dir, prepare_private_dir, temporary_directory
from xml_profiles import PROFILES

KINDS = {"Report": "report", "DataProcessor": "processor"}


def copy_name(old, requested, used):
    if requested is not None:
        name = validate_name(requested)
        if name.casefold() in used:
            raise ValueError(tr("Объект с таким именем уже существует."))
        return name
    return free_name(old[:75] + "Копия" if old.casefold() in used else old, (), used)


def module_calls(files, cfg):
    """Report candidates, not errors. A receiver can also be a local variable."""
    known = {(node.text or "").casefold() for node in cfg.findall("ChildObjects/CommonModule")} if cfg is not None else set()
    known.update("объект этотобъект этаформа элементы параметры object thisobject thisform items parameters".split())
    for path, raw in sorted(files.items()):
        if not path.endswith(".bsl"):
            continue
        text = raw.decode("utf-8-sig")
        window = deque([("", 0)], maxlen=5)
        local, line, offset = set(), 1, 0
        for match in TOKEN.finditer(text):
            word = match[0]
            line += line_breaks(text, offset, match.start())
            offset = match.start()
            if word.startswith(("//", "#")):
                continue
            if word == "=":
                local.add(window[-1][0].casefold())
            window.append((word, line))
            if word != "(" or len(window) < 5 or window[2][0] != "." or window[0][0] == ".":
                continue
            receiver, number = window[1]
            key = receiver.casefold()
            if receiver.isidentifier() and key not in known and key not in local:
                yield tr("{path}, строка {line} — {name}", {"path": path, "line": number, "name": receiver})
                local.add(key)


def inventory(obj, files, file, view):
    items, blocked = view["items"], view["blocked"]
    labels = {"Attribute": tr("Реквизит"), "TabularSection": tr("Табличная часть"),
              "Form": tr("Форма"), "Template": tr("Макет")}
    folder = file[:-4] + "/"
    owner = obj.tag + "." + obj.findtext("Properties/Name") + "."
    members = set()
    for child in obj.findall("ChildObjects/*"):
        name = existing_name(child.findtext("Properties/Name") or child.text)
        if child.tag not in labels:
            blocked.append(f"{child.tag} · {name}")
            continue
        items.append(f"{labels[child.tag]} · {name}")
        if child.tag not in ("Form", "Template"):
            continue
        members.add((owner + child.tag + "." + name).casefold())
        path = folder + object_path(child.tag, name)
        if path not in files:
            raise ValueError(tr("Нет описания объекта {name}", {"name": path}))
        ext = path[:-4] + "/Ext/"
        if child.tag == "Form":
            if ext + "Form.xml" not in files:
                if ext + "Form.bin" in files:
                    blocked.append(tr('Обычные формы не переносятся. Форма "{name}".', {"name": name}))
                else:
                    blocked.append(ext + "Form.xml")
                continue
            form = checked_xml(files[ext + "Form.xml"])
            for cmd in form.findall("Commands/Command"):
                items.append(tr("Команда формы") + " · " + name + "." + cmd.get("name", ""))
        else:
            template = checked_xml(files[path]).findtext("Template/Properties/TemplateType")
            content = "Template.txt" if template == "TextDocument" else templates.FILES.get(template, "Template.xml")
            if ext + content not in files:
                blocked.append(ext + content)
    for prop in obj.findall("Properties/*"):
        if (prop.tag.endswith("Form") or prop.tag == "MainDataCompositionSchema") and prop.text:
            value = prop.text.strip()
            if value.casefold().startswith(owner.casefold()) and value.casefold() not in members:
                blocked.append(value)
    for path in sorted(files):
        if path.endswith(".bsl"):
            (blocked if path == folder + "Ext/ManagerModule.bsl" else items).append(path[len(folder):])


def descriptor(raw, kind, name, external, view):
    """Use the destination's generated types and defaults. Keep the original child XML and property values."""
    root = checked_xml(raw)
    obj, version = root[0], root.get("version")
    if external:
        tag = "External" + kind
        template = project_setup.external_xml(KINDS[kind], name)
        info = template[template.index("<InternalInfo>"):template.index("</InternalInfo>") + len("</InternalInfo>")]
        defaults = dict.fromkeys(("Name", "Synonym", "Comment", "DefaultForm", "AuxiliaryForm"), "")
        if kind == "Report":
            defaults.update(MainDataCompositionSchema="", DefaultSettingsForm="", AuxiliarySettingsForm="",
                            DefaultVariantForm="")
    else:
        tag, info = kind, creation.internal(kind, name)
        defaults = dict.fromkeys(("Name", "Synonym", "Comment"), "")
        defaults.update(initial_values(kind, name, None, version, False))
    props = {item.tag: ref for item, ref in indexed(obj, "0.0", "Properties")}
    children = next((ref for item, ref in indexed(obj, "0.0") if item.tag == "ChildObjects"), None)
    if (not children or "Name" not in props or not UUID.fullmatch(obj.get("uuid", "").lower())
            or len(props) != len(obj.find("Properties"))):
        raise ValueError(tr("Проверьте описание и версию XML файла {path}", {"path": name}))
    spans = _spans(raw, {"0.0", children, *props.values()}, whole=True)
    for field in obj.findall("Properties/*"):
        if field.tag not in defaults and (len(field) or (field.text or "").strip()):
            view["omitted"].append(field.tag + (" · " + field.text.strip() if field.text and not len(field) else ""))
    parts = [f'<{tag} uuid="{obj.get("uuid")}">{info}<Properties>'.encode()]
    for key, value in defaults.items():
        if key in props:
            parts.append(raw[slice(*spans[props[key]])])
        else:
            parts.append((f"<{key}>{value}</{key}>" if value else f"<{key}/>").encode())
    parts.extend([b"</Properties>", raw[slice(*spans[children])], f"</{tag}>".encode()])
    start, end = spans["0.0"]
    result = creation.external_namespaces(raw[:start] + b"".join(parts) + raw[end:], "xr", version)
    return tree_edits._rename(result, "0.0", xml(result)[0], name)


def convert(files, file, kind, old, new, external, view):
    src, dst = (kind, "External" + kind) if external else ("External" + kind, kind)
    types = {src: dst, src + "Object": dst + "Object"}
    # The tabular section and row types keep their internal prefix even in external projects.
    for role in ("TabularSection", "TabularSectionRow"):
        types[kind + role] = kind + role

    def change(value):
        prefix, _, ref = value.rpartition(":")
        owner, _, path = ref.partition(".")
        name, dot, suffix = path.partition(".")
        if owner in types and name.casefold() == old.casefold():
            return (prefix + ":" if prefix else "") + types[owner] + "." + new + dot + suffix
        if external and owner == kind + "Manager" and name.casefold() == old.casefold():
            view["blocked"].append(value)
        return value

    result = {}
    base = new if external else object_path(kind, new)[:-4]
    for path, raw in files.items():
        if path == file:
            raw = descriptor(raw, kind, new, external, view)
        if path.endswith(".xml"):
            checked_xml(raw)
            raw = object_links.rewrite(raw, change)
        result[base + path[len(file) - 4:]] = raw
    return result


def signatures(files):
    return sorted((p, digest(raw)) for p, raw in files.items())


def internalize(workspace, source, file, target, request, view, preview):
    from projects import prefix

    if file != source.external or target["kind"] != "configuration":
        raise ValueError(tr("Выберите конфигурацию."))
    scope = prefix(target["id"])
    dest, _, _ = workspace.resolve(scope + CONFIG)
    with project_writes.locked({source.root, dest.root}):
        if any(Path(p).is_relative_to(source.root / file[:-4]) for p in workspace.nested(source)):
            raise ValueError(tr("В объекте есть другой проект рабочей области."))
        present = git_restore.present_files(source.root, file, file[:-4] + "/", limit=project_writes.PASTE_LIMIT)
        file = normalize("NFC", file)
        files = {normalize("NFC", path): raw for path, raw in present.items()}
        if len(files) != len(present) or file not in files:
            raise ValueError(tr(object_clipboard.CHANGED))
        root = checked_xml(files[file])
        if root.tag != "MetaDataObject" or len(root) != 1 or root[0].tag not in EXTERNAL_OWNERS:
            raise ValueError(tr("Выберите обработку или отчёт"))
        obj = root[0]
        kind = EXTERNAL_OWNERS[obj.tag]
        old = existing_name(obj.findtext("Properties/Name"))
        cfg = xml(dest.path(CONFIG))[0]
        used = {(node.text or "").casefold() for node in cfg.findall("ChildObjects/" + kind)}
        folder = checked((dest.root / object_path(kind, old)).parent)
        if folder.is_dir():
            used.update(normalize("NFC", p.name).casefold().removesuffix(".xml") for p in folder.iterdir())
        new = copy_name(old, request.get("name"), used)
        inventory(obj, files, file, view)
        view["calls"] = list(module_calls(files, cfg))
        item = dict(kind=kind, name=new, files=convert(files, file, kind, old, new, False, view))
        base = getattr(source, "sheet_configuration", None)
        script = object_clipboard.settings(base)["script"] if base else cfg.findtext("Properties/ScriptVariant")
        settings = dict(version=root.get("version"), mode=None, script=script or "Russian")
        data = dict(settings=settings, owner=CONFIG, ownerKind="Configuration", ownerName="", items=[item])
        writes, plan = object_clipboard.prepare(dest, data, CONFIG, requested=new)
        plan["blocked"].extend(view.pop("blocked"))
        plan.update(view, destination=scope + object_path(kind, new))
        return object_clipboard.publish(workspace, dest, scope, CONFIG, writes, plan, signatures(files),
                                        preview=preview, expected=request.get("digest"))


def externalize(workspace, source, file, project, group, request, view, preview):
    if group:
        if group["kind"] != sources.EXTERNAL_FOLDER or group.get("owner") not in ("", None, project["id"]):
            raise ValueError(tr("Выберите общую папку внешних объектов"))
        parent = checked(Path(group["path"]))
        settings = sources.external_folder(parent)
        platform = tuple(map(int, group.get("version", settings["version"]).split(".")))
    else:
        parent = sources.directory(request.get("folder", ""))
        if (sources.external_bin(parent) or any(p.casefold() == ".git" for p in parent.parts)
                or (parent / sources.EXTERNAL_FOLDER_MARKER).exists()):
            raise ValueError(tr("Выберите отдельную папку вне проекта."))
        for entry in workspace.state["projects"]:
            if entry["kind"] == "external":
                continue
            root = Path(entry["path"])
            if parent.is_relative_to(root) or root.exists() and any(
                    path.exists() and os.path.samefile(path, root) for path in (parent, *parent.parents)):
                raise ValueError(tr("Выберите отдельную папку вне проекта."))
    file = normalize("NFC", file)
    old = existing_name(Path(file).stem)
    kind = next((k for k in KINDS if object_path(k, old) == file), None)
    if not kind:
        raise ValueError(tr("Выберите обработку или отчёт"))
    with project_writes.locked({source.root, parent} if group else {source.root}):
        data = object_clipboard.collect(source, CONFIG, [dict(kind=kind, name=old)], workspace.nested(source), local=True)
        item = data["items"][0]
        version = data["settings"]["version"]
        if group:
            formats = {tuple(map(int, p.version.split("."))): object_clipboard.mode_version(p.compatibility)
                       for p in PROFILES}
            supported = max((v for v in formats if formats[v] <= platform), default=())
            required = tuple(map(int, version.split("."))) if version else ()
            if not required or required >= min(formats) and required > supported:
                raise ValueError(tr("Версии формата XML не совпадают. Приведите выгрузки к одной версии."))
        present = item["files"]
        item["files"] = {normalize("NFC", path): raw for path, raw in present.items()}
        if len(item["files"]) != len(present):
            raise ValueError(tr(object_clipboard.CHANGED))
        ids = {}
        files = object_clipboard.validate_files(item, file, version, uuid4(), ids)
        used = {normalize("NFC", p.name).casefold() for p in parent.iterdir()} | {"bin", "configuration"}
        new = copy_name(old, request.get("name"), used)
        target = project_setup.external_destination(parent, new)
        if group:
            workspace.check_external_member_name(workspace.state["projects"], group, new)
        inventory(xml(files[file])[0], files, file, view)
        output = convert(files, file, kind, old, new, True, view)
        cfg = git_restore.read(source.root, CONFIG)
        context = xml(cfg)[0] if not group or group.get("owner") else None
        view.update(calls=list(module_calls(files, context)), destination=str(target), names=[new], missing=[])
        view["digest"] = digest(json.dumps([digest(cfg), signatures(files), view, request.get("target")]).encode())
        if preview:
            return view
        if view["blocked"] or request.get("digest") != view["digest"]:
            raise ValueError(tr(object_clipboard.CHANGED))
        with temporary_directory(prefix="external-") as tmp:
            stage = Path(tmp) / new
            for path, raw in output.items():
                dest = stage / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(tree_edits._remap(raw, ids) if path.endswith(".xml") else raw)
            # Register the private ignore file in the same rollback inventory as the object.
            prepare_private_dir(local_dir(stage))
            item = sources.identify(stage, stage / (new + ".xml"))
            with project_setup.project_publication(stage, target) as commit:
                state = deepcopy(workspace.state)
                entry = target / (new + ".xml")
                if group:
                    member = workspace.attach_external_member(state["projects"], group, entry, item)
                else:
                    member = workspace.attach(state["projects"], entry, "external")
                    member.update(label=new, owner=project["id"], sourceUuid=item["uuid"])
                workspace.save(state, on_commit=commit)
                return dict(projectId=member["id"], revision=state["revision"])


def execute(workspace, request):
    source, file, scope = workspace.resolve(request["path"])
    projects = workspace.state["projects"]
    project = workspace.require(projects, scope[1:-1] if scope else "main")
    target = workspace.require(projects, request["target"]) if request.get("target") else None
    preview = request["op"] == "previewObjectCopy"
    view = dict(items=[], omitted=[], blocked=[])
    if project["kind"] == "external" and target:
        return internalize(workspace, source, file, target, request, view, preview)
    if project["kind"] != "configuration":
        raise ValueError(tr("Выберите обработку или отчёт"))
    workspace.check_kind(project["id"])
    return externalize(workspace, source, file, project, target, request, view, preview)
