"""Stock ibcmd commands for file bases and explicitly isolated server databases."""

from language import tr
import re
import subprocess
from pathlib import Path
from storage import temporary_directory
import fast_ibcmd
import server_database
import ibcmd_auth
from platform_paths import available, build_number, program
from metadata import object_path, xml
from process_log import PlatformFailure
import reader_processes


def command_output(result):
    # ibcmd 不同版本可能使用 UTF-8 或 Windows OEM 编码。合并前分开解码，避免一个流损坏另一个流。
    messages = []
    for raw in (result.stdout, result.stderr):
        if not raw:
            continue
        text = ibcmd_auth.decode(raw)
        messages.append(text.replace("\r", "").rstrip("\n"))
    return "\n".join(messages)


def _warnings(output, operation):
    warnings = [line for line in output.splitlines() if re.search(r"\[WARN\s*\]", line, re.I)]
    # В типовых поставках ссылки в HTML-справке могут содержать параметры шаблона.
    # Такие сообщения показываем пользователю. Пропуск объекта или отмена применения — ошибка.
    blocking = [
        line
        for line in warnings
        if not (
            operation[:2] == ("config", "import")
            and ".html: Возможно неверная ссылка " in line
            and line.endswith(" внутри справки.")
        )
    ]
    return warnings, blocking


def run(folder, base, *operation, on_return=None, timeout=None):
    if server_database.autonomous(base):
        return _server(folder, base, operation, on_return, timeout)
    if base["kind"] != "file":
        raise ValueError(tr("Автономный сервер требует файловую базу"))
    exe = folder / program("ibcmd")
    if not available(exe):
        message = tr("В выбранной версии платформы нет ibcmd")
        activity = reader_processes.current_activity()
        if activity and activity.fast_export_reason and operation[:2] in (("config", "generation-id"), ("config", "export")):
            message = "ibcmd-rs · " + activity.fast_export_reason + "\n" + message
        raise ValueError(message)
    with temporary_directory(prefix="bt-ibcmd-") as data:
        args = [exe, *operation, "--db-path=" + base["folder"], "--data=" + data]
        password = None
        if base.get("user"):
            args.append("--user=" + base["user"])
            password = ibcmd_auth.password_bytes(base)
        try:
            result = reader_processes.run_batch(args, capture_output=True, cwd=data, password=password, timeout=timeout)
        except ibcmd_auth.LoginError as exc:
            if on_return:
                on_return(exc.code)
            raise
        except OSError as exc:
            raise ValueError(tr("Не удалось запустить ibcmd: {str}", {'str': (str(exc))})) from exc
        if on_return:
            on_return(result.returncode)
    output = command_output(result)
    if ibcmd_auth.DENIED.search(output):
        raise ibcmd_auth.LoginError(result.returncode)
    prompt_only = False
    if password:
        # 登录成功但没有扩展时，ibcmd 只输出认证说明和密码提示。
        prompt = ibcmd_auth.PROMPT.search(output)
        prompt_only = prompt is not None and not output[prompt.end():].strip()
        # stdin 登录成功时提示仍出现在 generation-id 前。不能把提示或密码写入进度和日志。
        output = "\n".join(line for line in output.splitlines() if not ibcmd_auth.PROMPT.search(line))
    # ibcmd 有时先报告导入成功，再输出被跳过的对象，退出码不足以判断结果。
    warnings, blocking = _warnings(output, operation)
    errors = [line for line in output.splitlines() if "[ERROR]" in line or "[FATAL]" in line]
    if result.returncode or errors or blocking:
        message = "\n".join(errors + blocking) or output.strip()
        if password:
            message = message.replace(password.decode(), "[скрыто]")
            output = output.replace(password.decode(), "[скрыто]")
        raise PlatformFailure("ibcmd " + " ".join(operation[:2]) + " · " + message[:4000], output)
    if operation[:2] == ("config", "generation-id"):
        return output.splitlines()[-1] if password and output else output
    if operation == ("config", "extension", "list"):
        names = re.findall(r'(?m)^[ \t]*name[ \t]*:[ \t]*"([^"\n]+)"[ \t]*$', output)
        if output.strip() and not names and not prompt_only:
            raise ValueError(tr("Не удалось прочитать список расширений ibcmd"))
        return sorted(names)
    return [line.replace(password.decode(), "[скрыто]") for line in warnings] if password else warnings


def read_server(folder, base, operation, *, target=None, extension="", on_return=None, timeout=None):
    """The import preference only grants access to the three reader operations."""
    if not server_database.direct(base) or operation not in ("generation-id", "extension list", "export"):
        raise ValueError(tr("Недопустимая операция чтения СУБД."))
    flags = ["config", *operation.split()]
    if extension:
        flags.append("--extension=" + extension)
    if target is not None:
        flags.append(target)
    return _server(folder, base, flags, on_return, timeout, reading=True)


