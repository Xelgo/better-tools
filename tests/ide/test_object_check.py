"""Static check of metadata objects and managed forms. The configuration is synthetic and 1C never starts."""

import os
import sys
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unicodedata import normalize
from unittest.mock import patch
from uuid import NAMESPACE_OID, uuid5

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "ZCode/packages/desktop/one-c")]
import app
import clean_dump
import creation
import object_check
from check_forms import descriptor, write
from designer_xml import namespaces
from managed_forms import PURPOSES
from metadata import xml

CFG = ' xmlns:cfg="http://v8.1c.ru/8.1/data/enterprise/current-config"'
SPACES = CFG + namespaces("v8 xr xs xsi", "2.20")
STRING = "<Type><v8:Type>xs:string</v8:Type></Type>"
DOCUMENT, CATALOG = "Documents/Заказ.xml", "Catalogs/Товары.xml"
FORM, MODULE = "Documents/Заказ/Forms/Карточка/Ext/Form.xml", "Documents/Заказ/Forms/Карточка/Ext/Form/Module.bsl"
JOB, SUBSCRIPTION, COMMON = "ScheduledJobs/Загрузка.xml", "EventSubscriptions/Запись.xml", "CommonModules/Обмен/Ext/Module.bsl"
SERVICE, RIGHTS, PREDEFINED = "HTTPServices/Сервис.xml", "Roles/Менеджер/Ext/Rights.xml", "Catalogs/Товары/Ext/Predefined.xml"
CONTENT = "ExchangePlans/Узлы/Ext/Content.xml"


def uid(key):
    return str(uuid5(NAMESPACE_OID, key))


def item(kind, name, properties="", children="", info=""):
    return (f'<{kind} uuid="{uid(kind + name)}">{info}<Properties><Name>{name}</Name>{properties}</Properties>'
            f"<ChildObjects>{children}</ChildObjects></{kind}>")


def described(*args, **values):
    return f'<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses"{SPACES} version="2.20">{item(*args, **values)}</MetaDataObject>'


def companions(name, number):
    return (f'<ContextMenu name="{name}Меню" id="{number}"/><ExtendedTooltip name="{name}Подсказка" id="{number + 1}"/>')


def files():
    objects = [("CommonModule", "Обмен"), ("CommonAttribute", "Организация"), ("CommonPicture", "Значок"),
               ("Role", "Менеджер"), ("Subsystem", "Продажи"), ("ExchangePlan", "Узлы"), ("HTTPService", "Сервис"),
               ("ScheduledJob", "Загрузка"), ("EventSubscription", "Запись"), ("Catalog", "Товары"),
               ("Catalog", "Склады"), ("Document", "Заказ")]
    generated = (f'<InternalInfo><xr:GeneratedType name="CatalogRef.Товары" category="Ref"><xr:TypeId>{uid("type")}</xr:TypeId>'
                 f'<xr:ValueId>{uid("value")}</xr:ValueId></xr:GeneratedType></InternalInfo>')
    return {
        "Configuration.xml": described("Configuration", "Пример", children="".join(
            f"<{kind}>{name}</{kind}>" for kind, name in objects)),
        "CommonModules/Обмен.xml": described("CommonModule", "Обмен"),
        COMMON: """Процедура Загрузить() Экспорт
КонецПроцедуры

Процедура ПередЗаписьюТовара(Источник, Отказ) Экспорт
КонецПроцедуры
""",
        "CommonAttributes/Организация.xml": described("CommonAttribute", "Организация", STRING),
        "CommonPictures/Значок.xml": described("CommonPicture", "Значок"),
        "Roles/Менеджер.xml": described("Role", "Менеджер"),
        RIGHTS: '<Rights xmlns="http://v8.1c.ru/8.2/roles" version="2.20"><object><name>Catalog.Товары</name>'
                "<right><name>Read</name><value>true</value></right></object></Rights>",
        "Subsystems/Продажи.xml": described("Subsystem", "Продажи", '<Content><xr:Item xsi:type="xr:MDObjectRef">'
                                            "Document.Заказ</xr:Item></Content>"),
        "ExchangePlans/Узлы.xml": described("ExchangePlan", "Узлы"),
        CONTENT: '<ExchangePlanContent xmlns="http://v8.1c.ru/8.3/xcf/extrnprops" version="2.20"><Item>'
                 "<Metadata>Catalog.Товары</Metadata></Item></ExchangePlanContent>",
        SERVICE: described("HTTPService", "Сервис", children=item(
            "URLTemplate", "Заказы", "<Template>/orders</Template>",
            item("Method", "Получить", "<HTTPMethod>GET</HTTPMethod><Handler>ПолучитьЗаказы</Handler>"))),
        "HTTPServices/Сервис/Ext/Module.bsl": "Функция ПолучитьЗаказы(Запрос)\n\tВозврат Неопределено;\nКонецФункции\n",
        JOB: described("ScheduledJob", "Загрузка", "<MethodName>CommonModule.Обмен.Загрузить</MethodName>"),
        SUBSCRIPTION: described("EventSubscription", "Запись", "<Source><v8:Type>cfg:CatalogObject.Товары</v8:Type></Source>"
                                "<Event>BeforeWrite</Event><Handler>CommonModule.Обмен.ПередЗаписьюТовара</Handler>"),
        "Catalogs/Склады.xml": described("Catalog", "Склады"),
        CATALOG: described("Catalog", "Товары", '<InputByString><xr:Field>Catalog.Товары.StandardAttribute.Code</xr:Field>'
                           "<xr:Field>Catalog.Товары.Attribute.Артикул</xr:Field></InputByString>",
                           item("Attribute", "Артикул", STRING), generated),
        PREDEFINED: '<CatalogPredefinedItems xmlns="http://v8.1c.ru/8.3/xcf/predef" version="2.20">'
                    f'<Item id="{uid("p1")}"><Name>Услуга</Name></Item><Item id="{uid("p2")}"><Name>Набор</Name></Item>'
                    "</CatalogPredefinedItems>",
        DOCUMENT: described(
            "Document", "Заказ", '<BasedOn><xr:Item xsi:type="xr:MDObjectRef">Catalog.Склады</xr:Item></BasedOn>'
            "<DefaultObjectForm>Document.Заказ.Form.Карточка</DefaultObjectForm>",
            item("Attribute", "Комментарий", STRING) + item("TabularSection", "Строки", children=item(
                "Attribute", "Товар", "<Type><v8:Type>cfg:CatalogRef.Товары</v8:Type></Type>")
                + item("Attribute", "Количество", "<Type><v8:Type>xs:decimal</v8:Type></Type>"))
            + "<Form>Карточка</Form>"),
        "Documents/Заказ/Forms/Карточка.xml": described("Form", "Карточка", "<FormType>Managed</FormType>"),
        FORM: f"""<Form xmlns="http://v8.1c.ru/8.3/xcf/logform"{SPACES} version="2.20">
<AutoCommandBar name="ФормаКоманднаяПанель" id="-1"><ChildItems>
<Button name="Подбор" id="1"><CommandName>Form.Command.Подобрать</CommandName>
<Picture><xr:Ref>CommonPicture.Значок</xr:Ref></Picture></Button>
<Button name="Добавить" id="2"><CommandName>Form.Item.Строки.StandardCommand.Add</CommandName></Button>
</ChildItems></AutoCommandBar>
<Events><Event name="OnCreateAtServer">ПриСозданииНаСервере</Event><Event name="OnOpen">ПриОткрытии</Event></Events>
<ChildItems>
<InputField name="Номер" id="3"><DataPath>Объект.Number</DataPath>{companions("Номер", 4)}
<Events><Event name="OnChange">НомерПриИзменении</Event></Events></InputField>
<InputField name="Организация" id="6"><DataPath>Объект.Организация</DataPath>{companions("Организация", 7)}</InputField>
<Table name="Строки" id="9"><DataPath>Объект.Строки</DataPath>
<SearchStringAddition name="СтрокиПоиск" id="10"><AdditionSource><Item>Строки</Item><Type>SearchStringRepresentation</Type></AdditionSource></SearchStringAddition>
<ChildItems><InputField name="СтрокиТовар" id="11"><DataPath>Объект.Строки.Товар</DataPath>{companions("СтрокиТовар", 12)}</InputField>
<InputField name="СтрокиКоличество" id="14"><DataPath>Объект.Строки.Количество</DataPath>
<FooterDataPath>Объект.Строки.TotalКоличество</FooterDataPath></InputField></ChildItems></Table>
<InputField name="Текущий" id="15"><DataPath>Items.Строки.CurrentData.Товар</DataPath></InputField>
<InputField name="Остаток" id="18"><DataPath>Элементы.Строки.ТекущиеДанные.Количество</DataPath></InputField>
<Table name="Итоги" id="16"><DataPath>Итоги</DataPath><ChildItems>
<InputField name="ИтогиСумма" id="17"><DataPath>Итоги.Сумма</DataPath></InputField></ChildItems></Table>
</ChildItems>
<Attributes>
<Attribute name="Объект" id="1"><Type><v8:Type>cfg:DocumentObject.Заказ</v8:Type></Type><MainAttribute>true</MainAttribute></Attribute>
<Attribute name="Итоги" id="2"><Type><v8:Type>v8:ValueTable</v8:Type></Type><Columns>
<Column name="Сумма" id="1"><Type><v8:Type>xs:decimal</v8:Type></Type></Column>
<Column name="Запас" id="2"><Type><v8:Type>xs:string</v8:Type></Type></Column></Columns></Attribute>
<Attribute name="Список" id="3"><Type><v8:Type xmlns:d5p1="http://v8.1c.ru/8.1/data/enterprise/current-config">d5p1:DynamicList</v8:Type></Type>
<Settings xsi:type="DynamicList"><MainTable>Catalog.Товары</MainTable></Settings></Attribute>
<Attribute name="Флаг" id="4"><Type><v8:Type>xs:boolean</v8:Type></Type></Attribute>
</Attributes>
<Commands><Command name="Подобрать" id="1"><Action>Подобрать</Action></Command></Commands>
<Parameters><Parameter name="Склад"><Type><v8:Type>cfg:CatalogRef.Склады</v8:Type></Type></Parameter>
<Parameter name="Режим"/></Parameters>
</Form>""",
        MODULE: """&НаСервере
Процедура ПриСозданииНаСервере(Отказ, СтандартнаяОбработка)
КонецПроцедуры

&НаКлиенте
Процедура ПриОткрытии(Отказ)
КонецПроцедуры

&НаКлиенте
Асинх Процедура НомерПриИзменении(Элемент)
КонецПроцедуры

&НаКлиенте
Процедура Подобрать(Команда)
КонецПроцедуры
""",
    }


