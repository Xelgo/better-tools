"""Usages of methods and metadata objects on a synthetic configuration with an extension."""

import os
import re
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c")
)
import app
import language
import usages
from check_forms import descriptor, write
from properties import inspect_xml

# [[key kind]] marks an expected row of the target with this key. The marks are not written to files.
MARK = re.compile(r"\[\[(\w+) ([^]]+)]]")
TARGETS = {
    "common": dict(modulePath="CommonModules/Общий/Ext/Module.bsl", method="посчитать"),
    "global": dict(modulePath="CommonModules/Глобальный/Ext/Module.bsl", method="Известить"),
    "object": dict(modulePath="Documents/Заказ/Ext/ObjectModule.bsl", method="Рассчитать"),
    "manager": dict(modulePath="Catalogs/Товары/Ext/ManagerModule.bsl", method="Найти"),
    "form": dict(modulePath="Documents/Заказ/Forms/Форма/Ext/Form/Module.bsl", method="Обработать"),
    "private": dict(modulePath="CommonModules/Общий/Ext/Module.bsl", method="Скрытый"),
    "service": dict(modulePath="HTTPServices/Обмен/Ext/Module.bsl", method="Принять"),
    "goods": dict(fqn="Справочник.товары"),
    "register": dict(fqn="AccumulationRegister.Остатки"),
    "option": dict(fqn="ФункциональнаяОпция.Склады"),
    "module": dict(fqn="CommonModule.Общий"),
    "role": dict(fqn="Role.Менеджер"),
    "source": dict(fqn="ExternalDataSource.Склад"),
    "twice": dict(modulePath="CommonModules/Ветки/Ext/Module.bsl", method="Обновить"),
    "everyone": dict(fqn="CommonModule.Глобальный"),
    "field": dict(fqn="CommonAttribute.Организация"),
    "constant": dict(fqn="Constant.Валюта"),
    "session": dict(fqn="SessionParameter.Пользователь"),
    "route": dict(modulePath="BusinessProcesses/Согласование/Ext/ObjectModule.bsl", method="ПередСтартом"),
}


def attribute(name, *types):
    items = "".join(f"\n<v8:Type>{kind}</v8:Type>" for kind in types)
    return f'<Attribute uuid="{uuid4()}"><Properties><Name>{name}</Name><Type>{items}</Type></Properties></Attribute>'


