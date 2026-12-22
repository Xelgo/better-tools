"""Import and re-export predefined items using a new, disposable file infobase."""
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, "ZCode/packages/desktop/one-c")
from app import Conflict, Dump, save
from creation import catalog, create
from metadata import PREDEFINED
from predefined import Predefined

exe = sys.argv[1] if len(sys.argv) > 1 else "C:/Program Files/1cv8/8.3.27.2214/bin/ibcmd.exe"


def run(base, *args):
    result = subprocess.run(
        [exe, "infobase", *args, f"--db-path={base / 'db'}", f"--data={base / 'data'}"], capture_output=True
    )
    log = result.stdout + result.stderr
    if result.returncode or b"[ERROR]" in log or b"[WARN]" in log:
        raise RuntimeError(log.decode("utf8", "replace"))


def exercise(base):
    root, out = base / "input", base / "output"
    run(base, "create")
    run(base, "config", "export", root)
    dump = Dump(root)
    samples = {}
    for kind in PREDEFINED:
        spec = dict(kind=kind, name="Тест" + kind, synonym="Проверка", revision=catalog(dump)["revision"])
        if kind == "ChartOfCharacteristicTypes":
            spec.update(properties={"CodeLength": "0", "Hierarchical": "true"},
                        types=[dict(type="string", length=50), dict(type="boolean")])
        if kind == "Catalog":
            spec["properties"] = {"Hierarchical": "true", "CodeType": "Number"}
        descriptor = create(dump, spec, Conflict)["item"]["path"]
        obj = root / descriptor
        data = obj.read_text(encoding="utf-8-sig")
        if kind == "ChartOfCharacteristicTypes":
            assert ".StandardAttribute.Code</xr:Field>" not in data
            assert ".StandardAttribute.Description</xr:Field>" in data
        if kind == "ChartOfAccounts":
            data = data.replace("<OrderLength>0</OrderLength>", "<OrderLength>9</OrderLength>")
        obj.write_text(data, encoding="utf-8-sig")
        rel = descriptor[:-4] + "/Ext/Predefined.xml"
        if kind == "Catalog":
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text("<PredefinedData/>", encoding="utf-8")
        model = Predefined(dump, rel)
        rows, parent = [], ""
        if model.rules["folders"]:
            parent = str(uuid4())
            rows.append(dict(name="Группа", description="Группа", code="1" if kind == "Catalog" else "",
                             id=parent, parent="", folder=True))
        item = dict(name="Проверка", description="Пример & тест", code="2" if model.rules["codeLength"] else "",
                    id=str(uuid4()), parent=parent, folder=False)
        if kind == "ChartOfAccounts":
            item.update(account="Active", order="2", offBalance=False)
        if kind == "ChartOfCharacteristicTypes":
            item.update(typeIndex=1)
        rows.append(item)
        saved = save(dump, dict(path=rel, revision=model.document()["revision"], changes={"rows": rows}))
        samples[rel] = saved["predefined"]["rows"]

    run(base, "config", "import", root)
    run(base, "config", "export", out)
    for rel, expected in samples.items():
        rows = Predefined(Dump(out), rel).rows
        assert rows == expected, (rel, rows, expected)
    print("1C predefined round trip OK", len(samples), exe)


with tempfile.TemporaryDirectory() as tmp:
    exercise(Path(tmp))
