"""Verify the extension wizard's default and explicit locations in the actual IDE.

python -X utf8 -B tests/check_extension_project_location.py
"""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_forms import descriptor, expect, name, reader, sync_playwright, write
from clean_dump import launch
from metadata import Dump
from projects import Workspace


def check_wizard(page, address, default, manual, *, source=None):
    page.goto(address)
    page.click("#addProject")
    page.click("#wsAssistant")
    page.click('[data-create="extension"]:visible')
    project_name = name()
    page.fill("#wsName", project_name)
    page.select_option("#wsParent", "main")
    toggle, path, destination = [page.locator(selector) for selector in ("#wsDefaultPath", "#wsPath", "#wsDestination")]
    expect(toggle).to_be_checked()
    expect(path).to_be_hidden()
    expect(destination).to_have_text(str(default / project_name))

    # Let the reader validate the submitted location without starting an installed platform.
    page.locator("#wsVersion").evaluate("select => select.add(new Option('0.0.0.0', '0.0.0.0'))")
    page.select_option("#wsVersion", "0.0.0.0")

    def submit(expected_path, error):
        with page.expect_request(lambda r: r.url.endswith("/api/workspace") and r.method == "POST") as request:
            page.click("#wsApply")
        assert request.value.post_data_json["path"] == str(expected_path)
        expect(page.locator("#wsError")).to_contain_text(error)

    submit(default, "Платформа 0.0.0.0 не найдена")
    toggle.uncheck()
    expect(path).to_be_visible()
    path.fill(str(manual))
    expect(destination).to_have_text(str(manual / project_name))
    submit(manual, "Платформа 0.0.0.0 не найдена")

    if source:
        path.fill(str(source))
        submit(source, "вне исходников подключённых проектов")
    toggle.check()
    expect(path).to_be_hidden()
    expect(destination).to_have_text(str(default / project_name))
    assert not (default / project_name).exists() and not (manual / project_name).exists()


def exercise(root, browser):
    config, area, manual = (root / part for part in ("Конфигурация", "Область", "Вручную"))
    core = "<CompatibilityMode>Version8_3_27</CompatibilityMode>"
    write(config, "Configuration.xml", descriptor("Configuration", name(), properties=core))
    area.mkdir()
    manual.mkdir()
    with patch.dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile"), ONEC_NO_LSP="1"):
        workspace = Workspace(Dump(area))
        try:
            workspace.change(dict(op="project", kind="configuration", path=str(config),
                                  revision=workspace.state["revision"]))
        finally:
            workspace.close()
        page = browser.new_page()
        try:
            for location, default, source in ((config, config.parent, config), (area, area, None)):
                with reader(location) as url:
                    check_wizard(page, url, default, manual, source=source)
        finally:
            page.close()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = launch(pw)
        try:
            exercise(Path(tmp).resolve(), browser)
        finally:
            browser.close()
    print("Extension project location: direct and separate workspaces, default and manual paths OK")
