"""The filter by subsystems: a tree of branches, two flags and the objects outside of every subsystem."""

import os
import sys
import unittest
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c"))
from check_forms import descriptor, expect, reader, sync_playwright, write
from metadata import Dump, object_path
from projects import qualify

# "Клиенты" and "Отгрузка" belong to two subsystems.
TREE = {
    "Продажи": ["Catalog.Клиенты"],
    "Продажи.Опт": ["Document.Отгрузка"],
    "Продажи.Опт.Договоры": ["Catalog.Договоры", "Document.Отгрузка"],
    "Продажи.Розница": ["Catalog.Кассы"],
    "Склад": ["Catalog.Товары", "Catalog.Клиенты"],
    "Склад.Адреса": ["Catalog.Ячейки"],
}
OUTSIDE = {"Валюты", "Общий"}
OBJECTS = {name for refs in TREE.values() for name in refs} | {"Catalog.Валюты", "CommonModule.Общий"}
# These kinds are never a part of a subsystem.
OTHER = {"Language.Русский", "DocumentNumerator.Сквозной"}


def names(refs):
    return {ref.split(".")[1] for ref in refs}


def subsystem(root, name, tree):
    path = "/".join(object_path("Subsystem", part)[:-4] for part in name.split(".")) + ".xml"
    refs = "".join(f"<Item>{ref}</Item>" for ref in tree[name])
    nested = "".join(f"<Subsystem>{key.rpartition('.')[2]}</Subsystem>" for key in tree if key.rpartition(".")[0] == name)
    write(root, path, descriptor("Subsystem", name.rpartition(".")[2], nested, f"<Content>{refs}</Content>"))


def configuration(root, tree, objects, properties=""):
    members = sorted(objects) + ["Subsystem." + name for name in tree if "." not in name]
    write(root, "Configuration.xml", descriptor("Configuration", "Проверка", "".join(
        "<{0}>{1}</{0}>".format(*member.split(".")) for member in members), properties))
    for ref in objects:
        kind, name = ref.split(".")
        write(root, object_path(kind, name), descriptor(kind, name))
    for name in tree:
        subsystem(root, name, tree)


def expected(chosen, children, parents, none=False):
    """An independent statement of the rule: own, below when asked, above when asked, never beside."""
    result = set(OUTSIDE) if none else set()
    for key, refs in TREE.items():
        if any(key == name or (children and key.startswith(name + ".")) or (parents and name.startswith(key + "."))
               for name in chosen):
            result |= names(refs)
    return result


