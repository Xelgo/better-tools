"""BSL editor after diff preview and linked extension creation with the 1C wizard."""

import os
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from check_bsl_extension import update_project
from check_extension_borrow import describe, descriptor
from check_forms import expect, name, reader, sync_playwright, write


def check(browser, folder, direct):
    area, base, other = folder / "Workspace", folder / "Основа", folder / "Копия"
    area.mkdir()
    catalog = name()
    module = f"Catalogs/{catalog}/Ext/ManagerModule.bsl"
    describe(
        base, "Configuration.xml",
        descriptor("Configuration", name(), "<CompatibilityMode>DontUse</CompatibilityMode>",
                   f"<Catalog>{catalog}</Catalog>"),
    )
    describe(base, f"Catalogs/{catalog}.xml", descriptor("Catalog", catalog))
    write(base, module, "// Исходный текст")
    copytree(base, other)
    write(other, module, "// Входящий текст")

    page = browser.new_page(viewport={"width": 1480, "height": 900})
    errors = []
    page.on("pageerror", lambda error: errors.append(error.stack))
    with reader(base if direct else area) as url:
        owner = "main" if direct else update_project(page, url, base, kind="configuration")
        page.goto(url)
        page.wait_for_selector(".projectRow")
        page.evaluate("async p => show(await resolveFileNode(p), 'bsl')", module)
        expect(page.locator("#bslStatus")).to_have_attribute("data-state", "ready", timeout=30000)
        original = page.evaluate_handle("editor.getModel()")
        draft = "Процедура Тест()\n    Зап = Новый Запрос;\n    Зап.Устан"
        page.evaluate("text => editor.setValue(text)", draft)

        page.locator(".projectRow").first.click(button="right")
        page.get_by_role("menuitem", name="Сравнить и объединить…").click()
        page.fill("#wsCompareFolder", str(other))
        page.click("#wsApply")
        row = page.locator(".mergeRow.leaf")
        for close in ("#mergeHide", "#mergeCancel"):
            row.locator("button").first.click()
            page.wait_for_selector("#mergeDiff .monaco-diff-editor")
            assert page.evaluate("monaco.editor.getDiffEditors().length") == 1
            pair = page.evaluate_handle("monaco.editor.getDiffEditors()[0].getModel()")
            assert pair.evaluate("p => p.original.getValue()") == "// Исходный текст"
            assert pair.evaluate("p => p.modified.getValue()") == "// Входящий текст"
            page.click(close)
            page.wait_for_selector("#mergePreview", state="hidden")
            assert pair.evaluate("p => p.original.isDisposed() && p.modified.isDisposed()")
            pair.dispose()

        page.click("#addProject")
        page.click("#wsAssistant")
        page.click('[data-create="extension"]:visible')
        page.fill("#wsName", name())
        page.select_option("#wsParent", owner)
        if direct:
            page.uncheck("#wsDefaultPath")
            page.fill("#wsPath", str(area))
        page.click("#wsApply")
        page.wait_for_function("!wsDialog.open || wsError.textContent", timeout=120000)
        assert not page.locator("#wsError").text_content(), page.locator("#wsError").text_content()
        assert page.request.get(url + "/api/workspace").json()["projects"][-1]["owner"] == owner
        assert original.evaluate("model => editor.getModel() === model")
        assert page.evaluate("active.dirty && editor.getValue()") == draft

        page.evaluate("""() => {
            const model = editor.getModel();
            editor.setPosition(model.getPositionAt(model.getValueLength()));
            editor.focus();
        }""")
        page.keyboard.press("Control+Space")
        rows = page.locator(".suggest-widget.visible .monaco-list-row")
        expect(rows.filter(has_text="УстановитьПараметр").first).to_be_visible()
        page.keyboard.press("Enter")
        assert "Зап.УстановитьПараметр" in page.evaluate("editor.getValue()")
        page.keyboard.press("Escape")
        page.locator("#editor .view-lines").click(button="right", position={"x": 50, "y": 10})
        expect(page.locator(".monaco-menu").first).to_be_visible()
        assert not errors, errors
        page.close()
    assert (base / module).read_text("utf-8-sig") == "// Исходный текст"
    assert not (base / "bsl-analyzer.toml").exists()
    print("BSL menu and completion after comparison and linked extension OK",
          "direct" if direct else "external project")


if __name__ == "__main__":
    os.environ.pop("ONEC_NO_LSP", None)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        for direct in (True, False):
            with TemporaryDirectory() as tmp:
                check(browser, Path(tmp), direct)
        browser.close()
