"""Read-only batch IO for 1c-preview-core's FormContext, scoped to the open dump."""
import base64
import re
from xml.etree import ElementTree as ET

import form_bases
import reader_core
from form_resources import safe_file, valid_form
from object_kinds import KINDS, plural
from storage import checked

_LIMIT = 64 * 1024 * 1024
_PICTURE = re.compile(r"CommonPictures/\w+/Ext/Picture/Picture\.(?:png|jpe?g|gif|bmp|ico|svg|tiff?|emf|wmf|zip)", re.I)
_XML = re.compile(r"(?:\w+/)*\w+\.xml")


def describe(dump, rel, raw):
    directory, _, tail = rel.partition("/")
    owner, _, form = tail.partition("/Forms/")
    label = next((name for kind, name in KINDS.items() if plural(kind) == directory), "")
    title = [label.replace(" ", ""), owner, form.partition("/")[0]] if form else [label.replace(" ", ""), owner.partition("/")[0]]
    prefix = "/project/cfe/extension/" if getattr(dump, "base_dump", None) else "/project/cf/"
    return dict(xml=raw.decode("utf-8-sig"), file=prefix + rel, title=".".join(part for part in title if part))


def first_view(dump, rel, raw, revision, stamp, *, catalog=False):
    """Read-only input for the renderer. The editor still needs a complete document."""
    preview = describe(dump, rel, raw)
    source = None
    minimal = False
    if b"<BaseForm" in raw:
        from extension_forms import original
        from extension_form_merge import describe_changes

        source = original(dump, rel)
        if source:
            preview["base"] = source[1].decode("utf-8-sig")
            minimal = describe_changes(raw, source[1], []).get("minimal", False)
    regular = not dump.external and not getattr(dump, "base_dump", None)
    config = dump.form_bases.configuration
    try:
        bases_ready = catalog and regular and config is not None and config is dump.preview_configuration()
    except (OSError, ValueError, ET.ParseError, LookupError):
        bases_ready = False
    layout = dump.form(rel, raw, source=source, minimal=minimal, preview=preview,
                       first_view=True, defer_pictures=bases_ready)
    return dict(firstView=True, commandCache=regular, basesReady=bases_ready, revision=revision, stamp=stamp, layout=layout,
                formPreview=preview, extensionForm=dict(minimal=minimal))


def bases(dump, rel, stop):
    """Share each confirmed projection across all 512-file batches of one opening."""
    if not valid_form(rel) or not dump.path(rel).is_file():
        raise ValueError("FormContext")
    base = getattr(dump, "base_dump", None)
    result = {"refs": [], "base": [], "files": {}}
    left = _LIMIT
    for project, key, prefix in ((dump, "refs", "/project/cfe/extension/" if base else "/project/cf/"),
                                 (base, "base", "/project/cf/")):
        if not project:
            continue
        snapshot = project.form_bases.snapshot(project, stop)
        if snapshot is None:
            return None
        refs, entries = snapshot
        result[key] = sorted(refs)
        for path, item in entries.items():
            if not item:
                result["files"][prefix + path] = None
            elif item.size <= _LIMIT and len(item.links) <= left:
                left -= len(item.links)
                result["files"][prefix + path] = [item.size, base64.b64encode(item.links).decode("ascii")]
    return result


def _target(dump, rel, name):
    if not isinstance(name, str) or len(name) > 1024:
        return None
    if name.startswith("/project/cfe/extension/") and getattr(dump, "base_dump", None):
        name = name.removeprefix("/project/cfe/extension/")
    elif name.startswith("/project/cf/"):
        dump = getattr(dump, "base_dump", None) or dump
        name = name.removeprefix("/project/cf/")
    else:
        return None
    if name.startswith(rel[:-4] + "/Items/"):
        return safe_file(dump.root, name)
    if not dump.external and _PICTURE.fullmatch(name):
        return checked(dump.root / name)
    if name == rel or _XML.fullmatch(name):
        # The resolver tries each ancestor of the form for every type and
        # picture. Reject misses with one stat. All hits still need Dump.path.
        if not (dump.root / name).is_file():
            return None
        return dump.path(name)
    return None


