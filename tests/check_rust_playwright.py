"""Drive the actual Rust/WebView2 window. Requires an isolated debug build, never a user profile."""
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep

from playwright.sync_api import expect, sync_playwright

from check_native_ide import environment, project, sandbox
from rust_debug_scenario import check_debug, prepare_debug


def endpoint(profile, process):
    deadline = monotonic() + 35
    while monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(process.stderr.read().decode("utf8", "replace"))
        for file in profile.glob("one-c/windows/*/webview/EBWebView/DevToolsActivePort"):
            try:
                port, path = file.read_text("ascii").splitlines()[:2]
                if 0 < int(port) < 65536 and path.startswith("/devtools/browser/"):
                    return f"ws://127.0.0.1:{port}{path}"
            except (OSError, ValueError):
                pass
        sleep(0.1)
    raise TimeoutError("WebView2 did not announce a loopback port")


def run(exe, base, screenshot=None):
    root = base / "Playwright project"
    fixture = project(root)
    module = root / f"Documents/{fixture['doc']}/Ext/ObjectModule.bsl"
    original = module.read_text("utf-8-sig")
    env = environment(base, source=True)
    env.update(BT_IDE_PLAYWRIGHT="1", ONEC_SYSTEM_LANGUAGE="ru")
    prepare_debug(env, base)
    with sync_playwright() as pw:
        start = monotonic()
        with subprocess.Popen([exe, root], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                browser = pw.chromium.connect_over_cdp(endpoint(base / "profile", proc), timeout=20000)
                context = browser.contexts[0]
                if screenshot:
                    context.tracing.start(screenshots=True, snapshots=True, sources=True)
                page = context.pages[0] if context.pages else context.wait_for_event("page")
                errors = []
                page.on("pageerror", lambda error: errors.append(error.stack))
                page.set_default_timeout(15000)
                page.wait_for_selector("#tree .row")
                print(f"Rust + WebView2: tree ready after {monotonic()-start:.2f}s", flush=True)
                assert page.url.startswith("http://127.0.0.1:")
                page.evaluate("p=>openReference(p)", module.relative_to(root).as_posix())
                page.wait_for_selector("#editor .view-line")
                assert page.evaluate("editor.getModel().getLanguageId()") == "bsl"
                page.evaluate("editor.focus()")
                page.keyboard.press("Control+Home")
                page.keyboard.insert_text("// Playwright")
                page.keyboard.press("Enter")
                page.keyboard.press("Control+s")
                page.wait_for_function("active && !active.dirty && !active.saving")
                result = module.read_text("utf-8-sig")
                assert result.startswith("// Playwright\n") and original.strip() in result
                page.evaluate("async p=>show(await resolveFileNode(p),'form',false).then(()=>null)", fixture["path"] + ".xml")
                preview = page.frame_locator("#preview iframe")
                expect(preview.locator("th")).to_have_count(len(fixture["columns"]) + 1)
                tabs = preview.locator(".fp-pages-tab")
                tabs.last.click()
                expect(tabs.last).to_have_attribute("aria-selected", "true")
                if screenshot:
                    page.screenshot(path=screenshot)
                print("Playwright: module saved, form rendered and page selected", flush=True)
                with page.expect_event("domcontentloaded"):
                    page.keyboard.press("Control+r")
                page.wait_for_selector("#tree .row")
                check_debug(page, base, module.relative_to(root).as_posix())
                assert not errors, errors
                if screenshot:
                    context.tracing.stop(path=Path(screenshot).with_suffix(".zip"))
                if "--inspect" in sys.argv:
                    page.pause()
                page.evaluate("void window.btDesktop.close()")
                assert proc.wait(timeout=20) == 0
            except Exception:
                if screenshot and "context" in locals() and proc.poll() is None:
                    from contextlib import suppress
                    from playwright.sync_api import Error
                    with suppress(Error):
                        context.tracing.stop(path=Path(screenshot).with_suffix(".zip"))
                raise
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=10)


if __name__ == "__main__":
    if sys.platform != "win32":
        raise SystemExit("WebView2 CDP requires Windows. Use check_native_ide.py for system WebKit.")
    with sandbox() as base:
        run(Path(sys.argv[1]).resolve(), base, sys.argv[2] if len(sys.argv) > 2 else None)
