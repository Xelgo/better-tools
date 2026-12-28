"""Portable module preferences. Only the reader resolves scopes to files."""
import json
import tomllib
from pathlib import Path

from git_connection import project_folder
from language import tr
from module_rules import CODES
from storage import checked, local_dir, prepare_private_dir, write_json

# Code, Russian and English titles and activation from 0.4.10 rules export --format json.
RULES = json.loads(Path(__file__).with_name("bsl_rules.json").read_bytes())
ANALYZER_CODES = frozenset(RULES)
RULES.update({
    "AwaitOutsideAsync": ["Ждать вне асинхронного метода", "Await outside an async method", True],
    "QueryParameterNotSet": ["Параметр запроса не установлен", "Unset query parameter", True],
    "BuiltinMethodConflict": ["Конфликт с методом платформы", "Platform method conflict", True],
})
DEFAULTS = dict(
    formatting=dict(mode="indent", lineLength=120, tabSize=4, minBlank=0, maxBlank=1,
                    spaceAfterComma=True, spaceEmpty=True, indentMethod=True, spaces=False,
                    binary="indent", calls="indent", parameters="indent", relaxed=True,
                    keywords="mixed", parentheses="keep", semicolon=True, flatDirectives=True),
    validation=dict(selected=0, profiles=[dict(name="Default", rules={})]),
)
WRAPPING = ("indent", "align", "none")
OPTIONS = dict(mode=("indent", "custom", "off"), keywords=("lower", "upper", "mixed"),
               parentheses=("keep", "always", "never"), binary=WRAPPING, calls=WRAPPING, parameters=WRAPPING)
LIMITS = dict(lineLength=(20, 500), tabSize=(1, 16), minBlank=(0, 10), maxBlank=(0, 10))
HEADER = dict(format="better-tools-bsl", version=1)
FILENAME = "bsl-settings.json"
MAX_SIZE = 65536


def valid(data):
    if (not isinstance(data, dict) or data.keys() - (HEADER.keys() | DEFAULTS.keys())
            or type(data.get("version")) is not int or any(data.get(k) != v for k, v in HEADER.items())):
        return False
    if "formatting" in data:
        fmt = data["formatting"]
        if not isinstance(fmt, dict) or fmt.keys() != DEFAULTS["formatting"].keys():
            return False
        for key, value in fmt.items():
            if key in OPTIONS:
                if value not in OPTIONS[key]:
                    return False
            elif key in LIMITS:
                lo, hi = LIMITS[key]
                if type(value) is not int or not lo <= value <= hi:
                    return False
            elif type(value) is not bool:
                return False
        if fmt["minBlank"] > fmt["maxBlank"]:
            return False
    if "validation" in data:
        value = data["validation"]
        if not isinstance(value, dict) or value.keys() != {"selected", "profiles"}:
            return False
        profiles, index = value["profiles"], value["selected"]
        if not isinstance(profiles, list) or type(index) is not int or not 0 <= index < len(profiles) <= 32:
            return False
        names = set()
        for row in profiles:
            if not isinstance(row, dict) or row.keys() != {"name", "rules"}:
                return False
            name, rules = row["name"], row["rules"]
            if (not isinstance(name, str) or not name.strip() or len(name) > 64
                    or name.strip().casefold() in names or not name.isprintable()):
                return False
            names.add(name.strip().casefold())
            if not isinstance(rules, dict) or any(k not in RULES or type(v) is not bool for k, v in rules.items()):
                return False
    return len(json.dumps(data, ensure_ascii=False, indent=2).encode()) <= MAX_SIZE


def location(workspace, project=None):
    if project is None:
        return checked(workspace.home / FILENAME)
    folder = project_folder(project)
    # Several external objects can have their descriptors in the same directory.
    name = Path(project["path"]).stem + "." + FILENAME if project["kind"] == "external" else FILENAME
    return checked(local_dir(folder) / name)


def read(workspace, project=None, *, strict=False):
    try:
        path = location(workspace, project)
        if path.stat().st_size <= MAX_SIZE:
            data = json.loads(path.read_bytes())
            if valid(data):
                return data
        raise ValueError()
    except FileNotFoundError:
        pass
    except (ValueError, OSError, RecursionError) as exc:
        if strict:
            raise ValueError(tr("Не удалось прочитать настройки модулей BSL.")) from exc
    return HEADER.copy()


def overrides(settings):
    config = settings.get("validation", DEFAULTS["validation"])
    return config["profiles"][config["selected"]]["rules"]


def disabled(settings):
    rules = overrides(settings)
    return rules.keys() == RULES.keys() and not any(rules.values())


def activation(project):
    """Known nonstandard defaults, before applying the selected profile."""
    from bsl_service import SETTINGS, UNRESOLVED_NAME
    if not project:
        return {"UnresolvedName": UNRESOLVED_NAME}
    folder = project_folder(project)
    if project["kind"] == "external":
        folder /= Path(project["path"]).stem
    try:
        for name in SETTINGS:
            file = checked(folder / name)
            if not file.is_file():
                continue
            if file.stat().st_size > 1024 * 1024:
                return {}
            text = file.read_text("utf-8-sig")
            data = tomllib.loads(text) if name.endswith(".toml") else json.loads(text)
            values = data.get("diagnostics", {}).get("parameters", {})
            return {k: v is not False for k, v in values.items() if k in ANALYZER_CODES}
    except (AttributeError, OSError, ValueError, RecursionError):
        return {}
    return {"UnresolvedName": UNRESOLVED_NAME} if project["kind"] == "configuration" or project.get("owner") else {}


def command(workspace, body):
    if body.get("op") == "validate":
        data = body.get("data")
        if not valid(data) or not DEFAULTS.keys() <= data.keys():
            raise ValueError(tr("Неверный файл настроек модулей BSL."))
        return data
    with workspace.guard:
        projects = {p["id"]: p for p in workspace.state["projects"] if p["kind"] != "externalFolder"}
        scopes = {"": None, **projects}
        if body.get("revision") != workspace.state["revision"]:
            raise ValueError(tr("Список проектов изменился. Откройте настройки заново."))
        if body.get("op") == "read":
            return dict(defaults=DEFAULTS, limits=LIMITS, rules=RULES, local=CODES,
                        activation={k: activation(p) for k, p in scopes.items()},
                        scopes={k: read(workspace, p, strict=True) for k, p in scopes.items()})
        changes = body.get("changes")
        if (body.get("op") != "save" or not isinstance(changes, dict) or not changes.keys() <= scopes.keys()
                or not all(valid(data) for data in changes.values())):
            raise ValueError(tr("Проверьте параметры форматирования и названия профилей BSL."))
        targets = {}
        for key in changes:
            project = scopes[key]
            if project and not project_folder(project).is_dir():
                raise ValueError(tr("Недоступна папка модулей"))
            targets[key] = location(workspace, project)
        for key, path in targets.items():
            if key:
                prepare_private_dir(path.parent)
            write_json(path, changes[key])
        base = DEFAULTS | read(workspace)
        result = {}
        for key, project in projects.items():
            current = base | read(workspace, project)
            dump = workspace.dumps.get(key)
            server = workspace.languages.get(dump)
            rules = overrides(current)
            recheck = server is not None and server.rules != rules
            restart = recheck and not server.update_local_rules(rules)
            if restart:
                workspace.languages.pop(dump).close()
            result[key] = dict(formatting=current["formatting"], restart=restart, recheck=recheck,
                               disabled=disabled(current))
        return result
