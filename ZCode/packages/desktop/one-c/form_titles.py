"""Localized decoration titles. Revision-local edits preserve untouched XML bytes."""

import re
from xml.etree.ElementTree import ParseError

from metadata import object_path, xml


def languages(dump, raw, changes=None):
    """Offer languages declared in either project, including unborrowed translations."""
    result = {}
    if changes is not None and not any(isinstance(key, str) and "@Title:" in key for key in changes):
        return result
    if b"Decoration" not in raw and b"ExtendedTooltip" not in raw:
        return result
    for source in (dump, getattr(dump, "base_dump", None)):
        if not source or source.external:
            continue
        try:
            cfg = xml(source.path("Configuration.xml"))
        except (OSError, ValueError, ParseError, LookupError):
            continue
        for language in cfg.iterfind("Configuration/ChildObjects/Language"):
            name = language.text or ""
            if not name.isidentifier():
                continue
            try:
                descriptor = xml(source.path(object_path("Language", name)))
            except (OSError, ValueError, ParseError, LookupError):
                continue
            code = descriptor.findtext("Language/Properties/LanguageCode", "")
            if valid_code(code):
                result.setdefault(code, name)
    return result


def valid_code(code):
    return re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,31}", code or "")


def translations(field):
    """Return simple language leaves, or None for unsupported structures."""
    result = {}
    if field is None:
        return result
    if (field.attrib.keys() - {"formatted"} or field.get("formatted", "false") not in ("true", "false")
            or (field.text or "").strip()):
        return None
    for item in field:
        if (item.tag != "item" or item.attrib or [part.tag for part in item] != ["lang", "content"]
                or (item.text or "").strip() or (item.tail or "").strip()
                or any(part.attrib or len(part) or (part.tail or "").strip() for part in item)):
            return None
        code = item[0].text
        if not valid_code(code) or code in result:
            return None
        result[code] = item[1]
    return result


def update(fragment, mode, content):
    """Change only the start tag and append missing languages before the closing tag."""
    opening = re.match(rb"""<([^\s/>]+)(?:"[^"]*"|'[^']*'|[^"'>])*>""", fragment)
    start = opening[0]
    if mode:
        pattern = rb"""(\sformatted\s*=\s*["'])(true|false)(["'])"""
        start, count = re.subn(pattern, rb"\g<1>" + mode.encode() + rb"\g<3>", start, count=1)
        if not count:
            pos = opening.end(1)
            start = start[:pos] + b' formatted="' + mode.encode() + b'"' + start[pos:]
    rest = fragment[opening.end():]
    if content:
        if start.endswith(b"/>"):
            return start[:-2] + b">" + content + b"</" + opening[1] + b">"
        body, end = rest.rsplit(b"</", 1)
        rest = body.rstrip() + content + b"</" + end
    return start + rest
