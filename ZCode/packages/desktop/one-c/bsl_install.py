"""Pinned upstream distribution. BetterTools builds never share its installation slot."""
from language import tr
from dataclasses import dataclass
from hashlib import file_digest
from http.client import HTTPException
from itertools import chain
import json
import os
from pathlib import Path
import platform
import sys
import threading
from zipfile import BadZipFile, ZipFile, is_zipfile
from zlib import error as CompressionError

from process_log import ProcessLog
from proxy import urlopen
from storage import checked, exclusive_lock, known_runtimes, profile, publish_copy, temporary_directory

# The starter reads the same file.
PINNED = json.loads(Path(__file__).with_name("bsl_analyzer.json").read_bytes())
VERSION = PINNED["version"]
RELEASE = f"https://github.com/itrous/bsl-analyzer/releases/download/v{VERSION}/"


@dataclass(frozen=True)
class Asset:
    target: str
    size: int
    sha256: str

    @property
    def name(self):
        return "bsl-analyzer-app-" + self.target + (".exe" if self.target.startswith("windows-") else "")


# App binaries, not the similarly named launchers.
ASSETS = {target: Asset(target, **values) for target, values in PINNED["assets"].items()}


def current_target():
    system, cpu = sys.platform, platform.machine().lower()
    return {"win32": "windows"}.get(system, system) + "-" + {"x86_64": "amd64", "aarch64": "arm64"}.get(cpu, cpu)


def current_asset():
    return ASSETS.get(current_target())


def verify(path, asset, *, executable=True):
    checked(path)
    if not path.is_file() or path.stat().st_size != asset.size:
        raise ValueError(tr("Проверка SHA-256 не пройдена. Размер файла не совпадает с выпуском."))
    with path.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != asset.sha256:
            raise ValueError(tr("SHA-256 файла не совпадает с официальным выпуском."))
    if executable and os.name != "nt" and not os.access(path, os.X_OK):
        if path.stat().st_nlink != 1:
            raise ValueError(tr("Нельзя изменить права файла с несколькими жёсткими ссылками."))
        path.chmod(0o755)


class BslActivity:
    """Process tab snapshots independent of the platform command queue."""
    def __init__(self, key, title, count, notify=None):
        self.key = key
        self.notify = notify
        self.snapshot = None
        self.log = ProcessLog(self.publish, title, count)

    def publish(self, run, state="running", message=None):
        if self.key != "bsl-start":
            run.pop("stopToken", None)
        if state == "done":
            run["done"] = run["total"] = len(run["steps"])
        if state != "done":
            run["done"] = sum(step["state"] == "done" for step in run["steps"])
        self.snapshot = dict(chainId=self.key, state=state, bsl=True, process=run,
                             message=message or run["steps"][-1]["title"])
        if self.notify:
            self.notify(self.snapshot)

    def finish(self, state, message):
        self.publish(self.log.finish(state), state, message)


