"""Workspace measurements. Read just the first line for the list, inflate rows only on open."""

from language import tr
from datetime import datetime
import json
import math
import re
from threading import Lock
import zlib

from storage import atomic_write, checked

LIMIT = 50
_lock = Lock()  # Late reports, rename and deletion can come from different threads.


def path_for(runtime, uid):
    if not isinstance(uid, str) or not re.fullmatch("[0-9a-f]{32}", uid):
        raise ValueError(tr("Неверный номер замера"))
    return checked(runtime / "measures" / (uid + ".btm"))


def header(stream):
    info = json.loads(stream.readline(65536))
    if (not isinstance(info, dict) or not all(isinstance(info.get(k), str) for k in ("name", "application"))
            or not all(type(info.get(k)) in (float, int) and math.isfinite(info[k])
                       for k in ("date", "duration", "count", "size"))
            or not 0 <= info["date"] <= 8640000000000):
        raise ValueError(tr("Повреждён заголовок замера"))
    return info


def history(runtime):
    items = []
    for path in checked(runtime / "measures").glob("*.btm"):
        try:
            with path_for(runtime, path.stem).open("rb") as stream:
                info = header(stream)
                if stream.tell() + info["size"] == path.stat().st_size:
                    items.append(dict(info, id=path.stem))
        except (OSError, ValueError, OverflowError, RuntimeError):
            continue
    return sorted(items, key=lambda item: item["date"], reverse=True)


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def write(path, info, payload):
    atomic_write(path, encode(dict(info, size=len(payload))) + b"\n" + payload)


def save(runtime, uid, application, date, duration, rows, *, update=False):
    if not rows:
        return
    path = path_for(runtime, uid)
    payload = zlib.compress(encode(dict(rows=rows)), level=1)
    with _lock:
        if update:
            if not path.exists():  # Already deleted while the final event was in transit.
                return
            with path.open("rb") as stream:
                name = header(stream)["name"]
        else:
            # strftime on Windows takes only the letters of the system language.
            name = f"Замер {datetime.fromtimestamp(date):%H:%M:%S}"
        info = dict(name=name, application=application, date=date, duration=duration, count=len(rows))
        write(path, info, payload)
        if not update:
            for old in history(runtime)[LIMIT:]:
                path_for(runtime, old["id"]).unlink(missing_ok=True)


def command(runtime, body):
    with _lock:
        action = body["action"]
        if action == "open":
            with path_for(runtime, body["id"]).open("rb") as stream:
                header(stream)
                try:
                    return zlib.decompress(stream.read())
                except zlib.error as exc:
                    raise ValueError(tr("Не удалось прочитать замер")) from exc
        if action == "rename":
            name = body["name"].strip()
            if not name or len(name) > 120 or not name.isprintable():
                raise ValueError(tr("Введите название длиной до 120 символов"))
            path = path_for(runtime, body["id"])
            with path.open("rb") as stream:
                info, payload = header(stream), stream.read()
            write(path, dict(info, name=name), payload)
        elif action == "delete":
            paths = [path_for(runtime, uid) for uid in body["ids"]]
            for path in paths:
                path.unlink(missing_ok=True)
        elif action != "list":
            raise ValueError(tr("Неизвестная команда замеров"))
        return dict(items=history(runtime))
