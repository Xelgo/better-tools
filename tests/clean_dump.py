"""Synthetic dump, reader and browser for scenarios that run from a clean checkout."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from check_forms import descriptor, write

DOCUMENT, CATALOG = "СчетНаОплатуПокупателю", "Валюты"
FORM = "ФормаДокумента"
OBJECT_MODULE = f"Documents/{DOCUMENT}/Ext/ObjectModule.bsl"


def scenario_source(example):
    """The optional first argument is read only. Callers edit disposable copies."""
    if len(sys.argv) > 1:
        source = Path(sys.argv[1])
        print("Выгрузка:", source, flush=True)
        return source
    print("Учебная выгрузка:", example, flush=True)
    dump(example)
    config = example / "Configuration.xml"
    text = config.read_text("utf-8-sig")
    for name, module in (("СписаниеНДС", "Manager"), ("АвансовыйОтчет", "Object")):
        text = text.replace("</ChildObjects>", f"<Document>{name}</Document></ChildObjects>")
        write(example, f"Documents/{name}.xml", descriptor("Document", name))
        write(example, f"Documents/{name}/Ext/{module}Module.bsl", "// Пример")
    write(example, config.name, text)
    return example


def scenario_copy(root, *files):
    source = scenario_source(root.parent / "example")
    for rel in ("Configuration.xml", *files):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / rel, root / rel)
    return root


def launch(pw, **options):
    """Edge on Windows, the Chromium installed by Playwright elsewhere."""
    return pw.chromium.launch(channel="msedge" if sys.platform == "win32" else None, **options)


def field(name, tag="Attribute", children="", properties=""):
    text = ('<Type><v8:Type>xs:string</v8:Type><v8:StringQualifiers><v8:Length>50</v8:Length>'
            '<v8:AllowedLength>Variable</v8:AllowedLength></v8:StringQualifiers></Type>') if tag == "Attribute" else ""
    return (f'<{tag} uuid="{uuid4()}"><Properties><Name>{name}</Name><Comment/>{text}{properties}</Properties>'
            + (f"<ChildObjects>{children}</ChildObjects>" if children else "") + f"</{tag}>")


def standard(*names):
    items = "".join(f'<xr:StandardAttribute name="{name}"><xr:Comment/></xr:StandardAttribute>' for name in names)
    return f"<StandardAttributes>{items}</StandardAttributes>"


def dump(root):
    """Only the objects, properties and methods the scenarios address by name."""
    def add(kind, folder, name, children="", properties=""):
        write(root, f"{folder}/{name}.xml", descriptor(kind, name, children, properties))

    write(root, "Configuration.xml", descriptor("Configuration", "Пример", "".join(
        f"<{kind}>{name}</{kind}>" for kind, name in [
            ("Subsystem", "СтандартныеПодсистемы"), ("CommonModule", "ОбщегоНазначения"),
            ("CommonModule", "ЗаполнениеДокументов"), ("CommonAttribute", "КомментарийЯзык1"),
            ("CommonAttribute", "ПризнакПримера"), ("Catalog", CATALOG), ("Document", DOCUMENT)])))
    add("Subsystem", "Subsystems", "СтандартныеПодсистемы", f"<Subsystem>{CATALOG}</Subsystem>", "<Content/>")
    add("Subsystem", "Subsystems/СтандартныеПодсистемы/Subsystems", CATALOG, "",
        f"<Content><xr:Item>Catalog.{CATALOG}</xr:Item></Content>")
    for name in ("КомментарийЯзык1", "ПризнакПримера"):
        add("CommonAttribute", "CommonAttributes", name, "",
            "<Type><v8:Type>xs:string</v8:Type></Type><Content></Content><AutoUse>DontUse</AutoUse>")
    for name in ("ОбщегоНазначения", "ЗаполнениеДокументов"):
        add("CommonModule", "CommonModules", name, "", "<Server>true</Server>")
    write(root, "CommonModules/ОбщегоНазначения/Ext/Module.bsl", """// Служебные методы примера.
Процедура СообщитьПользователю(Текст) Экспорт
    Сообщить(Текст);
КонецПроцедуры

Функция ТекущаяДатаПользователя() Экспорт
    Возврат ТекущаяДата();
КонецФункции
""")
    write(root, "CommonModules/ЗаполнениеДокументов/Ext/Module.bsl", """Процедура Заполнить(Объект, Данные) Экспорт
    Объект.Дата = ОбщегоНазначения.ТекущаяДатаПользователя();
