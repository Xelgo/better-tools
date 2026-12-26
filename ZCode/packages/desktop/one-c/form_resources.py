"""Form commands share Ext/Form/Items/Picture.*, controls have their own folders."""

from language import tr
import os
import re
from contextlib import contextmanager, suppress
from hashlib import file_digest
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET

from storage import checked, move_verified, project_data, publish_copy, temporary_directory


_FORM = re.compile(r"(?:(?:\w+/\w+/)+Forms|\w+/Forms|CommonForms)/\w+/Ext/Form\.xml")
_IMAGE = re.compile(r"(?:Header|Footer|Rows|Values|MultipleValues|ChoiceButton)?Picture\.(?:png|jpe?g|gif|bmp|ico|svg|tiff?|emf|wmf|zip)", re.I | re.ASCII)


def valid_part(name):
    return bool(name and name.isidentifier() and not re.fullmatch(r"CON|PRN|AUX|NUL|COM\d|LPT\d", name, re.I))


def valid_form(rel):
    return _FORM.fullmatch(rel) and all(valid_part(part) for part in rel.split("/")[:-1])


def picture_folder(node):
    return "" if node.tag.rpartition("}")[2] == "Command" else node.get("name") or None


def local_picture(name, filename):
    if _IMAGE.fullmatch(filename or ""):
        if name == "":
            return f"Items/{filename}"
        if valid_part(name):
            return f"Items/{name}/{filename}"


def picture_path(rel, name, filename):
    item = local_picture(name, filename)
    if not valid_form(rel) or not item:
        raise ValueError(tr("Недопустимая ссылка на картинку формы · {rel} · {name} · {filename}", {'rel': format(rel), 'name': format(name), 'filename': format(filename)}))
    return f"{rel[:-4]}/{item}"


def safe_file(root, rel):
    if not valid_form(rel):
        body, sep, item = rel.partition("/Ext/Form/Items/")
        name, _, filename = item.rpartition("/")
        if not sep or picture_path(body + "/Ext/Form.xml", name, filename) != rel:
            raise ValueError(tr("Недопустимый путь ресурса формы · {rel}", {'rel': rel}))
    path = checked(Path(root) / rel)
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError(tr("Недопустимый файл ресурса формы · {rel}", {'rel': rel}))
    return path


def picture_links(form):
    for node in form.iter():
        for prop in node:
            if prop.tag.rpartition("}")[2].endswith("Picture"):
                for link in prop.iterfind("{*}Abs"):
                    yield picture_folder(node), link.text


def picture_paths(raw, rel, *, borrowed_only=False):
    if not valid_form(rel) or b"<!DOCTYPE" in raw.upper():
        raise ValueError(tr("Недопустимая разметка формы · {rel}", {'rel': rel}))
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as error:
        raise ValueError(tr("Ошибка чтения XML формы · {rel}", {'rel': rel})) from error
    if borrowed_only and root.find("{*}BaseForm") is None:
        return set()
    paths = {picture_path(rel, folder, name) for folder, name in picture_links(root)}
    if len({os.path.normcase(item) for item in paths}) != len(paths):
        raise ValueError(tr("Различается регистр имён ресурсов формы · {rel}", {'rel': rel}))
    return paths


def _stamp(path):
    stat = path.stat()
    return f"{stat.st_ino}:{stat.st_mtime_ns}:{stat.st_ctime_ns}:{stat.st_size}"


def picture_sources(renames):
    sources = {}
    for _, changes in renames:
        for old, new in changes.items():
            sources[new] = sources.pop(old, old)
    return sources


def _editor_pictures(rel, form, sources):
    # Неизвестная разметка не должна мешать открывать форму и менять другие свойства.
    return {f"{rel[:-4]}/{item}"
            for folder, filename in picture_links(form)
            if (item := local_picture(sources.get(folder, folder), filename))}


def picture_stamps(root, rel, raw):
    stamps = {}
    for item in _editor_pictures(rel, ET.fromstring(raw), {}):
        try:
            stamps[item] = _stamp(safe_file(root, item))
        except (OSError, ValueError):
            continue
    return stamps


def rename_stamps(root, rel, changes):
    """Include both folders and every file the rename can move or archive."""
    names = set(changes) | set(changes.values())
    pending = [(root / picture_path(rel, name, "Picture.png")).parent for name in sorted(names)]
    stamps = {}
    for path in pending:
        checked(path)
        key = path.relative_to(root).as_posix()
        if path.is_dir():
            pending.extend(sorted(path.iterdir()))
            stamps[key] = _stamp(path)
        elif path.exists():
            if not path.is_file() or path.stat().st_nlink != 1:
                raise ValueError("Недопустимый ресурс формы · " + key)
            with path.open("rb") as stream:
                stamps[key] = file_digest(stream, "sha256").hexdigest()
        else:
            stamps[key] = None
    return stamps


def move_resource(old, new):
    if new.exists() and old.name.casefold() == new.name.casefold() and old.samefile(new):
        old.rename(new)
    else:
        move_verified(old, new)


@contextmanager
def replace_pictures(root, rel, raw, updated, stamps, conflict, renames=(), copied=None):
    # Файлы, на которые по-прежнему ссылается BaseForm или команда, остаются в проекте.
    sources = picture_sources(renames)
    retained = {item.casefold() for item in _editor_pictures(rel, ET.fromstring(updated), sources)}
    backup = project_data(root) / "Removed" / uuid4().hex
    moved = []
    published = []
    cleanup = set()
    try:
        for item in _editor_pictures(rel, ET.fromstring(raw), {}):
            if item.casefold() in retained:
                continue
            path = safe_file(root, item)
            if not path.exists():
                continue
            if not isinstance(stamps, dict) or stamps.get(item) != _stamp(path):
                raise conflict(tr("Картинка изменилась на диске. Откройте форму заново · {item}", {'item': item}))
            move_verified(path, backup / item)
            moved.append((path, backup / item))
            cleanup.add(path.parent)
        for _, changes in renames:
            for name, new in changes.items():
                old = checked(root / picture_path(rel, name, "Picture.png")).parent
                if not old.is_dir():
                    continue
                target = checked(root / picture_path(rel, new, "Picture.png")).parent
                if target.is_dir() and not old.samefile(target):
                    # Имя свободно, но от удалённого элемента могла остаться папка.
                    saved = backup / "folders" / str(len(moved)) / target.relative_to(root)
                    move_verified(target, saved)
                    moved.append((target, saved))
                move_resource(old, target)
                moved.append((old, target))
                if old in cleanup:
                    cleanup.add(target)
        if copied:
            links = set(picture_links(ET.fromstring(updated)))
            with temporary_directory() as folder:
                stage = Path(folder) / "picture"
                for (name, filename), content in copied.items():
                    if (name, filename) not in links:
                        continue
                    item = picture_path(rel, name, filename)
                    path = safe_file(root, item)
                    if path.exists():
                        saved = backup / "pictures" / item
                        move_verified(path, saved)
                        moved.append((path, saved))
                    stage.write_bytes(content)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    publish_copy(stage, path)
                    published.append(path)
        yield
    except BaseException:
        for path in reversed(published):
            path.unlink()
            with suppress(OSError):
                path.parent.rmdir()
        for path, saved in reversed(moved):
            move_resource(saved, path)
        raise
    for folder in cleanup:
        with suppress(OSError, ValueError):
            checked(folder).rmdir()


def missing_pictures(root, rel, raw=None):
    if raw is None:
        raw = safe_file(root, rel).read_bytes()
    return sorted(item for item in picture_paths(raw, rel) if not safe_file(root, item).is_file())
