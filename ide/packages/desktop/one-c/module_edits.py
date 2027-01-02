"""Prepare a single module publication from edits against the same saved revision."""

from bisect import bisect_right
import codecs
from difflib import get_close_matches
from itertools import pairwise

from language import tr
from module_methods import EOL, Module, edit, line_breaks
from sources import encode_text


def module_update(raw, body):
    if "edits" in body:
        if set(body) != {"path", "revision", "edits"}:
            raise ValueError(tr("Передайте edits отдельно от других изменений модуля."))
        return Fragments(raw).apply(body["edits"])
    if "method" in body:
        updated, lines = edit(raw, body["method"])
        return updated, {"method": lines}
    text = body.get("text")
    if not isinstance(text, str) or "\x00" in text:
        raise ValueError(tr("Некорректный текст модуля"))
    # 新建空模块没有可继承的换行符，首次写入和平台导出都使用 CRLF。
    return encode_text(raw, text, empty_eol="\r\n", keep_lines=True), {}


def refusal(index, reason):
    return ValueError(tr("Модуль не записан. Исправьте edits[{index}]. {reason}", dict(index=index, reason=reason)))


class Fragments:
    def __init__(self, raw):
        self.bom = codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b""
        self.original = raw.decode("utf-8-sig")
        self.text = EOL.sub("\n", self.original)
        # The column within a line is the same on disk and in read_module_source.
        self.starts = [0, *(m.end() for m in EOL.finditer(self.text))]
        self.disk = [0, *(m.end() for m in EOL.finditer(self.original))]
        self.module = None
        self.replacement_bytes = 0

    def line(self, pos):
        return bisect_right(self.starts, pos)

    def offset(self, pos):
        i = self.line(pos) - 1
        return self.disk[i] + pos - self.starts[i]

    def separator(self, pos):
        # Like edit_module_method, prefer the current line, then the preceding one.
        if len(self.disk) == 1:
            return "\r\n"
        i = min(self.line(pos), len(self.disk) - 1)
        return EOL.match(self.original, self.offset(self.starts[i] - 1)).group()

    def by_lines(self, change, new):
        first, last = change.get("startLine"), change.get("endLine")
        count = len(self.starts)
        if (change.keys() - {"startLine", "endLine", "newText"} or type(first) is not int or type(last) is not int
                or not 1 <= first <= count or not first - 1 <= last <= count):
            raise ValueError(tr("Укажите строки от 1 до {count}. Для вставки перед N передайте startLine=N и endLine=N−1.",
                                dict(count=count)))
        start = self.starts[first - 1]
        if last < first and not new:
            raise ValueError(tr("Укажите текст для вставки в newText."))
        end = self.starts[last] if last < count else len(self.text)
        block = new.removesuffix("\n") if last < count else new
        block = block.replace("\n", self.separator(start))
        if new and last < count:
            # A replacement inherits the final separator. An insertion precedes the current line.
            if last >= first:
                block += self.separator(end - 1)
            elif start < len(self.text) or new.endswith("\n"):
                block += self.separator(start)
        return start, end, block

    def hint(self, old, start, end):
        target = old.split("\n", 1)[0]
        if end - start > 32000 or not 1 <= len(target) <= 160:
            return ""
        lines = self.text[start:end].split("\n")
        near = get_close_matches(target, (s for s in lines if 0 < len(s) <= 160), n=1)
        if not near:
            return ""
        return tr(" Похожая строка {line} — {text}", dict(line=self.line(start) + lines.index(near[0]), text=near[0]))

    def occurrences(self, old, start, end, replace_all):
        pos = self.text.find(old, start, end)
        if pos < 0:
            raise ValueError(tr("Совпадений oldText — 0. Сверьте текст с read_module_source.") +
                             self.hint(old, start, end))
        count, lines = 0, {}
        while pos >= 0:
            count += 1
            if replace_all or count == 1:
                yield pos
            if not replace_all:
                lines[self.line(pos)] = None
            # Include overlapping matches in the count and in the common overlap check.
            pos = self.text.find(old, pos + 1, end)
        if count > 1 and not replace_all:
            raise ValueError(tr("Совпадений oldText — {count}. Строки {lines}. Уточните текст, укажите method "
                                "или передайте all=true.", dict(count=count, lines=", ".join(map(str, lines)))))

    def by_text(self, change, new):
        old, name = change["oldText"], change.get("method")
        if (change.keys() - {"oldText", "newText", "all", "method"} or not isinstance(old, str) or not old
                or not isinstance(change.get("all", False), bool)
                or "method" in change and (not isinstance(name, str) or not name)):
            raise ValueError(tr("Передайте непустой oldText, при необходимости укажите имя method или all=true."))
        old = EOL.sub("\n", old)
        start, end = 0, len(self.text)
        if name:
            if self.module is None:
                self.module = Module(self.text)
            start, end = self.module.lines(self.module.one(name))
            if end < len(self.text):
                end += 1
        blocks = {}
        for pos in self.occurrences(old, start, end, change.get("all")):
            eol = self.separator(pos) if "\n" in new else "\n"
            if eol not in blocks:
                block = new.replace("\n", eol)
                blocks[eol] = block, len(block.encode())
            block, size = blocks[eol]
            self.reserve(size)
            yield pos, pos + len(old), block

    def reserve(self, size):
        # Apply the Reader request limit to the expanded replacements too, especially with all=true.
        self.replacement_bytes += size
        if self.replacement_bytes > 32 * 1024 * 1024:
            raise ValueError(tr("Текст замен превышает 32 МБ. Уточните oldText или ограничьте поиск методом."))

    def resolve(self, change):
        if not isinstance(change, dict) or not isinstance(change.get("newText"), str) or "\0" in change["newText"]:
            raise ValueError(tr("Передайте строку newText без нулевых символов."))
        new = EOL.sub("\n", change["newText"])
        if "oldText" in change:
            yield from self.by_text(change, new)
        else:
            start, end, block = self.by_lines(change, new)
            self.reserve(len(block.encode()))
            yield start, end, block

    def apply(self, edits):
        if not isinstance(edits, list) or not 1 <= len(edits) <= 50:
            raise ValueError(tr("Передайте от 1 до 50 правок в edits."))
        changes, results = [], []
        for index, change in enumerate(edits):
            before = len(changes)
            try:
                changes.extend((start, end, index, block) for start, end, block in self.resolve(change))
            except ValueError as exc:
                raise refusal(index, str(exc)) from exc
            results.append(dict(count=len(changes) - before, ranges=[]))
        changes.sort()
        for (left, right, a, _), (start, end, b, _) in pairwise(changes):
            if start < right or left == right == start == end:
                raise refusal(max(a, b), tr("Пересечение с edits[{other}] в строке {line}. Разделите участки "
                                            "или объедините правки.", dict(other=min(a, b), line=self.line(start))))
        return self.render(changes, results)

    def render(self, changes, results):
        parts, cursor = [], 0
        for start, end, index, block in changes:
            parts.extend((self.original[cursor:self.offset(start)], block))
            cursor = self.offset(end)
        parts.append(self.original[cursor:])
        text = "".join(parts)
        # Neighbouring CR and LF may have become one separator after a deletion.
        pos, line = 0, 1
        for i, (_, _, index, block) in enumerate(changes):
            start = pos + len(parts[2 * i])
            first = line + line_breaks(text, pos, start)
            pos = start + len(block)
            last = first + line_breaks(text, start, pos - 1) if block else first - 1
            line = first + line_breaks(text, start, pos)
            results[index]["ranges"].append(dict(startLine=first, endLine=last))
        return self.bom + text.encode("utf-8"), {"edits": results}
