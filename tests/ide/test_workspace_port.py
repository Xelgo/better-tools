"""Restart, conflicts and exclusive ownership of the workspace MCP port."""
import json
import os
from pathlib import Path
import socket
from socketserver import BaseRequestHandler
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.request import urlopen

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE / "ZCode/packages/desktop/one-c"))
import app


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class WorkspacePort(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = base / "Рабочая область"
        self.root.mkdir()
        self.env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"), ONEC_NO_LSP="1")

    def popen(self, *args):
        proc = subprocess.Popen(
            [sys.executable, "-I", "-X", "utf8", BASE / "starter/workspace.py", *map(str, args)],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf8")
        self.addCleanup(self.stop, proc)
        return proc

    def stop(self, proc):
        if proc.poll() is None:
            proc.terminate()
        proc.communicate(timeout=10)

    def settings(self, *args):
        proc = self.popen("settings", self.root, *args)
        out, err = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 0, err)
        return json.loads(out)

    def refused(self, proc, port):
        out, err = proc.communicate(timeout=15)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(out, "")
        self.assertIn(f"Порт MCP {port} занят или недоступен.", err)
        self.assertNotIn("Traceback", err)

    def serving(self, proc, port):
        # The reader prints its address only after it owns the port and the workspace.
        address = f"http://127.0.0.1:{port}/"
        self.assertEqual(proc.stdout.readline().strip(), address)
        self.answers(address)

    def answers(self, address):
        # The server closes first, so on Linux its port keeps a TIME_WAIT connection.
        with urlopen(address + "api/mcp", timeout=5) as response:
            self.assertIn("better-tools", json.load(response)["mcpServers"])

    def test_same_port_after_stop(self):
        port = self.settings()["port"]
        first = self.popen("serve", self.root)
        self.serving(first, port)
        self.stop(first)
        self.settings("--port", free_port())
        self.assertEqual(self.settings("--port", port)["port"], port)
        self.serving(self.popen("serve", self.root), port)

    def test_busy_port(self):
        saved = self.settings()["port"]
        with socket.create_server(("127.0.0.1", 0)) as other:
            busy = other.getsockname()[1]
            self.refused(self.popen("settings", self.root, "--port", busy), busy)
        self.assertEqual(self.settings()["port"], saved)

    def test_port_taken_after_check(self):
        port = self.settings()["port"]
        with socket.create_server(("127.0.0.1", port)):
            self.refused(self.popen("serve", self.root), port)
        self.serving(self.popen("serve", self.root), port)

    def test_parallel_starts(self):
        port = self.settings()["port"]
        address = f"http://127.0.0.1:{port}/"
        starts = [self.popen("serve", self.root) for _ in range(2)]
        lines = [proc.stdout.readline().strip() for proc in starts]
        self.assertCountEqual(lines, [address, ""])
        winner, loser = starts if lines[0] else reversed(starts)
        self.refused(loser, port)
        self.assertIsNone(winner.poll())
        self.answers(address)
        self.stop(winner)
        self.serving(self.popen("serve", self.root), port)

    def test_active_port_is_exclusive(self):
        with app.WorkspaceServer(("127.0.0.1", 0), BaseRequestHandler) as server:
            with self.assertRaises(OSError):
                app.WorkspaceServer(server.server_address, BaseRequestHandler)
            with socket.socket() as other:
                other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                with self.assertRaises(OSError):
                    other.bind(server.server_address)

    def test_start_does_not_ask_dns(self):
        # Without an answer the question about the name of 127.0.0.1 took 35 seconds on macOS.
        with patch.object(socket, "getfqdn", side_effect=AssertionError("DNS")), \
                app.WorkspaceServer(("127.0.0.1", 0), BaseRequestHandler) as server:
            self.assertEqual((server.server_name, server.server_port), server.server_address)

    def test_connections_wait_for_a_busy_server(self):
        # Nothing accepts them yet. Windows refuses a connection beyond the queue, Linux leaves it without an answer.
        with app.WorkspaceServer(("127.0.0.1", 0), BaseRequestHandler) as server:
            for _ in range(40):
                self.enterContext(socket.create_connection(server.server_address, timeout=2))

    @unittest.skipUnless(os.name == "nt", "SO_REUSEADDR shares an active port only on Windows")
    def test_windows_server_does_not_share_port(self):
        with app.WorkspaceServer(("127.0.0.1", 0), BaseRequestHandler) as server:
            self.assertEqual(server.socket.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR), 0)


if __name__ == "__main__":
    unittest.main()
