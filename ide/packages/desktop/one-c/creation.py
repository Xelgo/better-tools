"""Designer descriptors and structural edits. Only the reader builds XML."""

from language import tr
from collections import Counter
from copy import deepcopy
import hashlib
import templates
import spreadsheet
import tree_edits
import member_clipboard
import managed_forms
import attribute_removal
import filter_criterion
import external_report_dcs
from data_types import ENUM_NAMES, FORM_GROUPS, FORM_NAMES, GROUPS, PRIMITIVES, REFS, adopted_description, description as typed
from designer_xml import ext_xml, formatted, namespaces
from metadata import NAME as NAME, TYPE_NAMES, existing_name, indexed, validate_name
from metadata_defaults import EXTERNAL_OWNERS
from module_slots import SLOTS
from object_kinds import KINDS as KINDS, creatable_kinds
from xml_profiles import VERSIONS
import re
import shutil
from storage import temporary_directory, publish_new, remember_source, replace_file
import time
from pathlib import Path
from uuid import NAMESPACE_OID, uuid4, uuid5
from xml.sax.saxutils import escape

from metadata import EXTERNAL_FORMATS, GENERAL, LABELS, MODULES, SUBSYSTEM_KINDS, node, object_path, plural, xml
from properties import _apply_order, _spans, inspect_xml, metadata_choices, patch_xml
from xml_schema import REGISTERS, SECTIONS, initial_xml

DOCUMENT_LINKS = {"registers": ("RegisterRecords", REGISTERS), "basedOn": ("BasedOn", SECTIONS - {"Report", "DataProcessor"})}
REFERENCE = "Object Ref Selection List Manager"
REGISTER = "Record Manager Selection List RecordSet RecordKey"
GENERATED = {
    **dict.fromkeys(["Catalog", "Document", "Task", "ExchangePlan"], REFERENCE),
    "BusinessProcess": REFERENCE + " RoutePointRef",
    "ChartOfAccounts": REFERENCE + " ExtDimensionTypes ExtDimensionTypesRow",
    "ChartOfCharacteristicTypes": "Object Ref Selection List Characteristic Manager",
    "ChartOfCalculationTypes": REFERENCE + " DisplacingCalculationTypes DisplacingCalculationTypesRow "
    "BaseCalculationTypes BaseCalculationTypesRow LeadingCalculationTypes LeadingCalculationTypesRow",
    "InformationRegister": REGISTER + " RecordManager",
    "AccumulationRegister": REGISTER,
    "AccountingRegister": "Record ExtDimensions RecordSet RecordKey Selection List Manager",
    "CalculationRegister": REGISTER + " Recalcs",
    "DocumentJournal": "Selection List Manager",
    "Sequence": "Record Manager RecordSet",
    "Enum": "Ref Manager List",
    "Constant": "Manager ValueManager ValueKey",
    "FilterCriterion": "Manager List",
    "Report": "Object Manager",
    "DataProcessor": "Object Manager",
    "SettingsStorage": "Manager",
    "WSReference": "Manager",
    "IntegrationService": "Manager",
    "DefinedType": "DefinedType",
    "ExternalDataSource": "Manager TablesManager CubesManager",
}
CHILDREN = {
    **dict.fromkeys(SECTIONS | EXTERNAL_FORMATS.keys(), ("Attribute", "TabularSection")),
    **dict.fromkeys(REGISTERS, ("Dimension", "Resource", "Attribute")),
    "TabularSection": ["Attribute"],
    "Enum": ["EnumValue"],
    "Sequence": ["Dimension"],
    "DocumentJournal": ["Column"],
    "Task": ["Attribute", "AddressingAttribute", "TabularSection"],
    "ChartOfAccounts": ["Attribute", "AccountingFlag", "ExtDimensionAccountingFlag", "TabularSection"],
}
EMBEDDED = {
    **CHILDREN,
    "HTTPService": ["URLTemplate"],
    "URLTemplate": ["Method"],
    "WebService": ["Operation"],
    "Operation": ["Parameter"],
    "IntegrationService": ["IntegrationServiceChannel"],
    "ExternalDataSource": ["Function"],
    "Table": ["Field"],
    "DimensionTable": ["Field"],
    "Cube": ["Dimension", "Resource"],
    "Recalculation": ["Dimension"],
}
SEPARATE = {
    **{kind: ["Form", "Template"] for kind in EXTERNAL_FORMATS},
    "Subsystem": ["Subsystem"],
    "ExternalDataSource": ["Table", "Cube"],
    "CalculationRegister": ["Recalculation"],
    "Cube": ["DimensionTable"],
}
for owner_kind in (
    SECTIONS
    | REGISTERS
    | {"DocumentJournal", "Enum", "FilterCriterion", "SettingsStorage", "Table", "DimensionTable", "Cube"}
):
    files = SEPARATE.setdefault(owner_kind, [])
    files.append("Form")
    if owner_kind != "FilterCriterion":
        files.append("Template")
    if owner_kind != "SettingsStorage":
        EMBEDDED[owner_kind] = [*EMBEDDED.get(owner_kind, []), "Command"]

NESTED_TYPES = {
    "Table": (
        "ExternalDataSourceTable",
        "Manager Object Ref List Record RecordSet RecordKey RecordManager",
    ),
    "Cube": (
        "ExternalDataSourceCube",
        "Manager List RecordSet Record RecordKey RecordManager DimensionTables",
    ),
    "DimensionTable": ("ExternalDataSourceCubeDimensionTable", "Manager Object Ref List"),
    "Recalculation": ("Recalculation", "Record Manager RecordSet"),
    "IntegrationServiceChannel": ("IntegrationServiceChannel", "Manager"),
}
CONTAINERS = set(EMBEDDED) | set(
    [
        "Subsystem",
        "FilterCriterion",
        "SettingsStorage",
        "WebService",
        "HTTPService",
        "IntegrationService",
        "ExternalDataSource",
    ]
)
TYPED = set(
    [
        "FilterCriterion",
        "Attribute",
        "Field",
        "Dimension",
        "Resource",
        "AddressingAttribute",
        "ChartOfCharacteristicTypes",
        "Constant",
        "SessionParameter",
        "CommonAttribute",
        "DefinedType",
    ]
)


