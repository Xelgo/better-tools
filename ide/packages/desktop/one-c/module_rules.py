"""Own checks of BSL modules for what BSL Analyzer does not report. In doubt a rule stays silent."""
from language import tr
import re
from bisect import bisect_left, bisect_right
from module_methods import DIRECTIVES, ENDINGS, ENDS, EOL, TOKEN, Module
from module_slots import FORM_METHODS, builtin_methods
from form_method_calls import calls as form_calls

CODES = ("QueryParameterNotSet", "AwaitOutsideAsync", "BuiltinMethodConflict", "FormDataObjectMethod")
# Between two words. Each comment goes up to its line end, so there is only one way to read it.
GAP = r"(?:\s|//[^\r\n]*[\r\n])+"
# What a method must contain to be worth reading.
QUERY = rf"(?:Новый|New){GAP}(?:Запрос|Query)"
AWAIT = r"Ждать|Await"
SUBJECT = re.compile(rf"\b(?:{QUERY}|{AWAIT})\b", re.I)
QUERY_ONLY = re.compile(rf"\b{QUERY}\b", re.I)
AWAIT_ONLY = re.compile(rf"\b(?:{AWAIT})\b", re.I)
# The first and the last line of a method. A line inside a string starts with "|" and cannot look like them.
BORDER = re.compile(rf"""[\r\n][ \t]*(?:(?P<first>(?:&\w+[ \t]+)?(?:(?:Асинх|Async){GAP})?
    (?:Процедура|Функция|Procedure|Function))|КонецПроцедуры|КонецФункции|EndProcedure|EndFunction)\b""", re.I | re.X)
# The text of a query as it stands in the module: its quotes are doubled. A brace starts the report extension.
QUERY_TEXT = re.compile(r'//[^\r\n]*|""(?:[^"]|"""")*""|&(?P<name>[^\W\d]\w*)|(?P<unknown>["{])')
NEW, QUERY = {"новый", "new"}, {"запрос", "query"}
TEXT, SET = {"текст", "text"}, {"установитьпараметр", "setparameter"}
RUN = {"выполнить", "execute", "выполнитьпакет", "executebatch"}
TEMP_TABLES = {"менеджервременныхтаблиц", "temptablesmanager"}
# Code from a string may use any variable of the method.
DYNAMIC = {"выполнить", "execute", "вычислить", "eval"}
LOOP, LOOP_END = {"цикл", "do"}, {"конеццикла", "enddo"}
# What stands before a statement. After anything else "Запрос.Текст = ..." is a comparison.
BEFORE = set("; ) : # экспорт export тогда then иначе else попытка try исключение except".split())

ASYNC, AWAIT = {"асинх", "async"}, {"ждать", "await"}
# "Ждать" is not a reserved word. Before these it is a name, before any other word only the operator.
AFTER_NAME = ENDS | set("""и and или or тогда then цикл do по to из in экспорт export иначеесли elsif иначе else
    конецесли endif конеццикла enddo исключение except конецпопытки endtry""".split())
NON_STATEMENTS = AFTER_NAME | ENDINGS.keys() | ASYNC


def guarded_lines(text):
    """A conditional branch may never compile in this method's environments."""
    depth = 0
    for line, value in enumerate(EOL.split(text)):
        if directive := re.match(r"[ \t]*#[ \t]*(\w+)", value):
            kind, action = DIRECTIVES.get(directive[1].casefold(), (None, None))
            if kind in ("if", "delete"):
                depth += (action == "open") - (action == "close")
        if depth:
            yield line


def patched_methods(text, starts):
    # An extension can replace the loop header and leave the break outside the patch.
    patches = [m.start() for m in re.finditer(r"(?<![^\r\n])[ \t]*#[ \t]*(?:удаление|вставка|delete|insert)\b", text, re.I)]
    if not patches:
        return set()
    try:
        methods = Module(text).methods
    except ValueError:
        return range(len(starts))  # Broken method boundaries.
    lines = set()
    for method in methods:
        if bisect_left(patches, method.start) < bisect_left(patches, method.end):
            lines.update(range(bisect_right(starts, method.start) - 1, bisect_right(starts, method.end)))
    return lines


def compile_errors(text, items):
    """Raise only definite errors before applying the user's severity overrides."""
    candidates = [d for d in items if (d.get("code"), d.get("severity")) in
                  (("SemicolonPresence", 3), ("MisplacedLoopControl", 2))]
    if not candidates:
        return
    # Match LSP UTF-16 columns without rescanning the line for each finding.
    text = re.sub(r"[\U00010000-\U0010ffff]", "  ", text)
    starts = [0, *(match.end() for match in EOL.finditer(text))]
    guarded = set(guarded_lines(text)) if "#" in text else set()
    patched = patched_methods(text, starts) if "#" in text and any(
        d["code"] == "MisplacedLoopControl" for d in candidates) else ()
    for item in candidates:
        end = item["range"].get("end")
        if not end or not 0 <= end["line"] < len(starts) or end["line"] in guarded:
            continue
        if item["code"] == "SemicolonPresence":
            # The same rule covers an optional terminator at the end of a block.
            offset = starts[end["line"]] + end["character"]
            following = next((m[0] for m in TOKEN.finditer(text, offset) if not m[0].startswith("//")), "")
            if not following.isidentifier() or following.casefold() in NON_STATEMENTS:
                continue
        elif end["line"] in patched:
            continue
        item["severity"] = 1


