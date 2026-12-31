"""Project a Designer XML file to the outline and edit specific scalar values.

Element positions are local to the supplied revision. Never serialize the
whole ElementTree: prefix bindings in the export also occur in text values.
"""
import json
from language import current, dictionary, tr
import re
from datetime import datetime
from itertools import permutations
import xml.etree.ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape, quoteattr
import designer_xml
import form_field_values
import form_titles
import standard_attributes
import web_service
import configuration_fields as configuration
from subscriptions import source_tag
from form_resources import local_picture, picture_folder

from metadata import EXTERNAL_FORMATS, LABELS, indexed, object_path, type_summary, validate_name, xml
from data_types import adopted_types, attribute_source, read_types
from metadata_defaults import HTTP_DEFAULTS, INPUT_ATTRIBUTES
from xml_schema import COLLECTIONS, Field, _LOCALIZED, _SWITCHES, form_fields, initial_fields, metadata_field


def _words(lines):
    return dict(row.split(" ", 1) for row in lines.strip().splitlines())


_LABELS = _words("""
RootURL Корневой URL
Switchable Переключаемый
AutoConnect Автоматическое подключение
UseOSProxy Использовать прокси операционной системы
UseOSAuthentication Использовать аутентификацию операционной системы
AutoOrderByCode Автоматический порядок по коду
BaseDimension Базовое измерение
Balance Балансовый
CreateTaskInPrivilegedMode Создание задач в привилегированном режиме
ActionPeriodUse Использование периода действия
IncludeConfigurationExtensions Включать расширения конфигурации
DistributedInfoBase Распределённая информационная база
AllowNull Разрешить NULL
ReuseSessions Повторное использование сеансов
SessionMaxAge Время жизни сеанса
Template Шаблон
HTTPMethod HTTP-метод
Namespace Пространство имён
Source Источник
Event Событие
MethodName Имя метода
RestartCountOnFailure Количество повторов при аварийном завершении
RestartIntervalOnFailure Интервал повтора при аварийном завершении
Key Ключ
Task Задача
ChartOfAccounts План счетов
ChartOfCalculationTypes План видов расчёта
Location Хранение
LanguageCode Код языка
MainFilterOnPeriod Основной отбор по периоду
EnableTotalsSplitting Разрешить разделение итогов
EnableTotalsSliceFirst Итоги среза первых
EnableTotalsSliceLast Итоги среза последних
UseInTotals Использовать в итогах
Correspondence Корреспонденция
Documents Документы
RegisteredDocuments Регистрируемые документы
References Состав графы
PrivilegedGetMode Привилегированный режим получения
Name Имя
Synonym Синоним
Comment Комментарий
AvailabilityForChoice Доступность для выбора
AvailabilityForAppearance Доступность для оформления
Type Тип
Length Длина строки
AllowedLength Допустимая длина
Digits Длина числа
FractionDigits Точность
AllowedSign Допустимый знак
RegisterType Вид регистра
InformationRegisterPeriodicity Периодичность
ParameterUseMode Режим использования параметра
OnMainServerUnavalableBehavior Поведение при недоступности основного сервера
ModifiesData Изменяет данные
HeaderHorizontalAlign Выравнивание заголовка по горизонтали
HeaderVerticalAlign Выравнивание заголовка по вертикали
FooterVerticalAlign Выравнивание подвала по вертикали
ShowInFooter Отображать в подвале
HorizontalAlignment Горизонтальное выравнивание
VerticalAlignment Вертикальное выравнивание
TitleHeight Высота заголовка
TitleTextColor Цвет текста заголовка
DefaultItem Основной элемент
SkipOnInput Пропускать при вводе
EnableContentChange Разрешить изменение состава
OpenButton Кнопка открытия
DropListButton Кнопка списка
CheckBoxType Вид флажка
ChildItemsWidth Ширина подчинённых элементов
Title Заголовок
TitleLocation Положение заголовка
Visible Видимость
Enabled Доступность
View Вид
ReadOnly Только просмотр
ShowTitle Показывать заголовок
ToolTip Подсказка
ToolTipRepresentation Отображение подсказки
InputHint Подсказка ввода
DataPath Путь к данным
CommandName Имя команды
CommandSource Источник команд
DefaultButton Кнопка по умолчанию
ButtonType Вид кнопки
AutoFill Автозаполнение
AutoTitle Автозаголовок
Group Группировка
Representation Отображение
Behavior Поведение
Width Ширина
Height Высота
MinWidth Минимальная ширина
MinHeight Минимальная высота
MaxWidth Максимальная ширина
MaxHeight Максимальная высота
AutoMaxWidth Автоматическая максимальная ширина
AutoMaxHeight Автоматическая максимальная высота
HorizontalStretch Растягивать по горизонтали
VerticalStretch Растягивать по вертикали
HorizontalAlign Горизонтальное выравнивание
VerticalAlign Вертикальное выравнивание
Wrap Переносить
MultiLine Многострочный режим
PasswordMode Режим пароля
MarkNegatives Выделять отрицательные
Format Формат
EditFormat Формат редактирования
Mask Маска
ExtendedEdit Расширенное редактирование
DefaultPresentation Основное представление
ObjectPresentation Представление объекта
ListPresentation Представление списка
ExtendedObjectPresentation Расширенное представление объекта
ExtendedListPresentation Расширенное представление списка
RecordPresentation Представление записи
ExtendedRecordPresentation Расширенное представление записи
Explanation Пояснение
DependenceOnCalculationTypes Зависимость от базы
BaseCalculationTypes Базовые планы видов расчёта
NameInDataSource Имя в источнике данных
TableDataType Тип данных таблицы
UseStandardCommands Использовать стандартные команды
Hierarchical Иерархический
HierarchyType Вид иерархии
LimitLevelCount Ограничение количества уровней
LevelCount Количество уровней
FoldersOnTop Группы сверху
Owners Владельцы
SubordinationUse Использование подчинения
CodeLength Длина кода
DescriptionLength Длина наименования
CodeType Тип кода
CodeAllowedLength Допустимая длина кода
CodeSeries Серии кодов
NumberLength Длина номера
NumberType Тип номера
NumberAllowedLength Допустимая длина номера
NumberPeriodicity Периодичность номера
LineNumberLength Длина номера строки
CheckUnique Контроль уникальности
Autonumbering Автонумерация
DefaultObjectForm Форма объекта
DefaultFolderForm Форма группы
DefaultListForm Форма списка
DefaultChoiceForm Форма выбора
DefaultFolderChoiceForm Форма выбора группы
DefaultForm Основная форма
FormType Тип формы
Action Действие
Handler Обработчик
MainAttribute Основной реквизит
SavedData Сохраняемые данные
UseAlways Использовать всегда
Posting Проведение
RealTimePosting Оперативное проведение
RegisterRecords Движения
RegisterRecordsDeletion Удаление движений
RegisterRecordsWritingOnPost Запись движений при проведении
BasedOn Вводится на основании
QuickChoice Быстрый выбор
ChoiceMode Режим выбора
InputByString Ввод по строке
IncludeHelpInContents Включать справку в содержание
IncludeInCommandInterface Включать в командный интерфейс
UseOneCommand Использовать одну команду
DataLockControlMode Режим управления блокировками
DataHistory История данных
FullTextSearch Полнотекстовый поиск
FillChecking Проверка заполнения
FillValue Значение заполнения
FillFromFillingValue Заполнять из данных заполнения
ChoiceForm Форма выбора
ChoiceParameterLinks Связи параметров выбора
ChoiceParameters Параметры выбора
CreateOnInput Создание при вводе
ChoiceHistoryOnInput История выбора при вводе
Indexing Индексирование
MinValue Минимальное значение
MaxValue Максимальное значение
Global Глобальный
Server Сервер
ServerCall Вызов сервера
Privileged Привилегированный
ClientManagedApplication Клиент (управляемое приложение)
ClientOrdinaryApplication Клиент (обычное приложение)
ExternalConnection Внешнее соединение
Vendor Поставщик
Version Версия
UsePurposes Назначение
CompatibilityMode Режим совместимости
Content Состав
Periodicity Периодичность
WriteMode Режим записи
Master Ведущее
MainFilter Основной отбор
DenyIncompleteValues Запрет незаполненных значений
Use Использование
TypeReductionMode Режим приведения типа
ChoiceFoldersAndItems Выбор групп и элементов
LinkByType Связь по типу
Characteristics Характеристики
PredefinedDataUpdate Обновление предопределённых данных
EditType Способ редактирования
SearchStringModeOnInputByString Поиск при вводе по строке
FullTextSearchOnInputByString Полнотекстовый поиск при вводе
ChoiceDataGetModeOnInputByString Получение данных при вводе
AuxiliaryObjectForm Дополнительная форма объекта
AuxiliaryFolderForm Дополнительная форма группы
AuxiliaryListForm Дополнительная форма списка
AuxiliaryChoiceForm Дополнительная форма выбора
AuxiliaryFolderChoiceForm Дополнительная форма выбора группы
DataLockFields Поля блокировки данных
UpdateDataHistoryImmediatelyAfterWrite Обновлять историю сразу после записи
ExecuteAfterWriteDataHistoryVersionProcessing Обработка после записи версии истории
Numerator Нумератор
SequenceFilling Заполнение последовательностей
PostInPrivilegedMode Привилегированный режим при проведении
UnpostInPrivilegedMode Привилегированный режим при отмене проведения
FooterHorizontalAlign Выравнивание подвала по горизонтали
BorderColor Цвет рамки
RadioButtonType Вид переключателя
ColumnsCount Количество колонок
ChoiceList Список выбора
United Объединённая
ChoiceButton Кнопка выбора
Settings Настройки
UseForFoldersAndItems Использование для групп и элементов
ChooseType Выбор типа
TypeDomainEnabled Ограничение типа
AvailableTypes Доступные типы
SpinButton Кнопка регулирования
Hyperlink Гиперссылка
EditMode Режим редактирования
Picture Картинка
ModifiesSavedData Изменяет сохраняемые данные
FunctionalOptions Функциональные опции
Font Шрифт
GroupVerticalAlign Выравнивание в группе по вертикали
GroupHorizontalAlign Выравнивание в группе по горизонтали
CurrentRowUse Использование текущей строки
PictureSize Размер картинки
ShowInHeader Отображать в шапке
BackColor Цвет фона
Autofill Автозаполнение
LocationInCommandBar Положение в командной панели
FixingInTable Фиксация в таблице
UserVisible Пользовательская видимость
FileDragMode Режим перетаскивания файлов
Hiperlink Гиперссылка
ListChoiceMode Режим выбора из списка
ExtendedEditMultipleValues Расширенное редактирование нескольких значений
VerticalSpacing Вертикальный интервал
HorizontalSpacing Горизонтальный интервал
TitleDataPath Путь к данным заголовка
AutoInsertNewRow Автовставка новой строки
EnableStartDrag Начало перетаскивания
EnableDrag Перетаскивание
SearchStringLocation Положение строки поиска
ViewStatusLocation Положение состояния просмотра
SearchControlLocation Положение управления поиском
RowFilter Отбор строк
SearchStringAddition Строка поиска
ViewStatusAddition Состояние просмотра
SearchControlAddition Управление поиском
TextColor Цвет текста
TitleFont Шрифт заголовка
Shortcut Сочетание клавиш
AutoTime Автоматическое время
UsePostingMode Режим проведения
RepostOnWrite Перепроводить при записи
CommandInterface Командный интерфейс
OnChange При изменении
OnOpen При открытии
OnClose При закрытии
BeforeClose Перед закрытием
BeforeWrite Перед записью
AfterWrite После записи
OnCreateAtServer При создании на сервере
OnReadAtServer При чтении на сервере
OnWriteAtServer При записи на сервере
BeforeWriteAtServer Перед записью на сервере
AfterWriteAtServer После записи на сервере
NotificationProcessing Обработка оповещения
ChoiceProcessing Обработка выбора
StartChoice Начало выбора
""")

