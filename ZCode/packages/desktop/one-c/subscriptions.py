"""Source types and writable handler targets for Designer event subscriptions."""
from pathlib import Path
import re
from xml.etree import ElementTree as ET

from metadata import TYPE_NAMES, object_path, plural, xml
from module_slots import REGISTRY, SLOTS


_ORDER = """OnSetNewNumber OnSetNewCode OnCopy Filling BeforeWrite OnWrite BeforeDelete
Posting UndoPosting FillCheckProcessing GenerateFromDataHistoryVersionProcessing
ChoiceDataGetProcessing FormGetProcessing PresentationFieldsGetProcessing
PresentationGetProcessing AfterWriteDataHistoryVersionsProcessing""".split()
_PRIORITY = {alias: i for i, alias in enumerate(_ORDER)}
_NAMES = {
    "ConstantValueManager": "КонстантаМенеджерЗначения",
    "RecalculationRecordSet": "ПерерасчетНаборЗаписей",
    "SequenceRecordSet": "ПоследовательностьНаборЗаписей",
}


def source_types():
    from creation import KINDS

    types = {}
    for kind, slots in SLOTS.items():
        for slot in slots:
            events = REGISTRY.get((plural(kind), slot + ".bsl"))
            if not events:
                continue
            suffix = slot.removesuffix("Module")
            key = kind + suffix
            label = _NAMES.get(key) or TYPE_NAMES.get(key)
            if not label:
                base = "".join(word.capitalize() for word in KINDS[kind].replace("-", " ").split())
                label = base.replace("ё", "е") + "Менеджер"
            types[key] = dict(kind=kind, label=label, generic=suffix in ("Object", "ValueManager", "RecordSet"),
                              events=sorted(events, key=lambda e: _PRIORITY.get(e["alias"], len(_ORDER))))
    return types


def source_tag(value):
    if not re.fullmatch(r"cfg:\w+(?:\.\w+){0,2}", value):
        return None
    return "TypeSet" if "." not in value or value.startswith("cfg:DefinedType.") else "Type"


def execution(dump, rel):
    """Where a common module runs. A partial export may lack its description."""
    try:
        module = xml(dump.path(rel)).find("CommonModule/Properties")
        return {key: module is not None and module.findtext(field) in ("true", "1")
                for key, field in (("client", "ClientManagedApplication"), ("serverCall", "ServerCall"))}
    except (OSError, ET.ParseError):
        return {}


def modules(dump, rel, *, writable=True):
    """Both the picker and confirmation check the current descriptor and support."""
    if dump.external:
        return []
    support = dump.support
    if writable and (support.locked or support.error):
        return []
    single = Path(rel).parent.name == plural("CommonModule")
    config = xml(dump.path("Configuration.xml"))[0]
    result = []
    for entry in config.findall("ChildObjects/CommonModule"):
        name = (entry.text or "").strip()
        if not name.isidentifier():
            continue
        indexed = support.names.get("CommonModule." + name)
        if writable and indexed and not support.mode(indexed):
            continue
        descriptor = object_path("CommonModule", name)
        if single and descriptor != rel:
            continue
        try:
            path = dump.path(descriptor)
            if path != dump.root / descriptor:
                continue
            obj = xml(path)[0]
            # 客户端可调用并不代表模块在服务器上运行，必须读取 Server 本身。
            uid = obj.get("uuid", "").lower()
            if (obj.tag != "CommonModule" or obj.findtext("Properties/Name") != name
                    or obj.findtext("Properties/Server") not in ("true", "1")
                    or (writable and ((support.rules and not uid) or not support.mode(uid)))):
                continue
            module = descriptor[:-4] + "/Ext/Module.bsl"
            file = dump.path(module)
            if file != dump.root / module or (file.exists() and (not file.is_file() or file.stat().st_nlink != 1)):
                continue
            result.append(dict(name=name, path=descriptor))
        except (OSError, ValueError, IndexError, ET.ParseError):
            # Partial exports may list objects whose descriptors are unavailable.
            continue
    return result