MAIN = {
    "Configuration.xml": descriptor("Configuration", "Пример", "".join(
        f"<{kind}>{name}</{kind}>" for kind, name in [
            ("Subsystem", "Продажи"), ("CommonModule", "Общий"), ("CommonModule", "Другой"),
            ("CommonModule", "Глобальный"), ("Role", "Менеджер"), ("EventSubscription", "ПриЗаписи"),
            ("ScheduledJob", "Пересчет"), ("FunctionalOption", "Склады"), ("DefinedType", "Владелец"),
            ("HTTPService", "Обмен"), ("Catalog", "Товары"), ("Catalog", "Склады"), ("Document", "Заказ"),
            ("Report", "Продажи"), ("AccumulationRegister", "Остатки"),
            ("CommonModule", "Строки"), ("Document", "Счет"), ("BusinessProcess", "Согласование"),
            ("ExternalDataSource", "Склад"), ("CommonModule", "Ветки"), ("CommonAttribute", "Организация"),
            ("Constant", "Валюта"), ("SessionParameter", "Пользователь")])),
    "CommonModules/Общий.xml": descriptor("CommonModule", "Общий", "", "<Global>false</Global>"),
    "CommonModules/Другой.xml": descriptor("CommonModule", "Другой"),
    "CommonModules/Глобальный.xml": descriptor("CommonModule", "Глобальный", "", "<Global>true</Global>"),
    "CommonModules/Общий/Ext/Module.bsl": """
Функция Посчитать(А, Б = Неопределено) Экспорт
    // Посчитать(1), Общий.Посчитать(1)
    Возврат ПОСЧИТАТЬ(А - 1); [[common вызов]]
КонецФункции

Процедура Скрытый()
    Посчитать = 1; Структура.Посчитать = 2; Текст = "Посчитать(1) Общий.Посчитать(2)"; [[common возможно]] [[module возможно]]
    О = Новый ОписаниеОповещения("Посчитать", ЭтотОбъект); [[common обработчик оповещения]]
КонецПроцедуры

Скрытый(); [[private вызов]]
""",
    "CommonModules/Глобальный/Ext/Module.bsl": """
Процедура Известить(Текст) Экспорт
КонецПроцедуры
""",
    # The same method name in another module is a different method.
    "CommonModules/Другой/Ext/Module.bsl": """
Функция Посчитать(А) Экспорт
    Возврат Посчитать(А) + Другой.Посчитать(А);
КонецФункции

&НаСервере
Асинх Процедура Вызовы(Параметр, Знач Модуль = Неопределено) Экспорт
    Перем Итог;
    А = общий.посчитать(1) + Общий . Посчитать(2); [[common вызов]] [[module код]]
    А = Общий. [[module код]]
        // между частями
        Посчитать [[common вызов]]
        (3);
    Модуль.Посчитать(1); [[common возможно]]
    Модуль.Скрытый();
    Структура.Общий.Посчитать(1); [[module возможно]]
    ПолучитьМодуль(1).Посчитать(1);
    Известить("А"); [[global вызов]] [[everyone вызов]]
    ФоновыеЗадания.Выполнить("Общий.Посчитать", Параметры); [[common фоновое задание]] [[module имя в строке]]
    Длительные.Запустить(Ид, "Общий.Посчитать"); [[common возможно]] [[module имя в строке]]
    О = Новый ОписаниеОповещения("Посчитать", Общий, Новый Структура("А, Б", 1, 2)); [[common обработчик оповещения]] [[module код]]
    О = Новый ОписаниеОповещения("Посчитать", Другой);
    О = Новый ОписаниеОповещения("Посчитать", Модуль); [[common возможно]]
    О = Новый NotifyDescription("Готово", ЭтотОбъект, , "Посчитать", Общий); [[common обработчик оповещения]] [[module код]]
    М = ОбщегоНазначения.ОбщийМодуль("Общий"); [[module код]]
    Справочники.Товары.Найти(1); [[manager вызов]] [[goods код]]
    Catalogs.Товары.Найти(1); [[manager вызов]] [[goods код]]
    Справочники.Склады.Найти(1);
    Справочники.Товары.СоздатьЭлемент().Найти(1); [[manager возможно]] [[goods код]]
    ЗаказОбъект.Рассчитать(); [[object возможно]]
    Форма.Обработать(); [[form возможно]]
    ДобавитьОбработчик Заказ.ПриЗаписи, Общий.Посчитать; [[common обработчик события]] [[module код]]
КонецПроцедуры

Процедура Скрывает(Знач Общий, Б) Экспорт
    Общий.Посчитать(1); [[module возможно]]
КонецПроцедуры

Процедура СвояПеременная()
    Если Общий = 1 Тогда Б = 1; КонецЕсли; [[module код]]
    Общий.Посчитать(1); [[common вызов]] [[module код]]
    Для Каждого Справочники Из Список Цикл
        Справочники.Товары.Найти(1); [[goods возможно]]
    КонецЦикла;
КонецПроцедуры

Function English(Value) Export
    Return Общий.Посчитать(Value); EndFunction [[common вызов]] [[module код]]

Procedure Shadow()
    Общий = Неопределено;
    Общий.Посчитать(1); [[module возможно]]
EndProcedure

Процедура Ссылки()
    // Справочники.Товары, "Справочник.Товары"
    А = Справочники["Товары"]; [[goods код]]
    А = Метаданные.Справочники.Товары; [[goods код]]
    А = Структура.Справочники.Товары; [[goods возможно]]
    А = Тип("СправочникСсылка.Товары"); [[goods тип в коде]]
    А = New("CatalogObject.Товары"); [[goods тип в коде]]
    А = "Товары"; Товары = 1; Документы.Товары.Код(); [[goods возможно]]
    ОткрытьФорму("Справочник.Товары.Форма.Список"); [[goods имя в строке]]
    А = "Элемент Справочник.Товары не найден"; [[goods возможно]]
    Запрос.Текст = "ВЫБРАТЬ ""//"", Т.Ссылка
        // комментарий "между строками
        |ИЗ
        |   Справочник.Товары КАК Т [[goods запрос]]
        |   // ЛЕВОЕ СОЕДИНЕНИЕ Справочник.Товары
        |ГДЕ Т.Вид = ЗНАЧЕНИЕ(Справочник.ТоварыДругие.А)";
    Запрос.Текст = Запрос.Текст + " JOIN Catalog.Товары"; [[goods запрос]]
    Если ПолучитьФункциональнуюОпцию("Склады") Тогда [[option код]]
        Движение = Документ.Движения.Остатки.Добавить(); [[register возможно]]
        РегистрыНакопления.Остатки.СоздатьНаборЗаписей(); [[register код]]
    КонецЕсли;
КонецПроцедуры

Общий.Посчитать(5); [[common вызов]] [[module код]]
""",
    "CommonModules/Ветки.xml": descriptor("CommonModule", "Ветки", "", "<Comment>Общий.Посчитать(1)</Comment>"
                                          " [[common возможно]] [[module возможно]]"),
    # Only one of the declarations is exported.
    "CommonModules/Ветки/Ext/Module.bsl": """
#Если Клиент Тогда
Процедура Обновить()
КонецПроцедуры
#Иначе
Процедура Обновить() Экспорт
КонецПроцедуры
#КонецЕсли
""",
    "CommonModules/Коллекции/Ext/Module.bsl": """
Процедура Модули(Объект) Экспорт
    Объект.Обновить(); [[twice возможно]]
    М = Общий; [[module код]]
    Запустить(Общий, 1); [[module код]]
    Известить("А"); [[global вызов]] [[everyone вызов]]
    Объект.Известить("А"); [[global возможно]]
    Глобальный.Известить("А"); [[global вызов]] [[everyone код]]
    ПодключитьОбработчикОжидания("Известить", 1); [[global обработчик ожидания]] [[everyone обработчик ожидания]]
КонецПроцедуры

Процедура Параметр(А, Общий)
    Общий = 1;
    Запустить(Общий); [[module возможно]]
КонецПроцедуры

Процедура Скобки(Справочники, Метаданные)
    А = Справочники["Товары"]; [[goods возможно]]
    А = Метаданные.Справочники.Товары; [[goods возможно]]
КонецПроцедуры

Процедура Запросы()
    Запрос.Текст = "ВЫБРАТЬ ""https://example.org"" КАК Адрес ИЗ Справочник.Товары"; [[goods запрос]]
    Запрос.Текст = "ВЫБРАТЬ ""А"" // Справочник.Товары";
    Запрос.Текст = "ВЫБРАТЬ * ИЗ Справочник.
        // между строками
        |Товары"; [[goods запрос]]
    Запрос.Текст = "ВЫБРАТЬ * ИЗ Справочник
        |.Товары"; [[goods запрос]]
КонецПроцедуры
""",
    # A member of an unknown value is a possible use, one row for a file.
    "CommonModules/Поля/Ext/Module.bsl": """
Процедура Поля(Коллекция, Строка) Экспорт
    Документы.Товары.Код(); Метаданные.Документы.Товары.Код(); Коллекция.Товары(); Коллекция.Товары = 1;
    Документ.Движения.Товары.Добавить(); Перечисления.Виды.Товары.Код();
    М = Коллекция.Товары; [[goods возможно]]
    Если Коллекция.Товары = М Тогда КонецЕсли;
    Организация = 1; Справочники.Организация.Код(); Сообщить("Организация"); А = НСтр("ru = 'Организация'");
    Строка.Организация = 1; [[field возможно]]
    Запрос.Текст = "ВЫБРАТЬ Т.Организация ИЗ Справочник.Склады КАК Т";
    А = НаборКонстант.Валюта; [[constant возможно]]
    А = ПараметрыСеанса.Пользователь; [[session код]]
КонецПроцедуры
""",
    "CommonModules/Поля2/Ext/Module.bsl": """
    Запрос.Текст = "ВЫБРАТЬ 1 // Организация
        |ИЗ Справочник.Склады КАК Т ГДЕ Т.Организация = 1"; [[field возможно]]
""",
    "CommonModules/Поля3/Ext/Module.bsl": "А = Значения(Ссылка, \"Код, Организация\"); [[field возможно]]",
    "Catalogs/Склады/Ext/ObjectModule.bsl": """
Процедура ПередЗаписью(Отказ)
    Организация = 1; [[field возможно]]
    ЭтотОбъект.Товары.Очистить(); Товар.Товары.Очистить();
КонецПроцедуры
""",
    "Roles/Другая/Ext/Rights.xml": """<Rights><!-- <object><name>Catalog.Товары</name></object> --><object>
        <name>Catalog.Склады.Attribute.Организация</name><right><restrictionByCondition><condition>
        ГДЕ Т.Организация = &amp;Пользователь</condition> [[field возможно]] [[session запрос]]
        </restrictionByCondition></right></object></Rights>""",
    # A name in a string is a possible use, one row for a file.
    "CommonModules/Строки/Ext/Module.bsl": """
Процедура Имена(Команда, Форма) Экспорт
    Команда.Обработчик = "Обработать"; Вызвать("Обработать"); [[form возможно]]
    Форма.Команды.Код.Действие = "Обработать"; [[form возможно]]
    Команда.Действие = "Посчитать"; [[common возможно]]
    Вызвать("Посчитать", "Скрытый");
    Сообщить("Известить"); Сообщить("Менеджер"); А = "Посчитать, Менеджеры";
    А = "Другое
        |Посчитать
        |Ещё";
    Если РолиДоступны("Менеджер") Или РолиДоступны("Другая, Менеджер") Тогда КонецЕсли; [[role код]]
    Если РолиДоступны("Другая,
        |Менеджер") Тогда КонецЕсли; [[role код]]
    Роли = "Другая,Менеджер"; [[role возможно]]
    Б = ПолучитьФункциональнуюОпциюФормы("Склады"); [[option код]]
    Б = "Склады"; [[option возможно]]
    Б = "Общий"; [[module возможно]]
    Адрес = "https://a Справочник.Товары"; [[goods возможно]]
    Б = "ВЫБРАТЬ 1 // Справочник.Товары";
    Т = Тип("ВнешнийИсточникДанныхТаблицаСсылка.Склад.Остатки"); [[source тип в коде]]
    Т = Тип("ExternalDataSourceCubeRecordSet.Склад.Куб"); [[source тип в коде]]
КонецПроцедуры
""",
    # Attributes of an object and of a form hide common modules and managers with the same name.
    "Documents/Счет.xml": descriptor("Document", "Счет", attribute("Общий", "xs:string")
                                     + "<TabularSection><Properties><Name>Документы</Name></Properties></TabularSection>"),
    "Documents/Счет/Ext/ObjectModule.bsl": """
Процедура Проверить()
    Общий.Посчитать(1); [[common возможно]] [[module возможно]]
    Общий.Рассчитать(); [[object возможно]] [[module возможно]]
    Документы.Заказ.Рассчитать();
КонецПроцедуры
""",
    "Documents/Счет/Ext/ManagerModule.bsl": "Общий.Посчитать(1); [[common вызов]] [[module код]]",
    "Documents/Счет/Forms/Форма/Ext/Form.xml": '<Form><Attributes><Attribute name="Общий" id="1"/></Attributes></Form>',
    "Documents/Счет/Forms/Форма/Ext/Form/Module.bsl": "Общий.Посчитать(1); [[common возможно]] [[module возможно]]",
    "BusinessProcesses/Согласование/Ext/ObjectModule.bsl": "Процедура ПередСтартом(Точка)\nКонецПроцедуры",
    "BusinessProcesses/Согласование/Ext/Flowchart.xml": """<GraphicalSchema><Item><Properties><Name>Старт</Name>
        <Title>Перед стартом</Title></Properties><Events>
        <Event name="BeforeStart">ПередСтартом</Event> [[route обработчик точки маршрута]]
        <Other handler="ПередСтартом"/></Events></Item></GraphicalSchema> [[route возможно]]""",
    "ExternalDataSources/Склад.xml": descriptor("ExternalDataSource", "Склад"),
    "CommonModules/Другой/Ext/Text.txt": "Общий.Посчитать(1)",
    "Subsystems/Продажи.xml": descriptor("Subsystem", "Продажи", "", """<Content>
        <xr:Item xsi:type="xr:MDObjectRef">Catalog.Товары</xr:Item> [[goods подсистема]]
        <xr:Item xsi:type="xr:MDObjectRef">Catalog.Склады</xr:Item></Content>"""),
    "Subsystems/Продажи/Ext/CommandInterface.xml": """<CommandInterface>
        <Command name="Catalog.Товары.StandardCommand.OpenList"/> [[goods командный интерфейс]]
        <!-- Catalog.Товары --></CommandInterface>""",
    "Roles/Менеджер/Ext/Rights.xml": """<Rights><object>
        <name>Catalog.Товары</name><right><name>Read</name><value>true</value> [[goods права роли]]
        <restrictionByCondition><condition>Т ГДЕ Т.Ссылка В
        (ВЫБРАТЬ Т.Ссылка ИЗ Справочник.Товары КАК Т) [[goods запрос]]
        </condition></restrictionByCondition></right></object>
        <object><name>Catalog.Товары.Attribute.Вес</name></object></Rights>""",
    "EventSubscriptions/ПриЗаписи.xml": descriptor("EventSubscription", "ПриЗаписи", "", """<Source>
        <v8:Type>cfg:CatalogObject.Товары</v8:Type></Source> [[goods подписка на событие]]
        <Handler>CommonModule.Общий.Посчитать</Handler> [[common подписка на событие]] [[module подписка на событие]]"""),
    "ScheduledJobs/Пересчет.xml": descriptor("ScheduledJob", "Пересчет", "", """
        <MethodName>CommonModule.Общий.Посчитать</MethodName> [[common регламентное задание]] [[module свойство]]"""),
    "FunctionalOptions/Склады.xml": descriptor("FunctionalOption", "Склады", "", """<Content>
        <xr:Object>Catalog.Товары.Attribute.Вес</xr:Object></Content>"""  # A child names its owner.
        " [[goods функциональная опция]]"),
    "DefinedTypes/Владелец.xml": descriptor("DefinedType", "Владелец", "", """<Type>
        <v8:Type>cfg:CatalogRef.Товары</v8:Type> [[goods определяемый тип]]
        <v8:Type>cfg:ExternalDataSourceTableRef.Склад.Остатки</v8:Type></Type> [[source определяемый тип]]"""),
    "HTTPServices/Обмен.xml": descriptor("HTTPService", "Обмен", """<URLTemplate uuid="1"><Properties><Name>Принять</Name>
        </Properties><ChildObjects><Method uuid="2"><Properties><Name>POST</Name>
        <Handler>Принять</Handler> [[service обработчик сервиса]]
        </Properties></Method></ChildObjects></URLTemplate>"""),
    "HTTPServices/Обмен/Ext/Module.bsl": "Функция Принять(Запрос)\nКонецФункции",
    "Catalogs/Товары.xml": f"""<MetaDataObject xmlns:xr="xr" xmlns:v8="v8"><Catalog uuid="{uuid4()}"><InternalInfo>
        <xr:GeneratedType name="CatalogRef.Товары" category="Ref"><xr:TypeId>{uuid4()}</xr:TypeId></xr:GeneratedType>
        </InternalInfo><Properties><Name>Товары</Name>
        <DefaultListForm>Catalog.Товары.Form.Список</DefaultListForm> [[goods свой состав]]
        </Properties><ChildObjects/></Catalog></MetaDataObject>""",
    "Catalogs/Товары/Ext/ManagerModule.bsl": """
Функция Найти(Код) Экспорт
    Б = Найти("строка", Код) + ЭтотОбъект.Найти(1); [[manager вызов]]
    Возврат Справочники.Товары.НайтиПоКоду(Код); [[goods свой состав]]
КонецФункции
""",
    "Catalogs/Склады.xml": descriptor("Catalog", "Склады", attribute("Товар", "cfg:CatalogRef.Товары", "xs:string")
                                      .replace("Товары</v8:Type>", "Товары</v8:Type> [[goods тип реквизита]]"), """
        <Owners><xr:Item xsi:type="xr:MDObjectRef">Catalog.Товары</xr:Item></Owners> [[goods свойство]]
        <Comment>Товары и Catalog.Товары</Comment> [[goods возможно]]"""),
    "Documents/Заказ.xml": descriptor("Document", "Заказ", "<Form>Форма</Form>", """<RegisterRecords>
        <xr:Item xsi:type="xr:MDObjectRef">AccumulationRegister.Остатки</xr:Item></RegisterRecords> [[register регистратор]]"""),
    "Documents/Заказ/Ext/ObjectModule.bsl": """
Перем Общий;

Процедура Рассчитать() Экспорт
    Рассчитать(); [[object вызов]]
    ЭтотОбъект.Рассчитать(); [[object вызов]]
    Общий.Посчитать(1); [[common возможно]] [[module возможно]]
КонецПроцедуры

Процедура ОбработкаПроведения(Отказ, Режим)
    Движения.Остатки.Записывать = Истина; [[register код]]
КонецПроцедуры
""",
    "Documents/Заказ/Ext/ManagerModule.bsl": """
Процедура Рассчитать() Экспорт
    Рассчитать();
КонецПроцедуры

Процедура Известить(Текст)
    Известить("своя процедура");
КонецПроцедуры
""",
    "Documents/Заказ/Forms/Форма.xml": descriptor("Form", "Форма"),
    "Documents/Заказ/Forms/Форма/Ext/Form.xml": """<Form xmlns:v8="v8"><Events>
        <Event name="OnOpen">Обработать</Event></Events> [[form обработчик формы]]
        <ChildItems><InputField name="Обработать"/></ChildItems><Attributes><Attribute name="Товар"><Type>
        <v8:Type>cfg:CatalogRef.Товары</v8:Type></Type></Attribute> [[goods форма]]
        <Attribute name="Список"><Settings><QueryText>ВЫБРАТЬ &quot;//&quot;,
        * ИЗ Справочник.Товары // Справочник.Товары</QueryText></Settings></Attribute></Attributes> [[goods запрос]]
        <Commands><Command name="Обработать">
        <Action>Обработать</Action></Command></Commands></Form> [[form обработчик формы]]""",
    "Documents/Заказ/Forms/Форма/Ext/Form/Module.bsl": """
&НаКлиенте
Процедура Обработать(Команда) Экспорт
    ПодключитьОбработчикОжидания("Обработать", 1); [[form обработчик ожидания]]
    Элементы.Код.УстановитьДействие("ПриИзменении", "Обработать"); [[form обработчик формы]]
    Команды.Код.Действие = "Обработать"; [[form обработчик формы]]
    О = Новый ОписаниеОповещения("Обработать", ЭтаФорма); [[form обработчик оповещения]]
    Сообщить("Обработать");
КонецПроцедуры
""",
    "Reports/Продажи/Templates/Схема/Ext/Template.xml": """<DataCompositionSchema xmlns:v8="v8"><dataSet><query>
        ВЫБРАТЬ * ИЗ Справочник.Товары [[goods запрос]]
        </query></dataSet><field><expression>
        Общий.Посчитать(1)</expression></field><parameter><valueType> [[common выражение в макете]] [[module макет]]
        <v8:Type>d5p1:CatalogRef.Товары</v8:Type></valueType></parameter></DataCompositionSchema> [[goods макет]]""",
    "Reports/Продажи/Templates/Вторая/Ext/Template.xml": """<DataCompositionSchema><dataSet>
        <query><![CDATA[ВЫБРАТЬ * ИЗ Справочник.Товары ГДЕ 1 < 2]]></query> [[goods запрос]]
        </dataSet><field><title>Общий.Посчитать(1)</title> [[common возможно]] [[module возможно]]
        <expression>НЕ Общий.Посчитать(1)</expression> [[common выражение в макете]] [[module макет]]
        <expression>Известить(1)</expression> [[global возможно]] [[everyone возможно]]
        <dataPath>Организация</dataPath></field></DataCompositionSchema> [[field возможно]]""",
    "AccumulationRegisters/Остатки.xml": descriptor("AccumulationRegister", "Остатки"),
}
EXTENSION = {
    "Configuration.xml": descriptor("Configuration", "Доработка", "<CommonModule>Общий</CommonModule>"
                                    "<Catalog>Товары</Catalog>",
                                    "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"),
    "CommonModules/Общий.xml": descriptor("CommonModule", "Общий").replace("<Properties>", """<Properties>
        <ObjectBelonging>Adopted</ObjectBelonging>""").replace("<Name>Общий</Name>",
                                                               "<Name>Общий</Name> [[module заимствован в расширении]]"),
    "CommonModules/Общий/Ext/Module.bsl": """
&Вместо("Посчитать") [[common расширение]]
Функция Расш_Посчитать(А, Б)
    Возврат ПродолжитьВызов(А, Б) + Посчитать(А); [[common вызов]]
КонецФункции

&После("Скрытый") [[private расширение]]
Процедура Расш_Скрытый()
    Сообщить("Посчитать");
#Удаление
    Общий.Посчитать(1); [[common возможно]] [[module возможно]]
#КонецУдаления
КонецПроцедуры
""",
    # An extension keeps a copy of the main form next to its own changes.
    "Documents/Заказ/Forms/Форма/Ext/Form.xml": """<Form xmlns:v8="v8"><Events>
        <Event name="OnOpen" callType="After">Обработать</Event></Events> [[form обработчик формы]]
        <BaseForm><Events><Event name="OnOpen">Обработать</Event></Events><Attributes><Attribute name="Товар">
        <Type><v8:Type>cfg:CatalogRef.Товары</v8:Type></Type></Attribute></Attributes></BaseForm></Form>""",
    "Catalogs/Товары.xml": descriptor("Catalog", "Товары", attribute("Расш_Замена", "cfg:CatalogRef.Товары").replace(
        "Товары</v8:Type>", "Товары</v8:Type> [[goods свой состав]]")).replace(
        "<Name>Товары</Name>", "<ObjectBelonging>Adopted</ObjectBelonging><Name>Товары</Name> [[goods заимствован в расширении]]"),
}
UNRELATED = {
    "Configuration.xml": MAIN["Configuration.xml"],
    "CommonModules/Другой/Ext/Module.bsl": "Общий.Посчитать(1);\nСправочники.Товары.Найти(1);",
}


