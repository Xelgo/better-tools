"""Managed choice forms. Designer stores the choice mode on the bound table."""

from xml.sax.saxutils import escape

from language import tr

PURPOSES = ("CHOICE", "FOLDER_CHOICE")
EXCLUDE_CREATE = "<CommandSet><ExcludedCommand>Create</ExcludedCommand></CommandSet>"
USER_GROUP = "СписокКомпоновщикНастроекПользовательскиеНастройки"
# Standard user setting IDs shared by Designer forms, independent of the metadata UUID.
SETTINGS = {
    "filter": "dfcece9d-5077-440b-b6b3-45a5cb4538eb",
    "order": "88619765-ccb3-46c6-ac52-38e9c992ebd4",
    "conditionalAppearance": "b75fecce-942b-4aed-abc9-e6a02e460fb3",
}
ITEMS_ID = "911b6018-f537-43e8-a417-da56b22f9aec"
STANDARD = {
    "Catalog": ("Code", "Description"),
    "Document": ("Date", "Number"),
    "Enum": ("Ref",),
    "Task": ("Number", "Description", "Date", "Executed", "BusinessProcess", "RoutePoint"),
    "BusinessProcess": ("Number", "Date", "Completed", "HeadTask", "Started"),
}


def fields(owner, source):
    """Keep only standard fields available on this owner and direct displayable attributes."""
    from dynamic_list import table_fields

    available = table_fields(source)
    standard = STANDARD.get(owner.tag, ("Code", "Description"))
    result = [available[k][0] for k in standard if k in available]
    for child in owner.findall("ChildObjects/*"):
        if child.tag in ("Attribute", "AddressingAttribute", "Field"):
            props = child.find("Properties")
            if props is not None and not any(t.text == "v8:ValueStorage" for t in props.findall("Type/Type")):
                name = props.findtext("Name")
                if name in available:
                    result.append(name)
    return result


def optional_fields(owner):
    """Additional unchecked columns in Designer. Catalogs share their field list with LIST."""
    from dynamic_list import table_fields

    if owner.tag in ("Catalog", "Enum"):
        return []
    available = table_fields(owner)
    optional = {
        "Document": ("Ref", "Posted", "DeletionMark"),
        "ChartOfAccounts": ("Ref", "Predefined", "PredefinedDataName", "Parent", "DeletionMark", "Type", "OffBalance"),
        "ChartOfCharacteristicTypes": ("Ref", "Parent", "ValueType", "DeletionMark", "Predefined", "PredefinedDataName"),
        "ChartOfCalculationTypes": ("Ref", "DeletionMark", "Predefined", "PredefinedDataName"),
        "ExchangePlan": ("Ref", "DeletionMark", "ThisNode", "SentNo", "ReceivedNo", "ExchangeDate"),
        "Table": ("Ref",),
    }
    keys = optional.get(owner.tag, ("Ref", "DeletionMark"))
    if owner.tag == "ChartOfAccounts":
        # Designer offers account flags unchecked. Extra dimension flags belong to a different table.
        keys += tuple(p.text for p in owner.findall("ChildObjects/AccountingFlag/Properties/Name"))
    return [available[k][0] for k in keys if k in available]


def list_settings(folder):
    folders = (
        '<dcsset:item xsi:type="dcsset:FilterItemComparison">'
        '<dcsset:left xsi:type="dcscor:Field">IsFolder</dcsset:left>'
        '<dcsset:comparisonType>Equal</dcsset:comparisonType>'
        '<dcsset:right xsi:type="xs:boolean">true</dcsset:right></dcsset:item>'
    ) if folder else ""
    sections = "".join(
        f'<dcsset:{tag}>{folders if tag == "filter" else ""}<dcsset:viewMode>Normal</dcsset:viewMode>'
        f'<dcsset:userSettingID>{uid}</dcsset:userSettingID></dcsset:{tag}>' for tag, uid in SETTINGS.items())
    return (f"<ListSettings>{sections}<dcsset:itemsViewMode>Normal</dcsset:itemsViewMode>"
            f"<dcsset:itemsUserSettingID>{ITEMS_ID}</dcsset:itemsUserSettingID></ListSettings>")


