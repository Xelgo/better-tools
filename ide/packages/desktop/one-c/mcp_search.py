"""Paged MCP searches of saved modules. The IDE panel keeps its streaming protocol."""
from contextlib import nullcontext
from xml.etree.ElementTree import ParseError

from bsl_service import literal_pattern, search_code
from language import tr
from mcp_methods import candidates, normalized
import mcp_regex
from metadata import external_object
from module_methods import Module, TOKEN
from module_slots import SLOTS
from object_kinds import plural
from projects import prefix

FLAGS = {"regex", "wholeWord", "skipComments", "includeExtensions"}
OPTIONS = FLAGS | {"contextLines", "offset", "output", "objects", "moduleTypes", "modulePath"}
KINDS = {plural(kind).casefold(): kind.casefold() for kind in SLOTS}
WIDTH = 240


def validate(body):
    if len(body["query"]) > 512:
        raise ValueError(tr("Проверьте область поиска и длину строки (до 512 знаков)"))
    offset, context = body.get("offset", 0), body.get("contextLines", 0)
    if (type(offset) is not int or offset < 0 or type(context) is not int or not 0 <= context <= 5
            or body.get("output", "matches") not in ("matches", "count", "files")
            or any(type(body.get(key, False)) is not bool for key in FLAGS | {"caseSensitive"})):
        raise ValueError(tr("Неверный запрос поиска."))
    for key in ("objects", "moduleTypes"):
        values = body.get(key, [])
        if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
            raise ValueError(tr("Неверный запрос поиска."))
    if not isinstance(body.get("modulePath", ""), str):
        raise ValueError(tr("Недопустимый путь модуля"))


def module_type(parts):
    stem = parts[-1].removesuffix(".bsl")
    if stem != "module":
        return stem.removesuffix("module")
    if parts[-3:-1] == ["ext", "form"]:
        return "form"
    return KINDS.get(parts[0], "module").removesuffix("module")


def owner_names(parts, external, dump):
    if external:
        kind, name = external
        i = 1
    elif parts[0] == "ext":
        yield "configuration"
        props = dump.preview_configuration().properties
        if props is not None:
            yield "configuration." + props.findtext("Name", "").casefold()
        return
    elif len(parts) >= 2 and parts[0] in KINDS:
        kind, name = KINDS[parts[0]], parts[1]
        i = 2
    else:
        return
    yield kind
    owner = kind + "." + name
    yield owner
    while i + 1 < len(parts) and parts[i] in KINDS:
        kind = KINDS[parts[i]]
        yield kind
        owner += "." + kind + "." + parts[i + 1]
        yield owner
        i += 2


def selector(dump, body):
    path = body.get("modulePath", "").replace("\\", "/").casefold()
    types = {t.casefold().removesuffix("module") for t in body.get("moduleTypes", [])}
    objects = {name.casefold() for name in body.get("objects", [])}
    external = None
    if objects and dump.external:
        obj = external_object(dump.path(dump.external))
        external = obj.tag.casefold(), obj.findtext("Properties/Name").casefold()

    def selected(rel):
        folded = rel.casefold()
        if path not in folded:
            return False
        parts = folded.split("/")
        return ((not types or module_type(parts) in types)
                and (not objects or not objects.isdisjoint(owner_names(parts, external, dump))))

    return selected


def without_comment(line):
    if "//" in line:
        # TOKEN normally consumes an entire preprocessor directive, including its comment.
        for token in TOKEN.finditer(line.replace("#", " ")):
            if token[0].startswith("//"):
                return line[:token.start()]
    return line


def literal(query, sensitive, whole):
    normalize = (lambda s: s) if sensitive else str.casefold
    needle = normalize(query)
    pattern = literal_pattern(query, needle, whole)

    def find(lines):
        hits = []
        for i, line in enumerate(lines):
            folded = normalize(line)
            if needle not in folded:
                continue
            hit = pattern.search(folded)
            if hit:
                start = hit.start()
                if len(folded) != len(line):
                    # Case folding can expand a single letter (e.g. ß).
                    start = next(j for j, pos in enumerate(_folded_offsets(line)) if pos >= start)
                hits.append((i, start))
        return hits

    return find


def _folded_offsets(line):
    length = 0
    for char in line:
        length += len(char.casefold())
        yield length - 1


def excerpt(line, column):
    start = max(0, min(column - 70, len(line) - WIDTH))
    end = start + WIDTH
    return ("…" if start else "") + line[start:end] + ("…" if end < len(line) else "")


