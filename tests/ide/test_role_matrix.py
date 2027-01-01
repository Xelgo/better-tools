"""One object, several roles, including a protected entry and an RLS condition."""
from types import SimpleNamespace
from unittest.mock import patch

from test_module_panel import Browser, expect
from test_mcp_role_rights import descriptor, write, entry, object_rights
from app import Dump, save, revision
from rights import empty, Rights
from storage import runtime, workspace_scope
import project_writes

ITEM = "Catalogs/Товары.xml"
KEY = "Catalog.Товары"
ROLES = ["Менеджер", "Продавец", "Архив", "Новая"]
RLS = "<restrictionByCondition><condition>ГДЕ &amp;Организация</condition></restrictionByCondition>"


def location(name):
    return f"Roles/{name}/Ext/Rights.xml"


class RoleMatrix(Browser):
    def setUp(self):
        super().setUp()
        self.root = (self.folder / "Права").resolve()
        write(self.root, "Configuration.xml", descriptor("Configuration", "Склад",
              "<Catalog>Товары</Catalog>" + "".join(f"<Role>{role}</Role>" for role in ROLES)))
        self.obj = write(self.root, ITEM, descriptor("Catalog", "Товары"))
        for name in ROLES:
            write(self.root, f"Roles/{name}.xml", descriptor("Role", name))
            if name != "Новая":
                value = entry("Read", "true", RLS) if name == "Менеджер" else entry("View", "true")
                write(self.root, location(name), empty("2.20").replace(
                    b"</Rights>", object_rights(KEY, value).encode() + b"</Rights>"))
        self.dump = Dump(self.root)
        self.locked = self.root / location("Архив")
        self.locked.chmod(0o444)
        self.addCleanup(self.locked.chmod, 0o644)

    def body(self, rows):
        return dict(path=ITEM, revision=revision(self.obj.read_bytes()), roleMatrix=rows)

    def snapshot(self):
        return {p: p.read_bytes() for p in self.root.rglob("*.xml")}

    def test_validate_entire_batch(self):
        before = self.snapshot()
        batch = save(self.dump, self.body([dict(name=n) for n in ROLES]), True)["rows"]
        self.assertIsNone(batch[2]["revision"])
        self.assertEqual(batch[0]["restricted"], ["Read"])

        def change(i, **flags):
            return dict(name=ROLES[i], revision=batch[i]["revision"], changes=flags)

        for invalid in [change(1, Update=True), change(2, Read=True), change(0, Update=False),
                        dict(change(1, Read=True), revision="stale"), change(1, Read="true")]:
            with self.assertRaises(ValueError), patch("project_writes.commit") as commit:
                save(self.dump, self.body([change(0, Update=True), invalid]))
            commit.assert_not_called()
            self.assertEqual(self.snapshot(), before)

    def test_failed_second_write_rolls_back_first(self):
        before = self.snapshot()
        names = ROLES[:2]
        batch = save(self.dump, self.body([dict(name=n) for n in names]), True)["rows"]
        rows = [dict(name=row["name"], revision=row["revision"], changes={"Read": True, "Update": True})
                for row in batch]
        original = project_writes.put
        block_rollback = False

        def fail_second(path, old, new, **kwargs):
            if path == self.root / location(names[1]):
                raise OSError("second role")
            if block_rollback and new == before[path]:
                raise PermissionError("locked")
            return original(path, old, new, **kwargs)

        ws = SimpleNamespace(runtime=runtime(self.folder.resolve()), state={"projects": []})
        with workspace_scope(ws), patch("project_writes.put", side_effect=fail_second):
            with self.assertRaisesRegex(OSError, "second role"):
                save(self.dump, self.body(rows))
        self.assertEqual(self.snapshot(), before)
        block_rollback = True
        with workspace_scope(ws), patch("project_writes.put", side_effect=fail_second):
            with self.assertRaisesRegex(ValueError, "Не удалось вернуть прежние файлы: Roles/Менеджер/Ext/Rights.xml"):
                save(self.dump, self.body(rows))

    def test_save_and_cancel(self):
        before = self.snapshot()
        with self.session() as page:
            page.evaluate("path => openReference(path)", ITEM)
            page.locator("#objectTabs").get_by_role("tab", name="Права", exact=True).click()
            dialog = page.locator("#roleMatrix")
            launch = page.get_by_role("button", name="Изменить права ролей…")
            for action in ["Отмена", "Сохранить"]:
                launch.click()
                expect(dialog.get_by_label("Архив · Чтение", exact=True)).to_be_disabled()
                dialog.get_by_label("Менеджер · Изменение", exact=True).check()
                dialog.get_by_label("Продавец · Изменение", exact=True).check()
                expect(dialog.get_by_label("Продавец · Чтение", exact=True)).to_be_checked()
                expect(dialog.locator("pre")).to_contain_text("Чтение → Разрешено (зависимое)")
                dialog.locator("select").select_option(label="Новая")
                dialog.get_by_label("Новая · Чтение", exact=True).check()
                dialog.get_by_role("button", name=action, exact=True).click()
                expect(dialog).to_have_count(0)
                if action == "Отмена":
                    self.assertEqual(self.snapshot(), before)
            launch.click()
            for name in ROLES[:2]:
                expect(dialog.get_by_label(name + " · Изменение", exact=True)).to_be_checked()
            expect(dialog.get_by_label("Новая · Чтение", exact=True)).to_be_checked()
            dialog.get_by_role("button", name="Отмена").click()
        self.assertEqual(before[self.locked], self.locked.read_bytes())
        self.assertIn(RLS.encode(), (self.root / location("Менеджер")).read_bytes())
        for name in ROLES[:2]:
            rights = Rights(self.dump, location(name)).assigned[KEY]
            self.assertTrue(rights["Read"] and rights["Update"])
