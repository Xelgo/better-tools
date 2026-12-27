"""Designer XML mappings. Creation seeds are explicit, omission defaults are sparse."""

import json
import re
from language import tr
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

from metadata_defaults import INPUT_ATTRIBUTES, initial_values
from xml_profiles import VERSIONS

SECTIONS = {
    "Catalog",
    "Document",
    "Task",
    "BusinessProcess",
    "ExchangePlan",
    "Report",
    "DataProcessor",
    "ChartOfAccounts",
    "ChartOfCharacteristicTypes",
    "ChartOfCalculationTypes",
}
REGISTERS = {"InformationRegister", "AccumulationRegister", "AccountingRegister", "CalculationRegister"}
_LOCALIZED = {
    "Synonym",
    "Title",
    "ToolTip",
    "InputHint",
    "Format",
    "EditFormat",
    "Explanation",
    "ObjectPresentation",
    "ListPresentation",
    "ExtendedObjectPresentation",
    "ExtendedListPresentation",
    "RecordPresentation",
    "ExtendedRecordPresentation",
    "ExtendedPresentation",
}
_SWITCHES = {
    "Visible",
    "Enabled",
    "ReadOnly",
    "ShowTitle",
    "Wrap",
    "MultiLine",
    "MarkNegatives",
    "ExtendedEdit",
    "HorizontalStretch",
    "VerticalStretch",
    "AutoMaxWidth",
    "AutoMaxHeight",
    "UseStandardCommands",
    "FoldersOnTop",
    "IncludeHelpInContents",
}
_OBJECT_FLAGS = {
    "CheckUnique",
    "Autonumbering",
    "UpdateDataHistoryImmediatelyAfterWrite",
    "ExecuteAfterWriteDataHistoryVersionProcessing",
    "QuickChoice",
    "Hierarchical",
    "LimitLevelCount",
    "PostInPrivilegedMode",
    "UnpostInPrivilegedMode",
    "Server",
    "ServerCall",
    "Global",
    "ClientManagedApplication",
    "ClientOrdinaryApplication",
    "Privileged",
    "ExternalConnection",
    "MainFilterOnPeriod",
    "Master",
    "MainFilter",
    "DenyIncompleteValues",
    "PasswordMode",
    "UseInTotals",
    "EnableTotalsSplitting",
    "EnableTotalsSliceFirst",
    "EnableTotalsSliceLast",
    "FillFromFillingValue",
    "Correspondence",
    "Use",
    "Predefined",
    "PrivilegedGetMode",
    "Switchable",
    "AutoConnect",
    "UseOSProxy",
    "UseOSAuthentication",
    "ModifiesData",
    "AutoOrderByCode",
    "BaseDimension",
    "Balance",
    "CreateTaskInPrivilegedMode",
    "ActionPeriodUse",
    "IncludeConfigurationExtensions",
    "DistributedInfoBase",
    "AllowNull",
}
_OBJECT_LIMITS = {
    "NumberLength": 634,
    "CodeLength": 634,
    "DescriptionLength": 634,
    "LineNumberLength": 9,
    "LevelCount": 99,
}
# В файловой базе 8.5.1 длину строки ограничивает и размер ключа индекса.
_LENGTH_LIMITS = {
    ("Catalog", "CodeLength"): 50,
    ("Document", "NumberLength"): 50,
    ("DocumentNumerator", "NumberLength"): 4294967295,
    ("ChartOfCalculationTypes", "CodeLength"): 40,
    ("ChartOfAccounts", "CodeLength"): 628,
    ("ChartOfAccounts", "DescriptionLength"): 628,
    ("Task", "DescriptionLength"): 633,
}
_OBJECT_CHOICES = {
    "DependenceOnCalculationTypes": "DontUse OnRegistrationPeriod OnActionPeriod",
    "FillChecking": "DontCheck ShowError",
    "Indexing": "DontIndex Index IndexWithAdditionalOrder",
    "WriteMode": "Independent RecorderSubordinate",
    "RegisterType": "Balance Turnovers",
    "InformationRegisterPeriodicity": "Nonperiodical Second Day Month Quarter Year RecorderPosition",
    "HierarchyType": "HierarchyFoldersAndItems HierarchyOfItems",
    "ChoiceFoldersAndItems": "Items Folders FoldersAndItems",
    "SubordinationUse": "ToItems ToFolders ToFoldersAndItems",
    "PredefinedDataUpdate": "Auto AutoUpdate DontAutoUpdate",
    "ChoiceMode": "BothWays FromForm QuickChoice",
    "SearchStringModeOnInputByString": "Begin AnyPart",
    "ChoiceDataGetModeOnInputByString": "Directly Background",
    "ParameterUseMode": "Single Multiple",
    "EditType": "InDialog InList",
    "NumberType": "String Number",
    "CodeType": "String Number",
    "NumberAllowedLength": "Variable Fixed",
    "CodeAllowedLength": "Variable Fixed",
    "NumberPeriodicity": "Nonperiodical Year Quarter Month Day",
    "DefaultPresentation": "AsDescription AsCode",
    "TableDataType": "NonobjectData ObjectData",
    "DataLockControlMode": "Automatic Managed",
    "FullTextSearch": "Use DontUse",
    "DataHistory": "Use DontUse",
    "CreateOnInput": "Use DontUse",
    "ChoiceHistoryOnInput": "Auto Use DontUse",
    "FullTextSearchOnInputByString": "Use DontUse",
    "Posting": "Allow Deny",
    "RealTimePosting": "Allow Deny",
    "RegisterRecordsWritingOnPost": "WriteSelected WriteModified",
    "RegisterRecordsDeletion": "AutoDeleteOnUnpost AutoDelete AutoDeleteOff",
    "SequenceFilling": "AutoFill AutoFillOff",
}


