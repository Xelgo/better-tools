"""Two isolated IDE readers, the standalone relay and the MCP SDK over loopback."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import base64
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
from better_tools_proxy import Relay, automatic_certificate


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
  assert.equal(names.includes('edit_module_source'), full);
  assert.equal(names.includes('debug_read'), full);
  for (const name of ['debug_start', 'debug_stop']) {
    assert(!names.includes(name));
    const denied = await client.callTool({name, arguments:{projectName:project}}).catch(() => ({isError:true}));
    assert(denied.isError);
  }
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


def ui(url, options, code):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto(url)
        page.click("#proxyOpen")
        page.fill("#proxyAddress", "http://localhost:9443")
        page.click("#proxyStart")
        page.wait_for_function("document.querySelector('#proxyMessage').textContent.includes('HTTPS')")
        assert not control(url)["running"]
        page.fill("#proxyToken", code.replace("https://", "http://"))
        page.click("#proxyStart")
        assert not control(url)["running"]
        page.fill("#proxyToken", code)
        assert page.input_value("#proxyAddress") == options["address"]
        assert not page.locator("#proxyCA").is_visible()
        assert page.input_value("#proxyAccess") == "metadata"
        page.click("#proxyStart")
        wait(url, "connected")
        assert not page.input_value("#proxyToken")
        page.click("#proxyStop")
        wait(url, "stopped")
        browser.close()


def exercise(url, other, cert, key, project, tls_dir):
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    host = "127.0.0.1"
    address = f"https://{host}:{port}"
    with closing(Relay(address, host, cert, key, 0)) as manual:
        assert manual.connection_code().endswith("|")
        with ssl.create_default_context(cafile=str(cert)).wrap_socket(
                socket.create_connection((host, port)), server_hostname=host):
            pass
    relay = Relay(address, host, "", "", 0, tls_dir=tls_dir)
    with closing(relay):
        channel = relay.channel
        prefix, server, token, public = relay.connection_code().split("|")
        assert (prefix, server, token) == ("BT1", address, channel.remote)
        assert channel.local not in relay.connection_code()
        der = base64.b64decode(public, validate=True)
        options = dict(address=address, token=channel.remote, certificate=public)
        context = ssl.create_default_context(cadata=der)
        with urlopen(url + "/api/mcp") as reply:
            agent = json.load(reply)["mcpServers"]["better-tools"]["args"][2]
        for kwargs, status in [({"agent": agent}, 403), ({"address": "http://localhost"}, 400)]:
            try:
                control(url, "start", **(options | kwargs))
                assert False
            except HTTPError as error:
                assert error.code == status
        with closing(http.client.HTTPSConnection(host, port, context=context)) as conn:
            conn.connect()
            assert conn.sock.getpeercert(True) == der
            conn.request("GET", "/health")
            assert conn.getresponse().status == 200
        assert not channel.status()["connected"]
        try:
            with context.wrap_socket(socket.create_connection((host, port)), server_hostname="wrong.invalid"):
                raise AssertionError("Certificate accepted for wrong host")
        except ssl.SSLCertVerificationError:
            pass
        assert not channel.status()["paired"]
        control(url, "start", **(options | {"certificate": ""}))
        wait(url, "certificate")
        control(url, "stop")
        control(url, "start", **(options | {"certificate": "", "ca": str(cert)}))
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
        # An unsolicited JSON-RPC response needs no reply from the adapter.
        # Force a timeout and reuse the same numeric ID on the replacement process.
        local = ("Bearer " + channel.local).encode()
        channel.timeout = 2
        assert channel.request(local, {"jsonrpc": "2.0", "id": 1, "result": {}})[0] == 504
        channel.timeout = 120
        wait(url, "connected")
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
        ui(url, options, relay.connection_code())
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
            with channel.lock:
                channel.seen -= 13
            assert channel.status()["connected"]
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
        tls_dir = scratch / "tls"
        path, public = automatic_certificate("localhost", tls_dir)
        original = path.read_bytes()
        assert automatic_certificate("localhost", tls_dir) == (path, public)
        assert path.read_bytes() == original
        assert not list(tls_dir.glob("tmp*"))
        assert automatic_certificate("127.0.0.1", tls_dir)[1] != public
        with reader(root / "a") as first, reader(root / "b") as second:
            exercise(first, second, cert, key, "a", tls_dir)
        print("OK: MCP relay, isolation, timeout, rotation and UI")
