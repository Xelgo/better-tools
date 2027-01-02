"""Exact borders of BSL methods. An edit replaces only the bytes of one method."""
import codecs
import re
from dataclasses import dataclass

from language import tr

# A string continues on the next line with "|". Comments and directives may stand in between.
TOKEN = re.compile(r"""//[^\r\n]*|\#[^\r\n]*|["|](?:[^"\r\n]|"")*(?P<close>"?)|'[^'\r\n]*'|\w+|[^\w\s]""")
EOL = re.compile(r"\r\n|\r|\n")
DIRECTIVES = {word: (kind, action) for kind, action, words in (
    ("if", "open", "если if"), ("if", "else", "иначеесли elsif иначе else"), ("if", "close", "конецесли endif"),
    ("region", "open", "область region"), ("region", "close", "конецобласти endregion"),
    ("insert", "open", "вставка insert"), ("insert", "close", "конецвставки endinsert"),
    ("delete", "open", "удаление delete"), ("delete", "close", "конецудаления enddelete"),
) for word in words.split()}
ENDINGS = {"процедура": ("конецпроцедуры", "endprocedure"), "функция": ("конецфункции", "endfunction")}
ENDINGS.update(procedure=ENDINGS["процедура"], function=ENDINGS["функция"])
ENDS = {word for words in ENDINGS.values() for word in words}


def method_head(keyword, name, opening):
    return keyword in ENDINGS and re.fullmatch(r"[^\W\d]\w*", name) and opening == "("


@dataclass(eq=False)
class Block:
    kind: str
    name: str
    start: int
    in_string: bool
    stop: int = 0


@dataclass
class Token:
    start: int
    end: int
    word: str
    blocks: tuple


@dataclass
class Method:
    name: str
    start: int
    end: int
    blocks: tuple
    annotations: list
    decorators: list
    kind: str
    declaration: int
    signature_end: int
    export: bool


