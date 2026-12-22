"""Removal review through an isolated reader, MCP and the real editor. No database or 1C."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from check_metadata_scenarios import reader, MCP, APP, sync_playwright, expect

os.environ['ONEC_NO_LSP']='1'
obj='Catalog.ММ_ПроверкаУдаления'
attr=obj+'.Attribute.ТестовоеПоле'
empty=obj+'.Attribute.БезИспользований'
module='Catalogs/ММ_ПроверкаУдаления/Ext/ObjectModule.bsl'
form=obj+'.Form.ФормаЭлемента'

def check(c,root,page,url):
    for f in [obj,attr,empty,obj+'.Attribute.ТестовоеПоле2']:
        c.call("create_metadata",fqn=f)
    c.call("create_metadata",fqn=form,formFields=["ТестовоеПоле"])
    def write(text):
        rev=c.call("read_module_source",modulePath=module)["revision"]
        c.call("write_module_source",modulePath=module,revision=rev,source=text)
    write("Процедура Проверка()\n ЭтотОбъект.тЕСТОВОЕполе = ТестовоеПоле;\nКонецПроцедуры")
    review=c.call("review_attribute_removal",fqn=attr,limit=2)
    print("review",review["total"],review["results"],flush=True)
    assert review["total"]==5
    more=c.call("review_attribute_removal",fqn=attr,reviewToken=review["reviewToken"],offset=2)
    print(more["results"],flush=True)
    assert len(more["results"])==3
    for addr,ok in [(attr,False),(empty,True)]:
        c.call("remove_object_attribute",True,fqn=addr,confirmed=ok,reviewToken=review["reviewToken"],revision=review["revision"])
    write("ЭтотОбъект.ТестовоеПоле = 2;")
    c.call("remove_object_attribute",True,fqn=attr,confirmed=True,reviewToken=review["reviewToken"],revision=review["revision"])
    assert c.call("review_attribute_removal",fqn=empty)["total"]==0
    print("MCP pages, stale report, wrong target, explicit confirmation, zero uses OK",flush=True)
    page.goto(url)
    page.wait_for_selector("#tree .row")
    page.fill("#filter","ММ_ПроверкаУдаления")
    page.locator("#tree .label",has_text="ММ_ПроверкаУдаления").first.click()
    page.wait_for_function("active?.mode==='object' && active.ready && active.n.label==='ММ_ПроверкаУдаления'")
    page.locator("#objectTabs").get_by_text("Данные",exact=True).click()
    item=page.locator("#outline [data-ref]").get_by_text("ТестовоеПоле",exact=True)
    item.click()
    page.keyboard.press("Delete")
    expect(page.locator("#attributeConfirm")).to_be_enabled()
    expect(page.locator("#attributeList button")).to_have_count(4)
    expect(page.locator("#attributeList")).to_contain_text("Объект.ТестовоеПоле")
    expect(page.locator("#attributeList")).to_contain_text("ObjectModule.bsl")
    page.screenshot(path=".tools/bt-attribute-usage.png")
    page.click("#attributeCancel")
    assert not page.evaluate("active.dirty")
    item.click(button="right")
    page.click("#context button:has-text('Удалить реквизит')")
    page.click("#attributeConfirm")
    expect(page.locator("#attributeReview")).not_to_be_visible()
    expect(item).to_have_count(0)
    assert page.evaluate("active.dirty")
    page.keyboard.press("Control+z")
    expect(item).to_be_visible()
    page.keyboard.press("Control+y")
    expect(item).to_have_count(0)
    page.keyboard.press("Control+z")
    expect(item).to_be_visible()
    page.locator("#tree .label").filter(has_text="ТестовоеПоле").first.click(button="right")
    page.click("#context button:has-text('Удалить реквизит')")
    expect(page.locator("#attributeConfirm")).to_be_enabled()
    page.click("#attributeConfirm")
    expect(page.locator("#attributeReview")).not_to_be_visible()
    def submit(route):
        body=route.request.post_data_json
        step,=body["structure"]["attributeSteps"]
        c.call("remove_object_attribute",fqn=attr,revision=body["revision"],confirmed=step["confirmed"],reviewToken=step["reviewToken"])
        base=route.request.url[:-4]
        doc=page.request.get(base+"document",params={"path":body["path"]}).json()
        doc["children"]=page.request.get(base+"children",params={"path":body["path"]}).json()
        route.fulfill(json=doc)
    page.route("**/api/save",submit)
    page.keyboard.press("Control+s")
    page.wait_for_function("!active.dirty && !active.saving")
    page.unroute("**/api/save",submit)
    c.call("get_metadata_details",True,objectFqns=[attr])
    c.call("get_metadata_details",objectFqns=[empty,obj+".Attribute.ТестовоеПоле2"])
    assert "ТестовоеПоле" in c.call("read_module_source",modulePath=module)["source"]
    assert c.call("get_form_layout_snapshot",formPath=form)["children"][0]["data"]=="Объект.ТестовоеПоле"
    print("Delete, cancel, card and navigator menus, undo/redo, MCP commit with dependencies intact OK",flush=True)
    page.locator("#outline [data-ref]").get_by_text("БезИспользований",exact=True).click()
    page.click("#removeAttribute")
    expect(page.locator("#attributeConfirm")).to_be_enabled()
    expect(page.locator("#attributeProgress")).to_contain_text("не найдено")
    page.keyboard.press("Escape")
    assert not page.evaluate("active.dirty")
    page.evaluate("metadataTools.add(active,'Attribute')")
    page.fill("#metadataName","Несохраненный")
    page.click("#metadataDone")
    draft=page.locator("#outline [data-ref]").get_by_text("Несохраненный",exact=True)
    draft.click()
    page.click("#removeAttribute")
    page.click("#attributeConfirm")
    expect(draft).to_have_count(0)
    page.keyboard.press("Control+z")
    expect(draft).to_be_visible()
    print("Zero uses still prompts, unsaved attribute removal and undo OK",flush=True)

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix="bt-delete-") as tmp:
        root=Path(tmp)/"source"
        root.mkdir()
        shutil.copyfile("E:/ForZCode/cf/Configuration.xml",root/"Configuration.xml")
        (root/"Documents").mkdir()
        shutil.copyfile("E:/ForZCode/cf/Documents/СчетНаОплатуПокупателю.xml",root/"Documents/СчетНаОплатуПокупателю.xml")
        with reader(root) as url,sync_playwright() as pw,subprocess.Popen(
            ["node",APP/"mcp.mjs",url],stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding="utf8"
        ) as proc:
            try:
                client=MCP(proc)
                browser=pw.chromium.launch(channel="msedge")
                page=browser.new_page(viewport={"width":1590,"height":950})
                errors=[]
                page.on("pageerror",lambda e: errors.append(str(e)))
                page.set_default_timeout(5800)
                try:check(client,root,page,url)
                except Exception:
                    page.screenshot(path=".tools/bt-attr-error.png")
                    print("errors",errors,page.evaluate("document.getElementById(\u0027attributeReview\u0027)?.innerText"),flush=True)
                    raise
                assert not errors,errors
            finally:proc.terminate()
