"""Where a method is called and where a metadata object is used, by saved files of a configuration and its extensions."""
from language import current as ui_language, localized, tr
from bisect import bisect_right
from codecs import BOM_UTF8
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from heapq import merge
from html import unescape
import os
from pathlib import Path
import re
import threading
import time

from attribute_removal import Target, _FOLD, files
from metadata import NAME, xml
from module_methods import EOL, ENDINGS, ENDS, TOKEN, line_breaks, line_end, line_start
from module_slots import events
from object_kinds import KINDS, LABELS, object_path, plural
from projects import prefix
from reader_core import core

ABANDONED = 60  # A search nobody asks about stops after this many seconds.
KEEP, WAIT, CHUNK, TEXT = 4, 20, 48, 300
SLOW = 0.0001  # Seconds per file. Threads help a slow disk and only wait for each other on cached files.
POSSIBLE, OWN, BODY = "возможно", "свой состав", "<тело модуля>"
# A string equal to the name and a member of an unknown value. They are possible uses, one row for a file.
LITERAL, MEMBER, QUERY_FIELD = "строка", "поле", "поле запроса"
REASONS = {LITERAL: "имя в строке", MEMBER: "неизвестен тип значения", "действие": "обработчик назначен в коде",
           QUERY_FIELD: "совпало имя поля в запросе",
           "форма по имени": "короткое имя формы", "по имени": "совпало имя поля", "строка кода": "имя в строке",
           "Выполнить": "код в Выполнить", "Вычислить": "код в Вычислить"}
EXCLUDED = tr.mark("Поиск не учитывает несохранённые правки, защищённые модули без текста, "
            "обычные формы (Form.bin) и имена, собранные из частей.")
_LOCK = threading.Lock()
_SEARCHES = OrderedDict()


def words(text):
    return frozenset(text.casefold().split())


SELF = words("ЭтотОбъект ЭтаФорма ThisObject ThisForm")
APPLICATION = ("Ext/ManagedApplicationModule.bsl", "Ext/OrdinaryApplicationModule.bsl")
METADATA = words("Метаданные Metadata")
NOTIFY = words("ОписаниеОповещения NotifyDescription CallbackDescription")
IDLE = words("ПодключитьОбработчикОжидания AttachIdleHandler ОтключитьОбработчикОжидания DetachIdleHandler")
SET_ACTION = words("УстановитьДействие SetAction")
ACTION = words("Действие Action")
EVENT_HANDLER = words("ДобавитьОбработчик AddHandler УдалитьОбработчик RemoveHandler")
MESSAGES = words("Сообщить Message Предупреждение DoMessageBox")
TRANSLATE = words("НСтр NStr")
JOBS, EXECUTE = words("ФоновыеЗадания BackgroundJobs"), words("Выполнить Execute")
EVALUATE = words("Вычислить Eval")
OVERRIDE = words("Вместо Перед После ИзменениеИКонтроль Around Before After ChangeAndValidate")
RECORDS = words("Движения RegisterRecords")
FORM_PARTS = words("Элементы Items Команды Commands Параметры Parameters")
LOOP = words("Для For Каждого Each Перем Var")
STARTS = words("; Тогда Then Цикл Do Иначе Else Попытка Try Исключение Except Экспорт Export КонецЕсли EndIf КонецЦикла EndDo : #")

HEAD = re.compile(r'(?<![^\r\n])[^\S\r\n]*(?:&\w+(?:[^\S\r\n]*\([^)\r\n]*\))?\s*)*'
                  r'(?:(?:Асинх|Async)\s+)?(?:' + "|".join(ENDINGS) + r")\s+(\w+)\s*\(", re.I)
END = re.compile(r"(?<!\w)(?:" + "|".join(sorted(ENDS)) + r")(?!\w)", re.I)
QUERY = re.compile(r"(?<!\w)(?:ВЫБРАТЬ|SELECT|УНИЧТОЖИТЬ|DROP)(?!\w)"
                   r"|(?:(?<!\w)(?:ИЗ|FROM|СОЕДИНЕНИЕ|JOIN|ССЫЛКА|REFS|КАК|AS)\s|(?:ЗНАЧЕНИЕ|VALUE|ТИП|TYPE)\s*\()\s*\Z", re.I)
TABLE = re.compile(r"\b(?:ИЗ|FROM|СОЕДИНЕНИЕ|JOIN)\s+(\w+)\s*\.\s*(\w+)(?:\s+(?:КАК|AS)\s+(\w+))?", re.I)
TAG = re.compile(r"""<!--.*?-->|<[?!](?!\[)[^>]*>|<(/?)(?:[\w.-]+:)?([\w.-]+)((?:[^<>"']|"[^"]*"|'[^']*')*)>""", re.S)
DELETED = re.compile(r"#[^\S\n]*(?:Удаление|Delete)\b.*?(?:#[^\S\n]*(?:КонецУдаления|EndDelete)\b|\Z)", re.I | re.S)
FORM_ATTRIBUTE = re.compile(r"""<Attribute\s[^>]*?\bname=["']([^"']+)""")
ELEMENT = re.compile(r"<(?:[\w.-]+:)?([\w.-]+)")
TYPES = ("Type", "TypeSet", "TypeId")
TEXTS = ("Name", "content", "Comment")
QUERIES = {"query", "QueryText", "condition"}
FIELDS = ("CommonAttribute", "Constant")  # Seen as fields of objects, forms and query tables.
FIELD_FILES = ("/Ext/Form.xml", "/Ext/Template.xml", "/Ext/Rights.xml")
FOLDERS = {"Subsystems": "подсистема", "EventSubscriptions": "подписка на событие", "DefinedTypes": "определяемый тип",
           "FunctionalOptions": "функциональная опция"}
INTERFACE = ("CommandInterface.xml", "MainSectionCommandInterface.xml", "HomePageWorkArea.xml",
             "ClientApplicationInterface.xml")

# Suffixes of configuration types: СправочникСсылка, CatalogRef.
SUFFIXES = ("Ссылка|Объект|Менеджер|Список|Выборка|НаборЗаписей|Запись|КлючЗаписи|МенеджерЗаписи|МенеджерЗначения|КлючЗначения"
            "|ТабличнаяЧасть|ТабличнаяЧастьСтрока|Ref|Object|Manager|List|Selection|RecordSet|Record|RecordKey|RecordManager"
            "|ValueManager|ValueKey|TabularSection|TabularSectionRow")
REGISTERS = ("InformationRegister", "AccumulationRegister", "AccountingRegister", "CalculationRegister")
# Regular expressions of other types of the kind.
TYPE_WORDS = {
    "ChartOfCharacteristicTypes": ("Характеристика", "Characteristic"),
    "BusinessProcess": ("ТочкаМаршрутаБизнесПроцессаСсылка", "BusinessProcessRoutePointRef"),
    "CalculationRegister": (r"Перерасчет\w+", r"Recalculation\w+"),
    "ExternalDataSource": (r"ВнешнийИсточникДанных\w+", r"ExternalDataSource\w+"),
}
COLLECTIONS = {
    "CommonPicture": words("БиблиотекаКартинок PictureLib"),
    "Style": words("БиблиотекаСтилей StyleLib"),
    "StyleItem": words("ЦветаСтиля ШрифтыСтиля РамкиСтиля StyleColors StyleFonts StyleBorders"),
}
FUNCTIONS = {
    "Role": words("РольДоступна IsInRole РолиДоступны RolesAvailable"),
    "FunctionalOption": words("ПолучитьФункциональнуюОпцию GetFunctionalOption ПолучитьФункциональнуюОпциюФормы"
                              " GetFormFunctionalOption ПолучитьФункциональнуюОпциюИнтерфейса GetInterfaceFunctionalOption"),
    "CommonTemplate": words("ПолучитьОбщийМакет GetCommonTemplate"),
    "CommonForm": words("ПолучитьОбщуюФорму GetCommonForm"),
    "CommonModule": words("ОбщийМодуль CommonModule"),
    "Subsystem": words("ПодсистемаСуществует SubsystemExists"),
}


