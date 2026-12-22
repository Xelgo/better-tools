"""Temporary, file-only object reference review and removal scenarios."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from check_metadata_scenarios import APP, MCP, expect, reader, sync_playwright

os.environ["ONEC_NO_LSP"] = "1"


def exercise(c,root,page,url):
    item="Catalog.ММ_Мишень"
    name=item.split(".")[1]
    consumer="Document.ММ_Владелец"
    c.call("create_metadata",fqn=item)
    c.call("create_metadata",fqn=item+".Form.ФормаЭлемента",formFields=["Код"])
    c.call("create_metadata",fqn=consumer)
    c.call("create_metadata",fqn=consumer+".TabularSection.Товары")
    for field in ("Получатель","TabularSection.Товары.Attribute.Товар"):
        c.call("create_metadata",fqn=consumer+"."+("Attribute." if "." not in field else "")+field,
            properties=[dict(name="Type",value="CatalogRef."+name)])
    # Synthetic fixture for a compound type and a role.
    desc=root/"Documents/ММ_Владелец.xml"
    raw=desc.read_bytes()
    tag=("<v8:Type>cfg:CatalogRef."+name+"</v8:Type>").encode()
    assert raw.count(tag)==2
    original=raw.replace(tag,tag+b"<v8:Type>xs:boolean</v8:Type>",1)
    desc.write_bytes(original)
    rights=root/"Roles/Чтение/Ext/Rights.xml"
    rights.parent.mkdir(parents=True)
    rights.write_text("<Rights><object><name>"+item+"</name></object></Rights>",encoding="utf8")
    obj=root/"Catalogs"/(name+".xml")
    assets=obj.with_suffix("")
    report=c.call("review_object_removal",fqn=item)
    print("matches",report["total"],[(r["kind"],r.get("attribute"),r["path"]) for r in report["results"]],flush=True)
    assert report["typed"]==2 and report["total"]==3
    assert any(r["kind"]=="Составной тип" and r["attribute"]=="Товары.Товар" for r in report["results"])
    assert any(r.get("attribute")=="Получатель" for r in report["results"])
    args=dict(fqn=item,revision=report["revision"],reviewToken=report["reviewToken"])
    c.call("remove_metadata_object",True,confirmed=False,**args)
    path="Documents/ММ_Владелец/Ext/ObjectModule.bsl"
    rev=c.call("read_module_source",modulePath=path)["revision"]
    c.call("write_module_source",modulePath=path,revision=rev,source="Справочники.ММ_Мишень.ПустаяСсылка();")
    c.call("remove_metadata_object",True,confirmed=True,**args)
    assert obj.exists() and assets.exists()
    print("MCP stale object review blocked OK",flush=True)
    page.on("console",lambda msg: print(msg.text[:200],flush=True) if msg.type=="error" else None)
    page.goto(url)
    page.on("response",lambda res:print(res.status,res.url,flush=True) if res.status>=400 else None)
    page.wait_for_selector("#tree .row")
    page.fill("#filter",name)
    row=page.locator("#tree .label",has_text=name).first
    row.click()
    page.wait_for_function("active?.ready && active.mode==='object'")
    row.click(button="right")
    page.click("#context button:has-text('Удалить объект')")
    expect(page.locator("#attributeConfirm")).to_be_enabled()
    expect(page.locator("#attributeList")).to_contain_text("Товары.Товар")
    expect(page.locator("#attributeList")).to_contain_text("Получатель")
    page.screenshot(path=".tools/bt-object-usage.png")
    page.click("#attributeCancel")
    assert obj.exists() and assets.exists()
    row.click(button="right")
    page.click("#context button:has-text('Удалить объект')")
    def remove(route):
        body=route.request.post_data_json
        result=c.call("remove_metadata_object",fqn=item,revision=body["revision"],reviewToken=body["reviewToken"],confirmed=body["confirmed"])
        backup=root/result["backup"]
        assert (backup/"Configuration.xml").is_file()
        assert (backup/"Catalogs"/(name+".xml")).is_file()
        assert (backup/"Catalogs"/name/"Forms/ФормаЭлемента/Ext/Form.xml").exists()
        route.fulfill(json=result)
    page.route("**/api/remove-object",remove)
    page.click("#attributeConfirm")
    expect(page.locator("#attributeReview")).not_to_be_visible()
    expect(row).to_have_count(0)
    assert not obj.exists() and not assets.exists()
    assert name not in (root/"Configuration.xml").read_text(encoding="utf-8-sig")
    assert desc.read_bytes()==original
    print("Nested and composite types, UI, cancel, MCP archive, source registration and dependent metadata OK",flush=True)


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix="bt-object-") as tmp:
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
                page.set_default_timeout(6000)
                try:exercise(client,root,page,url)
                except Exception:
                    page.screenshot(path=".tools/bt-object-error.png")
                    print("errors",errors,page.evaluate("document.getElementById('attributeReview')?.innerText"),flush=True)
                    raise
                assert not errors,errors
            finally:proc.terminate()
