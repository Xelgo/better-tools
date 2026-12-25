"""Restoring objects, their parts and files from a commit: only the working copy changes, and all or nothing."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "ZCode/packages/desktop/one-c"))
from check_forms import descriptor, write
from clean_dump import CATALOG, DOCUMENT, FORM, dump
import git_restore
import metadata_merge
from metadata import Dump, xml
from projects import Workspace

COMMON = "CommonModules/ОбщегоНазначения"
FORM_PATH = f"Documents/{DOCUMENT}/Forms/{FORM}"


class Restore(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        area = self.base / "workspace"
        area.mkdir()
        self.repo = self.base / "repo"
        self.root = dump(self.repo / "src")
        self.workspace = Workspace(Dump(area), self.base / "profile/workspaces/test.json")
        self.addCleanup(self.workspace.close)
        self.project = self.attach(self.root)
        self.git("init", "-q")
        self.git("config", "core.autocrlf", "false")
        self.first = self.commit()

    def attach(self, path, kind="configuration"):
        self.workspace.change(dict(op="project", revision=self.workspace.state["revision"], kind=kind, path=str(path)))
        return self.workspace.state["projects"][-1]["id"]

    def git(self, *args, data=None):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=A", "-c", "user.email=a@example.org", *args],
                              input=data, check=True, capture_output=True).stdout.decode().strip()

    def commit(self, add=True):
        if add:
            self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "Правка")
        return self.git("rev-parse", "HEAD")

    def plan(self, path, scope="object", commit=None):
        body = dict(project=self.project, hash=commit or self.first, path=path, scope=scope)
        return git_restore.plan(self.workspace, dict(body), None), body

    def restore(self, path, scope="object", commit=None):
        plan, body = self.plan(path, scope, commit)
        return git_restore.execute(self.workspace, dict(body, op="restoreCommit", digest=plan["digest"], confirm=True))["token"]

    def undo(self, token):
        return git_restore.execute(self.workspace, dict(op="undoRestore", project=self.project, token=token, confirm=True))

    def snapshot(self):
        return {path.relative_to(self.repo).as_posix(): path.read_bytes() if path.is_file() else None
                for path in self.repo.rglob("*") if ".git" not in path.parts}

    def refused(self, text, *args, **options):
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, text):
            self.restore(*args, **options)
        self.assertEqual(self.snapshot(), before)

    def drop(self, path, owner, tag):
        """Remove the object with its line in the composition."""
        for file in [self.root / (path + ".xml"), *(self.root / path).rglob("*")]:
            if file.is_file():
                file.unlink()
        for folder in sorted((self.root / path).rglob("*"), reverse=True):
            folder.rmdir()
        if (self.root / path).is_dir():
            (self.root / path).rmdir()
        text = (self.root / owner).read_text("utf-8-sig")
        self.assertIn(tag, text)
        write(self.root, owner, text.replace(tag, "", 1))

    def names(self, owner="Configuration.xml"):
        return [(item.tag, item.text) for item in xml((self.root / owner).read_bytes())[0].find("ChildObjects")
                if item.text and not len(item)]

    def protect(self, *uids):
        uids = [xml((self.root / "Configuration.xml").read_bytes())[0].get("uuid"), *uids]
        rows = "".join(f"{int(not i)},0,{uid},{uid}," for i, uid in enumerate(uids))
        write(self.root, "Ext/ParentConfigurations.bin",
              f'{{6,0,1,{uids[0]},0,{uids[0]},"1.0","Vendor","Пример",{len(uids)},{rows}0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}')

    def test_object_and_undo(self):
        original = self.snapshot()
        write(self.root, COMMON + "/Ext/Module.bsl", "// Правка")
        write(self.root, COMMON + "/Ext/Help.xml", "<Help/>")
        write(self.root, f"Catalogs/{CATALOG}/Ext/ManagerModule.bsl", "// Чужая правка")
        self.git("add", "-A")
        index, before = self.git("ls-files", "-s"), self.snapshot()
        plan, _ = self.plan(COMMON + ".xml")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(plan["title"], "Общий модуль ОбщегоНазначения")
        self.assertEqual({file["path"].rpartition("/")[2]: file["status"] for file in plan["files"]},
                         {"Module.bsl": "M", "Help.xml": "D"})
        token = self.restore(COMMON + ".xml")
        other = f"src/Catalogs/{CATALOG}/Ext/ManagerModule.bsl"
        self.assertEqual(self.snapshot(), dict(original, **{other: before[other]}))
        self.assertEqual((self.git("ls-files", "-s"), self.git("rev-parse", "HEAD")), (index, self.first))
        self.undo(token)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.root / ".metadata").exists())

    def test_deleted_object_returns_to_its_place(self):
        names = self.names()
        self.drop(COMMON, "Configuration.xml", "<CommonModule>ОбщегоНазначения</CommonModule>")
        before = self.snapshot()
        plan, _ = self.plan(COMMON + ".xml")
        self.assertEqual([file["path"] for file in plan["files"] if file["link"]], ["src/Configuration.xml"])
        token = self.restore(COMMON + ".xml")
        self.assertEqual(self.names(), names)
        self.assertTrue((self.root / COMMON / "Ext/Module.bsl").is_file())
        self.undo(token)
        self.assertEqual(self.snapshot(), before)

    def test_deleted_form_returns_to_its_owner(self):
        owner = f"Documents/{DOCUMENT}.xml"
        self.refused("не отличается", FORM_PATH + "/Ext/Form.xml", "part")
        self.drop(FORM_PATH, owner, f"<Form>{FORM}</Form>")
        self.refused("Восстановите объект целиком", FORM_PATH + "/Ext/Form.xml", "file")
        write(self.root, f"Documents/{DOCUMENT}/Ext/ObjectModule.bsl", "// Остаётся")
        self.restore(FORM_PATH + "/Ext/Form.xml", "part")
        self.assertIn(("Form", FORM), self.names(owner))
        self.assertTrue((self.root / FORM_PATH / "Ext/Form.xml").is_file())
        self.assertIn("Остаётся", (self.root / f"Documents/{DOCUMENT}/Ext/ObjectModule.bsl").read_text("utf-8-sig"))

    def test_error_in_the_middle(self):
        self.drop(COMMON, "Configuration.xml", "<CommonModule>ОбщегоНазначения</CommonModule>")
        before = self.snapshot()
        real, count = metadata_merge.atomic_write, []

        def fail(path, content):
            if path.is_relative_to(self.root):
                count.append(path)
                if len(count) == 3:
                    raise OSError("Диск заполнен")
            real(path, content)

        with patch.object(metadata_merge, "atomic_write", fail), self.assertRaisesRegex(OSError, "Диск"):
            self.restore(COMMON + ".xml")
        self.assertEqual(len(count), 3)
        self.assertEqual(self.snapshot(), before)

    def test_changes_after_the_question(self):
        module = COMMON + "/Ext/Module.bsl"
        write(self.root, module, "// Правка")
        plan, body = self.plan(module, "file")
        body.update(op="restoreCommit", digest=plan["digest"], confirm=True)
        with self.assertRaisesRegex(ValueError, "Подтвердите"):
            git_restore.execute(self.workspace, dict(body, confirm=False))
        write(self.root, module, "// Ещё правка")
        with self.assertRaisesRegex(ValueError, "изменились"):
            git_restore.execute(self.workspace, body)
        token = self.restore(module, "file")
        write(self.root, module, "// Новая работа")
        with self.assertRaisesRegex(ValueError, "изменились"):
            self.undo(token)
        self.assertEqual((self.root / module).read_text("utf-8-sig"), "// Новая работа")
        for bad in ("../" + token, "0" * 32):
            with self.assertRaises((ValueError, OSError)):
                self.undo(bad)

    def test_support(self):
        path = f"Catalogs/{CATALOG}.xml"
        file = self.root / path
        original = file.read_text("utf-8-sig")
        catalog = xml(file.read_bytes())[0]
        self.assertTrue(catalog.find("ChildObjects/Attribute").get("uuid"))
        write(self.root, f"Catalogs/{CATALOG}/Ext/ManagerModule.bsl", "// Правка")
        self.protect(catalog.get("uuid"))
        self.refused("на замке", path)
        self.refused("на замке", f"Catalogs/{CATALOG}/Ext/ManagerModule.bsl", "file")
        self.drop(f"Catalogs/{CATALOG}", "Configuration.xml", f"<Catalog>{CATALOG}</Catalog>")
        self.refused("на замке", path)
        # The object may be changed, one of its attributes may not.
        self.git("checkout", "-q", "--", ".")
        self.protect(catalog.find("ChildObjects/Attribute").get("uuid"))
        write(self.root, path, original.replace("ЗагружаетсяИзИнтернета", "Другое"))
        self.refused("на замке", path)
        write(self.root, path, original.replace("<Comment/>", "<Comment>Правка</Comment>", 1))
        self.restore(path)
        self.assertEqual(file.read_text("utf-8-sig"), original)

    def test_another_object_or_name(self):
        path = "CommonModules/ОбщегоНазначения.xml"
        original = (self.root / path).read_bytes()
        write(self.root, path, descriptor("CommonModule", "ОбщегоНазначения"))
        self.refused("другой объект", path)
        self.drop(COMMON, "Configuration.xml", "<CommonModule>ОбщегоНазначения</CommonModule>")
        (self.root / "CommonModules/Новое.xml").write_bytes(original.replace("ОбщегоНазначения".encode(), "Новое".encode()))
        self.refused('называется "Новое"', path)
        self.refused("Конфигурация целиком", "Configuration.xml")
        self.refused("только файлы объектов", "readme.txt", "file")

    def test_line_endings_and_bom_of_a_checkout(self):
        module = COMMON + "/Ext/Module.bsl"
        (self.root / module).write_bytes("// один\n// два\n".encode("utf-8-sig"))
        (self.repo / ".gitattributes").write_bytes(b"*.bsl text eol=crlf\n")
        commit = self.commit()
        write(self.root, module, "// Правка")
        self.restore(module, "file", commit)
        self.assertEqual((self.root / module).read_bytes(), "// один\r\n// два\r\n".encode("utf-8-sig"))

    def test_dangerous_paths_from_git(self):
        folder = "src/" + COMMON
        blob = self.git("hash-object", "-w", "--stdin", data=b"// text")
        self.git("config", "core.ignorecase", "false")
        self.git("config", "core.protectNTFS", "false")
        write(self.root, COMMON + "/Ext/Module.bsl", "// Правка")
        for mode, name, text in (
                ("120000", "Ext/Link.bsl", "ссылка"), ("100644", "Ext/module.bsl", "регистром"),
                ("100644", "ext/Help.xml", "регистром"), ("100644", "Ext/C:evil.bsl", "нельзя записать"),
                ("100644", "Ext/a\\b.bsl", "нельзя записать"), ("100644", "Ext/Точка./x.bsl", "нельзя записать")):
            with self.subTest(name):
                self.git("reset", "-q", self.first)
                self.git("update-index", "--add", "--cacheinfo", f"{mode},{blob},{folder}/{name}")
                self.refused(text, COMMON + ".xml", commit=self.commit(add=False))
        self.git("reset", "-q", self.first)
        for path in ("../secret.xml", "/etc/hosts", "Catalogs/../../x.xml"):
            with self.subTest(path):
                self.refused("путь", path, "file")

    def test_link_on_the_disk(self):
        outside = self.base / "outside"
        (self.root / COMMON).rename(outside)
        try:
            (self.root / COMMON).symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("The system does not allow links")
        write(outside, "Ext/Module.bsl", "// Правка")
        with self.assertRaisesRegex(ValueError, "ссыл"):
            self.restore(COMMON + ".xml")
        self.assertEqual((outside / "Ext/Module.bsl").read_text("utf-8-sig"), "// Правка")

    def test_external_processor(self):
        root = self.repo / "external"
        write(root, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен", "<Form>Форма</Form>"))
        write(root, "Обмен/Forms/Форма.xml", descriptor("Form", "Форма"))
        write(root, "Обмен/Ext/ObjectModule.bsl", "// Начало")
        write(root, "Другая.xml", descriptor("ExternalDataProcessor", "Другая"))
        commit = self.commit()
        self.project = self.attach(root / "Обмен.xml", "external")
        write(root, "Обмен/Ext/ObjectModule.bsl", "// Правка")
        before = self.snapshot()
        token = self.restore("Обмен.xml", commit=commit)
        self.assertEqual((root / "Обмен/Ext/ObjectModule.bsl").read_text("utf-8-sig"), "// Начало")
        self.undo(token)
        self.assertEqual(self.snapshot(), before)
        self.refused("только файлы объектов", "Другая.xml", commit=commit)


if __name__ == "__main__":
    unittest.main()
