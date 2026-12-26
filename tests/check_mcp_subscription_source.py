"""Run with python -B tests/check_mcp_subscription_source.py and the desktop Node dependencies."""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_forms import descriptor, name, write
from check_metadata_scenarios import APP, MCP, reader
from metadata import Dump, xml
from projects import Workspace
from storage import runtime


@contextmanager
def stdio(target):
    with subprocess.Popen(
        ["node", APP / "mcp.mjs", target], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8"
    ) as proc:
        try:
            yield MCP(proc)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise
        assert proc.returncode == 0, proc.returncode


LEGACY = "xsi:FutureType"
LEGACY_XML = "<v8:TypeSet>xsi:Future&#84;ype</v8:TypeSet>"


def seed(root, doc, subscription, *, extension=False):
    settings = "<ConfigurationExtensionPurpose>Customization</ConfigurationExtensionPurpose>" if extension else ""
    write(root, "Configuration.xml", descriptor("Configuration", root.name,
          f"<Document>{doc}</Document><EventSubscription>{subscription}</EventSubscription>", settings))
    write(root, f"Documents/{doc}.xml", descriptor("Document", doc))
    path = f"EventSubscriptions/{subscription}.xml"
    write(root, path, descriptor("EventSubscription", subscription, properties=
          f"<Source>{LEGACY_XML}</Source><Event/><Handler/>"))
    return root / path


def exercise(client, file, project, doc, subscription):
    fqn = "EventSubscription." + subscription
    bare = "DocumentObject." + doc
    valid, generic = "cfg:" + bare, "cfg:DocumentObject"

    def details(full=False):
        item, = client.call("get_metadata_details", projectName=project, objectFqns=[fqn], full=full)["objects"]
        return item

    def args(value):
        return dict(projectName=project, fqn=fqn, properties=[dict(name="Source", value=value)])

    before, original = file.read_bytes(), details()
    assert original["properties"]["Source"] == LEGACY
    cases = (
        (bare, "обязателен префикс cfg:", valid),
        ([bare], "обязателен префикс cfg:", valid),
        ([valid, "cfg:DocumentObject."], "Некорректное значение", "cfg:DocumentObject."),
        ("xsi:" + bare, "Некорректное значение", "xsi:" + bare),
        ([valid, " " + valid], "Повторяется тип", valid),
    )
    for value, reason, reference in cases:
        arguments = args(value)
        arguments["properties"].insert(0, dict(name="Comment", value="Отказ отменяет всю запись"))
        reply = client.request("tools/call", dict(name="modify_metadata", arguments=arguments))
        message = reply["content"][0]["text"]
        assert reply.get("isError") and reason in message and reference in message, (value, reply)
        assert file.read_bytes() == before and details() == original, value

    for value, expected in (
        ([valid, LEGACY, generic], [("Type", valid), ("TypeSet", LEGACY), ("TypeSet", generic)]),
        (valid, [("Type", valid)]),
        ([valid, generic], [("Type", valid), ("TypeSet", generic)]),
    ):
        result = client.call("modify_metadata", **args(value))
        saved = details(full=True)
        field, = [p for p in saved["properties"] if p["key"] == "Source"]
        expected_value = "\n".join(item for _, item in expected)
        assert saved["revision"] == result["revision"] and field["value"] == expected_value, saved
        assert details()["properties"]["Source"] == expected_value
        assert [(item.tag, item.text) for item in xml(file)[0].find("Properties/Source")] == expected
        if LEGACY in expected_value:
            assert LEGACY_XML in file.read_text("utf-8-sig")

    guide = client.call("get_tool_guide", toolName="modify_metadata")["description"]
    assert all(part in guide for part in ("Source", "массив строк", "cfg:DocumentObject.ТД_ОперацияПроката")), guide


def check(base):
    area, addon, direct = (base / part for part in ("Основная", "Расширение", "ПрямоеОткрытие"))
    doc, subscription = name(), name()
    main_file = seed(area, doc, subscription)
    addon_file = seed(addon, doc, subscription, extension=True)
    direct_file = seed(direct, doc, subscription)
    with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(base / "profile"), ONEC_PYTHON=sys.executable, ONEC_NO_LSP="1"):
        ws = Workspace(Dump(area))
        try:
            ws.change(dict(op="project", revision=ws.state["revision"], kind="extension", path=str(addon), owner="main"))
        finally:
            ws.close()

        before = main_file.read_bytes()
        with reader(area) as url, stdio(url) as client:
            exercise(client, addon_file, addon.name, doc, subscription)
        assert main_file.read_bytes() == before
        assert runtime(area).is_dir() and not runtime(addon).exists() and not (addon / ".build").exists()
        print("MCP stdio: extension outside Workspace OK", flush=True)

        with stdio(direct) as client:
            exercise(client, direct_file, direct.name, doc, subscription)
        assert runtime(direct).is_dir() and not (direct / ".build").exists()
        print("MCP stdio: direct opening of the main configuration OK", flush=True)


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        check(Path(directory).resolve())