class SubsystemData(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "src"
        configuration(self.root, TREE, OBJECTS | OTHER)

    def test_own_and_nested_composition(self):
        rows = {row["name"]: row for row in Dump(self.root).subsystems()}
        self.assertEqual(set(rows), set(TREE))
        for name, row in rows.items():
            for key, children in (("ownPaths", False), ("paths", True)):
                self.assertEqual({Path(path).stem for path in row[key]}, expected([name], children, False), (name, key))

    def test_addresses_of_an_extension(self):
        row = qualify(dict(name="А", paths=["Catalogs/Б.xml"], ownPaths=["Catalogs/В.xml"]), "@ext/")
        self.assertEqual(row, dict(name="А", paths=["@ext/Catalogs/Б.xml"], ownPaths=["@ext/Catalogs/В.xml"]))


class SubsystemFilter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        cls.browser = cls.playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        env = patch.dict(os.environ, ONEC_NO_LSP="1")
        env.start()
        self.addCleanup(env.stop)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "src"
        configuration(self.root, TREE, OBJECTS | OTHER)
        server = reader(self.root)
        self.url = server.__enter__()
        self.addCleanup(server.__exit__, None, None, None)
        self.page = self.browser.new_page(viewport={"width": 1400, "height": 900})
        self.addCleanup(self.page.close)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.set_default_timeout(20000)
        self.load()

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def load(self):
        self.page.goto(self.url)
        self.page.wait_for_selector("#tree .row")

    def objects(self):
        """Top-level objects that the navigator lists with every group open, in order and with repeats."""
        return self.page.evaluate("""() => {
            const visit = n => { if (n.kind === "group" || n.project) { n.open = true; n.children.forEach(visit); } };
            projects.nodes.forEach(visit);
            paint();
            return rows.filter(row => row.n.top).map(row => row.n.label);
        }""")

    def check_objects(self, wanted):
        listed = self.objects()
        self.assertEqual(sorted(listed), sorted(wanted))
        expect(self.page.locator("#total")).to_have_text(f"{len(wanted)} объектов метаданных")

    def full(self):
        return names(OBJECTS | OTHER) | {"Продажи", "Склад"}

    def open(self):
        self.page.click("#subsystems")
        expect(self.page.locator("#applySub")).to_be_enabled()

    def row(self, name):
        return self.page.locator(f'#subList .subRow[title="{name.replace(".", " › ")}"]')

    def rows(self):
        return self.page.locator("#subList .subRow").evaluate_all("els => els.map(el => el.title.replaceAll(' › ', '.'))")

    def reveal(self, name):
        for end in [i for i, char in enumerate(name) if char == "."]:
            row = self.row(name[:end])
            if row.get_attribute("aria-expanded") == "false":
                row.locator(".arrow").click()

    def choose(self, chosen, children=True, parents=False, none=False):
        self.open()
        self.page.click("#resetSub")
        for name in chosen:
            self.reveal(name)
            self.row(name).locator("input").check()
        self.page.set_checked("#subChildren", children)
        self.page.set_checked("#subParents", parents)
        self.page.set_checked("#subNone", none)
        self.page.click("#applySub")
        expect(self.page.locator("#subDialog")).to_be_hidden()

    def test_flags_and_branches(self):
        for chosen in (["Продажи"], ["Продажи.Опт"], ["Продажи.Опт.Договоры"], ["Продажи.Опт", "Склад.Адреса"],
                       ["Продажи", "Склад"]):
            for children, parents, none in product((False, True), repeat=3):
                with self.subTest(chosen=chosen, children=children, parents=parents, none=none):
                    self.choose(chosen, children, parents, none)
                    self.check_objects(expected(chosen, children, parents, none))

    def test_objects_outside_of_subsystems(self):
        self.choose([], none=True)
        self.check_objects(OUTSIDE)
        expect(self.page.locator("#clearSub")).to_have_text("Не входящие в подсистемы")
        self.open()
        expect(self.page.locator("#subNoneCount")).to_have_text(str(len(OUTSIDE)))
        self.page.click("#offSub")
        self.check_objects(self.full())

    def test_cancel_and_turn_off(self):
        page, chip = self.page, self.page.locator("#clearSub")
        self.open()
        expect(page.locator("#offSub")).to_be_disabled()
        expect(page.locator("#subChildren")).to_be_checked()
        expect(page.locator("#subParents")).not_to_be_checked()
        page.click("#cancelSub")
        self.choose(["Продажи.Опт"], children=False, parents=True)
        wanted = expected(["Продажи.Опт"], False, True)
        for close in ("#cancelSub", "#closeSub", None):
            self.open()
            # The dialog shows the applied choice again, inside an opened branch.
            expect(self.row("Продажи.Опт").locator("input")).to_be_checked()
            expect(page.locator("#subChildren")).not_to_be_checked()
            expect(page.locator("#subParents")).to_be_checked()
            self.row("Склад").click()
            page.check("#subNone")
            page.check("#subChildren")
            if close:
                page.click(close)
            else:
                page.keyboard.press("Escape")
            expect(page.locator("#subDialog")).to_be_hidden()
            self.check_objects(wanted)
            expect(chip).to_have_text("Продажи › Опт")
        self.open()
        page.click("#offSub")
        expect(chip).to_be_hidden()
        self.check_objects(self.full())
        self.choose(["Продажи", "Склад"], none=True)
        expect(chip).to_have_text("Подсистемы · 2 и не входящие")
        chip.click()
        self.check_objects(self.full())
        self.open()
        expect(page.locator("#subDialog input:checked")).to_have_count(1)
        page.click("#applySub")
        self.check_objects(self.full())

    def test_marks_of_a_parent(self):
        self.open()
        parent = self.row("Продажи")
        self.reveal("Продажи.Опт.Договоры")
        self.row("Продажи.Опт.Договоры").click()
        expect(parent).to_have_attribute("aria-checked", "mixed")
        self.assertTrue(parent.locator("input").evaluate("el => el.indeterminate"))
        parent.click()
        expect(parent).to_have_attribute("aria-checked", "true")
        expect(self.row("Продажи.Розница")).to_have_attribute("aria-checked", "false")
        parent.click()
        expect(parent).to_have_attribute("aria-checked", "mixed")
        parent.locator(".arrow").click()
        self.assertEqual(self.rows(), ["Продажи", "Склад"])
        self.page.uncheck("#subChildren")
        self.page.click("#applySub")
        self.check_objects(expected(["Продажи.Опт.Договоры"], False, False))

    def test_search(self):
        page, search = self.page, self.page.locator("#subSearch")
        self.open()
        expect(search).to_be_focused()
        self.row("Склад").click()
        search.fill("ДОГОВОР")
        self.assertEqual(self.rows(), ["Продажи", "Продажи.Опт", "Продажи.Опт.Договоры"])
        expect(page.locator("#subList mark")).to_have_text("Договор")
        self.row("Продажи.Опт.Договоры").click()
        self.row("Продажи").locator(".arrow").click()
        self.assertEqual(self.rows(), ["Продажи"])
        # A found branch can be opened although nothing inside matches.
        search.fill("Продажи")
        self.assertEqual(self.rows(), ["Продажи"])
        self.row("Продажи").locator(".arrow").click()
        self.assertEqual(self.rows(), ["Продажи", "Продажи.Опт", "Продажи.Розница"])
        search.fill("нет такой")
        expect(page.locator("#subList")).to_have_text("Подсистемы не найдены")
        search.fill("")
        self.assertEqual(self.rows(), ["Продажи", "Склад"])
        search.fill("Розница")
        page.click("#applySub")
        self.check_objects(expected(["Склад", "Продажи.Опт.Договоры"], True, False))

    def test_keyboard(self):
        page, tree = self.page, self.page.locator("#subList")
        self.open()
        expect(page.get_by_role("tree", name="Подсистемы")).to_have_attribute("aria-multiselectable", "true")
        expect(page.get_by_role("dialog", name="Отбор по подсистемам")).to_be_visible()
        for name in ("Не входящие в подсистемы", "Включать объекты подчинённых подсистем",
                     "Включать объекты родительских подсистем"):
            expect(page.get_by_role("checkbox", name=name)).to_be_visible()

        def press(key, name, **attributes):
            page.keyboard.press(key)
            row = self.row(name)
            expect(tree).to_have_attribute("aria-activedescendant", row.get_attribute("id"))
            for key, value in attributes.items():
                expect(row).to_have_attribute("aria-" + key, value)

        page.keyboard.press("ArrowDown")
        expect(tree).to_be_focused()
        press("ArrowRight", "Продажи", expanded="true", level="1")
        press("ArrowRight", "Продажи.Опт", expanded="false", level="2")
        press("Space", "Продажи.Опт", checked="true")
        press("ArrowDown", "Продажи.Розница")
        press("Enter", "Продажи.Розница", checked="true")
        press("Enter", "Продажи.Розница", checked="false")
        press("End", "Склад")
        press("ArrowDown", "Склад")
        press("ArrowUp", "Продажи.Розница")
        press("ArrowLeft", "Продажи")
        press("ArrowLeft", "Продажи", expanded="false", checked="mixed")
        press("End", "Склад")
        press("Home", "Продажи")
        page.click("#applySub")
        self.check_objects(expected(["Продажи.Опт"], True, False))

    def test_changes_on_disk(self):
        page = self.page
        # The branch is not opened in the navigator, so only its files tell about the change.
        self.choose(["Продажи.Опт"], none=True)
        tree = {**TREE, "Продажи.Опт": ["Document.Отгрузка", "Catalog.Валюты"]}
        subsystem(self.root, "Продажи.Опт", tree)
        page.wait_for_function("subsystemPaths.has('Catalogs/Валюты.xml') && subsystemPaths.size === 4")
        self.check_objects({"Отгрузка", "Договоры", "Валюты", "Общий"})
        # A new object outside of subsystems.
        write(self.root, object_path("Catalog", "Новый"), descriptor("Catalog", "Новый"))
        configuration(self.root, tree, OBJECTS | OTHER | {"Catalog.Новый"})
        page.wait_for_function("subsystemPaths.has('Catalogs/Новый.xml')")
        self.check_objects({"Отгрузка", "Договоры", "Валюты", "Общий", "Новый"})
        # Renaming removes the old name from the choice, also in the opened dialog.
        self.open()
        self.row("Склад").click()
        renamed = {key.replace("Опт", "Сбыт"): refs for key, refs in tree.items()}
        for name in ("Продажи.Сбыт", "Продажи.Сбыт.Договоры", "Продажи"):
            subsystem(self.root, name, renamed)
        expect(self.row("Продажи.Сбыт")).to_be_visible()
        expect(self.row("Склад")).to_have_attribute("aria-checked", "true")
        expect(page.locator("#status")).to_contain_text("Продажи.Опт")
        page.click("#cancelSub")
        self.check_objects({"Общий", "Новый"})
        # The last chosen subsystem disappears: the tree is full again.
        self.choose(["Склад.Адреса"])
        subsystem(self.root, "Склад", {"Склад": TREE["Склад"]})
        page.wait_for_function("subsystemPaths === null")
        expect(page.locator("#clearSub")).to_be_hidden()
        self.check_objects(self.full() | {"Новый"})

    def test_file_read_half_written(self):
        page = self.page
        self.choose(["Продажи.Опт"], children=False)
        file = self.root / "Subsystems/Продажи.xml"
        text = file.read_bytes()
        file.write_bytes(text[:len(text) // 2])
        expect(page.locator("#status")).to_have_class("error")
        subsystem(self.root, "Продажи.Опт", {**TREE, "Продажи.Опт": ["Catalog.Валюты"]})
        file.write_bytes(text)
        page.wait_for_function("subsystemPaths.size === 1 && subsystemPaths.has('Catalogs/Валюты.xml')")

    def test_keyboard_after_a_click(self):
        self.open()
        self.row("Продажи").locator("input").click()
        self.page.keyboard.press("ArrowRight")
        self.page.keyboard.press("ArrowDown")
        self.page.keyboard.press("Space")
        expect(self.row("Продажи.Опт")).to_have_attribute("aria-checked", "true")

    def test_project_changes_under_the_dialog(self):
        page = self.page
        self.choose(["Склад"])
        before = page.evaluate("[...subsystemPaths].sort()")
        self.open()
        self.row("Продажи").click()
        page.evaluate("() => { window.previous = configuration; configuration = { ...configuration }; }")
        page.click("#applySub")
        page.evaluate("() => { configuration = window.previous; }")
        self.assertEqual(page.evaluate("[...subsystemPaths].sort()"), before)

    def test_problem_settings_follow_the_disk(self):
        page = self.page
        page.click("#toggleProblems")
        page.click("#problemFilter")
        page.locator("#problemDialog input[name=scope][value=subsystems]").check()
        page.click("#problemSubsystems")
        expect(page.locator("#applySub")).to_be_enabled()
        self.row("Склад").click()
        page.click("#applySub")
        expect(page.locator("#problemSubsystems")).to_have_text("Склад")
        expect(page.locator("#clearSub")).to_be_hidden()
        subsystem(self.root, "Склад", {"Склад": TREE["Склад"]})
        (self.root / "Subsystems/Склад.xml").rename(self.root.parent / "Склад.xml")
        configuration(self.root, {k: v for k, v in TREE.items() if not k.startswith("Склад")}, OBJECTS | OTHER)
        expect(page.locator("#problemSubsystems")).to_have_text("Выбрать подсистемы", timeout=20000)
        expect(page.locator("#problemApply")).to_be_disabled()

    def test_projects_of_one_workspace(self):
        root = self.root.parent / "Расширение"
        purpose = "<ObjectBelonging>Adopted</ObjectBelonging><ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
        configuration(root, {"Доработки": ["Catalog.Свой"], "Доработки.Отчёты": ["Report.Свод"]},
                      {"Catalog.Свой", "Report.Свод", "Catalog.Лишний"}, purpose)
        page = self.page
        state = page.request.get(self.url + "/api/workspace").json()
        response = page.request.post(self.url + "/api/workspace", headers={"Origin": self.url, "X-1C-Editor": "1"}, data=dict(
            op="project", kind="extension", path=str(root), owner=state["projects"][0]["id"], revision=state["revision"]))
        self.assertTrue(response.ok, response.text())
        self.load()
        self.choose(["Продажи"], none=True)
        self.check_objects(expected(["Продажи"], True, False, True))
        page.click("#clearSub")
        page.evaluate("projects.focus(projects.nodes.find(n => n.project.kind === 'extension'))")
        self.choose(["Доработки"], children=False, none=True)
        self.check_objects({"Свой", "Лишний"})
        page.evaluate("projects.focus(projects.nodes[0])")
        expect(page.locator("#clearSub")).to_be_hidden()
        self.open()
        expect(page.locator("#subList [aria-checked=true]")).to_have_count(0)


if __name__ == "__main__":
    unittest.main()
