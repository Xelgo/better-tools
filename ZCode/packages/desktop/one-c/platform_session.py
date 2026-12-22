"""One optional platform session, owned by the current workspace reader."""

from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
import threading
from time import monotonic

import ibcmd_auth
from process_log import PlatformFailure
import reader_processes
from storage import checked, process_env, temporary_directory


_active = ContextVar("platform_session", default=None)
_GENERATION = re.compile(r"(?<![\da-f])[\da-f]{40}(?![\da-f])", re.I)


def active_session(base):
    session = _active.get()
    return session if session and session.matches(base) else None


def identity(base):
    return tuple(os.path.normcase(str(base.get(k, ""))) if k == "folder" else base.get(k)
                 for k in ("kind", "folder", "server", "ref", "version", "useStandalone",
                           "windowsAuth", "user", "protectedPassword"))


@contextmanager
def session_scope(session):
    token = _active.set(session)
    try:
        yield
    finally:
        _active.reset(token)


class DesignerTransport:
    def __init__(self, directory):
        node = os.environ.get("ONEC_NODE") or shutil.which("node")
        if not node:
            raise ValueError("Для постоянного соединения с Конфигуратором требуется Node.js")
        env = process_env(dict(os.environ, ELECTRON_RUN_AS_NODE="1"))
        self.proc = reader_processes.start_service([node, Path(__file__).with_name("designerAgent.cjs")],
                                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                   stderr=subprocess.DEVNULL, cwd=directory, env=env)
        self.replies = Queue()
        threading.Thread(target=self.read, daemon=True, name="designer-agent-replies").start()

    def read(self):
        try:
            with self.proc.stdout as output:
                for line in output:
                    self.replies.put(json.loads(line))
        except (ValueError, OSError):
            pass
        finally:
            self.replies.put(None)

    def request(self, timeout=60, **body):
        reader_processes.check_batch()
        self.proc.stdin.write(json.dumps(body).encode() + b"\n")
        self.proc.stdin.flush()
        deadline = None if timeout is None else monotonic() + timeout
        while deadline is None or monotonic() < deadline:
            reader_processes.check_batch()
            try:
                reply = self.replies.get(timeout=0.05)
            except Empty:
                continue
            if reply is None:
                raise OSError("SSH-транспорт агента 1С завершил работу")
            if "error" in reply:
                raise OSError(reply["error"])
            return reply["messages"]
        raise OSError("Агент 1С не ответил вовремя")

    def close(self):
        reader_processes.stop_service(self.proc)
        self.proc.stdin.close()


