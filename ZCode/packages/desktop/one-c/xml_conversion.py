"""Preview or publish a deterministic copy of a Designer configuration. No platform required."""

from language import tr
import argparse
from hashlib import sha256
import json
from pathlib import Path
from storage import temporary_directory, move_verified
from xml.etree.ElementTree import ParseError

from metadata import plural
from sources import METADATA_DIRS, configuration_descriptor, inventory
from storage import checked, project_data
from xml_profiles import VERSIONS, route
from xml_transition import Transition, document_version

CONFIG = "Configuration.xml"
INDEX = "ConfigDumpInfo.xml"
STALE = tr.mark("Исходники или правила изменились. Повторите предварительный расчёт.")


def snapshot(root, identity):
    files = inventory(root, full_copy=True)
    index = checked(root / INDEX)
    if identity and index.is_file():
        stat = index.stat()
        files[INDEX] = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
    return files


def transitions(profiles, versions=VERSIONS):
    if len(profiles) == 1:
        return [Transition(profiles[0], profiles[0], True)]
    forward = versions.index(profiles[0].version) < versions.index(profiles[-1].version)
    return [Transition(a, b, forward) for a, b in zip(profiles, profiles[1:])]


def scan(root, target, stage=None):
    source = document_version(checked(root / CONFIG).read_bytes())
    profiles = route(source, target)
    path = [p.version for p in profiles]
    steps = transitions(profiles)
    identity = source == target
    files = snapshot(root, identity)
    config, extension = configuration_descriptor(root)
    if extension:
        raise ValueError(tr("Для расширения нужен отдельный профиль конвертации"))
    for obj in config.findall("ChildObjects/*"):
        if plural(obj.tag).lower() not in METADATA_DIRS:
            raise ValueError(tr("Неизвестный вид метаданных {tag}", {'tag': format(obj.tag)}))
    omitted = [INDEX] if not identity and (root / INDEX).is_file() else []
    digest = sha256(json.dumps([path, omitted]).encode())
    changed, conflicts = [], []
    for name in sorted(files):
        raw = checked(root / name).read_bytes()
        value = raw
        try:
            if name.lower().endswith(".xml"):
                for step in steps:
                    value = step.apply(value)
            if value != raw:
                changed.append(name)
            digest.update(name.encode() + b"\0" + sha256(raw).digest() + sha256(value).digest())
            if stage:
                file = stage / name
                file.parent.mkdir(parents=True, exist_ok=True)
                with file.open("xb") as out:
                    out.write(value)
        except ValueError as exc:
            conflicts.append(dict(path=name, reason=str(exc)))
    if files != snapshot(root, identity):
        raise ValueError(tr(STALE))
    plan = dict(sourceVersion=source, targetVersion=target, route=path, files=len(files),
                changed=changed, omitted=omitted, conflicts=conflicts)
    if not conflicts:
        plan["revision"] = digest.hexdigest()
    return plan


def convert(root, target, *, output=None, revision=None):
    root = Path(root).resolve(strict=True)
    plan = scan(root, target)
    if revision is not None and revision != plan.get("revision"):
        raise ValueError(tr(STALE))
    if plan["conflicts"] or (output is None and revision is None):
        return plan
    if output is None:
        # Only the server chooses the destination for an MCP request.
        dest = checked(project_data(root) / "xml" / (target + "-" + plan["revision"]))
    else:
        dest = Path(output).absolute()
        if dest.is_symlink():
            raise ValueError(tr("Путь результата не должен быть ссылкой"))
        dest = dest.resolve()
        if dest.is_relative_to(root):
            raise ValueError(tr("Выберите отдельную папку за пределами исходников"))
    if dest.exists():
        raise ValueError(tr("Папка результата уже существует · {dest}", {'dest': format(dest)}))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with temporary_directory(prefix="bt-xml-") as temp:
        stage = Path(temp).resolve(strict=True) / "src"
        if scan(root, target, stage) != plan:
            raise ValueError(tr(STALE))
        if checked(dest).exists():
            raise ValueError(tr("Папка результата уже существует · {dest}", {'dest': format(dest)}))
        move_verified(stage, dest)
    return dict(plan, output=str(dest))


def main():
    parser = argparse.ArgumentParser(description="Конвертация исходников Designer в отдельную папку")
    parser.add_argument("source", type=Path, help="Папка с Configuration.xml")
    parser.add_argument("--to", required=True, help="Целевой формат XML (" + ", ".join(VERSIONS) + ")")
    parser.add_argument("--output", type=Path, help="Новая папка. Без параметра выполняется только проверка")
    args = parser.parse_args()
    try:
        plan = convert(args.source, args.to, output=args.output)
    except (ValueError, OSError, ParseError) as exc:
        plan = dict(conflicts=[dict(path=CONFIG, reason=str(exc))])
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    return 2 if plan["conflicts"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
