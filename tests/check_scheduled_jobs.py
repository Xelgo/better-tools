"""Browser and optional ibcmd acceptance on disposable scheduled jobs."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from check_forms import descriptor, expect, name, reader, sync_playwright, write
from clean_dump import launch as launch_browser
from app import Conflict, Dump, commit, document, save
from creation import catalog, create
from metadata import xml


def exercise(base, exe):
    def ib(*args):
        result = subprocess.run([exe, "infobase", *args, f"--db-path={base/'db'}", f"--data={base/'data'}"],
                                cwd=base, capture_output=True, timeout=150)
        log = (result.stdout + result.stderr).decode("utf8", "replace")
        if result.returncode or "[ERROR]" in log or "[WARN]" in log:
            raise RuntimeError(log[-2000:])

    root = base / "src"
    job, module, method = name(), name(), name()
    rel = f"ScheduledJobs/{job}.xml"
    resource = f"ScheduledJobs/{job}/Ext/Schedule.xml"
    if exe:
        ib("create")
        ib("config", "export", root)
    else:
        write(root, "Configuration.xml", descriptor("Configuration", name()))
    dump = Dump(root)
    for kind, key in (("CommonModule", module), ("ScheduledJob", job)):
        create(dump, dict(kind=kind, name=key, revision=catalog(dump)["revision"]), Conflict)
    write(root, f"CommonModules/{module}/Ext/Module.bsl",
          f"Процедура Скрытая()\nКонецПроцедуры\nПроцедура {method}() Экспорт\nКонецПроцедуры\n")
    original = (root / rel).read_bytes()
    with reader(root) as url, sync_playwright() as pw:
        browser = launch_browser(pw)
        page = browser.new_page(viewport={"width": 1430, "height": 830}, locale="ru-RU")
        page.set_default_timeout(5500)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        card = page.locator("#objectPage")
        dialog = page.locator("#jobSchedule")
        launch = card.locator('[data-key="Schedule"] button')

        def open_job():
            page.wait_for_selector("#tree .projectRow")
            page.fill("#filter", job)
            page.locator("#tree").get_by_text(job, exact=True).first.click()
            expect(launch).to_be_visible()

        def field(key):
            return card.locator(f'[data-key="{key}"] input')

        def tab(label):
            dialog.get_by_role("tab", name=label).click()

        def enter(key, value):
            dialog.locator(f'[name="{key}"]').fill(str(value))

        page.goto(url)
        open_job()
        launch.click()
        enter("DaysRepeatPeriod", 2)
        page.keyboard.press("Escape")
        assert not page.evaluate("active.dirty")
        assert not (root / resource).exists()
        card.get_by_title("Выбрать метод").click()
        page.locator("#jobMethod select").select_option(label=module)
        expect(page.locator("#jobMethod .jobList button")).to_have_count(1)
        page.locator("#jobMethod").get_by_role("button", name=method, exact=True).click()
        expect(field("MethodName")).to_have_value(f"CommonModule.{module}.{method}")
        field("Description").fill("Обмен & проверка")
        field("Key").fill("Ключ")
        field("Use").check()
        field("Predefined").check()
        field("RestartCountOnFailure").fill("4")
        field("RestartIntervalOnFailure").fill("12")
        page.locator('#palette [data-key="Schedule"] button').click()
        enter("BeginDate", "2026-12-15")
        enter("EndDate", "2026-01-01")
        dialog.get_by_text("ОК", exact=True).click()
        expect(dialog).to_be_visible()
        enter("EndDate", "2028-01-01")
        enter("DaysRepeatPeriod", 2)
        tab("Дневное")
        for key, value in dict(BeginTime="09:30:12", EndTime="20:00:00", CompletionTime="20:05:00",
                               RepeatPeriodInDay=15, RepeatPause=5, CompletionInterval=45).items():
            enter(key, value)
        for time in ("14:00:00", "15:00:00"):
            dialog.get_by_title("Добавить интервал").click()
            enter("BeginTime", time)
        dialog.get_by_title("Удалить интервал").click()
        enter("BeginTime", "14:12:00")
        tab("Недельное")
        dialog.get_by_label("Вт", exact=True).uncheck()
        enter("WeeksPeriod", 2)
        tab("Месячное")
        dialog.get_by_label("Май", exact=True).uncheck()
        enter("DayInMonth", 2)
        dialog.locator('select[name="DayInMonthFrom"]').select_option("-1")
        enter("WeekDayInMonth", 3)
        expect(dialog.locator("output")).to_contain_text("14:12:00")
        page.screenshot(path=".tools/jobs-month.png")
        dialog.get_by_text("ОК", exact=True).click()
        expect(dialog).to_be_hidden()
        page.click("#undoDraft")
        launch.click()
        expect(dialog.locator('[name="BeginDate"]')).to_have_value("")
        page.keyboard.press("Escape")
        page.click("#redoDraft")
        assert original == (root / rel).read_bytes() and not (root / resource).exists()
        page.keyboard.press("ControlOrMeta+s")
        expect(page.locator("#status")).to_contain_text("Сохранено")
        page.reload()
        open_job()
        expect(field("Description")).to_have_value("Обмен & проверка")
        expect(card.get_by_text("Наименование", exact=True)).to_be_visible()
        page.screenshot(path=".tools/jobs-card.png")
        page.emulate_media(color_scheme="dark")
        page.locator("#tree").get_by_text("Расписание", exact=True).first.click()
        tab("Дневное")
        expect(dialog.locator('[name="BeginTime"]')).to_have_value("09:30:12")
        page.screenshot(path=".tools/jobs-day.png")
        dialog.get_by_text("ОК", exact=True).click()
        assert not page.evaluate("active.dirty")
        card.get_by_title("Перейти к обработчику").click()
        page.wait_for_function("active.mode === 'bsl' && editor.getPosition()?.lineNumber === 3")
        open_job()
        card.get_by_title("Выбрать метод").click()
        page.locator("#jobMethod").get_by_text("Создать процедуру…").click()
        expect(page.locator("#moduleEventList option")).to_have_text([module])
        page.click("#wsApply")
        page.wait_for_function("active.mode === 'bsl' && active.dirty")
        assert f"Процедура {job}() Экспорт" in page.evaluate("active.model.getValue()")
        open_job()
        expect(field("MethodName")).to_have_value(f"CommonModule.{module}.{job}")
        page.click("#undoDraft")
        expect(field("MethodName")).to_have_value(f"CommonModule.{module}.{method}")
        page.set_viewport_size({"width": 900, "height": 650})
        launch.click()
        tab("Недельное")
        dialog.get_by_text("Будни", exact=True).click()
        expect(dialog.locator('input[type="checkbox"]:visible:checked')).to_have_count(5)
        dialog.get_by_text("Отмена", exact=True).click()
        assert not page.evaluate("active.dirty")
        launch.click()
        tab("Дневное")
        dialog.get_by_role("button", name="Интервал 1").click()
        expect(dialog.locator('[name="BeginTime"]')).to_have_value("14:12:00")
        enter("BeginTime", "18:05:00")
        dialog.get_by_text("ОК", exact=True).click()
        page.click("#save")
        page.wait_for_function("!active.saving && !active.dirty")
        path = root / resource
        assert b'BeginTime="18:05:00"' in path.read_bytes()
        path.write_bytes(path.read_bytes().replace(b'18:05:00', b'14:12:00'))
        expect(card.locator(".jobLaunch")).to_contain_text("14:12:00")
        assert not errors, errors
        browser.close()

    def verify(folder):
        props = xml(folder / rel)[0].find("Properties")
        assert props.findtext("MethodName") == f"CommonModule.{module}.{method}"
        assert props.findtext("RestartCountOnFailure") == "4" and props.findtext("RestartIntervalOnFailure") == "12"
        assert props.findtext("Key") == "Ключ" and props.findtext("Description") == "Обмен & проверка"
        assert props.findtext("Use") == props.findtext("Predefined") == "true"
        s = xml(folder / resource).find("Schedule")
        assert s.get("BeginDate") == "2026-12-15" and s.get("EndDate") == "2028-01-01"
        assert s.get("DaysRepeatPeriod") == s.get("WeeksPeriod") == "2"
        assert s.get("DayInMonth") == "-2" and s.get("WeekDayInMonth") == "3", s.attrib
        assert s.findtext("WeekDays").split() == "1 3 4 5 6 7".split()
        assert s.findtext("Months").split() == "1 2 3 4 6 7 8 9 10 11 12".split()
        assert s.get("BeginTime") == "09:30:12" and s.get("EndTime") == "20:00:00"
        assert s.get("CompletionTime") == "20:05:00" and s.get("CompletionInterval") == "45"
        assert s.get("RepeatPeriodInDay") == "15" and s.get("RepeatPause") == "5"
        assert [item.get("BeginTime") for item in s.findall("DetailedDailySchedules")] == ["14:12:00"]

    verify(root)
    if exe:
        ib("config", "import", root)
        ib("config", "export", base / "out")
        verify(base / "out")
    path = root / resource
    raw = path.read_bytes()
    model = document(dump, rel, (root / rel).read_bytes())
    body = dict(path=rel, revision=model["revision"], changes={}, schedule=model["schedule"])
    body["schedule"]["value"]["DayInMonth"] = 32
    try:
        save(dump, body)
        raise AssertionError("Invalid day accepted")
    except ValueError:
        assert path.read_bytes() == raw
    body["schedule"]["value"]["DayInMonth"] = 1
    key = next(p["id"] for p in model["nodes"][0]["props"] if p["key"] == "Key")
    body["changes"][key] = name()
    original = (root / rel).read_bytes()

    def interrupt(*args, **kwargs):
        if args[1] == rel:
            raise Conflict("Simulated concurrent descriptor write")
        commit(*args, **kwargs)

    with patch("app.commit", interrupt):
        try:
            save(dump, body)
            raise AssertionError("Expected descriptor conflict")
        except Conflict:
            assert path.read_bytes() == raw and (root / rel).read_bytes() == original
    path.write_bytes(raw + b"\n")
    try:
        save(dump, body)
        raise AssertionError("Stale schedule accepted")
    except Conflict:
        assert path.read_bytes() == raw + b"\n"
    del body["schedule"]
    save(dump, body)
    assert path.read_bytes() == raw + b"\n"
    print("ScheduledJob OK", exe or "browser", flush=True)


if __name__ == "__main__":
    os.environ["ONEC_NO_LSP"] = "1"
    for binary in sys.argv[1:] or [None]:
        with TemporaryDirectory() as temp:
            exercise(Path(temp), binary)