class Module:
    """Methods, regions and the start of the module body. Broken text has no reliable borders."""

    def __init__(self, text, title="Границы методов не определены"):
        self.text, self.title = text, title
        self.methods, self.regions = [], []
        self.variables = 0
        self.body = None
        self.tokens = self.scan()
        self.parse()

    def fail(self, pos, reason):
        raise ValueError(f"{self.title}, строка {line_number(self.text, pos)}: {reason}")

    def scan(self):
        tokens, blocks, in_string = [], (), False
        for match in TOKEN.finditer(self.text):
            value, start = match.group(), match.start()
            if value.startswith("//"):
                continue
            if value[0] == "#":
                if self.text[line_start(self.text, start):start].strip():
                    self.fail(start, "директива препроцессора стоит не в начале строки.")
                word, name = re.match(r"#\s*(\w*)\s*(\w*)", value).groups()
                kind, action = DIRECTIVES.get(word.casefold(), (None, None))
                if action == "open":
                    blocks += (Block(kind, name, start, in_string),)
                elif action:
                    if not blocks or blocks[-1].kind != kind:
                        self.fail(start, f"#{word} без начала блока.")
                    block, blocks = blocks[-1], blocks[:-1]
                    block.stop = start
                    # Alternative branches and the text after a deletion continue the same string.
                    if action == "else" or kind == "delete":
                        in_string = block.in_string
                    if action == "else":
                        blocks += (Block(kind, name, start, in_string),)
                value = "#"
            elif in_string != (value[0] == "|"):
                self.fail(start, "не закрыта строка." if in_string else "продолжение строки без её начала.")
            elif value[0] in '"|':
                in_string = not match["close"]
                value = '"'
            tokens.append(Token(start, match.end(), value.casefold(), blocks))
        if in_string:
            self.fail(tokens[-1].start, "не закрыта строка.")
        if blocks:
            self.fail(blocks[-1].start, "не закрыт блок препроцессора.")
        return tokens

    def word(self, i):
        """Keywords after a dot are ordinary property names."""
        if i >= len(self.tokens) or i and self.tokens[i - 1].word == ".":
            return ""
        return self.tokens[i].word

    def closing(self, i, end):
        """Index after the matching end character of a declaration."""
        first, depth = self.tokens[i], 0
        while i < len(self.tokens):
            word = self.word(i)
            if word in ENDINGS or word in ENDS:
                break
            depth += (word == "(") - (word == ")")
            i += 1
            if word == end and not depth:
                return i
        self.fail(first.start, f'не найден символ "{end}" в объявлении.')

    def parse(self):
        i, first = 0, None
        while i < len(self.tokens):
            token, word = self.tokens[i], self.word(i)
            if word in ENDINGS or word in ("асинх", "async") and self.word(i + 1) in ENDINGS:
                i = self.method(i, i if first is None else first)
                first = None
            elif word == "&":
                first = i if first is None else first
                i += 2
                if self.word(i) == "(":
                    i = self.closing(i, ")")
            elif word in ("перем", "var"):
                i, first = self.closing(i, ";"), None
                self.variables = self.tokens[i - 1].end
            elif first is not None:
                self.fail(self.tokens[first].start, "после директивы компиляции или аннотации нет метода.")
            elif word in ENDS:
                self.fail(token.start, "окончание метода без начала.")
            else:
                if word == "#":
                    block = token.blocks[-1] if token.blocks else None
                    if block and block.kind == "region" and block.start == token.start:
                        self.regions.append(block)
                elif self.body is None and word != ";":
                    self.body = token
                i += 1
        if first is not None:
            self.fail(self.tokens[first].start, "после директивы компиляции или аннотации нет метода.")

    def method(self, i, first):
        start = self.tokens[first]
        declaration = self.tokens[i].start
        marks = [k for k in range(first, i) if self.tokens[k].word == "&"]
        annotations = [self.text[self.tokens[k].start:self.tokens[k + 1].end] for k in marks]
        decorators = [self.text[self.tokens[k].start:self.tokens[n - 1].end]
                      for k, n in zip(marks, marks[1:] + [i])]
        i += self.word(i) not in ENDINGS
        keyword = self.tokens[i]
        kind = self.text[keyword.start:keyword.end]
        ending = ENDINGS[self.word(i)]
        name = self.tokens[i + 1] if i + 1 < len(self.tokens) else start
        if not method_head(keyword.word, name.word, self.word(i + 2)):
            self.fail(start.start, "неполный заголовок метода.")
        title = self.text[name.start:name.end]
        i = self.closing(i + 2, ")")
        export = self.word(i) in ("экспорт", "export")
        signature_end = self.tokens[i if export else i - 1].end
        while self.word(i) not in ENDS:
            if i >= len(self.tokens) or self.word(i) in ENDINGS:
                self.fail(start.start, f'у метода "{title}" нет окончания.')
            i += 1
        end = self.tokens[i]
        if end.word not in ending:
            self.fail(end.start, f'окончание не соответствует виду метода "{title}".')
        if end.blocks != start.blocks:
            self.fail(start.start, f'блок препроцессора пересекает границу метода "{title}".')
        i += 1
        if self.word(i) == ";":
            end = self.tokens[i]
            i += 1
        self.methods.append(Method(title, start.start, end.end, start.blocks, annotations,
                                   decorators, kind, declaration, signature_end, export))
        return i

    def find(self, name):
        return [m for m in self.methods if m.name.casefold() == name.casefold()]

    def numbered(self):
        """Count each line break once, including between adjacent declarations."""
        previous, line = 0, 1
        for method in self.methods:
            start = line + line_breaks(self.text, previous, method.start)
            line = start + line_breaks(self.text, method.start, method.end)
            previous = method.end
            yield method, start, line

    def one(self, name):
        found = self.find(name)
        if not found:
            raise ValueError(f'Метод "{name}" не найден.')
        if len(found) > 1:
            places = ", ".join(str(line_number(self.text, m.start)) for m in found)
            raise ValueError(f'Метод "{name}" объявлен несколько раз, строки {places}. Правка по имени невозможна.')
        return found[0]

    def lines(self, method):
        """Whole lines of a method. A trailing comment belongs to it, other code does not."""
        start, end = line_start(self.text, method.start), line_end(self.text, method.end)
        tail = self.text[method.end:end].strip()
        if self.text[start:method.start].strip() or tail and not tail.startswith("//"):
            self.fail(method.start, f'на строках метода "{method.name}" есть другой код.')
        return start, end