def internal(kind, name, table=False, *, seed=None):
    parts = [f"<xr:ThisNode>{uuid4()}</xr:ThisNode>"] if kind == "ExchangePlan" and not table else []
    if kind in NESTED_TYPES and not table:
        kind, categories = NESTED_TYPES[kind]
    else:
        categories = "TabularSection TabularSectionRow" if table else GENERATED.get(kind, "")
    for role in categories.split():
        prefix = (
            role
            if role in ("DefinedType", "Characteristic")
            or role.endswith(("CalculationTypes", "CalculationTypesRow"))
            else kind + role
        )
        if role == "DimensionTables":
            prefix = "ExternalDataSourceCubeDimensionsTablesManager"
        if role == "Recalcs":
            prefix = "RecalculationsManager"
        type_id = uuid5(seed, role + ".TypeId") if seed else uuid4()
        value_id = uuid5(seed, role + ".ValueId") if seed else uuid4()
        parts.append(
            f'<xr:GeneratedType name="{prefix}.{name}" category="{role}">'
            f"<xr:TypeId>{type_id}</xr:TypeId><xr:ValueId>{value_id}</xr:ValueId></xr:GeneratedType>"
        )
    return "<InternalInfo>" + "".join(parts) + "</InternalInfo>" if parts else ""


def properties(spec):
    name = validate_name(spec.get("name"))

    def text(key):
        s = spec.get(key, "")
        if not isinstance(s, str) or (key != "comment" and len(s) > 65535):
            raise ValueError(tr("Некорректное текстовое свойство"))
        return escape(s)

    synonym = text("synonym")
    item = f"<v8:item><v8:lang>ru</v8:lang><v8:content>{synonym}</v8:content></v8:item>" if synonym else ""
    return f"<Name>{name}</Name><Synonym>{item}</Synonym><Comment>{text('comment')}</Comment>"


def fragment(spec, cfg, owner=None, uid=None, ancestors=(), *, version="2.20", owner_kind=None, in_section=False,
             dump=None):
    kind = spec["kind"]
    props = properties(spec)
    name = spec["name"]
    info = ""
    if kind in NESTED_TYPES:
        info = internal(kind, ".".join((*ancestors, name)))
    elif owner is None:
        info = internal(kind, name)
    elif kind == "TabularSection":
        # В выгрузке 1С типы строк внешнего отчёта и обработки имеют те же имена, что и у встроенных.
        info = internal(EXTERNAL_OWNERS.get(owner.tag, owner.tag), owner.findtext("Properties/Name") + "." + name, True)
    tag = owner.tag if owner is not None else owner_kind
    type_xml = ""
    if tag == "Cube" and kind == "Dimension":
        tables = [e.text for e in owner.findall("ChildObjects/DimensionTable")]
        table = spec.get("reference") or (tables[0] if len(tables) == 1 else None)
        if not table or table not in tables:
            raise ValueError(tr("Выберите таблицу измерения куба"))
        ref = ".".join((*ancestors, validate_name(table)))
        type_xml = f"<Type><v8:Type>cfg:ExternalDataSourceCubeDimensionTableRef.{ref}</v8:Type></Type>"
    elif tag == "Recalculation" and kind == "Dimension":
        dimension = validate_name(spec.get("reference") or name)
        props += f"<RegisterDimension>CalculationRegister.{validate_name(ancestors[0])}.Dimension.{dimension}</RegisterDimension>"
    elif kind in ("AccountingFlag", "ExtDimensionAccountingFlag"):
        type_xml = typed(dict(type="boolean"), cfg)
    elif kind == "Function":
        type_xml = typed(dict(type="string", length=10), cfg)
    elif kind in TYPED:
        type_xml = typed(spec, cfg, kind == "Resource" and tag not in ("InformationRegister", "Cube"), dump=dump)
    if kind in ("Template", "CommonTemplate"):
        template = spec.get("templateType", "SpreadsheetDocument")
        if template not in templates.TYPES:
            raise ValueError(tr("Неизвестный вид макета"))
        props += f"<TemplateType>{template}</TemplateType>"
    else:
        props += initial_xml(kind, name, tag, version=version, in_section=in_section, type_xml=type_xml)
    kids = "<ChildObjects/>" if kind in CONTAINERS else ""
    return f'<{kind} uuid="{uid or uuid4()}">{info}<Properties>{props}</Properties>{kids}</{kind}>'


def descriptor(raw, spec, ancestors=(), owner_kind=None):
    root = xml(raw)
    cfg = root[0]
    header = re.match(rb".*?<MetaDataObject\b[^>]*>", raw, re.DOTALL)
    external_form = cfg.tag in EXTERNAL_FORMATS and owner_kind == cfg.tag and spec["kind"] == "Form"
    external_template = cfg.tag in EXTERNAL_FORMATS and owner_kind == cfg.tag and spec["kind"] == "Template"
    if not header or (cfg.tag != "Configuration" and not (external_form or external_template)):
        raise ValueError(tr("Нужна выгрузка XML Конфигуратора"))
    content = formatted(fragment(spec, cfg, ancestors=ancestors, owner_kind=owner_kind,
                                 version=root.get("version", "2.20")), 1)
    line = b"\r\n" if b"\r\n" in raw else b"\n"
    data = (
        (external_namespaces(header.group(), "app v8 xsi", root.get("version")) if external_form else header.group())
        + line
        + b"\t"
        + content.replace("\r\n", "\n").encode().replace(b"\n", line)
        + line
        + b"</MetaDataObject>"
    )
    node = inspect_xml(data)["nodes"][0]
    if spec.get("properties"):
        data = patch_xml(data, property_changes(node, spec["properties"]))
    return data


def type_owner(dump):
    """The configuration whose objects give the reference types. An external file takes them from the linked one."""
    source = getattr(dump, "sheet_configuration", None) if dump.external else dump
    return xml(source.path("Configuration.xml"))[0] if source else None


def external_namespaces(raw, prefixes, version):
    header = re.match(rb".*?<MetaDataObject\b[^>]*>", raw, re.DOTALL)
    missing = [p for p in prefixes.split() if f"xmlns:{p}=".encode() not in header.group()]
    end = header.end() - 1
    return raw[:end] + namespaces(" ".join(missing), version).encode() + raw[end:]


