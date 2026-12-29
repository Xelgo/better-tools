"""DBMS settings for reading a server infobase. Never change the 1C execution mode."""

import os
import re

import ibcmd_auth
from language import tr


SQL_SERVER = "MSSQLServer"
POSTGRES = "PostgreSQL"
IDENTITY = ("dbms", "server", "name", "user", "windowsAuth")


def direct(base):
    return base.get("kind") == "server" and base.get("directRead") is True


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
    if row.get("directRead") is not True:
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
    base.update(directRead=True, database=db)


def _same_base(base, saved):
    return all(saved.get(k) == base[k] for k in ("kind", "server", "ref"))


def require_isolation(base):
    # 1C Administrator Guide, 7.2. --lock only protects --data, not a cluster-managed database.
    if base["database"].get("isolated") is not True:
        raise ValueError(tr("Отключите базу от кластера 1С и других автономных серверов и подтвердите это в параметрах СУБД."))


def parameters(base):
    db = base["database"]
    args = ["--dbms=" + db["dbms"], "--db-server=" + db["server"], "--db-name=" + db["name"]]
    if db.get("windowsAuth"):
        return args, None
    try:
        password = ibcmd_auth.password_bytes(db) or b""
    except ValueError:
        raise ValueError(tr("Не удалось прочитать пароль СУБД. Введите его заново.")) from None
    return [*args, "--db-user=" + db["user"], "--request-db-pwd"], password


def command(base, program, operation):
    label = program + " · config " + operation
    if direct(base):
        label += " · " + ("SQL Server" if base["database"]["dbms"] == SQL_SERVER else POSTGRES)
    return label


def failure(message):
    return ValueError(tr("{message} Для импорта через кластер выберите Конфигуратор.", {"message": message}))


def exit_message(program, code):
    return tr("{program} завершилась с кодом {code}.", {"program": program, "code": code})


def check_error(output):
    """Classify engine errors without forwarding connection details, even in the journal."""
    text = output.casefold()
    if re.search(r"4060|3d000|cannot open database|database .* does not exist|база данных .* не существует", text):
        raise failure(tr("СУБД не открыла базу. Проверьте имя базы и доступ к ней."))
    if re.search(r"18456|28p01|28000|login failed|password authentication failed|authentication failed for user|"
                 r"неверн.*парол|проверку подлинности|ошибка входа пользователя", text):
        raise failure(tr("СУБД отклонила вход. Проверьте пользователя и пароль СУБД."))
    if "visible storage definitions" in text:
        raise failure(tr("Для проверки версии и списка расширений нужны права VIEW DEFINITION в базе SQL Server."))
    if re.search(r"42501|permission denied|permission was denied|not authorized|access denied|insufficient privilege|"
                 r"отказано в доступе|недостаточно прав|нет прав|нет доступа|разрешение .* запрещено", text):
        raise failure(tr("Недостаточно прав на чтение данных СУБД. Проверьте права SELECT."))
    if re.search(r"missing ordinary metadata relation|missing postgresql configuration relation|42p01|"
                 r"invalid object name|not (?:a |an )?(?:1c|infobase)|не является информационной базой", text):
        raise failure(tr("Не найдены таблицы 1С. Выберите информационную базу 1С."))
    if re.search(r"certificate|сертификат", text):
        raise failure(tr("Не удалось проверить сертификат сервера СУБД."))
    if re.search(r"lock request time out|lock timeout|code: 1222|55p03", text):
        raise failure(tr("Таблицы конфигурации заняты. Повторите импорт после завершения обновления."))
    if re.search(r"connection refused|connect to (?:sql server|postgresql)|could not connect|failed to connect|"
                 r"timed out|timeout|unreachable|name resolution|no such host|lookup address|"
                 r"не удалось подключиться|сервер недоступен|узел неизвестен", text):
        raise failure(tr("Сервер СУБД недоступен. Проверьте адрес, порт и подключение к сети."))


def extension_names(output):
    names = re.findall(r'(?m)^[ \t]*name[ \t]*:[ \t]*"([^"\r\n]+)"[ \t]*$', output.replace("\r", ""))
    return sorted(names) if names or not output.strip() else None
