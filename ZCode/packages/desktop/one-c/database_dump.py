"""Direct CF/CFE export of a registered application. Admission runs under Workspace.guard."""

from pathlib import Path
import re

from database_update import bound_application
from platform1c import command_connection, extension_name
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
    result = dict(ticket["identity"], state=state, message=job["message"], steps=job.get("process", {}).get("steps", []))
    if state == "done":
        result["path"] = str(ticket["target"])
    if state == "cancelled":
        result["message"] = "Выгрузка остановлена. Предыдущий файл сохранён, если он существовал."
    return result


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
        with temporary_directory(prefix="bt-dump-cfg-", ignore_cleanup_errors=True) as staging:
            output = checked(Path(staging) / ("Configuration." + format_name))
            platform.dump_configuration(folder, base, output, extension, activity)
            if not checked(output).is_file() or not output.stat().st_size:
                raise ValueError(f"Платформа не вернула непустой файл {format_name.upper()}.")
            activity.done += 1
            activity.step("Публикация файла в bin проекта")
            with ws.guard:
                if (platform.closed or ws.state["revision"] != revision or project_identity(source) != identity
                        or extension_for(project, source) != extension):
                    raise ValueError("Рабочая область или проект изменились. Повторите выгрузку.")
                checked(target).parent.mkdir(parents=True, exist_ok=True)
                activity.control.commit()
                replace_file(output, target)

    def completed(result):
        ticket["outcome"] = result

    title = f"Выгрузка {format_name.upper()} · {project['label']} · {base['name']}"
    platform.start_transfer(title, 2, export, files_only=True, on_result=completed)
    ticket["identity"]["operationId"] = platform.chain_id
    ws.dump_ticket = ticket
    return dump_status(platform, ticket)
