"""Import and re-export a new role with a disposable 1C file base only."""

import sys, subprocess, tempfile
from pathlib import Path

sys.path.insert(0, "ZCode/packages/desktop/one-c")
from app import save, Conflict, Dump, revision
from creation import create, catalog
from rights import Rights


def exercise(base):
    def run(*args):
        exe = Path("C:/Program Files/1cv8/8.3.27.2214/bin/ibcmd.exe")
        test = subprocess.run(
            [exe, "infobase", *args, f"--db-path={base / 'db'}", f"--data={base / 'data'}"],
            cwd=base,
            capture_output=True,
            timeout=60,
        )
        log = (test.stdout + test.stderr).decode("utf8", "replace")
        if test.returncode or "[ERROR]" in log or "[WARN]" in log:
            raise RuntimeError(log[-1200:])

    run("create")
    src = base / "input"
    run("config", "export", src)
    dump = Dump(src)
    for kind, name in [
        ("Catalog", "Товары"),
        ("Document", "Заказ"),
        ("Catalog", "Пустой"),
        ("Role", "Продавец"),
    ]:
        create(dump, dict(kind=kind, name=name, revision=catalog(dump)["revision"], synonym=name), Conflict)
    target = "Catalogs/Товары.xml"
    save(
        dump,
        dict(
            path=target,
            revision=revision(dump.path(target).read_bytes()),
            changes={},
            orders={},
            structure=dict(add=[dict(kind="Attribute", name="Артикул", parent="0.0", type="string")]),
        ),
    )
    rel = "Roles/Продавец/Ext/Rights.xml"

    def update(changes):
        model = Rights(dump, rel)
        return save(dump, dict(path=rel, revision=model.document()["revision"], changes=changes))

    assert not (src / rel).exists()
    update(
        {
            "Catalog.Пустой/": True,
            "Catalog.Товары/Read": True,
            "Catalog.Товары/View": True,
            "Document.Заказ/Read": True,
        }
    )
    update(
        {
            "Catalog.Товары.Attribute.Артикул/View": False,
            "Catalog.Товары/Update": True,
            "Document.Заказ/View": True,
            "Catalog.Товары/Edit": False,
        }
    )
    assert Rights(dump, rel).assigned["Catalog.Пустой"] == {}
    run("config", "import", src)
    run("config", "export", base / "out")
    model = Rights(Dump(base / "out"), rel)
    assert model.assigned["Catalog.Товары"]["Update"] and model.assigned["Document.Заказ"]["View"]
    assert not model.assigned["Catalog.Товары"].get("Edit")
    assert model.assigned["Catalog.Товары.Attribute.Артикул"]["View"] is False
    print("Role round trip OK", model.assigned)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        exercise(Path(temp))
