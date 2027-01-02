"""Prepare a single module publication from edits against the same saved revision."""

from base64 import b64encode
from bisect import bisect_right
import codecs
from collections import Counter
from difflib import get_close_matches
from itertools import pairwise
import json
import unicodedata

from language import tr
from module_methods import EOL, Module, edit, line_breaks
from sources import encode_text

PLACES = 20


def module_update(raw, body):
    if "edits" in body:
        if set(body) != {"path", "revision", "edits"}:
            raise ValueError("Передайте edits отдельно от других изменений модуля.")
        return Fragments(raw).apply(body["edits"])
    if "method" in body:
        blocks = []
        updated, lines = edit(raw, body["method"], line_map=blocks)
        return updated, {"method": lines, "lineMap": blocks,
                         "changedLines": changed_bitmap(blocks, line_breaks(updated.decode("utf-8-sig")) + 1)}
    text = body.get("text")
    if not isinstance(text, str) or "\x00" in text:
        raise ValueError(tr("Некорректный текст модуля"))
    # 新建空模块没有可继承的换行符，首次写入和平台导出都使用 CRLF。
    updated = encode_text(raw, text, empty_eol="\r\n", keep_lines=True)
    details = {"changedLines": changed_lines(raw, text)} if body.get("trackChanges") is True else {}
    return updated, details


def matching_lines(before, after):
    """Yield unchanged blocks (old start, new start, length), counting from zero."""
    first, stop = 0, min(len(before), len(after))
    while first < stop and before[first] == after[first]:
        first += 1
    if first == len(before) == len(after):
        yield 0, 0, first
        return
    tail = 0
    while tail < stop - first and before[-1 - tail] == after[-1 - tail]:
        tail += 1
    # A second edit can mask a duplicated run at either boundary. Do not choose which copy survived.
    middle = set(before[first:len(before) - tail])
    middle.update(after[first:len(after) - tail])
    while first and before[first - 1] in middle:
        first -= 1
    while tail and before[-tail] in middle:
        tail -= 1
    yield 0, 0, first
    old, new = len(before) - tail, len(after) - tail
    if min(old, new) > first:
        # Only unique lines in the same order are anchors. A move invalidates both crossing anchors.
        counts = Counter(before)
        positions = {before[i]: i for i in range(first, old) if counts[before[i]] == 1}
        counts = Counter(after)
        anchors = [(positions[after[i]], i) for i in range(first, new)
                   if counts[after[i]] == 1 and after[i] in positions]
        right = [old] * len(anchors)
        for i in range(len(anchors) - 2, -1, -1):
            right[i] = min(right[i + 1], anchors[i + 1][0])
        high = first - 1
        a = b = first
        for i, (x, y) in enumerate(anchors):
            if high < x < right[i]:
                if x - a == y - b and before[a:x] == after[b:y]:
                    yield a, b, x - a + 1
                else:
                    yield x, y, 1
                a, b = x + 1, y + 1
            high = max(high, x)
    yield old, new, tail


def changed_lines(raw, text):
    before, after = EOL.split(raw.decode("utf-8-sig")), EOL.split(text)
    return changed_bitmap(matching_lines(before, after), len(after))


def changed_bitmap(blocks, count):
    extra, cursor = bytearray(), 0
    for _, start, size in blocks:
        if start > cursor:
            mark_lines(extra, cursor + 1, start)
        cursor = start + size
    if cursor < count:
        mark_lines(extra, cursor + 1, count)
    return b64encode(extra).decode("ascii")


