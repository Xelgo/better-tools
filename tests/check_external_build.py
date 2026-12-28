"""End-to-end external builds through the desktop reader and a disposable 1C database."""
import os
import errno
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
from playwright.sync_api import sync_playwright, expect
from designer_xml import ext_xml
from metadata import xml as read_xml
from platform1c import Platform, installed
from platform_paths import available, program
from project_setup import external_xml
from clean_dump import launch
from storage import workspace_scope


def fixture(path, kind):
    path.write_text(external_xml(kind, path.stem), encoding="utf-8-sig")
    module = path.with_suffix("") / "Ext/ObjectModule.bsl"
    module.parent.mkdir(parents=True)
    module.write_text("// Исходный", encoding="utf-8-sig")
    return module


def managed_form(descriptor):
    name = "Настройки"
    raw = descriptor.read_text("utf-8-sig").replace("<ChildObjects/>", f"<ChildObjects><Form>{name}</Form></ChildObjects>")
    descriptor.write_text(raw, "utf-8-sig")
    forms = descriptor.with_suffix("") / "Forms"
    form = forms / name / "Ext"
    form.mkdir(parents=True)
    (forms / (name + ".xml")).write_bytes(ext_xml(
        "MetaDataObject", "http://v8.1c.ru/8.3/MDClasses", "v8 xr", f'<Form uuid="{uuid4()}">'
        f'<Properties><Name>{name}</Name><Synonym/><Comment/><FormType>Managed</FormType></Properties></Form>',
        "2.20", versioned=True))
    (form / "Form.xml").write_bytes(ext_xml(
        "Form", "http://v8.1c.ru/8.3/xcf/logform", "v8", '<AutoCommandBar name="Панель" id="-1"/>'
        '<ChildItems><UsualGroup name="Группа" id="1"><Width>12</Width></UsualGroup></ChildItems>',
        "2.20", versioned=True))
    (form / "Form/Module.bsl").parent.mkdir()
    (form / "Form/Module.bsl").write_text("// Исходная форма", "utf-8-sig")
    return form.relative_to(descriptor.parent).as_posix()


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