def compatibility_at_least(dump, minimum):
    props = xml(dump.path("Configuration.xml")).find("Configuration/Properties")
    if props is None:
        return False
    if props.find("ConfigurationExtensionPurpose") is None:
        mode = props.findtext("CompatibilityMode")
    else:
        mode = props.findtext("ConfigurationExtensionCompatibilityMode")
        base = getattr(dump, "base_dump", None)
        if not mode and base is not None:
            mode = xml(base.path("Configuration.xml")).findtext("Configuration/Properties/CompatibilityMode")
    if mode == "DontUse":
        return True
    version = re.fullmatch(r"Version(\d+_\d+(?:_\d+)?)", mode or "")
    return version is not None and tuple(map(int, version[1].split("_"))) >= minimum


def line_number_digits(dump):
    """1C takes only 5 digits for a line number up to compatibility mode 8.3.26, newer modes allow 9."""
    # An unknown mode gets 5: every platform accepts it.
    return 9 if dump.external or compatibility_at_least(dump, (8, 3, 27)) else 5


def fit_line_numbers(dump, content):
    """New and copied tabular parts get a line number length that the compatibility mode allows."""
    if "<LineNumberLength>" not in content or line_number_digits(dump) == 9:
        return content
    return re.sub(r"(<LineNumberLength>)\d+(?=<)", r"\g<1>5", content)


def check_line_numbers(dump, raw, updated):
    """Refuses a length which this save writes. The values already in the file stay."""
    if b"<LineNumberLength>" not in updated or line_number_digits(dump) == 9:
        return
    before, after = (Counter(e.text for e in xml(data).iter("LineNumberLength")) for data in (raw, updated))
    if set(after - before) - {"5"}:
        raise ValueError(tr("В режиме совместимости 8.3.26 и ниже длина номера строки должна быть равна 5"))


def property_changes(node, properties):
    if not isinstance(properties, dict):
        raise ValueError(tr("Нужен набор свойств"))
    keys = {p["key"].lower(): p["id"] for p in node["props"]}
    changes = {}
    for key, value in properties.items():
        if key.lower() not in keys or not isinstance(value, str):
            raise ValueError(tr("Недопустимое свойство {key}", {'key': key}))
        changes[keys[key.lower()]] = value
    return changes


def available(raw):
    return creatable_kinds(xml(raw).get("version"))


def choice_catalog(dump):
    """A separate read for the whole batch, not part of each operation's metadata response."""
    version = xml(dump.path(dump.external or "Configuration.xml")).get("version")
    result = {kind: metadata_choices(kind, None, version) for kind in creatable_kinds(version)}
    for kinds in (EMBEDDED, SEPARATE):
        for owner, children in kinds.items():
            for kind in children:
                result.setdefault(kind, {}).update(metadata_choices(kind, owner, version))
    return result


def catalog(dump):
    raw = dump.path(dump.external or "Configuration.xml").read_bytes()
    root = xml(raw)
    cfg, version = root[0], root.get("version")
    convertible = (version in VERSIONS and not dump.external
                   and cfg.find("Properties/ConfigurationExtensionPurpose") is None)
    groups = {k: LABELS[k] for kinds in EMBEDDED.values() for k in kinds}
    return dict(
        **({"externalObject": dict(kind=cfg.tag, name=cfg.findtext("Properties/Name"), path=dump.external)}
           if dump.external else {}),
        kinds=creatable_kinds(version),
        xmlVersion=version,
        conversionTargets=[v for v in VERSIONS if v != version] if convertible else [],
        templateTypes=({k: tr(v) for k, v in templates.TYPES.items()} if not dump.external else
                       {"SpreadsheetDocument": tr(templates.TYPES["SpreadsheetDocument"]),
                        **({"DataCompositionSchema": tr("Основная схема компоновки данных")}
                           if cfg.tag == "ExternalReport" else {})}),
        templateFiles=templates.FILES,
        subsystemKinds=[dict(kind=k, label=tr(LABELS[k]), general=k in GENERAL) for k in SUBSYSTEM_KINDS],
        folders={plural(kind): kind for kind in KINDS},
        moduleLabels={k: tr(v) for k, v in MODULES.items()},
        children=EMBEDDED,
        descriptors=SEPARATE,
        formPurposes=(managed_forms.PURPOSES if not dump.external else
                      {cfg.tag: managed_forms.purposes_for(cfg.tag)}),
        catalogFormFields=True,
        documentFormFields=True,
        choiceFormFields=True,
        accountListFormFields=True,
        fileFolders={k: plural(k) for k in set(KINDS) | {c for kinds in SEPARATE.values() for c in kinds}},
        groups=groups,
        typed=["Attribute"] if dump.external else sorted(TYPED),
        documentLinks={key: sorted(kinds) for key, kinds in DOCUMENT_LINKS.values()},
        refs=REFS,
        typeGroups=GROUPS,
        typeLabels={key: TYPE_NAMES[key] for key in (*PRIMITIVES, *GROUPS, "AnyIBRef")},
        formTypeGroups=FORM_GROUPS,
        formTypeLabels={**{key: TYPE_NAMES[key] for key in FORM_GROUPS},
                        **{("GenericReportObject" if key == "ReportObject" else key): label
                           for key, label in FORM_NAMES.items()}},
        systemEnums=ENUM_NAMES,
        revision=hashlib.sha256(raw).hexdigest(),
        prefix=cfg.findtext("Properties/NamePrefix", ""),
        support=dump.support.mode(cfg.get("uuid", "").lower()),
    )


def insert(raw, path, content, before=None, *, container="ChildObjects", preserve_lf=False):
    target = path if before is None else f"{path}.{before}"
    start, end = _spans(raw, {target}, whole=True)[target]
    indent = b"\t" * path.count(".")
    line = b"\r\n" if b"\r\n" in raw else b"\n"
    # Designer separates XML nodes with CRLF but keeps LF inside QueryText.
    encoded = (content.encode().replace(b"\r\n", line) if preserve_lf else
               content.replace("\r\n", "\n").encode().replace(b"\n", line))
    if before is not None:
        return raw[:start] + encoded + line + indent + b"\t" + raw[start:]
    if raw[end - 2 : end] == b"/>":
        return (
            raw[: end - 2]
            + b">"
            + line
            + indent
            + b"\t"
            + encoded
            + line
            + indent
            + b"</" + container.encode() + b">"
            + raw[end:]
        )
    pos = raw.rindex(b"</", start, end)
    tail = raw[start:pos]
    padding = b"\t" if tail.endswith(line + indent) else line + indent + b"\t"
    return raw[:pos] + padding + encoded + line + indent + raw[pos:]


