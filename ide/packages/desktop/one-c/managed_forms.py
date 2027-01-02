"""Managed form purposes, main attributes and default owner references."""

from language import tr
import re
from xml.sax.saxutils import escape

import choice_forms
from designer_xml import ext_xml, namespaces
from properties import _spans
from metadata import EXTERNAL_FORMATS, existing_name, xml
from metadata_defaults import initial_values
from external_report_dcs import PROPERTY as MAIN_DCS

PURPOSES = {
    **{
        k: ["OBJECT", "LIST", "CHOICE"]
        for k in (
            "Catalog",
            "Document",
            "ChartOfAccounts",
            "ChartOfCharacteristicTypes",
            "ChartOfCalculationTypes",
            "Task",
            "BusinessProcess",
            "ExchangePlan",
        )
    },
    "Table": ["OBJECT", "LIST", "RECORD", "CHOICE"],
    "Report": ["OBJECT"],
    "DataProcessor": ["OBJECT"],
    "SettingsStorage": ["SAVE", "LOAD"],
    "Enum": ["LIST", "CHOICE"],
    "DocumentJournal": ["LIST"],
    "FilterCriterion": ["LIST"],
    "InformationRegister": ["RECORD", "LIST", "RECORD_SET"],
    "AccountingRegister": ["LIST", "RECORD_SET"],
    "AccumulationRegister": ["LIST", "RECORD_SET"],
    "CalculationRegister": ["LIST", "RECORD_SET"],
}
for kind in ("Catalog", "ChartOfCharacteristicTypes"):
    PURPOSES[kind].extend(["FOLDER", "FOLDER_CHOICE"])


def slot(tag, purpose):
    if purpose in ("CUSTOM", "RECORD_SET"):
        return None
    if tag in ("Report", "DataProcessor", "DocumentJournal", "FilterCriterion") or tag in EXTERNAL_FORMATS:
        return "DefaultForm"
    return "Default" + purpose.title().replace("_", "") + "Form"


def reference(owner, ancestors):
    name = owner.findtext("Properties/Name")
    if owner.tag == "Table":
        return f"ExternalDataSource.{ancestors[0]}.Table.{name}"
    return f"{owner.tag}.{name}"


def purpose_for(spec, owner):
    return spec.get("formType", "OBJECT" if owner.tag == "Document" or owner.tag in EXTERNAL_FORMATS else "CUSTOM")


def purposes_for(kind):
    return ("OBJECT",) if kind in EXTERNAL_FORMATS else PURPOSES.get(kind, ())


def list_settings(table, settings=None):
    # При добавлении реквизита старая форма может не объявлять dcsset.
    ns = namespaces("xsi dcsset", "2.20") if settings is None else ""
    if settings is None:
        settings = choice_forms.list_settings(False)
    main = f"<MainTable>{table}</MainTable>" if table else ""
    return (f'<Settings{ns} xsi:type="DynamicList"><ManualQuery>false</ManualQuery>'
            f'<DynamicDataRead>true</DynamicDataRead>{main}{settings}</Settings>')


