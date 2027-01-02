"""Stand-in for BSL Analyzer 0.4.11 over stdio: diagnostics are marker words in the text.

Like the original, it reports a document only after didOpen or didChange and lets checks of one
document see the text of the others. A closed document falls back to its file, and without a file
its last text stays. Files changed on disk are not noticed otherwise.
Files with "on" in the control folder change the answers.
"""

from hashlib import sha256
import json
import os
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

control = Path(sys.argv[1])
documents = {}
disk = {}
guard = threading.Lock()
MARKERS = {"ОШИБКА": 1, "ВНИМАНИЕ": 2, "СВЕДЕНИЯ": 3, "СОВЕТ": 4, "DeprecatedPlatformApi": 3}


def send(**message):
    data = json.dumps(dict(jsonrpc="2.0", **message)).encode()
    with guard:
        sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
        sys.stdout.buffer.flush()


def log(**record):
    with guard, (control / "log").open("a", encoding="utf-8") as file:
        file.write(json.dumps(record) + "\n")


def enabled(name):
    file = control / name
    return file.exists() and file.read_text() == "on"


def held(name):
    while enabled(name):
        time.sleep(0.01)


def local(uri):
    return Path(url2pathname(urlsplit(uri).path))


def sibling_has(uri, word):
    for path in local(uri).parent.glob("*.bsl"):
        other = path.as_uri()
        text = disk.setdefault(other, path.read_text("utf-8-sig"))
        if other != uri and word in documents.get(other, (0, text))[1]:
            return True
    return False


def report(uri, version, text):
    items = []

    def add(line, start, code, severity):
        place = dict(line=line, character=start)
        items.append(
            dict(range=dict(start=place, end=place), severity=severity, code=code, message=text)
        )

    for number, line in enumerate(text.split("\n")):
        for word, severity in MARKERS.items():
            if word in line:
                add(number, line.index(word), word, severity)
        if "ЗАВИСИТ" in line and not enabled("dependency"):
            add(number, 0, "НетЗависимости", 1)
        if "ЗОВЁТ" in line and not sibling_has(uri, "ЦЕЛЬ"):
            add(number, 0, "НетМетода", 1)
    if any("ПОДМЕНА" in other for key, (_, other) in list(documents.items()) if key != uri):
        add(0, 0, "Утечка", 1)
    if "МЕДЛЕННО" in text:
        held("slow")
    # A newer text cancels the report, as in the original.
    if documents.get(uri, (0,))[0] == version:
        send(
            method="textDocument/publishDiagnostics",
            params=dict(uri=uri, version=version, diagnostics=items),
        )


def loaded():
    held("loading")
    send(method="$/progress", params=dict(token="bslAnalyzer/Loading", value=dict(kind="end")))


while True:
    size = 0
    while line := sys.stdin.buffer.readline().strip():
        name, _, value = line.partition(b":")
        if name.lower() == b"content-length":
            size = int(value)
    if not size:
        break
    message = json.loads(sys.stdin.buffer.read(size))
    method, params = message.get("method"), message.get("params", {})
    if method == "initialize":
        if enabled("crash"):
            break
        corpus = os.environ.get("BSL_PLATFORM_HELP_CORPUS")
        log(method=method, root=params["rootUri"], help=os.environ.get("BSL_PLATFORM_HELP_CACHE_DIR"), corpus=corpus)
        if corpus and enabled("reject"):
            send(id=message["id"], error=dict(code=-32603, message="Unsupported help package"))
            continue
        if enabled("extract"):
            scratch = Path(os.environ["BSL_PLATFORM_HELP_CACHE_DIR"]) / f"work/.hbk-extract-{os.getpid()}-0-1"
            target = scratch / "shlang"
            target.mkdir(parents=True)
            (scratch / ".lock").write_bytes(b"locked")
            while enabled("extract"):
                if not enabled("stalled"):
                    with (target / "help").open("ab") as output:
                        output.write(b"x")
                time.sleep(0.02)
        if enabled("package") and not corpus:
            slot = Path(os.environ["BSL_PLATFORM_HELP_CACHE_DIR"]) / "auto"
            platform = Path(os.environ["BSL_PLATFORM_PATH"])
            source = {name + "_sha256": sha256((platform / f"{name}_ru.hbk").read_bytes()).hexdigest()
                      for name in ("shcntx", "shlang")}
            key = sha256((str(platform) + json.dumps(source)).encode()).hexdigest()
            current = slot / "current"
            if not current.is_file() or current.read_text() != key:
                log(method="unpack", version=platform.name)
                package = slot / key
                package.mkdir(parents=True, exist_ok=True)
                manifest = dict(platform_version=platform.name, sha256=sha256(b"corpus").hexdigest())
                (package / "manifest.json").write_text(json.dumps(manifest))
                (package / "platform_data.json").write_bytes(b"corpus")
                (package / "source.json").write_text(json.dumps(source))
                current.write_text(key)
        send(id=message["id"], result=dict(serverInfo=dict(version="0.4.11"), capabilities=dict(
            documentHighlightProvider=enabled("assist"))))
    elif method == "initialized":
        threading.Thread(target=loaded, daemon=True).start()
    elif method in ("textDocument/didOpen", "textDocument/didChange"):
        document = params["textDocument"]
        uri, version = document["uri"], document["version"]
        text = document["text"] if "text" in document else params["contentChanges"][0]["text"]
        documents[uri] = (version, text)
        log(method=method, uri=uri, text=text)
        threading.Thread(target=report, args=(uri, version, text), daemon=True).start()
    elif method == "textDocument/didClose":
        uri = params["textDocument"]["uri"]
        if local(uri).is_file():
            documents.pop(uri, None)
            disk[uri] = local(uri).read_text("utf-8-sig")
        log(method=method, uri=uri)
    elif method == "workspace/didChangeWatchedFiles":
        log(method=method, uris=[change["uri"] for change in params["changes"]])
    elif method == "textDocument/documentHighlight" and enabled("assist"):
        def occurrence(line, column, kind):
            return dict(range=dict(start=dict(line=line, character=column),
                                   end=dict(line=line, character=column + 6)), kind=kind)
        send(id=message["id"], result=[occurrence(0, 10, 3), occurrence(2, 0, 2)])
    elif method in ("textDocument/hover", "textDocument/signatureHelp") and enabled("assist"):
        uri = params["textDocument"]["uri"]
        assert "Расчёт(1)" in documents[uri][1]
        answer = (dict(contents="Описание") if method.endswith("/hover")
                  else dict(signatures=[dict(label="Расчёт(Сумма)")]))
        send(id=message["id"], result=answer)
    elif "id" in message:
        send(id=message["id"], result=documents.get(params["textDocument"]["uri"], (0, None))[1])
