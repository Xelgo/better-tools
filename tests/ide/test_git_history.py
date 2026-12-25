"""The history of the Git panel: pages, filters, objects of a commit and the lanes of the graph."""

from contextlib import nullcontext
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
IDE = ROOT / "ZCode/packages/desktop/one-c"
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(IDE))
from check_forms import write
import git_history
import git_workspace

LAYOUT = """
globalThis.window = globalThis;
require(process.argv[1]);
const results = JSON.parse(require("fs").readFileSync(0, "utf8")).map(pages => {
  let state;
  return pages.map(commits => {
    const page = gitGraph.layout(commits, state);
    state = page.state;
    return page.rows;
  }).flat();
});
console.log(JSON.stringify(results));
"""


def git(path, *args, day=1, **env):
    date = f"2026-12-{day:02} 12:00:00 +0000"
    return subprocess.run(
        ["git", "-C", str(path), "-c", "user.name=Анна Иванова", "-c", "user.email=anna@example.org",
         "-c", "protocol.file.allow=always", *args], check=True, capture_output=True, encoding="utf8",
        env=dict(os.environ, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date, **env)).stdout.strip()


class Repository(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.repo = self.folder / "repo"
        self.root = self.repo / "cf"
        write(self.root, "Configuration.xml", "<a/>")
        git(self.repo, "init", "-q", "-b", "main")
        self.use(self.root)

    def use(self, root, kind="configuration"):
        self.project = dict(id="main", path=str(root), kind=kind, label="Торговля")
        self.workspace = SimpleNamespace(
            guard=threading.RLock(), state=dict(projects=[self.project], revision=1, workspacePath=str(self.folder)),
            require=lambda rows, key: next(row for row in rows if row["id"] == key), git_folders={})

    def ask(self, op, **body):
        with patch("storage.workspace_scope", lambda _: nullcontext()):
            return git_history.execute(self.workspace, dict(op=op, project="main", **body))

    def commit(self, message, day=1, **env):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", message, day=day, **env)
        return git(self.repo, "rev-parse", "HEAD")

    def log(self, **body):
        refs = self.ask("refs")
        tips = list(dict.fromkeys(filter(None, [refs["head"], *(ref["hash"] for ref in refs["refs"])])))
        return self.ask("log", **{"tips": tips, **body})

    def subjects(self, **body):
        return [row["subject"] for row in self.log(**body)["commits"]]


class HistoryData(Repository):
    def test_states_of_a_repository(self):
        empty = self.ask("refs")
        self.assertEqual((empty["head"], empty["branch"], empty["refs"]), ("", "main", []))
        self.assertEqual(self.log()["commits"], [])
        first = self.commit("Начало")
        git(self.repo, "tag", "-a", "v1", "-m", "Выпуск")
        git(self.repo, "clone", "-q", ".", str(self.folder / "server"))
        git(self.repo, "remote", "add", "origin", str(self.folder / "server"))
        git(self.repo, "fetch", "-q", "origin")
        git(self.repo, "branch", "-q", "-u", "origin/main")
        git(self.repo, "update-ref", "refs/zcode/private", first)
        second = self.commit("Вторая")
        refs = self.ask("refs")
        self.assertEqual((refs["ahead"], refs["behind"], refs["upstream"]), (1, 0, "refs/remotes/origin/main"))
        self.assertEqual(refs["prefix"], "cf/")
        self.assertEqual({ref["name"]: ref["hash"] for ref in refs["refs"]},
                         {"refs/heads/main": second, "refs/remotes/origin/main": first, "refs/tags/v1": first})
        git(self.repo, "checkout", "-q", "--detach", first)
        self.assertNotEqual(git_history.stamp(self.workspace, "main"), refs["stamp"])
        refs = self.ask("refs")
        self.assertEqual((refs["head"], refs["branch"], refs["ahead"]), (first, "", 0))

    def test_stamp_follows_every_reference(self):
        self.commit("Начало")
        for command in (["branch", "topic/one"], ["branch", "topic/two"], ["tag", "v1"], ["checkout", "-q", "topic/one"],
                        ["commit", "-q", "--allow-empty", "-m", "Ещё"], ["pack-refs", "--all"], ["branch", "-D", "topic/two"]):
            with self.subTest(command=command):
                before = self.ask("refs")["stamp"]
                self.assertEqual(git_history.stamp(self.workspace, "main"), before)
                git(self.repo, *command)
                self.assertNotEqual(git_history.stamp(self.workspace, "main"), before)

    def test_shallow_clone_does_not_invent_changes(self):
        self.commit("Начало")
        write(self.root, "Catalogs/Товары.xml", "1")
        last = self.commit("Товары")
        clone = self.folder / "clone"
        git(self.folder, "clone", "-q", "--depth=1", self.repo.as_uri(), str(clone))
        self.use(clone / "cf")
        self.assertTrue(self.ask("refs")["shallow"])
        details = self.ask("commit", hash=last)
        self.assertTrue(details["cut"])
        self.assertEqual((details["files"], details["parents"]), ([], []))

    def test_pages_do_not_move(self):
        for number in range(5):
            self.commit(f"Правка {number}")
        tips = [self.ask("refs")["head"]]
        page = self.ask("log", tips=tips, limit=2)
        self.commit("Новая")
        rows = page["commits"]
        while page["more"]:
            page = self.ask("log", tips=tips, limit=2, skip=page["next"])
            rows += page["commits"]
        self.assertEqual([row["subject"] for row in rows], [f"Правка {number}" for number in range(4, -1, -1)])

    def test_filters(self):
        self.commit("Скидки (в) товарах", day=1)
        found = self.commit("Правка отчёта", day=5, GIT_AUTHOR_NAME="Пётр")
        write(self.root, "Roles/Чтение.xml", "1")
        self.commit("Роль [100%]", day=9)
        self.assertEqual(self.subjects(text="скидки (В)"), ["Скидки (в) товарах"])
        self.assertEqual(self.subjects(text="[100%]"), ["Роль [100%]"])
        self.assertEqual(self.subjects(text=found[:9]), ["Правка отчёта"])
        self.assertEqual(self.subjects(author="пётр"), ["Правка отчёта"])
        self.assertEqual(self.subjects(author="ANNA@", text="роль"), ["Роль [100%]"])
        self.assertEqual(self.subjects(since="2026-12-04", until="2026-12-06"), ["Правка отчёта"])
        self.assertEqual(self.subjects(paths=["cf/Roles"]), ["Роль [100%]"])
        for wrong in (dict(since="--all"), dict(paths=["../secret"]), dict(paths=["/etc"]), dict(tips=["--all"])):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                self.log(**wrong)

    def test_filter_by_path_keeps_the_graph_connected(self):
        write(self.root, "Roles/Чтение.xml", "1")
        first = self.commit("Роль")
        self.commit("Мимо")
        git(self.repo, "checkout", "-qb", "topic")
        write(self.root, "Roles/Чтение.xml", "2")
        side = self.commit("Роль в ветке", day=2)
        git(self.repo, "checkout", "-q", "main")
        write(self.root, "Roles/Чтение/Ext/Rights.xml", "1")
        main = self.commit("Права", day=3)
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Слияние", "topic", day=4)
        rows = self.log(paths=["cf/Roles/Чтение.xml", "cf/Roles/Чтение"])["commits"]
        self.assertEqual({row["subject"]: row["parents"] for row in rows}, {
            "Слияние": [main, side], "Права": [first], "Роль в ветке": [first], "Роль": []})

    def test_object_keeps_its_history_after_a_rename(self):
        write(self.root, "Catalogs/Товары.xml", "описание\n" * 20)
        write(self.root, "Catalogs/Товары/Ext/ObjectModule.bsl", "// Модуль\n" * 20)
        self.commit("Создан")
        self.commit("Мимо")
        (self.root / "Catalogs/Товары.xml").rename(self.root / "Catalogs/Номенклатура.xml")
        (self.root / "Catalogs/Товары").rename(self.root / "Catalogs/Номенклатура")
        renamed = self.commit("Переименован")
        write(self.root, "Catalogs/Номенклатура/Ext/ObjectModule.bsl", "// Другой")
        self.commit("Модуль")
        for path in ("Catalogs/Номенклатура.xml", "Catalogs/Номенклатура/Ext/ObjectModule.bsl"):
            item = self.ask("object", path=path)
            self.assertEqual(item["title"], "Справочник Номенклатура")
            self.assertEqual(self.subjects(paths=item["paths"]), ["Модуль", "Переименован", "Создан"])
        details = self.ask("commit", hash=renamed)
        [item] = details["objects"]
        self.assertEqual((item["status"], item["was"], item["name"], item["exists"]), ("R", "Товары", "Номенклатура", True))

    def test_form_of_an_object_and_a_project(self):
        write(self.root, "Catalogs/Товары/Forms/Список.xml", "1")
        write(self.root, "Catalogs/Товары.xml", "1")
        self.commit("Начало")
        item = self.ask("object", path="Catalogs/Товары/Forms/Список.xml", exact=True)
        self.assertEqual(item, dict(title="Справочник Товары: форма Список",
                                    paths=["cf/Catalogs/Товары/Forms/Список.xml", "cf/Catalogs/Товары/Forms/Список"]))
        self.assertEqual(self.ask("object", path="Catalogs/Товары/Forms/Список.xml")["title"], "Справочник Товары")
        self.assertEqual(self.ask("object", path="Configuration.xml"), dict(title="Проект Торговля", paths=["cf"]))

    def test_objects_of_a_commit(self):
        write(self.root, "Catalogs/Товары/Ext/ObjectModule.bsl", "1")
        write(self.root, "Roles/Старая.xml", "Права старой роли")
        self.commit("Начало")
        write(self.root, "Catalogs/Товары/Ext/ObjectModule.bsl", "2")
        for name in (".xml", "/Ext/Form.xml", "/Ext/Form/Module.bsl"):
            write(self.root, "Catalogs/Товары/Forms/ФормаЭлемента" + name, name)
        write(self.root, "Subsystems/Продажи/Subsystems/Скидки.xml", "1")
        write(self.root, "CommonModules/Общий.xml", "1")
        write(self.root, "Configuration.xml", "<b/>")
        write(self.root, "Ext/SessionModule.bsl", "1")
        write(self.root, "readme.txt", "1")
        write(self.repo, "docs/план.md", "1")
        write(self.repo, "cfe/Catalogs/Чужой.xml", "1")
        (self.root / "Roles/Старая.xml").unlink()
        details = self.ask("commit", hash=self.commit("Состав\n\nПодробно <b>"))
        self.assertEqual(details["message"], "Состав\n\nПодробно <b>")
        self.assertEqual(details["parents"][0]["subject"], "Начало")
        rows = {(item["group"], item["name"]): item for item in details["objects"]}
        self.assertEqual([(*key, item["status"]) for key, item in rows.items()], [
            ("Конфигурация", "Конфигурация", "M"), ("Подсистемы", "Продажи.Скидки", "A"), ("Общие модули", "Общий", "A"),
            ("Роли", "Старая", "D"), ("Справочники", "Товары", "M")])
        item = rows["Справочники", "Товары"]
        self.assertEqual((item["title"], item["parts"]), ("Справочник", ["модуль объекта", "форма ФормаЭлемента"]))
        self.assertEqual([file["label"] for file in item["files"]], [
            "модуль объекта", "форма ФормаЭлемента: описание", "форма ФормаЭлемента: макет", "форма ФормаЭлемента: модуль"])
        self.assertEqual(rows["Конфигурация", "Конфигурация"]["parts"], ["свойства и состав", "модуль сеанса"])
        paths = lambda key: [details["files"][index]["path"] for index in details[key]]
        self.assertEqual(paths("other"), ["cf/readme.txt"])
        self.assertEqual(paths("outside"), ["cfe/Catalogs/Чужой.xml", "docs/план.md"])

    def test_external_object(self):
        files = [("M", "epf/Печать.xml", ""), ("M", "epf/Печать/Ext/ObjectModule.bsl", ""), ("A", "epf/Другая.xml", "")]
        result = git_history.composition(files, "epf/", Path("epf/Печать.xml"))
        self.assertEqual([(item["name"], item["parts"]) for item in result["objects"]],
                         [("Печать", ["описание", "модуль объекта"])])
        self.assertEqual(result["outside"], [2])

    def test_merge_is_compared_with_the_chosen_parent(self):
        self.commit("Начало")
        git(self.repo, "checkout", "-qb", "topic")
        write(self.root, "Roles/Ветка.xml", "ветка")
        side = self.commit("Ветка")
        git(self.repo, "checkout", "-q", "main")
        write(self.root, "Roles/Основная.xml", "основная")
        main = self.commit("Основная")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Слияние", "topic")
        merge = git(self.repo, "rev-parse", "HEAD")
        for parent, name in (("", "Ветка"), (main, "Ветка"), (side, "Основная")):
            self.assertEqual([item["name"] for item in self.ask("commit", hash=merge, parent=parent)["objects"]], [name])
        with self.assertRaises(ValueError):
            self.ask("commit", hash=merge, parent=merge)
        self.assertEqual(self.ask("pair", hash=merge, parent=main, old="", path="cf/Roles/Ветка.xml"),
                         dict(left="", right="ветка"))
        write(self.root, "Roles/Картинка.bin", "\0")
        with self.assertRaisesRegex(ValueError, "Двоичный"):
            self.ask("pair", hash=self.commit("Картинка"), parent="", old="", path="cf/Roles/Картинка.bin")

    def test_two_commits_and_the_working_copy(self):
        write(self.root, "Roles/Старая.xml", "1")
        write(self.root, "Roles/Общая.xml", "один\nдва\n")
        # The clock of the first computer is ahead, the parent is older all the same.
        first = self.commit("Первая", day=9)
        (self.root / "Roles/Старая.xml").unlink()
        write(self.root, "Roles/Общая.xml", "один\nтри\n")
        last = self.commit("Вторая", day=2)

        def rows(answer):
            return {file["path"]: file["status"] for file in answer["files"]}

        for sides in ((first, last), (last, first)):
            answer = self.ask("compare", **{"from": sides[0], "to": sides[1]})
            self.assertEqual((answer["parent"], answer["hash"]), (first, last))
        self.assertEqual([side["subject"] for side in answer["compare"]], ["Первая", "Вторая"])
        self.assertEqual([(item["name"], item["status"]) for item in answer["objects"]], [("Общая", "M"), ("Старая", "D")])
        swapped = self.ask("compare", **{"from": last, "to": first, "ordered": True})
        self.assertEqual(rows(swapped), {"cf/Roles/Общая.xml": "M", "cf/Roles/Старая.xml": "A"})
        # Commits of separate branches have only their dates.
        git(self.repo, "checkout", "-q", "-b", "other", first)
        other = self.commit("Другая ветка", day=5)
        self.assertEqual(self.ask("compare", **{"from": other, "to": last})["parent"], last)
        git(self.repo, "checkout", "-q", "main")

        write(self.root, "Roles/Новая.xml", "новая")
        (self.root / "Roles/Общая.xml").write_bytes("один\r\nчетыре\r\n".encode("utf-8-sig"))
        answer = self.ask("compare", **{"from": last, "to": "work"})
        self.assertEqual(rows(answer), {"cf/Roles/Новая.xml": "A", "cf/Roles/Общая.xml": "M"})
        self.assertEqual(answer["compare"][1], None)
        self.assertEqual(rows(self.ask("compare", **{"from": "work", "to": last}))["cf/Roles/Новая.xml"], "D")
        path = "cf/Roles/Общая.xml"
        self.assertEqual(self.ask("pair", parent=last, hash="work", old=path, path=path),
                         dict(left="один\nтри\n", right="один\nчетыре\n"))
        # A file that left only the index has not left the working copy.
        git(self.repo, "rm", "-q", "--cached", "cf/Roles/Общая.xml")
        self.assertEqual(rows(self.ask("compare", **{"from": last, "to": "work"}))[path], "M")
        with self.assertRaises(ValueError):
            self.ask("compare", **{"from": last, "to": last})
        for bad in ("../secret.txt", "/etc/hosts", "C:/secret.txt", ".git/config"):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.ask("pair", parent="", hash="work", old="", path=bad)

    def test_cancelled_request_ends_git(self):
        self.commit("Начало")
        # Git waits for the end of the input, which a helper never sends.
        code = "import time; time.sleep(60)"
        started = []
        popen = subprocess.Popen

        def start(_, **options):
            started.append(popen([sys.executable, "-c", code], **options))
            return started[-1]
        with patch.object(git_workspace.subprocess, "Popen", start), self.assertRaises(git_workspace.Cancelled):
            git_workspace.run(self.repo, ["log"], gone=lambda: True)
        self.assertIsNotNone(started[0].poll())

    def test_reading_takes_no_locks(self):
        self.commit("Начало")
        index = (self.repo / ".git/index").stat().st_mtime_ns
        (self.repo / ".git/index.lock").touch()
        self.assertEqual(self.subjects(), ["Начало"])
        self.ask("commit", hash=self.ask("refs")["head"])
        self.assertEqual((self.repo / ".git/index").stat().st_mtime_ns, index)


@unittest.skipUnless(shutil.which("node"), "The layout runs in Node.js")
class GraphLayout(unittest.TestCase):
    def layout(self, *histories):
        pages = [[[dict(hash=name, parents=parents) for name, parents in page] for page in pages] for pages in histories]
        result = subprocess.run(["node", "-e", LAYOUT, str(IDE / "web/gitGraph.js")], input=json.dumps(pages),
                                capture_output=True, encoding="utf8", check=True)
        return json.loads(result.stdout)

    def check(self, history, rows):
        """Follow every line down from its child: it must end at the parent, and no line may be left over."""
        open_lines = {}  # The column at the lower edge of a row: the parents that its line leads to.
        for (name, parents), row in zip(history, rows, strict=True):
            above = {}
            for edge, middle, _ in row["top"]:
                self.assertNotIn(edge, above, "Two lines share the edge of a row")
                above[edge] = middle
            self.assertEqual(set(above), set(open_lines), name)
            for edge, target in open_lines.items():
                self.assertEqual(above[edge], row["column"] if target == name else edge, name)
            passing = {edge: target for edge, target in open_lines.items() if target != name}
            self.assertNotIn(row["column"], passing, "A line crosses the commit")
            lines = dict(passing)
            joined = [edge for edge, middle, _ in row["bottom"] if middle == row["column"] and edge not in passing]
            shared = [edge for edge, middle, _ in row["bottom"] if middle == row["column"] and edge in passing]
            unique = list(dict.fromkeys(parents))
            known = [parent for parent in unique[1:] if parent in passing.values()]
            self.assertEqual(sorted(passing[edge] for edge in shared), sorted(known), name)
            fresh = [parent for parent in unique if parent not in known]
            self.assertEqual(len(joined), len(fresh), name)
            for edge, parent in zip(joined, fresh, strict=True):
                lines[edge] = parent
            open_lines = lines
        return open_lines

    def test_tricky_histories(self):
        histories = {
            "line": [("c", ["b"]), ("b", ["a"]), ("a", [])],
            "fork": [("c", ["a"]), ("b", ["a"]), ("a", [])],
            "criss-cross": [("m1", ["a1", "b1"]), ("m2", ["b1", "a1"]), ("a1", ["r"]), ("b1", ["r"]), ("r", [])],
            "octopus": [("m", ["a", "b", "c", "d"]), ("d", ["r"]), ("c", ["r"]), ("b", ["r"]), ("a", ["r"]), ("r", [])],
            "roots": [("b2", ["b1"]), ("b1", []), ("m", ["a1", "c1"]), ("c1", []), ("a1", [])],
            "parent twice": [("m", ["a", "a"]), ("a", [])],
            "merge with an ancestor": [("m", ["a", "r"]), ("a", ["r"]), ("r", [])],
        }
        for (name, history), rows in zip(histories.items(), self.layout(*[[h] for h in histories.values()])):
            with self.subTest(name):
                self.assertEqual(self.check(history, rows), {})
        # A straight history stays in one column and keeps its color.
        [rows] = self.layout([histories["line"]])
        self.assertEqual({(row["column"], row["color"]) for row in rows}, {(0, 0)})

    def test_random_histories_do_not_depend_on_pages(self):
        histories, pages = [], []
        for seed in range(60):
            rnd = random.Random(seed)
            size = rnd.randint(2, 120)
            history = [(f"c{i}", [f"c{p}" for p in rnd.sample(range(i + 1, min(size, i + 12)), min(
                rnd.choice((0, 1, 1, 1, 2, 2, 4)), min(size, i + 12) - i - 1))]) for i in range(size)]
            cut = sorted(rnd.sample(range(size + 1), 2))
            histories.append([history])
            pages.append([history[:cut[0]], history[cut[0]:cut[1]], history[cut[1]:]])
        whole = self.layout(*histories)
        self.assertEqual(self.layout(*pages), whole)
        for [history], rows in zip(histories, whole):
            self.assertEqual(self.check(history, rows), {})

    def test_line_to_a_parent_on_the_next_page(self):
        history = [("m", ["a", "b"]), ("a", ["r"])]
        [rows] = self.layout([history])
        self.assertEqual(self.check(history, rows), {0: "r", 1: "b"})


if __name__ == "__main__":
    unittest.main()