def settings_group():
    title = escape(tr("Группа пользовательских настроек"))
    return (f'<ChildItems><UsualGroup name="{USER_GROUP}" id="1">'
            f'<Title><v8:item><v8:lang>ru</v8:lang><v8:content>{title}</v8:content></v8:item></Title>'
            '<VerticalStretch>false</VerticalStretch><Group>Vertical</Group>'
            '<Representation>WeakSeparation</Representation><ShowTitle>false</ShowTitle>'
            f'<ExtendedTooltip name="{USER_GROUP}РасширеннаяПодсказка" id="2"/></UsualGroup></ChildItems>')


def options(owner, folder, *, wizard=False):
    return dict(folder=folder, wizard=wizard, kind=owner.tag,
                hierarchical=owner.findtext("Properties/Hierarchical") == "true")


def mark_main(form, owner, reference, name, available):
    """A saved form descriptor says only 'Managed'. Compare the complete default references."""
    target = f"{reference}.Form.{name}".casefold()
    props = owner.find("Properties")
    if props is None:
        return
    # A form that also serves as the list must open the card on a double click.
    if props.findtext("DefaultListForm", "").casefold() == target:
        return
    choice = props.findtext("DefaultChoiceForm", "").casefold() == target
    folder = not choice and props.findtext("DefaultFolderChoiceForm", "").casefold() == target
    for attr in form.findall("Attributes/Attribute"):
        key = attr.get("name")
        if (key not in available or attr.findtext("MainAttribute") != "true"
                or attr.findtext("Settings/MainTable", "").casefold() != reference.casefold()
                or attr.findtext("Type/Type", "").split(":")[-1] != "DynamicList"
                or any(t.findtext("DataPath") == key for t in form.iter("Table"))):
            continue
        # An unassigned, empty wizard form retains its opening mode and list settings.
        settings = attr.find("Settings/ListSettings")
        if not (choice or folder):
            if (form.findtext("WindowOpeningMode") != "LockOwner" or settings is None
                    or settings.findtext("itemsUserSettingID") != ITEMS_ID):
                continue
            folder = settings.findtext("filter/item/left") == "IsFolder"
        available[key].update(mainList=True, choice=options(owner, folder))


def binding(path, choice):
    folder = choice["folder"]
    tree = choice["hierarchical"]
    enum = choice["kind"] == "Enum"
    mode = "<Representation>Tree</Representation>" if folder else (
        "" if tree else "<Representation>List</Representation>")
    header = "<Header>false</Header>" if folder or enum else ""
    lines = "<HorizontalLinesBWA>false</HorizontalLinesBWA><VerticalLinesBWA>false</VerticalLinesBWA>" if folder else ""
    drag = "<EnableDrag>true</EnableDrag>" if tree or choice["kind"] == "ChartOfAccounts" else ""
    picture = ("~" if enum else "") + escape(path) + ".DefaultPicture"
    group = f"<UserSettingsGroup>{USER_GROUP}</UserSettingsGroup>" if choice["wizard"] else ""
    return (
        f"{mode}<CommandBarLocation>None</CommandBarLocation><DefaultItem>true</DefaultItem>"
        f"<ChoiceMode>true</ChoiceMode>{header}{lines}<InitialTreeView>ExpandTopLevel</InitialTreeView>"
        f"<EnableStartDrag>true</EnableStartDrag>{drag}<DataPath>{escape(path)}</DataPath>"
        f'<RowPictureDataPath>{picture}</RowPictureDataPath>{EXCLUDE_CREATE if folder else ""}'
        '<ShowCommandBar>false</ShowCommandBar><AutoRefresh>false</AutoRefresh><AutoRefreshPeriod>60</AutoRefreshPeriod>'
        '<Period><v8:variant xsi:type="v8:StandardPeriodVariant">Custom</v8:variant>'
        '<v8:startDate>0001-01-01T00:00:00</v8:startDate><v8:endDate>0001-01-01T00:00:00</v8:endDate></Period>'
        f'<ChoiceFoldersAndItems>{"Folders" if folder else "Items"}</ChoiceFoldersAndItems>'
        '<RestoreCurrentRow>false</RestoreCurrentRow><TopLevelParent xsi:nil="true"/><ShowRoot>true</ShowRoot>'
        f'<AllowRootChoice>{str(folder).lower()}</AllowRootChoice><UpdateOnDataChange>Auto</UpdateOnDataChange>'
        f'{group}<AllowGettingCurrentRowURL>true</AllowGettingCurrentRowURL>'
    )
