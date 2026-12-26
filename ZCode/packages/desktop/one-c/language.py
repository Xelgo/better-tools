"""Language of one request or background operation, and localization of the bundled template."""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from html import escape, unescape
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).parent
current = ContextVar("language", default="ru")


def enabled():
    return os.environ.get("BETTER_TOOLS_LANGUAGE") == "1"


def resolve(choice, preferred):
    if choice in ("ru", "en"):
        return choice
    # Electron sends its first preference. Browsers send a weighted list.
    best, weight = "", 0.0
    for item in preferred.split(","):
        tag, _, quality = item.strip().lower().partition(";")
        try:
            q = float(quality.strip().removeprefix("q=")) if quality else 1.0
        except ValueError:
            continue
        if weight < q <= 1:
            best, weight = tag.strip(), q
    return "ru" if best.split("-")[0] == "ru" else "en"


@lru_cache
def dictionary(folder):
    return json.loads((ROOT / folder / "locale/en.json").read_text("utf8"))


def translation_key(text, meaning):
    return f"{text}\x04{meaning}" if meaning else text


def tr(text, values=None, meaning=None):
    if current.get() == "en":
        text = dictionary("").get(translation_key(text, meaning), text)
    return text.format_map(values) if values else text


@contextmanager
def using(lang):
    token = current.set(lang)
    try:
        yield
    finally:
        current.reset(token)


def localized(fn):
    """Carry only the language to a worker, never the cancellation scope of its caller."""
    lang = current.get()

    def run(*args, **kwargs):
        with using(lang):
            return fn(*args, **kwargs)
    return run


def count(number, forms):
    words = tr(forms).split("|")
    n = abs(number)
    if len(words) == 2:
        return words[0 if n == 1 else 1]
    if 11 <= n % 100 <= 14:
        return words[2]
    return words[0 if n % 10 == 1 else 1 if 2 <= n % 10 <= 4 else 2]


class Message(str):
    """Keep the key and arguments of a shared message. Logs keep the text at creation."""
    def __new__(cls, text, values=None):
        value = super().__new__(cls, tr(text, values))
        value.key, value.values = text, values
        return value


def render(value):
    if not isinstance(value, Message):
        return value
    return tr(value.key, {k: render(v) for k, v in value.values.items()} if value.values else None)


def error_text(exc):
    return exc.args[0] if len(exc.args) == 1 and isinstance(exc.args[0], Message) else str(exc)


def mark(text):
    """A key kept in Russian until the point of display."""
    return text


tr.shared = Message
tr.mark = mark
tr.n = count


# Only static markup. Leave comments, scripts, code examples, identifiers and option values alone.
PART = re.compile(r'<!--.*?-->|<(script|code|style)\b.*?</\1>|<(\w+) translate="no">.*?</\2>|<[^>]*>|[^<]+', re.S)
ATTRIBUTE = re.compile(r'\b(title|placeholder|aria-label|alt|label)="([^"]*)"')


def translate(html, lookup):
    meaning = None

    def translated(raw):
        source = raw.strip()
        if not source:
            return raw
        key = " ".join(unescape(source).split())
        value = lookup(translation_key(key, meaning))
        return raw.replace(source, escape(value)) if value else raw

    def part(match):
        nonlocal meaning
        raw = match[0]
        if match[1] or match[2] or raw.startswith("<!--"):
            return raw
        if raw.startswith("<"):
            mark = re.search(r' data-meaning="([a-z-]+)"', raw)
            meaning = mark[1] if mark else None
            return ATTRIBUTE.sub(lambda m: f'{m[1]}="{translated(m[2])}"', raw)
        return translated(raw)

    return PART.sub(part, html)


@lru_cache(maxsize=1)
def english(template):
    words = dictionary("web")
    html = translate(template.decode(), words.get).replace('lang="ru"', 'lang="en"', 1)
    data = json.dumps(words, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return html.replace("<!--translations-->", f'<script type="application/json" id="translations">{data}</script>', 1).encode()
