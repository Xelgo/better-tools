"""One optional platform session, owned by the current workspace reader."""

from language import localized, tr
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
from uuid import UUID, uuid4
from xml.etree import ElementTree as ET

import client_auth
import ibcmd_auth
import server_database
from platform_paths import executable, program
from process_log import PlatformFailure
import reader_processes
from storage import checked, process_env, process_temp, temporary_directory


_active = ContextVar("platform_session", default=None)
_GENERATION = re.compile(r"(?<![\da-f])[\da-f]{40}(?![\da-f])", re.I)


def java_environment():
    """ibsrv 8.5 starts Java from JAVA_HOME only. Set it from the installed java when the user has not."""
    if os.environ.get("JAVA_HOME"):
        return None
    java = shutil.which("java")
    if not java:
        return None
    home = Path(java).resolve().parent.parent
    # /usr/bin/java на macOS может быть заглушкой, а не ссылкой на установленную Java.
    if not any((home / "lib" / name).is_file() for name in ("modules", "rt.jar")):
        return None
    return dict(os.environ, JAVA_HOME=str(home))


def loading_issues(body):
    # 1С 将具体的文件错误放在 ConfigFilesError 的数组中，顶层通常只有通用提示。
    if not isinstance(body, list):
        return
    for item in body:
        if not isinstance(item, dict) or item.get("type") != "loading-issue":
            continue
        issue = item.get("body")
        if isinstance(issue, dict) and isinstance(issue.get("message"), str):
            yield issue["message"]


def import_failure(label, base, name, scratch, error):
    # 在删除临时目录和日志隐藏绝对路径之前，保留 XML 根目录下的相对路径。
    output = error.output
    for prefix in (scratch.as_posix(), "local:///" + scratch.name):
        output = output.replace(prefix + "/input/", "")
    output = output.replace(str(scratch / "input") + os.sep, "")
    output = (server_database.diagnostic(base, output) if server_database.autonomous(base)
              else client_auth.redact(base, output))
    context = tr("Расширение {name}", {'name': name}) if name else tr("Основная конфигурация")
    if error.reason:
        context += " · " + error.reason
    details = [context, output[:2400] + ("…" if len(output) > 2400 else "")]
    listing = scratch / "files.txt"
    try:
        if listing.is_file():
            files = listing.read_text("utf-8-sig").splitlines()
            details.append(tr("Список частичной загрузки · файлов {len}", {'len': format(len(files))}))
            details.extend(files[:20])
            if len(files) > 20:
                details.append(tr("… ещё {value}", {'value': format(len(files) - 20)}))
    except (OSError, UnicodeError):
        details.append(tr("Не удалось прочитать список файлов"))
    return PlatformFailure(label + " · " + (output[:1400] or tr("команда не завершена")), output,
                           reason=error.reason, details="\n".join(details))


def active_session(base):
    session = _active.get()
    return session if session and session.matches(base) else None


def identity(base):
    database = base.get("database") or {}
    key = tuple(os.path.normcase(str(base.get(k, ""))) if k == "folder" else base.get(k)
                 for k in ("kind", "folder", "server", "ref", "version", "useStandalone",
                           "windowsAuth", "user", "protectedPassword"))
    if server_database.autonomous(base):
        key += tuple(database.get(k) for k in (*server_database.IDENTITY, "isolated", "protectedPassword"))
    return key


@contextmanager
def session_scope(session):
    token = _active.set(session)
    try:
        yield
    finally:
        _active.reset(token)


class DesignerTransport:
    def __init__(self, directory):
        node = executable("node", os.environ.get("ONEC_NODE"))
        env = process_env(dict(os.environ, ELECTRON_RUN_AS_NODE="1"))
        self.proc = reader_processes.start_service([node, Path(__file__).with_name("designerAgent.cjs")],
                                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                   stderr=subprocess.DEVNULL, cwd=directory, env=env)
        self.replies = Queue()
        self.request_lock = threading.Lock()
        threading.Thread(target=localized(self.read), daemon=True, name="designer-agent-replies").start()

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
        with self.request_lock:
            return self._request(timeout, body)

    def _request(self, timeout, body, *, cancellable=True):
        if cancellable:
            reader_processes.check_batch()
        self.proc.stdin.write(json.dumps(body).encode() + b"\n")
        self.proc.stdin.flush()
        deadline = None if timeout is None else monotonic() + timeout
        while deadline is None or monotonic() < deadline:
            if cancellable:
                reader_processes.check_batch()
            try:
                reply = self.replies.get(timeout=0.05)
            except Empty:
                continue
            if reply is None:
                raise OSError(tr("SSH-транспорт агента 1С завершил работу"))
            if "error" in reply:
                raise OSError(reply["error"])
            return reply["messages"]
        raise OSError(tr("Агент 1С не ответил вовремя"))

    def disconnect(self):
        # The SSH channel has one reply queue. Never consume another command's
        # reply or wait behind a stalled operation during IDE shutdown.
        if not self.request_lock.acquire(blocking=False):
            return
        try:
            # An idle session still needs cleanup if the caller cancelled its batch.
            self._request(3, {"command": "common disconnect-ib"}, cancellable=False)
        except OSError:
            pass  # Fall back to stopping the process if the agent is unavailable.
        finally:
            self.request_lock.release()

    def close(self):
        reader_processes.stop_service(self.proc)
        self.proc.stdin.close()


