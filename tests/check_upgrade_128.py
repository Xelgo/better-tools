"""Проверка двух установленных версий IDE на учебных данных."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess as sp
import sys
import time
import traceback
from unittest.mock import MagicMock
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect
sys.modules["check_metadata_scenarios"] = MagicMock()
from clean_dump import dump, DOCUMENT, FORM

mac = sys.platform == "darwin"
base = Path(os.environ["RUNNER_TEMP"]).resolve()
report = base / "report"
report.mkdir(exist_ok=True)
profile = base / "profile"
area, source, other = [base / s for s in ("Первая область", "Проект с пробелом", "Второй")]
env = dict(os.environ, ONEC_NO_LSP="1", ONEC_PYTHON=sys.executable, ZCODE_DATA_BASE_DIR=str(profile),
           ONEC_SYSTEM_LANGUAGE="ru-RU", PYTHONDONTWRITEBYTECODE="1")
module = "CommonModules/ОбщегоНазначения/Ext/Module.bsl"
form = f"Documents/{DOCUMENT}/Forms/{FORM}.xml"
errors = []


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def shot(p, name):
    p.wait_for_timeout(400)
    p.screenshot(path=report / (name + ".png"), timeout=6500,
                 mask=[p.locator("#wsPath, #wsFolder")], mask_color="#888")


def state():
    return {f.name: sha(f) for root in (area, profile) for f in root.rglob("*.json")
            if f.name in ("session.json", "theme.json", "language.json", "ide-settings.json")}


def sources():
    return {str(f.relative_to(source)): sha(f) for f in source.rglob("*") if f.suffix in (".bsl", ".xml")}


@contextmanager
def window(pw, exe, root, port):
    args = [exe, root, f"--remote-debugging-port={port}"]
    with (base / f"log-{port}").open("a") as log:
        proc = sp.Popen(args, env=env, stdout=log, stderr=log)
        try:
            address = f"http://127.0.0.1:{port}"
            for _ in range(150):
                assert proc.poll() is None, ("Выход IDE", proc.returncode)
                try:
                    with urlopen(address + "/json", timeout=1) as r:
                        if any(i["type"] == "page" and i["url"].startswith("http://127.") for i in json.load(r)):
                            break
                except OSError:
                    pass
                time.sleep(.2)
            browser = pw.chromium.connect_over_cdp(address, timeout=8000)
            p = next(p for ctx in browser.contexts for p in ctx.pages if p.url.startswith("http://127."))
            p.on("pageerror", lambda e: print("Ошибка страницы", str(e)[:160]))
            p.set_default_timeout(11000)
            p.set_viewport_size({"width": 1380, "height": 850})
            p.wait_for_selector("#projectAssistant:visible, .projectRow")
            yield p
            p.evaluate("flushTabs()")
            p.close(run_before_unload=True)
            assert proc.wait(timeout=15) == 0
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=12)
                except sp.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


def language(p, lang):
    if p.evaluate("document.documentElement.lang") != lang:
        p.evaluate("lang => { void ideLanguage.change(lang) }", lang)
        p.click("dialog.question .yes")
        p.wait_for_selector("html[lang=" + lang + "]")
        p.wait_for_selector("#projectAssistant:visible, .projectRow")
    assert p.evaluate("document.documentElement.lang") == lang


def theme(p, mode):
    for _ in range(3):
        if p.evaluate("ideTheme.mode") == mode:
            break
        with p.expect_response("**/api/theme") as r:
            p.click("#theme")
        assert r.value.ok
    assert p.evaluate("ideTheme.mode") == mode
    assert p.evaluate("document.body.classList.contains('dark')") == (mode == "dark")


def select_tab(p, path):
    p.evaluate("path => window.openReference(path)", path)
    print("Вкладка", p.evaluate("[active?.path, active?.mode, tabs.map(t=>t.path), $('status').innerText.slice(0,60)]"))
    p.wait_for_function("path => active?.ready && active.path === path", arg=path[:-4]+"/Ext/Form.xml" if path == form else path)


def prepare(exe):
    area.mkdir(exist_ok=True)
    if not source.exists():
        dump(source)
        dump(other)
    with sync_playwright() as pw, window(pw, exe, area, 19327) as p:
        language(p, "en")
        if not p.locator(".projectRow").count():
            p.click("#addProject")
            p.select_option("#wsKind", "configuration")
            p.fill("#wsPath", str(source))
            p.click("#wsApply")
            expect(p.locator("#wsDialog")).to_be_hidden()
        expect(p.locator(".projectRow")).to_have_count(1)
        theme(p, "dark")
        p.evaluate("ideSettings.open('debug')")
        if not p.locator("#wsProfileName").count():
            p.click("#profileAdd")
        p.fill("#wsProfileName", "Учебный профиль")
        p.click("#wsApply")
        expect(p.locator("#wsDialog")).to_be_hidden()
        select_tab(p, form)
        select_tab(p, module)
        p.evaluate("flushTabs()")
        shot(p, "01-before")
    data = state()
    print("Файлы", data)
    assert len(data) == 4
    (base / "before.json").write_text(json.dumps([data, sources()]))
    print("OK 1.0.27, отдельная область, внешний проект, две вкладки, профиль, English, тёмная тема")


if __name__ == "__main__" and sys.argv[1] == "before":
    prepare(Path(sys.argv[2]).resolve())


def check(name, p, run):
    print("Проверка", name)
    try:
        run()
        print("OK", name)
    except Exception:
        errors.append(name)
        traceback.print_exc(limit=4)
        if not p.is_closed():
            print(p.evaluate("[active?.path, document.documentElement.lang, ideTheme.mode, tabs.map(t=>t.path)]"))
            if p.locator("#wsDialog[open]").count():
                p.click("#wsCancel")


def restored(p):
    p.wait_for_function("active?.ready")
    print("После запуска", p.evaluate("[active.path, tabs.map(t=>t.path), ideSettings.profile()?.name]"))
    assert p.evaluate("active.path") == module
    assert p.evaluate("tabs.map(t=>t.path)") == [form, module]
    assert p.evaluate("ideSettings.profile()?.name") == "Учебный профиль"
    assert p.evaluate("document.documentElement.lang") == "en"
    assert p.evaluate("ideTheme.mode === 'dark' && document.body.classList.contains('dark')")
    assert state() == json.loads((base / "before.json").read_text())[0]
    shot(p, "02-after")


def preview(p, name):
    select_tab(p, form)
    cell = p.frame_locator("#preview iframe").locator('#form-preview .fp-item[data-id="1"]').first
    expect(cell).to_be_visible()
    assert cell.bounding_box()["width"] > 20
    print("Поле", cell.bounding_box())
    cell.click()
    expect(p.locator("#outline")).to_contain_text("Комментарий")
    shot(p, name)


def debug(p):
    p.click("#perspective button[value=debug]")
    for item in ("#dbgStack", "#dbgTargets", "#dbgLocals"):
        expect(p.locator(item)).to_be_visible()
    shot(p, "05-debug")
    p.evaluate("$('dbgSettings').click()")
    expect(p.locator("#dbgErrors")).to_be_visible()
    shot(p, "06-options")
    p.click("#wsCancel")
    with p.context.expect_page() as event:
        p.click("#dbgStack .panelDetach")
    stack = event.value
    stack.set_default_timeout(6000)
    stack.wait_for_selector("#dbgStack")
    shot(stack, "07-stack")
    stack.close()
    expect(p.locator("#dbgStack .panelDetach")).to_be_visible()
    p.click("#perspective button[value=development]")


def clipboard(p):
    select_tab(p, module)
    p.bring_to_front()
    p.evaluate("editor.focus()")
    mod = "Meta" if mac else "Control"
    p.keyboard.press(mod + "+a")
    p.keyboard.press(mod + "+c")
    p.wait_for_timeout(400)
    clip = sp.check_output(["pbpaste"] if mac else ["xclip", "-selection", "clipboard", "-o"], timeout=5)
    assert "СообщитьПользователю" in clip.decode()
    line = "// Проверка буфера Ёж"
    sp.run(["pbcopy"] if mac else ["xclip", "-selection", "clipboard"], input=line.encode(), check=True, timeout=5, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    p.keyboard.press(mod + "+v")
    p.wait_for_function("s => editor.getValue() === s", arg=line, timeout=4000)
    shot(p, "08-clipboard")
    p.keyboard.press(mod + "+z")
    p.wait_for_function("editor.getValue().includes('СообщитьПользователю') && !active.dirty")


def choose(p):
    p.evaluate("ideSettings.open('transfer')")
    settings = base / "Выбор файла.json"
    settings.write_text(json.dumps({"format":"better-tools-ide-settings", "version":1,
                                    "bindings":{}, "density":"medium"}))
    with p.expect_file_chooser() as pending:
        p.click("#settingsImport")
    pending.value.set_files(settings)
    expect(p.locator("#settingsResult")).to_contain_text("Настройки загружены", timeout=4500)
    shot(p, "09-import")
    p.click("#wsCancel")


def floating(p, text, name):
    p.click("#perspective button[value=development]")
    p.fill("#filter", text)
    with p.context.expect_page() as event:
        p.click("#navigator .panelDetach")
    nav = event.value
    nav.set_default_timeout(8000)
    expect(nav.locator("#filter")).to_have_value(text)
    nav.fill("#filter", text + "ы")
    assert p.evaluate("$('filter').value") == text + "ы"
    nav.click(".panelPin")
    expect(nav.locator(".panelPin")).to_have_attribute("aria-pressed", "true")
    nav.click(".panelPin")
    shot(nav, name)
    return nav


def pair(pw, exe, p):
    nav = floating(p, "Валют", "10-first")
    theme(p, "dark")
    nav.wait_for_selector("body.dark")
    with window(pw, exe, other, 19329) as second:
        language(second, "en")
        theme(second, "light")
        select_tab(second, module)
        other_nav = floating(second, "Товар", "11-second")
        print("Два окна", nav.title(), other_nav.title())
        assert p.url != second.url
        assert nav.evaluate("document.documentElement.lang") == "ru"
        assert other_nav.evaluate("document.documentElement.lang") == "en"
        assert not other_nav.locator("body.dark").count()
        assert nav.locator("#filter").input_value() == "Валюты"
        assert other_nav.locator("#filter").input_value() == "Товары"
        shot(nav, "12-first-while-second")
        shot(second, "13-other-area")
        other_nav.click(".panelDetach")
        expect(second.locator("#filter")).to_have_value("Товары")
        expect(nav.locator("#filter")).to_have_value("Валюты")
    nav.click(".panelDetach")
    expect(p.locator("#filter")).to_have_value("Валюты")
    p.fill("#filter", "")
    shot(p, "14-returned")


def layout(p):
    assert p.locator("#tabBar").bounding_box()["height"] == 30
    p.click("#layoutButton")
    p.fill("#layoutName", "Проверка")
    with p.expect_response(lambda r: r.url.endswith("/api/layout") and r.request.method == "POST" and r.ok):
        p.press("#layoutName", "Enter")
    p.click("#layoutButton")
    expect(p.locator("#layoutList")).to_contain_text("Проверка")
    shot(p, "18-layout")
    p.keyboard.press("Escape")
    p.bring_to_front()
    badge = p.locator("#mcpStatus")
    if badge.get_attribute("data-state") == "ready":
        badge.click()
        expect(badge).to_contain_text("URL скопирован")
        data = sp.check_output(["pbpaste"] if mac else ["xclip", "-selection", "clipboard", "-o"], timeout=4)
        assert data.decode().rstrip("/") == p.evaluate("location.origin")
        print("OK Кнопка MCP скопировала адрес своей области")
    else:
        print("Статус MCP",badge.get_attribute("data-state"))


def after(exe):
    assert state() == json.loads((base / "before.json").read_text())[0]
    with sync_playwright() as pw, window(pw, exe, area, 19328) as p:
        check("Восстановление", p, lambda: restored(p))
        check("Предпросмотр EN", p, lambda: preview(p, "03-dark"))
        language(p, "ru")
        theme(p, "light")
        check("Предпросмотр RU", p, lambda: preview(p, "04-light"))
        check("Отладка", p, lambda: debug(p))
        check("Выбор файла", p, lambda: choose(p))
        check("Буфер", p, lambda: clipboard(p))
        check("Две рабочие области", p, lambda: pair(pw, exe, p))
        check("Вкладки и раскладка", p, lambda: layout(p))
    assert sources() == json.loads((base / "before.json").read_text())[1]
    assert not (source / ".build").exists()
    assert not errors, errors


if __name__ == "__main__" and sys.argv[1] == "after":
    after(Path(sys.argv[2]).resolve())


def installed():
    print(platform.system(), platform.machine())
    if mac:
        assert platform.machine() == "arm64"
    folder = base / "packages"
    starter = base / "starter" / ("Better Tools Starter.app/Contents/MacOS/Better Tools Starter"
                                 if mac else "better-tools-starter")

    def cli(*args):
        return json.loads(sp.check_output([starter, "--cli", *args], env=env, timeout=100))

    def install(version):
        record = next(i for i in cli("catalog", folder) if i["kind"] == "ide" and i["version"] == version)
        jobs = cli("install", folder, "ide", version, record["digest"])["ide"]
        exe = Path(jobs[version])
        if mac:
            sp.run(["codesign", "--verify", "--deep", "--strict", exe.parents[2]], check=True)
        print("Установлены", sorted(jobs))
        return exe

    def processes():
        return [line.strip().split(None, 1) for line in sp.check_output(
            ["ps", "-axww", "-o", "pid=,args="], text=True, env=dict(env, LC_ALL="en_US.UTF-8" if mac else "C.UTF-8")
        ).splitlines() if line.strip()]

    def launch(exe):
        with (base / "start.log").open("w") as output:
            sp.run([starter, area], env=env, stdout=output, stderr=output, check=True, timeout=35)
        time.sleep(3)
        jobs = processes()
        pids = [int(pid) for pid, cmd in jobs if cmd.startswith(str(exe)) and "--type=" not in cmd]
        assert pids
        try:
            assert any("--electron-bsl " + str(area) in cmd for _, cmd in jobs)
            if mac:
                swift = base / "windows.swift"
                swift.write_text("""import CoreGraphics
