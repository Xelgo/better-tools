"""The private desktop reader pipe and Electron-owned BSL analyzer channels."""
from language import Message, current, tr, using
from base64 import b64decode, b64encode
from io import BufferedReader, RawIOBase
from itertools import count
import json
from queue import SimpleQueue
import sys
import threading


class ChannelInput(RawIOBase):
    def __init__(self):
        self.queue = SimpleQueue()
        self.remaining = memoryview(b"")

    def readable(self):
        return True

    def readinto(self, target):
        if not self.remaining:
            chunk = self.queue.get()
            if chunk is None:
                return 0
            self.remaining = memoryview(chunk)
        size = min(len(target), len(self.remaining))
        target[:size] = self.remaining[:size]
        self.remaining = self.remaining[size:]
        return size


class AnalyzerChannel:
    def __init__(self, host, key):
        self.host = host
        self.key = key
        self.language = current.get()
        self.reason = ""
        self.pid = None
        self.stream = ChannelInput()
        self.stdout = BufferedReader(self.stream)
        self.closed = False

    def poll(self):
        return 0 if self.closed else None

    def send(self, data):
        if self.closed:
            raise RuntimeError(self.reason or tr.shared("Канал BSL Analyzer закрыт"))
        for start in range(0, len(data), 49152):
            self.host.send(self.key, b"data " + b64encode(data[start:start + 49152]))

    def close(self):
        self.host.finish(self.key, notify=True)


class ElectronHost:
    def __init__(self):
        self.channels = {}
        self.serial = count(1)
        self.guard = threading.Lock()
        self.writer = threading.Lock()
        self.closed = False

    def open(self, provider, executable, cache=None, corpus=None):
        with self.guard:
            if self.closed:
                raise RuntimeError("Electron closed")
            key = str(next(self.serial)).encode("ascii")
            channel = self.channels[key] = AnalyzerChannel(self, key)
        try:
            args = [provider, str(executable)]
            if cache:
                args.extend([current.get(), str(cache)])
                if corpus:
                    args.append(str(corpus))
            elif current.get() == "en":
                args.append("en")
            request = json.dumps(args).encode()
            self.send(key, b"start " + b64encode(request))
        except OSError:
            self.finish(key)
            raise
        return channel

    def send(self, key, frame):
        with self.writer:
            sys.stdout.buffer.write(key + b" " + frame + b"\n")
            sys.stdout.buffer.flush()

    def debug_stopped(self, *, error_view=False):
        if not self.closed:
            try:
                self.send(b"debug", b"error" if error_view else b"stopped")
            except OSError:
                pass

    def finish(self, key, notify=False, reason=""):
        with self.guard:
            channel = self.channels.pop(key, None)
            if channel is None:
                return
            with using(channel.language):
                channel.reason = tr.shared(reason.key, reason.values) if isinstance(reason, Message) else reason
            channel.closed = True
            channel.stream.queue.put(None)
        if notify and not self.closed:
            try:
                self.send(key, b"close")
            except OSError:
                pass

    def serve(self):
        try:
            for line in sys.stdin.buffer:
                key, op, *payload = line.rstrip().split(b" ", 2)
                if op == b"close":
                    reason = b64decode(payload[0]).decode("utf-8", "replace") if payload else ""
                    self.finish(key, reason=reason)
                elif op == b"exit" and payload:
                    name, code, signal = json.loads(b64decode(payload[0]))
                    reason = (tr.shared("{name} · сигнал {signal}", dict(name=name, signal=signal)) if signal else
                              tr.shared("{name} · код завершения {code}", dict(name=name, code=code)))
                    self.finish(key, reason=reason)
                elif op == b"pid" and payload and payload[0].isdigit():
                    with self.guard:
                        channel = self.channels.get(key)
                        if channel:
                            channel.pid = int(payload[0])
                elif op == b"data" and payload:
                    with self.guard:
                        channel = self.channels.get(key)
                        if channel:
                            channel.stream.queue.put(b64decode(payload[0], validate=True))
        finally:
            with self.guard:
                self.closed = True
                keys = list(self.channels)
            for key in keys:
                self.finish(key)
