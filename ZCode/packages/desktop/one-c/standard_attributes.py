"""Standard attributes by object kind. 1C leaves the StandardAttributes node out while all of them have default values."""

from metadata import TYPE_NAMES

DEFAULTS = {
    "Catalog": ("Code", "Description", "Parent", "Owner", "IsFolder", "DeletionMark", "Ref", "Predefined",
                "PredefinedDataName"),
    "Document": ("Number", "Date", "DeletionMark", "Ref", "Posted"),
    "Enum": ("Ref", "Order"),
    "InformationRegister": ("Period", "Recorder", "LineNumber", "Active"),
    "AccumulationRegister": ("Period", "Recorder", "LineNumber", "Active", "RecordType"),
    "AccountingRegister": ("Period", "Recorder", "LineNumber", "Active"),
    "CalculationRegister": ("Recorder", "LineNumber", "Active"),
    "ChartOfCharacteristicTypes": ("Code", "Description", "Parent", "IsFolder", "ValueType", "DeletionMark", "Ref",
                                   "Predefined", "PredefinedDataName"),
    "ChartOfAccounts": ("Code", "Description", "Parent", "Order", "Type", "OffBalance", "DeletionMark", "Ref",
                        "Predefined", "PredefinedDataName"),
    "ChartOfCalculationTypes": ("Code", "Description", "DeletionMark", "Ref", "Predefined", "PredefinedDataName"),
    "ExchangePlan": ("Code", "Description", "DeletionMark", "Ref", "SentNo", "ReceivedNo", "ThisNode", "ExchangeDate"),
    "BusinessProcess": ("Number", "Date", "DeletionMark", "Ref", "Completed", "HeadTask", "Started"),
    "Task": ("Number", "Date", "Description", "DeletionMark", "Ref", "BusinessProcess", "RoutePoint", "Executed"),
    "DocumentJournal": ("Number", "Date", "Type", "Posted", "DeletionMark", "Ref"),
    "TabularSection": ("LineNumber",),
}
TYPES = {
    "Строка": ("Description", "PredefinedDataName", "DataVersion"),
    "Число": ("LineNumber", "PeriodAdjustment", "SentNo", "ReceivedNo"),
    "Дата": ("Date", "Period", "BegOfPeriod", "EndOfPeriod", "ExchangeDate"),
    "Булево": ("Posted", "DeletionMark", "IsFolder", "Predefined", "Active", "Executed", "OffBalance", "TurnoversOnly",
               "ThisNode", "Started", "Completed"),
    "ДокументСсылка": ("Recorder",),
    "ВидДвиженияНакопления": ("RecordType",),
    "ОписаниеТипов": ("ValueType",),
}
BY_KEY = {key: name for name, keys in TYPES.items() for key in keys}


def available(obj, key):
    """Whether the properties of the object leave this standard attribute in use."""
    props = obj.find("Properties")
    if obj.tag in ("Catalog", "ChartOfCharacteristicTypes"):
        if key in ("Parent", "IsFolder") and props.findtext("Hierarchical") != "true":
            return False
        if key == "IsFolder" and props.findtext("HierarchyType") == "HierarchyOfItems":
            return False
    if key == "Owner":
        return props.find("Owners/Item") is not None
    if obj.tag == "InformationRegister":
        if key == "Period":
            return props.findtext("InformationRegisterPeriodicity") != "Nonperiodical"
        if key in ("Recorder", "LineNumber", "Active"):
            return props.findtext("WriteMode") == "RecorderSubordinate"
    if key in ("Code", "Description", "Number", "LineNumber"):
        return props.findtext(key + "Length") != "0"
    return key != "RecordType" or props.findtext("RegisterType") != "Turnovers"


def defaults(obj):
    """Names which 1C shows for the object without StandardAttributes, in the order of the Designer."""
    return [key for key in DEFAULTS.get(obj.tag, ()) if available(obj, key)]


def data_type(obj, key):
    props = obj.find("Properties")
    if key in ("Ref", "Parent") and obj.tag != "DocumentJournal":
        return TYPE_NAMES.get(obj.tag + "Ref", obj.tag) + "." + props.findtext("Name", "")
    if key == "Owner":
        return ", ".join(TYPE_NAMES.get(item.text.partition(".")[0] + "Ref", "") + "." + item.text.partition(".")[2]
                         for item in props.findall("Owners/Item") if item.text)
    if key in ("Code", "Number"):
        return "Число" if props.findtext(key + "Type") == "Number" else "Строка"
    if key == "Order":
        return "Число" if obj.tag == "Enum" else "Строка"
    if key == "Ref":
        return "ДокументСсылка"
    return BY_KEY.get(key, "")
