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


def check_menu(page):
    menu = page.locator("nav#btMenuBar")
    expect(menu).to_be_visible()
    expect(page.locator("nav#btMenuBar > button:visible")).to_have_text(
        ["Файл", "Правка", "Вид", "Отладка", "Окно", "Справка"]
    )
    expect(menu.locator("#dbgMenuButton")).to_be_visible()
    menu.locator("#btMenuFile").click()
    page.locator("#btSettings").click()
    settings = page.locator("#wsDialog")
    expect(settings).to_be_visible()
    settings.locator("#wsCancel").click()
    expect(settings).to_be_hidden()

    width = page.evaluate("window.innerWidth")
    menu.locator("#btMenuView").click()
    page.locator("#btZoomIn").click()
    page.wait_for_function("w => window.innerWidth < w", arg=width)
    menu.locator("#btMenuView").click()
    page.locator("#btZoomReset").click()
    page.wait_for_function("w => window.innerWidth === w", arg=width)
    menu.locator("#btMenuWindow").click()
    page.locator("#btToolbar").click()
    expect(page.locator("#toolList")).to_be_visible()
    page.keyboard.press("Escape")
    print("Playwright: menu, IDE settings and native zoom verified", flush=True)


def check_close(proc, base, page):
    """Exercise the Windows title-bar close path while the reader is still shutting down."""
    import ctypes
    from ctypes import wintypes as w

    user = ctypes.windll.user32
    windows = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def collect(hwnd, _):
        pid = w.DWORD()
        user.GetWindowThreadProcessId(w.HWND(hwnd), ctypes.byref(pid))
        if pid.value == proc.pid and user.IsWindowVisible(w.HWND(hwnd)):
            windows.append(w.HWND(hwnd))
        return True

    user.EnumWindows(collect, 0)
    assert windows, "IDE window not found"
    window = max(windows, key=user.GetWindowTextLengthW)
    user.SendMessageW.restype = w.LPARAM
    for kind, location in enumerate(("title bar", "taskbar")):
        assert user.SendMessageW(window, 0x007F, kind, 0), f"Missing {location} icon"  # WM_GETICON
    print("Playwright: native title bar and taskbar icons verified", flush=True)
    # Exercise the actual native dialog, scoped to the disposable IDE process.
    page.evaluate("editor.focus()")
    page.keyboard.insert_text("// unsaved")
    page.wait_for_function("active?.dirty === true")
    for action in ("reload", "close"):
        if action == "reload":
            page.keyboard.press("Control+r")
        else:
            assert user.PostMessageW(window, 0x0010, 0, 0)
        deadline = monotonic() + 10
        dialog = None
        while dialog is None and monotonic() < deadline:
            windows.clear()
            user.EnumWindows(collect, 0)
            for candidate in windows:
                name = ctypes.create_unicode_buffer(96)
                user.GetClassNameW(candidate, name, len(name))
                if name.value == "#32770":
                    dialog = candidate
                    break
            sleep(0.05)
        assert dialog is not None, f"Missing {action} confirmation"
        assert user.PostMessageW(dialog, 0x0100, 13, 0)  # Enter must cancel
        while user.IsWindowVisible(dialog):
            assert monotonic() < deadline, "Confirmation did not close"
            sleep(0.05)
        assert user.IsWindowVisible(window)
        assert page.evaluate("active.dirty && editor.getValue().includes('// unsaved')")
    page.keyboard.press("Control+s")
    page.wait_for_function("active && !active.dirty && !active.saving")
    print("Playwright: Enter cancelled reload and close without losing the draft", flush=True)

    start = monotonic()
    assert user.PostMessageW(window, 0x0010, 0, 0)  # WM_CLOSE
    while user.IsWindowVisible(window):
        assert monotonic() - start < 6, "The IDE remained visible during shutdown"
        sleep(0.03)
    elapsed = monotonic() - start
    while not (base / "reader-stopping").exists():
        assert proc.poll() is None and monotonic() - start < 14, "Reader did not shut down normally"
        sleep(0.03)
    assert proc.poll() is None and not user.IsWindowVisible(window)
    assert proc.wait(timeout=15) == 0
    print(f"Playwright: window hidden after {elapsed:.2f}s, reader finished after {monotonic()-start:.2f}s")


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
                check_menu(page)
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
                expect(page.locator("#btMenuBar")).to_be_visible()
                check_debug(page, base, module.relative_to(root).as_posix())
                assert not errors, errors
                if screenshot:
                    context.tracing.stop(path=Path(screenshot).with_suffix(".zip"))
                if "--inspect" in sys.argv:
                    page.pause()
                check_close(proc, base, page)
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
