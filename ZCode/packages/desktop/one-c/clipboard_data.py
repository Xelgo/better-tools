"""Signed clipboard data and metadata links for the user's local IDE profile."""
from language import tr
import hmac
import json
import os
import secrets
import stat
import tempfile
import time
from pathlib import Path
from functools import cache
from xml.etree.ElementTree import ParseError

import storage
from metadata import PREDEFINED, object_path, xml
from standard_attributes import defaults

LIMIT = 32 * 1024 * 1024
INVALID = tr.mark("Данные буфера изменились или скопированы в другом профиле. Скопируйте элементы заново.")


def _protect(data, encrypt):
    if os.name == "nt":
        from ibcmd_auth import crypt
        return crypt(b"BetterTools/clipboard", data, encrypt)
    return data


def _key():
    # Windows refuses the file for a moment while another window or a scanner has it open.
    attempts = 25 if os.name == "nt" else 1
    for attempt in range(attempts):
        try:
            return _profile_key()
        except OSError:
            if attempt + 1 < attempts:
                time.sleep(0.02)
        except ValueError:
            break
    raise ValueError(tr("Не удалось открыть личный ключ буфера обмена."))


def _profile_key():
    home = storage.profile()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = storage.checked(home) / "clipboard.key"
    if not path.exists():
        # Publish a complete private file once, even if two windows start together.
        stage = tempfile.NamedTemporaryFile(dir=home, delete=False)
        try:
            with stage:
                stage.write(_protect(secrets.token_bytes(32), True))
            try:
                (os.rename if os.name == "nt" else os.link)(stage.name, path)
            except FileExistsError:
                pass
        finally:
            Path(stage.name).unlink(missing_ok=True)
    # Validate the published file itself. On Windows resolve() can race the rename.
    info = path.lstat()
    # A competing POSIX publisher may still be removing the temporary link.
    for _ in range(20):
        if info.st_nlink != 2:
            break
        time.sleep(0.01)
        info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 4096
            or os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        raise ValueError
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError
        key = _protect(stream.read(4097), False)
    if len(key) != 32:
        raise ValueError
    # The local key file survives network changes that rename the computer.
    return hmac.digest(key, os.fsencode(home) + b"\0" + str(info.st_ino).encode(), "sha256")


def _signature(kind, payload):
    return hmac.digest(_key(), (kind + ":" + payload).encode(), "sha256").hex()


def form_id(dump, rel):
    return _signature("origin", str(dump.root / rel))


def pack(kind, data):
    payload = json.dumps(data, ensure_ascii=False)
    if len(payload.encode()) + 64 > LIMIT:
        raise ValueError(tr("Выделенные элементы занимают больше 32 МБ."))
    return _signature(kind, payload) + payload


def unpack(kind, value):
    if (not isinstance(value, str) or len(value) > LIMIT or len(value.encode()) > LIMIT
            or not hmac.compare_digest(value[:64].encode(), _signature(kind, value[64:]).encode())):
        raise ValueError(tr(INVALID))
    try:
        data = json.loads(value[64:])
    except (ValueError, RecursionError):
        raise ValueError(tr(INVALID)) from None
    if not isinstance(data, dict):
        raise ValueError(tr(INVALID))
    return data


def checked_xml(raw):
    if b"<!DOCTYPE" in raw or b"\0" in raw or b"<!ENTITY" in raw:
        raise ValueError(tr(INVALID))
    try:
        root = xml(raw.decode("utf-8-sig").encode())
    except (ValueError, LookupError, ParseError):
        raise ValueError(tr(INVALID)) from None
    level = [root]
    for _ in range(128):
        level = [child for node in level for child in node]
        if not level:
            return root
    raise ValueError(tr("Слишком много уровней вложенности XML."))


def link_checker(dump, cfg=None, owner=None):
    """Use the receiving configuration, including newly pasted members of the draft."""
    target = owner.tag + "." + owner.findtext("Properties/Name") if owner is not None else None

    @cache
    def declared():
        config = cfg if cfg is not None else xml(dump.path("Configuration.xml"))[0]
        return {e.tag + "." + e.text for e in config.findall("ChildObjects/*") if e.text}

    @cache
    def children(key):
        kind, name = key.split(".")
        if key == target:
            obj = owner
        else:
            obj = xml(dump.path(object_path(kind, name)))[0]
        found = set()

        def collect(parent, prefix):
            for attr in defaults(parent):
                found.add(prefix + "StandardAttribute." + attr)
            for child in parent.findall("ChildObjects/*"):
                label = child.findtext("Properties/Name") or child.text
                if label:
                    path = prefix + child.tag + "." + label
                    found.add(path)
                    if child.tag == "TabularSection":
                        collect(child, path + ".")

        collect(obj, "")
        return found

    @cache
    def predefined(kind, name):
        path = object_path(kind, name)[:-4] + "/Ext/Predefined.xml"
        return {e.text for e in xml(dump.path(path)).findall(".//Item/Name")}

    # Form paste keeps links that cannot be checked. Member paste requires a known target.
    keep_unknown = owner is None

    def exists(value):
        key_parts = value.split(".")
        if dump.external or len(key_parts) < 2 or not all(part.isidentifier() for part in key_parts):
            return keep_unknown
        kind, name, *parts = key_parts
        key = kind + "." + name
        try:
            if key not in declared():
                return False
            if keep_unknown and (parts == ["EmptyRef"] or kind in PREDEFINED and len(parts) == 1):
                return True
            if not parts or ".".join(parts) in children(key):
                return True
            return (kind in PREDEFINED and len(parts) == 2 and parts[0] in ("PredefinedItem", "Predefined", "PredefinedData")
                    and parts[1] in predefined(kind, name))
        except (OSError, ValueError, ParseError, IndexError):
            return keep_unknown

    return exists
