"""Визуальный редактор передаёт исходный XML с точечными заменами."""
from language import tr
import codecs
import re
import xml.etree.ElementTree as ET

NS = 'http://v8.1c.ru/8.1/data-composition-system/schema'
ROOT = '{' + NS + '}DataCompositionSchema'


def read(raw):
    if NS.encode() not in raw:
        return None
    text = raw.decode('utf-8-sig')
    if '<!DOCTYPE' in text or '\0' in text:
        raise ValueError(tr('Недопустимое содержимое макета'))
    declaration = re.match(r'''<\?xml\s+[^?]*?encoding\s*=\s*["']([^"']+)''', text)
    if declaration and declaration[1].lower() != 'utf-8':
        raise ValueError(tr('Для схемы компоновки данных требуется UTF-8'))
    if ET.fromstring(text).tag == ROOT:
        return text
    return None


def patch(raw, changes):
    if not isinstance(changes, dict) or set(changes) != {'schema'}:
        raise ValueError(tr('Ожидался черновик схемы компоновки данных'))
    text = changes['schema']
    if not isinstance(text, str) or text.startswith('\ufeff'):
        raise ValueError(tr('Некорректный текст схемы'))
    encoded = text.encode('utf-8')
    if read(encoded) is None:
        raise ValueError(tr('Ожидалась схема компоновки данных'))
    return (codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b'') + encoded
