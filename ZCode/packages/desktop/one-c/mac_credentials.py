"""1C application bindings in the macOS login keychain."""

import base64
from hashlib import sha256
import os
from contextlib import contextmanager, suppress

from language import tr
import proxy

SERVICE = "Better Tools 1C"
PREFIX = b"BTMac1"


class Pending:
    """One operation only. Save when a binding actually enters the registry."""

    def __init__(self, scope, password):
        self.scope = scope
        self.password = password


def account(scope, token):
    return sha256(scope + token).hexdigest()


def valid(token):
    return token.startswith(PREFIX) and len(token) == len(PREFIX) + 16


def read(scope, token):
    if valid(token):
        result = proxy.security("find-generic-password", "-a", account(scope, token), "-s", SERVICE, "-w")
        if not result.returncode and result.stdout.strip():
            try:
                return base64.b64decode(result.stdout.strip(), validate=True)
            except ValueError:
                pass
    raise ValueError(tr("Не удалось прочитать сохранённый пароль 1С. Введите его заново."))


def logins(state):
    for app in state["apps"]:
        base = app["base"]
        yield base
        if "database" in base:
            yield base["database"]


def saved_accounts(state, scope):
    for base in logins(state) if state else ():
        with suppress(KeyError, ValueError, TypeError):
            token = base64.b64decode(base["protectedPassword"], validate=True)
            if valid(token):
                yield account(scope(base), token)


def forget(key):
    with suppress(OSError):
        proxy.security("delete-generic-password", "-a", key, "-s", SERVICE)


@contextmanager
def saving(state, previous, scope):
    created = []
    try:
        for base in logins(state):
            pending = base.get("protectedPassword")
            if not isinstance(pending, Pending):
                continue
            token = PREFIX + os.urandom(16)
            key = account(pending.scope, token)
            value = base64.b64encode(pending.password).decode("ascii")
            result = proxy.security("-i", input=f'add-generic-password -a {key} -s "{SERVICE}" -w {value}\n')
            if result.returncode:
                raise ValueError(tr("Не удалось сохранить пароль 1С в связке ключей."))
            created.append((base, pending, key))
            if read(pending.scope, token) != pending.password:
                raise ValueError(tr("Не удалось сохранить пароль 1С в связке ключей."))
            base["protectedPassword"] = base64.b64encode(token).decode("ascii")
        yield
    except BaseException:
        for base, pending, key in created:
            base["protectedPassword"] = pending
            forget(key)
        raise
    # A saved password may still be used by another binding in the workspace.
    for key in set(saved_accounts(previous, scope)) - set(saved_accounts(state, scope)):
        forget(key)
