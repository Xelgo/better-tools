"""Browser acceptance with a real local Git clone and disposable workspace profiles."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4
from contextlib import contextmanager

sys.path.insert(0, ".tools")
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


def descriptor(folder, name, extension=False):
    folder.mkdir(parents=True, exist_ok=True)
    purpose = "<ConfigurationExtensionPurpose>AddOn</ConfigurationExtensionPurpose>" if extension else ""
    (folder / "Configuration.xml").write_text(
        '<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" version="2.20">'
        '<Configuration uuid="b4bf5e61-ec1e-4c26-8352-565dead6d75a"><Properties>'
        f'<Name>{name}</Name>{purpose}</Properties><ChildObjects/></Configuration></MetaDataObject>',
        encoding="utf-8-sig",
    )


@contextmanager
def workspace(folder):
    folder.mkdir(exist_ok=True)
    process = subprocess.Popen(
        [sys.executable, "-B", "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py", str(folder), "--port", "0"],
        stdout=subprocess.PIPE, text=True,
        env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"), ONEC_NO_LSP="1", APPDATA=str(base)),
    )
    page = browser.new_page(viewport={"width": 900, "height": 540})
    errors = []
    try:
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(7000)
        page.goto(process.stdout.readline().strip())
        page.wait_for_selector("#projectAssistant:visible, .projectRow")
        yield page
        assert not errors, errors
    finally:
        page.close()
        process.terminate()
        process.wait()


def state():
    return page.request.get(page.url + "api/workspace").json()


def scan(folder, *, from_tree=False):
    if from_tree:
        page.click("#collapse")
        tree = page.locator("#tree")
        tree.click(button="right", position={"x": 30, "y": tree.bounding_box()["height"] - 20})
        page.get_by_role("menuitem", name="Импорт проекта из папки…").click()
    else:
        page.click("#addProject")
        page.locator("#wsFields").get_by_role("button", name="Найти в папке").click()
    page.fill("#wsPath", str(folder))
    page.click("#wsApply")
    page.wait_for_selector(".wsCandidate")


def reject(route, **body):
    before = state()
    response = page.request.post(
        page.url + "api/" + route, headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"},
        data={"revision": before["revision"], **body},
    )
    assert response.status == 400, response.text()
    assert state() == before


def verify_move_guards(base):
    sys.path.insert(0, "ZCode/packages/desktop/one-c")
    from git_workspace import execute
    from metadata import Dump
    from projects import Workspace

    area, project = base / "Workspace", base / "Isolated"
    area.mkdir()
    descriptor(project, "Остатки")
    registry = Workspace(Dump(area), base / "safety-profile/workspaces/isolated.json")
    try:
        registry.change(dict(op="project", revision=0, path=str(project)))
        (base / "db").mkdir()
        (base / "db" / "1Cv8.1CD").touch()
        registry.change(dict(op="bind", revision=1, owner="main",
                             base=dict(kind="file", folder=str(base / "db"), name="Test")))
        saved = registry.view()
        body = dict(op="connect", project="main", revision=2, token=str(uuid4()), confirm=True,
                    root=str(base / "local"), mode="new", folder="cf", source=str(project))

        def reject_move(**overrides):
            try:
                execute(registry, dict(body, **overrides))
            except ValueError:
                assert registry.view() == saved and (project / "Configuration.xml").exists()
            else:
                raise AssertionError("Expected move rejection")

        reject_move(folder="../escape")
        reject_move(root=str(project / "nested"))
        reject_move(origin="https://user:secret@example.invalid/test.git")
        assert not (base / "local").exists()
        reject_move(mode="existing", root=str(area))
        reject_move(revision=1)
        reject_move(source=str(area))
        (project / "1Cv8.1CD").touch()
        reject_move()
        (project / "1Cv8.1CD").unlink()
        nested = project / "nested"
        descriptor(nested, "ДругаяКонфигурация")
        reject_move()
        (nested / "Configuration.xml").unlink()
        nested.rmdir()
        with patch("projects.save_registry", side_effect=OSError("registry failure")):
            try:
                execute(registry, body)
            except OSError as error:
                assert "registry failure" in str(error)
            else:
                raise AssertionError("Registry failure was not propagated")
        assert (project / "Configuration.xml").exists() and registry.view() == saved
        root = base / "empty"
        root.mkdir()
        result = execute(registry, dict(body, root=str(root), token=str(uuid4())))
        assert not git(root, "remote")
        assert result["apps"] == saved["apps"] and result["defaults"] == saved["defaults"]
        assert not project.exists() and (root / "cf/Configuration.xml").exists()
        assert not list(base.glob(".bt-move-*"))
    finally:
        registry.close()


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    base = Path(tmp).resolve()
    verify_move_guards(base)
    repo, clone, area = base / "Исходники", base / "Копия", base / "Рабочая область"
    descriptor(repo / "cf", "Торговля")
    descriptor(repo / "cfe/ext1", "Скидки", True)
    descriptor(repo / "cfe/ext2", "Адреса", True)
    descriptor(repo / "cf/versions/other", "Архив")
    (repo / "broken").mkdir()
    (repo / "broken/Configuration.xml").write_text("<broken>")
    (repo / "Обмен.xml").write_text(
        "<MetaDataObject><ExternalDataProcessor><Properties><Name>Обмен</Name></Properties>"
        "<ChildObjects/></ExternalDataProcessor></MetaDataObject>", encoding="utf8",
    )
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "fixtures")
    browser = launch(pw)
    with workspace(area) as page:
        for bad in ("ext::invalid", "--help", "https://user:secret@example.org/test.git"):
            reject("discover", mode="git", repository=bad, path=str(base), folder=clone.name)
        assert not clone.exists()
        page.get_by_role("button", name="Импорт проектов из Git").click()
        page.get_by_role("button", name="Существующий локальный репозиторий").click()
        page.click("#wsApply")
        page.fill("#wsPath", str(repo))
        page.click("#wsApply")
        expect(page.locator(".wsCandidate")).to_have_count(5)
        page.click("#wsBack")
        expect(page.locator("#wsPath")).to_have_value(str(repo))
        page.click("#wsCancel")
        page.get_by_role("button", name="Импорт проектов из Git").click()
        page.get_by_role("button", name="Клонировать URI").click()
        page.click("#wsApply")
        page.fill("#wsRepository", str(repo))
        page.fill("#wsPath", str(base))
        page.fill("#wsFolder", clone.name)
        page.click("#wsApply")
        expect(page.locator(".wsCandidate")).to_have_count(5)
        expect(page.locator("#wsFields")).to_contain_text("cfe/ext1")
        page.click("#wsCancel")
        assert clone.exists() and not state()["projects"]
        reject("discover", mode="git", repository=str(repo), path=str(base), folder=clone.name)
        descriptor(clone / ".git/ignored", "НеПоказывать")
        scan(clone)
        expect(page.locator(".wsCandidate")).to_have_count(5)
        def row(name):
            return page.locator(".wsCandidate").filter(has=page.get_by_text(name, exact=True))
        row("Архив").locator("[type=checkbox]").uncheck()
        row("Обмен").locator("[type=checkbox]").uncheck()
        owner = row("Скидки").locator("select")
        expect(owner).to_have_value("")
        owner.select_option(index=1)
        expect(owner.locator("option:checked")).to_contain_text("Торговля")
        page.locator("#wsDialog").screenshot(path=".tools/git-projects.png")
        descriptor(clone / "cfe/ext2", "Подмена", True)
        page.click("#wsApply")
        expect(page.locator("#wsError")).not_to_be_empty()
        assert not state()["projects"]
        git(clone, "restore", "cfe/ext2/Configuration.xml")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.click("#collapse")
        expect(page.locator(".projectRow")).to_have_count(3)
        saved = state()
        assert saved["revision"] == 1
        projects = {p["label"]: p for p in saved["projects"]}
        assert projects["Торговля"]["id"] == projects["Скидки"]["owner"] == "main"
        assert projects["Адреса"]["kind"] == "extension" and not projects["Адреса"]["owner"]
        assert projects["Скидки"]["sourceUuid"] == projects["Торговля"]["sourceUuid"]
        service = clone / "cf/.BetterTools"
        assert service.is_dir()
        assert (area / ".metadata/BetterTools/logs/events.sqlite3").is_file()
        assert not list(clone.rglob("events.sqlite3"))
        descriptor(service / "copy", "СлужебнаяКопия")
        assert not page.request.get(page.url + "api/text?path=.BetterTools/copy/Configuration.xml").ok
        assert not git(clone, "status", "--porcelain")
    with workspace(area) as page:
        assert state()["projects"] == saved["projects"]
        scan(clone, from_tree=True)
        expect(page.locator(".wsCandidate input[type=checkbox]:disabled")).to_have_count(3)
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.click("#collapse")
        expect(page.locator(".projectRow")).to_have_count(5)
        assert state()["revision"] == 2
    with workspace(base / "Другая область") as page:
        scan(clone)
        expect(page.locator(".wsCandidate input:checked")).to_have_count(5)
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.click("#collapse")
        expect(page.locator(".projectRow")).to_have_count(5)
        assert not any(p["owner"] for p in state()["projects"])
    assert not git(clone, "status", "--porcelain")
    with workspace(clone / "cf") as page:
        logs = clone / "cf/.metadata/BetterTools/logs"
        assert (logs / "events.sqlite3").is_file()
        descriptor(logs / "copy", "СлужебнаяКопия")
        scan(clone)
        expect(page.locator(".wsCandidate")).to_have_count(5)
        assert not git(clone, "status", "--porcelain")
    assert (area / ".BetterTools").is_dir()
    move_area, dest = base / "Перенос", base / "Склад"
    source, addon, external = base / "Конфигурация", base / "Права", base / "Отчёт"
    descriptor(source, "Склад")
    descriptor(addon, "Права", True)
    (source / ".hidden/empty").mkdir(parents=True)
    (source / ".hidden/notes").write_bytes(b"abc\x00\r\n")
    (source / "ConfigDumpInfo.xml").write_bytes(b"<ConfigDumpInfo/>")
    external.mkdir()
    report = external / "Запасы.xml"
    report.write_text("<MetaDataObject><ExternalReport><Properties><Name>Запасы</Name></Properties>"
                      "<ChildObjects/></ExternalReport></MetaDataObject>", "utf8")
    with workspace(move_area) as page:
        page.set_default_timeout(12000)

        def attach(kind, path):
            page.click("#addProject")
            page.select_option("#wsKind", kind)
            page.fill("#wsPath", str(path))
            if kind != "configuration":
                page.select_option("#wsParent", "main")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()

        def wizard(index):
            page.click("#collapse")
            page.locator(".projectRow").nth(index).click(button="right")
            menu = page.locator("#wsMenu")
            assert not set(menu.get_by_role("menuitem").all_text_contents()).intersection(
                {"Открыть в Гит", "Приложения проекта", "Изменить привязку…", "Привязать базу…"})
            menu.get_by_text("Подключить к Git…").click()

        def choose_new(origin=""):
            expect(page.locator("#wsApply")).to_be_disabled()
            page.click("#gitNewRepo")
            page.fill("#wsNewGitRoot", str(dest))
            page.fill("#wsNewGitOrigin", origin)
            if origin:
                page.locator("#wsDialog").screenshot(path=".tools/git-origin.png")
            page.click("#wsApply")
            expect(page.locator("#wsGitOrigin")).to_have_value(origin)
            expect(page.locator("#wsGitRoot")).to_have_value(str(dest))
            assert not dest.exists()

        def finish_move(folder):
            expect(page.locator("#gitMoveTo")).to_have_text(str(dest / folder))
            page.check("#gitMoveConfirmed")
            page.click("#wsApply")
            page.wait_for_selector("#wsDialog:not([open]), #wsError:not(:empty)", state="attached")
            assert not page.locator("#wsDialog").is_visible(), page.locator("#wsError").inner_text()
            expect(page.locator("#gitSummary")).to_contain_text(dest.name)
            expect(page.locator("#gitFiles button").first).to_be_visible()

        # Reproduce an older reader's merge archive, including an extra Configuration.xml.
        legacy = addon / ".build/BetterTools"
        descriptor(legacy / "merge" / ("a" * 32), "Права", True)
        (legacy / "Removed").mkdir()
        (legacy / "Removed/archive.bin").write_bytes(b"keep")
        (legacy / ".gitignore").write_text("*\n")
        attach("configuration", source)
        attach("extension", addon)
        attach("external", report)
        before = state()["projects"]
        assert not legacy.exists()
        artifacts = move_area / ".metadata/BetterTools/projects"
        assert list(artifacts.glob("*/" + before[1]["id"] + "/merge/*/Configuration.xml"))
        assert next(artifacts.rglob("archive.bin")).read_bytes() == b"keep"
        assert not (addon / ".metadata").exists()
        wizard(0)
        choose_new()
        page.click("#wsCancel")
        assert source.is_dir() and not dest.exists()
        wizard(0)
        choose_new()
        # Exercise cancellation over the same HTTP channel while the writer is busy.
        bulk = source / "batch"
        bulk.mkdir()
        for i in range(1200):
            (bulk / str(i)).write_bytes(b"test" * 512)
        page.check("#gitMoveConfirmed")
        page.click("#wsApply")
        expect(page.locator("#gitTransfer")).to_be_visible()
        page.click("#wsCancel")
        expect(page.locator("#wsError")).to_contain_text("отменено")
        assert source.exists() and not dest.exists() and before == state()["projects"]
        page.click("#wsCancel")
        wizard(0)
        origin = "git@example.invalid:team/warehouse.git"
        choose_new(origin)
        page.locator("#wsDialog").screenshot(path=".tools/git-connect.png")
        finish_move("cf")
        assert git(dest, "remote", "get-url", "origin") == origin
        assert not source.exists() and (dest / "cf/.hidden/empty").is_dir()
        assert len(list((dest / "cf/batch").iterdir())) == 1200
        assert (dest / "cf/.hidden/notes").read_bytes() == b"abc\x00\r\n"
        assert (dest / "cf/ConfigDumpInfo.xml").exists()
        assert git(dest, "check-ignore", "cf/ConfigDumpInfo.xml")
        assert not git(dest, "diff", "--cached", "--name-only")
        git(dest, "config", "user.name", "Test")
        git(dest, "config", "user.email", "test@example.org")
        page.click("#gitPushHead")
        expect(page.locator("#gitPushUrl")).to_contain_text(origin)
        expect(page.locator("#wsFields")).to_contain_text("первый коммит")
        expect(page.locator("#wsApply")).to_be_disabled()
        page.click("#wsCancel")
        git(dest, "remote", "remove", "origin")
        page.click("#gitPushHead")
        expect(page.locator("#wsApply")).to_have_text("Сохранить")
        page.fill("#gitAddress", origin)
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden(timeout=25000)
        assert git(dest, "remote", "get-url", "origin") == origin
        assert not git(dest, "rev-parse", "--revs-only", "HEAD")
        page.locator('#gitFiles [data-path="Configuration.xml"]').click()
        page.click("#gitStage")
        expect(page.locator("#gitUnstage")).to_be_enabled()
        page.click("#gitUnstage")
        expect(page.locator("#gitStage")).to_be_enabled()
        assert not git(dest, "diff", "--cached", "--name-only")
        expect(page.get_by_text("Весь проект в индекс", exact=True)).to_have_count(0)
        expect(page.locator('#gitFiles [data-path=".hidden/notes"]')).to_be_visible()
        page.click("#gitStageAll")
        expect(page.locator("#gitUnstageAll")).to_be_enabled()
        page.click("#gitUnstageAll")
        expect(page.locator("#gitStageAll")).to_be_enabled()
        assert not git(dest, "diff", "--cached", "--name-only")
        assert (dest / "cf/.hidden/notes").is_file()
        page.click("#gitStageAll")
        expect(page.locator("#gitCommit")).to_be_enabled()
        page.fill("#gitMessage", "Начало")
        page.click("#gitCommit")
        page.click("dialog.question .yes")
        expect(page.locator("#gitCommits")).to_contain_text("Начало")
        assert not git(dest, "status", "--porcelain")
        page.click("#perspective button[value=development]")
        page.locator(".projectRow").first.click(button="right")
        expect(page.locator("#wsMenu")).to_contain_text("Открыть в Гит")
        page.locator("#wsMenu").get_by_text("Групповая разработка").click()
        expect(page.locator("#wsMenu")).to_contain_text("Показать историю")
        expect(page.locator("#wsMenu").get_by_text("Отправить ветку (push)")).to_be_enabled()
        page.keyboard.press("Escape")
        wizard(1)
        expect(page.locator("#wsGitRepository")).to_have_value(str(dest))
        expect(page.locator("#wsGitOrigin")).to_be_hidden()
        expect(page.locator("#wsGitRepository option:checked")).to_contain_text(str(dest / ".git"))
        page.locator("#wsDialog").screenshot(path=".tools/git-existing.png")
        expect(page.locator("#wsGitRoot")).to_have_value(str(dest))
        page.fill("#wsGitFolder", "cf")
        page.check("#gitMoveConfirmed")
        page.click("#wsApply")
        expect(page.locator("#wsError")).to_contain_text("уже существует")
        assert addon.exists()
        page.fill("#wsGitFolder", "cfe/Права")
        finish_move("cfe/Права")
        assert git(dest, "remote", "get-url", "origin") == origin
        assert not addon.exists()
        assert not (dest / "cfe/Права/.build").exists()
        assert not list(dest.rglob("archive.bin"))
        # The extension alone is indexed even when the configuration has pending changes.
        (dest / "cf" / "local.txt").write_text("unrelated change")
        page.click("#gitStageAll")
        expect(page.locator("#gitCommit")).to_be_enabled()
        assert git(dest, "diff", "--cached", "--name-only", "--", "cf") == ""
        assert git(dest, "diff", "--cached", "--name-only", "--", "cfe")
        git(dest, "add", "cf/local.txt")
        page.click("#gitUnstageAll")
        expect(page.locator("#gitStageAll")).to_be_enabled()
        assert git(dest, "diff", "--cached", "--name-only") == "cf/local.txt"
        git(dest, "reset", "-q", "--", "cf/local.txt")
        page.click("#gitStageAll")
        expect(page.locator("#gitCommit")).to_be_enabled()
        page.click("#perspective button[value=development]")
        wizard(2)
        expect(page.locator("#wsGitRepository option")).to_have_count(3)
        page.select_option("#wsGitRepository", "other")
        expect(page.locator("#wsGitRoot")).to_be_editable()
        page.select_option("#wsGitRepository", str(dest))
        expect(page.locator("#wsGitRoot")).not_to_be_editable()
        finish_move("erf/Запасы")
        assert not external.exists() and (dest / "erf/Запасы/Запасы.xml").is_file()
        moved = state()["projects"]
        reject("git", op="commit", project=moved[2]["id"], message="wrong project", confirm=True)
        assert git(dest, "rev-list", "--count", "HEAD") == "1"
        for old, new in zip(before, moved, strict=True):
            assert Path(new["gitRoot"]) == dest and Path(new["path"]).exists()
            assert all(old[k] == new[k] for k in old if k not in ("gitRoot", "path"))
        assert not list(base.glob(".bt-move-*"))
    with workspace(move_area) as page:
        assert state()["projects"] == moved
        expect(page.locator("#wsDialog")).to_be_hidden()
        page.click("#collapse")
        expect(page.locator(".projectRow")).to_have_count(3)
    browser.close()
    print("Git clone, discovery, cancellation, verified moves, shared worktree, first commit and restart OK")
