"""Exercise project removal only against disposable sources and isolated profiles."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
from playwright.sync_api import sync_playwright, expect
from clean_dump import launch
from metadata import Dump
from projects import Workspace
from unittest.mock import patch


def descriptor(folder, name, extension=False):
    folder.mkdir(parents=True, exist_ok=True)
    purpose = "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>" if extension else ""
    (folder / "Configuration.xml").write_text(
        f"<MetaDataObject><Configuration><Properties><Name>{name}</Name>{purpose}</Properties>"
        "</Configuration></MetaDataObject>", "utf8")


@contextmanager
def workspace(folder):
    folder.mkdir(exist_ok=True)
    proc = subprocess.Popen(
        [sys.executable, "-I", "-B", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py", folder, "--port", "0"],
        env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(profile), APPDATA=str(base), ONEC_NO_LSP="1"),
        stdout=subprocess.PIPE, text=True)
    page = browser.new_page(viewport={"width": 1100, "height": 680})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.set_default_timeout(6000)
        # Startup checks for interrupted writes after rendering the project tree.
        with page.expect_response(lambda response: (
            response.url.endswith("/api/workspace") and response.request.method == "POST"
            and response.request.post_data_json.get("op") == "unfinishedWrites"
        )) as startup:
            page.goto(proc.stdout.readline().strip())
        assert startup.value.json()["writes"] == []
        page.wait_for_selector("#projectAssistant:visible, .projectRow")
        yield page
        assert not errors, errors
    finally:
        page.close()
        proc.terminate()
        proc.wait()


def state():
    return page.request.get(page.url + "api/workspace").json()


def post(op, ok=True, **body):
    before = state()
    response = page.request.post(page.url + "api/workspace",
        headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"},
        data={"op": op, "revision": before["revision"], **body})
    assert response.status == (200 if ok else 400), response.text()
    if not ok:
        assert before == state()
    return response.json()


def remove(index=0):
    page.locator(".projectRow .removeProject").nth(index).click()
    expect(page.locator("#wsDeleteSources")).not_to_be_checked()


def confirm():
    page.click("#wsApply")
    expect(page.locator("#wsDialog")).to_be_hidden()


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    base = Path(tmp).resolve()
    profile, area, cfg, ext = [base / key for key in ("profile", "area", "cf", "ext")]
    descriptor(cfg, "Торговля")
    descriptor(ext, "Скидки", True)
    browser = launch(pw)
    with workspace(area) as page:
        post("project", path=str(cfg))
        key = post("project", path=str(ext), kind="extension", owner="main")["projects"][1]["id"]
        (base / "db").mkdir()
        (base / "db" / "1Cv8.1CD").touch()
        post("bind", owner="main", base={"kind": "file", "folder": str(base / "db"), "name": "Test"})
        page.reload()
        remove()
        page.click("#wsCancel")
        assert len(state()["projects"]) == 2
        page.locator(".projectRow").first.click(button="right")
        page.locator("#wsMenu").get_by_text("Удалить проект…").click()
        confirm()
        assert (cfg / "Configuration.xml").is_file()
        assert not state()["apps"] and not state()["defaults"]
        assert state()["projects"][0]["id"] == key and state()["projects"][0]["owner"] == ""
        expect(page.locator(".projectRow")).to_contain_text("Без конфигурации")
    with workspace(area) as page:
        assert page.request.get(page.url + "api/tree?path=@" + key + "/Configuration.xml").ok
        commands = []

        def track_command(request):
            if request.method == "POST" and request.url == page.url + "api/workspace":
                commands.append(request.post_data_json)

        page.on("request", track_command)
        (ext / "Ext").mkdir()
        (ext / "Ext/Module.bsl").write_text("// unique test source")
        remove()
        page.check("#wsDeleteSources")
        expect(page.locator("#wsApply")).to_be_enabled()
        expect(page.locator("#wsSourceHint")).to_contain_text("безвозвратно")
        expect(page.locator("#wsApply")).to_have_text("Удалить навсегда")
        page.uncheck("#wsDeleteSources")
        expect(page.locator("#wsApply")).to_have_text("Удалить из рабочей области")
        expect(page.locator("#wsSourceHint")).to_contain_text("останутся на месте")
        page.click("#wsCancel")
        assert (ext / "Ext/Module.bsl").is_file()
        remove()
        page.check("#wsDeleteSources")
        expect(page.locator("#wsApply")).to_be_enabled()
        page.locator("#wsDialog").screenshot(path=".tools/remove-project.png")
        assert not commands, commands
        confirm()
        assert len(commands) == 1 and commands[0]["op"] == "detach", commands
        assert commands[0]["deleteSources"] is True and "confirm" not in commands[0]
        expect(page.locator("#projectAssistant")).to_be_visible()
        expect(page.locator("#notice")).to_be_hidden()
        assert (ext / ".BetterTools").is_dir() and not (ext / "Configuration.xml").exists()
        assert not (ext / "Ext").exists()
        assert not (profile / "one-c/trash").exists()
        removed = page.locator('#processChains .processChain').filter(has_text="Удаление исходников")
        expect(removed).to_have_attribute("data-state", "done")
        expect(removed).to_contain_text("Удалено файлов")
        expect(removed.locator("time")).not_to_be_empty()
        assert not list(base.rglob("Module.bsl"))
        page.click("#addProject")
        page.fill("#wsPath", str(cfg))
        confirm()
        assert state()["projects"][0]["id"] != "main"
        expect(page.locator(".projectRow")).to_have_count(1)
    with workspace(base / "second") as page:
        post("project", path=str(cfg))
        post("detach", ok=False, id="main", deleteSources=True)
        post("detach", id="main")
    with workspace(area) as page:
        remove()
        confirm()
    (cfg / ".git").mkdir()
    (cfg / "README.md").write_text("preserve")
    descriptor(cfg / "nested", "Другое")
    with workspace(cfg) as page:
        remove()
        page.check("#wsDeleteSources")
        confirm()
        assert not (cfg / "Configuration.xml").exists()
        assert (cfg / ".git").is_dir() and (cfg / "nested/Configuration.xml").exists()
        assert (cfg / "README.md").read_text() == "preserve"
    external = base / "Выгрузка.xml"
    external.write_text('<MetaDataObject version="2.20"><ExternalDataProcessor><Properties><Name>Test</Name>'
                        '<Comment>Text</Comment></Properties><ChildObjects/></ExternalDataProcessor></MetaDataObject>', "utf8")
    module = external.with_suffix("") / "Ext/ObjectModule.bsl"
    module.parent.mkdir(parents=True)
    module.write_text("// test")
    original = external.with_suffix(".epf")
    original.write_bytes(b"original")
    with workspace(cfg) as page:
        post("project", kind="external", path=str(external))
        page.reload()
        expect(page.locator(".projectRow")).to_be_visible()
        page.click("#config")
        page.locator('#objectPage [data-key="Comment"] textarea').fill("Draft")
        remove()
        page.click("#wsApply")
        expect(page.locator("#wsError")).to_contain_text("сохраните")
        page.click("#wsCancel")
        page.click("#save")
        expect(page.locator(".tab.dirty")).to_have_count(0)
        remove()
        page.check("#wsDeleteSources")
        confirm()
        expect(page.locator('#processChains .processChain').filter(has_text="Удаление исходников").last).to_have_attribute("data-state", "done")
        assert not external.exists() and not module.exists() and original.read_bytes() == b"original"
        expect(page.locator(".tab")).to_have_count(0)
        page.keyboard.press("ControlOrMeta+Shift+t")
        expect(page.locator(".tab")).to_have_count(0)
    browser.close()
    rollback = base / "rollback"
    descriptor(rollback, "Rollback")
    registry = Workspace(Dump(rollback), profile / "one-c/workspaces/rollback.json")
    try:
        folder = rollback / "Ext"
        folder.mkdir()
        with (patch.object(registry, "save", side_effect=OSError("test failure")),
              patch("os.scandir", wraps=os.scandir) as scans):
            try:
                registry.change(dict(op="detach", revision=0, id="main", deleteSources=True))
            except OSError as error:
                assert str(error) == "test failure"
            else:
                raise AssertionError("Expected registry failure")
        assert (rollback / "Configuration.xml").is_file() and registry.state["projects"][0]["id"] == "main"
        assert all(call.args[0] not in (folder, str(folder)) for call in scans.call_args_list)
        save = registry.save

        def add_file_after_confirmation(updated):
            save(updated)
            (folder / "unexpected.txt").write_text("keep")

        with patch.object(registry, "save", side_effect=add_file_after_confirmation):
            result = registry.change(dict(op="detach", revision=0, id="main", deleteSources=True))
        assert not result["projects"] and str(folder) in result["removalError"]
        assert (folder / "unexpected.txt").read_text() == "keep"
    finally:
        registry.close()
    assert not (profile / "one-c/trash").exists()
    print("Permanent source deletion, cancellation, shared paths, registry failure and restart OK")