def identifier(label):
    """Планы видов расчёта -> ПланыВидовРасчета, the way the kind is written in code and queries."""
    return "".join(w.capitalize() for w in label.replace("-", " ").split()).replace("ё", "е")


SINGULAR = {kind: (identifier(label), kind) for kind, label in KINDS.items()}
PLURAL = {kind: frozenset((identifier(LABELS[kind]).casefold(), plural(kind).casefold())) | COLLECTIONS.get(kind, frozenset())
          for kind in KINDS}
MANAGERS = frozenset().union(*PLURAL.values())
KIND_BY_NAME = {name.casefold(): kind for kind, names in SINGULAR.items() for name in names}
OWNER_KIND = {**KIND_BY_NAME, **{name: kind for kind, names in PLURAL.items() for name in names}}
# Kinds before a name in XML that make it another object or its part.
OTHER = re.compile(r"(?<!\w)(?:" + "|".join([k for k in KINDS if k not in FIELDS]) + "|(?:Standard|Addressing)?Attribute|Dimension"
                   "|Resource|TabularSection|EnumValue|Form|Command|Template)(?:" + SUFFIXES + r")?\.\Z")


def word_pattern(names):
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)", re.I)


def module_members(dump, rel):
    """Names visible in a form or object module without a qualifier."""
    try:
        if rel.endswith("/Ext/Form/Module.bsl"):
            path = dump.path(rel.removesuffix("/Module.bsl") + ".xml")
            names = FORM_ATTRIBUTE.findall(path.read_text("utf-8-sig"))
        elif rel.endswith("/Ext/ObjectModule.bsl"):
            path = dump.path(rel.removesuffix("/Ext/ObjectModule.bsl") + ".xml")
            names = [item.findtext("Properties/Name", "") for item in xml(path)[0].findall("ChildObjects/*")
                     if item.tag in ("Attribute", "TabularSection", "AddressingAttribute")]
        else:
            return frozenset()
    except (OSError, ValueError, IndexError, SyntaxError):
        return frozenset()
    return frozenset(name.casefold() for name in names)


class Code:
    """Tokens near a match. Only a continuation line starts with "|", so any line is read without the whole module."""

    def __init__(self, text, members=frozenset):
        self.text, self.members = text, members
        self.heads = [(m.start(), m[1], m.end()) for m in HEAD.finditer(text)]
        self.names = {name.casefold() for _, name, _ in self.heads}
        self.ends, self.locals, self.lines = {}, {}, {}
        self.deletions = [m.span() for m in DELETED.finditer(text)
                          if not text[line_start(text, m.start()):m.start()].strip()]

    def line(self, start):
        if start not in self.lines:
            self.lines[start] = [m for m in TOKEN.finditer(self.text, start, line_end(self.text, start))
                                 if not m.group().startswith(("//", "#"))]
        return self.lines[start]

    def token(self, pos):
        return next((m for m in self.line(line_start(self.text, pos)) if m.start() <= pos < m.end()), None)

    def back(self, pos):
        start = line_start(self.text, pos)
        while True:
            for m in reversed(self.line(start)):
                if m.start() < pos:
                    yield m
            if not start:
                return
            start = line_start(self.text, start - 1)

    def forward(self, pos):
        start = line_start(self.text, pos)
        while True:
            for m in self.line(start):
                if m.start() >= pos:
                    yield m
            start = line_end(self.text, start) + 1
            if start > len(self.text):
                return

    def next(self, pos):
        m = next(self.forward(pos), None)
        return m.group().casefold() if m else ""

    def chain(self, pos):
        """Names before a dot and the token before them. None stands for an expression."""
        names, tokens = [], self.back(pos)
        token = next(tokens, None)
        while token and token.group() == ".":
            token = next(tokens, None)
            word = token.group().casefold() if token else ""
            if not re.match(r"[^\W\d]", word):
                return [None, *names], ""
            names.insert(0, word)
            token = next(tokens, None)
        return names, token.group().casefold() if token else ""

    def call(self, pos):
        """The function around an argument, the names before it and the number of the argument."""
        depth = number = 0
        for token in self.back(pos):
            word = token.group()
            if word in ")]":
                depth += 1
            elif word in "([" and depth:
                depth -= 1
            elif word in "([":
                name = next(self.back(token.start()), None)
                return (name.group().casefold(), self.chain(name.start())[0], number) if name else ("", [], 0)
            elif word == "," and not depth:
                number += 1
            elif word == ";":
                break
        return "", [], 0

    def argument(self, pos):
        """Names of the argument after the one that ends at pos."""
        result = []
        for token in self.forward(pos):
            word = token.group().casefold()
            if word == "," and not result:
                result.append("")
            elif word in (",", ")", ";") or not result:
                break
            else:
                result.append(word)
        value = "".join(result)
        return value.split(".") if re.fullmatch(r"\w+(?:\.\w+)*", value) else [None]

    def method(self, pos):
        i = bisect_right(self.heads, pos, key=lambda head: head[0]) - 1
        if i < 0:
            return None
        if i not in self.ends:
            limit = self.heads[i + 1][0] if i + 1 < len(self.heads) else len(self.text)
            self.ends[i] = next((m.end() for m in END.finditer(self.text, self.heads[i][2], limit)
                                 if (t := self.token(m.start())) and t.span() == m.span()), limit)
        return i if pos < self.ends[i] else None

    def parameter(self, pos):
        """Whether pos is in the list of parameters of a declaration."""
        i = self.method(pos)
        return i is not None and ")" not in self.text[self.heads[i][2]:pos]

    def deleted(self, pos):
        return any(start <= pos < end for start, end in self.deletions)

    def shadowed(self, pos, name):
        """A parameter, a variable, an assignment or an attribute of the owner hides the global name."""
        i = self.method(pos)
        if i not in self.locals:
            found, previous, before, parameters = set(), ";", "", i is not None
            start, end = (self.heads[i][2], self.ends[i]) if parameters else (0, len(self.text))
            if not parameters and self.heads:
                # Variables of the module stand before the methods, its body after them.
                self.method(self.heads[-1][0])
                spans = (0, self.heads[0][0]), (self.ends[len(self.heads) - 1], end)
            else:
                spans = (start, end),
            depth, declared = 1, False
            for token in (m for span in spans for m in TOKEN.finditer(self.text, *span)):
                word = token.group().casefold()
                if word.startswith("//"):
                    continue
                if parameters:
                    depth += (word == "(") - (word == ")")
                    if re.match(r"[^\W\d]", word) and previous != "=":
                        found.add(word)
                    parameters = depth > 0
                    previous, before = ";" if not parameters else word, ""
                    continue
                if word == "=" and before in STARTS | LOOP:
                    found.add(previous)
                declared = word in ("перем", "var") or declared and word != ";"
                if declared or previous in ("каждого", "each"):
                    found.add(word)
                before, previous = previous, "#" if word[0] == "#" else word
            self.locals[i] = found
        return name in self.locals[i] or i is not None and self.shadowed_by_module(name) or name in self.members()

    def shadowed_by_module(self, name):
        start = self.heads[0][0]
        return any(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", m[1], re.I) for m in
                   re.finditer(r"^[^\S\n]*(?:&\w+\s+)?(?:Перем|Var)\s([^;]*);", self.text[:start], re.I | re.M))

    def lead(self, token, pos):
        """Text of a literal before pos, joined over its lines."""
        parts = [self.text[token.start() + 1:pos]]
        for previous in self.back(token.start()) if token.group()[0] == "|" else ():
            if previous.group()[0] not in '"|':
                break
            parts.append(previous.group()[1:])
            if previous.group()[0] == '"':
                break
        return "\n".join(reversed(parts))

    def tail(self, token, pos):
        parts = [self.text[pos:token.end()]]
        if not token["close"]:
            for line in self.forward(token.end()):
                if not line.group().startswith("|"):
                    break
                parts.append(line.group()[1:])
                if line["close"]:
                    break
        return "\n".join(parts)