def document_list(owner, name, purpose, form=()):
    """Allocate the table and its columns first, then the Designer companion controls."""
    from form_controls import main_list_binding, table_command_bar

    taken = {n.get("name", "").casefold() for group in form if group.tag in ("ChildItems", "AutoCommandBar")
             for n in group.iter()}
    uid = 1 + max((int(n.get("id")) for group in form for n in group.iter() if n.get("id", "").isdigit()), default=0)

    def control(base):
        nonlocal uid
        candidate = base
        while candidate.casefold() in taken:
            candidate = base + str(uid)
            uid += 1
        taken.add(candidate.casefold())
        uid += 1
        return candidate, f'name="{candidate}" id="{uid-1}"'

    table, attrs = control("Список")
    fields = [("Дата", "Date")]
    if owner.findtext("Properties/NumberLength") != "0":
        fields.append(("Номер", "Number"))
    columns = [(control(table + label), key) for label, key in fields]
    binding = main_list_binding(name) if purpose == "LIST" else (
        f"<Representation>List</Representation><ChoiceMode>true</ChoiceMode><DataPath>{name}</DataPath>")
    parts = [
        f'<Table {attrs}>{binding}',
        '<AutoRefresh>false</AutoRefresh><AutoRefreshPeriod>60</AutoRefreshPeriod>',
        '<Period><v8:variant xsi:type="v8:StandardPeriodVariant">Custom</v8:variant>',
        '<v8:startDate>0001-01-01T00:00:00</v8:startDate><v8:endDate>0001-01-01T00:00:00</v8:endDate></Period>',
        '<ChoiceFoldersAndItems>Items</ChoiceFoldersAndItems><RestoreCurrentRow>false</RestoreCurrentRow>',
        '<TopLevelParent xsi:nil="true"/><ShowRoot>true</ShowRoot><AllowRootChoice>false</AllowRootChoice>',
        '<UpdateOnDataChange>Auto</UpdateOnDataChange><AllowGettingCurrentRowURL>true</AllowGettingCurrentRowURL>',
    ]

    def companions(base, bar=False):
        parts.append(f'<ContextMenu {control(base + "КонтекстноеМеню")[1]}/>')
        if bar:
            parts.append(table_command_bar(control(base + "КоманднаяПанель")[1], purpose == "LIST"))
        parts.append(f'<ExtendedTooltip {control(base + "РасширеннаяПодсказка")[1]}/>')

    companions(table, bar=True)
    for tag, suffix, source in (
        ("SearchStringAddition", "СтрокаПоиска", "SearchStringRepresentation"),
        ("ViewStatusAddition", "СостояниеПросмотра", "ViewStatusRepresentation"),
        ("SearchControlAddition", "УправлениеПоиском", "SearchControl"),
    ):
        base, attrs = control(table + suffix)
        parts.append(f'<{tag} {attrs}><AdditionSource><Item>{table}</Item><Type>{source}</Type></AdditionSource>')
        companions(base)
        parts.append(f"</{tag}>")
    parts.append("<ChildItems>")
    for (base, attrs), key in columns:
        parts.append(f'<LabelField {attrs}><DataPath>{name}.{key}</DataPath>')
        companions(base)
        parts.append("</LabelField>")
        uid += 1  # Designer reserves a third companion ID for a column.
    return "".join(parts) + "</ChildItems></Table>"


def build(spec, owner, version, ancestors=(), *, dump=None):
    purpose = purpose_for(spec, owner)
    if purpose != "CUSTOM" and (spec["kind"] != "Form" or purpose not in purposes_for(owner.tag)):
        raise ValueError(tr("Недопустимое назначение формы"))
    # 平台根据 TableDataType 只注册 Object 或 RecordManager，错误的类型会导致 XDTO 导入失败。
    if owner.tag == "Table":
        objects = owner.findtext("Properties/TableDataType") == "ObjectData"
        if (objects and purpose == "RECORD") or (not objects and purpose in ("OBJECT", "CHOICE")):
            raise ValueError(tr("Назначение формы не соответствует типу данных таблицы"))
    if purpose in ("FOLDER", "FOLDER_CHOICE") and owner.findtext("Properties/Hierarchical") != "true":
        raise ValueError(tr("Форма группы требует иерархического справочника или плана характеристик"))
    if purpose == "FOLDER_CHOICE":
        from standard_attributes import available

        if not available(owner, "IsFolder"):
            raise ValueError(tr("Для формы выбора группы включите у справочника иерархию групп и элементов"))
    name = owner.findtext("Properties/Name")
    main = "<Attributes/>"
    settings = controls = ""
    if purpose not in ("CUSTOM", "SAVE", "LOAD"):
        tag = owner.tag
        if tag == "Table":
            tag, name = "ExternalDataSourceTable", ".".join(ancestors)
        datatype = f"{tag}Object.{name}"
        attr = "Объект"
        tail = "" if tag in ("Report", "DataProcessor") or tag in EXTERNAL_FORMATS else "<SavedData>true</SavedData>"
        if purpose in ("LIST", "CHOICE", "FOLDER_CHOICE"):
            attr, datatype = "Список", "DynamicList"
            list_options = choice_forms.list_settings(purpose == "FOLDER_CHOICE")
            if purpose in choice_forms.PURPOSES:
                folder = purpose == "FOLDER_CHOICE"
                settings = f"<WindowOpeningMode>{choice_forms.opening_mode(version)}</WindowOpeningMode>"
                if folder:
                    settings += choice_forms.EXCLUDE_CREATE
                if "formFields" in spec:
                    controls = choice_forms.settings_group()
            tail = list_settings(reference(owner, ancestors), list_options)
            if tag == "Document" and "formFields" not in spec:
                controls = "<ChildItems>" + document_list(owner, attr, purpose) + "</ChildItems>"
        elif purpose == "RECORD":
            attr, datatype = "Запись", f"{tag}RecordManager.{name}"
        elif purpose == "RECORD_SET":
            attr, datatype = "Набор", f"{tag}RecordSet.{name}"
        elif tag in ("Catalog", "ChartOfCharacteristicTypes"):
            use = "Folders" if purpose == "FOLDER" else "Items"
            settings = f"<UseForFoldersAndItems>{use}</UseForFoldersAndItems>"
        elif tag == "Document":
            settings = ("<AutoTime>CurrentOrLast</AutoTime><UsePostingMode>Auto</UsePostingMode>"
                        "<RepostOnWrite>true</RepostOnWrite>")
        elif tag in ("Report", "ExternalReport"):
            settings = ("<ReportFormType>Main</ReportFormType><AutoShowState>Auto</AutoShowState>"
                        "<ReportResultViewMode>Auto</ReportResultViewMode>"
                        "<ViewModeApplicationOnSetReportResult>Auto</ViewModeApplicationOnSetReportResult>")
        main = (
            f'<Attributes><Attribute name="{attr}" id="1"><Type><v8:Type>cfg:{datatype}</v8:Type></Type>'
            f"<MainAttribute>true</MainAttribute>{tail}</Attribute></Attributes>"
        )
    raw = ext_xml(
        "Form", "http://v8.1c.ru/8.3/xcf/logform",
        "app cfg dcscor dcssch dcsset ent lf pal style sys v8 v8ui web win xr xs xsi",
        f'{settings}<AutoCommandBar name="ФормаКоманднаяПанель" id="-1"/>{controls}{main}',
        version, versioned=True,
    )
    if "formFields" in spec:
        if purpose in ("LIST", *choice_forms.PURPOSES):
            return _place_list_columns(raw, owner, attr, spec["formFields"], dump, purpose)
        return place_fields(raw, owner, spec["formFields"])
    return raw


