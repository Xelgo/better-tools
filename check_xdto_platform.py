"""Import the edited package into a new temporary file database, then inspect its export."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from check_xdto import Conflict, Dump, Package, REL, save
from app import document, revision
from creation import catalog, create


def run(base, exe):
    def ib(*args):
        proc = subprocess.run([exe, "infobase", *args, f"--db-path={base/'db'}", f"--data={base/'data'}"],
                              cwd=base, capture_output=True, timeout=150)
        text = (proc.stdout + proc.stderr).decode("utf8", "replace")
        if proc.returncode or "[ERROR]" in text or "[WARN]" in text:
            raise RuntimeError(text[-2000:])

    src, out = base / "src", base / "out"
    ib("create")
    ib("config", "export", src)
    dump = Dump(src)

    def node(i, kind, *children, **values):
        return dict(id=f"n{i}", kind=kind, children=list(children), values=values)

    def package(name, namespace, children):
        create(dump, dict(kind="XDTOPackage", name=name, revision=catalog(dump)["revision"]), Conflict)
        path = f"XDTOPackages/{name}/Ext/Package.bin"
        pkg = Package(dump, path)
        tree = dict(pkg.tree, values=dict(targetNamespace=namespace), children=children)
        save(dump, dict(path=path, revision=pkg.revision, changes=dict(tree=tree)))

    package("Адреса", "urn:address", [node(1,"objectType",node(2,"property",name="Город",type="xs:string"),name="Адрес")])
    package("Заказы", "urn:orders", [
        node(1,"import",namespace="urn:address"),
        node(2,"property",name="Документ",type="Заказ"),
        node(3,"valueType",node(4,"enumeration",value="AAA"),name="Код",base="xs:string",variety="Atomic",maxLength="12"),
        node(5,"objectType",
             node(6,"property",name="Номер",type="Код"),
             node(7,"property",name="Доставка",type="{urn:address}Адрес",lowerBound="0",upperBound="-1"),
             node(8,"property",node(9,"valueType",base="xs:string",variety="Atomic",length="1"),name="Буква"),
             node(10,"property",name="Метка",type="xs:string",form="Attribute",lowerBound="0",nillable="true"),
             name="Заказ")])
    service = create(dump, dict(kind="WebService", name="Обмен", revision=catalog(dump)["revision"],
                     properties=dict(XDTOPackages="XDTOPackage.Заказы\nhttp://v8.1c.ru/8.3/data/ext",
                                     ReuseSessions="AutoUse", SessionMaxAge="45")), Conflict)["item"]["path"]
    draft = dict(path=service, revision=revision(dump.path(service).read_bytes()), changes={},
                 structure=dict(add=[dict(parent="0.0", kind="Operation", name="Принять",
                                          properties=dict(XDTOReturningValueType="Заказ (urn:orders)", Transactioned="true"))]))
    operation = save(dump, draft, True)["nodes"][1]["id"]
    draft["structure"]["add"].append(dict(parent=operation, kind="Parameter", name="Идентификатор",
                                          properties=dict(TransferDirection="InOut", Nillable="true")))
    save(dump, draft)
    ib("config","import",src)
    ib("config","export",out)
    after = Package(Dump(out),REL)
    nodes = document(Dump(out), service, (out / service).read_bytes())["nodes"]
    values = [{p["key"]: p["value"] for p in n["props"]} for n in nodes]
    assert values[0]["ReuseSessions"] == "AutoUse" and values[0]["SessionMaxAge"] == "45"
    assert "XDTOPackage.Заказы" in values[0]["XDTOPackages"]
    assert values[1]["XDTOReturningValueType"] == "Заказ (urn:orders)" and values[1]["Transactioned"] == "true"
    assert values[2]["TransferDirection"] == "InOut" and values[2]["Nillable"] == "true"
    assert after.tree["values"]["targetNamespace"] == "urn:orders"
    code = next(n for n in after.tree["children"] if n["kind"] == "valueType")
    assert code["values"]["maxLength"] == "12"
    assert code["children"][0]["values"]["value"] == "AAA"
    fields = next(n for n in after.tree["children"] if n["kind"] == "objectType")["children"]
    assert [f["values"]["name"] for f in fields] == ["Номер","Доставка","Буква","Метка"]
    assert fields[1]["values"]["type"] == "{urn:address}Адрес"
    assert fields[1]["values"]["lowerBound"] == "0" and fields[1]["values"]["upperBound"] == "-1"
    assert fields[2]["children"][0]["values"]["length"] == "1"
    assert fields[3]["values"]["form"] == "Attribute"
    assert not after.check({})["issues"], after.check({})["issues"]
    print("XDTO and WebService import and export OK", exe, flush=True)


if __name__ == "__main__":
    for binary in sys.argv[1:] or sorted(Path("C:/Program Files/1cv8").glob("*/bin/ibcmd.exe")):
        with TemporaryDirectory() as tmp:
            run(Path(tmp),binary)
