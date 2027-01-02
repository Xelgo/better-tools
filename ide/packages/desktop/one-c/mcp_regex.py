"""Run user patterns outside the reader. A stuck re.search can hold the GIL indefinitely."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
import re
import signal
import subprocess
import sys
from time import monotonic

SECONDS = 2
START_SECONDS = 10


def watchdog():
    # A Python timer thread cannot interrupt re while it holds the GIL.
    if os.name == "nt":
        import faulthandler
        sink = open(os.devnull, "wb")

        def arm():
            faulthandler.dump_traceback_later(SECONDS, exit=True, file=sink)

        return arm, faulthandler.cancel_dump_traceback_later
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGALRM})
    return lambda: signal.alarm(SECONDS), lambda: signal.alarm(0)


def worker():
    arm, cancel = watchdog()
    print("ready", flush=True)
    query, sensitive, whole = json.loads(sys.stdin.readline())
    arm()
    try:
        pattern = re.compile(query, 0 if sensitive else re.IGNORECASE)
        if whole:
            # Keep leading global flags outside the group and let alternatives retry at the same position.
            edge = r"(?u:(?!(?<=\w)\w))"
            flags = re.match(r"(?:\(\?[aiLmsux]+\))*", query).end()
            end = "\n" if pattern.flags & re.VERBOSE else ""
            pattern = re.compile(edge + "(?:" + query[flags:] + end + ")" + edge, pattern.flags)
    except (re.error, OverflowError, RecursionError, ValueError) as error:
        print(json.dumps(str(error)), flush=True)
        return
    finally:
        cancel()
    print("null", flush=True)
    for data in sys.stdin:
        arm()
        hits = [(i, hit.start()) for i, line in enumerate(json.loads(data)) if (hit := pattern.search(line))]
        print(json.dumps(hits), flush=True)
        cancel()


@contextmanager
def matcher(query, sensitive, whole):
    from language import tr
    from reader_processes import start_service, stop_service

    # One interpreter per request. Only pass text, never paths or a project working directory.
    command = [sys.executable, "-I", "-B", "-S", "-X", "utf8", __file__]
    with ThreadPoolExecutor(max_workers=1) as io, start_service(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8") as process:
        def exchange(data):
            process.stdin.write(json.dumps(data, ensure_ascii=False) + "\n")
            process.stdin.flush()
            line = process.stdout.readline()
            if not line and process.wait() == (1 if os.name == "nt" else -signal.SIGALRM):
                raise TimeoutError
            return json.loads(line)

        remaining = 30.0

        def evaluate(data, module=""):
            nonlocal remaining
            start = monotonic()
            try:
                return io.submit(exchange, data).result(timeout=min(SECONDS, remaining))
            except TimeoutError:
                if module:
                    raise ValueError(tr('Поиск по регулярному выражению занял слишком много времени в модуле "{module}". '
                                        'Упростите запрос.', dict(module=module))) from None
                raise ValueError(tr("Поиск по регулярному выражению занял слишком много времени. Упростите запрос.")) from None
            except (OSError, ValueError):
                raise ValueError(tr("Не удалось выполнить регулярное выражение.")) from None
            finally:
                remaining -= monotonic() - start

        try:
            try:
                ready = io.submit(process.stdout.readline).result(timeout=START_SECONDS)
            except TimeoutError:
                raise ValueError(tr("Не удалось запустить процесс поиска за {seconds} с.",
                                    dict(seconds=START_SECONDS))) from None
            if ready != "ready\n":
                raise ValueError(tr("Не удалось выполнить регулярное выражение."))
            error = evaluate([query, sensitive, whole])
            if error:
                raise ValueError(tr("Ошибка в регулярном выражении. {error}", {"error": error}))
            yield evaluate
        finally:
            stop_service(process)


if __name__ == "__main__":
    worker()