@dataclass(frozen=True, slots=True)
class Field:
    kind: str = "readonly"
    initial: str | None = None
    default: str | None = None
    choices: dict | None = None
    limit: int | None = None
    label: str | None = None
    localized: bool = False
    formatted: bool = False
    font: bool = False
    pattern: str | None = None

    def editor(self, value):
        if self.pattern and not re.fullmatch(self.pattern, value):
            return "readonly"
        if self.kind == "choice" and value not in self.choices:
            return "readonly"
        if self.kind == "bool" and value not in ("true", "false"):
            return "readonly"
        if self.kind == "number" and not value.isdecimal() and value != self.default:
            return "readonly"
        return self.kind

    def render(self, key, content):
        attr = ' formatted="false"' if self.formatted else ""
        return f"<{key}{attr}>{content}</{key}>" if content else f"<{key}{attr}/>"


# Only simple reference collections can be rewritten as one item per line.
COLLECTIONS = {
    ("DocumentJournal", "RegisteredDocuments"): ("Item", "Document.Имя"),
    ("Column", "References"): ("Item", "Document.Имя.Attribute.Реквизит"),
    ("Table", "KeyFields"): ("Field", "ExternalDataSource.Источник.Table.Таблица.Field.Поле"),
    ("ChartOfCalculationTypes", "BaseCalculationTypes"): ("Item", "ChartOfCalculationTypes.Имя"),
    ("Sequence", "Documents"): ("Item", "Document.Имя"),
    ("FunctionalOptionsParameter", "Use"): ("Item", "InformationRegister.Имя.Dimension.Имя"),
}


HTTP_SESSIONS = {"AutoUse": "Использовать автоматически", "Use": "Использовать", "DontUse": "Не использовать"}
HTTP_METHODS = {verb: verb for verb in (
    "GET POST PUT PATCH DELETE HEAD OPTIONS TRACE CONNECT MERGE PROPFIND PROPPATCH MOVE COPY LOCK UNLOCK MKCOL"
).split()} | {"Any": "Любой"}


