"""Exercise the actual ZIPs opened by both platform processes on a disposable file base."""

import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, "ZCode/packages/desktop/one-c")
import reader_processes
import standalone
from creation import catalog, create
from metadata import Dump
from projects import Workspace


def exercise(root, version):
    folder = Path("C:/Program Files/1cv8") / version / "bin"
    base = {"kind": "file", "name": "Test", "folder": str(root / "db"), "version": version}
    standalone.run(folder, base, "infobase", "create")
    src = root / "main"
    standalone.export(folder, base, src)
    main = Path("Catalogs/Тест/Ext/ObjectModule.bsl")
    other = main.with_name("ManagerModule.bsl")

    def prepare(target, name):
        dump = Dump(target)
        create(dump, {"kind": "Catalog", "name": name, "synonym": name, "revision": catalog(dump)["revision"]}, ValueError)
        rel = Path("Catalogs") / name / "Ext/ObjectModule.bsl"
        (target / rel).parent.mkdir(parents=True, exist_ok=True)
        for file in [rel, rel.with_name(other.name)]:
            (target / file).write_text("// old\n", "utf-8-sig")
        return rel

    prepare(src, "Тест")
    (src / ".private").write_text("unrelated")
    ws = Workspace(Dump(src), root / "profile.json")
    ws.start_guard()
    real = reader_processes.run_batch
    sent = []
    commands = []

    def spy(args, **kwargs):
        args = list(map(str, args))
        commands.append(args)
        if "/LoadConfigFromFiles" in args or args[1:3] == ["config", "import"]:
            if "-Archive" in args:
                path = args[args.index("-Archive") + 1]
            elif args[3] == "files":
                path = next(a.split("=", 1)[1] for a in args if a.startswith("--archive="))
            else:
                path = next(a for a in args if a.endswith(".zip"))
            with ZipFile(path) as z:
                sent.append((Path(path), z.namelist(), args))
        return real(args, **kwargs)

    def change(**params):
        return ws.change(dict(revision=ws.state["revision"], **params))

    def update(engine, expected="done", command="update", **options):
        sent.clear()
        commands.clear()
        with patch("reader_processes.run_batch", side_effect=spy):
            confirm = None if options.get("syncMode") == "compare" else app["id"]
            change(op="run", command=command, id=app["id"], confirm=confirm, engine=engine, **options)
            deadline = time.monotonic() + 180
            while ws.platform.busy():
                assert time.monotonic() < deadline
                time.sleep(.05)
        job = ws.platform.progress
        print(engine, job["state"], job["message"][:230], flush=True)
        assert job["state"] == expected, job
        assert all(not p.exists() for p, _, _ in sent)
        assert all("ConfigDumpInfo.xml" not in files and ".private" not in files for _, files, _ in sent)
        return job

    def resume(job, selected):
        with patch("reader_processes.run_batch", side_effect=spy):
            change(op="merge", token=job["review"], confirm=True, selected=selected, resume=True, application=app["id"])
            deadline = time.monotonic() + 180
            while ws.platform.busy():
                assert time.monotonic() < deadline
                time.sleep(.05)
        assert ws.platform.progress["state"] == "done", ws.platform.progress

    try:
        app = change(op="bind", owner="main", base=base)["apps"][0]
        update("ibcmd")
        assert len(sent) == 1 and "Configuration.xml" in sent[0][1]
        modules = ["Ext/" + name + "Module.bsl" for name in
                   ("OrdinaryApplication", "ManagedApplication", "Session", "ExternalConnection")]
        (src / "Ext").mkdir(exist_ok=True)
        expected_modules = {}
        for engine, files in [("ibcmd", modules[:2]), ("designer", modules[2:]),
                              ("ibcmd", modules[1:]), ("designer", modules[:1])]:
            for rel in files:
                expected_modules[rel] = f"// {engine} {len(files)}"
                (src / rel).write_text(expected_modules[rel] + "\n", "utf-8-sig")
            job = update(engine)
            assert [paths for _, paths, _ in sent] == [sorted(files)], sent
            assert any(flag in sent[0][2] for flag in ("--partial", "-partial"))
            out = root / f"roots-{engine}-{len(files)}"
            standalone.export(folder, base, out)
            for rel, text in expected_modules.items():
                assert (out / rel).read_text("utf-8-sig").strip() == text
            assert "old" in (out / main).read_text("utf-8-sig")
        update("designer")
        assert not sent
        standalone.run(folder, base, "config", "extension", "create", "--name=Пример", "--name-prefix=ПР_")
        addon = root / "addon"
        standalone.export(folder, base, addon, extension="Пример")
        change(op="project", kind="extension", path=str(addon))
        key = ws.state["projects"][1]["id"]
        change(op="project", id=key, owner="main", path=str(addon))
        change(op="updates", id=app["id"], updates=["main", key])
        update("ibcmd")
        ext = prepare(addon, "ПР_Тест")
        update("designer")
        assert len(sent) == 1 and "Configuration.xml" in sent[0][1]
        for mode, confirm in [("full", None), ("unknown", app["id"])]:
            try:
                change(op="run", command="update", id=app["id"], syncMode=mode, confirm=confirm)
            except ValueError:
                pass
            else:
                raise AssertionError("Недопустимый режим принят")
        job = update("ibcmd", syncMode="full", fullTarget="main")
        assert any("выбрано полное обновление" in s["title"] for s in job["process"]["steps"])
        assert len(sent) == 1 and main.as_posix() in sent[0][1]
        update("ibcmd", syncMode="full")
        assert len(sent) == 2 and all("Configuration.xml" in files and "--partial" not in args for _, files, args in sent)
        update("designer", command="extension", extension=key, syncMode="full")
        assert len(sent) == 1 and ext.as_posix() in sent[0][1] and "-partial" not in sent[0][2]
        for engine in ["ibcmd", "designer"]:
            for target, rel in [(src, main), (addon, ext)]:
                (target / rel).write_text("// " + engine + "\n", "utf-8-sig")
            for command, label in [("update", "main"), ("extension", "addon")]:
                job = update(engine, "review", command=command, extension=key, syncMode="compare")
                assert not sent and len(commands) == 1, commands
                review = change(op="review", token=job["review"])
                assert not review["database"] and {row["path"][0] for row in review["rows"]} == {label}, review
                try:
                    change(op="merge", token=job["review"], confirm=True, selected=[], resume=True, application=app["id"])
                except ValueError:
                    pass
                else:
                    raise AssertionError("Сравнение разрешило запись в базу")
                change(op="cancelMerge", token=job["review"])
            job = update(engine)
            assert [files for _, files, _ in sent] == [[main.as_posix()], [ext.as_posix()]], sent
            assert all(any(a in args for a in ["-partial", "--partial"]) for _, _, args in sent)
            assert "ZIP" in str(job["process"]) and str(root) not in str(job["process"])
            for tag, name, rel in [("main", "", main), ("addon", "Пример", ext)]:
                out = root / (engine + tag)
                standalone.export(folder, base, out, extension=name)
                assert engine in (out / rel).read_text("utf-8-sig")
                assert "old" in (out / rel.with_name(other.name)).read_text("utf-8-sig")
            job = update(engine)
            assert not sent and "Нет изменений" in job["message"]
            assert len(commands) == 2 and all("generation-id" in args or "/GetConfigGenerationID" in args
                                              for args in commands), commands
            assert not any("apply" in s.get("command", "") or "/UpdateDBCfg" in s.get("command", "")
                           for s in job["process"]["steps"])
        for engine, target, command, name in [
            ("ibcmd", src, "update", "Заказ"),
            ("designer", addon, "extension", "ПР_Продажа"),
        ]:
            dump = Dump(target)
            create(dump, dict(kind="Document", name=name, synonym=name, revision=catalog(dump)["revision"]), ValueError)
            doc = f"Documents/{name}"
            expected = {"Configuration.xml", doc + ".xml", doc + "/Ext/ObjectModule.bsl", doc + "/Ext/ManagerModule.bsl"}
            update(engine, command=command, extension=key)
            assert len(sent) == 1 and set(sent[0][1]) == expected, sent
            assert any(flag in sent[0][2] for flag in ("--partial", "-partial"))
            out = root / ("added-" + engine)
            standalone.export(folder, base, out, extension="Пример" if target == addon else "")
            assert (out / (doc + ".xml")).is_file()
            assert f"<Document>{name}</Document>" in (out / "Configuration.xml").read_text("utf-8-sig")
            assert "designer" in (out / (ext if target == addon else main)).read_text("utf-8-sig")
            update(engine, command=command, extension=key)
            assert not sent
        descriptor = src / "Catalogs/Тест.xml"
        original = descriptor.read_text("utf-8-sig")
        descriptor.write_text(original.replace("<Comment/>", "<Comment>Проверка</Comment>"), "utf-8-sig")
        (src / main).write_text("// mixed", "utf-8-sig")
        update("ibcmd")
        assert len(sent) == 1 and set(sent[0][1]) == {"Catalogs/Тест.xml", main.as_posix()}, sent
        standalone.export(folder, base, root / "mixed")
        assert ">Проверка<" in (root / "mixed/Catalogs/Тест.xml").read_text("utf-8-sig")
        assert "mixed" in (root / "mixed" / main).read_text("utf-8-sig")
        assert "old" in (root / "mixed" / other).read_text("utf-8-sig")
        (src / other).unlink()
        job = update("ibcmd")
        assert any("удалён файл " + other.as_posix() in s["title"] for s in job["process"]["steps"])
        assert len(sent) == 1 and "Configuration.xml" in sent[0][1] and "--partial" not in sent[0][2]
        out = root / "remote"
        standalone.export(folder, base, out)
        assert not (out / other).exists() or not (out / other).read_text("utf-8-sig").strip()
        (out / main).write_text("// remote", "utf-8-sig")
        standalone.run(folder, base, "config", "import", "files", "--partial", "--base-dir=" + str(out), main.as_posix())
        standalone.run(folder, base, "config", "apply", "--force")
        job = update("ibcmd", "review")
        assert not sent and "mixed" in (src / main).read_text("utf-8-sig")
        assert any(any(flag.startswith("--base=") for flag in args) for args in commands), commands
        rows = change(op="review", token=job["review"])["rows"]
        assert [(r["file"], r["origin"]) for r in rows] == [(main.as_posix(), "База")], rows
        resume(job, [rows[0]["id"]])
        assert not sent
        assert "remote" in (src / main).read_text("utf-8-sig")
        assert not (src / other).exists()
        update("designer")
        assert not sent and all("/GetConfigGenerationID" in args for args in commands)
        # An external edit to the document is independent from the incoming catalog.
        document = Path("Documents/Заказ/Ext/ObjectModule.bsl")
        (src / document).write_bytes(b"// external edit\r\n")
        (out / main).write_text("// incoming catalog", "utf-8-sig")
        standalone.run(folder, base, "config", "import", "files", "--partial", "--base-dir=" + str(out), main.as_posix())
        standalone.run(folder, base, "config", "apply", "--force")
        job = update("ibcmd", "review")
        review = change(op="review", token=job["review"])
        assert not sent and [r["file"] for r in review["rows"]] == [main.as_posix()]
        assert [r["file"] for r in review["outgoing"]] == [document.as_posix()]
        resume(job, [review["rows"][0]["id"]])
        assert len(sent) == 1 and sent[0][1] == [document.as_posix()], sent
        standalone.export(folder, base, root / "two-way")
        assert "external edit" in (root / "two-way" / document).read_text("utf-8-sig")
        assert "incoming catalog" in (src / main).read_text("utf-8-sig")
        (out / main).write_text("// remote 2", "utf-8-sig")
        standalone.run(folder, base, "config", "import", "files", "--partial", "--base-dir=" + str(out), main.as_posix())
        standalone.run(folder, base, "config", "apply", "--force")
        (src / main).write_text("// local", "utf-8-sig")
        job = update("designer", "review")
        assert any("-update" in args for args in commands)
        assert all(row["file"] == main.as_posix() for row in change(op="review", token=job["review"])["rows"])
        assert not sent
        update("ibcmd", "review", syncMode="full")
        assert not sent
        job = update("ibcmd", "review")
        resume(job, [])
        assert len(sent) == 1 and sent[0][1] == [main.as_posix()], sent
    finally:
        ws.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp), sys.argv[1] if len(sys.argv) > 1 else "8.5.1.1529")
    print("Incremental ZIP OK")
