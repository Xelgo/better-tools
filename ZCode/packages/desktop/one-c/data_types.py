"""Data types shared by metadata descriptors and managed form attributes."""

from language import tr
import json
import re
from pathlib import Path
from xml.sax.saxutils import escape

PRIMITIVES = {
    "decimal": "xs:decimal", "string": "xs:string", "dateTime": "xs:dateTime",
    "boolean": "xs:boolean", "ValueStorage": "v8:ValueStorage", "UUID": "v8:UUID",
}
GROUPS = {kind + "Ref": kind for kind in (
    "Catalog", "Document", "Enum", "ChartOfCharacteristicTypes", "ChartOfAccounts",
    "ChartOfCalculationTypes", "BusinessProcess",
)}
GROUPS.update(BusinessProcessRoutePointRef="BusinessProcess", TaskRef="Task", ExchangePlanRef="ExchangePlan",
              Characteristic="ChartOfCharacteristicTypes", DefinedType="DefinedType")
REFS = {key: owner for key, owner in GROUPS.items() if key.endswith("Ref")}
FORM_GROUPS = {kind + "Object": kind for kind in (
    "Catalog", "Document", "ChartOfCharacteristicTypes", "ChartOfAccounts", "ChartOfCalculationTypes",
    "Report", "DataProcessor", "BusinessProcess", "Task", "ExchangePlan",
)}
FORM_GROUPS.update(InformationRegisterRecordSet="InformationRegister",
                   InformationRegisterRecordManager="InformationRegister",
                   AccumulationRegisterRecordSet="AccumulationRegister",
                   AccountingRegisterRecordSet="AccountingRegister", CalculationRegisterRecordSet="CalculationRegister")
ALL_GROUPS = {**GROUPS, **FORM_GROUPS}

# Offline platform type names for 8.3.27 and QNames exported by Designer.
_catalog = json.loads(Path(__file__).with_name("form_types.json").read_text(encoding="utf8"))
NAMESPACES = _catalog["namespaces"]
FORM_NAMES = {q.split(":")[1]: label for q, label in _catalog["types"].items()}
ENUM_NAMES = {q.split(":")[1]: label for q, label in _catalog["enumerations"].items()}
FORM_VALUES = {q.split(":")[1]: q for q in (*_catalog["types"], *_catalog["enumerations"])}
FORM_VALUES["GenericReportObject"] = FORM_VALUES.pop("ReportObject")
DATES = ("Date", "Time", "DateTime")
QUALIFIERS = {
    "decimal": ("NumberQualifiers", {"digits": ("Digits", 15), "fraction": ("FractionDigits", 2),
                                     "sign": ("AllowedSign", "Any")}),
    "string": ("StringQualifiers", {"length": ("Length", 10), "allowedLength": ("AllowedLength", "Variable")}),
    "dateTime": ("DateQualifiers", {"fractions": ("DateFractions", "DateTime")}),
}


class MissingTypeReference(ValueError):
    def __init__(self, kind, name):
        super().__init__(tr("Выберите существующий объект для ссылки"))
        self.fqn = f"{kind}.{name}"


def read_types(field, form=False):
    """Return None for a description the editor cannot round-trip safely."""
    result = []
    for child in field:
        if child.tag in ("NumberQualifiers", "StringQualifiers", "DateQualifiers"):
            continue
        raw = (child.text or "").strip()
        prefix, _, key = raw.partition(":")
        kind, dot, name = key.partition(".")
        if not dot and PRIMITIVES.get(kind) == raw:
            expected = "Type"
        elif form and not dot and raw == "cfg:ReportObject":
            kind, expected = "GenericReportObject", "Type"
        elif form and not dot and kind in FORM_VALUES and (
                raw == FORM_VALUES[kind] or re.fullmatch(r"d\d+p\d+", prefix)):
            # 平台会在具体的 Type 上为图表、分析枚举等分配临时命名空间前缀。
            expected = "Type"
        elif prefix == "cfg" and dot and name and kind in (ALL_GROUPS if form else GROUPS):
            expected = "TypeSet" if kind in ("Characteristic", "DefinedType") else "Type"
        elif prefix == "cfg" and not dot and (kind in REFS or kind == "AnyIBRef"):
            expected = "TypeSet"
        else:
            return None
        if child.tag != expected:
            return None
        entry = dict(type=kind)
        if dot:
            entry["reference"] = name
        if kind in QUALIFIERS:
            section, fields = QUALIFIERS[kind]
            for key, (tag, default) in fields.items():
                value = field.findtext(section + "/" + tag, str(default))
                if isinstance(default, int):
                    if not value.isdecimal() or len(value) > 4:
                        return None
                    value = int(value)
                entry[key] = value
        result.append(entry)
    return result


