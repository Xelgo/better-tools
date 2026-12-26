"""Exercise Monaco definition links in Edge without saving the test drafts."""
import sys

sys.path.insert(0, ".tools")
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch, open_module, serve


def check(page, url):
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda error: errors.append(error.stack))
    page.route("**/api/save", lambda route: route.abort())
    page.goto(url)
    open_module(page)
    if "--lsp" in sys.argv:
        page.wait_for_selector('#bslStatus[data-state="ready"]', timeout=120000)
    code = """проверитьПереход();
Процедура ПроверитьПереход()
    ОбщегоНазначения.СообщитьПользователю("Test");
    Справочники.Валюты.КодыВалют();
    // ПроверитьПереход();
    Текст = "ПроверитьПереход()";
    Другой.ПроверитьПереход();
    Справочники.Валюты.ЭтоЦифра();
    ЗаполнениеДокументов.Заполнить(ЭтотОбъект, ДанныеЗаполнения);
КонецПроцедуры
Процедура Сверить(Знач ОбщегоНазначения)
    ОбщегоНазначения.СообщитьПользователю("Пример");
КонецПроцедуры
"""
    source = page.evaluate("""text => {
        editor.focus();
        editor.executeEdits('example', [{range: new monaco.Range(1,1,1,1), text}]);
        jumpLine(1);
        return active.path;
    }""", code)
    link = page.locator("#editor .view-line .goto-definition-link")

    def point(line, column):
        x, y = page.evaluate("""([lineNumber,column]) => {
            const p = editor.getScrolledVisiblePosition({lineNumber,column});
            const box = editor.getDomNode().getBoundingClientRect();
            return [box.left + p.left + 2, box.top + p.top + p.height / 2];
        }""", [line, column])
        page.mouse.move(x, y)
        return x, y

    def follow(line, column, name):
        count = page.evaluate("tabs.length")
        page.keyboard.down("ControlOrMeta")
        x, y = point(line, column)
        expect(link).to_have_text(name)
        assert page.evaluate("tabs.length") == count
        page.mouse.click(x, y)
        page.keyboard.up("ControlOrMeta")

    def landed(name):
        page.wait_for_function("""name => {
            const p = editor.getPosition(), m = editor.getModel();
            return m && m.getWordAtPosition(p)?.word === name &&
                /^(Функция|Процедура) /.test(m.getLineContent(p.lineNumber));
        }""", arg=name)
        print(name, page.evaluate("editor.getPosition().lineNumber"))

    def back():
        page.evaluate("path => activate(tabs.find(t => t.path === path))", source)
        assert page.evaluate("code => active.dirty && editor.getModel().getValue(1).startsWith(code)", code)

    x, y = point(1, 5)
    page.mouse.click(x, y)
    assert page.evaluate("editor.getPosition().lineNumber") == 1
    page.keyboard.down("ControlOrMeta")
    expect(link).to_have_text("проверитьПереход")
    expect(link).to_have_css("cursor", "pointer")
    expect(link).to_have_css("text-decoration-line", "underline")
    page.keyboard.up("ControlOrMeta")
    expect(link).to_have_count(0)
    follow(1, 5, "проверитьПереход")
    landed("ПроверитьПереход")
    assert page.evaluate("""async () => {
        const result = await bslContext.complete(editor.getModel(),
            {lineNumber:3,column:25}, {}, {isCancellationRequested:false});
        return result.suggestions.some(s => s.label === "СообщитьПользователю");
    }""")
    for line, column in [(5, 11), (6, 17), (7, 15), (8, 26)]:
        assert page.evaluate("""([lineNumber,column]) => bslContext.definition(
            editor.getModel(), {lineNumber,column}, {isCancellationRequested:false}
        )""", [line, column]) == []
    page.evaluate("jumpLine(3, 25)")
    page.keyboard.press("F12")
    landed("СообщитьПользователю")
    assert page.evaluate("active.path") == "CommonModules/ОбщегоНазначения/Ext/Module.bsl"
    line = page.evaluate("editor.getPosition().lineNumber")
    page.evaluate(r"""() => editor.executeEdits('change', [{
        range: new monaco.Range(1,1,1,1), text: '// draft\n'
    }])""")
    back()
    follow(3, 25, "СообщитьПользователю")
    landed("СообщитьПользователю")
    assert page.evaluate("active.dirty && editor.getPosition().lineNumber") == line + 1
    back()
    page.emulate_media(color_scheme="dark")
    follow(9, 29, "Заполнить")
    landed("Заполнить")
    assert page.evaluate("active.path") == "CommonModules/ЗаполнениеДокументов/Ext/Module.bsl"
    page.evaluate("""() => {
        const m = editor.getModel();
        const match = m.findNextMatch('ОбщегоНазначения.ТекущаяДатаПользователя(',
            editor.getPosition(), false, false, null, false);
        editor.setPosition({lineNumber:match.range.startLineNumber, column:match.range.endColumn-2});
    }""")
    page.keyboard.press("F12")
    landed("ТекущаяДатаПользователя")
    assert page.evaluate("active.dirty")
    back()
    page.evaluate("jumpLine(9, 29)")
    page.keyboard.press("F12")
    landed("Заполнить")
    back()
    follow(4, 26, "КодыВалют")
    landed("КодыВалют")
    assert page.evaluate("active.path") == "Catalogs/Валюты/Ext/ManagerModule.bsl"
    back()
    page.evaluate("jumpLine(12, 7)")
    page.keyboard.press("F12")
    landed("ОбщегоНазначения")
    assert page.evaluate("editor.getPosition().column") == code.splitlines()[10].index("ОбщегоНазначения") + 1
    assert not errors, errors
    print("BSL definition links OK")


if __name__ == "__main__":
    lsp = "--lsp" in sys.argv
    root = next((arg for arg in sys.argv[1:] if arg != "--lsp"), None)
    with serve(root, **({} if lsp else {"ONEC_NO_LSP": "1"})) as url, sync_playwright() as pw:
        browser = launch(pw, headless=True)
        check(browser.new_page(viewport={"width": 1550, "height": 970}), url)
        browser.close()