def line_breaks(text, start=0, end=None):
    """Line breaks in text[start:end]. CR LF, a lone CR and LF each end a line, as in the editor and the analyzer.

    Counts may be added up over adjacent ranges, even if a border splits CR LF.
    """
    end = len(text) if end is None else end
    return (text.count("\n", start, end) + text.count("\r", start, end)
            - text.count("\r\n", start, end + 1))


def line_number(text, pos):
    return line_breaks(text, 0, pos) + 1


def outline(text):
    """Keep the declaration line even when annotations start earlier."""
    try:
        module = Module(text)
    except ValueError:
        # A half-written file still has an outline. Never guess its end lines.
        rows = []
        for number, line in enumerate(EOL.split(text), 1):
            tokens = TOKEN.finditer(line)
            keyword = next(tokens, None)
            if keyword and keyword[0].casefold() in ("асинх", "async"):
                keyword = next(tokens, None)
            name, opening = next(tokens, None), next(tokens, None)
            if opening and method_head(keyword[0].casefold(), name[0].casefold(), opening[0]):
                rows.append(dict(name=name[0], kind=keyword[0], line=number))
        return rows
    return [dict(name=m.name, kind=m.kind, line=start + line_breaks(text, m.start, m.declaration), endLine=end)
            for m, start, end in module.numbered()]


def line_start(text, pos):
    start = text.rfind("\n", 0, pos) + 1
    return max(start, text.rfind("\r", start, pos) + 1)


def line_end(text, pos):
    match = EOL.search(text, pos)
    return match.start() if match else len(text)


def previous_line(text, start):
    return line_start(text, start - (2 if text.endswith("\r\n", 0, start) else 1))


def comment_start(text, start):
    """Start of the comment block directly above, without blank lines in between."""
    while start:
        above = previous_line(text, start)
        if not text[above:start].lstrip().startswith("//"):
            break
        start = above
    return start


def new_method(source, name):
    if not isinstance(source, str) or not source.strip() or "\0" in source:
        raise ValueError("Передайте в source полный текст метода.")
    source = re.sub(r"\A(?:[^\S\r\n]*(?:\r\n|\r|\n))+", "", source).rstrip()
    module = Module(source, "Ошибка в source")
    if len(module.methods) != 1:
        raise ValueError(f"В source должен быть ровно один метод, найдено: {len(module.methods)}.")
    method = module.methods[0]
    if module.body or module.variables or any(t.word == "#" and not method.start < t.start < method.end
                                             for t in module.tokens) or module.lines(method)[1] != len(source):
        raise ValueError("В source есть текст вне метода. Оставьте метод, его директивы и комментарий перед ним.")
    if method.name.casefold() != name.casefold():
        raise ValueError(f'В source объявлен метод "{method.name}", а в name указан "{name}". '
                         "Для переименования удалите метод и добавьте новый.")
    return source, method


def insertion(module, after, region):
    """End of the line after which a new method goes."""
    text = module.text
    if after is not None:
        pos = module.lines(module.one(after))[1]
    elif region is not None:
        found = [r for r in module.regions if r.name.casefold() == region.casefold()]
        if len(found) != 1:
            raise ValueError(f'Область "{region}" ' + ("встречается несколько раз. Укажите after." if found
                                                      else "не найдена вне методов."))
        pos = line_end(text, len(text[:found[0].stop].rstrip()))
    elif module.methods:
        last = module.methods[-1]
        pos = module.lines(last)[1]
        for depth, block in enumerate(last.blocks):
            if block.kind != "if":
                continue
            # A branch can stop at #Else. Only #EndIf leaves the condition.
            close = next(t for t in module.tokens if t.start >= block.stop and len(t.blocks) == depth)
            if block not in module.methods[0].blocks or module.body and module.body.start > close.start:
                pos = close.end
                break
    else:
        before = text
        if module.body:
            # Stay inside a branch or region that also declares variables.
            outer = next((b.start for b in module.body.blocks if b.start >= module.variables), module.body.start)
            before = text[:comment_start(text, line_start(text, outer))]
        elif module.tokens and all(t.blocks for t in module.tokens[:-1]):
            # Only the final #EndIf leaves a guard around the entire template.
            blocks = module.tokens[0].blocks
            if blocks and blocks[0].kind == "if":
                stop = blocks[0].stop
                before = text[:stop if stop >= module.variables else module.tokens[-1].start]
        before = before.rstrip()
        pos = line_end(text, len(before)) if before else 0
    if pos < module.variables or module.body and pos > module.body.start:
        raise ValueError(tr("Метод должен стоять после объявлений переменных и до кода тела модуля. Укажите другое место."))
    return pos


