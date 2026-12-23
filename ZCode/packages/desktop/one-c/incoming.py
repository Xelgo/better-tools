"""Translate changes in the platform index into a closed set of XML export paths."""

from dataclasses import dataclass

from form_resources import picture_paths, safe_file, valid_form
from object_kinds import plural
from merge_support import RULES
from storage import checked


# Help, pictures, templates and WS definitions can have unversioned companion files.
SINGLE_XML = {
    "AdditionalIndexes", "CommandInterface", "Content", "Flowchart", "Predefined",
    "Rights", "Schedule", "Style",
}


@dataclass
class Selection:
    objects: list[str]
    files: set[str]


def selection(previous, current):
    if not previous.configuration or previous.configuration != current.configuration:
        return None
    root_id, config = current.configuration
    objects = {config}
    files = set()
    paths = {uid: path for path, uid in (current.modules | current.descriptors).items()}
    paths[root_id] = "Configuration.xml"
    for uid in previous.differences(current):
        if uid not in current.rows:
            return None
        name = current.rows[uid][0]
        if uid in previous.rows and name != previous.rows[uid][0]:
            return None
        parts = name.split(".")
        if not all(part.isidentifier() for part in parts):
            return None
        owner = ".".join(parts[:2])
        objects.add(owner)
        if name == config + ".ParentConfigurations":
            files.add(RULES)
        elif uid in paths:
            files.add(paths[uid])
            objects.add(name)
        elif len(parts) == 3 and parts[2] in SINGLE_XML:
            base = f"{plural(parts[0])}/{parts[1]}"
            if base + ".xml" not in current.descriptors:
                return None
            files.add(f"{base}/Ext/{parts[2]}.xml")
        elif len(parts) in (4, 5) and parts[2] == "Form" and (len(parts) == 4 or parts[4] == "Form"):
            form = f"{plural(parts[0])}/{parts[1]}/Forms/{parts[3]}"
            objects.add(".".join(parts[:4]))
            files.add(form + (".xml" if len(parts) == 4 else "/Ext/Form.xml"))
        else:
            return None
    if not files:
        return None
    return Selection(sorted(objects), files)


def selected_files(output, previous, current):
    scope = selection(previous, current)
    if not scope or not all(checked(output / rel).is_file() for rel in scope.files):
        return None
    for path in list(scope.files):
        if path.endswith("/Ext/Form.xml"):
            if valid_form(path):
                raw = safe_file(output, path).read_bytes()
                if b"BaseForm" in raw and any(
                    not safe_file(output, item).is_file() for item in picture_paths(raw, path, borrowed_only=True)
                ):
                    # No standalone version for Items. Retry a full export of this extension.
                    return None
            module = path[:-4] + "/Module.bsl"
            if checked(output / module).is_file():
                scope.files.add(module)
            else:
                # Формы могут объединять разметку и код в одной версии платформы.
                return None
    return scope.files