def companion(spec, version, owner, ancestors=(), *, dump=None):
    kind = spec["kind"]
    template = spec.get("templateType")
    if "templateFile" in spec:
        if kind not in ("Template", "CommonTemplate"):
            raise ValueError(tr("Файл доступен только для макета"))
        templates.validate(template, spec["templateFile"])
        return templates.FILES[template], spec["templateFile"]
    if kind == "XDTOPackage":
        ns = "urn:bt:" + spec["name"]
        return "Package.bin", (
            f'<package xmlns="http://v8.1c.ru/8.1/xdto" targetNamespace="{ns}" '
            'xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"/>'
        ).encode("utf-8-sig")
    if kind == "Role" and spec.get("createRights"):
        from rights import empty

        return "Rights.xml", empty(version)
    if kind in ("Form", "CommonForm"):
        return "Form.xml", managed_forms.build(spec, owner, version, ancestors, dump=dump)
    if kind in ("Template", "CommonTemplate"):
        if spec.get("templateType") == "TextDocument":
            return "Template.txt", "\r\n".encode("utf-8-sig")
        if template in templates.SCHEMES:
            return None
        if template in templates.FILES:
            return "Template.bin", b""
        if template == "DataCompositionAppearanceTemplate":
            return "Template.xml", (
                '<AppearanceTemplate xmlns="http://v8.1c.ru/8.1/data-composition-system/appearance-template"/>'
            ).encode("utf-8-sig")
        if spec.get("templateType") == "HTMLDocument":
            return "Template.xml", ext_xml("Help", "http://v8.1c.ru/8.3/xcf/extrnprops", "xs xsi",
                                           "<Page>ru</Page>", version, versioned=True)
        if spec.get("templateType") == "DataCompositionSchema":
            styles = namespaces("pal style sys web win", version)
            return "Template.xml", ext_xml(
                "DataCompositionSchema", "http://v8.1c.ru/8.1/data-composition-system/schema",
                "dcscom dcscor dcsset v8 v8ui xs xsi",
                "<dataSource><name>ИсточникДанных1</name><dataSourceType>Local</dataSourceType></dataSource>"
                '<dataSet xsi:type="DataSetQuery"><name>НаборДанных1</name>'
                "<dataSource>ИсточникДанных1</dataSource><query>ВЫБРАТЬ 1 КАК Значение</query></dataSet>"
                f"<settingsVariant><dcsset:name>Основной</dcsset:name><dcsset:settings{styles}/></settingsVariant>",
                version,
            )
        return "Template.xml", ext_xml(
            "document", spreadsheet.NS, "pal style v8 v8ui xs xsi",
            spreadsheet.language_settings(dump).toxml() +
            "<columns><size>10</size></columns><rowsItem><index>0</index><row><empty>true</empty></row></rowsItem>"
            "<templateMode>true</templateMode><height>10</height><vgRows>10</vgRows>", version,
        )


def owner_chain(dump, rel):
    if dump.external:
        root = xml(dump.path(dump.external))[0]
        name = root.findtext("Properties/Name")
        if rel == dump.external:
            return (name,)
        parts = Path(rel).parts
        if (len(parts) == 3 and parts[:2] == (Path(dump.external).stem, "Forms")
                and rel.endswith(".xml") and Path(rel).stem in
                [item.text for item in root.findall("ChildObjects/Form")]):
            return name, validate_name(Path(rel).stem)
        raise ValueError(tr("Форма не зарегистрирована во внешнем объекте"))
    parts = Path(rel).with_suffix("").parts
    if len(parts) < 2 or len(parts) % 2 or not rel.endswith(".xml"):
        raise ValueError(tr("Нужен объект метаданных"))
    ancestor = "Configuration.xml"
    for i in range(0, len(parts), 2):
        name = existing_name(parts[i + 1])
        parent = xml(dump.path(ancestor))[0]
        if not any(plural(e.tag) == parts[i] and e.text == name for e in parent.findall("ChildObjects/*")):
            raise ValueError(tr("Владелец не зарегистрирован"))
        ancestor = "/".join(parts[: i + 2]) + ".xml"
    return parts[1::2]


def register(raw, kind, name, followers=()):
    """Put the reference before the first of its followers, otherwise after the objects of the same kind."""
    cfg = xml(raw)[0]
    children = cfg.find("ChildObjects")
    # 独立文件的引用放在 Designer 的稳定位置，不打乱同类对象的手工顺序。
    order = (
        {k: i for i, k in enumerate(KINDS)}
        if cfg.tag == "Configuration"
        else {
            "Form": 1,
            "Template": 2,
            "Command": 4,
            "Recalculation": 0,
            "DimensionTable": 0,
        }
    )
    if cfg.tag == "Document":
        order["TabularSection"] = 2
        order["Template"] = 3
    if cfg.tag == "Task":
        order["AddressingAttribute"] = 3
    if cfg.tag in ("Table", "Cube", "DimensionTable"):
        order["Template"] = 5
    same = {(e.text or "").strip(): i for i, e in enumerate(children) if e.tag == kind}
    index = next((same[other] for other in followers if other in same), None)
    if index is None:
        index = (
            max(same.values()) + 1
            if same
            else next(
                (i for i, e in enumerate(children) if order.get(e.tag, -1) > order.get(kind, -1)), len(children)
            )
        )
    return insert(
        raw,
        "0.0." + str(list(cfg).index(children)),
        f"<{kind}>{name}</{kind}>",
        index if index < len(children) else None,
    )


def replace_checked(source, target, verify, release=None):
    # Windows 上后台读取会短暂阻止原子替换。每次重试前重新检查版本和权限。
    # 用整数毫秒标识重试阶段，避免用浮点秒数判断最后一次重试。
    delays_ms = (0, 20, 50, 100, 200, 400, 800, 1600, 2000)
    for delay_ms in delays_ms:
        if delay_ms:
            time.sleep(delay_ms / 1000)
        verify()
        try:
            replace_file(source, target)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32) or delay_ms == delays_ms[-1]:
                raise
            if delay_ms == 400 and release and target.name == "Configuration.xml":
                release()


