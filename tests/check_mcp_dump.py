"""Verify direct CF/CFE export via MCP on an independent Designer file infobase."""

import argparse
from contextlib import closing, contextmanager
from hashlib import file_digest
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from check_metadata_scenarios import APP, MCP
from app import Conflict, revision, save
from creation import catalog, create
from metadata import Dump, indexed, xml
from platform1c import arguments
from platform_paths import installed, program
from platform_session import PlatformSession
from project_setup import export, generation_id, run
from projects import Workspace
from storage import prepare_private_dir, project_data, runtime, workspace_scope


def designer(folder, base, work, *flags):
    log = work / "designer.log"
    run([folder / program("1cv8"), "DESIGNER", *arguments(base), "/DisableStartupDialogs", "/DisableStartupMessages",
         *flags, "/Out", log], work, log, base=base, timeout=90)


def fixture(root, area, work, folder, version):
    def empty(name):
        log = work / "create.log"
        run([folder / program("1cv8"), "CREATEINFOBASE", f"File={name};", "/Lru", "/DisableStartupDialogs",
             "/DisableStartupMessages", "/Out", log], work, log, timeout=90)
        db = work / name
        assert (db / "1Cv8.1CD").stat().st_size
        return dict(kind="file", name=name, folder=str(db), version=version)

    seed, selected, control = [empty(name) for name in ("seed", "selected", "control")]
    empty_backup = work / "empty.dt"
    designer(folder, seed, work, "/DumpIB", empty_backup)
    designer(folder, control, work, "/RestoreIB", empty_backup)
    suffix = uuid4().hex[:8]
    name, adopted, field = "Дополнение" + suffix, "Справочник" + suffix, "Поле" + suffix
    src, addon = root / "Исходники", root / "Расширение"
    export(folder, seed, src)
    dump = Dump(src)
    path = create(dump, dict(kind="Catalog", name=adopted, revision=catalog(dump)["revision"]), Conflict)["item"]["path"]
    save(dump, dict(path=path, revision=revision((src / path).read_bytes()), changes={},
                    structure=dict(add=[dict(kind="Attribute", parent="0.0", name=field, type="string")])))
    designer(folder, seed, work, "/LoadConfigFromFiles", src)
    designer(folder, seed, work, "/UpdateDBCfg")
    with closing(PlatformSession(folder, seed)) as session:
        session.command(f"config extensions create --extension={name} --name-prefix=ТСТ_ "
                        f"--purpose=customization --synonym=\"ru='{name}'\"", 60)
    export(folder, seed, addon, extension=name)
    with closing(Workspace(Dump(area))) as ws:
        def change(**body):
            return ws.change(dict(revision=ws.state["revision"], **body))

        project = change(op="project", path=str(src), kind="configuration", label="Основа")["projects"][-1]
        extension = change(op="project", path=str(addon), kind="extension", label="Заимствования",
                           owner=project["id"])["projects"][-1]
        result = change(op="borrow", id=extension["id"], path=path, kind="Catalog", name=adopted)
        assert result["created"], result
        ref = next(ref for node, ref in indexed(xml(src / path)[0], "0.0", "ChildObjects")
                   if node.tag == "Attribute" and node.findtext("Properties/Name") == field)
        result = change(op="borrow", id=extension["id"], path=path, kind="Attribute", name=field, ref=ref)
        assert result["created"], result
        app = change(op="bind", owner=project["id"], base=selected)["apps"][-1]["id"]
        second = change(op="bind", owner=project["id"], base=control)["apps"][-1]["id"]
        bins = {item["id"]: project_data(Path(item["path"]), ws) / "bin" for item in (project, extension)}
    assert path == f"Catalogs/{adopted}.xml"
    designer(folder, seed, work, "/LoadConfigFromFiles", addon, "-Extension", name)
    designer(folder, seed, work, "/UpdateDBCfg", "-Extension", name)
    prepared_backup = work / "prepared.dt"
    designer(folder, seed, work, "/DumpIB", prepared_backup)
    designer(folder, selected, work, "/RestoreIB", prepared_backup)
    return selected, control, project, extension, app, second, bins, name, path, field


@contextmanager
def stdio(area):
    with subprocess.Popen(["node", APP / "mcp.mjs", area], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          encoding="utf8") as proc:
        try:
            client = MCP(proc)
            del client.project
            yield client
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise
            assert proc.returncode == 0, proc.returncode


def generations(folder, base, name):
    return [generation_id(folder, base, extension, None, "Проверка") for extension in ("", name)]


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def finish(client, result):
    assert result["state"] == "running" and result["next"] == "get_configuration_dump", result
    deadline = monotonic() + 75
    while result["state"] == "running":
        assert monotonic() < deadline, result
        result = client.call("get_configuration_dump", operationId=result["operationId"])
    return result