def copy_input(stream, path, size, log):
    with path.open("xb") as dst:
        while dst.tell() < size:
            part = stream.read(min(size - dst.tell(), 1024 * 1024))
            if not part:
                raise ValueError(tr("Файл получен не полностью. Проверка SHA-256 не пройдена."))
            dst.write(part)
            log.current.update(percent=dst.tell() * 100 // size, received=dst.tell(), size=size)
            log.publish(log.snapshot())


def offline_file(stream, size, stage, asset, log):
    if not 0 < size <= 128 * 1024 * 1024:
        raise ValueError(tr("Выберите файл приложения или ZIP размером до 128 МБ."))
    source = stage.with_suffix(".upload")
    copy_input(stream, source, size, log)
    if not is_zipfile(source):
        return source
    # 不解压目录，也不信任压缩包中的路径。只读取当前平台的一个固定大小的文件。
    try:
        with ZipFile(source) as archive:
            entries = [item for item in archive.infolist() if item.filename.split("/")[-1] == asset.name]
            if len(entries) != 1:
                raise ValueError(tr("В ZIP должен быть ровно один файл {name}.", {'name': format(asset.name)}))
            item = entries[0]
            if item.file_size != asset.size:
                raise ValueError(tr("Проверка SHA-256 не пройдена. Размер файла в ZIP не соответствует выпуску."))
            if item.flag_bits & 1 or item.compress_type not in (0, 8):
                raise ValueError(tr("Выберите обычный ZIP без пароля с методом Store или Deflate."))
            with archive.open(item) as src, stage.open("xb") as dst:
                while chunk := src.read(1024 * 1024):
                    dst.write(chunk)
        return stage
    except (BadZipFile, CompressionError, EOFError, NotImplementedError) as exc:
        raise ValueError(tr("Не удалось прочитать ZIP с анализатором.")) from exc


class AnalyzerInstall:
    def __init__(self, runtime, electron=False):
        self.asset = current_asset()
        self.electron = electron
        self.lock = threading.Lock()
        self.activity = None
        self.path = None
        if self.asset:
            # 官方程序属于应用配置目录，工作区只提供临时目录和旧版本安装位置。
            self.runtime = runtime
            self.relative = (Path("tools/bsl-analyzer/upstream") / ("v" + VERSION)
                             / self.asset.target / self.asset.name)
            self.path = profile() / self.relative

    def previous(self):
        """Never execute or change a file from a workspace, even on direct open."""
        for folder in chain((self.runtime,), known_runtimes()):
            file = folder / self.relative
            try:
                if file.is_file() and file.stat().st_size == self.asset.size:
                    verify(file, self.asset, executable=False)
                    return file
            except (OSError, ValueError):
                continue

    def select(self):
        if os.environ.get("ONEC_NO_LSP"):
            raise FileNotFoundError(tr.shared("Анализатор отключён переменной ONEC_NO_LSP."))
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
                raise FileNotFoundError(tr.shared("Файл из ONEC_BSL_ANALYZER не найден."))
            return "override", file.resolve()
        if not self.asset:
            raise FileNotFoundError(tr.shared("Нет готовой сборки для {platform} {machine}.", {'platform': format(sys.platform), 'machine': format(platform.machine())}))
        if self.installed():
            return "upstream", self.path
        old = legacy / "bsl-analyzer-app.exe"
        if old.is_file() and (not self.electron or sys.platform != "win32"):
            return "legacy", old.resolve()
        raise FileNotFoundError(tr.shared("BSL Analyzer не установлен. Доступны локальные подсказки."))

    def installed(self):
        if not checked(self.path).exists():
            source = self.previous()
            if not source:
                return False
            self.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                publish_copy(source, checked(self.path), lambda copy: verify(copy, self.asset))
                return True
            except FileExistsError:
                pass  # Another reader published its copy first.
        try:
            verify(self.path, self.asset)
        except ValueError as exc:
            raise ValueError(tr("{exc} Переместите файл из папки установки и повторите попытку.", {'exc': format(exc)})) from exc
        return True

    def available(self):
        return bool(self.asset and not os.environ.get("ONEC_NO_LSP")
                    and not os.environ.get("ONEC_BSL_ANALYZER"))

    def install(self, stream=None, size=0, notify=None):
        if not self.available():
            raise ValueError(tr("Установка недоступна для текущей системы или настроек запуска."))
        if not self.lock.acquire(blocking=False):
            raise ValueError(tr("Установка BSL Analyzer уже выполняется."))
        activity = self.activity = BslActivity("bsl-install", tr("BSL Analyzer · Установка {VERSION}", {'VERSION': VERSION}), 3, notify)
        try:
            log = activity.log
            with exclusive_lock(self.path.parent.parent / (self.asset.target + ".lock"), tr("Установка BSL Analyzer уже выполняется.")):
                if stream is None and self.installed():
                    log.step(tr("Проверка установленного файла"))
                    activity.finish("done", tr("Официальный файл уже установлен"))
                    return
                log.step(tr("Чтение офлайн-архива") if stream is not None else tr("Скачивание с GitHub"))
                self._publish(stream, size, log)
            activity.finish("done", tr("BSL Analyzer установлен и проверен"))
        except Exception as exc:
            activity.finish("error", str(exc))
            raise
        finally:
            self.lock.release()

    def _publish(self, stream, size, log):
        target, asset = self.path, self.asset
        with temporary_directory(prefix="bsl-install-") as folder:
            stage = Path(folder) / asset.name
            if stream is not None:
                stage = offline_file(stream, size, stage, asset, log)
            else:
                try:
                    with urlopen(RELEASE + asset.name, timeout=45) as response:
                        if response.status != 200 or not response.url.startswith("https://"):
                            raise ValueError(tr("Сервер не вернул файл выпуска по HTTPS."))
                        copy_input(response, stage, asset.size, log)
                        if response.read(1):
                            raise ValueError(tr("Размер загрузки превышает размер официального файла."))
                except (OSError, HTTPException) as exc:
                    raise ValueError(tr("Не удалось скачать BSL Analyzer с GitHub. {exc}", {'exc': format(exc)})) from exc
            log.step(tr("Проверка SHA-256"))
            verify(stage, asset)
            log.step(tr("Установка для всех рабочих областей"))
            checked(target).parent.mkdir(parents=True, exist_ok=True)
            try:
                # A link would keep the rights of the workspace, a copy gets the ones of the profile.
                publish_copy(stage, checked(target), lambda copy: verify(copy, asset))
            except FileExistsError:
                verify(target, asset)
