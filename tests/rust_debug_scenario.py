"""Exercise a debugger notification in the real reader, Rust window and WebView2 without 1C."""
from pathlib import Path

from playwright.sync_api import expect


def prepare_debug(env, base):
    """Keep the trigger out of production code. Only this test launch gets the shim."""
    source = Path(env["BT_IDE_SOURCE"])
    shim = base / "debug-reader"
    shim.mkdir()
    for name in ("app.py", "desktop_file.py"):
        code = f"import sys, runpy\nsys.path.insert(0, {str(source)!r})\n"
        if name == "app.py":
            code += f"""
import app
import atexit
from pathlib import Path
from threading import Thread
from time import sleep

@atexit.register
def slow_exit():
    Path({str(base / "reader-stopping")!r}).touch()
    sleep(1.5)

def signal():
    trigger = Path({str(base / "debug-error")!r})
    while not trigger.exists():
        sleep(0.05)
    app.notify_debug_window(error_view=True)

Thread(target=signal, daemon=True).start()
"""
        code += f"runpy.run_path({str(source / name)!r}, run_name='__main__')\n"
        (shim / name).write_text(code, encoding="utf8")
    env["BT_IDE_SOURCE"] = str(shim)


def check_debug(page, base, module):
    page.click("#dbgMenuButton")
    expect(page.locator("#dbgMenu button")).to_have_count(23)
    expect(page.locator("#dbgStep")).to_be_disabled()
    page.click("#dbgSettings")
    expect(page.locator("#wsDialog")).to_be_visible()
    page.click("#wsCancel")
    requests = []

    def respond(route):
        requests.append(route.request.post_data_json["op"])
        reply = dict(session="s1", address="", application="Тест", targets=[], stops={}, error="",
                     recording=False, canTerminate=False, version=0)
        if len(requests) == 1:
            reply["settings"] = dict(types=["Server"], users=[], errors=False, filters=[], points=[])
            reply["errorView"] = dict(path=module, line=2, module="Документ.Модуль", text="Пробное сообщение")
        route.fulfill(json=reply)

    page.route("**/api/debug", respond)
    try:
        (base / "debug-error").touch()
        page.wait_for_function("p => active?.ready && active.path === p && editor.getPosition()?.lineNumber === 2",
                               arg=module)
        expect(page.locator("#status")).to_contain_text("Пробное сообщение")
        assert requests[0] == "state"
        print("Playwright: debug menu, reader notification and jump to the error line", flush=True)
    finally:
        page.unroute("**/api/debug", respond)