# One broken file for every rule: address, file, old and new text, then the only finding (severity, code, element).
OBJECTS = {
    "broken XML": ("Document.Заказ", DOCUMENT, "</Document>", "", "error", "xml", "Document.Заказ"),
    "other kind": ("Catalog.Склады", "Catalogs/Склады.xml", "Catalog", "Report", "error", "structure", "Catalog.Склады"),
    "name differs from the file": ("Document.Заказ", DOCUMENT, "<Name>Заказ<", "<Name>Заявка<", "error", "name-mismatch", "Document.Заказ"),
    "bad name": ("Document.Заказ", DOCUMENT, "<Name>Комментарий<", "<Name>1 текст<", "error", "name", "Attribute.1 текст"),
    "repeated name": ("Document.Заказ", DOCUMENT, "<Name>Комментарий<", "<Name>строки<", "error", "duplicate-name", "TabularSection.Строки"),
    "standard name": ("Document.Заказ", DOCUMENT, "<Name>Комментарий<", "<Name>Дата<", "error", "reserved-name", "Attribute.Дата"),
    "standard name in a table": ("Document.Заказ", DOCUMENT, "</ChildObjects></TabularSection>", item("Attribute", "НомерСтроки") + "</ChildObjects></TabularSection>", "error", "reserved-name", "Attribute.НомерСтроки"),
    "reference as a name in a table": ("Document.Заказ", DOCUMENT, "</ChildObjects></TabularSection>", item("Attribute", "Ссылка") + "</ChildObjects></TabularSection>", "error", "reserved-name", "Attribute.Ссылка"),
    "bad UUID": ("Document.Заказ", DOCUMENT, uid("AttributeКомментарий"), "1", "error", "uuid", "Attribute.Комментарий"),
    "UUID of the owner": ("Document.Заказ", DOCUMENT, uid("AttributeКомментарий"), uid("DocumentЗаказ"), "warning", "duplicate-uuid", "Attribute.Комментарий"),
    "repeated UUID": ("Document.Заказ", DOCUMENT, uid("AttributeКомментарий"), uid("TabularSectionСтроки"), "error", "duplicate-uuid", "TabularSection.Строки"),
    "UUID of the owner of another kind": ("Document.Заказ", DOCUMENT, uid("TabularSectionСтроки"), uid("DocumentЗаказ"), "error", "duplicate-uuid", "TabularSection.Строки"),
    "repeated type identifier": ("Catalog.Товары", CATALOG, uid("value"), uid("type"), "error", "duplicate-uuid", "ValueId"),
    "UUID of another object": ("Catalog.Товары", "Catalogs/Склады.xml", uid("CatalogСклады"), uid("CatalogТовары"), "error", "duplicate-uuid", "Catalog.Товары"),
    "type identifier of another object": ("Catalog.Товары", "Catalogs/Склады.xml", "<Properties>",
                                          f"<InternalInfo><xr:GeneratedType><xr:TypeId>{uid('type')}</xr:TypeId></xr:GeneratedType></InternalInfo><Properties>", "error", "duplicate-uuid", "TypeId"),
    "no form file": ("Document.Заказ", "Documents/Заказ/Forms/Карточка.xml", None, None, "error", "missing-file", "Form.Карточка"),
    "no form content": ("Document.Заказ", FORM, None, None, "warning", "missing-file", "Form.Карточка"),
    "form outside the object": ("Document.Заказ", DOCUMENT, None, None, "warning", "unregistered", "Form.Лишняя"),
    "object outside the configuration": ("Catalog.Склады", "Configuration.xml", "<Catalog>Склады</Catalog>", "", "error", "unregistered", "Catalog.Склады"),
    "object listed twice": ("Catalog.Склады", "Configuration.xml", "<Catalog>Склады</Catalog>", "<Catalog>Склады</Catalog>" * 2, "error", "duplicate-name", "Catalog.Склады"),
    "unknown type": ("Document.Заказ", DOCUMENT, "cfg:CatalogRef", "cfg:CatalogReff", "error", "type", "Attribute.Товар"),
    "unknown simple type": ("Document.Заказ", DOCUMENT, "xs:decimal", "xs:number", "error", "type", "Attribute.Количество"),
    "type without a prefix": ("Document.Заказ", DOCUMENT, "cfg:CatalogRef", "CatalogRef", "error", "type", "Attribute.Товар"),
    "undeclared prefix": ("Document.Заказ", DOCUMENT, CFG, "", "error", "type", "Attribute.Товар"),
    "type of a missing object": ("Document.Заказ", DOCUMENT, "CatalogRef.Товары", "CatalogRef.Нет", "error", "reference", "Attribute.Товар"),
    "member of a missing nested file": ("Document.Заказ", DOCUMENT, "Document.Заказ.Form.Карточка<", "Document.Заказ.Form.Карточка.Form.Нет<", "error", "reference", "DefaultObjectForm"),
    "missing object": ("Document.Заказ", DOCUMENT, "Catalog.Склады", "Catalog.Нет", "error", "reference", "BasedOn"),
    "missing member": ("Document.Заказ", DOCUMENT, "Document.Заказ.Form.Карточка", "Document.Заказ.Form.Нет", "error", "reference", "DefaultObjectForm"),
    "missing attribute": ("Catalog.Товары", CATALOG, "Catalog.Товары.Attribute.Артикул", "Catalog.Товары.Attribute.Нет", "error", "reference", "InputByString"),
    "content of a subsystem": ("Subsystem.Продажи", "Subsystems/Продажи.xml", "Document.Заказ", "Document.Нет", "error", "reference", "Content"),
    "content of an exchange plan": ("ExchangePlan.Узлы", CONTENT, "Catalog.Товары", "Catalog.Нет", "error", "reference", "ExchangePlan.Узлы"),
    "rights to a missing object": ("Role.Менеджер", RIGHTS, "Catalog.Товары", "Catalog.Нет", "warning", "reference", "Role.Менеджер"),
    "unknown right": ("Role.Менеджер", RIGHTS, "<name>Read<", "<name>Reed<", "warning", "right", "Role.Менеджер"),
    "predefined name": ("Catalog.Товары", PREDEFINED, "Набор", "услуга", "error", "duplicate-name", "услуга"),
    "bad predefined name": ("Catalog.Товары", PREDEFINED, "Набор", "Набор 1", "error", "name", "Набор 1"),
    "predefined id": ("Catalog.Товары", PREDEFINED, uid("p2"), uid("p1"), "error", "duplicate-uuid", "Набор"),
    "bad predefined id": ("Catalog.Товары", PREDEFINED, uid("p2"), "2", "error", "uuid", "Набор"),
    "job without a method": ("ScheduledJob.Загрузка", JOB, "Обмен.Загрузить", "Обмен.Нет", "error", "handler", "ScheduledJob.Загрузка"),
    "job without a module": ("ScheduledJob.Загрузка", JOB, "Обмен.Загрузить", "Нет.Загрузить", "error", "reference", "ScheduledJob.Загрузка"),
    "address of a method": ("ScheduledJob.Загрузка", JOB, "CommonModule.Обмен", "Обмен", "error", "handler", "ScheduledJob.Загрузка"),
    "method without export": ("ScheduledJob.Загрузка", COMMON, "Загрузить() Экспорт", "Загрузить()", "error", "handler", "ScheduledJob.Загрузка"),
    "unknown event": ("EventSubscription.Запись", SUBSCRIPTION, "BeforeWrite", "BeforeWriting", "error", "event", "EventSubscription.Запись"),
    "handler of a service": ("HTTPService.Сервис", SERVICE, ">ПолучитьЗаказы<", ">Нет<", "error", "handler", "Method.Получить"),
}
FORMS = {
    "broken XML": (FORM, "</Attributes>", "", "error", "xml", ""),
    "other root": (FORM, "Form", "Table", "error", "structure", ""),
    "version": (FORM, ' version="2.20"', "", "error", "structure", "Form"),
    "repeated item id": (FORM, 'name="Организация" id="6"', 'name="Организация" id="3"', "warning", "duplicate-id", 'InputField "Организация"'),
    "id of a companion": (FORM, 'name="Текущий" id="15"', 'name="Текущий" id="4"', "warning", "duplicate-id", 'InputField "Текущий"'),
    "no id": (FORM, 'name="Текущий" id="15"', 'name="Текущий"', "error", "id", 'InputField "Текущий"'),
    "id is not a number": (FORM, 'name="Текущий" id="15"', 'name="Текущий" id="x"', "error", "id", 'InputField "Текущий"'),
    "repeated item name": (FORM, 'name="Текущий"', 'name="номер"', "warning", "duplicate-name", 'InputField "номер"'),
    "bad item name": (FORM, 'name="Текущий"', 'name="1 поле"', "error", "name", 'InputField "1 поле"'),
    "no item name": (FORM, 'name="Текущий" ', "", "error", "name", "InputField"),
    "repeated attribute name": (FORM, 'name="Флаг"', 'name="Итоги"', "error", "duplicate-name", 'Attribute "Итоги"'),
    "repeated attribute id": (FORM, 'name="Флаг" id="4"', 'name="Флаг" id="1"', "error", "duplicate-id", 'Attribute "Флаг"'),
    "repeated column": (FORM, 'name="Запас"', 'name="Сумма"', "error", "duplicate-name", 'Column "Сумма"'),
    "repeated parameter": (FORM, 'name="Режим"', 'name="Склад"', "error", "duplicate-name", 'Parameter "Склад"'),
    "two main attributes": (FORM, "xs:boolean</v8:Type></Type>", "xs:boolean</v8:Type></Type><MainAttribute>true</MainAttribute>",
                            "error", "main-attribute", 'Attribute "Флаг"'),
    "path to a missing attribute": (FORM, ">Объект.Number<", ">Документ.Number<", "error", "data-path", 'InputField "Номер"'),
    "path to a missing table": (FORM, "Items.Строки.CurrentData", "Items.Нет.CurrentData", "error", "data-path", 'InputField "Текущий"'),
    "path through a table": (FORM, "CurrentData.Товар", "CurrentData.Нет", "error", "data-path", 'InputField "Текущий"'),
    "unusual path through a table": (FORM, "CurrentData.Товар", "Selected.Товар", "warning", "data-path", 'InputField "Текущий"'),
    "path to a missing field": (FORM, ">Объект.Number<", ">Объект.Нет<", "error", "data-path", 'InputField "Номер"'),
    "path to a missing table column": (FORM, ">Объект.Строки.Товар<", ">Объект.Строки.Нет<", "error", "data-path", 'InputField "СтрокиТовар"'),
    "path to a missing total": (FORM, "TotalКоличество", "TotalНет", "error", "data-path", "FooterDataPath"),
    "path to a missing value table column": (FORM, ">Итоги.Сумма<", ">Итоги.Нет<", "warning", "data-path", 'InputField "ИтогиСумма"'),
    "saved part of a simple value": (FORM, "xs:boolean</v8:Type></Type>",
                                     "xs:boolean</v8:Type></Type><Save><Field>Флаг.Variant</Field></Save>",
                                     "error", "data-path", 'Attribute "Флаг", Save'),
    "saved field which the object does not have": (FORM, "<MainAttribute>true</MainAttribute>",
                                                   "<MainAttribute>true</MainAttribute>"
                                                   "<Save><Field>Объект.Нет</Field></Save>",
                                                   "error", "data-path", 'Attribute "Объект", Save'),
    "saved column which the value table does not have": (FORM, "</Columns></Attribute>",
                                                         "</Columns><Save><Field>Итоги.Нет</Field></Save></Attribute>",
                                                         "warning", "data-path", 'Attribute "Итоги", Save'),
    "path to a deleted attribute": (FORM, ">Объект.Number<", ">1/-3<", "warning", "data-path", 'InputField "Номер"'),
    "type of a missing object": (FORM, "CatalogRef.Склады", "CatalogRef.Нет", "error", "reference", 'Parameter "Склад"'),
    "unknown type behind another prefix": (FORM, "d5p1:DynamicList", "d5p1:DynamicLists", "error", "type", 'Attribute "Список"'),
    "main table": (FORM, "<MainTable>Catalog.Товары", "<MainTable>Catalog.Нет", "error", "reference", 'Attribute "Список"'),
    "picture": (FORM, "CommonPicture.Значок", "CommonPicture.Нет", "error", "reference", 'Button "Подбор"'),
    "functional option": (FORM, "xs:boolean</v8:Type></Type>", "xs:boolean</v8:Type></Type><FunctionalOptions><Item>FunctionalOption.Нет</Item></FunctionalOptions>",
                          "error", "reference", 'Attribute "Флаг"'),
    "source of an addition": (FORM, "<Item>Строки<", "<Item>Нет<", "error", "reference", "SearchStringAddition"),
    "missing command": (FORM, "Form.Command.Подобрать", "Form.Command.Нет", "error", "command", 'Button "Подбор"'),
    "command of a missing item": (FORM, "Form.Item.Строки", "Form.Item.Нет", "error", "command", 'Button "Добавить"'),
    "button without a command": (FORM, "<CommandName>Form.Command.Подобрать</CommandName>", "", "warning", "command", 'Button "Подбор"'),
    "button with the empty command": (FORM, ">Form.Command.Подобрать<", ">0<", "warning", "command", 'Button "Подбор"'),
    "command without a handler": (FORM, "<Action>Подобрать</Action>", "", "warning", "handler", 'Command "Подобрать"'),
    "unknown event": (FORM, '"OnChange"', '"OnChanged"', "warning", "event", 'InputField "Номер"'),
    "event without a handler": (FORM, ">ПриОткрытии<", "><", "error", "handler", "событие OnOpen"),
    "missing handler": (FORM, ">НомерПриИзменении<", ">Нет<", "error", "handler", 'InputField "Номер", событие OnChange'),
    "missing handler of a command": (MODULE, "Процедура Подобрать(", "Процедура Подбор(", "error", "handler", 'Command "Подобрать"'),
    "directive": (MODULE, "&НаСервере", "&НаКлиенте", "warning", "handler-context", "событие OnCreateAtServer"),
    "no directive": (MODULE, "&НаКлиенте\nПроцедура ПриОткрытии", "Процедура ПриОткрытии", "warning", "handler-context", "событие OnOpen"),
    "broken module": (MODULE, "Подобрать(Команда)\nКонецПроцедуры", "Подобрать(Команда)", "warning", "module", ""),
}


