"""Two real child processes and a background index in one disposable workspace, via Edge."""

import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [".tools", "ide/packages/desktop/one-c"]
import reader_processes
from app import Dump, Handler, ThreadingHTTPServer, Workspace
from infobase_sync import Update
from metadata_merge import Comparison
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch, wait_for_ide


def check_position(page, title):
    expect(page.locator(".processChain[data-selected] + #processDetails")).to_be_visible()
    assert title.evaluate("""button => {
        const row = button.parentElement
        const details = row.nextElementSibling
        const next = details.nextElementSibling
        const box = details.getBoundingClientRect()
        return details.id === "processDetails" && Math.abs(row.getBoundingClientRect().bottom - box.top) < 1 &&
            (!next || box.bottom <= next.getBoundingClientRect().top + 1)
    }""")


def check_debug_progress(page, ws):
    read_cache = threading.Event()
    read_database = threading.Event()

    def snapshot(project, control):
        assert read_cache.wait(12), "Cache was not released"
        return {"Configuration.xml": "same"}

    def inspect(update, folder, base, out, activity, *, indexes, status_only):
        assert status_only is True
        while not read_database.wait(0.05):
            activity.control.check()
        return {"": "new"}

    def start(*, expand=True):
        with page.expect_response(lambda r: r.url.endswith("/api/workspace") and r.request.method == "POST"
                                  and r.request.post_data_json.get("command") == "debugCheck") as response:
            page.keyboard.press("F5")
        chain = response.value.json()["selectedChain"]
        row = page.locator(f'.processChain[data-chain="{chain}"]')
        if expand:
            row.locator(".chainSelect").click()
        return row

    baseline = {"version": "old", "index": object(), "files": {"Configuration.xml": "same"}}
    count = page.locator("#processCount")
    current = page.locator('#processSteps .processRow[data-state="running"]')
    with patch.object(Update, "saved", return_value=baseline) as saved, \
            patch.object(ws.sources, "snapshot", side_effect=snapshot), patch.object(Update, "inspect", inspect):
        try:
            start()
            expect(current).to_contain_text("Получение контрольных сумм исходников")
            expect(count).to_have_text("Этапов выполнено 0 из 2")
            read_cache.set()
            expect(current).to_contain_text("Сверка версий базы")
            expect(count).to_have_text("Этапов выполнено 1 из 2")
            read_database.set()
            expect(page.locator("#wsApply")).to_have_text("Обновить и запустить")
            expect(count).to_have_text("Этапов выполнено 2 из 2")
            page.click("#wsCancel")

            read_database.clear()
            row = start()
            expect(current).to_contain_text("Сверка версий базы")
            row.locator(".chainStop").click()
            expect(row).to_have_attribute("data-state", "cancelled")
            expect(count).to_have_text("Этапов выполнено 1 из 2")
            expect(page.locator("#processSteps [data-state=cancelled]")).to_contain_text("Сверка версий базы")

            saved.return_value = {}
            row = start(expand=False)
            expect(page.locator("#wsApply")).to_have_text("Обновить и запустить")
            page.click("#wsCancel")
            row.locator(".chainSelect").click()
            expect(count).to_have_text("Этапов выполнено 1 из 1")
            expect(page.locator("#processSteps")).not_to_contain_text("Сверка версий базы")
        finally:
            read_cache.set()
            read_database.set()


