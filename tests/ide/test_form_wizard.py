"""The form wizard places the chosen fields of a list and a document in the chosen order."""

import unittest
from contextlib import contextmanager

from test_module_panel import Browser, descriptor, expect, write
from test_session_tabs import reads
from app import Dump
from managed_forms import wizard_fields
from metadata import xml

GOODS, ORDER = "Catalogs/Товары.xml", "Documents/Заказ.xml"


def field(name, kind="xs:string"):
    return (f'<Attribute uuid="{name}"><Properties><Name>{name}</Name><Type><Type>{kind}</Type></Type></Properties>'
            "</Attribute>")


def section(name, *columns):
    return (f'<TabularSection uuid="{name}"><Properties><Name>{name}</Name></Properties>'
            f'<ChildObjects>{"".join(map(field, columns))}</ChildObjects></TabularSection>')


class FormWizard(Browser):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "wizard"
        write(self.root, "Configuration.xml", descriptor(
            "Configuration", "Склад", "<Catalog>Товары</Catalog><Document>Заказ</Document><Document>Большой</Document>"))
        write(self.root, GOODS, descriptor("Catalog", "Товары", field("Артикул") + field("Файл", "v8:ValueStorage")
              + section("Состав", "Часть"), "<CodeLength>9</CodeLength><DescriptionLength>25</DescriptionLength>"))
        write(self.root, ORDER, descriptor("Document", "Заказ", field("Склад") + field("Комментарий")
              + section("Позиции", "Товар", "Цена"), "<NumberLength>9</NumberLength>"))
        write(self.root, "Documents/Большой.xml", descriptor("Document", "Большой", "".join(
            field(f"Поле{i}") for i in range(130)) + section("Позиции", "Товар"), "<NumberLength>9</NumberLength>"))

    def wizard(self, page, path, purpose):
        page.evaluate("async path => openReference(path)", path)
        page.wait_for_function("path => active?.path === path && active.ready", arg=path)
        page.locator("#objectTabs").get_by_role("tab", name="Формы", exact=True).click()
        page.locator("#ownerForms").get_by_role("button", name="Создать форму…").click()
        page.check(f'#metadataPurpose input[value="{purpose}"]')
        return page.locator("#metadataFields")

    def move(self, box, name, direction):
        box.get_by_role("button", name=f"Переместить {direction} · {name}", exact=True).click()

    def create(self, page, name):
        page.fill("#metadataName", name)
        page.click("#metadataDone")
        page.wait_for_function("name => active?.mode === 'form' && active.ready && active.n.label === name", arg=name)

    def form(self, path, name):
        return (self.root / path[:-4] / "Forms" / name / "Ext/Form.xml").read_bytes()

    def same_as_mcp(self, page, path, purpose, fields, name):
        """The tools send the same request, so both forms must have the same markup."""
        document = page.request.get(page.url + "api/document", params={"path": path}).json()
        response = page.request.post(
            page.url + "api/create", headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"},
            data=dict(path=path, revision=document["revision"], kind="Form", name="ИзMCP", formType=purpose, formFields=fields))
        self.assertTrue(response.ok, response.text())
        self.assertEqual(self.form(path, name), self.form(path, "ИзMCP"))

    def test_list_columns(self):
        with self.session() as page:
            box = self.wizard(page, GOODS, "LIST")
            # A tabular section is not a column, and a value storage cannot be shown.
            expect(box.locator("label")).to_have_text(["Код", "Наименование", "Артикул"])
            expect(box.locator("input:checked")).to_have_count(3)
            self.move(box, "Артикул", "вверх")
            self.move(box, "Артикул", "вверх")
            box.get_by_label("Наименование", exact=True).uncheck()
            self.create(page, "Список")
            table = xml(self.form(GOODS, "Список")).find("ChildItems/Table")
            self.assertEqual([column.findtext("DataPath") for column in table.find("ChildItems")],
                             ["Список.Артикул", "Список.Code"])
            self.same_as_mcp(page, GOODS, "LIST", ["Артикул", "Код"], "Список")

    def test_account_flags_are_optional_for_list_and_choice(self):
        path = "ChartsOfAccounts/Счета.xml"
        flags = "".join(f"<{tag}><Properties><Name>{name}</Name></Properties></{tag}>" for tag, name in (
            ("AccountingFlag", "Валютный"), ("ExtDimensionAccountingFlag", "Суммовой")))
        write(self.root, "Configuration.xml", descriptor(
            "Configuration", "Склад", "<ChartOfAccounts>Счета</ChartOfAccounts>"))
        write(self.root, path, descriptor("ChartOfAccounts", "Счета", flags))
        with self.session() as page:
            box = self.wizard(page, path, "LIST")
            for purpose in ("LIST", "CHOICE"):
                page.check(f'#metadataPurpose input[value="{purpose}"]')
                expect(box).to_be_visible()
                expect(box.locator("input:checked")).to_have_count(2)
                expect(box.get_by_label("Код", exact=True)).to_be_checked()
                expect(box.get_by_label("Наименование", exact=True)).to_be_checked()
                expect(box.get_by_label("Валютный", exact=True)).to_be_visible()
                expect(box.get_by_label("Суммовой", exact=True)).to_have_count(0)

    def test_choice_columns(self):
        with self.session() as page:
            box = self.wizard(page, GOODS, "CHOICE")
            expect(box).to_be_visible()
            expect(box.locator("label")).to_have_text(["Код", "Наименование", "Артикул"])
            expect(box.locator("input:checked")).to_have_count(3)
            self.move(box, "Артикул", "вверх")
            box.get_by_label("Код", exact=True).uncheck()
            page.check("#metadataDefault")
            self.create(page, "Подбор")
            form = xml(self.form(GOODS, "Подбор"))
            table = form.find("ChildItems/Table")
            self.assertEqual(table.findtext("ChoiceMode"), "true")
            self.assertEqual([c.findtext("DataPath") for c in table.find("ChildItems")],
                             ["Список.Артикул", "Список.Description"])
            self.assertEqual(xml(self.root / GOODS)[0].findtext("Properties/DefaultChoiceForm"),
                             "Catalog.Товары.Form.Подбор")
            self.same_as_mcp(page, GOODS, "CHOICE", ["Артикул", "Наименование"], "Подбор")

    def drag_main_list(self, page):
        # drag_to keeps the old element between hover and press. A file notification can replace
        # that row before mousedown, so press the row now under the pointer as in the native UI.
        page.locator('#formData .mainAttribute[draggable="true"]').hover()
        x, y = self.outline_root(page)
        page.mouse.down()
        page.mouse.move(x - 2, y)
        page.mouse.move(x, y)
        page.mouse.up()

    def test_drag_main_list(self):
        for purpose, name in (("CHOICE", "Подбор"), ("LIST", "ФормаВыбора")):
            with self.subTest(purpose=purpose), self.session() as page:
                box = self.wizard(page, GOODS, purpose)
                box.get_by_role("button", name="Снять все", exact=True).click()
                page.check("#metadataDefault")
                self.create(page, name)
                self.assertIsNone(xml(self.form(GOODS, name)).find("ChildItems"))
                expect(page.frame_locator("#preview iframe").locator("#form-preview")).to_be_visible()
                page.wait_for_function("active.support && !active.previewing && !active.saving")
                if purpose == "LIST":
                    # Reproduce the repaint between pointing at the new row and pressing the button.
                    page.evaluate("""() => $("formData").addEventListener("mousemove",
                        () => paintDocument(active), {once: true})""")
                self.drag_main_list(page)
                columns = page.locator("#newListColumns")
                expect(columns.locator('input[value="Список.Description"]')).to_be_checked()
                nested = columns.locator('input[value="Список.Ref.Description"]')
                expect(nested).to_have_count(0)
                columns.locator('[data-list-reference="Список.Ref"] > summary').click()
                expect(nested).to_be_visible()
                expect(nested).not_to_be_checked()
                defaults = columns.locator("input:checked").evaluate_all("nodes => nodes.map(n => n.value)")
                self.assertEqual(defaults, ["Список.Description", "Список.Code", "Список.Артикул"])
                if purpose == "CHOICE":
                    nested.check()
                    columns.locator('input[value="Список.Ref"]').check()
                page.click("#wsApply")
                expect(columns).to_be_hidden()
                page.wait_for_function("active.dirty && !active.previewing")
                page.evaluate("saveActive()")
                page.wait_for_function("!active.dirty && !active.saving")
                table = xml(self.form(GOODS, name)).find("ChildItems/Table")
                self.assertEqual(table.findtext("DataPath"), "Список")
                paths = [c.findtext("DataPath") for c in table.find("ChildItems")]
                expected = defaults + (["Список.Ref", "Список.Ref.Description"] if purpose == "CHOICE" else [])
                self.assertEqual(paths, expected)
                self.assertEqual(table.findtext("ChoiceMode") == "true", purpose == "CHOICE")

    def test_other_catalog_refresh_with_form_draft(self):
        path = ORDER[:-4] + "/Forms/Форма"
        write(self.root, ORDER, descriptor("Document", "Заказ", "<Form>Форма</Form>"))
        write(self.root, path + ".xml", descriptor("Form", "Форма"))
        write(self.root, path + "/Ext/Form.xml", """<Form version="2.20" xmlns:v8="v8">
            <ChildItems><InputField name="Код" id="1"/></ChildItems>
            <Attributes><Attribute name="Товар" id="1"><Type><v8:Type>cfg:CatalogObject.Товары</v8:Type>
            </Type></Attribute></Attributes></Form>""")
        with self.session() as page:
            page.evaluate("path => openReference(path)", path + ".xml")
            page.click('#formData [data-expand="Товар"]')
            expect(page.locator("#formData")).to_contain_text("Артикул")
            page.locator("#outline .part").get_by_text("Код", exact=True).click()
            page.click("#removeFormElement")
            self.assertTrue(page.evaluate("active.dirty && active.removed.length === 1"))
            page.evaluate('window.beforeRefresh = $("outline").firstElementChild')
            write(self.root, GOODS, descriptor("Catalog", "Товары", field("НоваяЦена", "xs:decimal")))
            page.evaluate("path => refreshBorrowedMetadata(projects.forPath(path), [path])", GOODS)
            expect(page.locator("#formData")).to_contain_text("НоваяЦена")
            expect(page.locator("#formData")).not_to_contain_text("Артикул")
            self.assertTrue(page.evaluate("beforeRefresh.isConnected && active.dirty && active.removed.length === 1"))
            page.click("#undoDraft")
            expect(page.locator("#outline .part").get_by_text("Код", exact=True)).to_be_visible()

    def test_owner_refresh_during_drag(self):
        with self.session() as page:
            box = self.wizard(page, GOODS, "CHOICE")
            box.get_by_role("button", name="Снять все", exact=True).click()
            self.create(page, "Подбор")
            page.locator("#formData .mainAttribute").hover()
            x, y = page.evaluate("""() => {
                const rect = document.querySelector('#outline [data-ref="0"]').getBoundingClientRect();
                return [rect.x + rect.width / 2, rect.y + rect.height / 2];
            }""")
            page.mouse.down()
            page.mouse.move(x - 2, y)
            page.mouse.move(x, y)
            # После dragover приходит ответ о составе справочника. Отпускаем мышь без нового движения.
            page.evaluate("path => refreshBorrowedMetadata(projects.forPath(path), [path])", GOODS)
            page.mouse.up()
            expect(page.locator("#newListColumns")).to_be_visible()
            page.click("#wsApply")
            expect(page.locator("#outline .part").get_by_text("Список", exact=True)).to_be_visible()
            self.assertTrue(page.evaluate("active.dirty"))

    @contextmanager
    def notifications(self, page, path):
        """Give the notification of the path out on request: before that the polls answer without paths."""
        queue = []

        def changes(route):
            response = route.fetch()
            data = response.json()
            data.update(paths=queue.pop(0) if queue else [], roots=[], reset=False, polling=False)
            route.fulfill(response=response, json=data)

        def done():
            # The next poll starts only after the pass has finished.
            with page.expect_response(lambda r: "/api/source-changes?" in r.url):
                pass

        def notify(wait=True):
            # No poll answers while the test runs, so the notification leaves in the next answer. The
            # deferred form shows that the pass has begun, the next poll that it has finished.
            queue.append([path])
            if not wait:
                return done
            page.wait_for_function("active.pendingMetadata")
            done()

        with self.polled(page, "**/api/source-changes?*", changes):
            # An answer on its way before the interception may still carry the creation of the form:
            # the second answer shows that its pass has finished.
            done()
            done()
            yield notify

    def hold_answer(self, page, path):
        """Keep the answer of the form read until the test lets it go."""
        page.evaluate("""xml => {
            const read = api;
            api = async (op, path) => {
                const answer = await read(op, path);
                if (op === "document" && path === xml && !window.finish)
                    await new Promise((resolve, reject) => {
                        window.finish = ok => ok ? resolve() : reject(Error("Ошибка чтения"));
                    });
                return answer;
            };
        }""", path)

    def empty_list_form(self, page):
        """Create the main list form without fields: the data pane holds only the main attribute."""
        box = self.wizard(page, GOODS, "LIST")
        box.get_by_role("button", name="Снять все", exact=True).click()
        page.check("#metadataDefault")
        self.create(page, "Список")
        expect(page.frame_locator("#preview iframe").locator("#form-preview")).to_be_visible()
        page.wait_for_function("active.support && !active.previewing && !active.saving && !active.pendingMetadata")
        return GOODS[:-4] + "/Forms/Список/Ext/Form.xml"

    def write_owner_field(self):
        """Add a field to the catalog and keep the properties the wizard has written there."""
        body = (self.root / GOODS).read_text("utf-8-sig")
        head, _, tail = body.rpartition("</ChildObjects>")
        write(self.root, GOODS, head + field("НоваяЦена", "xs:decimal") + "</ChildObjects>" + tail)

    def outline_root(self, page):
        return page.evaluate("""() => {
            const rect = document.querySelector('#outline [data-ref="0"]').getBoundingClientRect();
            return [rect.x + rect.width / 2, rect.y + rect.height / 2];
        }""")

    def test_refresh_between_press_and_drag(self):
        """The notification does not take the held row away before the drag and the drop is applied."""
        with self.session() as page:
            self.empty_list_form(page)
            row = page.locator('#formData .mainAttribute[draggable="true"]')
            row.hover()
            x, y = self.outline_root(page)
            with self.notifications(page, GOODS) as notify:
                page.mouse.down()
                page.evaluate("() => { window.heldRow = document.querySelector('#formData .mainAttribute'); }")
                # Справочник записан ещё раз, пока кнопка нажата: перерисовка ждёт конца переноса.
                self.write_owner_field()
                notify()
                # Уведомление обработано, но удерживаемая строка осталась в списке.
                self.assertTrue(page.evaluate("heldRow.isConnected"))
                page.mouse.move(x - 2, y)
                page.mouse.move(x, y)
                page.mouse.up()
                columns = page.locator("#newListColumns")
                expect(columns).to_be_visible()
                expect(columns.locator('input[value="Список.Description"]')).to_be_checked()
                page.click("#wsApply")
                expect(columns).to_be_hidden()
                page.wait_for_function("active.dirty && !active.previewing")
                page.evaluate("saveActive()")
                # Обновление не потеряно: оно пришло после переноса и сохранилось вместе с формой.
                page.wait_for_function("!active.dirty && !active.saving && !active.pendingMetadata")
                table = xml(self.form(GOODS, "Список")).find("ChildItems/Table")
                self.assertEqual(table.findtext("DataPath"), "Список")
                self.assertEqual([column.findtext("DataPath") for column in table.find("ChildItems")],
                                 ["Список.Description", "Список.Code", "Список.Артикул"])

    def test_answer_during_press(self):
        """The answer of a read that began before the press does not replace the document under the drag."""
        with self.session() as page:
            form = self.empty_list_form(page)
            row = page.locator('#formData .mainAttribute[draggable="true"]')
            row.hover()
            x, y = self.outline_root(page)
            with self.notifications(page, GOODS) as notify:
                self.hold_answer(page, form)
                self.write_owner_field()
                done = notify(wait=False)
                # Чтение формы началось до нажатия и ждёт ответа.
                page.wait_for_function("!!window.finish")
                page.mouse.down()
                page.evaluate("""() => {
                    window.heldDoc = active.doc;
                    window.heldRow = document.querySelector('#formData .mainAttribute');
                }""")
                page.evaluate("finish(true)")
                done()
                # Ответ пришёл при нажатой кнопке: документ и строки остались прежними.
                self.assertTrue(page.evaluate("heldDoc === active.doc"))
                self.assertTrue(page.evaluate("heldRow.isConnected"))
                page.mouse.move(x - 2, y)
                page.mouse.move(x, y)
                page.mouse.up()
                expect(page.locator("#newListColumns")).to_be_visible()
                page.click("#wsCancel")
                expect(page.locator("#newListColumns")).to_be_hidden()
                # Обновление не потеряно: оно пришло после переноса.
                page.wait_for_function("!active.pendingMetadata")
                self.assertFalse(page.evaluate("heldRow.isConnected"))

    def test_refresh_after_release_without_drag(self):
        """A press that ends without a drag lets the postponed refresh come once, after the release."""
        with self.session() as page:
            form = self.empty_list_form(page)
            page.locator('#formData .mainAttribute[draggable="true"]').hover()
            with self.notifications(page, GOODS) as notify:
                paths = reads(page)
                page.mouse.down()
                self.write_owner_field()
                notify()
                # Пока кнопка нажата, форма не перечитана и строки не заменены.
                self.assertEqual(paths.count(form), 0)
                page.mouse.up()
                page.wait_for_function("!active.pendingMetadata")
                self.assertEqual(paths.count(form), 1)

    def test_owner_refresh_during_press_with_draft(self):
        """The field of the owner appears after the release, although the draft is not saved yet."""
        path = ORDER[:-4] + "/Forms/Форма"
        write(self.root, ORDER, descriptor("Document", "Заказ", "<Form>Форма</Form>"))
        write(self.root, path + ".xml", descriptor("Form", "Форма"))
        write(self.root, path + "/Ext/Form.xml", """<Form version="2.20" xmlns:v8="v8">
            <ChildItems><InputField name="Код" id="1"/></ChildItems>
            <Attributes><Attribute name="Товар" id="1"><Type><v8:Type>cfg:CatalogObject.Товары</v8:Type>
            </Type></Attribute></Attributes></Form>""")
        with self.session() as page:
            page.evaluate("path => openReference(path)", path + ".xml")
            page.click('#formData [data-expand="Товар"]')
            expect(page.locator("#formData")).to_contain_text("Артикул")
            page.locator("#outline .part").get_by_text("Код", exact=True).click()
            page.click("#removeFormElement")
            self.assertTrue(page.evaluate("active.dirty && active.removed.length === 1"))
            page.wait_for_function("!active.pendingMetadata")
            page.evaluate('window.beforeRefresh = $("outline").firstElementChild')
            page.locator('#formData .dataRow[draggable="true"]').first.hover()
            with self.notifications(page, GOODS) as notify:
                page.mouse.down()
                self.write_owner_field()
                notify()
                # Пока кнопка нажата, панель прежняя: поля владельца обновятся после отпускания.
                self.assertNotIn("НоваяЦена", page.locator("#formData").inner_text())
                page.mouse.up()
                expect(page.locator("#formData")).to_contain_text("НоваяЦена")
            # Черновик и состояние дерева сохранены.
            self.assertTrue(page.evaluate("beforeRefresh.isConnected && active.dirty && active.removed.length === 1"))

    def test_clicks_with_pending_refresh(self):
        """A plain click and a double click work while the refresh of the form is pending."""
        with self.session() as page:
            form = self.empty_list_form(page)
            row = page.locator('#formData .mainAttribute[draggable="true"]')
            with self.notifications(page, GOODS) as notify:
                self.hold_answer(page, form)
                self.write_owner_field()
                done = notify(wait=False)
                page.wait_for_function("!!window.finish")
                row.click()
                self.assertNotEqual(page.evaluate("active.ref"), "0")
                row.dblclick()
                expect(page.locator("#wsDialog")).to_be_visible()
                page.evaluate("finish(true)")
                done()
                page.click("#wsCancel")
                expect(page.locator("#wsDialog")).to_be_hidden()
                page.wait_for_function("!active.pendingMetadata")

    def test_replace_table_before_saving(self):
        write(self.root, GOODS, descriptor("Catalog", "Товары", field("Артикул") + field("Файл", "v8:ValueStorage"),
                                         "<Hierarchical>true</Hierarchical>"))
        for purpose, default, count in (("CHOICE", True, 1), ("FOLDER_CHOICE", False, 2), ("LIST", True, 1)):
            with self.subTest(purpose=purpose), self.session() as page:
                self.wizard(page, GOODS, purpose)
                page.set_checked("#metadataDefault", default)
                self.create(page, purpose)
                original = self.form(GOODS, purpose)
                row = page.locator("#outline .part").get_by_text("Список", exact=True)
                for _ in range(count):
                    row.click()
                    page.click("#removeFormElement")
                    expect(row).to_have_count(0)
                    self.drag_main_list(page)
                    expect(page.locator("#newListColumns")).to_be_visible()
                    page.click("#wsApply")
                    expect(row).to_be_visible()
                    page.wait_for_function("!active.previewing && active.dirty")
                page.click("#undoDraft")
                expect(row).to_have_count(0)
                page.click("#redoDraft")
                expect(row).to_be_visible()
                self.assertEqual(self.form(GOODS, purpose), original)
                choice = purpose != "LIST"
                self.assertEqual(page.evaluate("active.doc.layout.children.find(n => n.kind === 'Table').ChoiceMode === 'true'"),
                                 choice)
                page.keyboard.press("ControlOrMeta+s")
                page.wait_for_function("!active.dirty && !active.saving")
                table, = xml(self.form(GOODS, purpose)).findall("ChildItems/Table")
                self.assertEqual(table.findtext("ChoiceMode") == "true", choice)
                if choice:
                    self.assertEqual([c.get("name") for c in table.find("ChildItems")], ["Наименование", "Код", "Артикул"])
                    self.assertEqual(table.findtext("ChoiceFoldersAndItems"), "Folders" if count == 2 else "Items")

    def test_document_choice(self):
        with self.session() as page:
            box = self.wizard(page, ORDER, "CHOICE")
            expect(box.locator("label")).to_have_text(
                ["Дата", "Номер", "Склад", "Комментарий", "Ссылка", "Проведен", "ПометкаУдаления"])
            expect(box.locator("input:checked")).to_have_count(4)
            box.get_by_label("Проведен", exact=True).check()
            self.create(page, "Подбор")
            self.assertEqual(page.evaluate("active.doc.documentPurpose"), "CHOICE")
            table, = xml(self.form(ORDER, "Подбор")).findall("ChildItems/Table")
            self.assertEqual([c.findtext("DataPath") for c in table.find("ChildItems")],
                             ["Список.Date", "Список.Number", "Список.Склад", "Список.Комментарий", "Список.Posted"])

    def test_list_commands_and_search(self):
        for path in (GOODS, ORDER):
            with self.subTest(path=path), self.session() as page:
                self.wizard(page, path, "LIST")
                self.create(page, "Список")
                form = xml(self.form(path, "Список"))
                self.assertIsNone(form.find("AutoCommandBar").find("Autofill"))
                table = form.find("ChildItems/Table")
                self.assertIsNone(table.find("ChoiceMode"))
                self.assertEqual(table.findtext("DefaultItem"), "true")
                self.assertEqual(table.findtext("CommandBarLocation"), "None")
                self.assertEqual(table.findtext("ShowCommandBar"), "false")
                self.assertEqual(table.findtext("AutoCommandBar/Autofill"), "false")
                for tag, mode in (("SearchStringAddition", "SearchStringRepresentation"),
                                  ("ViewStatusAddition", "ViewStatusRepresentation"),
                                  ("SearchControlAddition", "SearchControl")):
                    source = table.find(tag + "/AdditionSource")
                    self.assertEqual(source.findtext("Item"), table.get("name"))
                    self.assertEqual(source.findtext("Type"), mode)

    def test_document_header_and_table(self):
        with self.session() as page:
            box = self.wizard(page, ORDER, "OBJECT")
            expect(page.locator('#metadataPurpose input[value="OBJECT"]')).to_have_accessible_name("Форма объекта")
            expect(box.locator("label")).to_have_text(["Номер", "Дата", "Склад", "Комментарий", "Позиции"])
            expect(box.locator("input:checked")).to_have_count(5)
            self.move(box, "Номер", "вниз")
            box.get_by_label("Комментарий", exact=True).uncheck()
            self.create(page, "Карточка")
            items = xml(self.form(ORDER, "Карточка")).find("ChildItems")
            self.assertEqual([item.findtext("DataPath") for item in items],
                             ["Объект.Date", "Объект.Number", "Объект.Склад", "Объект.Позиции"])
            self.assertEqual([column.findtext("DataPath") for column in items.find("Table/ChildItems")],
                             ["Объект.Позиции." + name for name in ("LineNumber", "Товар", "Цена")])
            preview = page.frame_locator("#preview iframe")
            for direction in ("Up", "Down"):
                expect(preview.locator(f'img[data-std-picture="StdPicture.Move{direction}"]')).to_be_visible()
            self.same_as_mcp(page, ORDER, "OBJECT", ["Дата", "Номер", "Склад", "Позиции"], "Карточка")

    def test_empty_choice(self):
        with self.session() as page:
            box = self.wizard(page, ORDER, "LIST")
            expect(box).to_be_hidden()
            page.check('#metadataPurpose input[value="OBJECT"]')
            box.get_by_role("button", name="Снять все", exact=True).click()
            expect(box.locator("input:checked")).to_have_count(0)
            self.create(page, "Пустая")
            self.assertIsNone(xml(self.form(ORDER, "Пустая")).find("ChildItems"))
            # An element form of a catalog starts empty as before.
            box = self.wizard(page, GOODS, "OBJECT")
            expect(box.locator("label")).to_have_count(5)
            expect(box.locator("input:checked")).to_have_count(0)

    def test_save_document_before_creating_form(self):
        with self.session() as page:
            page.evaluate("path => openReference(path)", ORDER)
            page.wait_for_function("() => active?.mode === 'object' && active.ready")
            page.locator("#objectTabs").get_by_role("tab", name="Данные", exact=True).click()
            page.click("#outline [data-add=Attribute]")
            page.fill("#metadataName", "Сумма")
            page.click("#metadataDone")
            page.wait_for_function("() => active.dirty && !active.previewing")

            box = self.wizard(page, ORDER, "OBJECT")
            expect(box.get_by_label("Сумма", exact=True)).to_be_checked()
            expect(page.locator("#metadataDefault")).to_be_checked()
            page.fill("#metadataName", "Карточка")
            requests = []
            page.on("request", lambda r: requests.append(r.url.rsplit("/", 1)[-1]) if r.method == "POST" else None)
            with self.polled(page, "**/api/save", lambda route: route.fulfill(status=409, json={"error": "Конфликт записи"})):
                page.click("#metadataDone")
                expect(page.locator("#metadataError")).to_have_text("Конфликт записи")
                self.assertTrue(page.evaluate("active.dirty"))
                self.assertNotIn("create", requests)
            self.create(page, "Карточка")
            self.assertEqual([op for op in requests if op in ("save", "create")], ["save", "save", "create"])
            owner = xml((self.root / ORDER).read_bytes())[0]
            self.assertIn("Сумма", [obj.findtext("Properties/Name") for obj in owner.findall("ChildObjects/Attribute")])
            self.assertEqual(owner.findtext("Properties/DefaultObjectForm"), "Document.Заказ.Form.Карточка")
            paths = [item.findtext("DataPath") for item in xml(self.form(ORDER, "Карточка")).find("ChildItems")]
            self.assertIn("Объект.Сумма", paths)

    def test_default_is_suggested_per_purpose(self):
        with self.session() as page:
            self.wizard(page, GOODS, "OBJECT")
            default = page.locator("#metadataDefault")
            expect(default).to_be_checked()
            default.uncheck()
            self.create(page, "Дополнительная")
            self.assertFalse(xml((self.root / GOODS).read_bytes())[0].findtext("Properties/DefaultObjectForm"))
            self.wizard(page, GOODS, "OBJECT")
            expect(default).to_be_checked()
            self.create(page, "Основная")
            self.wizard(page, GOODS, "OBJECT")
            expect(default).not_to_be_checked()
            page.check('#metadataPurpose input[value="LIST"]')
            expect(default).to_be_checked()
            page.check('#metadataPurpose input[value="CUSTOM"]')
            expect(default).to_be_hidden()
            page.check('#metadataPurpose input[value="OBJECT"]')
            expect(default).not_to_be_checked()
            self.create(page, "Вторая")
            self.assertEqual(xml((self.root / GOODS).read_bytes())[0].findtext("Properties/DefaultObjectForm"),
                             "Catalog.Товары.Form.Основная")

    def test_select_fields_in_batches(self):
        with self.session() as page:
            box = self.wizard(page, ORDER, "OBJECT")
            include = box.get_by_role("button", name="Отметить выделенные")
            exclude = box.get_by_role("button", name="Снять отметки с выделенных")
            expect(exclude).to_be_disabled()
            number = box.get_by_label("Номер", exact=True)
            place = box.get_by_label("Склад", exact=True)
            comment = box.get_by_label("Комментарий", exact=True)
            number.click(modifiers=["ControlOrMeta"])
            place.click(modifiers=["Shift"])
            expect(box.locator(".selectedFormField")).to_have_count(3)
            expect(box.locator("input:checked")).to_have_count(5)
            exclude.click()
            expect(box.locator("input:checked")).to_have_count(2)
            include.click()
            expect(box.locator("input:checked")).to_have_count(5)
            place.click(modifiers=["ControlOrMeta"])
            comment.click(modifiers=["ControlOrMeta"])
            expect(box.locator(".selectedFormField")).to_have_count(3)
            exclude.click()
            expect(place).to_be_checked()
            expect(comment).not_to_be_checked()
            self.create(page, "Группа")
            items = xml(self.form(ORDER, "Группа")).find("ChildItems")
            self.assertEqual([node.findtext("DataPath") for node in items], ["Объект.Склад", "Объект.Позиции"])

    def test_document_above_the_limit(self):
        with self.session() as page:
            box = self.wizard(page, "Documents/Большой.xml", "OBJECT")
            expect(box.locator("input")).to_have_count(133)
            expect(box.locator("input:checked")).to_have_count(128)
            expect(box.get_by_label("Позиции", exact=True)).to_be_checked()
            expect(box).to_have_css("overflow", "visible")
            self.assertLessEqual(box.bounding_box()["height"], 170)
            rows = box.locator(":scope > div")
            expect(rows).to_have_css("overflow-y", "auto")
            box.locator("input").first.focus()
            top = box.locator("legend").bounding_box()["y"]
            for _ in range(12):
                page.keyboard.press("Shift+ArrowDown")
            expect(box.locator("input").nth(12)).to_be_focused()
            self.assertGreater(rows.evaluate("el => el.scrollTop"), 0)
            self.assertEqual(box.locator("legend").bounding_box()["y"], top)
            box.get_by_role("button", name="Снять все", exact=True).click()
            expect(box.locator("input:checked")).to_have_count(0)
            box.get_by_role("button", name="Отметить выделенные").click()
            expect(box.locator("input:checked")).to_have_count(13)
            box.get_by_role("button", name="Снять отметки с выделенных").click()
            expect(box.locator("input:checked")).to_have_count(0)

    def test_list_of_a_borrowed_catalog(self):
        """The extension does not repeat the length of the code, the main configuration knows it."""
        ext = self.folder / "extension"
        uuid = "11111111-2222-3333-4444-555555555555"
        write(self.root, GOODS, f'<MetaDataObject version="2.20"><Catalog uuid="{uuid}"><Properties><Name>Товары</Name>'
              "<CodeLength>0</CodeLength></Properties><ChildObjects>" + field("НеЗаимствован")
              + "</ChildObjects></Catalog></MetaDataObject>")
        write(ext, "Configuration.xml", descriptor("Configuration", "Дополнение", "<Catalog>Товары</Catalog>"))
        write(ext, GOODS, descriptor("Catalog", "Товары", field("Доп_Марка"),
              "<ObjectBelonging>Adopted</ObjectBelonging>"
              f"<ExtendedConfigurationObject>{uuid}</ExtendedConfigurationObject>"))
        dump = Dump(ext)
        dump.base_dump = Dump(self.root)
        owner = xml((ext / GOODS).read_bytes())[0]
        for purpose in ("LIST", "CHOICE"):
            self.assertEqual(wizard_fields(owner, dump)[purpose], ["Наименование", "Доп_Марка"])


if __name__ == "__main__":
    unittest.main()
