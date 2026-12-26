"""Which metadata changes make 1C restructure the data of a base. Data only, the comparison is in restructure.py.

1C publishes no complete list. A rule comes from the documentation (developer's guide, 2.14.2 "Обновление конфигурации
базы данных" and 30.1.2 for extensions) or is inferred from what the platform keeps in tables and indexes.
After a check on a real base correct the lists below, no code depends on a particular name.
"""

from language import tr
from object_kinds import LABELS

YES, NO, UNKNOWN = "restructure", "none", "unknown"
SUPPORT_CHANGED = tr.mark("изменены настройки поддержки")


def words(text):
    return frozenset(text.split())


# Появление и удаление объекта. Виды, которых здесь нет, дают UNKNOWN.
KINDS = {
    # Хранят данные: таблицы создаются и удаляются. У новой константы, перечисления и плана обмена это вывод.
    **dict.fromkeys(words("""
        Constant Catalog Document Sequence DocumentJournal Enum ExchangePlan ChartOfCharacteristicTypes ChartOfAccounts
        ChartOfCalculationTypes InformationRegister AccumulationRegister AccountingRegister CalculationRegister
        Recalculation BusinessProcess Task CommonAttribute
    """), YES),
    # Не хранят данных, поэтому не читаются вовсе. Вывод.
    **dict.fromkeys(words("""
        Subsystem CommonModule Interface SessionParameter Role FunctionalOptionsParameter SettingsStorage CommonForm
        CommonCommand CommandGroup CommonTemplate CommonPicture Style StyleItem PaletteColor XDTOPackage WebService
        HTTPService WSReference WebSocketClient Bot Language Report DataProcessor
    """), NO),
    # Сам тип таблиц не создаёт, но смена его состава меняет все поля этого типа. Вывод.
    "DefinedType": NO,
}
# Свойства и части остальных видов на таблицы базы не влияют или не изучены: YES для них понижается до UNKNOWN.
STORING = frozenset(kind for kind, verdict in KINDS.items() if verdict == YES) | {"DefinedType", "DocumentNumerator"}
SKIPPED = frozenset(kind for kind, verdict in KINDS.items() if verdict == NO) - {"DefinedType"}

# Часть объекта: появление и удаление, род, именительный и родительный падежи.
ELEMENTS = {
    "Attribute": (YES, "m", tr.mark("реквизит"), tr.mark("реквизита")),
    "TabularSection": (YES, "f", tr.mark("табличная часть"), tr.mark("табличной части")),
    "Dimension": (YES, "n", tr.mark("измерение"), tr.mark("измерения")),
    "Resource": (YES, "m", tr.mark("ресурс"), tr.mark("ресурса")),
    "EnumValue": (YES, "n", tr.mark("значение"), tr.mark("значения")),  # Вывод: значения хранятся строками таблицы.
    "Column": (YES, "f", tr.mark("графа"), tr.mark("графы")),
    "AddressingAttribute": (YES, "m", tr.mark("реквизит адресации"), tr.mark("реквизита адресации")),
    "AccountingFlag": (YES, "m", tr.mark("признак учёта"), tr.mark("признака учёта")),
    "ExtDimensionAccountingFlag": (YES, "m", tr.mark("признак учёта субконто"), tr.mark("признака учёта субконто")),
    **dict.fromkeys(("Command", "Form", "Template"), (NO, "", "", "")),
}
OTHER_ELEMENT = (UNKNOWN, "m", tr.mark("элемент"), tr.mark("элемента"))

# Порядок этих частей хранится в базе или входит в индекс. Вывод.
ORDERED = {"Dimension": tr.mark("изменён порядок измерений"), "EnumValue": tr.mark("изменён порядок значений")}

