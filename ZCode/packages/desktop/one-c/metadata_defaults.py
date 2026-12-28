"""Ordered Designer properties for newly created metadata. No existing XML is rewritten here."""

from xml_profiles import defaults

# 平台导出按对象种类排列属性；相同的片段在不同种类中也可能出现在不同位置。
LIST = dict(ListPresentation="", ExtendedListPresentation="", Explanation="")
OBJECT = dict(ObjectPresentation="", ExtendedObjectPresentation="", **LIST)
RECORD = dict(RecordPresentation="", ExtendedRecordPresentation="", **LIST)
HISTORY = dict(DataHistory="DontUse", UpdateDataHistoryImmediatelyAfterWrite="false",
               ExecuteAfterWriteDataHistoryVersionProcessing="false")
LOCK = dict(DataLockFields="", DataLockControlMode="Managed")
SEARCH = dict(SearchStringModeOnInputByString="Begin", FullTextSearchOnInputByString="DontUse",
              ChoiceDataGetModeOnInputByString="Directly")
CHOICE = dict(EditType="InDialog", QuickChoice="false", ChoiceMode="BothWays", InputByString="")
NUMBER = dict(NumberType="String", NumberLength="9", NumberAllowedLength="Variable")
CODE = dict(CodeLength="9", DescriptionLength="25", CodeType="String", CodeAllowedLength="Variable")
CODES = dict(CodeLength="9", CodeAllowedLength="Variable", DescriptionLength="25")
AUTO = dict(CheckUnique="true", Autonumbering="true")
PRESENTATION = dict(DefaultPresentation="AsDescription", Characteristics="", PredefinedDataUpdate="Auto")
PARAMETER = dict(CommandParameterType="", ParameterUseMode="Single", ModifiesData="false")
COMMAND = dict(Representation="Auto", ToolTip="", Picture="", Shortcut="")
INPUT_ATTRIBUTES = {
    "Catalog": ("Description", "Code"),
    "ChartOfAccounts": ("Description", "Code"),
    "ChartOfCalculationTypes": ("Description", "Code"),
    "ChartOfCharacteristicTypes": ("Description", "Code"),
    "ExchangePlan": ("Description", "Code"),
    "Document": ("Number",),
    "BusinessProcess": ("Number",),
    "Task": ("Description", "Number"),
}


def forms(*roles):
    return {prefix + role + "Form": "" for prefix in ("Default", "Auxiliary") for role in roles}


CARD = forms("Object", "List", "Choice")
FOLDERS = forms("Object", "Folder", "List", "Choice", "FolderChoice")