class Usages(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        env = patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(self.base / "profile"), ONEC_NO_LSP="1")
        env.start()
        self.addCleanup(env.stop)
        self.expected = {key: set() for key in TARGETS}
        for project, source in (("Доработка", EXTENSION), ("Чужой", UNRELATED), ("", MAIN)):
            for path, text in source.items():
                for number, line in enumerate(text.split("\n"), 1):
                    for key, kind in MARK.findall(line):
                        self.expected[key].add((project, path, number, kind))
                file = self.base / (project or "Основная") / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(re.sub(r" ?\[\[[^]]+]]", "", text).replace("\n", "\r\n").encode("utf-8-sig"))
        self.workspace = app.Workspace(app.Dump(self.base / "Основная"))
        self.addCleanup(self.workspace.close)
        state = self.workspace.change(dict(op="project", revision=0, kind="extension", owner="main",
                                           label="Доработка", path=str(self.base / "Доработка")))
        self.workspace.change(dict(op="project", revision=state["revision"], kind="configuration",
                                   label="Чужой", path=str(self.base / "Чужой")))

    def find(self, **body):
        return usages.request(self.workspace, dict(dict(searchId=str(uuid4())), **body))

    def test_every_kind(self):
        for key, target in TARGETS.items():
            with self.subTest(target=key):
                found = self.find(limit=1000, **target)
                rows = {(r.get("project", ""), r["path"], r["line"], r["kind"]) for r in found["results"]}
                self.assertEqual(sorted(rows), sorted(self.expected[key]))
                self.assertEqual(len(rows), found["total"])
                self.assertFalse(found["hasMore"])
                kinds = [r["kind"] for r in found["results"]]
                self.assertEqual(kinds, sorted(kinds, key=lambda k: (k == "возможно", k == "свой состав", k)))

    def test_english_notes_keep_the_original_search_keys(self):
        rows = self.find(limit=1000, **TARGETS["common"])["results"]
        with language.using("en"):
            report = self.find(limit=1000, **TARGETS["common"])
        self.assertTrue(report["excluded"].startswith("Search excludes"))
        translated = report["results"]
        keys = ("path", "group", "kind", "line", "text")
        self.assertEqual([[row[k] for k in keys] for row in translated],
                         [[row[k] for k in keys] for row in rows])
        self.assertIn("unknown value type", [row["note"] for row in translated])

    def test_context_of_a_row(self):
        rows = self.find(limit=1000, **TARGETS["common"])["results"]
        places = {(r["path"].split("/")[1], r.get("project", ""), r["line"]): r.get("method") for r in rows}
        self.assertEqual(places["Общий", "", 4], "Посчитать")
        self.assertEqual(places["Общий", "Доработка", 2], "Расш_Посчитать")
        self.assertEqual(places["Другой", "", 9], "Вызовы")
        self.assertEqual({v for k, v in places.items() if k[0] == "Другой"},
                         {"Вызовы", "СвояПеременная", "English", "<тело модуля>"})
        self.assertEqual([r["mentions"] for r in rows if "/Другой/" in r["path"]
                          and r.get("note") == "неизвестен тип значения" and "mentions" in r], [5])
        call = next(r for r in rows if r["line"] == 4 and "project" not in r)
        self.assertEqual(call["text"], "Возврат ПОСЧИТАТЬ(А - 1);")
        self.assertEqual([r["line"] for r in rows if "#Удаление" in r.get("note", "")], [11])
        self.assertEqual([r["mentions"] for r in rows if "Строки" in r["path"]], [4])
        rows = self.find(limit=1000, **TARGETS["goods"])["results"]
        self.assertEqual({r["element"] for r in rows if r["kind"] == "тип реквизита"}, {"Товар"})
        self.assertEqual([r["mentions"] for r in rows if r["kind"] == "права роли"], [2])

    def test_strings_and_private_form_handlers(self):
        root = self.base / "Основная"
        module = TARGETS["form"]["modulePath"]
        write(root, module, "Процедура Подключаемый_Выбор(Команда)\nКонецПроцедуры")
        caller = "CommonModules/Другой/Ext/Module.bsl"
        write(root, caller, '''Процедура Настроить(Команда, Поле)
    Команда.Действие = "Подключаемый_Выбор";
    Поле.УстановитьДействие("Нажатие", "Подключаемый_Выбор");
    Выполнить("Общий.Посчитать(1)");
    Итог = Вычислить("Общий.Посчитать()");
    Текст = "Итог =
        |Общий . Посчитать(2)";
    Выполнить("Итог = Общий.
        |Посчитать(3)");
    // Выполнить("Общий.Посчитать(4)");
    Сходное = "ДругойОбщий.Посчитать(5)";
КонецПроцедуры''')
        handlers = self.find(modulePath=module, method="Подключаемый_Выбор")
        self.assertEqual(handlers["groups"], {"Возможно": 2})
        self.assertEqual([(r["line"], r["note"]) for r in handlers["results"]],
                         [(2, "обработчик назначен в коде"), (3, "обработчик назначен в коде")])
        rows = self.find(kind="возможно", **TARGETS["common"])["results"]
        self.assertEqual([(r["line"], r["note"]) for r in rows if r["path"] == caller],
                         [(4, "код в Выполнить"), (5, "код в Вычислить"), (7, "имя в строке"), (9, "код в Выполнить")])

    def test_short_form_and_composition_fields(self):
        root = self.base / "Основная"
        write(root, "Documents/Заказ.xml", descriptor("Document", "Заказ",
              attribute("ИтоговаяСумма", "xs:decimal") + "<Form>ФормаВыбора</Form>"))
        write(root, "Documents/Заказ/Forms/ФормаВыбора.xml", descriptor("Form", "ФормаВыбора"))
        write(root, "CommonModules/Другой/Ext/Module.bsl", '''Ф = Документы.Заказ.ПолучитьФорму("ФормаВыбора");
М = Метаданные.Документы.Заказ.Формы.ФормаВыбора;
ОткрытьФорму("Документ.Заказ.Форма.ФормаВыбора");
ОткрытьФорму("Документ.Заказ.ФормаВыбора");
ОткрытьФорму("Документ.Счет.ФормаВыбора");''')
        forms = self.find(fqn="Document.Заказ", member="ФормаВыбора")
        self.assertEqual([(r["line"], r.get("note")) for r in forms["results"]],
                         [(3, None), (1, "короткое имя формы"), (2, "короткое имя формы"), (4, "короткое имя формы")])
        write(root, "Reports/Продажи/Templates/Схема/Ext/Template.xml", """<DataCompositionSchema>
<dataSet><field><dataPath>ИтоговаяСумма</dataPath>
<field>ИтоговаяСумма</field></field></dataSet>
<calculatedField><expression>ИтоговаяСумма * 2</expression>
<title><content>ИтоговаяСумма</content></title></calculatedField></DataCompositionSchema>""")
        write(root, "Documents/Заказ/Forms/Форма/Ext/Form.xml", """<Form xmlns:dcsset="settings"><Settings>
<dcsset:field>ИтоговаяСумма</dcsset:field></Settings></Form>""")
        nodes = inspect_xml((root / "Documents/Заказ.xml").read_bytes())["nodes"]
        ref = next(n["id"] for n in nodes if n["kind"] == "Attribute")
        fields = self.find(fqn="Document.Заказ", member="ИтоговаяСумма", ref=ref)
        self.assertEqual(fields["groups"], {"Возможно": 2})
        self.assertEqual([(r["line"], r.get("mentions", 1)) for r in fields["results"]], [(2, 1), (2, 3)])
        self.assertEqual({r["note"] for r in fields["results"]}, {"совпало имя поля"})

    def test_attribute_owners_and_unknown_values(self):
        root = self.base / "Основная"
        write(root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары", attribute("Комментарий", "xs:string")))
        nodes = inspect_xml((root / "Catalogs/Товары.xml").read_bytes())["nodes"]
        ref = next(n["id"] for n in nodes if n["kind"] == "Attribute")
        write(root, "Catalogs/Товары/Ext/ObjectModule.bsl", "Комментарий = ЭтотОбъект.Комментарий;")
        write(root, "Catalogs/Склады/Ext/ObjectModule.bsl", "ЭтотОбъект.Комментарий = 1;")
        write(root, "CommonModules/Другой/Ext/Module.bsl", '''Комментарий = НСтр("ru = 'Введите комментарий'");
Сообщить("Комментарий");
Метаданные.Справочники.Склады.Реквизиты.Комментарий;
Значение.Комментарий;
Другое.Комментарий;
А = "Комментарий";
Б = "Код, Комментарий";
З = "ВЫБРАТЬ С.Комментарий
    |ИЗ Справочник.Склады КАК С";
З = "SELECT P.Комментарий AS Комментарий FROM Catalog.Товары AS P";
З = "ВЫБРАТЬ Х.Комментарий ИЗ Данные КАК Х";
З = "ВЫБРАТЬ &Комментарий ИЗ Справочник.Товары";
З = "ВЫБРАТЬ 1 Как
    |Комментарий ИЗ Справочник.Товары";
З = "SELECT 1 as Комментарий FROM Data";''')
        write(root, "Reports/Продажи/Templates/Схема/Ext/Template.xml", """<DataCompositionSchema>
<query>ВЫБРАТЬ Л.Комментарий ИЗ Справочник.Люди КАК Л</query>
<query>ВЫБРАТЬ Х.Комментарий ИЗ Данные КАК Х</query>
<query>ВЫБРАТЬ Т.Комментарий ИЗ Справочник.Товары КАК Т</query>
<query>ВЫБРАТЬ &amp;Комментарий ИЗ Справочник.Товары</query>
<query>ВЫБРАТЬ 1 КАК Комментарий ИЗ Справочник.Товары</query></DataCompositionSchema>""")
        result = self.find(fqn="Catalog.Товары", member="Комментарий", ref=ref)
        self.assertEqual(result["groups"], {"Код": 1, "Запросы": 2, "Возможно": 4})
        self.assertEqual([(r["line"], r.get("mentions", 1)) for r in result["results"] if r["kind"] == "запрос"],
                         [(10, 1), (4, 1)])
        self.assertEqual([(r["line"], r["note"], r.get("mentions", 1)) for r in result["results"][3:]],
                         [(4, "совпало имя поля", 2), (6, "имя в строке", 2),
                          (11, "совпало имя поля в запросе", 1), (3, "совпало имя поля в запросе", 1)])

    def article_ref(self):
        root = self.base / "Основная"
        write(root, "Catalogs/Товары.xml", descriptor("Catalog", "Товары", attribute("Артикул", "xs:string")))
        nodes = inspect_xml((root / "Catalogs/Товары.xml").read_bytes())["nodes"]
        return next(n["id"] for n in nodes if n["kind"] == "Attribute")

    def test_query_field_after_commented_alias_keyword(self):
        ref = self.article_ref()
        write(self.base / "Основная", "CommonModules/Другой/Ext/Module.bsl", '''З = "ВЫБРАТЬ Т.Код, // так же как
    |Артикул ИЗ Справочник.Товары КАК Т";
З = "ВЫБРАТЬ Т.Код Как
    |Артикул ИЗ Справочник.Товары КАК Т";''')
        result = self.find(fqn="Catalog.Товары", member="Артикул", ref=ref)
        self.assertEqual([(r["kind"], r["line"]) for r in result["results"]], [("запрос", 2)])

    def test_field_through_reference_in_code_and_form(self):
        root = self.base / "Основная"
        ref = self.article_ref()
        write(root, "Documents/Заказ.xml", descriptor("Document", "Заказ", attribute("Товар", "cfg:CatalogRef.Товары")
              + "<TabularSection><Properties><Name>Строки</Name></Properties></TabularSection>"))
        module = TARGETS["form"]["modulePath"]
        form = module.removesuffix("/Module.bsl") + ".xml"
        obj = TARGETS["object"]["modulePath"]
        write(root, obj, "ЭтотОбъект.Артикул;\nЭтотОбъект.Товар.Артикул;")
        write(root, module, "Объект.Артикул;\nОбъект.строки.Артикул;\nОбъект.Товар.Артикул;")
        write(root, form, """<Form><DataPath>Объект.Артикул</DataPath>
<DataPath>Объект.Строки.Артикул</DataPath>
<DataPath>Объект.Товар.Артикул</DataPath></Form>""")
        result = self.find(fqn="Catalog.Товары", member="Артикул", ref=ref)
        self.assertEqual(result["groups"], {"Возможно": 3})
        self.assertEqual({(r["path"], r["line"], r.get("mentions", 1)) for r in result["results"]},
                         {(module, 3, 1), (form, 3, 1), (obj, 2, 1)})

    def test_external_tabular_section_in_form_and_module(self):
        ref = self.article_ref()
        folder = self.base / "Обработки"
        write(folder, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен",
              "<TabularSection><Properties><Name>Товары</Name></Properties></TabularSection><Form>Загрузка</Form>"))
        form = "Обмен/Forms/Загрузка/Ext/Form"
        write(folder, form + ".xml", """<Form><DataPath>Объект.Товары.Артикул</DataPath>
<DataPath>Объект.Товар.Артикул</DataPath></Form>""")
        write(folder, form + "/Module.bsl", "Объект.Товары.Артикул;\nОбъект.Товар.Артикул;")
        self.workspace.change(dict(op="project", revision=self.workspace.state["revision"], kind="external",
                                   owner="main", path=str(folder / "Обмен.xml")))
        result = self.find(fqn="Catalog.Товары", member="Артикул", ref=ref)
        self.assertEqual(result["groups"], {"Возможно": 2})
        self.assertEqual({(r["path"], r["line"], r.get("mentions", 1)) for r in result["results"]},
                         {(form + ".xml", 2, 1), (form + "/Module.bsl", 2, 1)})

    def test_external_files_of_one_name(self):
        ref = self.article_ref()
        section = "<TabularSection><Properties><Name>Товар</Name></Properties></TabularSection>"
        field = attribute("Товар", "cfg:CatalogRef.Товары")
        for folder, content in ("Первая", section), ("Вторая", field):
            write(self.base / folder, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен", content + "<Form>Загрузка</Form>"))
            write(self.base / folder, "Обмен/Forms/Загрузка/Ext/Form.xml", "<Form><DataPath>Объект.Товар.Артикул</DataPath></Form>")
            self.workspace.change(dict(op="project", revision=self.workspace.state["revision"], kind="external",
                                       owner="main", path=str(self.base / folder / "Обмен.xml")))
        result = self.find(fqn="Catalog.Товары", member="Артикул", ref=ref)
        self.assertIn("Обмен/Forms/Загрузка/Ext/Form.xml", {r["path"] for r in result["results"]})

    def test_query_field_after_address_in_quotes(self):
        ref = self.article_ref()
        write(self.base / "Основная", "CommonModules/Другой/Ext/Module.bsl", '''З = "ВЫБРАТЬ 1 ИЗ Справочник.Товары КАК Т
    |ГДЕ Т.Сайт = ""http://a"" И Т.Артикул = 1";
З = "ВЫБРАТЬ ""http://a"" КАК
    |Артикул ИЗ Справочник.Товары КАК Т";''')
        result = self.find(fqn="Catalog.Товары", member="Артикул", ref=ref)
        self.assertEqual([(r["kind"], r["line"]) for r in result["results"]], [("запрос", 2)])

    def test_external_descriptor_and_unreadable_link(self):
        folder = self.base / "Обработки"
        write(folder, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен",
              attribute("Товар", "cfg:CatalogRef.Товары")))
        self.workspace.change(dict(op="project", revision=self.workspace.state["revision"], kind="external",
                                   owner="main", path=str(folder / "Обмен.xml")))
        found = self.find(**TARGETS["goods"])
        self.assertNotIn("unread", found)
        self.assertTrue(any(r["path"] == "Обмен.xml" for r in found["results"]))
        write(self.base, "Доработка/Configuration.xml", "<broken>")
        found = self.find(**TARGETS["goods"])
        self.assertEqual(found["unread"], ["Доработка"])
        self.assertTrue(any(r["path"] == "Обмен.xml" for r in found["results"]))
        write(folder, "Обмен", "Не каталог")
        found = self.find(**TARGETS["goods"])
        self.assertEqual(found["unread"], ["Доработка", "Обмен"])
        self.assertTrue(found["total"])

    def test_external_form(self):
        folder = self.base / "Обработки"
        write(folder, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен", "<Form>Загрузка</Form>"))
        write(folder, "Обмен/Forms/Загрузка.xml", descriptor("Form", "Загрузка"))
        form = "Обмен/Forms/Загрузка/Ext/Form"
        write(folder, form + ".xml", '<Form><Commands><Command name="Старт"><Action>Загрузить</Action></Command></Commands></Form>')
        module = form + "/Module.bsl"
        write(folder, module, '''Процедура Загрузить(Команда)
КонецПроцедуры
Процедура Начать()
    Загрузить(Неопределено);
    О = Новый ОписаниеОповещения("Загрузить", ЭтаФорма);
КонецПроцедуры''')
        state = self.workspace.change(dict(op="project", revision=self.workspace.state["revision"], kind="external",
                                           owner="main", path=str(folder / "Обмен.xml")))
        project = state["projects"][-1]["id"]
        found = self.find(projectId=project, modulePath=module, method="Загрузить")
        self.assertEqual(found["kinds"], {"вызов": 1, "обработчик оповещения": 1, "обработчик формы": 1})
        self.assertEqual(found["groups"], {"Код": 2, "Формы": 1})
        with self.assertRaisesRegex(ValueError, "Во внешних обработках"):
            self.find(projectId=project, fqn="ExternalDataProcessor.Обмен")

    def test_flags_of_a_method(self):
        path = TARGETS["object"]["modulePath"]
        found = self.find(modulePath=path, method="ОбработкаПроведения")
        self.assertTrue(found["declared"] and found["platformEvent"])
        self.assertEqual((found["total"], found["results"]), (0, []))
        # Callers of a deleted method are still worth finding.
        found = self.find(modulePath=path, method="Удаленный")
        self.assertFalse(found["declared"])

    def test_ide_addresses_and_scope(self):
        projects = {p["label"]: p["id"] for p in self.workspace.state["projects"]}
        other, extension = projects["Чужой"], projects["Доработка"]
        rows = self.find(projectId=other, **TARGETS["goods"])["results"]
        self.assertEqual([(r["path"], r["column"]) for r in rows],
                         [(f"@{other}/CommonModules/Другой/Ext/Module.bsl", len("Справочники.") + 1)])
        rows = self.find(projectId=extension, **TARGETS["goods"])["results"]
        self.assertTrue(any(r["path"].startswith(f"@{extension}/") for r in rows))
        self.assertTrue(any(r["path"].startswith("Documents/") for r in rows))
        self.assertFalse(any(r["path"].startswith(f"@{other}/") for r in rows))
        module = TARGETS["common"]["modulePath"]
        path = self.base / "Доработка" / module
        path.write_text("Процедура ТолькоЗдесь()\nКонецПроцедуры\nТолькоЗдесь();", encoding="utf-8-sig")
        (self.base / "Основная/CommonModules/Другой/Ext/Module.bsl").write_text(
            "Общий.ТолькоЗдесь();", encoding="utf-8-sig")
        rows = self.find(projectId=extension, modulePath=module, method="ТолькоЗдесь")["results"]
        self.assertEqual([r["path"] for r in rows], [f"@{extension}/{module}"])

    def test_nested_project_and_service_data(self):
        root = self.base / "Основная"
        for directory in (root / "Другая", root / ".metadata/BetterTools"):
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "Configuration.xml").write_text(MAIN["Configuration.xml"], encoding="utf-8-sig")
            (directory / "Test.bsl").write_text("Справочники.Товары.Найти(1)", encoding="utf-8-sig")
        self.workspace.change(dict(op="project", revision=self.workspace.state["revision"], kind="configuration",
                                   label="Другая", path=str(root / "Другая")))
        found = self.find(projectId="main", limit=1000, **TARGETS["goods"])
        self.assertFalse(any("Test.bsl" in row["path"] for row in found["results"]))

    def test_pages(self):
        full = self.find(limit=1000, **TARGETS["common"])
        key, offset, rows = str(uuid4()), 0, []
        while offset is not None:
            page = self.find(searchId=key, offset=offset, limit=4, **({} if rows else TARGETS["common"]))
            self.assertLessEqual(len(page["results"]), 4)
            self.assertEqual((page["total"], page["hasMore"]), (full["total"], page["nextOffset"] is not None))
            rows += page["results"]
            offset = page["nextOffset"]
        self.assertEqual(rows, full["results"])
        self.assertEqual(sum(full["kinds"].values()), full["total"])
        only = self.find(searchId=key, kind="возможно")
        self.assertEqual({r["kind"] for r in only["results"]}, {"возможно"})
        self.assertEqual(only["total"], full["kinds"]["возможно"])
        self.assertEqual(self.find(searchId=key)["total"], full["total"])
        with self.assertRaisesRegex(ValueError, "Есть: .*вызов"):
            self.find(searchId=key, kind="вызовы")

    def test_pages_of_a_group(self):
        possible = [r for r in self.find(limit=1000, **TARGETS["common"])["results"] if r["kind"] == "возможно"]
        key = str(uuid4())
        page = self.find(searchId=key, kind="возможно", limit=2, **TARGETS["common"])
        rows = page["results"]
        with self.assertRaisesRegex(ValueError, "другой группы"):
            self.find(searchId=key, kind="вызов", offset=2)
        for extra in ({}, dict(kind="возможно")) * len(possible):
            if page["nextOffset"] is None:
                break
            page = self.find(searchId=key, offset=page["nextOffset"], limit=2, **extra)
            self.assertEqual(page["total"], len(possible))
            rows += page["results"]
        self.assertEqual(rows, possible)

    def test_group_survives_a_long_search(self):
        real, gate = usages.files, usages.threading.Event()

        def slow(dump):
            gate.wait(10)
            yield from real(dump)

        with patch("usages.files", slow):
            key = str(uuid4())
            self.assertEqual(self.find(searchId=key, wait=0, kind="вызов", **TARGETS["common"])["state"], "running")
            gate.set()
            self.assertEqual({r["kind"] for r in self.find(searchId=key)["results"]}, {"вызов"})

    def test_pages_belong_to_one_search(self):
        key = str(uuid4())
        self.find(searchId=key, **TARGETS["common"])
        with self.assertRaisesRegex(ValueError, "другого объекта"):
            self.find(searchId=key, **TARGETS["goods"])
        self.assertEqual(self.find(searchId=key, offset=1, **TARGETS["common"])["state"], "done")
        for _ in range(usages.KEEP):
            self.find(**TARGETS["goods"])
        with self.assertRaisesRegex(ValueError, "заново"):
            self.find(searchId=key, offset=1, **TARGETS["common"])

    def test_parallel_searches_do_not_stop_each_other(self):
        real, gate = usages.files, usages.threading.Event()

        def slow(dump):
            gate.wait(10)
            yield from real(dump)

        self.find(**TARGETS["goods"])
        with patch("usages.files", slow):
            keys = [str(uuid4()) for _ in range(usages.KEEP)]
            for key in keys:
                self.assertEqual(self.find(searchId=key, wait=0, **TARGETS["common"])["state"], "running")
            with self.assertRaisesRegex(ValueError, "Слишком много поисков"):
                self.find(wait=0, **TARGETS["common"])
            gate.set()
            self.assertEqual({self.find(searchId=key)["state"] for key in keys}, {"done"})
        self.assertEqual(self.find(**TARGETS["common"])["state"], "done")

    def test_long_search_continues_and_stops(self):
        real, gate = usages.files, usages.threading.Event()

        def slow(dump):
            gate.wait(10)
            yield from real(dump)

        with patch("usages.files", slow):
            key = str(uuid4())
            self.assertEqual(self.find(searchId=key, wait=0, **TARGETS["common"])["state"], "running")
            self.assertEqual(self.find(searchId=key, wait=0)["state"], "running")
            stopped = str(uuid4())
            self.find(searchId=stopped, wait=0, **TARGETS["common"])
            self.find(searchId=stopped, stop=True)
            forgotten = str(uuid4())
            self.find(searchId=forgotten, wait=0, **TARGETS["common"])
            usages._SEARCHES[forgotten].asked = time.monotonic() - usages.ABANDONED - 1
            search = usages._SEARCHES[forgotten]
            gate.set()
            self.assertEqual(self.find(searchId=key)["state"], "done")
            search.done.wait(10)
            self.assertEqual(search.error, "Поиск остановлен.")
            with self.assertRaisesRegex(ValueError, "остановлен"):
                self.find(searchId=stopped)
        with self.assertRaisesRegex(ValueError, "устарел"):
            self.find()

    def test_unreadable_file_is_reported(self):
        (self.base / "Основная/CommonModules/Другой/Ext/Module.bsl").write_bytes(
            "Общий.Посчитать(1); // ".encode() + b"\xff")
        found = self.find(**TARGETS["common"])
        self.assertEqual(found["unread"], ["CommonModules/Другой/Ext/Module.bsl"])
        # The byte filter does not see a name in another encoding.
        for encoding in ("cp1251", "utf-16-le"):
            with self.subTest(encoding=encoding):
                (self.base / "Основная/CommonModules/Другой/Ext/Module.bsl").write_bytes("Общий.Посчитать(1);".encode(encoding))
                self.assertEqual(self.find(**TARGETS["common"])["unread"], ["CommonModules/Другой/Ext/Module.bsl"])

    def test_bad_request(self):
        path = TARGETS["common"]["modulePath"]
        for body, message in (
            (dict(fqn="Catalog.Нет"), "не найден"),
            (dict(fqn="Catalog.Товары.Form.Список"), "верхнего уровня"),
            (dict(fqn="Catalog.Товары", method="А"), "либо"),
            (dict(modulePath=path), "имя метода"),
            (dict(modulePath="CommonModules/Нет/Ext/Module.bsl", method="А"), "Модуль не найден"),
            (dict(modulePath="../Module.bsl", method="А"), "Недопустимый путь"),
            (dict(fqn="Catalog.Товары", limit=0), "Неверный запрос"),
            (dict(fqn="Catalog.Товары", searchId="?"), "Неверный запрос"),
        ):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, message):
                self.find(**body)


if __name__ == "__main__":
    unittest.main()
