"""Verify native 1C diagnostics only on newly created file bases and mock cluster answers."""

import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [".tools", "ZCode/packages/desktop/one-c"]
import base_sessions
import standalone
from creation import catalog, create
from metadata import Dump
from platform1c import Platform, installed
from playwright.sync_api import expect, sync_playwright


def test_cluster(folder):
    key = "11111111-1111-1111-1111-111111111111"
    db = "22222222-2222-2222-2222-222222222222"
    sid = "33333333-3333-3333-3333-333333333333"
    other = "44444444-4444-4444-4444-444444444444"
    base = {"kind": "server", "name": "Demo", "server": "testhost:1541", "ref": "Example"}

    def respond(folder, host, *args, activity=None):
        assert host == "testhost:1545"
        if args[0] == "cluster":
            return f"cluster : {key}\nport : 1541"
        assert "--cluster=" + key in args
        if args[0] == "infobase":
            return f"infobase : {db}\nname : Example"
        assert args[1] == "list" and "--infobase=" + db in args
        return (f"session : {sid}\ninfobase : {db}\nuser-name : Demo\napp-id : Designer\n\n"
                f"session : {other}\ninfobase : {other}\nuser-name : Other")

    with patch.object(base_sessions, "rac", side_effect=respond):
        rows = base_sessions.cluster_sessions(folder, base)
        assert len(rows) == 1 and "Demo" in rows[0] and "Other" not in rows[0], rows
        assert base_sessions.cluster_sessions(folder, base, for_apply=True) is None
        assert base_sessions.server_rows("session : 1\nuser-name : Designer\napp-id : 1CV8C", for_apply=True)


def test_native_result(folder, db):
    base = {"kind": "file", "folder": str(db), "name": "Test", "useStandalone": True}
    platform = Platform()
    warning = "[WARN ] Обновление конфигурации базы данных отменено"
    for code, text in [(0, warning), (1, "Активны сеансы:\nкомпьютер: A, сеанс: 7, приложение: Клиент")]:
        result = subprocess.CompletedProcess([], code, b"", text.encode("utf-8"))
        with patch("reader_processes.run_batch", return_value=result):
            platform.execute(folder, base, [], [("Применение к базе", ["config", "apply", "--force"])])
        job = platform.progress
        step = job["process"]["steps"][-1]
        assert job["state"] == step["state"] == "error" and step["code"] == code, job
        if code:
            assert job["sessions"]["rows"] == [text.splitlines()[1]], job
        else:
            assert warning in job["message"] and "sessions" not in job


def test_decisions(folder, db):
    from unittest.mock import Mock

    offline = {"kind": "file", "folder": str(db), "name": "Test", "useStandalone": True}
    server = {"kind": "server", "name": "Test", "server": "testhost", "ref": "Example"}
    ibcmd = [("Import", ["config", "import", db]), ("Apply", ["config", "apply", "--extension=A", "--force"]),
             ("Next", ["config", "apply", "--extension=B", "--force"])]
    designer = [("Import", ["/LoadConfigFromFiles", str(db), "-Extension", "A"]),
                ("Apply", ["/UpdateDBCfg", "-Extension", "A"]), ("Next", ["/UpdateDBCfg", "-Extension", "B"])]
    locked = "Ошибка исключительной блокировки информационной базы.\nАктивны сеансы:\nсеанс: 7, приложение: Клиент"
    for base, choice, changed in [(offline, "cancel", False), (offline, "retry", False), (server, "close", False),
                                  (server, "terminate", True), (server, "terminate", False)]:
        platform = Platform()
        update = Mock(connection=None, temporary_agent=False, check_only=False)
        update.before.return_value = None
        update.checkpoint.side_effect = ["a", "b" if changed else "a"]
        calls = []
        plan = designer if base is server else ibcmd
        update.prepare.return_value = plan

        diagnostic = locked.rsplit("\n", 1)[0] if choice == "cancel" else locked

        def run(args, calls=calls, diagnostic=diagnostic, **kwargs):
            calls.append(args)
            message = diagnostic if len(calls) == 2 else ""
            if "/Out" in args:
                args[-1].write_text(message, encoding="utf-8")
            return subprocess.CompletedProcess(args, int(bool(message)), b"", message.encode())

        def reject(key, answer, platform=platform):
            try:
                platform.answer_sessions(key, answer)
            except ValueError:
                return
            raise AssertionError("Invalid answer accepted")

        with patch("reader_processes.run_batch", side_effect=run):
            worker = threading.Thread(target=platform.execute, args=(folder, base, [], plan, update), daemon=True)
            worker.start()
            deadline = time.monotonic() + 5
            while platform.progress["state"] != "question":
                assert worker.is_alive() and time.monotonic() < deadline, platform.progress
                time.sleep(.01)
            data = platform.progress["sessions"]
            token = data["token"]
            assert bool(data["rows"]) == (choice != "cancel"), data
            assert data["decision"] == ("terminate" if base is server else "retry"), data
            assert platform.busy() and len(calls) == 2
            reject("bad", choice)
            reject(token, "retry" if base is server else "terminate")
            if choice == "close":
                platform.close()
            else:
                platform.answer_sessions(token, choice)
            reject(token, data["decision"])
            worker.join(5)
            assert not worker.is_alive()
        if base is offline:
            update.checkpoint.assert_not_called()
        if choice in ("cancel", "close") or changed:
            assert platform.progress["state"] == ("error" if changed else "cancelled"), platform.progress
            assert len(calls) == 2 and not update.after.called
        else:
            assert platform.progress["state"] == "done" and update.after.called, platform.progress
            assert len(calls) == 4
            if base is server:
                assert "A" in calls[2] and "B" in calls[3] and "force" in calls[2]
                assert [i for i, call in enumerate(calls) if "-SessionTerminate" in call] == [2]
            else:
                assert "--extension=A" in calls[2] and "--extension=B" in calls[3]
                assert all("--session-terminate=force" not in call for call in calls)


