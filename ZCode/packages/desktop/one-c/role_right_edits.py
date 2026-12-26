"""Validate a batch of explicit MCP flags before passing it to the IDE rights patcher."""

from collections import defaultdict

from metadata import object_path, xml
from rights import DEPS, TYPES


def patch(model, operations):
    if not model.registered:
        raise ValueError("Роль не зарегистрирована в выбранном проекте")
    if not isinstance(operations, list) or not 1 <= len(operations) <= 256:
        raise ValueError("Укажите от 1 до 256 изменений прав")

    objects = set(model.objects)
    by_object = defaultdict(dict)
    for entry in operations:
        if not isinstance(entry, dict) or set(entry) != {"objectFqn", "right", "value"}:
            raise ValueError("Укажите objectFqn, right и value для каждого права")
        key, right, value = entry["objectFqn"], entry["right"], entry["value"]
        if not isinstance(key, str) or key not in objects:
            raise ValueError(f"Объект не зарегистрирован в выбранном проекте: {key}")
        kind = key.split(".", 1)[0]
        if not isinstance(right, str) or right not in TYPES.get(kind, ()):
            raise ValueError(f"Неизвестное право {right} для {key}")
        if type(value) is not bool:
            raise ValueError(f"Укажите true или false для {key}/{right}")
        if right in by_object[key]:
            raise ValueError(f"Повторное изменение права {key}/{right}")
        by_object[key][right] = value

    changes = {}
    for key, proposed in by_object.items():
        kind, name = key.split(".", 1)
        if kind != "Configuration":
            rel = object_path(kind, name)
            path = model.dump.path(rel)
            if path != model.dump.root / rel or not path.is_file():
                raise ValueError(f"В проекте нет описания объекта {key}")
            desc = xml(path)[0]
            if desc.tag != kind or desc.findtext("Properties/Name") != name:
                raise ValueError(f"Неверное описание объекта {key}")
        current = model.assigned.get(key, {})
        changed = {right: value for right, value in proposed.items() if current.get(right) is not value}
        updated = current | changed
        for right, bases in DEPS.items():
            if updated.get(right):
                for base in bases:
                    if (right in changed or base in changed) and not updated.get(base):
                        raise ValueError(f"Для {key} право {right} требует {base}. Укажите оба изменения в одном запросе.")
        changes.update((f"{key}/{right}", value) for right, value in changed.items())

    return model.patch(changes) if changes else model.document()
