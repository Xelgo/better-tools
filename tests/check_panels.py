"""Browser acceptance for workspace layout. Use disposable profiles and exports."""
from contextlib import contextmanager
from pathlib import Path
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, ".tools")
from playwright.sync_api import expect, sync_playwright
from clean_dump import launch


@contextmanager
def session(browser, root, profile):
    proc = subprocess.Popen(
        [sys.executable, "-I", "-B", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py", root, "--port", "0"],
        stdout=subprocess.PIPE, text=True,
        env=dict(os.environ, ZCODE_DATA_BASE_DIR=str(profile), ONEC_NO_LSP="1"),
    )
    page = browser.new_page(viewport={"width": 1480, "height": 900})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(8000)
    try:
        page.goto(proc.stdout.readline().strip())
        page.wait_for_selector(".projectRow")
        page.wait_for_selector(".dockTab", state="attached")
        yield page
        assert not errors, errors
    finally:
        page.close()
        proc.terminate()
        proc.wait()


def drag(page, selector, x, y, cancel=False):
    page.locator(selector).first.hover()
    page.mouse.down()
    page.mouse.move(x, y, steps=8)
    if cancel:
        page.keyboard.press("Escape")
    page.mouse.up()


def commit(page):
    return page.expect_response(lambda r: r.url.endswith("/api/layout") and r.request.method == "POST" and r.ok)


def box(page, selector):
    return page.locator(selector).bounding_box()


def move_onto(page, handle, destination):
    rect = box(page, destination)
    with commit(page):
        drag(page, handle, rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2)


def widen(page, selector, amount):
    label = page.locator(selector).first
    handle = label.locator(".columnGrip")
    handle.hover()
    before = label.bounding_box()
    grip = handle.bounding_box()
    page.mouse.down()
    page.mouse.move(grip["x"] + grip["width"] / 2 + amount, grip["y"] + 5, steps=5)
    page.mouse.up()
    assert abs(label.bounding_box()["width"] - before["width"] - amount) < 2, selector


def check_column_widths(page):
    for panel, heading, body, sample in (
        ("problems", ".problemColumns", "#problemList", '<button class="problemEntry"><span>A</span><span>B</span><span>C</span></button>'),
        ("journal", ".eventColumns", "#eventRows", '<button><time>A</time><span>B</span><span>C</span></button>'),
        ("processes", ".processHead", "#processSteps", '<div class="processRow"><span>A</span><span>B</span><span>C</span></div>'),
    ):
        page.evaluate("name => panelDock.show(name)", panel)
        if panel == "processes":
            page.evaluate("() => { $('processEmpty').hidden = true; $('processBody').hidden = $('processDetails').hidden = false; }")
        page.locator(body).evaluate("(el, html) => el.innerHTML = html", sample)
        label = heading + " > :first-child"
        widen(page, label, 60)
        scroller = {"problems": "#problemList", "journal": "#eventList", "processes": "#processHistory"}[panel]
        page.locator(scroller).evaluate("el => el.scrollLeft = 45")
        page.wait_for_function("""([head, row]) => {
            const a = document.querySelector(head).getBoundingClientRect()
            const b = document.querySelector(row).getBoundingClientRect()
            return Math.abs(a.x - b.x) < 2 && Math.abs(a.width - b.width) < 2
        }""", arg=[label, body + " > :first-child > :first-child"])


def temporary_panels(page):
    page.evaluate("panelDock.show('dbgMeasurePanel')")
    panel = page.locator("#dbgMeasurePanel")
    tab = panel.locator(".dockTab[aria-selected=true]")
    height = panel.bounding_box()["height"]
    tab.dblclick()
    expect(panel).to_have_class(re.compile(r"\bpanelZoom\b"))
    assert panel.bounding_box()["height"] >= box(page, "main")["height"] - 1
    page.keyboard.press("Escape")
    assert panel.bounding_box()["height"] == height
    panel.locator(".panelExpand").click()
    panel.locator(".panelExpand").click()
    assert panel.bounding_box()["height"] == height
    page.fill("#filter", "Проба")
    with page.expect_popup() as opened:
        page.click("#navigator .panelDetach")
    nav = opened.value
    expect(nav.locator("#filter")).to_have_value("Проба")
    nav.fill("#filter", "Из окна")
    assert page.evaluate("$('filter').value") == "Из окна"
    with page.expect_popup() as opened:
        panel.locator(".panelDetach").click()
    measures = opened.value
    expect(measures.locator("#dbgMeasurePanel")).to_be_visible()
    page.evaluate("panelDock.switchTo('debug')")
    page.evaluate("panelDock.show('dbgMeasurePanel')")
    expect(measures.locator("#dbgMeasurePanel")).to_be_visible()
    page.evaluate("panelDock.switchTo('development')")
    nav.locator(".panelDetach").click()
    expect(page.locator("#filter")).to_have_value("Из окна")
    page.fill("#filter", "")
    measures.close()
    expect(panel).to_be_visible()
    expect(page.locator('.dockTab[data-panel="dbgMeasurePanel"]')).to_have_count(1)
    page.evaluate("panelDock.show('dbgMeasurePanel', false)")


def debug_layout(page):
    debug = "#perspective button[value=debug]"
    width = box(page, "#navigator")["width"]
    page.click(debug)
    expect(page.locator('[data-dock-edge="left"] #navigator #tree')).to_be_visible()
    assert box(page, "#navigator")["width"] == width
    assert box(page, "#navigator")["height"] == box(page, "#middle")["height"]
    for viewport in (2520, 1480):
        page.set_viewport_size({"width": viewport, "height": 900})
        stack, targets, local = [box(page, '[data-dock-edge="bottom"] #' + panel)
                                 for panel in ("dbgStack", "dbgTargets", "dbgLocals")]
        assert stack["x"] < targets["x"] < local["x"]
        assert targets["width"] < min(stack["width"], local["width"])
        assert targets["height"] < 245
        if viewport == 2520:
            assert 0.17 < targets["width"] / viewport < 0.20
    with commit(page):
        page.click('[data-panel="dbgPoints"]')
    expect(page.locator("#navigator")).to_be_visible()
    # Recreate the original debug layout, including the hidden slot of the navigator.
    url = page.url + "api/layout"
    state = page.request.get(url).json()
    layout = state["perspectives"]["debug"]
    docks = layout["docks"]
    stack, targets, local = docks["bottom"][:3]
    stack.update(tabs=["dbgStack", "dbgMeasurePanel"], active="dbgStack", weight=1000)
    targets["weight"] = local["weight"] = 1000
    docks["bottom"].remove(targets)
    docks["left"][:0] = [targets, dict(tabs=["dbgPoints"], active="dbgPoints", weight=1000)]
    layout["visible"].remove("navigator")
    layout["sizes"].update(left=335, bottom=245)
    for moved in (False, True):
        if moved:
            docks["bottom"].insert(1, docks["left"].pop(0))
            stack["weight"], targets["weight"] = 1100, 900
            layout["sizes"]["bottom"] = 225
        assert page.request.post(url, data=state, headers={"Origin": page.url.rstrip("/"), "X-1C-Editor": "1"}).ok
        page.reload()
        page.wait_for_selector("#navigator .panelHandle")
        page.click(debug)
        expect(page.locator('[data-dock-edge="bottom"] #dbgTargets')).to_be_visible()
        assert box(page, "#navigator")["width"] == width
        assert box(page, "#dbgTargets")["width"] < box(page, "#dbgLocals")["width"]
        if moved:
            assert page.locator("#dbgTargets").evaluate("e => e.style.flexGrow") == "900"
            assert box(page, '[data-dock-edge="bottom"]')["height"] == 225
    with commit(page):
        page.click("#sidebar")
    page.reload()
    page.wait_for_selector("#navigator .panelHandle")
    page.click(debug)
    expect(page.locator("#navigator")).to_be_hidden()
    page.click("#dbgTargets .panelHandle")
    with commit(page):
        page.get_by_text("Сбросить расположение панелей", exact=True).click()
    expect(page.locator("#navigator")).to_be_visible()
    expect(page.locator('[data-dock-edge="bottom"] #dbgTargets')).to_be_visible()


def tab_areas(browser, root, profile):
    apps = '[data-panel="wsPanel"]'
    bases = '[data-panel="wsBasesPanel"]'
    with session(browser, root, profile) as p:
        p.click("#applications")
        p.fill("#wsSearch", "Черновик")
        move_onto(p, bases, "#wsPanel")
        expect(p.locator("#wsPanel")).to_be_hidden()
        expect(p.locator("#wsBasesPanel .dockTab:visible")).to_have_count(2)
        expect(p.locator("#wsSearch")).to_have_value("Черновик")
        with commit(p):
            p.click(apps)
        expect(p.locator("#wsApps")).to_be_visible()
        target = box(p, apps)
        with commit(p):
            drag(p, bases, target["x"] + 5, target["y"] + 10)
        assert box(p, bases)["x"] < box(p, apps)["x"]
        p.click("#wsClose")
        expect(p.locator("#wsApps")).to_be_visible()
        p.click("#applications")
        expect(p.locator(bases)).to_be_visible()
        with commit(p):
            p.click(apps)
        expect(p.locator("#wsApps")).to_be_visible()
    with session(browser, root, profile) as p:
        expect(p.locator("#wsApps")).to_be_visible()
        assert box(p, bases)["x"] < box(p, apps)["x"]
        expect(p.locator("#wsApps")).to_be_visible()
        r = box(p, "#wsPanel")
        drag(p, bases, r["x"] + 10, r["y"] + 80, cancel=True)
        expect(p.locator("#wsApps")).to_be_visible()
        expect(p.locator(".areaGrip")).to_have_count(0)
        with commit(p):
            drag(p, bases, r["x"] + r["width"] - 10, r["y"] + 80)
        assert box(p, "#wsPanel")["x"] < box(p, "#wsBasesPanel")["x"]
        with commit(p):
            drag(p, ".areaGrip", 920, 780)
        width = box(p, "#wsPanel")["width"]
        assert abs(width - 920) < 6
        with commit(p):
            p.click("#toggleProblems")
        expect(p.locator("#problems")).to_be_visible()
        expect(p.locator("#wsPanel")).to_be_hidden()
        with commit(p):
            p.locator('[data-panel="problems"]').press("ArrowRight")
        expect(p.locator("#wsPanel")).to_be_visible()
        p.click("#wsCloseApps")
        expect(p.locator("#problems")).to_be_visible()
        expect(p.locator("#wsBasesPanel")).to_be_visible()
    with session(browser, root, profile) as p:
        expect(p.locator("#wsBases")).to_be_visible()
        expect(p.locator("#problems")).to_be_visible()
        p.click("#applications")
        assert abs(box(p, "#wsPanel")["width"] - width) < 2
        state = p.request.get(p.url + "api/layout").json()
        state["docks"]["bottom"][0]["tabs"].append("wsBasesPanel")
        assert p.request.post(p.url + "api/layout", data=state,
                              headers={"Origin": p.url.rstrip("/"), "X-1C-Editor": "1"}).status == 400
        p.set_viewport_size({"width": 900, "height": 630})
        move_onto(p, bases, "#navigator")
        expect(p.locator("#navigator")).to_be_hidden()
        with commit(p):
            p.keyboard.press("Control+p")
        expect(p.locator("#filter")).to_be_focused()
        expect(p.locator(bases)).to_be_in_viewport()


def panel_layouts(browser, base, profile, external):
    root = base / ("workspace" if external else "direct")
    root.mkdir()
    xml = "<MetaDataObject><Configuration><Properties><Name>Test</Name></Properties><ChildObjects/></Configuration></MetaDataObject>"
    (root / "Configuration.xml").write_text(xml, "utf8")
    outside = base / "outside"
    with session(browser, root, profile) as p:
        if external:
            outside.mkdir()
            (outside / "Configuration.xml").write_text(xml.replace("Test", "Another"), "utf8")
            state = p.request.get(p.url + "api/workspace").json()
            reply = p.request.post(p.url + "api/workspace", headers={"Origin": p.url.rstrip("/"), "X-1C-Editor": "1"},
                                   data={"op": "project", "path": str(outside), "kind": "configuration",
                                         "revision": state["revision"]})
            assert reply.ok, reply.text()
            p.reload()
            expect(p.locator(".projectRow")).to_have_count(2)
        with commit(p):
            drag(p, '[data-dock-edge="left"] .dockGrip', 645, 350)
        p.evaluate("""() => {
            panelDock.show("wsBasesPanel", false);
            for (const id of ["wsPanel", "searchPanel", "processes"]) panelDock.show(id);
        }""")
        header = "#processes .panelHandle"
        r = box(p, "#navigator")
        p.hover(header)
        p.mouse.down()
        p.mouse.move(220, r["y"] + r["height"] * .86, steps=8)
        expect(p.locator("#dockCompass [data-side]")).to_have_count(5)
        expect(p.locator("#dockCompass [data-side=bottom]")).to_have_class(re.compile("chosen"))
        p.keyboard.press("Escape")
        p.mouse.up()
        expect(p.locator("#dockCompass")).to_be_hidden()
        expect(p.locator('[data-dock-edge="bottom"] #processes')).to_be_visible()
        with commit(p):
            drag(p, header, 220, r["y"] + r["height"] * .86)
        expect(p.locator('[data-dock-edge="bottom"]')).to_be_hidden()
        expect(p.locator("#processes .dockTab:visible")).to_have_text(["Приложения", "Процессы", "Поиск"])
        r = box(p, "#processes")
        assert r["x"] == 0 and r["y"] > box(p, "#navigator")["y"]
        assert .29 < r["height"] / box(p, "#middle")["height"] < .31
        assert box(p, "#middle > section")["height"] == box(p, "main")["height"]
        with commit(p):
            drag(p, '[data-dock-edge=left] .areaGrip', 250, 400)
        r = box(p, "#processes")
        with commit(p):
            drag(p, '[data-panel="searchPanel"]', r["width"] - 14, r["y"] + r["height"] / 2)
        assert box(p, "#searchPanel")["x"] > box(p, "#processes")["x"]
        r = box(p, "#searchPanel")
        with commit(p):
            drag(p, '[data-panel="wsPanel"]', r["x"] + r["width"] / 2, r["y"] + r["height"] - 15)
        assert box(p, "#wsPanel")["y"] > box(p, "#searchPanel")["y"]
        split = '[data-dock-edge=left] .dockSplit[data-axis=x] > .areaGrip'
        before = box(p, "#processes")["width"]
        with commit(p):
            p.locator(split).press("ArrowRight")
        width = box(p, "#processes")["width"]
        assert width > before
        p.click(header)
        with commit(p):
            p.locator("#panelMenu").get_by_text("Автоматически скрывать", exact=True).click()
        rail = '.dockRail [data-peek="processes"]'
        expect(p.locator("#processes")).to_be_hidden()
        p.click(rail)
        expect(p.locator("#dockFlyout #processes")).to_be_visible()
        p.keyboard.press("Escape")
        expect(p.locator("#processes")).to_be_hidden()
        p.click("#toggleProcesses")
        expect(p.locator("#dockFlyout #processes")).to_be_visible()
        p.click("#middle > section")
        expect(p.locator("#processes")).to_be_hidden()
        p.click("#layoutButton")
        p.fill("#layoutName", "Код")
        with commit(p):
            p.press("#layoutName", "Enter")
        p.click("#layoutButton")
        with commit(p):
            p.click("#layoutReset")
        expect(p.locator(rail)).to_have_count(0)
        p.click("#perspective button[value=debug]")
        p.click("#layoutButton")
        expect(p.locator("#layoutList button")).to_have_count(0)
        p.keyboard.press("Escape")
        p.click("#perspective button[value=development]")
        p.click("#layoutButton")
        with commit(p):
            p.locator("#layoutList").get_by_text("Код", exact=True).click()
        expect(p.locator(rail)).to_be_visible()
    with session(browser, root, profile) as p:
        p.click(rail)
        with commit(p):
            p.click("#processes .dockPin")
        expect(p.locator(rail)).to_have_count(0)
        assert abs(box(p, "#processes")["width"] - width) < 2
        assert box(p, "#wsPanel")["y"] > box(p, "#searchPanel")["y"]
        with p.expect_popup() as opened:
            p.click("#processes .panelDetach")
        opened.value.close()
        expect(p.locator("#processes")).to_be_visible()
        move_onto(p, '[data-panel="wsPanel"]', "#searchPanel")
        expect(p.locator(".dockSplit[data-axis=y]")).to_have_count(0)
        move_onto(p, "#wsPanel .panelHandle", "#processes")
        expect(p.locator(".dockSplit")).to_have_count(0)
        expect(p.locator("#wsPanel .dockTab:visible")).to_have_count(3)
        url = p.url + "api/layout"
        state = p.request.get(url).json()
        assert state["version"] == 3
        snapshot = state["named"][0]["layout"]
        snapshot["docks"]["left"][1]["children"][0]["tabs"].append("navigator")
        assert p.request.post(url, data=state, headers={"Origin": p.url.rstrip("/"), "X-1C-Editor": "1"}).status == 400
        p.click("#layoutButton")
        p.click("#layoutList .removeLayout")
        with commit(p):
            p.click("#layoutList .removeLayout")
        expect(p.locator("#layoutList button")).to_have_count(0)
        p.keyboard.press("Escape")
        with commit(p):
            p.evaluate("panelDock.show('journal')")
        expect(p.locator('[data-dock-edge=left] #journal')).to_be_visible()
        # The placement command is an alternative to dragging a whole group.
        p.click("#journal .panelHandle")
        with commit(p):
            p.locator("#panelMenu").get_by_text("Снизу", exact=True).click()
        p.click("#journal .panelHandle")
        with commit(p):
            p.locator("#panelMenu").get_by_text("Перенести группу под навигатор", exact=True).click()
        expect(p.locator('[data-dock-edge=bottom]')).to_be_hidden()
        assert box(p, "#journal")["y"] > box(p, "#navigator")["y"]
    if external:
        assert not (outside / ".metadata").exists()


def document_panels(browser, root, profile):
    from check_forms import open_document, project
    data = project(root)
    with session(browser, root, profile) as p:
        open_document(p, data)
        p.click("#inspector .panelHandle")
        with commit(p):
            p.locator("#panelMenu").get_by_text("Слева", exact=True).click()
        assert box(p, "#inspector")["x"] == 0
        p.keyboard.press("F4")
        expect(p.locator("#inspector")).to_be_hidden()
        p.keyboard.press("F4")
        assert box(p, "#inspector")["x"] == 0
        p.locator("#tabs .tab").filter(has_text=data["form"]).first.click()
        p.frame_locator("#preview iframe").locator("#form-preview [data-id]").first.wait_for()
        widen(p, "#formData .dataHead > span", 30)
        hidden = not p.locator("#palette").is_visible()
        if hidden:
            p.dispatch_event("#panelToggle", "click")
        widen(p, "#palette .property:visible > .columnLabel", 20)
        if hidden:
            p.dispatch_event("#panelToggle", "click")
        move_onto(p, "#elementsPane .panelHandle", "#dataPane")
        move_onto(p, "#dataPane .panelHandle", "#preview")
        assert box(p, "#dataPane")["x"] < box(p, "#elementsPane")["x"]
        assert box(p, "#preview")["y"] < box(p, "#structure")["y"]
        width = box(p, "#elementsPane")["width"]
        with commit(p):
            p.locator("#formDivider").press("ArrowLeft")
        assert box(p, "#elementsPane")["width"] > width
        p.fill("#filter", data["doc"])
        p.locator("#tree .row:has(.Document)").get_by_text(data["doc"], exact=True).first.click()
        p.locator("#objectTabs").get_by_text("Данные", exact=True).click()
        move_onto(p, "#commonArea .panelHandle", "#standardArea")
        move_onto(p, "#elementsPane .panelHandle", "#objectOtherFields")
        assert box(p, "#commonArea")["y"] < box(p, "#standardArea")["y"]
        assert box(p, "#objectOtherFields")["x"] < box(p, "#elementsPane")["x"]
        p.click("#standardToggle")
        expect(p.locator("#standardTree")).to_be_hidden()
        p.click("#standardToggle")
        expect(p.locator("#standardTree")).to_be_visible()
        expect(p.locator("#save")).to_be_disabled()
    with session(browser, root, profile) as p:
        open_document(p, data)
        assert box(p, "#inspector")["x"] == 0
        p.locator("#tabs .tab").filter(has_text=data["form"]).first.click()
        p.frame_locator("#preview iframe").locator("#form-preview [data-id]").first.wait_for()
        assert box(p, "#dataPane")["x"] < box(p, "#elementsPane")["x"]
        assert box(p, "#preview")["y"] < box(p, "#structure")["y"]
        assert box(p, "#elementsPane")["width"] > width


with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
    a, b, profile = [Path(tmp) / name for name in ("one", "two", "profile")]
    for root in (a, b):
        root.mkdir()
        (root / "Configuration.xml").write_text(
            "<MetaDataObject><Configuration><Properties><Name>Example</Name></Properties>"
            "<ChildObjects/></Configuration></MetaDataObject>", "utf8",
        )
    browser = launch(pw)
    for external in (False, True):
        panel_layouts(browser, Path(tmp), profile, external)
    with session(browser, a, Path(tmp) / "panel-profile") as p:
        temporary_panels(p)
        check_column_widths(p)
    with session(browser, a, profile) as p:
        original = box(p, "#navigator")["width"]
        drag(p, "#navigator b", 1470, 410, cancel=True)
        assert box(p, "#navigator")["x"] == 0
        p.fill("#filter", "Черновик")
        with commit(p):
            drag(p, "#navigator b", 1470, 410)
        expect(p.locator("#filter")).to_have_value("Черновик")
        assert box(p, "#navigator")["x"] > box(p, "#middle > section")["width"] - 1
        with commit(p):
            drag(p, '[data-dock-edge="right"] .dockGrip', 1040, 430)
        assert abs(box(p, "#navigator")["width"] - 440) < 6
        p.keyboard.press("Control+b")
        expect(p.locator("#navigator")).to_be_hidden()
        p.keyboard.press("Control+p")
        expect(p.locator("#filter")).to_be_focused()
        p.click("#applications")
        with commit(p):
            drag(p, "#wsBasesPanel strong", 600, 55)
        assert box(p, "#wsBases")["y"] < box(p, "#middle > section")["y"]
        p.click("#toggleProblems")
        with commit(p):
            drag(p, ".problemTools b", 12, 450)
        assert box(p, "#problems")["x"] == 0
        p.click("#problemFilter")
        p.click("#problemCancel")
        with commit(p):
            drag(p, '[data-panel="wsPanel"]', 1430, 650)
        assert box(p, "#wsPanel")["y"] > box(p, "#navigator")["y"]
        with commit(p):
            drag(p, '[data-panel="wsPanel"]', 1350, 105)
        assert box(p, "#wsPanel")["y"] < box(p, "#navigator")["y"]
        p.set_viewport_size({"width": 900, "height": 630})
        assert box(p, "#middle > section")["width"] >= 320
        state = p.request.get(p.url + "api/layout").json()
        assert p.request.post(p.url + "api/layout", data={}).status == 403
        assert p.request.post(p.url + "api/layout", data={**state, "sizes": {"left": -1}},
                              headers={"Origin": p.url.rstrip("/"), "X-1C-Editor": "1"}).status == 400
        assert p.request.get(p.url + "api/layout").json() == state
    with session(browser, b, profile) as p:
        assert box(p, "#navigator")["x"] == 0 and box(p, "#navigator")["width"] == original
        # Unread keepalive responses used to exhaust the page's quota after about 21 saves.
        grip = p.locator('[data-dock-edge="left"] .dockGrip')
        for key in ["ArrowRight", "ArrowLeft"] * 16 + ["ArrowRight"]:
            with commit(p):
                grip.press(key)
        width = box(p, "#navigator")["width"]
        assert width > original
    with session(browser, b, profile) as p:
        assert box(p, "#navigator")["width"] == width
        debug_layout(p)
    file, = (a / ".BetterTools").glob("*/layout.json")
    state["docks"]["left"] = [dict(tabs=["obsoletePanel"], active="obsoletePanel", weight=1000)]
    file.write_text(json.dumps(state), "utf8")
    with session(browser, a, profile) as p:
        assert abs(box(p, "#navigator")["width"] - 440) < 6
        expect(p.locator('[data-dock-edge="bottom"] #problems')).to_have_count(1)
        assert box(p, "#wsPanel")["y"] < box(p, "#navigator")["y"]
        assert box(p, "#wsBases")["y"] < box(p, "#middle > section")["y"]
        p.locator("#navigator .panelHandle").press("Enter")
        with commit(p):
            p.get_by_text("Сбросить расположение панелей", exact=True).click()
        assert box(p, "#navigator")["x"] == 0 and box(p, "#navigator")["width"] == original
    with session(browser, a, profile) as p:
        assert box(p, "#navigator")["x"] == 0
    file.write_text("{", "utf8")
    with session(browser, a, profile) as p:
        assert box(p, "#navigator")["x"] == 0
    tab_areas(browser, b, profile)
    file.write_text(json.dumps(dict(version=1, sizes={}, flipped=[], docks=dict(
        left=["navigator"], top=["wsPanel"], bottom=["wsBasesPanel"], right=[]))), "utf8")
    with session(browser, a, profile) as p:
        p.click("#applications")
        assert box(p, "#wsPanel")["y"] < box(p, "#middle > section")["y"]
        move_onto(p, '[data-panel="wsPanel"]', "#wsBasesPanel")
        expect(p.locator("#wsBasesPanel")).to_be_hidden()
    document_panels(browser, Path(tmp) / "documents", profile)
    browser.close()
    print("Panels OK")