def _attribute_kind(attr, document):
    types = attr.findall("Type/Type")
    if len(types) == 1:
        if types[0].text == f"cfg:DocumentObject.{document}":
            return "OBJECT"
        if types[0].text == "cfg:DynamicList" and attr.findtext("Settings/MainTable") == f"Document.{document}":
            return "LIST"
    return None


def _bound_table(form, name):
    return next((t for t in form.iter("Table") if t.findtext("DataPath") == name), None)


def document_purpose(raw, document):
    form = xml(raw)
    for attr in form.findall("Attributes/Attribute"):
        if attr.findtext("MainAttribute") != "true":
            continue
        kind = _attribute_kind(attr, document)
        if kind == "LIST":
            table = _bound_table(form, attr.get("name"))
            if table is not None and table.findtext("ChoiceMode") == "true":
                return "CHOICE"
        return kind or "CUSTOM"
    return "CUSTOM"


def change_document_purpose(raw, owner, purpose):
    """Patch only the main flags and list mode. Existing bindings keep their attribute names."""
    form = xml(raw)
    if form.tag != "Form" or owner.tag != "Document" or purpose not in ("CUSTOM", *PURPOSES["Document"]):
        raise ValueError(tr("Недопустимый тип формы документа"))
    document = owner.findtext("Properties/Name")
    attrs = form.findall("Attributes/Attribute")
    kind = "LIST" if purpose == "CHOICE" else purpose
    main = next((a for a in attrs if a.findtext("MainAttribute") == "true"), None)
    target = next((a for a in sorted(attrs, key=lambda a: a is not main)
                   if _attribute_kind(a, document) == kind), None)
    refs = {form: "0"}
    for parent in form.iter():
        for index, node in enumerate(parent):
            refs[node] = f"{refs[parent]}.{index}"
    spans = _spans(raw, set(refs.values()), whole=True)
    edits = []

    def put(parent, content, before=None):
        start, end = spans[refs[parent]]
        if before is not None:
            pos = spans[refs[before]][0]
        elif raw[end-2:end] == b"/>":
            edits.append((end-2, end, f">{content}</{parent.tag}>"))
            return
        else:
            pos = raw.rindex(b"</", start, end)
        edits.append((pos, pos, content))

    def flag(node, tag, value, before):
        old = node.find(tag)
        content = f"<{tag}>{str(value).lower()}</{tag}>"
        if old is None:
            put(node, content, before)
        else:
            edits.append((*spans[refs[old]], content))

    def append(section, content, following):
        container = form.find(section)
        if container is None:
            anchor = next((n for n in form if n.tag in following), None)
            put(form, f"<{section}>{content}</{section}>", anchor)
        else:
            put(container, content)

    for attr in attrs:
        if attr is not target and attr.findtext("MainAttribute") == "true":
            flag(attr, "MainAttribute", False, None)
    if target is not None:
        name = target.get("name")
        if target is not main:
            flag(target, "MainAttribute", True, next((n for n in target if n.tag in ("SavedData","Settings")), None))
    elif kind != "CUSTOM":
        name = "Объект" if kind == "OBJECT" else "Список"
        if any(a.get("name", "").casefold() == name.casefold() for a in attrs):
            raise ValueError(tr("Реквизит «{name}» уже имеет другой тип. Изменение отменено.", {'name': format(name)}))
        uid = max((int(a.get("id", 0)) for a in attrs), default=0) + 1
        datatype = f"DocumentObject.{document}" if kind == "OBJECT" else "DynamicList"
        tail = ("<SavedData>true</SavedData>" if kind == "OBJECT" else
                list_settings("Document." + document))
        append("Attributes", f'<Attribute name="{name}" id="{uid}"><Type><v8:Type>cfg:{datatype}</v8:Type></Type>'
               f'<MainAttribute>true</MainAttribute>{tail}</Attribute>', ("Commands","Parameters","CommandInterface","BaseForm"))
    if kind == "LIST":
        table = _bound_table(form, name)
        if table is not None:
            flag(table, "ChoiceMode", purpose == "CHOICE", table.find("DataPath"))
        else:
            if not re.fullmatch(r"[^\W\d]\w*", name):
                raise ValueError(tr("Недопустимое имя реквизита списка"))
            append("ChildItems", document_list(owner, name, purpose, form),
                   ("Attributes","Commands","Parameters","CommandInterface","BaseForm"))
    for start, end, text in sorted(edits, key=lambda e:e[0], reverse=True):
        raw = raw[:start] + text.encode() + raw[end:]
    if document_purpose(raw, document) != purpose:
        raise ValueError(tr("Не удалось изменить тип формы"))
    return raw


