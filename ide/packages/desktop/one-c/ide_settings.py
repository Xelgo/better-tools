"""Validated workspace preferences and launch overrides for the local IDE."""

from copy import deepcopy
from html import escape
import json
import os
import re

import language
from language import tr
from platform_paths import available, program
from storage import checked, root_key, write_json


FORM_LOOKS = ("auto", "taxi", "light", "dark")
DEBUG_TARGETS = {"thin": "ManagedClient", "managed": "Client", "ordinary": "Client", "attach": None}
DEBUG_TYPES = ["ManagedClient", "ServerEmulation", "Server"]
CLIENTS = tuple(DEBUG_TARGETS)
AUTH = ("application", "prompt", "named")
EDITOR_COLORS = {"background", "text", "strings", "variables", "functions", "keywords", "comments", "numbers", "debugLine"}
SHORTCUT = re.compile(r"(?:Ctrl\+)?(?:Alt\+)?(?:Shift\+)?(?:Meta\+)?(?:F(?:[1-9]|1\d|2[0-4])|[A-Z0-9]"
                      r"|Insert|Delete|Enter|ArrowUp|ArrowDown|Minus|Equal|NumpadSubtract|NumpadAdd)"
                      r"|(?:Ctrl\+)?Alt\+(?:Shift\+)?Arrow(?:Left|Right)")


def validate_profile(profile):
    if not isinstance(profile, dict) or set(profile) != {
        "name", "client", "auth", "user", "parameter", "url", "alias"
    }:
        raise ValueError(tr("Проверьте поля конфигурации отладки"))
    for key, value in profile.items():
        if not isinstance(value, str) or len(value) > (1024 if key == "parameter" else 160) or (
            value and (not value.isprintable() or '"' in value)
        ):
            raise ValueError(tr("Проверьте длину полей, кавычки и переносы строк в конфигурации отладки"))
    if not profile["name"].strip() or profile["client"] not in CLIENTS or profile["auth"] not in AUTH:
        raise ValueError(tr("Проверьте название, клиент и способ входа"))
    if profile["auth"] == "named" and not profile["user"].strip():
        raise ValueError(tr("Укажите имя пользователя 1С"))
    if profile["client"] == "attach" and not profile["url"]:
        raise ValueError(tr("Укажите сервер отладки для подключения без запуска"))
    if profile["url"] and not re.fullmatch(r"https?://[\w.-]+:\d{1,5}", profile["url"]):
        raise ValueError(tr("Пример адреса сервера отладки — http://localhost:1550"))
    for key in ("user", "parameter", "alias"):
        if profile[key].lstrip().startswith(("/", "-")):
            raise ValueError(tr("Значение поля не должно быть ключом командной строки"))
    return profile


def validate_editor(data):
    if not isinstance(data, dict) or set(data) - {"fontFamily", "fontSize", "colors"}:
        raise ValueError(tr("Проверьте формат настроек редактора"))
    family = data.get("fontFamily", "Consolas")
    if not isinstance(family, str) or not family.strip() or not re.fullmatch(r"[\w .-]{1,80}", family):
        raise ValueError(tr("Проверьте имя шрифта редактора"))
    size = data.get("fontSize", 15)
    if type(size) is not int or not 10 <= size <= 36:
        raise ValueError(tr("Укажите размер шрифта от 10 до 36 пикселей"))
    colors = data.get("colors", {})
    if not isinstance(colors, dict) or set(colors) - {"light", "dark"}:
        raise ValueError(tr("Проверьте темы цветов редактора"))
    for palette in colors.values():
        if not isinstance(palette, dict) or set(palette) - EDITOR_COLORS or any(
            not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color) for color in palette.values()
        ):
            raise ValueError(tr("Проверьте цвета редактора"))


def valid_autosave(seconds):
    return type(seconds) is int and 0 <= seconds <= 3600


