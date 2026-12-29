"""Direct CF/CFE export of an application. Admission runs under Workspace.guard."""

import os
from pathlib import Path
import re
import shutil
import tempfile

from database_update import bound_application
from process_log import timings
from language import tr
from platform1c import command_connection, extension_name, text
from sources import configuration_descriptor
from storage import checked, project_data, project_identity, replace_file, temporary_directory


def selection(state, body):
    projects = [p for p in state["projects"] if p["label"] == body.get("projectName")
                and body.get("projectId", p["id"]) == p["id"]]
    if len(projects) != 1:
        raise ValueError("Укажите однозначный проект из list_projects (projectName и projectId).")
    project = projects[0]
    if project["kind"] not in ("configuration", "extension"):
        raise ValueError("CF и CFE доступны для конфигураций и связанных расширений.")
    owner = project if project["kind"] == "configuration" else next(
        (p for p in state["projects"] if p["kind"] == "configuration" and p["id"] == project["owner"]), None
    )
    if owner is None:
        raise ValueError("Свяжите расширение с основной конфигурацией и выберите её приложение из list_projects.")
    app = bound_application(state, owner["id"], body)
    if not re.fullmatch(r"[a-f0-9]{32}", app["id"]):
        raise ValueError("Неверный идентификатор приложения в рабочей области.")
    return project, app


def extension_for(project, source):
    if project["kind"] == "configuration":
        return ""
    if not configuration_descriptor(source)[1]:
        raise ValueError("В выбранном проекте нужен дескриптор расширения.")
    return extension_name(source)


def dump_status(platform, ticket):
    job = ticket["outcome"] if "outcome" in ticket else platform.progress
    state = job["state"]
    result = dict(ticket["identity"], state=state, message=job["message"], **timings(job.get("process", {})))
    if state == "done":
        result["path"] = str(ticket["target"])
    if state == "cancelled":
        result["message"] = "Выгрузка остановлена. Предыдущий файл сохранён, если он существовал."
    return result


def dump_to_file(platform, folder, base, extension, activity, publish):
    """Take the file out of the base next to the working data, then hand a complete one over."""
    format_name = "cfe" if extension else "cf"
    with temporary_directory(prefix="bt-dump-cfg-", ignore_cleanup_errors=True) as staging:
        output = checked(Path(staging) / ("Configuration." + format_name))
        report = platform.dump_configuration(folder, base, output, extension, activity)
        if not checked(output).is_file() or not output.stat().st_size:
            raise ValueError(tr("Платформа не вернула непустой файл {format}.", {"format": format_name.upper()}))
        activity.done += 1
        publish(output, activity)
    return report


def beside(output, target, control):
    """The output on the disk of the target. A copy of a large file must not hold the workspace and can be stopped."""
    if output.stat().st_dev == target.parent.stat().st_dev:
        return output
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
        stage = Path(out.name)
    try:
        with output.open("rb") as data, stage.open("wb") as out:
            while chunk := data.read(1 << 20):
                control.check()
                out.write(chunk)
        shutil.copymode(output, stage)
    except BaseException:
        stage.unlink(missing_ok=True)
        raise
    return stage


def proposed_file(ws, app, extension):
    """The working bin and the name of the project, the owner's bin for an extension without a project."""
    projects = ws.state["projects"]
    owner = next((p for p in projects if p["id"] == app.get("owner")), None)
    if owner is None:
        return None
    project, name = owner, extension or owner["label"]
    for item in projects if extension else ():
        if item["kind"] == "extension" and item["owner"] == owner["id"]:
            try:
                same = extension_name(Path(item["path"])).casefold() == extension.casefold()
            except (OSError, ValueError, SyntaxError):
                continue
            if same:
                project, name = item, item["label"]
                break
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "Configuration"
    return project_data(Path(project["path"]), ws) / "bin" / f"{name}.{'cfe' if extension else 'cf'}"


