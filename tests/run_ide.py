"""Run the files of tests/ide at the same time, each in its own process.

One file or test: python -m unittest discover -v -s tests/ide -p test_reader.py [-k name]
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryFile
from time import monotonic

TESTS = Path("tests/ide")
SHARDS = ("native", "a", "b", "c")
LIMIT = 480  # Seconds for one file. A hanging test must show its output before CI stops the job.
SUMMARY = re.compile(rb"\n-{70}\nRan (\d+) tests? in \S+\n\n(?:OK|FAILED|NO TESTS RAN)(?: \((.*)\))?\n")


def run(file, options):
    """Return the output, the result of unittest and the time of one file."""
    start = monotonic()
    env = dict(os.environ)
    if os.name == "nt":
        # test_proxy.py changes the proxy settings of Windows, others must reach their own servers meanwhile.
        env["NO_PROXY"] = "127.0.0.1,localhost"
    # Not a pipe: a program left by a hanging test would keep it open.
    with TemporaryFile() as output:
        process = subprocess.Popen(
            [sys.executable, *options, "-m", "unittest", "discover", "-v", "-s", TESTS, "-p", file.name],
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, env=env)
        try:
            code = process.wait(LIMIT)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            code = f"no result in {LIMIT} s"
        output.seek(0)
        text = output.read().replace(b"\r\n", b"\n")
    return text, code, monotonic() - start


def write(text):
    sys.stdout.flush()
    sys.stdout.buffer.write(text)
    sys.stdout.flush()


def test_files(shard):
    files = sorted(TESTS.glob("test_*.py"))
    if shard == "all":
        return files
    # Only one runner builds the starter. Partition by name, independent of checkout order and line endings.
    native = [file for file in files if file.name.startswith("test_starter_") or file.name == "test_proxy.py"]
    if shard == "native":
        return native
    groups = SHARDS[1:]
    return [file for file in files if file not in native][groups.index(shard)::len(groups)]


def main(options=(), files=None):
    """`options` go to Python before "-m unittest". Return whether all tests have passed."""
    start, total, counts, failed = monotonic(), 0, {}, []
    # The largest files first: the longest of them must not start last.
    if files is None:
        files = test_files("all")
    files = sorted(files, key=lambda file: -file.stat().st_size)
    with ThreadPoolExecutor(int(os.environ.get("BT_TEST_JOBS") or os.cpu_count())) as pool:
        # Edge also uses the system proxy. Start it only after test_proxy restores the settings.
        proxy = TESTS / "test_proxy.py"
        edge = []
        if os.name == "nt" and proxy in files:
            edge = [file for file in files if file.name in ("test_starter_analyzer.py", "test_starter_look.py")]
        pending = {file: pool.submit(run, file, options) for file in files if file not in edge}
        if edge:
            pending[proxy].result()
            pending.update({file: pool.submit(run, file, options) for file in edge})
        tasks = {task: file for file, task in pending.items()}
        for task in as_completed(tasks):
            file, (text, code, spent) = tasks[task], task.result()
            summary = SUMMARY.search(text)
            if summary:
                total += int(summary[1])
                for name, count in re.findall(r"([a-z ]+)=(\d+)", (summary[2] or b"").decode()):
                    counts[name.strip()] = counts.get(name.strip(), 0) + int(count)
                text = text.replace(summary[0], b"\n")
            print(f"== {file.name}: {f'FAILED ({code})' if code else 'passed'} in {spent:.1f} s", flush=True)
            if code:
                failed.append((file, text))
            else:
                write(text)
    # Failures stand together at the end of the log.
    for file, text in failed:
        print(f"== {file.name}", flush=True)
        write(text)
    for file, _ in failed:
        print(f"Failed: python -m unittest discover -v -s {TESTS.as_posix()} -p {file.name}")
    # The same lines as in unittest.
    print(f"{'-' * 70}\nRan {total} tests in {monotonic() - start:.3f}s\n")
    details = ", ".join(f"{name}={count}" for name, count in counts.items())
    print(("FAILED" if failed else "OK") + (f" ({details})" if details else ""), flush=True)
    return not failed


if __name__ == "__main__":
    sys.exit(not main(files=test_files(os.environ.get("BT_TEST_SHARD", "all"))))
