"""Exercise Designer and ibcmd on a disposable file base. Never use a registered base."""

import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, "ZCode/packages/desktop/one-c")
import project_setup
import standalone
import storage
from reader_processes import bind_reader_lifetime
from metadata import Dump
from platform1c import arguments, command_connection, connection
from projects import Workspace


def check_messages(folder, db):
    base = dict(kind="file", folder=str(db))
    message = "Ошибка исключительной блокировки информационной базы."
    for encoding in ("cp866", "utf-8", "utf-8-sig"):
        result = subprocess.CompletedProcess([], 1, b"", (message + "\r\n").encode(encoding))
        with patch("reader_processes.run_batch", return_value=result):
            try:
                standalone.run(folder, base, "config", "export", "info")
            except ValueError as exc:
                assert str(exc) == "ibcmd config export · " + message, str(exc)
            else:
                raise AssertionError("Expected ibcmd error")
    warning = "[WARN] Файл - тест.html: Возможно неверная ссылка внутри справки."
    result = subprocess.CompletedProcess([], 0, "Начало".encode("utf-8-sig"), warning.encode("cp866"))
    with patch("reader_processes.run_batch", return_value=result):
        assert standalone.run(folder, base, "config", "import") == [warning]
        result.returncode = 1
        try:
            project_setup.run([folder / "ibcmd.exe"], db)
        except ValueError as exc:
            assert str(exc) == "Ошибка 1С. Начало\n" + warning, str(exc)
        else:
            raise AssertionError("Expected project setup error")


