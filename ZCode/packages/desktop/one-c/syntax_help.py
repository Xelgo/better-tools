"""Read the local platform's Russian Syntax Assistant without starting 1C or LSP."""
from language import tr
from functools import lru_cache
from html import escape
from html.parser import HTMLParser
from io import BytesIO
import json
import posixpath
import re
from struct import iter_unpack
from threading import Lock
from urllib.parse import unquote
from zipfile import ZipFile, BadZipFile
from platform_paths import build_number


BOOKS = ("shlang", "shcntx", "shquery", "shclang")
END = 0x7fffffff
lock = Lock()


def block(file, offset):
    """1C container blocks may span a linked list of non-contiguous pages."""
    data = bytearray()
    seen = set()
    while offset != END:
        if offset in seen:
            raise ValueError(tr("Циклическая ссылка в справке"))
        seen.add(offset)
        file.seek(offset)
        size, capacity, offset = (int(x, 16) for x in file.read(31).split())
        if not data:
            total = size
        data.extend(file.read(min(total - len(data), capacity)))
        if len(data) == total:
            return data
    raise ValueError(tr("Неполная запись в справке"))


def record(path, name):
    with path.open("rb") as file:
        for header, body, _ in iter_unpack("<III", block(file, 16)):
            if block(file, header)[20:].decode("utf-16-le").rstrip("\0") == name:
                return block(file, body)
    raise ValueError(tr("В справке отсутствует {name}", {'name': name}))


def page_kind(entry):
    if not entry:
        return ""
    if entry.startswith("objects/Global context/"):
        return "global"
    if entry.startswith("objects/") and not re.search(r"/(methods|properties|events|constructors)/", entry):
        return "type"
    return "article"


def contents(text):
    # The TOC uses 1C arrays and doubled quotes inside strings.
    def convert(token):
        value = token[0]
        if value.startswith('"'):
            return json.dumps(value[1:-1].replace('""', '"'), ensure_ascii=False)
        return "[" if value == "{" else "]"

    return json.loads(re.sub(r'"(?:[^"]|"")*"|[{}]', convert, text))[1:]


def ordered_nodes(toc):
    # HBK stores records by ID. Each parent lists its children in display order.
    nodes = {}
    for part in toc.namelist():
        for node in contents(toc.read(part).decode("utf-8-sig")):
            nodes[node[0]] = node
    stack = [node[0] for node in reversed(nodes.values()) if not node[1]]
    while stack:
        node = nodes.pop(stack.pop())
        yield node
        stack.extend(reversed(node[3:-1]))
    if nodes:
        raise ValueError(tr("В оглавлении есть недоступные разделы"))


@lru_cache(maxsize=1)
def catalog(folder):
    rows, pages, links = [], [], {}
    for book in BOOKS:
        path = folder / (book + "_ru.hbk")
        if book != "shcntx" and not path.is_file():
            continue
        source = record(path, "Book").decode("utf-8-sig").split('"')[1]
        ids = {0: -1}
        with ZipFile(BytesIO(record(path, "PackBlock"))) as toc:
            for node in ordered_nodes(toc):
                info = node[-1]
                names = dict(info[2][2:])
                title = names.get("ru") or names.get("#") or names.get("en")
                entry = info[3].lstrip("/")
                if not entry and not node[2]:
                    continue
                if book == "shquery" and not node[1]:
                    title = "Язык запросов"
                ids[node[0]] = len(rows)
                rows.append((ids[node[1]], title, names.get("en", ""), page_kind(entry)))
                pages.append((path, source, entry))
                if entry:
                    links[(source + "/" + entry).lower()] = ids[node[0]]
    # A global property's name can differ from every type listed in its description.
    for i, (path, _, entry) in enumerate(pages):
        if not entry.startswith("objects/Global context/properties/"):
            continue
        files = storage(path)
        if entry not in files.NameToInfo:
            continue
        text = files.read(entry).decode("utf-8-sig")
        declaration = re.split(r"<(?:br|p)\b", text.partition("Тип:")[2], maxsplit=1, flags=re.I)[0]
        targets = (links.get(unquote(url).lower()) for url in re.findall(r'href="v8help://([^"]+)"', declaration))
        rows[i] += ([n for n in targets if n is not None and rows[n][3] == "type"],)
    return rows, pages, links


@lru_cache(maxsize=1)
def storage(path):
    return ZipFile(BytesIO(record(path, "FileStorage")))


class Article(HTMLParser):
    """Emit only inert formatting and links to known page numbers."""
    tags = {"p", "h1", "h2", "h3", "h4", "br", "b", "i", "em", "strong", "pre",
            "code", "table", "tr", "td", "th", "ul", "ol", "li", "div", "span"}

    def __init__(self, source, entry, links):
        super().__init__()
        self.base = posixpath.dirname(source + "/" + entry)
        self.links = links
        self.body = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("body", "hr"):
            self.body = tag == "body"
        if not self.body:
            return
        attrs = dict(attrs)
        if tag == "a":
            href = unquote(attrs.get("href") or "").split("#")[0]
            key = href[9:] if href.startswith("v8help://") else posixpath.normpath(posixpath.join(self.base, href))
            target = self.links.get(key.lower())
            if target is not None:
                self.parts.append(f'<a href="#{target}" data-page="{target}">')
        elif tag in self.tags:
            role = attrs.get("class")
            style = f' class="{role}"' if role in ("V8SH_chapter", "V8SH_codesample", "V8SH_title", "V8SH_heading") else ""
            self.parts.append(f"<{tag}{style}>")

    def handle_endtag(self, tag):
        if self.body and (tag in self.tags or tag == "a"):
            self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        if self.body:
            self.parts.append(escape(data))


def request(platform, body):
    folder = platform.version_folder(body.get("version", ""))
    version = build_number(folder)
    if not (folder / "shcntx_ru.hbk").is_file():
        raise ValueError(tr("В платформе 1С {version} нет файла справки shcntx_ru.hbk. Установите толстый клиент этой версии вместе со справкой на русском языке.", {
            'version': format(version)}))
    try:
        with lock:
            rows, pages, links = catalog(folder)
            if "page" not in body:
                return dict(version=version, rows=rows)
            number = body["page"]
            if type(number) is not int or not 0 <= number < len(rows):
                raise ValueError(tr("Неизвестная статья"))
            path, source, entry = pages[number]
            files = storage(path)
            if entry not in files.NameToInfo:
                # 部分版本的全局方法目录省略了 methods 层，按实际存储路径核对。
                directory, filename = posixpath.split(entry)
                entry = posixpath.join(directory, "methods", filename)
                if entry not in files.NameToInfo:
                    return dict(html="")
            text = files.read(entry).decode("utf-8-sig")
        article = Article(source, entry, links)
        article.feed(text)
        article.close()
        return dict(html="".join(article.parts))
    except (OSError, BadZipFile, ValueError, KeyError, IndexError) as exc:
        raise ValueError(tr("Не удалось прочитать Синтакс-помощник 1С {version}. Проверьте установку справки.", {'version': format(version)})) from exc
