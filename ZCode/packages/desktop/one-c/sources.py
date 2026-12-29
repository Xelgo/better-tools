"""Designer source identification shared by attachment and recursive discovery."""

from language import tr
import codecs
import json
import os
from pathlib import Path
import re
import stat
from xml.etree import ElementTree as ET

from metadata import EXTERNAL_FORMATS, LABELS, existing_name, external_object, plural, xml
from source_git import clone
from reader_core import core
from storage import EXTERNAL_FOLDER_MARKER, checked, is_removal_name, is_service_path


EXTERNAL_FOLDER = "externalFolder"


def external_folder(root):
    marker = checked(root / EXTERNAL_FOLDER_MARKER)
    settings = json.loads(marker.read_text("utf-8"))
    if (not isinstance(settings, dict) or settings.get("format") != 1
            or not isinstance(settings.get("version"), str) or not settings["version"]):
        raise ValueError(tr("Не удалось прочитать настройки папки внешних объектов"))
    return settings


def external_bin(path):
    return any(p.name.casefold() == "bin" and (p.parent / EXTERNAL_FOLDER_MARKER).is_file()
               for p in (path, *path.parents))


def git_excluded(path):
    """The portable folder marker is the only source configuration under .BetterTools."""
    if path.name == EXTERNAL_FOLDER_MARKER.name and path.parent.name == EXTERNAL_FOLDER_MARKER.parent.name:
        return is_service_path(path.parent.parent) or external_bin(path)
    return is_service_path(path) or external_bin(path)


def external_member_name(name):
    existing_name(name)
    if name.casefold() in ("bin", "configuration"):
        raise ValueError(tr("Имя «{name}» зарезервировано в папке внешних объектов", {"name": name}))
    return name


def external_member(root, path):
    if path.parent.parent != root or path.stem != path.parent.name or path.suffix.lower() != ".xml":
        raise ValueError(tr("Выберите XML в каталоге объекта: <папка>/<имя>/<имя>.xml"))
    external_member_name(path.stem)
    return checked(path)


def external_members(root):
    for folder in sorted(root.iterdir(), key=lambda p: (p.name.casefold(), p.name)):
        try:
            external_member_name(folder.name)
            if not checked(folder).is_dir():
                continue
            candidates = list(folder.iterdir())
        except (OSError, ValueError, ET.ParseError):
            continue
        for path in candidates:
            if path.stem != folder.name or path.suffix.lower() != ".xml":
                continue
            try:
                item = identify(root, external_member(root, path))
            except (OSError, ValueError, ET.ParseError):
                continue
            yield path, item


def external_tree(path, *, include_settings=False):
    """Inspect the exact subtree Designer will read, including nested attachments."""
    if path.is_symlink() or path.resolve() != path:
        raise ValueError(tr("Ссылка в исходниках внешнего объекта · {name}", {"name": path.name}))
    if path.is_file():
        yield path
    elif path.is_dir():
        yield path
        with os.scandir(path) as entries:
            for entry in entries:
                if is_removal_name(entry.name):
                    continue
                if not include_settings and (entry.name.lower() == ".git" or is_service_path(Path(path.name, entry.name))):
                    continue
                if linked(entry):
                    raise ValueError(tr("Ссылка в исходниках внешнего объекта · {name}", {"name": entry.name}))
                yield from external_tree(Path(entry.path), include_settings=include_settings)
    elif path.exists():
        raise ValueError(tr("Недопустимый файл в исходниках внешнего объекта · {name}", {"name": path.name}))


def encode_text(raw, text, *, empty_eol="\n", keep_lines=False):
    raw.decode("utf-8-sig")
    # Monaco uses one EOL per model. Retain the file's existing convention.
    eol = '\r\n' if b'\r\n' in raw else '\r' if b'\r' in raw and b'\n' not in raw else '\n'
    if raw in (b"", codecs.BOM_UTF8):
        eol = empty_eol
    text = text.replace('\r\n','\n').replace('\r','\n')
    bom = codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b''
    # A single-line edit can also leave a mixture of line endings in the same module.
    if keep_lines and b'\r' in raw and b'\n' in raw and raw.count(b'\r\n') * 2 != raw.count(b'\r') + raw.count(b'\n'):
        endings = re.findall(rb'\r\n?|\n', raw)
        if len(endings) == text.count('\n'):
            original = iter(endings)
            return bom + re.sub(b'\n', lambda _: next(original), text.encode('utf-8'))
    return bom + text.replace('\n', eol).encode('utf-8')


