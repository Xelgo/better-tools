"""Forms page in an isolated export. No source project is edited."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from check_metadata_scenarios import APP, MCP, xml, reader, sync_playwright, expect


def exercise(root, page, url, client):
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.set_default_timeout(7500)
    owner="Catalog.ТестФорм"
    client.call("create_metadata",fqn=owner)
    for name in ["Яблоко","Абрикос","Проба"]:
        client.call("create_metadata",fqn=owner+".Form."+name,formType="OBJECT")
    file=root/"Catalogs/ТестФорм.xml"
    initial=file.read_bytes()
    page.goto(url)
    page.fill("#filter","ТестФорм")
    page.locator("#tree .label").get_by_text("ТестФорм",exact=True).first.click()
    page.locator("#objectTabs").get_by_text("Формы",exact=True).click()
    left=page.locator("#ownerForms")
    right=page.locator("#mainForms")
    rows=left.locator('[role="option"]')
    expect(rows).to_have_text(["Яблоко","Абрикос","Проба"])
    expect(right.locator("select")).to_have_count(5)
    assert left.bounding_box()["x"]<right.bounding_box()["x"]
    left.locator('[title="По алфавиту"]').click()
    expect(rows.first).to_have_text("Абрикос")
    expect(page.locator("#save")).to_be_disabled()
    left.locator('[title="По алфавиту"]').click()
    rows.first.click()
    left.locator('[title="Переместить вниз"]').click()
    expect(rows.first).to_have_text("Абрикос")
    page.click("#undoDraft")
    expect(rows.first).to_have_text("Яблоко")
    page.click("#redoDraft")
    expect(rows.first).to_have_text("Абрикос")
    slot=right.locator('[data-key="DefaultObjectForm"]')
    old_revision=page.evaluate("active.revision")
    slot.locator("select").select_option("Яблоко")
    page.wait_for_function("!active.previewing")
    assert file.read_bytes()==initial
    page.keyboard.press("Control+s")
    page.wait_for_function("!active.dirty && !active.saving")
    assert xml(file)[0].findtext("Properties/DefaultObjectForm")==owner+".Form.Яблоко"
    assert xml(file)[0].findtext("ChildObjects/Form")=="Абрикос"
    saved=file.read_bytes()
    for revision,change,expected in [
        (old_revision,{"defaults":{"DefaultObjectForm":""}},409),
        (page.evaluate("active.revision"),{"defaults":{"DefaultObjectForm":"ДругаяФорма"}},400),
        (page.evaluate("active.revision"),{"order":["Яблоко","Абрикос","Абрикос"]},400),
    ]:
        response=page.request.post(url+"/api/save",headers={"Origin":url,"X-1C-Editor":"1"},
            data=dict(path="Catalogs/ТестФорм.xml",revision=revision,structure=dict(forms=change),changes={}))
        assert response.status==expected,response.text()
        assert file.read_bytes()==saved
    left.locator('[title="Удалить форму…"]').click()
    expect(page.locator("#attributeError")).to_contain_text("снимите назначение")
    expect(page.locator("#attributeConfirm")).to_be_disabled()
    page.click("#attributeCancel")
    page.screenshot(path=".tools/owner-forms.png")
    slot.locator('[title="Открыть форму"]').click()
    page.wait_for_function("active.mode==='form' && active.ready && active.n.label==='Яблоко'")
    page.locator("#tabs .tab").get_by_text("ТестФорм",exact=True).click()
    expect(left.locator('[aria-selected="true"]')).to_have_text("Яблоко")
    slot.locator('[title="Очистить"]').click()
    page.wait_for_function("active.dirty && !active.previewing")
    page.keyboard.press("Control+s")
    page.wait_for_function("!active.dirty && !active.saving")
    assert not xml(file)[0].findtext("Properties/DefaultObjectForm")
    page.set_viewport_size({"width":1040,"height":780})
    assert page.locator("#objectPage").evaluate("el=>el.scrollWidth<=el.clientWidth")
    page.emulate_media(color_scheme="dark")
    page.screenshot(path=".tools/owner-forms-narrow.png")
    rows.last.click()
    path=file.with_suffix("")/"Forms/Проба.xml"
    for action in ("Cancel","Confirm"):
        left.locator('[title="Удалить форму…"]').click()
        expect(page.locator("#attributeConfirm")).to_be_enabled()
        page.click("#attribute"+action)
        expect(page.locator("#attributeReview")).to_be_hidden()
        assert path.exists()==(action=="Cancel")
    expect(rows).to_have_count(2)
    assert list((root/".metadata/BetterTools").rglob("Проба/Ext/Form.xml"))
    assert list((root/".metadata/BetterTools").rglob("ТестФорм.xml"))
    assert "Проба" not in file.read_text(encoding="utf-8-sig")
    assert not errors,errors
    print("Forms page: catalog slots, sorting, ordering, undo, save, navigate, clear and archive OK")


if __name__=="__main__":
    os.environ["ONEC_NO_LSP"]="1"
    with tempfile.TemporaryDirectory(prefix="bt-forms-page-") as tmp:
        root=Path(tmp)/"src"
        root.mkdir()
        shutil.copyfile("E:/ForZCode/cf/Configuration.xml",root/"Configuration.xml")
        with reader(root) as url,sync_playwright() as pw,subprocess.Popen(
            ["node",APP/"mcp.mjs",url],stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding="utf8"
        ) as proc:
            try:
                browser=pw.chromium.launch(channel="msedge")
                exercise(root,browser.new_page(viewport={"width":1580,"height":940}),url,MCP(proc))
                browser.close()
            finally:proc.terminate()