КонецПроцедуры
""")
    add("Catalog", "Catalogs", CATALOG, field("ЗагружаетсяИзИнтернета", properties="<Format/><EditFormat/>")
        + field("НаименованиеПолное"),
        "<CodeLength>3</CodeLength><DescriptionLength>10</DescriptionLength><CodeType>String</CodeType>"
        + standard("Description", "Code", "DeletionMark"))
    write(root, f"Catalogs/{CATALOG}/Ext/ManagerModule.bsl", """Функция КодыВалют() Экспорт
    Возврат Новый Массив;
КонецФункции

Функция ЭтоЦифра(Символ)
    Возврат Найти("0123456789", Символ) > 0;
КонецФункции
""")
    write(root, f"Catalogs/{CATALOG}/Ext/ObjectModule.bsl", """Процедура ПередЗаписью(Отказ)
    Отказ = ПустаяСтрока(Наименование);
КонецПроцедуры
""")
    base = f"Documents/{DOCUMENT}"
    table = field("Товары", "TabularSection", field("Номенклатура") + field("Количество"), standard("LineNumber"))
    add("Document", "Documents", DOCUMENT, field("Комментарий") + field("Основание") + table + f"<Form>{FORM}</Form>",
        "<NumberType>String</NumberType><NumberLength>9</NumberLength><NumberAllowedLength>Fixed</NumberAllowedLength>"
        "<Autonumbering>true</Autonumbering>" + standard("Posted", "Date", "Number", "DeletionMark") +
        "<BasedOn><xr:Item xsi:type=\"xr:MDObjectRef\">Document.РеализацияТоваровУслуг</xr:Item></BasedOn>"
        f"<DefaultObjectForm>Document.{DOCUMENT}.Form.{FORM}</DefaultObjectForm><Posting>Allow</Posting>"
        "<DataHistory>DontUse</DataHistory>"
        "<UpdateDataHistoryImmediatelyAfterWrite>false</UpdateDataHistoryImmediatelyAfterWrite>")
    write(root, OBJECT_MODULE, """// Пример модуля для проверки раскраски.
Процедура ПередЗаписью(Отказ, РежимЗаписи)
    Если Не ЗначениеЗаполнено(Комментарий) Тогда
        Комментарий = "Счёт" + Строка(Товары.Количество() + 1);
    КонецЕсли;
КонецПроцедуры
""")
    write(root, f"{base}/Ext/ManagerModule.bsl", """Функция ПредставлениеСчета() Экспорт
    Возврат "Счёт";
КонецФункции
""")
    write(root, f"{base}/Forms/{FORM}.xml", descriptor("Form", FORM))
    write(root, f"{base}/Forms/{FORM}/Ext/Form/Module.bsl", """&НаКлиенте
Процедура ПриОткрытии(Отказ)
КонецПроцедуры
""")
    write(root, f"{base}/Forms/{FORM}/Ext/Form.xml", f"""<Form version="2.20" xmlns:v8="v8" xmlns:cfg="cfg">
        <ChildItems><InputField name="Комментарий" id="1"><DataPath>Объект.Комментарий</DataPath></InputField></ChildItems>
        <Attributes><Attribute name="Объект" id="1"><Type><v8:Type>cfg:DocumentObject.{DOCUMENT}</v8:Type></Type>
        <MainAttribute>true</MainAttribute></Attribute></Attributes></Form>""")
    return root


@contextmanager
def serve(root=None, **env):
    """Read the given dump, or the synthetic one, with a disposable profile."""
    with TemporaryDirectory() as tmp:
        root = root or dump(Path(tmp) / "src")
        reader = subprocess.Popen(
            [sys.executable, "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py", str(root), "--port", "0"],
            stdout=subprocess.PIPE, text=True,
            env={**os.environ, "ZCODE_DATA_BASE_DIR": str(Path(tmp) / "profile"), **env})
        try:
            yield reader.stdout.readline().strip().rstrip("/")
        finally:
            reader.terminate()
            reader.wait()


def wait_for_ide(page):
    page.wait_for_function("""() => window.openReference && (active?.ready ||
        document.querySelector('#notice:not([hidden])')?.textContent === 'Выберите объект в навигаторе')""")
    page.evaluate("() => editorReady.then(() => true)")


def open_support(page):
    page.locator("#tree .row:has(.Configuration)").first.click(button="right")
    page.get_by_role("menuitem", name="Настроить поддержку…").click()


def open_module(page, path=OBJECT_MODULE):
    """Open the requested module on both a fresh and a restored page."""
    wait_for_ide(page)
    page.evaluate("path => window.openReference(path)", path)
    page.wait_for_function("path => active?.ready && active.path === path && editor.getModel() === active.model",
                           arg=path)
    page.wait_for_selector("#editor .view-line")
