"""Round-trip every top-level descriptor through ibcmd in a new, temporary database."""

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "ZCode/packages/desktop/one-c")
from app import Conflict, Dump, revision, save
from creation import CHILDREN, REGISTERS, catalog, create, xml

exe = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("C:/Program Files/1cv8/8.3.27.2214/bin/ibcmd.exe")


def run(base, *args):
    result = subprocess.run(
        [exe, "infobase", *args, f"--db-path={base / 'db'}", f"--data={base / 'data'}"], capture_output=True
    )
    log = result.stdout + result.stderr
    if result.returncode or b"[ERROR]" in log or b"[WARN]" in log:
        raise RuntimeError(log.decode("utf8", "replace"))


def exercise(base):
    root = base / "input"
    out = base / "output"
    run(base, "create")
    run(base, "config", "export", root)
    dump = Dump(root)

    def new(kind):
        spec = dict(
            name="Пример" + kind, kind=kind, synonym="Проверка & тест", revision=catalog(dump)["revision"]
        )
        if kind == "Constant":
            spec["type"] = "boolean"
        rel = create(dump, spec, Conflict)["item"]["path"]
        return dict(
            path=rel, revision=revision(dump.path(rel).read_bytes()), changes={}, structure=dict(add=[])
        )

    def add(body, kind, parent="0.0", **kw):
        body["structure"]["add"].append(dict(kind=kind, name="Пример" + kind, parent=parent, **kw))
        return next(n["id"] for n in save(dump, body, True)["nodes"] if n["kind"] == kind)

    def change(body, key, value):
        doc = save(dump, body, True)
        body["changes"][next(p["id"] for p in doc["nodes"][0]["props"] if p["key"] == key)] = value

    objects = {k: new(k) for k in catalog(dump)["kinds"]}
    subsystem_refs = [row["kind"] + ".Пример" + row["kind"] for row in catalog(dump)["subsystemKinds"]]
    for k, b in objects.items():
        if k == "Subsystem":
            b["structure"]["subsystemContent"] = subsystem_refs
            change(b, "IncludeInCommandInterface", "false")
        if k in REGISTERS:
            add(b, "Dimension")
            add(b, "Resource")
            add(b, "Attribute")
        if k == "Document":
            add(b, "Attribute")
            table = add(b, "TabularSection")
            add(b, "Attribute", table, type="decimal")
            b["structure"]["registers"] = [
                r + ".Пример" + r for r in sorted(REGISTERS) if r != "InformationRegister"
            ]
        if k in CHILDREN and k not in REGISTERS and k != "Document":
            for child in CHILDREN[k]:
                ref = add(b, child)
                if child == "TabularSection":
                    add(b, "Attribute", ref, type="boolean")
        if k == "DocumentJournal":
            change(b, "RegisteredDocuments", "Document.ПримерDocument")
            col = next(n for n in save(dump, b, True)["nodes"] if n["kind"] == "Column")
            b["changes"][next(p["id"] for p in col["props"] if p["key"] == "References")] = (
                "Document.ПримерDocument.Attribute.ПримерAttribute"
            )
        if k == "Sequence":
            change(b, "Documents", "Document.ПримерDocument")
        if k == "FunctionalOptionsParameter":
            change(b, "Use", "InformationRegister.ПримерInformationRegister.Dimension.ПримерDimension")
        if k == "FunctionalOption":
            change(b, "Location", "Constant.ПримерConstant")
        if k == "BusinessProcess":
            change(b, "Task", "Task.ПримерTask")
        if k == "AccountingRegister":
            change(b, "ChartOfAccounts", "ChartOfAccounts.ПримерChartOfAccounts")
        if k == "CalculationRegister":
            change(b, "ChartOfCalculationTypes", "ChartOfCalculationTypes.ПримерChartOfCalculationTypes")
        if k == "Language":
            change(b, "LanguageCode", "en")
        if k == "ScheduledJob":
            change(b, "MethodName", "CommonModule.ПримерCommonModule.Обработать")
        if k == "EventSubscription":
            change(b, "Event", "Posting")
            change(b, "Handler", "CommonModule.ПримерCommonModule.Обработать")
            change(b, "Source", "cfg:DocumentObject.ПримерDocument")
        if b["changes"] or b["structure"]["add"]:
            save(dump, b)

    criterion = objects["FilterCriterion"]
    criterion_refs = ["Document.ПримерDocument.Attribute.ПримерAttribute",
                      "Document.ПримерDocument.TabularSection.ПримерTabularSection.Attribute.ПримерAttribute"]
    criterion["structure"] = dict(types={"0.0": dict(types=[dict(type="string", length=50), dict(type="decimal")])},
                                  criterionContent=criterion_refs)
    save(dump, criterion)
    run(base, "config", "import", root)
    run(base, "config", "export", out)
    members = {(item.tag, item.text) for item in xml(out / "Configuration.xml")[0].find("ChildObjects")}
    for kind, body in objects.items():
        assert (kind, "Пример" + kind) in members, kind
        path = body["path"]
        original, exported = xml(root / path)[0], xml(out / path)[0]
        assert original.get("uuid") == exported.get("uuid"), kind
        for child in CHILDREN.get(kind, ()):
            entry = exported.find("ChildObjects/" + child)
            assert entry is not None, (kind, child)
            assert entry.get("uuid") == original.find("ChildObjects/" + child).get("uuid")
            if child == "TabularSection":
                assert entry.find("ChildObjects/Attribute") is not None, kind
    doc = xml(out / objects["Document"]["path"])[0]
    props = xml(out / criterion["path"])[0].find("Properties")
    assert {e.text for e in props.findall("Type/Type")} == {"xs:string", "xs:decimal"}
    assert sorted(e.text for e in props.findall("Content/Item")) == sorted(criterion_refs)
    assert (
        doc.findtext("ChildObjects/TabularSection/ChildObjects/Attribute/Properties/Type/Type")
        == "xs:decimal"
    )
    assert len(doc.findall("Properties/RegisterRecords/Item")) == 3
    subsystem = xml(out / objects["Subsystem"]["path"])[0]
    assert subsystem.findtext("Properties/IncludeInCommandInterface") == "false"
    assert sorted(e.text for e in subsystem.findall("Properties/Content/Item")) == sorted(subsystem_refs)
    for kind in REGISTERS:
        reg = xml(out / objects[kind]["path"])[0]
        for child in ("Dimension", "Resource", "Attribute"):
            assert reg.find("ChildObjects/" + child) is not None, (kind, child)
    # Edit a platform-generated object and preserve the original table and column.
    body = objects["Document"]
    dump = Dump(out)
    raw = dump.path(body["path"]).read_bytes()
    body.update(revision=revision(raw), structure={"add": []}, changes={})
    item = next(n for n in save(dump, body, True)["nodes"] if n["kind"] == "Attribute")
    body["structure"]["types"] = {item["id"]: dict(type="DocumentRef", reference="ПримерDocument")}
    body["structure"]["add"].append(
        dict(parent="0.0", kind="Attribute", name="Дополнение", types=[
            dict(type="string", length=32, allowedLength="Fixed"),
            dict(type="decimal", digits=12, fraction=3, sign="Nonnegative"),
            dict(type="dateTime", fractions="Time"),
            dict(type="CatalogRef", reference="ПримерCatalog"),
            dict(type="DocumentRef"),
        ])
    )
    save(dump, body)
    criterion.update(revision=revision(dump.path(criterion["path"]).read_bytes()),
                     structure=dict(types={"0.0": dict(types=[dict(type="DocumentRef"), dict(type="decimal")])}))
    save(dump, criterion)
    run(base, "config", "import", out)
    run(base, "config", "export", base / "edited")
    doc = xml(base / "edited" / body["path"])[0]
    props = xml(base / "edited" / criterion["path"])[0].find("Properties")
    assert props.findtext("Type/TypeSet") == "cfg:DocumentRef"
    assert sorted(e.text for e in props.findall("Content/Item")) == sorted(criterion_refs)
    assert doc.findtext("ChildObjects/Attribute/Properties/Type/Type") == "cfg:DocumentRef.ПримерDocument"
    assert len(doc.findall("ChildObjects/Attribute")) == 2
    mixed = doc.findall("ChildObjects/Attribute")[1].find("Properties/Type")
    assert {v.text for v in mixed.findall("Type")} == {"xs:string", "xs:decimal", "xs:dateTime", "cfg:CatalogRef.ПримерCatalog"}
    assert mixed.findtext("TypeSet") == "cfg:DocumentRef"
    assert mixed.findtext("NumberQualifiers/AllowedSign") == "Nonnegative"
    assert mixed.findtext("StringQualifiers/AllowedLength") == "Fixed"
    assert mixed.findtext("DateQualifiers/DateFractions") == "Time"
    assert (
        doc.findtext("ChildObjects/TabularSection/ChildObjects/Attribute/Properties/Type/Type")
        == "xs:decimal"
    )
    print("1C round-trip OK", len(objects), "kinds", exe)


with tempfile.TemporaryDirectory() as temp:
    exercise(Path(temp))