_STANDARD_NAMES = _words("""
Ref Ссылка
Number Номер
LineNumber Номер строки
Code Код
Description Наименование
Date Дата
Posted Проведён
DeletionMark Пометка удаления
IsFolder Это группа
Owner Владелец
Parent Родитель
Predefined Предопределённый
PredefinedDataName Имя предопределённых данных
Active Активность
Recorder Регистратор
Period Период
RecordType Вид движения
PeriodAdjustment Корректировка периода
Account Счёт
ExtDimension1 Субконто 1
ExtDimension2 Субконто 2
ExtDimension3 Субконто 3
ExtDimensionType1 Вид субконто 1
ExtDimensionType2 Вид субконто 2
ExtDimensionType3 Вид субконто 3
ExtDimensionType Вид субконто
Order Порядок
OffBalance Забалансовый
Type Вид
TurnoversOnly Только обороты
Executed Выполнена
RoutePoint Точка маршрута
BusinessProcess Бизнес-процесс
Started Стартован
HeadTask Головная задача
Completed Завершён
ValueType Тип значения
ExchangeDate Дата обмена
ThisNode Этот узел
ReceivedNo Номер принятого сообщения
SentNo Номер отправленного сообщения
""")

_DISPLAY = _words("""
true Да
false Нет
String Строка
Number Число
Variable Переменная
Fixed Фиксированная
Any Любой
Nonnegative Неотрицательный
HierarchyFoldersAndItems Иерархия групп и элементов
HierarchyOfItems Иерархия элементов
WholeCatalog Во всём справочнике
WithinOwnerSubordination В пределах подчинения владельцу
WithinSubordination В пределах подчинения
WithinParentSubordination В пределах подчинения родителю
Items Элементы
Folders Группы
FoldersAndItems Группы и элементы
ToItems Элементам
ToFolders Группам
ToFoldersAndItems Группам и элементам
ForItem Для элемента
ForFolder Для группы
ForFolderAndItem Для группы и элемента
AsDescription В виде наименования
AsCode В виде кода
Auto Авто
AutoUpdate Обновлять автоматически
DontAutoUpdate Не обновлять автоматически
AnyPart По любой части строки
Background В фоновом режиме
FromForm Из формы
QuickChoice Быстрый выбор
Use Использовать
DontUse Не использовать
OnRegistrationPeriod По периоду регистрации
OnActionPeriod По периоду действия
Allow Разрешить
Deny Запретить
DontCheck Не проверять
ShowError Выдавать ошибку
Index Индексировать
DontIndex Не индексировать
IndexWithAdditionalOrder Индексировать с дополнительным упорядочиванием
ObjectData Объектные данные
NonobjectData Необъектные данные
Managed Управляемый
Automatic Автоматический
Independent Независимый
RecorderSubordinate Подчинение регистратору
RecorderPosition По позиции регистратора
Turnovers Обороты
Balance Остатки
Begin По началу строки
Directly Непосредственно
BothWays Обоими способами
InDialog В диалоге
InList В списке
TransformValues Преобразовывать значения
Year Год
Quarter Квартал
Month Месяц
Day День
Second Секунда
Nonperiodical Непериодический
Single Одиночный
Multiple Множественный
WriteSelected Записывать выбранные
WriteModified Записывать изменённые
AutoFill Заполнять автоматически
AutoFillOff Не заполнять автоматически
AutoDeleteOnUnpost Автоматически при отмене проведения
AutoDelete Удалять автоматически
AutoDeleteOff Не удалять автоматически
None Нет
Usual Обычное
Left Слева
Right Справа
Top Сверху
Bottom Снизу
Center По центру
Horizontal Горизонтальная
Vertical Вертикальная
HorizontalIfPossible Горизонтальная, если возможно
PictureAndText Картинка и текст
Text Текст
Picture Картинка
""")

_DIMENSIONS = {"Width", "Height", "MinWidth", "MinHeight", "MaxWidth", "MaxHeight"}
_MAIN = {"Name", "Synonym", "Comment", "Title", "Type", "DataPath", "CommandName"}
_DISPLAY_KEYS = _LABELS.keys() - _MAIN - _LOCALIZED
_FORM_GROUPS = {
    "ChildItems": "Элементы", "Attributes": "Реквизиты", "Commands": "Команды",
    "Parameters": "Параметры", "Columns": "Колонки", "AdditionalColumns": "Колонки",
}
_CORE = "http://v8.1c.ru/8.1/data/core"


def _choice_labels(field):
    return {key: title or _DISPLAY[key] for key, title in field.choices.items()}


def metadata_choices(kind, owner, version):
    """The same fixed values and captions as the property editor, even before an object exists."""
    return {
        key.lower(): dict(name=key, label=_LABELS.get(key, key), choices=_choice_labels(field))
        for key, field in initial_fields(kind, "", owner, version).items() if field.kind == "choice"
    }


def _target(value):
    """Resolve only unambiguous, top-level metadata names or form references."""
    parts = value.removeprefix("cfg:").split(".")
    if len(parts) not in (2, 4) or not all(s.isidentifier() for s in parts):
        return None
    kind = re.sub(r"(Ref|Object|Manager|RecordSet|RecordManager)$", "", parts[0])
    if kind not in LABELS:
        return None
    path = object_path(kind, parts[1])
    if len(parts) == 4:
        if parts[2] != "Form":
            return None
        path = path[:-4] + f"/Forms/{parts[3]}.xml"
    return path


def _group(key):
    if key in _MAIN:
        return "Основные"
    if key in _LOCALIZED or key in _DIMENSIONS or key in {
        "HorizontalStretch", "VerticalStretch", "Group", "ShowTitle", "Visible",
        "Representation", "TitleLocation", "HorizontalAlign", "VerticalAlign",
    }:
        return "Оформление"
    if key.endswith("Form"):
        return "Формы"
    if key in _SWITCHES or key in {"Behavior", "CheckUnique", "Autonumbering", "FillChecking"}:
        return "Поведение"
    return "Данные"


def _input_by_string(kind, name, props, field):
    # 自定义字段或复杂内容不能用标准字段下拉框安全地往返。
    if (kind not in INPUT_ATTRIBUTES or field.attrib or (field.text or "").strip()
            or any(x.tag != "Field" or len(x) or x.attrib or not x.text or (x.tail or "").strip() for x in field)):
        return None
    attrs = [attr for attr in INPUT_ATTRIBUTES[kind] if props.findtext(attr + "Length") != "0"]
    choices = {"": "Не использовать"}
    for count in range(1, len(attrs) + 1):
        for order in permutations(attrs, count):
            refs = "\n".join(f"{kind}.{name}.StandardAttribute.{attr}" for attr in order)
            choices[refs] = ", ".join(_STANDARD_NAMES[attr] for attr in order)
    value = "\n".join(x.text for x in field)
    if value in choices:
        return Field("choice", initial=value, choices=choices)


def _saved_fields(field):
    """List the saved form data paths, or None when the element holds anything else."""
    if field.attrib or (field.text or "").strip() or any(
            x.tag != "Field" or len(x) or x.attrib or not x.text or x.text != x.text.strip()
            or (x.tail or "").strip() for x in field):
        return None
    return "\n".join(x.text for x in field)


def valid_choice(kind, value):
    if kind == "xs:boolean":
        return value in ("true", "false")
    if kind == "xs:decimal":
        return re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value) and sum(c.isdigit() for c in value) <= 38
    if kind == "xs:dateTime":
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}", value):
            return False
        try:
            datetime.fromisoformat(value)
        except ValueError:
            return False
        return True
    return kind == "xs:string"


def literal_choices(field):
    """Keep a reference to translated captions when editing the Russian title."""
    xsi = "{http://www.w3.org/2001/XMLSchema-instance}type"

    def tree(el, tags, attrs=None):
        return (el.attrib == (attrs or {}) and not (el.text or "").strip()
                and [x.tag for x in el] == tags and not any((x.tail or "").strip() for x in el))

    def leaf(el, attrs=None):
        return not len(el) and el.attrib == (attrs or {})

    if not tree(field, ["Item"] * len(field)):
        return None
    rows = []
    for item in field:
        if not tree(item, ["Presentation", "CheckState", "Value"]):
            return None
        outer, check, data = item
        if not tree(outer, []) or not leaf(check) or check.text != "0" or not tree(
                data, ["Presentation", "Value"], {xsi: "FormChoiceListDesTimeValue"}):
            return None
        title, value = data
        kind = value.get(xsi)
        if not leaf(value, {xsi: kind}) or not valid_choice(kind, value.text or ""):
            return None
        if not tree(title, ["item"] * len(title)):
            return None
        captions = {}
        for entry in title:
            if not tree(entry, ["lang", "content"]) or not all(map(leaf, entry)):
                return None
            lang = entry[0].text
            if not lang or not lang.strip() or lang in captions:
                return None
            captions[lang] = entry[1].text or ""
        row = {"type": kind, "value": value.text or "", "title": captions.get("ru", "")}
        if captions.keys() - {"ru"}:
            row["sourceIndex"] = len(rows)
        rows.append(row)
    return rows


_FONT_PROPERTIES = {
    "kind": r"Absolute|StyleItem", "ref": r"style:[^\W\d]\w{0,79}",
    "faceName": r"[^\x00-\x1f\ud800-\udfff\ufffe\uffff]{0,127}",
    "height": r"0|[1-9][0-9]{0,2}", "scale": r"[1-9][0-9]{0,2}|1000",
    **dict.fromkeys(("bold", "italic", "underline", "strikeout"), r"true|false"),
}


