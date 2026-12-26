"""Browser acceptance for linked 1C projects. All writes target disposable data."""

from pathlib import Path
import json, os, subprocess, sys, tempfile

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
from playwright.sync_api import sync_playwright, expect
from clean_dump import launch

with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    base = Path(tmp).resolve()
    profile = base / "profile"
    appdata = base / "appdata"
    (base / "db").mkdir()
    (base / "db/1Cv8.1CD").touch()
    ini = appdata / ("1C/1CEStart" if os.name == "nt" else ".1C/1cestart") / "ibases.v8i"
    ini.parent.mkdir(parents=True)
    ini.write_text(
        '[Локальная]\nConnect=File="'
        + str(base / "db")
        + '";\nVersion=8.3\n[Серверная]\nConnect=Srvr="example:1541";Ref="test";Pwd="never";\n',
        encoding="utf-8-sig",
    )
    for n in ["cf", "addon", "second", "incoming"]:
        root = base / n
        purpose = "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>" if n in ("addon", "incoming") else ""
        (root / "Catalogs").mkdir(parents=True)
        (root / "Configuration.xml").write_text(
            f'<MetaDataObject version="2.20" xmlns:v8="v8" xmlns:xr="xr" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><Configuration uuid="b4bf5e61-ec1e-4c26-8352-565dead6d75a"><Properties><Name>{n}</Name>{purpose}</Properties><ChildObjects><Catalog>ОбщееИмя</Catalog></ChildObjects></Configuration></MetaDataObject>',
            encoding="utf8",
        )
        (root / "Catalogs/ОбщееИмя.xml").write_text(
            f"<MetaDataObject><Catalog><Properties><Name>ОбщееИмя</Name><Comment>{n}</Comment></Properties><ChildObjects/></Catalog></MetaDataObject>",
            encoding="utf8",
        )
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(profile), APPDATA=str(appdata), HOME=str(appdata), ONEC_NO_LSP="1")
    browser = launch(pw)

    def start(folder="cf", empty=False):
        proc = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-X",
                "utf8",
                "ZCode/packages/desktop/one-c/app.py",
                str(base / folder),
                "--port",
                "0",
            ],
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )
        url = proc.stdout.readline().strip().rstrip("/")
        page = browser.new_page(viewport={"width": 1450, "height": 840})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(6500)
        page.goto(url)
        page.wait_for_selector("#projectAssistant" if empty else ".projectRow")
        expect(page.locator("header .brand")).to_have_text("better tools")
        assert page.locator(".brand img").evaluate("img => img.naturalWidth > 0")
        assert page.title().startswith("better tools — ")
        return proc, page, url

    errors = []
    folder = "Новая область"
    (base / folder).mkdir()
    proc, page, url = start(folder, empty=True)
    try:
        expect(page.locator(".projectRow")).to_have_count(0)
        expect(page.locator("#config")).to_be_disabled()
        expect(page.locator("#notice")).to_be_hidden()
        commands = page.locator("#projectAssistant button").all_text_contents()
        assert len(commands) == 8
        assert not page.request.get(url + "/api/tree").ok
        page.click("#addProject")
        expect(page.locator("#wsKind")).to_be_enabled()
        page.fill("#wsPath", str(base / folder))
        page.click("#wsApply")
        expect(page.locator("#wsError")).to_contain_text("Configuration.xml")
        page.click("#wsCancel")
        page.click("#addProject")
        page.fill("#wsPath", str(base / "cf"))
        page.fill("#wsLabel", "Моя конфигурация")
        expect(page.locator("#wsHashThreads")).to_have_count(0)
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).not_to_be_visible()
        expect(page.locator("#config")).to_be_enabled()
        expect(page.locator(".projectRow")).to_contain_text("Моя конфигурация")
        expect(page.locator("#tree .row:has(.Configuration) .supportIcon.rule2")).to_have_attribute(
            "aria-label", "Без поддержки")
        expect(page.locator("#tree .projectSection .supportIcon")).to_have_count(0)
        expect(page.locator("#projectAssistant")).to_be_hidden()
        page.locator("#tree .row:has(.Configuration)").click(button="right")
        expect(page.locator("#context")).to_be_visible()
        expect(page.locator("#wsMenu")).to_be_hidden()
        page.click("#collapse")
        tree = page.locator("#tree")
        menu = page.locator("#wsMenu")
        tree.locator(".projectRow").click(button="right")
        expect(menu.get_by_role("menuitem", name="Настроить проект…")).to_be_visible()
        project_commands = set(menu.get_by_role("menuitem").all_text_contents())
        assert {"Подключить к Git…", "Создать объект…", "Удалить проект…"} <= project_commands
        assert not project_commands.intersection({"Открыть в Гит", "Приложения проекта", "Привязать базу…",
                                                  "Изменить привязку…", "Привязать к конфигурации…"})
        workspace_commands = set(commands) | {
            "Подключить конфигурацию…", "Подключить расширение…", "Подключить внешнюю обработку или отчёт…",
            "Помощник проектов…", "Получить из Git", "Найти в папке",
        }
        assert not (extra := project_commands & workspace_commands), extra
        page.keyboard.press("Escape")
        expect(menu).to_be_hidden()
        for command, title in zip(commands, [
            "Новая конфигурация", "Новое расширение", "Внешние обработки и отчёты",
            "Помощник проектов", "Импорт конфигурации и расширений", "Импорт внешних объектов",
            "Импорт проектов из Git", "Поиск проектов 1С",
        ], strict=True):
            tree.click(button="right", position={"x": 30, "y": tree.bounding_box()["height"] - 20})
            expect(tree.locator(".projectRow.selected")).to_have_count(1)
            expect(menu.get_by_role("menuitem")).to_have_text(commands)
            menu.get_by_role("menuitem", name=command, exact=True).click()
            expect(menu).to_be_hidden()
            expect(page.locator("#wsTitle")).to_have_text(title)
            page.click("#wsCancel")
        assert page.request.get(url + "/api/tree").ok
    finally:
        page.close()
        proc.terminate()
        proc.wait()
    proc, page, url = start(folder)
    try:
        expect(page.locator(".projectRow")).to_contain_text("Моя конфигурация")
        assert (base / folder / ".BetterTools").is_dir()
        assert (base / "cf/.BetterTools").is_dir()
        page.locator(".projectRow").first.click(button="right")
        page.locator("#wsMenu").get_by_text("Настроить проект…").click()
        expect(page.locator("#wsHashThreads")).to_have_count(0)
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).not_to_be_visible()
        assert "hashThreads" not in page.request.get(url + "/api/workspace").json()["projects"][0]
        assert not errors, errors
    finally:
        page.close()
        proc.terminate()
        proc.wait()

    def add_project(kind, path):
        page.click("#addProject")
        page.select_option("#wsKind", kind)
        expect(page.locator("#wsHashThreads")).to_have_count(0)
        page.fill("#wsPath", str(path))
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).not_to_be_visible(timeout=60000)

    def reject(**body):
        state = page.request.get(url + "/api/workspace").json()
        response = page.request.post(
            url + "/api/workspace", headers={"Origin": url, "X-1C-Editor": "1"},
            data={"revision": state["revision"], **body},
        )
        assert response.status == 400, response.text()
        assert page.request.get(url + "/api/workspace").json() == state

    external = base / "Обработки/Загрузка.xml"
    module = external.with_suffix("") / "Ext/ObjectModule.bsl"
    module.parent.mkdir(parents=True)
    module.write_text("// Тест", encoding="utf-8-sig")
    external.write_text(
        '<MetaDataObject version="2.20"><ExternalDataProcessor><Properties><Name>Загрузка</Name>'
        '<Comment>Тест</Comment></Properties><ChildObjects><Form>Основная</Form></ChildObjects>'
        '</ExternalDataProcessor></MetaDataObject>', encoding="utf8"
    )
    (external.parent / "other.bsl").write_text("// другой проект")
    for first in ["extension", "external"]:
        (base / first).mkdir()
        proc, page, url = start(first, empty=True)
        try:
            add_project(first, base / "addon" if first == "extension" else external.parent)
            expect(page.locator("#tree .supportIcon")).to_have_count(0)
            expect(page.locator("#supportButton")).to_have_count(0)
            expect(page.locator("#wsAdd")).to_be_disabled()
            expect(page.locator("#wsApps button")).to_have_count(0)
            reject(op="bind", owner="main", base=dict(kind="server", name="Test", server="test", ref="test"))
            if first == "extension":
                expect(page.locator(".projectRow")).to_contain_text("Без конфигурации")
                reject(op="project", id="main", path=str(base / "addon"), kind="extension", owner="main")
            else:
                expect(page.locator("#createObject")).to_be_disabled()
                expect(page.locator("#subsystems")).to_be_disabled()
                expect(page.locator("#tree")).to_contain_text("Внешняя обработка")
                page.click("#config")
                comment = page.locator('#objectPage [data-key="Comment"] textarea')
                expect(comment).to_have_value("Тест")
                comment.fill("Сохранено в обработке")
                page.click("#save")
                expect(page.locator("#status")).to_contain_text("Сохранено")
                assert "Сохранено в обработке" in external.read_text("utf8")
                expect(page.locator("#tree .row:has(.bsl)")).to_have_count(0)
                page.locator("#objectTabs").get_by_text("Модуль объекта",exact=True).click()
                expect(page.locator("#crumbs")).to_contain_text("Модуль объекта")
                page.locator("#editor .view-lines").click(position={"x": 15, "y": 12})
                page.keyboard.insert_text("// правка")
                page.click("#save")
                expect(page.locator("#status")).to_contain_text("Сохранено")
                assert "правка" in module.read_text("utf-8-sig")
                assert not page.request.get(url + "/api/text?path=other.bsl").ok
                reject(op="project", kind="external", path=str(external))
                reject(op="project", kind="extension", path=str(base / "addon"), owner="main")
            assert not errors, errors
        finally:
            page.close()
            proc.terminate()
            proc.wait()

    if len(sys.argv) > 1:
        (base / "epf").mkdir()
        before = Path(sys.argv[1]).read_bytes()
        epf = base / "Импорт.epf"
        epf.write_bytes(before)
        proc, page, url = start("epf", empty=True)
        try:
            add_project("external", epf)
            assert before == epf.read_bytes()
            imported = page.request.get(url + "/api/workspace").json()["projects"][0]
            source = Path(imported["path"])
            assert source.is_relative_to(base / "epf/processors") and source.is_file()
            expect(page.locator("#tree")).to_contain_text("Внешняя обработка")
            reject(op="project", kind="external", path=str(epf))
        finally:
            page.close()
            proc.terminate()
            proc.wait()
        epf.unlink()
        proc, page, url = start("epf")
        try:
            assert page.request.get(url + "/api/workspace").json()["projects"] == [imported]
            expect(page.locator("#tree")).to_contain_text("Внешняя обработка")
            assert not errors, errors
        finally:
            page.close()
            proc.terminate()
            proc.wait()

    proc, page, url = start("extension")
    try:
        expect(page.locator(".projectRow")).to_contain_text("Без конфигурации")
        project = page.request.get(url + "/api/workspace").json()["projects"][0]
        reject(op="project", id=project["id"], path=project["path"], hashThreads=4)
        reject(op="project", kind="configuration", path=str(base / "addon"))
        page.fill("#filter", "ОбщееИмя")
        page.locator("#tree .row:has(.Catalog)").filter(has_text="ОбщееИмя").click()
        comment = page.locator('#objectPage [data-key="Comment"] textarea')
        comment.fill("Черновик до привязки")
        add_project("external", external)
        add_project("configuration", base / "cf")
        page.locator(".projectRow").filter(has_text="addon").click(button="right")
        page.locator("#wsMenu").get_by_text("Настроить проект…").click()
        page.locator("#wsDialog").screenshot(path=".tools/workspace-link.png")
        expect(page.locator("#wsParent option")).to_have_count(2)
        expect(page.locator("#wsParent")).to_have_value("")
        page.select_option("#wsParent", index=1)
        page.click("#wsApply")
        expect(page.locator("#wsOwner")).to_have_text("cf")
        expect(page.locator("#wsAdd")).to_be_enabled()
        expect(page.locator(".projectRow").last).to_contain_text("addon")
        expect(page.locator(".projectRow").last).to_contain_text("cf")
        expect(comment).to_have_value("Черновик до привязки")
        page.click("#undoDraft")
        assert not errors, errors
    finally:
        page.close()
        proc.terminate()
        proc.wait()
    proc, page, url = start("extension")
    try:
        page.locator(".projectRow").last.click()
        expect(page.locator("#wsOwner")).to_have_text("cf")
        expect(page.locator("#createObject")).to_be_enabled()
        expect(page.locator("#tree .row:has(.Configuration) .supportIcon")).to_have_count(1)
        expect(page.locator("#tree .row:has(.Configuration)").filter(has_text="cf").locator(".rule2")).to_have_count(1)
        state = page.request.get(url + "/api/workspace").json()
        assert state["projects"][0]["owner"] == state["projects"][2]["id"]
        assert state["projects"][0]["id"] == "main"
        add_project("configuration", base / "second")
        addon = page.locator(".projectRow").filter(has_text="addon")
        addon.click(button="right")
        page.locator("#wsMenu").get_by_text("Настроить проект…").click()
        page.select_option("#wsParent", index=2)
        page.click("#wsApply")
        expect(addon).to_contain_text("second")
        expect(page.locator("#wsOwner")).to_have_text("second")
        addon.click(button="right")
        page.locator("#wsMenu").get_by_text("Настроить проект…").click()
        page.select_option("#wsParent", value="")
        page.click("#wsApply")
        expect(addon).to_contain_text("Без конфигурации")
        expect(page.locator("#wsAdd")).to_be_disabled()
        expect(page.locator("#wsBases button")).to_have_count(2)
        page.locator("#wsBases button").first.click(button="right")
        expect(page.get_by_role("menuitem", name="Привязать к проекту")).to_be_disabled()
        expect(page.get_by_role("menuitem", name="Обновить", exact=True)).to_be_disabled()
        page.keyboard.press("Escape")
        assert not errors, errors
    finally:
        page.close()
        proc.terminate()
        proc.wait()
    proc, page, url = start("addon")
    try:
        expect(page.locator(".projectRow")).to_contain_text("Без конфигурации")
        expect(page.locator("#wsAdd")).to_be_disabled()
    finally:
        page.close()
        proc.terminate()
        proc.wait()

    proc, page, url = start()
    try:
        expect(page.locator(".projectRow")).not_to_contain_text("Моя конфигурация")
        add_project("extension", base / "addon")
        add_project("configuration", base / "second")
        expect(page.locator(".projectRow")).to_have_count(3)
        expect(page.locator("#wsOwner")).to_have_text("second")
        expect(page).to_have_title("better tools — second")
        page.click("#wsAdd")
        page.fill("#wsBaseName", "Вторая база")
        standalone = page.get_by_role("checkbox", name="Использовать автономный сервер", exact=False)
        expect(standalone).not_to_be_checked()
        standalone.check()
        page.select_option("#wsStorage", "server")
        expect(standalone).to_be_hidden()
        lookup = page.request.post(
            url + "/api/local-platform", headers={"Origin": url, "X-1C-Editor": "1"},
            data={"server": "localhost:65536"},
        )
        assert lookup.ok and lookup.json() == {"version": ""}
        versions = page.request.get(url + "/api/workspace").json()["versions"]
        if versions:
            page.route("**/api/local-platform", lambda route: route.fulfill(json={"version": versions[0]}))
            page.fill("#wsServer", "localhost:1541")
            expect(page.locator("#wsVersion")).to_have_value(versions[0])
            page.fill("#wsServer", "example.invalid")
            expect(page.locator("#wsVersion")).to_have_value("")
            page.fill("#wsServer", "localhost")
            page.select_option("#wsVersion", "")
            expect(page.locator("#wsPlatformHint")).to_contain_text(versions[0])
            expect(page.locator("#wsVersion")).to_have_value("")
            page.unroute("**/api/local-platform")
        page.fill("#wsServer", "test.invalid:1541")
        page.fill("#wsRef", "demo")
        expect(page.locator("#wsPassword")).to_have_attribute("type", "password")
        page.fill("#wsUser", "Проверка")
        page.fill("#wsPassword", "discard")
        page.fill("#wsServer", "test2.invalid:1541")
        expect(page.locator("#wsPassword")).to_have_value("")
        if os.name == "nt":
            page.check("#wsWindowsAuth")
            expect(page.locator("#wsPassword")).to_be_hidden()
            page.uncheck("#wsWindowsAuth")
        else:
            expect(page.locator("#wsWindowsAuth")).to_be_hidden()
        secret = os.urandom(16).hex()
        page.fill("#wsPassword", secret)
        with page.expect_response(lambda r: r.url == url + "/api/workspace" and r.request.method == "POST") as reply:
            page.click("#wsApply")
        assert secret in reply.value.request.post_data and secret not in reply.value.text()
        stored = reply.value.ok
        if not stored:
            # macOS has no password store. Linux needs an unlocked Secret Service.
            assert os.name != "nt" and reply.value.status == 400
            expect(page.locator("#wsError")).to_contain_text("парол")
            assert secret not in page.request.get(url + "/api/workspace").text()
            page.fill("#wsPassword", "")
            page.click("#wsApply")
        expect(page.locator(".projectRow").last).to_contain_text("Вторая база")
        saved = page.request.get(url + "/api/workspace").text()
        assert secret not in saved and "protectedPassword" not in saved
        assert ("hasPassword" in saved) == stored

        def properties():
            page.locator("#wsApps button").filter(has_text="Вторая база").click(button="right")
            page.get_by_role("menuitem", name="Открыть свойства…").click()
            expect(page.locator("#wsPassword")).to_have_value("")
            if stored:
                expect(page.locator("#wsKeepPassword")).to_be_checked()
            else:
                expect(page.locator("#wsKeepPassword")).to_be_hidden()

        properties()
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        properties()
        page.fill("#wsRef", "other")
        expect(page.locator("#wsKeepPassword")).to_be_hidden()
        expect(page.locator("#wsPassword")).to_be_enabled()
        page.click("#wsCancel")
        page.locator(".projectRow").first.click()
        expect(page.locator("#wsOwner")).to_have_text("cf")
        expect(page).to_have_title("better tools — cf")
        expect(page.locator("#wsApps button")).to_have_count(0)
        page.locator(".projectRow").first.click()
        page.locator("#wsBases button").filter(has_text="Локальная").dblclick()
        if not any(v == "8.3" or v.startswith("8.3.") for v in versions):
            expect(page.locator("#wsBaseName")).to_have_value("Локальная")
            page.click("#wsApply")
        expect(page.locator("#wsApps")).to_contain_text("Локальная")
        local = page.locator("#wsApps button").filter(has_text="Локальная")
        local.click(button="right")
        page.get_by_role("menuitem", name="Открыть свойства…").click()
        expect(standalone).not_to_be_checked()
        standalone.check()
        page.click("#wsCancel")
        local.click(button="right")
        page.get_by_role("menuitem", name="Открыть свойства…").click()
        expect(standalone).not_to_be_checked()
        standalone.check()
        page.locator("#wsDialog").screenshot(path=".tools/ibcmd-properties.png")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.locator("#wsBases button").filter(has_text="Серверная").dblclick()
        expect(page.locator("#wsStorage")).to_have_value("server")
        expect(page.locator("#wsPassword")).to_be_visible()
        page.click("#wsApply")
        expect(page.locator("#wsApps")).to_contain_text("Серверная")
        assert "never" not in page.request.get(url + "/api/workspace").text()
        server = page.locator("#wsApps button").filter(has_text="Серверная")
        server.click(button="right")
        page.locator("#wsMenu").get_by_text("Назначить по умолчанию").click()
        expect(page.locator(".projectRow").first).to_contain_text("Серверная")
        state = page.request.get(url + "/api/workspace").json()
        assert [a["base"].get("useStandalone", False) for a in state["apps"]] == [False, True, False]
        ext, second = state["projects"][1:]
        assert [a["updates"] for a in state["apps"]] == [
            [second["id"]], ["main", ext["id"]], ["main", ext["id"]],
        ]
        local.click(button="right")
        page.get_by_role("menuitem", name="Настроить обновляемые проекты…").click()
        existing_selector = f'#wsFields input[value="{ext["id"]}"]'
        existing = page.locator(existing_selector)
        expect(existing).to_be_checked()
        existing.uncheck()
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        for body in [
            dict(op="updates", id=state["apps"][-1]["id"], updates=[second["id"]]),
            dict(op="project", id=ext["id"], owner=ext["id"], path=ext["path"]),
            dict(op="detach", id=ext["id"], revision=0),
        ]:
            reject(**body)
        server.click(button="right")
        page.locator("#wsMenu").get_by_text("Загрузить информационную базу…", exact=True).click()
        expect(page.locator("#wsDialog")).to_contain_text("Серверная")
        expect(page.locator("#wsEngine")).to_have_count(0)
        page.click("#wsCancel")
        page.fill("#filter", "ОбщееИмя")
        matches = page.locator("#tree .row:has(.Catalog)").filter(has_text="ОбщееИмя")
        expect(matches).to_have_count(3)
        comment = page.locator('#objectPage [data-key="Comment"] textarea')
        matches.nth(0).click()
        expect(comment).to_have_value("cf")
        comment.fill("Черновик")
        local.click(button="right")
        page.locator("#wsMenu").screenshot(path=".tools/update-menu.png")
        page.get_by_role("menuitem", name="Обновить", exact=True).click()
        expect(page.locator("#wsApply")).to_have_text("Сохранить и обновить")
        page.click("#wsCancel")
        local.click(button="right")
        page.get_by_role("menuitem", name="Полное обновление из проекта").click()
        expect(page.locator("#wsSyncTarget option")).to_have_count(2)
        expect(page.locator("#wsSyncTarget")).to_have_value("main")
        expect(page.locator("#wsEngine, #wsConfirm")).to_have_count(0)
        expect(page.locator("#wsApply")).to_have_text("Сохранить и обновить")
        page.click("#wsCancel")
        local.click(button="right")
        page.get_by_role("menuitem", name="Обновить расширение…").click()
        expect(page.locator("#wsSyncTarget")).to_have_value(ext["id"])
        expect(page.locator("#wsEngine, #wsConfirm")).to_have_count(0)
        page.click("#wsCancel")
        matches.nth(1).click()
        expect(comment).to_have_value("addon")
        comment.fill("Правка расширения")
        page.click("#save")
        expect(page.locator("#status")).to_contain_text("Сохранено")
        matches.nth(0).click()
        expect(comment).to_have_value("Черновик")
        page.click("#undoDraft")
        assert "Правка расширения" in (base / "addon/Catalogs/ОбщееИмя.xml").read_text("utf8")
        assert "Черновик" not in (base / "cf/Catalogs/ОбщееИмя.xml").read_text("utf8")
        page.fill("#filter", "")
        page.screenshot(path=".tools/workspace-projects.png")
        page.locator(".projectRow").nth(1).click()
        expect(page.locator("#wsOwner")).to_have_text("cf")
        page.click("#createObject")
        page.select_option("#metadataKind", "Document")
        page.fill("#metadataName", "ММ_Заказ")
        page.click("#metadataDone")
        expect(page.locator("#metadataDialog")).not_to_be_visible()
        expect(page.locator("#crumbs")).to_contain_text("ММ_Заказ")
        for key in ["cf", "second", "addon"]:
            assert (base / key / "Documents/ММ_Заказ.xml").exists() == (key == "addon")
            assert ("ММ_Заказ" in (base / key / "Configuration.xml").read_text("utf8")) == (key == "addon")
        assert not errors, errors
    finally:
        page.close()
        proc.terminate()
        proc.wait()
    # Previous profiles did not store kind. Retain the original IDs, owner and apps.
    for saved in (base / "cf/.BetterTools").glob("*/workspace.json"):
        old = json.loads(saved.read_text("utf8"))
        if old["workspacePath"] == str(base / "cf"):
            for project in old["projects"]:
                del project["kind"]
            saved.write_text(json.dumps(old), encoding="utf8")
            break
    else:
        raise AssertionError("Workspace was not saved")
    proc, page, url = start()
    try:
        expect(page.locator(".projectRow")).to_have_count(3)
        expect(page.locator(".projectRow").nth(1)).to_contain_text("cf")
        expect(page.locator(".projectRow").first).to_contain_text("Серверная")
        expect(page.locator("#wsApps .wsApp")).to_have_count(2)
        local = page.locator("#wsApps button").filter(has_text="Локальная")
        local.click(button="right")
        page.get_by_role("menuitem", name="Открыть свойства…").click()
        expect(page.locator("#wsUseStandalone")).to_be_checked()
        page.click("#wsCancel")
        local.click(button="right")
        page.get_by_role("menuitem", name="Выгрузить информационную базу…").click()
        expect(page.locator("#wsEngine")).to_have_value("ibcmd")
        page.click("#wsCancel")
        page.locator(".projectRow").last.click()
        expect(page.locator("#wsApps .wsApp")).to_have_count(1)
        expect(page.locator("#wsApps .wsApp")).to_contain_text("Вторая база")
        # Import into the first configuration after restart, with the second one selected.
        page.click("#addProject")
        page.locator("#wsFields").get_by_role("button", name="Найти в папке").click()
        page.fill("#wsPath", str(base / "incoming"))
        page.click("#wsApply")
        page.locator(".wsCandidate select").select_option("main")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        imported = page.request.get(url + "/api/workspace").json()
        new_id = imported["projects"][-1]["id"]
        assert [a["updates"] for a in imported["apps"]] == [
            [second["id"]], ["main", new_id], ["main", ext["id"], new_id],
        ]
        local.click(button="right")
        page.get_by_role("menuitem", name="Настроить обновляемые проекты…").click()
        expect(page.locator(existing_selector)).not_to_be_checked()
        expect(page.locator(f'#wsFields input[value="{new_id}"]')).to_be_checked()
        assert not errors, errors
    finally:
        browser.close()
        proc.terminate()
        proc.wait()
    print("Workspace OK")
