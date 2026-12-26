"""Selectable FilterCriterion fields from registered, persistent object descriptors."""
from language import tr
from functools import lru_cache

from data_types import REFS, description, read_types
from metadata import LABELS, object_path, type_summary, xml
from xml_schema import SECTIONS

OWNERS = SECTIONS - {"Report", "DataProcessor"}
SETS = {"DefinedType": "DefinedType", "ChartOfCharacteristicTypes": "Characteristic"}


def key(entry):
    kind = entry["type"]
    if kind == "string":
        return kind, entry.get("length", 10)
    if kind == "decimal":
        fraction = entry.get("fraction", 2)
        return kind, entry.get("digits", 15) - fraction, fraction, entry.get("sign", "Any")
    if kind == "dateTime":
        return kind, entry.get("fractions", "DateTime")
    return kind + ("." + entry["reference"] if entry.get("reference") else "")


def keys(element):
    field = element.find("Properties/Type")
    return tuple(map(key, read_types(field) or ())) if field is not None else ()


def compatible(criterion, field):
    # 1С проверяет вместимость каждого квалифицированного типа, включая целую часть числа.
    if criterion[0] != field[0]:
        return False
    if field[0] == "string":
        return criterion[1] == 0 or criterion[1] >= field[1]
    if field[0] == "decimal":
        return (criterion[1] >= field[1] and criterion[2] >= field[2]
                and (criterion[3] == "Any" or criterion[3] == field[3]))
    return criterion[1] == "DateTime" or criterion[1] == field[1]


@lru_cache(maxsize=8192)
def descriptor(path, kind, name, stamp):
    # 仅缓存与文件版本绑定的字段信息，不持有整棵 XML 树或跨文件的推导结果。
    owner = xml(path)[0]
    if owner.tag != kind or owner.findtext("Properties/Name") != name:
        raise ValueError(tr("Описание объекта не соответствует конфигурации: {name}", {'name': name}))
    fields = []

    def collect(parent, prefix):
        for item in parent.findall("ChildObjects/Attribute"):
            props = item.find("Properties")
            field = item.findtext("Properties/Name")
            if field and props is not None:
                fields.append((prefix + ".Attribute." + field, keys(item), type_summary(props)))

    if kind in OWNERS:
        collect(owner, kind + "." + name)
        for section in owner.findall("ChildObjects/TabularSection"):
            table = section.findtext("Properties/Name")
            if table:
                collect(section, kind + "." + name + ".TabularSection." + table)
    return keys(owner), tuple(fields)


def candidates(dump, cfg, types, refs=None):
    """For validation only read the selected owners and type definitions."""
    if not types:
        return []
    description({"types": types}, cfg)
    request = tuple(map(key, types))
    wanted = None if refs is None else {tuple(ref.split(".")[:2]) for ref in refs}
    definitions = {}
    sources = []
    for item in cfg.findall("ChildObjects/*"):
        kind, name = item.tag, item.text
        include = kind in OWNERS and (wanted is None or (kind, name) in wanted)
        if kind not in SETS and not include:
            continue
        path = dump.path(object_path(kind, name))
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        values, fields = descriptor(path, kind, name, (stat.st_mtime_ns, stat.st_size, stat.st_ino))
        if kind in SETS:
            definitions[SETS[kind] + "." + name] = values
        if include:
            sources.append((kind, fields))

    @lru_cache(None)
    def expand(values):
        seen, pending = set(), list(values)
        while pending:
            value = pending.pop()
            if value in seen:
                continue
            seen.add(value)
            pending.extend(definitions.get(value, ()))
        return seen - definitions.keys()

    def covers(left, right):
        for value in right:
            if not isinstance(value, str):
                continue
            group = value.partition(".")[0]
            if group in REFS and ("AnyIBRef" in left or group in left):
                return True
        return False

    selected = expand(request)
    qualified = [v for v in selected if isinstance(v, tuple)]

    @lru_cache(None)
    def matches(values):
        allowed = expand(values)
        if ("string", 0) in allowed or "ValueStorage" in allowed:
            return False
        return (not selected.isdisjoint(allowed) or covers(selected, allowed) or covers(allowed, selected)
                or any(compatible(c, f) for f in allowed if isinstance(f, tuple) for c in qualified))

    return [dict(ref=ref, group=LABELS[kind], type=label)
            for kind, fields in sources for ref, values, label in fields
            if (refs is None or ref in refs) and matches(values)]


def validate(dump, cfg, owner, refs):
    if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
        raise ValueError(tr("Укажите список реквизитов критерия отбора"))
    if not refs:
        return
    selected = set(refs)
    types = read_types(owner.find("Properties/Type"))
    allowed = candidates(dump, cfg, types, selected)
    missing = selected - {row["ref"] for row in allowed}
    if missing:
        raise ValueError(tr("Реквизит не найден или не подходит по типу: {min}", {'min': (min(missing))}))