class Query:
    def __init__(self):
        self.created, self.executed, self.texts, self.given = 0, False, [], set()

    def use(self, text, tokens, words, i):
        """Remember a known use of the variable. False: anything else, which may change the query."""
        after = words[i + 1:i + 6] + [""] * 5
        statement, member = words[i - 1] in BEFORE, after[1] if after[0] == "." else ""
        if member in SET and after[2:5] == ["(", '"', ","]:
            self.given.add(text[tokens[i + 4].start + 1:tokens[i + 4].end - 1].strip().casefold())
        elif member in RUN and after[2:4] == ["(", ")"]:
            self.executed = True
        elif statement and member in TEXT and after[2] == "=":
            return self.literal(text, tokens, words, i + 4, [";"])
        elif statement and after[0] == "=" and after[1] in NEW and after[2] in QUERY:
            self.created += 1
            return after[3] == ";" or after[3:5] == ["(", ")"] or (
                after[3] == "(" and self.literal(text, tokens, words, i + 5, [")", ";"]))
        else:
            return member in TEMP_TABLES
        return True

    def literal(self, text, tokens, words, first, ending):
        """One string, which may continue on the next lines with "|"."""
        last = first
        while words[last:last + 1] == ['"'] and (text[tokens[last].start] == "|") == (last > first):
            last += 1
        if last == first or words[last:last + len(ending)] != ending:
            return False
        self.texts.append((tokens[first].start + 1, tokens[last - 1].end - 1))
        return True

    def missing(self, text):
        """Positions of the parameters without a value, the first place of each."""
        if self.created != 1 or len(self.texts) != 1 or not self.executed:
            return
        found = {}
        for match in QUERY_TEXT.finditer(text, *self.texts[0]):
            if match["unknown"]:
                return
            if match["name"] and match["name"].casefold() not in self.given:
                found.setdefault(match["name"].casefold(), match)
        yield from found.values()


