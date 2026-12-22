"""Exercise package uploads and persistent-agent XML imports on disposable file bases."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

sys.path.insert(0, "ZCode/packages/desktop/one-c")
import reader_processes
import standalone
from base_sessions import autonomous_http_sessions
from creation import catalog, create
from metadata import Dump, xml
from platform_paths import installed, program
from platform_session import session_scope
from process_log import ProcessLog
from project_setup import export, run as run_platform
from incremental import VersionIndex
from infobase_sync import Update
from projects import Workspace
from storage import process_env, runtime, temporary_directory, workspace_scope
from workspace_mcp import settings


def prepare_catalog(target, name):
    dump = Dump(target)
    create(dump, {"kind": "Catalog", "name": name, "synonym": name, "revision": catalog(dump)["revision"]}, ValueError)
    rel = Path("Catalogs") / name / "Ext/ObjectModule.bsl"
    (target / rel).parent.mkdir(parents=True, exist_ok=True)
    for file in [rel, rel.with_name("ManagerModule.bsl")]:
        (target / file).write_text("// old\n", "utf-8-sig")
    return rel


def exercise(root, version):
    src = root / "main"
    with workspace_scope(SimpleNamespace(runtime=runtime(src))), temporary_directory(prefix="zip-check-") as tmp:
        exercise_packages(Path(tmp), version, src, root / "addon")


def exercise_packages(root, version, src, addon):
    folder = installed()[version]
    base = {"kind": "file", "name": "Test", "folder": str(root / "db"), "version": version}
    standalone.run(folder, base, "infobase", "create")
    standalone.export(folder, base, root / "initial")
    shutil.copytree(root / "initial", src, dirs_exist_ok=True)
    main = Path("Catalogs/Тест/Ext/ObjectModule.bsl")
    other = main.with_name("ManagerModule.bsl")

    prepare_catalog(src, "Тест")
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
        standalone.export(folder, base, addon, extension="Пример")
        change(op="project", kind="extension", path=str(addon))
        key = ws.state["projects"][1]["id"]
        change(op="project", id=key, owner="main", path=str(addon))
        change(op="updates", id=app["id"], updates=["main", key])
        update("ibcmd")
        ext = prepare_catalog(addon, "ПР_Тест")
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


def seed_agent_user(folder, base, config, scratch):
    dump = Dump(config)
    create(dump, dict(kind="Role", name="AgentAdmin", createRights=True, revision=catalog(dump)["revision"]), ValueError)
    rights = config / "Roles/AgentAdmin/Ext/Rights.xml"
    cfg = xml(config / "Configuration.xml")[0].findtext("Properties/Name")
    entries = "".join(f"<right><name>{name}</name><value>true</value></right>" for name in
                      ("Administration", "UpdateDataBaseConfiguration", "ThickClient", "ThinClient"))
    role = f"<object><name>Configuration.{cfg}</name>{entries}</object>"
    rights.write_text(rights.read_text("utf-8-sig").replace("</Rights>", role + "</Rights>"), "utf-8-sig")
    module = config / "Ext/OrdinaryApplicationModule.bsl"
    module.parent.mkdir(exist_ok=True)
    module.write_text('''Процедура ПриНачалеРаботыСистемы()
    Пользователь = ПользователиИнформационнойБазы.СоздатьПользователя();
    Пользователь.Имя = "AgentProbe";
    Пользователь.АутентификацияСтандартная = Истина;
    Пользователь.Роли.Добавить(Метаданные.Роли.AgentAdmin);
    Пользователь.Записать();
    Результат = Новый ЗаписьТекста(ПараметрЗапуска, КодировкаТекста.UTF8);
    Результат.ЗаписатьСтроку("OK");
    Результат.Закрыть();
    ЗавершитьРаботуСистемы(Ложь);
КонецПроцедуры
''', "utf-8-sig")
    standalone.run(folder, base, "config", "import", config, timeout=60)
    standalone.run(folder, base, "config", "apply", "--force", timeout=60)
    marker = scratch / "user-created.txt"
    log = scratch / "create-user.log"
    subprocess.run([folder / program("1cv8"), "ENTERPRISE", "/F", base["folder"], "/RunModeOrdinaryApplication",
                    "/DisableStartupDialogs", "/DisableStartupMessages", "/Out", log, "/C", marker],
                   env=process_env(), cwd=scratch, timeout=40, check=True)
    assert marker.is_file() and marker.read_text("utf-8-sig").strip() == "OK", (
        log.read_text("utf-8-sig") if log.is_file() else "Test user was not created"
    )


def exercise_named_agent(root, version, *, outside, sources=None):
    workspace = root / "workspace" if outside else root / "main"
    workspace.mkdir()
    src, addon = (sources or root) / "main", (sources or root) / "extension"
    with workspace_scope(SimpleNamespace(runtime=runtime(workspace))), temporary_directory(prefix="named-agent-") as tmp:
        scratch = Path(tmp)
        folder = installed()[version]
        base = dict(kind="file", name="Fixture", folder=str(scratch / "db"), version=version)
        standalone.run(folder, base, "infobase", "create", timeout=60)
        config = scratch / "config"
        standalone.export(folder, base, config)
        name = "FixtureExtension"
        standalone.run(folder, base, "config", "extension", "create", "--name=" + name, "--name-prefix=FX_")
        standalone.export(folder, base, addon, extension=name)
        rel = prepare_catalog(addon, "FX_Catalog")
        standalone.run(folder, base, "config", "import", "--extension=" + name, addon, timeout=60)
        standalone.run(folder, base, "config", "apply", "--extension=" + name, "--force", timeout=60)
        empty = Dump(config)
        create(empty, dict(kind="CommonModule", name="FirstCode", revision=catalog(empty)["revision"]), ValueError)
        module = Path("CommonModules/FirstCode/Ext/Module.bsl")
        (config / module).unlink()
        other = Path("CommonModules/OtherCode/Ext/Module.bsl")
        create(empty, dict(kind="CommonModule", name="OtherCode", revision=catalog(empty)["revision"]), ValueError)
        (config / other).write_text("// unchanged\n", "utf-8-sig")
        seed_agent_user(folder, base, config, scratch)
        shutil.copytree(config, src, dirs_exist_ok=True)
        base.update(user="AgentProbe", useStandalone=True)

        with patch.dict(os.environ, {"ZCODE_DATA_BASE_DIR": str(scratch / "profile")}):
            settings(workspace, keep_connection=True)
            ws = Workspace(Dump(workspace))
            ws.start_guard()

            def change(**params):
                return ws.change(dict(revision=ws.state["revision"], **params))

            def wait_update():
                deadline = time.monotonic() + 120
                while ws.platform.busy():
                    assert time.monotonic() < deadline, ws.platform.progress
                    time.sleep(.05)
                return ws.platform.progress

            def run(command, *, bootstrap=False, **params):
                change(op="run", command=command, id=app_id, **params)
                result = wait_update()
                if bootstrap and result["state"] == "review":
                    change(op="merge", token=result["review"], confirm=True, selected=[], resume=True, application=app_id)
                    result = wait_update()
                assert result["state"] == "done", result
                return result

            try:
                if outside:
                    change(op="project", path=str(src))
                owner = ws.state["projects"][0]["id"]
                target = change(op="project", kind="extension", owner=owner, path=str(addon))["projects"][-1]["id"]
                prefix = "" if owner == "main" else "@" + owner + "/"
                change(op="borrow", id=target, path=prefix + "CommonModules/FirstCode.xml",
                       kind="CommonModule", name="FirstCode")
                app_id = change(op="bind", owner=owner, base=base)["apps"][0]["id"]
                initial = run("update", bootstrap=True, syncMode="full", confirm=app_id)
                steps = initial["process"]["steps"]
                last_apply = max(i for i, step in enumerate(steps) if "/UpdateDBCfg" in step.get("command", ""))
                assert not any("dump-config-to-files" in step.get("command", "") for step in steps[last_apply:]), steps
                main = ws.main_base()
                ws.main_connection.pause()
                ws.start_main_connection()
                deadline = time.monotonic() + 90
                while not ws.main_connection.connected(main):
                    assert time.monotonic() < deadline, ws.events.read(0)
                    time.sleep(.05)
                agent = ws.main_connection.connected(main)
                assert agent and agent.files.is_relative_to(agent.root / "users"), ws.events.read(0)
                assert agent.files != agent.root / "users" and agent.files.is_relative_to(runtime(workspace))
                assert set(agent.generations) == {"", name}, agent.generations

                app = next(item for item in ws.state["apps"] if item["id"] == app_id)
                snapshot = Update(ws, app, ws.state["projects"], {"command": "update"})
                # A client may already have disconnected by the time its recorded session is retired.
                agent.remember_debug_client(str(uuid4()))
                direct = agent.command
                with patch.object(agent, "command", wraps=direct) as commands:
                    assert "Нет изменений" in run("update", confirm=app_id)["message"]
                    commands.assert_not_called()
                    for path, code in [(src / module, "// first"), (addon / rel, "// changed"), (src / module, "// next")]:
                        before = agent.generations.copy()
                        path.write_text(code + "\n", "utf-8-sig")
                        updated = run("update", confirm=app_id)
                        steps = updated["process"]["steps"]
                        uploads = [step for step in steps if "/LoadConfigFromFiles" in step.get("command", "")]
                        assert len(uploads) == 1 and "Агент ibsrv" in uploads[0]["command"], steps
                        assert "-partial" in uploads[0]["command"] and "файлов 1" in uploads[0]["title"], steps
                        if code == "// first":
                            ordered = [step.get("command") for step in steps]
                            assert ordered.index("ibcmd session terminate") < ordered.index(uploads[0]["command"])
                            assert "ibcmd session list" not in ordered and not agent.debug_client_sessions
                        checked = run("debugCheck")
                        assert not checked["debugReason"] and ws.main_connection.connected(main) is agent, checked
                        assert not any("generation-id" in step.get("command", "") for step in checked["process"]["steps"]), checked
                        repeat = run("update", confirm=app_id)
                        assert "Нет изменений" in repeat["message"], repeat
                        calls = [call.args[0] for call in commands.call_args_list]
                        assert all("--update-config-dump-info" in cmd for cmd in calls if "load-config-from-files" in cmd)
                        assert not any("dump-config-to-files" in cmd or "generation-id --extension" in cmd
                                       for cmd in calls), calls
                        # Прямой запрос в обход кеша проверяет, что изменилось только поколение записанной цели.
                        actual = {key: direct("config generation-id" + (" --extension=" + key if key else ""))
                                  for key in before}
                        assert actual == agent.generations
                        target_name = name if path == addon / rel else ""
                        saved = snapshot.saved(target_name)
                        assert saved["generationId"] == actual[target_name]
                        assert saved["index"].configuration[0].lower() == saved["sourceUuid"]
                        assert [key for key in before if actual[key] != before[key]] == [name if path == addon / rel else ""]
                    commands.reset_mock()
                    run("update", confirm=app_id, syncMode="full", fullTarget=owner)
                    assert "Нет изменений" in run("update", confirm=app_id)["message"]
                    assert not any("generation-id --extension" in call.args[0] for call in commands.call_args_list)
                    assert direct("config generation-id --extension=" + name) == agent.generations[name] == actual[name]
                assert not autonomous_http_sessions(agent, ProcessLog(lambda _: None, "sessions", 1))
                assert agent.alive()
                output = scratch / "result"
                with workspace_scope(ws), session_scope(agent):
                    export(folder, main, scratch / "main-result")
                    export(folder, main, output, extension=name)
                assert (scratch / "main-result" / module).read_text("utf-8-sig").strip() == "// next"
                assert (output / rel).read_text("utf-8-sig").strip() == "// changed"
                assert (output / rel.with_name("ManagerModule.bsl")).read_text("utf-8-sig").strip() == "// old"
                for ext, directory in [("", scratch / "main-result"), (name, output)]:
                    saved = snapshot.saved(ext)
                    assert not saved["index"].differences(VersionIndex.read(directory))
                    assert saved["generationId"] == agent.generations[ext]
                assert not list(agent.files.iterdir()), "Temporary agent files survived the commands"

                # Change a different module in file mode, then reconnect the original application.
                ws.main_connection.pause()
                remote = scratch / "main-result"
                (remote / other).write_text("// external\n", "utf-8-sig")
                listing = scratch / "external.txt"
                listing.write_text(other.as_posix() + "\n", "utf-8-sig")
                log = scratch / "designer.log"
                run_platform([folder / program("1cv8"), "DESIGNER", "/F", base["folder"], "/N", base["user"],
                              "/DisableStartupDialogs", "/DisableStartupMessages", "/LoadConfigFromFiles", remote,
                              "-listFile", listing, "-Format", "Hierarchical", "-partial", "/UpdateDBCfg", "/Out", log],
                             scratch, log, base=dict(base, useStandalone=False), timeout=90)
                check = run("debugCheck")
                assert check["debugReason"], check
                probe = [s.get("command", "") for s in check["process"]["steps"]]
                assert len([c for c in probe if "dump-config-to-files" in c]) == 1 and any("--get-changes" in c for c in probe)
                agent = ws.main_connection.connected(main)
                with patch.object(agent, "command", wraps=agent.command) as commands:
                    change(op="run", command="update", id=app_id, confirm=app_id)
                    review = wait_update()
                    assert review["state"] == "review", review
                    calls = [c.args[0] for c in commands.call_args_list if "dump-config-to-files" in c.args[0]]
                    assert len(calls) == 2 and "--get-changes" in calls[0] and "--update" in calls[1], calls
                    assert all("--config-dump-info-for-changes=" in c for c in calls)
                    rows = change(op="review", token=review["review"])["rows"]
                    assert [(r["file"], r["origin"]) for r in rows] == [(other.as_posix(), "База")], rows
                    assert (src / other).read_text("utf-8-sig").strip() == "// unchanged"
                    assert snapshot.saved("")["generationId"] != agent.generations[""]
                    change(op="merge", token=review["review"], confirm=True, selected=[rows[0]["id"]],
                           resume=True, application=app_id)
                    merged = wait_update()
                    assert merged["state"] == "done", merged
                    assert (src / other).read_text("utf-8-sig").strip() == "// external"
                    assert "Нет изменений" in run("update", confirm=app_id)["message"]
                    assert not any("load-config-from-files" in c.args[0] for c in commands.call_args_list)
                    assert len([c for c in commands.call_args_list if "dump-config-to-files" in c.args[0]]) == 2
                    assert snapshot.saved("")["generationId"] == agent.generations[""]
                assert not list(agent.files.iterdir())
                assert not (addon / ".metadata").exists()
                if outside:
                    assert not (src / ".metadata").exists()
            finally:
                ws.close()
            assert not agent.root.exists()
    print(f"Named ibsrv partial update OK (outside={outside})", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version", nargs="?", default="8.5.1.1529")
    parser.add_argument("--keep-connection", action="store_true", help="Check named ibsrv XML updates")
    args = parser.parse_args()
    if args.keep_connection:
        for outside in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                exercise_named_agent(Path(tmp), args.version, outside=outside)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            exercise(Path(tmp), args.version)
        print("Incremental ZIP OK")