def test_browser(root, folder, version):
    db = root / "db"
    base = {"kind": "file", "name": "Временная ИБ", "folder": str(db), "version": version, "useStandalone": True}
    standalone.run(folder, base, "infobase", "create")
    test_native_result(folder, db)
    test_decisions(folder, db)
    standalone.export(folder, base, root / "src")
    dump = Dump(root / "src")
    create(dump, {"kind": "Catalog", "name": "Применение", "synonym": "Применение",
                  "revision": catalog(dump)["revision"]}, ValueError)
    env = dict(os.environ, ZCODE_DATA_BASE_DIR=str(root / "profile"), ONEC_NO_LSP="1", APPDATA=str(root))
    reader = subprocess.Popen(
        [sys.executable, "-B", "-I", "-X", "utf8", "ZCode/packages/desktop/one-c/app.py", root / "src", "--port", "0"],
        stdout=subprocess.PIPE, text=True, env=env,
    )
    designer = subprocess.Popen(
        [folder / "1cv8.exe", "DESIGNER", "/F", db, "/DisableStartupDialogs", "/DisableStartupMessages"],
        env=env, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    client = None
    try:
        deadline = time.monotonic() + 20
        while not (db / "1Cv8.1CL").exists():
            assert time.monotonic() < deadline and designer.poll() is None
            time.sleep(0.2)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1220, "height": 760})
            page.set_default_timeout(20000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            url = reader.stdout.readline().strip()
            api = url + "api/workspace"
            revision = page.request.get(api).json()["revision"]

            def post(**body):
                return page.request.post(api, headers={"Origin": url.rstrip("/"), "X-1C-Editor": "1"},
                                         data=dict(revision=revision, **body))

            bound = post(op="bind", owner="main", base=base)
            assert bound.ok, bound.text()
            revision = bound.json()["revision"]
            page.goto(url)
            page.locator("#wsApps button").first.click(button="right")
            page.get_by_role("menuitem", name="Обновить", exact=True).click()
            expect(page.locator("#processState")).to_have_text("Ошибка")
            page.click("#toggleProcesses")
            page.click("#processTitle")
            expect(page.locator("#processError")).to_contain_text("Не удалось открыть базу на конфигурирование")
            expect(page.locator("#processSessions")).to_be_hidden()
            expect(page.locator(".processCode")).to_be_in_viewport()
            job = page.request.get(url + "api/progress").json()
            assert job["state"] == "error" and "блокировки" in job["message"], job
            assert job["process"]["steps"][-1]["code"] != 0
            assert "sessions" not in job and designer.poll() is None
            page.locator('[data-panel="wsPanel"]').click()
            page.locator("#wsApps button").first.click(button="right")
            page.get_by_role("menuitem", name="Открыть свойства…").click()
            page.uncheck("#wsUseStandalone")
            page.click("#wsApply")
            expect(page.locator("#wsDialog")).to_be_hidden()
            revision = page.request.get(api).json()["revision"]
            page.locator("#wsApps button").first.click(button="right")
            page.get_by_role("menuitem", name="Обновить", exact=True).click()
            expect(page.locator("#processSteps")).to_contain_text("1cv8 DESIGNER")
            expect(page.locator("#processError")).to_contain_text("Не удалось открыть базу на конфигурирование")
            expect(page.locator("#processSessions")).to_be_hidden()
            expect(page.locator(".processCode")).to_have_text("1")
            assert designer.poll() is None
            # Feed a native agent response into the platform chain, without any OS information.
            jobs = page.request.get(url + "api/progress").json()["chains"]
            job = next(item for item in jobs if not item.get("cache"))
            report = ("Ошибка исключительной блокировки информационной базы.\r\nАктивны сеансы:\r\n"
                      "компьютер: A, сеанс: 1, начат: 12:30, приложение: Тонкий клиент\r\n"
                      "компьютер: B, сеанс: 2, начат: 12:35, приложение: <Клиент>\r\n1 Отмена\r\n2 Повторить")
            job["sessions"] = {"name": base["name"], "rows": base_sessions.active_sessions(report)}
            job["message"] = report
            page.evaluate("job => projects.progress(job)", job)
            expect(page.locator(".sessionRows li")).to_have_count(2)
            expect(page.locator("#wsDialog .sessionRows")).to_contain_text("<Клиент>")
            expect(page.locator("#wsApply")).to_have_text("Готово")
            page.click("#wsApply")
            if not page.locator("#processDetails").is_visible():
                page.click("#processTitle")
            page.click("#processSessions")
            expect(page.locator(".sessionRows li")).to_have_count(2)
            page.click("#wsCancel")
            # Cluster UI without sending a command to a real server.
            answers = []

            def answer(route):
                answers.append(route.request.post_data_json)
                route.fulfill(json={"state": "cancelled", "message": "Отменено"})

            page.route(api, answer)
            prompt = page.locator("#sessionQuestion")
            job["state"] = "question"
            job["sessions"].update(token="cluster", decision="terminate", action="Применение A", kind="server")
            for key in ("Escape", "click"):
                page.evaluate("job => projects.progress(job)", job)
                expect(prompt).to_be_visible()
                expect(page.locator("#sessionApply")).to_have_text("Завершить сеансы и обновить")
                expect(page.locator("#sessionCancel")).to_be_focused()
                expect(prompt).to_contain_text("Несохранённые")
                if key == "Escape":
                    page.keyboard.press(key)
                else:
                    page.click("#sessionCancel")
                expect(prompt).to_be_hidden()
                expect(page.locator("#processState")).to_have_text("Отменено")
            assert [item["decision"] for item in answers] == ["cancel", "cancel"], answers
            job["sessions"].update(token="file", kind="file", decision="retry", rows=[])
            page.evaluate("job => projects.progress(job)", job)
            expect(prompt).to_contain_text("В базе работают пользователи")
            expect(prompt).not_to_contain_text("Активных сеансов — 0")
            expect(page.locator("#sessionClients")).to_be_hidden()
            page.click("#sessionCancel")
            expect(prompt).to_be_hidden()
            page.unroute(api, answer)
            designer.terminate()
            designer.wait(10)
            client = subprocess.Popen(
                [folder / "1cv8c.exe", "ENTERPRISE", "/F", db, "/DisableStartupDialogs", "/DisableStartupMessages"],
                env=env, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            page.locator('[data-panel="wsPanel"]').click()
            page.locator("#wsApps button").first.click(button="right")
            page.get_by_role("menuitem", name="Обновить", exact=True).click()
            expect(prompt).to_be_visible(timeout=80000)
            expect(page.locator("#processState")).to_have_text("Ожидает решения")
            expect(page.locator("#processError")).to_be_hidden()
            expect(page.locator("#sessionApply")).to_have_text("Повторить")
            expect(prompt).to_contain_text("В базе работают пользователи")
            expect(prompt).not_to_contain_text("Завершить сеансы")
            expect(prompt).to_contain_text("Тонкий клиент")
            blocked = page.request.get(url + "api/progress").json()
            assert any(s.get("code") == 1 and s["state"] == "question" for s in blocked["process"]["steps"])
            token = blocked["sessions"]["token"]
            assert not post(op="sessionDecision", token=token, decision="terminate").ok
            page.reload()
            expect(prompt).to_be_visible()
            expect(page.locator("#sessionCancel")).to_be_focused()
            prompt.get_by_role("button", name="Повторить", exact=True).click()
            expect(prompt).to_be_hidden()
            expect(prompt).to_be_visible(timeout=80000)
            again = page.request.get(url + "api/progress").json()
            steps = again["process"]["steps"]
            assert len(steps) == len(blocked["process"]["steps"]) + 1, steps
            assert steps[-1]["command"] == "1cv8 DESIGNER /UpdateDBCfg", steps
            assert not post(op="sessionDecision", token=token, decision="retry").ok
            assert client.poll() is None
            client.terminate()
            client.wait(10)
            prompt.get_by_role("button", name="Повторить", exact=True).click()
            expect(page.locator("#processState")).to_have_text("Готово", timeout=80000)
            final = page.request.get(url + "api/progress").json()
            commands = [s.get("command", "") for s in final["process"]["steps"]]
            assert sum("/LoadConfigFromFiles" in cmd for cmd in commands) == 1, commands
            assert all("SessionTerminate" not in cmd for cmd in commands), commands
            assert sum("/UpdateDBCfg" in cmd for cmd in commands) == 3, commands
            assert final["process"]["done"] == final["process"]["total"]
            assert not errors, errors
            browser.close()
    finally:
        for proc in (reader, designer, client):
            if proc is None:
                continue
            if proc.poll() is None:
                proc.terminate()
            proc.wait(10)


if __name__ == "__main__":
    version = sys.argv[1] if len(sys.argv) > 1 else "8.5.1.1529"
    folder = installed()[version]
    test_cluster(folder)
    with tempfile.TemporaryDirectory() as temp:
        test_browser(Path(temp), folder, version)
    print("Native session diagnostics OK")
