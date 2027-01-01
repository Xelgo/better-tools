"""Portable module preferences. Only the reader resolves scopes to files."""
from hashlib import file_digest, sha256
from uuid import uuid4
import json
import os
import tomllib
from pathlib import Path

from git_connection import project_folder
from language import tr
from module_rules import CODES
from storage import checked, copy_exclusive, exclusive_lock, local_dir, prepare_private_dir, workspace_scope, write_json

# Code, Russian and English titles and activation from 0.4.11 rules export --format json.
RULES = json.loads(Path(__file__).with_name("bsl_rules.json").read_bytes())
ANALYZER_CODES = frozenset(RULES)
# Each field carries the analyzer default, RU/EN labels and optional integer minimum.
PARAMETERS = json.loads(Path(__file__).with_name("bsl_parameters.json").read_bytes())

RULES.update({
    "AwaitOutsideAsync": ["Ждать вне асинхронного метода", "Await outside an async method", True],
    "QueryParameterNotSet": ["Параметр запроса не установлен", "Unset query parameter", True],
    "FormDataObjectMethod": ["Вызов метода объекта у данных формы", "Object method called on form data", True],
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


def valid_parameter(code, key, value):
    spec = PARAMETERS.get(code, {}).get(key)
    if not spec or type(value) is not type(spec[0]):
        return False
    if type(value) is int:
        return (spec[3] if len(spec) > 3 else 0) <= value <= 2147483647
    if isinstance(value, list):
        return all(isinstance(item, str) and item.strip() and item.isprintable() for item in value)
    return type(value) is bool or (not value or value.isprintable())


def valid_profile(row):
    if not isinstance(row, dict) or row.keys() - {"name", "rules", "parameters", "severity"}:
        return False
    rules, params, levels = row.get("rules"), row.get("parameters", {}), row.get("severity", {})
    return ("name" in row and isinstance(rules, dict)
            and all(k in RULES and type(v) is bool for k, v in rules.items())
            and isinstance(levels, dict)
            and all(k in RULES and type(v) is int and 1 <= v <= 4 for k, v in levels.items())
            and isinstance(params, dict)
            and all(code in PARAMETERS and isinstance(values, dict)
                    and all(valid_parameter(code, k, v) for k, v in values.items())
                    for code, values in params.items()))


def valid(data, *, compatible=False, unknown=None):
    def trim(values, known):
        for key in values.keys() - known:
            if unknown is not None:
                unknown.add(key)
            del values[key]

    if compatible and isinstance(data, dict):
        # Read older partial profiles and ignore fields this version cannot apply.
        trim(data, HEADER.keys() | DEFAULTS.keys())
        fmt = data.get("formatting")
        if isinstance(fmt, dict):
            trim(fmt, DEFAULTS["formatting"].keys())
            data["formatting"] = {k: fmt.get(k, v) for k, v in DEFAULTS["formatting"].items()}
        config = data.get("validation")
        if isinstance(config, dict):
            trim(config, DEFAULTS["validation"].keys())
            data["validation"] = {k: config.get(k, v) for k, v in DEFAULTS["validation"].items()}
            profiles = config.get("profiles")
            for row in profiles if isinstance(profiles, list) else []:
                if not isinstance(row, dict):
                    return False
                trim(row, {"name", "rules", "parameters", "severity"})
                row.setdefault("rules", {})
                for key in ("rules", "severity", "parameters"):
                    values = row.get(key)
                    if isinstance(values, dict):
                        trim(values, (PARAMETERS if key == "parameters" else RULES).keys())
                        if key == "parameters":
                            for code, fields in values.items():
                                if isinstance(fields, dict):
                                    trim(fields, PARAMETERS[code].keys())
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
            if not valid_profile(row):
                return False
            name = row["name"]
            if (not isinstance(name, str) or not name.strip() or len(name) > 64
                    or name.strip().casefold() in names or not name.isprintable()):
                return False
            names.add(name.strip().casefold())
    return len(json.dumps(data, ensure_ascii=False, indent=2).encode()) <= MAX_SIZE


def location(workspace, project=None):
    if project is None:
        return checked(workspace.home / FILENAME)
    folder = project_folder(project)
    # Several external objects can have their descriptors in the same directory.
    name = Path(project["path"]).stem + "." + FILENAME if project["kind"] == "external" else FILENAME
    return checked(local_dir(folder) / name)


def read(workspace, project=None, *, stamps=None, errors=None, unknown=None):
    key = project["id"] if project else ""
    path = FILENAME
    try:
        path = location(workspace, project)
        with path.open("rb") as stream:
            raw = stream.read(MAX_SIZE + 1)
            if stamps is not None:
                if len(raw) > MAX_SIZE:
                    stream.seek(0)
                    stamps[key] = file_digest(stream, "sha256").hexdigest()
                else:
                    stamps[key] = sha256(raw).hexdigest()
        if len(raw) <= MAX_SIZE:
            data = json.loads(raw)
            if valid(data, compatible=True, unknown=unknown):
                return data
        raise ValueError()
    except FileNotFoundError:
        if stamps is not None:
            stamps[key] = "-"
    except (ValueError, OSError, RecursionError):
        if errors is not None:
            errors[key] = str(path)
    return HEADER.copy()


def profile(settings):
    config = settings.get("validation", DEFAULTS["validation"])
    return config["profiles"][config["selected"]]


def overrides(settings, project=None):
    selected = profile(settings)
    rules = selected["rules"].copy()
    native = activation(project) if project and selected.get("parameters") else {}
    for code, values in selected.get("parameters", {}).items():
        if code not in rules and native.get(code) is False:
            rules[code] = False
        if values and rules.get(code) is not False:
            rules[code] = values.copy()
    return rules


def disabled(settings):
    rules = overrides(settings)
    return rules.keys() == RULES.keys() and not any(rules.values())


VERSIONS = {"targetPlatformVersion": "target_platform_version", "minPlatformVersion": "min_platform_version",
            "compatibilityMode": "compatibility_mode"}


def toml_options(data, parameters):
    # JSON 允许未知字段，TOML 的部分表会拒绝整个项目。只传目录中可验证的规则和版本。
    versions, ignored = {}, []
    for key, value in data.items():
        name = VERSIONS.get(key, key)
        if value is None:
            continue
        if name in VERSIONS.values() and isinstance(value, str) and value.isprintable():
            versions[name] = value
        elif isinstance(value, dict):
            ignored.extend(f"{key}.{k}" for k, v in value.items()
                           if v is not None and (key, k) != ("diagnostics", "parameters"))
        else:
            ignored.append(key)
    rules = native_parameters(parameters)
    for code, value in parameters.items():
        path = f"diagnostics.parameters.{code}"
        if code in ANALYZER_CODES and type(value) is bool:
            rules[code] = value
        elif code in rules:
            ignored.extend(f"{path}.{k}" for k in value.keys() - rules[code].keys() if value[k] is not None)
        elif value is not None:
            ignored.append(path)
    return versions, rules, ignored


def repository_root(path):
    return next((p for p in (path, *path.parents) if (p / ".git").exists()), None)


def json_options(file, configuration, excluded, skipped, temp):
    from bsl_service import same_volume

    def table(value, field):
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ValueError(tr("Поле {field} должно содержать объект JSON.", {"field": field}))
        return value

    try:
        data = table(json.loads(checked(file).read_text("utf-8-sig")), "$")
        diagnostics = data["diagnostics"] = table(data.get("diagnostics"), "diagnostics")
        parameters = diagnostics["parameters"] = table(diagnostics.get("parameters"), "diagnostics.parameters")
    except (OSError, ValueError, RecursionError) as error:
        message = tr("Не удалось прочитать настройки BSL из файла {path}. {error}",
                     {"path": str(file), "error": str(error)})
        return None, {}, {}, dict(jsonSettingsError=message)

    # The IDE itself starts the analyzer in this folder. Only another root is lost.
    source = data.get("configurationRoot")
    if isinstance(source, str) and Path(os.path.normpath(file.parent / source)) == file.parent:
        del data["configurationRoot"]
    versions, rules, ignored = toml_options(data, parameters)
    if configuration and not excluded and (
            ignored or not same_volume(file.parent, temp) or not any(path.exists() for path in skipped)):
        # 0.4.10 要求基线在临时根内，Git 也从该目录查找仓库。
        ignored = []
        if diagnostics.get("baseline") is not None:
            ignored.append("diagnostics.baseline")
        analysis = data.get("analysis")
        if isinstance(analysis, dict):
            if analysis.get("diffBase"):
                repo = repository_root(file.parent)
                if repo is None or repo != repository_root(temp):
                    ignored.append("analysis.diffBase")
            if analysis.get("ignoredAuthors"):
                ignored.append("analysis.ignoredAuthors")
        if data.pop("configuration", None) is not None:
            ignored.append("configuration")
        rules = parameters
    else:
        data = None
    return data, versions, rules, dict(ignoredJsonFields=sorted(ignored)) if ignored else {}


def native_rules(project, *, warnings=None, settings=None, temp=None):
    """Known nonstandard defaults, before applying the selected profile."""
    from bsl_service import SETTINGS, UNRESOLVED_NAME, analysis_paths
    if not project:
        return {"UnresolvedName": UNRESOLVED_NAME}
    folder = project_folder(project)
    if project["kind"] == "external":
        folder /= Path(project["path"]).stem
    try:
        for name in SETTINGS:
            file = folder / name
            if not file.is_file():
                continue
            if warnings is not None and name.endswith(".json"):
                configuration = project["kind"] == "configuration"
                rules = overrides(settings).keys() & ANALYZER_CODES
                paths = analysis_paths(folder, configuration, project.get("owner"), rules, temp)
                if paths:
                    _, _, values, notices = json_options(file, configuration, *paths[:2], temp)
                    for field, notice in notices.items():
                        warnings[field][project["id"]] = notice
                    return {k: v for k, v in values.items() if k in ANALYZER_CODES}
            if checked(file).stat().st_size > 1024 * 1024:
                return {}
            text = file.read_text("utf-8-sig")
            data = tomllib.loads(text) if name.endswith(".toml") else json.loads(text)
            values = data.get("diagnostics", {}).get("parameters", {})
            return {k: v for k, v in values.items() if k in ANALYZER_CODES}
    except (AttributeError, OSError, ValueError, RecursionError):
        return {}
    return {"UnresolvedName": UNRESOLVED_NAME} if project["kind"] == "configuration" or project.get("owner") else {}


def activation(project):
    return {k: v is not False for k, v in native_rules(project).items()}


def native_parameters(rules):
    return {code: {k: v for k, v in values.items() if valid_parameter(code, k, v)}
            for code, values in rules.items() if code in PARAMETERS and isinstance(values, dict)}


def command(workspace, body):
    if body.get("op") == "validate":
        data = body.get("data")
        if not valid(data, compatible=True) or not DEFAULTS.keys() <= data.keys():
            raise ValueError(tr("Неверный файл настроек модулей BSL."))
        return data
    with workspace.guard:
        projects = {p["id"]: p for p in workspace.state["projects"] if p["kind"] != "externalFolder"}
        scopes = {"": None, **projects}
        if body.get("revision") != workspace.state["revision"]:
            raise ValueError(tr("Список проектов изменился. Откройте настройки заново."))
        if body.get("op") == "read":
            stamps, errors = {}, {}
            saved = {k: read(workspace, p, stamps=stamps, errors=errors) for k, p in scopes.items()}
            warnings = dict(ignoredJsonFields={}, jsonSettingsError={})
            with workspace_scope(workspace):
                native = {k: native_rules(p, warnings=warnings, settings=saved[""] | saved[k], temp=workspace.runtime)
                          for k, p in scopes.items()}
            return dict(stamps=stamps, errors=errors, defaults=DEFAULTS, limits=LIMITS, rules=RULES, local=CODES, parameters=PARAMETERS,
                        **warnings, native={k: native_parameters(values) for k, values in native.items()},
                        activation={k: {c: v is not False for c, v in values.items()} for k, values in native.items()},
                        scopes=saved)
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
        expected = body.get("stamps")
        # Project and IDE preferences may be shared by different workspaces.
        with exclusive_lock(workspace.home / "bsl-settings.lock", tr("Другое окно сохраняет настройки BSL.")):
            actual, errors = {}, {}
            for key, path in targets.items():
                unknown = set()
                read(workspace, scopes[key], stamps=actual, errors=errors, unknown=unknown)
                if unknown and key not in errors:
                    raise ValueError(tr("В файле {path} есть неизвестные параметры BSL. Сохраните его в более новой версии IDE.", {"path": str(path)}))
                if (not isinstance(expected, dict) or key not in actual or expected.get(key) != actual[key]
                        or (key in errors and key not in body.get("reset", []))):
                    raise ValueError(tr("Проверьте файл {path} и откройте настройки заново.", {"path": str(path)}))
            # 在写入第一份设置前检查所有目标。权限仍可能在检查后改变。
            for key, path in targets.items():
                if key:
                    prepare_private_dir(path.parent)
                if not os.access(path.parent, os.W_OK) or (os.name == "nt" and path.exists() and not os.access(path, os.W_OK)):
                    raise ValueError(tr("Нет прав на запись настроек BSL в файл {path}.", {"path": str(path)}))
            backups = []
            for key in errors:
                target = checked(workspace.runtime / "bsl-settings" / uuid4().hex / FILENAME)
                target.parent.mkdir(parents=True)
                copy_exclusive(targets[key], target)
                with target.open("rb") as stream:
                    if file_digest(stream, "sha256").hexdigest() != actual[key]:
                        raise ValueError(tr("Проверьте файл {path} и откройте настройки заново.", {"path": str(targets[key])}))
                backups.append(str(target))
            result = dict(stamps=actual, backups=backups, saved=[])
            for key, path in targets.items():
                try:
                    write_json(path, changes[key])
                except (OSError, ValueError) as error:
                    result["saveError"] = tr("Не удалось сохранить настройки BSL в файл {path}. {error}",
                                             {"path": str(path), "error": str(error)})
                    break
                actual[key] = sha256(json.dumps(changes[key], ensure_ascii=False, indent=2).encode()).hexdigest()
                result["saved"].append(key)
        base = DEFAULTS | read(workspace)
        for key, project in projects.items():
            current = base | read(workspace, project)
            dump = workspace.dumps.get(key)
            server = workspace.languages.get(dump)
            rules = overrides(current, project)
            severity = profile(current).get("severity", {})
            recheck = server is not None and (server.rules != rules or server.severity != severity)
            restart = recheck and not server.update_local_rules(rules, severity)
            if restart:
                workspace.languages.pop(dump).close()
            result[key] = dict(formatting=current["formatting"], restart=restart, recheck=recheck,
                               disabled=disabled(current))
        return result
