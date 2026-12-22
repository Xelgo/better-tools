"""End-to-end HTTP debugging against a new, disposable file database."""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

sys.path.insert(0, ".tools")
from playwright.sync_api import expect, sync_playwright
sys.path.insert(0, "ZCode/packages/desktop/one-c")
from platform1c import Platform
from storage import process_env, runtime, temporary_directory, workspace_scope

expect.set_options(timeout=20000)

MODULE = """Процедура ПередНачаломРаботыСистемы(Отказ)
    Итог = 0;
    Вложенный = Новый Структура("Уровень", Новый Структура("Число", 17));
    Набор = Новый Массив;
    Для Индекс = 0 По 51 Цикл
        Набор.Добавить(Индекс);
    КонецЦикла;
    Для Номер = 1 По 5 Цикл
        Итог = СуммаПары(Итог, Номер);
    КонецЦикла;
    Попытка
        ВызватьИсключение "Контрольная ошибка";
    Исключение
        Итог = -1;
    КонецПопытки;
    Отказ = Истина;
КонецПроцедуры

Функция СуммаПары(Первый, Второй)
    Возврат Первый + Второй;
КонецФункции
"""
STEP_LINE = 9


def listening(address):
    url = urlsplit(address)
    assert url.hostname == "127.0.0.1"
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex((url.hostname, url.port)) == 0


def exercise(root, version, *, outside):
    src = root / "src"
    workspace = root / "workspace" if outside else src
    workspace.mkdir()
    service = runtime(workspace)
    with workspace_scope(SimpleNamespace(runtime=service)):
        with temporary_directory(prefix="debugger-") as scratch:
            run_scenario(src, workspace, Path(scratch), version, outside=outside)


