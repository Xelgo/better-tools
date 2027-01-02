"""Read-only BSL method tools. All paths in a batch belong to one project."""
from collections import Counter, defaultdict
from difflib import get_close_matches
from hashlib import sha256
import json
from xml.etree.ElementTree import ParseError

from bsl_service import EXCLUDED_DIRS, _search_files, project_module
from language import tr
from module_methods import Module, comment_start, line_breaks, line_start, outline

MAX_BYTES = 128 * 1024
CONTEXT = {"наклиенте", "насервере", "насерверебезконтекста", "наклиентенасервере",
           "наклиентенасерверебезконтекста", "atclient", "atserver", "atservernocontext",
           "atclientatserver", "atclientatservernocontext"}


def normalized(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def tab_state(windows, address, text):
    # Compare the complete disk text with Monaco's LF model. Never wait under the writer lock.
    digest = sha256(normalized(text).encode()).hexdigest()
    return dict(textSha256=digest, tabs=windows.states(address, digest))


def candidates(dump, skip, needle, unread):
    """Use the editor's directory and negative-match cache. One literal hit per file suffices."""
    index = getattr(dump, "module_index", None)
    if index is None or dump.external:
        for entry in _search_files(dump, skip, True, "", "", None):
            if isinstance(entry, str):
                yield entry
            elif "unavailable" in entry:
                unread.append(entry["unavailable"])
        return

    root = dump.source_root
    if not root.is_dir() or root.resolve() != root:
        raise ValueError(tr("Каталог проекта недоступен"))
    paths = []

    def receive(checked, rel, revision, lines, state):
        if state and rel:
            unread.append(rel)
        elif any(not rare or needle in line.casefold() for _, line, rare in lines):
            paths.append(rel)
            # Never cache a literal hit as absent, even if it was only a call.
            return False

    index.search(root, set(EXCLUDED_DIRS), set(skip), needle, False, True, 1, {}, ("", "", None), receive)
    yield from paths


def describe(text, method, start, end):
    directives, annotations = [], []
    for label, full in zip(method.annotations, method.decorators):
        group = directives if label[1:].strip().casefold() in CONTEXT else annotations
        group.append(full)
    return dict(name=method.name, kind=method.kind, startLine=start, endLine=end,
                signature=text[method.declaration:method.signature_end], export=method.export,
                directives=directives, annotations=annotations)


def search(dump, skip, body):
    query, match = body["query"], body.get("match", "contains")
    offset, limit = body.get("offset", 0), body.get("limit", 100)
    if (not isinstance(query, str) or not query.strip() or match not in ("contains", "exact")
            or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 1000):
        raise ValueError(tr("Неверный запрос поиска."))
    needle = query.casefold()
    unread, exact, partial = [], [], []
    total = 0
    single = body.get("modulePath")
    paths = [single] if single is not None else sorted(candidates(dump, skip, needle, unread))
    support = dump.support
    for rel in paths:
        try:
            path = project_module(dump, rel, skip=skip) if single is not None else dump.path(rel)
            raw = path.read_bytes()
            text = raw.decode("utf-8-sig")
            if needle not in text.casefold():
                continue
            text = normalized(text)
            info = None
            for method, start, end in Module(text).numbered():
                key = method.name.casefold()
                if (needle not in key or match == "exact" and key != needle
                        or body.get("exportOnly") and not method.export):
                    continue
                total += 1
                group = exact if key == needle else partial
                if len(group) >= offset + limit:
                    continue
                if info is None:
                    info = dict(modulePath=rel, revision=sha256(raw).hexdigest())
                    if support.locked or not dump.permission(rel, support=support)[0]:
                        info["readOnly"] = True
                group.append(dict(**info, **describe(text, method, start, end)))
        except (ValueError, OSError, ParseError):
            unread.append(rel)
    page = (exact + partial)[offset:offset + limit]
    more = offset + limit < total
    result = dict(results=page, total=total, truncated=more, nextOffset=offset + limit if more else None)
    if page:
        result["hint"] = tr("Передайте в read_methods путь modulePath, имя в списке methods и revision.")
    elif not total:
        result["hint"] = tr("Проверьте проект в list_projects или поищите часть имени с match=contains.")
    if unread:
        result.update(unread=sorted(unread)[:20], unreadTotal=len(unread))
    return result


def size(data):
    return len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())


def budget(results):
    # Reserve the project envelope and the tab descriptions added by the adapter.
    return MAX_BYTES - 1024 - sum(160 * len(r.get("tabs", [])) for r in results)


def body_row(text, method, first, last, documentation, single, remaining, repeated):
    start = line_start(text, method.start)
    if text[start:method.start].strip():
        start = method.start
    elif documentation:
        above = comment_start(text, start)
        first -= line_breaks(text, above, start)
        start = above
    row = dict(name=method.name, startLine=first, endLine=last)
    # Bound temporary allocations even if one method alone exceeds the response limit.
    if method.end - start <= single:
        complete = dict(row, status="ok", source=text[start:method.end])
        length = size(complete)
        if length <= single:
            if length <= remaining:
                return complete
            return dict(row, status="not_read", next="read_module_source" if repeated else "read_methods")
    return dict(row, status="too_large", next="read_module_source")