TYPE_MODES = ("Check", "Extend", "Notify")


def adopted_types(owner, field):
    """Read ordinary and per-component control modes of a borrowed Type."""
    state = next((s.findtext("State") for s in owner.findall("InternalInfo/PropertyState")
                  if s.findtext("Property") == "Type"), "Check")
    extended = field.get("{http://www.w3.org/2001/XMLSchema-instance}type") == "xr:ExtendedProperty"
    if not extended:
        if state not in ("Check", "Notify"):
            return None
        items = read_types(field)
        return [dict(item, mode=state) for item in items] if items is not None else None
    result = []
    seen = set()
    for part in field:
        mode = part.tag.removesuffix("Value")
        items = read_types(part)
        if mode not in TYPE_MODES or items is None:
            return None
        for item in items:
            key = (item["type"], item.get("reference"))
            if key in seen:
                return None
            seen.add(key)
            result.append(dict(item, mode=mode))
    return result


def adopted_description(spec, original, cfg, numeric, dump=None):
    if original is None:
        raise ValueError(tr("Неподдерживаемое описание типа заимствованного реквизита"))
    entries = spec.get("types")
    if not isinstance(entries, list) or not entries or "type" in spec:
        raise ValueError(tr("Выберите типы и режимы заимствованного реквизита"))
    if numeric and len(entries) != 1:
        raise ValueError(tr("Для этого ресурса требуется число"))
    prior = {(t["type"], t.get("reference")): t["mode"] for t in original}
    groups = {mode: [] for mode in TYPE_MODES}
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("type"), str) or not isinstance(entry.get("reference", ""), str):
            raise ValueError(tr("Некорректный тип заимствованного реквизита"))
        item = entry.copy()
        key = item["type"], item.get("reference")
        mode = item.pop("mode", prior.get(key, "Extend"))
        if mode not in TYPE_MODES or key in seen:
            raise ValueError(tr("Неизвестный режим или повторение типа заимствованного реквизита"))
        seen.add(key)
        groups[mode].append(item)
    if len(groups["Check"]) == len(entries) or len(groups["Notify"]) == len(entries):
        state = "Notify" if groups["Notify"] else "Check"
        return description({"types": groups[state]}, cfg, numeric, dump=dump), state
    parts = []
    for mode, items in groups.items():
        if items:
            body = description({"types": items}, cfg, numeric, dump=dump).removeprefix("<Type>").removesuffix("</Type>")
            parts.append(f'<xr:{mode}Value xsi:type="v8:TypeDescription">{body}</xr:{mode}Value>')
    return '<Type xsi:type="xr:ExtendedProperty">' + "".join(parts) + "</Type>", "MultiState"


def form_object(types):
    if types and len(types) == 1:
        kind = types[0]["type"]
        if kind in FORM_GROUPS and kind.endswith(("Object", "RecordManager")):
            return FORM_GROUPS[kind], types[0]["reference"]


def attribute_source(attr):
    field = attr.find("Type")
    if field is None:
        return None
    # Внешний объект доступен только в собственных формах, поэтому его нет в списках выбора типа.
    external = len(field) == 1 and re.fullmatch(
        r"cfg:(External(?:DataProcessor|Report))Object\.(\w+)", (field[0].text or "").strip())
    return external.groups() if external else form_object(read_types(field, form=True))


def numeric_defined_type(dump, name):
    from metadata import object_path, xml

    if dump is None:
        return False
    try:
        obj = xml(dump.path(object_path("DefinedType", name)))[0]
    except FileNotFoundError:
        return False
    field = obj.find("Properties/Type")
    types = read_types(field) if field is not None else None
    return (obj.tag == "DefinedType" and obj.findtext("Properties/Name") == name
            and bool(types) and len(types) == 1 and types[0]["type"] == "decimal")


