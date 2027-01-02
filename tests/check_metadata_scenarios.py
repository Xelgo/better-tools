"""End-to-end Better Tools wizard and MCP creation on separate disposable file bases."""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
from contextlib import contextmanager

APP = Path(__file__).resolve().parents[1] / "ide/packages/desktop/one-c"
sys.path[:0] = [str(APP), str(APP.parents[3] / ".tools")]
from metadata import xml, object_path
import standalone
from playwright.sync_api import sync_playwright, expect

expect.set_options(timeout=15000)  # The tests of tests/ide share the processor.

TOP = """Language Subsystem StyleItem Style CommonPicture Interface SessionParameter Role CommonTemplate
FilterCriterion CommonModule CommonAttribute ExchangePlan XDTOPackage WebService HTTPService WSReference
WebSocketClient ScheduledJob SettingsStorage FunctionalOption FunctionalOptionsParameter
DefinedType Bot PaletteColor CommonCommand CommandGroup Constant CommonForm Catalog Document EventSubscription DocumentNumerator
Sequence DocumentJournal Enum Report DataProcessor InformationRegister AccumulationRegister
ChartOfCharacteristicTypes ChartOfAccounts AccountingRegister ChartOfCalculationTypes CalculationRegister
BusinessProcess Task ExternalDataSource IntegrationService""".split()
TABLES = """Catalog Document Task BusinessProcess ExchangePlan Report DataProcessor ChartOfAccounts
ChartOfCharacteristicTypes ChartOfCalculationTypes""".split()
REGS = "InformationRegister AccumulationRegister AccountingRegister CalculationRegister".split()
MOVES = [k + ".Тест" + k for k in REGS[1:]]
PROPS = {
    "Language": {"LanguageCode": "en"},
    "DocumentJournal": {"RegisteredDocuments": "Document.ТестDocument"},
    "Column": {"References": "Document.ТестDocument.Attribute.ТестAttribute"},
    "Sequence": {"Documents": "Document.ТестDocument"},
    "FunctionalOptionsParameter": {
        "Use": "InformationRegister.ТестInformationRegister.Dimension.ТестDimension"
    },
    "FunctionalOption": {"Location": "Constant.ТестConstant"},
    "BusinessProcess": {"Task": "Task.ТестTask"},
    "AccountingRegister": {"ChartOfAccounts": "ChartOfAccounts.ТестChartOfAccounts"},
    "ChartOfCalculationTypes": {
        "DependenceOnCalculationTypes": "OnRegistrationPeriod",
        "BaseCalculationTypes": "ChartOfCalculationTypes.ТестChartOfCalculationTypes",
    },
    "CalculationRegister": {
        "ChartOfCalculationTypes": "ChartOfCalculationTypes.ТестChartOfCalculationTypes"
    },
    "ScheduledJob": {"MethodName": "CommonModule.ТестCommonModule.Запуск"},
    "Method": {"Handler": "ПринятьЗапрос"},
    "Operation": {"ProcedureName": "ВыполнитьОперацию"},
    "EventSubscription": {
        "Source": "cfg:DocumentObject.ТестDocument",
        "Event": "Posting",
        "Handler": "CommonModule.ТестCommonModule.Обработать",
    },
}
MODULE = """Процедура Запуск() Экспорт
КонецПроцедуры

Процедура Обработать(Источник, Отказ, РежимПроведения) Экспорт
КонецПроцедуры
"""
TEMPLATES = {
    "Схема": "DataCompositionSchema",
    "Страница": "HTMLDocument",
    "Текст": "TextDocument",
    "Данные": "BinaryData",
}
FORM_CASES = {
    "Catalog": {"Карточка": "OBJECT", "Список": "LIST", "Выбор": "CHOICE"},
    "InformationRegister": {"Запись": "RECORD"},
    "AccumulationRegister": {"Набор": "RECORD_SET"},
    "SettingsStorage": {"Сохранение": "SAVE", "Загрузка": "LOAD"},
}
EXTRA = ["Interface.ТестInterface", "WebSocketClient.ТестWebSocketClient"]
FILES = {"Form", "Template", "Subsystem", "Table", "Cube", "DimensionTable", "Recalculation"}


