"""Edit direct subsystem membership in the metadata card against a disposable export."""

import unittest
from xml.etree import ElementTree

import test_subsystem_filter as fixture
from check_forms import expect


class ObjectSubsystems(unittest.TestCase):
    setUpClass = classmethod(fixture.SubsystemFilter.setUpClass.__func__)
    for name in ("setUp", "tearDown", "load", "open", "row", "reveal", "choose"):
        locals()[name] = getattr(fixture.SubsystemFilter, name)
    del name

    parent = "Subsystems/Продажи.xml"
    child = "Subsystems/Продажи/Subsystems/Опт.xml"
    other = "Subsystems/Продажи/Subsystems/Опт/Subsystems/Договоры.xml"
    document = "Documents/Отгрузка.xml"
    catalog = "Catalogs/Валюты.xml"

    def section(self, path, name="Подсистемы"):
        self.page.evaluate("async path => openReference(path)", path)
        self.page.locator("#objectTabs").get_by_role("tab", name=name, exact=True).click()

    def membership(self, name):
        return self.page.locator("#objectPage input").and_(
            self.page.get_by_role("checkbox", name="Включить в " + name, exact=True))

    def refs(self, path):
        tree = ElementTree.fromstring((self.root / path).read_bytes())
        return [el.text for el in tree[0].find("Properties/Content")]

    def save(self, code=200):
        with self.page.expect_response(lambda response: response.url.endswith("/api/save")) as saved:
            self.page.click("#save")
        response = saved.value
        self.assertEqual(response.status, code, response.text())
        self.page.wait_for_function("!active.saving")

    def add_to_content(self, path, exchange=False):
        page = self.page
        page.evaluate("async path => { await showInTree(await resolveFileNode(path)); reveal(); }", path)
        page.locator("#tree .row.selected .label").click(button="right")
        page.locator("#context").get_by_role("menuitem", name="Добавить в состав…", exact=True).click()
        if exchange:
            expect(page.locator("#exchangeSearch")).to_be_visible()
        else:
            page.wait_for_function("path => active?.path === path && active.ready", arg=path)
            expect(page.locator('#objectTabs [aria-selected="true"]')).to_have_text("Состав")
        expect(page.locator("#metadataDialog")).to_be_hidden()

    def test_content_menu_on_parent_and_nested_subsystem(self):
        self.add_to_content(self.parent)
        expect(self.page.locator("#subsystemSelected")).to_contain_text("Клиенты")
        self.section(self.child, "Основные")
        self.add_to_content(self.child)
        self.page.fill("#subsystemSearch", "Валюты")
        self.page.locator('#subsystemAvailable input[value="Catalog.Валюты"]').check()
        self.save()
        self.assertEqual(self.refs(self.child), fixture.TREE["Продажи.Опт"] + ["Catalog.Валюты"])
        self.assertEqual(self.refs(self.parent), fixture.TREE["Продажи"])

    def test_content_menu_in_extension(self):
        root = self.root.parent / "Расширение"
        fixture.configuration(root, {"Учёт": [], "Учёт.Прокат": []}, {"Catalog.Сотрудники"},
                              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>")
        project = self.attach_extension(root)
        child = "Subsystems/Учёт/Subsystems/Прокат.xml"
        self.add_to_content(f'@{project["id"]}/{child}')
        self.page.fill("#subsystemSearch", "Сотрудники")
        self.page.locator('#subsystemAvailable input[value="Catalog.Сотрудники"]').check()
        self.save()
        saved = ElementTree.fromstring((root / child).read_bytes())
        self.assertEqual([el.text for el in saved[0].find("Properties/Content")], ["Catalog.Сотрудники"])
        self.assertFalse((root / ".metadata").exists())

    def test_content_menu_on_criterion_and_exchange_plan(self):
        root = self.root.parent / "Расширение"
        fixture.configuration(root, {}, {"FilterCriterion.Отбор", "ExchangePlan.Узлы", "Catalog.Точки"},
                              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>")
        project = self.attach_extension(root)
        prefix = f'@{project["id"]}/'
        self.add_to_content(prefix + "FilterCriteria/Отбор.xml")
        expect(self.page.locator("#objectPage .criterionChoice")).to_be_visible()
        self.add_to_content(prefix + "ExchangePlans/Узлы.xml", exchange=True)
        self.assertFalse((root / "ExchangePlans/Узлы/Ext/Content.xml").exists())

    def test_move_between_subsystems_refreshes_cards_and_filter(self):
        self.section(self.parent, "Состав")
        self.page.click("#raw")
        self.page.wait_for_function("active?.mode === 'xml' && active.ready")
        self.section(self.child, "Состав")
        self.section(self.document)
        self.choose(["Продажи"], children=False, none=True)
        expect(self.page.locator("#total")).to_have_text("3 объектов метаданных")
        before = {path: (self.root / path).stat().st_mtime_ns for path in (self.other, self.document)}
        parent, child = self.membership("Продажи"), self.membership("Продажи › Опт")
        expect(parent).not_to_be_checked()
        expect(child).to_be_checked()
        expect(parent.locator("..")).to_contain_text("В отборе через подчинённые подсистемы")
        parent.check()
        child.uncheck()
        self.save()
        expect(self.page.locator("#total")).to_have_text("4 объектов метаданных")
        self.assertEqual(self.refs(self.parent), fixture.TREE["Продажи"] + ["Document.Отгрузка"])
        self.assertEqual(self.refs(self.child), [])
        self.assertEqual(self.refs(self.other), fixture.TREE["Продажи.Опт.Договоры"])
        self.assertEqual(before, {path: (self.root / path).stat().st_mtime_ns for path in before})
        self.assertEqual(self.refs(self.parent).count("Document.Отгрузка"), 1)
        self.assertIn("Document.Отгрузка", self.page.evaluate(
            "path => tabs.find(t => t.mode === 'xml' && t.path === path).model.getValue()", self.parent))
        self.page.locator("#objectPage").get_by_role("button", name="Опт", exact=True).click()
        self.page.wait_for_function("path => active?.path === path", arg=self.child)
        self.page.locator("#objectTabs").get_by_role("tab", name="Состав", exact=True).click()
        expect(self.page.locator("#subsystemSelected")).not_to_contain_text("Отгрузка")
        self.section(self.parent, "Состав")
        expect(self.page.locator("#subsystemSelected")).to_contain_text("Отгрузка")
        self.load()
        self.section(self.document)
        expect(parent).to_be_checked()
        expect(child).not_to_be_checked()
        self.section(self.parent, "Состав")
        self.page.click("#raw")
        self.page.wait_for_function("active?.mode === 'xml' && active.ready")
        self.assertIn("Document.Отгрузка", self.page.evaluate("active.model.getValue()"))

    def test_empty_membership_undo_and_conflict(self):
        self.section(self.catalog)
        parent, child = self.membership("Продажи"), self.membership("Продажи › Опт")
        expect(self.page.locator("#objectPage input:checked")).to_have_count(0)
        original = (self.root / self.parent).read_bytes()
        parent.check()
        self.page.click("#undoDraft")
        expect(parent).not_to_be_checked()
        expect(self.page.locator("#save")).to_be_disabled()
        self.assertEqual((self.root / self.parent).read_bytes(), original)
        self.page.click("#redoDraft")
        expect(parent).to_be_checked()
        child.check()
        file = self.root / self.child
        external = file.read_bytes().replace(b"<Content>", "<Content><Item>Catalog.Клиенты</Item>".encode())
        file.write_bytes(external)
        self.save(409)
        expect(parent).to_be_checked()
        expect(child).to_be_checked()
        expect(self.page.locator("#save")).to_be_enabled()
        self.assertEqual((self.root / self.parent).read_bytes(), original)
        self.assertEqual(file.read_bytes(), external)

    def test_open_subsystem_draft_survives_attempt_to_save(self):
        self.section(self.parent, "Состав")
        composition = self.page.locator("#subsystemSelected")
        composition.get_by_role("button", name="Исключить Клиенты").click()
        self.section(self.catalog)
        self.membership("Продажи").check()
        self.page.click("#save")
        expect(self.page.locator("#status")).to_contain_text("Сохраните или отмените правки в подсистеме")
        self.assertEqual(self.refs(self.parent), fixture.TREE["Продажи"])
        self.page.locator("#tabs").get_by_role("tab", name="Продажи", exact=False).click()
        expect(composition).not_to_contain_text("Клиенты")
        self.page.click("#undoDraft")
        expect(composition).to_contain_text("Клиенты")
        self.section(self.catalog, "Основные")
        self.page.locator('#objectPage [data-key="Comment"] textarea').fill("Изменено с составом")
        self.page.locator("#objectTabs").get_by_role("tab", name="Подсистемы", exact=True).click()
        expect(self.membership("Продажи")).to_be_checked()
        self.save()
        self.assertEqual(self.refs(self.parent), fixture.TREE["Продажи"] + ["Catalog.Валюты"])
        self.assertIn("Изменено с составом", (self.root / self.catalog).read_text("utf-8-sig"))

    def test_support_and_project_outside_workspace(self):
        from test_incoming_support import OBJ, RULES, rules

        root = self.root.parent / "Расширение"
        purpose = ("<ObjectBelonging>Adopted</ObjectBelonging>"
                   "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>")
        fixture.configuration(root, {"Закрытая": [], "Доступная": ["Unknown.Ref"]},
                              {"AccumulationRegister.Обороты"}, purpose)
        locked = root / "Subsystems/Закрытая.xml"
        raw = locked.read_bytes()
        uuid = ElementTree.fromstring(raw)[0].attrib["uuid"]
        locked.write_bytes(raw.replace(uuid.encode(), OBJ.encode()))
        raw = locked.read_bytes()
        support = root / RULES
        support.parent.mkdir()
        support.write_bytes(rules(mode=0))
        project = self.attach_extension(root)
        self.section(f'@{project["id"]}/AccumulationRegisters/Обороты.xml')
        expect(self.membership("Закрытая")).to_be_disabled()
        expect(self.page.locator("#objectPage input")).to_have_count(2)
        self.membership("Доступная").check()
        self.save()
        self.assertEqual(locked.read_bytes(), raw)
        writable = root / "Subsystems/Доступная.xml"
        self.assertEqual([el.text for el in ElementTree.fromstring(writable.read_bytes())[0].find("Properties/Content")],
                         ["Unknown.Ref", "AccumulationRegister.Обороты"])
        self.assertEqual(self.refs(self.parent), fixture.TREE["Продажи"])
        self.assertTrue(list((self.root / ".metadata/BetterTools").rglob("written.json")))
        self.assertFalse((root / ".metadata").exists())

    def attach_extension(self, root):
        state = self.page.request.get(self.url + "/api/workspace").json()
        response = self.page.request.post(
            self.url + "/api/workspace", headers={"Origin": self.url, "X-1C-Editor": "1"},
            data=dict(op="project", kind="extension", path=str(root), owner="main", revision=state["revision"]))
        self.assertTrue(response.ok, response.text())
        self.load()
        return next(p for p in response.json()["projects"] if p["kind"] == "extension")
