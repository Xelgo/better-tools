"""Real Designer and Edge on disposable, unregistered source and file base."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
from platform1c import installed
from playwright.sync_api import expect, sync_playwright
from project_setup import run
from creation import catalog, create
from metadata import Dump, Support, xml


def reread(page):
    """The button by hand: wait for the window's own reading, then read again."""
    read = page.locator("#wsReadExtensions")
    expect(read).to_have_text("Обновить список")
    reads = int(read.get_attribute("data-reads") or 0)
    page.click("#wsReadExtensions")
    # The button stops a running attempt instead of reading: the count shows which happened.
    expect(read).to_have_attribute("data-reads", str(reads + 1))


def check_extension_description(root, local, project, ib, page, open_update):
    incoming = root / "extension-description"
    extension = "--extension=Пример"
    ib("config", "export", extension, incoming)

    def create_object(folder, kind, name):
        dump = Dump(folder)
        return create(dump, dict(kind=kind, name=name, revision=catalog(dump)["revision"]), ValueError)

    for folder, module in ((local, "LocalCode"), (incoming, "BaseCode")):
        create_object(folder, "CommonModule", module)
        create_object(folder, "Role", "TestRole")
    ib("config", "import", extension, incoming)
    ib("config", "apply", extension, "--force")

    config = local / "Configuration.xml"
    uid = xml(config)[0].get("uuid")
    config.write_bytes(config.read_bytes().replace(uid.encode(), str(uuid4()).encode(), 1))

    def compare(command="Полное сравнение с базой"):
        open_update(command)
        page.select_option("#wsSyncTarget", project["id"])
        page.click("#wsApply")
        expect(page.locator("#mergeDialog")).to_be_visible(timeout=80000)

    rows = page.locator(".mergeRow.leaf")
    descriptions = rows.filter(has=page.get_by_role("checkbox", name="Принять · Описание", exact=True))
    root_row = descriptions.filter(has_text=xml(incoming / "Configuration.xml")[0].get("uuid"))
    role = local / "Roles/TestRole.xml"
    role_row = descriptions.filter(has_text=xml(incoming / "Roles/TestRole.xml")[0].get("uuid"))
    compare("Обновить расширение…")
    expect(page.locator("#mergeResume")).to_be_visible()
    for row in (root_row, role_row):
        expect(row.locator("input")).to_be_enabled()
    page.click("#mergeCancel")
    compare()
    for row in (root_row, role_row):
        expect(row.locator("input")).to_be_enabled()
        row.locator("input").check()
    page.click("#mergeApply")
    page.click("dialog.question .yes")
    expect(page.locator("#processState")).to_have_text("Готово", timeout=80000)
    assert xml(config)[0].get("uuid") == xml(incoming / "Configuration.xml")[0].get("uuid")
    assert xml(role)[0].get("uuid") == xml(incoming / "Roles/TestRole.xml")[0].get("uuid")
    assert xml(config)[0].findtext("ChildObjects/CommonModule") == "LocalCode"
    assert not (local / "CommonModules/BaseCode.xml").exists()
    api = page.url + "api/workspace"
    current = next(p for p in page.request.get(api).json()["projects"] if p["id"] == project["id"])
    assert current["sourceUuid"] == xml(config)[0].get("uuid")
    page.click("#closeProcesses")
    compare()
    expect(root_row).to_have_count(0)
    expect(role_row).to_have_count(0)
    references = rows.filter(has_text="В составе конфигурации")
    expect(references).to_have_count(2)
    references.filter(has_text="BaseCode").locator("input").check()
    page.click("#mergeApply")
    page.click("dialog.question .yes")
    expect(page.locator("#processState")).to_have_text("Готово", timeout=80000)
    assert (local / "CommonModules/BaseCode.xml").is_file()
    assert (local / "CommonModules/LocalCode.xml").is_file()
    page.click("#closeProcesses")


