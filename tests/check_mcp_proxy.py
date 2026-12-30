"""Two isolated IDE readers, the standalone relay and the MCP SDK over loopback."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import http.client
import json
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from check_forms import descriptor, name, write
from check_metadata_scenarios import APP, reader, sync_playwright
from storage import runtime

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mcp-proxy"))
from better_tools_proxy import Relay


def control(url, op="status", agent=None, **options):
    headers = {"Origin": url, "X-1C-Editor": "1", "Content-Type": "application/json"}
    if agent:
        headers["X-Better-Tools-Workspace"] = agent
    request = Request(url + "/api/mcp-proxy", json.dumps(dict(op=op, **options)).encode(), headers)
    with urlopen(request, timeout=10) as reply:
        return json.load(reply)


def wait(url, status):
    for _ in range(160):
        data = control(url)
        assert "token" not in data
        if data["status"] == status:
            return data
        time.sleep(.1)
    raise AssertionError((data, status))


def client(relay, project, full):
    script = """
import assert from 'node:assert/strict';
import {Client, StreamableHTTPClientTransport} from '@modelcontextprotocol/client';
import {readFileSync} from 'node:fs';
const {url, key, project, full} = JSON.parse(readFileSync(0, 'utf8'));
const client = new Client({name:'proxy-test', version:'1'});
const transport = new StreamableHTTPClientTransport(new URL(url), {
  requestInit: {headers: {Authorization: 'Bearer ' + key}}
});
try {
  await client.connect(transport);
  const names = (await client.listTools()).tools.map(t => t.name);
  assert.equal(names.includes('set_configuration_properties'), full);
  if (!full) {
    const denied = await client.callTool({name:'list_workspaces', arguments:{}}).catch(() => ({isError:true}));
    assert(denied.isError);
  }
  const projects = await client.callTool({name:'list_projects', arguments:{}});
  assert.equal(projects.structuredContent.projects[0].name, project);
  const read = await client.callTool({name:'get_metadata_objects', arguments:{projectName:project}});
  assert(!read.isError);
  const denied = await client.callTool({name:'list_projects', arguments:{workspaceId:'other'}});
  assert(denied.isError);
  console.log('SDK OK', names.length, 'tools');
} finally { await client.close() }
"""
    subprocess.run(["node", "--input-type=module", "-e", script], cwd=APP, text=True, timeout=25, check=True,
                   input=json.dumps(dict(url=relay.url, key=relay.channel.local, project=project, full=full)))


def ui(url, options):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto(url)
        page.click("#proxyOpen")
        page.fill("#proxyAddress", "http://localhost:9443")
        page.click("#proxyStart")
        page.wait_for_function("document.querySelector('#proxyMessage').textContent.includes('HTTPS')")
        assert not control(url)["running"]
        page.fill("#proxyAddress", options["address"])
        page.fill("#proxyCA", options["ca"])
        page.fill("#proxyToken", options["token"])
        page.click("#proxyStart")
        wait(url, "connected")
        assert not page.input_value("#proxyToken")
        page.click("#proxyStop")
        wait(url, "stopped")
        browser.close()


def exercise(url, other, cert, key, project):
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    host = "127.0.0.1"
    address = f"https://{host}:{port}"
    relay = Relay(address, host, cert, key, 0)
    with closing(relay):
        channel = relay.channel
        options = dict(address=address, token=channel.remote, ca=str(cert))
        with urlopen(url + "/api/mcp") as reply:
            agent = json.load(reply)["mcpServers"]["better-tools"]["args"][2]
        for kwargs, status in [({"agent": agent}, 403), ({"address": "http://localhost"}, 400)]:
            try:
                control(url, "start", **(options | kwargs))
                assert False
            except HTTPError as error:
                assert error.code == status
        with closing(http.client.HTTPSConnection(host, port, context=ssl.create_default_context(cafile=str(cert)))) as conn:
            conn.request("GET", "/health")
            assert conn.getresponse().status == 200
        assert not channel.status()["connected"]
        control(url, "start", **(options | {"ca": ""}))
        wait(url, "certificate")
        control(url, "stop")
        control(url, "start", **(options | {"token": channel.local}))
        wait(url, "unauthorized")
        assert not channel.status()["paired"]
        assert channel.request(("Bearer " + channel.remote).encode(), {})[0] == 401
        control(url, "start", **options)
        wait(url, "connected")
        control(other, "start", **options)
        wait(other, "occupied")
        client(relay, project, False)
        relay.remote.shutdown()
        wait(url, "network")
        threading.Thread(target=relay.remote.serve_forever, args=(.1,), daemon=True).start()
        wait(url, "connected")
        client(relay, project, False)
        control(url, "stop")
        channel.rotate()
        options["token"] = channel.remote
        control(url, "start", full=True, **options)
        wait(url, "connected")
        client(relay, project, True)
        channel.rotate(False)
        wait(url, "unauthorized")
        channel.rotate()
        options["token"] = channel.remote
        ui(url, options)
        channel.rotate()
        local, remote = [("Bearer " + value).encode() for value in (channel.local, channel.remote)]
        peer = secrets.token_hex(32)
        assert channel.exchange(remote, peer, "/bt/poll", None)[0] == 204
        def poll():
            for _ in range(60):
                status, command = channel.exchange(remote, peer, "/bt/poll", None)
                if status == 200:
                    return command
                time.sleep(.005)
            raise AssertionError("No queued request")

        channel.timeout = .6
        with ThreadPoolExecutor() as pool:
            call = pool.submit(channel.request, local, {"id": 1})
            command = poll()
            result = dict(id=command["id"], answer={"id": 1})
            assert channel.exchange(remote, peer, "/bt/result", result)[0] == 200
            assert call.result() == (200, {"id": 1})
            assert channel.exchange(remote, peer, "/bt/result", result)[0] == 409
            late = pool.submit(channel.request, local, {"id": 2})
            command = poll()
            assert late.result()[0] == 504
            assert channel.exchange(remote, peer, "/bt/result", dict(id=command["id"], answer={"id": 2}))[0] == 409
    control(url, "start", **options)
    wait(url, "network")
    control(url, "stop")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        project = name()
        for item in ("a", "b"):
            write(root / item, "Configuration.xml", descriptor("Configuration", project if item == "a" else name()))
        scratch = runtime(root / "a") / "tmp"
        scratch.mkdir(parents=True, exist_ok=True)
        cert, key = scratch / "cert.pem", scratch / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-keyout", key, "-out", cert, "-subj", "/CN=localhost", "-addext",
                        "subjectAltName=IP:127.0.0.1"], check=True, stderr=subprocess.DEVNULL)
        with reader(root / "a") as first, reader(root / "b") as second:
            exercise(first, second, cert, key, "a")
        print("OK: MCP relay, isolation, timeout, rotation and UI")
