"""End-to-end navigation using installed 1C help and a disposable module."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from check_forms import expect, name, project, reader, sync_playwright
from platform1c import installed


def check_global_properties(page):
    # Derive the expected types from article links independently of the contents index.
    checked = page.evaluate("""async () => {
      const version = projects.versions[0];
      const index = syntaxHelpIndex.build(await projects.post({version}, "syntax-help"));
      const checked = {};
      for (const prop of index.items) {
        if (prop.page !== "global" || prop.parent?.title !== "Свойства") continue;
        const {html} = await projects.post({version, page:prop.id}, "syntax-help");
        const declaration = html.split("Тип:")[1]?.split("<br")[0] || "";
        const links = new DOMParser().parseFromString(declaration, "text/html").querySelectorAll("a[data-page]");
        for (const link of links) {
          const type = index.items[Number(link.dataset.page)];
          if (type.page !== "type") continue;
          for (const group of type.children) {
            if (!["Свойства", "Методы"].includes(group.title)) continue;
            for (const member of group.children) {
              for (const key of prop.keys) {
                const help = await syntaxHelp.definition(member.title, key, "");
                if (!help || !syntaxHelpIndex.hasOwner(index, member, key))
                  throw Error(prop.title + " / " + type.title + "." + member.title);
              }
              checked[prop.title] = (checked[prop.title] || 0) + 1;
            }
          }
        }
      }
      return checked;
    }""")
    assert {"ФоновыеЗадания", "Метаданные", "ПользователиИнформационнойБазы"} <= checked.keys(), checked
    print("OK global properties", len(checked), "members", sum(checked.values()))


def check(page, root):
    fixtures = project(root)
    variable = name()
    code = f"""{variable} = Новый ТаблицаЗначений;
{variable}.Добавить();
Сообщить();
Процедура Сообщить()
КонецПроцедуры
// ТаблицаЗначений
{variable} = Новый Массив;
{variable}.Добавить(1);
"""
    errors = []
    page.on("pageerror", lambda e: errors.append(e.stack))
    page.set_default_timeout(10000)
    with reader(root) as url:
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.evaluate("async p=>show(await resolveFileNode(p),'bsl')",
                      f"Documents/{fixtures['doc']}/Ext/ObjectModule.bsl")
        page.evaluate("code=>{editor.setValue(code);editor.focus();jumpLine(1)}", code)
        check_global_properties(page)
        dialog = page.locator("#syntaxDialog")
        query = page.locator("#syntaxQuery")
        article = page.locator("#syntaxArticle")
        link = page.locator("#editor .goto-definition-link")

        def point(line, column):
            x, y = page.evaluate("""([lineNumber,column])=>{
              const p=editor.getScrolledVisiblePosition({lineNumber,column});
              const r=editor.getDomNode().getBoundingClientRect();
              return [r.left+p.left+2,r.top+p.top+p.height/2];
            }""", [line, column])
            page.mouse.move(x, y)
            return x, y

        def follow(line, column, word):
            page.keyboard.down("Control")
            xy = point(line, column)
            expect(link).to_have_text(word)
            expect(dialog).to_be_hidden()
            page.mouse.click(*xy)
            page.keyboard.up("Control")

        results = page.locator("#syntaxResults")
        tree = results.get_by_role("treeitem")

        def item(title):
            return results.get_by_role("treeitem", name=title, exact=True)

        page.click("#syntaxButton")
        expect(tree.first).to_have_text("Общее описание встроенного языка")
        expressions = item("Выражения языка")
        expect(tree.nth(1)).to_have_text("Выражения языка")
        expect(expressions).to_have_attribute("aria-level", "2")
        if expressions.get_attribute("aria-expanded") == "false":
            expressions.locator(".syntaxToggle").click()
        operations = item("Арифметические операции")
        expect(operations).to_have_attribute("aria-level", "3")
        operations.click()
        expect(article).to_contain_text("сложение")
        operations.press("ArrowLeft")
        expect(expressions).to_be_focused()
        expressions.press("ArrowLeft")
        expect(operations).to_have_count(0)
        expressions.press("ArrowRight")
        expect(operations).to_be_visible()
        item("Примитивные типы").locator(".syntaxToggle").click()
        expect(item("Число")).to_be_visible()
        expect(operations).to_be_visible()
        expressions.dblclick()
        expect(operations).to_have_count(0)
        expect(item("Число")).to_be_visible()
        page.keyboard.press("Escape")

        follow(1, len(variable) + 12, "ТаблицаЗначений")
        expect(query).to_have_value("ТаблицаЗначений")
        expect(article).to_contain_text("ValueTable")
        expect(item("Универсальные коллекции значений")).to_have_attribute("aria-expanded", "true")
        expect(item("ТаблицаЗначений")).to_have_attribute("aria-selected", "true")
        article.get_by_text("Добавить (Add)", exact=True).first.click()
        expect(article).to_contain_text("СтрокаТаблицыЗначений")
        expect(article).to_contain_text("Синтаксис")
        expect(results.locator('[aria-selected=true]')).to_have_text("Добавить")
        expect(results.locator('[aria-selected=true]')).to_be_in_viewport()
        page.keyboard.press("Escape")
        follow(2, len(variable) + 4, "Добавить")
        expect(article).to_contain_text("ValueTable.Add")
        page.keyboard.press("Escape")
        follow(3, 4, "Сообщить")
        page.wait_for_function("editor.getPosition().lineNumber===4")
        expect(dialog).to_be_hidden()
        follow(7, len(variable) + 12, "Массив")
        expect(article.locator("h1")).to_contain_text("Массив (Array)")
        page.keyboard.press("Escape")
        follow(8, len(variable) + 4, "Добавить")
        expect(article).to_contain_text("Array.Add")
        page.keyboard.press("Escape")
        assert page.evaluate("""bslContext.definition(editor.getModel(),
            {lineNumber:6, column:7}, {isCancellationRequested:false})""") == []
        page.mouse.click(*point(1, len(variable)+12), button="right")
        # Monaco ignores mouse-up events immediately after opening the menu.
        page.get_by_text("Найти в Синтакс-помощнике", exact=True).last.click(delay=320)
        expect(query).to_have_value("ТаблицаЗначений")
        section = page.locator("#syntaxSection")
        section.select_option(label="Глобальный контекст")
        expect(results).to_contain_text("Ничего не найдено")
        section.select_option(label="Универсальные коллекции значений")
        query.fill("valuetable.add")
        expect(article).to_contain_text("ValueTable.Add")
        expect(item("Методы")).to_have_attribute("aria-expanded", "true")
        query.fill("")
        expect(results.locator('[aria-selected=true]')).to_have_text("Добавить")
        expect(item("Вставить")).to_be_visible()
        query.fill("НесуществующееИмя" + name())
        expect(results).to_contain_text("Ничего не найдено")
        expect(article).not_to_contain_text("ValueTable.Add")
        page.keyboard.press("Escape")
        page.click("#syntaxButton")
        expect(results).to_contain_text("Глобальный контекст")
        query.fill("Добавить")
        expect(article).to_contain_text("Уточните тип")
        expect(results.get_by_text("Показать ещё")).to_be_visible()
        count = tree.count()
        results.get_by_text("Показать ещё").click()
        assert tree.count() > count
        query.fill("Универсальные коллекции")
        expect(results).to_contain_text("Универсальные коллекции значений")
        query.fill("ValueTable")
        for version, folder in installed().items():
            if (folder / "shcntx_ru.hbk").exists():
                with page.expect_response(lambda r: r.url.endswith("/api/syntax-help")
                                          and r.request.post_data_json.get("version") == version
                                          and "page" in r.request.post_data_json):
                    page.select_option("#syntaxVersion", version)
                expect(article).to_contain_text("ТаблицаЗначений (ValueTable)")
                print("OK", version)
        page.keyboard.press("Escape")
        page.evaluate("editor.setSelection(new monaco.Range(2,1,2,4));editor.focus()")
        page.keyboard.press("Control+F1")
        expect(query).to_have_value(variable[:3])
        page.keyboard.press("Escape")
        page.evaluate("syntaxHelp.open('ValueTable', '0.0.0.0')")
        expect(article).to_contain_text("0.0.0.0")
        expect(article).not_to_contain_text("ТаблицаЗначений")
        page.keyboard.press("Escape")
        assert page.evaluate("editor.getModel().getValue(1)") == code
        assert not errors, errors
        page.close()


if __name__ == "__main__":
    os.environ["ONEC_NO_LSP"] = "1"
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        check(browser.new_page(viewport={"width": 1450, "height": 940}), Path(tmp) / "test")
        browser.close()
