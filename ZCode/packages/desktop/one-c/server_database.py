"""DBMS connection shared by the import reader and the chosen 1C standalone tools."""

import json
import os
import re

import ibcmd_auth
from language import tr


SQL_SERVER = "MSSQLServer"
POSTGRES = "PostgreSQL"
IDENTITY = ("dbms", "server", "name", "user", "windowsAuth")


def direct(base):
    return base.get("kind") == "server" and base.get("directRead") is True


def autonomous(base):
    return base.get("kind") == "server" and base.get("useStandalone") is True


def endpoint(base):
    db = base.get("database")
    if db:
        return db["dbms"], db["server"].casefold(), db["name"]


def held(base):
    return autonomous(base) and base.get("keepConnection") is True


def hold_error():
    return work_error("ibsrv", tr('Не удалось удержать соединение. Проверьте вход в СУБД и 1С или снимите флажок "Держать соединение с базой".'))


def _field(row, key):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or '"' in value:
        raise ValueError(tr("Укажите сервер, имя базы и пользователя СУБД или выберите Конфигуратор."))
    return value.strip()


def _settings(row):
    dbms = row.get("dbms")
    if dbms not in (SQL_SERVER, POSTGRES):
        raise ValueError(tr("Выберите Microsoft SQL Server или PostgreSQL."))
    server = _field(row, "server")
    # Accept a host and an optional port/instance, never a second connection string.
    suffix = r"(?:,[0-9]{1,5}|[\\/][\w$.-]+)?" if dbms == SQL_SERVER else r"(?::[0-9]{1,5})?"
    if not re.fullmatch(r"[\w.-]+" + suffix, server):
        raise ValueError(tr("Укажите адрес СУБД в формате хост,порт для SQL Server или хост:порт для PostgreSQL."))
    result = dict(dbms=dbms, server=server, name=_field(row, "name"))
    if dbms == SQL_SERVER and "trustServerCertificate" in row:
        result["trustServerCertificate"] = row["trustServerCertificate"] is True
    if row.get("windowsAuth") is True:
        if dbms != SQL_SERVER or os.name != "nt":
            raise ValueError(tr("Вход Windows в СУБД доступен только для SQL Server в Windows."))
        result["windowsAuth"] = True
    else:
        result["user"] = _field(row, "user")
    return result


def configure(base, row, lookup):
    """Only accept a saved secret for the original infobase and DBMS endpoint."""
    if base["kind"] != "server":
        return
    if row.get("directRead") is not True and not autonomous(base):
        if row.get("databaseFrom"):
            saved = lookup(row["databaseFrom"])
            if _same_base(base, saved) and saved.get("database"):
                base["database"] = saved["database"].copy()
        return
    request = row.get("database")
    if not isinstance(request, dict):
        raise ValueError(tr("Заполните параметры СУБД или выберите Конфигуратор."))
    db = _settings(request)
    if request.get("isolated") is True:
        db["isolated"] = True
    if not db.get("windowsAuth"):
        if request.get("password"):
            try:
                ibcmd_auth.set_password(db, request["password"])
            except ValueError:
                raise ValueError(tr("Не удалось защитить пароль СУБД. Проверьте пароль и хранилище системы.")) from None
        elif request.get("passwordFrom"):
            saved = lookup(request["passwordFrom"])
            previous = saved.get("database", {})
            if (not _same_base(base, saved) or not previous.get("protectedPassword")
                    or any(previous.get(k) != db.get(k) for k in IDENTITY)):
                raise ValueError(tr("Подключение изменилось. Введите пароль СУБД заново."))
            db["protectedPassword"] = previous["protectedPassword"]
    base["database"] = db
    if row.get("directRead") is True:
        base["directRead"] = True
    if autonomous(base):
        validate_stock(base, "ibsrv" if held(base) else "ibcmd")


def _same_base(base, saved):
    return all(saved.get(k) == base[k] for k in ("kind", "server", "ref"))


class WorkError(ValueError):
    """A standalone diagnostic safe for the window and the event log."""


def work_error(program, message):
    return WorkError(tr('{program} · {message} Для работы через кластер снимите флажок "Использовать автономный сервер" в свойствах приложения.',
                         {"program": program, "message": message}))


def validate_stock(base, program, *, reading=False):
    def error(message):
        return failure(program + " · " + message) if reading else work_error(program, message)

    if not base.get("database"):
        raise error(tr("Заполните параметры СУБД или выберите Конфигуратор."))
    if not base.get("user") or base.get("windowsAuth"):
        raise error(tr("Укажите пользователя 1С и проверьте пароль в параметрах подключения."))

    # 1C Administrator Guide, 7.2. --lock only protects --data, not a cluster-managed database.
    if base["database"].get("isolated") is not True:
        raise error(tr("Отключите базу от кластера 1С и других автономных серверов и подтвердите это в параметрах СУБД."))


def server_option(db, fast):
    if not fast and db["dbms"] == POSTGRES:
        return db["server"].replace(":", " port=")
    return db["server"]