def read_module(handler, dump, scope, item, documentation, remaining):
    path, names = item["modulePath"], item["methods"]
    result = dict(modulePath=path)

    def failed(status, hint):
        return dict(result, status=status, hint=hint, methods=[dict(name=name, status=status) for name in names])

    try:
        with handler.server.writer:
            doc = handler.query(dump, "/api/module", path)
            missing = doc.get("missing", False)
            binary = missing and (dump.root / path).with_suffix(".bin").is_file()
    except (ValueError, OSError, ParseError, IndexError):
        return failed("unread", tr("Не удалось прочитать модуль. Проверьте путь в list_modules и кодировку UTF-8."))

    text = normalized(doc["text"])
    result.update(revision=doc["revision"], readOnly=binary or not doc["support"], fileExists=not missing,
                  **tab_state(handler.server.modules, scope + path, text))
    if item.get("revision", doc["revision"]) != doc["revision"]:
        return failed("conflict", tr("Проверьте изменения и повторите read_methods с текущей revision."))
    if binary:
        return failed("unavailable", tr("Модуль закрыт. В выгрузке нет исходного текста."))
    if missing:
        return failed("missing", tr("Файл модуля ещё не создан."))

    by_name = defaultdict(list)
    spelling = {}
    try:
        for method, first, last in Module(text).numbered():
            key = method.name.casefold()
            by_name[key].append((method, first, last))
            spelling[key] = method.name
    except ValueError as error:
        return failed("parse_error", str(error) + " " + tr("Прочитайте строки через read_module_source."))

    rows = []
    result.update(status="ok", methods=rows)
    # A retry by name only helps if that name fits by itself.
    single = budget([result]) - size(dict(items=[result]))
    for name in names:
        key = name.casefold()
        if key not in by_name:
            close = get_close_matches(key, spelling, n=3, cutoff=0.5)
            rows.append(dict(name=name, status="not_found", suggestions=[spelling[k] for k in close]))
            continue
        matches = by_name[key]
        for method, first, last in matches:
            row = body_row(text, method, first, last, documentation, single, remaining, len(matches) > 1)
            rows.append(row)
            remaining -= size(row)
    return result


def fit(results):
    limit = budget(results)
    reply = dict(items=results)
    hint = tr("Для next=read_methods повторите запрос только с непрочитанными именами. Для next=read_module_source передайте modulePath, startLine и endLine.")
    used = size(reply)
    if used > limit or any("next" in row for result in results for row in result["methods"]):
        reply["hint"] = hint
        used = size(reply)
    for result in reversed(results):
        if used <= limit:
            break
        rows = result["methods"]
        counts = Counter(row["name"].casefold() for row in rows)
        for row in reversed(rows):
            if "source" not in row:
                continue
            before = size(row)
            del row["source"]
            repeated = counts[row["name"].casefold()] > 1
            row.update(status="not_read", next="read_module_source" if repeated else "read_methods")
            used += size(row) - before
            if used <= limit:
                break
    if used > limit:
        # Even the addresses of thousands of branches may not fit. Give one range per name.
        for result in results:
            unique = {}
            for row in result["methods"]:
                first = unique.setdefault(row["name"].casefold(), row)
                if "endLine" in row:
                    first.update(endLine=row["endLine"], status="not_read", next="read_module_source")
                first.pop("suggestions", None)
            result["methods"] = list(unique.values())
        if size(reply) > limit:
            raise ValueError(tr("Ответ превышает 128 КиБ. Запросите меньше имён или модулей за один раз."))
    return reply


def read(handler, dump, scope, body):
    items = body["items"]
    if (not isinstance(items, list) or not 1 <= len(items) <= 20
            or any(not isinstance(i, dict) or not isinstance(i.get("modulePath"), str)
                   or not 1 <= len(i["modulePath"]) <= 1024 or not isinstance(i.get("methods"), list)
                   or not i["methods"] or any(not isinstance(n, str) or not 1 <= len(n) <= 128 for n in i["methods"])
                   for i in items) or sum(len(i["methods"]) for i in items) > 50):
        raise ValueError(tr("Неверный формат запроса"))
    results = []
    remaining = MAX_BYTES
    for item in items:
        result = read_module(handler, dump, scope, item, body.get("includeDocumentation"), remaining)
        results.append(result)
        remaining -= size(result)
    return fit(results)


def request(handler, body):
    workspace = handler.server.workspace
    dump, rel, scope = workspace.resolve(body["path"])
    if body["action"] == "outline":
        try:
            with handler.server.writer:
                doc = handler.query(dump, "/api/module", rel)
        except OSError:
            raise ValueError(tr("Файл не найден.")) from None
        return dict(methods=outline(doc["text"]))
    if body["action"] == "search":
        return search(dump, workspace.nested(dump), body)
    if body["action"] == "read":
        return read(handler, dump, scope, body)
    raise ValueError(tr("Неверный формат запроса"))
