"""Edge acceptance for scoped BSL problems, using temporary projects and deterministic LSP reports."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, ".tools")
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch

files = ["Catalogs/Валюты/Ext/ObjectModule.bsl", "Catalogs/Валюты/Ext/ManagerModule.bsl",
         "Documents/Оплата/Ext/ObjectModule.bsl", "Documents/Оплата/Forms/Выбор/Ext/Form/Module.bsl"]
codes = ["ParseError", "MissingSpace", "UsingHardcodeSecretInformation", "WrongDataPathForFormElements"]
errors, starts = [], set()
large = False


def create(root):
    def write(rel, text):
        file = root / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8-sig")

    def descriptor(kind, name, children="", properties=""):
        return (f'<MetaDataObject version="2.20"><{kind}><Properties><Name>{name}</Name>{properties}</Properties>'
                f'<ChildObjects>{children}</ChildObjects></{kind}></MetaDataObject>')

    write("Configuration.xml", descriptor("Configuration", root.name,
          "<Catalog>Валюты</Catalog><Document>Оплата</Document><Subsystem>Финансы</Subsystem>"))
    write("Subsystems/Финансы.xml", descriptor("Subsystem", "Финансы", properties="<Content><Item>Catalog.Валюты</Item></Content>"))
    write("Catalogs/Валюты.xml", descriptor("Catalog", "Валюты"))
    write("Documents/Оплата.xml", descriptor("Document", "Оплата", "<Form>Выбор</Form>"))
    write("Documents/Оплата/Forms/Выбор.xml", descriptor("Form", "Выбор"))
    for file in files:
        write(file, "// Модуль\nА=1;\n")


def respond(route):
    data = route.request.post_data_json
    action, path = data["action"], data["path"]
    prefix = path.split("/")[0] + "/" if path.startswith("@") else ""
    if action == "status":
        starts.add(prefix)
        return route.fulfill(json=dict(state="ready", diagnostics=True))
    if action == "projectFiles":
        assert prefix in starts
        return route.fulfill(json=dict(paths=[prefix + f for f in files]))
    if action in ("diagnostic", "checkFile"):
        i = files.index(path[len(prefix):])
        item = dict(code=codes[i], severity=[1,4,2,2][i], quickFix=i == 1,
                    message=["Ошибка разбора исходного кода", "Не хватает пробела",
                             "Обнаружен секрет в коде", "Неверный путь к данным"][i],
                    range=dict(start=dict(line=1, character=1), end=dict(line=1, character=2)))
        if large and action == "checkFile" and i == 1:
            return route.fulfill(json=dict(items=[dict(item, message=f"Замечание {n}") for n in range(12000)]))
        return route.fulfill(json=dict(items=[item]))
    route.fulfill(json={})


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    folder = Path(tmp)
    for name in ["Основной", "Магазин"]:
        create(folder / name)
    proc = subprocess.Popen([sys.executable, "-I", "-B", "ZCode/packages/desktop/one-c/app.py",
                             folder / "Основной", "--port", "0"], stdout=subprocess.PIPE, text=True,
                             env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(folder/"profile"), ONEC_NO_LSP="1"))
    browser = launch(pw, headless=True)
    page = browser.new_page(viewport=dict(width=1410, height=900))
    page.on("pageerror", lambda e: errors.append(e.stack))
    page.route("**/api/bsl", respond)
    page.set_default_timeout(6000)
    try:
        page.goto(proc.stdout.readline().strip())
        from clean_dump import open_module
        open_module(page, files[2])
        page.wait_for_selector("#editor .view-line")
        page.click("#addProject")
        page.fill("#wsPath", str(folder/"Магазин"))
        page.click("#wsApply")
        expect(page.locator(".projectRow")).to_have_count(2)
        page.click("#toggleProblems")
        def scope(value):
            page.click("#problemFilter")
            page.check(f'#problemSettings [value="{value}"]')
            if value != "subsystems":
                page.click("#problemApply")

        scope("all")
        page.click("#checkProject")
        expect(page.locator("#projectProgress")).to_contain_text("Проверено 8")
        total = page.locator("#problemTotal")
        expect(total).to_have_text("8")
        expect(page.locator("#problemList .project")).to_have_count(2)
        page.locator("#problems").screenshot(path=".tools/problems-tree.png")
        page.click("#wsClose")
        page.set_viewport_size(dict(width=1180, height=1150))
        page.locator("#wsResize").hover()
        page.mouse.down()
        page.mouse.move(590, 555, steps=4)
        page.mouse.up()
        page.locator("#problems").screenshot(path=".tools/problems-wide.png")
        page.click("#problemFold")
        expect(page.locator("#problemList button")).to_have_count(2)
        page.click("#problemFold")
        page.click("#problemGroup")
        expect(page.locator("#problemList .level")).to_have_count(0)
        page.fill("#problemSearch", "Выбор")
        expect(total).to_have_text("2")
        page.fill("#problemSearch", "ParseError")
        page.locator("#problemList .problemEntry").first.click()
        page.wait_for_function('active?.path.startsWith("@") && editor.getPosition()?.lineNumber===2')
        page.fill("#problemSearch", "")
        scope("element")
        expect(total).to_have_text("1")
        scope("object")
        expect(total).to_have_text("2")
        expect(page.locator("#problemList")).to_contain_text("Модуль менеджера")
        scope("project")
        expect(total).to_have_text("4")
        page.click("#problemFilter")
        page.locator("#problemDialog").screenshot(path=".tools/problems-dialog.png")
        page.uncheck('#problemLevels [value="CRITICAL"]')
        page.click("#problemApply")
        expect(total).to_have_text("1")
        page.click("#problemFilter")
        page.uncheck('#problemTypes [value="coding"]')
        page.click("#problemApply")
        expect(total).to_have_text("0")
        page.click("#problemFilter")
        page.check("#problemAll")
        page.click("#problemApply")
        expect(total).to_have_text("8")
        page.click("#problemFilter")
        page.click("#problemDefaults")
        page.click("#problemApply")
        scope("subsystems")
        page.click("#problemSubsystems")
        page.check("#subList input")
        page.click("#applySub")
        page.click("#problemApply")
        expect(total).to_have_text("2")
        assert page.evaluate("subsystemPaths===null")
        page.emulate_media(color_scheme="dark")
        page.set_viewport_size(dict(width=1000, height=710))
        page.locator("#problems").screenshot(path=".tools/problems-dark.png")
        page.click("#problemFilter")
        page.locator("#problemDialog").screenshot(path=".tools/problems-filter-dark.png")
        page.click("#problemDefaults")
        page.click("#problemApply")
        large = True
        page.click("#checkProject")
        expect(page.locator("#projectProgress")).to_contain_text("Проверено 4")
        page.fill("#problemSearch", "Замечание")
        expect(total).to_have_text("12 000")
        assert page.locator("#problemList button").count() < 50
        page.eval_on_selector("#problemList", "list => list.scrollTop = list.scrollHeight")
        expect(page.locator("#problemList")).to_contain_text("Замечание 11999")
        page.fill("#problemSearch", "Замечание 9999")
        expect(total).to_have_text("1")
        assert not errors, errors
        print("BSL problem scopes OK")
    except Exception:
        print(errors, page.locator("#problems").inner_text()[:800])
        page.screenshot(path=".tools/problems-failure.png")
        raise
    finally:
        browser.close()
        proc.terminate()
        proc.wait()
