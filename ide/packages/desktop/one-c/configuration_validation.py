"""MCP validation of saved configuration files, serialized by the workspace writer."""
from collections import deque
import re
from subprocess import TimeoutExpired
from threading import Lock
from xml.etree import ElementTree as ET

from language import tr
from platform1c import arguments, batch
from platform_execution import DesignerBatch
from platform_paths import available, installed, program
from process_log import PlatformFailure
from reader_processes import BatchControl, OperationStopped, check_batch
import standalone


MODULE_TIMEOUT = 600
LOCATION = re.compile(r"\{([^{}\r\n]+?)\((\d{1,9})(?:,\s*\d+)?\)\}\s*:[ \t]*([^\r\n]*)")


def skipped(reason):
    return dict(moduleCheck="notRun", moduleCheckMessage=tr(
        "Загрузка прошла успешно. Модули не проверены. {reason}", {"reason": reason}))


def check_modules(folder, base):
    if not available(folder / program("1cv8")):
        return skipped(tr("Не найден Конфигуратор выбранной платформы"))
    (title, flags), = batch({}, [], {"command": "checkModules"})
    failure = ""
    try:
        output = DesignerBatch().execute(folder, base, arguments(base), title, flags,
                                         timeout=MODULE_TIMEOUT, require_log=True)
    except PlatformFailure as exc:
        output, failure = exc.output, str(exc)
    except TimeoutExpired:
        return skipped(tr("Превышено время ожидания платформы 1С ({timeout} с). Запрос остановлен.",
                          {"timeout": MODULE_TIMEOUT}))
    except OperationStopped:
        return skipped(tr("Операция отменена пользователем"))
    except (OSError, ValueError) as exc:
        return skipped(tr("Не удалось запустить команду · {str}", {"str": str(exc)[:500]}))

    errors, total = [], 0
    for match in LOCATION.finditer(output):
        total += 1
        if len(errors) < 20:
            errors.append(dict(module=match[1][:300], line=int(match[2]), text=match[3].strip()[:500]))
    if total:
        message = tr("Конфигуратор обнаружил ошибки в модулях. Всего ошибок — {count}.", {"count": total})
        return dict(moduleCheck="failed", moduleCheckMessage=message, moduleErrorCount=total, moduleErrors=errors,
                    state="error", failure=dict(stage="modules", message=message))
    if re.search(r"\b(?:лицензи\w*|licen[cs]e\w*)\b", output, re.I):
        return skipped(tr("Проверьте доступность лицензии 1С для Конфигуратора."))
    if failure:
        return skipped(failure[:500])
    return dict(moduleCheck="passed", moduleCheckMessage=tr("Конфигуратор проверил модули. Ошибок нет."),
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


class Validations:
    def __init__(self):
        self.lock = Lock()
        self.active = None
        self.cancelled = deque(maxlen=8)

    def stop(self, key):
        # This request must not wait for the writer held by the running check.
        if not isinstance(key, str) or not 1 <= len(key) <= 64:
            raise ValueError(tr("Неверный запрос редактора"))
        with self.lock:
            if self.active and self.active[0] == key:
                self.active[1].stop()
            else:
                self.cancelled.append(key)
        return {}

    def run(self, workspace, dump, body):
        key = body.get("validationId")
        control = BatchControl()
        with self.lock:
            if key and key in self.cancelled:
                self.cancelled.remove(key)
                control.stop()
            self.active = key, control
        try:
            return control.run(self.validate, workspace, dump, body)
        except OperationStopped:
            return dict(state="cancelled", moduleCheck="notRun", moduleCheckMessage=tr("Операция отменена пользователем"))
        finally:
            with self.lock:
                self.active = None

    @staticmethod
    def validate(workspace, dump, body):
        check_batch()
        try:
            folder = validation_folder(workspace.platform, body.get("version", ""))
            return standalone.validate(folder, dump.root, check_modules=check_modules if body.get("checkModules") is True else None)
        except (OSError, ValueError, IndexError, ET.ParseError) as exc:
            if not body.get("validationId"):
                raise
            from load_references import references
            locations = references(exc, dump, workspace.nested(dump))
            return dict(state="error", failure=dict(stage="load", message=str(exc), **locations), moduleCheck="notRun",
                        moduleCheckMessage=tr("Загрузка не прошла проверку. Исправьте ошибку и повторите проверку модулей."))
