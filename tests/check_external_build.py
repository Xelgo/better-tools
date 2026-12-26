"""End-to-end external builds through the desktop reader and a disposable 1C database."""
import os
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from contextlib import contextmanager

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
from playwright.sync_api import sync_playwright, expect
from platform1c import installed
from platform_paths import available, program
from project_setup import external_xml
from clean_dump import launch


def fixture(path, kind):
    path.write_text(external_xml(kind, path.stem), encoding="utf-8-sig")
    module = path.with_suffix("") / "Ext/ObjectModule.bsl"
    module.parent.mkdir(parents=True)
    module.write_text("// Исходный", encoding="utf-8-sig")
    return module


def run_platform(args, *, cwd=None):
    subprocess.run(args, check=True, capture_output=True, timeout=90,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), cwd=cwd)


def create_base(folder, db):
    ibcmd = folder / program("ibcmd")
    if available(ibcmd):
        run_platform([ibcmd, "infobase", "create", f"--db-path={db}", f"--data={db.parent}/data"])
    else:
        run_platform([folder / program("1cv8"), "CREATEINFOBASE", f"File={db.name};",
                      "/DisableStartupDialogs", "/DisableStartupMessages", "/Out", db.parent / "create.log"], cwd=db.parent)
    assert (db / "1Cv8.1CD").is_file()


def exercise(root, pw, version, folder):
    db = root / "db"
    create_base(folder, db)
    cfg = root / "cfg"
    cfg.mkdir()
    (cfg / "Configuration.xml").write_text("<MetaDataObject><Configuration><Properties><Name>Demo</Name></Properties></Configuration></MetaDataObject>")
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile"), APPDATA=str(root / "appdata"), ONEC_NO_LSP="1")
    proc = subprocess.Popen([sys.executable, "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py",
                             cfg, "--port", "0"], stdout=subprocess.PIPE, text=True, env=env)
    try:
        url = proc.stdout.readline().strip().rstrip("/")
        browser = launch(pw)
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
            run_platform([folder / program("1cv8"), "DESIGNER", "/F", db, "/DisableStartupDialogs",
                          "/DisableStartupMessages", "/DumpExternalDataProcessorOrReportToFiles", out, result,
                          "/Out", root / "dump.log"])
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
            (root / "missing").rename(root / ("disconnected" + ext))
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


