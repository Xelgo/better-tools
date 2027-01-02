"""Bound database updates for MCP. Called under Workspace.guard, never wait for the worker here."""

from hashlib import sha256
from xml.etree import ElementTree as ET

from base_sessions import active_sessions, designer_busy, hide_passwords, lock_error, reports_sessions
from infobase_sync import database_address
from language import tr
from process_log import timings
from storage import checked, root_key
from workspace_mcp import allowed, settings_db
from uuid import uuid4


def binding(state, body):
    projects = [
        p
        for p in state["projects"]
        if p["kind"] == "configuration"
        and p["label"] == body.get("projectName")
        and body.get("projectId", p["id"]) == p["id"]
    ]
    if len(projects) != 1:
        raise ValueError(
            "Укажите однозначный проект конфигурации из list_projects (projectName и projectId)."
        )
    project = projects[0]
    return project, bound_application(state, project["id"], body)


def bound_application(state, project_id, body):
    apps = [
        a
        for a in state["apps"]
        if a["owner"] == project_id and body.get("applicationId", a["id"]) == a["id"]
    ]
    if not apps:
        raise ValueError("К проекту не привязана такая база. Проверьте list_projects.")
    if len(apps) != 1:
        raise ValueError(
            "Привязано несколько баз. Передайте applicationId из list_projects."
        )
    return apps[0]


OTHER = (' Получить её целиком можно в IDE, в меню базы: "Выгрузить конфигурацию/расширение в XML…" или '
         '"Импортировать конфигурацию/расширение в проект…". Решение update заменит её проектом.')


