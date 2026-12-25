"""Own checks of BSL modules for what BSL Analyzer does not report. In doubt a rule stays silent."""
import re
from bisect import bisect_left, bisect_right
from module_methods import ENDINGS, ENDS, EOL, Module

CODES = ("QueryParameterNotSet", "AwaitOutsideAsync")
HAS_QUERY = re.compile(r"\b(?:Новый|New)\s+(?:Запрос|Query)\b", re.I)
HAS_AWAIT = re.compile(r"\b(?:Ждать|Await)\b", re.I)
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


def unset_parameters(module):
    """Linear in the size of the module: each method is read once for all its queries."""
    text = module.text
    shared = {token.word for token in module.tokens if token.end <= module.variables}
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


def check(text):
    """Diagnostics in the form of LSP. A module with a broken structure is left to the analyzer."""
    query, wait = HAS_QUERY.search(text), HAS_AWAIT.search(text)
    if not query and not wait:
        return []
    try:
        module = Module(text)
    except ValueError:
        return []
    lines = [0, *(match.end() for match in EOL.finditer(text))]

    def place(pos):
        line = bisect_right(lines, pos) - 1
        return dict(line=line, character=len(text[lines[line]:pos].encode("utf-16-le", "surrogatepass")) // 2)

    def item(start, end, severity, code, message):
        return dict(range=dict(start=place(start), end=place(end)), severity=severity, code=code, message=message)

    items = [item(match.start(), match.end(), 2, "QueryParameterNotSet",
                  f'Параметру запроса "{match["name"]}" не задано значение через УстановитьПараметр.')
             for match in (unset_parameters(module) if query else ())]
    # 1C does not compile such a module.
    return items + [item(token.start, token.end, 1, "AwaitOutsideAsync",
                         'Оператор "Ждать" допустим только в процедуре или функции с "Асинх".')
                    for token in (awaits_outside_async(module) if wait else ())]
