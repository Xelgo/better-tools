"""HTTP service editor acceptance on disposable Designer dumps and optional ibcmd."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch
from app import Conflict, Dump
from creation import catalog, create
from metadata import xml
from properties import inspect_xml, patch_xml

SERVICE = "ОбменТеста"
REL = f"HTTPServices/{SERVICE}.xml"
MODULE = f"HTTPServices/{SERVICE}/Ext/Module.bsl"
HANDLER = "ПринятьДанные"
GENERATED = "СтрокаЧтение"


def check_implicit():
    raw = (b'<MetaDataObject><HTTPService><Properties><Name>Trial</Name><RootURL>trial</RootURL>'
           b'<!--keep--></Properties><ChildObjects/></HTTPService></MetaDataObject>')
    props = {p["key"]: p for p in inspect_xml(raw)["nodes"][0]["props"]}
    assert patch_xml(raw, {}) == raw
    changes = {props["SessionMaxAge"]["id"]: "36000", props["ReuseSessions"]["id"]: "Use"}
    updated = patch_xml(raw, changes)
    assert b"<ReuseSessions>Use</ReuseSessions><SessionMaxAge>36000</SessionMaxAge>" in updated
    assert b"<!--keep-->" in updated
    assert patch_xml(raw, {props["ReuseSessions"]["id"]: "AutoUse"}) == raw
    raw = raw.replace(b"<ChildObjects/>", b"<ChildObjects><URLTemplate><Properties><Name>Path</Name>"
        b"</Properties><ChildObjects><Method><Properties><Name>Read</Name><HTTPMethod>GET</HTTPMethod>"
        b"</Properties></Method></ChildObjects></URLTemplate></ChildObjects>")
    missing = next(p for p in inspect_xml(raw)["nodes"][-1]["props"] if p["key"] == "Handler")
    assert missing["value"] == "" and b"<Handler>Run</Handler>" in patch_xml(raw, {missing["id"]: "Run"})


def verify(root):
    obj = xml(root / REL)[0]
    assert [obj.findtext("Properties/" + key) for key in ("RootURL", "ReuseSessions", "SessionMaxAge")] == [
        "example", "Use", "86400"]
    template = obj.find("ChildObjects/URLTemplate")
    assert template.findtext("Properties/Template") == "/items/{id}"
    assert [(m.findtext("HTTPMethod"), m.findtext("Handler"))
            for m in template.findall("ChildObjects/Method/Properties")] == [
        ("POST", HANDLER), ("GET", GENERATED)]
    text = (root / MODULE).read_text("utf-8-sig")
    assert HANDLER in text and text.count(f"Функция {GENERATED}(Запрос)") == 1


def exercise(page, root, url):
    path = root / REL
    before = path.read_bytes()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(6000)
    page.goto(url)
    tree = page.locator("#tree")
    routes = page.locator("#httpRoutes")

    def row(name):
        return tree.get_by_text(name, exact=True).first

    def open_service():
        page.wait_for_selector("#tree .projectRow")
        page.fill("#filter", SERVICE)
        row(SERVICE).click()
        expect(routes).to_be_visible()
        page.keyboard.press("Control+Alt+t")

    def field(key, pane="palette"):
        return page.locator(f'#{pane} [data-key="{key}"] :is(input,select,textarea)')

    def add(kind, name):
        routes.locator(f'[data-add="{kind}"]').click()
        expect(page.locator("#metadataKind")).to_have_value(kind)
        page.fill("#metadataName", name)
        page.click("#metadataDone")
        expect(page.locator("#metadataDialog")).to_be_hidden()
        expect(page.locator("#subject")).to_contain_text(name)

    open_service()
    expect(field("ReuseSessions")).to_have_value("AutoUse")
    expect(field("SessionMaxAge")).to_have_value("20")
    expect(page.locator('#palette [data-key="Module"] button')).to_have_text("Открыть")
    field("RootURL", "objectPage").fill("example")
    expect(field("RootURL")).to_have_value("example")
    field("ReuseSessions").select_option("DontUse")
    expect(field("SessionMaxAge")).to_be_disabled()
    field("ReuseSessions").select_option("Use")
    expect(field("SessionMaxAge")).to_be_enabled()
    field("SessionMaxAge").fill("86400")
    add("URLTemplate", "Строка")
    field("Template").fill("/items/{id}")
    add("Method", "Запись")
    expect(field("Handler")).to_have_value("")
    field("HTTPMethod").select_option("POST")
    field("Handler").fill(HANDLER)
    expect(routes).to_contain_text("/hs/example/items/{id}")
    expect(routes).to_contain_text(HANDLER)
    page.click("#undoDraft")
    expect(field("Handler")).to_have_value("")
    page.click("#redoDraft")
    expect(field("Handler")).to_have_value(HANDLER)
    row("Строка").click()
    expect(field("Template")).to_have_value("/items/{id}")
    add("Method", "Чтение")
    expect(field("HTTPMethod")).to_have_value("GET")
    routes.get_by_role("button", name="Переместить вверх").click()
    expect(routes.locator("button.Method").first).to_contain_text("Чтение")
    page.click("#undoDraft")
    expect(routes.locator("button.Method").first).to_contain_text("Запись")
    expect(field("Handler")).to_have_value("")
    assert before == path.read_bytes()
    page.click("#save")
    expect(page.locator("#status")).to_contain_text("импорта")
    before = path.read_bytes()
    expect(field("Handler")).to_have_value("")
    text = (root / MODULE).read_bytes()
    page.click('#objectPage [data-key="Handler"] button')
    page.wait_for_function("() => active.mode === 'bsl' && active.dirty")
    code = page.evaluate("editor.getValue()")
    assert code.count(f"Функция {GENERATED}(Запрос)") == 1 and "Новый HTTPСервисОтвет(" in code
    assert (root / MODULE).read_bytes() == text
    page.locator("#objectTabs").get_by_text("Основные", exact=True).click()
    expect(field("Handler")).to_have_value(GENERATED)
    page.click("#undoDraft")
    expect(field("Handler")).to_have_value("")
    page.click("#redoDraft")
    expect(field("Handler")).to_have_value(GENERATED)
    page.click('#palette [data-key="Handler"] button')
    page.wait_for_function("() => active.mode === 'bsl' && editor.getPosition().lineNumber > 3")
    assert page.evaluate("editor.getValue()") == code
    # The metadata refresh may replace the save message before Playwright reads it.
    page.evaluate("""() => {
        window.messages = [];
        new MutationObserver(() => messages.push($('status').textContent))
            .observe($('status'), {childList: true});
    }""")
    page.click("#save")
    page.wait_for_function("messages.some(text => text.includes('Сохраните также свойства сервиса'))")
    row("Чтение").click()
    expect(field("Handler")).to_have_value(GENERATED)
    assert before == path.read_bytes()
    page.keyboard.press("ControlOrMeta+s")
    expect(page.locator("#status")).to_contain_text("Сохранено")
    verify(root)
    page.reload()
    open_service()
    page.screenshot(path=".tools/http-service.png")
    row("Строка").click()
    page.screenshot(path=".tools/http-template.png")
    row("Запись").click()
    expect(field("HTTPMethod")).to_have_value("POST")
    expect(field("Handler")).to_have_value(HANDLER)
    expect(tree).not_to_contain_text("Шаблоны URL")
    expect(tree).not_to_contain_text("Методы")
    page.screenshot(path=".tools/http-method.png")
    page.click('#palette [data-key="Handler"] button')
    page.wait_for_function("active.mode === 'bsl' && editor.getPosition()?.lineNumber === 3")
    row("Чтение").click()
    field("Handler").fill("НетФункции")
    page.click('#palette [data-key="Handler"] button')
    page.wait_for_function("() => active.mode === 'bsl' && active.dirty")
    assert "Функция НетФункции(Запрос)" in page.evaluate("editor.getValue()")
    page.click("#undoDraft")
    page.wait_for_function("() => !active.dirty")
    row("Чтение").click()
    page.click("#undoDraft")
    row(SERVICE).click()
    page.emulate_media(color_scheme="dark")
    page.set_viewport_size({"width": 1010, "height": 680})
    page.screenshot(path=".tools/http-service-dark.png")
    assert not errors, errors
    verify(root)
    raw = path.read_bytes()
    for n in inspect_xml(raw)["nodes"]:
        for p in n["props"]:
            if p["key"] in {"HTTPMethod", "ReuseSessions", "SessionMaxAge"}:
                try:
                    patch_xml(raw, {p["id"]: "-1"})
                except ValueError:
                    continue
                raise AssertionError(p)


def run(base, exe=None):
    def ib(*args):
        proc = subprocess.run([exe, "infobase", *args, f"--db-path={base/'db'}", f"--data={base/'data'}"],
                              cwd=base, capture_output=True, timeout=150)
        log = (proc.stdout + proc.stderr).decode("utf8", "replace")
        if proc.returncode or "[ERROR]" in log or "[WARN]" in log:
            raise RuntimeError(log[-2000:])

    root = base / "src"
    if exe:
        ib("create")
        ib("config", "export", root)
    else:
        root.mkdir()
        (root / "Configuration.xml").write_text(
            '<MetaDataObject version="2.20" xmlns:v8="http://v8.1c.ru/8.1/data/core"><Configuration>'
            '<Properties><Name>Тест</Name></Properties><ChildObjects/></Configuration></MetaDataObject>', "utf8")
    dump = Dump(root)
    create(dump, dict(kind="HTTPService", name=SERVICE, revision=catalog(dump)["revision"]), Conflict)
    module = root / MODULE
    module.parent.mkdir(exist_ok=True, parents=True)
    module.write_text(f"#Область {HANDLER}\n\nФункция {HANDLER}(Запрос)\n"
                      "    Возврат Новый HTTPСервисОтвет(200);\nКонецФункции\n#КонецОбласти\n"
                      "Функция Чтение(Запрос)\n    Возврат Новый HTTPСервисОтвет(200);\nКонецФункции\n", "utf-8-sig")
    proc = subprocess.Popen([sys.executable, "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py",
                             str(root), "--port", "0"], stdout=subprocess.PIPE, text=True,
                            env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"), ONEC_NO_LSP="1"))
    try:
        with sync_playwright() as pw:
            browser = launch(pw)
            exercise(browser.new_page(viewport={"width": 1420, "height": 820}), root, proc.stdout.readline().strip())
            browser.close()
    finally:
        proc.terminate()
        proc.wait()
    if exe:
        ib("config", "import", root)
        ib("config", "export", base / "out")
        verify(base / "out")
    print("HTTP service OK", exe or "browser", flush=True)


if __name__ == "__main__":
    check_implicit()
    for binary in sys.argv[1:] or [None]:
        with TemporaryDirectory() as tmp:
            run(Path(tmp), binary)