def exercise_folder(root, pw, version, platform, parent):
    area = root / "Рабочая область"
    area.mkdir()
    shared = parent / "Общие внешние"
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile"), APPDATA=str(root / "appdata"), ONEC_NO_LSP="1")
    browser = launch(pw)
    page = browser.new_page(viewport={"width": 1450, "height": 840})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    @contextmanager
    def reader(workspace):
        proc = subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py",
                                 workspace, "--port", "0"], stdout=subprocess.PIPE, text=True, env=env)
        try:
            url = proc.stdout.readline().strip().rstrip("/")
            assert url.startswith("http"), proc.poll()
            page.goto(url)

            def request(route="workspace", *, status=200, **body):
                endpoint = url + "/api/" + route
                if body and not (set(body) == {"path"} and route != "workspace"):
                    if route == "workspace":
                        body["revision"] = request()["revision"]
                    response = page.request.post(endpoint, headers={"Origin": url, "X-1C-Editor": "1"}, data=body)
                else:
                    response = page.request.get(endpoint, params=body)
                assert response.status == status, response.text()
                return response.json()

            yield request
        finally:
            proc.terminate()
            proc.wait(timeout=15)

    def folder_row():
        return page.locator(".projectRow").get_by_text(shared.name, exact=True)

    def finish():
        page.click("#wsApply")
        page.wait_for_function("!wsDialog.open || wsError.textContent", timeout=120000)
        assert not page.locator("#wsError").text_content(), page.locator("#wsError").text_content()

    def wait(request, state):
        deadline = time.monotonic() + 100
        while (result := request("progress"))["state"] == "running":
            assert time.monotonic() < deadline, result
            time.sleep(.15)
        assert result["state"] == state, result
        return result

    def edit(request, project, text=None, *, status=200, route="save", revision=None):
        name = Path(project["path"]).stem
        address = project["prefix"] + name + "/Ext/ObjectModule.bsl"
        if revision is None:
            revision = request("document", path=address)["revision"]
        body = {} if text is None else {"text": text}
        return request(route, status=status, path=address, revision=revision, **body)

    def link(target, destination):
        try:
            destination.symlink_to(target, target_is_directory=True)
            return destination.unlink
        except OSError:
            if os.name != "nt":
                raise
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", destination, target], check=True, capture_output=True)
            return destination.rmdir

    with reader(area) as request:
        choice = page.get_by_role("button", name="Создать внешние обработки/отчёты", exact=True)
        expect(choice).to_have_count(1)
        expect(page.locator('[data-create="processor"], [data-create="report"]')).to_have_count(0)
        choice.click()
        page.fill("#wsLabel", shared.name)
        page.uncheck("#wsDefaultPath")
        page.fill("#wsPath", str(parent))
        page.select_option("#wsVersion", version)
        finish()
        expect(folder_row()).to_be_visible()
        assert request()["projects"][0]["path"] == str(shared)
        assert not (shared / "bin").exists()
        subprocess.run(["git", "-C", shared, "init", "-q"], check=True)

    with reader(area) as request:
        expect(folder_row()).to_be_visible()
        page.click("#addProject")
        page.click("#wsAssistant")
        expect(page.locator('[data-create="externalFolder"]:visible')).to_have_count(1)
        expect(page.locator('[data-create="processor"], [data-create="report"]')).to_have_count(0)
        page.click("#wsCancel")
        for kind, name in (("processor", "Загрузка"), ("report", "Сводка")):
            folder_row().click(button="right")
            page.locator("#wsMenu").get_by_text("Создать обработку или отчёт…", exact=True).click()
            page.select_option("#wsKind", kind)
            page.fill("#wsName", name)
            finish()
            expect(page.get_by_role("treeitem", level=2).get_by_text(name, exact=True)).to_be_visible()
        expect(page.locator(".projectRow")).to_have_count(1)
        group, processor, report = request()["projects"]
        assert processor["externalFolder"] == report["externalFolder"] == group["id"]
        for project in (processor, report):
            xml = Path(project["path"])
            assert xml == shared / xml.stem / xml.name and xml.is_file()
            assert (xml.with_suffix("") / "Ext/ObjectModule.bsl").is_file()
        for name in ("bin", "сводка"):
            request(op="newExternalMember", id=group["id"], kind="report", name=name, status=400)
        assert not list(shared.glob("*.xml")) and not (shared / "bin").exists()
        assert "build" not in edit(request, processor, route="preview")
        assert "build" not in edit(request, processor, "")
        edit(request, report, "// конфликт", revision="stale", status=409)
        assert not (shared / "bin").exists()

        # Both types build without a database and publish only their own result.
        report_row = page.get_by_role("treeitem", level=2).get_by_text("Сводка", exact=True)
        report_row.click(button="right")
        page.locator("#wsMenu").get_by_text("Открыть свойства", exact=True).click()
        page.locator('#objectPage [data-key="Comment"] textarea').fill("Последняя сводка")
        with page.expect_response(lambda response: response.url.endswith("/api/save")) as saved:
            page.click("#save")
        assert "build" in saved.value.json(), saved.value.text()
        wait(request, "done")
        epf = shared / "bin/Загрузка.epf"
        erf = shared / "bin/Сводка.erf"
        assert not epf.exists() and erf.stat().st_size
        before = erf.read_bytes(), erf.stat().st_mtime_ns
        for i in range(3):
            assert "build" in edit(request, processor, f"// Редакция {i}")
        wait(request, "done")
        assert epf.stat().st_size and (erf.read_bytes(), erf.stat().st_mtime_ns) == before
        assert {p.name for p in (shared / "bin").iterdir()} == {epf.name, erf.name}
        subprocess.run(["git", "-C", shared, "check-ignore", "-q", "bin/Загрузка.epf"], check=True)

        for artifact in (epf, erf):
            out = root / (artifact.stem + ".xml")
            run_platform([platform / program("1cv8"), "DESIGNER", "/DisableStartupDialogs", "/DisableStartupMessages",
                          "/DumpExternalDataProcessorOrReportToFiles", out, artifact, "/Out", root / "dump.log"])
        assert "Редакция 2" in (root / "Загрузка/Ext/ObjectModule.bsl").read_text("utf-8-sig")
        assert "Последняя сводка" in (root / "Сводка.xml").read_text("utf-8-sig")

        descriptor = Path(processor["path"])
        valid = descriptor.read_bytes()
        good = epf.read_bytes()
        descriptor.write_bytes(valid.replace(b'version="2.20"', b'version="99.99"'))
        edit(request, processor, "// Сохранено при ошибке")
        assert epf.name in wait(request, "error")["message"]
        assert epf.read_bytes() == good
        assert "Сохранено при ошибке" in (descriptor.with_suffix("") / "Ext/ObjectModule.bsl").read_text("utf-8-sig")
        descriptor.write_bytes(valid)

        outside = root / "Другой каталог"
        outside.mkdir()
        fixture(outside / "Ссылка.xml", "processor")
        remove_link = link(outside, shared / "Ссылка")
        try:
            request(op="importExternalMember", id=group["id"], path=str(shared / "Ссылка/Ссылка.xml"), status=400)
        finally:
            remove_link()
        bin_folder = shared / "bin"
        old_bin = bin_folder.rename(shared / "saved-bin")
        remove_link = link(outside, bin_folder)
        try:
            edit(request, processor, "// Ссылка вместо bin")
            assert "ссыл" in wait(request, "error")["message"].lower()
            assert not (outside / epf.name).exists()
        finally:
            remove_link()
            old_bin.rename(bin_folder)

        imported = root / "Оригинал.epf"
        shutil.copyfile(epf, imported)
        # Preserve the old XML source while trying binary import into a different folder.
        request(op="newProject", kind="externalFolder", label="Для импорта", path=str(area), version=version)
        second = request()["projects"][-1]
        request(op="importExternalMember", id=second["id"], path=str(epf), status=400)
        result = request(op="importExternalMember", id=second["id"], path=str(imported))["projects"][-1]
        assert result["source"] == str(imported) and imported.read_bytes() == good
        assert Path(result["path"]) == area / "Для импорта/Загрузка/Загрузка.xml"
        assert not (area / "Для импорта/bin").exists()

        external_xml_path = root / "Подключаемая.xml"
        fixture(external_xml_path, "report")
        attached = request(op="importExternalMember", id=group["id"], path=str(external_xml_path))["projects"][-1]
        assert external_xml_path.is_file() and Path(attached["path"]).is_file()
        foreign = shared / "bin/Подключаемая.erf"
        foreign.write_bytes(b"User data")
        edit(request, attached, "// Свои исходники")
        assert "уже существует" in wait(request, "error")["message"]
        assert foreign.read_bytes() == b"User data"
        found = request("discover", path=str(shared), mode="folder")
        assert [p["kind"] for p in found["projects"]] == ["externalFolder"]
        candidates = request("discover", path=str(root), mode="external")["projects"]
        assert candidates and all("bin/" not in p["relative"] for p in candidates)
        assert (area / ".metadata/BetterTools").is_dir() and not (shared / ".metadata").exists()
        assert not any(shared.glob("**/.build/BetterTools"))

        cfg = root / "Конфигурация"
        cfg.mkdir()
        (cfg / "Configuration.xml").write_text(
            "<MetaDataObject><Configuration><Properties><Name>Demo</Name></Properties></Configuration></MetaDataObject>",
            encoding="utf8")
        owner = request(op="project", kind="configuration", path=str(cfg))["projects"][-1]["id"]
        request(op="project", id=group["id"], path=str(shared), owner=owner)
        edit(request, processor, "// Нет приложения")
        assert "по умолчанию" in wait(request, "error")["message"]
        db = root / "db"
        create_base(platform, db)
        request(op="bind", owner=owner, base=dict(kind="file", name="Тестовая ИБ", folder=str(db), version=version))
        edit(request, processor, "// С приложением")
        wait(request, "done")
        good = epf.read_bytes()
        db.rename(root / "disconnected")
        edit(request, processor, "// Недоступная база")
        assert "1Cv8.1CD" in wait(request, "error")["message"] and epf.read_bytes() == good

        absent = root / "Нет платформы"
        (absent / ".BetterTools").mkdir(parents=True)
        (absent / ".BetterTools/external-folder.json").write_text(json.dumps(dict(format=1, version="7.7.7.7")),
                                                                   encoding="utf8")
        test_object = absent / "Файл"
        test_object.mkdir()
        fixture(test_object / "Файл.xml", "processor")
        missing = request(op="project", kind="externalFolder", path=str(absent))["projects"][-1]
        edit(request, missing, "// Без установленной платформы")
        assert "7.7.7.7" in wait(request, "error")["message"] and not (absent / "bin").exists()

    with reader(shared) as request:
        expect(folder_row()).to_be_visible()
        expect(page.locator(".projectRow")).to_have_count(1)
        direct = request()["projects"]
        assert {p["label"] for p in direct} == {shared.name, "Загрузка", "Сводка", "Подключаемая"}
        assert all(p["externalFolder"] == direct[0]["id"] for p in direct[1:])
        assert request("progress")["state"] == "idle"
        direct_report = next(p for p in direct if p["label"] == "Сводка")
        edit(request, direct_report, "// Сохранено после прямого открытия")
        wait(request, "done")
    assert not errors, errors
    browser.close()
    print("Общая папка: создание, автосборка, выгрузка, импорт, перезапуск и прямое открытие OK", flush=True)


if __name__ == "__main__":
    args = [arg for arg in sys.argv[1:] if not arg.startswith("--")]
    prefix = args[0] if args else "8.3.27"
    version, folder = next((v, p) for v, p in installed().items() if v == prefix or v.startswith(prefix + "."))
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        if "--folder-only" not in sys.argv:
            legacy = root / "legacy"
            legacy.mkdir()
            exercise(legacy, pw, version, folder)
        shared = root / "shared"
        shared.mkdir()
        with tempfile.TemporaryDirectory(dir=os.getenv("BT_TEST_EXTERNAL_PARENT") or shared) as project_parent:
            exercise_folder(shared, pw, version, folder, Path(project_parent))