def validate(data):
    optional = {"autosave", "density", "lastLaunched", "minimap", "editor"}
    if not isinstance(data, dict) or set(data) - optional != {"bindings", "profiles", "selected"}:
        raise ValueError(tr("Проверьте формат настроек IDE"))
    if data.get("density", "compact") not in ("compact", "medium", "large"):
        raise ValueError(tr("Выберите плотность интерфейса"))
    if type(data.get("minimap", False)) is not bool:
        raise ValueError(tr("Проверьте настройку карты кода"))
    if not valid_autosave(data.get("autosave", 0)):
        raise ValueError(tr("Укажите автосохранение от 0 до 3600 секунд"))
    if "editor" in data:
        validate_editor(data["editor"])
    bindings, profiles, selected = data["bindings"], data["profiles"], data["selected"]
    if not isinstance(bindings, dict) or len(bindings) > 128:
        raise ValueError(tr("Проверьте список команд"))
    assigned = {}
    for command, key in bindings.items():
        if not re.fullmatch(r"[a-zA-Z]\w{0,63}", command) or not isinstance(key, str):
            raise ValueError(tr("Проверьте команду и сочетание клавиш"))
        if key:
            tree = command.startswith("tree")
            editor = command in ("point", "watch", "definition", "fold", "unfold", "foldAll", "unfoldAll",
                                 "formatBlock", "togglePipe")
            scope = "tree" if tree else "editor" if editor else "global"
            scopes = assigned.setdefault(key, set())
            named = key.split("+")[-1] in ("Insert", "Delete", "Enter", "ArrowUp", "ArrowDown")
            if (not SHORTCUT.fullmatch(key) or (named and not tree)
                    or not re.search(r"F\d+$|Ctrl\+|Alt\+|Meta\+|Insert$|Delete$", key)
                    or scope in scopes or "global" in scopes or (scope == "global" and scopes)):
                raise ValueError(tr("Проверьте сочетания клавиш и повторы"))
            scopes.add(scope)
    if not isinstance(profiles, list) or len(profiles) > 64 or type(selected) is not int or not (
        0 <= selected < max(1, len(profiles))
    ):
        raise ValueError(tr("Выберите конфигурацию отладки из списка (до 64)"))
    if "lastLaunched" in data:
        last = data["lastLaunched"]
        if type(last) is not int or not 0 <= last < len(profiles):
            raise ValueError(tr("Проверьте последний профиль отладки"))
    names = {validate_profile(p)["name"].strip().casefold() for p in profiles}
    if len(names) != len(profiles):
        raise ValueError(tr("Названия конфигураций отладки должны различаться"))
    return data


def load(workspace):
    try:
        data = json.loads(checked(workspace.file.with_name("ide-settings.json")).read_text("utf8"))
        if isinstance(data, dict):
            data.pop("theme", None)  # Builds between 1.0.20 and the next release kept the theme here.
        data = validate(data)
    except FileNotFoundError:
        data = {"bindings": {}, "profiles": [], "selected": 0}
    if stored(workspace, "initGit") is True:
        data["initGit"] = True
    lines = stored(workspace, "debugLine")
    if lines and valid_colors(lines) and "off" not in lines:
        colors = data.setdefault("editor", {}).setdefault("colors", {})
        for theme, color in lines.items():
            colors.setdefault(theme, {})["debugLine"] = color
    seconds = stored(workspace, "autosave")
    return dict(data, autosave=seconds) if seconds and valid_autosave(seconds) else data


