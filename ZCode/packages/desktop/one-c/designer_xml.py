"""Wire format of newly generated Designer XML fragments and Ext documents."""

import re
from xml.sax.saxutils import quoteattr

from data_types import NAMESPACES
from xml_profiles import PROFILES, active

_NAMESPACES = NAMESPACES | {
    "dcscom": "http://v8.1c.ru/8.1/data-composition-system/common",
    "dcssch": "http://v8.1c.ru/8.1/data-composition-system/schema",
    **{key: uri for profile in PROFILES for key, (uri, _) in profile.namespaces.items()},
    "style": "http://v8.1c.ru/8.1/data/ui/style",
    "sys": "http://v8.1c.ru/8.1/data/ui/fonts/system",
    "web": "http://v8.1c.ru/8.1/data/ui/colors/web",
    "win": "http://v8.1c.ru/8.1/data/ui/colors/windows",
    "xr": "http://v8.1c.ru/8.3/xcf/readable",
    "xsi": "http://www.w3.org/2001/XMLSchema-instance",
}


def formatted(content, level):
    # Generated fragments only. Keep scalar text (including newlines) intact.
    content = re.sub(r"<([A-Za-z:]+)></\1>", r"<\1/>", content)
    parts = re.split(r"(?<=>)(?=<)", content)
    lines = []
    depth = level
    for part in parts:
        if part.startswith("</"):
            depth -= 1
        lines.append(("\t" * depth if lines else "") + part)
        if not part.startswith("</") and not part.endswith("/>") and "</" not in part:
            depth += 1
    return "\r\n".join(lines)


def namespaces(prefixes, version):
    excluded = {key for p in PROFILES[len(active(version)):] for key in p.namespaces}
    return "".join(
        f' xmlns:{prefix}="{_NAMESPACES[prefix]}"' for prefix in prefixes.split() if prefix not in excluded
    )


def ext_xml(tag, uri, prefixes, body, version, *, versioned=False):
    attrs = namespaces(prefixes, version)
    if versioned:
        attrs += f" version={quoteattr(version)}"
    content = f'<{tag} xmlns="{uri}"{attrs}>{body}</{tag}>'
    return ('<?xml version="1.0" encoding="UTF-8"?>\r\n' + formatted(content, 0)).encode("utf-8-sig")
