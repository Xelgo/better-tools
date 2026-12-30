"""Browser acceptance for first publication. All network operations stay in this fixture."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def serve(root):
    sys.path.insert(0, str(Path("ide/packages/desktop/one-c").resolve()))
    import app
    import git_command
    import git_workspace
    import git_publish

    original = git_workspace.run
    bare = root.parent / "remote.git"
    log = root.parent / "events"

    def event(text):
        with log.open("a", encoding="utf8") as out:
            print(text, file=out)

    def create():
        subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(bare)], check=True)

    def api(endpoint, payload=None):
        if endpoint == "user":
            return {"login": "sample"}
        if endpoint == "repos/sample/demo":
            return {"full_name": "sample/demo"} if bare.exists() else None
        if endpoint == "user/repos" and payload["name"] == "demo":
            event("create " + json.dumps(payload))
            create()
            return {"full_name": "sample/demo", "private": payload["private"]}
        raise ValueError("Unexpected API route")

    def isolated(folder, args, *extra, **options):
        if not args:
            return original(folder, args, *extra, **options)
        if args[0] == "ls-remote" and "--get-url" not in args:
            address = args[-2]
            event("probe " + address)
            if "offline" in address:
                raise ValueError("fatal: Could not resolve host: offline.invalid")
            if "denied" in address:
                raise ValueError("fatal: Authentication failed")
            if not bare.exists():
                if "github.com" in address:
                    raise ValueError("remote: Repository not found.")
                raise ValueError("remote: The project you were looking for could not be found or you don't have permission to view it.")
            return original(folder, ["ls-remote", "--", str(bare), "HEAD"])
        if args[0] == "push":
            address = original(folder, ["remote", "get-url", "--push", args[-2]]).strip()
            event("push " + address)
            if not bare.exists():
                create()
            args = ["-c", "url." + str(bare) + ".insteadOf=" + address, *args]
        return original(folder, args, **options)

    git_workspace.run = isolated
    git_publish.github_api = api
    env = git_command.process_env
    git_command.process_env = lambda values: dict(env(values), GIT_ALLOW_PROTOCOL="file")
    app.run(root, 0, False, False)


def check(root):
    sys.path.insert(0, ".tools")
    from playwright.sync_api import expect, sync_playwright
    from clean_dump import launch

    def git(*args):
        return subprocess.check_output(["git", "-C", root, *args], text=True).strip()

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.org")
    (root / "Configuration.xml").write_text(
        '<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" version="2.20">'
        '<Configuration uuid="b4bf5e61-ec1e-4c26-8352-565dead6d75a"><Properties>'
        '<Name>Test</Name></Properties><ChildObjects/></Configuration></MetaDataObject>')
    git("add", ".")
    git("commit", "-qm", "initial")
    bare = root.parent / "remote.git"
    events = root.parent / "events"
    process = subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", __file__, str(root)],
                               stdout=subprocess.PIPE, text=True,
                               env=dict(os.environ, ONEC_NO_LSP="1", ZCODE_DATA_BASE_DIR=str(root.parent / "profile")))
    try:
        with sync_playwright() as pw:
            browser = launch(pw)
            page = browser.new_page(viewport={"width": 1320, "height": 850})
            page.set_default_timeout(18000)
            page.goto(process.stdout.readline().strip())
            page.wait_for_selector("#navigator .panelHandle")
            page.click("#perspective button[value=git]")
            dialog = page.locator("#wsDialog")
            offer = page.locator("#gitPublish")
            apply = page.locator("#wsApply")
            page.click("#gitPushHead")
            for host, error in [("offline", "DNS"), ("denied", "доступ")]:
                page.fill("#gitAddress", "https://" + host + ".invalid/org/project.git")
                apply.click()
                expect(page.locator("#wsError")).to_contain_text(error, timeout=15000)
                expect(offer).to_be_hidden()
                assert not bare.exists()
            address = "https://github.com/sample/demo"
            page.fill("#gitAddress", address)
            apply.click()
            expect(offer).to_be_visible(timeout=15000)
            expect(offer).to_contain_text("sample/demo")
            expect(page.locator("#gitVisibility")).to_have_value("private")
            page.select_option("#gitVisibility", "public")
            expect(offer).to_contain_text("всем")
            page.fill("#gitTarget", "test")
            expect(offer).to_be_hidden()
            page.click("#wsCancel")
            assert not bare.exists() and not git("remote")
            git("remote", "add", "origin", address)
            page.click("#gitPushHead")
            expect(page.locator("#gitPushUrl")).to_be_visible()
            apply.click()
            expect(offer).to_be_visible(timeout=15000)
            expect(page.locator("#gitVisibility")).to_have_value("private")
            dialog.screenshot(path=".tools/git-publish-github.png")
            apply.click()
            expect(dialog).to_be_hidden(timeout=20000)
            assert git("rev-parse", "@{upstream}") == git("rev-parse", "HEAD")
            assert '"private": true' in events.read_text()
            page.click("#gitPushHead")
            expect(dialog).to_be_visible()
            apply.click()
            expect(dialog).to_be_hidden(timeout=20000)
            assert events.read_text().count("create ") == 1

            # The target may appear between the two clicks. Never publish on stale confirmation.
            bare.rename(root.parent / "saved-private.git")
            page.click("#gitPushHead")
            expect(dialog).to_be_visible()
            apply.click()
            expect(offer).to_be_visible(timeout=15000)
            git("init", "-q", "--bare", str(bare))
            apply.click()
            expect(page.locator("#wsError")).to_contain_text("изменилось", timeout=15000)
            assert not git("--git-dir=" + str(bare), "branch", "--list")
            assert events.read_text().count("create ") == 1
            bare.rename(root.parent / "empty.git")
            apply.click()
            expect(offer).to_be_visible(timeout=15000)
            page.select_option("#gitVisibility", "public")
            expect(page.locator("#gitPublicWarning")).to_be_visible()
            apply.click()
            expect(dialog).to_be_hidden(timeout=20000)
            assert '"private": false' in events.read_text()

            for i, address in enumerate(["ssh://git@code.example.org:2222/org/team/project.git",
                                         "git@gitlab.com:org/sample.git", "https://code.example.org/org/sample"]):
                bare.rename(root.parent / f"saved-{i}.git")
                if i == 2:
                    git("remote", "remove", "origin")
                else:
                    git("remote", "set-url", "origin", address)
                page.click("#gitPushHead")
                if i == 2:
                    page.fill("#gitAddress", address)
                else:
                    expect(page.locator("#gitPushUrl")).to_be_visible()
                apply.click()
                expect(offer).to_be_visible(timeout=15000)
                expect(offer).to_contain_text("GitLab")
                expect(page.locator("#gitVisibility")).to_be_hidden()
                if not i:
                    dialog.screenshot(path=".tools/git-publish-gitlab.png")
                assert not bare.exists()
                apply.click()
                expect(dialog).to_be_hidden(timeout=20000)
                assert git("--git-dir=" + str(bare), "rev-parse", "main") == git("rev-parse", "HEAD")
                assert "push " + address in events.read_text()
                assert git("remote", "get-url", "--push", "origin") == address
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        serve(Path(sys.argv[1]))
    else:
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "Test"
            folder.mkdir()
            check(folder)
        print("GitHub and generic push-to-create, offline, auth, cancellation and repeat push OK")
