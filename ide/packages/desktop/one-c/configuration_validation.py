"""MCP validation of saved configuration files, with an optional check on a private database."""
from collections import deque
from contextlib import nullcontext
from contextvars import copy_context
import re
from subprocess import TimeoutExpired
from threading import Event, Lock, Thread
from xml.etree import ElementTree as ET

from language import tr
from platform1c import arguments, batch
from platform_execution import DesignerBatch
from platform_paths import available, installed, program
from process_log import PlatformFailure
from reader_processes import BatchControl, OperationStopped, check_batch
from storage import temporary_directory
import standalone


MODULE_TIMEOUT = 600
LOCATION = re.compile(r"\{([^{}\r\n]+?)\((\d{1,9})(?:,\s*\d+)?\)\}\s*:[ \t]*([^\r\n]*)")
MODE = re.compile(r"\(Проверка:[^\r\n]*\)\s*$")
# The whole log of a clean /CheckModules. Another text is never read as success.
SUCCESS = {"Синтаксических ошибок не обнаружено!", "No syntax errors found!"}


def skipped(reason):
    return dict(moduleCheck="notRun", moduleCheckMessage=tr(
        "Загрузка прошла успешно. Модули не проверены. {reason}", {"reason": reason}))


def check_modules(folder, base):
    if not available(folder / program("1cv8")):
        return skipped(tr("Не найден Конфигуратор выбранной платформы"))
    (title, flags), = batch({}, [], {"command": "checkModules"})
    failure = missing = None
    try:
        output = DesignerBatch().execute(folder, base, arguments(base), title, flags,
                                         timeout=MODULE_TIMEOUT, require_log=True)
    except PlatformFailure as exc:
        output = exc.output
        if exc.reason == "missingLog":
            missing = str(exc)
        else:
            failure = str(exc)
    except TimeoutExpired:
        return skipped(tr("Превышено время ожидания платформы 1С ({timeout} с). Запрос остановлен.",
                          {"timeout": MODULE_TIMEOUT}))
    except OperationStopped:
        return skipped(tr("Операция отменена пользователем"))
    except (OSError, ValueError) as exc:
        return skipped(tr("Не удалось запустить команду · {str}", {"str": str(exc)[:500]}))

    errors, seen = [], set()
    for match in LOCATION.finditer(output):
        module, line, text = match[1].strip(), int(match[2]), MODE.sub("", match[3]).strip()
        key = module, line, text
        if key not in seen:
            seen.add(key)
            if len(errors) < 20:
                errors.append(dict(module=module[:300], line=line, text=text[:500]))
    if seen:
        message = tr("Конфигуратор обнаружил ошибки в модулях. Всего ошибок — {count}.", {"count": len(seen)})
        return dict(moduleCheck="failed", moduleCheckMessage=message, moduleErrorCount=len(seen), moduleErrors=errors,
                    state="error", failure=dict(stage="modules", message=message))
    if failure is not None:
        return dict(moduleCheck="failed", moduleCheckMessage=failure,
                    state="error", failure=dict(stage="modules", message=failure))
    unknown = [line.strip() for line in output.splitlines() if line.strip() and line.strip() not in SUCCESS]
    if unknown:
        message = tr("Результат проверки модулей не подтверждён. {text}", {"text": "\n".join(unknown)[:2500]})
        return dict(moduleCheck="unproven", moduleCheckMessage=message)
    if missing:
        return skipped(missing)
    return dict(moduleCheck="passed", moduleCheckMessage=tr("Конфигуратор не сообщил об ошибках в модулях."),
                moduleErrorCount=0, moduleErrors=[])


def validation_folder(platform, version):
    try:
        return platform.version_folder(version)
    except ValueError:
        # The IDE only lists builds with Designer. A standalone installation can still load XML.
        for build, folder in installed("ibcmd").items():
            if not version or build == version or build.startswith(version + "."):
                return folder
        raise


def stopped():
    return dict(state="cancelled", moduleCheck="notRun", moduleCheckMessage=tr("Операция отменена пользователем"))


def failed(stage, exc, **details):
    return dict(state="error", failure=dict(stage=stage, message=str(exc), **details),
                moduleCheck="notRun", moduleCheckMessage=tr("Модули не проверены. {reason}", {"reason": str(exc)}))