def _font_attributes(attrs):
    if not isinstance(attrs, dict) or not attrs or (attrs.get("kind") == "StyleItem") != ("ref" in attrs):
        return False
    return all(k in _FONT_PROPERTIES and isinstance(v, str) and re.fullmatch(_FONT_PROPERTIES[k], v)
               for k, v in attrs.items())


def _font_xml(tag, value, label):
    try:
        attrs = json.loads(value)
    except (ValueError, RecursionError):
        attrs = None
    if not _font_attributes(attrs):
        raise ValueError(tr("Недопустимое значение свойства «{value}»", {"value": tr(label)}))
    ns = designer_xml.namespaces("style", "2.20") if "ref" in attrs else ""
    attributes = "".join(f" {key}={quoteattr(attrs[key])}" for key in _FONT_PROPERTIES if key in attrs)
    return f"<{tag}{ns}{attributes}/>".encode()


_PICTURE_LINK = re.compile(r"(?:CommonPicture|StdPicture)\.[^\W\d]\w{0,79}")


def _picture_ref(field, item=None):
    if field.attrib or (field.text or "").strip() or any(len(x) or (x.tail or "").strip() for x in field):
        return None
    if not len(field):
        return ""
    link = "Abs" if item is not None and field[0].tag == "Abs" else "Ref"
    if [x.tag for x in field] not in ([link], [link, "LoadTransparent"],
                                      [link, "LoadTransparent", "TransparentPixel"]):
        return None
    if any(x.attrib for x in field[:2]) or (len(field) == 3 and (
            set(field[2].attrib) != {"x", "y"} or (field[2].text or "").strip())):
        return None
    if link == "Abs":
        return local_picture(picture_folder(item), field[0].text)
    return field.findtext("Ref", "")


# Конфигуратор отбрасывает только эти свойства. Неизвестные узлы оставляем в файле.
_STORAGE_FIELDS = {"Indexing", "FullTextSearch", "DataHistory"}
_EXTERNAL_EXCLUDED = {
    ("Attribute", False): _STORAGE_FIELDS | {"FillFromFillingValue", "FillValue"},
    ("Attribute", True): _STORAGE_FIELDS,
    ("TabularSection", False): {"LineNumberLength"},
}


def _external_legacy(raw):
    owner = xml(raw)[0]
    if owner.tag not in EXTERNAL_FORMATS:
        return
    pending = {}

    def collect(parent, parent_ref, table=""):
        for item, ref in indexed(parent, parent_ref, "ChildObjects"):
            excluded = _EXTERNAL_EXCLUDED.get((item.tag, bool(table)))
            if not excluded:
                continue
            name = item.findtext("Properties/Name")
            for props, slot in indexed(item, ref):
                if props.tag != "Properties":
                    continue
                bad = {key for child, key in indexed(props, slot) if child.tag in excluded}
                if bad:
                    identity = item.get("uuid") or (table, item.tag, name)
                    pending[slot] = identity, bad
            if item.tag == "TabularSection" and name:
                collect(item, ref, name)

    collect(owner, "0.0")
    if pending:
        for slot, (start, end) in _spans(raw, pending, whole=True).items():
            identity, bad = pending[slot]
            yield identity, raw[start:end], bad


def clean_external_fields(original, updated):
    # Сравниваем только Properties по идентификатору. Перемещение и правка соседей не меняют реквизит.
    if original == updated:
        return updated
    legacy = list(_external_legacy(updated))
    if not legacy:
        return updated
    before = {(key, raw) for key, raw, _ in _external_legacy(original)}
    removed = {slot for key, raw, slots in legacy if (key, raw) not in before for slot in slots}
    return _patch_sparse(updated, {}, removed, {}) if removed else updated


