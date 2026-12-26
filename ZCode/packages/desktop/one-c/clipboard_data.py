"""Signed clipboard data and metadata links for the current editor session."""
from language import tr
import hmac
import json
import secrets
from functools import cache
from xml.etree.ElementTree import ParseError

from metadata import PREDEFINED, object_path, xml
from standard_attributes import defaults

_KEY = secrets.token_bytes(32)


def _signature(kind, payload):
    return hmac.digest(_KEY, (kind + ":" + payload).encode(), "sha256").hex()


def form_id(dump, rel):
    return _signature("origin", str(dump.root / rel))


def pack(kind, data):
    payload = json.dumps(data, ensure_ascii=False)
    return _signature(kind, payload) + payload


def unpack(kind, value):
    if not isinstance(value, str) or not hmac.compare_digest(value[:64].encode(), _signature(kind, value[64:]).encode()):
        raise ValueError(tr("Данные буфера изменились. Скопируйте элементы заново."))
    return json.loads(value[64:])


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