def edit(raw, change, *, line_map=None):
    """Return the updated bytes and the changed lines. Deleted lines are numbered in the old text."""
    if not isinstance(change, dict) or change.keys() - {"action", "name", "source", "after", "region"}:
        raise ValueError("Некорректная правка метода.")
    action, name, source, after, region = map(change.get, ("action", "name", "source", "after", "region"))
    if action not in ("replace", "add", "delete") or not isinstance(name, str) or not name:
        raise ValueError("Укажите action (replace, add или delete) и имя метода.")
    if any(v is not None and not isinstance(v, str) for v in (after, region)) or None not in (after, region):
        raise ValueError("Укажите одно место: after или region.")
    if action != "add" and (after is not None or region is not None):
        raise ValueError("Параметры after и region нужны только для add.")
    if action == "delete" and source is not None:
        raise ValueError("Для delete параметр source не нужен.")
    text = raw.decode("utf-8-sig")
    module = Module(text)
    if action == "add":
        if module.find(name):
            raise ValueError(f'Метод "{name}" уже есть в модуле.')
        source, _ = new_method(source, name)
        start = end = insertion(module, after, region)
    else:
        method = module.one(name)
        start, end = module.lines(method)
        if action == "replace":
            source, new = new_method(source, name)
            if len(new.annotations) < len(method.annotations):
                raise ValueError(f'В source не хватает директив. Сейчас у метода: {", ".join(method.annotations)}.')
            if source[:new.start].strip():
                start = comment_start(text, start)
    if action == "delete":
        start = comment_start(text, start)
        first, last = line_number(text, start), line_number(text, end)
        separator = EOL.match(text, end)
        end = separator.end() if separator else end
        blank = re.compile(r"[^\S\r\n]*(?:\r\n|\r|\n|\Z)").match(text, end)
        # The blank line that separated the method goes away with it.
        if blank and not start:
            end = blank.end()
        elif blank and not text[previous_line(text, start):start].strip():
            start = previous_line(text, start)
        block = ""
    else:
        near = EOL.search(text, start)
        if not near and (line := line_start(text, start)):
            near = EOL.search(text, previous_line(text, line))
        eol = near.group() if near else "\r\n"
        source = block = EOL.sub(lambda _: eol, source)
        if action == "add":
            gap = len(EOL.findall(re.match(r"\s*", text[end:]).group()))
            if text[:start].strip():
                block = eol * 2 + block
            if text[end:].strip():
                block += eol * max(0, 2 - gap)
            elif not text:
                block += eol
        first = line_number(text, start) + line_breaks(block, 0, block.index(source))
        last = first + line_breaks(source)
    updated = text[:start] + block + text[end:]
    if line_map is not None:
        # Insertion after a method starts at the end of its last line. Deletion may take a blank line too.
        prefix = line_breaks(text, 0, start) + int(action == "add" and start > 0)
        suffix = line_breaks(text, end)
        if (not end or text[end - 1] in "\r\n") and (not block or block.endswith(("\r", "\n"))):
            suffix += 1
        if prefix:
            line_map.append((0, 0, prefix))
        if suffix:
            line_map.append((line_breaks(text) + 1 - suffix, line_breaks(updated) + 1 - suffix, suffix))
    bom = codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b""
    return bom + updated.encode("utf-8"), dict(startLine=first, endLine=last)