class PlatformSession:
    def __init__(self, folder, base):
        self.folder = folder
        self.base = base
        self.key = identity(base)
        self.generations = {}
        self.debug_client_sessions = {}  # Сеанс отладки и процесс клиента, запущенного IDE.
        self.debug_clients_lock = threading.Lock()
        self.transport = self.process = None
        self.ib_connected = False
        self.directory = temporary_directory(prefix="bt-platform-session-")
        self.root = Path(self.directory.name)
        self.files = None
        self.autonomous = bool(base.get("useStandalone"))
        self.client_url = self.debug_url = None
        self.debug_alias = "BetterTools"
        try:
            temp = self.root / "tmp"
            temp.mkdir()
            with process_temp(str(temp)):
                self.start()
        except BaseException:
            self.close()
            raise

    def matches(self, base):
        return identity(base) == self.key

    def alive(self):
        process, transport = self.process, self.transport
        return process is not None and process.poll() is None and (transport is None or transport.proc.poll() is None)

    def close(self, *, abort=False):
        self.generations.clear()
        transport, self.transport = self.transport, None
        process, self.process = self.process, None
        with self.debug_clients_lock:
            self.debug_client_sessions.clear()
        if transport:
            # Both agents must release the base before their processes stop.
            # Designer finalizes ConfigCacheStorage during this handshake.
            if self.ib_connected and not abort and process and process.poll() is None:
                transport.disconnect()
            self.ib_connected = False
            transport.close()
        if process:
            reader_processes.stop_service(process)
        self.directory.cleanup()

    def remember_debug_client(self, session_id, client=None):
        try:
            uid = str(UUID(session_id))
        except ValueError:
            return
        with self.debug_clients_lock:
            if self.alive():
                # Первый владелец: сеанс, замеченный до запуска клиента, ему не принадлежит.
                self.debug_client_sessions.setdefault(uid, client)

    def terminate_debug_clients(self, activity, *, finished_only=False):
        from base_sessions import autonomous_session_command

        with self.debug_clients_lock:
            clients = dict(self.debug_client_sessions)
        sessions = sorted(clients)
        if finished_only:
            # Для агента: только сеанс клиента IDE, процесс которого завершился. Если у процесса
            # несколько сеансов, неизвестно, какой из них жив: не трогаем ни один.
            owners = list(clients.values())
            sessions = [uid for uid in sessions if clients[uid] is not None
                        and clients[uid].poll() is not None and owners.count(clients[uid]) == 1]
        for uid in sessions:
            # HTTP 客户端退出后 ibsrv 仍可能保留会话，按调试器记录的 ID 清理。
            autonomous_session_command(self, "terminate", "--session=" + uid, activity=activity)
            with self.debug_clients_lock:
                self.debug_client_sessions.pop(uid, None)

    @property
    def label(self):
        return tr("Агент ibsrv") if self.autonomous else tr("Агент Конфигуратора")

    def start(self):
        from platform1c import arguments

        db_password = None
        if server_database.autonomous(self.base):
            server_database.validate_stock(self.base, "ibsrv")
            database, db_password = server_database.parameters(self.base)
        elif self.autonomous:
            database = ["--db-path=" + self.base["folder"]]
        self.transport = DesignerTransport(self.root)
        key = self.root / "host.pem"
        self.transport.request(key=str(key))
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
            if self.autonomous:
                args = self.autonomous_arguments(port, key, database)
            else:
                args = [self.folder / program("1cv8"), "DESIGNER", *arguments(self.base)[:2], "/AgentMode",
                        "/AgentPort", str(port), "/AgentListenAddress", "127.0.0.1", "/AgentSSHHostKey", key,
                        "/AgentBaseDir", self.root]
        stdin = subprocess.PIPE if db_password is not None else subprocess.DEVNULL
        self.process = reader_processes.start_service(args, stdin=stdin, stderr=subprocess.DEVNULL,
                                                     stdout=subprocess.PIPE if self.autonomous else subprocess.DEVNULL,
                                                     cwd=self.root,
                                                     env=java_environment() if self.autonomous else None)
        if db_password is not None:
            with self.process.stdin as stream:
                stream.write(db_password + b"\n")
        if self.autonomous:
            self.wait_autonomous_ready(self.process)
        password = ibcmd_auth.password_bytes(self.base) or b""
        # 读取器的默认等待涵盖代理启动重试、SSH 认证及通道打开。
        self.transport.request(port=port, key=str(key), user=self.base.get("user", ""), password=password.decode())
        self.command("options set --output-format=json --show-prompt=no", 20)
        try:
            self.command("common connect-ib", 30)
        except PlatformFailure as exc:
            if exc.reason != "DesignerAlreadyConnectedToInfoBase":
                raise
        # The base is held even if the subsequent file root probe fails.
        self.ib_connected = True
        if self.autonomous:
            self.files = self.autonomous_file_root(self.files)
        else:
            users = json.loads((self.root / "agentbasedir.json").read_text("utf-8-sig"))["usersInfo"]
            user, = users
            self.files = checked(self.root / user["dir"])
        if self.files == self.root or not self.files.is_relative_to(self.root):
            raise ValueError(tr("Некорректный рабочий каталог агента Конфигуратора"))

    def autonomous_file_root(self, users):
        # ibsrv 为命名用户提供独立的 SFTP 根目录，实际目录名由平台决定。
        name = "bt-files-" + uuid4().hex
        self.transport.request(20, probe=name)
        markers = list(users.rglob(name))
        if len(markers) != 1:
            raise ValueError(tr("Не удалось определить рабочий каталог пользователя агента ibsrv"))
        marker = checked(markers[0])
        marker.rmdir()
        return marker.parent

    def autonomous_arguments(self, ssh_port, key, database):
        self.files = checked(self.root / "users")
        with socket.socket() as http, socket.socket() as debug, socket.socket() as monitor:
            http.bind(("127.0.0.1", 0))
            debug.bind(("127.0.0.1", 0))
            monitor.bind(("127.0.0.1", 0))
            http_port, debug_port = http.getsockname()[1], debug.getsockname()[1]
            monitor_port = monitor.getsockname()[1]
        self.client_url = f"http://127.0.0.1:{http_port}"
        self.debug_url = f"http://127.0.0.1:{debug_port}"
        return [self.folder / program("ibsrv"), "--name=" + self.debug_alias, *database,
                "--data=" + str(self.root), "--users-data=" + str(self.files), "--schedule-jobs=no",
                "--disable-direct-gate", "--enable-http-gate", "--http-address=127.0.0.1", f"--http-port={http_port}",
                "--debug=http", "--debug-address=127.0.0.1", f"--debug-port={debug_port}",
                "--monitor-address=127.0.0.1", f"--monitor-port={monitor_port}",
                "--enable-ssh-gate", "--ssh-address=127.0.0.1", f"--ssh-port={ssh_port}", "--ssh-host-key=" + str(key)]

    @staticmethod
    def wait_autonomous_ready(process):
        ready = threading.Event()
        no_java = threading.Event()

        def read():
            with process.stdout as output:
                for line in output:
                    if line.rstrip().endswith(b" Stand-alone Server ready."):
                        ready.set()
                    # Без Java ibsrv не завершается и не сообщает о готовности.
                    elif b"Unable to start process" in line and b"-Dconsole=none" in line:
                        no_java.set()

        # SSH 端口可能先于数据库可用，须等待 ibsrv 的就绪消息并持续读取管道。
        threading.Thread(target=localized(read), daemon=True, name="ibsrv-output").start()
        deadline = monotonic() + 60
        while not ready.wait(0.1):
            reader_processes.check_batch()
            if no_java.is_set():
                raise OSError(tr("Автономный сервер не смог запустить Java. Установите Java, укажите её папку "
                              "в переменной JAVA_HOME и перезапустите IDE"))
            code = process.poll()
            if code is not None:
                raise OSError(tr("Автономный сервер завершился до готовности (код {code})", {'code': format(code)}))
            if monotonic() >= deadline:
                raise OSError(tr("Автономный сервер не сообщил о готовности за 60 секунд"))

    def command(self, command, timeout=600):
        if not self.alive():
            raise OSError(tr("Сеанс агента 1С завершён"))
        try:
            replies = self.transport.request(timeout, command=command)
        except (OSError, reader_processes.OperationStopped):
            self.close(abort=True)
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
            kind = reply.get("type")
            # 配置器将代次放在成功响应的数组里，其他记录只是数据库结构变更说明。
            if kind == "success" and isinstance(body, list) and command.startswith("config update-db-cfg "):
                for item in body:
                    if isinstance(item, dict) and item.get("type") == "generation-id":
                        value = item.get("body")
                        if isinstance(value, str) and _GENERATION.fullmatch(value):
                            messages.append(value)
            if kind == "error":
                messages.extend(loading_issues(body))
            if kind in {"error", "canceled", "cancel", "question"}:
                failed = True
                reason = reply.get("error-type") or reason or (kind if kind in {"canceled", "cancel"} else None)
            if kind == "question" or reply.get("error-type") == "DesignerNotConnectedToInfoBase":
                self.close(abort=True)
        output = "\n".join(messages).strip()
        if failed or not any(reply.get("type") == "success" for reply in replies):
            raise PlatformFailure(self.label + " · " + (output[-1400:] or tr("команда не завершена")), output, reason=reason)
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
        # На 8.3.27.2214 и 8.5.1.1529 после удаления из cf заимствованного справочника
        # поколение расширения и версии объектов в ConfigDumpInfo остались прежними.
        # Клиент перестал видеть собственный справочник расширения. Повторный запрос
        # поколения не проверяет применимость расширения к новой cf. См. #22.
        # 文件库锁只在当前会话内有效。写入时仅丢弃目标代次，关闭会话时清空全部。
        self.generations.pop(name, None)

    def execute(self, flags, timeout=None):
        if not server_database.autonomous(getattr(self, "base", {})):
            return self._execute(flags, timeout)
        try:
            output = self._execute(flags, timeout)
        except PlatformFailure as exc:
            from infobase_sync import requires_full_dump

            output = server_database.diagnostic(self.base, exc.output)
            details = server_database.diagnostic(self.base, exc.details) if exc.details else output
            message = server_database.problem(exc.output, reading=False)
            error = server_database.work_error("ibsrv", message or tr("Платформа отклонила команду. Проверьте состояние базы."))
            reason = "FullExportRequired" if requires_full_dump(exc.output) else exc.reason
            safe_reason = reason if reason in ("FullExportRequired", "ExtensionNotFound") else None
            summary = (str(error) + "\n" + output[-1400:]).strip()
            raise PlatformFailure(summary, output, reason=safe_reason, details=details[-4000:]) from None
        except (OSError, subprocess.TimeoutExpired):
            if flags[0] in ("/LoadConfigFromFiles", "/UpdateDBCfg"):
                if not self.alive():
                    message = (tr("Сервер завершился во время загрузки. Проверьте состояние базы.")
                               if flags[0] == "/LoadConfigFromFiles" else tr("Сервер завершился во время применения. Проверьте состояние базы."))
                else:
                    message = tr("Не удалось завершить запись. Проверьте состояние базы.")
                raise server_database.work_error("ibsrv", message) from None
            raise server_database.hold_error() from None
        except ValueError as exc:
            raise server_database.work_error("ibsrv", server_database.diagnostic(self.base, str(exc))) from None
        if flags[0] == "/GetConfigGenerationID":
            values = set(_GENERATION.findall(output))
            if len(values) != 1:
                raise server_database.work_error("ibsrv", tr("Не удалось прочитать поколение конфигурации."))
            return values.pop()
        return ""

    def _execute(self, flags, timeout):
        if not self.alive():
            raise OSError(tr("Сеанс агента 1С завершён"))
        name = option(flags, "-Extension", "")
        if not re.fullmatch(r"\w*", name):
            raise ValueError(tr("Некорректное имя расширения"))
        extension = " --extension=" + name if name else ""
        action = flags[0]
        if action == "/GetConfigGenerationID":
            return self.command("config generation-id" + extension, timeout)
        if action == "/UpdateDBCfg":
            self.invalidate_generation(name)
            force = option(flags, "-SessionTerminate") == "force" and not server_database.autonomous(self.base)
            termination = "force" if force else "disable"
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
                result_dir = option(flags, "-UpdateConfigDumpInfo")
                if result_dir:
                    args += " --update-config-dump-info"
                try:
                    output = self.command("config load-config-from-files" + args + extension, timeout)
                except PlatformFailure as exc:
                    raise import_failure(self.label, self.base, name, scratch, exc) from exc
                if result_dir:
                    # 两种代理都在导入目录生成索引。仅交给本次更新，应用成功后才能发布。
                    index = checked(scratch / "input" / "ConfigDumpInfo.xml")
                    if not index.is_file():
                        raise ValueError(tr("Агент не вернул ConfigDumpInfo.xml после загрузки"))
                    index.rename(checked(result_dir / "ConfigDumpInfo.xml"))
                return output
            if action != "/DumpConfigToFiles":
                raise ValueError(tr("Команда не поддерживается в постоянном сеансе Конфигуратора"))
            target = Path(flags[1])
            dump = scratch / "dump"
            args = " --dir=" + rel + "/dump"
            if "-update" in flags or "-GetChanges" in flags:
                if self.autonomous:
                    # ibsrv 要求导出目录为空。基准文件必须单独传入，不能当作本次返回的索引。
                    (target / "ConfigDumpInfo.xml").rename(scratch / "base.xml")
                    args += " --config-dump-info-for-changes=" + rel + "/base.xml"
                else:
                    dump.mkdir()
                    shutil.copyfile(target / "ConfigDumpInfo.xml", dump / "ConfigDumpInfo.xml")
            if "-listFile" in flags:
                shutil.copyfile(option(flags, "-listFile"), scratch / "objects.txt")
                args += " --list-file=" + rel + "/objects.txt --ignore-unresolved-refs"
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
    def __init__(self, events, extension_paths=None):
        self.events = events
        self.extension_paths = extension_paths
        self.lock = threading.Lock()
        self.session = None
        # База открытого или открываемого сеанса.
        self.base = None
        self.closed = False

    def ensure(self, folder, base, *, current=None, on_connect=None):
        from project_setup import generation_id

        if not self.lock.acquire(blocking=False):
            if on_connect:
                on_connect()
                on_connect = None
            # 用户可取消等待，工作区后台启动的连接继续运行。
            while not self.lock.acquire(timeout=0.1):
                reader_processes.check_batch()
        try:
            reader_processes.check_batch()
            if self.closed or current is not None and not current():
                return None
            if session := self._matching_session(base):
                return session
            if on_connect:
                on_connect()
            self.release()
            self.base = base
            # Сохранение могло снять флажок до того, как база стала видна.
            if current is not None and not current():
                self.release()
                return None
            try:
                self.session = PlatformSession(folder, base)
                with session_scope(self.session):
                    generation_id(folder, base, "", None, base["name"], timeout=20)
                    if base["kind"] == "file" and self.extension_paths:
                        self.warm_extensions(folder, base)
                self.events.add("info", tr("1С"), tr("{label} · открыто постоянное соединение с базой", {'label': self.session.label}))
                return self.session
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                self.release()
                if server_database.autonomous(base):
                    if isinstance(exc, server_database.WorkError):
                        raise
                    raise server_database.hold_error() from None
                self.events.add("warning", tr("1С"), tr("Не удалось удержать соединение с базой. Используется пакетный режим."), str(exc))
            except BaseException:
                self.release()
                raise
            return None
        finally:
            self.lock.release()

    def warm_extensions(self, folder, base):
        from platform1c import extension_name
        from project_setup import generation_id

        # Имя проекта в дереве может отличаться от имени расширения в ИБ.
        # Пока читаются поколения, первая операция ждёт освобождения блокировки соединения.
        for path in self.extension_paths(base):
            try:
                name = extension_name(path)
                generation_id(folder, base, name, None, name, timeout=20)
            except (OSError, ValueError, ET.ParseError) as exc:
                # Новое расширение может ещё отсутствовать в ИБ. Рабочий сеанс
                # сохраняем, а штатная проверка при обновлении повторит запрос.
                if not self.session.alive():
                    raise
                self.events.add("warning", tr("1С"), tr("Не удалось заранее проверить версию расширения в базе · {name}", {'name': path.name}),
                                str(exc))

    def _matching_session(self, base):
        session = self.session
        return session if session and session.matches(base) and session.alive() else None

    def connected(self, base):
        with self.lock:
            return self._matching_session(base)

    def release(self):
        session, self.session = self.session, None
        try:
            if session:
                session.close()
        finally:
            # Пока процесс закрывается, он держит файл базы. Другие потоки должны ждать.
            self.base = None

    def pause(self):
        with self.lock:
            self.release()

    def close(self, *, blocking=True):
        if not self.lock.acquire(blocking=blocking):
            return
        try:
            self.closed = True
            self.release()
        finally:
            self.lock.release()