def metadata_field(kind, key, initial=None):
    if kind == "Catalog" and key == "CodeSeries":
        return Field("choice", initial, choices=dict.fromkeys(("WholeCatalog", "WithinSubordination", "WithinOwnerSubordination")))
    if key == "Use" and kind in ("Attribute", "TabularSection"):
        return Field("choice", initial, choices=dict.fromkeys(("ForItem", "ForFolder", "ForFolderAndItem")))
    if (key in ("QuickChoice", "CreateOnInput") and kind in {
        "Attribute", "Resource", "Dimension", "Constant", "CommonAttribute", "Field",
        "AddressingAttribute", "AccountingFlag", "ExtDimensionAccountingFlag",
    }) or (kind == "Table" and key == "CreateOnInput"):
        return Field("choice", initial, choices=dict.fromkeys(("Auto", "Use", "DontUse")))
    if key == "Mask":
        return Field("text", initial)
    if kind == "ScheduledJob":
        if key == "Description":
            return Field("text", initial)
        if key in ("RestartCountOnFailure", "RestartIntervalOnFailure"):
            return Field("number", initial, limit=2147483647)
    if kind == "WebService" and key == "DescriptorFileName":
        return Field("text", initial)
    if kind == "Parameter" and key == "TransferDirection":
        return Field("choice", initial, choices={"In": "Входной", "Out": "Выходной", "InOut": "Входной и выходной"})
    if (kind in ("Operation", "Parameter") and key == "Nillable") or (kind == "Operation" and key == "Transactioned"):
        return Field("bool", initial)
    if kind in ("HTTPService", "WebService") and key == "ReuseSessions":
        return Field("choice", initial, choices=HTTP_SESSIONS)
    if kind in ("HTTPService", "WebService") and key == "SessionMaxAge":
        return Field("number", initial, limit=2147483647)
    if kind == "Method" and key == "HTTPMethod":
        return Field("choice", initial, choices=HTTP_METHODS)
    if kind == "XDTOPackage" and key == "Namespace":
        return Field(initial=initial)
    if (kind, key) in COLLECTIONS:
        # Only the collection reader can confirm the XML shape is safe to edit.
        return Field(initial=initial)
    if key in _LOCALIZED:
        return Field("multiline", initial, localized=True)
    if key in _OBJECT_CHOICES:
        return Field("choice", initial, choices=dict.fromkeys(_OBJECT_CHOICES[key].split()))
    if key in _OBJECT_LIMITS:
        return Field("number", initial, limit=_LENGTH_LIMITS.get((kind, key), _OBJECT_LIMITS[key]))
    if key in _SWITCHES or key in _OBJECT_FLAGS or (
        kind == "Subsystem" and key in {"IncludeInCommandInterface", "UseOneCommand"}
    ) or (
        kind == "CommonPicture" and key in {"AvailabilityForChoice", "AvailabilityForAppearance"}
    ):
        return Field("bool", initial)
    if key in {
        "RootURL", "NameInDataSource", "Template", "RegisterDimension", "ProcedureName",
        "ExternalIntegrationServiceChannelName", "ExpressionInDataSource",
        "Namespace",
        "Handler",
        "Event",
        "MethodName",
        "Key",
        "Task",
        "ChartOfAccounts",
        "ChartOfCalculationTypes",
        "Location",
        "LanguageCode",
    } or (kind in ("Command","CommonCommand") and key == "Group"):
        return Field("text", initial)
    return Field(initial=initial)


def initial_fields(kind, name, owner, version="2.20", in_section=False):
    values = initial_values(kind, name, owner, version, in_section)
    return {key: metadata_field(kind, key, value) for key, value in values.items()}


