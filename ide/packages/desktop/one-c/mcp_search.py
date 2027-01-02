"""Paged MCP searches of saved modules. The IDE panel keeps its streaming protocol."""
from contextlib import nullcontext
import re
from xml.etree.ElementTree import ParseError

from bsl_service import literal_pattern, search_code
from language import tr
from mcp_methods import MAX_BYTES, candidates, normalized, size
import mcp_regex
from metadata import external_object
from module_methods import Module, TOKEN
from module_slots import ROOT_MODULES, SLOTS
from object_kinds import KINDS as SINGULAR, LABELS, plural
from projects import prefix

FLAGS = {"regex", "wholeWord", "skipComments", "includeExtensions"}
OPTIONS = FLAGS | {"contextLines", "offset", "output", "objects", "moduleTypes", "modulePath"}
KINDS = {plural(kind).casefold(): kind for kind in SLOTS}
OWNERS = dict(SINGULAR, Configuration="Конфигурация", ExternalReport="Внешний отчёт",
              ExternalDataProcessor="Внешняя обработка", Form="Форма", Command="Команда", Recalculation="Перерасчёт")
OBJECT_KINDS = sorted(set(SLOTS) | {"Configuration", "ExternalReport", "ExternalDataProcessor"})
TYPES = {stem.removesuffix("Module") for stem in ROOT_MODULES.values()}
TYPES.update((kind if slot == "Module" else slot.split("/")[0]).removesuffix("Module")
             for kind, slots in SLOTS.items() for slot in slots)
MODULE_TYPES = {name.casefold(): name if name[:2].isupper() else name[0].lower() + name[1:] for name in TYPES}
WIDTH = 240


def kind_key(value):
    return value.casefold().replace("ё", "е").replace(" ", "").replace("-", "")


ALIASES = {kind_key(label): kind.casefold() for kind in OBJECT_KINDS
           for label in (kind, plural(kind), OWNERS[kind], LABELS.get(kind, kind))}


def object_key(value):
    parts = value.casefold().split(".")
    if ((len(parts) > 1 and len(parts) % 2) or not all(parts)
            or any(kind_key(kind) not in ALIASES for kind in parts[::2])):
        raise ValueError(tr('objects — неверный вид или имя "{value}". Пример полного имени — Document.Заказ. '
                            'Допустимые виды — {kinds}.', dict(value=value, kinds=", ".join(OBJECT_KINDS))))
    parts[::2] = [ALIASES[kind_key(kind)] for kind in parts[::2]]
    return ".".join(parts)


def single_line(query):
    if "\n" in query or "\r" in query:
        raise ValueError(tr("Поиск идёт по строкам. Уберите перевод строки из query."))


def validate(body):
    single_line(body["query"])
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
    for value in body.get("moduleTypes", []):
        if value.casefold().removesuffix("module") not in MODULE_TYPES:
            raise ValueError(tr('moduleTypes — неизвестный вид "{value}". Допустимые значения — {types}.',
                                dict(value=value, types=", ".join(sorted(MODULE_TYPES.values())))))


def module_type(parts):
    stem = parts[-1].removesuffix(".bsl")
    if stem != "module":
        return stem.removesuffix("module")
    if parts[-3:-1] == ["ext", "form"]:
        return "form"
    return KINDS.get(parts[0], "Module").removesuffix("Module").casefold()


def owner_names(parts, external, dump):
    if external:
        kind, name = external
        i = 1
    elif parts[0].casefold() == "ext":
        yield "Configuration"
        props = dump.preview_configuration().properties
        if props is not None:
            yield "Configuration." + props.findtext("Name", "")
        return
    elif len(parts) >= 2 and parts[0].casefold() in KINDS:
        kind, name = KINDS[parts[0].casefold()], parts[1]
        i = 2
    else:
        return
    yield kind
    owner = kind + "." + name
    yield owner
    while i + 1 < len(parts) and parts[i].casefold() in KINDS:
        kind = KINDS[parts[i].casefold()]
        yield kind
        owner += "." + kind + "." + parts[i + 1]
        yield owner
        i += 2