def parameters(base, *, fast=False):
    db = base["database"]
    _settings(db)
    args = ["--dbms=" + db["dbms"], "--db-server=" + server_option(db, fast), "--db-name=" + db["name"]]
    if fast and db["dbms"] == SQL_SERVER and db.get("trustServerCertificate") is True:
        args.append("--trust-server-certificate")
    if db.get("windowsAuth"):
        return args, None
    try:
        password = ibcmd_auth.password_bytes(db) or b""
    except ValueError:
        raise ValueError(tr("Не удалось прочитать пароль СУБД. Введите его заново.")) from None
    return [*args, "--db-user=" + db["user"], "-W" if fast else "--request-db-pwd"], password


def diagnostic(base, output, *, passwords=None):
    """Remove connection values before truncation, including quoted and JSON-escaped passwords."""
    if not output:
        return ""
    db = base["database"]
    if passwords is None:
        try:
            passwords = (ibcmd_auth.password_bytes(base), ibcmd_auth.password_bytes(db))
        except (ValueError, OSError):
            return ""
    private = set()
    for raw in passwords:
        if raw:
            value = raw.decode()
            private.update((value, value.replace('"', '""'), value.replace("'", "''"),
                            json.dumps(value, ensure_ascii=False)[1:-1], json.dumps(value)[1:-1]))
    for value in sorted(private, key=len, reverse=True):
        output = output.replace(value, "[…]")
    host = re.split(r"[:,/\\]", db["server"])[0]
    identifiers = {db["server"], server_option(db, False), host, db.get("user", ""), base.get("user", "")}
    for value in sorted(identifiers - {""}, key=len, reverse=True):
        # A short login or host can also occur inside a form name or a platform message.
        output = re.sub(r"(?<!\w)" + re.escape(value) + r"(?!\w)", "[…]", output, flags=re.I)
    return output.strip()


def command(base, program, operation):
    label = program + " · config " + operation
    if direct(base) or autonomous(base):
        label += " · " + ("SQL Server" if base["database"]["dbms"] == SQL_SERVER else POSTGRES)
    return label


def failure(message):
    return ValueError(tr("{message} Для импорта через кластер выберите Конфигуратор.", {"message": message}))


def certificate_error():
    return tr('Не удалось проверить сертификат SQL Server. Если вы проверили сервер, включите "Доверять сертификату сервера" и повторите проверку.')


def check_error(base, output):
    """Classify engine errors without forwarding connection details, even in the journal."""
    if message := problem(output, fast_sql=base["database"]["dbms"] == SQL_SERVER):
        raise failure("ibcmd-rs · " + message)


def problem(output, *, reading=True, fast_sql=False):
    text = output.casefold()
    if re.search(r"unknown ?issuer|certificate|сертификат", text):
        if fast_sql:
            return certificate_error()
        return tr("Не удалось проверить сертификат сервера СУБД.")
    if re.search(r"4060|3d000|cannot open database|database .* does not exist|база данных .* не существует", text):
        return tr("СУБД не открыла базу. Проверьте имя базы и доступ к ней.")
    if re.search(r"18456|28p01|28000|login failed|password authentication failed|authentication failed for user|"
                 r"неверн.*парол|проверку подлинности|ошибка входа пользователя", text):
        return tr("СУБД отклонила вход. Проверьте пользователя и пароль СУБД.")
    if "visible storage definitions" in text:
        return tr("Для проверки версии и списка расширений нужны права VIEW DEFINITION в базе SQL Server.")
    if re.search(r"lock request time out|lock timeout|code: 1222|55p03|монопольн|исключительной блокировки|"
                 r"блокировк. информационной базы|exclusive (lock|access)|infobase is locked|active sessions|активны. сеанс", text):
        if not reading:
            return tr("База занята. Отключите её от кластера и дождитесь завершения сеансов. Проверьте состояние базы перед повторной загрузкой.")
        return tr("Таблицы конфигурации заняты. Повторите импорт после завершения обновления.")
    if re.search(r"42501|permission denied|permission was denied|not authorized|access denied|insufficient privilege|"
                 r"отказано в доступе|недостаточно прав|нет прав|нет доступа|разрешение .* запрещено", text):
        if not reading:
            return tr("Недостаточно прав в СУБД. Проверьте права на чтение и изменение базы.")
        return tr("Недостаточно прав на чтение данных СУБД. Проверьте права SELECT.")
    if re.search(r"missing ordinary metadata relation|missing postgresql configuration relation|42p01|"
                 r"invalid object name|not (?:a |an )?(?:1c|infobase)|не является информационной базой", text):
        return tr("Не найдены таблицы 1С. Выберите информационную базу 1С.")
    if re.search(r"connection refused|connect to (?:sql server|postgresql)|could not connect|failed to connect|"
                 r"timed out|timeout|unreachable|name resolution|no such host|lookup address|"
                 r"не удалось подключиться|сервер недоступен|узел неизвестен", text):
        return tr("Сервер СУБД недоступен. Проверьте адрес, порт и подключение к сети.")


def extension_names(output):
    names = re.findall(r'(?m)^[ \t]*name[ \t]*:[ \t]*"([^"\r\n]+)"[ \t]*$', output.replace("\r", ""))
    return sorted(names) if names or not output.strip() else None