for w in CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as! [[String: Any]] {
  let b = w["kCGWindowBounds"] as! [String: Any]
  if (w["kCGWindowLayer"] as? Int) == 0, (b["Height"] as! Double) > 300 { print(w["kCGWindowOwnerName"] ?? "") }
}""")
                assert "Better Tools IDE" in sp.check_output(["swift", swift], text=True, timeout=45)
            else:
                assert any(sp.run(["xdotool", "search", "--onlyvisible", "--pid", str(pid)], timeout=5).returncode == 0 for pid in pids)
            print("OK Стартер открыл окно 1.0.28, найден процесс чтения первой области")
        finally:
            for pid in pids:
                if any(job == str(pid) and cmd.startswith(str(exe)) for job, cmd in processes()):
                    try:
                        os.kill(pid, 15)
                    except ProcessLookupError:
                        pass
            for _ in range(60):
                if not any(cmd.startswith(str(exe)) for _, cmd in processes()):
                    break
                time.sleep(.25)

    def dialogs(exe):
        swift = base / "panels.swift"
        swift.write_text("""import CoreGraphics
for w in CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as! [[String: Any]] {
  let b = w["kCGWindowBounds"] as! [String: Any]
  if (w["kCGWindowLayer"] as? Int) == 0, (b["Height"] as! Double) > 200 {
    print(w["kCGWindowOwnerPID"]!, w["kCGWindowNumber"]!, w["kCGWindowOwnerName"] ?? "")
  }
}""")
        probe = base / "panels"
        sp.run(["swiftc", swift, "-o", probe], check=True, timeout=50)

        def windows():
            return set(sp.check_output([probe], text=True, timeout=6).splitlines())

        def helpers(mode):
            return [int(pid) for pid, cmd in processes() if str(exe.parents[1]) in cmd
                    and "/platform1c.py " + mode + " " in cmd]

        with sync_playwright() as pw, window(pw, exe, area, 19330) as p:
            p.wait_for_function("active?.ready")
            for mode in ("processor", "restore", "backup", "cf", "cfe"):
                start = windows()
                p.evaluate("""mode => {
                    window.pick = null;
                    apiFetch('browse', {method: 'POST', headers: {'Content-Type':'application/json','X-1C-Editor':'1'},
                      body:JSON.stringify({mode})}).then(async r=>window.pick=[r.status,await r.text()])
                }""", mode)
                found = False
                try:
                    for _ in range(30):
                        p.wait_for_timeout(300)
                        result = p.evaluate("window.pick")
                        if result is not None:
                            print("Ответ выбора", mode, result[0], result[1][:95])
                            break
                        ids = helpers(mode)
                        seen = windows() - start
                        if ids and any(int(i.split()[0]) in ids or "panel" in i.lower() for i in seen):
                            print("OK Окно выбора", mode)
                            found = True
                            break
                finally:
                    for pid in helpers(mode):
                        try:
                            os.kill(pid, 15)
                        except ProcessLookupError:
                            pass
                if not found:
                    print("Открытие не подтверждено", mode)
                p.wait_for_function("window.pick !== null", timeout=6000)

    if mac:
        tools = base / "download"
        tools.mkdir()
        (tools / "curl").symlink_to("/usr/bin/curl")
        runtime = dict(env, BT_TEST_PYTHON_DIRS="", PATH=str(tools))
        runtime.pop("ONEC_PYTHON")
        python = json.loads(sp.check_output([starter, "--cli", "pythonInstall", base], env=runtime, timeout=120))
        assert python["state"] == "installed"
        env["ONEC_PYTHON"] = python["note"]
        sp.run([python["note"], "-I", "-c", "import tkinter; print('Tcl', tkinter.Tcl().eval('info patchlevel'))"], check=True)

    old = install("1.0.27")
    prepare(old)
    new = install("1.0.28")
    assert old.is_file() and new.is_file()
    try:
        launch(new)
    except Exception:
        traceback.print_exc(limit=3)
        errors.append("Запуск через стартер")
    try:
        after(new)
        if mac:
            dialogs(new)
    finally:
        for count in range(80):
            running = [pid for pid, cmd in processes() if cmd.startswith((str(old), str(new)))]
            if not running:
                break
            time.sleep(.25)
        print("Ожидание закрытия, с", count * .25, "осталось процессов", len(running))
        time.sleep(1)
        saved = state()
        assert len(saved) == 4
        assert list(cli("remove", "1.0.28")["ide"]) == ["1.0.27"]
        assert not new.exists() and old.is_file()
        assert cli("remove", "1.0.27")["ide"] == {}
        assert not old.exists() and starter.is_file()
        assert state() == saved and sources() == json.loads((base / "before.json").read_text())[1]
        print("OK Удалены обе IDE, остались стартер, настройки, вкладки и исходники")


if __name__ == "__main__" and sys.argv[1] == "installed":
    installed()
