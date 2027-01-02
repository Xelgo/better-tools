"""Create and run better tools workspaces from a terminal or an agent."""
import argparse
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "ide/packages/desktop/one-c"))
import proxy
from platform_paths import executable
from storage import prepare_private_dir, profile, root_key, runtime, workspace_path, workspace_scope
from workspace_mcp import client_config, reader_lock, settings


def ready(config, port):
    connection = HTTPConnection("127.0.0.1", port, timeout=0.3)
    try:
        # Windows 在拒绝本机连接前可能重试数秒。只有建立连接后才判断服务身份。
        try:
            connection.connect()
        except (ConnectionRefusedError, TimeoutError):
            return False
        connection.sock.settimeout(5)
        connection.request("GET", "/api/mcp")
        response = connection.getresponse()
        if response.status == 200 and json.loads(response.read(65536)) == config:
            return True
    except (HTTPException, OSError, ValueError):
        pass
    finally:
        connection.close()
    raise ValueError(f"Порт {port} занят другим сервером. Проверьте настройки рабочей области.")


def analyzer_status(installer):
    """Read-only. Avoid rehashing a shared install every time settings open."""
    from bsl_install import VERSION
    from storage import checked
    state = message = ""
    if os.environ.get("ONEC_NO_LSP"):
        state, message = "disabled", "Анализатор отключён переменной ONEC_NO_LSP."
    elif os.environ.get("ONEC_BSL_ANALYZER"):
        state, message = "override", "Файл анализатора задан переменной ONEC_BSL_ANALYZER."
    elif not installer.asset:
        state, message = "unsupported", f"Для этой системы нет готовой сборки BSL Analyzer {VERSION}."
    else:
        try:
            file = checked(installer.path)
            state = "installed" if file.exists() or installer.previous() else "missing"
            if file.exists() and (not file.is_file() or file.stat().st_size != installer.asset.size):
                raise ValueError("Размер файла не совпадает с выпуском. Переместите файл из папки установки и повторите попытку.")
        except (OSError, ValueError) as exc:
            state, message = "damaged", f"{exc}\n{installer.path}"
    return dict(state=state, message=message, version=VERSION, size=installer.asset.size if installer.asset else 0)


def analyzer(root, install):
    from bsl_install import AnalyzerInstall
    folder = runtime(root)
    installer = AnalyzerInstall(folder)
    status = analyzer_status(installer)
    if not install:
        return status
    if not installer.available():
        raise ValueError(status["message"])
    last = None

    def report(snapshot):
        nonlocal last
        if snapshot["state"] != "running":
            return
        step = snapshot["process"]["steps"][-1]
        progress = dict(step=step["title"], percent=step.get("percent"), done=step.get("received", 0),
                        total=step.get("size", 0))
        if progress != last:
            last = progress
            print(json.dumps(dict(progress=progress)), flush=True)

    prepare_private_dir(folder)
    with workspace_scope(SimpleNamespace(runtime=folder)):
        installer.install(notify=report)
    print(json.dumps(analyzer_status(installer)))


