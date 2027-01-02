"""The window of the starter in both themes: every state fits, and its texts and fields can be read."""
import os
from pathlib import Path
import unittest

from playwright.sync_api import expect
import test_starter_analyzer as starter

NOW = 1_700_000_000_000
# A short catalogue of MCP tools, like mcp_tools.json of an IDE.
TOOLS = dict(sections=[
    dict(title="Модули", en="Modules", tools=[
        dict(name="read_module_source", title="Читать модуль", en="Read a module"),
        dict(name="write_module_source", title="Записать модуль", en="Write a module", changes=True)]),
    dict(title="Отладка", en="Debugging", permission="debugStart",
         tools=[dict(name="debug_read", title="Читать состояние", en="Read the state")]),
    dict(title="База данных", en="Database", tools=[
        dict(name="update_database", title="Обновить базу", en="Update", changes=True, needs=["get_database_update"]),
        dict(name="get_database_update", title="Состояние обновления", en="State of the update")]),
])
AREAS = [dict(path=f"/home/user/areas/{name}", name=name, pinned=n == 0, lastUsed=NOW - n * 10 ** 9, ideVersion=version)
         for n, (name, version) in enumerate((("Торговля", ""), ("Зарплата и кадры", "1.0.9"), ("Бухгалтерия", "1.0.8"),
                                              ("Документооборот", ""), ("Обмен с сайтом", ""), ("Склад", ""),
                                              ("Производство", ""), ("Отчёты", "")))]
LONG = [dict(AREAS[0], name="Управление торговлей, редакция 11.5, доработки для розничных магазинов и складов " * 2,
             path="/home/user/" + "очень длинное имя папки/" * 9),
        dict(AREAS[1], name="БезПробелов" * 11, path="/home/" + "папка" * 40, pinned=True)]
INFO = dict(starter.INFO, versions=["1.0.10", "1.0.9"], resolved={"1.0.9": "1.0.9"}, directory="/home/user/apps/IDE",
            paths={"1.0.10": "/ide/1.0.10", "1.0.9": "/ide/1.0.9"}, starterVersion="1.1.9",
            releases=[dict(kind="ide", version="1.0.11"), dict(kind="starter", version="1.2.0")])
HELPER = "/home/user/.config/BetterTools/one-c/applications/better-tools-ide-1.0.10/chrome-sandbox"
COMMAND = f"sudo chown root:root '{HELPER}' && sudo chmod 4755 '{HELPER}'"
OUTPUT = "[1225/101010.123456:FATAL:sandbox/linux/suid/client/setuid_sandbox_host.cc:166] The SUID sandbox helper\n" * 8
FAILURE = "Не удалось скачать пакет с GitHub: соединение разорвано. Проверьте сеть или настройте прокси."

# Texts of the open dialog or of the window with less than 4.5:1, fields with less than 3:1, and what is cut off.
PROBLEMS = """() => {
  // The upper dialog holds the focus, but a disabled button loses it.
  const root = document.activeElement.closest("dialog") || [...document.querySelectorAll("dialog[open]")].pop() || document.body;
  const parts = color => color.match(/[\\d.]+/g).map(Number);
  const light = color => parts(color).slice(0, 3).map(v => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
    .reduce((sum, v, i) => sum + v * [.2126, .7152, .0722][i], 0);
  const contrast = (a, b) => { const [x, y] = [light(a), light(b)].sort((x, y) => y - x); return (x + .05) / (y + .05); };
  const paint = e => { const c = getComputedStyle(e).backgroundColor; return parts(c)[3] === 0 ? paint(e.parentElement) : c; };
  const found = [];
  for (const e of root.querySelectorAll("*")) {
    if (e.closest("[aria-hidden], :disabled, option, svg") || !e.checkVisibility() || root === document.body && e.closest("dialog"))
      continue;
    const style = getComputedStyle(e), name = e.id || e.className || e.tagName;
    const field = e.matches("input:not([type=checkbox]), select");
    if (field || [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim())) {
      const ratio = contrast(style.color, paint(e));
      if (ratio < 4.5) found.push(name + ": text " + ratio.toFixed(2));
    }
    const box = e.closest(".search") || e;
    if (field && contrast(getComputedStyle(box).borderTopColor, paint(box.parentElement)) < 3) found.push(name + ": edge");
    const { left, right } = e.getBoundingClientRect();
    if (left < 0 || right > innerWidth) found.push(name + ": outside the window");
  }
  if (root.scrollWidth > root.clientWidth) found.push("horizontal scroll");
  for (const button of root.querySelectorAll(root === document.body ? "nav button, footer button" : ".actions button")) {
    const { x, y, width, height } = button.getBoundingClientRect();
    if (width && !button.disabled && document.elementFromPoint(x + width / 2, y + height / 2)?.closest("button") !== button)
      found.push(button.id + ": covered");
  }
  return found;
}"""