def catalog_fields(owner):
    if owner.tag != "Catalog":
        raise ValueError(tr("Нужна форма элемента справочника"))
    result = []
    for key, name in (("CodeLength", "Код"), ("DescriptionLength", "Наименование")):
        if owner.findtext("Properties/" + key) != "0":
            result.append(name)
    for kind in ("Attribute", "TabularSection"):
        result.extend(p.findtext("Name") for p in owner.findall(f"ChildObjects/{kind}/Properties"))
    return result


def wizard_fields(owner, dump):
    """Fields of the form wizard by purpose. A value storage cannot be shown on a form."""
    import dynamic_list
    from standard_attributes import available

    def children(kind):
        return [p.findtext("Name") for p in owner.findall(f"ChildObjects/{kind}/Properties")
                if not any(t.text == "v8:ValueStorage" for t in p.findall("Type/Type"))]

    source = owner
    if owner.tag != "Table" and owner.findtext("Properties/ObjectBelonging") == "Adopted":
        source = dynamic_list.source(dump, reference(owner, ()))
    columns = choice_forms.fields(owner, source)
    result = dict(CHOICE=columns)
    if owner.tag == "Document":
        standard = ["Номер"] if available(owner, "Number") else []
        result["OBJECT"] = [*standard, "Дата", *children("Attribute"), *children("TabularSection")]
    if owner.tag == "Catalog":
        result.update(OBJECT=catalog_fields(owner), LIST=columns)
    elif owner.tag == "ChartOfAccounts":
        result["LIST"] = columns
    if "FOLDER_CHOICE" in purposes_for(owner.tag) and available(owner, "IsFolder"):
        result["FOLDER_CHOICE"] = columns
    return result


def _validate_field_selection(names):
    if not isinstance(names, list) or not 1 <= len(names) <= 128:
        raise ValueError(tr("Выберите от 1 до 128 полей"))


