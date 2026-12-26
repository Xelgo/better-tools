"""Probe the actual Git push destination. Creation always requires a second confirmation."""

from language import tr
import json
import os
import re
import subprocess
from urllib.parse import urlsplit

from platform_paths import executable
from storage import process_env, temp_parent


def github_api(endpoint, payload=None):
    try:
        cli = executable("gh")
    except ValueError:
        raise ValueError(tr("Для создания на GitHub установите GitHub CLI и выполните gh auth login.")) from None
    args = [cli, "api", "--hostname", "github.com", endpoint]
    if payload is not None:
        args += ["--method", "POST", "--input", "-"]
    try:
        result = subprocess.run(args, cwd=temp_parent(), timeout=30, capture_output=True,
                                input=json.dumps(payload).encode() if payload is not None else b"",
                                env=process_env(dict(os.environ, GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1")),
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(tr("Нет ответа GitHub CLI. Проверьте соединение и состояние проекта на GitHub.")) from None
    if result.returncode:
        if payload is None and b"(HTTP 404)" in result.stderr:
            return None
        if b"(HTTP 422)" in result.stderr:
            raise ValueError(tr("GitHub отклонил создание. Проверьте имя проекта и не занято ли оно."))
        raise ValueError(tr("Ошибка GitHub API. Проверьте сеть, права и вход через gh auth status на github.com."))
    try:
        response = json.loads(result.stdout)
        if isinstance(response, dict):
            return response
    except ValueError:
        pass
    raise ValueError(tr("Не удалось проверить ответ GitHub. Обновите состояние репозитория."))


def github_offer(path):
    if not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", path) or path.split("/")[1] in (".", ".."):
        raise ValueError(tr("Проверьте путь GitHub. Укажите владельца и имя репозитория."))
    if github_api("repos/" + path) is not None:
        raise ValueError(tr("Проект существует на GitHub. Проверьте доступ Git к нему и используемый ключ SSH."))
    user = (github_api("user") or {}).get("login")
    owner = path.split("/")[0]
    if not user:
        raise ValueError(tr("Войдите в GitHub CLI через gh auth login."))
    if user.lower() != owner.lower() and not github_api("orgs/" + owner):
        raise ValueError(tr("Нельзя создать проект в чужом личном аккаунте. Проверьте владельца и вход в GitHub CLI."))
    return dict(method="github", repository=path, account=user)


def create_github(offer, visibility):
    if visibility not in ("private", "public"):
        raise ValueError(tr("Выберите видимость проекта на GitHub."))
    owner, name = offer["repository"].split("/")
    endpoint = "user/repos" if owner.lower() == offer["account"].lower() else "orgs/" + owner + "/repos"
    private = visibility == "private"
    result = github_api(endpoint, dict(name=name, private=private, auto_init=False))
    if (result.get("full_name", "").lower() != offer["repository"].lower()
            or result.get("private") is not private):
        raise ValueError(tr("Проверьте имя и видимость созданного проекта на GitHub. Отправка остановлена."))


def network_target(address):
    if re.match(r"^(?:https?|ssh)://", address, re.I):
        url = urlsplit(address)
        if url.hostname and url.path:
            return url.netloc.rsplit("@", 1)[-1], url.path.lstrip("/")
    match = re.fullmatch(r"(?:[^/@:\s]+@)?([^/\\:\s]{2,}):([^/\\].*)", address)
    if match:
        return match.groups()
    return None


def creation_offer(git, address):
    target = network_target(address)
    if not target:
        return None
    host, path = target
    try:
        # Empty repositories also return success without --exit-code.
        git("ls-remote", "--", address, "HEAD")
        return None
    except ValueError as exc:
        error = str(exc).lower()
        if "could not resolve" in error or "name or service not known" in error:
            raise ValueError(tr("DNS не нашёл сервер Git. Проверьте адрес, подключение к сети и VPN.")) from None
        if any(fragment in error for fragment in ("authentication failed", "permission denied", "access denied",
                                                  "error: 401", "error: 403", "host key verification failed")):
            raise ValueError(tr("Нет доступа к серверу. Проверьте права, учётные данные и ключ SSH.")) from None
        missing = ("repository not found" in error or "project not found" in error
                   or "requested url returned error: 404" in error
                   or "project you were looking for could not be found" in error
                   or re.search(r"repository [^\n]+ not found", error))
        if not missing:
            raise ValueError(tr("Не удалось проверить репозиторий. {str}", {'str': (str(exc))})) from None
    path = path.rstrip("/").removesuffix(".git")
    if host.lower().split(":")[0] in ("github.com", "ssh.github.com"):
        return github_offer(path)
    return dict(method="push", repository=host + "/" + path)