def validate_skill_matrix():
    """Read the pinned scripts' actual type tables independently of the UI schema."""
    from managed_forms import PURPOSES

    skills = APP.parents[3] / ".tools/cc-1c-skills/.claude/skills"
    forms = (skills / "form-add/scripts/form-add.ps1").read_text("utf-8-sig")
    block = forms.split("$formKinds = @{", 1)[1].split("\n}", 1)[0]
    members = re.findall(r'(?ms)^\s*"(\w+)"\s*=\s*@\{\s*\n(.*?)^\s*\}', block)
    upstream = {
        owner: {value.upper() for value in re.findall(r'"(\w+)"\s*=\s*@\{', content)}
        for owner, content in members
        if owner not in {"ExternalReport", "ExternalDataProcessor"}
    }
    supported = {
        owner: {"CUSTOM", *(value.replace("_", "") for value in purposes)}
        for owner, purposes in PURPOSES.items()
    }
    assert upstream == supported, ("form-add", upstream, supported)
    templates = (skills / "template-add/scripts/add-template.ps1").read_text("utf-8-sig")
    variants = set(re.findall(r'TemplateType\s*=\s*"(\w+)"', templates))
    assert variants == {"SpreadsheetDocument", *TEMPLATES.values()}, variants
    print(f"form-add covers {len(upstream)} owners, template-add covers {len(variants)} template types")


def extended_forms():
    # Match the owner/purpose combinations advertised by form-add, including groups and table records.
    from managed_forms import PURPOSES

    for kind, purposes in PURPOSES.items():
        key = "ExternalDataSource" if kind == "Table" else kind
        cases = FORM_CASES.setdefault(key, {})
        for purpose in purposes:
            if purpose not in cases.values():
                cases["Форма" + purpose.replace("_", "")] = purpose
    PROPS.update({key: {"Hierarchical": "true"} for key in ("Catalog", "ChartOfCharacteristicTypes")})


def matrix(version):
    result = []

    def add(kind, parent=""):
        fqn = (parent + "." if parent else "") + kind + ".Тест" + kind
        result.append(fqn)
        return fqn

    for kind in TOP:
        if kind == "PaletteColor" and version == "2.20":
            continue
        add(kind)
    for top in result.copy():
        kind = top.split(".")[0]
        if kind in TABLES:
            add("Attribute", top)
            add("Attribute", add("TabularSection", top))
        if kind in REGS:
            for child in (
                ["Dimension", "Resource", "Attribute"]
                if kind == "AccountingRegister"
                else ["Resource", "Attribute", "Dimension"]
            ):
                add(child, top)
        for child in {
            "Task": ["AddressingAttribute"],
            "ChartOfAccounts": ["AccountingFlag", "ExtDimensionAccountingFlag"],
            "Sequence": ["Dimension"],
            "DocumentJournal": ["Column"],
            "Enum": ["EnumValue"],
            "Subsystem": ["Subsystem"],
            "IntegrationService": ["IntegrationServiceChannel"],
        }.get(kind, []):
            add(child, top)
        if kind == "ExternalDataSource":
            table = add("Table", top)
            add("Field", table)
            if "ExternalDataSource" in FORM_CASES:
                result.append(top + ".Table.ОбъектнаяТаблица")
                add("Field", result[-1])
            cube = add("Cube", top)
            dim = add("DimensionTable", cube)
            add("Field", dim)
            add("Dimension", cube)
            add("Resource", cube)
            for owner in (table, cube, dim):
                for child in ("Form", "Command", "Template"):
                    add(child, owner)
            add("Function", top)
        if kind == "CalculationRegister":
            add("Dimension", add("Recalculation", top))
        if kind == "HTTPService":
            add("Method", add("URLTemplate", top))
        if kind == "WebService":
            add("Parameter", add("Operation", top))
        if kind in TABLES + REGS + ["DocumentJournal", "Enum", "SettingsStorage", "FilterCriterion"]:
            if kind != "SettingsStorage":
                add("Command", top)
            if kind != "FilterCriterion":
                add("Template", top)
            add("Form", top)
    for name in TEMPLATES:
        result.append("Report.ТестReport.Template." + name)
    for top, purpose in FORM_CASES.items():
        for name in purpose:
            prefix = ".Table.ТестTable" if top == "ExternalDataSource" else ""
            if prefix and purpose[name] in ("OBJECT", "CHOICE"):
                prefix = ".Table.ОбъектнаяТаблица"
            result.append(top + ".Тест" + top + prefix + ".Form." + name)
    return [x for x in result if x not in EXTRA] + EXTRA


