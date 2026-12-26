"""Editable root properties of Designer configurations and extensions."""

from language import tr
from xml.sax.saxutils import escape

from xml_schema import Field
from xml_profiles import active

MAIN = "Основные"
VIEW = "Представление"
DEV = "Разработка"
HELP = "Справочная информация"
COMPAT = "Совместимость"
MOBILE = "Функциональность мобильного приложения"
INTERFACE = {
    "Version8_5": "Версия 8.5",
    "Version8_5EnableTaxi": "Версия 8.5. Разрешить Такси",
    "TaxiEnableVersion8_5": "Такси. Разрешить Версия 8.5",
    "Taxi": "Такси",
    "TaxiEnableVersion8_2": "Такси. Разрешить Версия 8.2",
    "Version8_2EnableTaxi": "Версия 8.2. Разрешить Такси",
    "Version8_2": "Версия 8.2",
}
USE = {"DontUse": "Не использовать", "UseWithWarnings": "Использовать с предупреждениями",
       "Use": "Использовать"}
PURPOSES = {"PlatformApplication": "Приложение для платформы",
            "MobilePlatformApplication": "Приложение для мобильной платформы"}
EXTENSION_PURPOSES = {"Patch": "Исправление", "Customization": "Адаптация", "AddOn": "Дополнение"}
REFERENCES = {"DefaultRoles": "Role", "StandaloneConfigurationRestrictionRoles": "Role",
              "AdditionalFullTextSearchDictionaries": "CommonTemplate"}
VALUES = {"UsePurposes": "app:ApplicationUsePurpose", "MobileApplicationURLs": "xs:string",
          "AllowedIncomingShareRequestTypes": "app:AllowedIncomingShareRequestType"}
BLOCK_MODE = "BinaryDataBlockStorageUseMode"
XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"
TEXTS = {
    "Caption": "Заголовок", "ShortCaption": "Краткий заголовок",
    "BriefInformation": "Краткая информация", "DetailedInformation": "Подробная информация",
    "Copyright": "Авторские права", "VendorInformationAddress": "Адрес информации о поставщике",
    "ConfigurationInformationAddress": "Адрес информации о конфигурации",
}
STORAGES = {
    "CommonSettingsStorage": "Хранилище общих настроек",
    "ReportsUserSettingsStorage": "Хранилище пользовательских настроек отчётов",
    "ReportsVariantsStorage": "Хранилище вариантов отчётов",
    "FormDataSettingsStorage": "Хранилище настроек данных форм",
    "DynamicListsUserSettingsStorage": "Хранилище пользовательских настроек динамических списков",
    "URLExternalDataStorage": "Хранилище внешних данных навигационных ссылок",
}
FORMS = {
    "DefaultReportForm": "Основная форма отчёта",
    "DefaultReportSettingsForm": "Основная форма настроек отчёта",
    "DefaultReportVariantForm": "Основная форма варианта отчёта",
    "DefaultDynamicListSettingsForm": "Основная форма настроек динамического списка",
    "DefaultDataHistoryChangeHistoryForm": "Основная форма истории изменений истории данных",
    "DefaultDataHistoryVersionDataForm": "Основная форма данных версии истории данных",
    "DefaultDataHistoryVersionDifferencesForm": "Основная форма различий версий истории данных",
    "DefaultCollaborationSystemUsersChoiceForm": "Основная форма выбора пользователей системы взаимодействия",
}