def description(spec, cfg, numeric=False, *, form=False, dump=None):
    """Keep the single-type command used by existing integrations."""
    if "types" in spec:
        entries = spec["types"]
        if not isinstance(entries, list) or not entries or "type" in spec:
            raise ValueError(tr("Выберите тип данных"))
    else:
        kind = spec.get("type", "decimal" if numeric else "string")
        entry = {key: spec[key] for key in ("length", "digits", "fraction", "reference", "sign", "allowedLength")
                 if key in spec and (key != "reference" or spec[key])}
        if kind in DATES:
            entry["fractions"], kind = kind, "dateTime"
        entry["type"] = kind
        if kind == "string":
            entry.setdefault("length", 50)
        if not form:
            allowed = QUALIFIERS.get(kind, ("", {}))[1] if isinstance(kind, str) else {}
            entry = {k: v for k, v in entry.items() if k in ("type", "reference") or k in allowed}
        entries = [entry]

    simple, sets, qualifiers, seen = [], [], {}, set()
    groups = ALL_GROUPS if form else GROUPS
    known = None
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("type"), str):
            raise ValueError(tr("Неизвестный тип данных"))
        kind = entry["type"]
        if numeric and (len(entries) != 1 or kind not in ("decimal", "DefinedType")):
            raise ValueError(tr("Для этого ресурса требуется число"))
        name = entry.get("reference", "")
        if not isinstance(name, str) or (kind, name) in seen:
            raise ValueError(tr("Неверная ссылка или повторяющийся тип"))
        seen.add((kind, name))
        section, fields = QUALIFIERS.get(kind, ("", {}))
        if entry.keys() - {"type", "reference"} - fields.keys() or (name and kind not in groups):
            raise ValueError(tr("Квалификаторы не соответствуют типу реквизита"))
        if kind in PRIMITIVES:
            simple.append(PRIMITIVES[kind])
        elif form and kind in FORM_VALUES:
            simple.append(FORM_VALUES[kind])
        elif kind in groups and name:
            if known is None:
                known = {(obj.tag, obj.text) for obj in cfg.findall("ChildObjects/*")} if cfg is not None else set()
            if not name.isidentifier():
                raise ValueError(tr("Выберите существующий объект для ссылки"))
            if (groups[kind], name) not in known:
                raise MissingTypeReference(groups[kind], name)
            if numeric and not numeric_defined_type(dump, name):
                raise ValueError(tr("Выберите определяемый тип, который содержит только число"))
            target = sets if kind in ("DefinedType", "Characteristic") else simple
            target.append(f"cfg:{kind}.{name}")
        elif kind in REFS or kind == "AnyIBRef":
            sets.append("cfg:" + kind)
        else:
            raise ValueError(tr("Неизвестный тип данных"))
        if not fields:
            continue
        values = {key: entry.get(key, default) for key, (_, default) in fields.items()}
        if kind == "string":
            length = values["length"]
            if (values["allowedLength"] not in ("Fixed", "Variable") or type(length) != int
                    or not (1 if values["allowedLength"] == "Fixed" else 0) <= length <= 1024):
                raise ValueError(tr("Укажите длину строки от 1 до 1024 или выберите неограниченную длину"))
        elif kind == "decimal":
            digits, fraction = values["digits"], values["fraction"]
            if (type(digits) != int or type(fraction) != int or not 1 <= digits <= 38
                    or not 0 <= fraction <= digits or values["sign"] not in ("Any", "Nonnegative")):
                raise ValueError(tr("Длина числа должна быть от 1 до 38, точность — от 0 до длины числа"))
        elif values["fractions"] not in DATES:
            raise ValueError(tr("Выберите состав даты"))
        parts = "".join(f"<v8:{tag}>{values[key]}</v8:{tag}>" for key, (tag, _) in fields.items())
        qualifiers[kind] = f"<v8:{section}>{parts}</v8:{section}>"
    body = "".join(f"<v8:Type>{escape(v)}</v8:Type>" for v in simple)
    body += "".join(f"<v8:TypeSet>{escape(v)}</v8:TypeSet>" for v in sets)
    body += "".join(qualifiers.get(k, "") for k in QUALIFIERS)
    namespaces = ""
    if form:
        prefixes = {"v8", *(v.split(":")[0] for v in simple + sets)}
        namespaces = "".join(f' xmlns:{p}="{NAMESPACES[p]}"' for p in sorted(prefixes))
    return f"<Type{namespaces}>{body}</Type>"
