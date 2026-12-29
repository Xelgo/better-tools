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
from time import monotonic, sleep
from types import SimpleNamespace
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

sys.path.insert(0, ".tools")
from playwright.sync_api import expect, sync_playwright
sys.path.insert(0, "ZCode/packages/desktop/one-c")
from platform1c import Platform
from platform_paths import installed, program
from storage import process_env, runtime, temporary_directory, workspace_scope

expect.set_options(timeout=20000)

MODULE = """Процедура ПередНачаломРаботыСистемы(Отказ)
    Итог = 0; ТекстПробы = "Пример"; ФлагПробы = Ложь; Пустое = Неопределено; Ноль = 0;
    Вложенный = Новый Структура("Уровень", Новый Структура("Число", 17));
    Набор = Новый Массив;
    Для Индекс = 0 По 51 Цикл
        Набор.Добавить(?(Индекс = 0, Вложенный, Индекс));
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


def wait_api(page, url, ready, timeout=30):
    deadline = monotonic() + timeout
    while True:
        result = page.request.get(url).json()
        if ready(result):
            return result
        assert monotonic() < deadline, (url, result)
        sleep(0.25)


def launch_scenario(page, owner, headers, url, src, agent_directory=None, *, designer_agent=False):
    """Exercise quick launch independently of the watch editor and step commands."""
    page.click("#ideSettings")
    page.click('[data-binding="debug"]')
    page.keyboard.press("F7")
    expect(page.locator("#wsError")).to_contain_text("Обновить")
    page.keyboard.press("Control+F6")
    page.click('[data-section="debug"]')
    page.click("#profileAdd")
    page.fill("#wsProfileName", "Проверка")
    page.select_option("#wsClient", "thin" if agent_directory else "managed")
    page.fill("#wsParameter", "Probe 1")
    page.click("#profileAdd")
    page.fill("#wsProfileName", "Тонкий")
    page.click("#wsApply")
    page.wait_for_selector("#wsDialog", state="hidden")
    page.reload()
    page.wait_for_selector("#wsDebug")
    page.click("#ideSettings")
    expect(page.locator('[data-binding="debug"]')).to_have_text("Ctrl+F6")
    page.click('[data-section="debug"]')
    expect(page.locator("#wsProfileName")).to_have_value("Тонкий")
    expect(page.locator("#wsProfile option")).to_have_count(2)
    page.click("#wsCancel")
    page.keyboard.press("Control+F6")
    expect(page.locator("#wsApply")).to_have_text("Обновить и запустить")
    page.click("#wsCancel")

    def open_module():
        page.evaluate("""async (owner) => {
            await editorReady
            const path=(owner === 'main' ? '' : '@' + owner + '/') + 'Ext/ManagedApplicationModule.bsl'
            await show({path, kind:'bsl',workspaceId:owner, label:path}, 'bsl')
        }""", owner)
        page.evaluate(f"jumpLine({STEP_LINE})")

    open_module()
    page.keyboard.press("F9")
    expect(page.locator(".dbgPlain").first).to_be_visible()

    def command(name):
        page.click("#dbgMenuButton")
        page.click("#" + name)

    def verify_launch(*, terminate=True):
        expect(page.locator("#dbgStatus")).to_contain_text(f"Строка {STEP_LINE}", timeout=35000)
        if agent_directory:
            assert agent_directory.is_dir(), "Debug launch closed the workspace agent"
        expect(page.locator("#dbgTerminate")).to_be_enabled()
        if not terminate:
            return
        address = page.request.post(url + "api/debug", headers=headers, data={"op": "state"}).json()["address"]
        command("dbgTerminate")
        page.click("dialog.question .yes")
        expect(page.locator("#dbgStatus")).to_contain_text("Нет подключения")
        expect(page.locator("#perspective button[value=development]")).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#dbgStack [data-frame]")).to_have_count(0)
        assert listening(address) == bool(agent_directory and not designer_agent), "Unexpected debug server lifetime"
        if agent_directory:
            assert agent_directory.is_dir(), "Stopping debug closed the workspace agent"

    command("dbgCustom")
    picker = page.locator("#wsDebugProfile")
    expect(picker).to_have_value("1")
    expect(page.locator("#dbgErrors")).to_be_hidden()
    expect(page.locator("#wsDebugUrl")).to_have_count(0)
    picker.select_option("0")
    expect(page.locator("#dbgProfileSummary")).to_contain_text("Тонкий клиент" if agent_directory else "Толстый клиент")
    with page.expect_request(lambda r: r.url.endswith("/api/workspace") and
                             r.post_data_json.get("command") == "debug") as first:
        page.click("#wsApply")
    assert first.value.post_data_json["profile"]["parameter"] == "Probe 1"
    verify_launch()
    page.click("#ideSettings")
    page.click('[data-section="debug"]')
    page.select_option("#wsProfile", "1")
    page.click("#wsApply")
    expect(page.locator("#wsDialog")).to_be_hidden()
    page.reload()
    page.wait_for_selector("#wsDebug")
    page.locator("#wsApps button").first.click(button="right")
    page.locator("#wsMenu").get_by_text("Отладка…", exact=True).click()
    expect(picker).to_have_value("0")
    picker.select_option("1")
    page.click("#wsCancel")
    command("dbgCustom")
    expect(picker).to_have_value("0")
    picker.select_option("1")

    def fail_launch(route):
        route.fulfill(status=400, json={"error": "Проверка ошибки запуска"})

    page.route("**/api/workspace", fail_launch, times=1)
    page.click("#wsApply")
    expect(page.locator("#wsError")).to_have_text("Проверка ошибки запуска")
    page.click("#wsCancel")
    # The breakpoint is restored after the reload.
    open_module()
    expect(page.locator(".dbgPlain").first).to_be_visible()
    page.keyboard.press("Control+F6")
    with page.expect_request(lambda r: r.url.endswith("/api/workspace") and
                             r.post_data_json.get("command") == "debug") as repeat:
        page.click("#debugSkipUpdate")
    assert repeat.value.post_data_json["profile"] == first.value.post_data_json["profile"]
    verify_launch()
    page.click("#ideSettings")
    page.click("#resetBindings")
    page.click('[data-section="debug"]')
    page.click("#profileRemove")
    page.click("#profileRemove")
    page.click("#wsApply")
    expect(page.locator("#wsDialog")).to_be_hidden()
    commands = []

    def capture_command(request):
        if request.url.endswith("/api/workspace") and request.method == "POST":
            if action := request.post_data_json.get("command"):
                commands.append(action)

    page.on("request", capture_command)

    def update_if_review():
        page.wait_for_function("""() => document.querySelector('#mergeDialog[open]') ||
            document.querySelector('#sessionQuestion[open]') ||
            ['done','error'].includes(document.querySelector('#processes').dataset.state)""", timeout=35000)
        if page.locator("#mergeDialog").is_visible():
            page.click("#mergeResume")
            page.click("dialog.question .yes")
        if agent_directory and not designer_agent:
            page.wait_for_function("""() => document.querySelector('#sessionQuestion[open]') ||
                ['done','error'].includes(document.querySelector('#processes').dataset.state)""", timeout=35000)
            if page.locator("#sessionQuestion").is_visible():
                expect(page.locator("#sessionApply")).to_have_text("Завершить сеансы и обновить")
                expect(page.locator("#sessionClients")).to_contain_text("1CV8C")
                page.click("#sessionApply")

    with page.expect_response(lambda r: r.url.endswith("/api/workspace") and
                              r.request.post_data_json.get("command") == "update"):
        page.keyboard.press("F7")
    update_if_review()
    expect(page.locator("#processes")).to_have_attribute("data-state", "done", timeout=35000)
    assert commands == ["update"], commands
    page.keyboard.press("F5")
    verify_launch()
    assert commands == ["update", "debugCheck", "debug"], commands
    if agent_directory:
        state = page.request.get(url + "api/workspace").json()
        response = page.request.post(url + "api/workspace", headers=headers, data={
            "op": "run", "id": state["apps"][0]["id"], "command": "debugCheck", "revision": state["revision"],
        })
        assert response.ok, response.text()
        progress = wait_api(page, url + "api/progress", lambda result: result["state"] != "running")
        assert progress["state"] == "done" and not progress["debugReason"], progress
        steps = progress["process"]["steps"]
        assert not any(step["title"] == "Подключение к базе" or "generation-id" in step.get("command", "")
                       for step in steps), steps
    with (src / "Ext/ManagedApplicationModule.bsl").open("a", encoding="utf8") as module:
        module.write("\n// Проверка обновления перед отладкой\n")
    page.keyboard.press("F5")
    expect(page.locator("#wsApply")).to_have_text("Обновить и запустить")
    with page.expect_response(lambda r: r.url.endswith("/api/workspace") and
                              r.request.post_data_json.get("command") == "update"):
        page.click("#wsApply")
    if agent_directory:
        update_if_review()
    verify_launch()
    assert commands[-3:] == ["debugCheck", "update", "debug"], commands
    page.keyboard.press("F5")
    verify_launch(terminate=False)

    def apply_while_debugging():
        with page.expect_response(lambda r: r.url.endswith("/api/workspace") and
                                  r.request.post_data_json.get("command") == "update") as pending:
            page.keyboard.press("F7")
        response = pending.value
        assert response.ok, response.text()
        result = wait_api(page, url + "api/progress", lambda item: item["state"] != "running")
        assert result["state"] == "done", result
        expect(page.locator("#processes")).to_have_attribute("data-state", "done", timeout=35000)
        return result["process"]["steps"]

    unchanged = apply_while_debugging()
    assert not any(step["title"] == "Завершение клиента отладки" for step in unchanged), unchanged
    verify_launch(terminate=False)
    changes = page.request.get(url + "api/source-changes").json()
    with (src / "Ext/ManagedApplicationModule.bsl").open("a", encoding="utf8") as module:
        module.write("\n// Изменение во время остановки отладчика\n")
    if not changes["polling"]:
        observed = url + f"api/source-changes?after={changes['revision']}&token={changes['token']}"
        wait_api(page, observed, lambda result: any(
            path.endswith("Ext/ManagedApplicationModule.bsl") for path in result["paths"]
        ))
    updated = apply_while_debugging()
    stopped = next(i for i, step in enumerate(updated) if step["title"] == "Завершение клиента отладки")
    imported = next(i for i, step in enumerate(updated) if any(token in step.get("command", "") for token in ("/LoadConfigFromFiles", "ibcmd config import")))
    assert stopped < imported and not any(step.get("command") == "ibcmd session list" for step in updated), updated
    transport = updated[imported]["command"]
    assert ("Агент" in transport) == bool(agent_directory), transport
    assert ("ibcmd config import" in transport) == (not designer_agent and not agent_directory), transport
    if agent_directory and not designer_agent:
        assert any(step.get("command") == "ibcmd session terminate" for step in updated[stopped:imported]), updated
        assert not any("dump-config-to-files" in step.get("command", "") for step in updated), updated
    expect(page.locator("#dbgStatus")).to_have_text("Нет подключения")
    if agent_directory:
        assert agent_directory.is_dir(), "Updating closed the workspace agent"
    page.keyboard.press("F5")
    try:
        verify_launch()
    except AssertionError:
        print("Restart", commands, page.locator("dialog[open]").all_inner_texts(),
              page.locator("#processes").get_attribute("data-state"), flush=True)
        raise
    assert commands[-2:] == ["debugCheck", "debug"], commands


def check_density(page):
    heights = []
    for mode in ("compact", "medium", "large"):
        page.click("#ideSettings")
        heights.append(page.locator(".ideBinding").first.bounding_box()["height"])
        page.click('[data-section="interface"]')
        expect(page.locator("#wsDensity")).to_have_value(mode)
        page.select_option("#wsDensity", {"compact": "medium", "medium": "large", "large": "compact"}[mode])
        page.click("#wsApply")
        page.wait_for_selector("#wsDialog", state="hidden")
        page.reload()
        page.wait_for_selector("#wsDebug")
    assert heights[0] < heights[1] < heights[2], heights
    page.click("#ideSettings")
    page.click('[data-section="interface"]')
    page.select_option("#wsDensity", "large")
    page.click("#wsCancel")
    expect(page.locator("body")).to_have_attribute("data-density", "compact")


def resize_column(page, panel, index, delta):
    header = panel.locator("thead th").nth(index)
    header.locator(".columnGrip").scroll_into_view_if_needed()
    box = header.bounding_box()
    x, y = box["x"] + box["width"] - 2, box["y"] + 7
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + delta, y, steps=4)
    page.mouse.up()
    expected = box["width"] + delta
    assert abs(header.bounding_box()["width"] - expected) < 2
    assert abs(panel.locator("tbody tr").first.locator("td").nth(index).bounding_box()["width"] - expected) < 2
    return expected


def check_collection_window(page, collections):
    dialogs = page.locator("dialog.dbgInspector[open]")
    window = dialogs.last
    expect(window.locator("tbody tr")).to_have_count(50)
    box = window.bounding_box()
    page.mouse.move(box["x"] + box["width"] - 5, box["y"] + box["height"] - 5)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] - 85, box["y"] + box["height"] - 55, steps=5)
    page.mouse.up()
    width = window.bounding_box()["width"]
    assert width < box["width"]
    window.get_by_role("button", name="Развернуть").click()
    assert window.bounding_box()["width"] == page.viewport_size["width"]
    window.get_by_role("button", name="Восстановить").click()
    assert window.bounding_box()["width"] == width
    resized = resize_column(page, window, 1, 42)
    window.get_by_role("button", name="Показать ещё").click()
    expect(window.locator("tbody tr")).to_have_count(52)
    assert abs(window.locator("th").nth(1).bounding_box()["width"] - resized) < 2
    resize_column(page, window, 1, -30)
    window.locator("tbody td").first.click()
    window.get_by_role("button", name="Открыть").click()
    expect(dialogs).to_have_count(2)
    expect(window).to_contain_text("Набор[0]")
    expect(window.get_by_text("Уровень", exact=True)).to_be_visible()
    window.get_by_role("button", name="Элементы").click()
    expect(window).to_contain_text("КлючИЗначение")
    window.get_by_role("button", name="Свойства").click()
    window.get_by_text("Уровень", exact=True).dblclick()
    expect(dialogs).to_have_count(3)
    window.get_by_text("Число", exact=True).first.click()
    page.keyboard.press("F2")
    expect(dialogs).to_have_count(4)
    expect(window.locator(".dbgFullValue")).to_have_text("22")
    for depth in (3, 2, 1):
        page.keyboard.press("Escape")
        expect(dialogs).to_have_count(depth)
    expect(window.locator("tbody tr")).to_have_count(52)
    expect(window.locator("td.dbgSelected")).to_have_text("0")
    window.locator("tbody tr").first.locator("td").nth(3).click()
    page.keyboard.press("Enter")
    expect(window).to_contain_text("Набор[0].Уровень")
    expect(window.locator("tbody")).to_contain_text("22")
    page.keyboard.press("Escape")
    window.get_by_role("button", name="Закрыть").click()
    expect(dialogs).to_have_count(0)
    collections.get_by_role("button", name="Открыть").click()
    expect(window.locator("tbody tr")).to_have_count(52)
    window.locator("tbody tr").last.locator("td").nth(1).dblclick()
    expect(window.locator(".dbgFullValue")).to_have_text("51")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")


def exercise(root, version, *, outside, launch=False, keep_connection=False, designer_agent=False, named_agent=False):
    src = root / "src"
    workspace = root / "workspace" if outside else src
    workspace.mkdir()
    service = runtime(workspace)
    with workspace_scope(SimpleNamespace(runtime=service)):
        with temporary_directory(prefix="debugger-") as scratch:
            run_scenario(src, workspace, Path(scratch), version, outside=outside, launch=launch,
                         keep_connection=keep_connection, designer_agent=designer_agent, named_agent=named_agent)

    if launch:
        assert list((workspace / ".BetterTools").rglob("ide-settings.json"))
        if outside:
            assert not list((src / ".BetterTools").rglob("ide-settings.json"))
    if outside:
        assert not (src / ".metadata").exists()
    assert not (src / ".build" / "BetterTools").exists()


def run_scenario(src, workspace, scratch, version, *, outside, launch=False, keep_connection=False,
                 designer_agent=False, named_agent=False):
    db = scratch / "db"
    folder = installed()[version]

    def run(*args):
        subprocess.run(
            [folder / program("ibcmd"), "infobase", *args, f"--db-path={db}", f"--data={scratch / 'data'}"],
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
    if named_agent:
        from check_incremental import seed_agent_user
        seed_agent_user(folder, dict(kind="file", folder=str(db)), exported, scratch)
    else:
        run("config", "import", exported)
        run("config", "apply")
    shutil.copytree(exported, src, dirs_exist_ok=True)
    env = process_env(dict(os.environ, ZCODE_DATA_BASE_DIR=str(scratch / "profile"), ONEC_NO_LSP="1"))
    proc = subprocess.Popen(
        [sys.executable, "-I", "-B", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py", workspace, "--port", "0", "--stdio-parent"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        text=True,
        env=env,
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
            base = {"kind": "file", "folder": str(db), "version": version, "name": "Проверка",
                    "useStandalone": launch and not designer_agent, "keepConnection": keep_connection}
            if named_agent:
                base["user"] = "AgentProbe"
            res = page.request.post(
                url + "api/workspace",
                headers=headers,
                data={"op": "bind", "owner": owner, "base": base, "revision": state["revision"]},
            )
            assert res.ok, res.text()
            page.goto(url)
            page.wait_for_selector("#wsDebug")
            if launch:
                agent_directory = None
                if keep_connection:
                    label = "Агент Конфигуратора" if designer_agent else "Агент ibsrv"
                    opened = label + " · открыто постоянное соединение с базой"
                    wait_api(page, url + "api/events", lambda result: any(
                        event["message"] == opened for event in result["entries"]
                    ), timeout=65)
                    agent_directory, = (runtime(workspace) / "tmp").glob("bt-platform-session-*")
                launch_scenario(page, owner, headers, url, src, agent_directory, designer_agent=designer_agent)
                assert not errors, errors
                browser.close()
                return
            check_density(page)
            page.locator("#wsApps button").filter(has_text="Проверка").click(button="right")
            page.locator("#wsMenu").get_by_text("Отладка…", exact=True).click()
            page.click("#dbgAdvanced summary")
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
            condition = page.locator("#dbgPoints [data-condition]")
            expect(condition).to_be_visible()
            assert condition.evaluate("e => e.getBoundingClientRect().width / parseFloat(getComputedStyle(e).fontSize) > 13")
            condition.click()
            page.keyboard.insert_text("Номер = 2")
            page.keyboard.press("Enter")
            expect(page.locator(".dbgConditional").first).to_be_visible()

            def edit_condition(target):
                target.click(button="right")
                page.locator("#wsMenu").get_by_role("menuitem", name="Редактировать условие").click()
                page.wait_for_selector("#dbgEditExpression .monaco-editor.focused")

            edit_condition(condition)
            page.keyboard.press("Backspace")
            page.click("#wsCancel")
            expect(condition).to_have_value("Номер = 2")
            edit_condition(page.locator("#dbgPoints [data-go]"))
            page.keyboard.press("Backspace")
            page.click("#wsApply")
            expect(condition).to_have_value("")
            expect(page.locator(".dbgPlain").first).to_be_visible()
            edit_condition(condition)
            page.keyboard.insert_text("Номер =")
            page.keyboard.press("Enter")
            page.keyboard.insert_text("3")
            page.click("#wsApply")
            expect(condition).to_have_value("Номер = 3")
            command("dbgShowWatch")
            entry = page.locator("#dbgExpression")
            entry.locator(".monaco-editor").click()
            for expression in ("Итог + Номер", "Итог", "Вложенный", "Набор", "Новый Массив"):
                page.keyboard.insert_text(expression)
                page.keyboard.press("Enter")
            expect(page.locator("#dbgWatchPanel [data-dbg-name]")).to_have_count(5)
            command("dbgCustom")
            page.click("#dbgAdvanced summary")
            page.click("#dbgRuleAdd")
            page.fill("#dbgRuleText", "Контрольная")
            page.keyboard.press("Enter")
            page.check("#dbgMeasureStart")
            page.click("#wsApply")
            expect(page.locator("#dbgStatus")).to_contain_text(f"Строка {STEP_LINE}", timeout=25000)
            expect(page.locator("#perspective button[value=debug]")).to_have_attribute("aria-pressed", "true")
            expect(page.locator('[data-dock-edge="left"] #navigator #tree')).to_be_visible()
            expect(page.locator('[data-dock-edge="bottom"] #dbgTargets [data-attach]').first).to_be_visible()
            for width in (1024, 2520, 1480):
                page.set_viewport_size({"width": width, "height": 920})
                assert page.locator("#dbgTargets .dbgBody").evaluate("e => e.scrollWidth <= e.clientWidth"), width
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

            def hover_value(name, expected):
                word = page.locator("#editor .view-line span").get_by_text(name, exact=True).first
                word.hover()
                tip = page.locator("#editor .monaco-hover:visible")
                expect(tip).to_contain_text(expected, timeout=5000)
                page.mouse.move(1, 1)
                expect(tip).not_to_be_visible()

            hover_value("Итог", "Итог = 3")
            hover_value("ТекстПробы", "Пример")
            hover_value("ФлагПробы", "Ложь")
            hover_value("Пустое", "Неопределено")
            hover_value("Ноль", "Ноль = 0")
            hover_value("Набор", "[9] = 9")
            expect(watch.locator("[data-value-row]")).to_have_count(5)

            def value_command(name, label):
                watch_row(name).locator("[data-dbg-name]").click(button="right")
                page.locator("#wsMenu").get_by_role("menuitem", name=label, exact=True).click()

            suggestions = page.locator("#wsDialog .suggest-widget.visible .monaco-list-row")

            def edit_watch(name):
                value_command(name, "Изменить выражение…")
                page.wait_for_selector("#dbgEditExpression .monaco-editor.focused")

            def suggest(prefix, expected, rows=suggestions):
                page.keyboard.press("Control+a")
                if prefix.endswith("."):
                    page.keyboard.insert_text(prefix[:-1])
                    page.keyboard.press(".")
                else:
                    page.keyboard.insert_text(prefix)
                    page.keyboard.press("Control+Space")
                expect(rows.filter(has_text=expected).first).to_be_visible()

            source = page.evaluate("editor.getValue()")
            inline = entry.locator(".suggest-widget.visible .monaco-list-row")
            entry.locator(".monaco-editor").click()
            suggest("Вложенный.", "Уровень", inline)
            page.keyboard.press("Enter")
            expect(entry.locator(".view-lines")).to_contain_text("Вложенный.Уровень")
            expect(watch_row("Вложенный.Уровень")).to_have_count(0)
            page.keyboard.press("Enter")
            expect(watch_row("Вложенный.Уровень")).to_have_count(1)
            expect(entry.locator(".view-lines")).to_have_text("")
            page.click('[data-panel="dbgPoints"]')
            edit_condition(condition)
            suggest("Вложенный.Уровень.", "Число")
            page.keyboard.press("Enter")
            expect(page.locator("#dbgEditExpression .view-lines")).to_contain_text("Вложенный.Уровень.Число")
            page.click("#wsCancel")
            expect(condition).to_have_value("Номер = 3")
            edit_condition(condition)
            page.keyboard.insert_text("Номер = 3 И Истина")
            with page.expect_response(
                lambda r: r.url.endswith("/api/debug") and r.request.post_data_json["op"] == "points"
            ) as updated:
                page.click("#wsApply")
            assert updated.value.ok
            assert updated.value.request.post_data_json["points"][0]["condition"] == "Номер = 3 И Истина"
            expect(condition).to_have_value("Номер = 3 И Истина")
            page.click('[data-panel="dbgStack"]')
            edit_watch("Итог + Номер")
            suggest("Вложенный.", "Уровень")
            suggest("Вложенный.Уровень.", "Число")
            page.keyboard.press("Enter")
            expect(page.locator("#dbgEditExpression .view-lines")).to_contain_text("Вложенный.Уровень.Число")
            suggest("Набор[0].", "Уровень")
            suggest("Набор.Колич", "Количество")
            suggest("СуммаПа", "СуммаПары")
            page.keyboard.press("Enter")
            expect(page.locator("#dbgEditExpression .view-lines")).to_contain_text("СуммаПары()")
            page.keyboard.press("Control+a")
            page.keyboard.insert_text("Итог + Номер + 1")
            page.click("#wsApply")
            expect(watch_row("Итог + Номер + 1").locator("td").nth(1)).to_have_text("7")
            assert page.evaluate("editor.getValue()") == source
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
            page.keyboard.press("Escape")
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
            with page.expect_popup() as opened:
                collections.locator(".panelDetach").click()
            detached = opened.value
            floating = detached.locator("#dbgCollections")
            resized = resize_column(detached, floating, 0, 55)
            floating.locator(".panelDetach").click()
            expect(collections).to_be_visible()
            collections.get_by_role("button", name="Показать ещё").click()
            expect(collections.locator("tbody tr")).to_have_count(52)
            expect(collections.locator("tbody tr").last.locator("td").nth(1)).to_have_text("51")
            value_command("Набор", "Показать значение в отдельном окне")
            check_collection_window(page, collections)
            assert abs(collections.locator("th").first.bounding_box()["width"] - resized) < 2
            watch_row("Новый Массив").locator("[data-dbg-name]").click()
            expect(collections).to_contain_text("Коллекция пуста")
            watch_row("Набор").locator("[data-dbg-name]").click()
            watch_row("Новый Массив").locator("[data-dbg-name]").click()
            expect(collections).to_contain_text("Коллекция пуста")
            resized = resize_column(page, watch, 0, 32)
            watch_row("Новый Массив").locator("[data-dbg-name]").dblclick()
            inline_edit = watch.locator(".dbgWatchEdit .monaco-editor")
            expect(inline_edit).to_be_visible()
            page.keyboard.press("Control+a")
            page.keyboard.insert_text("Номер + 5")
            page.keyboard.press("Enter")
            expect(watch_row("Номер + 5").locator("td").nth(1)).to_have_text("8")
            assert abs(watch.locator("th").first.bounding_box()["width"] - resized) < 2
            watch_row("Набор").click()
            watch_row("Номер + 5").click(modifiers=["Shift"])
            expect(watch.locator("tr.dbgSelected")).to_have_count(2)
            page.keyboard.press("Shift+Delete")
            expect(watch_row("Набор")).to_have_count(0)
            expect(watch_row("Номер + 5")).to_have_count(0)
            watch_row("Итог").click()
            page.keyboard.press("Control+a")
            expect(watch.locator("tr.dbgSelected")).to_have_count(4)
            watch_row("Итог").click()
            page.keyboard.press("Shift+ArrowDown")
            expect(watch.locator("tr.dbgSelected")).to_have_count(2)
            watch_row("Итог").locator("[data-dbg-name]").dblclick()
            expect(inline_edit).to_be_visible()
            page.keyboard.press("Control+a")
            page.keyboard.insert_text("100")
            page.keyboard.press("Escape")
            expect(inline_edit).not_to_be_visible()
            expect(watch_row("Итог").locator("td").nth(1)).to_have_text("3")
            command("dbgIn")
            expect(collections).to_contain_text("Выберите коллекцию в табло")
            expect(page.locator("#dbgStatus")).to_contain_text("Строка 20")
            expect(page.locator("#dbgLocals")).to_contain_text("Первый")
            expect(page.locator("[data-frame='0']")).to_contain_text("СуммаПары")
            page.evaluate("closeOwners([ownerTab(active)])")
            entry.locator(".monaco-editor").click()
            suggest("Перв", "Первый", inline)
            page.keyboard.press("Escape")
            page.keyboard.press("Control+a")
            page.keyboard.press("Backspace")
            edit_watch("Итог")
            suggest("СуммаПа", "СуммаПары")
            suggest("Перв", "Первый")
            page.click("#wsCancel")
            assert page.evaluate("active === null")
            page.click("[data-frame='1']")
            expect(page.locator("#dbgLocals")).to_contain_text("Номер")
            entry.locator(".monaco-editor").click()
            suggest("Ном", "Номер", inline)
            page.keyboard.press("Escape")
            edit_watch("Итог")
            suggest("Ном", "Номер")
            page.click("#wsCancel")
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
            hover_value("Итог", "Итог = 15")
            command("dbgMeasure")
            expect(page.locator(f'#dbgMeasurePanel tr[data-line="{STEP_LINE}"] td:nth-child(4)')).to_have_text(
                "5", timeout=15000
            )
            results = page.locator("#dbgResults")
            sorting = results.locator("th[aria-sort]").inner_text()
            resized = resize_column(page, results, 0, 35)
            assert results.locator("th[aria-sort]").inner_text() == sorting
            results.locator("th button").first.click()
            assert abs(results.locator("th").first.bounding_box()["width"] - resized) < 2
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
                command("dbgCustom")
                page.click("#dbgAdvanced summary")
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
            command("dbgCustom")
            page.click("#wsApply")
            expect(page.locator("#dbgStatus")).to_contain_text(f"Строка {STEP_LINE}", timeout=25000)
            expect(page.locator("#dbgTerminate")).to_be_enabled()
            address = page.request.post(url + "api/debug", headers=headers, data={"op": "state"}).json()["address"]
            command("dbgTerminate")
            page.click("dialog.question .yes")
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version", nargs="?", default="8.5.1.1529")
    parser.add_argument("--outside", action="store_true")
    parser.add_argument("--launch", action="store_true", help="Check IDE profiles, shortcuts and database sync")
    parser.add_argument("--keep-connection", action="store_true", help="Check launch with a persistent ibsrv agent")
    agents = parser.add_mutually_exclusive_group()
    agents.add_argument("--designer-agent", action="store_true", help="Check launch with a persistent Designer agent")
    agents.add_argument("--named-agent", action="store_true", help="Check persistent ibsrv with a named 1C user")
    agents.add_argument("--designer-batch", action="store_true", help="Check launch with batch Designer")
    args = parser.parse_args()
    keep_connection = args.keep_connection or args.designer_agent or args.named_agent
    with tempfile.TemporaryDirectory() as folder:
        exercise(Path(folder), args.version, outside=args.outside, launch=args.launch or keep_connection or args.designer_batch,
                 keep_connection=keep_connection, designer_agent=args.designer_agent or args.designer_batch, named_agent=args.named_agent)
    print("HTTP debugger OK")