def dump_file(ws, app, body):
    """Propose a file for the window, or check the chosen one: only the working bin is made by the program."""
    extension = body.get("extension") or ""
    if not isinstance(extension, str) or extension and not re.fullmatch(r"[^\W\d]\w*", extension):
        raise ValueError(tr("Укажите имя расширения в базе"))
    proposed = proposed_file(ws, app, extension)
    if "path" not in body:
        return dict(path=str(proposed or ""))
    path = Path(text(body["path"]))
    if not path.is_absolute():
        raise ValueError(tr("Укажите полный путь"))
    if path.suffix.lower() != (".cfe" if extension else ".cf"):
        raise ValueError(tr("Для расширения нужен файл .cfe, для конфигурации - .cf"))
    if path.exists() and not path.is_file():
        raise ValueError(tr("Место для файла выгрузки занято."))
    if not path.parent.is_dir() and (proposed is None or path.parent != proposed.parent):
        raise ValueError(tr("Папка не найдена. Выберите существующую."))
    return dict(path=str(path), exists=path.exists())


def save_configuration(ws, app, body):
    """Save the configuration or an extension of the base into the file chosen in the window."""
    target = Path(dump_file(ws, app, dict(body, path=body.get("path")))["path"])
    replace = body.get("replace") is True

    def check():
        if target.exists() and not replace:
            raise ValueError(tr("Файл уже существует. Подтвердите замену или укажите другой путь."))

    check()
    platform = ws.platform
    base = command_connection(app["base"], body)
    folder = platform.platform_folder(base)
    ws.release_connection(app["base"])
    report = []

    def publish(output, activity):
        activity.step(tr("Сохранение файла {path}", {"path": target}))
        with ws.guard:
            check()
            target.parent.mkdir(parents=True, exist_ok=True)
        stage = beside(output, target, activity.control)
        try:
            with ws.guard:
                check()
                activity.control.commit()
                os.replace(stage, target)
        finally:
            stage.unlink(missing_ok=True)

    def export(activity):
        report.extend(dump_to_file(platform, folder, base, body.get("extension") or "", activity, publish) or [])

    def completed(result):
        if result["state"] == "done":
            result["message"] = "\n".join([tr("{name} · Файл сохранён · {path}", {"name": base["name"], "path": target}), *report])
        elif result["state"] == "cancelled":
            result["message"] = tr("{name} · Выгрузка остановлена. Прежний файл не изменился.", {"name": base["name"]})

    platform.start_transfer(base["name"], 2, export, files_only=True, on_result=completed, connection=(folder, base))
    return ws.progress(platform)


def database_dump(ws, body):
    action = body.get("action")
    platform = ws.platform
    if action == "status":
        ticket = ws.dump_ticket
        if not ticket or ticket["identity"]["operationId"] != body.get("operationId"):
            raise ValueError("Операция выгрузки не найдена или устарела.")
        return dump_status(platform, ticket)
    if action != "start":
        raise ValueError("Неизвестное действие выгрузки.")
    if ws.busy():
        raise ValueError("Дождитесь завершения команды платформы.")
    if any(worker.review for worker in ws.platforms()):
        raise ValueError("Сначала завершите открытые сравнения.")

    project, app = selection(ws.state, body)
    source = checked(Path(project["path"]))
    if not source.is_dir():
        raise ValueError("Папка выбранного проекта недоступна.")
    identity = project_identity(source)
    extension = extension_for(project, source)
    format_name = "cfe" if extension else "cf"
    target = checked(project_data(source, ws) / "bin" / f"{app['id']}.{format_name}")
    if target.exists() and not target.is_file():
        raise ValueError("Место для файла выгрузки занято.")
    revision = ws.state["revision"]
    base = command_connection(app["base"], {"command": "cf"})
    folder = platform.platform_folder(base)
    ws.release_connection(base)
    ticket = dict(target=target, identity=dict(projectId=project["id"], applicationId=app["id"], format=format_name))

    def export(activity):
        def publish(output, activity):
            activity.step("Публикация файла в bin проекта")
            with ws.guard:
                if (platform.closed or ws.state["revision"] != revision or project_identity(source) != identity
                        or extension_for(project, source) != extension):
                    raise ValueError("Рабочая область или проект изменились. Повторите выгрузку.")
                checked(target).parent.mkdir(parents=True, exist_ok=True)
                activity.control.commit()
                replace_file(output, target)

        dump_to_file(platform, folder, base, extension, activity, publish)

    def completed(result):
        ticket["outcome"] = result

    title = f"Выгрузка {format_name.upper()} · {project['label']} · {base['name']}"
    platform.start_transfer(title, 2, export, files_only=True, on_result=completed)
    ticket["identity"]["operationId"] = platform.chain_id
    ws.dump_ticket = ticket
    return dump_status(platform, ticket)
