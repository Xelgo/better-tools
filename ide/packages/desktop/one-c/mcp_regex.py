"""Run user patterns outside the reader. A stuck re.search can hold the GIL indefinitely."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import re
import subprocess
import sys
from time import monotonic


def worker():
    query, sensitive, whole = json.loads(sys.stdin.readline())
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
    print("null", flush=True)
    for data in sys.stdin:
        hits = [(i, hit.start()) for i, line in enumerate(json.loads(data)) if (hit := pattern.search(line))]
        print(json.dumps(hits), flush=True)


@contextmanager
def matcher(query, sensitive, whole):
    from language import tr
    from storage import process_env

    # One interpreter per request. Only pass text, never paths or a project working directory.
    command = [sys.executable, "-I", "-B", "-S", "-X", "utf8", __file__]
    with ThreadPoolExecutor(max_workers=1) as io, subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8", env=process_env(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        def exchange(data):
            process.stdin.write(json.dumps(data, ensure_ascii=False) + "\n")
            process.stdin.flush()
            return json.loads(process.stdout.readline())

        remaining = 30.0

        def evaluate(data):
            nonlocal remaining
            start = monotonic()
            try:
                return io.submit(exchange, data).result(timeout=min(2.0, remaining))
            except TimeoutError:
                raise ValueError(tr("Поиск по регулярному выражению занял слишком много времени. Упростите запрос.")) from None
            except (OSError, ValueError):
                raise ValueError(tr("Не удалось выполнить регулярное выражение.")) from None
            finally:
                remaining -= monotonic() - start

        try:
            error = evaluate([query, sensitive, whole])
            if error:
                raise ValueError(tr("Ошибка в регулярном выражении. {error}", {"error": error}))
            yield evaluate
        finally:
            process.kill()


if __name__ == "__main__":
    worker()
