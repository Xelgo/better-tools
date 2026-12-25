"""One writer in the platform queue. Published snapshots never change during an HTTP read."""

import re
import time

from reader_processes import BatchControl


CACHE_ERROR = re.compile("Ошибка формата потока|Нарушена целостность структуры конфигурации", re.I)
CACHE_HINT = ('\nЭта команда только читает базу. Возможно, на этом компьютере повреждён локальный кеш базы. '
              'Закройте все программы 1С, очистите кеш этой базы и откройте её в Конфигураторе. '
              'Если ошибка повторится, проверяйте копию базы, а не саму базу. '
              'Подробнее в руководстве, раздел "Ошибка формата потока".')


def cache_hint(output):
    """An explanation for a failed command that only reads the base."""
    return CACHE_HINT if CACHE_ERROR.search(output) else ""


class PlatformFailure(ValueError):
    """Keep the original 1C diagnostic available until session details have been extracted."""

    def __init__(self, message, output, *, reason=None, details=""):
        super().__init__(message)
        self.output = output
        self.reason = reason
        self.details = details


def command_name(flags, standalone):
    # Only operation names from the fixed plan. Never include connection arguments or paths.
    if standalone:
        parts = list(flags[:2])
        if len(flags) > 2 and flags[2] in ("info", "all-extensions", "files"):
            parts.append(flags[2])
        if flags[:3] == ["config", "import", "files"]:
            parts.extend(["--partial", "--archive"])
        return "ibcmd " + " ".join(parts)
    switches = ("/UpdateDBCfg", "-Extension", "-Archive", "-listFile", "-partial", "-AllExtensions", "-ConfigDumpInfoOnly",
                "-ConfigLogicalIntegrity", "-LogIntegrity", "-TestOnly", "-UpdateConfigDumpInfo")
    command = "1cv8 DESIGNER " + " ".join([flags[0], *(f for f in flags[1:] if f in switches)])
    return command + (" -SessionTerminate force" if "-SessionTerminate" in flags else "")


class ProcessLog:
    def __init__(self, publish, title, total, previous=None):
        previous = previous or {}
        self.control = BatchControl()
        self.publish = publish
        self.title = title
        self.started = previous.get("started", time.time())
        self.total = previous.get("total", 0) + total
        self.completed = previous.get("done", 0) + total
        self.done = previous.get("done", 0)
        self.steps = list(previous.get("steps", []))
        self.merged_projects = previous.get("mergedProjects", [])
        self.current = None
        self.last_report = 0

    def snapshot(self):
        steps = self.steps + ([self.current.copy()] if self.current else [])
        result = {"title": self.title, "started": self.started, "total": self.total, "done": self.done, "steps": steps}
        if not self.control.committed:
            result["stopToken"] = self.control.token
        if self.merged_projects:
            result["mergedProjects"] = self.merged_projects
        return result

    def close_step(self, state):
        if self.current:
            self.steps.append(dict(self.current, state=state, ended=time.time()))
            self.current = None

    def step(self, title, command=None):
        self.control.check()
        self.close_step("done")
        self.current = {"title": title, "state": "running", "started": time.time()}
        if command:
            self.current["command"] = command
        self.publish(self.snapshot())

    def returned(self, code):
        # Exit status and validation of the output are independent.
        self.current["code"] = code

    def files(self, done, total, *, reused=None):
        self.control.check()
        self.current.update(files=done, fileCount=total)
        if reused is not None:
            self.current["reused"] = reused
        now = time.monotonic()
        if done == total or now - self.last_report >= 0.2:
            self.publish(self.snapshot())
            self.last_report = now

    def finish(self, state):
        self.close_step(state if state in ("error", "cancelled") else "done")
        if state == "done":
            self.done = self.completed
        result = dict(self.snapshot(), ended=time.time())
        result.pop("stopToken", None)
        return result
