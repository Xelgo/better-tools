"""Root property editor, direct opening and linked creation on disposable files."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from check_forms import descriptor, expect, name, reader, sync_playwright, write
from clean_dump import launch
from metadata import xml
from platform1c import installed
from properties import inspect_xml, patch_xml


def check_profiles():
    for version, count in (("2.20", 4), ("2.21", 7)):
        props = "<InterfaceCompatibilityMode>Taxi</InterfaceCompatibilityMode><CompatibilityMode>Version8_3_24</CompatibilityMode>"
        raw = descriptor("Configuration", name(), properties=props).replace("2.20", version).encode()
        fields = inspect_xml(raw)["nodes"][0]["props"]
        field = next(p for p in fields if p["key"] == "InterfaceCompatibilityMode")
        assert len(field["choices"]) == count
        for mode in field["choices"]:
            data = patch_xml(raw, {field["id"]: mode})
            assert data == raw.replace(b">Taxi<", b">" + mode.encode() + b"<")
        props = "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose>" + props
        raw = descriptor("Configuration", name(), properties=props).replace("2.20", version).encode()
        inherited = [p for p in inspect_xml(raw)["nodes"][0]["props"]
                     if p["key"] in ("CompatibilityMode", "InterfaceCompatibilityMode")]
        assert len(inherited) == 2 and all(p["kind"] == "readonly" for p in inherited)
        for field in inherited:
            try:
                patch_xml(raw, {field["id"]: "DontUse"})
            except ValueError:
                continue
            raise AssertionError("Унаследованное свойство доступно для записи")


def verify(browser, root, extension=False):
    with reader(root) as url:
        page = browser.new_page(viewport={"width": 1510, "height": 930})
        page.set_default_timeout(9000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_selector("#tree .row")
        page.click("#config")
        card = page.locator("#objectPage")
        field = lambda key: card.locator(f'[data-key="{key}"] :is(input,select,textarea)').first
        expect(field("Name")).to_be_editable()
        field("Version").fill("1.2.3")
        if extension:
            field("ConfigurationExtensionPurpose").select_option("AddOn")
            field("KeepMappingToExtendedConfigurationObjectsByIDs").uncheck()
            field("NamePrefix").fill("Тест_")
            expect(field("ConfigurationExtensionCompatibilityMode")).to_have_value("Version8_3_24")
            expect(field("InterfaceCompatibilityMode")).to_have_count(0)
        else:
            modes = field("InterfaceCompatibilityMode")
            expect(modes.locator("option")).to_have_count(7)
            for mode in ("Version8_5", "Version8_5EnableTaxi", "TaxiEnableVersion8_2", "Version8_2EnableTaxi",
                         "Version8_2", "Taxi", "TaxiEnableVersion8_5"):
                modes.select_option(mode)
                expect(modes).to_have_value(mode)
            field("CompatibilityMode").select_option("Version8_3_24")
            field("BinaryDataBlockStorageUseMode").select_option("Use")
            field("UsePurposes").select_option(label="Приложение для платформы и мобильной платформы")
            field("AllowedIncomingShareRequestTypes").fill("ext=txt\nmime=text/plain")
            field("MobileApplicationURLs").fill("local-app")
            field("BriefInformation").fill("Описание <&>")
            card.get_by_label("Добавить роль · Основные роли").select_option("Role.Администратор")
            expect(field("DefaultRoles")).to_have_value("Role.Администратор")
            field("Name").fill("НовоеИмя")
        with page.expect_response("**/api/save") as saved:
            page.keyboard.press("ControlOrMeta+s")
        assert saved.value.ok, saved.value.text()
        page.wait_for_function("active.ready && !active.dirty && !active.saving")
        assert not errors, errors
        page.reload()
        page.wait_for_selector("#tree .row")
        page.click("#config")
        expect(field("Version")).to_have_value("1.2.3")
        page.close()


def run(base, browser, version):
    root = base / "owner"
    props = """<ConfigurationExtensionCompatibilityMode>Version8_5_1</ConfigurationExtensionCompatibilityMode>
