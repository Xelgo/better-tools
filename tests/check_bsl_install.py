"""Real reader + Monaco. Supply a release app file for offline acceptance or opt in with --download."""
import argparse
from pathlib import Path
import sys
from zipfile import ZipFile
from tempfile import TemporaryDirectory

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
from bsl_install import VERSION
from playwright.sync_api import expect, sync_playwright
from clean_dump import dump, launch, open_module, serve, OBJECT_MODULE

draft = "Процедура Проверка()\n    А = ;\nКонецПроцедуры\n"


def check(browser, base, binary):
    root = dump(base / "Рабочая область")
    external = dump(base / "Проект")
    original = (root / OBJECT_MODULE).read_bytes()
    runtime = root / ".metadata/BetterTools"
    # Force the offline run through an unreachable loopback proxy.
    env = dict(https_proxy="http://127.0.0.1:1", no_proxy="") if binary else {}
    with serve(root, ONEC_NO_LSP="", ONEC_BSL_ANALYZER="", LOCALAPPDATA=str(base / "empty"),
               ZCODE_DATA_BASE_DIR=str(base / "profile"), **env) as url:
        page = browser.new_page(viewport={"width": 1350, "height": 810})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        open_module(page)
        page.evaluate("s => editor.setValue(s)", draft)
        badge = page.locator("#bslStatus")
        expect(badge).to_have_attribute("data-state", "missing")
        expect(badge).to_contain_text("Установить")
        page.click("#addProject")
        page.fill("#wsPath", str(external))
        page.click("#wsApply")
        expect(page.locator(".projectRow")).to_have_count(2)
        assert page.evaluate("bslContext.ensureStarted(projects.nodes[1].cfg.path)") == "missing"
        page.click("#toggleProblems")
        page.click("#bslDetails")
        page.click("#bslDismiss")
        badge.click()
        expect(page.locator("#bslRelease")).to_have_attribute(
            "href", f"https://github.com/itrous/bsl-analyzer/releases/tag/v{VERSION}")
        name = page.locator("#bslAsset").inner_text()
        target = base / f"profile/one-c/tools/bsl-analyzer/upstream/v{VERSION}"
        assert not (runtime / "tools").exists()
        assert not list(target.glob("*/*"))
        install = page.locator('.processChain[data-chain="bsl-install"]')
        if binary:
            page.click("#bslDownload")
            expect(page.locator("#bslDialog")).to_be_hidden()
            expect(install).to_have_attribute("data-state", "error", timeout=15000)
            assert not list((runtime / "tmp").glob("bsl-install-*"))
            badge.click()
        bad = base / "bad.zip"
        with ZipFile(bad, "w") as archive:
            archive.writestr(name, b"bad file")
        with page.expect_file_chooser() as chooser:
            page.click("#bslOffline")
        chooser.value.set_files(bad)
        expect(page.locator("#bslDialog")).to_be_hidden()
        page.wait_for_function("async () => (await api('progress')).bslProcesses.some(x => x.message.includes('SHA-256') && x.state==='error')")
        assert not list(target.glob("*/*"))
        entries = page.request.get(url + "/api/events?after=0").json()["entries"]
        assert any(e["source"] == "BSL" and "SHA-256" in e["message"] for e in entries)
        badge.click()
        if binary:
            packed = base / "offline.zip"
            with ZipFile(packed, "w") as archive:
                archive.write(binary, "release/" + name)
                archive.writestr("../ignored", b"unrelated")
            page.locator("#bslFile").set_input_files(packed)
        else:
            page.click("#bslDownload")
        expect(page.locator("#bslDialog")).to_be_hidden()
        page.evaluate("s => editor.setValue(s)", draft + "// В процессе")
        page.evaluate("s => editor.setValue(s)", draft)
        expect(install).to_have_attribute("data-state", "done", timeout=150000)
        assert len(list(target.glob("*/*"))) == 1
        expect(badge).to_have_attribute("data-state", "ready", timeout=150000)
        expect(badge).to_contain_text(VERSION)
        expect(page.locator("#checkProject")).to_be_enabled()
        page.wait_for_function("""() => monaco.editor.getModelMarkers({resource:editor.getModel().uri})
            .some(m => m.severity === monaco.MarkerSeverity.Error)""")
        assert page.evaluate("active.dirty && editor.getValue()") == draft
        assert page.evaluate("bslContext.ensureStarted(projects.nodes[1].cfg.path)") == "ready"
        assert not (external / ".metadata").exists()
        assert not list((runtime / "tmp").glob("bsl-install-*"))
        assert not (root / ".build/BetterTools").exists()
        assert (root / OBJECT_MODULE).read_bytes() == original
        if not page.locator("#checkProject").is_visible():
            page.click("#toggleProblems")
        page.click("#checkProject")
        expect(page.locator('.processChain[data-chain="bsl-scan"]')).to_have_attribute("data-state", "done", timeout=60000)
        assert not errors, errors
        page.close()

    # Two projects and no pinned editors. Warming the server must not start a full scan.
    with serve(root, ONEC_NO_LSP="", ONEC_BSL_ANALYZER="", LOCALAPPDATA=str(base / "empty"),
               ZCODE_DATA_BASE_DIR=str(base / "profile"), **env) as url:
        page = browser.new_page()
        actions = []
        page.on("request", lambda req: actions.append(req.post_data_json["action"])
                if req.url.endswith("/api/bsl") else None)
        page.goto(url)
        expect(page.locator(".projectRow")).to_have_count(2)
        expect(page.locator(".processChain[data-chain=bsl-start-main]")).to_have_attribute(
            "data-state", "done", timeout=30000)
        assert "status" in actions and not {"projectFiles", "checkFile", "install"}.intersection(actions), actions
        assert not page.locator("dialog[open]").count()
        page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--file", type=Path)
    mode.add_argument("--download", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = launch(pw)
        check(browser, Path(tmp).resolve(), args.file)
        browser.close()
    print("BSL installation, journal, hot diagnostics and external project OK")