# The standard configurations of 1C are full of this, so there must be no findings.
ACCEPTED = {
    "long name": (DOCUMENT, "<Name>Комментарий<", f"<Name>{'Д' * 84}<"),
    "text that looks like a reference": (DOCUMENT, "<BasedOn>", '<Comment2 xsi:type="xs:string">Catalog.Нет</Comment2><BasedOn>'),
    "fewer parameters": (MODULE, "ПриСозданииНаСервере(Отказ, СтандартнаяОбработка)", "ПриСозданииНаСервере()"),
    "more parameters": (MODULE, "НомерПриИзменении(Элемент)", "НомерПриИзменении(Элемент, Отказ, Режим = 1)"),
    "function": (MODULE, "Процедура Подобрать(Команда)\nКонецПроцедуры", "Функция Подобрать(Команда)\nКонецФункции"),
    "additions with the same names": (FORM, "</SearchStringAddition>", "</SearchStringAddition>" + "".join(
        f'<{kind}Addition name="Addition" id="{number}"><ContextMenu name="ContextMenu" id="{number + 1}"/>'
        f'<ExtendedTooltip name="ExtendedTooltip" id="{number + 2}"/></{kind}Addition>'
        for number, kind in ((50, "ViewStatus"), (60, "SearchControl")))),
    "saved fields which exist": (FORM, "<MainAttribute>true</MainAttribute>",
                                 "<MainAttribute>true</MainAttribute><Save>" + "".join(
                                     f"<Field>{path}</Field>" for path in (
                                         "Объект", "Объект.Number", "Объект.Номер", "Объект.Организация",
                                         "Объект.Строки", "Объект.Строки.Товар")) + "</Save>"),
    "saved parts of values whose fields are not known": (FORM, "</Attributes>",
        '<Attribute name="Период" id="5"><Type><v8:Type>v8:StandardPeriod</v8:Type></Type>'
        "<Save><Field>Период</Field><Field>Период.Variant</Field></Save></Attribute>"
        '<Attribute name="Любой" id="6"><Type/><Save><Field>Любой.Поле</Field></Save></Attribute></Attributes>'),
    "command without a button": (FORM, "</Commands>", '<Command name="Лишняя" id="2"/></Commands>'),
}


