"""Exercise the project-specific metadata catalog over real MCP stdio with disposable XML sources.

Run with python -B tests/check_mcp_extension_catalog.py after installing ZCode's Node dependencies.
"""

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

APP = Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c"
sys.path.insert(0, str(APP))
from designer_xml import ext_xml
from storage import is_service_path, runtime, temporary_directory


def fixture(folder, version, prefix=""):
    folder.mkdir()
    extension = ""
    if prefix:
        extension = ("<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
                     f"<NamePrefix>{prefix}</NamePrefix>")
    raw = ext_xml(
        "MetaDataObject", "http://v8.1c.ru/8.3/MDClasses", "v8 xr cfg xs xsi",
        f'<Configuration uuid="{uuid4()}"><Properties><Name>{folder.name}</Name>{extension}</Properties>'
        "<ChildObjects/></Configuration>", version, versioned=True,
    )
    (folder / "Configuration.xml").write_bytes(raw)
    return sha256(raw).hexdigest()


def source_snapshot(*folders):
    return {
        path: (path.read_bytes(), path.stat().st_mtime_ns)
        for folder in folders for path in folder.rglob("*")
        if path.is_file() and not is_service_path(path.relative_to(folder))
    }


@contextmanager
def reader(root, env):
    with subprocess.Popen(
        [sys.executable, "-I", "-B", APP / "app.py", root, "--port", "0", "--stdio-parent"],
        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8",
    ) as proc:
        try:
            url = proc.stdout.readline().strip().rstrip("/")
            assert url.startswith("http://127.0.0.1:"), url
            yield url
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def http(url, route, path="Configuration.xml", body=None):
    query = "?" + urlencode({"path": path}) if body is None else ""
    data = None if body is None else json.dumps(body).encode()
    request = Request(url + "/api/" + route + query, data, {
        "Origin": url, "X-1C-Editor": "1", "Content-Type": "application/json",
    })
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def call(name, **arguments):
    return dict(method="tools/call", params=dict(name=name, arguments=arguments))


def stdio(target, env, *calls):
    messages = [
        dict(id=1, method="initialize", params=dict(
            protocolVersion="2025-06-18", capabilities={},
            clientInfo=dict(name="bt-extension-catalog-check", version="1"),
        )),
        dict(method="notifications/initialized"),
        *(dict(id=i, **message) for i, message in enumerate(calls, 2)),
    ]
    wire = "".join(json.dumps(dict(jsonrpc="2.0", **message)) + "\n" for message in messages)
    proc = subprocess.run(
        ["node", APP / "mcp.mjs", target], env=env, input=wire, capture_output=True,
        encoding="utf8", timeout=45,
    )
    assert proc.returncode == 0, proc.stderr
    responses = {reply["id"]: reply for reply in map(json.loads, proc.stdout.splitlines()) if "id" in reply}
    assert responses[1]["result"]["serverInfo"]["name"] == "better-tools-1c", responses
    assert len(responses) == len(calls) + 1, responses
    return [responses[i]["result"] for i in range(2, len(calls) + 2)]


def content(reply):
    assert not reply.get("isError"), reply
    return reply["structuredContent"]


