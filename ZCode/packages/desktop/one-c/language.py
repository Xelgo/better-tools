"""Localize the bundled template before serving it. No project data enters this module."""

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


def _(text, **values):
    if current.get() == "en":
        text = dictionary("").get(text, text)
    return text.format_map(values) if values else text


# Only static markup. Leave comments, scripts, code examples, identifiers and option values alone.
PART = re.compile(r'<!--.*?-->|<(script|code|style)\b.*?</\1>|<(\w+) translate="no">.*?</\2>|<[^>]*>|[^<]+', re.S)
ATTRIBUTE = re.compile(r'\b(title|placeholder|aria-label|alt|label)="([^"]*)"')


def translate(html, lookup):
    def translated(raw):
        source = raw.strip()
        if not source:
            return raw
        key = " ".join(unescape(source).split())
        value = lookup(key)
        return raw.replace(source, escape(value)) if value else raw

    def part(match):
        raw = match[0]
        if match[1] or match[2] or raw.startswith("<!--"):
            return raw
        if raw.startswith("<"):
            return ATTRIBUTE.sub(lambda m: f'{m[1]}="{translated(m[2])}"', raw)
        return translated(raw)

    return PART.sub(part, html)


@lru_cache(maxsize=1)
def english(template):
    words = dictionary("web")
    html = translate(template.decode(), words.get).replace('lang="ru"', 'lang="en"', 1)
    data = json.dumps(words, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return html.replace("<!--translations-->", f'<script type="application/json" id="translations">{data}</script>', 1).encode()
