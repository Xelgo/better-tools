"""Exercise set_common_picture through the real MCP stdio transport."""

from argparse import ArgumentParser
from base64 import b64encode
from contextlib import contextmanager
from pathlib import Path
import os
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Timer
from unittest.mock import patch
from uuid import uuid4

from check_forms import name
from check_metadata_scenarios import APP, MCP
from app import Dump
from designer_xml import namespaces
from ibcmd_auth import decode
from metadata import xml
from projects import Workspace
from storage import is_service_path, runtime


FIXTURES = APP.parents[2] / "config/provider/regression/fixtures"
ALTERNATE = APP.parent / "test/e2e/fixtures/fs/conversation-session/conversation-session-stop-tool-results/first.png"
TOOL = "set_common_picture"


@contextmanager
def stdio(root):
    with subprocess.Popen(
            ["node", APP / "mcp.mjs", root], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            encoding="utf8") as proc:
        timeout = Timer(120, proc.kill)
        timeout.start()
        try:
            yield MCP(proc)
        finally:
            timeout.cancel()
            proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


def configuration(root, label, prefix="", platform_seed=None):
    root.mkdir()
    ns = namespaces("app cfg cmi ent lf style sys v8 v8ui web win xr xs xsi", "2.20")
    extension = ("<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
                 "<ObjectBelonging>Adopted</ObjectBelonging>"
                 f"<NamePrefix>{prefix}</NamePrefix>") if prefix else ""
    contained = ""
    if platform_seed is not None:
        extension += ("<ConfigurationExtensionCompatibilityMode>Version8_3_27</ConfigurationExtensionCompatibilityMode>"
                      "<CompatibilityMode>Version8_3_27</CompatibilityMode>"
                      "<DefaultRunMode>ManagedApplication</DefaultRunMode>")
        contained = "".join(
            f"<xr:ContainedObject><xr:ClassId>{item.text}</xr:ClassId><xr:ObjectId>{uuid4()}</xr:ObjectId></xr:ContainedObject>"
            for item in platform_seed.findall("InternalInfo/ContainedObject/ClassId"))
    (root / "Configuration.xml").write_text(
        f'<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses"{ns} version="2.20">'
        f'<Configuration uuid="{uuid4()}"><InternalInfo>{contained}</InternalInfo>'
        f'<Properties><Name>{label}</Name>{extension}</Properties>'
        '<ChildObjects/></Configuration></MetaDataObject>', encoding="utf-8-sig")


def snapshot(root):
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*")
            if path.is_file() and not is_service_path(path.relative_to(root))}


def encoded(data):
    return b64encode(data).decode("ascii")


def versions(state):
    return {key: state[key] for key in ("revision", "pictureRevision")}


