"""1C module paths relative to Ext. Empty modules may be omitted by Designer."""
from language import tr
from pathlib import Path

ROOT_MODULES = {f"Ext/{slot}.bsl": slot for slot in (
    "OrdinaryApplicationModule", "ManagedApplicationModule", "SessionModule", "ExternalConnectionModule",
)}
PAIRS = ("ObjectModule", "ManagerModule")
SLOTS = {
    **dict.fromkeys(("Catalog", "Document", "Report", "DataProcessor", "BusinessProcess", "Task",
                     "ExchangePlan", "ChartOfAccounts", "ChartOfCharacteristicTypes", "ChartOfCalculationTypes"), PAIRS),
    **dict.fromkeys(("InformationRegister", "AccumulationRegister", "CalculationRegister", "AccountingRegister"),
                    ("RecordSetModule", "ManagerModule")),
    **dict.fromkeys(("Enum", "DocumentJournal", "FilterCriterion", "SettingsStorage"), ("ManagerModule",)),
    **dict.fromkeys(("HTTPService", "WebService", "CommonModule", "Bot", "IntegrationService", "WebSocketClient"), ("Module",)),
    "Constant": ("ValueManagerModule", "ManagerModule"),
    "Sequence": ("RecordSetModule",),
    "Recalculation": ("RecordSetModule",),
    "CommonCommand": ("CommandModule",),
    "Command": ("CommandModule",),
    "CommonForm": ("Form/Module",),
    "Form": ("Form/Module",),
}


def module_owner(dump, rel):
    """Resolve a module only under a registered owner, including inline commands."""
    from creation import owner_chain
    from metadata import existing_name, xml, plural

    if rel in ROOT_MODULES and not dump.external:
        base = "Configuration.xml"
        descriptor = dump.path(base)
        if descriptor == dump.root / base and dump.path(rel) == dump.root / rel:
            config = xml(descriptor).find("Configuration")
            if config is not None:
                return base, config, None
        raise ValueError(tr("Неверный владелец модуля"))

    parts = Path(rel).parts
    if len(parts) < 4 or rel != Path(rel).as_posix() or not rel.endswith(".bsl"):
        raise ValueError(tr("Недопустимый путь модуля"))
    depth = 3 if parts[-3:] == ("Ext","Form","Module.bsl") else 2
    if dump.external and (depth != 3 or len(parts) != 6 or parts[1] != "Forms"
                          or not dump.path(rel.removesuffix("/Module.bsl") + ".xml").is_file()):
        raise ValueError(tr("Недопустимый путь модуля"))
    if parts[-depth] != "Ext":
        raise ValueError(tr("Ожидается модуль в Ext"))
    owner = parts[:-depth]
    stem = "/".join(parts[1-depth:])[:-4]
    inline = len(owner) >= 4 and owner[-2] == "Commands"
    base = "/".join(owner[:-2] if inline else owner) + ".xml"
    owner_chain(dump, base)
    descriptor = dump.path(base)
    obj = xml(descriptor)[0]
    if descriptor != dump.root / base or plural(obj.tag) != Path(base).parent.name or obj.findtext("Properties/Name") != descriptor.stem:
        raise ValueError(tr("Неверный владелец модуля"))
    kind = obj.tag
    name = None
    if inline:
        name = existing_name(owner[-1])
        if not any(c.findtext("Properties/Name") == name for c in obj.findall("ChildObjects/Command")):
            raise ValueError(tr("Команда отсутствует"))
        kind = "Command"
    if stem not in SLOTS.get(kind, ()) or dump.path(rel) != dump.root / rel:
        raise ValueError(tr("У этого объекта нет такого модуля"))
    return base, obj, name


def missing(dump, rel):
    _, obj, _ = module_owner(dump, rel)
    return "missing:" + str(obj.get("uuid"))