def _place_list_columns(raw, owner, attribute, names, dump, purpose):
    from form_elements import data_path, data_paths, place

    _validate_field_selection(names)
    available = data_paths(xml(raw), owner, dump)
    selected = {attribute: dict(available[attribute], mainList=True)}
    # 动态列表的字段路径不同于对象属性。筛选公共布局生成器的字段后再按请求顺序生成整张表。
    for name in names:
        if not isinstance(name, str):
            raise ValueError(tr("Укажите имя колонки списка"))
        path = data_path(attribute + "." + name, available)
        field = available.get(path)
        if not field or field["table"] != attribute:
            raise ValueError(tr("Нет такой колонки списка — {name}", {"name": name}))
        if path in selected:
            raise ValueError(tr("Поле уже размещено — {name}", {"name": name}))
        selected[path] = field
    if purpose in choice_forms.PURPOSES:
        selected[attribute].update(title="", choice=choice_forms.options(owner, purpose == "FOLDER_CHOICE", wizard=True))
        preferred = {"Document": "Date", "Task": "Number", "BusinessProcess": "Number"}.get(owner.tag, "Description")
        default = attribute + "." + preferred
        if default not in selected:
            default = list(selected)[1]
        for path, field in selected.items():
            if path != attribute:
                field.update(title="", defaultItem=path == default or (
                    owner.tag == "ChartOfCharacteristicTypes" and path == attribute + ".Code"))
    result, _ = place(raw, dict(dataPath=attribute), selected)
    return result


def place_fields(raw, owner, names):
    # 向导与拖放共用布局规则，表格必须连同其列和数据路径一起生成。
    from form_elements import data_path, data_paths, place

    form = xml(raw)
    catalog = owner.tag == "Catalog"
    allowed = catalog_fields(owner) if catalog else None
    main = next((a for a in form.findall("Attributes/Attribute")
                 if a.findtext("MainAttribute") == "true"), None)
    expected = f"cfg:{owner.tag}Object." + owner.findtext("Properties/Name")
    if form.tag != "Form" or main is None or main.findtext("Type/Type") != expected:
        raise ValueError(tr("Требуется форма с главным реквизитом объекта"))
    _validate_field_selection(names)
    paths = {(e.text or "").casefold() for e in form.findall("ChildItems//DataPath")}
    available = data_paths(form, owner)
    # 向导生成标准行号列，拖放单个属性时仍按用户选择生成。
    suffix = "НомерСтроки"
    numbers = {
        key + ".LineNumber": dict(table=key, kind="LabelField", title="N", enum=False,
                                  controlName=key.split(".")[-1][:80-len(suffix)] + suffix)
        for key, entry in available.items() if entry["kind"] == "Table" and entry["member"]
    }
    # Повторное слияние оставляет номер строки первой колонкой со значениями мастера.
    available = numbers | available | numbers
    for name in names:
        if not isinstance(name, str) or (catalog and name not in allowed):
            raise ValueError(tr("Нет такого реквизита или табличной части"))
        path = data_path(main.get("name") + "." + name, available)
        field = available.get(path)
        if field is None or field["table"]:
            raise ValueError(tr("Нет такого реквизита или табличной части — {name}", {"name": name}))
        if path.casefold() in paths:
            raise ValueError(tr("Поле уже размещено — {name}", {'name': name}))
        paths.add(path.casefold())
        spec = dict(dataPath=path)
        if catalog:
            spec["name"] = name
        raw, _ = place(raw, spec, available)
    return raw


def set_default(raw, spec, ancestors=()):
    root = xml(raw)
    owner = root[0]
    if spec["kind"] == "Template" and spec.get("templateType") == "DataCompositionSchema":
        # The descriptor and its registration are published together by creation.create.
        return _write_schema(raw, owner, f"{reference(owner, ancestors)}.Template.{spec['name']}", root.get("version"))
    prop = slot(owner.tag, purpose_for(spec, owner))
    if not prop or spec["kind"] != "Form":
        raise ValueError(tr("У назначения нет основной формы"))
    value = f"{reference(owner, ancestors)}.Form.{spec['name']}"
    return _write_default(raw, owner, prop, value)


def patch_report_schema(dump, raw, value):
    from creation import owner_chain

    root = xml(raw)
    if not dump or dump.external or root.tag != "MetaDataObject" or len(root) != 1 or root[0].tag != "Report":
        raise ValueError(tr("Выберите отчёт конфигурации или расширения"))
    owner = root[0]
    name = existing_name(owner.findtext("Properties/Name"))
    owner_chain(dump, f"Reports/{name}.xml")
    if value:
        template = value.split(".")[-1]
        if (value != f"Report.{name}.Template.{template}" or
                sum(t.text == template for t in owner.findall("ChildObjects/Template")) != 1):
            raise ValueError(tr("Выберите макет СКД этого отчёта"))
        rel = f"Reports/{name}/Templates/{existing_name(template)}.xml"
        path = dump.path(rel)
        if path != dump.root / rel or not path.is_file():
            raise ValueError(tr("Не найдено описание макета"))
        item = xml(path)[0]
        if (item.tag != "Template" or item.findtext("Properties/Name") != template or
                item.findtext("Properties/TemplateType") != "DataCompositionSchema"):
            raise ValueError(tr("Выберите макет СКД этого отчёта"))
    return _write_schema(raw, owner, value, root.get("version"))


