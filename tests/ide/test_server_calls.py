"""Calls from the client to the server have a color of their own (#249)."""

import json
import os
import sys
import time
import unittest
from unittest.mock import patch

from playwright.sync_api import TimeoutError

from test_base_status import move
from test_module_panel import CATALOG, DOCUMENT, FORM, Browser, descriptor, expect, open_module, write

FORM_MODULE = f"Documents/{DOCUMENT}/Forms/{FORM}/Ext/Form/Module.bsl"
APPLICATION = "Ext/ManagedApplicationModule.bsl"
OBJECT = f"Documents/{DOCUMENT}/Ext/ObjectModule.bsl"
COMMAND = f"Catalogs/{CATALOG}/Commands/Печать/Ext/CommandModule.bsl"
# The properties of the common modules: where they run and whether the client may call them.
FLAGS = {
    "РаботаВызовСервера": ("Server", "ServerCall"),
    "РаботаКлиент": ("ClientManagedApplication",),
    "РаботаКлиентСервер": ("ClientManagedApplication", "Server"),
    "РаботаОбщая": ("ClientManagedApplication", "Server", "ServerCall"),
    "РаботаСервер": ("Server",),
}
# A line with "//!" names the call that must be marked. Other calls keep their color.
FORM_CODE = """&НаСервере
Перем СерверныйКеш;
&НаКлиенте
Перем КлиентскийКеш;

Процедура БезДирективы()
    Записать();
КонецПроцедуры

&НаСервере
// Пояснение между директивой и методом.
Процедура Записать(Знач Данные = Неопределено) Экспорт
    Прочитать(); РаботаВызовСервера.Метод();
КонецПроцедуры

&насерверебезконтекста
Функция Прочитать()
    Возврат 1;
КонецФункции

&AtServerNoContext
Function ReadIt()
    Return 1;
EndFunction

&НаКлиенте
Процедура НаСторонеКлиента()
КонецПроцедуры

&НаКлиенте
&После("ПриОткрытии")
Процедура ПриОткрытии(Отказ)
    Записать(); //! Записать
    А = ПРОЧИТАТЬ (); //! ПРОЧИТАТЬ
    А = ReadIt() + 1; //! ReadIt
    БезДирективы(); //! БезДирективы
    ЭтотОбъект.Записать(); //! Записать
    НаСторонеКлиента(); ОбработатьОбщее();
    // Записать();
    А = "Записать()
    |Записать() ""Записать()"" ";
    А = "текст" + Прочитать(); //! Прочитать
    Б.Записать(); Объект.Поле.РаботаВызовСервера.Метод(); Записать = 1;
    РаботаВызовСервера.Метод(А); //! Метод
    РаботаВызовСервера . Метод(А); //! Метод
    работавызовсервера.МЕТОД(А); //! МЕТОД
    РаботаКлиент.Метод(); РаботаКлиентСервер.Метод(); РаботаОбщая.Метод(); РаботаСервер.Метод();
    #Если Сервер Или ТолстыйКлиентОбычноеПриложение Или ВнешнееСоединение Тогда
        Записать();
        #Если ВебКлиент Тогда
            Записать();
        #КонецЕсли
    #ИначеЕсли ВебКлиент Тогда
        Записать(); //! Записать
    #Иначе
        Записать(); //! Записать
    #КонецЕсли
    #Если Не (Сервер Или ВнешнееСоединение) И Не ВебКлиент Тогда
        Записать(); //! Записать
    #Иначе
        Записать(); //! Записать
    #КонецЕсли
    #Если Клиент Тогда
        Записать(); //! Записать
    #Иначе
        Записать();
    #КонецЕсли
КонецПроцедуры

&НаКлиенте
Процедура СвоиИмена(РаботаВызовСервера)
    РаботаВызовСервера.Метод();
КонецПроцедуры

&НаКлиенте
Процедура СвояПеременная()
    РаботаВызовСервера = Новый Структура;
    РаботаВызовСервера.Метод();
КонецПроцедуры

&НаКлиентеНаСервереБезКонтекста
Процедура ОбработатьОбщее()
    Прочитать();
    РаботаВызовСервера.Метод(); //! Метод
КонецПроцедуры
"""
MARKS = """() => {
  const model = editor.getModel();
  return model?.getAllDecorations().filter(d => d.options.inlineClassName === "serverCall")
    .map(d => d.range.startLineNumber + " " + model.getValueInRange(d.range)).sort((a, b) => parseInt(a) - parseInt(b));
}"""