MOBILE_LABELS = {
    "Biometrics": "Биометрия", "Location": "Местоположение", "BackgroundLocation": "Местоположение в фоне",
    "BluetoothPrinters": "Принтеры Bluetooth", "WiFiPrinters": "Принтеры Wi-Fi", "Contacts": "Контакты",
    "Calendars": "Календари", "PushNotifications": "Push-уведомления", "LocalNotifications": "Локальные уведомления",
    "InAppPurchases": "Встроенные покупки", "PersonalComputerFileExchange": "Обмен файлами с компьютером",
    "Ads": "Реклама", "NumberDialing": "Набор номера", "CallProcessing": "Обработка вызовов",
    "CallLog": "Журнал вызовов", "AutoSendSMS": "Автоматическая отправка SMS", "ReceiveSMS": "Приём SMS",
    "SMSLog": "Журнал SMS", "Camera": "Камера", "Microphone": "Микрофон", "MusicLibrary": "Музыка",
    "PictureAndVideoLibraries": "Фото и видео", "AudioPlaybackAndVibration": "Звук и вибрация",
    "BackgroundAudioPlaybackAndVibration": "Звук и вибрация в фоне", "InstallPackages": "Установка пакетов",
    "OSBackup": "Резервное копирование средствами ОС", "ApplicationUsageStatistics": "Статистика использования",
    "BarcodeScanning": "Сканирование штрихкодов", "BackgroundAudioRecording": "Запись звука в фоне",
    "AllFilesAccess": "Доступ ко всем файлам", "Videoconferences": "Видеоконференции", "NFC": "NFC",
    "DocumentScanning": "Сканирование документов", "SpeechToText": "Распознавание речи",
    "Geofences": "Геозоны", "IncomingShareRequests": "Входящие запросы «Поделиться»",
    "AllIncomingShareRequestsTypesProcessing": "Все типы запросов «Поделиться»", "TextToSpeech": "Синтез речи",
}


def list_value(field):
    """Only expose collection shapes that can be round-tripped without losing attributes."""
    items = []
    ref = field.tag in REFERENCES
    typename = "xr:MDObjectRef" if ref else VALUES[field.tag]
    if field.attrib or (field.text or "").strip():
        return None
    for child in field:
        if child.tag != ("Item" if ref else "Value") or child.attrib != {XSI_TYPE: typename}:
            return None
        if field.tag == "AllowedIncomingShareRequestTypes":
            if ([part.tag for part in child] != ["mime", "uti", "ext", "processingVariant", "isCustom"]
                    or child[3].text != "0" or child[4].text != "false" or any(len(part) for part in child)
                    or child[3].attrib != {XSI_TYPE: "xs:decimal"} or any(child[i].attrib for i in (0, 1, 2, 4))):
                return None
            values = [f"{part.tag}={part.text}" for part in child[:3] if part.text]
            if len(values) != 1:
                return None
            items.append(values[0])
        elif len(child) or not child.text or len(child.text.splitlines()) != 1:
            return None
        else:
            items.append(child.text)
    return "\n".join(items)


def render_values(key, value):
    rows = [s.strip() for s in value.splitlines() if s.strip()]
    if len(rows) != len(set(rows)):
        raise ValueError(tr("Уберите повторяющиеся значения"))
    items = []
    for row in rows:
        content = escape(row)
        if key == "AllowedIncomingShareRequestTypes":
            tag, _, data = row.partition("=")
            if tag not in ("mime", "uti", "ext") or not data.strip():
                raise ValueError(tr("Укажите по одному типу в строке, например ext=txt или mime=text/plain"))
            content = "".join(f"<app:{k}>{escape(data)}</app:{k}>" if tag == k else f"<app:{k}/>"
                              for k in ("mime", "uti", "ext"))
            content += ('<app:processingVariant xsi:type="xs:decimal">0</app:processingVariant>'
                        '<app:isCustom>false</app:isCustom>')
        items.append(f'<v8:Value xsi:type="{VALUES[key]}">{content}</v8:Value>')
    return items


def compatibility_modes(modern):
    versions = ["8.1", "8.2.13", "8.2.16", *(f"8.3.{i}" for i in range(1, 28))]
    if modern:
        versions.append("8.5.1")
    return {"DontUse": "Не использовать",
            **{"Version" + v.replace(".", "_"): tr("Версия {v}", {"v": v}) for v in reversed(versions)}}