def stored(workspace, name):
    """The value of a small file with one setting. A damaged file, also a too deeply nested one, means no value."""
    try:
        return json.loads(checked(workspace.file.with_name(name + ".json")).read_text("utf8"))[name]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def import_mode(workspace, body):
    """Keep export and post-import choices independent, keyed by the base in this workspace."""
    keys = {"useStandalone": "", "fastExport": "fast:", "workStandalone": "work:", "keepConnection": "keep:"}
    if any(name in body and type(body[name]) is not bool for name in keys):
        raise ValueError(tr("Проверьте формат настроек IDE"))
    if "folder" in body:
        folder = body["folder"]
        if (not isinstance(folder, str) or not os.path.isabs(folder) or "\0" in folder
                or "server" in body or "ref" in body):
            raise ValueError(tr("Проверьте формат настроек IDE"))
        key = root_key(os.path.normpath(folder))
        default = True
    else:
        server, ref = body.get("server"), body.get("ref")
        if not all(isinstance(v, str) and v.strip() and "\0" not in v for v in (server, ref)):
            raise ValueError(tr("Проверьте формат настроек IDE"))
        key = root_key(f"server\0{server.strip().casefold()}\0{ref.strip().casefold()}")
        default = body.get("directRead") is True
    modes = stored(workspace, "importModes")
    if not isinstance(modes, dict):
        modes = {}
    # Keep the original boolean entries readable by earlier versions.
    changes = {prefix + key: body[name] for name, prefix in keys.items() if name in body}
    if changes:
        modes.update(changes)
        write_json(workspace.file.with_name("importModes.json"), {"importModes": modes})
    result = {name: modes[prefix + key] for name, prefix in keys.items() if type(modes.get(prefix + key)) is bool}
    result.setdefault("useStandalone", default)
    return result


def stored_toolbar(workspace):
    sets = stored(workspace, "toolbar")
    return sets if valid_toolbar(sets) else {}


def stored_server_calls(workspace):
    calls = stored(workspace, "serverCalls")
    return calls if valid_colors(calls) else {}


def valid_colors(calls):
    """Optional colors by theme. The key "off" turns the highlight off."""
    return isinstance(calls, dict) and not set(calls) - {"off", "light", "dark"} and all(
        value is True if key == "off" else isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value)
        for key, value in calls.items())


def preference(workspace):
    value = stored(workspace, "language")
    return value if value in ("ru", "en") else "system"


def request_language(workspace, preferred):
    return language.resolve(preference(workspace), preferred)


def save_language(workspace, value, preferred):
    if value not in ("ru", "en", "system"):
        raise ValueError(tr("Выберите язык интерфейса"))
    write_json(workspace.file.with_name("language.json"), {"language": value})
    return {"language": value, "lang": language.resolve(value, preferred)}


def page(workspace, html, preferred=""):
    """Put the chosen theme and buttons into the page itself: a request for them would come after the first paint."""
    choice = preference(workspace)
    attributes = f'data-language="{choice}" '
    debug = dict(types=DEBUG_TYPES, targets=DEBUG_TARGETS)
    attributes += f'data-debug-defaults="{escape(json.dumps(debug))}" '
    if language.resolve(choice, preferred) == "en":
        html = language.english(html)
    if platform := getattr(workspace, "platform", None):
        import fast_ibcmd

        fast = [v for v in platform.versions if fast_ibcmd.supported_family(v)]
        attributes += f'data-fast-builds="{escape(" ".join(fast))}" '
        attributes += f'data-fast-families="{escape(", ".join(fast_ibcmd.PROVEN_FAMILIES))}" '
        builds = [v for v, folder in platform.versions.items() if available(folder / program("ibcmd"))]
        attributes += f'data-ibcmd-versions="{escape(" ".join(builds))}" '
    theme, toolbar = stored(workspace, "theme"), stored_toolbar(workspace)
    if theme in ("light", "dark"):
        attributes += f'data-theme="{theme}" '
    look = stored(workspace, "formLook")
    if look in FORM_LOOKS:
        attributes += f'data-form-look="{look}" '
    if toolbar:
        attributes += f'data-toolbar="{escape(json.dumps(toolbar))}" '
    calls = stored_server_calls(workspace)
    if calls:
        attributes += f'data-server-calls="{escape(json.dumps(calls))}" '
    colors = stored(workspace, "gitColors")
    if colors and valid_colors(colors):
        attributes += f'data-git-colors="{escape(json.dumps(colors))}" '
    return html.replace(b"<html ", f"<html {attributes}".encode(), 1)