def validate(workspace, dump, body, job=None):
    # Plain loads already hold the writer. Only the private database outlives it.
    directory = temporary_directory(prefix="bt-validation-")
    result = {}
    try:
        with workspace.writer if job else nullcontext():
            check_batch()
            if job:
                dump, _, scope = workspace.resolve(body.get("path", "Configuration.xml"))
                if (scope or dump.external or workspace.busy() or not any(
                        p["id"] == "main" and p["kind"] == "configuration"
                        and p["label"] == body.get("projectName", p["label"]) for p in workspace.state["projects"])):
                    raise ValueError(tr("Выберите свободную основную конфигурацию"))
            try:
                folder = validation_folder(workspace.platform, body.get("version", ""))
                if body.get("validationId") and not standalone.available(folder / program("ibcmd")):
                    raise ValueError(tr("В выбранной версии платформы нет ibcmd"))
            except (OSError, ValueError) as exc:
                if not body.get("validationId"):
                    raise
                result = failed("platform", exc)
                return result
            try:
                result, base = standalone.validate(folder, dump.root, directory.name)
            except (OSError, ValueError, IndexError, ET.ParseError) as exc:
                if not body.get("validationId"):
                    raise
                from load_references import references
                result = failed("load", exc, **references(exc, dump, workspace.nested(dump)))
                return result
        if job:
            job.stage = "modules"
            checked = check_modules(folder, base)
            result.update(stopped() if job.control.stopped.is_set() else checked)
        return result
    finally:
        try:
            directory.cleanup()
        except OSError as exc:
            result["cleanupWarning"] = tr("Не удалось удалить временную базу. {reason}", {"reason": str(exc)})


class ModuleValidation:
    def __init__(self, body):
        self.ticket = dict(operationId=body["validationId"], projectName=body.get("projectName"))
        self.control = BatchControl()
        self.stage = "load"
        self.done = Event()

    def run(self, workspace, body):
        try:
            try:
                result = self.control.run(validate, workspace, None, body, self)
            except OperationStopped:
                result = stopped()
            except Exception as exc:
                result = failed(self.stage, exc)
            self.result = dict(self.ticket, **result)
            self.result.setdefault("state", "done")
            workspace.events.completed("/api/validate", body, self.result)
        finally:
            self.done.set()

    def status(self):
        if self.done.is_set():
            return self.result
        return dict(self.ticket, state="running", stage=self.stage)


class Validations:
    def __init__(self):
        self.lock = Lock()
        self.active = None
        self.cancelled = deque(maxlen=8)
        self.jobs = deque(maxlen=8)

    def stop(self, key):
        # This request must not wait for the writer held by the running check.
        if not isinstance(key, str) or not 1 <= len(key) <= 64:
            raise ValueError(tr("Неверный запрос редактора"))
        with self.lock:
            if self.active and self.active[0] == key:
                self.active[1].stop()
            elif self.jobs and self.jobs[-1].ticket["operationId"] == key:
                self.jobs[-1].control.stop()
            else:
                self.cancelled.append(key)
        return {}

    def start(self, workspace, body):
        key = body["validationId"]
        if not isinstance(key, str) or not 1 <= len(key) <= 64:
            raise ValueError(tr("Неверный запрос редактора"))
        with self.lock:
            if any(item.ticket["operationId"] == key for item in self.jobs):
                raise ValueError(tr("Неверный запрос редактора"))
            if self.jobs and not self.jobs[-1].done.is_set():
                raise ValueError(tr("Проверка модулей уже выполняется."))
            job = ModuleValidation(body)
            if key in self.cancelled:
                self.cancelled.remove(key)
                job.control.stop()
            Thread(target=copy_context().run, args=(job.run, workspace, body), daemon=True).start()
            self.jobs.append(job)
            return job

    def status(self, body):
        with self.lock:
            for job in self.jobs:
                if (job.ticket["operationId"] == body.get("operationId")
                        and job.ticket["projectName"] == body.get("projectName")):
                    return job.status()
        raise ValueError(tr("Операция устарела или относится к другому проекту."))

    def run(self, workspace, dump, body):
        key = body.get("validationId")
        control = BatchControl()
        with self.lock:
            if key and key in self.cancelled:
                self.cancelled.remove(key)
                control.stop()
            self.active = key, control
        try:
            return control.run(validate, workspace, dump, body)
        except OperationStopped:
            return stopped()
        finally:
            with self.lock:
                self.active = None