def exercise(root, area, work, folder, version):
    selected, control, project, extension, app, second, bins, name, path, field = fixture(root, area, work, folder, version)
    source_db = Path(selected["folder"]) / "1Cv8.1CD"
    before = generations(folder, selected, name)
    assert all(before), before
    reference = work / "reference"
    export(folder, selected, reference / "main")
    export(folder, selected, reference / "addon", extension=name)
    before_sha = digest(source_db)
    marker = b"#344 filesystem-only marker"
    for item in (project, extension):
        descriptor = Path(item["path"]) / "Configuration.xml"
        raw = descriptor.read_bytes()
        descriptor.write_bytes(raw + b"\n<!-- " + marker + b" -->\n")

    with stdio(area) as client:
        for tool in ("dump_configuration", "get_configuration_dump"):
            assert client.call("get_tool_guide", toolName=tool)["schema"]
        client.call("dump_configuration", error=True, projectName=project["label"])
        client.call("dump_configuration", error=True, projectName=extension["label"], projectId=project["id"],
                    applicationId=app)
        client.call("dump_configuration", error=True, projectName=project["label"], applicationId="unknown")
        client.call("dump_configuration", error=True, projectName=project["label"], applicationId=app,
                    path=str(work / "outside.cf"))
        client.call("get_configuration_dump", error=True, operationId="unknown")

        def dump(item, app_id):
            result = finish(client, client.call("dump_configuration", projectName=item["label"], projectId=item["id"],
                                                applicationId=app_id, waitSeconds=0))
            assert result["state"] == "done" and (result["projectId"], result["applicationId"]) == (item["id"], app_id), result
            ext = "cfe" if item is extension else "cf"
            assert result["format"] == ext
            flags = [step["command"] for step in result["steps"] if "command" in step]
            assert flags == ["1cv8 DESIGNER /DumpCfg" + (" -Extension" if ext == "cfe" else "")], flags
            output = Path(result["path"])
            assert output == bins[item["id"]] / f"{app_id}.{ext}" and output.stat().st_size
            return output

        cf, cfe = dump(project, app), dump(extension, app)
        after_sha = digest(source_db)
        previous = digest(cfe)
        ext_descriptor = Path(extension["path"]) / "Configuration.xml"
        raw = ext_descriptor.read_bytes()
        try:
            missing = "НетТакогоРасширения"
            ext_descriptor.write_bytes(raw.replace(f"<Name>{name}</Name>".encode(), f"<Name>{missing}</Name>".encode(), 1))
            assert ext_descriptor.read_bytes() != raw
            result = finish(client, client.call("dump_configuration", projectName=extension["label"], applicationId=app,
                                                waitSeconds=0))
            assert result["state"] == "error" and "path" not in result, result
        finally:
            ext_descriptor.write_bytes(raw)
        assert digest(cfe) == previous
        other = dump(project, second)
        assert other != cf and digest(other) != digest(cf)

    direct = Path(project["path"])
    with closing(Workspace(Dump(direct))) as ws:
        binding = ws.change(dict(op="bind", revision=ws.state["revision"], owner="main", base=selected))["apps"][0]
        direct_bin = project_data(direct, ws) / "bin"
    with stdio(direct) as client:
        main, = client.call("list_projects")["projects"]
        opened = finish(client, client.call("dump_configuration", projectName=main["name"], waitSeconds=0))
        direct_cf = direct_bin / (binding["id"] + ".cf")
        assert opened["state"] == "done" and Path(opened["path"]) == direct_cf and direct_cf.stat().st_size
        assert direct_cf.is_relative_to(runtime(direct)) and direct_cf != cf

    assert generations(folder, selected, name) == before
    designer(folder, control, work, "/LoadCfg", cf)
    designer(folder, control, work, "/UpdateDBCfg")
    designer(folder, control, work, "/LoadCfg", cfe, "-Extension", name)
    designer(folder, control, work, "/UpdateDBCfg", "-Extension", name)
    original_xml, roundtrip_xml = work / "original", work / "roundtrip"

    def attribute(obj):
        return next(a for a in obj.findall("ChildObjects/Attribute") if a.findtext("Properties/Name") == field)

    for base, output in ((selected, original_xml), (control, roundtrip_xml)):
        export(folder, base, output / "main")
        export(folder, base, output / "addon", extension=name)
        owner = xml(output / "main" / path)[0]
        borrowed = xml(output / "addon" / path)[0]
        assert borrowed.findtext("Properties/ObjectBelonging") == "Adopted"
        assert borrowed.findtext("Properties/ExtendedConfigurationObject").lower() == owner.get("uuid").lower()
        assert attribute(borrowed).findtext("Properties/ObjectBelonging") == "Adopted"
        assert attribute(borrowed).findtext("Properties/ExtendedConfigurationObject").lower() == attribute(owner).get("uuid").lower()
        for kind in ("main", "addon"):
            assert marker not in (output / kind / "Configuration.xml").read_bytes()
    for kind in ("main", "addon"):
        for relative in ("Configuration.xml", path):
            assert (original_xml / kind / relative).read_bytes() == (reference / kind / relative).read_bytes()
            assert (original_xml / kind / relative).read_bytes() == (roundtrip_xml / kind / relative).read_bytes()
    print(f"1C {version}: CF/CFE loaded into a separate restored base and adoption verified")
    print(f"Source generation IDs unchanged: {before}; 1Cv8.1CD SHA-256: {before_sha} -> {after_sha}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="8.3.27.2130")
    version = parser.parse_args().version
    folder = installed().get(version)
    if folder is None:
        parser.error(f"Install Designer {version} first")
    with TemporaryDirectory(prefix="bt-344-") as tmp:
        root = Path(tmp).resolve()
        area = root / "workspace"
        area.mkdir()
        service = prepare_private_dir(runtime(area))
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile"), ONEC_NO_LSP="1"):
            with workspace_scope(SimpleNamespace(runtime=service)):
                exercise(root, area, service, folder, version)