def start(root, config, port):
    sys.path.insert(0, str(BASE / "packaging"))
    from desktop import desktop_executable
    repo = BASE / "ide"
    desktop = repo / "packages/desktop"
    if not (desktop / "out/main/index.js").is_file():
        raise ValueError("IDE не собрана. Сначала соберите ide/packages/desktop.")
    executable = desktop_executable(repo)
    user_data = profile() / "windows" / root_key(root)[:24]
    # A pipe would break when the script exits and the IDE keeps running.
    with tempfile.TemporaryFile(dir=prepare_private_dir(runtime(root))) as output:
        process = subprocess.Popen(
            [executable, desktop], cwd=repo,
            env=dict(os.environ, ZCODE_1C_ROOT=str(root), ZCODE_DESKTOP_USER_DATA_DIR=str(user_data)),
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        deadline = time.monotonic() + 60
        while not ready(config, port):
            try:
                code = process.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                if time.monotonic() >= deadline:
                    raise ValueError("Сервер MCP не запустился. Проверьте окно IDE и настройки порта.")
                continue
            size = output.seek(0, os.SEEK_END)
            output.seek(max(0, size - 8192))
            lines = output.read().decode("utf-8", errors="replace").splitlines()
            print(f"IDE завершила работу до запуска MCP (код {code}).", *lines[-8:], sep="\n", file=sys.stderr)
            raise SystemExit(code or 1)


def run_adapter(command):
    # Only the launcher owns the write end. Even a forced exit gives Node EOF on Windows and Unix.
    with subprocess.Popen(command, stdin=subprocess.PIPE) as child:
        def forward():
            try:
                with child.stdin as target:
                    while data := os.read(sys.stdin.fileno(), 65536):
                        target.write(data)
                        target.flush()
            except (OSError, ValueError):
                # The client or the adapter closed its pipe.
                pass

        # The adapter can fail to start while the client is still waiting for its first answer.
        threading.Thread(target=forward, daemon=True).start()
        try:
            return child.wait()
        except KeyboardInterrupt:
            child.kill()
            raise


def main():
    os.environ.setdefault("ZCODE_DATA_BASE_DIR", str(BASE / ".profile"))
    parser = argparse.ArgumentParser(description="Рабочие области better tools и подключение MCP")
    commands = parser.add_subparsers(dest="action", required=True)
    for action, description in (
        ("create", "Создать новую папку и назначить порт MCP"),
        ("settings", "Показать или изменить настройки рабочей области"),
        ("start", "Открыть окно IDE и дождаться готовности MCP"),
        ("serve", "Запустить сервер без окна до Ctrl+C"),
        ("config", "Получить JSON подключения для MCP-клиента"),
        ("mcp", "Подключиться по stdio или запустить автономный сервер"),
        ("analyzer", "Проверить или скачать BSL Analyzer для всех рабочих областей"),
    ):
        command = commands.add_parser(action, help=description, description=description)
        command.add_argument("root", type=Path, help="Папка рабочей области")
        if action in ("create", "settings", "start", "serve"):
            command.add_argument("--port", type=int, help="Сохранить порт MCP (1–65535)")
            toggle = command.add_mutually_exclusive_group()
            toggle.add_argument("--enable", dest="enabled", action="store_true", default=None, help="Включить MCP")
            if action in ("create", "settings"):
                command.add_argument("--hash-threads", type=int, help="Число потоков SHA-256 (1–32)")
                command.add_argument("--designer-password-in-args", action=argparse.BooleanOptionalAction,
                                     help="Передавать пароль 1С в командной строке пакетного Конфигуратора. "
                                          "Пароль может попасть в системный журнал.")
                toggle.add_argument("--disable", dest="enabled", action="store_false", help="Отключить MCP")
        if action in ("start", "serve"):
            command.add_argument("--create", action="store_true", help="Создать папку, если её ещё нет")
        if action == "analyzer":
            command.add_argument("--install", action="store_true", help="Скачать официальный выпуск с GitHub")
        if action == "settings":
            command.add_argument("--forget", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = args.root.resolve()
    if getattr(args, "forget", False):
        settings(workspace_path(root), forget=True)
        return {}
    create = args.action == "create" or getattr(args, "create", False) and not root.exists()
    if create:
        try:
            root.mkdir(parents=True)
        except FileExistsError:
            raise ValueError("Такая папка уже есть. Используйте «Добавить» или измените название.") from None
    elif not root.is_dir():
        raise ValueError(f"Нет папки рабочей области: {root}")
    root = workspace_path(root)
    if args.action == "analyzer":
        return analyzer(root, args.install)
    in_args = getattr(args, "designer_password_in_args", None)
    if create and in_args is None:
        in_args = False
    try:
        options = settings(root, getattr(args, "port", None), getattr(args, "enabled", None),
                           hash_threads=getattr(args, "hash_threads", None),
                           designer_password_in_args=in_args)
    except (ValueError, OSError, sqlite3.Error):
        if create:
            root.rmdir()
        raise
    if args.action in ("create", "settings"):
        return options
    if not options["enabled"]:
        raise ValueError("MCP отключён. Включите его командой settings с параметром --enable.")
    port = options["port"]
    config = client_config(root, port)
    if args.action == "config":
        return config
    if args.action == "serve":
        import app
        app.reader_processes.bind_reader_lifetime()
        app.run(root)
        return
    running = ready(config, port)
    if args.action == "mcp":
        server = config["mcpServers"]["better-tools"]
        script, url, key = server["args"]
        returncode = run_adapter([executable(server["command"]), script, url if running else root, key])
        raise SystemExit(returncode)
    if not running:
        with reader_lock(root):
            pass
        start(root, config, port)
    return config


if __name__ == "__main__":
    try:
        proxy.receive(sys.argv)
        result = main()
        if result is not None:
            print(json.dumps(result, ensure_ascii=True, indent=2))
    except (OSError, ValueError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        pass