def _server(folder, base, flags, on_return, timeout, *, reading=False):
    def failure(message):
        if reading:
            return server_database.failure("ibcmd · " + message)
        return server_database.work_error("ibcmd", message)

    server_database.validate_stock(base, "ibcmd", reading=reading)
    operation = tuple(flags[:2])
    if operation == ("config", "apply"):
        # Refuse dynamic updates, session termination and automatic approval of warnings.
        flags = ["config", "apply", *(arg for arg in flags if arg.startswith("--extension=")),
                 "--dynamic=disable", "--session-terminate=disable"]
    exe = folder / program("ibcmd")
    if not available(exe):
        raise failure(tr("В выбранной версии платформы нет ibcmd"))
    try:
        params, secret = server_database.parameters(base)
        password = ibcmd_auth.password_bytes(base) or b""
    except ValueError as exc:
        raise failure(str(exc)) from None
    login_error = tr("Укажите пользователя 1С и проверьте пароль в параметрах подключения.")
    with temporary_directory(prefix="bt-ibcmd-") as data:
        args = [exe, *flags, *params, "--data=" + data, "--user=" + base["user"]]
        try:
            result = reader_processes.run_batch(args, capture_output=True, cwd=data, db_password=secret,
                                                password=password, timeout=timeout)
        except ibcmd_auth.LoginError as exc:
            if on_return:
                on_return(reader_processes.signed_exit_code(exc.code))
            raise failure(login_error) from None
        except (OSError, subprocess.TimeoutExpired):
            raise failure(tr("Не удалось получить ответ ibcmd.")) from None
        code = reader_processes.signed_exit_code(result.returncode)
        if on_return:
            on_return(code)
    output = command_output(result)
    # Never pass raw DBMS output to the operation, its diagnostic window or the journal.
    warnings, blocking = _warnings(output, operation)
    if result.returncode or blocking or re.search(r"\[(?:ERROR|FATAL)\s*\]", output, re.I) or ibcmd_auth.DENIED.search(output):
        message = server_database.problem(output, reading=reading)
        if not message and ibcmd_auth.DENIED.search(output):
            message = login_error
        if not reading and operation in (("config", "generation-id"), ("config", "export")):
            from infobase_sync import missing_extension, requires_full_dump

            name = next((arg[12:] for arg in flags if str(arg).startswith("--extension=")), "")
            if name and missing_extension(name, output):
                raise PlatformFailure(str(failure(tr("Расширение конфигурации не найдено."))), "", reason="ExtensionNotFound")
            if requires_full_dump(output):
                raise PlatformFailure(str(failure(tr("Требуется полная выгрузка конфигурации."))), "full export is required")
        if not message:
            message = (tr("Код завершения {code}. Проверьте состояние базы.", {"code": code})
                       if result.returncode else tr("Платформа сообщила об ошибке или предупреждении. Проверьте состояние базы."))
        if reading:
            raise failure(message)
        details = server_database.diagnostic(base, output, passwords=(secret, password))
        raise PlatformFailure(str(failure(message)) + "\n" + details[-1400:], details, details=details[-4000:])
    if operation == ("config", "generation-id"):
        matches = re.findall(r"(?im)^[ \t]*([0-9a-f]{40})[ \t]*$", output)
        if len(matches) != 1:
            raise failure(tr("ibcmd не вернул версию конфигурации."))
        return matches[0].lower()
    if tuple(flags) == ("config", "extension", "list"):
        lines = [line for line in output.splitlines() if not ibcmd_auth.PROMPT.search(line)]
        names = server_database.extension_names("\n".join(lines))
        if names is None:
            raise failure(tr("Не удалось прочитать список расширений ibcmd"))
        return names
    if reading and operation == ("config", "export") and flags[2] != "objects":
        files = (Path(flags[-1]) / file for file in ("Configuration.xml", "ConfigDumpInfo.xml"))
        if not all(file.is_file() and file.stat().st_size for file in files):
            raise failure(tr("ibcmd не выгрузил все файлы конфигурации."))
    return [tr("ibcmd · В справке возможны неверные ссылки.")] if warnings else []


def export_form(folder, base, output, form, on_return):
    flags = ["config", "export", "objects", "--out=" + str(output), form]
    if server_database.direct(base):
        return _server(folder, base, flags, on_return, None, reading=True)
    return run(folder, base, *flags, on_return=on_return)


def export_args(target, *, extension=""):
    args = ["config", "export"]
    if extension:
        args.append("--extension=" + extension)
    return [*args, target]


def export(folder, base, target, index=False, *, extension="", on_return=None):
    if server_database.direct(base):
        if index:
            raise ValueError(tr("Недопустимая операция чтения СУБД."))

        def stock():
            read_server(folder, base, "export", target=target, extension=extension, on_return=on_return)

        if extension:
            stock()
        else:
            fast_ibcmd.server_read(lambda: fast_ibcmd.export(folder, base, target, on_return),
                                   stock, reader_processes.current_activity())
    elif index:
        target.mkdir()
        options = ["--extension=" + extension] if extension else []
        run(folder, base, "config", "export", "info", *options, "--out=" + str(target), on_return=on_return)
    elif extension or not fast_ibcmd.export(folder, base, target, on_return):
        run(folder, base, *export_args(target, extension=extension), on_return=on_return)