<UsePurposes><v8:Value xsi:type="app:ApplicationUsePurpose">PlatformApplication</v8:Value></UsePurposes>
<DefaultRoles/><Vendor/><Version/><MobileApplicationURLs/><AllowedIncomingShareRequestTypes/><BriefInformation/>
<DataLockControlMode>Managed</DataLockControlMode><InterfaceCompatibilityMode>Taxi</InterfaceCompatibilityMode>
<CompatibilityMode>Version8_3_27</CompatibilityMode><Unknown>safe</Unknown>"""
    raw = descriptor("Configuration", name(), "<Role>Администратор</Role>", props)
    raw = raw.replace('version="2.20"', 'version="2.21" xmlns:app="http://v8.1c.ru/8.2/managed-application/core"')
    write(root, "Configuration.xml", raw)
    write(root, "Roles/Администратор.xml", descriptor("Role", "Администратор"))
    verify(browser, root)
    owner = root / "Configuration.xml"
    original = owner.read_bytes()
    cfg = xml(original)[0].find("Properties")
    assert cfg.findtext("Name") == "НовоеИмя" and cfg.findtext("Unknown") == "safe"
    assert cfg.findtext("InterfaceCompatibilityMode") == "TaxiEnableVersion8_5"
    assert cfg.findtext("DefaultRoles/Item") == "Role.Администратор"
    assert cfg.findtext("BinaryDataBlockStorageUseMode") == "Use"
    assert cfg.findtext("MobileApplicationURLs/Value") == "local-app"
    assert cfg.findtext("AllowedIncomingShareRequestTypes/Value/ext") == "txt"
    assert len(cfg.findall("UsePurposes/Value")) == 2
    assert cfg.findtext("BriefInformation/item/content") == "Описание <&>"
    outside = base / "other"
    outside.mkdir()
    with reader(root) as url:
        page = browser.new_page()
        page.goto(url)
        page.wait_for_selector("#tree .row")
        api = url + "/api/workspace"
        for linked in (True, False):
            state = page.request.get(api).json()
            label = name()
            body = dict(op="newProject", revision=state["revision"], kind="extension", name=label,
                        label=label, synonym="", comment="", prefix="Т_", path=str(outside),
                        owner="main" if linked else "", version=version)
            result = page.request.post(api, data=body, headers={"X-1C-Editor": "1", "Origin": url}, timeout=120000)
            assert result.ok, result.text()
            folder = Path(result.json()["projects"][-1]["path"])
            path = folder / "Configuration.xml"
            mode = xml(path)[0].findtext("Properties/ConfigurationExtensionCompatibilityMode")
            assert (mode == "Version8_3_24") == linked, mode
            assert not (folder / ".metadata").exists() and not (folder / ".build").exists()
            if linked:
                ext = folder
        page.close()
    assert original == owner.read_bytes()
    verify(browser, ext, True)
    raw = (ext / "Configuration.xml").read_bytes()
    props = xml(raw)[0].find("Properties")
    assert props.findtext("ConfigurationExtensionPurpose") == "AddOn"
    assert props.findtext("KeepMappingToExtendedConfigurationObjectsByIDs") == "false"
    assert props.findtext("NamePrefix") == "Тест_"
    keys = {p["key"]: p["id"] for p in inspect_xml(raw)["nodes"][0]["props"]}
    for key, value in (("Name", "1?"), ("ConfigurationExtensionPurpose", "Unknown"),
                       ("ConfigurationExtensionCompatibilityMode", "Version9_9")):
        try:
            patch_xml(raw, {keys[key]: value})
        except ValueError:
            continue
        raise AssertionError(key)
    print(version, "root editor, save, reopen, linked and standalone extension OK")


if __name__ == "__main__":
    os.environ["ONEC_NO_LSP"] = "1"
    check_profiles()
    with sync_playwright() as pw:
        browser = launch(pw)
        for version in dict.fromkeys(next((v for v in installed() if v.startswith(prefix)), None)
                                     for prefix in ("8.5.", "8.3.")):
            if version:
                with TemporaryDirectory() as temp:
                    run(Path(temp), browser, version)
        browser.close()
