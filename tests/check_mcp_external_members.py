"""Run with python -B tests/check_mcp_external_members.py and an installed 1C platform."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.request import Request, urlopen
from uuid import uuid4
from xml.etree import ElementTree

APP = Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c"
sys.path.insert(0, str(APP))
from storage import runtime, temporary_directory

REPORT, PROCESSOR = "ОстаткиИнструментов", "ПроверкаИнструмента"


@contextmanager
def reader(root):
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(runtime(root) / "test-profile"))
    with subprocess.Popen(
        [sys.executable, "-I", "-B", APP / "app.py", root, "--port", "0", "--stdio-parent"],
        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8",
    ) as proc:
        try:
            url = proc.stdout.readline().strip().rstrip("/")
            assert url.startswith("http://127.0.0.1:"), url
            yield url, env
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def workspace(url, **body):
    data = json.dumps(body).encode() if body else None
    request = Request(url + "/api/workspace", data, {
        "Origin": url, "X-1C-Editor": "1", "Content-Type": "application/json",
    })
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def mcp(connection, tool, /, error=None, **arguments):
    url, env = connection
    messages = [
        dict(id=1, method="initialize", params=dict(
            protocolVersion="2025-06-18", capabilities={},
            clientInfo=dict(name="bt-external-members-check", version="1"),
        )),
        dict(method="notifications/initialized"),
        dict(id=2, method="tools/call", params=dict(name=tool, arguments=arguments)),
    ]
    wire = "".join(json.dumps(dict(jsonrpc="2.0", **message)) + "\n" for message in messages)
    proc = subprocess.run(
        ["node", APP / "mcp.mjs", url], env=env, input=wire, capture_output=True,
        encoding="utf8", timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    replies = {row["id"]: row for row in map(json.loads, proc.stdout.splitlines()) if "id" in row}
    assert replies[1]["result"]["serverInfo"]["name"] == "better-tools-1c", replies
    reply = replies[2].get("result", replies[2].get("error"))
    if error is not None:
        assert reply.get("isError") and error in reply["content"][0]["text"], reply
        return
    assert not reply.get("isError") and "structuredContent" in reply, reply
    return reply["structuredContent"]


def files(folder):
    return {
        path.relative_to(folder): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in folder.rglob("*") if path.is_file()
    }


def check(base):
    root, shared = base / "Конфигурация", base / "Внешние"
    root.mkdir()
    xml = root / "Configuration.xml"
    xml.write_text(
        '<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" version="2.20">'
        f'<Configuration uuid="{uuid4()}"><Properties><Name>{root.name}</Name></Properties>'
        "<ChildObjects/></Configuration></MetaDataObject>", encoding="utf8",
    )
    original = xml.read_bytes()
    with reader(root) as connection:
        url, _ = connection
        state = workspace(url)
        assert state["versions"], "Для мастера общей папки нужна установленная версия 1С"
        state = workspace(url, op="newProject", revision=state["revision"], kind="externalFolder",
                          label=shared.name, path=str(base), version=state["versions"][0], owner="main")
        group = next(p for p in state["projects"] if p["kind"] == "externalFolder")
        marker = shared / ".BetterTools/external-folder.json"
        initial_marker = marker.read_bytes()
        assert not any(path.is_dir() for path in shared.iterdir() if path.name != ".BetterTools")

        guide = mcp(connection, "get_tool_guide", toolName="create_external_member")
        assert set(guide["schema"]["required"]) == {"projectName", "kind", "name"}, guide
        initial_projects = mcp(connection, "list_projects")["projects"]
        assert [p["kind"] for p in initial_projects] == ["configuration", "externalFolder"]

        members = {}
        for kind, name, tag in (("report", REPORT, "ExternalReport"),
                                ("processor", PROCESSOR, "ExternalDataProcessor")):
            result = mcp(connection, "create_external_member", projectName=shared.name, kind=kind, name=name)
            assert result["projectName"] == name and result["configuration"] == root.name, result
            assert result["path"] == f"{name}/{name}.xml", result
            assert result["modulePath"] == f"{name}/Ext/ObjectModule.bsl", result
            document = ElementTree.parse(shared / result["path"]).getroot()[0]
            assert document.tag.endswith("}" + tag), document.tag
            assert (shared / name / result["modulePath"]).is_file()
            members[name] = result
            if kind == "report":
                first = files(shared / name)
        assert files(shared / REPORT) == first

        projects = {p["name"]: p for p in mcp(connection, "list_projects")["projects"]}
        state = workspace(url)
        by_id = {p["id"]: p for p in state["projects"]}
        for name, result in members.items():
            project = projects[name]
            assert project["kind"] == "external" and project["configuration"] == root.name
            assert project["id"] == result["projectId"]
            assert by_id[project["id"]]["externalFolder"] == group["id"]
            assert by_id[project["id"]]["owner"] == "main"

        occupied = shared / "Занято"
        occupied.mkdir()
        (occupied / "user.txt").write_text("Пользовательские данные", encoding="utf8")
        before = files(shared)
        for target, name, error in (
            (shared.name, REPORT.lower(), "уже существует"),
            (shared.name, occupied.name, "уже существует"),
            (shared.name, "bin", "зарезервировано"),
            (root.name, "ДругойОтчет", "общую папку"),
            (REPORT, "ДругойОтчет", "общую папку"),
            ("НетТакойПапки", "ДругойОтчет", "projectName"),
        ):
            mcp(connection, "create_external_member", projectName=target, kind="report", name=name, error=error)
        assert files(shared) == before
        assert workspace(url)["revision"] == state["revision"]

        # Simulate a mounted source briefly going away while its registration remains.
        held = runtime(root) / REPORT
        (shared / REPORT).rename(held)
        try:
            mcp(connection, "create_external_member", projectName=shared.name, kind="report", name=REPORT,
                error="уже подключён")
            assert not (shared / REPORT).exists()
            assert files(held) == first
        finally:
            if not (shared / REPORT).exists():
                held.rename(shared / REPORT)
        assert files(shared) == before
        assert workspace(url)["revision"] == state["revision"]

    sources = {
        REPORT: "Функция Остаток() Экспорт\n    Возврат 42;\nКонецФункции",
        PROCESSOR: "Функция Проверен() Экспорт\n    Возврат Истина;\nКонецФункции",
    }
    with reader(root) as connection:
        projects = {p["name"]: p for p in mcp(connection, "list_projects")["projects"]}
        for name, result in members.items():
            assert projects[name]["id"] == result["projectId"] and projects[name]["configuration"] == root.name
            other = PROCESSOR if name == REPORT else REPORT
            neighbor = files(shared / other)
            args = dict(projectName=name, modulePath=result["modulePath"])
            listing = mcp(connection, "list_modules", projectName=name)
            assert listing["project"] == "external" and args["modulePath"] in listing["objects"], listing
            module = mcp(connection, "read_module_source", **args)
            assert module["source"] == "", module
            mcp(connection, "write_module_source", **args, revision=module["revision"], source=sources[name])
            assert mcp(connection, "read_module_source", **args)["source"].strip() == sources[name]
            assert files(shared / other) == neighbor
            assert (shared / result["path"]).read_bytes() == before[Path(result["path"])][0]

    assert xml.read_bytes() == original and marker.read_bytes() == initial_marker
    assert not (shared / "bin").exists() and not runtime(shared).exists()

    with reader(shared) as connection:
        projects = mcp(connection, "list_projects")["projects"]
        assert {p["name"] for p in projects} == {shared.name, REPORT, PROCESSOR}
        for name, result in members.items():
            module = mcp(connection, "read_module_source", projectName=name, modulePath=result["modulePath"])
            assert module["source"].strip() == sources[name], module


if __name__ == "__main__":
    with temporary_directory(prefix="bt-mcp-external-members-") as tmp:
        check(Path(tmp).resolve())
    print("MCP external members OK")
