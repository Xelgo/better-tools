"""End-to-end workspace CLI and MCP adapter with a disposable profile."""
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from urllib.request import urlopen


def check(base):
    root = base / "Первая область"
    other = base / "Вторая"
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"))
    cmd = [sys.executable, "-I", "-X", "utf8", Path(__file__).resolve().parents[1] / "starter/workspace.py"]

    def cli(*args, fail=False):
        result = subprocess.run([*cmd, *args], env=env, capture_output=True, encoding="utf8", timeout=15)
        if fail:
            assert result.returncode and result.stderr and "Traceback" not in result.stderr, result
            return
        assert not result.returncode, result.stderr
        return json.loads(result.stdout)

    def query(command, fail=False):
        messages = [
            dict(id=1, method="initialize", params=dict(protocolVersion="2025-06-18",
                 capabilities={}, clientInfo=dict(name="test", version="1"))),
            dict(method="notifications/initialized", params={}),
            dict(id=2, method="tools/call", params=dict(name="list_projects", arguments={})),
        ]
        data = "".join(json.dumps(dict(jsonrpc="2.0", **msg)) + "\n" for msg in messages)
        client = subprocess.run(command, input=data, capture_output=True, encoding="utf8", env=env, timeout=15)
        if fail:
            assert client.returncode and not client.stdout, client
            return
        assert not client.returncode, client.stderr
        replies = {r["id"]: r["result"] for r in map(json.loads, client.stdout.splitlines())}
        assert replies[2]["structuredContent"]["projects"] == [], replies

    legacy = base / "Прежняя область"
    legacy.mkdir()
    key = sha256(os.fsencode(os.path.normcase(str(legacy.resolve())))).hexdigest()
    index = base / "profile/one-c/workspaces" / (key + ".json")
    index.parent.mkdir(parents=True)
    projects = [dict(kind="extension", hashThreads=2), dict(kind="configuration", hashThreads=16),
                dict(kind="configuration", hashThreads=True), dict(kind="configuration", hashThreads=6)]
    index.write_text(json.dumps(dict(workspacePath=str(legacy), projects=projects)), "utf8")
    assert cli("settings", legacy)["hashThreads"] == 6
    assert cli("settings", legacy, "--hash-threads", "16")["hashThreads"] == 16
    assert cli("settings", legacy)["hashThreads"] == 16
    cli("settings", legacy, "--forget")
    index.write_text(json.dumps(dict(workspacePath=str(legacy), projects=projects[:-1])), "utf8")
    assert cli("settings", legacy)["hashThreads"] == 2

    first = cli("create", root)
    second = cli("create", other, "--hash-threads", "32")
    assert first["hashThreads"] == 16 and second["hashThreads"] == 32
    for value in ("0", "33", "1.5", "True"):
        cli("settings", root, "--hash-threads", value, fail=True)
    assert cli("settings", root, "--hash-threads", "1")["hashThreads"] == 1
    assert cli("settings", other)["hashThreads"] == 32
    assert first["enabled"] and first["port"] != second["port"]
    cli("create", root, fail=True)
    for port in ("0", "65536", "1.5", str(second["port"])):
        cli("settings", root, "--port", port, fail=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        manual = str(sock.getsockname()[1])
        cli("settings", root, "--port", manual, fail=True)
    assert cli("settings", root)["port"] == first["port"]
    disabled = cli("settings", root, "--disable")
    assert not disabled["enabled"] and disabled["hashThreads"] == 1
    cli("config", root, fail=True)
    cli("serve", root, fail=True)
    assert cli("settings", root, "--enable", "--port", manual)["port"] == int(manual)
    config = cli("config", root)
    server = config["mcpServers"]["better-tools"]
    address = "http://127.0.0.1:" + manual
    assert server["args"][1] == address
    for attempt in range(2):
        with subprocess.Popen([*cmd, "serve", root], env=env, stdout=subprocess.PIPE, encoding="utf8") as proc:
            try:
                assert proc.stdout.readline().strip().rstrip("/") == address
                with urlopen(address + "/api/mcp", timeout=5) as response:
                    assert json.load(response) == config
                cli("serve", root, fail=True)
                query([server["command"], *server["args"]])
                query([*cmd, "mcp", root])
                query([server["command"], *server["args"][:2], "wrong-workspace"], fail=True)
                if attempt == 1:
                    cli("settings", root, "--port", str(first["port"]))
                    cli("serve", root, fail=True)
                    cli("start", root, fail=True)
            finally:
                proc.terminate()
                proc.wait(timeout=10)
    cli("settings", root, "--port", manual)
    query([*cmd, "mcp", root])
    assert cli("settings", root)["port"] == int(manual)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory).resolve())
    print("Workspace MCP OK")
