"""The choice of a panel from the menu and from "Другие…"."""

import unittest

from test_module_panel import Browser, COMMON, expect, open_module, wait_for_ide

QUICK = ["Навигатор", "Свойства / Структура модуля", "Проблемы", "Приложения", "Процессы", "Точки останова",
         "Изменения Git"]
OTHERS = {
    "Разработка": ["Информационные базы", "Журнал событий", "Использования", "Поиск"],
    "Отладка": ["Предметы отладки", "Стек вызовов", "Локальные переменные", "Табло", "Просмотр коллекций", "Замеры"],
    "Гит": ["История Git", "Сравнение Git"],
}
# The desktop window shows the list in its own menu. The page only gets the chosen command.
BRIDGE = """window.sent = [];
window.oneCPanelsMenu = {onCommand: handler => { window.command = handler; }, update: panels => sent.push(panels)};"""


class ShowPanel(Browser):
    def others(self, page):
        page.click("#panelChoiceButton")
        page.locator("#panelChoice").get_by_text("Другие…", exact=True).click()
        expect(page.locator("#panelDialog")).to_be_visible()

    def choose(self, page, title):
        if title in QUICK:
            page.click("#panelChoiceButton")
            page.locator("#panelChoice").get_by_text(title, exact=True).click()
        else:
            self.others(page)
            page.locator("#panelGroups").get_by_text(title, exact=True).click()
        self.opened(page, page.evaluate("title => panelList.find(p => p.title === title).id", title))

    def opened(self, page, panel):
        """The panel is in front, its only tab has the focus."""
        expect(page.locator("#" + panel)).to_be_visible()
        expect(page.locator("#panelChoice")).to_be_hidden()
        expect(page.locator("#panelDialog")).to_be_hidden()
        if panel == "gitDiff":
            return expect(page.locator("#gitDiffTab")).to_be_focused()
        tab = page.locator(f'.dockTab[data-panel="{panel}"]')
        expect(tab).to_have_count(1)
        expect(tab).to_have_attribute("aria-selected", "true")
        expect(tab).to_be_focused()

    def test_icons(self):
        with self.session(width=850) as page:
            page.click("#panelChoiceButton")
            panels = page.evaluate("panelList")
            self.assertEqual(len({p["icon"] for p in panels}), len(panels))
            for quick, host in ((True, "#panelChoice"), (False, "#panelGroups")):
                if not quick:
                    page.keyboard.press("Escape")
                    self.others(page)
                for panel in panels:
                    if bool(panel.get("quick")) != quick:
                        continue
                    title, key = panel["title"], panel["id"]
                    option = page.locator(host).get_by_role("button", name=title, exact=True)
                    svg = option.locator("svg")
                    expect(svg).to_be_visible()
                    self.assertGreater(svg.evaluate("s => s.getBBox().width"), 0)
                    href = "vendor/lucide-static/sprite.svg#" + panel["icon"]
                    expect(svg.locator("use")).to_have_attribute("href", href)
                    tab = page.locator("#gitDiffTab" if key == "gitDiff" else f'.dockTab[data-panel="{key}"]')
                    expect(tab.locator("svg use")).to_have_attribute("href", href)
                    if key != "gitDiff":
                        expect(tab).to_have_attribute("title", title)
                        expect(tab).to_have_attribute("aria-label", title)
                    if key.startswith("dbg"):
                        expect(page.locator(f'#dbgMenu [aria-controls="{key}"] use')).to_have_attribute("href", href)

    def test_narrow_tabs(self):
        with self.session(width=850) as page:
            page.click("#perspective button[value=debug]")
            tabs = page.locator("#dbgStack .dockTab:visible")
            expect(tabs).to_have_count(3)
            for density in ("compact", "medium", "large"):
                page.evaluate("value => document.body.dataset.density = value", density)
                for theme in ("light", "dark"):
                    page.evaluate("dark => document.body.classList.toggle('dark', dark)", theme == "dark")
                    self.assertTrue(tabs.evaluate_all("""tabs => tabs.every(tab => {
                        const svg = tab.querySelector("svg"), text = tab.querySelector("strong");
                        return svg.clientWidth >= 15 && getComputedStyle(svg).stroke === getComputedStyle(tab).color &&
                            text.clientWidth > 0 && getComputedStyle(text).textOverflow === "ellipsis";
                    }) && tabs.some(tab => tab.querySelector("strong").scrollWidth >
                        tab.querySelector("strong").clientWidth)"""))

            points = page.get_by_role("tab", name="Точки останова", exact=True)
            stack = page.get_by_role("tab", name="Стек вызовов", exact=True)
            points.drag_to(stack, source_position={"x": 14, "y": 14}, target_position={"x": 10, "y": 14})
            expect(points).to_have_attribute("aria-selected", "true")
            expect(page.locator("#dbgPoints .dockTab:visible").first).to_have_text("Точки останова")

    def test_every_panel_opens(self):
        with self.session() as page:
            open_module(page, COMMON)
            # A panel added to the page has to be added to the list, with the title of its tab.
            self.assertEqual(
                page.evaluate("Object.fromEntries(panelList.map(p => [p.id, p.title]))"),
                page.evaluate("""() => ({gitDiff: "Сравнение Git", ...Object.fromEntries(
                    [...document.querySelectorAll(".dock > .panel")].map(p => [p.id, p.id === "inspector" ?
                        "Свойства / Структура модуля" : document.querySelector(`[data-panel="${p.id}"]`).textContent]))})"""))
            page.click("#panelChoiceButton")
            expect(page.locator("#panelChoice button")).to_have_text([*QUICK, "Другие…"])
            page.keyboard.press("Escape")
            self.others(page)
            groups = page.locator("#panelGroups fieldset")
            expect(groups.locator("legend")).to_have_text(list(OTHERS))
            for index, titles in enumerate(OTHERS.values()):
                expect(groups.nth(index).locator("button")).to_have_text(titles)
            page.keyboard.press("Escape")
            for title in (*QUICK, *sum(OTHERS.values(), [])):
                with self.subTest(title):
                    page.click("#perspective button[value=development]")
                    open_module(page, COMMON)
                    self.choose(page, title)
                    # The second choice keeps the panel open.
                    self.choose(page, title)
                    git = page.locator("#perspective button[value=git]")
                    expect(git).to_have_attribute("aria-pressed", str(title.endswith(" Git")).lower())

    def test_problems_button_follows_the_visible_tab(self):
        with self.session() as page:
            toggle = page.locator("#toggleProblems")
            self.choose(page, "Проблемы")
            expect(toggle).to_have_attribute("aria-expanded", "true")
            self.choose(page, "Журнал событий")
            expect(page.locator("#problems")).to_be_hidden()
            expect(toggle).to_have_attribute("aria-expanded", "false")
            page.click('[data-panel="problems"]')
            expect(toggle).to_have_attribute("aria-expanded", "true")

    def test_open_panel_is_activated_in_its_place(self):
        with self.session() as page:
            open_module(page, COMMON)
            self.choose(page, "Журнал событий")
            page.click("#journal .panelHandle")
            page.locator("#panelMenu").get_by_text("Во вкладки с «Навигатор»", exact=True).click()
            left = page.locator('[data-dock-edge="left"]')
            expect(left.locator("#journal")).to_be_visible()
            page.locator('[data-panel="navigator"]').click()
            expect(page.locator("#journal")).to_be_hidden()
            self.choose(page, "Журнал событий")
            expect(left.locator("#journal")).to_be_visible()
            expect(page.locator("#navigator")).to_be_hidden()
            page.click("#closeJournal")
            self.choose(page, "Журнал событий")
            expect(left.locator("#journal")).to_be_visible()
            # Every perspective has its own places, the panel is still one.
            page.click("#perspective button[value=debug]")
            self.choose(page, "Журнал событий")
            expect(page.locator('[data-dock-edge="bottom"] #journal')).to_be_visible()
            page.click("#perspective button[value=development]")
            expect(left.locator("#journal")).to_be_visible()

    def test_choice_survives_restart(self):
        with self.session() as page:
            for title in ("Табло", "Приложения"):
                self.choose(page, title)
            expect(page.locator("#applications")).to_have_attribute("aria-expanded", "true")
            for _ in range(300):
                if {"dbgWatchPanel", "wsPanel"} <= set(self.layout(page)["visible"]):
                    break
                page.wait_for_timeout(50)
        with self.session() as page:
            expect(page.locator("#dbgWatchPanel")).to_be_visible()
            expect(page.locator("#wsPanel")).to_be_visible()

    def test_keyboard_and_themes(self):
        with self.session() as page:
            focused = page.locator(":focus")
            for theme in ("light", "dark"):
                with self.subTest(theme):
                    page.evaluate("dark => document.body.classList.toggle('dark', dark)", theme == "dark")
                    page.focus("#panelChoiceButton")
                    page.keyboard.press("Enter")
                    expect(focused).to_have_text(QUICK[0])
                    page.keyboard.press("ArrowUp")
                    expect(focused).to_have_text("Другие…")
                    page.keyboard.press("Enter")
                    expect(focused).to_have_text("Информационные базы")
                    page.keyboard.press("ArrowDown")
                    expect(focused).to_have_text("Журнал событий")
                    page.keyboard.press("End")
                    expect(focused).to_have_text("Сравнение Git")
                    page.keyboard.press("ArrowDown")
                    expect(focused).to_have_text("Информационные базы")
                    colors = """id => { const {color, backgroundColor} = getComputedStyle(document.querySelector(id));
                        return [color, backgroundColor]; }"""
                    for host in ("#panelDialog", "#panelChoice"):
                        self.assertEqual(page.evaluate(colors, host), page.evaluate(colors, "body"))
                    page.keyboard.press("Escape")
                    expect(page.locator("#panelDialog")).to_be_hidden()
                    expect(page.locator("#panelChoiceButton")).to_be_focused()
            page.keyboard.press("Enter")
            page.keyboard.press("End")
            page.keyboard.press("Enter")
            page.keyboard.press("ArrowDown")
            page.keyboard.press("Enter")
            self.opened(page, "journal")

    def test_unavailable_panel_has_a_reason(self):
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("() => show(projects.objects('Document')[0], 'xml')")
            page.wait_for_function("active?.ready && active.mode === 'xml'")
            page.click("#panelChoiceButton")
            option = page.locator("#panelChoice").get_by_text(QUICK[1], exact=True)
            expect(option).to_be_disabled()
            expect(option).to_have_attribute("title", "Откройте модуль, форму или объект")
            page.keyboard.press("Escape")
            open_module(page, COMMON)
            page.click("#panelChoiceButton")
            expect(option).to_be_enabled()
            expect(option).to_have_attribute("title", "")

    def test_system_menu(self):
        with self.session() as page:
            page.add_init_script(BRIDGE)
            page.reload()
            wait_for_ide(page)
            page.wait_for_function("() => window.command")
            expect(page.locator("#panelChoiceButton")).to_be_hidden()
            # No document is open when the page sends the list for the first time.
            self.assertEqual([panel["id"] for panel in page.evaluate("sent[0]") if panel["reason"]], ["inspector"])
            open_module(page, COMMON)
            page.wait_for_function("sent.at(-1).every(panel => !panel.reason)")
            self.assertEqual([panel["title"] for panel in page.evaluate("sent.at(-1)")], QUICK)
            page.wait_for_function("sent.at(-1).every(p => p.icon?.startsWith('data:image/png;base64,'))")
            self.assertEqual(page.evaluate("new Set(sent.at(-1).map(p => p.icon)).size"), len(QUICK))
            page.evaluate("command('processes')")
            self.opened(page, "processes")
            page.evaluate("command('others')")
            expect(page.locator("#panelGroups button").first).to_be_focused()
            # The system menu stays active above a dialog.
            page.evaluate("command('gitChanges')")
            expect(page.locator("#panelDialog")).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.locator("#gitChanges")).to_be_hidden()
            expect(page.locator('[data-panel="processes"]')).to_be_focused()
            page.evaluate("() => show(projects.objects('Document')[0], 'xml')")
            page.wait_for_function("sent.at(-1).some(panel => panel.id === 'inspector' && panel.reason)")
            page.evaluate("command('inspector')")
            expect(page.locator("#inspector")).to_be_hidden()


if __name__ == "__main__":
    unittest.main()