def rows(text, lines, hits, first, last, context):
    # Give shared context to the earlier page, but never consume the next hit.
    start = min(hits[first][0], hits[first - 1][0] + context + 1) if first else 0
    try:
        methods = iter(Module(text).methods)
    except ValueError:
        methods = iter(())
    method = next(methods, None)
    result = []
    line, position = 0, 0
    for index in range(first, last):
        i, column = hits[index]
        following = hits[index + 1][0] if index + 1 < len(hits) else len(lines)
        end = min(following, i + context + 1)
        while line < i:
            position += len(lines[line]) + 1
            line += 1
        while method and method.end <= position + column:
            method = next(methods, None)
        for j in range(max(start, i - context), end):
            row = dict(line=j + 1, text=excerpt(lines[j], column if j == i else 0))
            result.append(row)
            if j == i:
                row["match"] = True
                if method and method.start <= position + column:
                    row["method"] = method.name
        start = end
    return result


def inventory(projects, body, unread, check):
    # Apply narrow path filters before reading files. A regex has no mandatory literal.
    needle = None if body.get("regex") or body.get("modulePath") else body["query"].casefold()
    locked = []
    for name, dump, skip in projects:
        selected = selector(dump, body)
        missed = []
        support = dump.support
        paths = candidates(dump, skip, needle, missed, check, partial=True)
        for rel, _ in sorted(paths):
            check()
            if not selected(rel):
                continue
            if body.get("output") != "count" and (support.locked or not dump.permission(rel, support=support)[0]):
                locked.append((name, dump, rel, True))
            else:
                yield name, dump, rel, False
        for path in missed:
            if path.endswith("/") or selected(path):
                unread.append((name, path))
    yield from locked


def collect(projects, body, find, check):
    output = body.get("output", "matches")
    offset, limit = body.get("offset", 0), body.get("limit", 100)
    context = body.get("contextLines", 0)
    results, unread = [], []
    total = files = 0
    for project, dump, rel, locked in inventory(projects, body, unread, check):
        check()
        try:
            text = normalized(dump.path(rel).read_bytes().decode("utf-8-sig"))
        except (OSError, ValueError, ParseError):
            unread.append((project, rel))
            continue
        lines = text.split("\n")
        hits = find([without_comment(s) for s in lines] if body.get("skipComments") else lines)
        if not hits:
            continue
        files += 1
        count = 1 if output == "files" else len(hits)
        first, last = max(0, offset - total), min(count, offset + limit - total)
        total += count
        if output == "count" or first >= last:
            continue
        group = dict(modulePath=rel, count=len(hits))
        if body.get("includeExtensions"):
            group["projectName"] = project
        if locked:
            group["readOnly"] = True
        if output == "matches":
            group["lines"] = rows(text, lines, hits, first, last, context)
        results.append(group)
    reply = dict(total=total)
    if output == "count":
        reply["files"] = files
    else:
        more = offset + limit < total
        reply.update(results=results, truncated=more, nextOffset=offset + limit if more else None)
    if unread:
        missing = [dict(projectName=name, path=path) if body.get("includeExtensions") else path
                   for name, path in sorted(unread)[:20]]
        reply.update(incomplete=True, unread=missing, unreadTotal=len(unread))
    return reply


def search(projects, body, check):
    validate(body)
    args = body["query"], body.get("caseSensitive", False), body.get("wholeWord", False)
    with mcp_regex.matcher(*args) if body.get("regex") else nullcontext(literal(*args)) as find:
        return collect(projects, body, find, check)


def request(handler, body):
    workspace = handler.server.workspace
    dump, _, scope = workspace.resolve(body.get("path", "Configuration.xml"))
    query, sensitive = body["query"], body.get("caseSensitive", False)
    if OPTIONS.isdisjoint(body):
        return search_code(dump, query, sensitive, body.get("limit", 100), workspace.nested(dump))

    def check():
        if handler.gone():
            raise ConnectionAbortedError

    with workspace.guard:
        available = workspace.state["projects"]
        owner = workspace.require(available, scope[1:-1] if scope else "main")
        projects = [(owner["label"], dump, workspace.nested(dump))]
        if body.get("includeExtensions") and owner["kind"] == "configuration":
            for p in available:
                if p["kind"] == "extension" and p.get("owner") == owner["id"]:
                    extension, _, _ = workspace.resolve(prefix(p["id"]) + "Configuration.xml")
                    projects.append((p["label"], extension, workspace.nested(extension)))
    try:
        return search(projects, body, check)
    except ConnectionAbortedError:
        return None