def prepare_supplier(folder, source, data, cf):
    """Build a Self snapshot or verify the attached File delivery in isolated databases."""
    from metadata import Support
    from metadata_merge import inventory
    from sources import configuration_descriptor

    def identity(root):
        cfg, extension = configuration_descriptor(root)
        props = tuple(cfg.findtext("Properties/" + k, "") for k in ("Name", "Vendor", "Version"))
        if extension or props != (data.name, data.vendor, data.version):
            raise ValueError(tr("Имя, поставщик или версия конфигурации не совпадают с данными поставки"))
        return cfg.get("uuid", "").lower()

    uid = identity(source)
    if uid not in data.rules:
        raise ValueError(tr("В правилах поставки нет UUID конфигурации"))
    build = data.store_mode == "Self"
    before = inventory(source) if build else None
    with temporary_directory(prefix="bt-support-") as tmp:
        if build:
            base = dict(kind="file", folder=str(Path(tmp) / "build"))
            run(folder, base, "infobase", "create")
            run(folder, base, "config", "import", source)
            run(folder, base, "config", "save", cf)
        if not cf.is_file() or not cf.stat().st_size:
            raise ValueError(tr("Не найден файл поставщика {name}", {'name': cf.name}))
        # 验证实际 CF 中的供应商和版本，不能仅凭文件名或非零长度切换支持状态。
        verify = dict(kind="file", folder=str(Path(tmp) / "verify"))
        run(folder, verify, "infobase", "create")
        run(folder, verify, "config", "load", cf)
        out = Path(tmp) / "out"
        run(folder, verify, "config", "export", "objects", "--out=" + str(out), "Configuration." + data.name)
        original = Support((out / "Ext/ParentConfigurations.bin").read_bytes())
        if (identity(out) != data.parent_ids.get(uid, uid)
                or original.parent_id != data.parent_id or original.version_id != data.version_id
                or original.store_mode != "Self" or original.file_state != "Distributive"):
            raise ValueError(tr("Файл CF не соответствует поставке этой конфигурации"))
    if build and inventory(source) != before:
        raise ValueError(tr("Исходники изменились при создании поставки. Повторите операцию."))


def load_steps(root, extension=""):
    options = ["--extension=" + extension] if extension else []
    return [
        (tr("Импорт XML"), ["config", "import", *options, root]),
        (tr("Применение к базе"), ["config", "apply", *options, "--force"]),
    ]


def load(folder, base, root, progress):
    warnings = []
    for stage, args in load_steps(root):
        progress(stage)
        warnings.extend(run(folder, base, *args))
    return warnings


def identities(folder):
    """Walk actual owner references. ConfigDumpInfo may be stale or omit entries."""
    result = {}

    def visit(owner, parent, directory):
        for child in owner.findall("ChildObjects/*"):
            name = child.findtext("Properties/Name") or (child.text or "").strip()
            reference = parent + child.tag + "." + name
            location = directory
            if child.find("Properties") is None:
                path = directory / object_path(child.tag, name)
                if not path.resolve().is_relative_to(folder):
                    raise ValueError(tr("Файл вне выгрузки — {reference}", {'reference': reference}))
                item = xml(path)[0]
                if item.tag != child.tag or item.findtext("Properties/Name") != name:
                    raise ValueError(tr("Описание не соответствует ссылке — {reference}", {'reference': reference}))
                location = path.with_suffix("")
            else:
                item = child
            if reference in result:
                raise ValueError(tr("Повторная ссылка — {reference}", {'reference': reference}))
            result[reference] = item.get("uuid")
            visit(item, reference + ".", location)

    visit(xml(folder / "Configuration.xml")[0], "", folder)
    return result


def verify_export(expected, out):
    actual = identities(out)
    for reference, uid in expected.items():
        if reference not in actual or uid and uid != actual[reference]:
            raise ValueError(tr("После загрузки отсутствует объект или изменился UUID — {reference}", {'reference': reference}))


def validate(folder, root, *, check_modules=None):
    expected = identities(root)
    with temporary_directory(prefix="bt-validation-") as tmp:
        base = {"kind": "file", "folder": str(Path(tmp) / "db")}
        run(folder, base, "infobase", "create")
        warnings = load(folder, base, root, lambda _: None)
        out = Path(tmp) / "out"
        export(folder, base, out)
        verify_export(expected, out)
        result = dict(
            platform=build_number(folder),
            objects=sum(k.count(".") == 1 for k in expected),
            total=len(expected),
            warnings=warnings,
            imported=True,
            applied=True,
            exported=True,
        )
        if check_modules:
            result.update(check_modules(folder, base))
        else:
            result.update(moduleCheck="notRun", moduleCheckMessage=tr(
                "XML загружен, применён и выгружен. Модули не компилировались. Для проверки передайте checkModules: true."))
        return result