def methods(text, subject=SUBJECT):
    """Position, tokens and module variables of each method with a subject. Reading all of a huge module takes seconds."""
    subjects = [match.start() for match in subject.finditer(text)]
    # The added line end makes a border out of the first line too, and its position that of the next character in text.
    borders = [*BORDER.finditer("\n" + text)] if subjects else []
    # Two methods on one line, a missing end or a header in branches of "#Если": the borders are not certain.
    if [bool(match["first"]) for match in borders] != [True, False] * (len(borders) // 2):
        return
    shared = {match.group().casefold() for match in TOKEN.finditer(text, 0, borders[0].start())} if borders else set()
    for first, last in zip(borders[::2], borders[1::2]):
        start, end = first.start(), last.end() - 1
        if bisect_left(subjects, start) < bisect_left(subjects, end):
            yield start, Module(text[start:end]), shared


def unset_parameters(module, shared):
    """Linear in the size of the module: each method is read once for all its queries."""
    text = module.text
    for method in module.methods:
        first, last = (bisect_left(module.tokens, pos, key=lambda t: t.start) for pos in (method.start, method.end))
        tokens = module.tokens[first:last]
        words = [token.word for token in tokens]
        queries = {words[i - 3]: Query() for i, word in enumerate(words)
                   if word in QUERY and words[i - 1] in NEW and words[i - 2] == "=" and words[i - 3] not in shared}
        loops = 0
        for i, word in enumerate(words if queries else ()):
            # A property or the type in "Новый Запрос", not the variable.
            if words[i - 1] == "." or words[i - 1] in NEW:
                continue
            if word in DYNAMIC:
                queries.clear()
                break
            loops += (word in LOOP) - (word in LOOP_END)
            if word in queries and (
                    loops or any(b.kind != "region" and b not in method.blocks for b in tokens[i].blocks)
                    or not queries[word].use(text, tokens, words, i)):
                del queries[word]
        for query in queries.values():
            yield from query.missing(text)


def awaits_outside_async(module):
    """The operator in ordinary methods. "Ждать(А)" may also call a method of that name, so it is not reported."""
    ordinary = False
    for i, token in enumerate(module.tokens):
        word = module.word(i)
        if word in ENDINGS:
            ordinary = module.word(i - 1) not in ASYNC
        elif word in ENDS:
            ordinary = False
        elif ordinary and word in AWAIT:
            operand = module.word(i + 1)
            if (operand.isidentifier() and operand not in AFTER_NAME
                    and not any(block.kind == "delete" for block in token.blocks)):
                yield token


# 1C 在无上下文的窗体方法中允许同名声明。只扫描声明和指令，避免逐个解析大型方法体。
DECLARATION = r"(?:(?:Асинх|Async)[ \t]+)?(?:Процедура|Procedure|Функция|Function)\b"
HEADER = re.compile(rf"""(?<![^\r\n])[ \t\ufeff]*(?:
    \#[ \t]*(?P<directive>Удаление|Delete|КонецУдаления|EndDelete)\b |
    &(?P<annotation>\w+)[ \t]*(?P<inline>{DECLARATION})? |
    {DECLARATION}
    )""", re.I | re.X)
# 1C 的无上下文方法在客户端仍能访问等待处理程序。
IDLE_HANDLERS = {"подключитьобработчикожидания", "attachidlehandler",
                 "отключитьобработчикожидания", "detachidlehandler"}
NO_CONTEXT = {"насерверебезконтекста": (), "atservernocontext": (),
              "наклиентенасерверебезконтекста": IDLE_HANDLERS, "atclientatservernocontext": IDLE_HANDLERS}


def conflict_message(name):
    return tr('Имя "{name}" уже занято встроенным методом этого модуля. Выберите другое имя.', {"name": name})


def builtin_conflicts(text, names):
    """Yield declaration names only. BSL string continuation lines start with a pipe."""
    if not names:
        return
    deleted = False
    reserved = names
    for header in HEADER.finditer(text):
        if header["directive"]:
            deleted = header["directive"].casefold() in ("удаление", "delete")
            continue
        if deleted:
            continue
        if header["annotation"]:
            if names is FORM_METHODS:
                reserved = NO_CONTEXT.get(header["annotation"].casefold(), reserved)
            if not header["inline"]:
                continue
        current, reserved = reserved, names
        if not current:
            continue
        tokens = (m for m in TOKEN.finditer(text, header.end()) if not m[0].startswith("//"))
        name = next(tokens, None)
        if name and name[0].casefold() in current:
            bracket = next(tokens, None)
            if bracket and bracket[0] == "(":
                yield name.start(), name.end(), name[0]


def check(text, rel="", dump=None, *, disabled=(), existing=()):
    """Return LSP diagnostics. A broken body does not invalidate a known declaration."""
    unset, awaits = [], []
    queries = "QueryParameterNotSet" not in disabled
    async_calls = "AwaitOutsideAsync" not in disabled
    try:
        if queries or async_calls:
            subject = SUBJECT if queries and async_calls else QUERY_ONLY if queries else AWAIT_ONLY
            for start, module, shared in methods(text, subject):
                if queries:
                    unset += [(start + match.start(), start + match.end(), match["name"])
                              for match in unset_parameters(module, shared)]
                if async_calls:
                    awaits += [(start + token.start, start + token.end) for token in awaits_outside_async(module)]
    except ValueError:
        unset, awaits = [], []
    conflicts = []
    if rel and "BuiltinMethodConflict" not in disabled:
        conflicts = list(builtin_conflicts(text, builtin_methods(rel, dump)))
    calls = [] if "FormDataObjectMethod" in disabled else form_calls(text, rel, dump)
    if not unset and not awaits and not conflicts and not calls:
        return []
    lines = [0, *(match.end() for match in EOL.finditer(text))]
    places, last, character = {}, 0, 0
    # Each column is counted from the previous place, a query may stand in one huge line.
    for pos in sorted({pos for start, end, *_ in unset + awaits + conflicts + calls for pos in (start, end)}):
        line = bisect_right(lines, pos) - 1
        if last < lines[line]:
            last, character = lines[line], 0
        character += len(text[last:pos].encode("utf-16-le", "surrogatepass")) // 2
        places[pos], last = dict(line=line, character=character), pos

    def item(start, end, severity, code, message):
        return dict(range=dict(start=places[start], end=places[end]), severity=severity, code=code, message=message)

    items = [item(start, end, 2, "QueryParameterNotSet",
                  tr("Параметру запроса \"{name}\" не задано значение через УстановитьПараметр.", {'name': format(name)}))
             for start, end, name in unset]
    # 1C does not compile such a module.
    items.extend(item(start, end, 1, "BuiltinMethodConflict", conflict_message(name))
                 for start, end, name in conflicts)
    reported = {(d["range"]["start"]["line"], d["range"]["start"]["character"]) for d in existing
                if d.get("code") in ("UnresolvedMethodCall", "FormDataObjectMethod")} if calls else set()
    for start, end, name in calls:
        if (places[start]["line"], places[start]["character"]) in reported:
            continue
        items.append(item(start, end, 1, "FormDataObjectMethod", tr(
            'Метод «{name}» недоступен для данных формы. Получите прикладной объект на сервере через РеквизитФормыВЗначение().',
            {"name": name})))
    return items + [item(start, end, 1, "AwaitOutsideAsync",
                         tr('Оператор "Ждать" допустим только в процедуре или функции с "Асинх".'))
                    for start, end in awaits]
