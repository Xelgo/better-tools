"""Removal must leave unrelated, protected and partially archived sources intact."""

import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import threading
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path[:0] = ["tests", "ZCode/packages/desktop/one-c"]
from attribute_removal import review
from check_forms import descriptor, name, project, write
from metadata import Dump
from object_removal import ObjectTarget, archive
from projects import Workspace
from sources import git_excluded, identify
from storage import move_verified, project_data, rename_new
from test_mcp_extension import support


class RemovalSafety(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / name()

    def attach(self, source):
        area = self.base / "Workspace"
        area.mkdir()
        ws = Workspace(Dump(area), self.base / "profile/workspaces/test.json")
        self.addCleanup(ws.close)
        ws.change(dict(op="import", root=str(self.base), items=[identify(self.base, source)], revision=0))
        return ws

    def test_external_next_to_configuration(self):
        external = self.root.with_suffix(".xml")
        write(self.base, external.name, descriptor("ExternalDataProcessor", self.root.name))
        write(self.root, "Configuration.xml", descriptor("Configuration", name()))
        module = self.root / "Ext/SessionModule.bsl"
        write(self.root, module, "// keep")
        ws = self.attach(external)
        with self.assertRaisesRegex(ValueError, "Configuration.xml"):
            ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        ws.change(dict(op="detach", revision=1, id="main"))
        self.assertTrue(external.is_file())
        self.assertEqual(module.read_text("utf-8-sig"), "// keep")

    def test_configuration_next_to_external(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", name()))
        ws = self.attach(self.root)
        external = self.root.with_suffix(".xml")
        module = self.root / "Ext/ObjectModule.bsl"
        form = self.root / "Forms" / (name() + ".xml")
        write(self.root, module, "// keep")
        write(self.root, form, "<Form/>")
        for kind in ("ExternalDataProcessor", "ExternalReport"):
            with self.subTest(kind=kind):
                raw = descriptor(kind, self.root.name)
                write(self.base, external, raw)
                with self.assertRaisesRegex(ValueError, "только из рабочей области"):
                    ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
                self.assertEqual(external.read_text("utf-8-sig"), raw)
                self.assertTrue((self.root / "Configuration.xml").is_file())
                self.assertEqual(module.read_text("utf-8-sig"), "// keep")
                self.assertEqual(form.read_text("utf-8-sig"), "<Form/>")
        write(self.base, external, "<Other/>")
        ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        self.assertFalse((self.root / "Configuration.xml").exists())
        self.assertEqual(external.read_text("utf-8-sig"), "<Other/>")

    def test_unreadable_uuid(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", name()))
        ws = self.attach(self.root)
        write(self.root, "Configuration.xml", "<<<<<<<")
        with self.assertRaisesRegex(ValueError, "UUID.*только из рабочей области"):
            ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        ws.change(dict(op="detach", revision=1, id="main"))
        self.assertEqual((self.root / "Configuration.xml").read_text("utf-8-sig"), "<<<<<<<")

    def test_replaced_dump(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", self.root.name))
        ws = self.attach(self.root)
        replacement = descriptor("Configuration", self.root.name)
        write(self.root, "Configuration.xml", replacement)
        with self.assertRaisesRegex(ValueError, "UUID"):
            ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        ws.change(dict(op="detach", revision=1, id="main"))
        self.assertEqual((self.root / "Configuration.xml").read_text("utf-8-sig"), replacement)

    def test_deep_protected_files_restore_the_folder(self):
        for protected in (".git", "base.1CD", "object.epf", "report.ERF", "Configuration.xml"):
            with self.subTest(protected=protected):
                self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
                self.root = self.base / name()
                write(self.root, "Configuration.xml", descriptor("Configuration", name()))
                nested = self.root / "Catalogs" / name() / "Ext" / protected
                write(self.root, nested, "keep")
                ws = self.attach(self.root)
                result = ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
                self.assertEqual(result["projects"], [])
                ws.removals.worker.join()
                job, = ws.progress()["removals"]
                self.assertEqual(job["state"], "error", job)
                self.assertIn(str(self.root / "Catalogs"), job["message"])
                self.assertIn(protected, job["message"])
                self.assertEqual(nested.read_text("utf-8-sig"), "keep")
                self.assertTrue((self.root / "Configuration.xml").is_file())

    def test_changed_later_target_prevents_every_rename(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", name()))
        write(self.root, "Ext/SessionModule.bsl", "// source")
        ws = self.attach(self.root)
        save = ws.save

        def replace_after_save(state):
            save(state)
            (self.root / "Ext").rename(self.root / "Original")
            write(self.root, "Ext/Unexpected.bsl", "// replacement")

        with patch.object(ws, "save", replace_after_save), patch("project_removal.rename_new") as move:
            result = ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
            move.assert_not_called()
        self.assertIn(str(self.root / "Ext"), result["removalError"])
        self.assertTrue((self.root / "Configuration.xml").is_file())
        self.assertTrue((self.root / "Original/SessionModule.bsl").is_file())
        self.assertTrue((self.root / "Ext/Unexpected.bsl").is_file())

    def staged_project(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", name()))
        write(self.root, "Ext/Module.bsl", "// original")
        return self.attach(self.root)

    def test_partial_rename_failure_restores_all_before_unlock(self):
        ws = self.staged_project()
        moves = []

        def fail_second(path, target):
            moves.append(path)
            if len(moves) == 2:
                raise PermissionError("busy")
            if len(moves) == 3:
                record, = ws.removals.folder.glob("*.json")
                with self.assertRaises(ValueError), ws.removals.reserve(record):
                    self.fail("another window acquired the record during rollback")
            rename_new(path, target)

        with patch("project_removal.rename_new", fail_second):
            result = ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        self.assertIn("busy", result["removalError"])
        self.assertEqual(len(moves), 3)
        self.assertTrue((self.root / "Configuration.xml").is_file())
        self.assertTrue((self.root / "Ext/Module.bsl").is_file())
        self.assertEqual(list(ws.removals.folder.iterdir()), [])

    def test_substitution_during_rename_is_returned_untouched(self):
        ws = self.staged_project()

        def swap(path, target):
            if path == self.root / "Ext":
                path.rename(self.root / "Original")
                write(path, "Keep.txt", "replacement")
            rename_new(path, target)

        with patch("project_removal.rename_new", swap):
            result = ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        self.assertIn("removalError", result)
        self.assertTrue((self.root / "Configuration.xml").is_file())
        self.assertTrue((self.root / "Original/Module.bsl").is_file())
        self.assertEqual((self.root / "Ext/Keep.txt").read_text("utf-8-sig"), "replacement")
        self.assertEqual(list(ws.removals.folder.iterdir()), [])

    def test_resume_after_first_of_two_renames(self):
        ws = self.staged_project()

        class Interrupted(BaseException):
            pass

        def interrupt(path, target):
            if path == self.root / "Ext":
                raise Interrupted
            rename_new(path, target)

        with patch("project_removal.rename_new", interrupt), self.assertRaises(Interrupted):
            ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        ws.close()
        self.assertFalse((self.root / "Configuration.xml").exists())
        other = Workspace(Dump(Path(ws.state["workspacePath"])), ws.index)
        self.addCleanup(other.close)
        other.removals.worker.join()
        self.assertEqual(other.progress()["removals"][0]["state"], "error")
        self.assertTrue((self.root / "Configuration.xml").is_file())
        self.assertTrue((self.root / "Ext/Module.bsl").is_file())
        self.assertEqual(list(other.removals.folder.iterdir()), [])

    def test_unsupported_rename_never_replaces_existing_slot(self):
        ws = self.staged_project()
        occupied = []

        def claim(path, target):
            occupied.append(target)
            target.write_bytes(b"keep")
            raise OSError(errno.EINVAL, "unsupported")

        with patch("project_removal.rename_new", claim):
            result = ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        self.assertIn("removalError", result)
        self.assertEqual(occupied[0].read_bytes(), b"keep")
        self.assertTrue((self.root / "Configuration.xml").is_file())
        self.assertTrue((self.root / "Ext/Module.bsl").is_file())

    def test_brief_sharing_violation_is_rechecked(self):
        ws = self.staged_project()
        attempts = []

        def busy(path, target):
            attempts.append(path)
            if len(attempts) == 1:
                error = PermissionError("sharing violation")
                error.winerror = 32
                raise error
            rename_new(path, target)

        with patch("project_removal.rename_new", busy):
            result = ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        self.assertNotIn("removalError", result)
        ws.removals.worker.join()
        self.assertEqual(attempts[:2], [attempts[0]] * 2)
        self.assertEqual(ws.progress()["removals"][0]["state"], "done")

    def test_volume_without_exclusive_rename(self):
        for code in (errno.EINVAL, errno.ENOTSUP):
            with self.subTest(code=code):
                self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
                self.root = self.base / name()
                ws = self.staged_project()
                if code == errno.ENOTSUP:
                    write(self.root, "Ext/protected.epf", "keep")
                with patch("project_removal.rename_new", side_effect=OSError(code, "unsupported")):
                    result = ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
                    self.assertNotIn("removalError", result)
                    ws.removals.worker.join()
                job, = ws.progress()["removals"]
                if code == errno.ENOTSUP:
                    self.assertEqual(job["state"], "error", job)
                    self.assertTrue((self.root / "Configuration.xml").is_file())
                    self.assertTrue((self.root / "Ext/protected.epf").is_file())
                else:
                    self.assertEqual(job["state"], "done", job)
                    self.assertFalse((self.root / "Configuration.xml").exists())
                    self.assertFalse((self.root / "Ext").exists())
                self.assertEqual(list(ws.removals.folder.iterdir()), [])

    def test_service_name_fits_long_paths(self):
        ws = self.staged_project()
        path = self.root / "Ext" / ("x" * (241 - len(str(self.root / "Ext")))) / "a.bsl"
        write(self.root, path, "// deep")
        ws.removals.stopped.set()
        ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        ws.removals.worker.join()
        ws.close()
        pending, = self.root.rglob("a.bsl")
        self.assertLess(len(str(pending)), 260)
        other = Workspace(Dump(Path(ws.state["workspacePath"])), ws.index)
        self.addCleanup(other.close)
        other.removals.worker.join()
        self.assertEqual(other.progress()["removals"][0]["state"], "done")
        self.assertFalse(pending.exists())

    def test_replaced_pending_directory_is_left_intact(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", name()))
        write(self.root, "Ext/Module.bsl", "// old")
        ws = self.attach(self.root)
        ws.removals.stopped.set()
        ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        ws.close()
        temporary = next(self.root.rglob("Module.bsl")).parent
        temporary.rename(self.root / "Other")
        write(temporary, "Keep.txt", "keep")
        other = Workspace(Dump(Path(ws.state["workspacePath"])), ws.index)
        self.addCleanup(other.close)
        other.removals.worker.join()
        job, = other.progress()["removals"]
        self.assertEqual(job["state"], "error", job)
        self.assertIn(str(temporary), job["message"])
        self.assertTrue((temporary / "Keep.txt").is_file())
        self.assertTrue((self.root / "Other/Module.bsl").is_file())

    def pending_volume(self, counted):
        write(self.root, "Configuration.xml", descriptor("Configuration", name()))
        write(self.root, "Ext/Module.bsl", "// old")
        ws = self.attach(self.root)
        ws.removals.stopped.set()
        ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
        ws.close()
        record, = (ws.runtime / "removals").glob("*.json")
        if counted:
            record.write_text(json.dumps(dict(json.loads(record.read_bytes()), total=2)), "utf8")
        return ws, record

    def assert_deferred(self, ws, record):
        other = Workspace(Dump(Path(ws.state["workspacePath"])), ws.index)
        self.addCleanup(other.close)
        other.removals.worker.join()
        job, = other.progress()["removals"]
        self.assertEqual(job["state"], "error", job)
        self.assertIn("отложено", job["message"])
        self.assertNotIn("удалены безвозвратно", job["message"])
        self.assertTrue(record.is_file())

    def test_disconnected_volume_keeps_job_before_and_after_count(self):
        for counted in (False, True):
            with self.subTest(counted=counted):
                self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
                self.root = self.base / name()
                ws, record = self.pending_volume(counted)
                offline = self.root.rename(self.base / "offline")
                self.assert_deferred(ws, record)
                offline.rename(self.root)
                again = Workspace(Dump(Path(ws.state["workspacePath"])), ws.index)
                self.addCleanup(again.close)
                again.removals.worker.join()
                self.assertEqual(again.progress()["removals"][0]["state"], "done")
                self.assertFalse(record.exists())

    def test_missing_parent_never_resumes_removal(self):
        ws, record = self.pending_volume(False)
        data = json.loads(record.read_bytes())
        del data["targets"][0]["parent"]
        record.write_text(json.dumps(data), "utf8")
        other = Workspace(Dump(Path(ws.state["workspacePath"])), ws.index)
        self.addCleanup(other.close)
        self.assertIsNone(other.removals.worker)
        self.assertTrue(list(self.root.rglob("Module.bsl")))
        self.assertTrue(record.exists())

    def test_remounted_volume_resumes_with_new_device_number(self):
        for counted in (False, True):
            with self.subTest(counted=counted):
                self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
                self.root = self.base / name()
                if counted:
                    with patch("project_removal.rename_new", side_effect=OSError(errno.ENOTSUP, "rename")):
                        ws, record = self.pending_volume(True)
                else:
                    ws, record = self.pending_volume(False)
                paths = ws.removals.active_paths()
                self.assertTrue(paths)
                # Change the old device in the journal. stat and lstat must see the same live volume.
                data = json.loads(record.read_bytes())
                for item in data["targets"]:
                    item["identity"][0] += 1
                    if "container" in item:
                        item["container"][0] += 1
                record.write_text(json.dumps(data), "utf8")
                self.assertEqual(ws.removals.active_paths(), paths)
                other = Workspace(Dump(Path(ws.state["workspacePath"])), ws.index)
                self.addCleanup(other.close)
                other.removals.worker.join()
                self.assertEqual(other.progress()["removals"][0]["state"], "done")
                self.assertFalse(record.exists())
                self.assertFalse(list(self.root.rglob("Module.bsl")))

    def test_reassigned_device_keeps_job_and_files(self):
        ws, record = self.pending_volume(True)
        data = json.loads(record.read_bytes())
        for item in data["targets"]:
            item["parent"] += 1
        record.write_text(json.dumps(data), "utf8")
        self.other_volume(self.root)
        self.assertFalse(ws.removals.active_paths())
        self.assert_deferred(ws, record)
        self.assertTrue(list(self.root.rglob("Module.bsl")))

    def test_resume_only_recorded_path_after_close(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", name()))
        for i in range(5):
            write(self.root, f"Ext/{i}.bsl", "// text")
        unrelated = self.root / ".bt-aaaaaaaa-0"
        write(unrelated, "keep.bsl", "// keep")
        ws = self.attach(self.root)
        area, index = Path(ws.state["workspacePath"]), ws.index
        unlink = os.unlink
        removed = threading.Event()

        def interrupt(path, *args, **kwargs):
            unlink(path, *args, **kwargs)
            if str(path).endswith(".bsl"):
                ws.removals.stopped.set()
                removed.set()

        with patch("os.unlink", interrupt):
            ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
            self.assertTrue(removed.wait(5))
            ws.removals.worker.join()
        ws.close()
        records = ws.runtime / "removals"
        self.assertEqual(len(list(records.glob("*.json"))), 1)
        old = [path for path in self.root.rglob("*.bsl") if path.parent != unrelated]
        self.assertEqual(len(old), 4)
        self.assertTrue(all(git_excluded(path) for path in old))
        write(self.root, "Ext/New.bsl", "// new")
        write(self.root, "Configuration.xml", descriptor("Configuration", name()))
        other = Workspace(Dump(area), index)
        self.addCleanup(other.close)
        other.removals.worker.join()
        self.assertEqual(other.progress()["removals"][0]["state"], "done")
        self.assertEqual(list(records.glob("*.json")), [])
        self.assertTrue((unrelated / "keep.bsl").is_file())
        self.assertTrue((self.root / "Ext/New.bsl").is_file())
        self.assertTrue((self.root / "Configuration.xml").is_file())
        self.assertFalse(any(path.exists() for path in old))

    def test_error_with_reoccupied_path_reports_actual_remainder(self):
        write(self.root, "Configuration.xml", descriptor("Configuration", name()))
        write(self.root, "Ext/Old.bsl", "// old")
        ws = self.attach(self.root)
        unlink = os.unlink

        def fail(path, *args, **kwargs):
            if str(path).endswith("Old.bsl"):
                write(self.root, "Ext/New.bsl", "// new")
                raise PermissionError("busy")
            return unlink(path, *args, **kwargs)

        with patch("os.unlink", fail):
            ws.change(dict(op="detach", revision=1, id="main", deleteSources=True))
            ws.removals.worker.join()
        job, = ws.progress()["removals"]
        self.assertEqual(job["state"], "error")
        old, = self.root.rglob("Old.bsl")
        self.assertIn(str(old.parent), job["message"])
        self.assertIn("busy", job["message"])
        self.assertTrue((self.root / "Ext/New.bsl").is_file())
        self.assertNotEqual(old.parent, self.root / "Ext")
        record, = (ws.runtime / "removals").glob("*.json")
        ws.close()

        def reopen():
            other = Workspace(Dump(Path(ws.state["workspacePath"])), ws.index)
            try:
                self.assertIsNone(other.removals.worker)
                self.assertEqual(other.progress()["removals"], [])
            finally:
                other.close()

        reopen()
        self.assertTrue(old.is_file())
        self.assertTrue(record.exists())
        offline = self.root.rename(self.base / "offline")
        reopen()
        self.assertTrue(record.exists())
        offline.rename(self.root)
        for slot in ws.removals.active_paths():
            if slot.is_dir():
                shutil.rmtree(slot)
            else:
                slot.unlink()
        reopen()
        self.assertFalse(record.exists())
        self.assertTrue((self.root / "Ext/New.bsl").is_file())

    def test_protected_form_without_index(self):
        data = project(self.root)
        rel = f"Documents/{data['doc']}.xml"
        support(self.root, data["path"] + ".xml", 0)
        dump = Dump(self.root)
        raw = dump.path(rel).read_bytes()
        self.assertFalse(dump.support.names)
        args = dump, rel, raw, {}, dump.support, dump.permission(rel, raw)[0]
        ObjectTarget(*args, search=True)
        with self.assertRaisesRegex(ValueError, "вложенного объекта"):
            ObjectTarget(*args)

    def other_volume(self, folder):
        stat = Path.stat

        def volume_stat(path, **kwargs):
            info = stat(path, **kwargs)
            if path.is_relative_to(folder):
                info = SimpleNamespace(**{k: getattr(info, k) for k in dir(info) if k.startswith("st_")})
                info.st_dev += 1
            return info

        if folder.stat().st_dev == self.root.stat().st_dev:
            self.enterContext(patch.object(Path, "stat", volume_stat))

    def interrupted_move(self, collision=False):
        # The nested directory is retired before the top-level file, in either directory order.
        source = self.root / "Object"
        nested = Path("Forms/Item/Ext/Form.xml")
        write(source, nested, "<Form/>")
        held = source / "Item.xml"
        write(source, held, "keep")
        folder = Path(self.enterContext(TemporaryDirectory(dir=os.getenv("RUNNER_TEMP")))).resolve()
        self.other_volume(folder)
        target = folder / "Object"
        unlink = Path.unlink
        later = Path("Forms/Other/Ext/Form/Module.bsl")
        if collision:
            write(source, later, "// later")
            write(source, "Forms/Live.xml", "old")

        def remove(path, **kwargs):
            if path == held:
                self.assertFalse((source / nested.parent).exists())
                if collision:
                    write(source, "Forms/Item", "new file instead of folder")
                    write(source, "Forms/Live.xml", "new")
                if os.name != "nt":
                    raise PermissionError(13, "busy", str(held))
            unlink(path, **kwargs)

        with held.open("rb"), patch.object(Path, "unlink", remove), self.assertRaises(PermissionError) as caught:
            move_verified(source, target)
        self.assertEqual(caught.exception.filename, str(held))
        self.assertEqual((target / nested).read_text("utf-8-sig"), "<Form/>")
        self.assertEqual(held.read_text("utf-8-sig"), "keep")
        if collision:
            self.assertIn(str(target), str(caught.exception))
            self.assertEqual((source / "Forms/Item").read_text("utf-8-sig"), "new file instead of folder")
            self.assertEqual((source / "Forms/Live.xml").read_text("utf-8-sig"), "new")
            self.assertEqual((target / "Forms/Live.xml").read_text("utf-8-sig"), "old")
            self.assertEqual((source / later).read_text("utf-8-sig"), "// later")
        else:
            self.assertEqual((source / nested).read_text("utf-8-sig"), "<Form/>")
            self.assertEqual((source / nested).stat().st_nlink, 1)

    def test_interrupted_move(self):
        self.interrupted_move()

    def test_second_error_during_return(self):
        self.interrupted_move(collision=True)

    def failed_commit(self, collision=False):
        data = project(self.root)
        dump = Dump(self.root)
        rel = f"Documents/{data['doc']}.xml"
        original = dump.path(rel).read_bytes()
        body = dict(path=rel, revision=sha256(original).hexdigest(), confirmed=True)
        body["reviewToken"] = review(dump, body, None, ObjectTarget)["reviewToken"]
        folder = project_data(self.root) / "Removed"
        folder.mkdir(parents=True)
        self.other_volume(folder)
        module = Path(rel).with_suffix("") / "Ext/ObjectModule.bsl"
        raw = (self.root / module).read_bytes()
        unlink = Path.unlink

        def remove(path, **kwargs):
            if os.name != "nt" and path.is_relative_to(folder) and path.name == module.name:
                raise PermissionError("busy")
            unlink(path, **kwargs)

        def conflict(*args):
            backup, = folder.iterdir()
            self.enterContext((backup / module).open("rb"))
            if collision:
                write(self.root, module, "// new")
            raise ValueError("Конфигурация изменилась")

        with patch.object(Path, "unlink", remove), self.assertRaisesRegex(ValueError, "Конфигурация изменилась") as caught:
            archive(dump, body, conflict, ValueError, lambda: None)
        self.assertEqual(dump.path(rel).read_bytes(), original)
        backup, = folder.iterdir()
        self.assertEqual((backup / module).read_bytes(), raw)
        self.assertTrue((self.root / (data["path"] + ".xml")).is_file())
        if collision:
            self.assertIn(str(backup), str(caught.exception))
            self.assertEqual((self.root / module).read_text("utf-8-sig"), "// new")
        else:
            self.assertEqual((self.root / module).read_bytes(), raw)
            self.assertEqual((self.root / module).stat().st_nlink, 1)

    def test_failed_commit_with_busy_archive(self):
        self.failed_commit()

    def test_failed_commit_keeps_new_file(self):
        self.failed_commit(collision=True)