def _write_schema(raw, owner, value, version):
    from creation import insert

    if owner.tag != "Report":
        raise ValueError(tr("Выберите отчёт конфигурации или расширения"))
    fields = owner.find("Properties")
    if fields.findtext("ObjectBelonging") == "Adopted":
        raise ValueError(tr("Нельзя менять основную схему заимствованного отчёта"))
    current = fields.findall(MAIN_DCS)
    if current:
        if len(current) != 1 or len(current[0]) or current[0].attrib:
            raise ValueError(tr("Сложное содержимое свойства доступно только для просмотра"))
        return _write_default(raw, owner, MAIN_DCS, value)
    if not value:
        return raw
    order = list(initial_values("Report", fields.findtext("Name"), None, version, False))
    later = order[order.index(MAIN_DCS) + 1:]
    before = next((i for i, field in enumerate(fields) if field.tag in later), None)
    ref = "0.0." + str(list(owner).index(fields))
    return insert(raw, ref, f"<{MAIN_DCS}>{escape(value)}</{MAIN_DCS}>", before, container="Properties")


def _write_default(raw, owner, prop, value):
    fields = owner.find("Properties")
    text = (f"<{prop}>{escape(value)}</{prop}>" if value else f"<{prop}/>").encode()
    key = "0.0." + str(list(owner).index(fields))
    current = fields.find(prop)
    if current is not None:
        key += "." + str(list(fields).index(current))
        start, end = _spans(raw, {key}, whole=True)[key]
    else:
        a, b = _spans(raw, {key}, whole=True)[key]
        start = end = raw.rindex(b"</Properties>", a, b)
        text = b"\t" + text + b"\r\n\t\t"
    return raw[:start] + text + raw[end:]


def default_slots_by_purpose(owner):
    purposes = purposes_for(owner.tag)
    if owner.tag == "Table":
        purposes = ("OBJECT", "LIST", "CHOICE") if owner.findtext("Properties/TableDataType") == "ObjectData" else ("RECORD", "LIST")
    order = ("OBJECT", "FOLDER", "RECORD", "LIST", "CHOICE", "FOLDER_CHOICE", "SAVE", "LOAD")
    return {p: slot(owner.tag, p) for p in order if p in purposes}


def default_slots(owner):
    return list(dict.fromkeys(default_slots_by_purpose(owner).values()))


def patch_forms(raw, settings, ancestors):
    owner = xml(raw)[0]
    if not isinstance(settings, dict) or not settings or set(settings) - {"order", "defaults"}:
        raise ValueError(tr("Неверные настройки форм"))
    children = owner.find("ChildObjects")
    names = [e.text for e in children.findall("Form")]
    if len(names) != len(set(names)):
        raise ValueError(tr("Имена форм в объекте повторяются"))
    if "order" in settings:
        order = settings["order"]
        if not isinstance(order, list) or len(order) != len(names) or set(order) != set(names):
            raise ValueError(tr("Изменился список форм объекта"))
        base = "0.0." + str(list(owner).index(children))
        refs = {e.text: f"{base}.{i}" for i, e in enumerate(children) if e.tag == "Form"}
        spans = _spans(raw, set(refs.values()), whole=True)
        source = raw
        for old, new in reversed(list(zip(names, order))):
            start, end = spans[refs[old]]
            a, b = spans[refs[new]]
            raw = raw[:start] + source[a:b] + raw[end:]
    defaults = settings.get("defaults", {})
    if not isinstance(defaults, dict) or set(defaults) - set(default_slots(owner)):
        raise ValueError(tr("У объекта нет такого назначения формы"))
    prefix = reference(owner, ancestors) + ".Form."
    for prop, name in defaults.items():
        if not isinstance(name, str) or (name and name not in names):
            raise ValueError(tr("Выберите форму этого объекта"))
        raw = _write_default(raw, xml(raw)[0], prop, prefix + name if name else "")
    return raw
