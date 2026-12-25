"""Rules "stop on error" of a workspace: all exceptions, or messages with one of the chosen fragments.
The page sends them with "configure", with or without a session. A launch gets them in its settings."""

import json
import re

from storage import checked, write_json

MAX_FILTERS = 200
# XML for the debug server cannot hold these characters.
CONTROL = re.compile(r"[\x00-\x1f\x7f\ud800-\udfff\ufffe\uffff]")


def validate(data):
    errors, filters = data.get("errors"), data.get("filters")
    if type(errors) is not bool or not isinstance(filters, list) or len(filters) > MAX_FILTERS:
        raise ValueError(f"Проверьте правила остановки по ошибке. Фильтров может быть до {MAX_FILTERS}.")
    for row in filters:
        if (not isinstance(row, dict) or set(row) != {"text", "enabled"} or type(row["enabled"]) is not bool
                or not isinstance(row["text"], str) or not 0 < len(row["text"].strip()) <= 1000
                or CONTROL.search(row["text"])):
            raise ValueError("Фрагмент сообщения - одна строка до 1000 символов")
    if len({row["text"] for row in filters}) != len(filters):
        raise ValueError("Фрагменты сообщений не должны повторяться")
    return {"errors": errors, "filters": filters}


def load(workspace):
    """The caller holds the writer."""
    try:
        return validate(json.loads(checked(workspace.file.with_name("stop-on-error.json")).read_text("utf-8")))
    except (FileNotFoundError, ValueError, AttributeError, RecursionError):
        return {"errors": False, "filters": []}


def configure(workspace, session, body):
    """The stored rules are those that the debug server has accepted.
    The caller holds neither the writer nor the lock of the session: a launch takes the second one under the first one."""
    rules, file = validate(body["settings"]), workspace.file.with_name("stop-on-error.json")
    with workspace.stop_rules:
        with workspace.writer:
            before = load(workspace)
            write_json(file, rules)
        try:
            # 1C may answer slowly, so the window saves its files meanwhile.
            return session.command(body) if session else {}
        except Exception:
            with workspace.writer:
                write_json(file, before)
            raise


def wire(settings):
    """What 1C receives: whether to stop and the fragments. Without fragments it stops at every exception."""
    texts = [] if settings["errors"] else [row["text"] for row in settings["filters"] if row["enabled"]]
    return settings["errors"] or bool(texts), texts