def _project(raw, changes=(), *, explicit=False, title_languages=()):
    # Element indices are shared with Expat's start/end events during patching.
    if b"<!DOCTYPE" in raw or b"\x00" in raw:
        raise ValueError(tr("Поддерживается XML в UTF-8 без DTD"))
    root = xml(raw)
    if root.tag not in ("MetaDataObject", "Form"):
        raise ValueError(tr("Файл не является объектом метаданных или управляемой формой"))
    ids = {root: "0"}
    for el in root.iter():
        ids.update((child, f"{ids[el]}.{i}") for i, child in enumerate(el))
    nodes, editable, sparse = [], {}, {}
    form = root.tag == "Form"
    link_targets = form_field_values.link_targets(root) if form else {}
    list_groups = form_field_values.list_groups(root) if form else {}
    available_languages = dict.fromkeys(code for code in title_languages if form_titles.valid_code(code))
    if form:
        available_languages.update((lang.text, None) for lang in root.iter("lang") if form_titles.valid_code(lang.text))
    version = root.get("version", "2.20")
    service = root.tag == "MetaDataObject" and len(root) == 1 and root[0].tag == "WebService"
    service_types = web_service.type_names(raw, root) if service else {}

    value_tables = set()
    marked = set()
    if b"<!" in raw or b"<?" in raw.removeprefix(b"\xef\xbb\xbf").removeprefix(b"<?xml"):
        # ElementTree отбрасывает комментарии и инструкции. Проверяем исходную разметку.
        containers = {ids[x] for x in root.iter("Picture")}
        if form:
            containers.update(ids[x] for x in root.iter() if x.tag.endswith(("Font", "Color"))
                              or x.tag == "Shortcut" or x.tag in form_field_values.NESTED)
            containers.update(ids[x] for x in root.iterfind(".//Attribute/Save"))
            containers.update(ids[x] for x in root.iter("ChoiceList"))
        if containers:
            marked = {ref for ref, (start, end) in _spans(raw, containers, whole=True).items()
                      if b"<!" in raw[start:end] or b"<?" in raw[start:end]}

    def visit(el, parent, group, order_group=None, *, column=False):
        prop_root = el.find("Properties")
        if prop_root is None:
            prop_root = el
        name = prop_root.findtext("Name") or el.get("name") or el.get("table")
        if not name:
            name = "Форма" if el is root else (el.text or "").strip() or el.tag
        fields = []
        node_id = ids[el]
        schema = form_fields(version, el.tag) if form else {}
        if schema:
            schema = form_field_values.schema_for(el, schema, link_targets, list_groups, column=column)
        root_fields = configuration.fields(el, version) if el.tag == "Configuration" and parent is None else {}
        standard = el.tag == "StandardAttribute"
        metadata_settings = root.tag == "MetaDataObject" and not standard and el.tag != "Configuration"
        picture = metadata_settings and el.tag in ("Subsystem", "CommonCommand", "Command") and prop_root is not el
        form_picture = "Picture" in schema and len(el.findall("Picture")) <= 1
        object_settings = parent is None and el.tag in ("Document", "Catalog")
        caption = _STANDARD_NAMES.get(name, name) if standard else name
        nodes.append(dict(id=node_id, parent=parent, kind=el.tag, name=caption, group=group, props=fields))
        if standard:
            nodes[-1]["sourceName"] = name
        if order_group is not None:
            nodes[-1]["orderGroup"] = order_group

        def draft(tag):
            ref = ids.get(prop_root.find(tag), ids[prop_root] + "@" + tag)
            return changes[ref] if ref in changes else prop_root.findtext(tag)

        def add(element, key, value, kind="readonly", label=None, category=None, target=None,
                suffix="", insert_locale=False, mapping=None, reset=None):
            ident = ids[element] + suffix
            field = dict(id=ident, key=key, value=value, kind=kind,
                         label=label or _LABELS.get(key, key), group=category or _group(key))
            if key in root_fields:
                group_name, title, spec = root_fields[key]
                field.update(group=group_name, label=label or title, configuration=True)
                if spec.kind == "readonly":
                    field["kind"] = kind = "readonly"
                    if spec.choices and value in spec.choices:
                        field["display"] = spec.choices[value]
            elif root_fields and key != "UsedMobileApplicationFunctionalities":
                field["kind"] = kind = "readonly"
            if el.tag == "DocumentNumerator":
                if key == "CheckUnique":
                    field["group"] = "Данные"
                elif key == "NumberPeriodicity":
                    field["label"] = "Периодичность"
            if el.tag == "ScheduledJob" and key != "UUID":
                field["group"] = "Основные"
                if key == "Predefined":
                    field["label"] = "Предопределённое"
                elif key == "Description":
                    field["label"] = "Наименование"
            if service and key in web_service.LABELS:
                field["label"] = web_service.LABELS[key]
                field["group"] = "Данные" if key == "DataLockControlMode" else "Основные"
            if el.tag == "EventSubscription" and key in ("Source", "Event", "Handler"):
                field["group"] = "Основные"
            if metadata_settings and el.tag in ("HTTPService", "URLTemplate", "Method") and key in {
                "RootURL", "ReuseSessions", "SessionMaxAge", "Template", "HTTPMethod", "Handler"
            }:
                field["group"] = "Основные"
            if form and mapping:
                if not label:
                    field["label"] = form_field_values.label(el.tag, key, mapping, _LABELS.get(key, mapping.label))
                if mapping.default is not None:
                    field["default"] = mapping.default
                if element is el:
                    field["implicit"] = True
            if object_settings and key not in _MAIN and key != "UUID":
                if key in _LOCALIZED or key in {
                    "UseStandardCommands", "InputByString", "CreateOnInput", "ChoiceHistoryOnInput",
                    "SearchStringModeOnInputByString", "FullTextSearchOnInputByString",
                    "ChoiceDataGetModeOnInputByString", "QuickChoice", "ChoiceMode", "DefaultPresentation",
                }:
                    field["group"] = "Представление"
                elif not key.endswith("Form"):
                    field["group"] = "Данные"
            if target:
                field["target"] = target
            if kind == "readonly":
                if standard and key == "Name":
                    field["display"] = caption
                elif key == "NumberPeriodicity" and value == "Nonperiodical":
                    field["display"] = "Непериодическая"
                elif form and value == "auto":
                    field["display"] = "Авто"
                elif key in _DISPLAY_KEYS and value in _DISPLAY:
                    field["display"] = _DISPLAY[value]
            if kind == "choice":
                field["choices"] = mapping.choices if form else _choice_labels(mapping)
            if kind == "number" and mapping and mapping.limit:
                field["max"] = mapping.limit
                if key in ("CodeLength", "NumberLength") and draft(key.removesuffix("Length") + "Type") == "Number":
                    field["max"] = 38
                if el.tag == "Catalog" and key == "DescriptionLength":
                    # В ключ индекса входят родитель и владелец. У нескольких владельцев хранится и тип.
                    limits = (628, 623, 621) if draft("Hierarchical") == "true" else (634, 628, 627)
                    field["max"] = limits[min(len(prop_root.findall("Owners/Item")), 2)]
            fields.append(field)
            if ident in changes and kind in {"text", "multiline", "bool", "number", "choice", "picture"}:
                editor = "Comment" if key == "Comment" and not form else kind
                editable[ident] = (ids[element], editor, value, insert_locale)
                if mapping and mapping.default is not None and (element is el or reset is not None):
                    sparse[ident] = (key, mapping, schema, el, reset)

        def decoration_title(field, spec):
            translations = form_titles.translations(field)
            if translations is None or len(el.findall("Title")) > 1:
                add(field, "Title", "")
                return
            owner = el if field is None else field
            reset = ids.get(field)
            mode = field.get("formatted", "false") if field is not None else "false"
            add(el, "TitleFormatted", mode, "bool", _LABELS["Title"], "Основные", suffix="@TitleFormatted")
            plan = ("Title", spec, schema, el, reset)
            if fields[-1]["id"] in changes:
                sparse[fields[-1]["id"]] = plan
            for code in dict.fromkeys(("ru", *translations, *available_languages)):
                label = _LABELS["Title"] + (f" ({code})" if code != "ru" else "")
                if code in translations:
                    content = translations[code]
                    add(content, "Title", content.text or "", "multiline", label)
                else:
                    original = code == "ru" and not translations
                    suffix = ("@Title" if field is None else "") if original else "@Title:" + code
                    add(owner, "Title", "", "multiline", label, suffix=suffix)
                    if not original:
                        fields[-1].update(newTranslation=True, implicit=True)
                    elif field is None:
                        fields[-1].update(implicit=True, default="")
                    if fields[-1]["id"] in changes:
                        sparse[fields[-1]["id"]] = plan
                if code != "ru":
                    fields[-1]["language"] = code

        if prop_root.find("Name") is None:
            add(el, "Name", name, suffix="@name")
            if form and el.tag == "AdditionalColumns":
                fields[-1]["canAddColumn"] = True
                value_tables.add(node_id)
        if "uuid" in el.attrib:
            add(el, "UUID", el.get("uuid"), category="Служебные", suffix="@uuid")
        if "id" in el.attrib:
            add(el, "ID", el.get("id"), category="Служебные", suffix="@id")
        excluded = ()
        if metadata_settings and root[0].tag in EXTERNAL_FORMATS:
            excluded = _EXTERNAL_EXCLUDED.get((el.tag, parent != ids[root[0]]), ())
        for field in prop_root:
            key = field.tag
            if key in excluded:
                continue
            mapping = schema.get(key) if form else metadata_field(el.tag, key) if metadata_settings else None
            if form and key == "DisplayImportance" and mapping:
                # Старая запись в дочернем узле не действует. Оставляем её в исходном файле.
                continue
            if key in root_fields:
                mapping = root_fields[key][2]
                if key in configuration.REFERENCES or key in configuration.VALUES:
                    value = configuration.list_value(field)
                    if value is not None:
                        kind = mapping.editor(value)
                        add(field, key, value, kind, mapping=mapping)
                        if kind != "readonly":
                            ref = configuration.REFERENCES.get(key)
                            tag = "Item" if ref else "Value"
                            editable[ids[field]] = (ids[field], tag, value, key)
                            if ref:
                                fields[-1].update(placeholder=ref + ".Имя", referenceKind=ref)
                            if key == "AllowedIncomingShareRequestTypes":
                                fields[-1]["placeholder"] = "ext=txt\nmime=text/plain\nuti=public.text"
                        continue
                    mapping = Field()
            if (root_fields and key == "UsedMobileApplicationFunctionalities"
                    and prop_root.find("ConfigurationExtensionPurpose") is None):
                for item in field.findall("functionality"):
                    feature, flag = item.findtext("functionality"), item.find("use")
                    if feature and flag is not None and flag.text in ("true", "false"):
                        label = configuration.MOBILE_LABELS.get(feature, feature)
                        add(flag, key, flag.text, "bool", label, configuration.MOBILE)
                        fields[-1]["configuration"] = True
                continue
            if key in ("ChildObjects", "StandardAttributes", "InternalInfo") or key in _FORM_GROUPS:
                continue
            if key in ("AutoCommandBar", "ContextMenu", "ExtendedTooltip", "SelectedItemsActionsPanel",
                       "RowActionsPanel", "SearchStringAddition", "ViewStatusAddition", "SearchControlAddition") or (
                    el.tag == "AdditionalColumns" and key == "Column"):
                continue
            if key == "Events":
                for event in field.findall("Event"):
                    event_name = event.get("name", "Event")
                    add(event, "Event", event.text or "", "handler",
                        _LABELS.get(event_name, event_name), "События")
                    fields[-1]["event"] = event_name
                continue
            if parent is None and el.tag in ("Subsystem", "FilterCriterion") and key == "Content":
                # 通用只读摘要会截断第十项之后的引用，编辑器必须取得完整的直接组成。
                refs = list(dict.fromkeys((item.text or "").strip() for item in field if item.tag == "Item"))
                add(field, key, str(len(refs)))
                fields[-1]["members" if el.tag == "Subsystem" else "criterionRefs"] = refs
                continue
            if field in service_types:
                add(field, key, service_types[field], "text")
                fields[-1]["xdtoType"] = True
                editable[ids[field]] = (ids[field], key, service_types[field], False)
                continue
            if service and parent is None and key == "XDTOPackages":
                packages = web_service.package_values(field)
                if packages is not None:
                    add(field, key, packages, "multiline")
                    fields[-1]["placeholder"] = "URI пакета XDTO"
                    editable[ids[field]] = (ids[field], key, packages, False)
                    continue
            if metadata_settings and el.tag == "EventSubscription" and key == "Source":
                if not field.attrib and not (field.text or "").strip() and all(
                        item.tag in {"Type", "TypeSet"} and not len(item) and not item.attrib
                        and re.fullmatch(r"\S+", (item.text or "").strip())
                        and not (item.tail or "").strip() for item in field):
                    value = "\n".join(item.text.strip() for item in field)
                    add(field, key, value, "multiline")
                    editable[ids[field]] = (ids[field], "Source", value, False)
                    continue
            if metadata_settings and parent is None and key == "InputByString":
                selection = _input_by_string(el.tag, name, prop_root, field)
                if selection:
                    add(field, key, selection.initial, "choice", mapping=selection)
                    fields[-1]["items"] = [dict(name=x.text, target=_target(x.text)) for x in field]
                    editable[ids[field]] = (ids[field], "Field", selection.initial, key)
                    continue
            if form and mapping and mapping.pattern and (
                    ids[field] in marked or field.attrib or len(field) or len(prop_root.findall(key)) != 1):
                add(field, key, field.text or "", mapping=mapping)
                continue
            if form and mapping and mapping.font:
                attrs = field.attrib
                value = json.dumps(attrs, ensure_ascii=False, separators=(",", ":")) if attrs else ""
                safe = (ids[field] not in marked and len(el.findall(key)) == 1
                        and not len(field) and not (field.text or "").strip()
                        and (not attrs or _font_attributes(attrs)))
                if safe:
                    add(field, key, value, "text", mapping=mapping, reset=ids[field])
                else:
                    add(field, key, value or (field.text or "").strip(), mapping=mapping)
                continue
            if form and mapping and key in form_field_values.NESTED and mapping.kind in ("picture", "choice"):
                safe = ids[field] not in marked and len(el.findall(key)) == 1
                if mapping.kind == "picture":
                    value = _picture_ref(field) if safe else None
                    if (len(field) > 2 or len(field) and (not value or not _PICTURE_LINK.fullmatch(value))
                            or len(field) == 2 and field[1].text not in ("true", "false")):
                        value = None
                else:
                    value = form_field_values.read(field) if safe else None
                if value is None or mapping.editor(value) == "readonly":
                    add(field, key, value or (field.text or "").strip(), mapping=mapping)
                else:
                    add(field, key, value, mapping.kind, mapping=mapping, reset=ids[field])
                continue
            if (picture or form_picture) and key == "Picture" and ids[field] not in marked:
                ref = _picture_ref(field, el if form_picture else None)
                if ref is not None:
                    add(field, key, ref, "picture")
                    if form_picture and ids[field] in changes and not changes[ids[field]]:
                        sparse[ids[field]] = (key, Field(default=""), schema, el, ids[field])
                    continue
            if key == "ChoiceList" and form and mapping:
                items = literal_choices(field) if ids[field] not in marked else None
                if items is not None:
                    add(field, key, ", ".join(row["title"] or row["value"] for row in items))
                    fields[-1]["choiceItems"] = items
                    continue
            if key == "Save" and el.tag == "Attribute" and mapping and ids[field] not in marked:
                saved = _saved_fields(field)
                if saved is not None:
                    add(field, key, saved, mapping=mapping)
                    fields[-1]["savedFields"] = True
                    editable[ids[field]] = (ids[field], "Save", saved, name)
                    continue
            collection=COLLECTIONS.get((el.tag,key))
            if collection and metadata_settings and not field.attrib and all(
                    item.tag==collection[0] and not len(item) and item.text for item in field):
                add(field,key,"\n".join(item.text for item in field),"multiline")
                fields[-1]["placeholder"]=collection[1]
                editable[ids[field]]=(ids[field],collection[0],fields[-1]["value"],key)
                continue
            if key == "Type" and (len(field) or el.tag in ("Attribute", "FilterCriterion")):
                display = type_summary(prop_root)
                if display or el.tag in ("Attribute", "FilterCriterion"):
                    names = [v.text for v in field if v.tag in ("Type", "TypeSet", "TypeId") and v.text]
                    add(field, key, display, target=_target(names[0]) if len(names) == 1 else None)
                    if metadata_settings and prop_root.findtext("ObjectBelonging") == "Adopted":
                        fields[-1].update(adopted=True, types=adopted_types(el, field))
                        # 受控类型的限定符属于各自的模式，不能通过普通标量路径绕过类型编辑器。
                        continue
                    if metadata_settings:
                        fields[-1]["types"] = read_types(field, form=form)
                    elif form and el.tag == "Attribute" and parent == "0":
                        types = read_types(field, form=True)
                        source = attribute_source(el)
                        if source:
                            fields[-1]["sourceKind"] = source[0]
                        if types in ([{"type": "ValueTable"}], [{"type": "ValueTree"}]):
                            fields[-1]["canAddColumn"] = True
                            value_tables.add(node_id)
                        if (el.find("Columns") is None and el.find("Settings") is None and
                                (source or el.findtext("MainAttribute") != "true")):
                            fields[-1]["types"] = types
                    elif form and el.tag == "Column" and parent in value_tables:
                        fields[-1]["types"] = read_types(field, form=True)
                    if el.tag in ("Attribute", "Column", "Dimension", "Resource", "Constant", "CommonAttribute", "DefinedType", "SessionParameter", "AddressingAttribute"):
                        for type_name, qualifier, allowed in (
                            ("xs:string", "StringQualifiers", ("Length", "AllowedLength")),
                            ("xs:decimal", "NumberQualifiers", ("Digits", "FractionDigits", "AllowedSign")),
                        ):
                            if type_name not in names:
                                continue
                            for subkey in allowed:
                                part = field.find(f"{qualifier}/{subkey}")
                                if part is None or not part.text or len(part):
                                    continue
                                numeric = subkey in ("Length", "Digits", "FractionDigits") and part.text.isdecimal()
                                if subkey == "FractionDigits" and field.find("NumberQualifiers/Digits") is None:
                                    numeric = False
                                add(part, subkey, part.text, "number" if numeric else "readonly",
                                    category="Тип данных")
                    continue
            if form and mapping and mapping.formatted and key == "Title":
                decoration_title(field, mapping)
                continue
            if (form and schema and order_group is not None and (not mapping or mapping.kind == "readonly")
                    and len(el.findall(key)) == 1):
                stored = form_field_values.stored_value(field, mapping, ids)
                if stored is not None:
                    value, paths = stored
                    if paths is None:
                        add(field, key, value, mapping=mapping)
                        continue
                    editor = "multiline" if isinstance(paths, dict) else "text"
                    spec = Field(editor, default="", label=mapping.label if mapping else key)
                    add(field, key, value, editor, mapping=spec, reset=ids[field])
                    if ids[field] in changes:
                        editable[ids[field]] = (ids[field], "formValue", value, paths)
                    continue
            items = field.findall("item")
            if items and items[0].find("lang") is not None:
                command_tooltip = mapping and mapping.localized and el.tag == "Command" and key == "ToolTip" and form
                if command_tooltip:
                    languages = [item.findtext("lang", "") for item in items]
                    # В подсказке команды можно менять каждый простой перевод отдельно.
                    if (len(el.findall(key)) != 1 or field.attrib or len(field) != len(items) or
                            "" in languages or len(set(languages)) != len(items) or any(
                                item.attrib or [part.tag for part in item] != ["lang", "content"] or
                                any(part.attrib or len(part) for part in item) for item in items)):
                        add(field, key, "", "readonly")
                        continue
                    if "ru" not in languages:
                        add(field, key, "", "multiline", suffix="@ru", insert_locale="item", mapping=mapping)
                        if fields[-1]["id"] in changes:
                            sparse[fields[-1]["id"]] = ("item", mapping, {"item": mapping}, field, None)
                for item in sorted(items, key=lambda x: x.findtext("lang") != "ru"):
                    content = item.find("content")
                    if content is None or len(content):
                        continue
                    lang = item.findtext("lang", "")
                    label = root_fields[key][1] if key in root_fields else _LABELS.get(
                        key, mapping.label if mapping and mapping.label else key)
                    if lang != "ru":
                        label += f" ({lang})"
                    # 清空单一语言可移除属性，多语言必须保留其他译文及其节点。
                    simple = (len(field) == len(items) == 1 and len(item) == 2 and
                              not item.attrib and not content.attrib and not item.find("lang").attrib
                              and (not field.attrib or field.attrib == {"formatted": "false"}))
                    localized = mapping.localized if mapping else key in _LOCALIZED
                    reset = ids[field] if simple else ids[item] if command_tooltip else None
                    add(content, key, content.text or "", "multiline" if localized else "readonly", label,
                        mapping=mapping if reset else None, reset=reset)
                    if lang != "ru":
                        fields[-1]["language"] = lang
                continue
            references = parent is None and key in ("BasedOn", "RegisterRecords", "InputByString", "Owners")
            if len(field) or (references and not (field.text or "").strip()):
                # Avoid embedding entire configurations, DCS schemas and image contents.
                value = ", ".join((v.text or "").strip() or v.get("name") or v.tag
                                  for v in field[:10])
                if len(field) > 10 or len(value) > 500:
                    value = value[:500] + f" … ({len(field)})"
                add(field, key, value, mapping=mapping if form and key == "AdditionSource" else None)
                if references:
                    fields[-1]["items"] = [
                        dict(name=v.text, target=_target(v.text)) for v in field if v.text
                    ]
                    if key == "InputByString":
                        names = [item["name"].split(".")[-1] for item in fields[-1]["items"]]
                        fields[-1]["display"] = ", ".join(_STANDARD_NAMES.get(n, n) for n in names)
                continue
            value = field.text or ""
            if form and mapping and key == "EnableContentChange":
                value = form_field_values.content_change(value)
            kind = "readonly"
            insert_locale = False
            if field.get("{http://www.w3.org/2001/XMLSchema-instance}nil") != "true":
                if mapping and mapping.localized and not value and (
                        not field.attrib or field.attrib == {"formatted": "false"}):
                    kind, insert_locale = "multiline", True
                elif key == "Comment" and not form:
                    kind = "multiline"
                elif (not form or not schema) and key in _LOCALIZED and not value and not field.attrib:
                    kind, insert_locale = "multiline", True
                elif mapping and mapping.kind != "readonly" and not mapping.localized:
                    if not form or not field.attrib:
                        kind = mapping.editor(value)
                elif (not form or not schema) and key in _SWITCHES and value in ("true", "false"):
                    kind = "bool"
                elif (not form or not schema) and key in _DIMENSIONS and value.isdecimal():
                    kind = "number"
                elif key in ("Action", "Handler") and value:
                    kind = "handler"
            # 空本地化标签也需要 v8:item，不能直接写入普通文本。
            add(field, key, value, kind, category="События" if kind == "handler" else None,
                insert_locale=insert_locale,
                target=_target(value) if kind == "readonly" else None, mapping=mapping,
                reset=ids[field] if not field.attrib or field.attrib == {"formatted": "false"} else None)

        if picture and prop_root.find("Picture") is None:
            # В заимствованной подсистеме остаётся только Content. До выбора XML не меняется.
            add(prop_root, "Picture", "", "picture", suffix="@Picture")
            fields[-1]["implicit"] = True
            if fields[-1]["id"] in changes:
                order = ("ObjectBelonging", "Name", "Synonym", "Comment", "ExtendedConfigurationObject",
                         *initial_fields(el.tag, name, None))
                sparse[fields[-1]["id"]] = ("Picture", Field(), order, prop_root, None)

        block = configuration.BLOCK_MODE
        if (block in root_fields and root_fields[block][2].kind == "choice" and prop_root.find(block) is None
                and prop_root.find("DataLockControlMode") is not None):
            # 配置器省略默认的块存储模式，仅在用户修改后按原有元素顺序插入。
            spec = root_fields[block][2]
            order = [child.tag for child in prop_root]
            order.insert(order.index("DataLockControlMode") + 1, block)
            add(prop_root, block, "DontUse", spec.kind, suffix="@" + block, mapping=spec)
            fields[-1]["implicit"] = True
            if fields[-1]["id"] in changes:
                sparse[fields[-1]["id"]] = (block, spec, order, prop_root, None)
        if parent is None and el.tag == "FilterCriterion":
            if prop_root.find("Type") is None:
                add(prop_root, "Type", "", suffix="@Type")
                fields[-1].update(implicit=True, types=[])
            if prop_root.find("Content") is None:
                add(prop_root, "Content", "0", suffix="@Content")
                fields[-1].update(implicit=True, criterionRefs=[])
        if prop_root is not el and (el.tag in ("ScheduledJob", "DocumentNumerator") or
                                   (metadata_settings and root[0].tag == "HTTPService" and el.tag == "Method") or
                                   (service and el.tag in ("WebService", "Operation", "Parameter"))):
            # 旧版编辑器只写入少量属性，未修改的默认值不应触发 XML 重写。
            defaults = initial_fields(el.tag, name, None)
            order = ("Name", "Synonym", "Comment", *defaults)
            for key, spec in defaults.items():
                if prop_root.find(key) is not None or key in web_service.TYPES:
                    continue
                packages = key == "XDTOPackages"
                add(prop_root, key, spec.initial, "multiline" if packages else spec.kind, suffix="@" + key, mapping=spec)
                fields[-1]["implicit"] = True
                if packages:
                    fields[-1]["placeholder"] = "URI пакета XDTO"
                if fields[-1]["id"] in changes:
                    sparse[fields[-1]["id"]] = (key, spec, order, prop_root, None)
            if el.tag == "WebService":
                order = ("Name", "Synonym", "Comment", "XDTOPackages", "Namespace", *list(defaults)[2:])
            fields.sort(key=lambda p: order.index(p["key"]) if p["key"] in order else len(order))
        if metadata_settings and el.tag == "HTTPService" and prop_root is not el:
            # Старые описания без параметров сеанса загружаются платформой с этими значениями.
            order = ("Name", "Synonym", "Comment", "RootURL", *HTTP_DEFAULTS)
            for key, value in HTTP_DEFAULTS.items():
                if prop_root.find(key) is not None:
                    continue
                spec = metadata_field(el.tag, key)
                add(prop_root, key, value, spec.kind, suffix="@" + key, mapping=spec)
                fields[-1]["implicit"] = True
                if fields[-1]["id"] in changes:
                    sparse[fields[-1]["id"]] = (key, spec, order, prop_root, None)
            fields.sort(key=lambda p: order.index(p["key"]) if p["key"] in order else len(order))

        if schema and not explicit:
            # 配置器省略默认属性。仅生成可编辑投影，不向源 XML 添加节点。
            present = {child.tag for child in el}
            if "DisplayImportance" in schema:
                key = "DisplayImportance"
                spec = schema[key]
                value = el.get(key, spec.default)
                add(el, key, value, spec.editor(value), suffix="@" + key, mapping=spec)
                fields[-1]["implicit"] = key not in el.attrib
                present.add(key)
            for key, spec in schema.items():
                if key not in present:
                    value = spec.default or ""
                    if key == "Title" and spec.formatted:
                        decoration_title(None, spec)
                        continue
                    if key == "Picture" and form_picture:
                        add(el, key, "", "picture", suffix="@Picture", mapping=spec)
                        if fields[-1]["id"] in changes:
                            sparse[fields[-1]["id"]] = (key, spec, schema, el, None)
                        continue
                    add(el, key, value, spec.editor(value), suffix="@" + key,
                        insert_locale=spec.localized, mapping=spec)
                    if key == "Save" and el.tag == "Attribute":
                        fields[-1]["savedFields"] = True
                        editable[fields[-1]["id"]] = (node_id, "Save", "", name)
                        sparse[fields[-1]["id"]] = (key, spec, schema, el, None)
            rank = {key: i for i, key in enumerate(schema)}
            fields.sort(key=lambda f: rank.get(f["key"], -1 if f["key"] == "Name" else len(rank)))

        priorities = {"Основные": 0, "События": 1, "Служебные": 5}
        if object_settings:
            priorities.update({"Данные": 1, "Представление": 2, "Формы": 3})
        fields.sort(key=lambda p: priorities.get(p["group"], 4))
        standards = prop_root.findall("StandardAttributes/StandardAttribute")
        for child in standards:
            visit(child, node_id, "Стандартные реквизиты")
        # Со значениями по умолчанию платформа не выгружает эти узлы. Порядок обратный, как в её XML.
        for key in () if standards or form else reversed(standard_attributes.defaults(el)):
            standard_id = node_id + "@standard-" + key
            size = key + "Length"
            rows = [("Name", "Имя", _STANDARD_NAMES[key], "Основные"),
                    ("Default", "Изменение", "Недоступно. В XML нет узла StandardAttributes, действуют значения "
                                             "по умолчанию.", "Основные"),
                    ("Type", "Тип", standard_attributes.data_type(el, key), "Данные"),
                    (size, _LABELS.get(size), prop_root.findtext(size), "Данные")]
            nodes.append(dict(id=standard_id, parent=node_id, kind="StandardAttribute", name=_STANDARD_NAMES[key],
                              sourceName=key, group="Стандартные реквизиты", implicit=True, props=[
                                  dict(id=standard_id + "@" + field, key=field, label=label, value=value,
                                       kind="readonly", group=category)
                                  for field, label, value, category in rows if value]))
        for child in el:
            if child.tag == "ChildObjects":
                for obj in child:
                    # External references (forms, templates, configuration members)
                    # have their own source file, opened through the metadata tree.
                    if obj.find("Properties") is not None:
                        visit(obj, node_id, LABELS.get(obj.tag, obj.tag), f"{ids[child]}:{obj.tag}")
            elif root.tag == "Form":
                if child.tag == "AutoCommandBar":
                    visit(child, node_id, "Командная панель")
                elif child.tag in _FORM_GROUPS:
                    for item in child:
                        visit(item, node_id, _FORM_GROUPS[child.tag],
                              ids[child] if child.tag == "ChildItems" else None,
                              column=child.tag == "ChildItems" and el.tag in ("Table", "ColumnGroup"))
                elif el.tag == "AdditionalColumns" and child.tag == "Column":
                    visit(child, node_id, "Колонки")
                elif child.tag in ("SelectedItemsActionsPanel", "RowActionsPanel", "SearchStringAddition",
                                   "ViewStatusAddition", "SearchControlAddition") or (
                        child.tag in ("ContextMenu", "ExtendedTooltip") and len(child)):
                    visit(child, node_id, "Элементы")

    if root.tag == "Form":
        visit(root, None, "Форма")
    elif len(root) == 1:
        visit(root[0], None, "Объект")
    else:
        raise ValueError(tr("Ожидался один объект метаданных"))
    return nodes, editable, sparse