def _resources(dump, rel, files, exists, cap, mode):
    read = getattr(reader_core.core, "form_files", None)
    if not read:
        return {}
    base = getattr(dump, "base_dump", None)
    results = {}
    for project, prefix in ((base or dump, "/project/cf/"), (dump if base else None, "/project/cfe/extension/")):
        if not project or project.external:
            continue
        # Only plain XML and common picture paths. Items have additional
        # ownership checks in safe_file. Keep them on the ordinary reader.
        paths = {}
        for name in files:
            if not isinstance(name, str) or len(name) > 1024 or not name.startswith(prefix):
                continue
            path = name[len(prefix):]
            if not path.startswith(rel[:-4] + "/Items/") and (_XML.fullmatch(path) or _PICTURE.fullmatch(path)):
                paths[name] = path
        if not paths:
            continue
        rows = read(project.root, list(paths.values()), cap, bool(exists))
        for name, row in zip(paths, rows, strict=True):
            if row is not None:
                found, raw = row
                results[name] = found if exists else (_filtered(bytes(raw), mode) if found else None)
    return results


def _filtered(data, mode):
    # These projections are idempotent. FormContext.filterText applies the
    # reference filters again. Only send relevant fragments of large indexes.
    if mode == "command-metadata":
        return b"\n".join(m[0] for m in re.finditer(rb'<Metadata\s+name="([^"]+)"', data)
                          if m[1].startswith((b"CommonCommand.", b"CommandGroup.")) or b".Command." in m[1])
    if mode == "picture-ids":
        return b"\n".join(re.findall(rb'<Metadata\s+name="CommonPicture\.[^".]+"\s+id="[^"]+"', data))
    if mode == "md-links":
        # The form resolver's inverse BasedOn index consumes only the owner's BasedOn.
        return form_bases.fragment(data)
    if mode == "command-blocks":
        return b"\n".join(re.findall(rb"<Command\b[^>]*>.*?</Command>", data, re.I | re.S))
    if mode == "configuration-properties":
        return data.partition(b"<ChildObjects>")[0]
    return data


def _links(dump, files, cap):
    # Old clients and later draft renders still request individual packets.
    # Keep unknown file shapes on the regular scoped reader.
    base = getattr(dump, "base_dump", None)
    result = {}
    for project, prefix in ((base or dump, "/project/cf/"), (dump if base else None, "/project/cfe/extension/")):
        if not project or project.external:
            continue
        objects = {}
        for name in files:
            if not isinstance(name, str) or len(name) > 1024 or not name.startswith(prefix):
                continue
            path = name[len(prefix):]
            folder, _, leaf = path.partition("/")
            kind = form_bases.DIRECTORIES.get(folder)
            if kind and leaf.endswith(".xml") and leaf[:-4].isidentifier() and re.fullmatch(r"\w+\.xml", leaf):
                objects[path] = kind
        if objects:
            for path, entry in project.form_bases.read(project, objects, limit=cap).items():
                result[prefix + path] = entry.links if entry and entry.size <= cap else None
    return result


def command_stamps(dump, rel, files):
    """FormContext compares opaque strings. Keep nanosecond stamps out of JS numbers."""
    from sync_hashes import SystemStamp, stamp_reader

    if not valid_form(rel) or not isinstance(files, list) or len(files) > 4096 or not dump.path(rel).is_file():
        raise ValueError("FormContext")
    if dump.external or getattr(dump, "base_dump", None):
        return []
    probe = stamp_reader(dump.root)
    stamps = [None] * len(files)
    if not probe:
        return stamps
    folders = {}
    paths = {}
    for i, name in enumerate(files):
        if not isinstance(name, str) or len(name) > 1024:
            continue
        match = re.fullmatch(r"/project/cf/((?:(\w+)/)?\w+\.xml)", name)
        if not match:
            continue
        folder = match[2] or ""
        if folder not in folders:
            try:
                folders[folder] = checked(dump.root / folder)
            except (OSError, ValueError, RuntimeError):
                folders[folder] = None
        if folders[folder] is not None:
            paths[i] = match[1]

    def encode(value):
        if value:
            return ":".join(map(str, [value[2], *value[:2], *value[3:]]))
        return None

    # One native query releases the GIL for the whole catalog. If a file is
    # missing, the ordinary reader can still confirm the remaining entries.
    if reader_core.core and isinstance(probe, SystemStamp) and paths:
        try:
            rows = reader_core.core.Cache(b"{}").probe(dump.root, list(paths.values()))
            for i, (value, _) in zip(paths, rows, strict=True):
                stamps[i] = encode(value)
        except (OSError, ValueError, RuntimeError):
            pass
    for i, path in paths.items():
        if stamps[i] is not None:
            continue
        target = dump.root / path
        try:
            stamps[i] = encode(probe(str(target)))
        except (OSError, ValueError, RuntimeError):
            pass
        # A stale dump index may still list deleted commands. Distinguish
        # absence from a sharing violation or an unreliable file identity.
        if stamps[i] is None:
            try:
                target.lstat()
            except FileNotFoundError:
                stamps[i] = "missing"
            except OSError:
                pass
    return stamps


