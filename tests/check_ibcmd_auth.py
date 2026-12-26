"""Exercise the real process pipes and Windows password protection on synthetic data."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, "ZCode/packages/desktop/one-c")
import client_auth
import base_sessions
import ibcmd_auth
import project_setup
import reader_processes
import standalone
from metadata import Dump
from platform_paths import program
from platform1c import arguments, command_connection, connection
from projects import Workspace


def prompts():
    popen = subprocess.Popen
    for fd, prompt, codec, password in (
        (1, "Имя пользователя: ", "utf8", None),
        (2, "Пароль для 'Проверка': ", "cp866", None),
        (2, "Username:", "utf8", os.urandom(8).hex().encode()),
        (1, "Password: Password: ", "utf8", os.urandom(8).hex().encode()),
    ):
        data = prompt.encode(codec)
        if codec == "cp866" and os.name == "nt" and data.decode("oem", "replace") != prompt:
            data = prompt.encode("utf8")
        code = (f"import os,time; os.write({fd},{data[:3]!r}); time.sleep(.05); "
                f"os.write({fd},{data[3:]!r}); time.sleep(15)")

        def probe(args, code=code, **kwargs):
            return popen([sys.executable, "-c", code], **kwargs)

        with patch("subprocess.Popen", probe):
            try:
                reader_processes.run_batch([program("ibcmd")], capture_output=True, timeout=5, password=password)
            except ibcmd_auth.LoginError as exc:
                assert exc.code and "логин и пароль" in str(exc)
            else:
                raise AssertionError("Unexpected interactive ibcmd prompt accepted")


def session_login():
    agent = SimpleNamespace(folder=Path("platform"), root=Path.cwd(), process=SimpleNamespace(pid=42),
                            alive=lambda: True, base={"user": "Проверка"})
    popen = subprocess.Popen
    secret = os.urandom(16).hex().encode()
    for action, password in [("list", None), ("terminate", secret)]:
        def probe(args, **kwargs):
            assert "--pid=42" in args and not any(str(arg).startswith("--user") for arg in args)
            assert secret.decode() not in str(args) and agent.base["user"] not in str(args)
            # Check the bytes on the two pipes without passing the secret as a process argument.
            code = ("import sys; print('Username: Password: ', flush=True); "
                    "user=sys.stdin.buffer.readline().decode().strip(); pwd=sys.stdin.buffer.readline(); "
                    "assert user=='Проверка' and pwd.endswith(b'\\n'); "
                    f"assert len(pwd.strip())=={len(password or b'')}; print('ready')")
            return popen([sys.executable, "-c", code], **kwargs)

        with patch("subprocess.Popen", probe), patch("ibcmd_auth.password_bytes", return_value=password):
            result = base_sessions.autonomous_session_command(agent, action, activity=Mock())
            assert "ready" in result
    with patch("ibcmd_auth.password_bytes", return_value=secret), patch(
        "reader_processes.run_batch", return_value=subprocess.CompletedProcess([], 1, b"", b"error " + secret)
    ):
        try:
            base_sessions.autonomous_session_command(agent, "list", activity=Mock())
        except ValueError as exc:
            assert secret.decode() not in str(exc)
        else:
            raise AssertionError("session failure not reported")


def extension_list_auth():
    folder = Path("platform")
    platform = Mock()
    platform.platform_folder.return_value = folder
    anonymous = dict(kind="file", folder="db", useStandalone=True)
    base = dict(anonymous, user="Tester")
    saved = dict(base, protectedPassword="saved")
    secret = os.urandom(16).hex().encode()
    result = subprocess.CompletedProcess([], 0, b'name: "Example"\n', b"")
    with (patch("standalone.available", return_value=True),
          patch("ibcmd_auth.password_bytes", side_effect=lambda b: secret if b == saved else None),
          patch("reader_processes.run_batch", return_value=result) as run):
        for binding, expected in ((anonymous, None), (base, None), (saved, secret)):
            assert project_setup.list_extensions(platform, binding) == ["Example"]
            args = run.call_args.args[0]
            assert args[1:5] == ["config", "extension", "list", "--db-path=db"]
            assert args[5].startswith("--data=")
            assert args[6:] == (["--user=Tester"] if binding.get("user") else [])
            assert run.call_args.kwargs["password"] == expected
            assert run.call_args.kwargs["timeout"] == project_setup.EXTENSION_TIMEOUT

        standalone.export(folder, saved, Path("out"), extension="Example")
        assert "--user=Tester" in run.call_args.args[0]
        assert run.call_args.kwargs["password"] == secret

        prompt = ("Для выполнения операции требуется аутентификация в информационной базе\n"
                  "Пароль для 'Tester': \n").encode()
        result.stdout = prompt
        assert project_setup.list_extensions(platform, saved) == []
        result.stdout = prompt + b"unexpected output\n"
        try:
            project_setup.list_extensions(platform, saved)
        except ValueError as exc:
            assert "прочитать список" in str(exc)
        else:
            raise AssertionError("Unexpected ibcmd output treated as an empty list")


def server_login(ws, root):
    secret = ' Тест "пароля" ' + os.urandom(16).hex()
    base = {"name": "Server", "kind": "server", "server": "test.invalid:2541", "ref": "Test", "user": "Tester"}
    result = ws.change({"op": "bind", "owner": "main", "revision": ws.state["revision"],
                        "base": dict(base, password=secret)})
    app = result["apps"][-1]
    assert app["base"]["hasPassword"] and "protectedPassword" not in str(result)
    assert secret not in str(result) and secret not in ws.file.read_text("utf8")
    saved = dict(base, passwordFrom=app["id"])
    restored = ws.requested_base(saved)
    for field in ("server", "ref", "user"):
        changed = {field: base[field] + "2"}
        for check, params in ((ws.requested_base, saved), (ibcmd_auth.password_bytes, restored)):
            try:
                check(dict(params, **changed))
            except ValueError:
                pass
            else:
                raise AssertionError("Reused password after changing " + field)
    windows = ws.requested_base(dict(saved, windowsAuth=True))
    assert not windows.get("protectedPassword") and arguments(windows)[-1] == "/WA+"
    popen = subprocess.Popen
    paths = []

    def extension_probe(args, **kwargs):
        assert Path(args[0]).name == "1cv8.exe" and secret not in str((args, kwargs))
        assert kwargs["stdin"] == subprocess.DEVNULL
        directory = Path(kwargs["cwd"])
        assert directory.is_relative_to(ws.runtime)
        log = directory / "designer.log"
        if args[1] == "/@":
            path = Path(args[2])
            paths.append(path)
            assert path.is_relative_to(ws.runtime) and path.stat().st_file_attributes & 0x4000
            command = path.read_text("utf-8-sig")
            assert r"DESIGNER /S test.invalid:2541\Test /N Tester" in command
            assert '/WA- /P "' + secret.replace('"', '""') + '"' in command
        else:
            assert args[1:5] == ["DESIGNER", "/S", r"test.invalid:2541\Test", "/WA+"]
            assert "/N" not in args and "/P" not in args
            command = subprocess.list2cmdline(list(map(str, args[1:])))
        assert "/DumpDBCfgList -AllExtensions /Out " + subprocess.list2cmdline([str(log)]) in command
        assert "/DumpConfigToFiles" not in command
        log.write_bytes("Яблоко\r\nБета\r\n".encode("utf-8-sig"))
        return popen([sys.executable, "-c", "pass"], **kwargs)

    with patch.object(ws.platform, "platform_folder", return_value=root), patch("subprocess.Popen", extension_probe):
        for source in (dict(id=app["id"]), dict(base=dict(saved, windowsAuth=True))):
            result = ws.change(dict(op="listExtensions", revision=ws.state["revision"], **source))
            assert result == dict(extensions=["Бета", "Яблоко"])

    def probe(args, **kwargs):
        assert len(args) == 3 and args[1] == "/@" and secret not in str((args, kwargs))
        path = Path(args[2])
        paths.append(path)
        assert path.stat().st_file_attributes & 0x4000
        command = path.read_text("utf-8-sig")
        assert r"/S test.invalid:2541\Test /N Tester" in command
        assert '/WA- /P "' + secret.replace('"', '""') + '"' in command
        if command.startswith("ENTERPRISE "):
            # Only the probe stays in the test runner's Windows job.
            assert kwargs["creationflags"] & subprocess.CREATE_BREAKAWAY_FROM_JOB
            del kwargs["creationflags"]
        else:
            assert command.startswith("DESIGNER ") and kwargs["creationflags"] == subprocess.CREATE_NO_WINDOW
        return popen([sys.executable, "-c", "pass"], **kwargs)

    with patch.object(ws.platform, "platform_folder", return_value=root), patch("subprocess.Popen", probe):
        for action in ("launch", "debug", "designer", "update", "import", "build"):
            command = command_connection(restored, {"command": action})
            assert ibcmd_auth.password_bytes(command).decode() == secret
        ws.platform.start({"id": app["id"], "base": restored}, [], {"command": "launch"})
        project_setup.export(root, command, root / "export")
    assert len(paths) == 3
    for _ in range(100):
        if not any(path.exists() for path in paths):
            break
        time.sleep(0.02)
    assert not any(path.exists() for path in paths)
    assert secret not in client_auth.redact(restored, "Ошибка " + secret)
    with patch("client_auth.encryption_error", return_value="[WinError 6002]"), patch("subprocess.Popen") as spawn:
        try:
            project_setup.export(root, restored, root / "export")
        except ValueError as exc:
            assert "EFS" in str(exc) and "6002" in str(exc) and secret not in str(exc)
        else:
            raise AssertionError("Launch without EFS")
        spawn.assert_not_called()
    assert not ws.requested_base(dict(base, password="")).get("protectedPassword")


def credentials(root):
    source = root / "work"
    source.mkdir()
    index = root / "profile/workspaces/test.json"
    ws = Workspace(Dump(source), index)
    (root / "db").mkdir()
    (root / "db" / "1Cv8.1CD").touch()
    base = dict(name="Test", kind="file", folder=str(root / "db"), useStandalone=True, user="Тест")
    secret = " Ж" + os.urandom(16).hex()
    try:
        # Synthetic registry entry. No registered infobase is opened.
        ws.state["projects"].append(dict(id="main", kind="configuration", path=str(source), owner="", label="Test"))
        result = ws.change(dict(op="bind", owner="main", base=dict(base, password=secret), revision=0))
        app = result["apps"][0]
        assert app["base"]["hasPassword"] and "protectedPassword" not in str(result)
        for path in (ws.file, ws.index):
            assert secret not in path.read_text("utf8")
    finally:
        ws.close()

    ws = Workspace(Dump(source), index)
    try:
        saved = dict(base, passwordFrom=app["id"])
        restored = ws.requested_base(saved)
        command = command_connection(restored, dict(command="import"))
        assert ibcmd_auth.password_bytes(command).decode() == secret
        for field in ("folder", "user"):
            try:
                ws.requested_base(dict(saved, **{field: base[field] + "2"}))
            except ValueError:
                pass
            else:
                raise AssertionError("Reused password for a different connection")
        try:
            ibcmd_auth.password_bytes(dict(command, user="Other"))
        except ValueError:
            pass
        else:
            raise AssertionError("Reused DPAPI data for a different user")

        (root / "ibcmd.exe").touch()
        popen = subprocess.Popen

        def probe(args, **kwargs):
            assert secret not in str(args) and "env" not in kwargs
            code = ("import sys; print('Password:',flush=True); "
                    "p=sys.stdin.buffer.readline(); assert p.endswith(b'\\n'); "
                    "print('a'*40)")
            return popen([sys.executable, "-c", code], **kwargs)

        with patch("subprocess.Popen", probe):
            assert standalone.run(root, command, "config", "generation-id") == "a" * 40
        failed = subprocess.CompletedProcess([], 1, b"", ("[ERROR] " + secret).encode())
        with patch("reader_processes.run_batch", return_value=failed):
            try:
                standalone.run(root, command, "config", "export")
            except standalone.PlatformFailure as exc:
                assert secret not in str(exc) and secret not in exc.output
            else:
                raise AssertionError("Expected failure")
        for replacement in (os.urandom(16).hex(), ""):
            result = ws.change(dict(op="bind", owner="main", id=app["id"], revision=ws.state["revision"],
                                    base=dict(base, password=replacement)))
            assert bool(result["apps"][0]["base"].get("hasPassword")) == bool(replacement)
            assert (ibcmd_auth.password_bytes(ws.state["apps"][0]["base"]) or b"").decode() == replacement
        windows = connection(dict(base, windowsAuth=True, useStandalone=False))
        assert arguments(windows) == ["/F", base["folder"], "/WA+"]
        server_login(ws, root)
    finally:
        ws.close()


if __name__ == "__main__":
    extension_list_auth()
    session_login()
    prompts()
    if os.name == "nt":
        with tempfile.TemporaryDirectory() as tmp:
            credentials(Path(tmp).resolve())
    print("ibcmd and 1C client authentication OK")

