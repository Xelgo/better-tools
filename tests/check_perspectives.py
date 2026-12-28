"""Acceptance for independent perspectives and Git in a disposable repository."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, ".tools")
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch


def check(root, pw):
    def git(*args):
        return subprocess.check_output(["git", "-C", root, *args], text=True, encoding="utf8").strip()

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.org")
    doc = root / "Configuration.xml"
    doc.write_text('<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" version="2.20">'
                   '<Configuration uuid="b4bf5e61-ec1e-4c26-8352-565dead6d75a"><Properties>'
                   '<Name>Проект</Name></Properties><ChildObjects/></Configuration></MetaDataObject>', encoding="utf8")
    file = root / "Текст.txt"
    file.write_text("first", encoding="utf8")
    (root / ".gitignore").write_text(".BetterTools/\n", encoding="utf8")
    git("add", ".")
    git("commit", "-qm", "initial")
    file.write_text("second", encoding="utf8")
    process = subprocess.Popen([sys.executable, "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py",
                                str(root), "--port", "0"], stdout=subprocess.PIPE, text=True,
                               env=dict(os.environ, ONEC_NO_LSP="1", ZCODE_DATA_BASE_DIR=str(root.parent / "profile")))
    try:
        url = process.stdout.readline().strip()
        browser = launch(pw)
        page = browser.new_page(viewport={"width": 1320, "height": 810})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(12000)
        page.goto(url)
        page.wait_for_selector("#navigator .panelHandle")
        modes = page.get_by_role("group", name="Перспектива")
        for name in ("Разработка", "Отладка", "Гит"):
            expect(modes.get_by_role("button", name=name, exact=True).locator("svg")).to_be_visible()
        modes.get_by_role("button", name="Отладка").press("Enter")
        expect(modes.locator("[aria-pressed=true]")).to_have_count(1)
        expect(modes.get_by_role("button", name="Отладка")).to_have_attribute("aria-pressed", "true")
        expect(page.locator('[data-dock-edge="left"] #navigator #tree')).to_be_visible()
        expect(page.locator('[data-dock-edge="bottom"] #dbgTargets')).to_be_visible()
        page.click("#dbgLocals .panelHandle")
        page.get_by_role("button", name="Справа", exact=True).click()
        page.click('[data-panel="dbgPoints"]')
        page.click("#dbgPoints .dbgClose")
        page.click("#perspective button[value=git]")
        expect(page.locator("#middle > section #gitDiff")).to_be_visible()
        expect(page.locator("#work")).to_be_hidden()
        expect(page.locator("#gitHint")).to_be_visible()
        page.click("#gitChanges .gitClose")
        page.click("#gitShowChanges")
        expect(page.locator("#gitChanges")).to_be_visible()
        page.click("#gitHistory .gitClose")
        page.click("#gitShowHistory")
        page.click("#gitCommits [data-hash]")
        expect(page.locator("#gitCommitInfo h3")).to_have_text("initial")
        page.click("#gitCommitInfo [data-patch]")
        expect(page.locator("#gitPatch")).to_contain_text("initial")
        expect(page.locator("#gitHint")).to_be_hidden()
        page.get_by_role("button", name="Текст.txt", exact=True).first.click()
        expect(page.locator("#gitDiff")).to_contain_text("+second")
        expect(page.locator("#gitPath")).to_have_value(file.name)
        page.click("#perspective button[value=development]")
        expect(page.locator("#gitDiffTab")).to_be_hidden()
        expect(page.locator("#work")).to_be_visible()
        page.click("#perspective button[value=git]")
        page.get_by_role("button", name="Текст.txt", exact=True).first.click()
        page.click("#gitStage")
        page.wait_for_selector("#gitChanges [data-staged=true]")
        assert git("diff", "--cached", "--name-only", "-z").rstrip("\0") == file.name
        expect(page.locator("#gitCommitAuthor")).to_have_value("Test <test@example.org>")
        page.fill("#gitCommitAuthor", "Автор <author@example.org>")
        page.fill("#gitCommitter", "Коммиттер <committer@example.org>")
        page.fill("#gitMessage", "second")
        page.locator("#gitChanges").screenshot(path=".tools/git-push-panel.png")
        page.click("#gitCommit")
        page.click("dialog.question .yes")
        expect(page.locator("#gitHistory")).to_contain_text("second", timeout=12000)
        assert git("log", "-1", "--format=%s") == "second"
        assert git("log", "-1", "--format=%an %ae %cn %ce") == "Автор author@example.org Коммиттер committer@example.org"
        expect(page.locator("#gitCommitAuthor")).to_have_value("Test <test@example.org>")

        def invoke(op, ok=True, **data):
            response = page.request.post(url + "api/git", data=dict(project="main", op=op, **data),
                                         headers={"Origin": url.rstrip("/"), "X-1C-Editor": "1"})
            assert response.ok == ok, response.text()
            return response.json()

        menu = page.locator("#wsMenu")
        restore = menu.get_by_text("Заменить на HEAD-ревизию")
        original = doc.read_bytes()
        doc.write_bytes(original + b"\n")
        file.write_text("staged", encoding="utf8")
        git("add", file.name)
        file.write_text("working", encoding="utf8")
        other = root / "new.bsl"
        other.write_text("keep", encoding="utf8")
        for paths in ([file.name, other.name], [file.name, "../outside"], [file.name, ".BetterTools/ui.json"]):
            invoke("restoreHead", False, paths=paths, confirm=True)
        assert file.read_text() == "working"
        page.click("#gitRefresh")
        changed = page.locator("#gitWorking [data-path]")
        expect(changed).to_have_count(3)
        changed.filter(has_text=other.name).click(button="right")
        expect(restore).to_be_disabled()
        page.keyboard.press("Escape")
        page.fill("#gitFileFilter", ".TXT")
        expect(changed).to_have_count(1)
        changed.first.click(button="right")
        menu.get_by_text("Добавить в индекс").click()
        expect(changed).to_have_count(0)
        page.locator("#gitStaged [data-path]").first.click(button="right")
        menu.get_by_text("Убрать из индекса").click()
        expect(changed).to_have_count(1)
        page.fill("#gitFileFilter", "")
        page.click("#gitTreeView")
        changed.filter(has_text=file.name).click()
        changed.filter(has_text=doc.name).click(modifiers=["ControlOrMeta"])
        for confirm in ("button:not(.yes)", ".yes"):
            changed.filter(has_text=file.name).click(button="right")
            expect(page.locator('#gitWorking [aria-pressed=true]')).to_have_count(2)
            restore.click()
            expect(page.locator("dialog.question")).to_contain_text(doc.name)
            assert file.read_text() == "working"
            page.click("dialog.question " + confirm)
        expect(changed).to_have_count(1)
        assert file.read_text() == "second" and doc.read_bytes() == original
        assert other.read_text() == "keep" and not git("diff", "--cached", "--name-only")
        other.unlink()
        page.click("#gitListView")

        nested = root / "Папка" / "Модуль"
        nested.mkdir(parents=True)
        files = [nested / f"File {i}.txt" for i in range(4)]
        for i, item in enumerate(files):
            item.write_text(str(i) if i else "")
        page.click("#gitRefresh")
        working = page.locator("#gitWorking [data-path]")
        staged = page.locator("#gitStaged [data-path]")
        expect(working).to_have_count(4)
        page.click("#gitTreeView")
        expect(page.locator("#gitWorking [data-folder]")).to_have_count(2)
        working.first.click()
        working.nth(2).click(modifiers=["Shift"])
        selected = page.locator('#gitWorking [data-path][aria-pressed=true]')
        expect(selected).to_have_count(3)
        working.nth(1).click(modifiers=["ControlOrMeta"])
        expect(selected).to_have_count(2)
        page.click("#gitListView")
        expect(selected).to_have_count(2)
        page.click("#gitStage")
        expect(staged).to_have_count(2)
        assert {Path(p).name for p in git("diff", "--cached", "--name-only", "-z").strip("\0").split("\0")} == {files[0].name, files[2].name}
        staged.first.click()
        page.keyboard.press("Shift+ArrowDown")
        expect(page.locator('#gitStaged [data-path][aria-pressed=true]')).to_have_count(2)
        page.click("#gitUnstage")
        expect(working).to_have_count(4)
        page.click("#gitTreeView")
        page.click("#gitWorkingCollapse")
        expect(working).to_have_count(0)
        page.locator("#gitWorking [data-folder]").first.focus()
        page.keyboard.press("ControlOrMeta+a")
        expect(page.locator("#gitStage")).to_be_enabled()
        page.click("#gitWorkingExpand")
        expect(selected).to_have_count(4)
        page.locator('#gitWorking [data-folder="Папка"]').click()
        expect(selected).to_have_count(4)
        page.click("#gitStage")
        expect(staged).to_have_count(4)
        page.fill("#gitMessage", "Текст")
        page.keyboard.press("ControlOrMeta+a")
        assert page.locator("#gitMessage").evaluate("el => el.selectionEnd-el.selectionStart") == 5
        files[1].write_text("modified")
        page.click("#gitRefresh")
        expect(working).to_have_count(1)
        working.first.click()
        expect(page.locator('#gitStaged [data-path][aria-pressed=true]')).to_have_count(0)
        page.click("#gitUnstageAll")
        expect(working).to_have_count(4)
        assert files[1].read_text() == "modified" and not git("diff", "--cached", "--name-only")
        invoke("stage", False, paths=["Папка/Модуль/File 1.txt", "../outside"])
        assert not git("diff", "--cached", "--name-only")
        for item in files:
            item.unlink()
        many = [nested / f"КириллицаНомер{i:06}.txt" for i in range(1200)]
        for i, item in enumerate(many):
            item.write_text(str(i))
        page.click("#gitRefresh")
        expect(page.locator("#gitWorking").locator("..").locator(".gitSectionBar span")).to_contain_text("1200", timeout=45000)
        page.locator("#gitWorking").evaluate("el => el.scrollTop = el.scrollHeight")
        working.last.click()
        page.keyboard.press("ControlOrMeta+a")
        page.click("#gitStage")
        expect(page.locator("#gitUnstageAll")).to_be_enabled(timeout=45000)
        assert {Path(p).name for p in git("ls-files", "-z", "--", "Папка").strip("\0").split("\0")} == {p.name for p in many}
        page.click("#gitUnstageAll")
        expect(page.locator("#gitStageAll")).to_be_enabled(timeout=45000)
        assert not git("diff", "--cached", "--name-only")
        for item in many:
            item.unlink()
        nested.rmdir()
        nested.parent.rmdir()
        git("mv", file.name, "Временное имя.txt")
        page.click("#gitRefresh")
        expect(page.locator("#gitUnstageAll")).to_be_enabled()
        page.click("#gitUnstageAll")
        expect(page.locator("#gitStageAll")).to_be_enabled()
        assert not git("diff", "--cached", "--name-only")
        (root / "Временное имя.txt").rename(file)
        extra = root / "Новый.txt"
        extra.write_text("additional", encoding="utf8")
        assert "+additional" in invoke("fileDiff", path=extra.name, staged=False)["text"]
        extra.unlink()
        invoke("stage", False, path="../outside")
        invoke("restore", False, path=file.name, ref="HEAD~1")
        invoke("diff", False, path=file.name, ref="--help")
        difference = invoke("diff", path=file.name, ref="HEAD~1")["text"]
        assert file.name in difference and "first" in difference
        invoke("restore", path=file.name, ref="HEAD~1", confirm=True)
        assert file.read_text() == "first"
        patch = invoke("patch")["text"]
        invoke("stash", confirm=True)
        assert file.read_text() == "second"
        invoke("apply", patch=patch, confirm=True)
        assert file.read_text() == "first"
        invoke("restore", path=file.name, ref="HEAD", confirm=True)
        invoke("create", branch="feature", confirm=True)
        assert git("branch", "--show-current") == "feature"
        invoke("switch", branch="main", confirm=True)
        assert git("branch", "--show-current") == "main"
        git("branch", "merged")
        invoke("deleteBranch", branch="merged", confirm=True)
        assert not git("branch", "--list", "merged")
        invoke("deleteBranch", False, branch="main", confirm=True)
        remote = root.parent / "remote.git"
        git("init", "--bare", str(remote))
        page.click("#gitRefresh")
        page.click("#gitPushHead")
        expect(page.locator("#gitRemote")).to_have_value("origin")
        expect(page.locator("#gitTarget")).to_have_value("main")
        page.fill("#gitAddress", str(remote))
        page.click("#wsCancel")
        assert not git("remote")
        page.click("#gitPushHead")
        page.fill("#gitAddress", "https://test:secret@example.invalid/remote.git")
        page.click("#wsApply")
        expect(page.locator("#wsError")).to_contain_text("без пароля")
        assert not git("remote")
        page.fill("#gitAddress", str(remote))
        page.fill("#gitTarget", "bad..name")
        page.click("#wsApply")
        expect(page.locator("#wsError")).not_to_be_empty()
        assert not git("remote")
        page.fill("#gitTarget", "main")
        page.locator("#wsDialog").screenshot(path=".tools/git-push-new.png")
        file.write_text("staged")
        git("add", file.name)
        file.write_text("working")
        cache = git("write-tree")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden(timeout=25000)
        assert git("rev-parse", "@{upstream}") == git("rev-parse", "HEAD")
        assert git("show", "origin/main:" + file.name) == "second"
        assert git("write-tree") == cache and file.read_text() == "working"
        git("restore", "--source=HEAD", "--staged", "--worktree", "--", file.name)
        page.click("#gitPushHead")
        expect(page.locator("#gitPushRemote")).to_have_value("origin")
        expect(page.locator("#gitPushUrl")).to_contain_text(str(remote))
        page.fill("#gitTarget", "preview")
        page.locator("#wsDialog").screenshot(path=".tools/git-push-existing.png")
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden(timeout=25000)
        assert git("rev-parse", "origin/preview") == git("rev-parse", "HEAD")
        assert git("rev-parse", "--abbrev-ref", "@{upstream}") == "origin/main"
        git("branch", "--set-upstream-to=origin/preview", "main")
        page.select_option("#gitAction", "push")
        expect(page.locator("#wsDialog")).to_be_visible()
        expect(page.locator("#gitTarget")).to_have_value("preview")
        git("switch", "-q", "--detach", "HEAD~1")
        page.click("#wsApply")
        expect(page.locator("#wsError")).to_contain_text("HEAD изменился", timeout=15000)
        page.click("#wsCancel")
        page.click("#gitPushHead")
        expect(page.locator("#wsDialog")).to_be_visible()
        expect(page.locator("#gitTarget")).to_have_value("")
        expect(page.locator("#wsApply")).to_be_disabled()
        page.fill("#gitTarget", "main")
        page.click("#wsApply")
        expect(page.locator("#wsError")).to_contain_text("Не удалось отправить HEAD", timeout=15000)
        page.click("#wsCancel")
        assert git("--git-dir=" + str(remote), "rev-parse", "main") == git("rev-parse", "main")
        git("switch", "-q", "main")
        git("branch", "--set-upstream-to=origin/main", "main")
        page.click("#gitPushHead")
        expect(page.locator("#wsDialog")).to_be_visible()
        expect(page.locator("#gitTarget")).to_have_value("main")
        git("remote", "set-url", "--push", "origin", str(root.parent / "changed.git"))
        page.click("#wsApply")
        expect(page.locator("#wsError")).to_contain_text("Адрес репозитория изменился", timeout=15000)
        page.click("#wsCancel")
        git("config", "--unset", "remote.origin.pushurl")
        invoke("push", confirm=True)
        assert git("rev-parse", "origin/main") == git("rev-parse", "HEAD")
        invoke("fetch", remote="origin", confirm=True)
        invoke("pull", remote="origin", branch="main", confirm=True)
        invoke("pushBranch", remote="origin", branch="copy", confirm=True)
        invoke("merge", ref="feature", confirm=True)
        invoke("rebase", ref="main", confirm=True)
        invoke("reset", ref="HEAD", confirm=True)
        invoke("stashApply", ref="stash@{0}", confirm=True)
        assert file.read_text() == "first"
        invoke("stashDrop", ref="stash@{0}", confirm=True)
        invoke("stage", path=file.name)
        invoke("unstage", path=file.name)
        invoke("restore", path=file.name, ref=":index", confirm=True)
        assert file.read_text() == "second"
        assert "second" in invoke("compare", path=file.name, other=doc.name)["text"]
        git("switch", "-q", "feature")
        file.write_text("feature", encoding="utf8")
        git("commit", "-qam", "feature")
        git("switch", "-q", "main")
        file.write_text("main", encoding="utf8")
        git("commit", "-qam", "main")
        invoke("merge", False, ref="feature", confirm=True)
        invoke("theirs", path=file.name, confirm=True)
        assert file.read_text() == "feature"
        invoke("ours", path=file.name, confirm=True)
        assert file.read_text() == "main"
        invoke("mergeAbort", confirm=True)
        invoke("ignore", path="generated.txt", confirm=True)
        assert git("check-ignore", "generated.txt") == "generated.txt"
        # Previous versions stored the comparison beside history in the bottom dock.
        layout = page.request.get(url + "api/layout").json()
        saved = layout["perspectives"]["git"]
        saved["docks"]["right"].append(saved["docks"]["left"].pop(0))
        saved["docks"]["bottom"].append(dict(tabs=["gitDiff"], active="gitDiff", weight=1000))
        saved["visible"].append("gitDiff")
        assert page.request.post(url + "api/layout", data=layout,
                                 headers={"Origin": url.rstrip("/"), "X-1C-Editor": "1"}).ok
        page.reload()
        page.wait_for_selector("#navigator .panelHandle")
        expect(page.locator("#perspective button[value=development]")).to_have_attribute("aria-pressed", "true")
        page.click("#perspective button[value=debug]")
        expect(page.locator('[data-dock-edge="right"] #dbgLocals')).to_be_visible()
        expect(page.locator('[data-dock-edge="left"] #navigator')).to_be_visible()
        expect(page.locator("#dbgPoints")).to_be_hidden()
        page.click("#perspective button[value=git]")
        expect(page.locator('[data-dock-edge="right"] #gitChanges')).to_be_visible()
        expect(page.locator('[data-dock-edge="bottom"] #gitHistory')).to_be_visible()
        expect(page.locator(".dock #gitDiff")).to_have_count(0)
        expect(page.locator("#middle > section #gitDiff")).to_be_visible()
        assert not errors, errors
        browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    project = Path(tmp).resolve() / "Проект"
    project.mkdir()
    check(project, pw)
print("Perspectives and Git OK")