@contextmanager
def reader(root):
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(root.parent / "profile"))
    with subprocess.Popen(
        [sys.executable, "-I", "-B", APP / "app.py", root, "--port", "0", "--stdio-parent"],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:
        try:
            yield proc.stdout.readline().strip().rstrip("/")
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise


class MCP:
    def __init__(self, proc, *, select_project=True):
        self.proc, self.seq = proc, 0
        self.request(
            "initialize",
            dict(
                protocolVersion="2025-06-18",
                capabilities={},
                clientInfo=dict(name="bt-scenario", version="1"),
            ),
        )
        self.request("notifications/initialized", {}, True)
        self.tools = {t["name"] for t in self.request("tools/list", {})["tools"]}
        if select_project:
            self.project = self.call("list_projects")["projects"][0]["name"]

    def request(self, method, params, notify=False):
        self.seq += 1
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            msg["id"] = self.seq
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        if notify:
            return
        while True:
            line = self.proc.stdout.readline()
            assert line, "MCP exited"
            ans = json.loads(line)
            if "id" in ans:
                assert ans["id"] == self.seq and "result" in ans, ans
                return ans["result"]

    def call(self, name, /, error=False, **args):
        assert name in self.tools
        if hasattr(self, "project") and name not in {
            "get_tool_guide",
            "get_server_status",
            "list_projects",
        }:
            args.setdefault("projectName", self.project)
        ans = self.request("tools/call", dict(name=name, arguments=args))
        assert bool(ans.get("isError")) == error, (name, args, ans)
        if not error:
            return ans["structuredContent"]


def via_mcp(url, cases, validate, version, test_validation=True):
    with subprocess.Popen(
        ["node", APP / "mcp.mjs", url], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf8"
    ) as proc:
        try:
            client = MCP(proc)
            schema = client.call("get_metadata_catalog")
            assert set(schema["kinds"]) == {x.split(".")[0] for x in cases}
            pairs = {tuple(x.split(".")[-4::2]) for x in cases if x.count(".") >= 3}
            for mapping in (schema["children"], schema["descriptors"]):
                for parent, children in mapping.items():
                    for child in children:
                        assert (parent, child) in pairs, ("Missing creation scenario", parent, child)
            if "ExternalDataSource" in FORM_CASES:
                for owner, purposes in schema["formPurposes"].items():
                    owner = "ExternalDataSource" if owner == "Table" else owner
                    assert set(purposes) == set(FORM_CASES[owner].values()), owner
            client.call("create_metadata", True, fqn="Catalog.Ошибка", revision="stale")
            client.call("create_metadata", True, fqn="Catalog.Ошибка", projectName="missing")
            for fqn in cases:
                if fqn == EXTRA[0]:
                    client.call(
                        "modify_metadata",
                        fqn="Document.ТестDocument",
                        properties=[dict(name="RegisterRecords", value=MOVES)],
                    )
                    validate()
                kind = fqn.split(".")[-2]
                props = [{"name": "type", "value": "Boolean"}] if kind == "Constant" else []
                name = fqn.split(".")[-1]
                if name == "ОбъектнаяТаблица":
                    props.append(dict(name="TableDataType", value="ObjectData"))
                if name in TEMPLATES:
                    props = [dict(name="TemplateType", value=TEMPLATES[name])]
                purpose = FORM_CASES.get(fqn.split(".")[0], {}).get(name)
                opts = dict(formType=purpose, setAsDefault=purpose != "RECORD_SET") if purpose else {}
                props.append(dict(name="synonym", value=fqn.split(".")[-1]))
                client.call("create_metadata", fqn=fqn, properties=props, **opts)
                if kind == "Field" and ".Table." in fqn:
                    client.call(
                        "modify_metadata",
                        fqn=fqn.rsplit(".", 2)[0],
                        properties=[dict(name="KeyFields", value=fqn)],
                    )
                if kind == "CommonModule":
                    path = "CommonModules/ТестCommonModule/Ext/Module.bsl"
                    assert path in client.call("list_modules", nameFilter="ТестCommonModule")["objects"]
                    module = client.call("read_module_source", modulePath=path)
                    client.call(
                        "write_module_source", modulePath=path, revision=module["revision"], source=MODULE
                    )
                    assert len(client.call("get_module_structure", modulePath=path)["methods"]) == 2
                    assert client.call("search_in_code", query="Процедура Запуск() Экспорт")["results"]
                if kind in PROPS:
                    client.call(
                        "modify_metadata",
                        fqn=fqn,
                        properties=[dict(name=k, value=v) for k, v in PROPS[kind].items()],
                    )
            for fqn in [
                "Catalog.ТестCatalog",
                "Catalog.ТестCatalog.Form.ТестForm",
                "Constant.ТестConstant.Form.X",
                "Catalog.ТестCatalog.Attribute../bad",
                "Catalog.ТестCatalog.Resource.X",
            ]:
                client.call("create_metadata", True, fqn=fqn)
            assert (
                len(
                    client.call("get_metadata_objects", metadataType="Catalog", nameFilter="ТестCatalog")[
                        "objects"
                    ]
                )
                == 1
            )
            assert client.call("get_metadata_details", objectFqns=cases[:3])["objects"]
            assert client.call("get_form_layout_snapshot", formPath="Catalog.ТестCatalog.Form.ТестForm")
            client.call(
                "apply_metadata_changes",
                operations=[
                    dict(
                        action="modify",
                        fqn="Catalog.ТестCatalog",
                        properties=[dict(name="Comment", value="Пример")],
                    ),
                    dict(
                        action="modify",
                        fqn="Catalog.ТестCatalog",
                        properties=[dict(name="Comment", value="")],
                    ),
                ],
            )
            assert client.call("get_configuration_properties")["revision"]
            assert client.call("get_tool_guide", toolName="create_metadata")["schema"]
            assert client.call("get_server_status")["tools"]
            assert client.call("list_subsystems")["subsystems"]
            if test_validation:
                assert client.call("validate_configuration", version=version)["applied"]
        finally:
            proc.terminate()


def via_ui(url, cases, validate, db, version, test_validation=True):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1570, "height": 940})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(20000)
        page.goto(url)
        page.wait_for_selector("#tree .row", timeout=90000)
        page.locator(".projectRow").first.click(button="right")
        expect(page.locator("#wsMenu")).to_be_visible()
        expect(page.locator("#wsMenu")).not_to_contain_text("MCP")
        page.keyboard.press("Escape")

        def tab(name):
            page.locator("#objectTabs").get_by_text(name, exact=True).click()

        def select(name):
            if page.evaluate(
                "name => active?.n.label===name && active.mode==='object' && active.ready", name
            ):
                return
            page.fill("#filter", name)
            page.locator("#tree:not([aria-busy]) .row .label").filter(
                has_text=re.compile("^" + name + "$")
            ).first.click(button="right")
            page.locator("#context").get_by_text("Свойства", exact=True).click()
            page.fill("#filter", "")
            page.wait_for_function("name => active?.ready && active.mode==='object' && active.n.label===name", arg=name)

        def save():
            page.click("#save")
            expect(page.locator("#save")).to_be_disabled()
            expect(page.locator("#status")).to_contain_text("Сохранено")

        for index, fqn in enumerate(cases):
            if index % 20 == 0:
                print(index, fqn, flush=True)
            if fqn == EXTRA[0]:
                select("ТестDocument")
                tab("Движения")
                for i, ref in enumerate(MOVES, 1):
                    page.fill(".registerPicker input", ref)
                    page.click(".registerPicker button")
                    expect(page.locator("#objectPage .objectLink")).to_have_count(i)
                save()
                validate()
            parts = fqn.split(".")
            kind, name = parts[-2:]
            try:
                if len(parts) == 2:
                    page.click("#createObject")
                    if fqn == cases[0]:
                        options = page.locator("#metadataKind option").evaluate_all(
                            "opts => opts.map(o => o.value)"
                        )
                        assert set(options) == {x.split(".")[0] for x in cases}, options
                elif kind == "Subsystem":
                    # Nested subsystems are created from the navigator.
                    select(parts[-3])
                    page.locator("#tree").get_by_text(parts[-3], exact=True).first.click(button="right")
                    page.locator("#context").get_by_text("Создать · Подсистема…", exact=True).click()
                elif parts[0] == "HTTPService":
                    select(parts[1])
                    if kind == "Method":
                        page.locator("#httpRoutes").get_by_text(parts[-3], exact=True).click()
                    page.click(f'#httpRoutes [data-add="{kind}"]')
                else:
                    select(parts[-3] if parts[-4] in FILES else parts[1])
                    # The shared creation wizard is also available from Commands on owners without Data.
                    if parts[0] == "WebService":
                        tab("Операции")
                    elif page.locator("#objectTabs").get_by_text("Данные", exact=True).count():
                        tab("Данные")
                    else:
                        tab("Команды")
                    if len(parts) > 4 and parts[-4] not in FILES:
                        page.locator("#outline").get_by_text(parts[-3], exact=True).first.click()
                    page.click("#addField")
                choice = "ColumnAttribute" if len(parts) > 4 and parts[-4] == "TabularSection" else kind
                page.select_option("#metadataKind", choice)
                page.fill("#metadataName", name)
                page.fill("#metadataSynonym", name)
                if kind == "Dimension" and parts[-4] == "Cube":
                    page.fill("#metadataReference", "ТестDimensionTable")
                if name in TEMPLATES:
                    page.select_option("#metadataTemplate", TEMPLATES[name])
                purpose = FORM_CASES.get(parts[0], {}).get(name)
                if purpose:
                    page.check(f'#metadataPurpose input[value="{purpose}"]')
                    if purpose != "RECORD_SET":
                        page.check("#metadataDefault")
                if kind == "Dimension" and parts[-4] == "Recalculation":
                    page.fill("#metadataReference", "ТестDimension")
                if kind == "Constant":
                    page.check('#metadataTypes input[value="boolean"]')
                page.click("#metadataDone")
                expect(page.locator("#metadataDialog")).not_to_be_visible(timeout=15000)
                if TEMPLATES.get(name) == "BinaryData":
                    page.click("#templateCancel")
                elif len(parts) == 2 or kind in FILES:
                    page.wait_for_function(
                        "name => active?.ready && !active.loading && (active.n.label===name || active.n.parent?.label===name)",
                        arg=name,
                    )
                if len(parts) == 2:
                    expect(page.locator("#tree")).to_contain_text(name)
                if kind == "CommonModule":
                    tab("Модуль")
                    page.locator("#editor .view-lines").click(position={"x": 20, "y": 10})
                    page.keyboard.insert_text(MODULE)
                    save()
                if name == "ОбъектнаяТаблица":
                    tab("Основные")
                    page.locator('#objectPage [data-key="TableDataType"] select').select_option(
                        "ObjectData"
                    )
                    save()
                if len(parts) > 2 and kind in FILES:
                    expect(page.locator("#tree")).to_contain_text(name)
                    continue
                for key, value in PROPS.get(kind, {}).items():
                    area = "#palette" if len(parts) > 2 else "#objectPage"
                    field = page.locator(f'{area} [data-key="{key}"] :is(input,textarea,select)').first
                    if field.evaluate("e => e.type") == "checkbox":
                        field.set_checked(value == "true")
                    elif field.evaluate("e => e.tagName") == "SELECT":
                        field.select_option(value)
                    else:
                        field.fill(value)
                if kind in PROPS or len(parts) > 2:
                    save()
                if kind == "Field" and ".Table." in fqn:
                    tab("Основные")
                    page.locator('#objectPage [data-key="KeyFields"] textarea').fill(fqn)
                    save()
            except Exception:
                print(
                    "Failed",
                    fqn,
                    errors,
                    page.locator("#metadataError").text_content(),
                    page.locator("#status").text_content(),
                    flush=True,
                )
                page.screenshot(path=str(APP.parents[3] / ".tools/bt-metadata-failure.png"))
                raise
        select("ТестCatalog")
        tab("Основные")
        comment = page.locator('#objectPage [data-key="Comment"] :is(input,textarea)').first
        for value in ("Пример", ""):
            comment.fill(value)
            save()
        page.locator(".projectRow").first.click(button="right")
        page.locator("#wsMenu").get_by_text("Найти в модулях…").click()
        page.fill("#wsQuery", "Процедура Запуск")
        page.click("#searchStart")
        page.locator('#wsHits button[title*="ТестCommonModule"]').first.click(timeout=120000)
        page.wait_for_function("active?.ready && active.path.endsWith('ТестCommonModule/Ext/Module.bsl')")

        def validate_from_menu():
            page.locator(".projectRow").first.click(button="right")
            page.locator("#wsMenu").get_by_text("Проверить загрузку…").click()
            page.select_option("#wsVersion", version)
            page.click("#wsApply")
            page.wait_for_function(
                """document.getElementById("wsTitle").textContent === "Загрузка проверена" ||
                document.getElementById("wsError").textContent""",
                timeout=1800000,
            )
            assert not page.inner_text("#wsError"), page.inner_text("#wsError")
            assert version in page.inner_text("#wsFields")
            assert "Модули не компилировались." in page.inner_text("#wsFields")
            page.click("#wsApply")

        if test_validation:
            validate_from_menu()
        if not page.locator("#wsAdd").is_visible():
            page.click("#applications")
        page.click("#wsAdd")
        page.fill("#wsBaseName", "Тестовый стенд")
        page.fill("#wsFolder", str(db))
        page.check("#wsUseStandalone")
        page.select_option("#wsVersion", version)
        page.click("#wsApply")
        page.locator("#wsApps button").filter(has_text="Тестовый стенд").click(button="right")
        page.locator("#wsMenu").get_by_role("menuitem", name="Обновить", exact=True).click()
        progress = page.locator("#wsProgress")
        expect(progress).to_be_visible()
        expect(progress).to_have_text(
            re.compile("Команда выполнена|Ошибка команды|Сравнить"), timeout=1800000
        )
        assert (
            "ibcmd" in progress.get_attribute("title") and progress.inner_text() == "Команда выполнена"
        ), progress.get_attribute("title")
        print(progress.get_attribute("title")[:200], flush=True)
        assert not errors, errors
        browser.close()


