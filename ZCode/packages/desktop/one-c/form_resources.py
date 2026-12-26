"""Local 1C form pictures are stored under Ext/Form/Items/<control>/Picture.*."""

import os
import re
from pathlib import Path
from xml.etree import ElementTree as ET

from storage import checked


_FORM = re.compile(r"(?:(?:\w+/\w+/)+Forms|\w+/Forms|CommonForms)/\w+/Ext/Form\.xml")
_IMAGE = re.compile(r"(?:Header|Footer|Rows|Values|MultipleValues|ChoiceButton)?Picture\.(?:png|jpe?g|gif|bmp|ico|svg|tiff?|emf|wmf|zip)", re.I | re.ASCII)


def valid_part(name):
    return bool(name and name.isidentifier() and not re.fullmatch(r"CON|PRN|AUX|NUL|COM\d|LPT\d", name, re.I))


def valid_form(rel):
    return _FORM.fullmatch(rel) and all(valid_part(part) for part in rel.split("/")[:-1])


def picture_path(rel, name, filename):
    if not valid_form(rel) or not valid_part(name) or not _IMAGE.fullmatch(filename or ""):
        raise ValueError(f"Недопустимая ссылка на картинку формы · {rel} · {name} · {filename}")
    return f"{rel[:-4]}/Items/{name}/{filename}"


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


def missing_pictures(root, rel, raw=None):
    if raw is None:
        raw = safe_file(root, rel).read_bytes()
    return sorted(item for item in picture_paths(raw, rel) if not safe_file(root, item).is_file())
