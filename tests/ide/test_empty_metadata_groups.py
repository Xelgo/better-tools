"""Metadata categories in the navigator for empty and existing configurations."""

from test_module_panel import CATALOG, DOCUMENT, Tree, descriptor, expect, write


class EmptyMetadataGroups(Tree):
    def test_empty_configuration_opened_directly(self):
        self.root = self.folder / "new"
        write(self.root, "Configuration.xml", descriptor("Configuration", "Новая"))
        original = (self.root / "Configuration.xml").read_bytes()

        with self.session() as page:
            expect(page.locator("#total")).to_have_text("0 объектов метаданных")
            expect(page.locator("#tree .projectSection .label")).to_have_text([
                "Общие", "Константы", "Справочники", "Документы", "Журналы документов", "Перечисления",
                "Отчёты", "Обработки", "Планы видов характеристик", "Планы счетов", "Планы видов расчёта",
                "Регистры сведений", "Регистры накопления", "Регистры бухгалтерии", "Регистры расчёта",
                "Бизнес-процессы", "Задачи", "Внешние источники данных",
            ])
            common = self.row(page, "Общие")
            expect(common.locator("small")).to_have_text("0")
            common.locator(".arrow").click()
            for label in ("Подсистемы", "Общие модули", "Языки"):
                expect(self.row(page, label)).to_have_attribute("aria-level", "3")
                expect(self.row(page, label).locator("small")).to_have_text("0")
            common.locator(".arrow").click()
            documents = self.row(page, "Документы")
            expect(documents.locator("small")).to_have_text("0")
            documents.locator(".arrow").click()
            for label in ("Нумераторы", "Последовательности"):
                expect(self.row(page, label)).to_have_attribute("aria-level", "3")
                expect(self.row(page, label).locator("small")).to_have_text("0")

            catalogs = self.row(page, "Справочники")
            expect(catalogs.locator(".arrow svg, .source")).to_have_count(0)
            catalogs.click()
            page.keyboard.press("Insert")
            expect(page.locator("#metadataKind")).to_have_value("Catalog")
            page.keyboard.press("Escape")

        self.assertEqual((self.root / "Configuration.xml").read_bytes(), original)
        self.assertEqual([p.name for p in self.root.iterdir() if not p.name.startswith(".")], ["Configuration.xml"])

    def test_partial_configuration_outside_workspace(self):
        outside = self.root
        self.root = self.folder / "workspace"
        write(self.root, "Configuration.xml", descriptor("Configuration", "РабочаяОбласть"))

        with self.session() as page:
            page.click("#collapse")
            page.click("#addProject")
            page.fill("#wsPath", str(outside))
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()

            expect(self.row(page, "Обработки").locator("small")).to_have_text("0")
            catalogs = self.row(page, "Справочники")
            expect(catalogs.locator("small")).to_have_text("1")
            catalogs.locator(".arrow").click()
            expect(self.row(page, CATALOG)).to_have_count(1)

            page.fill("#filter", f"Справочник.{CATALOG}")
            expect(page.locator("#tree .label")).to_have_text([outside.name, "Справочники", CATALOG])
            self.row(page, CATALOG).click()
            page.keyboard.press("Insert")
            expect(page.locator("#metadataKind")).to_have_value("Catalog")
            page.keyboard.press("Escape")
            page.click("#clear")
            expect(self.row(page, "Обработки")).to_have_count(1)
            self.row(page, "Документы").locator(".arrow").click()
            expect(self.row(page, DOCUMENT)).to_have_count(1)

            page.click("#subsystems")
            page.locator('#subList .subRow[title="СтандартныеПодсистемы"] input').check()
            page.click("#applySub")
            expect(page.locator("#clearSub")).to_be_visible()
            expect(self.row(page, CATALOG)).to_be_visible()
            expect(self.row(page, "Обработки")).to_have_count(0)
            expect(self.row(page, DOCUMENT)).to_have_count(0)
            page.click("#clearSub")
            expect(self.row(page, DOCUMENT)).to_have_count(1)