def mark_lines(extra, first, last):
    extra.extend(bytes(max(0, last // 8 + 1 - len(extra))))
    for number in range(first, last + 1):
        extra[number // 8] |= 1 << (number % 8)


def refusal(index, reason):
    return ValueError(f"Модуль не записан. Исправьте edits[{index}]. {reason}")


def difference(line, expected, actual):
    reason = ""
    if expected == actual + "\n":
        reason = " В модуле нет переноса после строки."
    elif unicodedata.normalize("NFC", expected) == unicodedata.normalize("NFC", actual):
        reason = " Различается состав символов Unicode."
    elif "".join(expected.split()) == "".join(actual.split()):
        reason = " Различаются пробелы или табуляция."
    column = next((i for i, (a, b) in enumerate(zip(expected, actual)) if a != b), min(len(expected), len(actual)))

    def sample(value):
        start = max(0, column - 32)
        part = ("…" if start else "") + value[start:start + 80] + ("…" if len(value) > start + 80 else "")
        return json.dumps(part, ensure_ascii=False).replace("\u00a0", "\\u00a0")

    return f" Похожая строка {line}.{reason} В oldText {sample(expected)}, в модуле {sample(actual)}."


def separated(left, right):
    # A lone CR and a lone LF from different pieces must still count as two breaks.
    return "\r" + right if left.endswith("\r") and right.startswith("\n") else right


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
            raise ValueError(f"Укажите строки от 1 до {count}. Для вставки перед N передайте startLine=N и endLine=N−1. "
                             "Чтобы дописать в конец, замените последнюю строку её текстом с продолжением через LF.")
        start = self.starts[first - 1]
        if last < first and not new:
            raise ValueError("Укажите текст для вставки в newText.")
        end = self.starts[last] if last < count else len(self.text)
        block = new.removesuffix("\n") if last < count else new
        block = block.replace("\n", self.separator(start))
        if new and last < count:
            # A replacement inherits the final separator. An insertion precedes the current line.
            if last >= first:
                block += separated(block, self.separator(end - 1))
            elif start < len(self.text) or new.endswith("\n"):
                block += self.separator(start)
        return start, end, block

    def hint(self, old, start, end):
        target, newline, tail = old.partition("\n")
        if newline:
            # Among repeated first lines, use the occurrence with the longest matching prefix.
            pos = self.text.find(target + "\n", start, end)
            if pos >= 0:
                low, high = len(target) + 1, min(len(old), end - start + 1)
                while low + 1 < high:
                    mid = (low + high) // 2
                    match = self.text.find(old[:mid], start, end)
                    if match < 0:
                        high = mid
                    else:
                        pos, low = match, mid
                offset = old.rfind("\n", 0, low) + 1
                expected = old[offset:].partition("\n")[0]
                actual = self.text[pos + offset:end].partition("\n")[0]
                if expected == actual:
                    expected += "\n"
                return difference(self.line(pos + offset), expected, actual)
            if self.text.endswith(target, start, end):
                return difference(self.line(end), target + "\n", target)
            # If the first line differs, the remainder can still identify it unambiguously.
            if tail:
                suffix = "\n" + tail
                pos = self.text.find(suffix, start, end)
                if pos >= 0 and self.text.find(suffix, pos + 1, end) < 0:
                    line = self.line(pos)
                    return difference(line, target, self.text[self.starts[line - 1]:pos])
        if end - start > 32000 or not 1 <= len(target) <= 160:
            return ""
        lines = self.text[start:end].split("\n")
        normalized = unicodedata.normalize("NFC", target).replace("\u00a0", " ")
        for i, value in enumerate(lines):
            if unicodedata.normalize("NFC", value).replace("\u00a0", " ") == normalized:
                return difference(self.line(start) + i, target, value)
        near = get_close_matches(target, (s for s in lines if 0 < len(s) <= 160), n=1)
        if not near:
            return ""
        return difference(self.line(start) + lines.index(near[0]), target, near[0])

    def occurrences(self, old, start, end, replace_all, method):
        pos = self.text.find(old, start, end)
        if pos < 0:
            message = "Совпадений oldText — 0. Сверьте текст с read_module_source."
            if method:
                message += " Поиск по method не включает комментарий над методом."
            raise ValueError(message + self.hint(old, start, end))
        count, lines = 0, {}
        while pos >= 0:
            count += 1
            if replace_all or count == 1:
                yield pos
            if not replace_all and len(lines) <= PLACES:
                lines[self.line(pos)] = None
            # Include overlapping matches in the count and in the common overlap check.
            pos = self.text.find(old, pos + 1, end)
        if count > 1 and not replace_all:
            places = ", ".join(map(str, list(lines)[:PLACES])) + (" и другие" if len(lines) > PLACES else "")
            raise ValueError(f"Совпадений oldText — {count}. Строки {places}. Уточните текст, укажите method "
                             "или передайте all=true.")

    def by_text(self, change, new):
        old, name = change["oldText"], change.get("method")
        if not isinstance(change.get("all", False), bool):
            raise ValueError("Передайте all как true или false без кавычек.")
        if (change.keys() - {"oldText", "newText", "all", "method"} or not isinstance(old, str) or not old
                or "method" in change and (not isinstance(name, str) or not name)):
            raise ValueError("Передайте непустой oldText, при необходимости укажите имя method или all=true.")
        old = EOL.sub("\n", old)
        start, end = 0, len(self.text)
        if name:
            if self.module is None:
                self.module = Module(self.text)
            start, end = self.module.lines(self.module.one(name))
            if end < len(self.text):
                end += 1
        blocks = {}
        for pos in self.occurrences(old, start, end, change.get("all"), name):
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
            raise ValueError("Текст замен превышает 32 МБ. Уточните oldText или ограничьте поиск методом.")

    def resolve(self, change):
        if not isinstance(change, dict) or not isinstance(change.get("newText"), str) or "\0" in change["newText"]:
            raise ValueError("Передайте строку newText без нулевых символов.")
        new = EOL.sub("\n", change["newText"])
        if "oldText" in change:
            yield from self.by_text(change, new)
        else:
            start, end, block = self.by_lines(change, new)
            self.reserve(len(block.encode()))
            yield start, end, block

    def apply(self, edits):
        if not isinstance(edits, list) or not 1 <= len(edits) <= 50:
            raise ValueError("Передайте от 1 до 50 правок в edits.")
        changes, results = [], []
        for index, change in enumerate(edits):
            before = len(changes)
            try:
                changes.extend((start, end, index, block) for start, end, block in self.resolve(change))
            except UnicodeEncodeError as exc:
                raise refusal(index, "В newText есть непарный суррогат Unicode. Скопируйте символ целиком.") from exc
            except ValueError as exc:
                raise refusal(index, str(exc)) from exc
            results.append(dict(count=len(changes) - before, ranges=[]))
        changes.sort()
        for (left, right, a, _), (start, end, b, _) in pairwise(changes):
            if start < right or left == right == start == end:
                if a == b:
                    raise refusal(a, f"Пересечение совпадений oldText в строке {self.line(start)}. "
                                     "Уточните фрагмент или задайте замену по строкам.")
                raise refusal(max(a, b), f"Пересечение с edits[{min(a, b)}] в строке {self.line(start)}. "
                              "Разделите участки или объедините правки.")
        return self.render(changes, results)

    def render(self, changes, results):
        parts, cursor, previous = [], 0, ""
        for start, end, index, block in changes:
            for piece in (self.original[cursor:self.offset(start)], block):
                parts.append(separated(previous, piece))
                previous = piece or previous
            cursor = self.offset(end)
        parts.append(separated(previous, self.original[cursor:]))
        text = "".join(parts)
        # Map only complete copied lines, including copies between occurrences beyond PLACES.
        blocks = []
        old = new = 0
        pos, line = 0, 1
        for i, (_, right, index, _) in enumerate(changes):
            block = parts[2 * i + 1]
            start = pos + len(parts[2 * i])
            first = line + line_breaks(text, pos, start)
            pos = start + len(block)
            last = first + line_breaks(text, start, pos - 1) if block else first - 1
            line = first + line_breaks(text, start, pos)
            ranges = results[index]["ranges"]
            if len(ranges) < PLACES:
                ranges.append(dict(startLine=first, endLine=last))
            if first - 1 > new:
                blocks.append((old, new, first - 1 - new))
            # A splice in either line leaves only a partial copy, even for an empty replacement.
            partial = int((right > 0 and self.text[right - 1] != "\n") or (pos > 0 and text[pos - 1] not in "\r\n"))
            old, new = self.line(right) - 1 + partial, line - 1 + partial
        if old < len(self.starts):
            blocks.append((old, new, len(self.starts) - old))
        details = {"edits": results, "lineMap": blocks, "changedLines": changed_bitmap(blocks, line_breaks(text) + 1)}
        return self.bom + text.encode("utf-8"), details
