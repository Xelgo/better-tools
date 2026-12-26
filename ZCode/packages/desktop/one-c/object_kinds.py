"""Object types in the Designer export. Tree order differs from XML insertion order."""

import re
from language import tr

from xml_profiles import PROFILES, active

_COMMON = {
    "Subsystem": "Подсистемы",
    "CommonModule": "Общие модули",
    "Interface": "Интерфейсы",
    "SessionParameter": "Параметры сеанса",
    "Role": "Роли",
    "CommonAttribute": "Общие реквизиты",
    "ExchangePlan": "Планы обмена",
    "FilterCriterion": "Критерии отбора",
    "EventSubscription": "Подписки на события",
    "ScheduledJob": "Регламентные задания",
    "FunctionalOption": "Функциональные опции",
    "FunctionalOptionsParameter": "Параметры функциональных опций",
    "DefinedType": "Определяемые типы",
    "SettingsStorage": "Хранилища настроек",
    "CommonForm": "Общие формы",
    "CommonCommand": "Общие команды",
    "CommandGroup": "Группы команд",
    "CommonTemplate": "Общие макеты",
    "CommonPicture": "Общие картинки",
    "Style": "Стили",
    "StyleItem": "Элементы стиля",
    "PaletteColor": "Цвета палитры",
    "XDTOPackage": "XDTO-пакеты",
    "WebService": "Web-сервисы",
    "HTTPService": "HTTP-сервисы",
    "WSReference": "WS-ссылки",
    "IntegrationService": "Сервисы интеграции",
    "WebSocketClient": "WebSocket-клиенты",
    "Bot": "Боты",
    "Queue": "Очереди",
    "Language": "Языки",
}

_SECTIONS = {
    "Constant": "Константы",
    "Catalog": "Справочники",
    "Document": "Документы",
    "DocumentNumerator": "Нумераторы",
    "Sequence": "Последовательности",
    "DocumentJournal": "Журналы документов",
    "Enum": "Перечисления",
    "Report": "Отчёты",
    "DataProcessor": "Обработки",
    "ChartOfCharacteristicTypes": "Планы видов характеристик",
    "ChartOfAccounts": "Планы счетов",
    "ChartOfCalculationTypes": "Планы видов расчёта",
    "InformationRegister": "Регистры сведений",
    "AccumulationRegister": "Регистры накопления",
    "AccountingRegister": "Регистры бухгалтерии",
    "CalculationRegister": "Регистры расчёта",
    "BusinessProcess": "Бизнес-процессы",
    "Task": "Задачи",
    "ExternalDataSource": "Внешние источники данных",
}

_NESTED = {
    "Attribute": "Реквизиты",
    "TabularSection": "Табличные части",
    "Dimension": "Измерения",
    "Resource": "Ресурсы",
    "EnumValue": "Значения",
    "Form": "Формы",
    "Template": "Макеты",
    "Command": "Команды",
    "Column": "Графы",
    "AddressingAttribute": "Реквизиты адресации",
    "Operation": "Операции",
    "URLTemplate": "Шаблоны URL",
    "Method": "Методы",
    "Parameter": "Параметры",
    "IntegrationServiceChannel": "Каналы",
    "Recalculation": "Перерасчёты",
    "Table": "Таблицы",
    "Cube": "Кубы",
    "Function": "Функции",
    "Field": "Поля",
    "DimensionTable": "Таблицы измерений",
    "Measure": "Меры",
    "AccountingFlag": "Признаки учёта",
    "ExtDimensionAccountingFlag": "Признаки учёта субконто",
}

GENERAL = frozenset(_COMMON)
LABELS = {**_COMMON, **_SECTIONS, **_NESTED}
_TREE_ORDER = {kind: index for index, kind in enumerate(LABELS)}

# Configuration.xml order and singular labels for the creation wizard.
KINDS = {
    "Language": "Язык",
    "Subsystem": "Подсистема",
    "StyleItem": "Элемент стиля",
    "Style": "Стиль",
    "CommonPicture": "Общая картинка",
    "Interface": "Интерфейс",
    "SessionParameter": "Параметр сеанса",
    "Role": "Роль",
    "CommonTemplate": "Общий макет",
    "FilterCriterion": "Критерий отбора",
    "CommonModule": "Общий модуль",
    "CommonAttribute": "Общий реквизит",
    "ExchangePlan": "План обмена",
    "XDTOPackage": "Пакет XDTO",
    "WebService": "Web-сервис",
    "HTTPService": "HTTP-сервис",
    "WSReference": "WS-ссылка",
    "WebSocketClient": "WebSocket-клиент",
    "EventSubscription": "Подписка на событие",
    "ScheduledJob": "Регламентное задание",
    "SettingsStorage": "Хранилище настроек",
    "FunctionalOption": "Функциональная опция",
    "FunctionalOptionsParameter": "Параметр функциональных опций",
    "DefinedType": "Определяемый тип",
    "Bot": "Бот",
    "PaletteColor": "Цвет палитры",
    "CommonCommand": "Общая команда",
    "CommandGroup": "Группа команд",
    "Constant": "Константа",
    "CommonForm": "Общая форма",
    "Catalog": "Справочник",
    "Document": "Документ",
    "DocumentNumerator": "Нумератор документов",
    "Sequence": "Последовательность",
    "DocumentJournal": "Журнал документов",
    "Enum": "Перечисление",
    "Report": "Отчёт",
    "DataProcessor": "Обработка",
    "InformationRegister": "Регистр сведений",
    "AccumulationRegister": "Регистр накопления",
    "ChartOfCharacteristicTypes": "План видов характеристик",
    "ChartOfAccounts": "План счетов",
    "AccountingRegister": "Регистр бухгалтерии",
    "ChartOfCalculationTypes": "План видов расчёта",
    "CalculationRegister": "Регистр расчёта",
    "BusinessProcess": "Бизнес-процесс",
    "Task": "Задача",
    "ExternalDataSource": "Внешний источник данных",
    "IntegrationService": "Сервис интеграции",
}

DIRS = {
    "FilterCriterion": "FilterCriteria",
    "BusinessProcess": "BusinessProcesses",
    "ChartOfAccounts": "ChartsOfAccounts",
    "ChartOfCharacteristicTypes": "ChartsOfCharacteristicTypes",
    "ChartOfCalculationTypes": "ChartsOfCalculationTypes",
    "Recalculation": "Recalculations",
}


def creatable_kinds(version):
    excluded = {kind for profile in PROFILES[len(active(version)):] for kind in profile.kinds}
    return {kind: label for kind, label in KINDS.items() if kind not in excluded}


def tree_order(kind):
    """Stable sort keeps unknown types in the order supplied by the export."""
    return _TREE_ORDER.get(kind, len(_TREE_ORDER))


def plural(t):
    return DIRS.get(t, t + "s")


def object_path(kind, name):
    if not name or name in (".", "..") or re.search(r"[\\/:\x00]", name):
        raise ValueError(tr("Недопустимое имя объекта метаданных"))
    return f"{plural(kind)}/{name}.xml"
