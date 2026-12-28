"""Automatic caller checks against a real BSL Analyzer, a direct dump and a separate project."""
import os
from pathlib import Path
from time import perf_counter
from tempfile import TemporaryDirectory

from check_bsl_extension import update_project
from check_metadata_scenarios import reader, sync_playwright, expect
from clean_dump import OBJECT_MODULE, dump, launch, open_module, write


SOURCE = "CommonModules/ОбщегоНазначения/Ext/Module.bsl"
CALLER = "CommonModules/ЗаполнениеДокументов/Ext/Module.bsl"
CODE = "Процедура МойПример(Пример) Экспорт\n    Сообщить(Пример);\nКонецПроцедуры\n"
USE = "Процедура Пуск() Экспорт\n    ОбщегоНазначения.МойПример(1);\nКонецПроцедуры\n"


def check(browser, folder, direct):
    root = dump(folder / "src")
    for path, text in [(SOURCE, CODE), (CALLER, USE), (OBJECT_MODULE, USE)]:
        write(root, path, text)
    workspace = root if direct else dump(folder / "other")
    with reader(workspace) as url:
        page = browser.new_page(locale="ru-RU")
        page.set_default_timeout(18000)
        errors, calls = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda r: calls.append(r.post_data_json) if r.url.endswith("/api/bsl") else None)
        prefix = "" if direct else "@" + update_project(page, url, root, kind="configuration", label="Проект") + "/"
        page.goto(url)
        caller, source, closed = (prefix + p for p in (CALLER, SOURCE, OBJECT_MODULE))
        open_module(page, caller)
        open_module(page, source)
        page.wait_for_function("""() => tabs.filter(t => t.model &&
            monaco.editor.getModelMarkers({resource:t.model.uri}).length).length >= 2""", timeout=120000)
        page.keyboard.press("ControlOrMeta+Shift+m")
        page.fill("#problemSearch", "UnresolvedMethodCall")
        marker = """([path,code,present]) => monaco.editor.getModelMarkers({
            resource:tabs.find(t => t.path === path).model.uri
        }).some(m => m.code === code) === present"""
        reports = {}

        def report(response):
            if not response.url.endswith("/api/bsl"):
                return
            request = response.request.post_data_json
            if request["action"] in ("diagnostic", "checkFile") and request["path"] in (caller, closed):
                reports[request["path"]] = response.json()["items"]

        page.on("response", report)
        calls.clear()
        started = perf_counter()
        renamed = CODE.replace("МойПример", "ДругоеИмя")
        page.evaluate("text => editor.setValue(text)", renamed)
        page.wait_for_function(marker, arg=[caller, "UnresolvedMethodCall", True])
        opened = perf_counter() - started
        assert not any(c["action"] == "checkFile" for c in calls)
        saved = perf_counter()
        page.evaluate("saveActive()")
        problems = page.locator("#problemList")
        expect(problems).to_contain_text("СчетНаОплатуПокупателю", timeout=15000)
        assert {c["path"] for c in calls if c["action"] == "checkFile"} == {closed}, calls
        print("Direct" if direct else "Separate", "draft %.3fs, saved %.3fs" % (opened, perf_counter() - saved))
        if direct:
            automatic = dict(reports)
            assert set(automatic) == {caller, closed}
            reports.clear()
            page.click("#checkProject")
            expect(page.locator("#projectProgress")).to_contain_text("Проверено", timeout=30000)
            assert automatic == reports, (automatic, reports)
        # A quick save can precede the live diagnostics timer.
        page.evaluate("text => {editor.setValue(text); return saveActive()}", CODE)
        page.wait_for_function(marker, arg=[caller, "UnresolvedMethodCall", False])
        expect(problems).not_to_contain_text("СчетНаОплатуПокупателю", timeout=15000)
        page.evaluate("text => editor.setValue(text)", CODE.replace("(Пример) Экспорт", "(Пример, Еще) Экспорт"))
        page.wait_for_function(marker, arg=[caller, "MismatchedArgCount", True])
        page.evaluate("text => editor.setValue(text)", CODE)
        page.wait_for_function(marker, arg=[caller, "MismatchedArgCount", False])
        calls.clear()
        page.evaluate("text => {editor.setValue(text); return saveActive()}", CODE.replace("Сообщить", "Предупреждение"))
        page.wait_for_timeout(1800)
        checked = [c["path"] for c in calls if c["action"] in ("checkFile", "diagnostic")]
        assert checked == [source], calls
        assert not errors, errors
        page.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        # Keep this test independent of the installation and help archives of 1C.
        os.environ["BSL_PLATFORM_PATH"] = tmp
        os.environ["ONEC_SYSTEM_LANGUAGE"] = "ru"
        browser = launch(pw, headless=True)
        for direct in (True, False):
            check(browser, Path(tmp) / str(direct), direct)
        browser.close()
        print("Automatic BSL diagnostics OK")