class Filters:
    def __init__(self, body):
        self.path = body.get("modulePath", "").replace("\\", "/").casefold()
        self.types = {t.casefold().removesuffix("module") for t in body.get("moduleTypes", [])}
        self.objects = {object_key(name): name for name in body.get("objects", [])}
        self.unseen = set(self.objects)
        self.active = bool(self.path or self.types or self.objects)
        self.matched = False
        self.examples = []

    def selector(self, dump):
        external = None
        if self.objects and dump.external:
            obj = external_object(dump.path(dump.external))
            external = obj.tag, obj.findtext("Properties/Name")

        def selected(rel):
            if not self.active:
                return True
            folded = rel.casefold()
            slot = module_type(folded.split("/"))
            names = list(owner_names(rel.split("/"), external, dump)) if self.objects else []
            if len(self.examples) < 3:
                example = [rel]
                if names:
                    example.append("objects=" + names[-1])
                if self.types and slot in MODULE_TYPES:
                    example.append("moduleTypes=" + MODULE_TYPES[slot])
                self.examples.append(" ".join(example))
            if self.objects:
                found = self.objects.keys() & {name.casefold() for name in names}
                if not found:
                    return False
                self.unseen.difference_update(found)
            if self.path not in folded or self.types and slot not in self.types:
                return False
            self.matched = True
            return True

        return selected

    def hint(self, body):
        if not self.active or self.matched and not self.unseen:
            return ""
        filters = []
        for key in ("objects", "moduleTypes", "modulePath"):
            if key in body:
                values = body[key]
                if key == "objects" and self.unseen:
                    values = [self.objects[k] for k in sorted(self.unseen)]
                filters.append(f"{key}=" + (values if isinstance(values, str) else ", ".join(values))[:512])
        return tr("Фильтрам {filters} не соответствует ни один доступный модуль. "
                  "Проверьте пути в list_modules. {examples}",
                  dict(filters=", ".join(filters), examples=", ".join(self.examples)[:1024])).strip()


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

    def find(lines, module):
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
        result = []
        for j in range(max(start, i - context), end):
            row = dict(line=j + 1, text=excerpt(lines[j], column if j == i else 0))
            result.append(row)
            if j == i:
                row["match"] = True
                if method and method.start <= position + column:
                    row["method"] = method.name
        start = end
        yield result


def inventory(projects, body, filters, unread, check):
    # A negative text index cannot tell an unknown filter from a module with no hits.
    needle = None if body.get("regex") or filters.active else body["query"].casefold()
    locked = []
    for index, (name, dump, skip) in enumerate(projects):
        if dump is None:
            unread.append((name, "./"))
            continue
        missed = []
        try:
            selected = filters.selector(dump)
            support = dump.support
            candidates_by_path = sorted(candidates(dump, skip, needle, missed, check, partial=True))
            paths = [rel for rel, _ in candidates_by_path if selected(rel)]
            for path in missed:
                if path.endswith("/") or selected(path):
                    unread.append((name, path))
        except ConnectionAbortedError:
            raise
        except (OSError, ValueError, ParseError):
            if not index:
                raise
            unread.append((name, "./"))
            continue
        for rel in paths:
            check()
            if body.get("output") != "count" and (support.locked or not dump.permission(rel, support=support)[0]):
                locked.append((name, dump, rel, True))
            else:
                yield name, dump, rel, False
    yield from locked