def create(dump, body, conflict, release=None, *, external_main_dcs=False):
    if external_main_dcs:
        body = external_report_dcs.request(dump, body)
    owner = body.get("path", "Configuration.xml")
    top = not dump.external and owner == "Configuration.xml"
    kind = body.get("kind")
    if dump.external and not external_main_dcs:
        sheet = kind == "Template" and body.get("templateType", "SpreadsheetDocument") == "SpreadsheetDocument"
        if owner != dump.external or not (kind == "Form" or sheet):
            raise ValueError(tr("Для внешней обработки или отчёта можно создать управляемую форму или табличный макет"))
    cfgfile = dump.path(owner)
    raw = cfgfile.read_bytes()
    data = dump.support
    message = (tr("Описание внешнего отчёта изменилось. Откройте отчёт заново.") if external_main_dcs
               else tr("Конфигурация изменилась. Откройте мастер заново."))
    if hashlib.sha256(raw).hexdigest() != body.get("revision"):
        raise conflict(message)
    if (
        cfgfile != dump.root / owner
        or cfgfile.stat().st_nlink != 1
        or not dump.permission(owner, raw, data)[0]
    ):
        raise ValueError(tr("Изменение конфигурации запрещено. Выберите проект или объект, доступный для изменения."))
    root = xml(raw)
    cfg = root[0]
    if external_main_dcs:
        ancestors = external_report_dcs.validate(dump, cfg)
        allowed = ("Template",)
    else:
        ancestors = () if top else owner_chain(dump, owner)
        if not top and not dump.external and (
            ancestors[-1] != cfg.findtext("Properties/Name") or Path(owner).parent.name != plural(cfg.tag)
        ):
            raise ValueError(tr("Путь не соответствует владельцу"))
        allowed = creatable_kinds(root.get("version")) if top else SEPARATE.get(cfg.tag, ())
    if "formFields" in body:
        purpose = managed_forms.purpose_for(body, cfg)
        choice = purpose in ("CHOICE", "FOLDER_CHOICE") and purpose in managed_forms.purposes_for(cfg.tag)
        if kind != "Form" or not choice and (cfg.tag, purpose) not in {
            ("Catalog", "OBJECT"), ("Catalog", "LIST"), ("Document", "OBJECT"), ("ChartOfAccounts", "LIST"),
        }:
            raise ValueError(tr("Поля можно выбрать для формы выбора, элемента или списка справочника, документа и списка счетов"))
    if kind not in allowed:
        raise ValueError(tr("Недопустимый вид метаданных для этого владельца"))
    name = validate_name(body.get("name"))
    rel = ("" if top else owner[:-4] + "/") + object_path(kind, name)
    dst = dump.path(rel)
    folder = dst.with_suffix("")
    if dst != dump.root / rel or dst.exists() or folder.exists() or folder.is_symlink():
        raise ValueError(tr("Файл или каталог объекта уже существует"))
    children = cfg.find("ChildObjects")
    if children is None:
        raise ValueError(tr("Нет списка объектов конфигурации"))
    if any((e.text or "").strip().casefold() == name.casefold() for e in children.findall(kind)):
        raise ValueError(tr("Объект с таким именем уже существует"))
    header = raw if top or dump.external else dump.path("Configuration.xml").read_bytes()
    copy_files = {}
    verify_copy = None
    if top and "copyFrom" in body:
        descriptor_bytes, copy_files, verify_copy = tree_edits.clone_object(dump, cfg, body)
        descriptor_bytes = fit_line_numbers(dump, descriptor_bytes.decode()).encode()
    else:
        descriptor_bytes = descriptor(header, body, ancestors, None if top else cfg.tag)
    updated = register(raw, kind, name)
    if external_main_dcs:
        updated = external_report_dcs.assign(updated, cfg, ancestors[0], name, insert)
    elif body.get("setAsDefault"):
        updated = managed_forms.set_default(updated, body, ancestors)
    xml(updated)
    uid = xml(descriptor_bytes)[0].get("uuid")
    extra = companion(body, root.get("version"), cfg, ancestors, dump=dump)
    # 先发布独立文件，最后替换父描述。失败时只撤回本次创建且内容未变化的文件。
    with temporary_directory(prefix="bt-create-") as scratch:
        tmp = Path(scratch) / "owner"
        tmp.write_bytes(updated)
        shutil.copymode(cfgfile, tmp)
        published = {}
        created_dirs = []
        try:
            if external_main_dcs:
                for directory in (dst.parent.parent, dst.parent):
                    if not directory.exists():
                        directory.mkdir()
                        created_dirs.append(directory)
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
            if dump.path(rel) != dst or folder.exists():
                raise conflict(message)
            files = {dst: descriptor_bytes}
            # Designer 省略空的表单模块，首次保存时由已有的虚拟模块路径创建。
            modules = () if kind in ("Form", "CommonForm") else SLOTS.get(kind, ())
            if verify_copy:
                directories = {parent for file in copy_files for parent in file.parents}
                for directory in sorted(directories, key=lambda p: len(p.parts)):
                    (folder / directory).mkdir()
                    created_dirs.append(folder / directory)
                files.update({folder / path: content for path, content in copy_files.items()})
            elif extra or modules:
                for directory in (folder, folder / "Ext"):
                    directory.mkdir()
                    created_dirs.append(directory)
                ext = folder / "Ext"
                if extra:
                    files[ext / extra[0]] = extra[1]
                for module in modules:
                    files[ext / (module + ".bsl")] = b"\xef\xbb\xbf"
                if kind in ("Template", "CommonTemplate") and body.get("templateType") == "HTMLDocument":
                    (ext / "Template").mkdir()
                    created_dirs.append(ext / "Template")
                    files[ext / "Template/ru.html"] = (
                        '<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">'
                        '<html><head><meta charset="utf-8"></meta></head><body></body></html>'.encode("utf-8-sig")
                    )
            for i, (target, content) in enumerate(files.items()):
                stage = tmp.with_name(str(i))
                stage.write_bytes(content)
                publish_new(stage, target)
                stage.unlink()
                published[target] = content

            def verify_owner():
                if verify_copy:
                    verify_copy()
                if (
                    dump.support is not data
                    or cfgfile.resolve() != cfgfile
                    or cfgfile.stat().st_nlink != 1
                    or cfgfile.read_bytes() != raw
                    or tmp.read_bytes() != updated
                    or any(p.resolve() != p or p.read_bytes() != content for p, content in files.items())
                ):
                    raise conflict(message)

            remember_source(dump.root, cfgfile, raw)
            replace_checked(tmp, cfgfile, verify_owner, release)
        except BaseException:
            for path, content in published.items():
                if path.resolve() == path and path.is_file() and path.read_bytes() == content:
                    path.unlink()
            for directory in reversed(created_dirs):
                if directory.is_dir() and not any(directory.iterdir()):
                    directory.rmdir()
            raise
    result = dict(
        revision=hashlib.sha256(updated).hexdigest(),
        createdRevision=hashlib.sha256(descriptor_bytes).hexdigest(),
        item=node(name, kind, path=rel, top=top, support=data.mode(uid), supportId=uid),
        general=kind in GENERAL,
        group=LABELS[kind],
    )
    if external_main_dcs:
        result['schemaRevision'] = hashlib.sha256(extra[1]).hexdigest()
    return result