def exercise(area):
    version = sys.argv[1] if len(sys.argv) > 1 else "8.3.27.2214"
    root = storage.prepare_private_dir(storage.runtime(area) / "commands")
    db = root / "db"
    folder = Path("C:/Program Files/1cv8") / version / "bin"
    check_messages(folder, db)

    def ibcmd(*args):
        p = subprocess.run(
            [folder / "ibcmd.exe", *args, f"--db-path={db}", f"--data={root / 'data'}"],
            cwd=root,
            capture_output=True,
            timeout=40,
        )
        log = standalone.command_output(p)
        assert not p.returncode and "[ERROR]" not in log, log

    ibcmd("infobase", "create")
    ibcmd("infobase", "config", "export", area / "src")
    ws = Workspace(Dump(area / "src"), root / "profile.json")
    assert arguments(connection(dict(kind="server", server="localhost:1541", ref="test", name="demo"))) == [
        "/S",
        r"localhost:1541\test",
    ]

    def change(**params):
        return ws.change(dict(revision=ws.state["revision"], **params))

    a = change(op="bind", owner="main", base=dict(kind="file", folder=str(db), name="Test", version=version))[
        "apps"
    ][0]
    server = connection(dict(kind="server", server="localhost", ref="demo", name="Test", useStandalone=True))
    assert not server.get("useStandalone") and not a["base"].get("useStandalone")
    for base, command in [(server, "restore"), (a["base"], "check"), (a["base"], "debug")]:
        try:
            command_connection(base, dict(command=command, engine="ibcmd"))
        except ValueError:
            pass
        else:
            raise AssertionError("Unexpected standalone mode")

    def prefer_standalone(enabled):
        change(op="bind", owner="main", id=a["id"], base=dict(a["base"], useStandalone=enabled))
        saved = ws.state["apps"][0]["base"]
        assert bool(saved.get("useStandalone")) == enabled
        for command in ("launch", "debug", "designer", "check", "integrity"):
            assert not command_connection(saved, dict(command=command)).get("useStandalone")

    def wait(command, expected="done"):
        deadline = time.monotonic() + 120
        while ws.platform.busy():
            assert time.monotonic() < deadline, command
            time.sleep(0.1)
        job = ws.platform.progress
        print(command, job["message"][:300], flush=True)
        assert job["state"] == expected, job
        process = job["process"]
        assert process["ended"] >= process["started"]
        assert (process["done"] == process["total"]) == (expected == "done"), process
        assert all(step["state"] != "running" for step in process["steps"])
        assert "--db-path" not in str(process) and str(db) not in str(process)
        event = ws.events.read(0)["entries"][-1]
        assert event["source"] == "1С" and event["level"] == {
            "done": "info", "review": "warning", "error": "error",
        }[expected], event
        assert "--db-path" not in str(event) and str(db) not in str(event)
        return job

    def run(command, expected="done", **kwargs):
        change(op="run", id=a["id"], command=command, **kwargs)
        return wait(command, expected)

    try:
        for code, output in [(17, b"Failed"), (0, b"[ERROR] Invalid output")]:
            cursor = ws.events.read(0)["entries"][-1]["id"]
            with patch("reader_processes.run_batch", return_value=subprocess.CompletedProcess([], code, b"", output)):
                job = run("update", "error", confirm=a["id"], engine="ibcmd")
            step = job["process"]["steps"][-1]
            assert step["code"] == code and step["state"] == "error" and step["command"] == "ibcmd config export info"
            event, = ws.events.read(cursor)["entries"]
            assert f"ibcmd config export info · код {code}" in event["details"]
        with patch("reader_processes.run_batch", side_effect=OSError("Failed to start")):
            job = run("check", "error")
        assert "code" not in job["process"]["steps"][-1]
        for action in ["cf", "backup", "import", "check", "integrity"]:
            path = root / ({"cf": "data.cf", "backup": "data.dt", "import": "xml"}.get(action, "unused"))
            run(action, path=str(path))
        assert (
            (root / "data.cf").stat().st_size
            and (root / "data.dt").stat().st_size
            and (root / "xml/Configuration.xml").is_file()
        )
        try:
            run("restore", path=str(root / "data.dt"))
        except ValueError:
            pass
        else:
            raise AssertionError("Restore without confirmation")
        prefer_standalone(True)
        for cmd, args in [
            ("backup", dict(path=str(root / "data.dt"))),
            ("import", dict(path=str(root / "xml"))),
            ("restore", dict(path=str(root / "data.dt"))),
            ("update", {}),
        ]:
            try:
                run(cmd, **args)
            except ValueError:
                pass
            else:
                raise AssertionError("Unsafe transfer accepted: " + cmd)
        assert "ibcmd" in run("backup", path=str(root / "standalone.dt"))["message"]
        assert "ibcmd" in run("update", confirm=a["id"])["message"]
        assert "ibcmd" in run("cf", path=str(root / "supplier.cf"))["message"]
        from metadata import xml

        config = xml(area / "src/Configuration.xml")[0]
        name = config.findtext("Properties/Name")
        key = config.get("uuid")
        source = area / "src/Ext/ParentConfigurations"
        source.mkdir(parents=True, exist_ok=True)
        rules = source.parent / "ParentConfigurations.bin"
        (root / "supplier.cf").rename(source / (name + ".cf"))
        rules.write_text(
            f'{{6,0,1,{key},0,{key},"","","{name}",1,1,0,{key},{key},0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}'
        )
        try:
            view = change(op="compare", id="main", source="cf")
            assert view["title"].startswith("Типовая · " + name)
            change(op="cancelMerge", token=view["token"])
        finally:
            rules.unlink()
            (source / (name + ".cf")).unlink()
        assert "ibcmd" in run("restore", confirm=a["id"], path=str(root / "standalone.dt"))["message"]
        with ws.platform.local_debug_server(folder) as url:
            print("Debug server", url, flush=True)
            assert url.startswith("http://127.0.0.1:")
        ibcmd("extension", "create", "--name=Пример", "--name-prefix=ПР_")
        assert "ibcmd" in run("importExtension", name="Пример", path=str(area / "addon"))["message"]
        change(op="project", kind="extension", path=str(area / "addon"))
        ext = ws.state["projects"][1]["id"]
        assert not ws.state["projects"][1]["owner"]
        change(op="project", id=ext, owner="main", path=str(area / "addon"))
        assert "ibcmd" in run("extension", extension=ext, confirm=a["id"])["message"]
        change(op="updates", id=a["id"], updates=["main", ext])
        addon = area / "addon/Configuration.xml"
        addon.write_text(addon.read_text("utf-8-sig").replace("<Comment/>", "<Comment>Изменено</Comment>"), "utf-8-sig")
        # Restore replaced the synchronized configuration with the original empty database.
        token = run("update", "review", confirm=a["id"])["review"]
        assert change(op="review", token=token)["alerts"]
        change(op="merge", token=token, selected=[], confirm=True, resume=True, application=a["id"])
        assert "ibcmd" in wait("resume")["message"]
        run("importExtension", name="Пример", path=str(root / "check-addon"))
        assert ">Изменено<" in (root / "check-addon/Configuration.xml").read_text("utf-8-sig")
        job = run("update", confirm=a["id"], engine="designer")
        assert "ibcmd" not in job["message"]
        process = job["process"]
        assert process["total"] == process["done"]
        commands = [s["command"] for s in process["steps"] if "command" in s]
        assert sum("/GetConfigGenerationID" in cmd for cmd in commands) == 2, commands
        assert sum("-Extension" in cmd for cmd in commands) == 1
        assert not any("/DumpConfigToFiles" in cmd for cmd in commands)
        assert "Нет изменений" in job["message"]
        assert not any("/LoadConfigFromFiles" in cmd for cmd in commands)
        assert all(s["code"] == 0 for s in process["steps"] if "command" in s)
        assert sum("Контрольные суммы" in s["title"] for s in process["steps"]) == 2
        change(op="updates", id=a["id"], updates=["main"])
        cfg = area / "src/Configuration.xml"
        cfg.write_text(
            cfg.read_text("utf-8-sig").replace("<Comment/>", "<Comment>Проект</Comment>"), "utf-8-sig"
        )
        run("update", confirm=a["id"])
        assert "ibcmd" in run("import", path=str(root / "external"))["message"]
        prefer_standalone(False)
        other = root / "external/Configuration.xml"
        assert ">Проект<" in other.read_text("utf-8-sig")

        def outside(value):
            other.write_text(cfg.read_text("utf-8-sig").replace(">Проект<", ">" + value + "<"), "utf-8-sig")
            ibcmd("config", "import", root / "external")
            ibcmd("config", "apply")

        outside("Входящее")
        token = run("update", "review", confirm=a["id"], engine="ibcmd")["review"]
        assert ">Проект<" in cfg.read_text("utf-8-sig")
        chosen = next(r["id"] for r in change(op="review", token=token)["rows"] if r["right"] == "Входящее")
        change(op="merge", token=token, selected=[chosen], confirm=True, resume=True, application=a["id"])
        wait("resume")
        assert ">Входящее<" in cfg.read_text("utf-8-sig")
        cfg.write_text(cfg.read_text("utf-8-sig").replace(">Входящее<", ">Проект<"), "utf-8-sig")
        outside("База")
        token = run("update", "review", confirm=a["id"], engine="ibcmd")["review"]
        assert any(r["right"] == "База" for r in change(op="review", token=token)["rows"])
        change(op="cancelMerge", token=token)
        assert ">Проект<" in cfg.read_text("utf-8-sig")
        token = run("update", "review", confirm=a["id"])["review"]
        chosen = next(r["id"] for r in change(op="review", token=token)["rows"] if r["right"] == "База")
        cfg.write_text(cfg.read_text("utf-8-sig").replace(">Проект<", ">Новая<"), "utf-8-sig")
        change(op="merge", token=token, selected=[chosen], confirm=True, resume=True, application=a["id"])
        wait("stale", "error")
        assert ">Новая<" in cfg.read_text("utf-8-sig")
        cfg.write_text(cfg.read_text("utf-8-sig").replace(">Новая<", ">Проект<"), "utf-8-sig")
        outside("Новая")
        token = run("update", "review", confirm=a["id"])["review"]
        chosen = next(r["id"] for r in change(op="review", token=token)["rows"] if r["right"] == "Новая")
        change(op="merge", token=token, selected=[chosen], confirm=True, resume=True, application=a["id"])
        wait("resume")
        assert ">Новая<" in cfg.read_text("utf-8-sig")
        run("update", confirm=a["id"])
        change(op="project", id=ext, owner="", path=str(area / "addon"))
        assert ws.state["apps"][0]["updates"] == ["main"]
        try:
            change(op="updates", id=a["id"], updates=["main", ext])
        except ValueError:
            pass
        else:
            raise AssertionError("Detached extension still selectable for update")
    finally:
        ws.close()


if __name__ == "__main__":
    bind_reader_lifetime()
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp))