def collect(projects, body, filters, find, check):
    output = body.get("output", "matches")
    offset, limit = body.get("offset", 0), body.get("limit", 100)
    context = body.get("contextLines", 0)
    page, unread = [], []
    remaining = MAX_BYTES
    total = files = 0
    for project, dump, rel, locked in inventory(projects, body, filters, unread, check):
        check()
        try:
            text = normalized(dump.path(rel).read_bytes().decode("utf-8-sig"))
        except (OSError, ValueError, ParseError):
            unread.append((project, rel))
            continue
        lines = text.split("\n")
        hits = find([without_comment(s) for s in lines] if body.get("skipComments") else lines, rel)
        if not hits:
            continue
        files += 1
        count = 1 if output == "files" else len(hits)
        first, last = max(0, offset - total), min(count, offset + limit - total)
        total += count
        if output == "count" or first >= last or remaining <= 0:
            continue
        group = dict(modulePath=rel, count=len(hits))
        if body.get("includeExtensions"):
            group["projectName"] = project
        if locked:
            group["readOnly"] = True
        chunks = (None,)
        if output == "matches":
            group["lines"] = []
            chunks = rows(text, lines, hits, first, last, context)
        # Keep a hit and its context together. The exact envelope is known only after the scan.
        cost = size(group) + bool(page)
        for chunk in chunks:
            if chunk:
                # Replace the empty array for the first hit, then add a comma between hits.
                cost += size(chunk) - (2 if cost else 1)
            remaining -= cost
            if remaining < 0:
                break
            page.append((group, chunk, cost))
            cost = 0
    return finish(body, filters, page, unread, total, files)


def finish(body, filters, page, unread, total, files):
    reply = dict(total=total)
    hints = [filters.hint(body)]
    if body.get("regex") and re.search(r"(?<!\\)(?:\\\\)*\\[rn]", body["query"]):
        hints.append(tr("Поиск идёт по строкам. Регулярное выражение не видит переводы строк."))
    if any(hints):
        reply["hint"] = " ".join(filter(None, hints))
    if unread:
        missing = [dict(projectName=name, path=path) if body.get("includeExtensions") else path
                   for name, path in sorted(unread, key=lambda pair: (pair[1] != "./", pair))[:20]]
        reply.update(incomplete=True, unread=missing, unreadTotal=len(unread))
    count_only = body.get("output") == "count"
    if count_only:
        reply["files"] = files
    else:
        results = []
        reply.update(results=results, truncated=False, nextOffset=None)
    # Reserve the adapter's project field and the numeric cursor.
    remaining = MAX_BYTES - 64 - size(reply)
    if remaining < 0:
        raise ValueError(tr("Ответ превышает 128 КиБ. Уточните фильтры поиска."))
    if count_only:
        return reply
    cursor = body.get("offset", 0)
    for group, chunk, cost in page:
        if cost > remaining:
            break
        remaining -= cost
        if not results or results[-1] is not group:
            results.append(group)
        if chunk:
            group["lines"].extend(chunk)
        cursor += 1
    if cursor < total:
        if not results:
            raise ValueError(tr("Ответ превышает 128 КиБ. Уточните фильтры поиска."))
        reply.update(truncated=True, nextOffset=cursor)
    return reply


def search(projects, body, check):
    validate(body)
    filters = Filters(body)
    args = body["query"], body.get("caseSensitive", False), body.get("wholeWord", False)
    with mcp_regex.matcher(*args) if body.get("regex") else nullcontext(literal(*args)) as find:
        return collect(projects, body, filters, find, check)


def request(handler, body):
    workspace = handler.server.workspace
    dump, _, scope = workspace.resolve(body.get("path", "Configuration.xml"))
    query, sensitive = body["query"], body.get("caseSensitive", False)
    if OPTIONS.isdisjoint(body):
        single_line(query)
        return search_code(dump, query, sensitive, body.get("limit", 100), workspace.nested(dump))

    def check():
        if handler.gone():
            raise ConnectionAbortedError

    with workspace.guard:
        available = workspace.state["projects"]
        owner = workspace.require(available, scope[1:-1] if scope else "main")
        projects = [(owner["label"], dump, workspace.nested(dump))]
        if body.get("includeExtensions"):
            if owner["kind"] != "configuration":
                raise ValueError(tr("Для includeExtensions укажите в projectName имя конфигурации."))
            for p in available:
                if p["kind"] == "extension" and p.get("owner") == owner["id"]:
                    try:
                        extension, _, _ = workspace.resolve(prefix(p["id"]) + "Configuration.xml")
                    except (OSError, ValueError, ParseError):
                        extension = None
                    projects.append((p["label"], extension, workspace.nested(extension) if extension else ()))
    try:
        return search(projects, body, check)
    except ConnectionAbortedError:
        return None
