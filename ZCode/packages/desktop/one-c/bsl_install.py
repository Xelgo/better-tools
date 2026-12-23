"""Pinned upstream distribution. BetterTools builds never share its installation slot."""
from dataclasses import dataclass
from hashlib import file_digest
from http.client import HTTPException
import os
from pathlib import Path
import platform
import sys
import threading
from urllib.request import urlopen

from storage import checked, publish_new, temporary_directory

VERSION = "0.4.10"
RELEASE = f"https://github.com/itrous/bsl-analyzer/releases/download/v{VERSION}/"


@dataclass(frozen=True)
class Asset:
    target: str
    size: int
    sha256: str

    @property
    def name(self):
        return "bsl-analyzer-app-" + self.target + (".exe" if self.target.startswith("windows-") else "")


# GitHub Releases v0.4.10, app binaries (not the similarly named launchers).
ASSETS = {
    ("win32", "x86_64"): Asset("windows-amd64", 88620544,
        "91e2a53be5298970a02f84424c116a2e09412f6d0aae13a1769118f377611764"),
    ("linux", "x86_64"): Asset("linux-amd64", 86160024,
        "789bfac5b95db88534fc136672270119d04d1dd65cd3af65a61de9a2b7792bc3"),
    ("darwin", "arm64"): Asset("darwin-arm64", 71285696,
        "493c388b21e33a978f97a0f8528268d88ad81f79c0b00a8a1d6195ed4dda7fdf"),
}


def current_asset():
    cpu = platform.machine().lower()
    return ASSETS.get((sys.platform, {"amd64": "x86_64", "aarch64": "arm64"}.get(cpu, cpu)))


def verify(path, asset):
    checked(path)
    if not path.is_file() or path.stat().st_size != asset.size:
        raise ValueError("Проверка SHA-256 не пройдена. Размер файла не совпадает с выпуском.")
    with path.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != asset.sha256:
            raise ValueError("SHA-256 файла не совпадает с официальным выпуском.")
    if os.name != "nt" and not os.access(path, os.X_OK):
        if path.stat().st_nlink != 1:
            raise ValueError("Нельзя изменить права файла с несколькими жёсткими ссылками.")
        path.chmod(0o755)


class AnalyzerInstall:
    def __init__(self, runtime, electron=False):
        self.asset = current_asset()
        self.electron = electron
        self.lock = threading.Lock()
        self.path = None
        if self.asset:
            self.path = (runtime / "tools" / "bsl-analyzer" / "upstream" / ("v" + VERSION)
                         / self.asset.target / self.asset.name)

    def select(self):
        if os.environ.get("ONEC_NO_LSP"):
            raise FileNotFoundError("Анализатор отключён переменной ONEC_NO_LSP.")
        home = Path(os.getenv("LOCALAPPDATA") or Path.home())
        legacy = home / "BetterTools" / "bsl-analyzer" / ("v" + VERSION)
        module = legacy / "better-tools-bsl.node"
        # 只信任开发者安装的模块，不能从直接打开的项目加载任意 .node 文件。
        if self.electron and sys.platform == "win32" and module.is_file():
            return "module", module.resolve()
        override = os.environ.get("ONEC_BSL_ANALYZER")
        if override:
            file = Path(override)
            if not file.is_file():
                raise FileNotFoundError("Файл из ONEC_BSL_ANALYZER не найден.")
            return "override", file.resolve()
        if not self.asset:
            raise FileNotFoundError(f"Нет готовой сборки для {sys.platform} {platform.machine()}.")
        if self.installed():
            return "upstream", self.path
        old = legacy / "bsl-analyzer-app.exe"
        if old.is_file() and (not self.electron or sys.platform != "win32"):
            return "legacy", old.resolve()
        # Оставляем готовый каталог для ручной установки, в том числе без доступа к сети.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        raise FileNotFoundError("BSL Analyzer не установлен. Доступны локальные подсказки.")

    def installed(self):
        if not checked(self.path).exists():
            return False
        try:
            verify(self.path, self.asset)
        except ValueError as exc:
            raise ValueError(f"{exc} Переместите файл из папки установки и повторите попытку.") from exc
        return True

    def available(self):
        return bool(self.asset and not os.environ.get("ONEC_NO_LSP")
                    and not os.environ.get("ONEC_BSL_ANALYZER"))

    def install(self):
        if not self.available():
            raise ValueError("Установка недоступна для текущей системы или настроек запуска.")
        with self.lock:
            if self.installed():
                return
            target, asset = self.path, self.asset
            target.parent.mkdir(parents=True, exist_ok=True)
            with temporary_directory(prefix="bsl-install-") as folder:
                stage = Path(folder) / asset.name
                try:
                    with urlopen(RELEASE + asset.name, timeout=45) as response, stage.open("xb") as out:
                        if response.status != 200 or not response.url.startswith("https://"):
                            raise ValueError("Сервер не вернул файл выпуска по HTTPS.")
                        while chunk := response.read(1024 * 1024):
                            if out.tell() + len(chunk) > asset.size:
                                raise ValueError("Размер загрузки превышает размер официального файла.")
                            out.write(chunk)
                except (OSError, HTTPException) as exc:
                    raise ValueError(f"Не удалось скачать BSL Analyzer с GitHub. {exc}") from exc
                verify(stage, asset)
                try:
                    publish_new(stage, checked(target))
                except FileExistsError:
                    verify(target, asset)
