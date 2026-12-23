"""Real reader + Monaco. Supply a release app file for offline acceptance or opt in with --download."""
import argparse
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, ".tools")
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
    with serve(root, ONEC_NO_LSP="", ONEC_BSL_ANALYZER="", LOCALAPPDATA=str(base / "empty"), **env) as url:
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
        target = Path(page.locator("#bslInstallPath").input_value())
        assert target.is_relative_to(runtime / "tools/bsl-analyzer/upstream/v0.4.10")
        assert not target.exists()
        assert target.parent.is_dir()
        if binary:
            page.click("#bslDownload")
            expect(page.locator("#bslReason")).to_contain_text("Не удалось скачать", timeout=12000)
            assert not target.exists() and not list((runtime / "tmp").glob("bsl-install-*"))
            shutil.copyfile(binary, target)
            with target.open("r+b") as file:
                first = file.read(1)[0]
                file.seek(0)
                file.write(bytes([first ^ 1]))
        else:
            target.write_bytes(b"wrong")
        page.click("#bslRetry")
        expect(page.locator("#bslReason")).to_contain_text("SHA-256")
        with target.open("rb") as file:
            assert file.read(1) == (bytes([first ^ 1]) if binary else b"w")
        entries = page.request.get(url + "/api/events?after=0").json()["entries"]
        assert any(e["source"] == "BSL" and "SHA-256" in e["message"] for e in entries)
        target.unlink()
        if binary:
            shutil.copyfile(binary, target)
            page.click("#bslRetry")
        else:
            page.click("#bslDownload")
        expect(badge).to_have_attribute("data-state", "ready", timeout=150000)
        expect(badge).to_contain_text("0.4.10")
        expect(page.locator("#checkProject")).to_be_enabled()
        page.wait_for_function("""() => monaco.editor.getModelMarkers({resource:editor.getModel().uri})
            .some(m => m.severity === monaco.MarkerSeverity.Error)""")
        assert page.evaluate("active.dirty && editor.getValue()") == draft
        assert page.evaluate("bslContext.ensureStarted(projects.nodes[1].cfg.path)") == "ready"
        assert not (external / ".metadata").exists()
        assert not list((runtime / "tmp").glob("bsl-install-*"))
        assert not (root / ".build/BetterTools").exists()
        assert (root / OBJECT_MODULE).read_bytes() == original
        assert not errors, errors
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
