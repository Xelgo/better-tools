"""Browser acceptance of module adoption on disposable Designer projects."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from check_metadata_scenarios import expect, reader, sync_playwright, xml
from clean_dump import launch
from check_extension_borrow import describe, descriptor, files
from check_extension_types import fixture

OBJECT = "Catalogs/Задания/Ext/ObjectModule.bsl"
FORM = "Catalogs/Задания/Forms/Карточка/Ext/Form/Module.bsl"
COMMAND = "Catalogs/Задания/Commands/Посчитать/Ext/CommandModule.bsl"
ROOT = "Ext/SessionModule.bsl"
COMMON = "CommonModules/Расчеты/Ext/Module.bsl"
EMPTY = "Catalogs/Задания/Ext/ManagerModule.bsl"


def setup(root):
    fixture(root)
    catalog = root / "Catalogs/Задания.xml"
    command = descriptor("Command", "Посчитать")
    catalog.write_text(catalog.read_text("utf8").replace("</ChildObjects>", command + "</ChildObjects>"), "utf8")
    config = root / "Configuration.xml"
    config.write_text(config.read_text("utf8").replace("<ChildObjects>",
                      "<ChildObjects><CommonModule>Расчеты</CommonModule>"), "utf8")
    describe(root, "CommonModules/Расчеты.xml", descriptor("CommonModule", "Расчеты", "<Server>true</Server>"))
    for path in (OBJECT, FORM, COMMAND, ROOT, COMMON):
        module = root / path
        module.parent.mkdir(parents=True, exist_ok=True)
        module.write_text(
            '// Вне метода\n&НаСервере\nПроцедура ЗаписатьДанные(Знач Данные,\n'
            '    Флаг = Истина) Экспорт\n    Флаг = Ложь;\nКонецПроцедуры\n\n'
            'Функция Сумма(А, Знач Б = "запятая, )") Экспорт\n    Возврат А + Б;\nКонецФункции\n\n'
            'Procedure Notify(Val Data) Export Message(Data); EndProcedure\n',
            "utf-8-sig")


def check(page, base, url):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(8000)
    page.goto(url)
    target = base / "Дополнение"
    dialog = page.locator("#wsDialog")

    def add(label):
        describe(base / label, "Configuration.xml", descriptor("Configuration", label,
                 "<ConfigurationExtensionPurpose>Patch</ConfigurationExtensionPurpose><NamePrefix>Тест_</NamePrefix>"))
        page.click("#addProject")
        page.select_option("#wsKind", "extension")
        page.fill("#wsPath", str(base / label))
        page.select_option("#wsParent", "main")
        page.click("#wsApply")
        expect(dialog).to_be_hidden()

    def invoke(path, line=1, mouse=False):
        page.evaluate("path => openReference(path)", path)
        page.wait_for_function("path => active?.ready && active.path === path && active.model === editor.getModel()", arg=path)
        if mouse:
            # The cursor stays in the function when the procedure is inside a selection.
            if line == 5:
                page.evaluate("editor.setSelection(new monaco.Selection(3, 1, 9, 5))")
            xy = page.evaluate("""lineNumber => {
              const p=editor.getScrolledVisiblePosition({lineNumber,column:3});
              const r=editor.getDomNode().getBoundingClientRect();
              return [r.left+p.left+2,r.top+p.top+p.height/2];
            }""", line)
            page.mouse.click(*xy, button="right")
            page.get_by_text("Добавить в расширение", exact=True).last.click(delay=320)
        else:
            page.evaluate("line => jumpLine(line)", line)
            page.keyboard.press("Alt+Shift+F2")

    def opened(path):
        expect(dialog).to_be_hidden()
        page.wait_for_function("""path => active?.mode === 'bsl' && active.path.endsWith('/'+path)
            && active.ready && selected === active.n && projects.forPath(active.path).label === 'Дополнение'""", arg=path)
        assert (target / path).exists()
        return page.evaluate("editor.getValue()").replace("\r\n", "\n")

    add("Дополнение")
    before = files(target)
    invoke(OBJECT, 5, True)
    expect(page.locator("#wsFields p")).to_have_text("Процедура ЗаписатьДанные")
    expect(page.locator("#wsTitle")).to_have_text("Тип вызова")
    options = page.locator("#wsFields input[name=callType]")
    expect(options).to_have_count(4)
    expect(options.nth(1)).to_be_checked()
    expect(options.nth(0)).to_be_enabled()
    page.click("#wsCancel")
    assert files(target) == before

    invoke(OBJECT, 5)
    page.click("#wsApply")
    text = opened(OBJECT)
    assert '&НаСервере\n&После("ЗаписатьДанные")\nПроцедура Тест_' in text and "Знач Данные" in text, text
    assert "Флаг = Ложь" not in text and page.evaluate("active.dirty")
    page.evaluate("editor.trigger('keyboard','undo',null)")
    assert page.evaluate("editor.getValue()") == ""
    page.evaluate("editor.trigger('keyboard','redo',null)")
    invoke(OBJECT, 5)
    page.click("#wsApply")
    assert opened(OBJECT) == text
    invoke(OBJECT, 9, True)
    expect(options.nth(0)).to_be_disabled()
    expect(options.nth(1)).to_be_disabled()
    expect(options.nth(2)).to_be_checked()
    page.click("#wsApply")
    text = opened(OBJECT)
    assert '&Вместо("Сумма")' in text and "Возврат ПродолжитьВызов(А, Б);" in text and "&После" in text, text
    page.keyboard.press("ControlOrMeta+s")
    page.wait_for_function("!active.dirty && !active.saving")
    assert (target / OBJECT).read_text("utf-8-sig") == text

    invoke(FORM, 8)
    options.nth(3).check()
    page.click("#wsApply")
    text = opened(FORM)
    assert '&ИзменениеИКонтроль("Сумма")' in text and '    Возврат А + Б;\nКонецФункции' in text
    assert "Экспорт" not in text
    assert xml(target / FORM.replace("/Module.bsl", ".xml")).find("BaseForm") is not None
    for path in (EMPTY, COMMAND, ROOT):
        invoke(path, mouse=path == COMMAND)
        assert not opened(path)
    invoke(COMMAND, 12)
    options.nth(2).check()
    page.click("#wsApply")
    assert "ПродолжитьВызов(Data);" in opened(COMMAND)
    invoke(OBJECT, 7)
    assert opened(OBJECT) == (target / OBJECT).read_text("utf-8-sig")
    add("Другое")
    invoke(COMMON, 3)
    expect(page.locator("#wsBorrowTarget option")).to_have_count(2)
    page.select_option("#wsBorrowTarget", label=target.name)
    options.first.check()
    page.click("#wsApply")
    assert '&Перед("ЗаписатьДанные")' in opened(COMMON)
    assert not (base / "Другое" / COMMON).exists()
    assert not errors, errors


if __name__ == "__main__":
    os.environ["ONEC_NO_LSP"] = "1"
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        base = Path(tmp)
        root = base / "Основа"
        setup(root)
        snapshot = files(root)
        with reader(root) as url:
            browser = launch(pw)
            check(browser.new_page(viewport={"width": 1480, "height": 950}), base, url)
            browser.close()
        assert files(root) == snapshot
    print("Module adoption and BSL call wizard OK")
