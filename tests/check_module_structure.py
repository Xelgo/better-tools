"""Exercise the module panel in Edge with an unsaved draft."""
import sys

sys.path.insert(0, ".tools")
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch, open_module, serve


draft = """#Область Данные
Перем Курс Экспорт, Валюта, // комментарий
    ДатаКурса;
#Область Расчёт
Асинх Процедура Обновить()
    Перем Сумма;
КонецПроцедуры
#КонецОбласти
#КонецОбласти
#Region Данные
Function ReadRate()
    Var LocalRate;
EndFunction
#EndRegion
// Перем Пропустить;
Текст = "ВЫБРАТЬ
|Перем Пропустить;";
"""


def check(page, url):
    errors = []
    page.on("pageerror", lambda exc: errors.append(exc.stack))
    page.route("**/api/save", lambda route: route.abort())
    page.goto(url)
    open_module(page)
    page.evaluate("text => editor.setValue(text)", draft)
    panel = page.locator("#palette")
    variables = panel.locator(".variable")
    expect(variables).to_have_count(5)
    expect(page.locator("#methods")).not_to_contain_text("Курс")
    for theme in ("light", "dark"):
        page.emulate_media(color_scheme=theme)
        page.wait_for_function("dark => document.body.classList.contains('dark') === dark", arg=theme == "dark")
        colors = {panel.locator("." + kind).first.evaluate("el => getComputedStyle(el).color")
                  for kind in ("procedure", "function", "variable")}
        assert len(colors) == 3
        page.locator("#inspector").screenshot(path=f".tools/module-{theme}.png")

    panel.get_by_text("Валюта", exact=True).click()
    assert page.evaluate("editor.getPosition()") == {"lineNumber": 2, "column": 21}
    panel.get_by_role("button", name="Свернуть Расчёт", exact=True).press("Enter")
    expect(panel.get_by_text("Сумма", exact=True)).to_be_hidden()
    panel.get_by_role("button", name="Свернуть Данные", exact=True).first.click()
    expect(panel.get_by_text("Курс", exact=True)).to_be_hidden()
    expect(panel.get_by_text("LocalRate", exact=True)).to_be_visible()
    page.fill("#filterProps", "сумма")
    expect(panel.get_by_text("Сумма", exact=True)).to_be_visible()
    expect(panel.get_by_text("Обновить", exact=True)).to_be_visible()
    expect(panel.get_by_text("ReadRate", exact=True)).to_be_hidden()
    page.fill("#filterProps", "")
    page.click("#sortProps")
    page.evaluate("() => editor.setValue('// сдвиг\\n' + editor.getValue())")
    expect(panel.locator(".region small").first).to_have_text("2")
    page.keyboard.press("F4")
    page.keyboard.press("F4")
    page.locator("#objectTabs").get_by_text("Модуль менеджера", exact=True).click()
    expect(page.locator("#subject")).to_contain_text("Модуль менеджера")
    page.locator("#objectTabs").get_by_text("Модуль объекта", exact=True).click()
    expect(panel.get_by_text("LocalRate", exact=True)).to_be_visible()
    expect(panel.get_by_text("Курс", exact=True)).to_be_hidden()
    panel.get_by_role("button", name="Развернуть Данные", exact=True).click()
    expect(panel.get_by_text("Курс", exact=True)).to_be_visible()
    expect(panel.get_by_text("Обновить", exact=True)).to_be_hidden()
    page.click("#foldMethods")
    expect(panel.locator(".method:visible")).to_have_count(2)
    page.click("#foldMethods")
    expect(panel.locator(".method:visible")).to_have_count(10)
    panel.get_by_text("Сумма", exact=True).click()
    assert page.evaluate("editor.getPosition()") == {"lineNumber": 7, "column": 11}
    for _ in range(2):
        panel.get_by_role("button", name="Свернуть Данные", exact=True).first.click()
    expect(page.locator("#foldMethods")).to_have_attribute("title", "Развернуть все группы")
    page.click("#foldMethods")
    expect(panel.locator(".method:visible")).to_have_count(10)
    page.evaluate("text => editor.setValue(text)", "Перем А; Перем Б;\nПерем\n  Имя;")
    expect(variables).to_have_count(3)
    expect(page.locator("#foldMethods")).to_be_hidden()
    expect(page.locator("#methods")).to_be_hidden()
    panel.get_by_text("Б", exact=True).click()
    assert page.evaluate("editor.getPosition()") == {"lineNumber": 1, "column": 16}
    page.evaluate("text => editor.setValue(text)", draft.replace("КонецПроцедуры", ""))
    expect(variables).to_have_count(5)
    panel.get_by_role("button", name="Свернуть Обновить", exact=True).click()
    expect(panel.get_by_text("ReadRate", exact=True)).to_be_visible()
    assert not errors, errors


if __name__ == "__main__":
    with serve(sys.argv[1] if len(sys.argv) > 1 else None) as url, sync_playwright() as pw:
        browser = launch(pw, headless=True)
        check(browser.new_page(viewport={"width": 1500, "height": 920}), url)
        browser.close()
        print("Module structure OK")