def check(base):
    main, addon = base / "Конфигурация", base / "Прокат"
    main_revision = fixture(main, "2.21")
    addon_revision = fixture(addon, "2.20", "ТД_")
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(runtime(main) / "test-profile"), ONEC_PYTHON=sys.executable)

    with reader(main, env) as url:
        workspace = http(url, "workspace")
        linked = http(url, "workspace", body=dict(
            op="project", revision=workspace["revision"], kind="extension", path=str(addon), owner="main",
        ))
        project = next(p for p in linked["projects"] if p["kind"] == "extension")
        assert project["owner"] == "main" and project["label"] == addon.name, project
        path = project["prefix"] + "Configuration.xml"
        before = source_snapshot(main, addon)

        extension, configuration, unknown, guide = stdio(
            url, env,
            call("get_metadata_catalog", projectName=addon.name),
            call("get_metadata_catalog", projectName=main.name),
            call("get_metadata_catalog", projectName="Несуществующий"),
            call("get_tool_guide", toolName="get_metadata_catalog"),
        )
        schema, main_schema = content(extension), content(configuration)
        # These are the same HTTP catalogs the IDE loads with the corresponding project paths.
        assert schema == http(url, "metadata", path)
        assert main_schema == http(url, "metadata")
        assert (schema["xmlVersion"], schema["prefix"], schema["conversionTargets"], schema["revision"]) == (
            "2.20", "ТД_", [], addon_revision,
        )
        assert (main_schema["xmlVersion"], main_schema["prefix"], main_schema["conversionTargets"],
                main_schema["revision"]) == ("2.21", "", ["2.20"], main_revision)
        assert "PaletteColor" in main_schema["kinds"] and "PaletteColor" not in schema["kinds"]
        assert unknown.get("isError") and "structuredContent" not in unknown, unknown
        assert "projectName" in unknown["content"][0]["text"], unknown
        guide = content(guide)
        assert "projectName" in guide["schema"]["required"] and "расширения" in guide["description"], guide

        owners = {
            "Document": ("Событие", {"Attribute", "TabularSection", "Command"}),
            "InformationRegister": ("Показатели", {"Dimension", "Resource", "Attribute", "Command"}),
            "AccumulationRegister": ("Обороты", {"Dimension", "Resource", "Attribute", "Command"}),
        }
        for kind, (_, members) in owners.items():
            assert kind in schema["kinds"], kind
            assert set(schema["children"][kind]) == members, (kind, schema["children"][kind])
            assert set(schema["descriptors"][kind]) == {"Form", "Template"}, kind
        assert schema["children"]["TabularSection"] == ["Attribute"]
        assert source_snapshot(main, addon) == before
        assert http(url, "workspace")["revision"] == linked["revision"]
        assert not runtime(addon).exists() and not (addon / ".build" / "BetterTools").exists()

        operations = []
        for kind, (name, members) in owners.items():
            address = f"{kind}.ТД_{name}"
            operations.append(dict(action="create", fqn=address))
            for member in sorted(members - {"Command"}):
                operations.append(dict(action="create", fqn=f"{address}.{member}.Проверка{member}"))
        operations.extend([
            dict(action="create", fqn="Document.ТД_Событие.TabularSection.ПроверкаTabularSection.Attribute.Количество"),
            dict(action="create", fqn="Document.ТД_Событие.Form.Карточка", formType="OBJECT"),
        ])
        reply, = stdio(url, env, call("apply_metadata_changes", projectName=addon.name, operations=operations))
        completed = content(reply)["completed"]
        assert [step["fqn"] for step in completed] == [item["fqn"] for item in operations]
        assert all(step["origin"] == "own" for step in completed)
        assert source_snapshot(main) == {p: data for p, data in before.items() if p.is_relative_to(main)}
        before_invalid = source_snapshot(main, addon)
        invalid_creations = stdio(
            url, env,
            call("create_metadata", projectName=addon.name, fqn="PaletteColor.Недоступный"),
            call("create_metadata", projectName=addon.name, fqn="Document.ТД_Событие.Dimension.Неверное"),
        )
        for invalid in invalid_creations:
            assert invalid.get("isError") and "Недопустимый вид" in invalid["content"][0]["text"], invalid
        assert source_snapshot(main, addon) == before_invalid
        latest_schema = http(url, "metadata", path)

    direct_env = dict(env, ZCODE_DATA_BASE_DIR=str(runtime(addon) / "test-profile"))
    direct, = stdio(addon, direct_env, call("get_metadata_catalog", projectName=addon.name))
    assert content(direct) == latest_schema
    assert source_snapshot(main, addon) == before_invalid


if __name__ == "__main__":
    with temporary_directory(prefix="bt-extension-catalog-") as temp:
        check(Path(temp).resolve())
    print("MCP extension catalog OK")