def valid_toolbar(sets):
    """The changed sets of buttons by perspective. Names from a newer version are kept, so only their form is checked."""
    def name(value):
        return isinstance(value, str) and re.fullmatch(r"[a-zA-Z]\w{0,63}", value)

    return isinstance(sets, dict) and len(sets) <= 16 and all(
        name(perspective) and isinstance(items, list) and len(items) <= 128 and
        all(item == "|" or name(item) for item in items) for perspective, items in sets.items())


def save(workspace, data):
    if not isinstance(data, dict):
        raise ValueError(tr("Проверьте формат настроек IDE"))
    settings = deepcopy(data)
    init_git = settings.pop("initGit", False)
    if type(init_git) is not bool:
        raise ValueError(tr("Проверьте настройку Git"))
    validate(settings)
    # Older IDEs reject the entire settings file, including launch profiles, on an unknown editor color.
    colors = settings.get("editor", {}).get("colors", {})
    lines = {theme: palette.pop("debugLine") for theme, palette in colors.items() if "debugLine" in palette}
    seconds = settings.pop("autosave", 0)
    write_json(workspace.file.with_name("ide-settings.json"), settings)
    if lines != (stored(workspace, "debugLine") or {}):
        write_json(workspace.file.with_name("debugLine.json"), {"debugLine": lines})
    if init_git != (stored(workspace, "initGit") is True):
        write_json(workspace.file.with_name("initGit.json"), {"initGit": init_git})
    if seconds != (stored(workspace, "autosave") or 0):
        # A file of its own for the same reason as the theme.
        write_json(workspace.file.with_name("autosave.json"), {"autosave": seconds})
    return data


def save_theme(workspace, theme):
    if theme not in ("system", "light", "dark"):
        raise ValueError(tr("Проверьте тему IDE"))
    # Not in ide-settings.json: IDE 1.0.20 and older refuse the whole file, with the debug profiles, for an unknown key.
    write_json(workspace.file.with_name("theme.json"), {"theme": theme})
    return {"theme": theme}


def save_form_look(workspace, look):
    if look not in FORM_LOOKS:
        raise ValueError(tr("Выберите вид формы"))
    # Как и тему IDE, вид формы храним отдельно для совместимости со старыми версиями.
    data = {"formLook": look}
    write_json(workspace.file.with_name("formLook.json"), data)
    return data


def save_server_calls(workspace, calls):
    if not valid_colors(calls):
        raise ValueError(tr("Проверьте цвет вызовов сервера"))
    # A file of its own for the same reason as the theme.
    write_json(workspace.file.with_name("serverCalls.json"), {"serverCalls": calls})
    return {"serverCalls": calls}


def save_git_colors(workspace, colors):
    if not valid_colors(colors):
        raise ValueError(tr("Проверьте цвет изменений Git"))
    data = {"gitColors": colors}
    write_json(workspace.file.with_name("gitColors.json"), data)
    return data


def save_toolbar(workspace, sets, replace=False):
    """Change only the given perspectives, None returns the default buttons. The import replaces all the sets."""
    if isinstance(sets, dict) and not replace:
        sets = {name: items for name, items in {**stored_toolbar(workspace), **sets}.items() if items is not None}
    if not valid_toolbar(sets):
        raise ValueError(tr("Проверьте кнопки панели"))
    # A file of its own for the same reason as the theme.
    write_json(workspace.file.with_name("toolbar.json"), {"toolbar": sets})
    return {"toolbar": sets}


def remember_launch(workspace, profile):
    """Keep the last successful profile independent of the settings editor's selection."""
    settings = load(workspace)
    if profile not in settings["profiles"]:
        return None
    index = settings["profiles"].index(profile)
    if settings.get("lastLaunched") != index:
        save(workspace, dict(settings, lastLaunched=index))
    return index
