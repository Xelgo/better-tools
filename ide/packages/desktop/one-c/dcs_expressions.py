"""Read-only checks for calculated fields. No evaluation, database or query execution."""
import re

from language import tr
from metadata import xml


TOKEN = re.compile(r'''(?P<space>\s+)|(?P<string>"(?:[^"]|"")*"|'(?:[^']|'')*')'''
                   r'''|(?P<number>\d+(?:\.\d+)?)|(?P<name>&?[^\W\d]\w*(?:\.[^\W\d]\w*)*)'''
                   r'''|(?P<op><>|<=|>=|[-+*/%=<>,()])|(?P<other>.)''')
LOGIC = {"и", "или", "and", "or"}
CONSTANTS = {"истина", "ложь", "true", "false", "null", "неопределено", "undefined"}
SPECIAL = set("выбор когда тогда иначе конец есть неравно между в подобно ссылка как "
              "case when then else end is between in like refs as".split())
TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"


def available(root):
    """Only explicit data paths. An incomplete external set is no proof a name is missing."""
    sources = root.findall("dataSet")
    if not sources:
        return None
    names = set()
    for source in sources:
        fields = {p.text.strip().casefold() for p in source.findall("field/dataPath") if p.text and p.text.strip()}
        if not fields or source.get(TYPE, "").split(":")[-1] != "DataSetQuery":
            return None
        names.update(fields)
        if source.findtext("autoFillFields", "").strip().casefold() != "false":
            names.add(None)  # The query can supply additional fields beyond the explicit paths.
    names.update(p.text.strip().casefold() for p in root.findall("calculatedField/dataPath") if p.text)
    return names


def finding(code, start, length, message):
    return dict(code=code, start=start, length=length,
                message=tr("Позиция {position}. {message}", dict(position=start + 1, message=message)))


def skip(start, length):
    return finding("dcs-partial", start, length, tr("Конструкция не поддерживается. Выражение проверено не полностью."))


def field_problem(match, names, function_argument):
    token, start = match[0], match.start()
    key = token.casefold()
    if match.lastgroup != "name" or key in CONSTANTS or key.startswith("&"):
        return None
    if names is None:
        return finding("dcs-partial", start, len(token),
                       tr("Состав набора данных неизвестен. Имена полей не проверены."))
    if key in names:
        return None
    if None in names:
        return finding("dcs-partial", start, len(token),
                       tr("Поле {name} может добавляться из запроса при автозаполнении. Проверьте его вручную.",
                          {"name": token[:160]}))
    # A qualifier or a function argument can name a property or an enumeration value.
    if "." in key or function_argument:
        return skip(start, len(token))
    return finding("dcs-name", start, len(token),
                   tr("Поле «{name}» отсутствует в доступных полях.", {"name": token[:160]}))


def check(expression, names):
    """One finding per field, preferring syntax to name errors. Offsets count Unicode characters."""
    if not expression.strip():
        return None
    if len(expression) > 65536:
        return skip(0, 0)
    tokens = [m for m in TOKEN.finditer(expression) if m.lastgroup != "space"]
    expected = True
    stack = []
    unknown = None
    for i, match in enumerate(tokens):
        token, start = match[0], match.start()
        key = token.casefold()
        previous = tokens[i - 1][0] if i else ""
        following = tokens[i + 1][0] if i + 1 < len(tokens) else ""
        if match.lastgroup == "other" or key in SPECIAL or expression.startswith("//", start):
            if token in ('"', "'"):
                return finding("dcs-syntax", start, 1, tr("Не закрыта строка."))
            return skip(start, len(token))
        if token == "(":
            if not expected:
                return skip(start, 1)
            stack.append((start, bool(previous and tokens[i - 1].lastgroup == "name"
                                      and previous.casefold() not in LOGIC | {"не", "not"})))
        elif token == ")":
            if expected and not (stack and stack[-1][1] and previous == "("):
                return finding("dcs-syntax", start, 1, tr("Перед «)» ожидается операнд."))
            if not stack:
                return finding("dcs-syntax", start, 1, tr("Лишняя закрывающая скобка."))
            stack.pop()
            expected = False
        elif token == ",":
            if not stack or not stack[-1][1] or expected:
                return skip(start, 1)
            expected = True
        elif key in ("не", "not") or token in ("+", "-") and expected:
            if not expected:
                return skip(start, len(token))
        elif match.lastgroup == "op" or key in LOGIC:
            if expected:
                return finding("dcs-syntax", start, len(token), tr("Ожидается операнд."))
            expected = True
        else:
            if not expected:
                return skip(start, len(token))
            if match.lastgroup == "name" and following == "(":
                # A function is not a field. Its arguments are still checked.
                continue
            if unknown is None:
                unknown = field_problem(match, names, bool(stack and stack[-1][1]))
            expected = False
    if stack:
        return finding("dcs-syntax", stack[-1][0], 1, tr("Нет закрывающей скобки."))
    if expected:
        return finding("dcs-syntax", tokens[-1].start() if tokens else 0,
                       len(tokens[-1][0]) if tokens else 0, tr("Ожидается операнд."))
    return unknown


def draft(body):
    source, expression = body.get("schema"), body.get("expression")
    if not isinstance(source, str) or not isinstance(expression, str) or "<!DOCTYPE" in source or "\0" in source:
        raise ValueError(tr("Недопустимое содержимое макета"))
    root = xml(source.encode("utf-8"))
    if root.tag != "DataCompositionSchema":
        raise ValueError(tr("Ожидалась схема компоновки данных"))
    return {"finding": check(expression, available(root))}