def inspect_xml(raw: bytes, *, explicit=False, title_languages=()) -> dict:
    nodes, _, _ = _project(raw, explicit=explicit, title_languages=title_languages)
    return {"nodes": nodes}


_CHOICE_MEANINGS = {
    ("Enter", "Вход"): "edit", ("EnterOnInput", "Вход при вводе"): "edit",
    ("PostalCode", "Индекс"): "postal", ("Row", "Строка"): "row", ("Send", "Отправить"): "send",
    ("None", "Нет"): "none", ("Group", "Группа"): "form",
}


def _choice(key, label):
    return tr(label, meaning=_CHOICE_MEANINGS.get((key, label)))


def translate_properties(nodes):
    """Only the outgoing document. Checks, copying and sparse XML edits use the original projection."""
    if current.get() != "en":
        return
    lookup = dictionary("").get
    form = bool(nodes and nodes[0]["kind"] == "Form")
    references = configuration.STORAGES.keys() | configuration.FORMS.keys() | {
        "DefaultLanguage", "DefaultStyle", "DefaultReportAppearanceTemplate",
    }
    # Form fields share cached schemas. Reuse each translated choice list within this response only.
    choices = {}
    for node in nodes:
        standard = node["kind"] == "StandardAttribute" and node.get("sourceName") in _STANDARD_NAMES
        if standard:
            node["name"] = lookup(node["name"], node["name"])
        for prop in node["props"]:
            label = prop["label"]
            if label == "Вид" and prop["key"] == "View":
                prop["label"] = tr("Вид", {}, "view")
            elif label == "Группа":
                prop["label"] = tr("Группа", {}, "form")
            elif "language" in prop:
                title, _, suffix = label.rpartition(" (")
                prop["label"] = lookup(title, title) + " (" + suffix
            else:
                prop["label"] = lookup(label, label)
            # 命令集合保存命令标识符列表，不能把它当作可翻译的枚举字典。
            if form and prop.get("kind") == "commandSet":
                continue
            # A large form has many thousands of simple fields. Only its enums need another lookup.
            if form and "display" not in prop:
                if prop["key"] in ("TypeLink", "UserSettingsGroup") and "choices" in prop:
                    # Attribute names stay verbatim even if they coincide with translated property names.
                    prop["choices"] = {**prop["choices"], "": tr("Не задано")}
                    continue
                if "choices" in prop:
                    source = prop["choices"]
                    ident = id(source)
                    if ident not in choices:
                        choices[ident] = {k: _choice(k, v) for k, v in source.items()}
                    prop["choices"] = choices[ident]
                continue
            key = prop["key"]
            # Group names identify sections in the page. In particular "Тип данных" controls editing.
            if "placeholder" in prop:
                prop["placeholder"] = tr(prop["placeholder"])
            if standard and key == "Name":
                prop["display"] = node["name"]
            elif standard and node.get("implicit") and key == "Default":
                prop["label"] = tr("Изменение", {}, "editing")
                prop["display"] = tr(prop["value"])
            elif "display" in prop and key not in references:
                value = prop["display"]
                if key == "ScriptVariant" and prop["value"] == "Russian":
                    prop["display"] = tr("Русский", {}, "script")
                elif key == "InputByString":
                    prop["display"] = ", ".join(tr(_STANDARD_NAMES[n]) if n in _STANDARD_NAMES else n
                                                for n in (i["name"].split(".")[-1] for i in prop["items"]))
                else:
                    prop["display"] = _choice(prop["value"], value) if "choices" in prop else lookup(value, value)
            if "choices" not in prop:
                continue
            source = prop["choices"]
            if key in references:
                # Nonempty entries are actual names from the configuration.
                prop["choices"] = {**source, "": tr(source[""])} if "" in source else source
            elif key == "ScriptVariant":
                prop["choices"] = {k: tr("Русский", {}, "script") if k == "Russian" else tr(v)
                                   for k, v in source.items()}
            elif key == "InputByString":
                prop["choices"] = {k: ", ".join(map(tr, v.split(", "))) for k, v in source.items()}
            else:
                prop["choices"] = {k: _choice(k, v) for k, v in source.items()}