class PlatformSession:
    def __init__(self, folder, base):
        self.folder = folder
        self.base = base
        self.key = identity(base)
        self.generations = {}
        self.transport = self.process = None
        self.directory = temporary_directory(prefix="bt-platform-session-")
        self.root = Path(self.directory.name)
        self.files = None
        self.autonomous = bool(base.get("useStandalone"))
        try:
            self.start()
        except BaseException:
            self.close()
            raise

    def matches(self, base):
        return identity(base) == self.key

    def alive(self):
        return self.process is not None and self.process.poll() is None and (
            self.transport is None or self.transport.proc.poll() is None)

    def close(self):
        self.generations.clear()
        transport, self.transport = self.transport, None
        process, self.process = self.process, None
        if transport:
            transport.close()
        if process:
            reader_processes.stop_service(process)
        self.directory.cleanup()

    @property
    def label(self):
        return "Агент ibsrv" if self.autonomous else "Агент Конфигуратора"

    def start(self):
        from platform1c import arguments

        self.transport = DesignerTransport(self.root)
        key = self.root / "host.pem"
        self.transport.request(key=str(key))
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        if self.autonomous:
            if self.base["kind"] != "file":
                raise ValueError("Автономный сервер требует файловую базу")
            self.files = checked(self.root / "users")
            args = [self.folder / "ibsrv.exe", "--name=BetterTools", "--db-path=" + self.base["folder"],
                    "--data=" + str(self.root), "--users-data=" + str(self.files), "--schedule-jobs=no",
                    "--disable-direct-gate", "--disable-http-gate", "--enable-ssh-gate",
                    "--ssh-address=127.0.0.1", f"--ssh-port={port}", "--ssh-host-key=" + str(key)]
        else:
            args = [self.folder / "1cv8.exe", "DESIGNER", *arguments(self.base)[:2], "/AgentMode",
                    "/AgentPort", str(port), "/AgentListenAddress", "127.0.0.1", "/AgentSSHHostKey", key,
                    "/AgentBaseDir", self.root]
        self.process = reader_processes.start_service(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                     stderr=subprocess.DEVNULL, cwd=self.root)
        password = ibcmd_auth.password_bytes(self.base) or b""
        self.transport.request(20, port=port, key=str(key), user=self.base.get("user", ""), password=password.decode())
        self.command("options set --output-format=json --show-prompt=no", 15)
        try:
            self.command("common connect-ib", 30)
        except PlatformFailure as exc:
            if exc.reason != "DesignerAlreadyConnectedToInfoBase":
                raise
        if not self.autonomous:
            users = json.loads((self.root / "agentbasedir.json").read_text("utf-8-sig"))["usersInfo"]
            user, = users
            self.files = checked(self.root / user["dir"])
        if self.files == self.root or not self.files.is_relative_to(self.root):
            raise ValueError("Некорректный рабочий каталог агента Конфигуратора")

    def command(self, command, timeout=600):
        if not self.alive():
            raise OSError("Сеанс агента 1С завершён")
        try:
            replies = self.transport.request(timeout, command=command)
        except (OSError, reader_processes.OperationStopped):
            self.close()
            raise
        messages = []
        failed = False
        reason = None
        for reply in replies:
            body = reply.get("body")
            if isinstance(body, str) and body:
                messages.append(body)
            if reply.get("message"):
                messages.append(reply["message"])
            if reply.get("type") in {"error", "canceled", "cancel", "question"}:
                failed = True
                reason = reply.get("error-type") or reason
            if reply.get("type") == "question" or reply.get("error-type") == "DesignerNotConnectedToInfoBase":
                self.close()
        output = "\n".join(messages).strip()
        if failed or not any(reply.get("type") == "success" for reply in replies):
            raise PlatformFailure(self.label + " · " + (output[-1400:] or "команда не завершена"), output, reason=reason)
        return output

    def cache_generation(self, name, output):
        self.generations.pop(name, None)
        # ibsrv возвращает поколение отдельной строкой, иногда с поясняющим префиксом.
        lines = [line.strip() for line in output.splitlines()
                 if _GENERATION.fullmatch(line.strip()) or re.search(r"generation|поколени", line, re.I)]
        found = _GENERATION.findall("\n".join(lines))
        if len(set(found)) == 1:
            self.generations[name] = found[0].lower()

    def invalidate_generation(self, name):
        if name:
            self.generations.pop(name, None)
        else:
            # Загрузка основной конфигурации может затронуть зависимые расширения.
            self.generations.clear()

    def execute(self, flags, timeout=None):
        if not self.alive():
            raise OSError("Сеанс агента 1С завершён")
        name = option(flags, "-Extension", "")
        if not re.fullmatch(r"\w*", name):
            raise ValueError("Некорректное имя расширения")
        extension = " --extension=" + name if name else ""
        action = flags[0]
        if action == "/GetConfigGenerationID":
            return self.command("config generation-id" + extension, timeout)
        if action == "/UpdateDBCfg":
            self.invalidate_generation(name)
            termination = "force" if option(flags, "-SessionTerminate") == "force" else "disable"
            output = self.command("config update-db-cfg --dynamic-disable --session-terminate=" + termination
                                  + extension, timeout)
            self.cache_generation(name, output)
            return output
        with TemporaryDirectory(dir=self.files, prefix="bt-command-", ignore_cleanup_errors=True) as directory:
            scratch = Path(directory)
            rel = scratch.name
            if action == "/LoadConfigFromFiles":
                self.invalidate_generation(name)
                # Проверенные XML подготовлены на том же томе рабочей области.
                checked(Path(flags[1])).rename(scratch / "input")
                args = " --dir=" + rel + "/input"
                if "-listFile" in flags:
                    shutil.copyfile(option(flags, "-listFile"), scratch / "files.txt")
                    args += " --list-file=" + rel + "/files.txt --partial"
                return self.command("config load-config-from-files" + args + extension, timeout)
            if action != "/DumpConfigToFiles":
                raise ValueError("Команда не поддерживается в постоянном сеансе Конфигуратора")
            target = Path(flags[1])
            dump = scratch / "dump"
            if "-update" in flags or "-GetChanges" in flags:
                dump.mkdir()
                shutil.copyfile(target / "ConfigDumpInfo.xml", dump / "ConfigDumpInfo.xml")
            args = " --dir=" + rel + "/dump"
            if "-ConfigDumpInfoOnly" in flags:
                args += " --config-dump-info-only"
            if "-update" in flags:
                args += " --update"
            if "-GetChanges" in flags:
                args += " --get-changes=" + rel + "/changes.txt"
            output = self.command("config dump-config-to-files" + args + extension, timeout)
            if dump.is_dir():
                if target.exists():
                    shutil.copytree(dump, target, dirs_exist_ok=True)
                else:
                    dump.rename(checked(target))
            if "-GetChanges" in flags and (scratch / "changes.txt").is_file():
                shutil.copyfile(scratch / "changes.txt", option(flags, "-GetChanges"))
            return output


def option(flags, key, default=None):
    return flags[flags.index(key) + 1] if key in flags else default


class WorkspaceConnection:
    def __init__(self, events):
        self.events = events
        self.lock = threading.Lock()
        self.session = None
        self.closed = False

    def ensure(self, folder, base, *, current=None):
        from project_setup import generation_id

        with self.lock:
            if self.closed or current is not None and not current():
                return None
            if self.session and self.session.matches(base) and self.session.alive():
                return self.session
            self.release()
            try:
                self.session = PlatformSession(folder, base)
                with session_scope(self.session):
                    generation_id(folder, base, "", None, base["name"], timeout=15)
                self.events.add("info", "1С", self.session.label + " · открыто постоянное соединение с основной базой")
                return self.session
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                self.release()
                self.events.add("warning", "1С", "Не удалось удержать соединение с основной базой. Используется пакетный режим.", str(exc))
            except BaseException:
                self.release()
                raise
            return None

    def release(self):
        session, self.session = self.session, None
        if session:
            session.close()

    def pause(self):
        with self.lock:
            self.release()

    def close(self):
        with self.lock:
            self.closed = True
            self.release()
