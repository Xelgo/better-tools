"""The navigator and the tab strip share object, support and extension signs."""

from test_module_panel import Browser, CATALOG, COMMON, DOCUMENT, FORM, MANAGER, descriptor, expect, open_module, wait_for_ide, write
from test_questions import supported
from test_outside_changes import DOCUMENTS, documents
from test_session_tabs import FORM_PATH, reads


def connect(page, path, kind, label):
    page.evaluate("""async ([path, kind, label]) => {
        await projects.post({op: "project", path, kind, label, owner: "main"});
        $("wsRefresh").click();
    }""", [str(path), kind, label])
    return page.wait_for_function("name => projects.nodes.find(n => n.label === name)?.project.prefix",
                                  arg=label).json_value()


class TabSigns(Browser):
    def test_project_reloaded_after_exchange(self):
        with self.session() as page:
            open_module(page, MANAGER)
            tab = page.locator("#tabs .tab.active")
            expect(tab.locator(".Catalog + .rule2")).to_be_visible()
            supported(self.root)
            page.evaluate("""projects.progress({state: "idle",
                process: {started: 1, mergedProjects: ["main"]}})""")
            expect(tab.locator(".Catalog + .rule1")).to_be_visible()
            self.assertIn("Редактируется с сохранением поддержки", tab.get_attribute("title"))

    def test_live_support_and_pin(self):
        supported(self.root)
        with self.session() as page:
            open_module(page, MANAGER)
            tab = page.locator("#tabs .tab.active")
            expect(tab.locator(".Catalog + .rule1")).to_be_visible()
            title = [CATALOG, f"src / Catalogs/{CATALOG}.xml", "Конфигурация src",
                     "Редактируется с сохранением поддержки"]
            self.assertEqual(tab.get_attribute("title").splitlines(), title)
            expect(tab).to_have_accessible_name(", ".join(title))
            tab.locator(".tabPin").click()
            pin = tab.locator(".tabPin")
            expect(pin).to_have_accessible_name("Открепить")
            pin.hover()
            expect(pin.locator(".pinAction")).to_be_visible()
            expect(tab.locator(".Catalog")).to_be_visible()
            page.mouse.move(0, 0)
            expect(pin.locator(".pinMark")).to_be_visible()
            for mode in (0, 2):
                page.evaluate("supportEditor.open(active.supportId)")
                page.locator("#supportRows select").select_option(str(mode))
                page.click("#supportSave")
                page.click("dialog.question .yes")
                expect(page.locator("#supportDialog")).to_be_hidden()
                expect(tab.locator(f".Catalog + .rule{mode}")).to_be_visible()
                expect(tab.locator(".padlock")).to_have_count(int(mode == 0))
                self.assertIn("Не редактируется" if not mode else "Без поддержки", tab.get_attribute("aria-label"))
            # The window opened again at once keeps its rows when the event of the closing arrives.
            page.evaluate("""async () => {
                const dialog = $("supportDialog");
                await supportEditor.open(active.supportId);
                const closed = new Promise(done => dialog.addEventListener("close", done, {once: true}));
                dialog.close();
                await Promise.all([supportEditor.open(active.supportId), closed]);
            }""")
            expect(page.locator("#supportRows select")).to_have_count(1)
            page.click("#supportCancel")
            page.click("#tabListButton")
            expect(page.locator("#tabResults .Catalog + .rule2")).to_be_visible()
            page.keyboard.press("Escape")
            pin.click()
            expect(tab.locator(".tabClose")).to_be_visible()

    def test_extension_refresh_binding_and_closed_list(self):
        addon = self.folder / "addon"
        write(addon, "Configuration.xml", descriptor("Configuration", "Правки",
              "<CommonModule>ОбщегоНазначения</CommonModule>",
              "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
        path = "CommonModules/ОбщегоНазначения.xml"
        write(addon, path, descriptor("CommonModule", "ОбщегоНазначения"))
        write(addon, COMMON, "// Текст")
        with self.session() as page:
            prefix = connect(page, addon, "extension", "Правки")
            open_module(page, COMMON)
            open_module(page, prefix + COMMON)
            tab = page.locator("#tabs .tab.active")
            expect(tab.locator(".CommonModule + .tabExtension use")).to_have_attribute(
                "href", "vendor/lucide-static/sprite.svg#puzzle")
            for theme in ("light", "dark"):
                page.evaluate("theme => ideTheme.set(theme)", theme)
                self.assertTrue(tab.locator(".tabExtension").evaluate("""el => {
                    const style = getComputedStyle(el);
                    return style.fill !== "none" && el.style.color === "var(--tree-purple)";
                }"""))
            expect(tab.locator(".baseFormMark, .supportIcon")).to_have_count(0)
            self.assertIn("Свой объект расширения", tab.get_attribute("title"))
            self.assertIn("Основная конфигурация src", tab.get_attribute("aria-label"))
            write(addon, path, descriptor("CommonModule", "ОбщегоНазначения",
                  properties="<ObjectBelonging>Adopted</ObjectBelonging>"))
            page.evaluate("""() => {
                const p = projects.forPath(active.path);
                return refreshBorrowedMetadata(p, [p.cfg.path]);
            }""")
            expect(tab.locator(".baseFormMark")).to_be_visible()
            page.evaluate("projects.settings(projects.forPath(active.path))")
            page.fill("#wsLabel", "Доставка")
            page.select_option("#wsParent", "")
            page.click("#wsApply")
            expect(tab).to_contain_text(" · Доставка")
            for line in ("Расширение Доставка", "Без привязки к конфигурации", "Заимствовано из основной конфигурации"):
                self.assertIn(line, tab.get_attribute("title").splitlines())
                self.assertIn(line, tab.get_attribute("aria-label"))
            tab.click(button="middle")
            tab.locator(".tabClose").click()
            page.click("#tabListButton")
            expect(page.locator("#tabResults .tabMenuTitle")).to_have_text("Недавно закрытые")
            recent = page.locator("#tabResults button")
            expect(recent.first.locator(".CommonModule + .rule2")).to_be_visible()
            expect(recent.last.locator(".baseFormMark")).to_be_visible()
            expect(recent.last.locator(".tabExtension")).to_be_visible()
            recent.last.click()
            page.wait_for_function("p => active?.ready && active.path === p", arg=prefix + COMMON)
            page.keyboard.press("ControlOrMeta+Shift+t")
            page.wait_for_function("p => active?.ready && active.path === p", arg=COMMON)
            page.click("#tabListButton")
            expect(recent).to_have_count(2)
            expect(recent.last.locator(".baseFormMark")).to_be_visible()
            expect(recent.last.locator(".tabExtension")).to_be_visible()

    def test_inactive_tabs_keep_their_icons(self):
        base = f"Catalogs/{CATALOG}"
        command = base + "/Commands/Печать/Ext/CommandModule.bsl"
        write(self.root, command, "// Печать")
        children = '<Command uuid="11111111-2222-3333-4444-555555555555"><Properties><Name>Печать</Name></Properties></Command>'
        entries = [(command, "bsl"), (base + ".xml", "object"), (base + ".xml", "xml")]
        for name, kind, file, mode in (
            ("Ценник", "SpreadsheetDocument", "Template.xml", "sheet"),
            ("Схема", "DataCompositionSchema", "Template.xml", "dcs"),
            ("Текст", "TextDocument", "Template.txt", "plaintext"),
            ("Страница", "HTMLDocument", "Template/ru.html", "html"),
        ):
            children += f"<Template>{name}</Template>"
            template = base + "/Templates/" + name
            write(self.root, template + ".xml", descriptor("Template", name,
                  properties=f"<TemplateType>{kind}</TemplateType>"))
            path = template + "/Ext/" + file
            write(self.root, path, "<Template/>")
            entries.append((path, mode))
        write(self.root, base + ".xml", descriptor("Catalog", CATALOG, children))
        documents(self.root)
        entries.extend((path, mode) for mode, path, *_ in DOCUMENTS)
        with self.session() as page:
            page.evaluate("""async entries => {
                for (const [path, mode] of entries) await show(await resolveFileNode(path), mode, true);
            }""", entries)
            open_module(page, COMMON)
            page.evaluate("flushTabs()")
            icons = page.locator("#tabs .tabType use")
            expected = icons.evaluate_all("items => items.map(i => i.getAttribute('href'))")
            self.assertEqual(len(expected), len(entries) + 1)
            self.assertEqual(expected.count("vendor/lucide-static/sprite.svg#layout-template"), 4)
            self.assertEqual(expected[0], "vendor/lucide-static/sprite.svg#square-terminal")
            paths = reads(page)
            for _ in range(2):
                page.reload()
                wait_for_ide(page)
                expect(icons).to_have_count(len(expected))
                self.assertEqual(icons.evaluate_all("items => items.map(i => i.getAttribute('href'))"), expected)
                expect(page.locator("#tabs .Template + .supportIcon")).to_have_count(0)
                page.click("#tabListButton")
                expect(page.locator("#tabResults .Template")).to_have_count(4)
                page.keyboard.press("Escape")
                page.evaluate("() => { tabBar.persist(); return flushTabs(); }")
            self.assertFalse(any(p.startswith(base) for p in paths), paths)
            page.evaluate("async path => { await expand(await resolveFileNode(path)); }", base + ".xml")
            expect(page.locator("#tabs .Template + .rule2")).to_have_count(4)
            expect(page.locator("#tabs .Command + .rule2")).to_be_visible()

    def test_form_icon_before_loading_its_branch(self):
        with self.session() as page:
            page.evaluate("path => openReference(path)", FORM_PATH + ".xml")
            open_module(page, COMMON)
            page.evaluate("flushTabs()")
            paths = reads(page)
            page.reload()
            wait_for_ide(page)
            tab = page.locator("#tabs .tab").filter(has_text=FORM)
            expect(tab.locator(".tabType.Form use")).to_have_attribute("href", "vendor/lucide-static/sprite.svg#panel-top")
            expect(tab.locator(".supportIcon")).to_have_count(0)
            width = tab.locator("span").bounding_box()["width"]
            doc = f"Documents/{DOCUMENT}.xml"
            self.assertNotIn(doc, paths)
            page.evaluate("async path => { await expand(await resolveFileNode(path)); }", doc)
            expect(tab.locator(".Form + .rule2")).to_be_visible()
            self.assertEqual(tab.locator("span").bounding_box()["width"], width)
            self.assertEqual(paths.count(doc), 1)
            self.assertFalse(any(FORM in path for path in paths))

    def test_restored_borrowed_form_waits_for_origin(self):
        addon = self.folder / "addon"
        adopted = "<ObjectBelonging>Adopted</ObjectBelonging>"
        write(addon, "Configuration.xml", descriptor("Configuration", "Правки", f"<Document>{DOCUMENT}</Document>",
              "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
        doc = f"Documents/{DOCUMENT}.xml"
        write(addon, doc, descriptor("Document", DOCUMENT, f"<Form>{FORM}</Form>", adopted))
        write(addon, FORM_PATH + ".xml", descriptor("Form", FORM, properties=adopted))
        write(addon, FORM_PATH + "/Ext/Form.xml", '<Form version="2.20"><ChildItems/></Form>')
        with self.session() as page:
            prefix = connect(page, addon, "extension", "Правки")
            page.evaluate("path => openReference(path)", prefix + FORM_PATH + ".xml")
            open_module(page, COMMON)
            page.evaluate("flushTabs()")
            page.reload()
            wait_for_ide(page)
            tab = page.locator("#tabs .tab").filter(has_text=FORM)
            expect(tab.locator(".Form + .tabExtension")).to_be_visible()
            for attr in ("title", "aria-label"):
                self.assertNotIn("Свой объект расширения", tab.get_attribute(attr))
                self.assertNotIn("Заимствовано", tab.get_attribute(attr))
            page.evaluate("async path => { await expand(await resolveFileNode(path)); }", prefix + doc)
            expect(tab.locator(".baseFormMark")).to_be_visible()
            for attr in ("title", "aria-label"):
                self.assertIn("Заимствовано из основной конфигурации", tab.get_attribute(attr))

    def test_command_template_and_external_objects(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", "Пример",
              "<CommonCommand>Вывод</CommonCommand><CommonTemplate>Текст</CommonTemplate>"))
        write(self.root, "CommonCommands/Вывод.xml", descriptor("CommonCommand", "Вывод"))
        command = "CommonCommands/Вывод/Ext/CommandModule.bsl"
        write(self.root, command, "// Команда")
        write(self.root, "CommonTemplates/Текст.xml", descriptor("CommonTemplate", "Текст",
              properties="<TemplateType>TextDocument</TemplateType>"))
        write(self.root, "CommonTemplates/Текст/Ext/Template.txt", "Текст")
        with self.session() as page:
            open_module(page, command)
            tab = page.locator("#tabs .tab.active")
            expect(tab.locator(".CommonCommand + .rule2")).to_be_visible()
            page.evaluate("openReference('CommonTemplates/Текст.xml')")
            expect(tab.locator(".CommonTemplate + .rule2")).to_be_visible()
            for kind, name in (("ExternalDataProcessor", "Загрузка"), ("ExternalReport", "Остатки")):
                root = self.folder / name
                write(root, name + ".xml", descriptor(kind, name, "<Form>Карточка</Form>"))
                form = name + "/Forms/Карточка"
                write(root, form + ".xml", descriptor("Form", "Карточка"))
                write(root, form + "/Ext/Form.xml", '<Form version="2.20"><ChildItems/></Form>')
                module = name + "/Ext/ObjectModule.bsl"
                write(root, module, "// Текст")
                prefix = connect(page, root, "external", name)
                open_module(page, prefix + module)
                expect(tab.locator("." + kind)).to_be_visible()
                expect(tab.locator(".supportIcon, .tabExtension")).to_have_count(0)
                page.evaluate("path => openReference(path)", prefix + form + ".xml")
                expect(tab.locator(".tabSigns .Form")).to_be_visible()
                expect(tab.locator(".tabSigns")).to_have_css("width", "16px")
            expect(page.locator("#gitDiffTab .supportIcon, #gitDiffTab .tabExtension")).to_have_count(0)

    def test_tab_width_follows_available_space(self):
        with self.session(width=1280) as page:
            open_module(page)
            self.open_form(page)
            tabs = page.locator("#tabs .tab")
            labels = tabs.locator("span")

            def full_names():
                return labels.evaluate_all("els => els.every(e => e.scrollWidth === e.clientWidth)")

            self.assertTrue(full_names())
            widths = tabs.evaluate_all("els => els.map(e => e.clientWidth)")
            open_module(page, COMMON)
            expect(tabs).to_have_count(3)
            smaller = tabs.evaluate_all("els => els.map(e => e.clientWidth)")
            self.assertLess(smaller[0], widths[0])
            self.assertLess(smaller[1], widths[1])
            self.assertAlmostEqual(smaller[0] / widths[0], smaller[1] / widths[1], delta=0.06)
            lane = page.locator("#looseTabs")
            self.assertEqual(lane.evaluate("e => e.scrollWidth - e.clientWidth"), 0)
            page.set_viewport_size({"width": 850, "height": 900})
            self.assertGreater(lane.evaluate("e => e.scrollWidth - e.clientWidth"), 0)
            page.set_viewport_size({"width": 1050, "height": 900})
            page.click("#tabs .tab.active .tabClose")
            expect(tabs).to_have_count(2)
            self.assertTrue(full_names())
            page.click("#tabs .tab.active .tabPin")
            expect(page.locator("#pinnedTabs .tab")).to_have_count(1)
            self.assertTrue(full_names())

    def test_long_name(self):
        with self.session() as page:
            open_module(page)
            expect(page.locator("#tabs .Document + .rule2")).to_be_visible()
            self.open_form(page)
            tab = page.locator("#tabs .tab.active")
            bar = page.locator("#tabBar")
            for width in (1280, 800):
                page.set_viewport_size({"width": width, "height": 900})
                for theme in ("light", "dark"):
                    for density in ("compact", "medium", "large"):
                        page.evaluate("""([theme, density]) => {
                            ideTheme.set(theme);
                            document.body.dataset.density = density;
                        }""", [theme, density])
                        self.assertEqual(bar.bounding_box()["height"], 30)
                        self.assertTrue(bar.evaluate("""bar => {
                            const {top, bottom} = bar.getBoundingClientRect();
                            return [...bar.querySelectorAll(".tab, .tab > span, .tabSigns, button")].every(el => {
                                const r = el.getBoundingClientRect();
                                return !r.height || (r.top >= top && r.bottom <= bottom);
                            });
                        }"""), (width, theme, density))
                        self.assertEqual(tab.locator("span").evaluate("e => e.scrollWidth > e.clientWidth"),
                                         width == 800, (width, theme, density))
                        self.assertTrue(tab.evaluate("""el => {
                            const label = el.querySelector("span");
                            const icons = el.querySelectorAll(".tabSigns svg");
                            const box = el.getBoundingClientRect();
                            return label.clientWidth > 0 &&
                                getComputedStyle(label).textOverflow === "ellipsis" && icons.length === 2 &&
                                [...icons].every(icon => {
                                    const r = icon.getBoundingClientRect();
                                    return r.width === 16 && r.left >= box.left && r.right <= label.getBoundingClientRect().left;
                                });
                        }"""), (width, theme, density))