def commented(line):
    """A query comment in a literal or an XML element, not two slashes of a quoted value."""
    return any(not line.count('"', 0, m.start()) % 2 for m in re.finditer("//", line.replace("&quot;", '"')))


def listed_name(text, token, match):
    return (re.search(r'["|,;]\s*\Z', text[token.start():match.start()])
            and re.match(r'\s*(?:[",;]|\Z)', text[match.end():token.end()]))


def is_expression(rel, tag):
    return rel.endswith("/Ext/Template.xml") and tag.lower().endswith("expression")


class Method:
    """Calls of one method of a module."""

    def __init__(self, dump, rel, name, commons, code=None):
        path = dump.path(rel)
        if path.suffix.lower() != ".bsl" or not path.is_file():
            raise ValueError(tr("Модуль не найден. Возьмите modulePath из list_modules."))
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError(tr("Укажите имя метода в method."))
        rel = path.relative_to(dump.root).as_posix()
        self.rel, self.name, self.key, self.commons = rel, name, name.casefold(), commons
        self.words = [name]
        self.fqn = rel + ": " + name
        parts = Path(rel).parts
        self.common = parts[1].casefold() if parts[0] == "CommonModules" and len(parts) == 4 else None
        kind = next((k for k in KINDS if plural(k) == parts[0]), None)
        self.manager = (PLURAL[kind], parts[1].casefold()) if kind and parts[2:] == ("Ext", "ManagerModule.bsl") else None
        self.form = rel.removesuffix("/Module.bsl") + ".xml" if rel.endswith("/Ext/Form/Module.bsl") else None
        self.route = rel.removesuffix("ObjectModule.bsl") + "Flowchart.xml" if parts[0] == "BusinessProcesses" \
            and parts[2:] == ("Ext", "ObjectModule.bsl") else None
        self.service = parts[0] + "/" + parts[1] + ".xml" if parts[2:] == ("Ext", "Module.bsl") and not self.common else None
        code = code or Code(path.read_text("utf-8-sig"))
        # Branches of #Если may declare the method several times.
        heads = [h for h in code.heads if h[1].casefold() == self.key]
        self.declared = bool(heads)
        # An unknown variable can reach only an exported method.
        self.exported = not heads or any(self.is_export(code, h[2]) for h in heads)
        self.everywhere = self.exported and (rel in APPLICATION or bool(self.common) and xml(
            dump.path(object_path("CommonModule", parts[1])))[0].findtext("Properties/Global") == "true")
        self.qualified = {self.common + "." + self.key} if self.common else set()
        if self.manager:
            self.qualified = {".".join((word, self.manager[1], self.key)) for word in self.manager[0]}
        self.in_string = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(q).replace(r"\.", r"\s*\.\s*")
                                    for q in self.qualified) + r")\Z", re.I) if self.qualified else None
        self.expression = re.compile(r"(?<![\w.])" + re.escape(self.common or "") + r"\s*\.\s*\Z", re.I) if self.common else None

    def describe(self):
        result = dict(target=self.fqn, declared=self.declared)
        if any(self.key in (e["name"].casefold(), e["alias"].casefold()) for e in events(self.rel)):
            result["platformEvent"] = True
        return result

    @staticmethod
    def is_export(code, pos):
        depth = 1
        for token in code.forward(pos):
            depth += (token.group() == "(") - (token.group() == ")")
            if not depth:
                return code.next(token.end()) in ("экспорт", "export")
        return False

    def owner(self, code, pos, names, same):
        """Whether names lead to the target module: True, False or None for an unknown type."""
        if None in names:
            return None
        if len(names) == 1 and names[0] in SELF:
            return same
        if len(names) == 1 and names[0] in self.commons or len(names) == 2 and names[0] in MANAGERS:
            if code.shadowed(pos, names[0]):
                return None
            if len(names) == 1:
                return names[0] == self.common
            return bool(self.manager) and names[0] in self.manager[0] and names[1] == self.manager[1]
        return None

    def result(self, owner, kind):
        if owner is None and self.exported and kind == "вызов":
            return MEMBER
        return kind if owner else POSSIBLE if owner is None and self.exported else None

    def code(self, code, rel, match, same):
        token = code.token(match.start())
        if not token or token.group()[0] == "'":
            return None
        if token.group()[0] in '"|':
            return self.string(code, token, match, same)
        if not same and not self.exported:
            return None
        pos = token.start()
        if code.next(token.end()) != "(":
            if not self.handler(code, pos):
                return None
            kind = "обработчик события"
        else:
            kind = "вызов"
        names, before = code.chain(pos)
        if names:
            return self.result(self.owner(code, pos, names, same), kind)
        if before in ENDINGS or before in ("новый", "new"):
            return None
        return kind if same or self.everywhere and self.key not in code.names else None

    @staticmethod
    def handler(code, pos):
        for token in code.back(pos):
            word = token.group().casefold()
            if word in EVENT_HANDLER:
                return True
            if not re.fullmatch(r"\w+|[.,]", word):
                return False
        return False

    def string(self, code, token, match, same):
        literal = token.group()
        whole = literal[0] == '"' and token["close"]
        value = re.sub(r"\s", "", literal[1:-1]).casefold() if whole else ""
        start = token.start()
        if literal[0] == "|":
            start = next((t.start() for t in code.back(start) if t.group()[0] != "|"), start)
        function, names, number = code.call(start)
        if not names and function in EXECUTE | EVALUATE:
            return "Выполнить" if function in EXECUTE else "Вычислить"
        if value in self.qualified:
            return "фоновое задание" if function in EXECUTE and names and names[-1] in JOBS else "строка кода"
        if value != self.key:
            if self.in_string and self.in_string.search(code.lead(token, match.end())) or (
                    (same or self.everywhere) and re.match(r"\s*\(", code.text[match.end():token.end()])):
                return "строка кода"
            if (same or self.exported or self.form) and function not in MESSAGES | TRANSLATE and listed_name(code.text, token, match):
                return LITERAL
            return None
        if function in OVERRIDE and next((t.group() for t in code.back(token.start())
                                          if t.group() not in "(" and t.group().casefold() != function), "") == "&":
            return "расширение" if same else None
        if function in NOTIFY and number in (0, 3):
            names = code.argument(token.end())
            return self.result(self.owner(code, token.start(), names, same), "обработчик оповещения")
        if function in IDLE and number == 0:
            if not names or names[0] in SELF:
                return "обработчик ожидания" if same or self.everywhere else None
            return POSSIBLE if self.form else None
        before = code.back(token.start())
        action = (next(before, token).group() == "=" and next(before, token).group().casefold() in ACTION
                  and next(before, token).group() == ".")
        if self.form and (action or function in SET_ACTION and number == 1):
            return "обработчик формы" if same else "действие"
        if function in MESSAGES and not names:
            return None
        return LITERAL if same or self.exported or self.form else None

    def markup(self, rel, text, match, stack, extends):
        tag = stack[-1][0]
        end = text.find("<", match.end())
        value = text[text.rfind(">", 0, match.start()) + 1:end].strip().casefold()
        if self.common and value == "commonmodule." + self.common + "." + self.key:
            return POSSIBLE if tag in TEXTS else {
                "Handler": "подписка на событие", "MethodName": "регламентное задание"}.get(tag, "имя в свойстве")
        if self.common and re.match(r"\s*\(", text[match.end():match.end() + 20]):
            if self.expression.search(text, max(0, match.start() - 200), match.start()):
                return "выражение в макете" if is_expression(rel, tag) else POSSIBLE
            if self.everywhere and is_expression(rel, tag) and not re.search(r"\.\s*\Z", text[max(0, match.start() - 9):match.start()]):
                return POSSIBLE
        if rel == self.route and extends:
            return "обработчик точки маршрута" if value == self.key and tag not in TEXTS else POSSIBLE
        if value != self.key or not extends:
            return None
        if rel == self.form and tag in ("Event", "Action") and all(t != "BaseForm" for t, _ in stack):
            return "обработчик формы"
        return "обработчик сервиса" if rel == self.service and tag not in TEXTS else None

    def adopted(self, rel):
        return False