def verify(root, out, cases):
    configs = {folder: xml(folder / "Configuration.xml")[0] for folder in (root, out)}
    uuids = set()
    for fqn in cases:
        parts = fqn.split(".")

        def read(folder):
            path = folder / "Configuration.xml"
            el = configs[folder]
            for kind, name in zip(parts[::2], parts[1::2]):
                child = next(
                    (
                        e
                        for e in el.findall("ChildObjects/" + kind)
                        if (e.findtext("Properties/Name") or e.text) == name
                    ),
                    None,
                )
                assert child is not None, (folder, fqn, kind)
                if child.find("Properties") is None:
                    path = (
                        folder if path.name == "Configuration.xml" else path.with_suffix("")
                    ) / object_path(kind, name)
                    if kind == "Form" and name in FORM_CASES.get(parts[0], {}):
                        purpose = FORM_CASES[parts[0]][name]
                        if purpose != "RECORD_SET":
                            slot = (
                                "DefaultForm"
                                if el.tag
                                in {"FilterCriterion", "Report", "DocumentJournal", "DataProcessor"}
                                else "Default" + purpose.title().replace("_", "") + "Form"
                            )
                            assert el.findtext("Properties/" + slot) == fqn, fqn
                    child = xml(path)[0]
                    assert child.tag == kind and child.findtext("Properties/Name") == name, fqn
                el = child
            if kind in ("CommonForm", "Form"):
                form = xml(path.with_suffix("") / "Ext/Form.xml")
                assert form.tag == "Form"
                if name in FORM_CASES.get(parts[0], {}) and parts[0] != "SettingsStorage":
                    assert form.findtext("Attributes/Attribute/MainAttribute") == "true", fqn
            if kind in ("Template", "CommonTemplate"):
                ext = path.with_suffix("") / "Ext"
                if name in ("Страница", "Текст", "Данные"):
                    rel = {
                        "Страница": "Template/ru.html",
                        "Текст": "Template.txt",
                        "Данные": "Template.bin",
                    }[name]
                    assert (ext / rel).is_file(), fqn
                else:
                    content = xml(ext / "Template.xml")
                    assert content.tag == ("DataCompositionSchema" if name == "Схема" else "document"), fqn
            if kind == "Document":
                assert {e.text for e in el.findall("Properties/RegisterRecords/Item")} == set(MOVES)
            if kind == "CommonModule":
                assert "Процедура Запуск" in (path.with_suffix("") / "Ext/Module.bsl").read_text(
                    "utf-8-sig"
                )
            if kind == "XDTOPackage":
                assert xml(path.with_suffix("") / "Ext/Package.bin").get("targetNamespace") == el.findtext(
                    "Properties/Namespace"
                )
            if kind == "Constant":
                assert el.findtext("Properties/Type/Type") == "xs:boolean"
            return el.get("uuid")

        uid = read(root)
        assert uid and uid not in uuids and uid == read(out), fqn
        uuids.add(uid)


