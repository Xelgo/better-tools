"""The navigator filters the existing metadata tree by its Git snapshot."""

from test_git_tree import CATALOG, COMMON, DOCUMENT, FORM, MANAGER, Tree, descriptor, expect, git, start, write
from test_module_panel import open_module


class ChangedTree(Tree):
    def toggle(self, page):
        button = page.get_by_role("button", name="Только изменённые", exact=True)
        expect(button).to_be_visible()
        expect(button).to_have_attribute("title", "Только изменённые")
        button.press("Space")
        expect(button).to_have_attribute("aria-pressed", "true")
        return button

    def test_lazy_branches_search_and_subsystems(self):
        start(self.root)
        module = f"Documents/{DOCUMENT}/Forms/{FORM}/Ext/Form/Module.bsl"
        write(self.root, module, "// Правка формы")
        git(self.root, "add", module)
        write(self.root, COMMON, "// Правка модуля")
        write(self.root, MANAGER, "// Правка справочника")
        write(self.root, "Ext/SessionModule.bsl", "// Новый модуль")
        write(self.root, f"Subsystems/СтандартныеПодсистемы/Subsystems/{CATALOG}.xml",
              descriptor("Subsystem", CATALOG, properties=f"<Content><xr:Item>Catalog.{CATALOG}</xr:Item></Content>"))
        with self.session() as page:
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            page.click("#collapse")
            requests = []
            page.on("request", lambda r: requests.append(r.url) if r.url.endswith("/api/git-tree") else None)
            button = self.toggle(page)
            expect(self.row(page, FORM)).to_be_visible()
            expect(self.row(page, CATALOG)).to_have_count(2)
            for label in ("src", "Общие", "СтандартныеПодсистемы", "Документы", DOCUMENT, "Формы"):
                expect(self.row(page, label)).to_have_attribute("aria-expanded", "true")
            expect(self.row(page, "ОбщегоНазначения")).to_be_visible()
            expect(self.row(page, "Модуль сеанса")).to_be_visible()
            self.assertEqual(requests, [])
            expect(self.row(page, "ЗаполнениеДокументов")).to_have_count(0)
            expect(self.row(page, "Реквизиты")).to_have_count(0)
            page.fill("#filter", FORM)
            expect(self.row(page, "Общие")).to_have_count(0)
            expect(self.row(page, FORM)).to_be_visible()
            page.fill("#filter", "ЗаполнениеДокументов")
            expect(page.locator("#tree p")).to_have_text("Объекты не найдены")
            expect(page.locator("#showAll")).to_be_visible()
            page.click("#clear")
            page.click("#subsystems")
            page.locator('#subList .subRow[title="СтандартныеПодсистемы"] input').check()
            page.click("#applySub")
            expect(self.row(page, CATALOG)).to_have_count(1)
            expect(self.row(page, "Документы")).to_have_count(0)
            page.click("#clearSub")
            expect(self.row(page, FORM)).to_be_visible()
            self.row(page, "Документы").locator(".arrow").click()
            expect(self.row(page, FORM)).to_have_count(0)
            button.press("Enter")
            expect(self.row(page, "src")).to_have_attribute("aria-expanded", "false")

    def test_empty_live_updates_and_workspace(self):
        start(self.root)
        with self.session() as page:
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            self.toggle(page)
            expect(page.locator("#tree")).to_contain_text("Незакоммиченных изменений нет")
            write(self.root, COMMON, "// Изменено")
            expect(self.row(page, "ОбщегоНазначения")).to_be_visible(timeout=15000)
            git(self.root, "commit", "-qam", "Записать")
            expect(page.locator("#tree")).to_contain_text("Незакоммиченных изменений нет", timeout=15000)
        with self.session() as page:
            expect(page.locator("#changedOnly")).to_have_attribute("aria-pressed", "true")
        main = self.root
        self.root = self.folder / "other"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Другая"))
        with self.session() as page:
            expect(page.locator("#changedOnly")).to_be_hidden()
        start(self.root)
        with self.session() as page:
            expect(page.locator("#changedOnly")).to_have_attribute("aria-pressed", "false")
        self.root = main
        with self.session() as page:
            page.locator("#tree").get_by_role("button", name="Показать всё").click()
            expect(self.row(page, "Справочники")).to_be_visible()

    def test_extension_outside_workspace_without_colors(self):
        addon = self.folder / "addon"
        write(addon, "Configuration.xml", descriptor("Configuration", "Дополнение", "<Catalog>Товары</Catalog>",
                                                     "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>"))
        start(addon)
        write(addon, "Catalogs/Товары.xml", descriptor("Catalog", "Товары"))
        with self.session() as page:
            page.evaluate("""async path => {
                await projects.post({op: "project", path, kind: "extension", label: "Поправки", owner: "main"});
                await gitTree.save({off: true});
            }""", str(addon))
            page.reload()
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            self.toggle(page)
            expect(page.locator("#tree .label")).to_have_text(["Поправки", "Справочники", "Товары"])
            expect(page.locator("#tree .gitChanged")).to_have_count(0)

    def test_selection_and_scroll_survive_refresh(self):
        names = [f"Товар{i:03}" for i in range(100)]
        self.register(self.root, "".join(f"<Catalog>{name}</Catalog>" for name in names))
        start(self.root)
        for name in names:
            write(self.root, f"Catalogs/{name}.xml", descriptor("Catalog", name))
        with self.session() as page:
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            self.toggle(page)
            page.evaluate("""() => {
                selected = rows.find(r => r.n.label === "Товар050").n;
                paint();
                reveal();
            }""")
            tree = page.locator("#tree")
            top = tree.evaluate("el => el.scrollTop")
            self.assertGreater(top, 0)
            git(self.root, "add", "Catalogs/Товар000.xml")
            git(self.root, "commit", "-qm", "Один товар")
            page.wait_for_function("() => rows.filter(r => r.n.top).length === 99", timeout=15000)
            expect(tree.locator(".selected .label")).to_have_text("Товар050")
            self.assertEqual(tree.evaluate("el => el.scrollTop + rowHeight"), top)

    def test_show_hidden_object_only_on_request(self):
        start(self.root)
        write(self.root, MANAGER, "// Правка")
        with self.session() as page:
            open_module(page, COMMON)
            open_module(page, MANAGER)
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            button = self.toggle(page)
            tab = page.locator("#tabs .tab").filter(has_text="ОбщегоНазначения")
            tab.click()
            page.wait_for_function("path => active?.path === path", arg=COMMON)
            expect(button).to_have_attribute("aria-pressed", "true")
            expect(self.row(page, "ОбщегоНазначения")).to_have_count(0)
            for command in ("button", "menu", "link"):
                if command == "button":
                    page.click("#locate")
                elif command == "menu":
                    tab.click(button="right")
                    page.get_by_role("menuitem", name="Показать в дереве").click()
                else:
                    open_module(page, COMMON)
                expect(button).to_have_attribute("aria-pressed", "false")
                expect(page.locator("#status")).to_contain_text('Снят отбор "Только изменённые"')
                expect(page.locator("#tree .selected .label")).to_have_text("ОбщегоНазначения")
                with page.expect_response(lambda r: r.url.endswith("/api/layout") and
                                          r.request.post_data_json.get("changedOnly")):
                    self.toggle(page)
            page.evaluate("() => window.flushTabs()")
            page.reload()
            page.wait_for_function("path => active?.ready && active.path === path", arg=COMMON)
            expect(button).to_have_attribute("aria-pressed", "true")

    def test_locate_in_folded_project(self):
        start(self.root)
        write(self.root, COMMON, "// Правка")
        with self.session() as page:
            open_module(page, COMMON)
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            button = self.toggle(page)
            page.click("#collapse")
            for command in ("#locate", "#linkWithEditor"):
                page.click(command)
                expect(button).to_have_attribute("aria-pressed", "true")
                expect(page.locator("#tree .selected .label")).to_have_text("ОбщегоНазначения")
                page.click("#collapse")

    def test_locate_attribute_of_changed_object(self):
        start(self.root)
        write(self.root, MANAGER, "// Правка")
        with self.session() as page:
            page.evaluate("""async path => {
                const owner = await resolveFileNode(path);
                await expand(owner);
                await choose(walkTree(owner.children, n => n.label === "НаименованиеПолное"));
            }""", f"Catalogs/{CATALOG}.xml")
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            button = self.toggle(page)
            page.click("#collapse")
            page.press("#tree", "ControlOrMeta+t")
            expect(page.locator("#tree .selected .label")).to_have_text(CATALOG)
            expect(button).to_have_attribute("aria-pressed", "true")

    def test_locate_before_first_snapshot(self):
        start(self.root)
        write(self.root, COMMON, "// Правка")
        with self.session() as page:
            open_module(page, COMMON)
            page.evaluate("() => window.flushTabs()")
            pending = []
            page.route("**/api/git-tree", lambda route: pending.append(route), times=1)
            with page.expect_request("**/api/git-tree"):
                page.reload()
            page.wait_for_function("path => active?.ready && active.path === path", arg=COMMON)
            button = self.toggle(page)
            page.press("#tree", "ControlOrMeta+t")
            self.assertEqual(button.get_attribute("aria-pressed"), "true")
            pending[0].continue_()
            expect(page.locator("#tree .selected .label")).to_have_text("ОбщегоНазначения")
            expect(button).to_have_attribute("aria-pressed", "true")

    def test_links_and_findings_reveal_hidden_object(self):
        start(self.root)
        write(self.root, COMMON, f"А = Справочники.{CATALOG};")
        with self.session() as page:
            open_module(page, COMMON)
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            button = self.toggle(page)
            for action in ("bslContext.goToDefinition()", "objectCheck.navigate({path})",
                           "openFormSource({path})", "relatedDocuments(active, '').open(0)"):
                with self.subTest(action):
                    if button.get_attribute("aria-pressed") == "false":
                        self.toggle(page)
                    if action == "bslContext.goToDefinition()":
                        page.evaluate("jumpLine(1, 17)")
                    page.evaluate("path => " + action, f"Catalogs/{CATALOG}.xml")
                    expect(button).to_have_attribute("aria-pressed", "false")
                    expect(page.locator("#tree .selected .label")).to_have_text(CATALOG)
                    expect(page.locator("#status")).to_contain_text('Снят отбор "Только изменённые"')

    def test_search_after_collapse(self):
        start(self.root)
        write(self.root, COMMON, "// Правка")
        with self.session() as page:
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            self.toggle(page)
            page.click("#collapse")
            self.row(page, "src").locator(".arrow").click()
            with self.subTest("all levels"):
                expect(self.row(page, "Общие")).to_have_attribute("aria-expanded", "false")
            page.click("#collapse")
            page.fill("#filter", "ОбщегоНазначения")
            page.press("#filter", "Enter")
            expect(page.locator("#tree .selected .label")).to_have_text("ОбщегоНазначения")

    def test_project_without_an_object_row(self):
        start(self.root)
        write(self.root, "README.md", "Правка")
        with self.session() as page:
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            self.toggle(page)
            expect(page.locator("#tree .label")).to_have_text(["src"])

    def test_configuration_ext_and_failed_refresh(self):
        start(self.root)
        write(self.root, "Ext/HomePageWorkArea.xml", "<HomePageWorkArea/>")
        with self.session() as page:
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            self.toggle(page)
            with self.subTest("configuration"):
                expect(page.locator("#tree .label")).to_have_text(["src", "Пример"])
            page.route("**/api/git-tree", lambda route: route.fulfill(json={"main": None}))
            page.evaluate("() => gitTree.refresh({paths: [], roots: []}, true)")
            expect(page.locator("#tree .gitBranch")).to_be_visible()
            page.click("#subsystems")
            page.locator('#subList .subRow[title="СтандартныеПодсистемы"] input').check()
            page.click("#applySub")
            expect(page.locator("#showAll")).to_be_visible()

    def test_failed_snapshot_is_not_requested_on_every_tick(self):
        start(self.root)
        write(self.root, COMMON, "// Правка")
        with self.session() as page:
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            requests = []

            def failure(route):
                requests.append(route.request.url)
                route.fulfill(json={"main": None})

            page.route("**/api/git-tree", failure)
            page.evaluate("""async () => {
                const {git} = projects.nodes[0];
                const changes = {paths: [], roots: [], git: {[git.root]: git.stamp}};
                git.stamp = "previous";
                for (let i = 0; i < 3; i++) await gitTree.refresh(changes);
            }""")
            with self.subTest("requests"):
                self.assertEqual(len(requests), 1)
            expect(page.locator("#tree .projectRow .gitChanged")).to_be_visible()
            expect(page.locator("#status")).to_contain_text("Не удалось получить изменения Git")
            page.evaluate("""async () => {
                const {git} = projects.nodes[0];
                status("Проверка");
                await gitTree.refresh({paths: [], roots: [], git: {[git.root]: git.stamp}}, true);
            }""")
            expect(page.locator("#status")).to_have_text("Проверка")

    def test_hidden_selection_cannot_receive_paste(self):
        start(self.root)
        write(self.root, COMMON, "// Правка")
        with self.session() as page:
            open_module(page, MANAGER)
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            self.toggle(page)
            page.evaluate("() => { memberClipboard.key = () => { window.pasted = true; }; }")
            page.press("#tree", "ControlOrMeta+v")
            self.assertFalse(page.evaluate("window.pasted"))

    def changed_forms(self, count):
        names = [f"Заказ{i:04}" for i in range(count)]
        self.register(self.root, "".join(f"<Document>{name}</Document>" for name in names))
        for name in names:
            write(self.root, f"Documents/{name}.xml", descriptor("Document", name, f"<Form>{name}Форма</Form>"))
        start(self.root)
        for name in names:
            write(self.root, f"Documents/{name}/Forms/{name}Форма.xml", descriptor("Form", name + "Форма"))
        return names

    def test_load_changed_forms_on_scroll(self):
        names = self.changed_forms(100)
        with self.session() as page:
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            requests = []
            page.on("request", lambda r: requests.append(r.url) if "/api/branch?" in r.url else None)
            self.assertTrue(page.evaluate("""() => {
                $("changedOnly").click();
                return !!$("branchLoading")?.offsetHeight;
            }"""))
            expect(self.row(page, names[0] + "Форма")).to_be_visible(timeout=15000)
            expect(page.locator("#branchLoading")).to_be_hidden()
            self.assertLess(len(requests), 40)
            page.locator("#tree").evaluate("el => el.scrollTop = el.scrollHeight")
            expect(self.row(page, names[-1] + "Форма")).to_be_in_viewport()
            expect(page.locator("#branchLoading")).to_be_hidden()
            self.assertLess(len(requests), 80)

    def test_open_last_group_keeps_its_row_in_view(self):
        names = [f"Товар{i:03}" for i in range(60)]
        docs = [f"Заказ{i:03}" for i in range(60)]
        self.register(self.root, "".join(f"<Catalog>{n}</Catalog>" for n in names) +
                      "".join(f"<Document>{n}</Document>" for n in docs))
        start(self.root)
        for kind, items in (("Catalog", names), ("Document", docs)):
            for name in items:
                write(self.root, f"{kind}s/{name}.xml", descriptor(kind, name))
        with self.session() as page:
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            self.toggle(page)
            group = self.row(page, "Документы")
            for action in ("click", "ArrowRight"):
                with self.subTest(action):
                    page.click("#collapse")
                    for label in ("src", "Справочники"):
                        self.row(page, label).locator(".arrow").click()
                    page.locator("#tree").evaluate("el => el.scrollTop = el.scrollHeight")
                    expect(group).to_be_in_viewport()
                    if action == "click":
                        group.locator(".arrow").click()
                    else:
                        page.evaluate("() => { selected = rows.at(-1).n; paint(); }")
                        page.press("#tree", action)
                    expect(group).to_have_attribute("aria-expanded", "true")
                    expect(group).to_be_in_viewport()
                    expect(self.row(page, names[-1])).to_be_in_viewport()

    def test_collapse_includes_unloaded_branches(self):
        names = self.changed_forms(80)
        with self.session() as page:
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            self.toggle(page)
            expect(self.row(page, names[0] + "Форма")).to_be_visible()
            page.click("#collapse")
            for label in ("src", "Документы"):
                self.row(page, label).locator(".arrow").click()
            page.locator("#tree").evaluate("el => el.scrollTop = el.scrollHeight")
            last = self.row(page, names[-1])
            expect(last).to_have_attribute("aria-expanded", "false")
            last.locator(".arrow").click()
            expect(self.row(page, names[-1] + "Форма")).to_be_visible()

    def test_retry_failed_branch(self):
        name, = self.changed_forms(1)
        with self.session() as page:
            expect(page.locator("#tree .gitBranch")).to_be_visible(timeout=15000)
            page.route("**/api/branch?*", lambda r: r.fulfill(status=500, json={"error": "Ошибка чтения"}), times=1)
            self.toggle(page)
            expect(page.locator("#status")).to_contain_text("Ошибка чтения")
            row = self.row(page, name)
            expect(row).to_have_attribute("aria-expanded", "false")
            row.locator(".arrow").click()
            expect(self.row(page, name + "Форма")).to_be_visible()