DESCRIPTORS = {
    "Catalog": dict(
        Hierarchical="false", HierarchyType="HierarchyFoldersAndItems", LimitLevelCount="false",
        LevelCount="2", FoldersOnTop="true", UseStandardCommands="true", Owners="", SubordinationUse="ToItems",
        **CODE, CodeSeries="WholeCatalog", **AUTO, **PRESENTATION, **CHOICE, **SEARCH, **FOLDERS,
        IncludeHelpInContents="false", BasedOn="", **LOCK, FullTextSearch="DontUse", **OBJECT,
        CreateOnInput="Use", ChoiceHistoryOnInput="Auto", **HISTORY,
    ),
    "DocumentNumerator": dict(**NUMBER, NumberPeriodicity="Nonperiodical", CheckUnique="true"),
    "Document": dict(
        UseStandardCommands="true", Numerator="", **NUMBER, NumberPeriodicity="Nonperiodical", **AUTO,
        Characteristics="", BasedOn="", InputByString="", CreateOnInput="Use", **SEARCH, **CARD,
        Posting="Allow", RealTimePosting="Allow", RegisterRecordsDeletion="AutoDeleteOnUnpost",
        RegisterRecordsWritingOnPost="WriteSelected", SequenceFilling="AutoFill", RegisterRecords="",
        PostInPrivilegedMode="true", UnpostInPrivilegedMode="true", IncludeHelpInContents="false",
        **LOCK, FullTextSearch="DontUse", **OBJECT, ChoiceHistoryOnInput="Auto", **HISTORY,
    ),
    "DocumentJournal": dict(**forms(""), UseStandardCommands="true", RegisteredDocuments="",
                            IncludeHelpInContents="false", **LIST),
    "Sequence": dict(MoveBoundaryOnPosting="Move", Documents="", RegisterRecords="", DataLockControlMode="Managed"),
    "Enum": dict(UseStandardCommands="false", Characteristics="", QuickChoice="true", ChoiceMode="BothWays",
                 **forms("List", "Choice"), **LIST, ChoiceHistoryOnInput="Auto"),
    "ExchangePlan": dict(
        UseStandardCommands="true", **CODES, DefaultPresentation="AsDescription", **CHOICE, **SEARCH, **CARD,
        Characteristics="", BasedOn="", DistributedInfoBase="false", IncludeConfigurationExtensions="false",
        CreateOnInput="DontUse", ChoiceHistoryOnInput="Auto", IncludeHelpInContents="false",
        **LOCK, FullTextSearch="Use", **OBJECT, **HISTORY,
    ),
    "ChartOfAccounts": dict(
        UseStandardCommands="true", IncludeHelpInContents="false", BasedOn="", ExtDimensionTypes="",
        MaxExtDimensionCount="0", CodeMask="", CodeLength="9", DescriptionLength="25",
        CodeSeries="WholeChartOfAccounts", CheckUnique="true", **PRESENTATION, **CHOICE, **SEARCH,
        CreateOnInput="DontUse", ChoiceHistoryOnInput="Auto", **CARD, AutoOrderByCode="false",
        OrderLength="0", **LOCK, FullTextSearch="Use", **HISTORY, **OBJECT,
    ),
    "ChartOfCalculationTypes": dict(
        UseStandardCommands="true", **CODE, DefaultPresentation="AsDescription", **CHOICE, **SEARCH,
        CreateOnInput="DontUse", ChoiceHistoryOnInput="Auto", **CARD, BasedOn="",
        DependenceOnCalculationTypes="DontUse", BaseCalculationTypes="", ActionPeriodUse="false",
        Characteristics="", PredefinedDataUpdate="Auto", IncludeHelpInContents="false",
        **LOCK, FullTextSearch="Use", **OBJECT, **HISTORY,
    ),
    "ChartOfCharacteristicTypes": dict(
        UseStandardCommands="true", IncludeHelpInContents="false", CharacteristicExtValues="", Type="",
        Hierarchical="false", FoldersOnTop="true", **CODES, CodeSeries="WholeCharacteristicKind",
        **AUTO, **PRESENTATION, **CHOICE, CreateOnInput="DontUse", SearchStringModeOnInputByString="Begin",
        ChoiceDataGetModeOnInputByString="Directly", FullTextSearchOnInputByString="DontUse",
        ChoiceHistoryOnInput="Auto", **FOLDERS, BasedOn="", **LOCK, FullTextSearch="Use", **OBJECT, **HISTORY,
    ),
    "InformationRegister": dict(
        UseStandardCommands="true", EditType="InDialog", **forms("Record", "List"),
        InformationRegisterPeriodicity="Nonperiodical", WriteMode="Independent", MainFilterOnPeriod="false",
        IncludeHelpInContents="false", DataLockControlMode="Managed", FullTextSearch="DontUse",
        EnableTotalsSliceFirst="false", EnableTotalsSliceLast="false", **RECORD, **HISTORY,
    ),
    "AccumulationRegister": dict(
        UseStandardCommands="true", **forms("List"), RegisterType="Balance", IncludeHelpInContents="false",
        DataLockControlMode="Managed", FullTextSearch="DontUse", EnableTotalsSplitting="false", **LIST,
    ),
    "AccountingRegister": dict(
        UseStandardCommands="true", IncludeHelpInContents="false", ChartOfAccounts="", Correspondence="false",
        PeriodAdjustmentLength="0", **forms("List"), DataLockControlMode="Managed", EnableTotalsSplitting="false",
        FullTextSearch="DontUse", **LIST,
    ),
    "CalculationRegister": dict(
        UseStandardCommands="true", **forms("List"), Periodicity="Month", ActionPeriod="false", BasePeriod="false",
        Schedule="", ScheduleValue="", ScheduleDate="", ChartOfCalculationTypes="", IncludeHelpInContents="false",
        DataLockControlMode="Managed", FullTextSearch="DontUse", **LIST,
    ),
    "BusinessProcess": dict(
        UseStandardCommands="true", EditType="InDialog", InputByString="", CreateOnInput="DontUse",
        SearchStringModeOnInputByString="Begin", ChoiceDataGetModeOnInputByString="Directly",
        FullTextSearchOnInputByString="DontUse", **CARD, ChoiceHistoryOnInput="Auto", **NUMBER,
        CheckUnique="true", Characteristics="", Autonumbering="true", BasedOn="", NumberPeriodicity="Nonperiodical",
        Task="", CreateTaskInPrivilegedMode="true", **LOCK, IncludeHelpInContents="false", FullTextSearch="Use",
        **OBJECT, **HISTORY,
    ),
    "Task": dict(
        UseStandardCommands="true", **NUMBER, **AUTO, TaskNumberAutoPrefix="DontUse", DescriptionLength="25",
        Addressing="", MainAddressingAttribute="", CurrentPerformer="", BasedOn="", Characteristics="",
        DefaultPresentation="AsDescription", EditType="InDialog", InputByString="", **SEARCH, CreateOnInput="DontUse",
        **CARD, ChoiceHistoryOnInput="Auto", IncludeHelpInContents="false", **LOCK, FullTextSearch="Use",
        **OBJECT, **HISTORY,
    ),
    "CommonModule": dict(Global="false", ClientManagedApplication="false", Server="true", ExternalConnection="false",
                         ClientOrdinaryApplication="false", ServerCall="false", Privileged="false",
                         ReturnValuesReuse="DontUse"),
    "CommonCommand": dict(Group="NavigationPanelOrdinary", **COMMAND, IncludeHelpInContents="false", **PARAMETER,
                          OnMainServerUnavalableBehavior="Auto"),
    "Command": dict(Group="NavigationPanelOrdinary", **PARAMETER, **COMMAND, OnMainServerUnavalableBehavior="Auto"),
    "CommandGroup": dict(Representation="Auto", ToolTip="", Picture="", Category="NavigationPanel"),
    "FunctionalOption": dict(Location="", PrivilegedGetMode="true", Content=""),
    "FunctionalOptionsParameter": dict(Use=""),
    "SettingsStorage": forms("Save", "Load"),
    "Bot": dict(Predefined="true", Picture=""),
    "Interface": dict(Switchable="true"),
    "StyleItem": dict(Type="Color", Value="#000000"),
    "PaletteColor": dict(Color="#000000"),
    "IntegrationService": dict(ExternalIntegrationServiceAddress=""),
    "WSReference": dict(LocationURL=""),
    "WebSocketClient": dict(Predefined="false", AutoConnect="false", ServerURL="", User="", Password="",
                            Headers="", UseOSProxy="false", UseOSAuthentication="false", Timeout="30"),
    "ExternalDataSource": dict(DataLockControlMode="Automatic"),
    "Recalculation": dict(DataLockControlMode="Managed"),
    "Function": dict(ReturnValue="true", Type="", ExpressionInDataSource=""),
    "Column": dict(Indexing="DontIndex", References=""),
    "DataProcessor": dict(UseStandardCommands="true", **forms(""), IncludeHelpInContents="false",
                          ExtendedPresentation="", Explanation=""),
}


