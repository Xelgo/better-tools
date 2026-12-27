"""Session-local addresses for external 1C modules."""

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote
from xml.etree.ElementTree import ParseError

from metadata import Dump, EXTERNAL_FORMATS, external_object
from storage import checked, project_data


@dataclass(eq=False)
class ExternalModule:
    # The identity of a point stays stable while the loaded instance changes.
    file: Path
    obj: str
    prop: str
    form: bool
    url: str = ""
    instance: str = ""
    version: str = ""

    def fields(self):
        yield "type", "ExtMDModule"
        yield "URL", self.url or "file://" + self.file.as_posix()
        yield "objectID", self.obj
        yield "propertyID", self.prop
        if self.instance or self.form:
            yield "extId", self.instance or "1"
        yield "version", self.version or "0" * 40


def binary(source, folder):
    suffix = EXTERNAL_FORMATS[external_object(source).tag]
    return checked((folder or project_data(source)) / "bin" / (source.stem + suffix))


def file_match(url, file):
    if not url.lower().startswith("file://"):
        return False
    raw = url[7:].replace("\\", "/")
    name = file.as_posix()
    if file.drive:
        raw = raw.lstrip("/")
        name = name.lstrip("/")
    return any(Path(item) == Path(name) for item in (raw, unquote(raw)))


class ExternalSources:
    def __init__(self, projects):
        self.folders = {p["id"]: Path(p["path"]) for p in projects if p["kind"] == "externalFolder"}
        self.outputs = {}
        self.addresses = {}

    def add(self, prefix, project):
        source = Path(project["path"])
        try:
            group = project.get("externalFolder")
            folder = self.folders[group] if group else None
            self.outputs[prefix] = binary(source, folder)
            return Dump(source.parent, external=source.name)
        except (KeyError, OSError, ValueError, ParseError):
            # 损坏的外部项目不能阻止主配置的调试。
            return None

    def address(self, prefix, rel, obj, prop, slot):
        key = prefix, rel
        address = self.addresses.get(key)
        if not address or (address.obj, address.prop) != (obj, prop):
            address = ExternalModule(self.outputs[prefix], obj, prop, slot == "Form/Module")
            self.addresses[key] = address
        return address

    def rebuilt(self, prefix):
        for (scope, _), item in self.addresses.items():
            if scope == prefix:
                item.url = item.instance = item.version = ""

    def resolve(self, roots, module, obj, prop, slot):
        if not obj or slot not in ("ObjectModule", "Form/Module", "CommandModule"):
            return ""
        url = module.findtext("URL") or module.findtext("url", "")
        hits = []
        for prefix, output in self.outputs.items():
            dump = roots[prefix][0]
            try:
                if slot == "ObjectModule":
                    candidates = [dump.source_root]
                else:
                    group = "Forms" if slot == "Form/Module" else "Commands"
                    folder = checked(dump.source_root / group)
                    candidates = [p.with_suffix("") for p in folder.glob("*.xml")]
                for parent in candidates:
                    rel = (parent / "Ext" / (slot + ".bsl")).relative_to(dump.root).as_posix()
                    if dump.owner_id(rel) == obj and dump.path(rel).is_file():
                        hits.append((prefix, rel, file_match(url, output)))
            except (ValueError, OSError):
                continue
        matches = [row for row in hits if row[2]] or hits
        if len(matches) != 1:
            return ""
        prefix, rel, _ = matches[0]
        address = self.address(prefix, rel, obj, prop, slot)
        if url:
            address.url = url
        address.instance = module.findtext("extId") or address.instance
        address.version = module.findtext("version") or address.version
        return prefix + rel