def project(dump, raw, draft, data, mode, rel="", verify=False, cleared=None):
    if not isinstance(draft, dict) or not isinstance(draft.get("attributeSteps", []), list):
        raise ValueError(tr("Некорректная структура изменений"))
    if "treeOrder" in draft:
        if rel != "Configuration.xml" or set(draft) != {"treeOrder"} or not mode:
            raise ValueError(tr("Изменение порядка недоступно"))
        return tree_edits.reorder(dump, raw, draft["treeOrder"], data)
    for step in draft.get("attributeSteps", []):
        if not isinstance(step, dict):
            raise ValueError(tr("Нет подтверждения удаления"))
        if step.get("draft"):
            raw = project_fields(dump, raw, step["draft"], data, mode, rel)
        target = attribute_removal.Target(dump, rel, raw, step, data, mode)
        raw = target.remove(dump, step, verify)
    return project_fields(dump, raw, draft, data, mode, rel, cleared)


def subsystem_refs(cfg):
    return {f"{e.tag}.{e.text.strip()}" for e in cfg.findall("ChildObjects/*")
            if e.tag in SUBSYSTEM_KINDS and e.text and e.text.strip()}


def content_refs(owner):
    content = owner.find("Properties/Content")
    if (content is None or content.attrib or (content.text or "").strip()
            or any(e.tag != "Item" or len(e) or not (e.text or "").strip() for e in content)):
        raise ValueError(tr("Неподдерживаемый формат состава"))
    return [item.text.strip() for item in content]


def patch_subsystem(raw, owner, cfg, prop, refs):
    return patch_members(raw, owner, prop, refs, subsystem_refs(cfg))


def patch_members(raw, owner, prop, refs, known=None):
    if not prop:
        raise ValueError(tr("Неподдерживаемый формат состава"))
    if (not isinstance(refs, list) or not all(isinstance(r, str) for r in refs)
            or len({r.casefold() for r in refs}) != len(refs)):
        raise ValueError(tr("Нужен список уникальных ссылок для состава"))
    existing = content_refs(owner)
    original = set(existing)
    added = [ref for ref in refs if ref not in original]
    if known is not None and set(added) - known:
        raise ValueError(tr("Объект отсутствует в конфигурации или недоступен для включения в подсистему"))
    return write_members(raw, prop["id"], existing, set(refs), added)


def write_members(raw, base, existing, selected, added):
    # 部分导出的引用可能是 UUID。原有条目直接复用原始字节，只有新增条目才生成 XML。
    # 保留已有重复引用的相对位置；一个复选框控制该引用的全部原始条目。
    keep = [f"{base}.{i}" for i, ref in enumerate(existing) if ref in selected]
    return write_items(raw, base, "Content", keep, added)


def write_items(raw, base, tag, keep, added):
    spans = _spans(raw, {base, *keep}, whole=True)
    start, end = spans[base]
    line = b"\r\n" if b"\r\n" in raw else b"\n"
    indent = line + b"\t" * base.count(".")
    items = [raw[slice(*spans[key])] for key in keep]
    ns = "" if b"xmlns:xr=" in raw[:start] else ' xmlns:xr="http://v8.1c.ru/8.3/xcf/readable"'
    if b"xmlns:xsi=" not in raw[:start]:
        ns += ' xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"'
    items.extend(f'<xr:Item{ns} xsi:type="xr:MDObjectRef">{escape(ref)}</xr:Item>'.encode()
                 for ref in added)
    replacement = f"<{tag}/>".encode()
    if items:
        prefix = indent + b"\t"
        replacement = f"<{tag}>".encode() + prefix + prefix.join(items) + indent + f"</{tag}>".encode()
    return raw[:start] + replacement + raw[end:]


def document_rows(prop, refs, removed):
    positions = {}
    for i, item in enumerate(prop["items"]):
        positions.setdefault(item["name"], []).append(i)
    # Equal names can have different XML. Replay removals among occurrences of the same name.
    if not isinstance(removed, list):
        raise ValueError(tr("Неверный список удалённых ссылок"))
    for pair in removed:
        if not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str):
            raise ValueError(tr("Неверная ссылка документа"))
        ref, occurrence = pair
        indices = positions.get(ref, [])
        if type(occurrence) is not int or len(indices) < 2 or not 0 <= occurrence < len(indices):
            raise ValueError(tr("Неверный номер ссылки документа"))
        indices.pop(occurrence)
    wanted = Counter(refs)
    if any(count > 1 and count > len(positions.get(ref, ())) for ref, count in wanted.items()):
        raise ValueError(tr("Связь уже есть"))
    rows = sorted(i for ref, indices in positions.items() for i in indices[:wanted[ref]])
    return [f"{prop['id']}.{i}" for i in rows], [ref for ref in refs if ref not in positions]


def patch_type_state(raw, root, ref, mode, updates):
    owner = root
    for index in ref.split(".")[1:]:
        owner = owner[int(index)]
    internal = owner.find("InternalInfo")
    state = ("<xr:PropertyState><xr:Property>Type</xr:Property>"
             f"<xr:State>{mode}</xr:State></xr:PropertyState>") if mode != "Check" else ""
    if internal is None:
        return insert(raw, ref, formatted("<InternalInfo>" + state + "</InternalInfo>", ref.count(".") + 1),
                      before=0) if state else raw
    path = f"{ref}.{list(owner).index(internal)}"
    for i, child in enumerate(internal):
        if child.tag == "PropertyState" and child.findtext("Property") == "Type":
            if not state and len(internal) == 1 and not internal.attrib:
                updates[path] = "<InternalInfo/>"
            else:
                updates[f"{path}.{i}"] = state
            return raw
    return insert(raw, path, formatted(state, path.count(".") + 1), container="InternalInfo") if state else raw