def exercise(workspace, extension, prefix, picture_name, command_name):
    png, alternate = (FIXTURES / "color.png").read_bytes(), ALTERNATE.read_bytes()
    with stdio(workspace) as client:
        label = next(p["name"] for p in client.call("list_projects")["projects"] if p["kind"] == "extension")
        guide = client.call("get_tool_guide", toolName=TOOL)
        assert set(guide["schema"]["properties"]) == {"projectName", "fqn", "revision", "pictureRevision", "imageBase64"}

        def addon(tool, **args):
            return client.call(tool, projectName=label, **args)

        obj = addon("create_metadata", fqn=f"CommonPicture.{picture_name}")
        fqn = f"CommonPicture.{prefix}{picture_name}"
        assert obj["fqn"] == fqn
        command = addon("create_metadata", fqn=f"CommonCommand.{command_name}",
                        properties=[dict(name="Picture", value=fqn)])
        descriptor = extension / obj["path"]
        command_file = extension / command["path"]
        assert xml(command_file)[0].findtext("Properties/Picture/Ref") == fqn
        ext = descriptor.with_suffix("") / "Ext"
        binary = ext / "Picture/Picture.png"
        before_main = snapshot(workspace)
        before = snapshot(extension)

        def write(state, data, **args):
            return addon(TOOL, **(dict(fqn=fqn, imageBase64=encoded(data), **versions(state)) | args))

        empty = addon(TOOL, fqn=fqn)
        assert not (empty["hasImage"] or empty["archive"] or empty["readOnly"])
        assert snapshot(extension) == before and not ext.exists()
        addon(TOOL, fqn=fqn, imageBase64=encoded(png), error=True)
        write(empty, png[:33], error=True)
        assert snapshot(extension) == before and not ext.exists()

        first = write(empty, png)
        assert first["hasImage"] and first["revision"] == empty["revision"]
        assert first["pictureRevision"] != empty["pictureRevision"]
        assert binary.read_bytes() == png
        assert xml(ext / "Picture.xml").findtext("Picture/Abs") == "Picture.png"
        assert addon(TOOL, fqn=fqn) == first

        before_update = snapshot(extension)
        write(empty, alternate, error=True)  # The XML revision still matches.
        write(first, alternate, revision="0" * 64, error=True)
        write(first, alternate, imageBase64="@@@", error=True)
        write(first, alternate, imageBase64="A" * (4 * ((16 * 1024 * 1024 + 2) // 3)), error=True)
        write(first, alternate, filePath=str(ALTERNATE), error=True)
        damaged = bytearray(alternate)
        damaged[30] ^= 1
        write(first, damaged, error=True)
        addon(TOOL, fqn="CommonPicture." + name(), error=True)
        addon(TOOL, fqn=command["fqn"], error=True)
        assert snapshot(extension) == before_update

        second = write(first, alternate)
        assert binary.read_bytes() == alternate and second["pictureRevision"] != first["pictureRevision"]
        assert addon(TOOL, fqn=fqn) == second
        assert {path: content for path, content in snapshot(extension).items()
                if ext.relative_to(extension) not in path.parents} == before
        assert snapshot(workspace) == before_main
        assert not (extension / ".metadata").exists() and runtime(workspace).is_dir()

        main = client.call("create_metadata", fqn="CommonPicture." + name())
        current = client.call(TOOL, fqn=main["fqn"])
        stored = client.call(TOOL, fqn=main["fqn"], imageBase64=encoded(png), **versions(current))
        assert stored["hasImage"]
        main_binary = (workspace / main["path"]).with_suffix("") / "Ext/Picture/Picture.png"
        assert main_binary.read_bytes() == png and binary.read_bytes() == alternate

        orphan = name()
        orphan_path = workspace / "CommonPictures" / (orphan + ".xml")
        orphan_path.write_bytes((workspace / main["path"]).read_bytes().replace(
            main["fqn"].split(".")[1].encode(), orphan.encode()).replace(main["uuid"].encode(), str(uuid4()).encode()))
        orphan_fqn = "CommonPicture." + orphan
        details = client.call(TOOL, fqn=orphan_fqn)
        client.call(TOOL, fqn=orphan_fqn, imageBase64=encoded(png), error=True, **versions(details))
        assert not orphan_path.with_suffix("").exists()

        root_id = xml(workspace / "Configuration.xml")[0].get("uuid")
        picture_id = main["uuid"]
        rules = workspace / "Ext/ParentConfigurations.bin"
        rules.parent.mkdir(exist_ok=True)
        rules.write_text(f'{{6,0,1,{root_id},0,{root_id},"1.0","Vendor","Пример",2,'
                         f'1,0,{root_id},{root_id},0,0,{picture_id},{picture_id},0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}',
                         encoding="utf-8-sig")
        protected = client.call(TOOL, fqn=main["fqn"])
        assert protected["readOnly"] and versions(protected) == versions(stored)
        protected_files = snapshot(workspace)
        client.call(TOOL, fqn=main["fqn"], imageBase64=encoded(alternate), error=True, **versions(protected))
        assert snapshot(workspace) == protected_files
    return fqn, second


class Designer:
    def __init__(self, executable, workspace):
        self.executable = executable
        self.work = runtime(workspace) / "tmp"
        self.work.mkdir(parents=True)
        self.db = self.work / "db"
        self.log_number = 0

    def run(self, *args, create=False):
        self.log_number += 1
        log = self.work / f"designer-{self.log_number}.log"
        command = ["CREATEINFOBASE", f"File={self.db};"] if create else ["DESIGNER", "/F", self.db, *args]
        env = dict(os.environ, TMP=str(self.work), TEMP=str(self.work), TMPDIR=str(self.work))
        result = subprocess.run([self.executable, *command, "/DisableStartupDialogs", "/DisableStartupMessages",
                                 "/Out", log], cwd=self.work, env=env, timeout=90)
        output = decode(log.read_bytes()) if log.exists() else ""
        assert result.returncode == 0, (command, output)

    def verify(self, extension, fqn):
        batch = self.work / "extensions"
        shutil.copytree(extension, batch / extension.name, ignore=shutil.ignore_patterns(".BetterTools", ".metadata"))
        self.run("/LoadConfigFromFiles", batch, "-AllExtensions")
        self.run("/UpdateDBCfg", "-Extension", extension.name)
        output = self.work / "round-trip"
        self.run("/DumpConfigToFiles", output, "-Extension", extension.name)
        resources = output / "CommonPictures" / fqn.split(".")[1] / "Ext"
        assert xml(resources / "Picture.xml").findtext("Picture/Abs") == "Picture.png"
        assert (resources / "Picture/Picture.png").read_bytes() == ALTERNATE.read_bytes()
        assert any(xml(file)[0].findtext("Properties/Picture/Ref") == fqn
                   for file in (output / "CommonCommands").glob("*.xml"))
        print("Designer: extension loaded, applied and re-exported with PNG and command reference")


def main(designer=None):
    with TemporaryDirectory(prefix="bt-324-") as folder:
        root = Path(folder).resolve()
        workspace, extension = root / name(), root / "Прокат"
        prefix = "ТД_"
        if designer:
            platform = Designer(designer, workspace)
            platform.run(create=True)
            platform.run("/DumpConfigToFiles", workspace)
        else:
            configuration(workspace, workspace.name)
        seed = xml(workspace / "Configuration.xml")[0] if designer else None
        configuration(extension, extension.name, prefix, seed)
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(runtime(workspace) / "test-profile"), ONEC_NO_LSP="1"):
            ws = Workspace(Dump(workspace))
            try:
                ws.change(dict(op="project", revision=ws.state["revision"], kind="extension", path=str(extension),
                               owner="main"))
            finally:
                ws.close()
            fqn, saved = exercise(workspace, extension, prefix, "Инструмент", name())
            with stdio(extension) as client:
                assert client.call(TOOL, fqn=fqn) == saved
            if designer:
                platform.verify(extension, fqn)
    print("MCP stdio: extension, configuration, replacement, refusals, references and direct reopen OK")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--designer", type=Path, help="Path to 1cv8 for the optional 8.3.27 round trip")
    args = parser.parse_args()
    main(args.designer.resolve() if args.designer else None)