def exercise_without_links(root, other_volume):
    runtime = root / ".metadata/BetterTools"
    input_dir = runtime / "tmp"
    input_dir.mkdir(parents=True)
    output = input_dir / "Загрузка.epf"
    output.write_bytes(b"ready build")

    def broken_copy(reader, writer):
        writer.write(reader.read(3))
        raise OSError("copy interrupted")

    for parent in {root, other_volume}:
        target = parent / "Размещение без ссылок/bin/Загрузка.epf"
        target.parent.parent.mkdir()
        descriptor = target.parent.parent / "Загрузка.xml"
        with (workspace_scope(SimpleNamespace(runtime=runtime)),
              patch("storage.profile", return_value=root / "profile"),
              patch("storage.os.link", side_effect=OSError(errno.ENOTSUP, "hard links unavailable")) as link):
            with patch("storage.shutil.copyfileobj", side_effect=broken_copy):
                try:
                    Platform.publish_external(output, target, descriptor, "id")
                except OSError as exc:
                    assert "copy interrupted" in str(exc)
                else:
                    raise AssertionError("The interrupted build was published")
            assert not target.parent.exists()
            Platform.publish_external(output, target, descriptor, "id")
            assert target.read_bytes() == output.read_bytes() and list(target.parent.iterdir()) == [target]
            target.write_bytes(b"original user's file")
            try:
                Platform.publish_external(output, target, descriptor, "id")
            except ValueError as exc:
                assert "уже существует" in str(exc)
            else:
                raise AssertionError("The existing result was overwritten")
            assert target.read_bytes() == b"original user's file" and link.call_count == 2

            race = target.with_name("Появился.epf")

            def create_before_fallback(_source, destination):
                destination.write_bytes(b"created by another writer")
                raise OSError(errno.ENOTSUP, "hard links unavailable")

            link.side_effect = create_before_fallback
            try:
                Platform.publish_external(output, race, descriptor, "id")
            except FileExistsError:
                pass
            else:
                raise AssertionError("Exclusive publication replaced a concurrent file")
            assert race.read_bytes() == b"created by another writer"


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
            events = get("events")["entries"]
            entry, = [e for e in events if e.get("outputPath") == str(result)]
            message = (f"Внешняя обработка {result.name} успешно обновлена." if ext == ".epf"
                       else f"Внешний отчёт {result.name} успешно обновлён.")
            assert entry["level"] == "info" and entry["message"] == message
            assert get("events/output", id=entry["id"])["outputPath"] == str(result)
            page.evaluate("window.oneCRevealBuild = async id => { window.revealed = id; return true; }")
            page.click("#toggleJournal")
            page.fill("#eventSearch", str(result))
            event = page.locator("#eventRows button")
            expect(event).to_contain_text(message)
            expect(event).to_contain_text(str(result))
            event.click()
            page.locator("#eventDetails").get_by_role("button", name=str(result), exact=True).click()
            assert page.evaluate("window.revealed") == entry["id"]
            page.click("#closeJournal")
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
            last_event = get("events")["entries"][-1]["id"]
            valid = xml.read_bytes()
            xml.write_bytes(valid.replace(b'version="2.20"', b'version="99.99"'))
            rev = post("save", path=address, revision=rev, text="// Ошибка загрузки")["revision"]
            wait("error")
            assert not any(e.get("outputPath") for e in get("events", after=last_event)["entries"])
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
    cloned = parent / "Клон общих внешних"
    marker = ".BetterTools/external-folder.json"
    branch = "synthetic-external-project-branch"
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

    def git(*args):
        return subprocess.check_output(["git", "-C", shared, "-c", "user.name=Acceptance", "-c",
                                        "user.email=test@example.invalid", *args], encoding="utf8", env=dict(os.environ))

    def wait(request, state):
        deadline = time.monotonic() + 100
        while (result := request("progress"))["state"] == "running":
            assert time.monotonic() < deadline, result
            time.sleep(.15)
        assert result["state"] == state, result
        return result

    def edit(request, project, text=None, *, rel=None, status=200, route="save", revision=None, **fields):
        address = project["prefix"] + (rel or (Path(project["path"]).stem + "/Ext/ObjectModule.bsl"))
        if revision is None:
            revision = request("document", path=address)["revision"]
        body = {} if text is None else {"text": text}
        return request(route, status=status, path=address, revision=revision, **body, **fields)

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
        git("init", "-q", "--template=", "-b", branch)
        # Reopen the original format with existing user rules and private settings.
        (shared / ".gitignore").write_bytes(b"/bin/\n/local-notes/\n")
        (shared / ".BetterTools/.gitignore").write_bytes(b"*\n# keep my rules\n")
        (shared / ".BetterTools/private.json").write_text("{}", "utf8")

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
        assert (shared / ".gitignore").read_bytes().startswith(b"/bin/\n/local-notes/\n")
        assert (shared / ".BetterTools/.gitignore").read_bytes().startswith(b"*\n# keep my rules\n")
        assert marker in git("ls-files", "--others", "--exclude-standard", "-z").split("\0")
        assert ".BetterTools/private.json" not in git("ls-files", "--others", "--exclude-standard", "-z").split("\0")
        assert marker in request("git", project=group["id"], op="files")["files"]
        request("git", project=group["id"], op="stage", paths=[marker])
        assert marker in git("diff", "--cached", "--name-only", "-z").split("\0")
        git("rm", "--cached", "--", marker)

        root_row = folder_row().locator("..")
        page.evaluate("() => gitTree.refresh({roots: [], paths: [], git: {}}, true)")
        expect(root_row.locator(".gitBranch")).to_have_text(branch)
        expect(page.locator("#tree [aria-level='2'] .gitBranch")).to_have_count(0)
        page.locator("#tree").evaluate("tree => tree.style.width = '192px'")
        for name in ("Загрузка", "Сводка"):
            row = page.get_by_role("treeitem", level=2).filter(has_text=name)
            sizes = row.evaluate("""row => {
                const {top, bottom} = row.getBoundingClientRect();
                const label = row.querySelector('.label');
                const wrapped = [...row.querySelectorAll('small')].filter(el => el.offsetHeight).some(el => {
                    const rect = el.getBoundingClientRect();
                    return rect.top < top || rect.bottom > bottom || getComputedStyle(el).whiteSpace !== 'nowrap';
                });
                return {name: label.textContent, width: label.clientWidth, contents: label.scrollWidth, wrapped};
            }""")
            assert sizes["width"] >= sizes["contents"] and not sizes["wrapped"], sizes
        page.locator("#tree").evaluate("tree => tree.style.removeProperty('width')")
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

        epf = shared / "bin/Загрузка.epf"
        erf = shared / "bin/Сводка.erf"

        def snapshot(path):
            return (path.read_bytes(), path.stat().st_mtime_ns) if path.exists() else None

        cases = [(processor, epf, erf, 31), (report, erf, epf, 42)]
        layouts = {p["id"]: managed_form(Path(p["path"])) for p, *_ in cases}
        for project, artifact, neighbor, width in cases:
            name = artifact.stem
            before = snapshot(neighbor)
            row = page.get_by_role("treeitem", level=2).get_by_text(name, exact=True)
            row.click(button="right")
            page.locator("#wsMenu").get_by_text("Открыть свойства", exact=True).click()
            comment = page.locator('#objectPage [data-key="Comment"] textarea')
            comment.fill("Отмена правки")
            page.keyboard.press("ControlOrMeta+z")
            assert snapshot(artifact) is None and snapshot(neighbor) == before
            comment.fill("Свойство " + name)
            with page.expect_response(lambda response: response.url.endswith("/api/save")) as saved:
                page.click("#save")
            assert "build" in saved.value.json(), saved.value.text()
            wait(request, "done")
            assert artifact.stat().st_size and snapshot(neighbor) == before
            outputs = [e.get("outputPath") for e in request("events")["entries"]]
            assert outputs.count(str(artifact)) == 1

            module_before = snapshot(artifact)
            for i in range(3):
                assert "build" in edit(request, project, f"// Модуль объекта {i}")
            wait(request, "done")
            assert snapshot(artifact) != module_before and snapshot(neighbor) == before

            form = layouts[project["id"]]
            module = form + "/Form/Module.bsl"
            module_before = snapshot(artifact)
            assert "build" not in edit(request, project, rel=module, route="preview")
            assert "build" not in edit(request, project, "// Исходная форма", rel=module)
            edit(request, project, "// Конфликт модуля формы", rel=module, revision="stale", status=409)
            assert snapshot(artifact) == module_before
            assert "build" in edit(request, project, "// Модуль формы " + name, rel=module)
            wait(request, "done")
            assert snapshot(artifact) != module_before and snapshot(neighbor) == before

            layout = form + "/Form.xml"
            doc = request("document", path=project["prefix"] + layout)
            group_prop = next(node for node in doc["nodes"] if node["kind"] == "UsualGroup")
            prop = next(prop for prop in group_prop["props"] if prop["key"] == "Width")["id"]
            layout_before = snapshot(artifact)
            assert "build" not in edit(request, project, rel=layout, changes={prop: "12"})
            edit(request, project, rel=layout, changes={prop: "19"}, revision="stale", status=409)
            assert snapshot(artifact) == layout_before
            await_form = project["prefix"] + form.removesuffix("/Ext") + ".xml"
            page.evaluate("path => window.openReference(path)", await_form)
            page.wait_for_function("() => active?.mode === 'form' && active.ready")
            page.locator("#outline").get_by_text("Группа", exact=True).click()
            field = page.locator('#palette [data-key="Width"] input')
            if not field.is_visible():
                page.dispatch_event("#panelToggle", "click")
            field.fill(str(width))
            with page.expect_response(lambda response: response.url.endswith("/api/save")) as saved:
                page.click("#save")
            assert "build" in saved.value.json(), saved.value.text()
            wait(request, "done")
            assert snapshot(artifact) != layout_before and snapshot(neighbor) == before

        assert {p.name for p in (shared / "bin").iterdir()} == {epf.name, erf.name}
        git("check-ignore", "-q", "bin/Загрузка.epf")
        git("add", "--all")
        staged = git("diff", "--cached", "--name-only", "-z").split("\0")
        assert marker in staged and not any(name.startswith(("bin/", ".BetterTools/private")) for name in staged)
        git("commit", "-qm", "Внешние объекты")
        git("clone", "-q", "--no-local", ".", cloned)
        assert (cloned / marker).is_file() and not (cloned / "bin").exists()

        for project, artifact, _, width in cases:
            out = root / (artifact.stem + ".xml")
            run_platform([platform / program("1cv8"), "DESIGNER", "/DisableStartupDialogs", "/DisableStartupMessages",
                          "/DumpExternalDataProcessorOrReportToFiles", out, artifact, "/Out", root / "dump.log"])
            assert "Модуль объекта 2" in (out.with_suffix("") / "Ext/ObjectModule.bsl").read_text("utf-8-sig")
            assert "Свойство " + artifact.stem in out.read_text("utf-8-sig")
            form = root / layouts[project["id"]]
            assert "Модуль формы " + artifact.stem in (form / "Form/Module.bsl").read_text("utf-8-sig")
            assert read_xml(form / "Form.xml").findtext("ChildItems/UsualGroup/Width") == str(width)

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
        failure = wait(request, "error")
        assert "недоступно приложение сборки" in failure["message"], failure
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

    with reader(cloned) as request:
        expect(page.locator(".projectRow")).to_have_count(1)
        assert {p["label"] for p in request()["projects"]} == {cloned.name, "Загрузка", "Сводка"}
        assert not (cloned / ".BetterTools/private.json").exists()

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
        assert any(e.get("outputPath") == str(erf) for e in request("events")["entries"])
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
            with tempfile.TemporaryDirectory(dir=shared) as scratch, tempfile.TemporaryDirectory(dir=project_parent) as target:
                exercise_without_links(Path(scratch), Path(target))
            exercise_folder(shared, pw, version, folder, Path(project_parent))
