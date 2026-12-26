"""End-to-end external builds through the desktop reader and a disposable 1C database."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
from playwright.sync_api import sync_playwright, expect
from platform1c import installed
from project_setup import external_xml


def fixture(path, kind):
    path.write_text(external_xml(kind, path.stem), encoding="utf-8-sig")
    module = path.with_suffix("") / "Ext/ObjectModule.bsl"
    module.parent.mkdir(parents=True)
    module.write_text("// Исходный", encoding="utf-8-sig")
    return module


def exercise(root, pw):
    prefix = sys.argv[1] if len(sys.argv) > 1 else "8.3.27"
    version, folder = next((v, p) for v, p in installed().items() if v == prefix or v.startswith(prefix + "."))
    db = root / "db"
    subprocess.run([folder / "ibcmd.exe", "infobase", "create", f"--db-path={db}", f"--data={root}/data"],
                   check=True, capture_output=True, timeout=60)
    cfg = root / "cfg"
    cfg.mkdir()
    (cfg / "Configuration.xml").write_text("<MetaDataObject><Configuration><Properties><Name>Demo</Name></Properties></Configuration></MetaDataObject>")
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile"), APPDATA=str(root / "appdata"), ONEC_NO_LSP="1")
    proc = subprocess.Popen([sys.executable, "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py",
                             cfg, "--port", "0"], stdout=subprocess.PIPE, text=True, env=env)
    try:
        url = proc.stdout.readline().strip().rstrip("/")
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1450, "height": 840})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_selector(".projectRow")

        def get(route, **params):
            response = page.request.get(url + "/api/" + route, params=params)
            assert response.ok, response.text()
            return response.json()

        def post(route="workspace", status=200, **body):
            if route == "workspace":
                body["revision"] = get("workspace")["revision"]
            response = page.request.post(url + "/api/" + route, headers={"Origin": url, "X-1C-Editor": "1"}, data=body)
            assert response.status == status, response.text()
            return response.json()

        def wait(state):
            deadline = time.monotonic() + 90
            while (result := get("progress"))["state"] == "running":
                assert time.monotonic() < deadline
                time.sleep(.15)
            assert result["state"] == state, result

        base = dict(kind="file", name="Тест", folder=str(db), version=version)
        app = post(op="bind", owner="main", base=base)["apps"][0]
        page.reload()
        for name, kind, ext in [("Загрузка", "processor", ".epf"), ("Сводка", "report", ".erf")]:
            xml = root / (name + ".xml")
            module = fixture(xml, kind)
            build_root = cfg / ".metadata/BetterTools/projects" / next((cfg / ".BetterTools").glob("*/workspace.json")).parent.name
            page.click("#addProject")
            page.select_option("#wsKind", "external")
            page.fill("#wsPath", str(xml))
            page.select_option("#wsParent", "main")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).not_to_be_visible()
            row = page.locator(".projectRow").filter(has_text=name)
            expect(row).to_contain_text("Внешний отчёт" if ext == ".erf" else "Внешняя обработка")
            project = get("workspace")["projects"][-1]
            post(op="updates", id=app["id"], updates=[project["id"]], status=400)
            result = build_root / project["id"] / "bin" / (name + ext)
            assert not result.exists()
            row.click(button="right")
            page.locator("#wsMenu").get_by_text("Открыть свойства").click()
            comment = page.locator('#objectPage [data-key="Comment"] textarea')
            comment.fill("Новый комментарий")
            with page.expect_response(url + "/api/save") as response:
                page.click("#save")
            assert "build" in response.value.json(), response.value.text()
            expect(page.locator("#wsProgress")).to_be_visible()
            wait("done")
            expect(page.locator("#wsProgress")).to_have_text("Сборка завершена")
            assert result.stat().st_size
            address = project["prefix"] + module.relative_to(root).as_posix()
            rev = get("document", path=address)["revision"]
            unchanged = post("save", path=address, revision=rev, text="// Исходный")
            assert "build" not in unchanged
            post("save", status=409, path=address, revision="stale", text="// Конфликт")
            assert get("progress")["state"] == "done"
            post(op="run", id=app["id"], command="check")
            for i in range(3):
                doc = post("save", path=address, revision=rev, text=f"// Редакция {i}")
                assert "build" in doc
                rev = doc["revision"]
            wait("done")
            out = root / "out" / xml.name
            out.parent.mkdir(exist_ok=True)
            subprocess.run([folder / "1cv8.exe", "DESIGNER", "/F", db, "/DisableStartupDialogs",
                            "/DisableStartupMessages", "/DumpExternalDataProcessorOrReportToFiles", out, result,
                            "/Out", root / "dump.log"], check=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
            assert "Новый комментарий" in out.read_text("utf-8-sig")
            assert "Редакция 2" in (out.parent / module.relative_to(root)).read_text("utf-8-sig")
            before = result.read_bytes()
            valid = xml.read_bytes()
            xml.write_bytes(valid.replace(b'version="2.20"', b'version="99.99"'))
            rev = post("save", path=address, revision=rev, text="// Ошибка загрузки")["revision"]
            wait("error")
            assert result.read_bytes() == before and not list(root.glob(".bt-build-*"))
            xml.write_bytes(valid)
            (root / "missing").mkdir()
            (root / "missing" / "1Cv8.1CD").touch()
            missing = post(op="bind", owner="main", base={
                **base, "name": "Недоступна", "folder": str(root / "missing")
            })["apps"][-1]
            (root / "missing").rename(root / "disconnected")
            post(op="default", id=missing["id"])
            saved = post("save", path=address, revision=rev, text="// Сохранено")
            wait("error")
            assert result.read_bytes() == before and "Сохранено" in module.read_text("utf-8-sig")
            assert "Недоступна" in get("progress")["message"]
            post(op="unbind", id=missing["id"])
            post(op="unbind", id=app["id"])
            assert "build" not in post("save", path=address, revision=saved["revision"], text="// Автономно")
            assert result.read_bytes() == before
            app = post(op="bind", owner="main", base=base)["apps"][0]
            imported = post(op="project", kind="external", owner="main", path=str(result))["projects"][-1]
            copy = Path(imported["path"])
            assert copy.is_relative_to(cfg / "processors")
            copied = imported["prefix"] + module.relative_to(root).as_posix()
            post("save", path=copied, revision=get("document", path=copied)["revision"], text="// Копия")
            wait("done")
            assert (build_root / imported["id"] / "bin" / result.name).stat().st_size
            assert not (root / "bin").exists() and not (copy.parent / "bin").exists()
            assert result.read_bytes() == before
            print(ext, "OK", flush=True)
            page.reload()
        assert not errors, errors
        browser.close()
    finally:
        proc.terminate()
        proc.wait()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        exercise(Path(tmp), pw)