EXTERNAL_OWNERS = {"ExternalReport": "Report", "ExternalDataProcessor": "DataProcessor"}


def data_field(kind, owner, name, in_section):
    transient = EXTERNAL_OWNERS.get(owner, owner) in ("Report", "DataProcessor")
    hierarchical = owner in ("Catalog", "ChartOfCharacteristicTypes")
    if kind == "TabularSection":
        values = dict(ToolTip="", FillChecking="DontCheck")
        if hierarchical:
            values["Use"] = "ForItem"
        if not transient:
            values["LineNumberLength"] = "9"
        return values
    if kind == "Dimension" and owner == "Sequence":
        return dict(DocumentMap="", RegisterRecordsMap="")
    if kind == "Dimension" and owner == "Recalculation":
        return dict(LeadingRegisterData="")

    values = {}
    if kind == "Constant":
        values.update(UseStandardCommands="true", DefaultForm="", ExtendedPresentation="", Explanation="")
    values.update(PasswordMode="false", Format="", EditFormat="", ToolTip="", MarkNegatives="false",
                  Mask="", MultiLine="false")
    if kind == "Resource" and owner == "Cube":
        values.update(ChoiceParameterLinks="", ChoiceParameters="", QuickChoice="Auto", ChoiceForm="",
                      ExtendedEdit="false", NameInDataSource=name)
        return values
    values.update(ExtendedEdit="false", MinValue="", MaxValue="")
    # 临时对象只有表格行带填充值，持久对象恰好相反。
    if kind != "Constant" and transient == in_section and owner not in (
        "AccountingRegister", "AccumulationRegister", "CalculationRegister"
    ):
        values.update(FillFromFillingValue="false", FillValue="")
    values["FillChecking"] = "DontCheck"
    if kind != "Field":
        values["ChoiceFoldersAndItems"] = "Items"
    values.update(ChoiceParameterLinks="", ChoiceParameters="", QuickChoice="Auto")
    if kind != "Constant":
        values["CreateOnInput"] = "Auto"
    if kind == "Field":
        values.update(ChoiceHistoryOnInput="Auto", ChoiceForm="", NameInDataSource=name, ReadOnly="false",
                      AllowNull="true" if owner == "DimensionTable" else "false")
        return values
    values.update(ChoiceForm="", LinkByType="", ChoiceHistoryOnInput="Auto")
    if kind == "Constant":
        values.update(DataLockControlMode="Managed", **HISTORY)
        return values
    if transient or owner == "Cube":
        return values
    if kind in ("AccountingFlag", "ExtDimensionAccountingFlag"):
        values["DataHistory"] = "Use"
        return values
    if kind == "CommonAttribute":
        values.update(Content="", AutoUse="DontUse", DataSeparation="DontUse", SeparatedDataUse="Independently",
                      DataSeparationValue="", DataSeparationUse="", ConditionalSeparation="", UsersSeparation="DontUse",
                      AuthenticationSeparation="DontUse", ConfigurationExtensionsSeparation="DontUse")
    if owner == "AccountingRegister" and kind in ("Dimension", "Resource"):
        values.update(Balance="true", AccountingFlag="")
        if kind == "Resource":
            values["ExtDimensionAccountingFlag"] = ""
    if kind == "Dimension":
        if owner == "InformationRegister":
            values.update(Master="false", MainFilter="true")
        values["DenyIncompleteValues"] = "false"
        if owner == "CalculationRegister":
            values["BaseDimension"] = "false"
    if owner == "CalculationRegister" and kind != "Resource":
        values["ScheduleLink"] = ""
    if owner == "Catalog" and not in_section:
        values["Use"] = "ForItem"
    if kind != "Resource" or owner == "InformationRegister":
        values["Indexing"] = "DontIndex"
    if owner == "ChartOfCharacteristicTypes" and not in_section:
        values["Use"] = "ForItem"
    if kind == "AddressingAttribute":
        values["AddressingDimension"] = ""
    values["FullTextSearch"] = "Use"
    if owner not in ("AccountingRegister", "AccumulationRegister", "CalculationRegister"):
        values["DataHistory"] = "Use"
    if kind == "Dimension" and owner == "AccumulationRegister":
        values["UseInTotals"] = "true"
    if kind == "Dimension" and owner == "InformationRegister":
        values["TypeReductionMode"] = "TransformValues"
    return values