# The installed 1C 8.3.27.2214 syntax assistant supplies module types, RU/EN names and parameters.
def _registry():
    import json
    from metadata import plural
    source = json.loads(Path(__file__).with_name("module_signatures.json").read_text(encoding="utf8"))
    events = [dict(name=name, args=args, alias=alias) for name, args, alias in source["signatures"]]
    methods = {owner: frozenset(name.casefold() for pair in pairs for name in pair.split())
               for owner, pairs in source["methods"].items()}
    result, slots = {}, {}
    for kind, modules in SLOTS.items():
        for stem in modules:
            owner = kind + stem.removesuffix("Module")
            key = plural(kind), stem + ".bsl"
            result[key] = [events[i] for i in source["owners"].get(owner, ())]
            if owner in methods:
                slots[key] = methods[owner]
    return result, methods, slots


REGISTRY, METHODS, SLOT_METHODS = _registry()
FORM_METHODS = METHODS["ClientApplicationForm"]


def builtin_methods(rel, dump=None):
    from metadata import external_object
    parts = Path(rel).parts
    if len(parts) >= 5 and parts[-5] in ("Forms", "CommonForms") and parts[-3:] == ("Ext", "Form", "Module.bsl"):
        return FORM_METHODS
    if len(parts) >= 4 and parts[-2] == "Ext":
        names = SLOT_METHODS.get((parts[-4], parts[-1]), ())
        if names is METHODS["ChartOfCharacteristicTypesObject"]:
            from creation import compatibility_at_least
            # 1C 在 8.3.10 接受这两个名称，在 8.3.17、8.3.27 和 8.5.1 拒绝。
            # 更早的模式和中间版本未经验证，模式不明时也不报错。
            try:
                reserved = dump is not None and compatibility_at_least(dump, (8, 3, 17))
            except (ValueError, OSError, SyntaxError):
                reserved = False
            if not reserved:
                return names - {"полноенаименование", "fulldescr"}
        return names
    if dump and dump.external and parts == (Path(dump.external).stem, "Ext", "ObjectModule.bsl"):
        try:
            return METHODS[external_object(dump.path(dump.external)).tag]
        except (ValueError, OSError, SyntaxError):
            return ()
    return ()


def events(rel):
    parts=Path(rel).parts
    if len(parts)<4 or parts[-2]!="Ext":
        return []
    return REGISTRY.get((parts[-4],parts[-1]), [])


def filter_diagnostics(rel, text, items, dump):
    import re
    from metadata import xml
    if Path(rel).parts[-4:-3]==("CommonModules",):
        # 1C allows ThisObject in a common module, BSL Analyzer 0.4.10 does not know it there.
        items=[d for d in items if d.get("code")!="UnresolvedName"
               or not re.search("'(?:ЭтотОбъект|ThisObject)'",d.get("message",""),re.I)]
    if not any(d.get("code")=="UnusedLocalMethod" for d in items):
        return items
    callbacks={name.casefold():len(row["args"].split(",")) if row["args"] else 0
               for row in events(rel) for name in (row["name"],row["alias"])}
    if Path(rel).parts[-3:]==("Ext","Form","Module.bsl"):
        form=Path(rel).parent.with_suffix(".xml")
        try:
            root=xml(dump.path(form.as_posix()))
            for tag in ("Events/Event","Commands/Command/Action"):
                for event in root.findall(".//"+tag):
                    if event.text:
                        callbacks[event.text.strip().casefold()]=None
        except (ValueError,OSError,SyntaxError):
            pass
    if not callbacks:
        return items
    lines=text.splitlines()
    def is_callback(item):
        if item.get("code")!="UnusedLocalMethod":
            return False
        n=item["range"]["start"]["line"]
        declaration=" ".join(line.split("//",1)[0] for line in lines[n:n+20])
        match=re.match(r"\s*(?:Процедура|Procedure)\s+(\w+)\s*\(([^()]*)\)",declaration,re.I)
        if not match or match[1].casefold() not in callbacks:
            return False
        count=callbacks[match[1].casefold()]
        return count is None or count==(len(match[2].split(",")) if match[2].strip() else 0)
    return [item for item in items if not is_callback(item)]

