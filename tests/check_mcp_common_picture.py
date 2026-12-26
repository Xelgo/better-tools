"""Read common pictures over real MCP stdio on disposable dumps.

Run from the repository root after installing desktop dependencies:
python -B tests/check_mcp_common_picture.py
"""

from base64 import b64decode
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "ZCode/packages/desktop/one-c"
sys.path[:0] = [str(APP), str(Path(__file__).resolve().parent / "ide")]
from check_forms import descriptor, write
from metadata import Dump
from pictures import description
from projects import Workspace
from storage import is_service_path, process_env, runtime, workspace_scope
from test_thumbnails import GIF, VARIANTS, png


def dump(root, names, *, extension=False):
    children = "".join(f"<CommonPicture>{name}</CommonPicture>" for name in names)
    properties = ("<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>"
                  "<NamePrefix>ТД_</NamePrefix>") if extension else ""
    write(root, "Configuration.xml", descriptor("Configuration", root.name, children, properties))
    for name in names:
        write(root, f"CommonPictures/{name}.xml", descriptor("CommonPicture", name))


def put_picture(root, name, format_, data):
    folder = root / "CommonPictures" / name / "Ext"
    image = folder / "Picture" / f"Picture.{format_}"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(data)
    (folder / "Picture.xml").write_bytes(description(b'<MetaDataObject version="2.20"/>', image, None))


def snapshot(root):
    return {path: (file.read_bytes(), file.stat().st_mtime_ns) for file in root.rglob("*")
            if not is_service_path(path := file.relative_to(root)) and file.is_file()}


def stdio(root, *calls):
    messages = [dict(id=1, method="initialize", params=dict(protocolVersion="2025-06-18",
                     capabilities={}, clientInfo=dict(name="common-picture-test", version="1"))),
                dict(method="notifications/initialized", params={})]
    messages.extend(dict(id=index, method="tools/call", params=dict(name=tool, arguments=args))
                    for index, (tool, args) in enumerate(calls, 2))
    data = "".join(json.dumps(dict(jsonrpc="2.0", **msg)) + "\n" for msg in messages)
    with workspace_scope(SimpleNamespace(runtime=runtime(root))):
        result = subprocess.run(["node", APP / "mcp.mjs", root], input=data, capture_output=True,
                                encoding="utf8", timeout=60, env=process_env())
    assert result.returncode == 0, result.stderr
    replies = {reply["id"]: reply for reply in map(json.loads, result.stdout.splitlines()) if "id" in reply}
    assert replies[1]["result"]["serverInfo"]["name"] == "better-tools-1c", replies[1]
    return [replies[index]["result"] for index in range(2, len(calls) + 2)]


def success(reply):
    assert not reply.get("isError"), reply
    return reply["structuredContent"]


def error(reply, message):
    assert reply.get("isError") and message in reply["content"][0]["text"], reply


def assert_image(reply, info, mime, data):
    assert success(reply) == info, reply
    text, image = reply["content"]
    assert text["type"] == "text" and json.loads(text["text"]) == info, reply
    assert (image["type"], image["mimeType"], b64decode(image["data"])) == ("image", mime, data), reply


def exercise(base):
    area, main, addon = (base / name for name in ("Область", "Конфигурация", "Прокат"))
    area.mkdir()
    name, main_only = "ТД_Инструмент", "ТолькоВКонфигурации"
    address = f"CommonPicture.{name}"
    dump(main, (name, main_only))
    dump(addon, (name,), extension=True)
    put_picture(main, name, "gif", GIF)
    workspace = Workspace(Dump(area))
    try:
        for kind, root, owner in (("configuration", main, ""), ("extension", addon, "main")):
            workspace.change(dict(op="project", revision=workspace.state["revision"], kind=kind,
                                  path=str(root), owner=owner))
    finally:
        workspace.close()

    selected = dict(projectName=addon.name, fqn=address)
    tool = "get_common_picture"
    before = snapshot(main), snapshot(addon)
    guide, details, empty = stdio(
        area, ("get_tool_guide", dict(toolName=tool)),
        ("get_metadata_details", dict(projectName=addon.name, objectFqns=[address])), (tool, selected))
    help_ = success(guide)
    assert "расширения" in help_["description"] and "projectName" in help_["schema"]["required"], guide
    assert success(details)["objects"][0]["origin"] == "own", details
    error(empty, "В общей картинке нет файла.")
    assert before == (snapshot(main), snapshot(addon))

    put_picture(addon, name, "zip", VARIANTS)
    before = snapshot(main), snapshot(addon)
    listed, image, primary, unknown, outside, missing = stdio(
        area, (tool, selected), (tool, dict(selected, variant=1)),
        (tool, dict(projectName=main.name, fqn=address, variant=0)),
        (tool, dict(selected, projectName="НеизвестныйПроект")), (tool, dict(selected, variant=3)),
        (tool, dict(selected, fqn=f"CommonPicture.{main_only}")))
    listing = success(listed)
    assert listing["fqn"] == address, listing
    variants = listing["variants"]
    assert [(v["variant"], v["density"], v.get("interface"), v["format"]) for v in variants] == [
        (0, "xdpi", None, "png"), (1, "ldpi", "version8_5", "png"), (2, "ldpi", None, "png")], listing
    expected = dict(variants[1], fqn=address)
    assert_image(image, expected, "image/png", png(2, 2, 2))
    assert_image(primary, dict(fqn=address, variant=0, density="ldpi", format="gif", bytes=len(GIF), width=1,
                               height=1), "image/gif", GIF)
    error(unknown, "Проверьте projectName")
    error(outside, "Нет варианта 3. Всего вариантов: 3.")
    error(missing, f'В расширении "{addon.name}" нет CommonPicture.{main_only}.')
    assert runtime(area).is_dir()
    assert not runtime(main).exists() and not runtime(addon).exists()
    assert before == (snapshot(main), snapshot(addon))

    direct, = stdio(addon, (tool, dict(selected, variant=1)))
    assert_image(direct, expected, "image/png", png(2, 2, 2))
    assert runtime(addon).is_dir()
    assert before == (snapshot(main), snapshot(addon))
    assert all(not (root / ".build/BetterTools").exists() for root in (area, main, addon))


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"), ONEC_NO_LSP="1"):
            exercise(base)
    print("MCP common picture OK (workspace and direct stdio)")