def check_database_rules(root, ib, page, open_update):
    source, local = root / "out-main", root / "src"
    dump = Dump(source)
    create(dump, dict(kind="Catalog", name="Items", synonym="Items",
                      revision=catalog(dump)["revision"]), ValueError)
    config = xml(source / "Configuration.xml")[0]
    owner = config.get("uuid")
    name = config.findtext("Properties/Name")
    uid = xml(source / "Catalogs/Items.xml")[0].get("uuid")
    module = "Catalogs/Items/Ext/ObjectModule.bsl"
    (source / module).parent.mkdir(exist_ok=True, parents=True)
    (source / module).write_text("// incoming\r\n", "utf-8-sig", newline="")
    rules = "Ext/ParentConfigurations.bin"
    raw = (f'{{6,1,1,{owner},1,{owner},"1.0","Vendor","{name}",2,1,0,{owner},{owner},'
           f'0,0,{uid},{uid},0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}').encode("utf-8-sig")
    (source / rules).parent.mkdir(exist_ok=True)
    (source / rules).write_bytes(raw)
    ib("config", "import", source)
    cf = source / "Ext/ParentConfigurations" / (name + ".cf")
    cf.parent.mkdir(exist_ok=True)
    ib("config", "save", cf)
    opened = Support(raw).enable_editing(owner)
    (source / rules).write_bytes(opened)
    ib("config", "import", source)
    ib("config", "apply", "--force")
    ib("config", "export", root / "supported")
    shutil.copytree(root / "supported", local, dirs_exist_ok=True)
    (local / module).write_text("// local", "utf-8")

    def compare():
        page.reload()
        open_update("Полное сравнение с базой")
        page.select_option("#wsSyncTarget", "main")
        page.click("#wsApply")

    def accept(row):
        row.locator("input").check()
        page.click("#mergeApply")
        page.click("dialog.question .yes")
        page.wait_for_selector("#mergeDialog", state="hidden")
        expect(page.locator("#processes")).to_be_visible()
        expect(page.locator("#processState")).to_have_text("Готово", timeout=80000)
        expect(page.locator("#processSteps")).to_contain_text("Запись файлов проекта")
        job = page.request.get(page.url + "api/progress").json()
        assert job["state"] == "done" and "База не изменена" in job["message"]
        assert not any("command" in step for step in job["process"]["steps"])
        page.click("#closeProcesses")

    compare()
    rows = page.locator(".mergeRow.leaf")
    code = rows.filter(has_text="Модуль объекта")
    expect(code.locator(".mergeMode")).to_have_text(["Не редактируется"] * 2, timeout=40000)
    code.locator(".moduleGear").click()
    expect(page.locator("#moduleMode option[value=manual]")).to_be_disabled()
    page.click("#moduleCancel")
    accept(code)
    assert (local / module).read_bytes() == (root / "supported" / module).read_bytes()
    assert Dump(local).support.mode(uid) == 0
    (source / rules).write_bytes(Support(opened).rewrite({uid: 2}))
    ib("config", "import", "files", "--partial", "--base-dir=" + str(source), rules)
    ib("config", "apply", "--force")
    compare()
    rule = rows.filter(has_text="Поддержка")
    expect(rule).to_contain_text("Без поддержки", timeout=40000)
    accept(rule)
    assert Dump(local).support.mode(uid) == 2
    # A project on the previous revision receives both changes in one selection.
    (local / rules).write_bytes(opened)
    (local / module).write_text("// previous", "utf-8")
    compare()
    expect(code.locator(".mergeMode")).to_have_text(["Не редактируется", "Без поддержки"], timeout=40000)
    code.locator("input").check()
    expect(rule.locator("input")).to_be_checked()
    rule.locator("input").uncheck()
    expect(code.locator("input")).not_to_be_checked()
    accept(code)
    assert Dump(local).support.mode(uid) == 2
    assert (local / module).read_bytes() == (root / "supported" / module).read_bytes()
    compare()
    expect(page.locator("#wsProgress")).to_have_text("Различий нет", timeout=40000)

    # Add a common module only in the supported database.
    incoming = root / "new-module"
    ib("config", "export", incoming)
    dump = Dump(incoming)
    common = "IncomingCode"
    create(dump, dict(kind="CommonModule", name=common, synonym=common,
                      revision=catalog(dump)["revision"]), ValueError)
    base = "CommonModules/" + common
    bsl = incoming / base / "Ext/Module.bsl"
    bsl.parent.mkdir(exist_ok=True, parents=True)
    bsl.write_bytes(b"// incoming code\r\n")
    ib("config", "import", incoming)
    ib("config", "apply", "--force")
    compare()
    checkbox = rows.get_by_role("checkbox", name="Принять · Модуль", exact=True)
    expect(checkbox).to_be_enabled(timeout=40000)
    checkbox.check()
    expect(page.locator("#mergeSelected")).to_have_text("Выбрано · 3")
    rows.filter(has_text="В составе конфигурации").locator("input").uncheck()
    expect(page.locator("#mergeSelected")).to_have_text("Выбрано · 0")
    accept(rows.filter(has_text="Описание"))
    assert (local / (base + ".xml")).is_file()
    assert (local / base / "Ext/Module.bsl").read_text("utf-8-sig").strip() == "// incoming code"
    compare()
    expect(page.locator("#wsProgress")).to_have_text("Различий нет", timeout=40000)


