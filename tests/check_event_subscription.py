"""Event subscription acceptance on an isolated Designer export."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from check_forms import descriptor, expect, name, reader, sync_playwright, write
from clean_dump import launch
from metadata import xml


def exercise(root):
    doc, sub, server, client, locked = (name() for _ in range(5))
    sub_path = f"EventSubscriptions/{sub}.xml"
    module = root / f"CommonModules/{server}/Ext/Module.bsl"
    write(root, "Configuration.xml", descriptor("Configuration", name(),
          f"<Document>{doc}</Document><EventSubscription>{sub}</EventSubscription>" +
          "".join(f"<CommonModule>{m}</CommonModule>" for m in (server, client, locked))))
    write(root, f"Documents/{doc}.xml", descriptor("Document", doc))
    write(root, sub_path, descriptor("EventSubscription", sub, properties="<Source/><Event/><Handler/>"))
    for key in (server, client, locked):
        flag = "false" if key == client else "true"
        write(root, f"CommonModules/{key}.xml", descriptor("CommonModule", key,
              properties=f"<Server>{flag}</Server><ServerCall>false</ServerCall>"))
    uid = xml(root / f"CommonModules/{locked}.xml")[0].get("uuid")
    server_xml = root / f"CommonModules/{server}.xml"
    before = server_xml.read_bytes()
    server_uid = xml(server_xml)[0].get("uuid")
    supplier = name()

    def set_support(mode):
        write(root, "Ext/ParentConfigurations.bin",
              f'{{6,0,1,{uid},0,{uid},"1.0","Vendor","{supplier}",2,0,0,{uid},{uid},'
              f'{mode},0,{server_uid},{server_uid},0,0,0,1,0,0,0,1,0,1,0,1,1,1,1}}')

    set_support(1)
    with reader(root) as url, sync_playwright() as pw:
        browser = launch(pw)
        page = browser.new_page(viewport={"width": 1420, "height": 820})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(6500)

        def open_sub():
            page.wait_for_selector("#tree .projectRow")
            page.fill("#filter", sub)
            page.locator("#tree").get_by_text(sub, exact=True).first.click()
            expect(source).to_be_visible()

        def save():
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")

        source = page.locator('#objectPage [data-key="Source"] select')
        event = page.locator('#objectPage [data-key="Event"] select')
        create = page.locator('#objectPage [title="Создать обработчик"]')
        options = page.locator("#wsDialog[open] #moduleEventList option")
        page.goto(url)
        open_sub()
        expect(create).to_be_disabled()
        source.select_option(label="ДокументМенеджер." + doc)
        assert event.locator("option").all_text_contents()[-5:] == [
            "ОбработкаПолученияДанныхВыбора", "ОбработкаПолученияФормы",
            "ОбработкаПолученияПолейПредставления", "ОбработкаПолученияПредставления",
            "ОбработкаПослеЗаписиВерсийИсторииДанных"]
        event.select_option("FormGetProcessing")
        source.select_option(label="ПерерасчетНаборЗаписей")
        expect(event).to_have_value("")
        assert event.locator("option").all_text_contents()[-3:] == [
            "ПередЗаписью", "ПриЗаписи", "ОбработкаПроверкиЗаполнения"]
        page.click("#undoDraft")
        expect(event).to_have_value("FormGetProcessing")
        page.click("#redoDraft")
        save()
        assert xml(root / sub_path)[0].findtext("Properties/Source/TypeSet") == "cfg:RecalculationRecordSet"
        source.select_option(label="ДокументОбъект." + doc)
        assert event.locator("option").all_text_contents()[-10:] == [
            "ПриУстановкеНовогоНомера", "ПриКопировании", "ОбработкаЗаполнения", "ПередЗаписью",
            "ПриЗаписи", "ПередУдалением", "ОбработкаПроведения", "ОбработкаУдаленияПроведения",
            "ОбработкаПроверкиЗаполнения", "ОбработкаФормированияПоВерсииИсторииДанных"]
        event.select_option(label="ПриЗаписи")
        expect(page.locator('#palette [data-key="Event"] select')).to_have_value("OnWrite")
        page.locator('#palette [title="Выбрать источники"]').click()
        types = page.locator("#metadataTypes")
        document = types.get_by_role("checkbox", name="ДокументОбъект." + doc, exact=True)
        catalog = types.get_by_role("checkbox", name="СправочникОбъект", exact=True)
        expect(document).to_be_checked()
        page.fill("#metadataSearch", "СправочникОбъект")
        catalog.check()
        page.fill("#metadataSearch", doc)
        expect(document).to_be_checked()
        page.click("#metadataDone")
        expect(event).to_have_value("OnWrite")
        assert "Posting" not in event.locator("option").evaluate_all("opts => opts.map(o => o.value)")
        page.click("#undoDraft")
        expect(source).to_have_value("cfg:DocumentObject." + doc)
        create.click()
        expect(options).to_have_text([server])
        page.click("#wsCancel")
        assert not module.exists()
        create.click()
        expect(options).to_have_text([server])
        server_xml.write_bytes(before.replace(b"<Server>true", b"<Server>false"))
        page.click("#wsApply")
        expect(page.locator("#wsError")).not_to_be_empty()
        page.click("#wsCancel")
        create.click()
        expect(page.locator("#wsDialog[open] #wsApply")).to_be_disabled()
        page.click("#wsCancel")
        assert not module.exists()
        server_xml.write_bytes(before)
        create.click()
        expect(options).to_have_text([server])
        set_support(0)
        page.click("#wsApply")
        expect(page.locator("#wsError")).not_to_be_empty()
        page.click("#wsCancel")
        assert not module.exists()
        set_support(1)
        create.click()
        expect(options).to_have_text([server])
        page.click("#wsApply")
        page.wait_for_function("active.mode === 'bsl' && active.dirty")
        assert not module.exists()
        draft = page.evaluate("active.model.getValue()")
        open_sub()
        create.click()
        page.click("#wsApply")
        expect(page.locator("#status")).to_contain_text("Имя уже занято")
        assert page.evaluate("active.model.getValue()") == draft
        save()
        assert f"Процедура {sub}(Источник, Отказ) Экспорт" in module.read_text("utf-8-sig")
        open_sub()
        save()
        props = xml(root / sub_path)[0].find("Properties")
        assert props.findtext("Source/Type") == "cfg:DocumentObject." + doc
        assert props.findtext("Event") == "OnWrite"
        assert props.findtext("Handler") == f"CommonModule.{server}.{sub}"
        set_support(0)
        page.reload()
        open_sub()
        expect(event).to_have_value("OnWrite")
        page.locator('#objectPage [title="Перейти к обработчику"]').click()
        page.wait_for_function("active.mode === 'bsl' && active.ready")
        assert page.evaluate("active.support === 0 && !active.dirty")
        assert not errors, errors
        browser.close()


def linked_project(base, source_type):
    workspace, root = base / "workspace", base / "linked"
    doc, foreign_doc, sub, old_name, handler = (name() for _ in range(5))
    descriptor_path = f"EventSubscriptions/{sub}.xml"
    file = root / descriptor_path
    unknown = f"{source_type}.{old_name}"
    old_entry = f"<v8:TypeSet>{unknown}</v8:TypeSet>"
    known = f"cfg:DocumentObject.{doc}"
    write(workspace, "Configuration.xml", descriptor("Configuration", name(), f"<Document>{foreign_doc}</Document>"))
    write(workspace, f"Documents/{foreign_doc}.xml", descriptor("Document", foreign_doc))
    write(root, "Configuration.xml", descriptor("Configuration", name(),
          f"<Document>{doc}</Document><EventSubscription>{sub}</EventSubscription>"))
    write(root, f"Documents/{doc}.xml", descriptor("Document", doc))
    write(root, descriptor_path, descriptor("EventSubscription", sub,
          properties=f"<Source>{old_entry}</Source>"
                     f"<Event>OnWrite</Event><Handler>CommonModule.{handler}.{sub}</Handler>")
          .replace('xmlns:v8=', 'xmlns:foreign="urn:synthetic-source" xmlns:v8=', 1))
    original = file.read_bytes()

    with reader(workspace) as url, sync_playwright() as pw:
        browser = launch(pw)
        page = browser.new_page(viewport={"width": 1420, "height": 820})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)
        page.click("#addProject")
        page.fill("#wsPath", str(root))
        page.click("#wsApply")
        expect(page.locator("#wsDialog")).to_be_hidden()
        expect(page.locator("#tree .projectRow")).to_have_count(2)

        source = page.locator('#palette [data-key="Source"] select')
        raw_event = page.locator('#palette [data-key="Event"] input')
        edit = page.locator('#palette [title="Выбрать источники"]')
        dialog = page.locator("#metadataDialog")
        document = dialog.get_by_role("checkbox", name="ДокументОбъект." + doc, exact=True)
        missing = dialog.get_by_role("checkbox", name=unknown, exact=True)
        catalog = dialog.get_by_role("checkbox", name="СправочникОбъект", exact=True)

        def open_sub():
            page.fill("#filter", sub)
            page.locator("#tree").get_by_text(sub, exact=True).first.click()
            expect(edit).to_be_visible()

        def save():
            page.click("#save")
            page.wait_for_function("!active.saving && !active.dirty")

        open_sub()
        expect(source).to_have_value(unknown)
        expect(raw_event).to_have_value("OnWrite")
        edit.click()
        expect(missing).to_be_checked()
        page.fill("#metadataSearch", foreign_doc)
        expect(dialog.get_by_role("checkbox")).to_have_count(0)
        page.fill("#metadataSearch", "")
        missing.uncheck()
        page.click("#metadataCancel")
        expect(source).to_have_value(unknown)
        edit.click()
        expect(missing).to_be_checked()
        catalog.check()
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        edit.click()
        expect(catalog).not_to_be_checked()
        page.click("#metadataDone")
        assert page.evaluate("!active.dirty") and file.read_bytes() == original

        edit.click()
        page.fill("#metadataSearch", doc)
        document.check()
        page.click("#metadataDone")
        expect(source).to_have_value(unknown + "\n" + known)
        expect(raw_event).to_have_value("OnWrite")
        assert file.read_bytes() == original
        save()
        assert old_entry in file.read_text("utf-8-sig")
        props = xml(file)[0].find("Properties")
        assert [(item.tag, item.text) for item in props.find("Source")] == [("TypeSet", unknown), ("Type", known)]
        assert props.findtext("Event") == "OnWrite"

        page.reload()
        open_sub()
        expect(raw_event).to_have_value("OnWrite")
        edit.click()
        expect(document).to_be_checked()
        expect(missing).to_be_checked()
        missing.uncheck()
        page.click("#metadataDone")
        expect(source).to_have_value(known)
        event = page.locator('#palette [data-key="Event"] select')
        expect(event).to_have_value("OnWrite")
        event.select_option("Posting")
        save()

        edit.click()
        document.uncheck()
        page.click("#metadataDone")
        expect(source).to_have_value("")
        expect(event).to_be_disabled()
        page.click("#undoDraft")
        expect(event).to_have_value("Posting")
        page.click("#redoDraft")
        save()
        props = xml(file)[0].find("Properties")
        assert len(props.find("Source")) == 0 and props.findtext("Event") == ""
        assert props.findtext("Handler") == f"CommonModule.{handler}.{sub}"
        page.reload()
        open_sub()
        edit.click()
        expect(dialog.locator('#metadataTypes input:checked')).to_have_count(0)
        page.click("#metadataCancel")
        assert not (root / ".metadata").exists() and not (root / ".build").exists()
        assert not errors, errors
        browser.close()


def platform(base, exe):
    from creation import catalog, create
    from metadata import Dump
    from properties import inspect_xml, patch_xml

    def run(*args):
        proc = subprocess.run([exe, "infobase", *args, f"--db-path={base/'db'}", f"--data={base/'data'}"],
                              cwd=base, capture_output=True, timeout=150)
        log = (proc.stdout + proc.stderr).decode("utf8", "replace")
        if proc.returncode or "[ERROR]" in log or "[WARN]" in log:
            raise RuntimeError(log[-2500:])

    root, out = base / "src", base / "out"
    run("create")
    run("config", "export", root)
    dump = Dump(root)

    def new(kind, key):
        spec = dict(name=key, kind=kind, revision=catalog(dump)["revision"])
        return create(dump, spec, ValueError)["item"]["path"]

    doc, server = name(), name()
    new("Document", doc)
    new("CommonModule", server)
    methods, expected = [], {}
    for source, event, args in (
        ("DocumentObject." + doc, "OnWrite", "Отказ"),
        ("DocumentManager." + doc, "PresentationFieldsGetProcessing", "Поля, СтандартнаяОбработка"),
        ("RecalculationRecordSet", "BeforeWrite", "Отказ, Замещение"),
    ):
        key = name()
        rel = new("EventSubscription", key)
        raw = (root / rel).read_bytes()
        props = inspect_xml(raw)["nodes"][0]["props"]
        expected[rel] = dict(Source="cfg:" + source, Event=event, Handler=f"CommonModule.{server}.{key}")
        changes = {p["id"]: expected[rel][p["key"]] for p in props if p["key"] in expected[rel]}
        (root / rel).write_bytes(patch_xml(raw, changes))
        methods.append(f"Процедура {key}(Источник, {args}) Экспорт\nКонецПроцедуры\n")
    write(root, f"CommonModules/{server}/Ext/Module.bsl", "\n".join(methods))
    run("config", "import", root)
    run("config", "export", out)
    for rel, values in expected.items():
        props = inspect_xml((out / rel).read_bytes())["nodes"][0]["props"]
        assert {p["key"]: p["value"] for p in props if p["key"] in values} == values, props
    print("Subscriptions round-trip OK", exe)


if __name__ == "__main__":
    for binary in sys.argv[1:]:
        with TemporaryDirectory() as base:
            platform(Path(base), binary)
    with TemporaryDirectory() as base:
        exercise(Path(base) / "src")
    for source_type in ("cfg:DefinedType", "foreign:DocumentObject"):
        with TemporaryDirectory() as base:
            linked_project(Path(base), source_type)
    print("Event subscription OK")