def check_cleanup(page):
    page.clock.install()
    now = page.evaluate("Date.now() / 1000")
    def item(key, state):
        return dict(chainId=key, state=state, bsl=True, message=key, missing=state == "error",
                    process=dict(title=key, started=now-5, ended=now, steps=[], done=1, total=1))

    rows = [item("install", "done"), item("start", "error"), item("scan", "done")]
    def publish():
        page.evaluate("bslProcesses => projects.progress({state:'idle', message:'', chains:[], bslProcesses})", rows)

    publish()
    clear = page.get_by_role("menuitem", name="Очистить", exact=True)
    scan = page.locator('.processChain[data-chain="scan"]')
    page.emulate_media(reduced_motion="reduce")
    scan.locator(".chainSelect").click()
    assert page.locator("#processDetails").evaluate("el => !el.getAnimations().length")
    scan.click(button="right")
    clear.click()
    expect(page.locator("#processDetails")).to_be_hidden()
    page.clock.fast_forward(59000)
    publish()
    expect(scan).to_have_count(0)
    expect(page.locator(".processChain")).to_have_count(2)
    page.clock.fast_forward(1100)
    expect(page.locator(".processChain")).to_have_count(1)
    error = page.locator('.processChain[data-chain="start"]')
    expect(error).to_contain_text("Не установлен")
    error.click(button="right")
    clear.click()
    publish()
    expect(page.locator("#processEmpty")).to_be_visible()
    expect(page.locator("#wsProgress")).to_be_hidden()
    rows[1]["process"]["started"] = now + 61
    publish()
    expect(error).to_be_visible()