def fingerprints(folder, cases):
    # Only independent generated UUIDs and the unordered set of movements may differ.
    result = {}
    for address in cases:
        if address.count(".") != 1:
            continue
        path = folder / object_path(*address.split("."))
        for file in (path, *path.with_suffix("").rglob("*")):
            if not file.is_file():
                continue
            raw = file.read_bytes()
            if file.suffix.lower() == ".xml":
                raw = re.sub(rb"(?i)[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", b"UUID", raw)

                def sort_refs(match):
                    return b"\n".join(sorted(match[0].splitlines()))

                raw = re.sub(rb"(?s)<RegisterRecords>.*?</RegisterRecords>", sort_refs, raw)
            result[file.relative_to(folder).as_posix()] = hashlib.sha256(raw).hexdigest()
    return result


def compare(mcp, ui):
    differences = sorted(k for k in mcp.keys() | ui.keys() if mcp.get(k) != ui.get(k))
    assert not differences, ("Different exports in MCP and UI", differences)
    print(f"UI and MCP match in all {len(ui)} exported files", flush=True)


def exercise(base, mode, version, platform_only=False, source=None, before_import=None):
    exe = Path("C:/Program Files/1cv8") / version / "bin/ibcmd.exe"

    def run(*args):
        p = subprocess.run(
            [exe, *args, f"--db-path={base / 'db'}", f"--data={base / 'data'}"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=2400 if source else 180,
        )
        log = (p.stdout + p.stderr).decode("utf8", "replace")
        assert not p.returncode and "[ERROR]" not in log and "[WARN]" not in log, log

    root, out = base / "src", base / "out"
    run("infobase", "create")
    if source:
        copied = subprocess.run(
            [
                "robocopy",
                source,
                root,
                "/E",
                "/MT:8",
                "/XJ",
                "/R:1",
                "/W:1",
                "/XD",
                ".git",
                ".build",
                ".BetterTools",
                ".metadata",
                "/NFL",
                "/NDL",
                "/NP",
            ],
            capture_output=True,
        )
        assert copied.returncode < 8, copied.stdout[-500:]
    else:
        run("config", "export", root)
    cases = matrix(xml(root / "Configuration.xml").get("version"))

    def validate():
        doc = xml(root / "Documents/ТестDocument.xml")[0]
        assert {e.text for e in doc.findall("Properties/RegisterRecords/Item")} == set(MOVES)
        # Upstream cf-validate does not recognize Interface or WebSocketClient.
        # Validate before creating these two. The platform receives the complete dump.
        if not platform_only and not source:
            subprocess.run(
                [
                    "pwsh",
                    "-NoProfile",
                    "-File",
                    Path(__file__).with_name("check_metadata_skills.ps1"),
                    "-Root",
                    root,
                ],
                check=True,
                timeout=180,
            )

    with reader(root) as url:
        if mode == "ui":
            via_ui(url, cases, validate, base / "db", version, test_validation=not source)
        else:
            via_mcp(url, cases, validate, version, test_validation=not source)
    if mode == "mcp":
        if before_import:
            before_import(root)
        if source:
            warnings = standalone.load(
                exe.parent, {"kind": "file", "folder": str(base / "db")}, root, print
            )
            for line in warnings:
                file = Path(re.search(r"Файл - (.+\.html): Возможно неверная ссылка", line)[1])
                assert file.read_bytes() == (source / file.relative_to(root)).read_bytes(), line
                print("Original help warning", file.relative_to(root))
        else:
            run("config", "import", root)
            run("config", "apply", "--force")
    run("config", "export", out)
    verify(root, out, cases)
    if source:
        expected = standalone.identities(root)
        standalone.verify_export(expected, out)
        print(mode, "full configuration UUIDs OK", len(expected), flush=True)
    print(version, mode, len(cases), "objects OK: import + apply + export", flush=True)
    return fingerprints(out, cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default="8.3.27.2214")
    parser.add_argument("--mode", choices=["ui", "mcp", "both"], default="both")
    parser.add_argument("--platform-only", action="store_true")
    parser.add_argument(
        "--source", type=Path, help="Copy an existing Designer dump, run platform checks on the copy"
    )
    parser.add_argument(
        "--all-forms",
        action="store_true",
        help="Exercise every managed form purpose on each applicable owner",
    )
    args = parser.parse_args()
    if not args.platform_only and not args.source:
        validate_skill_matrix()
    if args.all_forms:
        extended_forms()
    if args.source:
        args.source = args.source.resolve(strict=True)
        if not (args.source / "Configuration.xml").is_file() or (APP.parents[3] / ".tools").is_relative_to(
            args.source
        ):
            parser.error("Expected a configuration directory outside the test workspace")
    results = {}
    for mode in ["mcp", "ui"] if args.mode == "both" else [args.mode]:
        with tempfile.TemporaryDirectory(
            prefix="bt-metadata-", dir=APP.parents[3] / ".tools" if args.source else None
        ) as temp:
            results[mode] = exercise(Path(temp), mode, args.version, args.platform_only, args.source)
    if len(results) == 2:
        compare(**results)
