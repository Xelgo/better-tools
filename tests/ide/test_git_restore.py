"""Restoring objects, modules, forms and templates from a commit: only the working copy changes, and all or nothing."""

import errno
import json
import os
from pathlib import Path
import shutil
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
import language
import project_writes
from metadata import Dump, xml
from projects import Workspace
from storage import project_data, project_lock, workspace_scope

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

    def attach(self, path, kind="configuration", **options):
        self.workspace.change(dict(op="project", revision=self.workspace.state["revision"], kind=kind, path=str(path), **options))
        return self.workspace.state["projects"][-1]["id"]

    def git(self, *args, data=None):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=A", "-c", "user.email=a@example.org", *args],
                              input=data, check=True, capture_output=True).stdout.decode().strip()

    def commit(self, add=True):
        if add:
            self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "Правка")
        return self.git("rev-parse", "HEAD")

    def plan(self, path, commit=None):
        body = dict(op="restorePlan", project=self.project, hash=commit or self.first, path=path)
        return git_restore.plan(self.workspace, dict(body), None), body

    def pair(self, path, name):
        plan, body = self.plan(path)
        return git_restore.plan(self.workspace, dict(body, op="restorePair", digest=plan["digest"], name=name), None)

    def restore(self, path, commit=None):
        plan, body = self.plan(path, commit)
        return git_restore.execute(self.workspace, dict(body, op="restoreCommit", digest=plan["digest"], confirm=True))["token"]

    def undo(self, token):
        return git_restore.execute(self.workspace, dict(op="undoRestore", project=self.project, token=token, confirm=True))

    def snapshot(self):
        return {path.relative_to(self.repo).as_posix(): path.read_bytes() if path.is_file() else None
                for path in self.repo.rglob("*") if ".git" not in path.parts}

    def refused(self, text, *args, **options):
        """The reason, and nothing is written."""
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, text):
            self.restore(*args, **options)
        self.assertEqual(self.snapshot(), before)

    def refused_undo(self, text, token):
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, text):
            self.undo(token)
        self.assertEqual(self.snapshot(), before)

    def edit(self, rel, old, new):
        text = (self.root / rel).read_text("utf-8-sig")
        self.assertIn(old, text)
        write(self.root, rel, text.replace(old, new, 1))

    def mixed(self):
        """The restoring replaces, adds and deletes files."""
        write(self.root, COMMON + "/Ext/Note.txt", "Заметка")
        commit = self.commit()
        (self.root / COMMON / "Ext/Note.txt").unlink()
        write(self.root, COMMON + "/Ext/Module.bsl", "// Правка")
        write(self.root, COMMON + "/Ext/Help.xml", "<Help/>")
        self.edit(COMMON + ".xml", "<Comment/>", "<Comment>Правка</Comment>")
        return commit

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
        self.assertEqual([file["path"] for file in plan["files"] if "в составе" in file["label"]], ["src/Configuration.xml"])
        token = self.restore(COMMON + ".xml")
        self.assertEqual(self.names(), names)
        self.assertTrue((self.root / COMMON / "Ext/Module.bsl").is_file())
        self.undo(token)
        self.assertEqual(self.snapshot(), before)

    def test_deleted_form_returns_to_its_owner(self):
        owner = f"Documents/{DOCUMENT}.xml"
        self.refused("не отличается", FORM_PATH + "/Ext/Form.xml")
        self.drop(FORM_PATH, owner, f"<Form>{FORM}</Form>")
        self.refused("восстановите объект целиком", FORM_PATH + "/Ext/Form/Module.bsl")
        write(self.root, f"Documents/{DOCUMENT}/Ext/ObjectModule.bsl", "// Остаётся")
        self.restore(FORM_PATH + "/Ext/Form.xml")
        self.assertIn(("Form", FORM), self.names(owner))
        self.assertTrue((self.root / FORM_PATH / "Ext/Form.xml").is_file())
        self.assertIn("Остаётся", (self.root / f"Documents/{DOCUMENT}/Ext/ObjectModule.bsl").read_text("utf-8-sig"))

    def test_lookup_only_among_siblings_and_never_for_pair(self):
        path = FORM_PATH + ".xml"
        text = (self.root / path).read_text("utf-8-sig")
        uid = xml(text.encode())[0].get("uuid")
        self.drop(FORM_PATH, f"Documents/{DOCUMENT}.xml", f"<Form>{FORM}</Form>")
        write(self.root, "Documents/Другой/Forms/Другая.xml", text)
        folder = f"Documents/{DOCUMENT}/Forms/"
        write(self.root, folder + "НеГотова.xml", "<unfinished")
        plan, body = self.plan(path)
        write(self.root, folder + "Другая.xml", text.replace(uid, uid.upper()))
        with patch.object(git_restore, "check_unique") as search:
            pair = git_restore.plan(self.workspace, dict(body, op="restorePair", digest=plan["digest"], name=path), None)
            search.assert_not_called()
        self.assertIn(uid, pair["right"])
        with self.assertRaisesRegex(ValueError, 'называется "Другая"'):
            git_restore.execute(self.workspace, dict(body, op="restoreCommit", digest=plan["digest"], confirm=True))
        self.assertFalse((self.root / path).exists())

    def test_save_without_file_locks(self):
        import app
        rel = COMMON + "/Ext/Module.bsl"
        dump = Dump(self.root)
        path = self.root / rel
        lock = "msvcrt.locking" if os.name == "nt" else "fcntl.flock"
        errors = [OSError(code, "no locks") for code in (errno.ENOLCK, errno.ENOTSUP)]
        if os.name == "nt":
            errors.extend(OSError(0, "no locks", None, code) for code in (36, 50))
        for index, error in enumerate(errors):
            text = f"// Правка {index}"
            with self.subTest(error=error), workspace_scope(self.workspace), patch(lock, side_effect=error) as refused, \
                    project_lock(self.root):
                app.save(dump, dict(path=rel, revision=app.revision(path.read_bytes()), text=text))
                refused.assert_called_once()
            self.assertEqual(path.read_text("utf-8-sig"), text)

    def test_changes_after_the_question(self):
        module = COMMON + "/Ext/Module.bsl"
        write(self.root, module, "// Правка")
        plan, body = self.plan(module)
        body.update(op="restoreCommit", digest=plan["digest"], confirm=True)
        with self.assertRaisesRegex(ValueError, "Подтвердите"):
            git_restore.execute(self.workspace, dict(body, confirm=False))
        write(self.root, module, "// Ещё правка")
        with self.assertRaisesRegex(ValueError, "изменились"):
            git_restore.execute(self.workspace, body)
        token = self.restore(module)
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
        self.refused("на замке", f"Catalogs/{CATALOG}/Ext/ManagerModule.bsl")
        self.drop(f"Catalogs/{CATALOG}", "Configuration.xml", f"<Catalog>{CATALOG}</Catalog>")
        self.refused("на замке", path)
        # The object may be changed, one of its attributes may not.
        self.git("checkout", "-q", "--", ".")
        self.protect(catalog.find("ChildObjects/Attribute").get("uuid"))
        write(self.root, path, original.replace("ЗагружаетсяИзИнтернета", "Другое"))
        self.refused("на замке", path)
        write(self.root, path, original.replace("<Comment/>", "<Comment>Правка</Comment>", 1))
        self.refused("на замке", path)
        # Its open modules have nothing to do with the closed attribute.
        write(self.root, f"Catalogs/{CATALOG}/Ext/ManagerModule.bsl", "// Правка")
        token = self.restore(f"Catalogs/{CATALOG}/Ext/ManagerModule.bsl")
        self.protect(catalog.get("uuid"))
        self.refused_undo("на замке", token)
        write(self.root, "Ext/ParentConfigurations.bin", "повреждён")
        self.refused_undo("прочитать правила поддержки", token)
        self.refused("прочитать правила поддержки", path)

    def test_another_object_or_name(self):
        path = COMMON + ".xml"
        original = (self.root / path).read_bytes()
        write(self.root, path, descriptor("CommonModule", "ОбщегоНазначения"))
        self.refused("создали заново", path)
        write(self.root, COMMON + "/Ext/Module.bsl", "// Правка")
        self.refused("другой объект", COMMON + "/Ext/Module.bsl")
        self.drop(COMMON, "Configuration.xml", "<CommonModule>ОбщегоНазначения</CommonModule>")
        # The identifier may stand far from the beginning and in other quotes.
        text = original.decode("utf-8-sig").replace("ОбщегоНазначения", "Новое")
        uid = xml(original)[0].get("uuid")
        text = "<!--" + " " * 5000 + "-->" + text.replace(f'uuid="{uid}"', f"uuid='{uid}'")
        write(self.root, "CommonModules/Новое.xml", text)
        self.refused('называется "Новое"', path)
        for other in ("Configuration.xml", "readme.txt", "Ext/Help.xml", COMMON + "/Ext/Help.xml"):
            self.refused("объект целиком, модуль", other)

    def test_line_endings_and_bom_of_a_checkout(self):
        module = COMMON + "/Ext/Module.bsl"
        (self.root / module).write_bytes("// один\n// два\n".encode("utf-8-sig"))
        (self.repo / ".gitattributes").write_bytes(b"*.bsl text eol=crlf\n")
        commit = self.commit()
        write(self.root, module, "// Правка")
        self.restore(module, commit)
        self.assertEqual((self.root / module).read_bytes(), "// один\r\n// два\r\n".encode("utf-8-sig"))

    def test_dangerous_paths_from_git(self):
        folder = "src/" + COMMON
        blob = self.git("hash-object", "-w", "--stdin", data=b"// text")
        self.git("config", "core.ignorecase", "false")
        self.git("config", "core.protectNTFS", "false")
        self.git("config", "core.precomposeUnicode", "false")
        write(self.root, COMMON + "/Ext/Module.bsl", "// Правка")
        for mode, name, text in (
                ("120000", "Ext/Link.bsl", "ссылка"), ("100644", "Ext/module.bsl", "регистром"),
                ("100644", "ext/Help.xml", "регистром"), ("100644", "Ext/C:evil.bsl", "нельзя записать"),
                ("100644", "Ext/a\\b.bsl", "нельзя записать"), ("100644", "Ext/Точка./x.bsl", "нельзя записать"),
                ("100644", "Ext/COM1.bsl", "нельзя записать"), ("100644", "Ext/nul/x.bsl", "нельзя записать"),
                ("100644", "Ext/и\u0306.bsl", "регистром")):
            with self.subTest(name):
                self.git("reset", "-q", self.first)
                if "\u0306" in name:
                    self.git("update-index", "--add", "--cacheinfo", f"{mode},{blob},{folder}/Ext/й.bsl")
                self.git("update-index", "--add", "--cacheinfo", f"{mode},{blob},{folder}/{name}")
                self.refused(text, COMMON + ".xml", commit=self.commit(add=False))
        self.git("reset", "-q", self.first)
        for path in ("../secret.xml", "/etc/hosts", "Catalogs/../../x.xml"):
            with self.subTest(path):
                self.refused("путь", path)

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
        write(root, "Обмен.xml", descriptor("ExternalDataProcessor", "Обмен"))
        write(root, "Обмен/Ext/ObjectModule.bsl", "// Начало")
        commit = self.commit()
        self.project = self.attach(root / "Обмен.xml", "external")
        write(root, "Обмен/Ext/ObjectModule.bsl", "// Правка")
        self.refused("средствами Git", "Обмен.xml", commit=commit)

    def test_another_repository_or_project_inside(self):
        folder = self.root / COMMON / "Ext"
        write(self.root, COMMON + "/Ext/Module.bsl", "// Правка")
        write(folder, "lib/.git/config", "[core]")
        self.refused("другой репозиторий", COMMON + ".xml")
        shutil.rmtree(folder / "lib")
        inner = dump(folder / "inner")
        self.refused("другой репозиторий или проект", COMMON + ".xml")
        self.attach(inner)
        self.refused("другой проект рабочей области", COMMON + ".xml")
        # The outer project does not reach into the inner one either.
        commit = self.commit()
        path = f"{COMMON}/Ext/inner/{COMMON}/Ext/Module.bsl"
        write(self.root, path, "// Правка")
        self.refused("", path, commit=commit)

    def test_submodule_in_the_commit(self):
        self.git("update-index", "--add", "--cacheinfo", f"160000,{self.first},src/{COMMON}/Ext/lib")
        write(self.root, COMMON + "/Ext/Module.bsl", "// Правка")
        self.refused("подмодуль", COMMON + ".xml", commit=self.commit(add=False))

    def test_plan_uses_a_private_index(self):
        hook = self.repo / ".git/hooks/post-index-change"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b"#!/bin/sh\n: > .git/seen\n")
        hook.chmod(0o755)
        write(self.root, COMMON + "/Ext/Module.bsl", "// Правка")
        self.plan(COMMON + ".xml")
        self.assertFalse((self.repo / ".git/seen").exists())

    def test_filters_and_pointers(self):
        file = self.root / COMMON / "Ext/Template.bin"
        file.write_bytes(b"version https://git-lfs.github.com/spec/v1\noid sha256:0\nsize 1\n")
        commit = self.commit()
        file.write_bytes(b"\0real")
        self.refused("указатель LFS", COMMON + ".xml", commit=commit)
        file.write_bytes(b"\0text")
        commit = self.commit()
        file.write_bytes(b"\0real")
        self.git("config", "filter.test.smudge", "exit 1")
        (self.repo / ".gitattributes").write_bytes(b"*.bin filter=test\n")
        self.refused("фильтр Git", COMMON + ".xml", commit=commit)
        historical = self.commit()
        (self.repo / ".gitattributes").unlink()
        self.commit()
        file.write_bytes(b"\0changed")
        self.refused("фильтр Git", COMMON + ".xml", commit=historical)
        write(self.root, COMMON + "/Ext/Module.bsl", "// Правка")
        self.restore(COMMON + "/Ext/Module.bsl")

    def test_old_git_uses_the_committed_attributes_in_a_private_index(self):
        path = COMMON + "/Ext/Module.bsl"
        attrs = self.root / COMMON / ".gitattributes"
        attrs.write_bytes(b"*.bsl filter=old\n")
        filtered = self.commit()
        attrs.unlink()
        self.commit()
        write(self.root, path, "// Правка")
        self.git("add", "-A")
        index = (self.repo / ".git/index").read_bytes()
        git = git_restore.History.git

        def old(history, *args, **options):
            if any(arg.startswith("--source=") for arg in args):
                raise ValueError("unknown option")
            if "read-tree" in args and unavailable:
                raise ValueError("read-tree failed")
            return git(history, *args, **options)

        with patch.object(git_restore.History, "git", old):
            unavailable = True
            self.refused("Git до версии 2.40", path)
            unavailable = False
            self.refused("фильтр Git", path, commit=filtered)
            self.restore(path)
        self.assertEqual((self.repo / ".git/index").read_bytes(), index)

    def test_binary_line_endings_are_a_change(self):
        file = self.root / COMMON / "Ext/Template.bin"
        file.write_bytes(b"a\r\nb")
        commit = self.commit()
        file.write_bytes(b"a\nb")
        self.restore(COMMON + ".xml", commit)
        self.assertEqual(file.read_bytes(), b"a\r\nb")

    def test_another_configuration(self):
        write(self.root, COMMON + "/Ext/Module.bsl", "// Правка")
        uid = xml((self.root / "Configuration.xml").read_bytes())[0].get("uuid")
        self.edit("Configuration.xml", uid, "11111111-1111-1111-1111-111111111111")
        self.refused("другая конфигурация", COMMON + ".xml")
        self.refused("другая конфигурация", COMMON + "/Ext/Module.bsl")

    def test_recreated_owner_form_and_attribute(self):
        document = f"Documents/{DOCUMENT}.xml"
        uid = xml((self.root / f"{FORM_PATH}.xml").read_bytes())[0].get("uuid")
        module = FORM_PATH + "/Ext/Form/Module.bsl"
        write(self.root, module, "// Правка")
        self.edit(FORM_PATH + ".xml", uid, "22222222-2222-2222-2222-222222222222")
        self.refused("другой объект", module)
        self.refused("создали заново", FORM_PATH + ".xml")
        self.refused("создали заново", document)
        self.git("checkout", "-q", "--", ".")
        attribute = xml((self.root / document).read_bytes())[0].find("ChildObjects/Attribute").get("uuid")
        self.edit(document, attribute, "33333333-3333-3333-3333-333333333333")
        self.refused("создали заново", document)

    def test_name_with_another_case_in_the_composition(self):
        self.drop(COMMON, "Configuration.xml", "<CommonModule>ОбщегоНазначения</CommonModule>")
        self.edit("Configuration.xml", "<Catalog>", "<CommonModule>ОБЩЕГОНАЗНАЧЕНИЯ</CommonModule><Catalog>")
        self.refused("другим регистром", COMMON + ".xml")

    def test_damaged_content(self):
        for name, raw in (("Module.bsl", "// Текст".encode("cp1251")), ("Help.xml", b"<Help>")):
            with self.subTest(name):
                (self.root / COMMON / "Ext" / name).write_bytes(raw)
                commit = self.commit()
                write(self.root, COMMON + "/Ext/" + name, "<Help/>")
                self.refused("повреждён", COMMON + ".xml", commit=commit)
        self.git("checkout", "-q", self.first, "--", ".")
        write(self.root, COMMON + ".xml", "<MetaDataObject>")
        self.refused("повреждено", COMMON + ".xml")

    def test_form_without_its_picture(self):
        path = FORM_PATH + "/Ext/Form.xml"
        picture = "<ChildItems><Button name=\"Кнопка\"><Picture><xr:Abs xmlns:xr=\"xr\">Picture.png</xr:Abs></Picture></Button>"
        self.edit(path, "<ChildItems>", picture)
        broken = self.commit()
        file = self.root / FORM_PATH / "Ext/Form/Items/Кнопка/Picture.png"
        file.parent.mkdir(parents=True)
        file.write_bytes(b"\0png")
        whole = self.commit()
        self.refused("нет картинки", path, commit=broken)
        file.unlink()
        write(self.root, path, "<Form/>")
        before = self.snapshot()
        self.refused("нет картинки", path, commit=broken)
        token = self.restore(path, commit=whole)
        self.assertEqual(file.read_bytes(), b"\0png")
        self.undo(token)
        self.assertEqual({key: raw for key, raw in self.snapshot().items() if raw is not None},
                         {key: raw for key, raw in before.items() if raw is not None})

    def test_template(self):
        self.edit(f"Catalogs/{CATALOG}.xml", "</ChildObjects></Catalog>", "<Template>Макет</Template></ChildObjects></Catalog>")
        base = f"Catalogs/{CATALOG}/Templates/Макет"
        write(self.root, base + ".xml", descriptor("Template", "Макет"))
        write(self.root, base + "/Ext/Template.txt", "Текст")
        commit = self.commit()
        self.drop(base, f"Catalogs/{CATALOG}.xml", "<Template>Макет</Template>")
        self.assertEqual(self.plan(base + ".xml", commit)[0]["title"], f"Справочник {CATALOG}: макет Макет")
        self.restore(base + "/Ext/Template.txt", commit)
        self.assertEqual((self.root / base / "Ext/Template.txt").read_text("utf-8-sig"), "Текст")
        self.assertIn(("Template", "Макет"), self.names(f"Catalogs/{CATALOG}.xml"))

    def test_missing_references(self):
        module = COMMON + "/Ext/Module.bsl"
        write(self.root, module, "// Правка")
        self.assertEqual(self.plan(module)[0]["missing"], [])
        path = f"Documents/{DOCUMENT}.xml"
        self.drop(f"Documents/{DOCUMENT}", "Configuration.xml", f"<Document>{DOCUMENT}</Document>")
        # Its own form comes back together with it, the document it is based on never was here.
        original = self.plan(path)[0]
        self.assertEqual(original["missing"], ["Документ РеализацияТоваровУслуг"])
        with language.using("en"):
            translated = self.plan(path)[0]
        self.assertEqual(translated["missing"], ["Document РеализацияТоваровУслуг"])
        self.assertEqual(translated["digest"], original["digest"])
        self.git("checkout", "-q", "--", ".")
        self.edit(path, "xs:string", f"cfg:CatalogRef.{CATALOG}")
        commit = self.commit()
        self.drop(f"Documents/{DOCUMENT}", "Configuration.xml", f"<Document>{DOCUMENT}</Document>")
        self.edit("Configuration.xml", f"<Catalog>{CATALOG}</Catalog>", "")
        self.assertIn("Справочник " + CATALOG, self.plan(path, commit)[0]["missing"])
        self.edit("Configuration.xml", "<ChildObjects>", f"<ChildObjects><Catalog>{CATALOG}</Catalog>")
        self.drop(f"Catalogs/{CATALOG}", "Configuration.xml", f"<Catalog>{CATALOG}</Catalog>")
        self.assertEqual(self.plan(path, commit)[0]["missing"], ["Документ РеализацияТоваровУслуг", "Справочник " + CATALOG])

    def test_adopted_object(self):
        main, extension = self.project, self.repo / "ext"
        catalog = xml((self.root / f"Catalogs/{CATALOG}.xml").read_bytes())[0].get("uuid")
        write(extension, "Configuration.xml", descriptor("Configuration", "Доп", f"<Catalog>{CATALOG}</Catalog>",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose><NamePrefix>Доп_</NamePrefix>"))
        path = f"Catalogs/{CATALOG}.xml"
        write(extension, path, descriptor("Catalog", CATALOG, "", "<ObjectBelonging>Adopted</ObjectBelonging>"
              f"<ExtendedConfigurationObject>{catalog}</ExtendedConfigurationObject>"))
        write(extension, f"Catalogs/{CATALOG}/Ext/ObjectModule.bsl", "// Начало")
        commit = self.commit()
        self.project = self.attach(extension, "extension", owner=main)
        source, self.root = self.root, extension
        self.drop(f"Catalogs/{CATALOG}", "Configuration.xml", f"<Catalog>{CATALOG}</Catalog>")
        token = self.restore(path, commit)
        module = f"Catalogs/{CATALOG}/Ext/ObjectModule.bsl"
        original = (source / path).read_bytes()
        current = (extension / module).read_bytes()
        write(extension, module, "// Изменение")
        write(source, path, descriptor("Catalog", CATALOG))
        self.refused("основной конфигурации", module, commit=commit)
        (source / path).write_bytes(original)
        (extension / module).write_bytes(current)
        self.refused_undo("изменились", token)
        self.drop(f"Catalogs/{CATALOG}", "Configuration.xml", f"<Catalog>{CATALOG}</Catalog>")
        token = self.restore(path, commit)
        self.undo(token)
        write(source, path, descriptor("Catalog", CATALOG))
        self.refused("основной конфигурации", path, commit=commit)

    def test_new_command_under_support(self):
        path = f"Catalogs/{CATALOG}.xml"
        uid = "44444444-4444-4444-4444-444444444444"
        self.edit(path, "</ChildObjects></Catalog>", f'<Command uuid="{uid}"><Properties><Name>Печать</Name></Properties></Command>'
                                                     "</ChildObjects></Catalog>")
        module = f"Catalogs/{CATALOG}/Commands/Печать/Ext/CommandModule.bsl"
        write(self.root, module, "// Команда")
        commit = self.commit()
        self.git("checkout", "-q", self.first, "--", "src/" + path)
        shutil.rmtree((self.root / module).parents[2])
        self.protect("55555555-5555-5555-5555-555555555555")
        self.refused("Команды этого модуля", module, commit=commit)
        self.restore(path, commit)
        self.assertEqual((self.root / module).read_text("utf-8-sig"), "// Команда")
        self.git("checkout", "-q", self.first, "--", "src/" + path)
        shutil.rmtree((self.root / module).parents[2])
        self.protect(uid)
        self.refused("на замке", path, commit=commit)

    def test_read_only_file_and_mode(self):
        module = self.root / COMMON / "Ext/Module.bsl"
        write(self.root, COMMON + "/Ext/Module.bsl", "// Правка")
        module.chmod(0o444)
        self.addCleanup(module.chmod, 0o644)
        if os.access(module, os.W_OK):
            self.skipTest("The administrator may write any file")
        self.refused("только для чтения", COMMON + ".xml")
        if os.name != "nt":
            module.chmod(0o755)
            self.restore(COMMON + ".xml")
            self.assertEqual(module.stat().st_mode & 0o777, 0o755)

    def test_size(self):
        write(self.root, COMMON + "/Ext/Module.bsl", "// Правка")
        with patch.object(git_restore, "SIZE", 10):
            self.refused("слишком большой", COMMON + ".xml")
        module = COMMON + "/Ext/Module.bsl"
        with patch.object(git_restore, "SIZE", 4096):
            write(self.root, module, "x" * 5000)
            self.refused("слишком большой", module)
            write(self.root, module, "// Правка")
            write(self.root, COMMON + ".xml", "x" * 5000)
            self.refused("слишком большой", module)
        if hasattr(os, "mkfifo"):
            (self.root / module).unlink()
            os.mkfifo(self.root / module)
            with self.assertRaisesRegex(ValueError, "обычный файл"):
                self.plan(module)

    def test_comparison_shows_what_is_written(self):
        self.assertIn("BOM", git_restore.sides("test", b"", b"\xef\xbb\xbf")["note"])
        module = COMMON + "/Ext/Module.bsl"
        file = self.root / module
        raw = file.read_bytes()
        file.write_bytes(raw.removeprefix(b"\xef\xbb\xbf") if raw.startswith(b"\xef") else b"\xef\xbb\xbf" + raw)
        answer = self.pair(module, module)
        self.assertEqual((answer["left"], answer["note"]),
                         (answer["right"], "Меняется только отметка UTF-8 (BOM) в начале файла."))
        self.drop(COMMON, "Configuration.xml", "<CommonModule>ОбщегоНазначения</CommonModule>")
        # The former neighbour has gone as well: the comparison shows the real place of the line.
        self.edit("Configuration.xml", "<CommonModule>ЗаполнениеДокументов</CommonModule>", "")
        answer = self.pair(COMMON + ".xml", "Configuration.xml")
        self.assertNotIn("ОбщегоНазначения", answer["left"])
        self.assertIn("ОбщегоНазначения", answer["right"])
        self.restore(COMMON + ".xml")
        self.assertEqual((self.root / "Configuration.xml").read_text("utf-8-sig").replace("\r", ""), answer["right"].replace("\r", ""))

    def test_undo_keeps_a_module_made_later(self):
        module = self.root / FORM_PATH / "Ext/Form/Module.bsl"
        module.unlink()
        commit = self.commit()
        self.drop(FORM_PATH, f"Documents/{DOCUMENT}.xml", f"<Form>{FORM}</Form>")
        token = self.restore(FORM_PATH + ".xml", commit)
        write(self.root, FORM_PATH + "/Ext/Form/Module.bsl", "// Новая работа")
        self.refused_undo("Остались файлы", token)
        module.unlink()
        self.undo(token)
        self.assertFalse((self.root / f"{FORM_PATH}.xml").exists())
        self.refused_undo("уже отменено|изменились", token)

    def test_unchanged_member_edited_before_undo(self):
        write(self.root, FORM_PATH + "/Ext/Form/Module.bsl", "// Правка")
        token = self.restore(FORM_PATH + ".xml")
        write(self.root, FORM_PATH + "/Ext/Form.xml", "<Form/>")
        self.refused_undo("изменились", token)

    def test_full_disk_at_every_step(self):
        commit = self.mixed()
        before = self.snapshot()
        real = Path.open
        for lasting in (False, True):
            for step in range(1, 100):
                plan, body = self.plan(COMMON + ".xml", commit)
                count = []

                def full(path, mode="r", *args, **options):
                    if "r" not in mode:
                        count.append(path)
                        if len(count) == step or lasting and len(count) > step:
                            raise OSError(errno.ENOSPC, "Диск заполнен")
                    return real(path, mode, *args, **options)

                with self.subTest(step=step, lasting=lasting), patch.object(Path, "open", full):
                    try:
                        git_restore.execute(self.workspace, dict(body, op="restoreCommit", digest=plan["digest"], confirm=True))
                    except (OSError, ValueError) as error:
                        self.assertIn("Диск заполнен", str(error))
                    else:
                        break
                rows = project_writes.unfinished(self.workspace)
                if self.snapshot() != before:
                    # Only a disk that stays full keeps the copies from returning, and nobody forgets about them.
                    self.assertTrue(lasting)
                    self.assertEqual([row["title"] for row in rows], ["Общий модуль ОбщегоНазначения"])
                    self.finish(rows[0])
                else:
                    self.assertEqual(rows, [])
                self.assertEqual(self.snapshot(), before)
            else:
                self.fail("The restoring never succeeds")
            self.assertGreater(step, 5)
            shutil.rmtree(self.root / COMMON)
            self.git("checkout", "-q", "--", ".")
            (self.root / COMMON / "Ext/Note.txt").unlink()
            for path, raw in before.items():
                if raw is not None:
                    (self.repo / path).write_bytes(raw)
            self.assertEqual(self.snapshot(), before)

    def finish(self, row, **options):
        return project_writes.finish(self.workspace, dict(project=row["project"], token=row["token"], **options))

    def test_crash_in_the_middle(self):
        commit = self.mixed()
        before = self.snapshot()
        module = self.root / COMMON / "Ext/Module.bsl"
        for keep in (False, True):
            real, count = project_writes.put, []

            def crash(*args, **options):
                count.append(args)
                if len(count) == 4:
                    raise KeyboardInterrupt
                real(*args, **options)

            with patch.object(project_writes, "put", crash), self.assertRaises(KeyboardInterrupt):
                self.restore(COMMON + ".xml", commit)
            after = self.snapshot()
            self.assertNotEqual(after, before)
            [row] = project_writes.unfinished(self.workspace)
            self.assertEqual((row["done"], row["total"]), (3, 4))
            if keep:
                self.finish(row, keep=True)
                self.assertEqual(self.snapshot(), after)
            else:
                # Even the other files must remain untouched.
                write(self.root, COMMON + "/Ext/Module.bsl", "// Новая работа")
                changed = self.snapshot()
                with self.assertRaisesRegex(ValueError, "изменились"):
                    self.finish(row)
                self.assertEqual(self.snapshot(), changed)
                self.assertEqual(project_writes.unfinished(self.workspace)[0]["total"], 0)
                self.assertEqual(module.read_text("utf-8-sig"), "// Новая работа")
                self.finish(row, keep=True)
                for name, raw in before.items():
                    if raw is not None:
                        (self.repo / name).write_bytes(raw)
                self.assertEqual(self.snapshot(), before)
            self.assertEqual(project_writes.unfinished(self.workspace), [])

    def test_damaged_list_of_a_crash(self):
        folder = project_data(self.root, self.workspace) / "merge" / ("0" * 32)
        folder.mkdir(parents=True)
        (folder / project_writes.JOURNAL).write_bytes(b"")
        [row] = project_writes.unfinished(self.workspace)
        self.assertEqual((row["total"], row["folder"]), (0, str(folder)))
        self.finish(row, keep=True)
        self.assertEqual(project_writes.unfinished(self.workspace), [])

    def test_single_module_and_undo_check_the_ancestors(self):
        module = COMMON + "/Ext/Module.bsl"
        write(self.root, module, "// Правка")
        token = self.restore(module)
        marker = self.root / COMMON / "Ext/.git"
        marker.mkdir()
        self.refused_undo("другой репозиторий", token)
        write(self.root, module, "// Другая правка")
        self.refused("другой репозиторий", module)
        marker.rmdir()
        token = self.restore(module)
        write(self.root, COMMON + ".xml", descriptor("CommonModule", "ОбщегоНазначения"))
        self.refused_undo("изменились", token)

    def test_moved_subsystem(self):
        parent = "Subsystems/СтандартныеПодсистемы"
        child = f"{parent}/Subsystems/{CATALOG}.xml"
        write(self.root, f"Subsystems/Другая/Subsystems/{CATALOG}.xml", (self.root / child).read_text("utf-8-sig"))
        (self.root / child).unlink()
        self.edit(parent + ".xml", f"<Subsystem>{CATALOG}</Subsystem>", "")
        self.refused("называется", child)

    def test_reorder_locked_form(self):
        doc = f"Documents/{DOCUMENT}.xml"
        self.edit(doc, f"<Form>{FORM}</Form>", f"<Form>{FORM}</Form><Form>Вторая</Form>")
        write(self.root, f"Documents/{DOCUMENT}/Forms/Вторая.xml", descriptor("Form", "Вторая"))
        commit = self.commit()
        self.edit(doc, f"<Form>{FORM}</Form><Form>Вторая</Form>", f"<Form>Вторая</Form><Form>{FORM}</Form>")
        self.protect(xml((self.root / (FORM_PATH + ".xml")).read_bytes())[0].get("uuid"))
        self.refused("на замке", doc, commit=commit)

    def test_rights_change_during_copy(self):
        module = COMMON + "/Ext/Module.bsl"
        write(self.root, module, "// Осталось")
        save = project_writes.remember_source

        def protect(*args):
            self.protect(xml((self.root / (COMMON + ".xml")).read_bytes())[0].get("uuid"))
            save(*args)

        with patch.object(project_writes, "remember_source", protect), self.assertRaisesRegex(ValueError, "изменились"):
            self.restore(module)
        self.assertEqual((self.root / module).read_text("utf-8-sig"), "// Осталось")

    def test_pages_and_html(self):
        for name in ("Help", "Template"):
            write(self.root, f"{COMMON}/Ext/{name}.xml", f"<{name}><Page>ru</Page></{name}>")
            commit = self.commit()
            write(self.root, f"{COMMON}/Ext/{name}/ru.html", "<html/>")
            self.refused("нет страницы", COMMON + ".xml", commit=commit)
        write(self.root, f"{COMMON}/Ext/Template/ru.html", '<img src="_files/missing.png">')
        self.refused("ресурс", COMMON + ".xml", commit=self.commit())

    @unittest.skipIf(os.name == "nt", "Git executable bit")
    def test_git_mode_and_undo_deletion(self):
        module = COMMON + "/Ext/Module.bsl"
        self.git("update-index", "--chmod=+x", "src/" + module)
        commit = self.commit(add=False)
        file = self.root / module
        file.unlink()
        extra = self.root / COMMON / "Ext/gone.txt"
        extra.write_bytes(b"old")
        extra.chmod(0o750)
        before = extra.stat()
        token = self.restore(COMMON + ".xml", commit)
        self.assertEqual(file.stat().st_mode & 0o777, 0o755)
        self.undo(token)
        self.assertEqual((extra.stat().st_mode, extra.stat().st_mtime_ns), (before.st_mode, before.st_mtime_ns))

    def interrupt(self, writes, step, **options):
        put = project_writes.put
        token = os.urandom(16).hex()

        def crash(path, *args, **kwargs):
            if path == step:
                raise KeyboardInterrupt
            put(path, *args, **kwargs)

        with workspace_scope(self.workspace), patch.object(project_writes, "put", crash), self.assertRaises(KeyboardInterrupt):
            project_writes.commit(writes, token, **options)
        return project_data(self.root, self.workspace) / "merge" / token

    def test_busy_project_can_retry_recovery(self):
        module = self.root / COMMON / "Ext/Module.bsl"
        other = module.with_name("Next.bsl")
        before = module.read_bytes()
        self.interrupt({module: (before, b"new"), other: (None, b"")}, other)
        for busy, reason in ((project_lock(self.root), "Другая операция"),
                             (patch.object(self.workspace, "busy", return_value=True), "операции платформы")):
            with busy:
                [row] = project_writes.unfinished(self.workspace)
                self.assertTrue(row["retry"])
                with self.assertRaisesRegex(ValueError, reason):
                    self.finish(row)
        [row] = project_writes.unfinished(self.workspace)
        self.assertEqual((row["done"], row["total"]), (1, 2))
        self.finish(row)
        self.assertEqual(module.read_bytes(), before)

    def test_whole_package_and_unconfirmed_step(self):
        extension = self.repo / "ext"
        write(extension, "Configuration.xml", descriptor("Configuration", "Доп", "",
              "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"))
        self.attach(extension, "extension", owner=self.project)
        module = self.root / COMMON / "Ext/Module.bsl"
        before = module.read_bytes()
        other = extension / "Ext/Module.bsl"
        other.parent.mkdir(exist_ok=True)
        writes = {module: (before, b"new"), other: (None, b"")}
        self.interrupt(writes, other)
        [row] = project_writes.unfinished(self.workspace)
        self.assertEqual((row["done"], row["total"]), (1, 2))
        other.write_bytes(b"")
        with self.assertRaises(ValueError):
            self.finish(row)
        self.assertEqual(module.read_bytes(), b"new")
        self.assertTrue(other.is_file())
        other.unlink()
        self.finish(row)
        self.assertEqual(module.read_bytes(), before)
        # Even with all files written, a crash before the registry update is not success.
        self.interrupt(writes, None, identities={"main": "new"}, update_identities=lambda _: self.crash())
        [row] = project_writes.unfinished(self.workspace)
        self.assertEqual(row["total"], 0)
        with self.assertRaises(ValueError):
            self.finish(row)

    @staticmethod
    def crash():
        raise KeyboardInterrupt

    def test_process_exits_between_publications(self):
        code = """import os, sys
from pathlib import Path
import project_writes
from metadata import Dump
from projects import Workspace
from storage import workspace_scope
root, area, index = map(Path, sys.argv[1:4])
ws = Workspace(Dump(area), index)
a, b, c = [root / p for p in sys.argv[5:]]
writes = {a: (a.read_bytes(), b"new"), b: (None, b"new"), c: (c.read_bytes(), None)}
real = project_writes.put
target = int(sys.argv[4])
def stop(path, *args, **options):
    if list(writes).index(path) == target:
        os._exit(37)
    real(path, *args, **options)
project_writes.put = stop
with workspace_scope(ws):
    project_writes.commit(writes, "1"*32, update_identities=lambda _: os._exit(37), identities={"main":"new"} if target == 3 else {})
"""
        paths = [COMMON + "/Ext/Module.bsl", COMMON + "/Ext/new.txt", f"Catalogs/{CATALOG}/Ext/ManagerModule.bsl"]
        for i in range(4):
            before = self.snapshot()
            result = subprocess.run([sys.executable, "-B", "-c", code, str(self.root), self.workspace.state["workspacePath"],
                                     str(self.workspace.index), str(i), *paths], cwd=ROOT / "ZCode/packages/desktop/one-c")
            self.assertEqual(result.returncode, 37)
            rows = project_writes.unfinished(self.workspace)
            if i == 0:
                self.assertEqual(rows, [])
            elif i < 3:
                self.assertEqual(rows[0]["done"], i)
                self.finish(rows[0])
            else:
                self.assertEqual(rows[0]["total"], 0)
                self.finish(rows[0], keep=True)
            if i < 3:
                self.assertEqual(self.snapshot(), before)
            for path in paths:
                target = self.root / path
                if "src/" + path in before:
                    target.write_bytes(before["src/" + path])
                else:
                    target.unlink(missing_ok=True)
            self.assertEqual(self.snapshot(), before)

    def test_untrusted_journal_and_retry(self):
        module = self.root / COMMON / "Ext/Module.bsl"
        target = self.root / COMMON / "Ext/Next.bsl"
        folder = self.interrupt({module: (module.read_bytes(), b"new"), target: (None, b"")}, target)
        path = folder / project_writes.JOURNAL
        good = path.read_bytes()
        outside = self.base / "outside"
        outside.write_bytes(b"new")
        row = dict(project=self.project, token=folder.name)
        for rel in (str(outside), "../outside", "Ext/../outside", ".git/config", "Ext/NUL.xml",
                    "Ext/.metadata/BetterTools/work"):
            data = json.loads(good)
            data["files"][0][1] = rel
            data["files"][0][2] = data["files"][0][4] = None
            path.write_text(json.dumps(data), "utf8")
            with self.assertRaises(ValueError):
                self.finish(row)
            self.assertEqual(outside.read_bytes(), b"new")
        for change in ({"files": []}, {"version": 999}, {"projects": []}):
            path.write_text(json.dumps(dict(json.loads(good), **change)), "utf8")
            with self.assertRaises(ValueError):
                self.finish(row)
        path.write_bytes(good)
        bad = folder.with_name("0" * 32)
        bad.mkdir()
        (bad / project_writes.JOURNAL).write_text('{"files":[]}', "utf8")
        with patch.object(project_writes, "fingerprint", side_effect=PermissionError):
            first, second = project_writes.unfinished(self.workspace)
        self.assertEqual(first["total"], 0)
        self.assertTrue(second["retry"])
        self.assertTrue(path.is_file())
        self.finish(row)

    @unittest.skipIf(os.name == "nt", "Windows uses rename")
    def test_stop_between_link_and_unlink(self):
        new = self.root / COMMON / "Ext/New.txt"
        unlink = Path.unlink

        def stop(path, **options):
            if new.exists() and path.name.startswith(".bt-"):
                raise KeyboardInterrupt
            unlink(path, **options)

        with workspace_scope(self.workspace), patch.object(Path, "unlink", stop), self.assertRaises(KeyboardInterrupt):
            project_writes.commit({new: (None, b"new")}, "2" * 32)
        self.assertEqual(new.stat().st_nlink, 2)
        [row] = project_writes.unfinished(self.workspace)
        self.assertEqual(new.stat().st_nlink, 1)
        self.assertEqual(new.read_bytes(), b"new")
        self.assertEqual(row["total"], 0)

    def test_recovery_checks_owner_and_support_for_the_group(self):
        module = self.root / COMMON / "Ext/Module.bsl"
        owner = self.root / (COMMON + ".xml")
        original = owner.read_bytes()
        other = self.root / COMMON / "Ext/new.txt"
        self.interrupt({module: (module.read_bytes(), b"new"), other: (None, b"")}, other)
        [row] = project_writes.unfinished(self.workspace)
        write(self.root, COMMON + ".xml", descriptor("CommonModule", "ОбщегоНазначения"))
        with self.assertRaises(ValueError):
            self.finish(row)
        owner.write_bytes(original)
        self.protect(xml(original)[0].get("uuid"))
        with self.assertRaises(ValueError):
            self.finish(row)
        self.assertEqual(module.read_bytes(), b"new")

    def test_recovery_checks_the_whole_form(self):
        module = self.root / FORM_PATH / "Ext/Form/Module.bsl"
        module.unlink()
        commit = self.commit()
        self.drop(FORM_PATH, f"Documents/{DOCUMENT}.xml", f"<Form>{FORM}</Form>")
        put = project_writes.put

        def stop(path, *args, **options):
            if path == self.root / f"Documents/{DOCUMENT}.xml":
                raise KeyboardInterrupt
            put(path, *args, **options)

        with patch.object(project_writes, "put", stop), self.assertRaises(KeyboardInterrupt):
            self.restore(FORM_PATH + ".xml", commit)
        [row] = project_writes.unfinished(self.workspace)
        self.assertGreater(row["done"], 0)
        write(self.root, FORM_PATH + "/Ext/Form/Module.bsl", "// Позже")
        after = self.snapshot()
        with self.assertRaises(ValueError):
            self.finish(row)
        self.assertEqual(self.snapshot(), after)

    def test_completed_before_rename(self):
        module = COMMON + "/Ext/Module.bsl"
        write(self.root, module, "// Правка")
        replace = os.replace

        def deny(source, target):
            if Path(target).name == project_writes.WRITTEN:
                raise PermissionError
            replace(source, target)

        with patch("os.replace", deny), self.assertRaises(PermissionError):
            self.restore(module)
        write(self.root, module, "// Позже")
        self.assertEqual(project_writes.unfinished(self.workspace), [])
        self.assertEqual((self.root / module).read_text("utf-8-sig"), "// Позже")


if __name__ == "__main__":
    unittest.main()
