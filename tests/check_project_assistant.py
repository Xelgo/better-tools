"""Browser acceptance for creation and import with a disposable file infobase."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

sys.path.insert(0, "ZCode/packages/desktop/one-c")
sys.path.insert(0, ".tools")
from playwright.sync_api import expect, sync_playwright
from metadata import xml
from platform1c import Platform, installed
from reader_processes import bind_reader_lifetime


def choose_base(page):
    page.fill("#wsBase", "чебн")
    expect(page.locator("#wsBaseOptions [role=option]")).to_have_count(1)
    page.press("#wsBase", "Enter")
    expect(page.locator("#wsLabel")).to_have_value("Учебная")
    page.locator("#wsConnection:not([open]) summary").click()


def check_extension_list(page):
    import projects
    import reader_processes
    from storage import temporary_directory

    started, finished = threading.Event(), threading.Event()

    def delayed(platform, base):
        with temporary_directory() as tmp:
            started.set()
            try:
                reader_processes.run_batch([sys.executable, "-I", "-c", "import time; time.sleep(15)"], cwd=tmp)
            finally:
                finished.set()
        return ["ПозднийОтвет"]

    read = page.locator("#wsReadExtensions")
    with patch.object(projects, "list_extensions", delayed):
        for start, stop in ((lambda: page.uncheck("#wsEngine"), read.click),
                            (read.click, lambda: page.fill("#wsUser", "Другой"))):
            started.clear()
            finished.clear()
            start()
            assert started.wait(3)
            expect(read).to_have_text("Остановить")
            expect(page.locator("#wsExtensions")).to_contain_text("1 с")
            assert page.request.get(page.url + "api/workspace", timeout=2000).ok
            stop()
            assert finished.wait(3)
            expect(read).to_have_text("Обновить список")
            expect(page.locator("#wsApply")).to_be_enabled()
    page.fill("#wsUser", "")
    with patch("project_setup.export", side_effect=AssertionError("Выгрузка при чтении списка")):
        with patch("project_setup.EXTENSION_TIMEOUT", 0.01):
            read.click()
            expect(page.locator("#wsError")).to_contain_text("Запрос остановлен")
            expect(page.locator("#wsApply")).to_be_enabled()
        read.click()
        expect(page.locator("#wsExtensions tbody label")).to_have_text(["Пример"], timeout=65000)
        expect(page.locator("#wsError")).to_be_empty()


def first_import(area, browser, env):
    from app import Dump, Handler, ThreadingHTTPServer, Workspace
    import project_setup
    import reader_processes

    area.mkdir()
    release = threading.Event()
    entered = threading.Event()
    export = project_setup.export

    def paused_export(*args, **kwargs):
        assert args[2] == area / "Первый/cf", args[2]
        entered.set()
        assert release.wait(20), "Мастер не вернул управление во время выгрузки"
        return export(*args, **kwargs)

    with patch.dict(os.environ, env), ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.workspace = Workspace(Dump(area))
        server.writer = threading.Lock()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        page = browser.new_page()
        page.set_default_timeout(6000)
        try:
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#projectAssistant").get_by_text("Импорт конфигурации", exact=False).click()
            with patch("projects.list_extensions", return_value=["Пример"]) as initial:
                choose_base(page)
                expect(page.locator("#wsAllExtensions")).to_be_visible()
                initial.assert_called_once()
            check_extension_list(page)
            # Exercise the real queue and cancellation without waiting hours for a large dump.
            batch = reader_processes.run_batch
            timeouts = []

            def slow_dump(args, **kwargs):
                if "/DumpConfigToFiles" in args:
                    timeouts.append(kwargs.get("timeout"))
                    args = [sys.executable, "-I", "-c", "import time; time.sleep(30)"]
                return batch(args, **kwargs)

            page.fill("#wsLabel", "Первый")
            with patch.object(reader_processes, "run_batch", slow_dump):
                page.click("#wsApply")
                expect(page.locator("#processSteps")).to_contain_text("/DumpConfigToFiles", timeout=45000)
                page.get_by_role("button", name="Остановить операцию").click()
                expect(page.locator("#processState")).to_have_text("Отменено")
            assert timeouts == [None], timeouts
            assert not (area / "Первый").exists() and not server.workspace.view()["projects"]
            page.locator("#projectAssistant").get_by_text("Импорт конфигурации", exact=False).click()
            choose_base(page)
            page.check("#wsEngine")
            expect(page.locator("#wsBind")).to_be_checked()
            expect(page.locator("#wsWorkEngine")).not_to_be_checked()
            page.check("#wsWorkEngine")
            page.fill("#wsLabel", "Недопустимое/имя")
            page.click("#wsApply")
            expect(page.locator("#wsError")).not_to_be_empty()
            page.fill("#wsLabel", "Первый")
            with patch.object(project_setup, "export", paused_export):
                page.click("#wsApply")
                assert entered.wait(45)
                expect(page.locator("#wsDialog")).to_be_hidden()
                expect(page.locator("#processes")).to_be_visible()
                expect(page.locator("#processSteps")).to_contain_text("ibcmd config export")
                assert not page.request.get(page.url + "api/workspace", timeout=3000).json()["projects"]
                page.click("#closeProcesses")
                page.click("#toggleProcesses")
                page.reload()
                expect(page.locator("#processState")).to_have_text("Выполняется")
                release.set()
                expect(page.locator("#processState")).to_have_text("Готово", timeout=90000)
                expect(page.locator(".projectRow")).to_have_count(1)
                expect(page.locator("#projectAssistant")).to_be_hidden()
                first = server.workspace.view()
                assert first["apps"][0]["owner"] == first["projects"][0]["id"]
            page.click("#addProject")
            page.click("#wsAssistant")
            page.click("#wsDatabaseImport")
            choose_base(page)
            page.check("#wsEngine")
            page.fill("#wsLabel", "Повтор")
            release.clear()

            def failed_export(*args, on_return, **kwargs):
                assert release.wait(20)
                on_return(17)
                raise ValueError("Сбой выгрузки")

            with patch.object(project_setup, "export", failed_export):
                page.click("#wsApply")
                expect(page.locator("#wsDialog")).to_be_hidden()
                page.click("#config")
                expect(page.locator("#objectPage")).to_be_visible()
                expect(page.locator("#processState")).to_have_text("Выполняется")
                release.set()
                expect(page.locator("#processError")).to_contain_text("Сбой выгрузки", timeout=45000)
                expect(page.locator("#processSteps .processCode")).to_have_text(["17", "0"])
                expect(page.locator("#objectPage")).to_be_visible()
            assert len(server.workspace.view()["projects"]) == 1
            assert not (area / "Повтор").exists()
            page.click("#addProject")
            page.click("#wsAssistant")
            page.click("#wsDatabaseImport")
            choose_base(page)
            page.uncheck("#wsImportConfiguration")
            page.wait_for_selector("#wsAllExtensions", timeout=90000)
            page.check("#wsAllExtensions")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            expect(page.locator("#processState")).to_have_text("Готово", timeout=90000)
            linked = server.workspace.view()
            config, extension = linked["projects"]
            assert extension["owner"] == config["id"] and len(linked["apps"]) == 1
            assert linked["apps"][0]["updates"] == [config["id"], extension["id"]]
            app_id = linked["apps"][0]["id"]
            ws = server.workspace
            ws.change(dict(op="run", id=app_id, command="update", confirm=app_id, revision=linked["revision"]))
            for _ in range(900):
                if not ws.busy():
                    break
                page.wait_for_timeout(100)
            job = ws.platform.progress
            assert job["state"] == "done" and "Нет изменений" in job["message"], job
            commands = [row["command"] for row in job["process"]["steps"] if row.get("command")]
            assert commands == ["ibcmd config generation-id", "ibcmd config generation-id --extension"], commands
        finally:
            release.set()
            page.close()
            server.shutdown()
            thread.join()
            server.workspace.close()


def exercise(root, pw, platform_version):
    version, folder = next((v, f) for v, f in installed().items() if v.startswith(platform_version))
    area = root / "work"
    area.mkdir()
    db = root / "db"

    def ib(*args):
        subprocess.run([folder / "ibcmd.exe", *args, f"--db-path={db}", f"--data={root}/data"],
                       cwd=root, capture_output=True, timeout=90, check=True)

    ib("infobase", "create")
    ib("extension", "create", "--name=Пример", "--name-prefix=ПР_")
    ini = root / "1C/1CEStart/ibases.v8i"
    ini.parent.mkdir(parents=True)
    ini.write_text(f'[Учебная]\nConnect=File="{db}";\nVersion={version}\n', "utf-8-sig")
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile"), APPDATA=str(root), ONEC_NO_LSP="1")
    subprocess.run([sys.executable, "-I", "starter/workspace.py", "settings", area, "--hash-threads", "3"],
                   env=env, check=True, capture_output=True)
    proc = subprocess.Popen([sys.executable, "-B", "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py",
                             area, "--port", "0"], stdout=subprocess.PIPE, text=True, env=env)
    browser = pw.chromium.launch(channel="msedge")
    try:
        first_import(root / "empty", browser, env)
        page = browser.new_page(viewport={"width": 900, "height": 540})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(proc.stdout.readline().strip())
        page.wait_for_selector("#projectAssistant")
        page.set_default_timeout(8000)

        def state():
            return page.request.get(page.url + "api/workspace").json()

        def finish():
            page.click("#wsApply")
            page.wait_for_function("!wsDialog.open || wsError.textContent", timeout=120000)
            assert not page.locator("#wsError").text_content(), page.locator("#wsError").text_content()

        def assistant():
            page.click("#addProject")
            page.click("#wsAssistant")

        page.locator("#projectAssistant").screenshot(path=".tools/assistant.png")
        for i, (kind, name) in enumerate([("configuration", "Склад"), ("extension", "Скидки")]):
            if i:
                assistant()
            choice = page.locator(f'[data-create="{kind}"]:visible')
            symbol = ["Workspace", "Extension"][i]
            expect(choice.locator(f"svg.{symbol} use")).to_have_count(1)
            choice.click()
            page.fill("#wsName", name)
            page.fill("#wsSynonym", "Заказы & скидки")
            page.fill("#wsComment", "Проверка")
            page.select_option("#wsVersion", version)
            if i:
                page.select_option("#wsParent", "main")
            if i == 1:
                page.fill("#wsPrefix", "СК_")
                page.locator("#wsDialog").screenshot(path=".tools/assistant-new.png")
            finish()
            project = state()["projects"][-1]
            assert project["label"] == name and project["owner"] == ("main" if i else "")
            path = Path(project["path"])
            obj = xml(path / "Configuration.xml")[0]
            assert obj.findtext("Properties/Name") == name
            assert obj.findtext("Properties/Synonym/item/content") == "Заказы & скидки"
            assert obj.findtext("Properties/Comment") == "Проверка"
            if i == 1:
                assert obj.findtext("Properties/NamePrefix") == "СК_"
        assistant()
        page.click('[data-create="configuration"]:visible')
        page.fill("#wsName", "Склад")
        page.click("#wsApply")
        expect(page.locator("#wsError")).not_to_be_empty()
        page.click("#wsCancel")
        assert len(state()["projects"]) == 2
        assistant()
        page.click("#wsDatabaseImport:visible")
        expect(page.locator("#wsEngine")).to_be_disabled()
        expect(page.locator("#wsExisting, #wsBaseFilter, #wsConfirmSwitch")).to_have_count(0)
        page.fill("#wsBase", str(db))
        page.locator("#wsBaseOptions [role=option]").click()
        page.click("#wsConnection summary")
        expect(page.locator("#wsPassword")).to_be_visible()
        page.uncheck("#wsEngine")
        page.uncheck("#wsWorkEngine")
        page.check("#wsWindowsAuth")
        expect(page.locator("#wsPassword")).to_be_hidden()
        page.check("#wsEngine")
        expect(page.locator("#wsWindowsAuth")).to_be_hidden()
        expect(page.locator("#wsPassword")).to_have_attribute("type", "password")
        page.fill("#wsPassword", os.urandom(16).hex())
        page.click("#wsReadExtensions")
        expect(page.locator("#wsError")).to_contain_text("имя пользователя")
        page.fill("#wsBase", "Нет такой базы")
        expect(page.locator("#wsApply")).to_be_disabled()
        page.fill("#wsBase", "Учебная")
        page.press("#wsBase", "Enter")
        # Wait for the saved choice before attempting to toggle the checkbox.
        expect(page.locator("#wsEngine")).to_be_enabled()
        page.check("#wsEngine")
        expect(page.locator("#wsPassword")).to_have_value("")
        page.select_option("#wsVersion", version)
        page.fill("#wsLabel", "Демо")
        page.check("#wsWorkEngine")
        expect(page.locator("#wsHashThreads")).to_have_count(0)
        # This account just failed. Selecting the same base must not retry it automatically.
        expect(page.locator("#wsReadExtensions")).to_have_text("Обновить список")
        page.click("#wsReadExtensions")
        page.wait_for_selector("#wsExtensions input[type=checkbox]", timeout=90000)
        page.fill("#wsUser", "Проверка")
        expect(page.locator("#wsExtensions")).to_be_empty()
        page.click("#wsReadExtensions")
        expect(page.locator("#wsError")).to_contain_text("Не удалось войти в базу", timeout=65000)
        expect(page.locator("#wsExtensions tbody label")).to_have_count(0)
        page.fill("#wsUser", "")
        page.click("#wsReadExtensions")
        expect(page.locator("#wsExtensions tbody label")).to_have_text(["Пример"], timeout=65000)
        expect(page.locator("#wsError")).to_be_empty()
        page.check("#wsExtensions tbody input[type=checkbox]")
        expect(page.locator("#wsExtensions th")).to_have_text(["Имя расширения", "Имя проекта"])
        extension = page.get_by_label("Имя проекта расширения")
        for invalid in (" ", "склад", " ПРИМЕР "):
            page.fill("#wsLabel", invalid)
            expect(page.locator("#wsApply")).to_be_disabled()
        page.fill("#wsLabel", "Демо")
        extension.fill(" СКИДКИ ")
        expect(page.locator("#wsExtensions")).to_contain_text("уже есть в рабочей области")
        expect(page.locator("#wsApply")).to_be_disabled()
        page.uncheck("#wsAllExtensions")
        expect(page.locator("#wsApply")).to_be_enabled()
        page.uncheck("#wsImportConfiguration")
        expect(page.locator("#wsApply")).to_be_disabled()
        page.check("#wsAllExtensions")
        expect(page.locator("#wsApply")).to_be_disabled()
        page.check("#wsImportConfiguration")
        extension.fill("Пример")
        before = state()
        body = dict(op="databaseImport", revision=before["revision"], label="Демо", path=str(area),
                    base=dict(before["bases"][0], version=version), extensions=[])
        for change, error in [
            (dict(extensions=[dict(name="Пример", label="скидки")]), "уже есть в рабочей области"),
            (dict(extensions=[dict(name="Пример", label="демо")]), "нескольких проектов"),
            (dict(importConfiguration=False), "хотя бы одно расширение"),
            (dict(label=" "), "имя проекта"),
            (dict(id="main", confirm="main"), "новые проекты"),
        ]:
            response = page.request.post(page.url + "api/workspace", data={**body, **change},
                                         headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"})
            assert not response.ok and error in response.json()["error"], response.text()
            assert state()["revision"] == before["revision"] and not (area / "Демо").exists()
        page.click("#wsConnection summary")
        page.set_viewport_size({"width": 1100, "height": 820})
        page.locator("#wsDialog").screenshot(path=".tools/assistant-import.png")
        page.set_viewport_size({"width": 900, "height": 540})
        finish()
        expect(page.locator("#processes")).to_be_visible()
        expect(page.locator("#processState")).to_have_text("Готово", timeout=90000)
        expect(page.locator("#processSteps")).to_contain_text("Пример")
        expect(page.locator("#processSteps")).not_to_contain_text("Перенос файлов в проект")
        expect(page.locator("#processSteps")).to_contain_text("Потоков: 3")
        expect(page.locator("#processSteps .processCode")).to_have_text(["0"] * 6)
        expect(page.locator("#processSteps")).to_contain_text("ibcmd config generation-id --extension")
        expect(page.locator(".projectRow")).to_have_count(6)
        data = state()
        assert len(data["projects"]) == 6 and data["projects"][-1]["owner"] == data["projects"][-2]["id"]
        assert all("hashThreads" not in p for p in data["projects"])
        assert data["apps"][0]["owner"] == data["projects"][-2]["id"]
        assert data["apps"][0]["updates"] == [p["id"] for p in data["projects"][-2:]]
        assert data["apps"][0]["base"]["folder"] == str(db)
        assert data["apps"][0]["base"]["useStandalone"] is True
        app = data["apps"][0]
        short_version = version.rsplit(".", 1)[0]
        saved = page.request.post(
            page.url + "api/workspace",
            headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"},
            data=dict(op="bind", id=app["id"], owner=app["owner"], revision=data["revision"],
                      base=dict(app["base"], version=short_version)),
        )
        assert saved.ok, saved.text()
        page.reload()
        expect(page.locator(".projectRow")).to_have_count(6)
        assistant()
        page.click("#wsExternalImport:visible")
        page.fill("#wsPath", str(area))
        page.click("#wsApply")
        expect(page.locator(".wsCandidate")).to_have_count(2)
        page.click("#wsCancel")
        ib("extension", "create", "--name=Дополнение", "--name-prefix=ДП_")
        assistant()
        page.click("#wsDatabaseImport:visible")
        choose_base(page)
        expect(page.locator("#wsHashThreads")).to_have_count(0)
        expect(page.locator("#wsEngine")).to_be_checked()
        expect(page.locator("#wsVersion")).to_have_value(version)
        page.uncheck("#wsEngine")
        page.uncheck("#wsWorkEngine")
        page.check("#wsWindowsAuth")
        page.fill("#wsLabel", "Демо")
        page.uncheck("#wsImportConfiguration")
        expect(page.locator("#wsLabel")).to_be_hidden()
        expect(page.locator("#wsBind")).to_be_hidden()
        page.wait_for_selector("#wsExtensions input[type=checkbox]", timeout=90000)
        page.check("#wsAllExtensions")
        expect(page.locator("#wsApply")).to_be_disabled()
        page.locator("#wsExtensions tr").filter(has_text="Пример").get_by_label("Имя проекта расширения").fill("Отдельное")
        expect(page.locator("#wsApply")).to_be_enabled()
        before = state()
        request = dict(op="databaseImport", importConfiguration=False, path=str(area), revision=before["revision"],
                       base=app["base"], extensions=[dict(name="Дополнение", label="Дополнение")])
        for owner in ("", data["projects"][1]["id"]):
            response = page.request.post(page.url + "api/workspace", data=dict(request, owner=owner),
                                         headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"})
            assert not response.ok and "основную конфигурацию" in response.json()["error"], response.text()
        page.click("#wsApply")
        picker = page.locator("#wsOwnerDialog")
        expect(picker).to_be_visible()
        expect(picker.get_by_role("radio")).to_have_count(2)
        expect(picker.get_by_role("button", name="Импорт")).to_be_disabled()
        picker.get_by_role("button", name="Отмена").click()
        expect(picker).to_have_count(0)
        expect(page.locator("#wsExtensions tbody input:checked")).to_have_count(2)
        assert before["revision"] == state()["revision"] and not (area / "Дополнение").exists()
        page.click("#wsApply")
        picker.get_by_role("radio", name="Склад", exact=True).check()
        picker.screenshot(path=".tools/assistant-owner.png")
        picker.get_by_role("button", name="Импорт").click()
        expect(page.locator("#wsDialog")).to_be_hidden()
        expect(page.locator("#processes")).to_be_visible()
        expect(page.locator("#processState")).to_have_text("Готово", timeout=90000)
        expect(page.locator("#processSteps")).to_contain_text("1cv8 DESIGNER /DumpConfigToFiles")
        expect(page.locator("#processSteps .processCode")).to_have_text(["0"] * 6)
        expect(page.locator("#processSteps")).to_contain_text("/GetConfigGenerationID -Extension")
        # The navigator only renders rows inside its viewport.
        page.set_viewport_size({"width": 1100, "height": 1000})
        page.click("#collapse")
        expect(page.locator('.projectRow[title*="Отдельное"]')).to_have_count(1)
        updated = state()
        assert len(updated["projects"]) == 8 and len(updated["apps"]) == 1
        assert updated["apps"][0]["id"] == app["id"]
        assert updated["apps"][0]["base"]["version"] == short_version
        assert updated["apps"][0]["base"]["useStandalone"]
        assert updated["projects"][:-2] == data["projects"]
        assert (area / "Демо/cf/Configuration.xml").is_file()
        assert {p["label"] for p in updated["projects"][-2:]} == {"Отдельное", "Дополнение"}
        for linked in updated["projects"][-2:]:
            assert linked["kind"] == "extension" and linked["owner"] == data["projects"][0]["id"]
            assert Path(linked["path"]) == area / linked["label"]
        page.reload()
        expect(page.locator(".projectRow")).to_have_count(8)
        platform = Platform()
        originals = {}
        for project in data["projects"][2:4]:
            result = platform.build_external(Path(project["path"]), data["apps"][0]["base"])
            # Generated files are private. Only explicitly exported fixtures should be discoverable.
            exported = area / "Внешние" / result.name
            exported.parent.mkdir(exist_ok=True)
            exported.write_bytes(result.read_bytes())
            originals[exported] = result.read_bytes()
        platform.close()
        assistant()
        page.click("#wsExternalImport:visible")
        page.fill("#wsPath", str(area))
        page.uncheck("#wsRecursive")
        page.click("#wsApply")
        expect(page.locator("#wsFields")).to_contain_text("не найдено")
        page.click("#wsBack")
        page.click("#wsApply")
        expect(page.locator(".wsCandidate input[type=checkbox]:checked")).to_have_count(2)
        page.select_option("#wsVersion", version)
        page.click("#wsNone")
        expect(page.locator("#wsApply")).to_be_disabled()
        page.click("#wsAll")
        finish()
        assert len(state()["projects"]) == 10
        # Only visible rows are rendered in the virtualized tree.
        page.click("#collapse")
        expect(page.locator(".projectRow")).to_have_count(10)
        for project in state()["projects"][-2:]:
            original = Path(project["source"])
            assert original.read_bytes() == originals[original]
            assert Path(project["path"]).is_relative_to(area / "processors")
        assert not errors, errors
        print("Navigator assistant, four Designer project types, database with extension, external scan OK")
    finally:
        browser.close()
        proc.terminate()
        proc.wait()


if __name__ == "__main__":
    bind_reader_lifetime()
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        exercise(Path(tmp), pw, sys.argv[1] if len(sys.argv) > 1 else "8.3.27.")
