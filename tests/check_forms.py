"""Managed form acceptance on disposable metadata with fresh names on every run."""
from pathlib import Path
from tempfile import TemporaryDirectory
from form_fixture import basis_project, descriptor, name, project, write
from check_metadata_scenarios import reader, sync_playwright, expect

__all__ = ["basis_project", "descriptor", "name", "project", "write", "open_document", "inspect",
           "reader", "sync_playwright", "expect"]


def open_document(page, data):
    """Open the two tabs used by the document and form scenarios."""
    from clean_dump import open_module
    open_module(page, f"Documents/{data['doc']}/Ext/ObjectModule.bsl")
    page.evaluate("""async path => {
        await show(await resolveFileNode(path), "form", true);
    }""", data["path"] + ".xml")


def inspect(page, url, data):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(20000)
    page.goto(url)
    open_document(page, data)
    page.locator("#tabs .tab").filter(has_text=data["form"]).click()
    left, right = page.locator("#outline"), page.locator("#formData")
    expect(right).to_contain_text("ДокументОбъект." + data["doc"])
    assert left.bounding_box()["x"] < right.bounding_box()["x"]
    assert page.locator("#preview").bounding_box()["y"] > right.bounding_box()["y"]
    expect(left).not_to_contain_text(data["main"])
    preview = page.frame_locator("#preview iframe")
    bar = preview.locator('[data-tag="AutoCommandBar"]')
    expect(bar.locator(".fp-button-default")).to_contain_text("Провести и закрыть")
    for action in ["Провести и закрыть", "Записать", "Провести", "Создать на основании ▾"]:
        expect(bar.get_by_text(action, exact=True)).to_have_count(1)
    for direction in ["вверх", "вниз"]:
        expect(preview.locator(f'[data-tag="Table"] [title="Переместить {direction}"]')).to_be_visible()
    expect(preview.locator("th")).to_have_count(len(data["columns"]) + 1)
    expect(preview.locator("th").first).to_have_text("N")
    page.locator("#dataTabs").get_by_text("Команды", exact=True).click()
    expect(right).to_contain_text(data["command"])
    for label in ["Параметры", "Реквизиты"]:
        page.locator("#dataTabs").get_by_text(label, exact=True).click()
    pages = preview.locator(".fp-pages-tab")
    pages.last.click()
    expect(preview.locator('[data-tag="Pages"] [data-tag="InputField"]:visible')).to_have_count(1)
    count = page.locator("#tabs .tab").count()
    page.click("#formModule")
    page.wait_for_selector("#editor .view-line")
    expect(page.locator("#structure")).to_be_hidden()
    page.click("#formDesign")
    expect(pages.last).to_have_attribute("aria-selected", "true")
    page.evaluate("p=>window.openReference(p)", data["path"] + "/Ext/Form/Module.bsl")
    expect(page.locator("#formModule")).to_have_attribute("aria-selected","true")
    expect(page.locator("#tabs .tab")).to_have_count(count)
    page.click("#formDesign")
    pages.first.click()
    page.set_viewport_size({"width":1440,"height":900})
    preview.locator('[data-tag="InputField"]').first.click()
    if not page.locator("#palette").is_visible():
        page.dispatch_event("#panelToggle", "click")
    page.locator('#palette [data-key="DataPath"]').get_by_role("button", name="Перейти к реквизиту").click()
    expect(page.locator("#subject")).to_contain_text(data["attr"])
    assert not errors, errors
    print("Generated document, tabs, fields and owner navigation OK")


if __name__ == "__main__":
    from clean_dump import launch
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp) / "src"
        data = basis_project(root)
        with reader(root) as url:
            browser = launch(pw)
            inspect(browser.new_page(viewport={"width":1760,"height":1100}), url, data)
            browser.close()