HTTP_DEFAULTS = {"ReuseSessions": "AutoUse", "SessionMaxAge": "20"}


def initial_values(kind, name, owner, version, in_section):
    return defaults(kind, base_values(kind, name, owner, in_section), version)


def base_values(kind, name, owner, in_section):
    if kind in DESCRIPTORS:
        return DESCRIPTORS[kind]
    if kind in {"Attribute", "Dimension", "Resource", "AddressingAttribute", "CommonAttribute", "Constant",
                "TabularSection", "Field", "AccountingFlag", "ExtDimensionAccountingFlag"}:
        return data_field(kind, owner, name, in_section)
    values = {}
    if kind in ("CommonForm", "Form"):
        values.update(FormType="Managed", IncludeHelpInContents="false", UsePurposes="")
        if kind == "CommonForm":
            values.update(UseStandardCommands="false", ExtendedPresentation="", Explanation="")
        elif owner in ("Report", "DataProcessor"):
            values["ExtendedPresentation"] = ""
    if kind == "Report":
        values.update(UseStandardCommands="true", **forms(""), MainDataCompositionSchema="",
                      **forms("Settings"), DefaultVariantForm="")
        values.update(VariantsStorage="", SettingsStorage="", IncludeHelpInContents="false",
                      ExtendedPresentation="", Explanation="")
    if kind == "Table":
        values.update(TableType="Table", NameInDataSource=name, ExpressionInDataSource="", TableDataType="NonobjectData",
                      KeyFields="", PresentationField="", ParentField="", UnfilledParentValue="", Characteristics="",
                      UseStandardCommands="true", QuickChoice="false", InputByString="", CreateOnInput="Auto",
                      SearchStringModeOnInputByString="Begin", ChoiceDataGetModeOnInputByString="Directly",
                      ChoiceHistoryOnInput="Auto", DefaultObjectForm="", DefaultRecordForm="", DefaultListForm="",
                      DefaultChoiceForm="", ObjectPresentation="", ExtendedObjectPresentation="", **RECORD,
                      IncludeHelpInContents="false", ReadOnly="false", TransactionsIsolationLevel="Auto",
                      DataVersionField="", EditType="InDialog", BasedOn="", DataLockFields="", DataLockControlMode="Automatic")
    if kind == "DimensionTable":
        values.update(NameInDataSource=name, PresentationField="", HierarchyNameInDataSource="", LevelNumber="0",
                      Hierarchical="false", UnfilledParentValue="", UseStandardCommands="false", QuickChoice="false",
                      DefaultObjectForm="", DefaultListForm="", DefaultChoiceForm="", **OBJECT, IncludeHelpInContents="false")
    if kind == "Cube":
        values.update(NameInDataSource=name, Characteristics="", UseStandardCommands="false", DefaultRecordForm="",
                      DefaultListForm="", **RECORD, IncludeHelpInContents="false")
    if kind == "CommonPicture":
        values.update(AvailabilityForChoice="false", AvailabilityForAppearance="false")
    if kind == "FilterCriterion":
        values.update(UseStandardCommands="true", Content="", DefaultForm="", AuxiliaryForm="",
                      ListPresentation="", ExtendedListPresentation="", Explanation="")
    if kind == "Subsystem":
        values.update(IncludeHelpInContents="true", IncludeInCommandInterface="true",
                      UseOneCommand="false", Explanation="", Picture="", Content="")
    if kind in ("Template", "CommonTemplate"):
        values["TemplateType"] = "SpreadsheetDocument"
    if kind == "HTTPService":
        values.update(RootURL=name, **HTTP_DEFAULTS)
    if kind == "XDTOPackage":
        values["Namespace"] = "urn:bt:" + name
    if kind == "WebService":
        values.update(Namespace="urn:" + name, XDTOPackages="", DescriptorFileName=name + ".1cws",
                      ReuseSessions="DontUse", SessionMaxAge="20")
    if kind == "URLTemplate":
        values["Template"] = "/" + name
    if kind == "Method":
        values.update(HTTPMethod="GET", Handler="")
    if kind == "Operation":
        values.update(XDTOReturningValueType="xs:string", Nillable="false", Transactioned="false",
                      ProcedureName="", DataLockControlMode="Managed")
    if kind == "Parameter":
        values.update(XDTOValueType="xs:string", Nillable="false", TransferDirection="In")
    if kind == "IntegrationServiceChannel":
        values.update(ExternalIntegrationServiceChannelName=name, MessageDirection="Send",
                      ReceiveMessageProcessing="", Transactioned="true")
    if kind == "Language":
        values["LanguageCode"] = ""
    if kind == "ScheduledJob":
        values.update(
            MethodName="",
            Description="",
            Key="",
            Use="false",
            Predefined="false",
            RestartCountOnFailure="3",
            RestartIntervalOnFailure="10",
        )
    if kind == "EventSubscription":
        values.update(Source="", Event="", Handler="")
    return values
