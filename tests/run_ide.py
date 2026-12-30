"""Run the files of tests/ide at the same time, each in its own process.

One file or test: python -m unittest discover -v -s tests/ide -p test_reader.py [-k name]
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryFile
from time import monotonic

TESTS = Path("tests/ide")
LIMIT = 480  # Seconds for one file. A hanging test must show its output before CI stops the job.
SUMMARY = re.compile(rb"\n-{70}\nRan (\d+) tests? in \S+\n\n(?:OK|FAILED|NO TESTS RAN)(?: \((.*)\))?\n")


def windows_part(name):
    # The boundary balances Windows run times. Keep earlier tests that exercise
    # the native starter, reader or file watcher on the runner that builds them.
    if name >= "test_mcp_extension.py" or name in {
        "test_base_status.py", "test_fast_ibcmd.py", "test_form_bases.py",
        "test_language.py", "test_live_refresh.py",
    }:
        return 1
    return 2


def ide_files(part=None):
    files = TESTS.glob("test_*.py")
    if part is not None:
        files = (file for file in files if windows_part(file.name) == part)
    # The largest files first: the longest of them must not start last.
    return sorted(files, key=lambda file: -file.stat().st_size)


def run(file, options):
    """Return the output, the result of unittest and the time of one file."""
    start = monotonic()
    # Existing scenarios check Russian labels. The language tests supply their own system preference.
    env = dict(os.environ, ONEC_SYSTEM_LANGUAGE="ru-RU")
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


def main(options=(), *, part=None):
    """`options` go to Python before "-m unittest". Return whether all tests have passed."""
    start, total, counts, failed = monotonic(), 0, {}, []
    files = ide_files(part)
    with ThreadPoolExecutor(int(os.environ.get("BT_TEST_JOBS") or os.cpu_count())) as pool:
        tasks = {pool.submit(run, file, options): file for file in files}
        for task in as_completed(tasks):
            file, (text, code, spent) = tasks[task], task.result()
            summary = SUMMARY.search(text)
            if summary:
                total += int(summary[1])
                for name, count in re.findall(r"([a-z ]+)=(\d+)", (summary[2] or b"").decode()):
                    counts[name.strip()] = counts.get(name.strip(), 0) + int(count)
                text = text.replace(summary[0], b"\n")
            print(f"== {file.name}: {f'FAILED ({code})' if code else 'passed'} in {spent:.1f} s", flush=True)
            write(text)
            if code:
                failed.append(file)
    for file in failed:
        print(f"Failed: python -m unittest discover -v -s {TESTS.as_posix()} -p {file.name}")
    # The same lines as in unittest.
    print(f"{'-' * 70}\nRan {total} tests in {monotonic() - start:.3f}s\n")
    details = ", ".join(f"{name}={count}" for name, count in counts.items())
    print(("FAILED" if failed else "OK") + (f" ({details})" if details else ""), flush=True)
    return not failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows-part", type=int, choices=(1, 2))
    sys.exit(not main(part=parser.parse_args().windows_part))