def directory(path):
    root = Path(path)
    if not root.is_absolute() or not root.is_dir():
        raise ValueError(tr("Укажите полный путь к папке проекта"))
    root = root.resolve()
    if is_service_path(root):
        raise ValueError(tr("Выберите папку вне служебных каталогов IDE"))
    return root


def configuration_descriptor(root):
    file = root / "Configuration.xml"
    if not file.is_file() or file.resolve() != file:
        raise ValueError(tr("В выбранной папке нужен Configuration.xml"))
    obj = xml(file)
    cfg = obj.find("Configuration")
    if obj.tag != "MetaDataObject" or cfg is None or not cfg.findtext("Properties/Name", "").strip():
        raise ValueError(tr("Не найдено имя конфигурации"))
    return cfg, cfg.find("Properties/ConfigurationExtensionPurpose") is not None


def configuration_source(path):
    root = directory(path)
    return root, configuration_descriptor(root)[1]


def external_descriptor(file):
    if file.suffix.lower() != ".xml" or not file.is_file() or file.is_symlink():
        raise ValueError(tr("Укажите XML-файл внешней обработки или отчёта, .epf или .erf"))
    if file.name.startswith("@") or file.name.lower() == "configuration.xml" or file.stem in (".", ".."):
        raise ValueError(tr("Недопустимое имя файла обработки"))
    return external_object(file)


def external_source(path):
    file = Path(path)
    if is_service_path(file.resolve()) or external_bin(file) or external_bin(file.resolve()):
        raise ValueError(tr("Выберите объект вне служебных каталогов IDE"))
    if not file.is_absolute():
        raise ValueError(tr("Укажите полный путь к внешней обработке или отчёту"))
    if file.is_dir():
        candidates = []
        for candidate in file.glob("*.xml"):
            if not candidate.is_file():
                continue
            try:
                candidates.append(external_source(candidate))
            except (ValueError, ET.ParseError):
                continue
        if len(candidates) != 1:
            raise ValueError(tr("Выберите один XML-файл внешней обработки или отчёта"))
        return candidates[0]
    external_descriptor(file)
    return file.resolve()


def identify(root, path):
    if path.is_dir():
        if (path / EXTERNAL_FOLDER_MARKER).is_file():
            external_folder(path)
            return dict(relative=path.relative_to(root).as_posix(), kind=EXTERNAL_FOLDER,
                        type="Folder", name=path.name, uuid="")
        obj, extension = configuration_descriptor(path)
        kind = "extension" if extension else "configuration"
    elif path.suffix.lower() in EXTERNAL_FORMATS.values() and path.is_file():
        tag = next(k for k, suffix in EXTERNAL_FORMATS.items() if path.suffix.lower() == suffix)
        return dict(relative=path.relative_to(root).as_posix(), kind="external", type=tag,
                    name=path.stem, uuid="", binary=True)
    else:
        obj = external_descriptor(path)
        kind = "external"
    return dict(relative=path.relative_to(root).as_posix(), kind=kind, type=obj.tag,
                name=obj.findtext("Properties/Name").strip(), uuid=obj.get("uuid", "").lower())


def selected_source(root, item):
    relative = Path(item["relative"])
    path = root / relative
    if (relative.anchor or ".." in relative.parts or any(p.lower() == ".git" for p in relative.parts)
            or is_service_path(relative) or path.resolve() != path or not path.is_relative_to(root)
            or external_bin(path)):
        raise ValueError(tr("Недопустимый путь к исходникам"))
    try:
        current = identify(root, path)
    except (LookupError, ET.ParseError, OSError, ValueError):
        raise ValueError(tr("Не удалось прочитать {relative}. Повторите поиск.", {'relative': format(relative)})) from None
    if any(item[key] != value for key, value in current.items()):
        raise ValueError(tr("Изменились исходники {relative}. Повторите поиск.", {'relative': format(relative)}))
    return path, current


# Keep looking for nested Configuration.xml even in a dump's metadata subtrees.
METADATA_DIRS = {plural(kind).lower() for kind in LABELS} | {"ext"}