class Object:
    """References to one top-level metadata object."""

    def __init__(self, dump, fqn, objects, dumps, commons, *, allow_missing=False):
        if dump.external:
            raise ValueError(tr("Во внешних обработках и отчётах можно искать использования методов."))
        kind, dot, name = fqn.partition(".") if isinstance(fqn, str) else ("", "", "")
        kind = KIND_BY_NAME.get(kind.casefold().replace("ё", "е"))
        registered_name = objects.get((kind, name.casefold()))
        self.missing = not registered_name
        self.defined_in = None
        if self.missing and not (allow_missing and kind and NAME.fullmatch(name)):
            raise ValueError(tr("Объект верхнего уровня не найден. Укажите fqn вида Catalog.Имя из get_metadata_objects."))
        name = registered_name or name
        self.kind, self.name, self.key = kind, name, name.casefold()
        self.dumps = dumps
        self.rel = object_path(kind, name)
        self.fqn = kind + "." + name
        self.unique = sum((k, self.key) in objects for k in REGISTERS) < 2
        self.ids, self.calls = set(), {}
        if not self.missing:
            try:
                descriptor = xml(dump.path(self.rel))[0]
                ids = [descriptor.get("uuid"), *(e.text for e in descriptor.findall("InternalInfo/GeneratedType/TypeId"))]
                self.ids = {i.strip().lower() for i in ids if i}
                if kind == "CommonModule" and descriptor.findtext("Properties/Global") == "true":
                    self.calls = self.global_calls(dump, dumps, commons)
            except (OSError, ValueError, IndexError, SyntaxError):
                pass  # A partial export may lack the descriptor, references by name are still there.
        self.words = [name, *sorted(self.ids), *sorted(self.calls)]
        singular, extra = "|".join(SINGULAR[kind]), TYPE_WORDS.get(kind, ())
        many = "|".join(sorted(PLURAL[kind]))
        style = r"|(?P<style>style:)" if kind == "StyleItem" else ""
        self.typed = re.compile((r"(?<![\w.])(?:(?:(?:" + singular + r")(?P<type>" + SUFFIXES + r")?|(?P<extra>"
                                 + ("|".join(extra) or r"(?!)") + r")|" + many + r")\s*\.\s*" + style + r")\Z")
                                .replace("е", "[её]"), re.I)

    def describe(self):
        if self.defined_in:
            return dict(target=self.fqn, exists=True, definedIn=self.defined_in)
        if self.missing:
            return dict(target=self.fqn, exists=False,
                        message=tr("Объект {name} не найден. Проверьте имя.", {"name": self.fqn}))
        return dict(target=self.fqn)

    def own(self, rel):
        return rel == self.rel or rel.startswith(self.rel[:-4] + "/")

    def adopted(self, rel):
        return rel == self.rel

    def global_calls(self, main, dumps, commons):
        """Exported methods of a global module, they are called without its name."""
        rel, result = self.rel[:-4] + "/Ext/Module.bsl", {}
        for dump in dumps:
            if not dump.external and dump.path(rel).is_file():
                code = Code(dump.path(rel).read_text("utf-8-sig"))
                methods = [Method(main, rel, name, commons, code) for name in code.names - {self.key}]
                result.update((m.key, m) for m in methods if m.exported)
        return result

    def reference(self, text, pos):
        return self.typed.search(text, max(0, pos - 90), pos)

    def code(self, code, rel, match, same):
        call = self.calls.get(match.group().casefold())
        if call:
            token = code.token(match.start())
            # The name of the module is a match of its own.
            alone = token and token.group().strip('"').casefold() == call.key and (
                token.group()[0] == '"' or not code.chain(token.start())[0])
            return call.code(code, rel, match, False) if alone and not self.own(rel) else None
        kind = self.place(code, rel, match)
        return OWN if kind and kind != POSSIBLE and kind not in REASONS and self.own(rel) else kind

    def collection(self, code, pos, names):
        """Whether names lead to the global collection of the kind."""
        return (names[-1] in PLURAL[self.kind] and (len(names) == 1 or len(names) == 2 and names[0] in METADATA)
                and not code.shadowed(pos, names[0]))

    def known(self, code, rel, pos, names):
        """Whether the value before a dot cannot give the object: data of the module, a form item, another collection."""
        first, field = names[0], self.kind in FIELDS
        if names[-1] in RECORDS:
            return True
        if first in SELF and len(names) == 1:
            return not field or self.key in code.members()
        if not field and names[first in SELF] in code.members():
            return True
        return (first in METADATA or first in MANAGERS and len(names) < 3
                or first in FORM_PARTS and rel.endswith("/Ext/Form/Module.bsl")) and not code.shadowed(pos, first)

    def place(self, code, rel, match):
        token = code.token(match.start())
        if not token or token.group()[0] == "'" or match.group().lower() in self.ids:
            return "имя в строке" if token and match.group().lower() in self.ids else None
        if token.group()[0] in '"|':
            return self.string(code, token, match)
        pos = token.start()
        (names, before), after = code.chain(pos), code.next(token.end())
        assigned = after == "=" and (before in STARTS | LOOP or before in ("", ")"))
        if not names:
            if after == "(" or before in LOOP or code.parameter(pos):
                return None
            if self.kind == "CommonAttribute":
                return MEMBER if rel.endswith("/Ext/ObjectModule.bsl") and self.key not in code.members() else None
            if self.kind != "CommonModule" or assigned:
                return None
            return POSSIBLE if code.shadowed(pos, self.key) else "код"
        if names[-1] in PLURAL[self.kind]:
            return "код" if self.collection(code, pos, names) else POSSIBLE
        if names[-1] in RECORDS and self.kind in REGISTERS:
            certain = (self.unique and rel.startswith("Documents/") and rel.endswith("/Ext/ObjectModule.bsl")
                       and (len(names) == 1 and not code.shadowed(pos, names[0]) or len(names) == 2 and names[0] in SELF))
            return "код" if certain else POSSIBLE
        if after == "(" or self.known(code, rel, pos, names) or assigned and self.kind not in FIELDS:
            return None
        return MEMBER

    def string(self, code, token, match):
        text = code.text
        lead = code.lead(token, match.start())
        typed = self.reference(lead, len(lead))
        # Two slashes are a comment only in a query, elsewhere they may be a part of an address.
        slashes = commented(text[token.start() + 1:match.start()].replace('""', '"'))
        whole = token.group()[0] == '"' and token["close"]
        if typed:
            if slashes:
                return None if QUERY.search(lead) else "строка кода"
            if typed["type"] or typed["extra"]:
                return "тип в коде"
            lead = lead[:typed.start()]
            if QUERY.search(lead):
                return "запрос"
            return "имя в строке" if not lead.strip() and re.fullmatch(r'[\w.]*"', text[match.end():token.end()]) else "строка кода"
        value = token.group()[1:-1].strip().casefold()
        if whole and self.kind in ("CommonModule", "Subsystem") and re.fullmatch(re.escape(self.key) + r"\.[\w.]+", value):
            return "имя в строке"
        if self.kind == "CommonModule" and re.match(r"\s*\.\s*\w+", text[match.end():token.end()]):
            return "строка кода"
        # Names of roles are often listed in one string, in other lists there are names of fields.
        listed = self.kind == "Role" and listed_name(text, token, match)
        field = self.kind in FIELDS
        if not field and not listed and (not whole or value != self.key) or field and slashes and QUERY.search(lead):
            return None
        function, names, _ = code.call(token.start())
        if (function in MESSAGES or field and function in TRANSLATE) and not names:
            return None
        bracket = next(code.back(token.start()), None)
        if bracket and bracket.group() == "[":
            certain = self.collection(code, token.start(), [*names, function])
        else:
            certain = function in FUNCTIONS.get(self.kind, ())
        return "код" if certain else MEMBER if field else LITERAL

    def unqualified(self, rel, text, match, tag, tags):
        """A name without its kind: a module in an expression, a field or a parameter of a restriction."""
        before = text[max(0, match.start() - 60):match.start()]
        if "BaseForm" in tags or text.rfind("<", 0, match.start()) > text.rfind(">", 0, match.start()):
            return None
        if self.kind == "CommonModule":
            if not re.match(r"\s*\.\s*\w+\s*\(", text[match.end():match.end() + 200]) or re.search(r"\.\s*\Z", before):
                return None
            return "макет" if is_expression(rel, tag) else POSSIBLE
        query = tags & QUERIES
        if query and commented(text[line_start(text, match.start()):match.start()]):
            return None
        if self.kind in ("SessionParameter", "FunctionalOption"):
            if "condition" not in tags or not before.endswith(("&", "&amp;")):
                return None
            return "запрос" if self.kind == "SessionParameter" else POSSIBLE
        if self.kind not in FIELDS or tag in TEXTS or not query and OTHER.search(before):
            return None
        return MEMBER if before.endswith(".") or rel.endswith(FIELD_FILES) else None

    def markup(self, rel, text, match, stack, extends):
        tag, tags = stack[-1][0], {t for t, _ in stack}
        call = self.calls.get(match.group().casefold())
        if call:
            return POSSIBLE if call.markup(rel, text, match, stack, False) == POSSIBLE else None
        if match.group().lower() not in self.ids and not self.reference(text, match.start()):
            return self.unqualified(rel, text, match, tag, tags)
        if "BaseForm" in tags:
            return None  # A copy of the form of the main configuration, which is searched itself.
        if self.own(rel):
            return None if tag in ("GeneratedType", "TypeId", "ExtendedConfigurationObject") or len(stack) == 2 else OWN
        if tags & QUERIES:
            return None if commented(text[line_start(text, match.start()):match.start()]) else "запрос"
        if tag in TEXTS:
            return POSSIBLE
        parts = rel.split("/")
        if rel.endswith("/Ext/Rights.xml"):
            return "права роли"
        if parts[-1] in INTERFACE:
            return "командный интерфейс"
        if rel.endswith("/Ext/Form.xml"):
            return "форма"
        if rel.endswith("/Ext/Template.xml"):
            return "макет"
        if parts[0] == "ExchangePlans" and rel.endswith("/Ext/Content.xml"):
            return "план обмена"
        if parts[0] in FOLDERS:
            return FOLDERS[parts[0]]
        if "RegisterRecords" in tags:
            return "регистратор"
        return "тип реквизита" if tag in TYPES else "общий реквизит" if parts[0] == "CommonAttributes" else "свойство"


