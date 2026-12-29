"""Variable completion in unsaved modules of a disposable project."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from check_forms import descriptor, expect, name, project, reader, sync_playwright, write
from clean_dump import launch


def check(browser, root, offline):
    prefixes = [first + uuid4().hex[:4] for first in ("М", "Item", "П", "Sum")]
    common = [prefix + "A" for prefix in prefixes]
    data = project(root, extra="".join(f"<CommonModule>{key}</CommonModule>" for key in common))
    for key in common:
        write(root, f"CommonModules/{key}.xml", descriptor("CommonModule", key))
        write(root, f"CommonModules/{key}/Ext/Module.bsl", "//")
    os.environ["ONEC_NO_LSP"] = "1" if offline else ""
    with reader(root) as url:
        page = browser.new_page(viewport={"width": 1480, "height": 940})
        page.route("**/api/save", lambda route: route.abort())
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("async p=>show(await resolveFileNode(p),'bsl')", f"Documents/{data['doc']}/Ext/ObjectModule.bsl")
        expect(page.locator("#bslStatus")).to_have_attribute("data-state", "missing" if offline else "ready", timeout=30000)
        rows = page.locator(".suggest-widget.visible .monaco-list-row")

        def choose(code, prefix, expected):
            page.evaluate("""s=>{
                editor.setValue(s);
                editor.setPosition(editor.getModel().getPositionAt(editor.getModel().getValueLength()));
                editor.focus();
            }""", code)
            page.keyboard.insert_text(prefix)
            expect(rows.first).to_contain_text(expected)
            page.keyboard.press("Enter")
            assert page.evaluate("editor.getValue().split(/\\r?\\n/).at(-1)") == expected

        implicit, explicit, param, counter = [prefix + "Z" + name() for prefix in prefixes]
        implicit = implicit.lower()
        header = f"Процедура {name()}(\n    Знач {param}, {name()} = 0)\n"
        choose(header + "КонецПроцедуры\n" + implicit + " = 1;\n", prefixes[0], implicit)
        choose(header + f"Перем {implicit};\n", prefixes[0], implicit)
        choose(f"Var {name()}, // ...\n {explicit} Export;\n" + header, prefixes[1].lower(), explicit)
        choose(header, prefixes[2], param)
        choose(header + f"Для Каждого {counter} Из {param} Цикл\n", prefixes[3], counter)
        duplicate = common[0]
        code = (header + f"{implicit} = 1;\nКонецПроцедуры\nПроцедура {name()}()\n"
                f"// {param} = 1;\nТекст = \"строка\n|{counter} = 2;\";\n"
                f"Перем {duplicate};\n{duplicate.lower()} = 2;\n")
        values = page.evaluate("""async ([code,future])=>{
            editor.setValue(code + '\\n' + future + ' = 0;');
            const m = editor.getModel();
            const pos = {lineNumber:code.split('\\n').length,column:1};
            const items = await bslContext.complete(m,pos,{}, {isCancellationRequested:false});
            return items.suggestions.filter(s=>s.kind===monaco.languages.CompletionItemKind.Variable)
                .map(s=>s.label);
        }""", [code, explicit])
        assert values.count(duplicate) == 1 and not set(values) & {implicit, param, counter, explicit}, values
        # Watch completion reads the form binding and the unsaved object module without a debug session.
        method = name()
        page.evaluate("""async ([path,method])=>{
            editor.setValue("Функция " + method + "() Экспорт\\nВозврат 1;\\nКонецФункции");
            await show(await resolveFileNode(path), "bsl");
        }""", [data["path"] + "/Ext/Form/Module.bsl", method])
        page.click("#dbgMenuButton")
        page.click("#dbgShowWatch")
        page.locator("#dbgExpression .monaco-editor").click()
        page.keyboard.insert_text(data["main"])
        page.keyboard.press(".")
        for label in (data["attr"], method):
            expect(rows.filter(has_text=label).first).to_be_visible()
        page.keyboard.press("Escape")
        page.keyboard.press("Backspace")
        page.click("#dbgWatch button")
        page.locator("#dbgWatchPanel [data-dbg-name]").click(button="right")
        page.locator("#wsMenu").get_by_role("menuitem", name="Изменить выражение…").click()
        page.wait_for_selector("#dbgEditExpression .monaco-editor.focused")
        page.keyboard.press("End")
        page.keyboard.press(".")
        for label in (data["attr"], method):
            expect(rows.filter(has_text=label).first).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator("#wsDialog")).to_be_visible()
        page.click("#wsCancel")
        expect(page.locator("#dbgWatchPanel [data-dbg-name]")).to_have_text(data["main"])
        page.close()
        print("Variable priority, scope, case and insertion OK", "offline" if offline else "online")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = launch(pw)
        for mode in (True, False):
            check(browser, Path(tmp) / str(mode) / "src", mode)
        browser.close()
