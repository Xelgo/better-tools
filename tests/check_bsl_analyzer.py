"""Exercise the native BSL Analyzer on disposable exports with an unsaved Monaco model."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch, scenario_source
from bsl_install import VERSION
from storage import root_key, write_json
from metadata import xml

module = "Documents/СчетНаОплатуПокупателю/Ext/ObjectModule.bsl"
draft = "Процедура Тест()\n    А = ;\nКонецПроцедуры\n"
completion = "Процедура Тест()\n    Зап = Новый Запрос;\n    Зап.Устан"


def verify(page):
    engine = "Rust"
    badge = page.locator("#bslStatus")
    expect(badge).to_contain_text(engine, timeout=30000)
    expect(badge).to_have_attribute("data-state", "ready", timeout=90000)
    page.wait_for_function("""engine => monaco.editor.getModelMarkers({resource:editor.getModel().uri})
        .some(m => m.source.includes(engine) && m.severity === 8)""", arg=engine)
    assert page.evaluate("active.dirty && editor.getValue()") == draft
    labels = page.evaluate("""async text => {
        const reply = await bslContext.rpc({action:"completion",path:active.path,text,line:2,character:13});
        return (reply.result?.items || reply.result || []).map(i=>i.label);
    }""", completion)
    assert any("УстановитьПараметр" in label for label in labels), labels[:10]
    print(engine, badge.inner_text(), "draft diagnostics and completion OK", flush=True)


def check_selection(page, root):
    catalog = xml(next((root / "Catalogs").glob("*.xml")))[0]
    name = catalog.findtext("Properties/Name")
    field = catalog.findtext("ChildObjects/Attribute/Properties/Name")
    assert field
    assignment = f"Строки = Справочники.{name}.Выбрать();"
    loop = "\nПока Строки.Следующий() Цикл\n    Строки"
    code = "Процедура Тест()\nКонецПроцедуры\n" + assignment + "\nДругое = 1;" + loop
    page.evaluate(r"""s => {
        editor.setValue(s + "\nКонецЦикла;");
        editor.setPosition(editor.getModel().getPositionAt(editor.getValue().lastIndexOf("Строки") + 6));
        editor.focus();
    }""", code)
    page.keyboard.press(".")
    rows = page.locator(".suggest-widget.visible .monaco-list-row")
    expect(rows.filter(has_text="Следующий").first).to_be_visible()
    page.keyboard.press("Escape")
    page.keyboard.insert_text("Получи")
    page.keyboard.press("Control+Space")
    expect(rows.filter(has_text="ПолучитьОбъект").first).to_be_visible()
    page.keyboard.press("Enter")
    assert "Строки.ПолучитьОбъект()" in page.evaluate("editor.getValue()")

    def labels(text):
        return page.evaluate("""async text => {
            editor.setValue(text);
            const m = editor.getModel();
            const result = await bslContext.complete(m, m.getPositionAt(m.getValueLength()),
                {}, {isCancellationRequested:false});
            return result.suggestions.map(item=>item.label);
        }""", text)

    start = "Процедура Тест()\n" + assignment
    values = labels(start + '\n// Строки = 0;\nТекст = "Строки = 1;";' + loop + ".")
    assert {"Ссылка", "Наименование", "Следующий", "ПолучитьОбъект", field} <= set(values), values
    assert values.count("Следующий") == 1
    for tail in ("Строки = Неопределено;", "КонецПроцедуры\nПроцедура Другая()",
                 "Строки = Запрос.Выполнить().Выбрать();"):
        assert field not in labels(start + "\n" + tail + "\nСтроки.")
    page.evaluate("s=>editor.setValue(s)", draft)
    print("Selection dot, prefix, properties and reassignment OK", flush=True)


def run(browser, base, reopen, missing=False):
    root = base / "first"
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"), ONEC_NO_LSP="")
    if missing:
        env["ONEC_BSL_ANALYZER"] = str(base / "absent.exe")
    proc = subprocess.Popen([sys.executable, "-I", "-B", "ZCode/packages/desktop/one-c/app.py",
                             root, "--port", "0"], stdout=subprocess.PIPE, text=True, env=env)
    page = browser.new_page(viewport={"width": 1400, "height": 850})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(30000)
    try:
        page.goto(proc.stdout.readline().strip())
        if reopen:
            expect(page.locator(".projectRow")).to_have_count(2)
        from clean_dump import open_module
        open_module(page, module)
        page.wait_for_selector("#editor .view-line")
        page.evaluate("s=>editor.setValue(s)", draft)
        if missing:
            expect(page.locator("#bslStatus")).to_have_attribute("data-state", "missing")
            expect(page.locator("#bslStatus")).to_contain_text("Rust")
            assert page.evaluate("active.dirty && editor.getValue()") == draft
            check_selection(page, root)
            assert page.evaluate("""async () => {
                editor.setValue("Справочники.");
                const result = await bslContext.complete(editor.getModel(), {lineNumber:1, column:13},
                    {}, {isCancellationRequested:false});
                return result.suggestions.some(s => s.label === "Валюты");
            }""")
            return
        if reopen:
            verify(page)
            check_selection(page, root)
            return
        verify(page)
        page.locator(".projectRow").first.click(button="right")
        page.locator("#wsMenu").get_by_text("Настроить проект…").click()
        expect(page.locator("#wsDialog")).to_be_visible()
        expect(page.locator("#wsDialog")).not_to_contain_text("Движок BSL")
        page.click("#wsCancel")
        page.keyboard.press("ControlOrMeta+Shift+m")
        page.click("#checkProject")
        expect(page.locator("#projectProgress")).to_contain_text("Проверено", timeout=60000)
        expect(page.locator("#projectProgress")).not_to_contain_text("Сбоев")
        page.click("#addProject")
        page.fill("#wsPath", str(base / "second"))
        page.click("#wsApply")
        expect(page.locator(".projectRow")).to_have_count(2)
        second = page.evaluate("""async () => {
            const path=projects.nodes[1].cfg.path;
            const state=await bslContext.ensureStarted(path);
            return [state, (await bslContext.rpc({action:'status',path})).version];
        }""")
        assert second == ["ready", VERSION], second
        assert page.evaluate("""async () => (await api('workspace')).projects.every(p=>!('bslEngine' in p))""")
    finally:
        page.close()
        proc.terminate()
        proc.wait()
        assert not errors, errors


with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
    base = Path(folder).resolve()
    source = scenario_source(base / "example")
    for name in ["first", "second"]:
        root = base / name
        for rel in ("Configuration.xml", "Documents/СчетНаОплатуПокупателю.xml", module,
                    "Catalogs/Валюты.xml", "Catalogs/Валюты/Ext/ObjectModule.bsl"):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / rel, root / rel)
        (root / module).write_text("// Исходник\n", encoding="utf-8-sig")
    write_json(base / "profile/one-c/preferences" / (root_key(base / "first") + ".json"), {"bslEngine": "java"})
    browser = launch(pw)
    for reopen, missing in [(False, False), (True, True), (True, False)]:
        run(browser, base, reopen, missing)
        assert (base / "first" / module).read_text(encoding="utf-8-sig") == "// Исходник\n"
    browser.close()
    print("BSL Analyzer multi-project and fallback OK")