class Member:
    """An owned form or a field of an object. Reuse the field identity and paths from the removal check."""

    def __init__(self, dump, owner, body):
        self.owner = owner
        self.sections = {}
        self.rel = owner.rel
        self.field = None
        raw = dump.path(self.rel).read_bytes()
        if "ref" in body:
            data = dump.support
            mode, _ = dump.permission(self.rel, raw, data)
            field = Target(dump, self.rel, raw, {"ref": body["ref"]}, data, mode, search=True)
            self.field = field
            self.fqn, name, uid = field.fqn, field.name, field.uid
        else:
            name = body["member"]
            if not any((e.text or "").strip() == name for e in xml(raw)[0].findall("ChildObjects/Form")):
                raise ValueError(tr("Форма не найдена. Обновите дерево."))
            self.fqn = owner.fqn + ".Form." + name
            self.rel = owner.rel[:-4] + "/" + object_path("Form", name)
            uid = xml(dump.path(self.rel))[0].get("uuid")
        if name != body.get("member"):
            raise ValueError(tr("Состав объекта изменился. Обновите дерево."))
        self.words = [name, uid] if uid else [name]
        self.qualified = re.compile(r"(?<![\w.])(?:" + "|".join(SINGULAR[owner.kind]) + r")\." +
                                    re.escape(owner.name) + r"\.(?:(Форма|Form)\.)?\Z", re.I)

    def describe(self):
        return dict(target=self.fqn)

    def adopted(self, rel):
        return False

    def owns(self, kind, name):
        return OWNER_KIND.get(kind.casefold()) == self.owner.kind and name.casefold() == self.owner.key

    def query(self, before, after):
        """Resolve a simple table or alias within this statement. An unknown source proves nothing."""
        if before.endswith(("&", "&amp;")):
            return None
        keyword = re.search(r"\b(?:КАК|AS)\s+\Z", before, re.I)
        if keyword and not commented(before[line_start(before, keyword.start()):keyword.start()]):
            return None
        before = before.rsplit(";", 1)[-1]
        alias = re.search(r"(\w+)\s*\.\s*\Z", before)
        statement = before + self.field.name + after.split(";", 1)[0]
        sources = [(kind, name) for kind, name, label in TABLE.findall(statement)
                   if not alias or (label or name).casefold() == alias[1].casefold()]
        if len(sources) != 1 or sources[0][0].casefold() not in KIND_BY_NAME:
            return QUERY_FIELD
        return "запрос" if self.owns(*sources[0]) else None

    def tabular_sections(self, rel):
        path = rel.partition("/Forms/")[0].partition("/Ext/")[0] + ".xml"
        if path not in self.sections:
            found = []
            for dump in self.owner.dumps:
                try:
                    root = xml(dump.path(path))
                    found.append({n.text.casefold() for n in root.findall("*/ChildObjects/TabularSection/Properties/Name")
                                  if n.text})
                except (OSError, ValueError, SyntaxError):
                    pass  # An incomplete dump cannot rule out a reference.
            # External files of different folders may share a name: a section must be in each of them.
            merge = set.union if "/" in path else set.intersection
            self.sections[path] = merge(*found) if found else set()
        return self.sections[path]

    def other(self, rel, names):
        if names and names[0] in METADATA:
            names = names[1:]
        if len(names) >= 2 and names[0] in OWNER_KIND:
            return not self.owns(*names[:2])
        if (not names or names[0] not in SELF | {"объект", "object", "запись"} or self.owner.own(rel)
                or not rel.endswith(("/Ext/ObjectModule.bsl", "/Ext/Form/Module.bsl", "/Ext/Form.xml"))):
            return False
        return not self.field or len(names) == 1 or len(names) == 2 and names[1] in self.tabular_sections(rel)

    def string(self, code, token, match):
        # A doubled quote opens or closes a value of the query, so two slashes inside it are no comment.
        lead = code.lead(token, match.start()).replace('""', '"')
        if commented(EOL.split(lead)[-1]):
            return None
        if not self.field:
            if form := self.qualified.search(lead):
                return "имя в строке" if form[1] else "форма по имени"
            if token.group()[1:-1].strip().casefold() == self.words[0].casefold():
                return "форма по имени"
            return None
        function, names, _ = code.call(token.start())
        if not names and function in MESSAGES | TRANSLATE:
            return None
        if QUERY.search(lead):
            return self.query(lead, code.tail(token, match.end()))
        return LITERAL

    def code(self, code, rel, match, same):
        token = code.token(match.start())
        if not token:
            return None
        if token.group()[0] in '"|':
            return self.string(code, token, match)
        names, _ = code.chain(match.start())
        if self.other(rel, names):
            return None
        if not self.field:
            return "форма по имени" if names and names[-1] in ("формы", "forms") else None
        if code.next(match.end()) == "(" or not names and not self.owner.own(rel):
            return None
        kind = self.field.classify(rel, code.text, match)
        return "по имени" if kind == "По имени" else "код"

    def markup(self, rel, text, match, stack, extends):
        tags = {tag for tag, _ in stack}
        if "BaseForm" in tags or stack[-1][0] == "Name":
            return None
        if match.group().casefold() != self.words[0].casefold():
            return "UUID" if rel != self.rel else None
        if not self.field:
            form = self.qualified.search(text, max(0, match.start() - 256), match.start())
            if not form or not form[1]:
                return None
        elif tags & QUERIES:
            before = text[text.rfind(">", 0, match.start()) + 1:match.start()]
            if commented(EOL.split(before)[-1]):
                return None
            return self.query(before, text[match.end():text.find("<", match.end())])
        elif self.field.classify(rel, text, match) == "По имени":
            path = re.search(r"([\w.]+)\.\Z", text[max(0, match.start() - 512):match.start()])
            if path and self.other(rel, path[1].casefold().split(".")):
                return None
            return None if stack[-1][0] in TEXTS + ("title", "Title") else "по имени"
        if rel.endswith("/Ext/Rights.xml"):
            return "права роли"
        return "форма" if rel.endswith("/Ext/Form.xml") else "свойство"


