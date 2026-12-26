"""Real stdio MCP and Designer builds of two disposable external objects."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.request import Request, urlopen

from check_external_build import create_base, installed, managed_form, program, run_platform
from check_metadata_scenarios import APP, MCP, reader
from creation import companion, fragment, register
from designer_xml import ext_xml
from metadata import external_object, xml


def ide(url, route="workspace", **body):
    endpoint = url + "/api/" + route
    if not body:
        with urlopen(endpoint, timeout=20) as reply:
            return json.load(reply)
    data = json.dumps(dict(body, revision=ide(url)["revision"])).encode()
    headers = {"Origin": url, "X-1C-Editor": "1", "Content-Type": "application/json"}
    with urlopen(Request(endpoint, data=data, headers=headers), timeout=20) as reply:
        return json.load(reply)


def schema_fixture(descriptor):
    spec = dict(kind="Template", name="Схема", templateType="DataCompositionSchema")
    version = "2.20"
    owner = external_object(descriptor)
    templates = descriptor.with_suffix("") / "Templates"
    path = templates / spec["name"] / "Ext"
    path.mkdir(parents=True)
    (templates / "Схема.xml").write_bytes(ext_xml(
        "MetaDataObject", "http://v8.1c.ru/8.3/MDClasses", "v8 xr", fragment(spec, owner, version=version),
        version, versioned=True))
    filename, content = companion(spec, version, owner)
    (path / filename).write_bytes(content)
    descriptor.write_bytes(register(descriptor.read_bytes(), "Template", spec["name"]))


def wait_for(client, project, admitted, state="done"):
    assert admitted["state"] == "queued", admitted
    deadline = monotonic() + 90
    while True:
        status = client.call("get_external_build_status", projectName=project)
        assert status["buildId"] == admitted["buildId"], status
        if status["state"] not in ("queued", "running"):
            assert status["state"] == state, status
            return status
        assert monotonic() < deadline, status
        sleep(0.1)


def saved_module(client, project, path, text):
    args = dict(projectName=project, modulePath=path)
    revision = client.call("read_module_source", **args)["revision"]
    return client.call("write_module_source", **args, revision=revision, source=text)


def snapshot(path):
    return path.stat().st_mtime_ns, path.read_bytes()


def roundtrip(platform, result, destination):
    destination.mkdir()
    descriptor = destination / (result.stem + ".xml")
    run_platform([platform / program("1cv8"), "DESIGNER", "/DisableStartupDialogs", "/DisableStartupMessages",
                  "/DumpExternalDataProcessorOrReportToFiles", descriptor, result, "/Out", destination / "dump.log"],
                 cwd=destination)
    return descriptor


def exercise(root, platform_version, platform):
    workspace, shared = root / "Workspace", root / "Внешние"
    workspace.mkdir()
    (workspace / "Configuration.xml").write_text(
        "<MetaDataObject><Configuration><Properties><Name>Контекст</Name></Properties></Configuration></MetaDataObject>",
        encoding="utf8")
    report, processor = "Сводка", "Проверка"
    expected = {report: shared / "bin/Сводка.erf", processor: shared / "bin/Проверка.epf"}
    revisions = {}
    paths = {}
    fqn = f"ExternalReport.{report}.Template.Схема"
    with reader(workspace) as url:
        state = ide(url, op="newProject", label=shared.name, kind="externalFolder", path=str(root),
                    owner="main", version=platform_version)
        group = state["projects"][-1]["id"]
        for name, kind in ((report, "report"), (processor, "processor")):
            project = ide(url, op="newExternalMember", id=group, kind=kind, name=name)["projects"][-1]
            descriptor = Path(project["path"])
            folder = managed_form(descriptor)
            paths[name] = folder + "/Form/Module.bsl"
            if kind == "report":
                schema_fixture(descriptor)

        scratch = workspace / ".metadata/BetterTools/tmp/bt-343"
        scratch.mkdir()
        db = scratch / "db"
        create_base(platform, db)
        ide(url, op="bind", owner="main", base=dict(kind="file", name="Проверка MCP", folder=str(db),
                                                  version=platform_version))
        with subprocess.Popen(["node", APP / "mcp.mjs", url], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, encoding="utf8") as proc:
            try:
                client = MCP(proc)
                for name in expected:
                    assert client.call("get_external_build_status", projectName=name) == {"state": "idle"}
                client.call("get_external_build_status", error=True, projectName=shared.name)
                for name in (processor, report):
                    for number in range(3):
                        change = saved_module(client, name, paths[name], f"// {name} редакция {number}")
                        revisions[name] = change["revision"]
                    status = wait_for(client, name, change["build"])
                    assert status["outputPath"] == str(expected[name])
                    assert expected[name].stat().st_size
                    if name == processor:
                        assert not expected[report].exists()
                        processor_before = snapshot(expected[processor])
                    else:
                        assert snapshot(expected[processor]) == processor_before

                args = dict(projectName=processor, modulePath=paths[processor])
                first = client.call("get_external_build_status", projectName=processor)
                client.call("write_module_source", error=True, revision="stale", source="// Ошибка", **args)
                unchanged = saved_module(client, processor, paths[processor], f"// {processor} редакция 2")
                assert "build" not in unchanged and unchanged["revision"] == revisions[processor]
                assert client.call("get_external_build_status", projectName=processor) == first

                args = dict(projectName=report, fqn=fqn)
                doc = client.call("read_dcs", **args)
                query = "ВЫБРАТЬ 343 КАК Значение"
                changes = [dict(op="set", id="set:НаборДанных1", prop="query", value=query)]
                edited = client.call("edit_dcs", revision=doc["revision"], operations=changes, **args)
                assert edited["changed"]
                latest = wait_for(client, report, edited["build"])
                assert latest["outputPath"] == str(expected[report])
                assert snapshot(expected[processor]) == processor_before
                client.call("edit_dcs", error=True, revision=doc["revision"], operations=changes, **args)
                unchanged = client.call("edit_dcs", revision=edited["revision"], operations=changes, **args)
                assert not unchanged["changed"] and "build" not in unchanged
                assert client.call("get_external_build_status", projectName=report) == latest

                for name, result in expected.items():
                    exported = roundtrip(platform, result, scratch / name)
                    assert f"// {name} редакция 2" in (exported.parent / paths[name]).read_text("utf-8-sig")
                    if name == report:
                        schema = exported.with_suffix("") / "Templates/Схема/Ext/Template.xml"
                        assert xml(schema).findtext("dataSet/query") == query

                report_before = snapshot(expected[report])
                db.rename(scratch / "unavailable")
                failed = saved_module(client, report, paths[report], "// Сохранено при ошибке сборки")
                status = wait_for(client, report, failed["build"], "error")
                assert status["lastSuccessfulPath"] == str(expected[report]) and "outputPath" not in status
                assert "1Cv8.1CD" in status["message"]
                assert "Сохранено при ошибке" in (shared / report / paths[report]).read_text("utf-8-sig")
                assert snapshot(expected[report]) == report_before and snapshot(expected[processor]) == processor_before
                assert not (shared / ".metadata").exists()
                assert set((shared / "bin").iterdir()) == set(expected.values())
            finally:
                proc.stdin.close()
                proc.wait(timeout=15)

    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile"), ONEC_PYTHON=sys.executable, ONEC_NO_LSP="1")
    with subprocess.Popen(["node", APP / "mcp.mjs", shared], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, encoding="utf8", env=env) as proc:
        try:
            client = MCP(proc)
            assert client.call("get_external_build_status", projectName=report) == {"state": "idle"}
            changed = saved_module(client, report, paths[report], "// Прямое открытие")
            status = wait_for(client, report, changed["build"])
            assert status["outputPath"] == str(expected[report]) and snapshot(expected[report]) != report_before
            assert snapshot(expected[processor]) == processor_before
        finally:
            proc.stdin.close()
            proc.wait(timeout=15)


if __name__ == "__main__":
    version = sys.argv[1] if len(sys.argv) > 1 else "8.3.27"
    version, platform = next((v, p) for v, p in installed().items() if v == version or v.startswith(version + "."))
    with TemporaryDirectory(prefix="bt-343-") as tmp:
        exercise(Path(tmp), version, platform)
    print("MCP stdio: EPF and ERF, form modules and DCS, roundtrip, failure and direct open OK")