def child_position(parent, children, kind):
    if parent == "Configuration":
        order = list(KINDS)
    elif parent == "Document":
        order = ["Attribute", "Form", "TabularSection", "Template", "Command"]
    else:
        # The register groups in the navigator have a different order.
        fields = ("Resource", "Attribute", "Dimension") if parent in REGISTERS else CHILDREN.get(parent, ())
        order = [*fields, "Form", "Template", "Command"]
    if kind in order:
        later = set(order[order.index(kind) + 1:])
        return next((i for i, child in enumerate(children) if child.tag in later), None)


def attribute_order(raw, draft, original):
    # Keep positional IDs until all draft edits have been applied. Move only new members.
    if not (draft.get("add") or draft.get("attributeSteps")):
        return raw
    owner = xml(raw)[0]
    if owner.tag not in SECTIONS | REGISTERS | EXTERNAL_FORMATS.keys() | {"Enum"}:
        return raw
    existing = {child.get("uuid") for child in xml(original)[0].findall("ChildObjects/*")}
    children = list(indexed(owner, "0.0", "ChildObjects"))
    slots = [ref for _, ref in children]
    new = {child for child, _ in children if child.tag in CHILDREN[owner.tag] and child.get("uuid")
           and child.get("uuid") not in existing}
    ordered = [child for child, _ in children if child not in new]
    for child, _ in children:
        if child in new:
            pos = child_position(owner.tag, ordered, child.tag)
            ordered.insert(len(ordered) if pos is None else pos, child)
    refs = dict(children)
    moves = {src: dst for src, dst in zip(map(refs.get, ordered), slots) if src != dst}
    if not moves:
        return raw
    return _apply_order(raw, [{"id": ref, "orderGroup": "ChildObjects"} for ref in moves], moves)


