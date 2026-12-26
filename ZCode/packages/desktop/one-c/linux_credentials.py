"""Protect workspace credentials with a user key in the desktop Secret Service."""
from language import tr
from contextlib import closing
import os


FORMAT = b"BT1"


def _user_key(key_id):
    import secretstorage

    attrs = {"application": "BetterTools", "purpose": "1c-password-v1"}
    if key_id is not None:
        attrs["key-id"] = key_id.hex()
    with closing(secretstorage.dbus_init()) as bus:
        vault = secretstorage.get_collection_by_alias(bus, "default")
        if vault.is_locked():
            raise ValueError(tr("Разблокируйте хранилище паролей Linux и повторите операцию."))
        for item in vault.search_items(attrs):
            ident = bytes.fromhex(item.get_attributes()["key-id"])
            if len(ident) == 16:
                return ident, item.get_secret()
        if key_id is not None:
            raise ValueError(tr("Ключ 1С не найден в хранилище пользователя. Введите пароль заново."))
        # Concurrent readers must never replace another reader's key on first use.
        ident, key = os.urandom(16), os.urandom(32)
        attrs["key-id"] = ident.hex()
        vault.create_item("Better Tools · 1С", attrs, key, content_type="application/octet-stream")
        return ident, key


def crypt(scope, data, protect):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.exceptions import InvalidTag
        if not protect and (not data.startswith(FORMAT) or len(data) < 47):
            raise ValueError(tr("Сохранённый пароль 1С недоступен. Введите его заново."))
        ident, key = _user_key(None if protect else data[3:19])
    except ImportError:
        raise ValueError(tr("Для защиты паролей 1С установите SecretStorage и cryptography в Python IDE.")) from None
    except ValueError:
        raise
    except Exception:
        raise ValueError(tr("Недоступно хранилище паролей Linux. Проверьте службу Secret Service.")) from None
    if protect:
        nonce = os.urandom(12)
        return FORMAT + ident + nonce + AESGCM(key).encrypt(nonce, data, scope)
    try:
        return AESGCM(key).decrypt(data[19:31], data[31:], scope)
    except InvalidTag:
        raise ValueError(tr("Не удалось прочитать сохранённый пароль 1С. Введите его заново.")) from None