CONDITION = re.compile(r"<(?:[\w.-]+:)?condition\b[^>]*(?<!/)>(.*?)</(?:[\w.-]+:)?condition\s*>", re.S)
XML_LITERAL = re.compile(r"<!--.*?-->|<!\[CDATA\[.*?]]>", re.S)
XML_PART = re.compile(r"<!--.*?-->|<!\[CDATA\[(.*?)]]>|&(?:#\d+|#x[\da-fA-F]+|amp|quot|apos|lt|gt);", re.S)
ROLE_HEADER = re.compile(r"<(?:[\w.-]+:)?(object|restrictionTemplate)\b[^>]*>\s*<(?:[\w.-]+:)?name\b[^>]*>(.*?)</(?:[\w.-]+:)?name>", re.S)
QUERY_COMMENT = re.compile(r'"(?:[^"]|"")*"|//[^\r\n]*|/\*.*?\*/', re.S)


def mask_comment(match):
    return match[0] if match[0].startswith('"') else " " * len(match[0])


def xml_text(raw):
    """Map decoded characters back to the source, for navigation in the original XML."""
    if "&" not in raw and "<" not in raw:
        return raw, range(len(raw))
    parts, offsets, cursor = [], [], 0
    for token in XML_PART.finditer(raw):
        parts.append(raw[cursor:token.start()])
        offsets.extend(range(cursor, token.start()))
        if token[1] is not None:
            parts.append(token[1])
            offsets.extend(range(token.start(1), token.end(1)))
        elif token[0].startswith("&"):
            parts.append(unescape(token[0]))
            offsets.append(token.start())
        cursor = token.end()
    parts.append(raw[cursor:])
    offsets.extend(range(cursor, len(raw)))
    return "".join(parts), offsets


def role_owner(text, markup, pos):
    # Read the nearest object or template header only for a matching condition.
    size = 512
    while True:
        start = max(0, pos - size)
        headers = list(ROLE_HEADER.finditer(markup, start, pos))
        if headers:
            header = headers[-1]
            name, _ = xml_text(text[header.start(2):header.end(2)])
            return header[1], name.strip()
        if not start:
            return "object", ""
        size *= 2


CONDITION_TOKEN = re.compile(r"\w+|\S")
DOT = re.compile(r"\s*\.")
BRANCH = words("Тогда Then Иначе Else КонецЕсли EndIf")
CONSTANTS = re.compile(r"(?<!\w)(?:Константы|Constants)(?!\w)", re.I)
# Tables a template can receive. A role or a subsystem has no records to restrict.
TABLES = frozenset(("Catalog", "Document", "DocumentJournal", "ExchangePlan", "ChartOfCharacteristicTypes", "ChartOfAccounts",
                    "ChartOfCalculationTypes", "BusinessProcess", "Task", "Sequence", *REGISTERS))


def condition_words(query, matches):
    """Read each gap once. Parentheses inside quoted arguments do not close the call."""
    offset, prev, last, quoted, call = 0, "", "", False, 0
    for match in matches:
        for token in CONDITION_TOKEN.finditer(query, offset, match.start()):
            word = token[0].casefold()
            if word == '"':
                quoted = not quoted
            elif not quoted and word == "(" and (call or prev == "#"):
                call += 1
            elif not quoted and word == ")" and call:
                call -= 1
            prev, last = last, word
        yield match, prev, last, quoted, call
        offset = match.start()


def restriction_filter(target, query, context):
    """Classify a name by its neighbours and the owner of this condition."""
    tag, owner = context
    field = isinstance(target, Member)
    obj = target.owner if field else target
    parts = owner.casefold().split(".", 2)
    own = tag == "restrictionTemplate" and obj.kind in TABLES or parts[:2] == [obj.kind.casefold(), obj.key]
    named = not field and any(m[0].casefold() == obj.key and obj.reference(query, m.start())
                              for m in word_pattern([obj.key]).finditer(query))
    constants = obj.kind == "Constant" and CONSTANTS.search(query)

    def classify(match, prev, last, quoted, call):
        if not field and obj.reference(query, match.start()):
            return "запрос"
        if not field and obj.kind in ("SessionParameter", "FunctionalOption"):
            kind = "запрос" if obj.kind == "SessionParameter" else POSSIBLE
            return kind if last == "&" else None
        if last in ("#", "&", "как", "as"):
            return None
        # A prefix proves nothing: an alias or a field may be called Документ or repeat the owner. An extra row is cheaper.
        if field:
            return QUERY_FIELD
        if obj.kind in FIELDS:
            return None if obj.kind == "Constant" and last == "." and not constants else MEMBER
        if last == ".":
            return None
        if quoted:
            return "запрос" if own and call else None
        start = not last or prev == "#" and last in BRANCH
        qualifier = (own or named) and DOT.match(query, match.end())
        return "запрос" if own and start or qualifier else None

    return classify


def restriction_title(context):
    tag, owner = context
    return tr("шаблон {name}", {"name": owner}) if tag == "restrictionTemplate" else owner


class ConditionMatch:
    def __init__(self, match, raw, offsets, start, context):
        self.match, self.context = match, context
        first, last = offsets[match.start()], offsets[match.end() - 1]
        self.pos = start + first
        end = raw.index(";", last) + 1 if raw.startswith("&#", last) else last + 1
        self.length = len(raw[first:end].encode("utf-16-le")) // 2

    def start(self):
        return self.pos

    def group(self):
        return self.match.group()


def places(text, matches):
    """Open elements as [tag, name] around each match. A match in a comment has none."""
    stack, tags = [], TAG.finditer(text)
    tag = next(tags, None)
    for match in matches:
        while tag and tag.end() <= match.start():
            closing, name, attributes = tag.groups()
            if closing and stack:
                if name == "Name" and len(stack) > 2 and stack[-2][0] == "Properties":
                    stack[-3][1] = text[text.rfind(">", 0, tag.start()) + 1:tag.start()].strip()
                stack.pop()
            elif name and not attributes.endswith("/"):
                stack.append(opened(tag))
            tag = next(tags, None)
        if tag and tag.start() < match.start():
            yield match, [*stack, opened(tag)] if tag[2] else []
        else:
            yield match, stack[:]