def configuration_changes(raw, values):
    """Resolve the MCP allowlist to the field IDs used by the IDE save."""
    if (not isinstance(values, dict) or not values or values.keys() - {"Name", "Synonym", "DefaultLanguage"}
            or not all(isinstance(value, str) for value in values.values())):
        raise ValueError("Укажите Name, Synonym или DefaultLanguage строковыми значениями")
    root = inspect_xml(raw)["nodes"][0]
    if root["kind"] != "Configuration":
        raise ValueError("Требуется корень конфигурации")
    if "DefaultLanguage" in values:
        language = values["DefaultLanguage"]
        languages = xml(raw)[0].findall("ChildObjects/Language")
        # Свойство IDE может показывать прежнее значение отсутствующего языка.
        if not any(item.text and language == "Language." + item.text for item in languages):
            raise ValueError("Укажите существующий язык конфигурации в формате Language.Имя")
    changes = {}
    for key, value in values.items():
        fields = [p for p in root["props"] if p["key"] == key and "language" not in p]
        if len(fields) != 1:
            if key == "Synonym" and not fields and any(p["key"] == key for p in root["props"]):
                raise ValueError("У свойства Synonym нет русского перевода")
            raise ValueError(f"Свойство {key} недоступно для однозначного изменения")
        changes[fields[0]["id"]] = value
    return changes


def _spans(raw, wanted, whole=False, *, append=False):
    """Locate leaf text or, for all or selected paths, complete elements."""
    parser = expat.ParserCreate()
    stack, spans = [], {}

    def start(tag, attrs):
        path = "0"
        if stack:
            path = f"{stack[-1][0]}.{stack[-1][1]}"
            stack[-1][1] += 1
        stack.append([path, 0, parser.CurrentByteIndex])

    def end(tag):
        path, _, pos = stack.pop()
        if path not in wanted:
            return
        stop = parser.CurrentByteIndex
        # Empty tags are reported at the byte after '/>', others at '</'.
        # A quoted attribute may contain '>'.
        opening = re.compile(rb"""<(?:"[^"]*"|'[^']*'|[^"'>])*>""").match(raw, pos, stop)
        if not opening:
            raise ValueError(tr("Не найдено начало элемента XML"))
        empty = raw[opening.end()-2:opening.end()] == b"/>"
        if whole is True or whole and path in whole:
            spans[path] = (pos, stop if empty else raw.index(b">", stop) + 1)
        elif empty:
            spans[path] = (stop-2, stop, b">", b"</" + tag.encode() + b">")
        elif append and b"<" in raw[opening.end():stop]:
            # A container without child elements may still contain comments or processing instructions.
            spans[path] = (stop, stop, b"", b"")
        else:
            # Reject mixed content rather than dropping comments or CDATA.
            if b"<" in raw[opening.end():stop]:
                raise ValueError(tr("Сложное содержимое свойства доступно только для просмотра"))
            spans[path] = (opening.end(), stop, b"", b"")

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.Parse(raw, True)
    return spans


