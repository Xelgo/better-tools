"""One Node.js adapter per test workspace. Each line is a batch of calls, in order."""

from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
from threading import Timer

READER = Path(__file__).resolve().parents[2] / "ZCode/packages/desktop/one-c/mcpReader.mjs"
BATCH = """
async function batch(requests) {
  const answers = [];
  for (const request of requests) answers.push(await invoke(request));
  console.log(JSON.stringify(answers));
}
"""
LOOP = """
import { createInterface } from "node:readline";
for await (const line of createInterface({ input: process.stdin })) await batch(JSON.parse(line));
"""


@contextmanager
def client(server, script, timeout=40, **options):
    command = ["node", "--input-type=module", "-e", script + BATCH + LOOP, READER.as_uri(),
               f"http://127.0.0.1:{server.server_port}", server.workspace_key, json.dumps(options)]

    def call(*requests):
        timer = Timer(timeout, node.kill)
        timer.start()
        try:
            print(json.dumps(requests), file=node.stdin, flush=True)
            return json.loads(node.stdout.readline())
        finally:
            timer.cancel()

    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8") as node:
        try:
            yield call
        finally:
            node.stdin.close()
            try:
                node.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                node.kill()
                raise
        if node.returncode:
            raise subprocess.CalledProcessError(node.returncode, command)