def opened(tag):
    key = re.search(r'\sname="([^"]*)"', tag[3])
    return [tag[2], key[1] if key else ""]


def category(kind, rel):
    if kind == POSSIBLE:
        return "Возможно"
    if kind == "запрос":
        return "Запросы"
    if rel.endswith("/Ext/Rights.xml"):
        return "Права"
    if rel.endswith("/Ext/Form.xml"):
        return "Формы"
    return "Код" if rel.lower().endswith(".bsl") else "Метаданные"


class Search:
    def __init__(self, target, dumps, scopes, unread, workspace):
        self.target, self.dumps, self.scopes, self.unread = target, dumps, scopes, unread
        self.nested = {dump: workspace.nested(dump) for dump, _, _ in dumps}
        self.rows, self.error = [], ""
        self.kind, self.shown = None, False
        self.files = self.scanned = self.reading = 0
        self.attributes = {}
        self.done, self.stopped = threading.Event(), threading.Event()
        self.touch()
        self.pattern = word_pattern(target.words)
        # The byte filter knows only Russian and English letters.
        plain = all(re.fullmatch("[А-Яа-яЁёA-Za-z_0-9-]+", word) for word in target.words)
        self.needles = [w.encode().translate(_FOLD) for w in target.words] if plain else []
        self.filter = core.UsageFilter(_FOLD, self.needles) if core and self.needles else None

    def touch(self):
        self.asked = time.monotonic()

    def over(self):
        return self.stopped.is_set() or time.monotonic() - self.asked > ABANDONED

    def run(self):
        try:
            jobs = []
            for order, (dump, project, extends) in enumerate(self.dumps):
                names = []
                nested = self.nested[dump]
                try:
                    if dump.external and not dump.source_root.exists():
                        dump.path(dump.external).stat()
                        names.append(dump.external)
                    else:
                        for rel, _ in (files(dump, nested) if nested else files(dump)):
                            if rel != "ConfigDumpInfo.xml":
                                names.append(rel)
                            if self.over():
                                raise ValueError(tr("Поиск остановлен."))
                except (OSError, ValueError):
                    if not order or self.over():
                        raise
                    self.unread.append(project)
                    continue
                jobs += [(order, dump, project, extends, names[i:i + CHUNK]) for i in range(0, len(names), CHUNK)]
                self.files += len(names)
            jobs = iter(jobs)
            for job in jobs:
                self.rows += self.scan(*job)
                if self.scanned > 10 * CHUNK and self.reading > SLOW * self.scanned:
                    break
            with ThreadPoolExecutor(max_workers=4) as pool:
                for rows in pool.map(localized(lambda job: self.scan(*job)), jobs):
                    self.rows += rows
            if self.over():
                raise ValueError(tr("Поиск остановлен."))
            self.rows.sort(key=lambda row: row[0])
            self.rows = [row for _, row in self.rows]
            self.unread.sort()
        except Exception as exc:
            self.rows, self.error = [], str(exc) or type(exc).__name__
        finally:
            self.done.set()

    def scan(self, order, dump, project, extends, names):
        result = []
        for rel in names:
            if self.over():
                break
            started = time.monotonic()
            try:
                with open(os.path.join(dump.root, rel), "rb", buffering=0) as stream:
                    raw = stream.read()
                self.reading += time.monotonic() - started
                utf16 = raw.startswith((b"\xff\xfe", b"\xfe\xff"))
                missed = self.needles and not utf16 and not self.contains(raw)
                # Without the UTF-8 mark the filter could miss a name in another encoding.
                if missed and rel.endswith("/Ext/Rights.xml") and b"&#" in raw:
                    missed = False
                if missed and raw.startswith(BOM_UTF8):
                    continue
                text = raw.decode("utf-16" if utf16 else "utf-8-sig")
                if "\0" in text:
                    raise ValueError(tr("Неизвестная кодировка."))
                if missed:
                    continue
            except (OSError, ValueError):
                self.unread.append((project + ": " if project else "") + rel)
                continue
            finally:
                self.scanned += 1
            found = self.code if rel.lower().endswith(".bsl") else self.markup
            seen, line, offset = {}, 1, 0
            for match, kind, method, note in found(rel, text, extends):
                pos = match.start()
                line += line_breaks(text, offset, pos)
                offset = pos
                # A role lists every attribute of the object and a string may be a common word. One row says it all.
                key = kind if kind in ("права роли", LITERAL, MEMBER, "по имени", QUERY_FIELD) else (line, kind)
                if kind in REASONS:
                    note, kind = REASONS[kind], POSSIBLE
                if kind == POSSIBLE and not note:
                    note = tr.mark("неизвестен тип значения") if method else tr.mark("совпало имя в XML")
                if key in seen:
                    seen[key]["mentions"] = seen[key].get("mentions", 1) + 1
                    continue
                start = line_start(text, pos)
                left = max(start, pos - TEXT // 2)
                right = min(line_end(text, pos), left + TEXT)
                source = text[left:right].strip()
                row = dict(kind=kind, group=category(kind, rel), path=self.scopes.get(dump, "") + rel, line=line,
                           match=match.group(),
                           column=len(text[start:pos].encode("utf-16-le")) // 2 + 1,
                           text="…" * (left > start) + source + "…" * (right < line_end(text, pos)))
                if project:
                    row["project"] = project
                if method:
                    row["method" if found == self.code else "element"] = method
                # Grouping, paging and MCP use the original kind. The page shows the note first.
                if note or ui_language.get() == "en":
                    row["note"] = tr(note or kind)
                seen[key] = row
                result.append(((kind == POSSIBLE, kind == OWN, kind, order, rel, line), row))
        return result

    def contains(self, raw):
        if self.filter:
            return self.filter.contains(raw)
        folded = raw.translate(_FOLD)
        return any(needle in folded for needle in self.needles)

    def members(self, rel):
        """Names of attributes and tabular sections which a module sees without a qualifier."""
        if rel not in self.attributes:
            self.attributes[rel] = frozenset().union(*(module_members(dump, rel)
                                                       for dump, _, extends in self.dumps if extends))
        return self.attributes[rel]

    def code(self, rel, text, extends):
        code = None
        for match in self.pattern.finditer(text):
            code = code or Code(text, lambda: self.members(rel))
            kind = self.target.code(code, rel, match, extends and rel == self.target.rel)
            if kind:
                i = code.method(match.start())
                if kind == "расширение":
                    # The annotation stands before the declaration it belongs to.
                    i = next((n for n, head in enumerate(code.heads) if head[2] > match.start()), None)
                method = code.heads[i][1] if i is not None else tr(BODY)
                if code.deleted(match.start()):
                    yield match, POSSIBLE, method, tr.mark("в блоке #Удаление, не выполняется")
                else:
                    yield match, kind, method, ""

    def role_matches(self, rel, text, extends):
        # Only inspect the nearest tag on a normal dump. CDATA and numeric entities
        # can hide a match, so include whole conditions in that case.
        special = "<!" in text
        markup = XML_LITERAL.sub(lambda m: " " * len(m[0]), text) if special else text
        matches = self.pattern.finditer(markup)
        if special or "&#" in text:
            matches = merge(matches, CONDITION.finditer(markup), key=lambda m: m.start())
        cursor = 0
        for match in matches:
            if match.start() < cursor:
                continue
            start = markup.rfind("<", 0, match.start() + 1)
            tag = ELEMENT.match(markup, start)
            if not tag:
                continue
            if tag[1] == "condition":
                part = CONDITION.match(markup, start)
                if part:
                    cursor = part.end()
                    yield from self.restriction_matches(rel, text, markup, part, extends)
            else:
                stack = [("Rights", ""), ("object", ""), (tag[1], "")]
                kind = self.target.markup(rel, markup, match, stack, extends)
                if kind:
                    yield match, kind, "", ""

    def restriction_matches(self, rel, text, markup, part, extends):
        raw = text[part.start(1):part.end(1)]
        query, offsets = xml_text(raw)
        if "//" in query or "/*" in query:
            query = QUERY_COMMENT.sub(mask_comment, query)
        if not self.pattern.search(query):
            return
        context = role_owner(text, markup, part.start())
        title = restriction_title(context)
        stack = [("Rights", ""), context, ("condition", "")]
        target = self.target
        field = isinstance(target, Member) and target.field
        classify = restriction_filter(target, query, context) if field or isinstance(target, Object) else None
        key = target.words[0].casefold()
        for match, prev, last, quoted, call in condition_words(query, self.pattern.finditer(query)):
            if classify and match[0].casefold() == key:
                kind = classify(match, prev, last, quoted, call)
            else:
                kind = target.markup(rel, query, match, stack, extends)
            if kind:
                yield ConditionMatch(match, raw, offsets, part.start(1), context), kind, title, ""

    def markup(self, rel, text, extends):
        if extends and self.target.adopted(rel) and "<ObjectBelonging>Adopted<" in text:
            match = re.search(r"<Name>", text)
            if match:
                yield match, "заимствован в расширении", "", ""
        if rel.endswith("/Ext/Rights.xml"):
            yield from self.role_matches(rel, text, extends)
            return
        for match, stack in places(text, self.pattern.finditer(text)):
            kind = self.target.markup(rel, text, match, stack, extends) if stack else None
            if kind:
                yield match, kind, ".".join(name for _, name in stack[2:] if name), ""


def group(workspace, project_id, linked=None):
    """Start with the selected project and include only its configuration and linked projects."""
    source = workspace.require(workspace.state["projects"], project_id or "main")
    owner = source["owner"] or source["id"]
    main = workspace.resolve(prefix(source["id"]) + "Configuration.xml")[0]
    objects = registered(main)
    commons = {name for kind, name in objects if kind == "CommonModule"}
    result, unread = [(main, source["label"] if project_id else "", True)], []
    scopes = {main: prefix(source["id"])} if project_id else {}
    for project in list(workspace.state["projects"]):
        if project == source or (project.get("owner") or project["id"]) != owner:
            continue
        try:
            dump = workspace.resolve(prefix(project["id"]) + "Configuration.xml")[0]
            other = registered(dump)
            commons.update(name for kind, name in other if kind == "CommonModule")
            if linked is not None and other:
                linked.append((dump, project["label"], other))
            result.append((dump, project["label"], not dump.external))
            if project_id:
                scopes[dump] = prefix(project["id"])
        except (OSError, ValueError, SyntaxError, IndexError):
            unread.append(project["label"])
    return result, scopes, unread, objects, commons


def registered(dump):
    result = {}
    if not dump.external:
        for item in xml(dump.path("Configuration.xml"))[0].findall("ChildObjects/*"):
            name = (item.text or "").strip()
            result[item.tag, name.casefold()] = name
    return result


def requested(body):
    """What a request asks to find, without the case of letters."""
    return [str(body[k]).casefold() if body.get(k) is not None else ""
            for k in ("fqn", "modulePath", "method", "member", "ref")]


def start(workspace, body, key):
    project_id = body.get("projectId")
    allow_missing = body.get("allowMissing") is True and "member" not in body and "ref" not in body
    linked = [] if allow_missing else None
    dumps, scopes, unread, objects, commons = group(workspace, project_id, linked)
    main = dumps[0][0]
    if body.get("fqn") is not None:
        if body.get("method") is not None:
            raise ValueError("Укажите либо fqn объекта, либо modulePath и method.")
        sources = [dump for dump, _, _ in dumps]
        target = Object(main, body["fqn"], objects, sources, commons, allow_missing=allow_missing)
        if target.missing:
            for dump, label, other in linked:
                if (target.kind, target.key) in other:
                    target = Object(dump, body["fqn"], other, sources, commons)
                    target.defined_in = label
                    break
        if "member" in body:
            target = Member(main, target, body)
    else:
        target = Method(main, body["modulePath"], body.get("method"), commons)
    search = Search(target, dumps, scopes, unread, workspace)
    search.project_id = project_id or "main"
    search.entry = prefix(search.project_id) + "Configuration.xml"
    search.requested = requested(body)
    with _LOCK:
        while len(_SEARCHES) >= KEEP:
            old = next((k for k, s in _SEARCHES.items() if s.done.is_set() or s.over()), None)
            if old is None:
                raise ValueError(tr("Слишком много поисков одновременно. Дождитесь завершения одного из них и повторите."))
            del _SEARCHES[old]
        _SEARCHES[key] = search
    threading.Thread(target=localized(search.run), daemon=True).start()
    return search


def request(workspace, body):
    key, offset, limit, wait = (body.get(k, d) for k, d in (("searchId", None), ("offset", 0), ("limit", 100), ("wait", WAIT)))
    if (not isinstance(key, str) or not re.fullmatch(r"[\w-]{8,64}", key) or type(offset) is not int or offset < 0
            or type(limit) is not int or not 1 <= limit <= 1000 or type(wait) is not int or not 0 <= wait <= WAIT):
        raise ValueError(tr("Неверный запрос поиска."))
    with _LOCK:
        search = _SEARCHES.get(key)
        if search:
            _SEARCHES.move_to_end(key)
    if body.get("stop"):
        if search:
            search.stopped.set()
        return {}
    if not search:
        if body.get("fqn") is None and body.get("modulePath") is None:
            raise ValueError(tr("Поиск не найден или устарел. Укажите fqn объекта или modulePath и method, без searchId."))
        if offset:
            raise ValueError("Поиск не найден или устарел. Начните его заново без searchId и offset.")
        search = start(workspace, body, key)
    elif any(requested(body)) and requested(body) != search.requested:
        raise ValueError("Этот searchId относится к поиску другого объекта или метода. Начните новый поиск без searchId.")
    elif body.get("projectId") and body["projectId"] != search.project_id:
        raise ValueError(tr("Поиск относится к другому проекту."))
    if search.dumps[0][0] is not workspace.resolve(search.entry)[0]:
        raise ValueError(tr("Поиск относится к другому проекту."))
    kind = body.get("kind")
    if kind is None and (offset or not search.shown):
        kind = search.kind  # The next page and a repeated request keep the group.
    elif offset and kind != search.kind:
        raise ValueError("Страницы другой группы начинаются с offset=0.")
    search.kind = kind
    search.touch()
    finished = search.done.wait(wait)
    search.touch()
    result = dict(search.target.describe(), searchId=key)
    if not finished:
        return dict(result, state="running", scanned=search.scanned, files=search.files)
    if search.error:
        with _LOCK:
            _SEARCHES.pop(key, None)
        raise ValueError(search.error)
    kinds = Counter(row["kind"] for row in search.rows)
    if kind is not None and kind not in kinds:
        search.kind = None
        raise ValueError(f'Группы "{kind}" в результате нет. Есть: {", ".join(kinds) or "ничего не найдено"}.')
    rows = [row for row in search.rows if kind is None or row["kind"] == kind]
    more, search.shown = offset + limit < len(rows), True
    result.update(state="done", files=search.files, kinds=kinds, total=len(rows), excluded=tr(EXCLUDED),
                  groups=Counter(row["group"] for row in rows),
                  results=rows[offset:offset + limit], hasMore=more, nextOffset=offset + limit if more else None)
    if search.unread:
        result.update(unread=search.unread[:20], unreadTotal=len(search.unread))
    return result
