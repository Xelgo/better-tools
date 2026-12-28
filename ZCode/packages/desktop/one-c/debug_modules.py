"""Map platform property IDs and metadata UUIDs to workspace BSL paths."""

from language import tr
import re
from collections import defaultdict

from breakpoints import check_condition
from debug_external import ExternalSources
from metadata import Dump, Support, object_path, xml

PROPERTIES = {
    "ObjectModule": "a637f77f-3840-441d-a1c3-699c8c5cb7e0",
    "ManagerModule": "d1b64a2c-8078-4982-8190-8f81aefda192",
    "RecordSetModule": "9f36fd70-4bf4-47f6-b235-935f73aab43f",
    "ValueManagerModule": "3e58c91f-9aaa-4f42-8999-4baf33907b75",
    "Form/Module": "32e087ab-1491-49b6-aba7-43571b41ac2b",
    "CommandModule": "078a6af8-d22c-4248-9c33-7e90075a3d2c",
    "Module": "d5963243-262e-4398-b4d7-fb16d06484f6",
    "ManagedApplicationModule": "d22e852a-cf8a-4f77-8ccb-3548e7792bea",
    "SessionModule": "9b7bbbae-9771-46f2-9e4d-2489e0ffc702",
    "ExternalConnectionModule": "a4a9c1e2-1e54-4c7f-af06-4ca341198fac",
    "OrdinaryApplicationModule": "a78d9ce3-4e0c-48d5-9863-ae7342eedf94",
}
SLOTS = {prop: name for name, prop in PROPERTIES.items()}


class Modules:
    def __init__(self, owner, projects):
        self.roots = {}
        self.paths = {}
        self.indices = {}
        self.scanned_sources = set()
        self.external = ExternalSources(projects)
        for project in projects:
            if project["kind"] == "external" and project.get("owner") == owner:
                prefix = "@" + project["id"] + "/"
                dump = self.external.add(prefix, project)
                if dump:
                    self.roots[prefix] = (dump, "")
                continue
            if project["id"] != owner and not (
                project["kind"] == "extension" and project.get("owner") == owner
            ):
                continue
            dump = Dump(project["path"])
            ext = ""
            if project["kind"] == "extension":
                ext = xml(dump.path("Configuration.xml"))[0].findtext("Properties/Name", "")
                if not ext:
                    continue
            prefix = "" if project["id"] == "main" else "@" + project["id"] + "/"
            self.roots[prefix] = (dump, ext)

    def points(self, rows):
        groups = defaultdict(list)
        for row in rows:
            if not row["enabled"]:
                continue
            check_condition(row["condition"])
            path = row["path"]
            prefix = path.partition("/")[0] + "/" if path.startswith("@") else ""
            if prefix not in self.roots:
                continue
            dump, ext = self.roots[prefix]
            rel = path[len(prefix) :]
            if not rel.endswith(".bsl") or not dump.path(rel).is_file():
                raise ValueError(tr("Сохраните модуль перед отладкой · {path}", {'path': path}))
            slot = rel.rpartition("Ext/")[2][:-4]
            obj = dump.owner_id(rel)
            if slot not in PROPERTIES or not obj or type(row["line"]) is not int or row["line"] < 1:
                raise ValueError(tr("Не удалось сопоставить точку с модулем · {path}", {'path': path}))
            if dump.external:
                key = self.external.address(prefix, rel, obj, PROPERTIES[slot], slot)
            else:
                key = (ext, obj, PROPERTIES[slot])
                self.paths[key] = path
            groups[key].append((row["line"], row["condition"].strip()))
        return groups

    def rebuilt(self, project):
        self.external.rebuilt("@" + project + "/")

    def resolve(self, module):
        ext = module.findtext("extensionName", "")
        obj = module.findtext("objectID", "").lower()
        prop = module.findtext("propertyID", "").lower()
        if module.findtext("type") == "ExtMDModule":
            return self.external.resolve(self.roots, module, obj, prop, SLOTS.get(prop))
        key = (ext, obj, prop)
        if key in self.paths:
            return self.paths[key]
        slot = SLOTS.get(prop)
        for prefix, (dump, name) in self.roots.items():
            if dump.external or not obj or not slot or name != ext:
                continue
            relative = ""
            if dump.owner_id("Configuration.xml") == obj:
                relative = "Ext/" + slot + ".bsl"
            else:
                if prefix not in self.indices:
                    index = Support()
                    file = dump.root / "ConfigDumpInfo.xml"
                    if file.is_file() and file.resolve() == file:
                        index.index(file)
                    self.indices[prefix] = {uid: key for key, uid in index.names.items()}
                parts = self.indices[prefix].get(obj, "").split(".")
                if len(parts) in (2, 4) and all(re.fullmatch(r"\w+", s) for s in parts):
                    base = "/".join(object_path(*parts[i : i + 2])[:-4] for i in range(0, len(parts), 2))
                    relative = base + "/Ext/" + slot + ".bsl"
            if relative and dump.path(relative).is_file() and dump.owner_id(relative) == obj:
                self.paths[key] = prefix + relative
                return prefix + relative
            # 索引可能缺少新对象，只检查相同类型的模块，找到目标 UUID 就结束。
            scope = (prefix, slot)
            if scope not in self.scanned_sources:
                if path := self.find_source(prefix, dump, key, slot):
                    return path
                self.scanned_sources.add(scope)
        return ""

    def find_source(self, prefix, dump, key, slot):
        # Git exports can omit ConfigDumpInfo. Use the workspace's link-safe traversal.
        from attribute_removal import files

        ext, obj, prop = key
        suffix = "Ext/" + slot + ".bsl"
        try:
            for rel, _ in files(dump):
                if (rel == suffix or rel.endswith("/" + suffix)) and (uid := dump.owner_id(rel)):
                    self.paths[(ext, uid, prop)] = prefix + rel
                    if uid == obj:
                        return self.paths[key]
        except (OSError, ValueError):
            # Keep already resolved frames available if an unrelated directory is inaccessible.
            return ""
        return ""

    def source(self, path, lines):
        if not path:
            return {}
        prefix = path.partition("/")[0] + "/" if path.startswith("@") else ""
        dump, _ = self.roots[prefix]
        try:
            with dump.path(path[len(prefix) :]).open(encoding="utf-8-sig") as stream:
                return {i: s.strip()[:512] for i, s in enumerate(stream, 1) if i in lines}
        except (OSError, UnicodeError, ValueError):
            return {}