def fields(cfg, version):
    props = cfg.find("Properties")
    extension = props.find("ConfigurationExtensionPurpose") is not None
    modern = active(version)[-1].version == "2.21"
    modes = compatibility_modes(modern)
    result = {}

    def add(group, key, label, kind="text"):
        spec = Field("choice", choices=kind) if isinstance(kind, dict) else Field(kind, localized=kind == "localized")
        result[key] = group, label, spec

    def reference(group, key, label, kind):
        choices = {"": "Не выбрано"}
        choices.update({kind + "." + child.text: child.text for child in cfg.findall("ChildObjects/" + kind)
                        if child.text})
        current = props.findtext(key)
        if current:
            choices.setdefault(current, current)
        add(group, key, label, choices)

    add(MAIN, "Name", "Имя")
    add(MAIN, "Synonym", "Синоним", "localized")
    add(MAIN, "Comment", "Комментарий", "multiline")
    add(MAIN, "ScriptVariant", "Вариант встроенного языка", {"Russian": "Русский", "English": "Английский"})
    add(MAIN, "DefaultRoles", "Основные роли", "multiline")
    for key, label in TEXTS.items():
        add(VIEW, key, label, "localized")
    add(DEV, "Vendor", "Поставщик")
    add(DEV, "Version", "Версия")
    if extension:
        add(MAIN, "ConfigurationExtensionPurpose", "Назначение расширения конфигурации",
            EXTENSION_PURPOSES)
        add(MAIN, "KeepMappingToExtendedConfigurationObjectsByIDs",
            "Поддерживать соответствие объектам расширяемой конфигурации по внутренним идентификаторам", "bool")
        add(MAIN, "NamePrefix", "Префикс имён")
        add(COMPAT, "ConfigurationExtensionCompatibilityMode", "Режим совместимости расширения конфигурации", modes)
    own = set(result)
    add(MAIN, "DefaultRunMode", "Основной режим запуска",
        {"ManagedApplication": "Управляемое приложение", "OrdinaryApplication": "Обычное приложение"})
    add(MAIN, "UsePurposes", "Назначения использования",
        {**PURPOSES, "\n".join(PURPOSES): "Приложение для платформы и мобильной платформы"})
    add(MAIN, "StandaloneConfigurationRestrictionRoles", "Роли ограничения автономной конфигурации", "multiline")
    add(MAIN, "AdditionalFullTextSearchDictionaries", "Дополнительные словари полнотекстового поиска", "multiline")
    add(MAIN, "MobileApplicationURLs", "Навигационные ссылки мобильного приложения", "multiline")
    add(MAIN, "AllowedIncomingShareRequestTypes", "Допустимые типы входящих запросов «Поделиться»", "multiline")
    for key, label in STORAGES.items():
        reference(MAIN, key, label, "SettingsStorage")
    add(VIEW, "MainClientApplicationWindowMode", "Режим основного окна клиентского приложения",
        {"Normal": "Обычный", "Workplace": "Рабочее место", "EmbeddedWorkplace": "Встроенное рабочее место",
         "FullscreenWorkplace": "Полноэкранное рабочее место", "Kiosk": "Киоск"})
    reference(VIEW, "DefaultLanguage", "Основной язык", "Language")
    reference(VIEW, "DefaultStyle", "Основной стиль", "Style")
    for key, label in FORMS.items():
        reference(VIEW, key, label, "CommonForm")
    reference(VIEW, "DefaultReportAppearanceTemplate", "Основной макет оформления отчёта", "CommonTemplate")
    add(DEV, "UpdateCatalogAddress", "Адрес каталога обновлений")
    add(HELP, "IncludeHelpInContents", "Включать в содержание справки", "bool")
    add(COMPAT, "DataLockControlMode", "Режим управления блокировкой данных",
        {"Automatic": "Автоматический", "Managed": "Управляемый", "AutomaticAndManaged": "Автоматический и управляемый"})
    add(COMPAT, BLOCK_MODE, "Режим использования блочного хранения двоичных данных",
        {"DontUse": "Не использовать", "Use": "Использовать"})
    add(COMPAT, "ObjectAutonumerationMode", "Режим автонумерации объектов",
        {"AutoFree": "Освобождать автоматически", "NotAutoFree": "Не освобождать автоматически"})
    add(COMPAT, "ModalityUseMode", "Режим использования модальности", USE)
    add(COMPAT, "SynchronousPlatformExtensionAndAddInCallUseMode",
        "Режим использования синхронных вызовов расширений платформы и внешних компонент", USE)
    add(COMPAT, "InterfaceCompatibilityMode", "Режим совместимости интерфейса",
        INTERFACE if modern else {k: v for k, v in INTERFACE.items() if "8_5" not in k})
    add(COMPAT, "CompatibilityMode", "Режим совместимости", modes)
    if extension:
        # 只显示扩展 XML 中已有的继承值，不能通过通用属性面板回写。
        for key in result.keys() - own:
            group, label, spec = result[key]
            result[key] = group, label, Field(choices=spec.choices)
    return result
