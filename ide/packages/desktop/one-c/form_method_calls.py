"""Direct calls to exported object methods on managed form data (#399)."""
from bisect import bisect_left
from functools import lru_cache
import re
from unicodedata import normalize

from module_methods import ENDINGS, Module

# FormDataStructure.Property is valid. The engine already checks Metadata().
BUILTIN = {"свойство", "property", "метаданные", "metadata"}
CALL = re.compile(r"\b([^\W\d]\w*)\s*\.\s*([^\W\d]\w*)\s*\(")
SUFFIX = "/Ext/Form/Module.bsl"
LIMIT = 2 * 1024 * 1024


def stamp(path):
    stat = path.stat()
    if stat.st_size > LIMIT:
        raise ValueError
    return stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size


@lru_cache(maxsize=32)
def attributes(path, version):
    from data_types import attribute_source
    from metadata import xml
    root = xml(path)
    if root.tag != "Form" or root.find("BaseForm") is not None:
        return {}
    result = {}
    for attr in root.findall("Attributes/Attribute"):
        source = attribute_source(attr)
        name = attr.get("name", "").casefold()
        if name in result:  # Ambiguous, including aliases differing only in case.
            return {}
        result[name] = source
    return result


@lru_cache(maxsize=32)
def exported(path, version):
    from bsl_dependencies import interface
    return {name for name, signatures in interface(path.read_text("utf-8-sig")).items()
            if any(signature != ("var",) for signature in signatures)} - BUILTIN


@lru_cache(maxsize=32)
def external_owner(path, version):
    from metadata import external_object
    obj = external_object(path)
    return obj.tag, obj.findtext("Properties/Name")


def own_attributes(dump, rel):
    from metadata import object_path
    owner, sep, form = rel.removesuffix(SUFFIX).rpartition("/Forms/")
    if not sep or not form or "/" in form:
        return {}
    path = dump.path(rel.removesuffix("/Form/Module.bsl") + "/Form.xml")
    values = attributes(path, stamp(path))
    if dump.external:
        descriptor = dump.path(dump.external)
        if owner != descriptor.stem:
            return {}
        owner_type = external_owner(descriptor, stamp(descriptor))
        return {key for key, source in values.items() if source == owner_type}
    return {key for key, source in values.items() if source and
            normalize("NFC", object_path(*source)) == normalize("NFC", owner + ".xml")}


def calls(text, rel, dump):
    """Skip all unrelated modules before I/O, and tokenize only a probable match."""
    if not dump or not rel or not rel.endswith(SUFFIX) or len(text) > LIMIT or "." not in text:
        return []
    try:
        receivers = own_attributes(dump, rel)
        if not receivers:
            return []
        names = {m[2].casefold() for m in CALL.finditer(text) if m[1].casefold() in receivers}
        if not names - BUILTIN:
            return []
        path = dump.path(rel.rpartition("/Forms/")[0] + "/Ext/ObjectModule.bsl")
        candidates = names & exported(path, stamp(path))
        return list(confirmed(text, receivers, candidates)) if candidates else []
    except (OSError, ValueError, SyntaxError, LookupError):
        return []


def confirmed(text, receivers, candidates):
    module = Module(text)
    for method in module.methods:
        if any("безконтекста" in a.casefold() or "nocontext" in a.casefold() for a in method.annotations):
            continue
        first, stop = (bisect_left(module.tokens, pos, key=lambda token: token.start)
                       for pos in (method.start, method.end))
        while module.tokens[first].word not in ENDINGS:
            first += 1
        body = module.closing(first + 2, ")")
        # A parameter or a local binding can hold a real object under the same name.
        shadowed = {t.word for t in module.tokens[first + 3:body]}
        tokens = module.tokens[body:stop]
        hits = []
        for i, token in enumerate(tokens):
            if token.word not in receivers or i and tokens[i-1].word == ".":
                continue
            if i + 1 == len(tokens) or tokens[i+1].word != ".":
                shadowed.add(token.word)
                continue
            if i + 3 < len(tokens) and tokens[i+2].word in candidates and tokens[i+3].word == "(":
                if not any(block.kind == "delete" for block in token.blocks):
                    hits.append((token.word, tokens[i+2]))
        for receiver, hit in hits:
            if receiver not in shadowed:
                yield hit.start, hit.end, text[hit.start:hit.end]
