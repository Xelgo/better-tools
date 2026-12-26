"""The choice of subscription sources keeps the event of a defined type and the size of the window."""

import unittest

from test_module_panel import Browser, descriptor, expect, write

SUBSCRIPTION = "ЗаписьИстории"
PATH = f"EventSubscriptions/{SUBSCRIPTION}.xml"
SOURCE = "cfg:DefinedType.Владелец"


class SubscriptionSources(Browser):
    def setUp(self):
        super().setUp()
        self.root = self.folder / "subscriptions"
        write(self.root, "Configuration.xml", descriptor(
            "Configuration", "Проект", f"<Document>Приход</Document><EventSubscription>{SUBSCRIPTION}</EventSubscription>"))
        write(self.root, "Documents/Приход.xml", descriptor("Document", "Приход"))
        write(self.root, PATH, descriptor(
            "EventSubscription", SUBSCRIPTION,
            properties=f"<Source><v8:TypeSet>{SOURCE}</v8:TypeSet></Source><Event>OnWrite</Event><Handler/>"))

    def open(self, page):
        page.fill("#filter", SUBSCRIPTION)
        page.locator("#tree").get_by_text(SUBSCRIPTION, exact=True).first.click()
        return page.locator('#palette [title="Выбрать источники"]'), page.locator("#metadataDialog")

    def test_event_of_defined_type(self):
        with self.session() as page:
            edit, dialog = self.open(page)
            edit.click()
            dialog.get_by_role("checkbox", name="ДокументОбъект", exact=True).check()
            page.click("#metadataDone")
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")
        text = (self.root / PATH).read_text("utf-8-sig")
        self.assertIn(SOURCE, text)
        self.assertIn("cfg:DocumentObject", text)
        self.assertIn("<Event>OnWrite</Event>", text)

    def test_window_size(self):
        with self.session() as page:
            edit, dialog = self.open(page)
            for _ in range(3):
                edit.click()
                expect(dialog).to_be_visible()
                self.assertNotIn("adoptedType", dialog.get_attribute("class") or "")
                page.click("#metadataCancel")
                expect(dialog).to_be_hidden()


if __name__ == "__main__":
    unittest.main()