def page(view, body):
    offset, limit = body.get("offset", 0), body.get("limit", 20)
    if (
        type(offset) is not int
        or offset < 0
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise ValueError("Проверьте границы страницы.")
    count = len(view.rows)
    total = count + len(view.outgoing)
    end = min(total, offset + limit)
    rows = [dict(row) for row in view.rows[offset:end]]
    # Each group travels once, on the page containing its first row.
    groups = {row["group"]: view.groups[row["group"]] for row in rows
              if "group" in row and view.members(row)[0] == row["id"]}
    # BSL summaries normally contain only byte counts. Include bounded previews on the first read.
    budget = 12000
    for row in rows:
        if row["file"].lower().endswith(".bsl") and budget > 0:
            try:
                pair = view.detail(row["id"])
            except ValueError:
                row["previewUnavailable"] = True
                continue
            width = min(2000, budget // 2)
            for side in ("left", "right"):
                row[side] = pair[side][:width]
            row["truncated"] = any(len(text) > width for text in pair.values())
            budget -= 2 * width
    return {
        "reviewToken": view.token,
        "alerts": [view.other["text"] + OTHER, *view.alerts] if view.other else view.alerts,
        "diffs": rows,
        "groups": groups,
        "diffCount": count,
        "outgoing": view.outgoing[max(0, offset - count) : max(0, end - count)],
        "outgoingCount": len(view.outgoing),
        "nextOffset": end if end < total else None,
    }


def precheck(root, paths):
    """Only new or changed descriptors in the main configuration, never borrowed extension stubs."""
    problems = []
    for rel in sorted(paths):
        folder, _, filename = rel.partition("/")
        if (folder not in ("BusinessProcesses", "AccountingRegisters") or "/" in filename
                or not filename.endswith(".xml")):
            continue
        element = ET.fromstring(checked(root / rel).read_bytes())
        if folder == "BusinessProcesses":
            obj = element.find("{*}BusinessProcess")
            if obj is not None and not obj.findtext("{*}Properties/{*}Task", "").strip():
                problems.append(dict(path=rel, property="Task", reason="Не назначена задача бизнес-процесса."))
        else:
            obj = element.find("{*}AccountingRegister")
            if obj is not None and obj.find("{*}ChildObjects/{*}Resource") is None:
                problems.append(dict(path=rel, property="Resource", reason="У регистра бухгалтерии нет ресурсов."))
    return problems


def termination_allowed(ws):
    with settings_db(ws.home) as db:
        return allowed(db, root_key(ws.state["workspacePath"]), "terminateSessions")


def permission_hint():
    return tr('В стартере откройте настройки рабочей области и в разделе инструментов "База данных" включите "Разрешить агентам MCP завершать сеансы при обновлении базы".')


def check_debug_client(ws, base):
    # F7 stops its client before writing. MCP must leave it to its owner.
    debug = ws.platform.debug_session
    if debug and database_address(debug.base) == database_address(base) and (
            debug.can_terminate() or (debug.agent or debug.mcp_owned) and debug.active()):
        raise ValueError(tr("Обновление закроет клиент отладки. Завершите свой запуск через debug_stop или попросите пользователя закрыть клиент в IDE."))


def session_status(ws, job, result):
    data = job.get("sessions", {})
    if job["state"] == "error":
        output = job.get("platformDetails") or job["message"]
        rows = data.get("rows", result["summary"].pop("blockedSessions", None))
        if rows is None:
            if not (lock_error(output) or designer_busy(output) or reports_sessions(output)):
                return
            rows = active_sessions(output)
        result.update(reason="activeSessions", sessions=dict(rows=rows, canTerminate=False),
                      next=tr("Сохраните изменения и закройте клиенты 1С и Конфигуратор этой базы. Повторите update_database."))
        return
    terminate = data["decision"] == "terminate"
    sessions = dict(rows=data["rows"], canTerminate=terminate)
    result.update(reviewToken=data["token"], reason="activeSessions", sessions=sessions)
    if not terminate:
        result["next"] = tr("Сохраните изменения и закройте клиенты 1С этой базы. Вызовите resolve_database_update с decision=retry или cancel.")
        return
    sessions["scope"] = "base" if data["kind"] == "server" else "listed"
    sessions["allowed"] = termination_allowed(ws)
    result["warning"] = tr("Сеансы могут включать отладку другого агента. Несохранённые изменения могут быть потеряны.")
    if sessions["scope"] == "base":
        result["warning"] += " " + tr("1С может отключить и тех, кто подключится к базе после показа списка, включая Конфигуратор.")
    result["next"] = (tr("Вызовите resolve_database_update с decision=terminate или cancel.")
                      if sessions["allowed"] else permission_hint() + " " + tr("Для отмены вызовите resolve_database_update с decision=cancel."))


def status(ws, platform, body):
    job = platform.progress
    process = job.get("process", {})
    result = dict(platform.update_ticket, state=job["state"], message=job["message"],
                  summary=process.get("databaseUpdate", {"stage": "preparing", "moduleCheck": "notRun"}).copy(),
                  **timings(process))
    if job["state"] == "error":
        result["failure"] = dict(stage=result["summary"]["stage"], message=job["message"])
        result["failure"].update(job.get("loadReferences", {}))
        if job.get("platformDetails"):
            result["failure"]["details"] = hide_passwords(job["platformDetails"])
    if job["state"] == "review":
        result.update(page(platform.review, body))
    if job["state"] in ("question", "error"):
        session_status(ws, job, result)
    return result


def replacement_preview(view, ticket, body):
    """A fresh nonce belongs to this exact review, choice and set of module edits."""
    selected = body["selected"]
    previous = getattr(view, "replacement_confirmation", None)
    view.replacement_confirmation = None
    groups, results = view.selection(selected, body.get("moduleResults", []))
    # On first sync there is no baseline. Treat every existing local file as potentially edited.
    # A locked row cannot be selected: counting it would hide the replacement of all the others.
    local = {i for i, row in enumerate(view.rows)
             if row.get("origin") != "База" and view.changes[i].left is not None and not view.changes[i].locked}
    choice = (ticket["operationId"], view.token, body["decision"], frozenset(selected),
              {key: sha256(text.encode()).digest() for key, text in results.items()})
    supplied = body.get("replacementToken")
    if supplied:
        if previous != (choice, supplied):
            raise ValueError("Подтверждение замены устарело. Повторите просмотр с текущим выбором.")
        return None
    if not local or not local.issubset(selected) or view.outgoing:
        return None
    token = uuid4().hex
    view.replacement_confirmation = (choice, token)
    files = [dict(projectId=project, path=rel, source="merged" if (project, rel) in results else "database")
             for project, rel in sorted(groups)]
    return dict(ticket, state="review", reviewToken=view.token, replacementToken=token,
                nothingStarted=True, selectedCount=len(set(selected)), files=files, fileCount=len(files),
                direction="databaseToProject", updateDatabase=body["decision"] == "update",
                remainingRows=len(view.rows) - len(set(selected)),
                message="Выбор заменяет все возможные локальные правки. Проверьте файлы и направление. "
                        "Согласуйте замену с пользователем и повторите решение с replacementToken.")


def database_update(ws, body):
    action = body.get("action")
    if action == "start":
        if body.get("confirm") is not True:
            raise ValueError("Подтвердите обновление привязанной базы.")
        project, app = binding(ws.state, body)
        check_debug_client(ws, app["base"])
        result = ws.change(
            {
                "op": "run",
                "revision": ws.state["revision"],
                "command": "update",
                "verifyReview": True,
                "mcpUpdate": True,
                "id": app["id"],
                "confirm": app["id"],
            }
        )
        platform = next(p for p in ws.platforms() if p.chain_id == result["selectedChain"])
        platform.update_ticket = {
            "operationId": uuid4().hex,
            "projectName": project["label"],
            "projectId": project["id"],
            "applicationId": app["id"],
            "application": app["base"]["name"],
        }
        return status(ws, platform, body)

    platform = next((p for p in ws.platforms() if p.update_ticket and
                     p.update_ticket["operationId"] == body.get("operationId")), None)
    if not platform or platform.update_ticket["projectName"] != body.get("projectName"):
        raise ValueError("Операция устарела или относится к другому проекту.")
    ticket = platform.update_ticket
    if action == "status":
        return status(ws, platform, body)
    token = body.get("reviewToken")
    decision = body.get("decision")
    if platform.progress["state"] == "question" and action == "resolve":
        # Where the window cannot end sessions, the permission would not help: answer_sessions refuses.
        if decision == "terminate" and platform.progress["sessions"]["decision"] == "terminate":
            if not termination_allowed(ws):
                raise ValueError(permission_hint())
            check_debug_client(ws, platform.sync_app["base"])
        platform.answer_sessions(token, decision)
        return status(ws, platform, body)
    if (
        platform.progress["state"] != "review"
        or not token
        or token != platform.progress.get("review")
    ):
        raise ValueError("Сравнение устарело. Проверьте состояние обновления.")
    if action == "difference":
        offset = body.get("offset", 0)
        if type(offset) is not int or offset < 0:
            raise ValueError("Неверное смещение.")
        pair = ws.review(
            {"op": "difference", "token": token, "index": body.get("index")}
        )
        end = offset + 12000
        return {
            "left": pair["left"][offset:end],
            "right": pair["right"][offset:end],
            "nextOffset": end if max(map(len, pair.values())) > end else None,
        }
    if action != "resolve":
        raise ValueError("Неизвестная команда обновления.")
    if decision == "cancel":
        ws.review({"op": "cancelMerge", "token": token})
        return dict(
            ticket,
            state="cancelled",
            message="Сравнение отменено. База и проект не изменены.",
        )
    if (
        decision not in ("project", "update")
        or body.get("confirm") is not True
        or not isinstance(body.get("selected"), list)
    ):
        raise ValueError(
            "Подтвердите решение пользователя и перечислите выбранные изменения."
        )
    preview = replacement_preview(platform.review, ticket, body)
    if preview:
        return preview
    ws.review(
        {
            "op": "merge",
            "token": token,
            "confirm": True,
            "selected": body["selected"],
            "moduleResults": body.get("moduleResults", []),
            "application": ticket["applicationId"],
            "resume": decision == "update",
        }
    )
    platform.update_ticket = dict(ticket, operationId=uuid4().hex)
    return status(ws, platform, body)