class ObjectCheck(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.enterContext(patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(folder / "profile")))
        self.root = folder / "src"
        self.files = files()
        for path, content in self.files.items():
            write(self.root, path, content)

    def check(self, fqn, dump=None, **page):
        return object_check.check(dump or app.Dump(self.root), dict(page, fqn=fqn))

    def single(self, fqn, path, old, new, severity, code, element):
        """Break one file, compare the only finding, restore the file."""
        file, extra = self.root / path, None
        if code == "unregistered" and severity == "warning":
            extra = self.root / "Documents/Заказ/Forms/Лишняя.xml"
            write(self.root, "Documents/Заказ/Forms/Лишняя.xml", described("Form", "Лишняя"))
        elif old is None:
            file.replace(file.with_name("removed"))
        else:
            self.assertIn(old, self.files[path])
            write(self.root, path, self.files[path].replace(old, new))
        try:
            result = self.check(fqn)
            if severity == "warning":
                expected = [code] if code == "module" else []
                self.assertEqual([r["code"] for r in self.check(fqn, ide=True)["findings"]], expected)
        finally:
            if extra:
                extra.replace(extra.with_name("removed"))
            write(self.root, path, self.files[path])
        self.assertEqual([(f["severity"], f["code"]) for f in result["findings"]], [(severity, code)], result["findings"])
        finding = result["findings"][0]
        self.assertIn(element, finding["element"])
        self.assertTrue(finding["message"])
        self.assertIn(finding["path"], self.files)
        self.assertEqual((result["errors"], result["warnings"]), (severity == "error", severity == "warning"))
        return finding

    def test_clean_configuration(self):
        before = self.state()
        for fqn in ("Document.Заказ", "Document.Заказ.Form.Карточка", "Документ.заказ"):
            result = self.check(fqn)
            self.assertEqual((result["state"], result["findings"]), ("checked", []), fqn)
        self.every(app.Dump(self.root))
        self.assertEqual(self.state(), before)

    def test_scan_reuses_only_the_current_revision(self):
        dump = app.Dump(self.root)
        other = "Catalogs/Копия.xml"
        write(self.root, other, described("Catalog", "Копия"))
        reads, headers = [], []
        read, opened = Path.read_bytes, Path.open

        def count_config(file):
            if file.name == "Configuration.xml":
                reads.append(file)
            return read(file)

        def count_header(file, *args, **kwargs):
            if file == self.root / other and args == ("rb",):
                headers.append(file)
            return opened(file, *args, **kwargs)

        targets = ["Catalog.Товары", "Catalog.Склады"]
        revision = 1
        with patch.object(Path, "read_bytes", count_config), patch.object(Path, "open", count_header):
            scan = object_check.scan(dump, targets * 2, lambda: revision)
            self.assertEqual([next(scan)["findings"] for _ in targets], [[], []])
            self.assertEqual((len(reads), len(headers)), (1, 1))
            write(self.root, other, self.files[CATALOG])
            write(self.root, "Configuration.xml", self.files["Configuration.xml"].replace("<Catalog>Склады</Catalog>", ""))
            revision += 1
            codes = [{row["code"] for row in result["findings"]} for result in scan]
            self.assertIn("duplicate-uuid", codes[0])
            self.assertEqual(codes[1], {"unregistered"})
            self.assertEqual((len(reads), len(headers)), (2, 2))
            list(object_check.scan(dump, targets, lambda: revision))
            self.assertEqual((len(reads), len(headers)), (3, 3))

    def test_scan_continues_after_bad_address(self):
        failed, good = object_check.scan(app.Dump(self.root), ["?", "Document.Заказ"], lambda: 0)
        self.assertTrue(failed["error"])
        self.assertEqual(good["findings"], [])

    def state(self):
        return {p: sha256(p.read_bytes()).digest() for p in self.root.rglob("*") if p.is_file()}

    def every(self, dump):
        for entry in xml(dump.path("Configuration.xml"))[0].findall("ChildObjects/*"):
            fqn = f"{entry.tag}.{entry.text}"
            with self.subTest(fqn):
                self.assertEqual(self.check(fqn, dump)["findings"], [])
                self.assertEqual(self.check(fqn, dump, ide=True)["findings"], [])

    def test_object_rules(self):
        for name, case in OBJECTS.items():
            with self.subTest(name):
                self.single(*case)

    def test_form_rules(self):
        for name, case in FORMS.items():
            with self.subTest(name):
                self.single("Document.Заказ.Form.Карточка", *case)

    def test_accepted_by_1c(self):
        for name, (path, old, new) in ACCEPTED.items():
            with self.subTest(name):
                self.assertIn(old, self.files[path])
                write(self.root, path, self.files[path].replace(old, new))
                self.assertEqual(self.check("Document.Заказ")["findings"], [])
                write(self.root, path, self.files[path])

    def test_command_of_a_button(self):
        """A hidden button and a command that the module may set up are not reported."""
        path, old = FORMS["command without a handler"][:2]
        broken, module = self.files[path].replace(old, ""), self.files[MODULE]
        button = "<CommandName>Form.Command.Подобрать</CommandName>"
        for form, code in ((broken.replace(button, button + "<Visible>false</Visible>"), module),
                           (broken, module + 'Команды.Подобрать.Действие = "Подобрать";')):
            write(self.root, path, form)
            write(self.root, MODULE, code)
            self.assertEqual(self.check("Document.Заказ")["findings"], [])

    def test_unused_command_with_missing_method(self):
        form = self.files[FORM].replace("</Commands>",
            '<Command name="Запас" id="2"><Action>Нет</Action></Command></Commands>')
        write(self.root, FORM, form)
        for ide in (False, True):
            self.assertEqual(self.check("Document.Заказ", ide=ide)["findings"], [])

    def test_subscription_server(self):
        path = "CommonModules/Обмен.xml"
        server_off = "<Server>false</Server>"
        self.single("EventSubscription.Запись", path, "</Properties>",
                    server_off + "<ExternalConnection>true</ExternalConnection></Properties>",
                    "warning", "handler-context", "EventSubscription.Запись")
        # In a file database the thick client can run the matching client module.
        for flag in ("ClientManagedApplication", "ClientOrdinaryApplication"):
            write(self.root, path, described("CommonModule", "Обмен", server_off + f"<{flag}>true</{flag}>"))
            self.assertEqual(self.check("EventSubscription.Запись")["findings"], [], flag)
        base = self.root.parent / "base"
        write(base, "Configuration.xml", self.files["Configuration.xml"])
        write(base, path, described("CommonModule", "Обмен", "<Server>0</Server>"))
        write(base, COMMON, self.files[COMMON])
        write(self.root, "Configuration.xml", self.files["Configuration.xml"].replace(
            "</Properties>", "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose></Properties>"))
        write(self.root, path, described("CommonModule", "Обмен", "<ObjectBelonging>Adopted</ObjectBelonging>"))
        dump = app.Dump(self.root)
        self.assertEqual(self.check("EventSubscription.Запись", dump)["findings"], [])
        dump.base_dump = app.Dump(base)
        rows = self.check("EventSubscription.Запись", dump)["findings"]
        self.assertEqual([(r["severity"], r["code"]) for r in rows], [("warning", "handler-context")])
        write(base, path, described("CommonModule", "Обмен", server_off + "<ClientManagedApplication>1</ClientManagedApplication>"))
        self.assertEqual(self.check("EventSubscription.Запись", dump)["findings"], [])

    def test_subscription_mixed_sources(self):
        sources = "<v8:Type>cfg:DocumentObject.Заказ</v8:Type></Source>"
        finding = self.single("EventSubscription.Запись", SUBSCRIPTION, "</Source><Event>BeforeWrite",
                              sources + "<Event>Posting", "warning", "event", "EventSubscription.Запись")
        self.assertIn("СправочникОбъект", finding["message"])
        self.assertNotIn("ДокументОбъект", finding["message"])
        write(self.root, SUBSCRIPTION, self.files[SUBSCRIPTION].replace("</Source>", sources))
        self.assertEqual(self.check("EventSubscription.Запись")["findings"], [])

    def test_subscription_language(self):
        from language import using

        write(self.root, "CommonModules/Обмен.xml", described("CommonModule", "Обмен", "<Server>false</Server>"))
        sources = "<v8:Type>cfg:DocumentObject.Заказ</v8:Type></Source>"
        subscription = self.files[SUBSCRIPTION].replace("BeforeWrite", "Posting")
        with using("en"):
            write(self.root, SUBSCRIPTION, subscription)
            row, = self.check("EventSubscription.Запись", ide=True)["findings"]
            self.assertEqual(row["message"], 'Subscription source has no event "Posting".')
            write(self.root, SUBSCRIPTION, subscription.replace("</Source>", sources))
            messages = {r["code"]: r["message"] for r in self.check("EventSubscription.Запись")["findings"]}
            self.assertIn('common module "Обмен"', messages["handler-context"])
            self.assertIn('"Posting" event: CatalogObject.', messages["event"])

    def test_subscription_parameters(self):
        for signature in ("()", "(Источник)", "(Источник, Отказ, Замещение, Режим)"):
            write(self.root, COMMON, self.files[COMMON].replace("(Источник, Отказ)", signature))
            self.assertEqual(self.check("EventSubscription.Запись")["findings"], [], signature)

    def test_two_attributes_with_the_uuid_of_their_owner(self):
        content = self.files[DOCUMENT]
        for name in ("Товар", "Количество"):
            content = content.replace(uid("Attribute" + name), uid("TabularSectionСтроки"))
        write(self.root, DOCUMENT, content)
        self.assertEqual([(f["severity"], f["element"].rsplit(".")[-1]) for f in self.check("Document.Заказ")["findings"]],
                         [("error", "Количество"), ("warning", "Товар")])

    def paths(self, fqn="Document.Заказ.Form.Карточка", dump=None):
        return [(f["severity"], f["message"].split('"')[1]) for f in self.check(fqn, dump)["findings"]
                if f["code"] == "data-path"]

    def test_fields_that_are_not_all_known(self):
        """A dynamic list, an external source and a type that is not resolved say nothing about their fields."""
        saved = self.files[FORM].replace("<MainAttribute>true</MainAttribute>",
                                         "<MainAttribute>true</MainAttribute><Save><Field>Объект.Нет</Field></Save>")
        for kind in ("cfg:DynamicList", "cfg:ExternalDataSourceTableObject.Склад.Товары", "cfg:DefinedType.Владелец",
                     "cfg:AccumulationRegisterRecordSet.Учет", "cfg:DocumentObject.Нет"):
            with self.subTest(kind):
                write(self.root, FORM, saved.replace("cfg:DocumentObject.Заказ", kind))
                self.assertEqual(self.paths(), [])

    def test_fields_in_an_extension(self):
        """Without the main configuration a missing field is a warning, with it the fields of both are known."""
        base = self.root.parent / "base"
        for path, content in self.files.items():
            write(base, path, content)
        purpose = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
        write(self.root, "Configuration.xml", self.files["Configuration.xml"].replace(
            "<Name>Пример</Name>", "<Name>Пример</Name>" + purpose))
        write(self.root, DOCUMENT, described("Document", "Заказ", "<ObjectBelonging>Adopted</ObjectBelonging>",
                                             "<Form>Карточка</Form>"))
        # Fields of the main configuration are used by the form as they are. "Нет" is in neither.
        write(self.root, FORM, self.files[FORM].replace(">Объект.Number<", ">Объект.Комментарий<")
              .replace(">Объект.Организация<", ">Объект.Нет<"))
        self.assertIn(("warning", "Объект.Нет"), self.paths())
        self.assertNotIn("error", [severity for severity, _ in self.paths()])
        dump = app.Dump(self.root)
        dump.base_dump = app.Dump(base)
        self.assertEqual(self.paths(dump=dump), [("error", "Объект.Нет")])
        # The object is borrowed, but the main configuration does not have it.
        write(base, "Configuration.xml", self.files["Configuration.xml"].replace("<Document>Заказ</Document>", ""))
        self.assertNotIn("error", [severity for severity, _ in self.paths(dump=dump)])

    def test_saved_fields_in_an_extension(self):
        """Only the fields of both configurations prove that a saved one is missing."""
        base = self.root.parent / "base"
        for path, content in self.files.items():
            write(base, path, content)
        purpose = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
        write(self.root, "Configuration.xml", self.files["Configuration.xml"].replace(
            "<Name>Пример</Name>", "<Name>Пример</Name>" + purpose))
        write(self.root, DOCUMENT, described("Document", "Заказ", "<ObjectBelonging>Adopted</ObjectBelonging>",
                                             "<Form>Карточка</Form>"))
        write(self.root, FORM, self.files[FORM].replace(
            "<MainAttribute>true</MainAttribute>",
            "<MainAttribute>true</MainAttribute>"
            "<Save><Field>Объект.Комментарий</Field><Field>Объект.Нет</Field></Save>"))

        def saved(dump=None):
            rows = self.check("Document.Заказ.Form.Карточка", dump)["findings"]
            return [(f["severity"], f["message"].split('"')[1]) for f in rows if f["element"].endswith(", Save")]

        self.assertEqual(saved(), [])
        dump = app.Dump(self.root)
        dump.base_dump = app.Dump(base)
        self.assertEqual(saved(dump), [("error", "Объект.Нет")])

    def test_type_with_the_identifier_of_its_object(self):
        write(self.root, CATALOG, self.files[CATALOG].replace(uid("type"), uid("CatalogТовары").upper()))
        self.assertEqual(self.check("Catalog.Товары")["findings"], [])

    def test_rights(self):
        for name, right in (("BusinessProcess.Согласование", "UpdateDataHistory"), ("CalculationRegister.Удержания", "Update"),
                            ("Configuration.Пример", "ExclusiveModeTerminationAtSessionStart")):
            write(self.root, RIGHTS, self.files[RIGHTS].replace("Catalog.Товары", name).replace("<name>Read<", f"<name>{right}<"))
            self.assertNotIn("right", [f["code"] for f in self.check("Role.Менеджер")["findings"]], name)

    def test_decomposed_file_names(self):
        """macOS may return "й" as two characters. Elsewhere such a name is a second file, so the test writes both."""
        name = "Новый"
        self.assertNotEqual(normalize("NFD", name), name)
        write(self.root, "Configuration.xml", self.files["Configuration.xml"].replace(
            "<Catalog>Склады", f"<Catalog>{name}</Catalog><Catalog>Склады"))
        for form in (name, normalize("NFD", name)):
            write(self.root, f"Catalogs/{form}.xml", described("Catalog", name, children=f"<Form>{name}</Form>"))
            write(self.root, f"Catalogs/{name}/Forms/{form}.xml", described("Form", name))
        write(self.root, f"Catalogs/{name}/Forms/{name}/Ext/Form.xml",
              '<Form xmlns="http://v8.1c.ru/8.3/xcf/logform" version="2.20"/>')
        self.assertEqual(self.check("Catalog." + name)["findings"], [])

    def test_busy_file(self):
        """A file that another program holds is not a missing one."""
        def denied(original, busy):
            def call(file, *args, **values):
                if file.as_posix().endswith(busy):
                    raise PermissionError(13, "Доступ запрещён")
                return original(file, *args, **values)
            return call

        for busy in (DOCUMENT, "Forms/Карточка.xml", FORM):
            with (self.subTest(busy), patch.object(Path, "read_bytes", denied(Path.read_bytes, busy)),
                  patch.object(Path, "stat", denied(Path.stat, busy))):
                rows = self.check("Document.Заказ")["findings"]
                self.assertEqual([(f["severity"], f["code"]) for f in rows], [("warning", "unread")])
                self.assertIn("Доступ запрещён", rows[0]["message"])
                self.assertEqual(self.check("Document.Заказ", ide=True)["findings"], rows)

    def test_place_of_a_finding(self):
        finding = self.single("Document.Заказ", *FORMS["missing handler"])
        line = self.files[FORM].split(">НомерПриИзменении<")[0].count("\n") + 1
        self.assertEqual((finding["path"], finding["line"]), (FORM, line))
        self.assertIn("Нет", finding["message"])
        broken = self.single("Document.Заказ", *FORMS["broken XML"])
        self.assertEqual(broken["line"], self.files[FORM].split("</Form>")[0].count("\n") + 1)

    def test_objects_created_by_the_ide(self):
        """The generator is accepted by 1C, so its files show false alarms of the rules."""
        root = self.root.parent / "created"
        spaces = namespaces("app cfg cmi ent lf style sys v8 v8ui web win xr xs xsi", "2.20")
        write(root, "Configuration.xml", f'<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses"{spaces} version="2.20">'
              + item("Configuration", "Пример") + "</MetaDataObject>")
        dump = app.Dump(root)

        def create(path, **spec):
            raw = dump.path(path).read_bytes()
            return creation.create(dump, dict(spec, path=path, revision=app.revision(raw)), app.Conflict)["item"]["path"]

        kinds = creation.available(dump.path("Configuration.xml").read_bytes())
        for kind in kinds:
            path = create("Configuration.xml", kind=kind, name="Тест" + kind, createRights=True)
            for purpose in PURPOSES.get(kind, ()):
                if not purpose.startswith("FOLDER"):
                    create(path, kind="Form", name="Форма" + purpose.replace("_", ""), formType=purpose, setAsDefault=purpose != "RECORD_SET")
            fields = [dict(kind=member, name="Поле" + member, parent="0.0", **({"type": "decimal"} if member == "Resource" else {}))
                      for member in creation.CHILDREN.get(kind, ())]
            if fields:
                raw = dump.path(path).read_bytes()
                app.save(dump, dict(path=path, revision=app.revision(raw), changes={}, structure=dict(add=fields)))
        self.assertGreater(len(kinds), 40)
        self.every(dump)

    def test_clean_dump(self):
        root = clean_dump.dump(self.root.parent / "clean")
        # The document is based on another one that the scenarios do not need.
        based = "РеализацияТоваровУслуг"
        write(root, f"Documents/{based}.xml", described("Document", based))
        file = root / "Configuration.xml"
        entry = f"<Document>{clean_dump.DOCUMENT}</Document>"
        write(root, file.name, file.read_text("utf-8-sig").replace(entry, entry + f"<Document>{based}</Document>"))
        self.every(app.Dump(root))

    def test_address(self):
        for fqn, words in (("Catalog.Товар", ("Catalog.Товар", "Товары")), ("Catalog.Чужой", ("не найден", "get_metadata_objects")),
                           ("Нечто.Товары", ("вид объекта",)), ("Document.Заказ.Form.Нет", ("Document.Заказ.Form.Нет",)),
                           ("Document.Заказ.Attribute.Комментарий", ("форму",)), ("Catalog", ("Catalog.Имя",)),
                           ("Catalog.../../x", ("Catalog.Имя",)), (None, ("Catalog.Имя",))):
            with self.subTest(fqn), self.assertRaises(ValueError) as error:
                self.check(fqn)
            for word in words:
                self.assertIn(word, str(error.exception))
        listed = self.files["Configuration.xml"].replace("<Catalog>Склады", "<Catalog>Забытый</Catalog><Catalog>Склады")
        write(self.root, "Configuration.xml", listed)
        self.assertEqual([f["code"] for f in self.check("Catalog.Забытый")["findings"]], ["missing-file"])

    def test_pages(self):
        extra = "".join(f'<InputField name="Лишнее{i}" id="{100 + i}"><DataPath>{"Нет" * 500}{i}</DataPath></InputField>' for i in range(5))
        write(self.root, FORM, self.files[FORM].replace('<InputField name="Текущий"', extra + '<InputField name="Текущий"'))
        first, last = (self.check("Document.Заказ", limit=3, offset=offset) for offset in (0, 3))
        self.assertEqual((first["total"], len(first["findings"]), first["nextOffset"]), (5, 3, 3))
        self.assertEqual((last["total"], len(last["findings"]), last["nextOffset"]), (5, 2, None))
        self.assertTrue(all(len(f["message"]) < 500 for f in first["findings"]))
        for page in (dict(limit=0), dict(limit=1001), dict(offset=-1), dict(limit="3")):
            self.assertRaises(ValueError, self.check, "Document.Заказ", **page)

    def test_extension(self):
        """What is missing may stay in the main configuration, and handlers without a call type are there."""
        purpose = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
        write(self.root, "Configuration.xml", self.files["Configuration.xml"].replace(
            "<Name>Пример</Name>", "<Name>Пример</Name>" + purpose).replace("<Catalog>Склады</Catalog>", ""))
        form = (self.files[FORM].replace(">ПриОткрытии<", ">ИзОсновной<").replace(
            '"OnChange">НомерПриИзменении<', '"OnChange" callType="After">Нет<').replace(
            "Объект.Number", "Нет.Number").replace("</Form>", '<BaseForm version="2.20"><ChildItems>'
                                                   '<InputField name="Номер" id="3"/></ChildItems></BaseForm></Form>'))
        write(self.root, FORM, form)
        result = self.check("Document.Заказ")
        self.assertEqual(result["project"], "extension")
        self.assertEqual({(f["severity"], f["code"], f["element"].rsplit(": ")[-1]) for f in result["findings"]},
                         {("warning", "reference", "BasedOn"), ("warning", "reference", 'Parameter "Склад"'),
                          ("error", "handler", 'InputField "Номер", событие OnChange')})

    def test_borrowed_table_event(self):
        base = self.root.parent / "base"
        desc = "Documents/Заказ/Forms/Карточка.xml"
        write(base, "Configuration.xml", self.files["Configuration.xml"])
        write(base, desc, self.files[desc])
        table = '<Table name="Данные" id="1">'
        write(base, FORM, f'<Form version="2.20"><ChildItems>{table}<DataPath>Список</DataPath></Table></ChildItems>'
              '<Attributes><Attribute name="Список" id="1"><Type><Type>cfg:DynamicList</Type></Type></Attribute></Attributes></Form>')
        write(self.root, "Configuration.xml", described("Configuration", "Расширение",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>", "<Document>Заказ</Document>"))
        write(self.root, desc, descriptor("Form", "Карточка", properties="<ObjectBelonging>Adopted</ObjectBelonging>"
              f'<ExtendedConfigurationObject>{uid("FormКарточка")}</ExtendedConfigurationObject>'))
        write(self.root, FORM, f'<Form version="2.20"><ChildItems>{table}<Events>'
              '<Event name="OnGetDataAtServer" callType="After">Получить</Event></Events></Table></ChildItems>'
              f'<BaseForm version="2.20"><ChildItems>{table}</Table></ChildItems></BaseForm></Form>')
        write(self.root, MODULE, "&НаСервереБезКонтекста\nПроцедура Получить(Элемент, Настройки, Строки)\nКонецПроцедуры")
        form = "Document.Заказ.Form.Карточка"
        dump = app.Dump(self.root)
        self.assertEqual([f["code"] for f in self.check(form, dump)["findings"]], ["event"])
        dump.base_configuration = base
        self.assertEqual(self.check(form, dump)["findings"], [])

    def test_extension_with_its_configuration(self):
        """With the main configuration at hand, what is missing in both is an error."""
        base = self.root.parent / "base"
        for path, content in self.files.items():
            write(base, path, content)
        purpose = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
        write(self.root, "Configuration.xml", self.files["Configuration.xml"].replace(
            "<Name>Пример</Name>", "<Name>Пример</Name>" + purpose).replace("<Catalog>Склады</Catalog>", ""))
        write(self.root, COMMON, "")
        dump = app.Dump(self.root)
        dump.base_dump = app.Dump(base)
        based, form, method = "Catalog.Склады", "Document.Заказ.Form.Карточка<", "Обмен.Загрузить"
        cases = (("Subsystem.Продажи", "Subsystems/Продажи.xml", "Document.Заказ", based, "warning"),
                 ("Subsystem.Продажи", "Subsystems/Продажи.xml", "Document.Заказ", "Catalog.Нет", "error"),
                 ("Subsystem.Продажи", "Subsystems/Продажи.xml", "Document.Заказ", "Document.Заказ.Form.Нет", "error"),
                 ("ScheduledJob.Загрузка", JOB, method, method, None),
                 ("ScheduledJob.Загрузка", JOB, method, "Обмен.Нет", "error"))
        for fqn, path, old, new, severity in cases:
            with self.subTest(new):
                write(self.root, path, self.files[path].replace(old, new))
                rows = self.check(fqn, dump)["findings"]
                self.assertEqual([f["severity"] for f in rows], [severity] if severity else [])
        # The form is described only in the main configuration.
        write(self.root, "Subsystems/Продажи.xml", self.files["Subsystems/Продажи.xml"].replace(">Document.Заказ<", ">" + form))
        write(self.root, DOCUMENT, self.files[DOCUMENT].replace("<Form>Карточка</Form>", ""))
        self.assertEqual([f["severity"] for f in self.check("Subsystem.Продажи", dump)["findings"]], ["warning"])

    def test_conflicts_in_owned_modules(self):
        for slot, name in (("Object", "Записать"), ("Manager", "CreateDocument")):
            write(self.root, f"Documents/Заказ/Ext/{slot}Module.bsl", f"Функция {name}()\nКонецФункции")
        result = self.check("Document.Заказ")
        self.assertEqual([(f["code"], f["severity"], f["line"]) for f in result["findings"]],
                         [("BuiltinMethodConflict", "error", 1)] * 2)

    def test_external_object_context_comes_from_descriptor(self):
        folder = self.root.parent / "reports"
        rel = "Проба 1.0/Ext/ObjectModule.bsl"
        write(folder, rel, "Procedure ComposeResult()\nEndProcedure")
        for kind in ("ExternalReport", "ExternalDataProcessor"):
            write(folder, "Проба 1.0.xml", descriptor(kind, "Проба"))
            result = self.check(f"{kind}.Проба", app.Dump(folder, external="Проба 1.0.xml"))
            self.assertEqual([f["path"] for f in result["findings"] if f["code"] == "BuiltinMethodConflict"],
                             [rel] if kind == "ExternalReport" else [])

    def test_external_object(self):
        folder = self.root.parent / "external"
        names = {"Catalog.Склады": "Catalog.Чужой", "Document.Заказ": "ExternalDataProcessor.Заказ",
                 "DocumentObject": "ExternalDataProcessorObject"}
        for path, content in self.files.items():
            if path.startswith("Documents/"):
                for old, new in names.items():
                    content = content.replace(old, new)
                write(folder, path.removeprefix("Documents/"), content.replace("<Document ", "<ExternalDataProcessor ")
                      .replace("</Document>", "</ExternalDataProcessor>"))
        dump = app.Dump(folder, external="Заказ.xml")
        result = self.check("ExternalDataProcessor.Заказ", dump)
        # There are no common attributes without a configuration, and its objects are unknown.
        self.assertEqual([(f["severity"], f["code"], f["element"].rsplit(": ")[-1]) for f in result["findings"]],
                         [("error", "data-path", 'InputField "Организация", DataPath')])
        self.assertEqual(result["project"], "external")
        with self.assertRaisesRegex(ValueError, "ExternalDataProcessor.Заказ"):
            self.check("ExternalReport.Заказ", dump)


if __name__ == "__main__":
    unittest.main()