def _validate_types(nodes, changes):
    # Compare the proposed values of both numeric qualifiers, regardless of
    # the order in which the user edited them or submitted a partial draft.
    depends_on = {"CodeLength": "CodeType", "NumberLength": "NumberType"}
    if nodes and nodes[0]["kind"] == "Catalog":
        depends_on["DescriptionLength"] = "Hierarchical"
    for node in nodes:
        changed = {p["key"] for p in node["props"] if p["id"] in changes}
        for prop in node["props"]:
            if prop["id"] not in changes and depends_on.get(prop["key"]) not in changed:
                continue
            value = changes.get(prop["id"], prop["value"])
            if node["kind"] == "Configuration":
                if prop["key"] in ("Name", "NamePrefix"):
                    validate_name(value)
                ref = configuration.REFERENCES.get(prop["key"])
                if ref and isinstance(value, str):
                    for item in value.splitlines():
                        if item.strip() and not re.fullmatch(ref + r"\.[^\W\d]\w{0,79}", item.strip()):
                            raise ValueError(tr("Укажите ссылки в формате {ref}.Имя", {'ref': format(ref)}))
            if prop["kind"] == "choice" and (not isinstance(value, str) or value not in prop["choices"]):
                raise ValueError(tr("Недопустимое значение свойства «{value}»", {'value': tr(prop['label'])}))
            if prop["kind"] == "number" and value != prop.get("default") and (
                    not isinstance(value, str) or not re.fullmatch(r"0|[1-9][0-9]{0,9}", value)
                    or int(value) > prop.get("max", 9999)):
                raise ValueError(tr("«{value}» — укажите целое число от 0 до {get}", {'value': tr(prop['label']), 'get': format(prop.get('max', 9999))}))
        fields = [p for p in node["props"] if p["group"] == "Тип данных"]
        if not any(p["id"] in changes for p in fields):
            continue
        values = {p["key"]: changes.get(p["id"], p["value"]) for p in fields}
        for prop in fields:
            if prop["kind"] == "number" and prop["id"] in changes:
                value = changes[prop["id"]]
                if not isinstance(value, str) or not re.fullmatch(r"0|[1-9][0-9]{0,3}", value):
                    raise ValueError(tr("«{value}» — укажите целое неотрицательное число", {'value': tr(prop['label'])}))
        if "Length" in values:
            lower = 1 if values.get("AllowedLength") == "Fixed" else 0
            if not lower <= int(values["Length"]) <= 1024:
                raise ValueError(tr("Длина строки должна быть от {lower} до 1024", {'lower': format(lower)}))
        if "Digits" in values:
            digits = int(values["Digits"])
            if not 1 <= digits <= 38:
                raise ValueError(tr("Длина числа должна быть от 1 до 38"))
            if int(values.get("FractionDigits", "0")) > digits:
                raise ValueError(tr("Точность не может превышать длину числа"))


def _input_lengths(node, changes):
    disabled = {p["key"].removesuffix("Length") for p in node["props"]
                if p["key"] in ("CodeLength", "DescriptionLength", "NumberLength") and changes.get(p["id"]) == "0"}
    if not disabled:
        return changes
    for prop in node["props"]:
        if prop["key"] == "InputByString" and prop["kind"] == "choice":
            key = prop["id"]
            refs = changes.get(key, prop["value"]).splitlines()
            remaining = [s for s in refs if s.rsplit(".", 1)[-1] not in disabled]
            if len(remaining) != len(refs):
                if key in changes:
                    raise ValueError(tr("Ввод по строке ссылается на реквизит с нулевой длиной"))
                return {**changes, key: "\n".join(remaining)}
    return changes


def _children_xml(raw, path, items):
    line = "\r\n" if b"\r\n" in raw else "\n"
    pad = line + "\t" * path.count(".")
    return "".join(pad + "\t" + item for item in items) + pad


def _apply_values(raw, editable, changes, sparse):
    wanted, added, collections, removed = {}, {}, {}, set()
    titles = {}
    importance = {}
    for key, value in changes.items():
        if key not in editable or not isinstance(value, str):
            raise ValueError(tr("Свойство недоступно для изменения"))
        path, kind, before, insert_locale = editable[key]
        if key in sparse:
            tag, spec, schema, element, reset = sparse[key]
            if (spec.pattern or tag == "DisplayImportance") and spec.editor(value) == "readonly":
                raise ValueError(tr("Недопустимое значение свойства «{value}»", {"value": tr(spec.label)}))
            if tag == "DisplayImportance":
                importance[path] = value if value != spec.default else ""
                continue
            if value == spec.default and not spec.formatted:
                if reset:
                    removed.add(reset)
                continue
        if kind == "bool" and value not in ("true", "false"):
            raise ValueError(tr("Ожидается логическое значение"))
        if kind != "Comment" and len(value) > 65535:
            raise ValueError(tr("Превышен размер текстового свойства"))
        if kind == "formValue":
            for (ref, datatype), part in form_field_values.stored_parts(value, insert_locale).items():
                if datatype in ("decimal", "dateTime", "boolean") and not valid_choice("xs:" + datatype, part):
                    raise ValueError(tr("Недопустимое значение {key}: {value}", {"key": datatype, "value": part}))
                wanted[ref] = escape(part).encode()
            continue
        if key in sparse and tag == "EnableContentChange":
            value = form_field_values.content_change(value)
        text = escape(value.replace("\r\n", "\n").replace("\r", "\n"))
        if b"\r\n" in raw:
            text = text.replace("\n", "\r\n")
        if key in sparse and spec.formatted:
            values = titles.setdefault(reset or path, (schema, element, reset, {}))[3]
            code = None if kind == "bool" else key.partition("@Title:")[2] or "ru"
            values[code] = text
            continue
        if key in sparse and (spec.font or tag in ("Border", "TypeLink") or
                              (spec.pattern and tag.endswith("Color") and ":" in value)):
            if tag in ("Border", "TypeLink"):
                fragment = form_field_values.render(tag, value)
            elif spec.font:
                fragment = _font_xml(tag, value, spec.label)
            else:
                # A binding on a sibling does not apply to this element.
                declaration = designer_xml.namespaces(value.split(":", 1)[0], "2.20")
                fragment = f"<{tag}{declaration}>{text}</{tag}>".encode()
            if reset is None:
                added.setdefault(path, (schema, element, {}))[2][tag] = fragment
            else:
                collections[path] = fragment
            continue
        if kind == "picture":
            if not value:
                collections[path] = b"<Picture/>"
                continue
            if not _PICTURE_LINK.fullmatch(value):
                raise ValueError(tr("Выберите общую или стандартную картинку"))
            inserting = key in sparse and reset is None
            owner = path + ".0" if inserting else path
            ns = "" if b"xmlns:xr=" in raw else ' xmlns:xr="http://v8.1c.ru/8.3/xcf/readable"'
            # Конфигуратор 8.5.1 при выборе картинки пишет true.
            content = _children_xml(raw, owner, [f"<xr:Ref>{value}</xr:Ref>",
                                                 "<xr:LoadTransparent>true</xr:LoadTransparent>"])
            picture_tag = tag if key in sparse else "Picture"
            if picture_tag in form_field_values.PICTURES:
                ns = designer_xml.namespaces("xr", "2.20")
            fragment = f"<{picture_tag}{ns}>{content}</{picture_tag}>".encode()
            if inserting:
                added.setdefault(path, (schema, element, {}))[2][tag] = fragment
            else:
                collections[path] = fragment
            continue
        if kind in web_service.TYPES:
            _spans(raw, {path})
            collections[path] = web_service.encode_type(kind, value)
            continue
        if kind == "XDTOPackages":
            collections[path] = web_service.encode_packages(raw, path, before, value, _spans)
            continue
        if kind == "Save":
            items, known = value.splitlines(), before.splitlines()
            # Повторы из самого файла убираются при первой правке списка, новые недопустимы.
            items = [item for i, item in enumerate(items) if known.count(item) < 2 or item not in items[:i]]
            if len(set(items)) != len(items) or any(
                    item not in known and not re.fullmatch(re.escape(insert_locale) + r"(?:\.\w+)*", item)
                    for item in items):
                raise ValueError(tr("Укажите уникальные пути к данным реквизита формы"))
            owner = path + ".0" if key in sparse else path
            content = _children_xml(raw, owner, [f"<Field>{escape(item)}</Field>" for item in items])
            fragment = f"<Save>{content}</Save>".encode()
            if key in sparse:
                added.setdefault(path, (schema, element, {}))[2][tag] = fragment
            elif items:
                collections[path] = fragment
            else:
                removed.add(path)
            continue
        if kind == "Source":
            items = [s.strip() for s in value.splitlines() if s.strip()]
            original = {ref: f"{path}.{i}" for i, ref in enumerate(before.splitlines())}
            tags, seen = {}, set()
            # 缺少配置前缀是格式错误，应提示可直接使用的值。
            for item in items:
                if item not in original:
                    tag = source_tag(item)
                    if not tag:
                        prefixed = f"cfg:{item}"
                        if source_tag(prefixed):
                            raise ValueError(tr("Для нового источника подписки в Source обязателен префикс cfg:, например «{prefixed}».", {"prefixed": prefixed}))
                        raise ValueError(tr("Некорректное значение Source «{item}». Используйте формат cfg:Тип или cfg:Тип.ИмяОбъекта.", {"item": item}))
                    tags[item] = tag
                if item in seen:
                    raise ValueError(tr("Повторяется тип источника подписки в Source «{item}». Укажите каждый тип один раз.", {"item": item}))
                seen.add(item)
            retained = {original[s]: s for s in items if s in original}
            # 未知的来源可能来自其他平台版本，保留用户没有移除的原始 XML 元素。
            saved = {retained[key]: raw[start:stop].decode("utf8")
                     for key, (start, stop) in _spans(raw, retained, whole=True).items()} if retained else {}
            content = _children_xml(raw, path, [saved[s] if s in saved else f"<v8:{tags[s]}>{s}</v8:{tags[s]}>"
                                                for s in items])
            collections[path] = f"<Source>{content}</Source>".encode() if items else b"<Source/>"
            continue
        if kind == "Value" and insert_locale in configuration.VALUES:
            items = configuration.render_values(insert_locale, value)
            content = _children_xml(raw, path, items)
            collections[path] = (f"<{insert_locale}>{content}</{insert_locale}>" if items
                                 else f"<{insert_locale}/>").encode()
            continue
        if kind in ("Item","Field"):
            items=[line.strip() for line in value.splitlines() if line.strip()]
            pattern=r"\w+(?:\.\w+)+"
            if len(set(items))!=len(items) or any(not re.fullmatch(pattern,s) for s in items):
                raise ValueError(tr("Укажите по одной уникальной ссылке метаданных в строке"))
            tag="xr:"+kind
            attr=' xsi:type="xr:MDObjectRef"' if kind=="Item" else ''
            content = _children_xml(raw, path, [f"<{tag}{attr}>{item}</{tag}>" for item in items])
            collections[path] = (f"<{insert_locale}>{content}</{insert_locale}>" if items
                                 else f"<{insert_locale}/>").encode()
            continue
        if insert_locale:
            ns = "" if f'xmlns:v8="{_CORE}"'.encode() in raw else f' xmlns:v8="{_CORE}"'
            parts = _children_xml(raw, path + ".0", ["<v8:lang>ru</v8:lang>", f"<v8:content>{text}</v8:content>"])
            item = f"<v8:item{ns}>{parts}</v8:item>"
            text = item if insert_locale == "item" else _children_xml(raw, path, [item])
        if key in sparse and reset is None:
            _, _, values = added.setdefault(path, (schema, element, {}))
            if tag == "XDTOPackages":
                values[tag] = web_service.encode_packages(raw, None, "", value, _spans)
            elif insert_locale == "item":
                values[tag] = text.encode("utf-8")
            else:
                values[tag] = spec.render(tag, text).encode("utf-8")
        else:
            wanted[path] = text.encode("utf-8")
    if importance:
        spans = _spans(raw, importance, whole=True)
        for path, (start, end) in sorted(spans.items(), key=lambda item: item[1], reverse=True):
            raw = form_field_values.set_importance(raw, start, end, importance[path])
    if titles:
        spans = _spans(raw, {path for path, (_, _, reset, _) in titles.items() if reset}, whole=True)
        for path, (schema, element, reset, values) in titles.items():
            mode = values.pop(None, None)
            owner = path if reset else path + ".0"
            items = []
            ns = f' xmlns:v8="{_CORE}"'
            for code, text in values.items():
                parts = _children_xml(raw, owner + ".0", [f"<v8:lang>{code}</v8:lang>",
                                                         f"<v8:content>{text}</v8:content>"])
                items.append(f"<v8:item{ns}>{parts}</v8:item>")
            if reset:
                start, end = spans[path]
                fragment = raw[start:end]
            else:
                fragment = b'<Title formatted="false"/>'
            content = _children_xml(raw, owner, items).encode() if items else b""
            updated = form_titles.update(fragment, mode, content)
            if reset:
                collections[path] = updated
            else:
                added.setdefault(path, (schema, element, {}))[2]["Title"] = updated
    if collections:
        spans=_spans(raw,collections,whole=True)
        for ref,(start,end) in sorted(spans.items(),key=lambda item:item[1],reverse=True):
            raw=raw[:start]+collections[ref]+raw[end:]
    if not wanted:
        return raw, added, removed
    spans = _spans(raw, wanted)
    if spans.keys() != wanted.keys():
        raise ValueError(tr("Не найден фрагмент для записи"))
    result = bytearray()
    previous = 0
    for path, (start, end, prefix, suffix) in spans.items():
        if not wanted[path] and not prefix and raw[end:end+2] == b"</":
            # 清空叶子时使用 Designer 的空元素写法，保留原有属性。
            start, end, prefix = start - 1, raw.index(b">", end) + 1, b"/>"
        result.extend(raw[previous:start])
        result.extend(prefix + wanted[path] + suffix)
        previous = end
    result.extend(raw[previous:])
    return bytes(result), added, removed


