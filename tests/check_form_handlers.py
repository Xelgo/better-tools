"""Event binding and BSL generation against disposable forms."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from check_forms import name, write, project, descriptor
from check_metadata_scenarios import APP, MCP, reader
from check_extension_borrow import files
from app import Dump, document, save
from extension_borrow import borrow
from metadata import xml


def exercise(tmp):
    src, addon = tmp / "src", tmp / "ext"
    field, table, attr, prefix = name(), name(), name(), name() + "_"
    sample = project(src)
    desc, path = sample["path"] + ".xml", sample["path"] + "/Ext/Form.xml"
    module = path[:-4] + "/Module.bsl"
    write(src, path, f"""<Form version="2.21" xmlns:v8="v8">
        <AutoCommandBar name="{name()}" id="-1"/><ChildItems>
        <InputField name="{field}" id="1"/><Table name="{table}" id="2"><DataPath>{attr}</DataPath></Table>
        </ChildItems><Attributes><Attribute name="{attr}" id="1"><Type><Type>DynamicList</Type></Type>
        <MainAttribute>true</MainAttribute></Attribute></Attributes></Form>""")
    write(addon, "Configuration.xml", descriptor("Configuration", name(), properties=(
        f"<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose><NamePrefix>{prefix}</NamePrefix>")))
    base, ext = Dump(src), Dump(addon)
    ext.base_configuration = str(src)

    def doc():
        return document(dump, path, dump.path(path).read_bytes())

    def bind(**options):
        state = doc()
        return save(dump, dict(path=path, revision=state["revision"],
                    bindCommand=dict({"moduleRevision": state["bindingInfo"]["moduleRevision"]}, **options)))

    def reject(**options):
        before = files(dump.root)
        try:
            bind(**options)
        except ValueError:
            assert files(dump.root) == before
        else:
            raise AssertionError(options)

    def ref(key):
        return next(n["id"] for n in doc()["nodes"] if n["name"] == key)

    dump = base
    reject(event="OnOpen", handler="оТкРыТь", createHandler=True)
    reject(command=name(), handler="Close", createHandler=True, generation="server")
    plain = dict(event="OnOpen", handler=name(), createHandler=True)
    reject(**plain, callType="before")
    bind(**plain, generation="serverNoContext")
    assert xml(src / path).find("Events/Event").attrib == {"name": "OnOpen"}
    method = plain["handler"]
    text = (src / module).read_text("utf-8-sig")
    assert f"Процедура {method}(Отказ)\n\t{method}НаСервереБезКонтекста();" in text
    assert f"&НаСервереБезКонтекста\nПроцедура {method}НаСервереБезКонтекста()" in text
    command = name()
    bind(command=command, handler=command, createHandler=True, generation="server")
    assert f"Процедура {command}(Команда)\n\t{command}НаСервере();" in (src / module).read_text("utf-8-sig")
    server = dict(event="OnCreateAtServer", handler=name(), createHandler=True)
    reject(**server, generation="client")
    bind(**server, generation="server")
    assert f"&НаСервере\nПроцедура {server['handler']}(Отказ, СтандартнаяОбработка)" in (src / module).read_text("utf-8-sig")
    invalid = name()
    write(src, module, (src / module).read_text("utf-8-sig") +
          f"\n&НаСервере\nАсинх Процедура {invalid}(Отказ, СтандартнаяОбработка)\nКонецПроцедуры\n")
    assert all(m["name"] != invalid for m in doc()["bindingInfo"]["methods"])
    reject(event="OnCreateAtServer", handler=invalid, createHandler=True)
    table_event = dict(event="OnGetDataAtServer", elementRef=ref(table), handler=name())
    result = bind(**table_event, generation="serverNoContext", createHandler=True)
    assert dict(name=table_event["handler"], context="НаСервереБезКонтекста", count=3) in result["bindingInfo"]["methods"]
    assert bind(**table_event)["revision"] == result["revision"]
    legacy, empty = name(), name()
    write(src, module, (src / module).read_text("utf-8-sig") +
          f"\n&AtClient\nAsync Procedure {legacy}(Item, Data, StandardProcessing)\nEndProcedure\n"
          f"\n&НаКлиенте\nПроцедура {empty}()\nКонецПроцедуры\n")
    write(src, path, (src / path).read_text("utf-8-sig").replace(
        f"<Action>{command}</Action>", f"<Action>{empty}</Action>"))
    unchanged = (src / module).read_bytes()
    for event in ("StartChoice", "ChoiceProcessing"):
        bind(event=event, elementRef=ref(field), handler=legacy)
        reject(event=event, elementRef=ref(field), handler=method)
    reject(command=name(), button=name(), handler=empty)
    bind(command=command, button=name(), handler=empty, createHandler=True)
    assert xml(src / path).findtext("Commands/Command/Action") == empty
    assert (src / module).read_bytes() == unchanged
    fresh = name()
    bind(event="StartChoice", elementRef=ref(field), handler=fresh, createHandler=True)
    assert f"{fresh}(Элемент, ДанныеВыбора, ВыборДобавлением, СтандартнаяОбработка)" in (src / module).read_text("utf-8-sig")
    original = files(src)
    borrow(base, ext, desc, dict(name=sample["form"], kind="Form"))
    dump = ext
    raw = (addon / path).read_bytes()
    snapshot = raw[raw.index(b"<BaseForm"):]
    info = doc()["bindingInfo"]
    assert info["borrowed"] and info["extensionPrefix"] == prefix
    assert info["eventTargets"][ref(field)]["borrowed"]
    after, before, override = (prefix + name() for _ in range(3))
    bind(event="OnOpen", handler=after, createHandler=True)
    bind(event="OnOpen", handler=before, createHandler=True, callType="before")
    reject(event="OnOpen", handler="")
    reject(event="OnOpen", handler=override, createHandler=True, callType="instead")
    reject(event="OnOpen", handler=override, createHandler=True, callType="modificationAndControl")
    reject(event="OnOpen", handler=override, createHandler=True, callType=[])
    bind(event="OnOpen", handler="", callType="before")
    bind(event="OnOpen", handler=override, createHandler=True, callType="instead")
    current = xml(addon / path)
    assert [(e.get("callType"), e.text) for e in current.findall("Events/Event")] == [
        ("Override", override), ("After", after)]
    assert before in (addon / module).read_text("utf-8-sig")
    element = dict(event="OnChange", elementRef=ref(field), handler=prefix + name(), createHandler=True)
    reject(**element, moduleRevision="stale")
    reject(**element, generation="unknown")
    bind(**element, generation="server", callType="after")
    current = xml(addon / path)
    assert current.find("ChildItems/InputField/Events/Event").get("callType") == "After"
    assert (addon / path).read_bytes().endswith(snapshot)
    text = (addon / module).read_text("utf-8-sig")
    assert "ПродолжитьВызов" not in text and "&Вместо" not in text and "&После" not in text
    assert f"Процедура {override}(Отказ)\n\t\nКонецПроцедуры" in text
    conflict = prefix + name()
    write(addon, module, text + f"\n&НаСервере\nПроцедура {conflict}НаСервере()\nКонецПроцедуры")
    reject(event="OnOpen", handler=conflict, generation="server", createHandler=True)
    assert files(src) == original

    # Old exports may omit the implicit Before. Keep this hook when adding After.
    raw = (addon / path).read_bytes().replace(b' callType="Override"', b"", 1)
    (addon / path).write_bytes(raw)
    event = next(e for e in doc()["bindingInfo"]["events"] if e["event"] == "OnOpen")
    assert [b["callType"] for b in event["bindings"]] == ["before", "after"]
    bind(event="OnOpen", handler="", callType="after")
    assert override == xml(addon / path).findtext("Events/Event")
    reject(event="OnOpen", handler=name(), createHandler=True, callType="instead")
    bind(event="OnOpen", handler="", callType="before")
    assert xml(addon / path).find("Events") is None
    pair = prefix + name()
    bind(event="OnOpen", handler=pair, createHandler=True, callType="instead", generation="serverNoContext")
    assert xml(addon / path).find("Events/Event").get("callType") == "Override"
    text = (addon / module).read_text("utf-8-sig")
    assert f"Процедура {pair}(Отказ)\n\t\nКонецПроцедуры" in text
    assert f"{pair}НаСервереБезКонтекста();" not in text
    assert f"&НаСервереБезКонтекста\nПроцедура {pair}НаСервереБезКонтекста()" in text
    assert "ПродолжитьВызов" not in text
    reject(event="OnOpen", handler=pair, createHandler=True, callType="instead", generation="server")
    # Async declarations also occupy a method name; do not create a duplicate sync handler.
    asynchronous = prefix + name()
    write(addon, module, text + f"\n&НаКлиенте\nАсинх Процедура {asynchronous}(Отказ)\nКонецПроцедуры")
    unchanged = (addon / module).read_bytes()
    bind(event="OnOpen", handler=asynchronous, createHandler=True, callType="instead")
    assert xml(addon / path).findtext("Events/Event") == asynchronous
    assert (addon / module).read_bytes() == unchanged


def bridge(src):
    sample = project(src)
    form = f"Document.{sample['doc']}.Form.{sample['form']}"
    module = src / (sample["path"] + "/Ext/Form/Module.bsl")
    with reader(src) as url, subprocess.Popen(["node", APP / "mcp.mjs", url],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8") as proc:
        try:
            client = MCP(proc)
            for tool, options, mode, suffix in (
                ("bind_form_event", dict(event="OnOpen"), "serverNoContext", "НаСервереБезКонтекста"),
                ("bind_form_command", dict(command=name()), "server", "НаСервере"),
            ):
                state = client.call("get_form_layout_snapshot", formPath=form)
                method = name()
                args = dict(formPath=form, revision=state["revision"], moduleRevision=state["moduleRevision"],
                            handler=method, createHandler=True, **options)
                client.call(tool, True, **args, generation="unknown")
                client.call(tool, True, **args, callType="after")
                client.call(tool, **args, generation=mode)
                text = module.read_text("utf-8-sig")
                assert f"\t{method}{suffix}();" in text
                assert f"&{suffix}\nПроцедура {method}{suffix}()" in text
        finally:
            proc.terminate()


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        exercise(Path(directory))
        bridge(Path(directory) / "bridge")
    print("OK: form event handlers, extension modes, client/server pairs and conflict guards")