class Look(starter.Window):
    theme = "system"

    def shot(self, name):
        if folder := os.environ.get("STARTER_SCREENSHOTS"):
            self.page.screenshot(path=Path(folder) / f"{self.name}-{name}.png")
        with self.subTest(state=f"{self.name}-{name}"):
            self.assertEqual(self.page.evaluate(PROBLEMS), [])

    def list(self, entries, info=INFO):
        self.page.reload()
        self.reply(self.request("list"), entries=entries, info=info, parent="/home/user/areas", separator="/",
                   theme=self.theme)

    def manager(self, info=INFO):
        self.page.click("#manager")
        self.reply(self.request("manager"), info=info, manage=True)
        self.reply(self.request("analyzer"), analyzer=starter.MISSING)

    def versions(self, info=INFO, action="online"):
        self.page.click("#" + action)
        self.reply(self.request(action), info=info, refreshed=True)
        expect(self.page.locator("#updates")).to_be_visible()

    def test_launch_progress(self):
        self.page.clock.install()
        for theme in ("light", "dark"):
            self.theme = theme
            self.name = theme
            self.list([dict(AREAS[0], name="Демо", path="/demo/Workspace")])
            self.page.dblclick(".workspace")
            request = self.request("launch")
            button = self.page.locator("#launch")
            expect(button).to_be_disabled()
            expect(button).to_have_text("Запускаем…")
            expect(self.page.locator(".selected time")).to_have_text("Запускаем…")
            self.shot("launch")
            self.page.keyboard.press("Enter")
            self.page.dispatch_event(".workspace", "dblclick")
            self.assertEqual(self.page.evaluate("sent.length"), 0)
            self.page.clock.fast_forward(15000)
            self.page.click("#slowLaunch summary")
            expect(self.page.locator("#launchDetails")).to_contain_text("/demo/Workspace")
            self.shot("waiting")
            self.reply(request, error="Не удалось запустить IDE")
            expect(button).to_be_enabled()
            expect(button).to_have_text("Запустить")
            expect(self.page.locator("#error")).to_have_text("Не удалось запустить IDE")
            expect(self.page.locator("#slowLaunch")).to_be_hidden()
            expect(self.page.locator(".selected")).not_to_have_attribute("aria-busy", "true")

    def test_unconfirmed_launch_releases_controls(self):
        self.list(AREAS)
        self.page.click("#launch")
        self.reply(self.request("launch"), entries=AREAS, selected=AREAS[0]["path"], unconfirmed=AREAS[0]["path"])
        expect(self.page.locator(".selected time")).to_have_text("Окно IDE не подтвердило запуск")
        expect(self.page.locator("#launch")).to_be_enabled()
        expect(self.page.locator("#search")).to_be_enabled()
        self.page.locator(".workspace").nth(1).dblclick()
        self.reply(self.request("launch"), error="Ошибка запуска")
        expect(self.page.locator("#error")).to_have_text("Ошибка запуска")

    def test_preview_requires_an_absolute_path(self):
        self.list(AREAS)
        self.page.click("#create")
        self.page.fill("#name", "Демо")
        for value in ("~/Documents/BT", "BT", "/demo/../other"):
            self.page.fill("#parent", value)
            expect(self.page.locator("#preview")).to_contain_text("Укажите полный путь")
        self.page.fill("#parent", "/demo")
        expect(self.page.locator("#preview")).to_have_text("Создадим папку /demo/Демо.")

    def test_mac_labels(self):
        self.page.add_init_script("Object.defineProperty(navigator, 'platform', {value:'MacIntel'})")
        self.list(AREAS)
        for button, title in (("folder", "Открыть папку в Finder"), ("create", "Создать рабочую область (⌘N)"),
                              ("search", "Поиск по имени или пути (⌘F)")):
            expect(self.page.locator("#" + button)).to_have_attribute("title", title)

    def check_list(self):
        self.list([])
        self.shot("empty")
        self.list(AREAS)
        self.shot("list")
        self.page.keyboard.press("Tab")
        self.shot("focus")
        self.page.fill("#search", "нет такой")
        self.shot("nothing")
        self.list(LONG, starter.INFO)
        self.page.click("#launch")
        self.reply(self.request("launch"), error=FAILURE)
        self.shot("long")
        self.page.click("#launch")
        self.reply(self.request("launch"), command=COMMAND, details=OUTPUT,
                   error="Система не разрешает IDE включить изоляцию окон (sandbox). Выполните в терминале "
                         "и запустите IDE снова:")
        self.shot("command")
        strip = self.page.locator("#error")
        for part in (strip.locator("code"), strip.get_by_role("button"), strip.locator("summary")):
            expect(part).to_be_in_viewport(ratio=.98)
        # Everything is on the screen without scrolling.
        self.assertTrue(strip.evaluate("e => e.scrollHeight <= e.clientHeight"))
        strip.locator("summary").click()
        self.shot("details")

    def test_designer_password_setting(self):
        self.list(AREAS)
        option = self.page.locator("#designerPasswordInArgs")
        for enabled in (False, True):
            self.page.click("#settings")
            self.reply(self.request("readSettings"), settings=dict(
                hashThreads=16, enabled=False, port=4100, designerPasswordInArgs=enabled))
            self.assertEqual(option.is_checked(), enabled)
            expect(self.page.locator("#designerPasswordHint")).to_contain_text("журнал")
            option.click()
            self.page.click("#save")
            data = self.page.evaluate("sent[0].data")
            self.assertIs(data["designerPasswordInArgs"], not enabled)
            self.reply(self.request("settings"), entries=AREAS, info=INFO)
        self.page.click("#create")
        expect(option).not_to_be_checked()

    def test_debug_permission(self):
        self.list(AREAS)
        option = self.page.get_by_label("Разрешить агентам MCP запускать отладку")
        sessions = self.page.get_by_label("Разрешить агентам MCP завершать сеансы при обновлении базы")
        for enabled in (False, True):
            self.page.click("#settings")
            self.reply(self.request("readSettings"), settings=dict(
                hashThreads=16, enabled=True, port=4100,
                mcpPermissions=dict(debugStart=enabled, terminateSessions=not enabled)))
            self.assertEqual(option.is_checked(), enabled)
            self.assertEqual(sessions.is_checked(), not enabled)
            option.click()
            sessions.click()
            self.page.click("#save")
            self.assertEqual(self.page.evaluate("sent[0].data.mcpPermissions"),
                             dict(debugStart=not enabled, terminateSessions=enabled))
            self.reply(self.request("settings"), entries=AREAS, info=INFO)
        self.page.click("#create")
        expect(option).not_to_be_checked()
        expect(sessions).not_to_be_checked()

    def open_settings(self, **settings):
        self.page.click("#settings")
        self.reply(self.request("readSettings"),
                   settings=dict(dict(hashThreads=16, enabled=True, port=4100), **settings))

    def section(self, title):
        return self.page.locator(".toolSection").filter(has=self.page.locator("summary", has_text=title))

    def test_mcp_tools(self):
        info = dict(INFO, mcpTools={"1.0.10": TOOLS})
        self.list(AREAS, info)
        self.open_settings(mcpPermissions=dict(debugStart=False, terminateSessions=True),
                           mcpDisabledTools=["write_module_source", "later_tool"])
        all_modules = self.page.get_by_role("checkbox", name="Модули", exact=True)
        read = self.page.get_by_role("checkbox", name="Читать модуль")
        write = self.page.get_by_role("checkbox", name="Записать модуль")
        debug = self.page.get_by_label("Разрешить агентам MCP запускать отладку")
        mixed = lambda: all_modules.evaluate("e => e.indeterminate")
        expect(self.page.locator("#mcpToolsHint")).to_contain_text("скопируйте JSON для MCP заново")
        # Sections are folded.
        expect(read).to_be_hidden()
        expect(debug).to_be_hidden()
        self.assertTrue(mixed())
        self.assertFalse(self.page.get_by_role("checkbox", name="Отладка", exact=True).evaluate("e => e.indeterminate"))
        expect(self.section("Модули").locator("summary")).to_contain_text("1/2")
        self.section("Модули").locator("summary").press("Enter")
        expect(read).to_be_checked()
        expect(write).not_to_be_checked()
        expect(self.section("Модули").locator("label", has=write)).to_contain_text("изменяет")
        expect(self.section("Модули").locator("label", has=read)).not_to_contain_text("изменяет")
        all_modules.press("Space")
        expect(write).to_be_checked()
        self.assertFalse(mixed())
        all_modules.press("Space")
        expect(read).not_to_be_checked()
        expect(write).not_to_be_checked()
        write.press("Space")
        self.assertTrue(mixed())
        # The permission lives in its section. The other one stays outside: no section here holds it.
        self.section("Отладка").locator("summary").click()
        expect(self.section("Отладка").get_by_label("Разрешить агентам MCP запускать отладку")).to_be_visible()
        expect(debug).not_to_be_checked()
        expect(self.page.locator("#mcpPermissions #mcpTerminateSessions")).to_be_checked()
        for theme in ("light", "dark"):
            self.page.emulate_media(color_scheme=theme)
            self.name = theme
            self.shot("tools")
        # An older IDE has no list, its permissions stay where they were. The choice survives the way back.
        self.page.select_option("#ideVersion", "1.0.9")
        expect(self.page.locator("#mcpTools")).to_be_hidden()
        expect(self.page.locator("#mcpPermissions").get_by_role("checkbox")).to_have_count(2)
        expect(debug).to_be_visible()
        self.page.select_option("#ideVersion", "")
        self.section("Модули").locator("summary").click()
        expect(write).to_be_checked()
        expect(read).not_to_be_checked()
        self.page.set_viewport_size(dict(width=510, height=390))
        for title in ("Модули", "Отладка"):
            if self.section(title).locator("details").get_attribute("open") is None:
                self.section(title).locator("summary").click()
        debug.focus()
        for name in ("#save", "#edit .cancel"):
            expect(self.page.locator(name)).to_be_in_viewport(ratio=.98)
        self.assertTrue(self.page.locator("#mcpSections").evaluate("e => e.scrollHeight > e.clientHeight"))
        self.name = "low"
        self.shot("tools")
        self.page.click("#save")
        data = self.page.evaluate("sent[0].data")
        # Only what the person has switched is sent, so unknown names stay in the settings.
        self.assertEqual(data["mcpTools"], dict(read_module_source=False, write_module_source=True))
        self.assertEqual(data["mcpPermissions"], dict(debugStart=False, terminateSessions=True))
        self.reply(self.request("settings"), entries=AREAS, info=info)
        # The workspace of an older IDE, and a choice that was made before the dialog was opened again.
        self.page.get_by_role("option", name="Зарплата и кадры").click()
        self.open_settings()
        expect(self.page.locator("#mcpTools")).to_be_hidden()
        expect(debug).to_be_visible()
        self.page.click("#save")
        self.assertEqual(self.page.evaluate("sent[0].data.mcpTools"), {})
        self.reply(self.request("settings"), entries=AREAS, info=info)
        self.page.click("#create")
        self.section("Модули").locator("summary").click()
        expect(write).to_be_checked()

    def test_mcp_tools_needed_by_a_started_operation(self):
        info = dict(INFO, mcpTools={"1.0.10": TOOLS})
        self.list(AREAS, info)
        # Stored as off, and still on while the tool that needs it is on.
        self.open_settings(mcpDisabledTools=["get_database_update"])
        # By value: the reason of a needed tool is a part of its name and repeats the title of the other one.
        start = self.page.locator("#mcpSections input[value=update_database]")
        state = self.page.locator("#mcpSections input[value=get_database_update]")
        all_database = self.page.get_by_role("checkbox", name="База данных", exact=True)
        row = self.section("База данных").locator("label", has=state)
        self.section("База данных").locator("summary").click()
        expect(state).to_be_checked()
        expect(state).to_be_disabled()
        expect(row).to_contain_text('нужен для "Обновить базу"')
        expect(all_database).to_be_checked()
        start.press("Space")
        expect(state).to_be_enabled()
        expect(state).not_to_be_checked()
        expect(row).not_to_contain_text("нужен для")
        start.press("Space")
        expect(state).to_be_disabled()
        # The whole section goes off together.
        all_database.press("Space")
        expect(start).not_to_be_checked()
        expect(state).not_to_be_checked()
        expect(state).to_be_enabled()
        # The switches are saved even when the chosen IDE has no list.
        self.page.select_option("#ideVersion", "1.0.9")
        expect(self.page.locator("#mcpTools")).to_be_hidden()
        self.page.click("#save")
        self.assertEqual(self.page.evaluate("sent[0].data.mcpTools"),
                         dict(update_database=False, get_database_update=False))

    def test_mcp_tools_in_english(self):
        page = (starter.BASE / "starter/index.html").read_text("utf8").replace('lang="ru"', 'lang="en"')
        self.page.route("**/starter/index.html",
                        lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=page))
        self.list(AREAS, dict(INFO, mcpTools={"1.0.10": TOOLS}))
        self.open_settings()
        expect(self.page.get_by_role("checkbox", name="Modules", exact=True)).to_be_checked()

    def check_area(self):
        self.list(AREAS)
        self.page.click("#create")
        self.page.fill("#name", "Розница")
        self.page.fill("#parent", "/demo/new")
        expect(self.page.locator("#preview")).to_contain_text("Создадим папку /demo/new/Розница")
        self.shot("create")
        self.page.click("#edit .cancel")
        self.page.click("#settings")
        self.reply(self.request("readSettings"), settings=dict(hashThreads=16, enabled=True, port=4100))
        self.shot("settings")
        self.page.click("#save")
        self.reply(self.request("settings"), error="Порт 4100 занят другой рабочей областью. Укажите другой порт.")
        self.shot("settings-error")
        self.page.click("#edit .cancel")
        self.page.click("#remove")
        self.page.check("#deleteFolder")
        self.shot("delete")

    def check_versions(self):
        self.list(AREAS)
        self.manager()
        self.reply(0, python=dict(state="installed", status="3.14.2", note="/usr/bin/python3"))
        self.shot("versions")
        self.page.click("#online")
        self.shot("running")
        self.reply(self.request("online"), error=FAILURE)
        self.shot("versions-error")
        self.page.locator("#packages .uninstall").first.click()
        self.shot("uninstall")
        self.page.click("#deletion .cancel")
        self.page.keyboard.press("Escape")
        self.page.click("#analyzer button")
        self.reply(0, progress=dict(step="Скачивание с GitHub", percent=37, done=32_800_000, total=88_620_544))
        self.shot("progress")
        self.reply(self.request("analyzerInstall"), analyzer=dict(starter.MISSING, state="installed"))
        self.versions()
        self.page.locator("#latest .install").first.click()
        number = self.request("install")
        step = "Скачиваем IDE 1.0.11…"
        for name, event in (("connect", dict(step="Соединяемся с GitHub…", done=0, total=0)),
                            ("load", dict(step=step, done=1 << 20, total=180 << 20)),
                            ("unpack", dict(step="Проверяем и распаковываем пакет…", percent=64)),
                            ("finish", dict(step="Завершаем установку…", cancel=False)),
                            ("load-unknown", dict(step=step, done=1 << 20, total=0))):
            self.reply(0, progress=event)
            if event.get("done"):  # The speed needs more than a second.
                self.page.wait_for_timeout(1100)
                self.reply(0, progress=dict(event, done=8 << 20))
                self.page.wait_for_timeout(600)
            self.shot(name)
        self.page.click("#cancel")
        self.shot("cancelling")
        self.request("cancel")
        self.reply(number, error="Установка отменена.", cancelled=True)
        self.shot("cancelled")
        self.page.click("#done")
        self.reply(0, python=starter.Dialog.OFFER)
        self.page.click("#python .install")
        self.shot("python")
        self.page.click("#pythonInstall")
        self.reply(0, progress=dict(step="Скачиваем Python…", done=9 << 20, total=starter.Dialog.OFFER["install"]["size"]))
        self.shot("python-load")
        self.reply(self.request("pythonInstall"), python=dict(state="installed", status="3.14.11", note="C:/Python"))
        self.page.click("#proxyOpen")
        self.reply(self.request("proxy"), proxy=dict(mode="manual", type="http", host="proxy.test", port="3128"))
        self.shot("proxy")
        self.page.click("#proxyTest")
        self.reply(self.request("proxyTest"), error="Прокси требует вход. Укажите логин и пароль.")
        self.shot("proxy-error")

    def test_states(self):
        for theme in ("light", "dark"):
            self.page.emulate_media(color_scheme=theme)
            for width, height in ((620, 600), (510, 390)):
                self.page.set_viewport_size(dict(width=width, height=height))
                self.name = f"{theme}-{width}"
                self.check_list()
                self.check_area()
                self.check_versions()

    def test_command_for_the_terminal(self):
        self.list(AREAS)
        self.page.click("#launch")
        self.reply(self.request("launch"), error="Выполните:", command=COMMAND, details=OUTPUT)
        strip = self.page.locator("#error")
        expect(strip.locator("code")).to_have_text(COMMAND)
        expect(strip.locator("details")).not_to_have_attribute("open", "")
        strip.get_by_role("button", name="Скопировать").click()
        self.page.wait_for_function("sent.length")
        [sent] = self.page.evaluate("sent.splice(0)")
        self.assertEqual((sent["action"], sent["data"]), ("copyCommand", dict(command=COMMAND)))
        self.reply(sent["id"])
        expect(strip.get_by_role("button")).to_have_text("Скопировано")
        # Enter opens the details and does not launch the IDE.
        strip.locator("summary").press("Enter")
        expect(strip.locator("details")).to_have_attribute("open", "")
        self.assertEqual(self.page.evaluate("sent"), [])
        # Without a command the output is the only hint. This error comes by itself, not as an answer.
        self.reply(0, error="IDE завершила работу", command="", details="libnss3.so: cannot open")
        expect(strip.get_by_text("libnss3.so")).to_be_visible()
        expect(strip.locator("code")).to_have_count(0)
        self.page.locator(".workspace").nth(1).click()
        expect(strip).to_be_empty()

    def test_uninstall_asks_first(self):
        self.list(AREAS)
        self.manager()
        self.versions()
        dialog, remove = self.page.locator("#deletion"), self.page.locator("#packages .uninstall").first
        remove.click()
        expect(dialog).to_contain_text("IDE 1.0.10")
        expect(dialog.get_by_role("checkbox")).to_be_hidden()
        dialog.get_by_role("button", name="Отмена").click()
        self.assertEqual(self.page.evaluate("sent"), [])
        remove.click()
        dialog.get_by_role("button", name="Удалить").click()
        expect(dialog).to_be_hidden()
        self.page.wait_for_function("sent.length")
        [sent] = self.page.evaluate("sent.splice(0)")
        self.assertEqual((sent["action"], sent["data"]), ("uninstall", dict(kind="ide", version="1.0.10")))
        self.reply(sent["id"], info=dict(INFO, versions=["1.0.9"]))
        expect(self.page.locator("#packages .uninstall")).to_have_count(1)
        self.page.keyboard.press("Escape")
        # The question about a workspace has its choice again.
        self.page.click("#done")
        self.page.click("#remove")
        expect(dialog.get_by_role("checkbox")).to_be_visible()
        expect(dialog).to_contain_text("Удалить из списка?")

    def test_long_history(self):
        page = self.page
        page.set_viewport_size(dict(width=510, height=390))
        self.list(AREAS)
        self.manager()
        expect(page.locator("#packages")).to_be_hidden()
        expect(page.locator("#summary")).to_contain_text("IDE 1.0.10")
        releases = [dict(kind="ide", version=f"1.0.{n}", date="2026-12-18") for n in range(60, 0, -1)]
        releases.extend([dict(kind="starter", version=v, date="2026-12-10") for v in ("1.1.10", "1.1.8")])
        self.versions(dict(INFO, releases=releases))
        latest = page.locator("#latest .package")
        expect(latest).to_have_count(2)
        expect(latest.first).to_contain_text("IDE 1.0.60Сейчас 1.0.10")
        expect(latest.last).to_contain_text("Стартер 1.1.10Сейчас 1.1.9")
        expect(latest.first.locator("button")).to_be_focused()
        page.keyboard.press("Tab")
        expect(latest.last.locator("button")).to_be_focused()
        expect(page.locator("#filter")).to_be_hidden()
        page.click("#older summary")
        rows = page.locator("#history .package")
        expect(rows).to_have_count(58)
        rows.last.scroll_into_view_if_needed()
        self.assertGreater(page.locator("#catalog").evaluate("e => e.scrollTop"), 0)
        for part in ("#updatesTitle", "#latest", "#done"):
            expect(page.locator(part)).to_be_in_viewport(ratio=.98)
        self.assertEqual(page.evaluate(PROBLEMS), [])
        page.fill("#filter", "10.12.2026")
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("Стартер 1.1.8")
        expect(rows.locator("button")).to_have_count(0)
        page.fill("#filter", "1.0.36")
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("18.12.2026")
        page.keyboard.press("Escape")
        expect(page.locator("#updates")).to_be_hidden()
        expect(page.locator("#online")).to_be_focused()
        expect(page.locator("#summary")).to_contain_text("доступна 1.0.60")

    def test_installed_offline(self):
        self.list(AREAS)
        self.manager()
        for message in ("Прокси требует вход.", "Исчерпан лимит запросов GitHub.", "GitHub недоступен."):
            self.page.click("#online")
            self.reply(self.request("online"), error=message)
            expect(self.page.locator("#updates .error")).to_have_text(message)
            expect(self.page.locator("#latest .install")).to_have_count(0)
            self.page.get_by_role("button", name="Открыть папку", exact=True).last.click()
            self.reply(self.request("ideFolder"))
            self.page.keyboard.press("Escape")
        self.versions()
        self.page.keyboard.press("Escape")
        self.page.click("#local")
        self.reply(self.request("local"))
        expect(self.page.locator("#updates")).to_be_hidden()
        expect(self.page.locator("#local")).to_be_focused()
        expect(self.page.locator("#summary")).to_contain_text("доступна 1.0.11")
        self.versions(dict(INFO, source="/zip"), "local")
        expect(self.page.locator("#choice")).to_contain_text(AREAS[0]["name"])
        expect(self.page.locator("#source")).to_have_text("/zip")
        self.page.get_by_role("button", name="Выбрать", exact=True).click()
        self.page.wait_for_function("sent.length")
        self.assertEqual(self.page.evaluate("sent[0].data"), dict(path=AREAS[0]["path"], version="1.0.9"))
        entries = [dict(AREAS[0], ideVersion="1.0.9"), *AREAS[1:]]
        self.reply(self.request("useVersion"), info=INFO, entries=entries)
        expect(self.page.locator("#summary")).to_contain_text("IDE 1.0.9")
        expect(self.page.locator(".selected .ideBadge")).to_have_text("IDE 1.0.9")

    def test_draft_choice(self):
        self.list(AREAS)
        self.page.click("#create")
        self.page.fill("#name", "Демо")
        self.page.click("#editVersions")
        self.reply(self.request("manager"), info=INFO, manage=True)
        self.reply(self.request("analyzer"), analyzer=starter.MISSING)
        self.versions()
        self.page.get_by_role("button", name="Выбрать", exact=True).click()
        expect(self.page.locator("#edit")).to_be_visible()
        expect(self.page.locator("#name")).to_have_value("Демо")
        expect(self.page.locator("#ideVersion")).to_have_value("1.0.9")
        self.assertEqual(self.page.evaluate("sent"), [])

    def test_removed_draft_choice(self):
        info = dict(INFO, versions=["1.0.10", "1.0.9", "1.0.8"], resolved={})
        self.list([], info)
        self.page.click("#create")
        self.page.select_option("#ideVersion", "1.0.8")
        self.page.click("#editVersions")
        self.reply(self.request("manager"), info=info, manage=True)
        self.reply(self.request("analyzer"), analyzer=starter.MISSING)
        self.versions(info)
        self.page.locator("#packages .uninstall").last.click()
        self.page.click("#confirm")
        self.reply(self.request("uninstall"), info=dict(info, versions=["1.0.10", "1.0.9"]))
        chosen = self.page.locator("#packages .package").filter(has_text="Выбрана")
        expect(chosen.locator("strong")).to_have_text("IDE 1.0.9")
        expect(self.page.locator("#ideVersion")).to_have_value("1.0.8")

    def test_install_and_restart(self):
        self.list([])
        self.manager(starter.INFO)
        info = dict(INFO, versions=[], starterVersion="1.1.9")
        self.versions(info)
        expect(self.page.locator("#latest button").first).to_have_text("Установить")
        self.page.keyboard.press("Enter")
        self.reply(self.request("install"), info=INFO)
        self.page.locator("#latest button").last.click()
        self.reply(self.request("install"), info=dict(INFO, update="1.2.0"))
        self.page.get_by_role("button", name="Перезапустить").click()
        self.request("restart")

    def test_hint_of_the_search_fits(self):
        self.page.set_viewport_size(dict(width=510, height=390))
        self.list(AREAS)
        self.assertTrue(self.page.locator("#search").evaluate("""e => {
          const text = document.createElement("span");
          text.style.font = getComputedStyle(e).font;
          text.style.position = "fixed";
          text.textContent = e.placeholder;
          document.body.append(text);
          const width = text.getBoundingClientRect().width;
          text.remove();
          return width <= e.clientWidth - parseFloat(getComputedStyle(e).paddingLeft) - parseFloat(getComputedStyle(e).paddingRight);
        }"""))

    def test_theme_of_the_system(self):
        self.list(AREAS)
        colors = []
        for theme in ("light", "dark"):
            self.page.emulate_media(color_scheme=theme)
            colors.append(self.page.evaluate("getComputedStyle(document.body).backgroundColor"))
        self.assertEqual(colors, ["rgb(255, 255, 255)", "rgb(25, 28, 34)"])

    def check_colors(self, light, dark):
        """The page and its native controls under a light and a dark system."""
        for system, expected in (("light", light), ("dark", dark)):
            self.page.emulate_media(color_scheme=system)
            self.assertEqual(self.page.evaluate("""() => ["background-color", "color-scheme"].map(name =>
              getComputedStyle(document.body).getPropertyValue(name))"""),
                             [dict(light="rgb(255, 255, 255)", dark="rgb(25, 28, 34)")[expected], expected])

    def test_chosen_theme(self):
        self.list(AREAS)
        self.manager()
        choice = self.page.get_by_label("Тема")
        expect(choice).to_have_value("system")
        self.check_colors("light", "dark")
        for name, theme in (("Тёмная", "dark"), ("Светлая", "light")):
            choice.select_option(name)
            self.reply(self.request("theme"), theme=theme)
            self.check_colors(theme, theme)
        choice.select_option("Тёмная")
        self.reply(self.request("theme"), error="Не удалось сохранить.")
        expect(self.page.locator("#versions .error")).to_have_text("Не удалось сохранить.")
        expect(choice).to_have_value("light")
        self.check_colors("light", "light")
        choice.select_option("Системная")
        self.reply(self.request("theme"), theme="system")
        expect(self.page.locator("#versions .error")).to_be_empty()
        self.check_colors("light", "dark")

    def test_saved_theme(self):
        for self.theme in ("dark", "light"):
            self.list(AREAS)
            self.check_colors(self.theme, self.theme)
            self.manager()
            expect(self.page.get_by_label("Тема")).to_have_value(self.theme)

    def test_starter_without_a_choice(self):
        self.theme = None
        self.list(AREAS)
        self.manager()
        expect(self.page.get_by_label("Тема")).to_be_hidden()
        self.check_colors("light", "dark")

    def test_theme_during_a_download(self):
        self.list(AREAS)
        self.manager()
        self.versions()
        self.page.locator("#latest .install").first.click()
        number = self.request("install")
        self.page.get_by_label("Тема").select_option("Тёмная")
        self.reply(self.request("theme"), theme="dark")
        self.check_colors("dark", "dark")
        expect(self.page.locator("#updates")).to_have_attribute("aria-busy", "true")
        self.reply(number, info=INFO)
        expect(self.page.locator("#updates")).to_have_attribute("aria-busy", "false")

    def test_focus_is_visible(self):
        self.list(AREAS)
        seen = []
        for _ in range(9):
            self.page.keyboard.press("Tab")
            seen.append(self.page.evaluate("""() => {
              const e = document.activeElement, shown = e.closest(".search") || (e.id === "list" ? e.querySelector(".selected") : e);
              return [e.id, getComputedStyle(shown).outlineStyle, getComputedStyle(shown).outlineWidth];
            }"""))
        self.assertEqual(seen, [[name, "solid", "2px"] for name in
                                ("search", "add", "create", "manager", "list", "folder", "settings", "remove", "launch")])

    def test_buttons_stay_in_a_low_window(self):
        self.page.set_viewport_size(dict(width=510, height=390))
        self.list(AREAS)
        self.manager()
        self.reply(0, python=dict(state="installed", status="3.14.2", note="/usr/bin/python3"))
        for name in ("#done", "#versions .foot", "#directory", "#installPath", "#online"):
            expect(self.page.locator(name)).to_be_in_viewport(ratio=.98)


if __name__ == "__main__":
    unittest.main()
