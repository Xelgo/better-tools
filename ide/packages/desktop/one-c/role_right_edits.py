"""Validate a batch of explicit MCP flags before passing it to the IDE rights patcher."""

from collections import defaultdict

from language import tr
from metadata import object_path, xml
from rights import DEPS, TYPES, fields


def change(entry, index):
    if isinstance(entry, dict):
        if set(entry) == {"objectFqn", "right", "value"} and type(entry["value"]) is bool:
            return entry["objectFqn"], entry["right"], entry["value"]
        if set(entry) == {"objectFqn", "right", "op"} and entry["op"] == "unset":
            return entry["objectFqn"], entry["right"], None
    raise ValueError(tr('В changes[{index}] укажите objectFqn, right и либо value (true или false), либо op "unset".',
                        {"index": index}))


def validate_objects(model, keys):
    owners = defaultdict(list)
    for key in keys:
        owner = ".".join(key.split(".", 2)[:2])
        owners[owner].append(key)
    objects = set(model.objects)
    for owner, targets in owners.items():
        if owner not in objects:
            raise ValueError(f"Объект не зарегистрирован в выбранном проекте: {owner}")
        kind, name = owner.split(".", 1)
        children = [key for key in targets if key != owner]
        available = set()
        if kind != "Configuration":
            rel = object_path(kind, name)
            path = model.dump.path(rel)
            if path != model.dump.root / rel or not path.is_file():
                raise ValueError(f"В проекте нет описания объекта {owner}")
            desc = xml(path)[0]
            if desc.tag != kind or desc.findtext("Properties/Name") != name:
                raise ValueError(f"Неверное описание объекта {owner}")
            if children:
                available.update(fields(model.dump, rel))
        for key in children:
            if key not in available:
                raise ValueError(tr("Неизвестный объект или право — {addr}", {"addr": key}))


def patch(model, operations):
    if not model.registered:
        raise ValueError("Роль не зарегистрирована в выбранном проекте")
    if not isinstance(operations, list) or not 1 <= len(operations) <= 256:
        raise ValueError("Укажите от 1 до 256 изменений прав")

    by_object = defaultdict(dict)
    for index, entry in enumerate(operations):
        key, right, value = change(entry, index)
        parts = key.split(".") if isinstance(key, str) else []
        if len(parts) < 2 or len(parts) % 2:
            raise ValueError(f"changes[{index}]: " + tr("Неверный адрес права"))
        if not isinstance(right, str) or right not in TYPES.get(parts[-2], ()):
            raise ValueError(f"Неизвестное право {right} для {key}")
        if right in by_object[key]:
            raise ValueError(f"Повторное изменение права {key}/{right}")
        by_object[key][right] = value

    validate_objects(model, by_object)
    changes = {}
    for key, proposed in by_object.items():
        current = model.assigned.get(key, {})
        changed = {right: value for right, value in proposed.items() if current.get(right) is not value}
        updated = current | changed
        child = key.count(".") > 1
        for right, bases in DEPS.items():
            if updated.get(right):
                for base in bases:
                    if child and updated.get(base) is None:
                        continue
                    if (right in changed or base in changed) and not updated.get(base):
                        raise ValueError(f"Для {key} право {right} требует {base}. Укажите оба изменения в одном запросе.")
        changes.update((f"{key}/{right}", value) for right, value in changed.items())

    return model.patch(changes) if changes else model.document()
