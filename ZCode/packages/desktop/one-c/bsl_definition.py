"""Static method definitions in the saved sources visible to a BSL module."""

from metadata import NAME, xml
from module_methods import ENDINGS, line_number
from module_slots import SLOTS
from object_kinds import object_path
from projects import context_candidates, prefix
from usages import PLURAL, SELF, Code, Method, module_members, registered, words


FORM_SELF = words("ЭтаФорма ThisForm")
CONSTRUCTORS = words("Новый New")
MANAGER_KIND = {collection: kind for kind, names in PLURAL.items()
                if "ManagerModule" in SLOTS.get(kind, ()) for collection in names}


def offset(text, line, column):
    if type(line) is not int or type(column) is not int or line < 1 or column < 1:
        raise ValueError("Укажите целые line и column, начиная с 1.")
    lines = text.split("\n", line)
    if line > len(lines):
        raise ValueError("Строка line за пределами модуля.")
    data = lines[line - 1].encode("utf-16-le")
    end = (column - 1) * 2
    if end > len(data):
        raise ValueError("Колонка column за пределами строки.")
    try:
        start = sum(len(part) + 1 for part in lines[:line - 1])
        return start + len(data[:end].decode("utf-16-le"))
    except UnicodeDecodeError as exc:
        raise ValueError("Колонка column разрывает символ UTF-16.") from exc


def module_file(workspace, dump, rel):
    path = dump.path(rel)
    if path.suffix.lower() != ".bsl" or any(path.is_relative_to(root) for root in workspace.nested(dump)):
        raise ValueError("Модуль должен принадлежать указанному проекту. Возьмите modulePath из list_modules.")
    return path


def declarations(project, rel, code, name, exported=False):
    for start, declared, params in code.heads:
        if declared.casefold() != name or code.deleted(start) or (exported and not Method.is_export(code, params)):
            continue
        # The index's head can start on an annotation above the declaration.
        tokens = code.back(params)
        next(tokens)  # Opening parenthesis.
        identifier = next(tokens)
        yield dict(project=project["label"], modulePath=rel, line=line_number(code.text, identifier.start()))


def result(locations, ambiguous=False):
    if ambiguous or len(locations) > 1:
        return dict(state="ambiguous", candidates=locations)
    if locations:
        return dict(state="found", definition=locations[0])
    return dict(state="not_found")


class ProjectContext:
    """Read the same registered metadata seen by the editor in this project context."""

    def __init__(self, workspace, source, dump):
        self.workspace, self.source = workspace, source
        self.projects = workspace.state["projects"]
        self.owner = next((p for p in self.projects if p["id"] == source["owner"]), None)
        self.dumps = {source["id"]: dump}

    def dump(self, project):
        key = project["id"]
        if key not in self.dumps:
            self.dumps[key] = self.workspace.resolve(prefix(key) + "Configuration.xml")[0]
        return self.dumps[key]

    def members(self, rel):
        names = module_members(self.dump(self.source), rel)
        if self.owner and self.source["kind"] == "extension":
            names |= module_members(self.dump(self.owner), rel)
        return names

    def candidates(self, projects, kind, name):
        for project in projects:
            dump = self.dump(project)
            obj = registered(dump).get((kind, name))
            if obj:
                yield project, dump, object_path(kind, obj)

    def visible(self):
        selected = self.source.get("visibleExtensions", ())
        return (p for p in context_candidates(self.projects, self.source) if p["id"] in selected)

    def exports(self, candidate, slot, name):
        project, dump, descriptor = candidate
        rel = descriptor.removesuffix(".xml") + f"/Ext/{slot}.bsl"
        try:
            dump.path(descriptor).stat()
            text = module_file(self.workspace, dump, rel).read_text("utf-8-sig")
        except FileNotFoundError:
            return []
        return list(declarations(project, rel, Code(text), name, exported=True))

    def definition(self, kind, receiver, slot, name):
        own = next(self.candidates([self.source], kind, receiver), None)
        if own:
            locations = self.exports(own, slot, name)
            descriptor = own[1].path(own[2])
            if (locations or not self.owner or not descriptor.is_file()
                    or xml(descriptor)[0].findtext("Properties/ObjectBelonging") != "Adopted"):
                return result(locations)
        base = next(self.candidates([self.owner], kind, receiver), None) if self.owner else None
        if base:
            return result(self.exports(base, slot, name))
        if own:
            return result([])
        visible = list(self.candidates(self.visible(), kind, receiver))
        return result([place for candidate in visible for place in self.exports(candidate, slot, name)],
                      ambiguous=len(visible) > 1)


def request(workspace, body):
    dump, rel, scope = workspace.resolve(body.get("path"))
    source = workspace.require(workspace.state["projects"], scope[1:-1] if scope else "main")
    path = module_file(workspace, dump, rel)
    if not path.is_file():
        raise ValueError("Модуль не найден. Возьмите modulePath из list_modules.")
    rel = path.relative_to(dump.root).as_posix()
    text = path.read_text("utf-8-sig")
    pos = offset(text, body.get("line"), body.get("column"))
    context = ProjectContext(workspace, source, dump)
    code = Code(text, lambda: context.members(rel))
    token = code.token(pos)
    if not token or not NAME.fullmatch(token.group()) or code.deleted(pos) or code.next(token.end()) != "(":
        return result([])
    name = token.group().casefold()
    chain, before = code.chain(token.start())
    if not chain and (before in ENDINGS or before in CONSTRUCTORS):
        return result([])
    if not chain or (len(chain) == 1 and chain[0] in SELF
                     and (chain[0] not in FORM_SELF or rel.endswith("/Ext/Form/Module.bsl"))):
        return result(list(declarations(source, rel, code, name)))
    if not chain[0] or code.shadowed(pos, chain[0]):
        return result([])
    if len(chain) == 1:
        return context.definition("CommonModule", chain[0], "Module", name)
    if len(chain) == 2 and (kind := MANAGER_KIND.get(chain[0])):
        return context.definition(kind, chain[1], "ManagerModule", name)
    return result([])
