"""Resolve one occurrence against the sources of its own SELECT, without rewriting the query."""
import re

from usages import KIND_BY_NAME, QUERY_FIELD, REGISTERS, words

TOKEN = re.compile(r'//[^\n]*|"(?:[^"]|"")*"|&\w+|\w+|[^\s]')
SELECT = words("ВЫБРАТЬ SELECT")
FROM = words("ИЗ FROM")
JOIN = words("СОЕДИНЕНИЕ JOIN")
AS = words("КАК AS")
INTO = words("ПОМЕСТИТЬ INTO")
END = words("ОБЪЕДИНИТЬ UNION")
OUTPUT = words("УПОРЯДОЧИТЬ ORDER ИТОГИ TOTALS ИНДЕКСИРОВАТЬ INDEX")
MODIFIERS = words("РАЗРЕШЕННЫЕ ALLOWED РАЗЛИЧНЫЕ DISTINCT")
TOP = words("ПЕРВЫЕ TOP")
STOP = OUTPUT | END | words("ГДЕ WHERE СГРУППИРОВАТЬ GROUP ИМЕЮЩИЕ HAVING ДЛЯ FOR")
CLAUSES = STOP | JOIN | words("ПО ON ЛЕВОЕ ПРАВОЕ ПОЛНОЕ ВНУТРЕННЕЕ ВНЕШНЕЕ LEFT RIGHT FULL INNER OUTER")


def scope(text, pos):
    """A subquery is an opaque table in the enclosing SELECT. Do not borrow its aliases."""
    stack = [[]]
    for token in TOKEN.finditer(text):
        word = token[0]
        if word.startswith("//"):
            continue
        if word == "(":
            stack.append([])
        elif word == ")" and len(stack) > 1:
            inside = stack.pop()
            if inside and inside[0][0].casefold() in SELECT:
                if any(p == pos for _, p in inside):
                    return inside
                stack[-1].append(("()", -1))
            else:
                stack[-1].extend([("(", -1), *inside, (")", -1)])
        elif word == ";" or word.casefold() in END:
            if any(p == pos for _, p in stack[-1]):
                return stack[-1]
            stack[-1].clear()
        elif not stack[-1] and word.casefold() in ("все", "all"):
            continue
        else:
            stack[-1].append((word, token.start()))
    return stack[0] if len(stack) == 1 else []


def sources(tokens, start, pos, member):
    """Read each table, including unqualified temporary tables and virtual table parameters."""
    i = start
    while i < len(tokens) - 3:
        word = tokens[i]
        if word not in FROM | JOIN | {","}:
            if word in STOP:
                break
            i += 1
            continue
        i += 1
        first = i
        while tokens[i + 1] == ".":
            i += 2
        path = tokens[first:i + 1:2]
        kind = KIND_BY_NAME.get(path[0])
        source = None
        if kind and len(path) in (2, 3):
            source = kind.casefold() + "." + path[1]
            if len(path) == 3 and kind not in REGISTERS:
                if pos == i and member.kind == "TabularSection" and source == member.container:
                    alias = tokens[i + 1]
                    implicit = alias not in AS and (alias in CLAUSES or not alias.isidentifier())
                    yield "source", " КАК " + member.field.name if implicit else "", source
                    return
                source += ".tabularsection." + path[2]
        if first <= pos <= i:
            yield "source", "", None
            return
        i += 1
        if tokens[i] == "(":
            begin, depth = i, 1
            i += 1
            while depth and i < len(tokens) - 1:
                depth += (tokens[i] == "(") - (tokens[i] == ")")
                i += 1
            if begin < pos < i:
                yield "filter", "", source
                return
        if tokens[i] in AS:
            i += 1
        label = path[-1]
        if tokens[i] not in CLAUSES and tokens[i].isidentifier():
            if pos == i:
                yield "source", "", None
                return
            label = tokens[i]
            i += 1
        yield "table", label, source


def classify(member, before, after):
    parts = scope(before + member.field.name + after, len(before))
    pos = next((i for i, (_, p) in enumerate(parts) if p == len(before)), None)
    if not parts:
        return QUERY_FIELD
    if pos is None:
        return None  # Comment, quoted string or parameter.
    raw = [word for word, _ in parts]
    tokens = [w.casefold() for w in raw] + ["", "", ""]
    if tokens[pos - 1] in AS | INTO | {"&"} or tokens[pos + 1] == "(" and tokens[pos - 1] != ".":
        return None
    start = next((i for i, word in enumerate(tokens) if word in FROM), None)
    if start is None or tokens[0] not in SELECT:
        return QUERY_FIELD
    left = pos
    while left >= 2 and tokens[left - 1] == ".":
        left -= 2
    path = tokens[left:pos:2]
    if any(word in OUTPUT for word in tokens[start:pos]):
        return QUERY_FIELD
    tables = []
    for role, label, source in sources(tokens, start, pos, member):
        if role == "source":
            return ("запрос", label) if source else None
        if role == "filter":
            tables = [("", source)]
            break
        tables.append((label, source))
    qualified = path and any(name == path[0] for name, _ in tables)
    if qualified:
        tables = [(name, table) for name, table in tables if name == path[0]]
        path = path[1:]
    if not path and not qualified and tokens[pos + 1] == "." and any(name == member.old for name, _ in tables):
        return None
    if len(tables) != 1:
        return QUERY_FIELD
    source = member.follow(tables[0][1], path)
    if source != member.container:
        return None if source else QUERY_FIELD
    if pos < start:
        last = pos
        while tokens[last + 1] == "." and tokens[last + 2].isidentifier():
            last += 2
        if tokens[last + 1] in AS:
            return "запрос"
        if tokens[:pos].count("(") != tokens[:pos].count(")"):
            return QUERY_FIELD
        first = 1
        while tokens[first] in MODIFIERS | TOP:
            first += 2 if tokens[first] in TOP else 1
        if (left == first or tokens[left - 1] == ",") and tokens[last + 1] in FROM | INTO | {","}:
            if last > pos and not re.fullmatch(r"(?:\s*\.\s*\w+)+", after[:parts[last][1] + len(raw[last]) - len(before) - len(member.old)]):
                return QUERY_FIELD
            name = "".join(raw[left + (2 if qualified else 0):last + 1:2])
            return "запрос", " КАК " + name
        # A nested selection, a longer path or another expression may have its own result name.
        if tokens[pos + 1] == "." or tokens[pos + 1].isidentifier():
            return QUERY_FIELD
    return "запрос"