def project_fields(dump, raw, draft, data, mode, rel, cleared=None):
    """Append in the preview so existing positional property IDs remain valid."""
    if not isinstance(draft, dict):
        raise ValueError(tr("Некорректная структура изменений"))
    additions = draft.get("add", [])
    types = draft.get("types", {})
    if not isinstance(additions, list) or not isinstance(types, dict):
        raise ValueError(tr("Некорректная структура изменений"))
    # 按添加顺序复制，这样尚未保存的新字段也能作为后续复制的源。
    if len(additions) > 1 and any(isinstance(a, dict) and "copyFrom" in a for a in additions):
        start = 0
        for i, item in enumerate(additions):
            if isinstance(item, dict) and "copyFrom" in item:
                raw = project_fields(dump, raw, {"add": additions[start:i]}, data, mode, rel, cleared)
                raw = project_fields(dump, raw, {"add": [item]}, data, mode, rel, cleared)
                start = i + 1
        if start < len(additions):
            raw = project_fields(dump, raw, {"add": additions[start:]}, data, mode, rel, cleared)
        additions = []
    nodes = inspect_xml(raw)["nodes"]
    root = xml(raw)
    owner = root[0]
    external = bool(dump.external and rel == dump.external and owner.tag in EXTERNAL_FORMATS)
    if root.tag != "MetaDataObject" or (owner.tag not in KINDS and owner.tag not in NESTED_TYPES and not external):
        raise ValueError(tr("Требуется описание объекта конфигурации"))
    cfg = type_owner(dump)
    # 早期导出未声明类型值所需的命名空间，补齐后再写入字段。
    if external and (additions or types):
        raw = external_namespaces(raw, "cfg v8 xr xs xsi", root.get("version"))
    data.annotate(nodes, mode)
    writable = {n["id"] for n in nodes if n["support"]}
    criterion = owner.tag == "FilterCriterion"
    if "criterionContent" in draft or (criterion and types):
        if not criterion or "0.0" not in writable or dump.external:
            raise ValueError(tr("Изменение критерия отбора недоступно"))
        owner_chain(dump, rel)
        props = owner.find("Properties")
        # 旧描述没有类型或组成时只追加缺失节点，避免已有属性的位置标识发生偏移。
        missing = [f"<{key}/>" for key in ("Type", "Content") if props.find(key) is None]
        if missing:
            raw = insert(raw, "0.0." + str(list(owner).index(props)), "\n\t\t\t".join(missing))
    parents = {"0.0": owner}

    def container(parent, ref):
        child = parent.find("ChildObjects")
        if child is None:
            raise ValueError(tr("В описании объекта нет ChildObjects"))
        return child, ref + "." + str(list(parent).index(child))

    if additions:
        children, base = container(owner, "0.0")
        for i, item in enumerate(children):
            if item.tag in EMBEDDED:
                parents[f"{base}.{i}"] = item
    pending = {}
    initial_properties = {}
    pastes = []
    errors = []
    for spec in additions:
        if not isinstance(spec, dict):
            raise ValueError(tr("Неверное описание поля"))
        ref = spec.get("parent")
        parent = parents.get(ref)
        kind = spec.get("kind")
        if parent is None or ref not in writable or kind not in EMBEDDED.get(parent.tag, []):
            raise ValueError(tr("Нельзя добавить такое поле в выбранный объект"))
        children, base = container(parent, ref)
        pasted = None
        if "paste" in spec:
            member_clipboard.check_owner(dump, rel, owner)
            pasted = member_clipboard.unpack(spec, owner)
        reserved = {"ссылка", "пометкаудаления", "версияданных"} if parent.tag in SECTIONS else set()
        if parent.tag == "TabularSection":
            reserved.add("номерстроки")
        if parent.tag in REGISTERS:
            reserved.update(("регистратор", "номерстроки", "активность", "период", "виддвижения"))
        if parent.tag in {"Document", "Task", "BusinessProcess"}:
            reserved.update(("номер", "дата", "проведен"))
        if parent.tag == "Catalog":
            reserved.update(
                ("код", "наименование", "родитель", "владелец", "этогруппа", "предопределенный")
            )
        if pasted:
            reserved.update(member_clipboard.standard_names(parent.tag))
            reserved.update(member_clipboard.base_names(dump, rel, owner, parent))
            name = member_clipboard.free_name(pasted["name"], children, reserved)
        else:
            name = validate_name(spec.get("name"))
        if name.casefold() in reserved or any(
            e.findtext("Properties/Name", "").casefold() == name.casefold() for e in children
        ):
            raise ValueError(tr("Имя уже занято в этом объекте"))
        # A draft keeps its UUID across repeated preview requests and final save.
        token = spec.get("token")
        uid = uuid5(NAMESPACE_OID, f"{owner.get('uuid')}:{base}:{kind}:{name}:{token}") if token else None
        copying = "copyFrom" in spec
        if pasted:
            content = member_clipboard.render(pasted, kind, name, uid, owner, cfg, dump, root.get("version", "2.20"),
                                              parent.tag == "TabularSection", internal, errors)
        elif copying:
            source = next((e for e in children if e.tag == kind and
                           e.findtext("Properties/Name") == spec["copyFrom"]), None)
            if source is None or not uid:
                raise ValueError(tr("Не найден исходный элемент для копирования"))
            content = tree_edits.clone_member(raw, source, f"{base}.{list(children).index(source)}", name, uid)
        else:
            content = fragment(spec, cfg, owner, uid, Path(rel).with_suffix("").parts[1::2] if rel else (),
                               version=root.get("version", "2.20"), in_section=parent.tag == "TabularSection", dump=dump)
        content = fit_line_numbers(dump, content)
        if copying:
            entry = deepcopy(source)
            entry.find("Properties/Name").text = name
        else:
            entry = xml(('<root xmlns:app="app" xmlns:v8="v8" xmlns:xr="xr" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                     + content + "</root>").encode())[0]
        item_id = f"{base}.{len(children)}"
        children.append(entry)
        if pasted:
            pastes.append((pasted, parent, entry, item_id, token))
        if spec.get("properties"):
            initial_properties[item_id] = spec["properties"]
        if kind in EMBEDDED:
            parents[item_id] = entry
            writable.add(item_id)
        pending.setdefault(base, []).append(content if copying else formatted(content, base.count(".") + 1))
    if errors:
        raise ValueError("\n".join(errors))
    for base, items in pending.items():
        raw = insert(raw, base, ("\r\n" + "\t" * (base.count(".") + 1)).join(items))
    if pastes:
        raw = member_clipboard.resolve_links(raw, dump, cfg, owner, pastes, cleared)
    if initial_properties:
        changes = {}
        for entry in inspect_xml(raw)["nodes"]:
            if entry["id"] in initial_properties:
                changes.update(property_changes(entry, initial_properties[entry["id"]]))
        raw = patch_xml(raw, changes)
    if types or DOCUMENT_LINKS.keys() & draft.keys():
        nodes = inspect_xml(raw)["nodes"]
        data.annotate(nodes, mode)
        by_id = {n["id"]: n for n in nodes}
        updates = {}
        type_states = {}
        for ref, spec in types.items():
            item = by_id.get(ref)
            if not item or item["kind"] not in TYPED or not item["support"] or not isinstance(spec, dict):
                raise ValueError(tr("Тип недоступен для изменения"))
            prop = next((p for p in item["props"] if p["key"] == "Type"), None)
            if not prop:
                raise ValueError(tr("У объекта нет свойства «Тип»"))
            numeric = item["kind"] == "Resource" and owner.tag != "InformationRegister"
            if prop.get("adopted"):
                updates[prop["id"]], type_states[ref] = adopted_description(spec, prop["types"], cfg, numeric, dump)
            else:
                updates[prop["id"]] = typed(spec, cfg, numeric, dump=dump)
        for field, (key, kinds) in DOCUMENT_LINKS.items():
            if field not in draft:
                continue
            refs = draft[field]
            if (owner.tag != "Document" or "0.0" not in writable or not isinstance(refs, list)
                    or not all(isinstance(r, str) for r in refs)):
                raise ValueError(tr("Неверный список ссылок документа"))
            prop = next((p for p in nodes[0]["props"] if p["key"] == key), None)
            if not prop or "items" not in prop:
                raise ValueError(tr("В документе нет списка {key}", {"key": key}))
            keep, added = document_rows(prop, refs, draft.get(field + "Duplicates", []))
            known = {f"{e.tag}.{e.text}" for e in cfg.findall("ChildObjects/*") if e.tag in kinds}
            if not set(added) <= known:
                raise ValueError(tr("Объект отсутствует в конфигурации"))

            def object_uuid(ref):
                path = object_path(*ref.split(".", 1))
                return xml(dump.path(path))[0].get("uuid", "").lower()

            if field == "registers":
                added.sort(key=object_uuid)
            raw = write_items(raw, prop["id"], key, keep, added)
        # 先替换 Type，再补 InternalInfo，避免新增节点造成原始 XML 位置标识偏移。
        spans = _spans(raw, updates, whole=True)
        for ref, (start, end) in sorted(spans.items(), key=lambda pair: pair[1], reverse=True):
            raw = raw[:start] + formatted(updates[ref], ref.count(".")).encode() + raw[end:]
        if type_states:
            root = xml(raw)
            states = {}
            for ref in sorted(type_states, key=len, reverse=True):
                raw = patch_type_state(raw, root, ref, type_states[ref], states)
            spans = _spans(raw, states, whole=True)
            for ref, (start, end) in sorted(spans.items(), key=lambda pair: pair[1], reverse=True):
                raw = raw[:start] + formatted(states[ref], ref.count(".")).encode() + raw[end:]
    if criterion and (types or "criterionContent" in draft):
        owner = xml(raw)[0]
        refs = draft.get("criterionContent", [e.text for e in owner.findall("Properties/Content/Item")])
        filter_criterion.validate(dump, cfg, owner, refs)
        if "criterionContent" in draft:
            prop = next(p for p in inspect_xml(raw)["nodes"][0]["props"] if p["key"] == "Content")
            raw = patch_members(raw, owner, prop, refs)
    if "subsystemContent" in draft:
        if owner.tag != "Subsystem" or "0.0" not in writable or dump.external:
            raise ValueError(tr("Состав подсистемы недоступен для изменения"))
        prop = next((p for p in nodes[0]["props"] if p["key"] == "Content"), None)
        raw = patch_subsystem(raw, owner, cfg, prop, draft["subsystemContent"])
    if "forms" in draft:
        if "Form" not in SEPARATE.get(owner.tag, ()) or "0.0" not in writable:
            raise ValueError(tr("Настройки форм недоступны для изменения"))
        raw = managed_forms.patch_forms(raw, draft["forms"], owner_chain(dump, rel))
    return raw