def linked(entry):
    if entry.is_symlink():
        return True
    if os.name == "nt":
        info = entry.stat(follow_symlinks=False)
        return bool(info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return False


def inventory(root, *, full_copy=False, pool=None, stop=None, prefix="", modules=None):
    """Merge excludes the platform's support archive. Conversion keeps it intact."""
    files = {}
    invalid = re.compile(r'[\\:<>"|?*\x00-\x1f]').search
    reserved = getattr(os.path, "isreserved", lambda _: False)

    def visit(folder, prefix, found, children=None):
        if stop and stop.is_set():
            raise InterruptedError
        with os.scandir(folder) as entries:
            for entry in entries:
                rel = prefix + entry.name
                if entry.name.startswith(".") or (
                    not prefix and entry.name.lower() not in METADATA_DIRS and rel != "Configuration.xml"
                ):
                    continue
                if linked(entry):
                    raise ValueError(tr("В метаданных обнаружена ссылка · {rel}", {'rel': rel}))
                name = entry.name
                if name.endswith((" ", ".")) or invalid(name) or reserved(name):
                    if full_copy:
                        raise ValueError(tr("Недопустимое имя файла · {rel}", {'rel': rel}))
                    continue
                if entry.is_dir():
                    if (full_copy or rel.lower() != "ext/parentconfigurations") and rel != "Configuration.xml":
                        if children is None:
                            visit(entry.path, rel + "/", found)
                        else:
                            children.append((entry.path, rel + "/"))
                elif (prefix or rel == "Configuration.xml") and entry.is_file():
                    info = entry.stat()
                    found[rel] = (info.st_size, info.st_mtime_ns, info.st_ino)

    if pool is None and core is None:
        visit(root, prefix, files)
        return files

    def scan(batch):
        if core:
            if modules is not None:
                return core.scan(batch, METADATA_DIRS, full_copy, pool is None, stop, modules)
            return core.scan(batch, METADATA_DIRS, full_copy, pool is None, stop)
        found, children = {}, []
        for folder, prefix in batch:
            visit(folder, prefix, found, children)
        return found, children

    pending = [(root, prefix)]
    while pending:
        level, pending = pending, []
        batches = (level[i:i + 32] for i in range(0, len(level), 32))
        for found, children in (pool.map if pool else map)(scan, batches):
            files.update(found)
            pending.extend(children)
    return files


def discover(body, registered):
    root = directory(body["path"])
    if external_bin(root):
        raise ValueError(tr("Каталог bin содержит готовые файлы сборки"))
    if body["mode"] == "git":
        root = clone(root, body["repository"], body["folder"])
    elif body["mode"] not in ("folder", "external"):
        raise ValueError(tr("Неизвестный источник проектов"))
    external_only = body["mode"] == "external"
    projects, skipped = [], []
    stack = [(root, False)]

    def candidate(path):
        try:
            item = identify(root, path)
            projects.append(dict(**item, registered=path in registered))
        except (OSError, ValueError, ET.ParseError, LookupError):
            skipped.append(path.relative_to(root).as_posix())

    while stack:
        folder, metadata = stack.pop()
        if (folder / EXTERNAL_FOLDER_MARKER).is_file():
            if not external_only:
                candidate(folder)
            continue
        folders, files = [], []
        configuration = False
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    name = entry.name.lower()
                    if name == ".git" or is_removal_name(name) or linked(entry):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if is_service_path(Path(folder.name, name)):
                            continue
                        if body.get("recursive", True):
                            folders.append(Path(entry.path))
                    elif external_only and name.endswith((".epf", ".erf")) and entry.is_file(follow_symlinks=False):
                        candidate(Path(entry.path))
                    elif name.endswith(".xml") and entry.is_file(follow_symlinks=False):
                        if name == "configuration.xml":
                            configuration = True
                        elif not metadata and name != "configdumpinfo.xml":
                            files.append(Path(entry.path))
        except OSError:
            skipped.append(folder.relative_to(root).as_posix())
            continue
        if configuration and not external_only:
            candidate(folder)
        for child in folders:
            stack.append((child, metadata or (configuration and child.name.lower() in METADATA_DIRS)))
        for file in files:
            try:
                # Avoid parsing large unrelated XML files as standalone projects.
                with file.open("rb") as stream:
                    header = stream.read(4096)
                if any(tag.encode() in header for tag in EXTERNAL_FORMATS):
                    candidate(file)
            except OSError:
                skipped.append(file.relative_to(root).as_posix())

    projects.sort(key=lambda p: (p["kind"] != "configuration", p["relative"].casefold()))
    return dict(root=str(root), projects=projects, skipped=skipped)