# Свойства объектов и их частей. Незнакомое свойство даёт UNKNOWN.
STRUCTURE = words("""
    Type Indexing Use LineNumberLength
    CodeLength CodeType CodeAllowedLength DescriptionLength NumberLength NumberType NumberAllowedLength NumberPeriodicity
    Numerator Hierarchical HierarchyType Owners OrderLength
    RegisterRecords RegisteredDocuments References Documents
    InformationRegisterPeriodicity WriteMode MainFilterOnPeriod MainFilter Master EnableTotalsSliceFirst
    EnableTotalsSliceLast RegisterType EnableTotalsSplitting UseInTotals
    ChartOfAccounts Correspondence PeriodAdjustmentLength Balance ExtDimensionTypes MaxExtDimensionCount
    ChartOfCalculationTypes Periodicity ActionPeriod BasePeriod BaseDimension ActionPeriodUse
    DependenceOnCalculationTypes BaseCalculationTypes Task
    Content AutoUse DataSeparation SeparatedDataUse
""")
NEUTRAL = words("""
    Synonym Comment ToolTip Explanation ExtendedConfigurationObject StandardAttributes StandardTabularSections
    Format EditFormat Mask MultiLine PasswordMode MarkNegatives ExtendedEdit MinValue MaxValue Color
    FillFromFillingValue FillValue FillChecking DenyIncompleteValues
    ChoiceFoldersAndItems ChoiceParameterLinks ChoiceParameters ChoiceForm ChoiceMode ChoiceHistoryOnInput
    ChoiceDataGetModeOnInputByString SearchStringModeOnInputByString QuickChoice CreateOnInput InputByString LinkByType
    EditType BasedOn Characteristics UseStandardCommands IncludeHelpInContents
    LimitLevelCount LevelCount CodeMask AutoOrderByCode Autonumbering PredefinedDataUpdate
    RealTimePosting RegisterRecordsDeletion RegisterRecordsWritingOnPost SequenceFilling PostInPrivilegedMode
    UnpostInPrivilegedMode MoveBoundaryOnPosting CreateTaskInPrivilegedMode
    DataLockFields DataLockControlMode FullTextSearch FullTextSearchOnInputByString
    UpdateDataHistoryImmediatelyAfterWrite ExecuteAfterWriteDataHistoryVersionProcessing

    Vendor Version UpdateCatalogAddress NamePrefix ScriptVariant UsePurposes BriefInformation DetailedInformation
    Copyright VendorInformationAddress ConfigurationInformationAddress Caption ShortCaption
    UseManagedFormInOrdinaryApplication UseOrdinaryFormInManagedApplication AdditionalFullTextSearchDictionaries
    CommonSettingsStorage ReportsUserSettingsStorage ReportsVariantsStorage FormDataSettingsStorage
    DynamicListsUserSettingsStorage URLExternalDataStorage MobileApplicationURLs AllowedIncomingShareRequestTypes
    RequiredMobileApplicationPermissions UsedMobileApplicationFunctionalities StandaloneConfigurationRestrictionRoles
    MainClientApplicationWindowMode MainClientApplicationWindowInterfaceVariant ClientApplicationTheme
    ClientApplicationWindowsOpenVariant ModalityUseMode SynchronousPlatformExtensionAndAddInCallUseMode
    InterfaceCompatibilityMode Version85InterfaceMigrationMode ObjectAutonumerationMode
""")
NEUTRAL_PREFIXES = ("Default", "Auxiliary")
NEUTRAL_SUFFIXES = ("Presentation",)

# Чему равно свойство, которого в прежнем формате выгрузки не было, если не начальному значению нового объекта.
# Вывод: до появления свойства номер строки табличной части занимал 5 разрядов.
ABSENT = {"LineNumberLength": "5"}

PHRASES = {"Type": tr.mark("изменён тип"), "Indexing": tr.mark("изменено индексирование"), "Name": tr.mark("изменено имя")}
PROPERTY_LABELS = {
    "ConfigurationExtensionCompatibilityMode": tr.mark("Режим совместимости расширения конфигурации"),
    "BinaryDataBlockStorageUseMode": tr.mark("Режим использования блочного хранения двоичных данных"),
}

# Файлы рядом с описанием объекта: первое совпадение пути. Остальные дают UNKNOWN.
FILES = (
    (r".*\.bsl", NO, ""),
    (r"[^/]+/[^/]+/(Forms|Templates|Commands)/.*", NO, ""),
    (r"[^/]+/[^/]+/Ext/(Help(\.xml|/.*)|CommandInterface\.xml)", NO, ""),
    # Для каждого объекта в составе создаётся таблица регистрации изменений. Вывод.
    (r"ExchangePlans/[^/]+/Ext/Content\.xml", YES, tr.mark("изменён состав плана обмена")),
    (r"AccumulationRegisters/[^/]+/Ext/Aggregates\.xml", YES, tr.mark("изменены агрегаты")),
    (r"[^/]+/[^/]+/Ext/Predefined\.xml", UNKNOWN, tr.mark("изменены предопределённые данные")),
    (r"BusinessProcesses/[^/]+/Ext/Flowchart\.xml", UNKNOWN, tr.mark("изменена карта маршрута")),
    (r"ScheduledJobs/[^/]+/Ext/Schedule\.xml", UNKNOWN, tr.mark("изменено расписание")),
    (r"Ext/ParentConfigurations(\.bin|/.*)", UNKNOWN, SUPPORT_CHANGED),
    # Командный интерфейс, начальная страница, заставка и другие файлы корня конфигурации.
    (r"Ext/.*", NO, ""),
)


def neutral(name):
    return name in NEUTRAL or name.startswith(NEUTRAL_PREFIXES) or name.endswith(NEUTRAL_SUFFIXES)


def property_rule(kind, name):
    return NO if neutral(name) else YES if name in STRUCTURE and kind in STORING else UNKNOWN


def element_rule(kind, tag):
    verdict, *forms = ELEMENTS.get(tag, OTHER_ELEMENT)
    return (UNKNOWN if verdict == YES and kind not in STORING else verdict, *forms)


def object_rule(kind):
    return KINDS.get(kind, UNKNOWN)


def described_kinds():
    """Kinds whose descriptions matter. The rest are never read."""
    return (LABELS.keys() | {"Configuration"}) - SKIPPED