def initial_xml(kind, name, owner, *, version="2.20", in_section=False, type_xml="", copied=None):
    fields = initial_fields(kind, name, owner, version, in_section)
    parts = [type_xml] if "Type" not in fields else []
    for key, field in fields.items():
        if field.kind != field.editor(field.initial):
            raise ValueError(tr("Некорректное начальное значение {kind}.{key}", {"kind": kind, "key": key}))
        if key == "Type" and type_xml:
            parts.append(type_xml)
        elif copied and key in copied:
            parts.append(copied[key])
        elif key == "InputByString" and kind in INPUT_ATTRIBUTES:
            refs = "".join(f"<xr:Field>{kind}.{escape(name)}.StandardAttribute.{attr}</xr:Field>"
                           for attr in INPUT_ATTRIBUTES[kind])
            parts.append(field.render(key, refs))
        elif key == "UsePurposes":
            purposes = ("PlatformApplication", "MobilePlatformApplication")
            parts.append(field.render(key, "".join(
                f'<v8:Value xsi:type="app:ApplicationUsePurpose">{value}</v8:Value>' for value in purposes
            )))
        elif (key == "FillValue" and type_xml.count("<v8:Type>") == 1
              and "<v8:Type>xs:string</v8:Type>" in type_xml and "<v8:TypeSet>" not in type_xml):
            parts.append('<FillValue xsi:type="xs:string"/>')
        elif key in ("MinValue", "MaxValue", "UnfilledParentValue", "FillValue"):
            parts.append(f'<{key} xsi:nil="true"/>')
        elif key == "Headers":
            parts.append('<Headers xsi:type="xr:ValueList"/>')
        elif key == "Value" and kind == "StyleItem":
            parts.append(f'<Value xsi:type="v8ui:Color">{escape(field.initial)}</Value>')
        else:
            parts.append(field.render(key, escape(field.initial)))
    return "".join(parts)


@lru_cache(maxsize=1)
def _catalog():
    # Each profile replaces whole ordered type blocks, including removed fields.
    data = json.loads(Path(__file__).with_name("form_schema.json").read_text(encoding="utf8"))
    profiles = {}
    current = {}
    for version in VERSIONS:
        current = current | {key: current.get(key, {}) | block for key, block in data[version].items()}
        profiles[version] = current
    return profiles


def _form_field(key, datatype, default, profile):
    label = profile["labels"][key]
    if datatype in ("LocalStringType", "FormattedStringType"):
        return Field(
            "multiline",
            default="",
            localized=True,
            label=label,
            formatted=datatype == "FormattedStringType",
        )
    if datatype == "Font":
        return Field("text", default="", label=label, font=True)
    if datatype == "Color":
        return Field("text", default=default, label=label,
                     pattern=r"auto|#[0-9A-Fa-f]{6}|(?:web|win):[A-Za-z][A-Za-z0-9]*|style:[^\W\d]\w{0,79}")
    if datatype == "ShortCutType":
        return Field("text", default=default, label=label,
                     pattern=r"(?:Ctrl\+)?(?:Alt\+)?(?:Shift\+)?(?:F(?:[1-9]|1[0-2])|"
                             r"(?<=\+)(?:[A-Z0-9]|Space|Enter|Tab|BackSpace|Ins|Del|Home|End|"
                             r"Left|Right|Up|Down))|")
    if datatype == "boolean":
        if default is None:
            return Field(
                "choice",
                default="",
                choices={"": "Не задано", "true": "Да", "false": "Нет"},
                label=label,
            )
        return Field("bool", default=default, label=label)
    if datatype == "decimal":
        return Field(
            "number",
            default=default or "",
            label=label,
            limit=4294967295 if key in ("FixedLeft", "FixedRight") else 9999,
        )
    if (datatype == "string" and key == "Mask") or key == "RowPictureDataPath":
        return Field("text", default="", label=label)
    if datatype in profile["enums"]:
        options = profile["enums"][datatype]
        if default is None:
            options = {"": "Не задано", **options}
        return Field("choice", default=default or "", choices=options, label=label)
    return Field(default=default, label=label)


def form_elements(version):
    return _catalog()[version]["elements"].keys()


@lru_cache(maxsize=128)
def form_fields(version, element):
    profile = _catalog().get(version)
    if not profile or element not in profile["elements"]:
        return {}
    kind = profile["elements"][element]
    parent, props = profile["types"][kind]
    if parent:
        props = profile["types"][parent][1] | props
    return {
        key: _form_field(key, datatype, default, profile) for key, (datatype, default) in props.items()
    }
