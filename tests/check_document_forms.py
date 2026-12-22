"""Document form wizard and purpose changes in a disposable 1C file base."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from check_metadata_scenarios import APP, MCP, reader, sync_playwright, expect, xml


def exercise(folder, exe):
    def run(*args):
        p = subprocess.run([exe, "infobase", *args, f"--db-path={folder/'db'}", f"--data={folder/'data'}"],
                           capture_output=True)
        log = p.stdout + p.stderr
        assert not p.returncode and b"[ERROR]" not in log, log.decode("utf8", "replace")

    root, out = folder/"input", folder/"output"
    run("create")
    run("config", "export", root)
    forms = Path("Documents/Документ1/Forms")
    with reader(root) as url, sync_playwright() as pw, subprocess.Popen(
        ["node", APP/"mcp.mjs", url], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8"
    ) as proc:
        try:
            client = MCP(proc)
            client.call("create_metadata", fqn="Document.Документ1")
            client.call("create_metadata", fqn="Document.Документ1.Attribute.Реквизит1")
            custom = "Document.Документ1.Form.Форма1"
            client.call("create_metadata", fqn=custom, formType="CUSTOM")
            state = client.call("get_form_layout_snapshot", formPath=custom)
            client.call("bind_form_command", formPath=custom, button="КнопкаПроба", command="Проба",
                        handler="Проба", revision=state["revision"], moduleRevision=state["moduleRevision"],
                        createHandler=True)
            client.call("create_metadata", fqn="Document.Документ1.Form.БезУказанияТипа")
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width":1450,"height":915})
            page.set_default_timeout(8000)
            errors = []
            page.on("pageerror", lambda exc:errors.append(str(exc)))
            page.goto(url)
            page.fill("#filter", "Документ1")
            def open_forms():
                page.locator("#tree .label").get_by_text("Документ1", exact=True).first.click()
                page.locator("#objectTabs").get_by_text("Формы", exact=True).click()
            for key, name in [("OBJECT","ФормаДокумента"),("LIST","ФормаСписка"),("CHOICE","ФормаВыбора")]:
                open_forms()
                page.locator("#objectPage").get_by_role("button",name="Создать форму…").click()
                radios = page.locator("#metadataPurpose input")
                expect(radios).to_have_count(4)
                expect(radios.first).to_be_checked()
                if key == "CHOICE":
                    page.fill("#metadataName","СвояФорма")
                    page.check('#metadataPurpose input[value="LIST"]')
                    expect(page.locator("#metadataName")).to_have_value("СвояФорма")
                    page.fill("#metadataName","")
                page.check(f'#metadataPurpose input[value="{key}"]')
                expect(page.locator("#metadataName")).to_have_value(name)
                page.check("#metadataDefault")
                if key=="CHOICE":
                    page.screenshot(path=".tools/document-form-purpose.png")
                page.click("#metadataDone")
                page.wait_for_function("n=>active?.mode==='form' && active.ready && active.n.label===n",arg=name)
                assert page.evaluate("active.doc.documentPurpose")==key
            open_forms()
            page.locator("#ownerForms").get_by_text("Форма1",exact=True).dblclick()
            raw = root/forms/"Форма1/Ext/Form.xml"
            code = raw.parent/"Form/Module.bsl"
            before, module = raw.read_bytes(), code.read_bytes()
            def change(key):
                page.click("#formPurpose")
                page.check(f'#editPurpose input[value="{key}"]')
                page.click("#wsApply")
                expect(page.locator("#wsDialog")).to_be_hidden()
                page.wait_for_function("p=>active.doc.documentPurpose===p",arg=key)
            change("OBJECT")
            assert page.evaluate("'Объект.Реквизит1' in active.doc.formPaths")
            page.click("#undoDraft")
            assert page.evaluate("!active.dirty && active.doc.documentPurpose==='CUSTOM'")
            page.click("#redoDraft")
            assert raw.read_bytes()==before
            page.keyboard.press("Control+s")
            page.wait_for_function("!active.dirty && !active.saving")
            assert code.read_bytes()==module and xml(raw).find(".//Button").get("name")=="КнопкаПроба"
            page.keyboard.press("Control+w")
            page.keyboard.press("Control+Shift+t")
            page.wait_for_function("active?.n.label==='Форма1' && active.ready && active.doc.documentPurpose==='OBJECT'")
            change("LIST")
            change("OBJECT")
            page.keyboard.press("Control+s")
            page.wait_for_function("!active.dirty && !active.saving")
            assert code.read_bytes()==module and xml(raw).find(".//Button").get("name")=="КнопкаПроба"
            open_forms()
            page.locator("#ownerForms").get_by_text("ФормаСписка",exact=True).dblclick()
            change("CHOICE")
            change("LIST")
            page.keyboard.press("Control+s")
            page.wait_for_function("!active.dirty && !active.saving")
            open_forms()
            expect(page.locator("#mainForms select")).to_have_count(3)
            page.select_option('#mainForms [data-key="DefaultObjectForm"] select',"Форма1")
            page.wait_for_function("active.dirty && !active.previewing")
            page.click('#ownerForms [title="Переместить вверх"]')
            page.wait_for_function("!active.previewing")
            page.keyboard.press("Control+s")
            page.wait_for_function("!active.dirty && !active.saving")
            assert not errors,errors
            browser.close()
        finally:
            proc.terminate()
    run("config", "import", root)
    run("config", "apply", "--force")
    run("config", "export", out)
    for directory in (root,out):
        owner = xml(directory/"Documents/Документ1.xml")[0]
        for slot, name in [("Object","Форма1"), ("List","ФормаСписка"), ("Choice","ФормаВыбора")]:
            assert owner.findtext("Properties/Default"+slot+"Form")=="Document.Документ1.Form."+name
        for name in ("ФормаДокумента","Форма1","БезУказанияТипа","ФормаСписка","ФормаВыбора"):
            form = xml(directory/forms/name/"Ext/Form.xml")
            main, = [a for a in form.findall("Attributes/Attribute") if a.findtext("MainAttribute")=="true"]
            if name in ("ФормаСписка","ФормаВыбора"):
                assert main.findtext("Settings/MainTable")=="Document.Документ1"
                table, = form.findall("ChildItems/Table")
                assert table.findtext("DataPath")==main.get("name")
                assert (table.findtext("ChoiceMode")=="true") == (name=="ФормаВыбора")
            else:
                assert main.findtext("Type/Type")=="cfg:DocumentObject.Документ1"
    print("Document form wizard, change, undo, save and 1C round trip OK",exe)


if __name__=="__main__":
    os.environ["ONEC_NO_LSP"]="1"
    for version in sys.argv[1:] or ["8.3.27.2214","8.5.1.1529"]:
        with tempfile.TemporaryDirectory(prefix="bt-document-forms-") as tmp:
            exercise(Path(tmp),f"C:/Program Files/1cv8/{version}/bin/ibcmd.exe")
