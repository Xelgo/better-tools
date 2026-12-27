"""Bound database updates for MCP. Called under Workspace.guard, never wait for the worker here."""

from time import time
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


def status(platform, body):
    job = platform.progress
    process = job.get("process", {})
    now = time()

    def elapsed(item):
        return round(1000 * (item.get("ended", now) - item.get("started", now)))

    result = dict(
        platform.update_ticket,
        state=job["state"],
        message=job["message"],
        durationMs=elapsed(process),
        steps=[
            dict(step, durationMs=elapsed(step)) for step in process.get("steps", [])
        ],
    )
    if job["state"] == "review":
        result.update(page(platform.review, body))
    if job["state"] == "question":
        result.update(reviewToken=job["sessions"]["token"], reason="activeSessions")
    return result


def database_update(ws, body):
    action = body.get("action")
    if action == "start":
        if body.get("confirm") is not True:
            raise ValueError("Подтвердите обновление привязанной базы.")
        project, app = binding(ws.state, body)
        result = ws.change(
            {
                "op": "run",
                "revision": ws.state["revision"],
                "command": "update",
                "verifyReview": True,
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
        return status(platform, body)

    platform = next((p for p in ws.platforms() if p.update_ticket and
                     p.update_ticket["operationId"] == body.get("operationId")), None)
    if not platform or platform.update_ticket["projectName"] != body.get("projectName"):
        raise ValueError("Операция устарела или относится к другому проекту.")
    ticket = platform.update_ticket
    if action == "status":
        return status(platform, body)
    token = body.get("reviewToken")
    decision = body.get("decision")
    if (
        platform.progress["state"] == "question"
        and action == "resolve"
        and decision == "cancel"
    ):
        platform.answer_sessions(token, "cancel")
        return status(platform, body)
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
    return status(platform, body)
