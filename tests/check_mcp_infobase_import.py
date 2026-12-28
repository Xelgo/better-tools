"""Exercise stdio import on an independently restored empty file infobase."""

import argparse
from contextlib import contextmanager
from hashlib import file_digest
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET

from check_metadata_scenarios import APP, MCP
from metadata import xml
from platform1c import arguments
from platform_paths import installed, program
from project_setup import export, generation_id, run
from storage import prepare_private_dir, runtime, workspace_scope


@contextmanager
def stdio(*args):
    with subprocess.Popen(
        ["node", APP / "mcp.mjs", *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8"
    ) as proc:
        try:
            yield MCP(proc, select_project=False)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise
            assert proc.returncode == 0, proc.returncode


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def designer(folder, base, cwd, *options):
    log = cwd / "designer.log"
    run([folder / program("1cv8"), "DESIGNER", *arguments(base), "/Lru", "/DisableStartupDialogs",
         "/DisableStartupMessages", *options, "/Out", log], cwd, log, base=base, timeout=90)


def configuration(path):
    cfg = xml(path / "Configuration.xml").find("Configuration")
    assert cfg is not None
    language, = cfg.find("ChildObjects")
    assert language.tag == "Language" and language.text == "Русский"
    lang = xml(path / "Languages/Русский.xml").find("Language/Properties")
    assert lang.findtext("LanguageCode") == "ru"
    # Не сравниваем UUID: Конфигуратор генерирует их при выгрузке пустой конфигурации.
    return (
        ET.tostring(cfg.find("Properties")),
        ET.tostring(cfg.find("ChildObjects")),
        ET.tostring(lang),
        ET.tostring(xml(path / "ConfigDumpInfo.xml")),
    )


def exercise(area, work, version, folder):
    def base(name):
        target = work / name
        target.mkdir()
        return dict(name=name, kind="file", folder=str(target), version=version)

    seed, restored, control = (base(name) for name in ("seed", "restored", "control"))
    backup = work / "empty.dt"
    for row in (seed, restored, control):
        log = work / "create.log"
        run([folder / program("1cv8"), "CREATEINFOBASE", f"File={row['name']};", "/Lru",
             "/DisableStartupDialogs", "/DisableStartupMessages", "/Out", log], work, log, timeout=90)
        assert (Path(row["folder"]) / "1Cv8.1CD").stat().st_size
        if row is seed:
            designer(folder, row, work, "/DumpIB", backup)
            assert backup.stat().st_size
        else:
            designer(folder, row, work, "/RestoreIB", backup)
    control_db = Path(control["folder"]) / "1Cv8.1CD"
    control_hashes = {"afterRestore": digest(control_db)}
    generation = generation_id(folder, control, "", None, "Контроль")
    control_hashes["afterGenerationId"] = digest(control_db)
    reference = work / "reference"
    export(folder, control, reference)
    control_hashes["afterDumpConfigToFiles"] = digest(control_db)
    if generation:
        assert generation_id(folder, control, "", None, "Повторная сверка") == generation
        control_hashes["afterGenerationRecheck"] = digest(control_db)

    db = Path(restored["folder"]) / "1Cv8.1CD"
    before = digest(db)
    with stdio(area) as client:
        empty = client.call("list_projects")
        assert empty["projects"] == [] and empty["workspace"]["path"] == str(area)
        registry, = (area / ".BetterTools").glob("*/workspace.json")
        registry_before = registry.read_bytes()
        status = client.call("get_server_status")
        assert status["project"] is None and set(status["tools"]) == client.tools, status
        assert {"get_server_status", "import_infobase", "get_infobase_import"} <= set(status["tools"]), status
        selected_version = next((item for item in status["versions"] if item == version), None)
        assert selected_version is not None, status
        assert registry.read_bytes() == registry_before and digest(db) == before
        request = dict(folder=restored["folder"], version=selected_version, projectName="Импорт", applicationName="Копия ИБ")
        client.call("get_configuration_properties", error=True, projectName=request["projectName"])
        for tool in ("import_infobase", "get_infobase_import"):
            assert "schema" in client.call("get_tool_guide", toolName=tool)
        client.call("import_infobase", error=True, **dict(request, folder=str(work / "missing")))
        client.call("import_infobase", error=True, **dict(request, version="0.0.0.0"))
        client.call("import_infobase", error=True, **dict(request, projectName="../ДругойКаталог"))
        client.call("import_infobase", error=True, **request, password="forbidden")
        client.call("import_infobase", error=True, **request, createBase=True)
        client.call("update_database", error=True, projectName=request["projectName"], confirm=True)
        assert client.call("list_projects") == empty
        occupied = area / "Занято"
        occupied.mkdir()
        keep = occupied / "keep.txt"
        keep.write_text("keep", encoding="utf8")
        client.call("import_infobase", error=True, **dict(request, projectName=occupied.name))
        assert list(occupied.iterdir()) == [keep] and keep.read_text("utf8") == "keep"
        assert digest(db) == before
        result = client.call("import_infobase", **request, waitSeconds=0, initGit=True)
        assert result["state"] == "running" and result["next"] == "get_infobase_import", result
        operation = result["operationId"]
        for _ in range(12):
            result = client.call("get_infobase_import", operationId=operation, waitSeconds=5)
            if result["state"] != "running":
                break
        assert result["state"] == "done", result
        commands = [step["command"] for step in result["steps"] if "command" in step]
        expected = ["1cv8 DESIGNER /GetConfigGenerationID", "1cv8 DESIGNER /DumpConfigToFiles"]
        if generation:
            expected.append(expected[0])
        assert commands == expected, result
        cfg = area / result["configurationPath"]
        assert cfg == area / request["projectName"] / "cf" / "Configuration.xml"
        assert configuration(cfg.parent) == configuration(reference)
        assert result["git"]["created"] and Path(result["git"]["root"]) == cfg.parent
        listing = client.call("list_projects")
        project, = listing["projects"]
        app, = project["applications"]
        assert (project["id"], project["name"], project["kind"]) == (
            result["projectId"], request["projectName"], "configuration"
        )
        assert (app["id"], app["name"], app["default"], app["updates"]) == (
            result["applicationId"], request["applicationName"], True, [project["name"]]
        )
        after = digest(db)
        registry_after, config_after = registry.read_bytes(), cfg.read_bytes()
        populated = client.call("get_server_status")
        assert populated == dict(status, project={key: project[key] for key in ("id", "name", "kind")}), populated
        assert registry.read_bytes() == registry_after and cfg.read_bytes() == config_after and digest(db) == after
        client.call("import_infobase", error=True, **dict(request, projectName="Дубль"))
        assert not (area / "Дубль").exists()
    with stdio(area) as client:
        assert client.call("list_projects") == listing
        client.call("get_infobase_import", error=True, operationId=operation)
    with stdio(cfg.parent) as client:
        direct, = client.call("list_projects")["projects"]
        assert direct["kind"] == "configuration" and direct["id"] == "main"
        direct_status = client.call("get_server_status")
        assert direct_status == dict(status, project={key: direct[key] for key in ("id", "name", "kind")}), direct_status
    assert digest(db) == after, "Restart or direct open touched the file infobase"
    after_export = work / "after"
    export(folder, restored, after_export)
    assert configuration(after_export) == configuration(reference)
    print(f"1C {version}; Configuration.xml, ConfigDumpInfo.xml and Русский verified")
    print(f"Designer commands via MCP: {commands}")
    print(f"Control 1Cv8.1CD SHA-256: {control_hashes}")
    print(f"MCP 1Cv8.1CD SHA-256: before={before}; after={after}; after verification export={digest(db)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="8.3.27.2130")
    version = parser.parse_args().version
    folder = installed().get(version)
    if folder is None:
        parser.error(f"Install Designer {version} first")
    with TemporaryDirectory(prefix="bt-310-") as tmp:
        root = Path(tmp).resolve()
        area = root / "workspace"
        area.mkdir()
        service = prepare_private_dir(runtime(area))
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile"), ONEC_NO_LSP="1"):
            with workspace_scope(SimpleNamespace(runtime=service)):
                exercise(area, service, version, folder)