def batch(dump, rel, request):
    files = request["files"]
    if (not valid_form(rel) or not isinstance(files, list) or len(files) > 512
            or not dump.path(rel).is_file()):
        raise ValueError("FormContext")
    exists = request.get("exists", False)
    cap = min(_LIMIT, max(0, int(request.get("limit") or _LIMIT)))
    left = _LIMIT
    mode = request.get("filter")
    stamps = command_stamps(dump, rel, files) if request.get("commandStamps") and not exists else None
    cached = (_links(dump, files, cap) if mode == "md-links" and not exists
              else _resources(dump, rel, files, exists, cap, mode))
    results = []
    for name in files:
        value = False if exists else None
        try:
            data = None
            if isinstance(name, str) and name in cached:
                if exists:
                    value = cached[name]
                else:
                    data = cached[name]
            else:
                target = _target(dump, rel, name)
                if target and target.is_file():
                    if exists:
                        value = True
                    elif (size := target.stat().st_size) <= cap:
                        with target.open("rb") as stream:
                            raw = stream.read(size + 1)
                        if len(raw) == size:
                            data = _filtered(raw, mode)
            if data is not None and len(data) <= left:
                left -= len(data)
                value = base64.b64encode(data).decode("ascii")
        except (OSError, ValueError, RuntimeError):
            pass  # Missing and out-of-scope resources are unavailable to the renderer.
        results.append(value)
    return {"items": results, "stamps": stamps} if stamps is not None else {"items": results}


def compact(doc):
    """Только для ответа редактору. Индексы действуют в пределах одного документа."""
    if "formPreview" not in doc:
        return
    from form_field_values import link_targets
    from metadata import xml

    templates = []
    indexes = {}
    targets = None
    for node in doc["nodes"]:
        props = node["props"]
        prefix = node["id"]
        for pos, prop in enumerate(props):
            if prop["key"] == "TypeLink" and "choices" in prop:
                # Список отличается у полей на один реквизит, связанный с самим полем.
                if targets is None:
                    targets = link_targets(xml(doc["formPreview"]["xml"].encode()))
                    doc["linkTargets"] = list(targets)
                choices = prop["choices"]
                if "" in choices:
                    current = next((p["value"] for p in props if isinstance(p, dict) and p["key"] == "DataPath"), "")
                    exclude = current if current in targets else ""
                    if list(choices) == ["", *(key for key in targets if key != exclude)] and all(
                            key == value for key, value in choices.items() if key):
                        prop["choices"] = [choices[""], exclude]
                continue
            if not prop.get("implicit") or not prop["id"].startswith(prefix + "@"):
                continue
            # Сохраняем особые значения и порядок вариантов, в том числе у заимствованных полей.
            suffix = prop["id"][len(prefix):]
            key = (node["kind"], suffix)
            index = indexes.get(key)
            original = prop["id"]
            prop["id"] = suffix
            if index is None:
                props[pos] = indexes[key] = len(templates)
                templates.append(prop)
            elif prop == templates[index] and list(prop.get("choices", ())) == list(templates[index].get("choices", ())):
                props[pos] = index
            else:
                prop["id"] = original
    doc["propertyTemplates"] = templates