def run_scenario(src, workspace, scratch, version, *, outside):
    db = scratch / "db"
    folder = Path("C:/Program Files/1cv8") / version / "bin"

    def run(*args):
        subprocess.run(
            [folder / "ibcmd.exe", "infobase", *args, f"--db-path={db}", f"--data={scratch / 'data'}"],
            cwd=scratch,
            env=process_env(),
            check=True,
            timeout=60,
        )

    run("create")
    exported = scratch / "export"
    run("config", "export", exported)
    (exported / "Ext").mkdir(exist_ok=True)
    (exported / "Ext/ManagedApplicationModule.bsl").write_text(MODULE, encoding="utf-8-sig")
    run("config", "import", exported)
    run("config", "apply")
    shutil.copytree(exported, src, dirs_exist_ok=True)
    proc = subprocess.Popen(
        [sys.executable, "-I", "-B", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py", workspace, "--port", "0", "--stdio-parent"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        text=True,
        env=process_env(dict(os.environ, ZCODE_DATA_BASE_DIR=str(scratch / "profile"), ONEC_NO_LSP="1")),
    )
    url = ""
    try:
        url = proc.stdout.readline().strip()
        headers = {"Content-Type": "application/json", "X-1C-Editor": "1", "Origin": url.rstrip("/")}
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1480, "height": 920})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(25000)
            state = page.request.get(url + "api/workspace").json()
            owner = "main"
            if outside:
                res = page.request.post(
                    url + "api/workspace",
                    headers=headers,
                    data={"op": "project", "path": str(src), "revision": state["revision"]},
                )
                assert res.ok, res.text()
                state = res.json()
                owner = state["projects"][0]["id"]
            base = {"kind": "file", "folder": str(db), "version": version, "name": "Проверка"}
            res = page.request.post(
                url + "api/workspace",
                headers=headers,
                data={"op": "bind", "owner": owner, "base": base, "revision": state["revision"]},
            )
            assert res.ok, res.text()
            page.goto(url)
            page.wait_for_selector("#wsDebug")
            page.locator("#wsApps button").filter(has_text="Проверка").click(button="right")
            page.locator("#wsMenu").get_by_text("Отладка…", exact=True).click()
            page.check("#dbgAttach")
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text("Укажите адрес сервера отладки")
            page.click("#wsCancel")
            page.evaluate("""async (owner) => {
                await editorReady
                const path=(owner === 'main' ? '' : '@' + owner + '/') + 'Ext/ManagedApplicationModule.bsl'
                await show({path, kind:'bsl',workspaceId:owner, label:path}, 'bsl')
            }""", owner)
            page.evaluate(f"jumpLine({STEP_LINE})")
            page.keyboard.press("F9")
            expect(page.locator(".dbgPlain").first).to_be_visible()
            def command(name):
                page.click("#dbgMenuButton")
                page.click("#" + name)

            command("dbgShowPoints")
            page.locator("#dbgPoints [data-condition]").fill("Номер = 3")
            page.keyboard.press("Enter")
            expect(page.locator(".dbgConditional").first).to_be_visible()
            command("dbgShowWatch")
            for expression in ("Итог + Номер", "Итог", "Вложенный", "Набор", "Новый Массив"):
                page.fill("#dbgExpression", expression)
                page.press("#dbgExpression", "Enter")
            command("dbgStart")
            page.check("#dbgErrors")
            page.fill("#dbgTexts", "Контрольная")
            page.check("#dbgMeasureStart")
            page.click("#wsApply")
            expect(page.locator("#dbgStatus")).to_contain_text(f"Строка {STEP_LINE}", timeout=25000)
            expect(page.locator("#perspective button[value=debug]")).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#dbgStack")).to_be_visible()
            expect(page.locator("#dbgWatchPanel")).to_be_visible()
            expect(page.locator("#dbgLocals")).to_contain_text("Номер")
            expect(page.locator("#dbgWatchPanel")).to_contain_text("6")
            watch = page.locator("#dbgWatchPanel")
            collections = page.locator("#dbgCollections")

            def watch_row(name):
                return watch.locator("tr[data-value-row]").filter(
                    has=page.locator("[data-dbg-name]").get_by_text(name, exact=True)
                )

            def value_command(name, label):
                watch_row(name).locator("[data-dbg-name]").click(button="right")
                page.locator("#wsMenu").get_by_role("menuitem", name=label, exact=True).click()

            watch_row("Итог + Номер").locator("[data-dbg-name]").dblclick()
            page.fill("#dbgEditExpression", "Итог + Номер + 1")
            page.click("#wsApply")
            expect(watch_row("Итог + Номер + 1").locator("td").nth(1)).to_have_text("7")
            watch_row("Вложенный").get_by_role("button", name="Раскрыть Вложенный").click()
            watch_row("Уровень").get_by_role("button", name="Раскрыть Уровень").click()
            expect(watch_row("Число").locator("td").nth(1)).to_have_text("17")
            value_command("Число", "Установить новое значение в виде выражения…")
            page.fill("#dbgNewValue", "ПеременнаяНеОпределена")
            page.click("#wsApply")
            expect(page.locator("#wsError")).not_to_be_empty()
            page.fill("#dbgNewValue", "20 + 2")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            watch_row("Вложенный").get_by_role("button", name="Раскрыть Вложенный").click()
            watch_row("Уровень").get_by_role("button", name="Раскрыть Уровень").click()
            expect(watch_row("Число").locator("td").nth(1)).to_have_text("22")
            value_command("Число", "Показать значение в отдельном окне")
            expect(page.locator(".dbgFullValue")).to_have_text("22")
            page.click("#wsCancel")
            value_command("Число", "Вывести список…")
            expect(page.locator("#dbgPrint")).to_contain_text("22")
            page.emulate_media(media="print")
            expect(page.locator("#dbgPrint")).to_be_visible()
            expect(page.locator("main")).not_to_be_visible()
            page.emulate_media(media="screen")
            page.click("#wsCancel")
            value_command("Число", "Пересчитать")
            expect(watch_row("Число").locator("td").nth(1)).to_have_text("22")
            value_command("Итог", "Пересчитать")
            expect(watch_row("Итог").locator("td").nth(1)).to_have_text("3")
            value_command("Итог", "Пересчитать все")
            expect(watch_row("Итог + Номер + 1").locator("td").nth(1)).to_have_text("7")
            watch_row("Набор").locator("[data-dbg-name]").click()
            expect(collections).to_contain_text("Элементов 52")
            assert collections.bounding_box()["y"] >= watch.bounding_box()["y"] + watch.bounding_box()["height"]
            expect(collections.locator("tbody tr")).to_have_count(50)
            collections.get_by_role("button", name="Показать ещё").click()
            expect(collections.locator("tbody tr")).to_have_count(52)
            expect(collections.locator("tbody tr").last.locator("td").nth(1)).to_have_text("51")
            watch_row("Новый Массив").locator("[data-dbg-name]").click()
            expect(collections).to_contain_text("Коллекция пуста")
            watch_row("Набор").locator("[data-dbg-name]").click()
            watch_row("Новый Массив").locator("[data-dbg-name]").click()
            expect(collections).to_contain_text("Коллекция пуста")
            command("dbgIn")
            expect(collections).to_contain_text("Выберите коллекцию в табло")
            expect(page.locator("#dbgStatus")).to_contain_text("Строка 20")
            expect(page.locator("#dbgLocals")).to_contain_text("Первый")
            expect(page.locator("[data-frame='0']")).to_contain_text("СуммаПары")
            page.click("[data-frame='1']")
            expect(page.locator("#dbgLocals")).to_contain_text("Номер")
            page.click("[data-frame='0']")
            expect(page.locator("#dbgStatus")).to_contain_text("Строка 20")
            command("dbgOut")
            # 1С может ждать вычисления выражений в выбранном кадре до выполнения шага.
            expect(page.locator("#dbgStatus")).to_contain_text(f"Строка {STEP_LINE}", timeout=20000)
            command("dbgStep")
            expect(page.locator("#dbgStatus")).to_contain_text(f"Строка {STEP_LINE + 1}")
            command("dbgContinue")
            expect(page.locator("#dbgStatus")).to_contain_text("Контрольная ошибка")
            expect(watch_row("Итог + Номер + 1").locator("td").nth(1)).to_have_text("22")
            command("dbgMeasure")
            expect(page.locator(f'#dbgMeasurePanel tr[data-line="{STEP_LINE}"] td:nth-child(4)')).to_have_text(
                "5", timeout=15000
            )
            page.uncheck('[data-context="client"]')
            expect(page.locator("#dbgMeasurePanel tr[data-line]")).to_have_count(0)
            page.check('[data-context="client"]')
            page.check("#dbgTotal")
            page.click(f'#dbgMeasurePanel tr[data-line="{STEP_LINE}"] button')
            page.wait_for_function(f"editor.getPosition().lineNumber === {STEP_LINE}")
            address = page.request.post(url + "api/debug", headers=headers, data={"op": "state"}).json()["address"]
            command("dbgContinue")
            expect(page.locator("#dbgStatus")).not_to_contain_text("Строка")
            expect(page.locator("#perspective button[value=development]")).to_have_attribute("aria-pressed", "true", timeout=25000)
            assert not listening(address), "Local dbgs survived client exit"
            # 外部服务由测试进程持有，断开调试界面不能停止它。
            with Platform.local_debug_server(folder) as external:
                command("dbgStart")
                page.check("#dbgAttach")
                page.fill("#wsDebugUrl", external)
                page.click("#wsApply")
                expect(page.locator("#perspective button[value=debug]")).to_have_attribute("aria-pressed", "true")
                expect(page.locator("#dbgTerminate")).to_be_disabled()
                page.click("#perspective button[value=git]")
                with page.expect_response(lambda r: r.url.endswith("/api/debug") and r.request.post_data_json["op"] == "state"):
                    pass
                expect(page.locator("#perspective button[value=git]")).to_have_attribute("aria-pressed", "true")
                command("dbgDisconnect")
                expect(page.locator("#dbgStatus")).to_contain_text("Нет подключения")
                expect(page.locator("#perspective button[value=development]")).to_have_attribute("aria-pressed", "true")
                expect(page.locator("#dbgTerminate")).to_be_disabled()
                assert listening(external), "Disconnect stopped the external server"
            command("dbgStart")
            page.click("#wsApply")
            expect(page.locator("#dbgStatus")).to_contain_text(f"Строка {STEP_LINE}", timeout=25000)
            expect(page.locator("#dbgTerminate")).to_be_enabled()
            address = page.request.post(url + "api/debug", headers=headers, data={"op": "state"}).json()["address"]
            page.once("dialog", lambda dialog: dialog.accept())
            command("dbgTerminate")
            expect(page.locator("#dbgStatus")).to_contain_text("Нет подключения")
            expect(page.locator("#perspective button[value=development]")).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#dbgStack [data-frame]")).to_have_count(0)
            assert not listening(address), "Local dbgs survived termination"
            assert not errors, errors
            browser.close()
    finally:
        try:
            if url:
                def debug_request(data):
                    req = Request(url + "api/debug", json.dumps(data).encode(), headers)
                    with urlopen(req, timeout=10) as reply:
                        return json.load(reply)

                state = debug_request({"op": "state"})
                if state.get("canTerminate"):
                    debug_request({"op": "terminate", "session": state["session"]})
        finally:
            proc.stdin.close()
            proc.wait(timeout=10)
    if outside:
        assert not (src / ".metadata").exists()
    assert not (src / ".build" / "BetterTools").exists()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version", nargs="?", default="8.5.1.1529")
    parser.add_argument("--outside", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        exercise(Path(folder), args.version, outside=args.outside)
    print("HTTP debugger OK")
