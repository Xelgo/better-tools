"""Local 1C form pictures are stored under Ext/Form/Items/<control>/Picture.*."""

import os
import re
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree as ET

from storage import checked, move_verified, project_data


_FORM = re.compile(r"(?:(?:\w+/\w+/)+Forms|CommonForms)/\w+/Ext/Form\.xml")
_IMAGE = re.compile(r"Picture\.(?:png|jpe?g|gif|bmp|ico|svg|tiff?|emf|wmf|zip)", re.I | re.ASCII)


def valid_part(name):
    return bool(name and name.isidentifier() and not re.fullmatch(r"CON|PRN|AUX|NUL|COM\d|LPT\d", name, re.I))


def valid_form(rel):
    return _FORM.fullmatch(rel) and all(valid_part(part) for part in rel.split("/")[:-1])


def local_picture(name, filename):
    if valid_part(name) and _IMAGE.fullmatch(filename or ""):
        return f"Items/{name}/{filename}"


def picture_path(rel, name, filename):
    item = local_picture(name, filename)
    if not valid_form(rel) or not item:
        raise ValueError(f"Недопустимая ссылка на картинку формы · {rel} · {name} · {filename}")
    return f"{rel[:-4]}/{item}"


def safe_file(root, rel):
    if not valid_form(rel):
        body, sep, item = rel.partition("/Ext/Form/Items/")
        name, _, filename = item.partition("/")
        if not sep or picture_path(body + "/Ext/Form.xml", name, filename) != rel:
            raise ValueError("Недопустимый путь ресурса формы · " + rel)
    path = checked(Path(root) / rel)
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("Недопустимый файл ресурса формы · " + rel)
    return path


def picture_paths(raw, rel, *, borrowed_only=False):
    if not valid_form(rel) or b"<!DOCTYPE" in raw.upper():
        raise ValueError("Недопустимая разметка формы · " + rel)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as error:
        raise ValueError("Ошибка чтения XML формы · " + rel) from error
    if borrowed_only and root.find("{*}BaseForm") is None:
        return set()
    paths = {picture_path(rel, item.get("name"), link.text)
             for item in root.iter() for link in item.findall("{*}Picture/{*}Abs")}
    if len({os.path.normcase(item) for item in paths}) != len(paths):
        raise ValueError("Различается регистр имён ресурсов формы · " + rel)
    return paths


def _stamp(path):
    stat = path.stat()
    return f"{stat.st_ino}:{stat.st_mtime_ns}:{stat.st_ctime_ns}:{stat.st_size}"


def _editor_pictures(rel, form):
    # Неизвестная разметка не должна мешать открывать форму и менять другие свойства.
    return {f"{rel[:-4]}/{item}": (node.tag, node.get("name"), node.get("id"))
            for node in form.iter() for link in node.findall("{*}Picture/{*}Abs")
            if (item := local_picture(node.get("name"), link.text))}


def picture_stamps(root, rel, raw):
    stamps = {}
    for item in _editor_pictures(rel, ET.fromstring(raw)):
        try:
            stamps[item] = _stamp(safe_file(root, item))
        except (OSError, ValueError):
            continue
    return stamps


@contextmanager
def replace_pictures(root, rel, raw, updated, stamps, conflict):
    # Файлы, на которые по-прежнему ссылается BaseForm или команда, остаются в проекте.
    form = ET.fromstring(updated)
    retained = {item.casefold() for item in _editor_pictures(rel, form)}
    owners = {(n.tag, n.get("name"), n.get("id")) for n in form.iter() if n.get("name")}
    backup = project_data(root) / "Removed" / uuid4().hex
    moved = []
    try:
        for item, owner in _editor_pictures(rel, ET.fromstring(raw)).items():
            if item.casefold() in retained or owner not in owners:
                continue
            path = safe_file(root, item)
            if not path.exists():
                continue
            if not isinstance(stamps, dict) or stamps.get(item) != _stamp(path):
                raise conflict("Картинка изменилась на диске. Откройте форму заново · " + item)
            move_verified(path, backup / item)
            moved.append((path, backup / item))
        yield
    except BaseException:
        for path, saved in reversed(moved):
            if not path.exists():
                move_verified(saved, path)
        raise


def missing_pictures(root, rel, raw=None):
    if raw is None:
        raw = safe_file(root, rel).read_bytes()
    return sorted(item for item in picture_paths(raw, rel) if not safe_file(root, item).is_file())