def expected(code):
    return [f"{line} {text.partition('//! ')[2]}" for line, text in enumerate(code.splitlines(), 1) if "//! " in text]


class ServerCalls(Browser):
    def setUp(self):
        super().setUp()
        main = (self.root / "Configuration.xml").read_text("utf-8-sig")
        write(self.root, "Configuration.xml", main.replace(
            "<CommonAttribute>", "".join(f"<CommonModule>{name}</CommonModule>" for name in FLAGS) + "<CommonAttribute>", 1))
        for name, flags in FLAGS.items():
            self.flags(name, flags)
            write(self.root, f"CommonModules/{name}/Ext/Module.bsl", "Процедура Метод(А = 0) Экспорт\nКонецПроцедуры\n")
        write(self.root, FORM_MODULE, FORM_CODE)

    def flags(self, name, flags):
        """Another program writes a copy and gives it the name of the file."""
        text = descriptor("CommonModule", name, "", "".join(
            f"<{flag}>{str(flag in flags).lower()}</{flag}>"
            for flag in ("Global", "ClientManagedApplication", "Server", "ExternalConnection",
                         "ClientOrdinaryApplication", "ServerCall")))
        write(self.folder, "stage.xml", text)
        target = self.root / f"CommonModules/{name}.xml"
        target.parent.mkdir(parents=True, exist_ok=True)
        move(self.folder / "stage.xml", target)

    def marked(self, page, calls):
        try:
            page.wait_for_function(f"calls => JSON.stringify(({MARKS})()) === JSON.stringify(calls)", arg=calls, timeout=8000)
        except TimeoutError:
            self.assertEqual(page.evaluate(MARKS), calls)

    def color(self, page, value):
        page.wait_for_function("""color => {
            const names = [...document.querySelectorAll("#editor .serverCall")];
            return names.length && names.every(el => getComputedStyle(el).color === color);
        }""", arg=value)

    def settings(self, page):
        page.click("#ideSettings")
        page.click('[data-section="editor"]')

    def apply(self, page):
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()

    def test_calls_of_a_form(self):
        with self.session() as page:
            asked = []
            page.on("request", lambda request: asked.append(request.url) if "/api/common-modules" in request.url else None)
            open_module(page, FORM_MODULE)
            calls = expected(FORM_CODE)
            self.marked(page, calls)
            # Typing asks for nothing: one request has brought the properties of all the called modules.
            page.evaluate("""() => {
                const line = editor.getModel().getLinesContent().indexOf("Процедура НаСторонеКлиента()") + 1;
                editor.setPosition({lineNumber: line + 1, column: 1});
                editor.focus();
            }""")
            page.keyboard.type("Записать();")
            line = page.evaluate("editor.getPosition().lineNumber")
            self.marked(page, sorted([*calls, f"{line} Записать"], key=lambda item: int(item.split()[0])))
            self.assertEqual(len(asked), 1)
            # The method moves to the client together with its directive.
            page.evaluate("""() => {
                const model = editor.getModel();
                const line = model.getLinesContent().findIndex(text => text.startsWith("&насерверебезконтекста")) + 1;
                editor.executeEdits("test", [{range: new monaco.Range(line, 1, line, model.getLineMaxColumn(line)), text: "&НаКлиенте"}]);
            }""")
            page.wait_for_function(f"() => !({MARKS})().some(call => /прочитать/i.test(call))")

    def test_other_modules(self):
        client = """Процедура Проба() Экспорт
    РаботаВызовСервера.Метод(); //! Метод
    Проба(); РаботаКлиент.Метод();
    #Если Сервер Тогда
        РаботаВызовСервера.Метод();
    #КонецЕсли
КонецПроцедуры
"""
        command = """&НаКлиенте
Процедура ОбработкаКоманды(Параметр, Параметры)
    Печать(); //! Печать
    РаботаВызовСервера.Метод(); //! Метод
КонецПроцедуры

&НаСервере
Процедура Печать()
    РаботаВызовСервера.Метод();
КонецПроцедуры
"""
        catalog = f"Catalogs/{CATALOG}.xml"
        text = (self.root / catalog).read_text("utf-8-sig")
        write(self.root, catalog, text.replace("<ChildObjects>", '<ChildObjects><Command uuid="'
              '11111111-2222-3333-4444-555555555555"><Properties><Name>Печать</Name></Properties></Command>', 1))
        modules = (
            ("CommonModules/РаботаКлиент/Ext/Module.bsl", client, True),
            ("CommonModules/РаботаКлиентСервер/Ext/Module.bsl", client, True),
            (COMMAND, command, True), (APPLICATION, client, True),
            ("CommonModules/РаботаСервер/Ext/Module.bsl", client, False), (OBJECT, FORM_CODE, False))
        for path, code, _ in modules:
            write(self.root, path, code)
        with self.session() as page:
            for path, code, calls in modules:
                with self.subTest(path):
                    open_module(page, path)
                    if not calls:
                        # Give delayed marks a chance to appear before checking their absence.
                        page.wait_for_timeout(500)
                    self.marked(page, expected(code) if calls else [])

    def test_extension(self):
        addon = self.folder / "addon"
        write(addon, "Configuration.xml", descriptor(
            "Configuration", "Дополнение", "<CommonModule>ДопКлиент</CommonModule><CommonModule>ДопВызовСервера</CommonModule>",
            "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
        for name, flags in (("ДопКлиент", "<ClientManagedApplication>true</ClientManagedApplication>"),
                            ("ДопВызовСервера", "<Server>true</Server><ServerCall>true</ServerCall>")):
            write(addon, f"CommonModules/{name}.xml", descriptor("CommonModule", name, "", flags))
        code = """Процедура Проба()
    РаботаВызовСервера.Метод(); //! Метод
    ДопВызовСервера.Метод(); //! Метод
    РаботаКлиент.Метод();
КонецПроцедуры
"""
        modules = "CommonModules/ДопКлиент/Ext/Module.bsl", APPLICATION
        for path in modules:
            write(addon, path, code)
        with self.session() as page:
            page.evaluate("""async path => {
                await projects.post({op: "project", path, kind: "extension", label: "Дополнение", owner: "main"});
                $("wsRefresh").click();
            }""", str(addon))
            key = page.wait_for_function("projects.nodes.find(node => node.project.label === 'Дополнение')?.workspaceId")
            for path in modules:
                open_module(page, f"@{key.json_value()}/{path}")
                self.marked(page, expected(code))

    def outside(self, native):
        with patch.dict(os.environ, {} if native else {"PATH": "", "ONEC_NODE": ""}), self.session() as page:
            deadline = time.monotonic() + 20
            while page.evaluate("fetch('/api/source-changes').then(r => r.json()).then(r => r.polling || r.cacheRunning)") == native:
                self.assertLess(time.monotonic(), deadline, "The source watcher is not ready")
                page.wait_for_timeout(50)
            open_module(page, FORM_MODULE)
            calls = expected(FORM_CODE)
            self.marked(page, calls)
            own = [call for call in calls if "метод" not in call.lower()]
            for flags, seen in (("Server",), own), (FLAGS["РаботаВызовСервера"], calls):
                self.flags("РаботаВызовСервера", flags)
                self.marked(page, seen)
            code = FORM_CODE.replace("&НаКлиенте\n&После", "&НаСервере\n&После")
            write(self.root, FORM_MODULE, code)
            self.marked(page, expected(code)[-1:])

    def test_changes_on_the_disk(self):
        self.outside(True)

    @unittest.skipIf(sys.platform == "win32", "Windows always has a watcher")
    def test_changes_on_the_disk_without_a_watcher(self):
        self.outside(False)

    def test_color_and_switch(self):
        with self.session() as page:
            open_module(page, FORM_MODULE)
            page.evaluate("editor.revealLine(35)")
            self.color(page, "rgb(209, 0, 159)")
            page.emulate_media(color_scheme="dark")
            self.color(page, "rgb(181, 240, 60)")
            page.emulate_media(color_scheme="light")
            self.settings(page)
            field = page.locator('[data-editor-color="serverCalls"]')
            expect(field).to_have_value("#d1009f")
            field.fill("#0050ff")
            page.select_option("#wsEditorPalette", "dark")
            field.fill("#ffee00")
            self.apply(page)
            self.color(page, "rgb(0, 80, 255)")
            # IDE 1.0.20 and older refuse the whole file for an unknown key.
            self.assertNotIn("serverCalls", json.dumps(page.request.get(page.url + "api/ide-settings").json()))
            page.reload()
            open_module(page, FORM_MODULE)
            page.evaluate("editor.revealLine(35)")
            self.color(page, "rgb(0, 80, 255)")
            page.emulate_media(color_scheme="dark")
            self.color(page, "rgb(255, 238, 0)")
            page.emulate_media(color_scheme="light")
            self.settings(page)
            page.uncheck("#wsServerCalls")
            self.apply(page)
            self.marked(page, [])
        with self.session() as page:
            open_module(page, FORM_MODULE)
            page.wait_for_timeout(500)
            self.marked(page, [])
            self.settings(page)
            expect(page.locator("#wsServerCalls")).not_to_be_checked()
            page.click("#resetEditorSettings")
            expect(page.locator("#wsServerCalls")).to_be_checked()
            self.apply(page)
            self.marked(page, expected(FORM_CODE))
            page.evaluate("editor.revealLine(35)")
            self.color(page, "rgb(209, 0, 159)")

    def test_file_of_settings(self):
        def choose(content):
            page.set_input_files("#settingsFile", dict(name="settings.json", mimeType="application/json",
                                                       buffer=json.dumps(content).encode()))

        with self.session() as page:
            url = page.url.rstrip("/")
            for wrong in (None, [], {"off": False}, {"off": 1}, {"light": "red"}, {"blue": "#000000"}):
                answer = page.request.post(url + "/api/server-calls", data={"serverCalls": wrong},
                                           headers={"Origin": url, "X-1C-Editor": "1"})
                self.assertEqual((answer.status, answer.json()["error"]), (400, "Проверьте цвет вызовов сервера"), wrong)
            open_module(page, FORM_MODULE)
            self.settings(page)
            page.locator('[data-editor-color="serverCalls"]').fill("#0050ff")
            page.click('[data-section="transfer"]')
            page.evaluate("window.showSaveFilePicker = undefined")
            with page.expect_download() as download:
                page.click("#settingsExport")
            with open(download.value.path(), encoding="utf8") as file:
                data = json.load(file)
            self.assertEqual(data["serverCalls"], {"light": "#0050ff"})
            choose(dict(data, serverCalls={"light": 5}))
            expect(page.locator("#wsError")).to_contain_text("неверно указан цвет вызовов сервера")
            # A file of an older version says nothing about this color.
            del data["serverCalls"]
            choose(data)
            expect(page.locator("#settingsResult")).to_contain_text("Настройки загружены")
            self.apply(page)
            page.evaluate("editor.revealLine(35)")
            self.color(page, "rgb(0, 80, 255)")
        # A damaged file means the default color, not a failure of the page.
        file = next(self.folder.glob("**/serverCalls.json"))
        for text in ("", "[]", '{"serverCalls": {"light": "\\"><script>"}}'):
            file.write_text(text, "utf8")
            with self.subTest(text), self.session() as page:
                self.assertEqual(page.evaluate("serverCalls.settings()"), {})

    def test_long_module(self):
        method = """&НаКлиенте
Процедура Клиентская{0}(Команда)
    Если Готово{0} Тогда // Проверка
        Значение = Прочитать{0}(Команда, "Строка");
        РаботаВызовСервера.Метод(Значение);
        Элементы.Поле.Видимость = (Значение > 0);
    КонецЕсли;
КонецПроцедуры

&НаСервере
Функция Прочитать{0}(Команда, Имя)
    Возврат РеквизитФормыВЗначение("Объект").Количество() + Число(Имя);
КонецФункции

"""
        count = 20000 // method.count("\n") + 1
        write(self.root, FORM_MODULE, "".join(method.format(n) for n in range(count)))
        with self.session() as page:
            open_module(page, FORM_MODULE)
            page.wait_for_function(f"count => ({MARKS})().length === count", arg=count * 2)
            times = page.evaluate("""async () => {
                const middle = list => list.sort((a, b) => a - b)[list.length >> 1];
                const time = run => { const from = performance.now(); run(); return performance.now() - from; };
                const result = {lines: editor.getModel().getLineCount()};
                editor.setPosition({lineNumber: 10001, column: 1});
                editor.revealLineInCenter(10001);
                const pause = () => new Promise(ok => setTimeout(ok, 30));
                // The first pass only warms the page up.
                for (const mode of ["warm", "off", "on"]) {
                    await serverCalls.save(mode === "off" ? {off: true} : {});
                    const typing = [], outline = [], paint = [];
                    for (let i = 0; i < 15; i++) {
                        await pause();
                        typing.push(time(() => { editor.trigger("keyboard", "type", {text: " "}); editor.render(true); }));
                        outline.push(time(() => bslOutline(editor.getModel())));
                        paint.push(time(() => serverCalls.paint()));
                    }
                    result[mode] = {key: middle(typing), outline: middle(outline), paint: middle(paint)};
                }
                return result;
            }""")
            print("Server calls, ms:", json.dumps(times), flush=True)
            self.assertGreaterEqual(times["lines"], 20000)
            # It runs once after a pause in typing. The usual time is several times less.
            self.assertLess(times["on"]["paint"], 400)


if __name__ == "__main__":
    unittest.main()