def exercise(tmp, browser):
    src = tmp / "src"
    src.mkdir()
    (src / "Configuration.xml").write_text(
        '<MetaDataObject><Configuration><Properties><Name>Example</Name></Properties>'
        '<ChildObjects/></Configuration></MetaDataObject>', "utf8")
    ws = Workspace(Dump(src), tmp / "profile/workspace.json")
    ws.platform.versions = {"1.0": tmp}
    apps = []
    for name in ("Первая", "Вторая"):
        folder = tmp / name
        folder.mkdir()
        (folder / "1Cv8.1CD").touch()
        apps.append(ws.change({"revision": ws.state["revision"], "op": "bind", "owner": "main",
                               "base": {"name": name, "kind": "file", "folder": str(folder)}})["apps"][-1])

    indexing = threading.Event()
    completed = []
    children = {}
    errors = []

    def index(project, folder, activity, *, background, threads):
        assert threads == ws.hash_threads
        activity.step("Контрольные суммы")
        activity.files(2, 10)
        indexing.set()
        if not activity.control.stopped.wait(35):
            raise AssertionError("Cache did not receive stop")
        activity.control.check()

    def before(update, folder, base, activity):
        name = base["name"]
        activity.step("Проверка " + name)
        signal = tmp / (name + ".ready")
        children[name] = activity.control
        reader_processes.run_batch([sys.executable, "-c",
            "import pathlib,sys,time; p=pathlib.Path(sys.argv[1])\nwhile not p.exists(): time.sleep(.02)", signal])
        completed.append(name)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, \
            patch("source_guard.project_hashes", side_effect=index), \
            patch.object(Update, "before", before), patch.object(Update, "prepare", return_value=[]):
        server.workspace = ws
        server.writer = ws.writer
        threading.Thread(target=server.serve_forever, daemon=True).start()
        page = browser.new_page(viewport={"width": 1220, "height": 760})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(8000)
        try:
            ws.start_guard()
            assert indexing.wait(5)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            for app in apps:
                page.locator("#wsApps button").filter(has_text=app["base"]["name"]).click(button="right")
                page.get_by_role("menuitem", name="Обновить", exact=True).click()
                page.wait_for_function("n => document.querySelectorAll('.processChain').length === n",
                                       arg=apps.index(app) + 2)
            page.reload()
            expect(page.locator(".processChain")).to_have_count(3)
            wait_for_ide(page)
            if not page.locator("#processes").is_visible():
                page.click("#toggleProcesses")
            rows = page.locator(".processChain")
            first, second, cache = [rows.filter(has_text=s) for s in ("Первая", "Вторая", "Кеш")]
            expect(page.locator("#wsProgress")).to_have_text("Выполняется · 3")
            details = page.locator("#processDetails")
            expect(page.locator("#processHistory")).to_be_hidden()
            expect(page.locator("#processMessages")).to_be_hidden()
            expect(page.locator('.chainSelect[aria-expanded="false"]')).to_have_count(3)
            first.click(button="right")
            expect(page.get_by_role("menuitem", name="Очистить", exact=True)).to_have_count(0)
            first_title, second_title = [row.locator(".chainSelect") for row in (first, second)]
            first_title.locator("strong").click()
            expect(details).to_be_visible()
            expect(page.locator("#processSteps")).to_contain_text("Проверка Первая")
            check_position(page, first_title)
            second_title.press("Enter")
            expect(first_title).to_have_attribute("aria-expanded", "false")
            expect(second_title).to_have_attribute("aria-expanded", "true")
            expect(page.locator("#processSteps")).to_contain_text("Проверка Вторая")
            check_position(page, second_title)
            second_title.press("Space")
            expect(second_title).to_have_attribute("aria-expanded", "false")
            expect(details).to_be_hidden()
            second_title.locator("strong").click()
            expect(details).to_be_visible()
            expect(page.locator("#processSteps")).to_contain_text("Проверка Вторая")
            page.screenshot(path=ws.runtime / "chains.png")
            one, two = (children[name].process for name in ("Первая", "Вторая"))
            assert one.poll() is None and two.poll() is None
            token = children["Первая"].token
            first.locator(".chainStop").click()
            assert one.wait(2) != 0
            expect(first).to_contain_text("Отменено")
            expect(page.locator("#wsProgress")).to_have_text("Выполняется · 2")
            expect(page.locator("#processTitle")).to_contain_text("Вторая")
            expect(second_title).to_have_attribute("aria-expanded", "true")
            expect(details).to_be_visible()
            assert two.poll() is None and not ws.sources.projects["main"].initialized.is_set()
            try:
                ws.change({"op": "stopOperation", "revision": ws.state["revision"], "token": token})
            except ValueError:
                pass
            else:
                raise AssertionError("Late stop accepted")
            check_position(page, second_title)
            cache.locator(".chainStop").click()
            expect(cache).to_contain_text("Отменено")
            assert ws.sources.worker.is_alive() and not ws.sources.projects["main"].reusable
            assert two.poll() is None and ws.sources.snapshot(ws.state["projects"][0]) is None
            (tmp / "Вторая.ready").touch()
            expect(second).to_contain_text("Готово")
            expect(page.locator("#wsProgress")).to_have_text("Команда выполнена")
            assert completed == ["Вторая"], completed

            def compare(update, folder, base, activity):
                view = Comparison(update.revision, "База · " + base["name"])
                view.update = update
                return view

            with patch.object(Update, "compare_only", compare):
                for app in apps:
                    ws.change({"op": "run", "revision": ws.state["revision"], "id": app["id"],
                               "command": "update", "syncMode": "compare"})
                    deadline = time.monotonic() + 3
                    while ws.busy() and time.monotonic() < deadline:
                        time.sleep(.01)
                    assert not ws.busy()
            page.reload()
            expect(page.locator(".processChain")).to_have_count(3)
            wait_for_ide(page)
            if not page.locator("#processes").is_visible():
                page.click("#toggleProcesses")
            expect(first).to_contain_text("Требуется сравнение")
            expect(second).to_contain_text("Требуется сравнение")
            expect(details).to_be_hidden()
            expect(page.locator("#mergeDialog")).to_be_hidden()
            first.locator(".chainStop").click()
            expect(first).to_have_count(0)
            expect(page.locator("#mergeDialog")).to_be_visible()
            expect(page.locator("#mergeSource")).to_have_text("База · Вторая")
            page.click("#mergeCancel")
            expect(second).to_have_count(0)
            check_debug_progress(page, ws)
            check_cleanup(page)
            assert not errors, errors
        finally:
            for name in ("Первая", "Вторая"):
                (tmp / (name + ".ready")).touch()
            page.close()
            server.shutdown()
            ws.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw, \
            patch.dict(os.environ, ONEC_NO_LSP="1", ZCODE_DATA_BASE_DIR=tmp, APPDATA=tmp):
        exercise(Path(tmp).resolve(), launch(pw))
    print("Independent chains OK")