def test(root, version):
    db = root / "db"
    folder = installed()[version]

    def ib(*args):
        run([folder / "ibcmd.exe", *args, f"--db-path={db}", f"--data={root}/data"], root)

    ib("infobase", "create")
    ib("config", "export", root / "seed")
    cfg = root / "seed/Configuration.xml"
    cfg.write_text(cfg.read_text("utf-8-sig").replace("<Comment/>", "<Comment>База</Comment>"), "utf-8-sig")
    dump = Dump(cfg.parent)
    create(dump, dict(kind="Document", name="Order", synonym="Order",
                      revision=catalog(dump)["revision"]), ValueError)
    module = "Documents/Order/Ext/ObjectModule.bsl"
    (cfg.parent / module).write_bytes(b"// original\r\n")
    ib("config", "import", root / "seed")
    ib("config", "apply", "--force")
    ib("config", "export", root / "src")
    cfg = root / "src/Configuration.xml"
    cfg.write_text(cfg.read_text("utf-8-sig").replace(">База<", ">Проект<"), "utf-8-sig")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-I",
            "-X",
            "utf8",
            "ZCode/packages/desktop/one-c/app.py",
            str(root / "src"),
            "--port",
            "0",
        ],
        stdout=subprocess.PIPE,
        text=True,
        env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile"), ONEC_NO_LSP="1", APPDATA=str(root)),
    )
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1220, "height": 760})
            page.set_default_timeout(40000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            url = proc.stdout.readline().strip()
            api = url + "api/workspace"
            v = page.request.get(api).json()["revision"]
            result = page.request.post(
                api,
                headers={"Origin": url.rstrip("/"), "X-1C-Editor": "1"},
                data=dict(
                    op="bind",
                    revision=v,
                    owner="main",
                    base=dict(kind="file", folder=str(db), name="Демо", version=version),
                ),
            )
            assert result.ok, result.text()
            page.goto(url)
            processes = page.locator("#processes")
            expect(page.get_by_role("tab", name="Процессы")).to_be_visible()
            page.click("#toggleProcesses")
            expect(processes).to_be_visible()
            expect(processes).to_contain_text("Нет запущенных процессов")
            page.click("#closeProcesses")
            expect(page.locator("#wsApps")).to_be_visible()
            page.locator("#wsApps button").first.click(button="right")
            page.get_by_role("menuitem", name="Открыть свойства…").click()
            page.check("#wsUseStandalone")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()

            def open_update(item="Обновить"):
                page.locator("#wsApps button").first.click(button="right")
                page.get_by_role("menuitem", name=item, exact=True).click()
                expect(page.locator("#wsEngine, #wsConfirm")).to_have_count(0)
                if item == "Обновить":
                    expect(page.locator("#wsDialog")).to_be_hidden()

            def update():
                open_update()
                page.wait_for_selector("#mergeDialog[open]")
                expect(page.locator("#mergeRows")).to_contain_text("Проект")

            stop = page.get_by_role("button", name="Остановить операцию")
            open_update("Полное сравнение с базой")
            expect(page.locator("#wsDialog")).to_be_hidden()
            page.click("#toggleProcesses")
            expect(stop).to_be_enabled()
            expect(stop).to_be_in_viewport()
            page.screenshot(path=".tools/sync-stop-" + version + ".png")
            token = page.request.get(url + "api/progress").json()["process"]["stopToken"]
            stop.click()
            expect(page.locator("#processState")).to_have_text("Отменено", timeout=20000)
            expect(stop).to_be_hidden()
            expect(page.locator("#processError")).to_contain_text("принудительно")
            expect(page.locator("#mergeDialog")).to_be_hidden()
            page.click("#closeProcesses")
            open_update("Полное сравнение с базой")
            stale = page.request.post(
                api, headers={"Origin": url.rstrip("/"), "X-1C-Editor": "1"},
                data={"op": "stopOperation", "revision": page.request.get(api).json()["revision"], "token": token},
            )
            assert not stale.ok
            page.wait_for_selector("#mergeDialog[open]")
            expect(page.locator("#mergeResume")).to_be_hidden()
            page.click("#mergeCancel")
            expect(page.locator("#wsProgress")).to_be_hidden()
            update()
            expect(page.locator("#processState")).to_have_text("Требуется сравнение")
            expect(processes).to_contain_text("ibcmd config export info")
            page.click("#mergeCancel")
            expect(page.locator("#wsProgress")).to_be_hidden()
            assert ">Проект<" in cfg.read_text("utf-8-sig")
            page.click("#config")
            page.wait_for_function("active?.ready && active.mode === 'object'")
            previous_revision = page.evaluate("active.doc.revision")
            update()
            row = page.locator(".mergeRow.leaf").filter(has_text="Комментарий")
            row.locator("button").click()
            page.wait_for_selector("#mergeDiff .monaco-diff-editor")
            row.locator("input").check()
            page.wait_for_timeout(300)
            page.screenshot(path=".tools/cm-db-screen.png")
            # The Electron window blocks renderer navigation. Keep the current document alive.
            page.evaluate("""() => {
                window.guardReload = e => { e.preventDefault(); e.returnValue = false; };
                window.addEventListener("beforeunload", window.guardReload);
            }""")
            page.on("dialog", lambda d: d.dismiss() if d.type == "beforeunload" else d.accept())
            page.click("#mergeResume")
            page.click("dialog.question .yes")
            page.wait_for_selector("#mergeDialog", state="hidden")
            expect(page.locator("#processState")).to_have_text("Выполняется")
            page.click("#processTitle")
            expect(processes).to_contain_text("Запись файлов проекта", timeout=40000)
            expect(page.locator("#wsLaunch")).to_be_disabled()
            expect(processes).to_be_visible()
            expect(page.locator("#processMessages")).to_contain_text("Сообщения")
            page.wait_for_function("rev => active?.ready && active.mode === 'object' && active.doc.revision !== rev",
                                   arg=previous_revision)
            page.evaluate("window.removeEventListener('beforeunload', window.guardReload)")
            expect(page.locator("#wsProgress")).to_have_text("Команда выполнена", timeout=80000)
            assert "ibcmd" in page.locator("#wsProgress").get_attribute("title")
            expect(page.locator("#wsLaunch")).to_be_enabled()
            expect(processes).to_be_visible()
            expect(page.locator("#processState")).to_have_text("Готово")
            expect(page.locator("#processBar")).to_have_attribute("value", "4")
            expect(page.locator("#processBar")).to_have_attribute("max", "4")
            expect(processes).to_contain_text("Чтение версий после загрузки")
            expect(processes).to_contain_text("Контрольные суммы")
            expect(processes).to_contain_text("Подготовка ZIP · полная загрузка · нет проверенной версии проекта для сравнения")
            expect(processes).to_contain_text("Импорт ZIP")
            expect(processes.locator(".processCode")).to_have_text(["0"] * 5)
            expect(processes).to_contain_text("ibcmd config generation-id")
            page.reload()
            expect(processes).to_be_visible()
            expect(page.locator("#processHistory")).to_be_hidden()
            page.click("#processTitle")
            expect(processes.locator(".processCode")).to_have_count(5)
            page.emulate_media(color_scheme="dark")
            page.set_viewport_size({"width": 920, "height": 650})
            expect(page.locator("#processBar")).to_be_in_viewport()
            expect(processes.locator(".processCode").first).to_be_in_viewport()
            page.click("#processMessages")
            expect(page.locator("#wsFields")).to_contain_text("ibcmd")
            page.click("#wsCancel")
            assert ">База<" in cfg.read_text("utf-8-sig")
            page.click("#closeProcesses")
            open_update("Полное обновление из проекта")
            expect(page.locator("#wsDialog")).to_contain_text("Демо")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            expect(page.locator("#processState")).to_have_text("Выполняется")
            expect(page.locator("#wsProgress")).to_have_text("Команда выполнена", timeout=80000)
            assert "полная загрузка" in page.locator("#wsProgress").get_attribute("title")
            open_update("Полное сравнение с базой")
            expect(page.locator("#wsProgress")).to_have_text("Различий нет", timeout=40000)
            incoming = root / "incoming"
            ib("config", "export", incoming)
            outside = incoming / "Configuration.xml"
            outside.write_text(outside.read_text("utf-8-sig").replace(">База<", ">Извне<"), "utf-8-sig")
            ib("config", "import", incoming)
            ib("config", "apply")
            # External editor, while the reader is watching the same project.
            (cfg.parent / module).write_bytes(b"// external\r\n")
            open_update()
            expect(page.locator("#mergeDialog")).to_be_visible(timeout=80000)
            expect(row).to_contain_text("Извне")
            expect(row.locator("input")).not_to_be_checked()
            local = page.locator(".mergeRow.leaf").filter(has_text="Модуль объекта")
            expect(local).to_contain_text("В базу")
            expect(local).to_have_count(1)
            page.select_option("#mergeFilter", "outgoing")
            page.fill("#mergeSearch", "ObjectModule.bsl")
            expect(local).to_be_visible()
            expect(row).to_be_hidden()
            expect(page.locator("#mergeSelected")).to_have_text("Выбрано · 0")
            assert ">База<" in cfg.read_text("utf-8-sig")
            page.click("#mergeCancel")
            expect(page.locator("#wsProgress")).to_be_hidden()
            assert ">База<" in cfg.read_text("utf-8-sig")
            open_update()
            expect(page.locator("#mergeDialog")).to_be_visible(timeout=80000)
            row.locator("input").check()
            page.click("#mergeResume")
            page.click("dialog.question .yes")
            expect(page.locator("#mergeDialog")).to_be_hidden(timeout=40000)
            expect(page.locator("#wsProgress")).to_have_text("Команда выполнена", timeout=80000)
            expect(page.locator("#processState")).to_have_text("Готово")
            expect(processes).to_contain_text("Запись файлов проекта")
            expect(processes).not_to_contain_text("Выгрузка изменений")
            page.click("#closeProcesses")
            assert ">Извне<" in cfg.read_text("utf-8-sig")
            ib("config", "export", root / "verified")
            assert (root / "verified" / module).read_text("utf-8-sig").strip() == "// external"
            assert any(">База<".encode() in p.read_bytes() for p in cfg.parent.glob(".metadata/BetterTools/**/merge/*/*.copy"))
            # Change just one separately versioned module in the database.
            manager = "Documents/Order/Ext/ManagerModule.bsl"
            (incoming / manager).write_bytes(b"// remote manager\r\n")
            ib("config", "import", "files", "--partial", "--base-dir=" + str(incoming), manager)
            ib("config", "apply")
            (cfg.parent / module).write_bytes(b"// next external edit\r\n")
            open_update()
            expect(page.locator("#mergeDialog")).to_be_visible(timeout=80000)
            expect(local).to_contain_text("В базу")
            expect(local.locator("input")).to_be_disabled()
            expect(local.locator(".moduleGear")).to_have_count(0)
            local.locator("button").click()
            expect(page.locator("#mergeMessage")).to_contain_text(module)
            page.click("#mergeCancel")
            assert (cfg.parent / module).read_bytes() == b"// next external edit\r\n"

            main = page.locator("#wsImportConfiguration")
            names = page.locator("#wsExtensions")
            def export_dialog():
                page.locator("#wsApps button").first.click(button="right")
                expect(page.locator("#wsMenu button").filter(has_text="в XML")).to_have_count(1)
                page.get_by_role("menuitem", name="Выгрузить конфигурацию/расширение в XML…").click()
                expect(page.locator("#wsAttach, #wsOwnerId, #wsBindOwner, #wsBase")).to_have_count(0)
                expect(page.locator("#wsFields")).to_contain_text("Демо")
                expect(page.locator("#wsApply")).to_have_text("Выгрузить")
                expect(main).to_be_checked()

            def row(name):
                return names.locator("tbody tr").filter(has_text=name)

            def choose(name, path):
                row(name).get_by_role("checkbox").check()
                row(name).locator("input:not([type=checkbox])").fill(str(path))

            def finish_export(*paths):
                page.click("#wsApply")
                expect(page.locator("#wsDialog")).to_be_hidden()
                expect(page.locator("#processState")).to_have_text("Готово", timeout=120000)
                for path in paths:
                    assert (path / "ConfigDumpInfo.xml").is_file() and not (path / ".BetterTools").exists()
                page.click("#closeProcesses")

            before = page.request.get(api).json()
            export_dialog()
            main.uncheck()
            page.click("#wsReadExtensions")
            expect(names).to_contain_text("Расширений нет", timeout=40000)
            expect(page.locator("#wsApply")).to_be_disabled()
            ib("config", "extension", "create", "--name=Пример", "--name-prefix=ПР_")
            ib("config", "extension", "create", "--name=Дополнение", "--name-prefix=ДП_")
            page.click("#wsReadExtensions")
            expect(names).to_contain_text("Дополнение", timeout=60000)
            expect(page.locator("#wsApply")).to_be_disabled()
            addon, other = root / "addon", root / "independent"
            choose("Пример", addon)
            choose("Дополнение", addon)
            expect(page.locator("#wsApply")).to_be_disabled()
            choose("Дополнение", root / "src")
            page.click("#wsApply")
            expect(page.locator("#wsError")).to_contain_text("пуст")
            assert not addon.exists()
            other.mkdir()
            choose("Дополнение", other)
            page.locator("#wsDialog").screenshot(path=".tools/sync-export-" + version + ".png")
            finish_export(addon, other)
            assert page.request.get(api).json() == before
            # Register the fixture separately for the update and comparison scenarios.
            from sources import identify
            saved_project = page.request.post(api, headers={"Origin": url.rstrip("/"), "X-1C-Editor": "1"},
                data=dict(op="import", root=str(root), revision=before["revision"],
                          items=[dict(identify(root, addon), owner="main")]))
            assert saved_project.ok, saved_project.text()
            page.reload()
            expect(page.locator("#tree")).to_contain_text("Пример", timeout=20000)
            attached = page.request.get(api).json()
            project = attached["projects"][-1]
            assert attached["revision"] == before["revision"] + 1
            assert attached["apps"] == [dict(app, updates=[*app["updates"], project["id"]]) for app in before["apps"]]
            open_update("Настроить обновляемые проекты…")
            expect(page.locator(f'#wsFields input[value="{project["id"]}"]')).to_be_checked()
            page.click("#wsCancel")
            assert project["owner"] == "main" and project["label"] == "Пример" and project["sourceUuid"]
            assert project["path"] == str(root / "addon") and project["kind"] == "extension"
            open_update("Полное обновление из проекта")
            target = page.locator("#wsSyncTarget")
            expect(target.locator("option")).to_have_count(2)
            expect(target).to_contain_text("Конфигурация")
            expect(target).to_contain_text("Пример")
            target.select_option(index=1)
            page.screenshot(path=".tools/sync-addon-" + version + ".png")
            page.click("#wsApply")
            # Wait for admission. The previous command also ended with “Команда выполнена”.
            expect(page.locator("#wsDialog")).to_be_hidden()
            expect(page.locator("#wsProgress")).to_have_text("Команда выполнена", timeout=80000)
            assert "Пример · Импорт ZIP · полная загрузка" in page.locator("#wsProgress").get_attribute("title")
            assert "src · Импорт ZIP" not in page.locator("#wsProgress").get_attribute("title")
            open_update("Полное сравнение с базой")
            target.select_option(index=1)
            page.click("#wsApply")
            expect(page.locator("#wsProgress")).to_have_text("Различий нет", timeout=40000)
            export_dialog()
            initial, extra = root / "out-main", root / "out-addon"
            page.fill("#wsTarget", str(initial))
            page.select_option("#wsEngine", "designer")
            if not names.locator("tbody").count() and not page.locator("#wsReadExtensions").is_disabled():
                reread(page)
            expect(names).to_contain_text("Пример", timeout=90000)
            choose("Пример", extra)
            finish_export(initial, extra)
            for path in (initial, extra):
                assert ("ConfigurationExtensionPurpose" in (path / "Configuration.xml").read_text("utf-8-sig")) == (path == extra)
            page.reload()
            assert page.request.get(api).json() == attached
            expect(page.locator("#tree")).not_to_contain_text("Дополнение")
            check_extension_description(root, addon, project, ib, page, open_update)
            check_database_rules(root, ib, page, open_update)
            open_update("Импортировать конфигурацию/расширение в проект…")
            expect(page.locator("#wsBase")).to_have_value("Демо · " + str(db))
            expect(page.locator("#wsEngine")).to_have_value("ibcmd")
            expect(page.locator("#wsApply")).to_have_text("Импорт")
            expect(page.locator("#wsBack")).to_be_hidden()
            page.fill("#wsPath", str(root))
            page.fill("#wsLabel", "Копия")
            reread(page)
            expect(names).to_contain_text("Дополнение", timeout=60000)
            row("Дополнение").get_by_role("checkbox").check()
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            expect(page.locator("#processState")).to_have_text("Готово", timeout=120000)
            imported = page.request.get(api).json()
            config, extension = imported["projects"][-2:]
            assert config["label"] == "Копия" and extension["label"] == "Дополнение"
            assert extension["owner"] == config["id"] == imported["apps"][-1]["owner"]
            assert imported["apps"][-1]["base"]["folder"] == str(db)
            assert all((Path(p["path"]) / "Configuration.xml").is_file() for p in (config, extension))
            assert not errors, errors
            browser.close()
    finally:
        proc.terminate()
        proc.wait()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test(Path(tmp), sys.argv[1] if len(sys.argv) > 1 else "8.3.27.2214")
    print("Automatic review, cancellation, merge and update OK")