def _new_slot(path, orders):
    indices = path.split(".")
    for i in range(len(indices)):
        original = ".".join(indices[:i+1])
        yield orders.get(original, original).split(".")[-1]


def _patch_sparse(raw, added, removed, orders):
    # 先完成叶值和重排，再统一修改结构，避免父节点的插入使子节点路径失效。
    def moved(path):
        return ".".join(_new_slot(path, orders))

    deletes = {moved(path) for path in removed}
    before, after, empty = {}, {}, {}
    for original, (schema, element, values) in added.items():
        path = moved(original)
        ranks = {key: i for i, key in enumerate(schema)}
        for tag in sorted(values, key=ranks.get):
            content = values[tag]
            if not len(element):
                empty.setdefault(path, []).append(content)
                continue
            index = next((i for i, child in enumerate(element)
                          if ranks.get(child.tag, len(schema)) > ranks[tag]), len(element))
            if index == len(element):
                after.setdefault(f"{path}.{index-1}", []).append(content)
            else:
                before.setdefault(f"{path}.{index}", []).append(content)

    anchors = deletes | before.keys() | after.keys()
    spans = _spans(raw, anchors, whole=True) if anchors else {}
    edits = []
    for key, (start, end) in spans.items():
        line = raw.rfind(b"\n", 0, start)
        gap = b""
        if line >= 0 and not raw[line+1:start].strip():
            gap = raw[line - int(raw[line-1:line] == b"\r"):start]
        left, right = before.get(key, []), after.get(key, [])
        if key in deletes:
            if b"<!" in raw[start:end] or b"<?" in raw[start:end]:
                raise ValueError(tr("Свойство содержит дополнительную XML-разметку"))
            edits.append((start-len(gap), end, b"".join(gap + v for v in left + right)))
        else:
            if left:
                edits.append((start, start, gap.join(left) + gap))
            if right:
                edits.append((end, end, gap + gap.join(right)))
    leaves = _spans(raw, empty, append=True) if empty else {}
    for key, (start, end, prefix, suffix) in leaves.items():
        edits.append((start, end, prefix + b"".join(empty[key]) + suffix))
    if spans.keys() != anchors or leaves.keys() != empty.keys():
        raise ValueError(tr("Не найден элемент формы для изменения свойства"))
    result = bytearray(raw)
    for start, end, fragment in sorted(edits, reverse=True):
        result[start:end] = fragment
    return bytes(result)


def _apply_order(raw, nodes, orders):
    groups = {node["id"]: node["orderGroup"] for node in nodes if "orderGroup" in node}
    if not all(isinstance(slot, str) for slot in orders.values()) or set(orders) != set(orders.values()):
        raise ValueError(tr("Перестановка не должна удалять или дублировать узлы"))
    moves = {}
    for source, dest in orders.items():
        if source not in groups or groups[source] != groups.get(dest):
            raise ValueError(tr("Нельзя переносить узел в другую группу"))
        if source != dest:
            moves.setdefault(groups[source], {})[source] = dest
    spans = _spans(raw, orders, whole=True)
    result = bytearray(raw)
    # Move inner groups first. Each permutation preserves the byte count of
    # its parent, so any ancestor or unrelated group's offsets remain valid.
    for group in sorted(moves, key=lambda g: g.count("."), reverse=True):
        updates = [(spans[dst], result[slice(*spans[src])]) for src, dst in moves[group].items()]
        for (start, end), fragment in sorted(updates, reverse=True):
            result[start:end] = fragment
    return bytes(result)


# Properties that name another element of the form.
_ITEM_REFERENCES = {"AdditionSource", "AssociatedTableElementId", "UserSettingsGroup", "CustomSettingsFolder", "GroupList"}


def item_links(root):
    return set(root.iterfind("MobileDeviceCommandBarContent/Item/Value")) | set(
        root.iterfind("Attributes/ConditionalAppearance//selection//field"))


def _release_items(raw, names):
    """1C does not load a form with commands or data of a missing element, so the references go with the removed ones."""
    root = xml(raw)
    links = item_links(root)
    ids, resets, cuts = {root: "0"}, set(), set()
    if root.find("BaseForm") is not None:
        root.remove(root.find("BaseForm"))
    # An empty list of fields means the whole form, so the appearance goes with its last field.
    # 1C leaves out an empty mobile command bar.
    lost = {n for n in links if (n.text or "").strip() in names}
    empty = {bar for bar in root.iterfind("MobileDeviceCommandBarContent")
             if all(v in lost for v in bar.iterfind("Item/Value"))}
    for appearance in root.iterfind("Attributes/ConditionalAppearance"):
        rules = {rule for rule in appearance.iterfind("item")
                 if (fields := rule.findall("selection//field")) and all(f in lost for f in fields)}
        empty.update({appearance} if rules and len(rules) == len(appearance) else rules)
    for parent in root.iter():
        for i, node in enumerate(parent):
            ids[node] = f"{ids[parent]}.{i}"
            value = (node.findtext("Item") if node.tag == "AdditionSource" else node.text or "") or ""
            parts = value.strip().split(".")
            if node in empty:
                cuts.add(ids[node])
            elif node in links and value.strip() in names:
                cuts.add(ids[parent])
            elif node.tag == "CommandName" and parts[:2] == ["Form", "Item"] and parts[2:3] and parts[2] in names:
                resets.add(ids[node])
            elif node.tag.endswith("DataPath") and parts[0] in ("Items", "Элементы") and parts[1:2] and parts[1] in names:
                # A link of choice parameters or of a type has no sense without its path.
                cuts.add(ids[parent if parent.tag in ("Link", "TypeLink") else node])
            elif (node.tag == "CommandSource" and parts[0] == "Item" and parts[1:2] and parts[1] in names
                  or node.tag in _ITEM_REFERENCES and value.strip() in names):
                cuts.add(ids[node])
    # What lies inside a removed node goes with it.
    outer = tuple(ids[node] + "." for node in empty)
    resets, cuts = ({ref for ref in refs if not ref.startswith(outer)} for refs in (resets, cuts))
    spans = _spans(raw, resets | cuts, whole=True) if resets or cuts else {}
    for ref, (start, end) in sorted(spans.items(), key=lambda item: item[1], reverse=True):
        if ref in resets:
            raw = raw[:start] + b"<CommandName>0</CommandName>" + raw[end:]
        else:
            raw = raw[:start].rstrip() + raw[end:]
    return raw


def patch_xml(raw: bytes, changes: dict[str, str], orders: dict[str, str] | None = None, remove_items=(),
              *, title_languages=()) -> bytes:
    if not isinstance(changes, dict) or (orders is not None and not isinstance(orders, dict)):
        raise ValueError(tr("Некорректный набор изменений"))
    nodes, editable, sparse = _project(raw, changes, title_languages=title_languages)
    if remove_items:
        # Remove only visual controls. Auxiliary nodes such as ContextMenu belong to their field.
        controls = {n["id"] for n in nodes if n.get("orderGroup") and n["group"] == "Элементы"}
        if nodes[0]["kind"] != "Form" or not set(remove_items) <= controls:
            raise ValueError(tr("Удалить можно только размещённые элементы формы"))
        prefixes = tuple(ref + "." for ref in remove_items)
        # A nested element leaves together with its container.
        remove_items = [ref for ref in remove_items if not ref.startswith(prefixes)]
        changes = dict(changes)
        gone = set()
        for node in nodes:
            if node["id"] in remove_items or node["id"].startswith(prefixes):
                gone.add(node["name"])
                for prop in node["props"]:
                    changes.pop(prop["id"], None)
    # Явный сброс удаляет и узел со значением по умолчанию. Он может мешать смене вида.
    resets = {p["id"] for n in nodes if n.get("orderGroup") for p in n["props"]
              if p["id"] in sparse and not p.get("implicit") and p.get("default") == changes.get(p["id"])}
    changes = {k: v for k, v in changes.items() if k not in editable or v != editable[k][2] or k in resets}
    _validate_types(nodes, changes)
    if nodes and nodes[0]["kind"] in INPUT_ATTRIBUTES:
        changes = _input_lengths(nodes[0], changes)
    data, added, removed = _apply_values(raw, editable, changes, sparse)
    removed.update(remove_items)
    if orders:
        data = _apply_order(data, nodes, orders)
    if added or removed:
        data = _patch_sparse(data, added, removed, orders or {})
    if remove_items:
        data = _release_items(data, gone)
    ET.fromstring(data)
    return data
