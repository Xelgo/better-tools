"""Check module creation on an isolated XML export, without a database or 1C."""
from pathlib import Path
import subprocess
import tempfile
from check_metadata_scenarios import APP, MCP, reader
from check_forms import descriptor, write
from metadata import plural


def check(c,root):
    expected={}
    for kinds,stems in (
        ("Catalog Document Report DataProcessor BusinessProcess Task ExchangePlan ChartOfAccounts ChartOfCalculationTypes ChartOfCharacteristicTypes","Object Manager"),
        ("InformationRegister AccumulationRegister AccountingRegister CalculationRegister","RecordSet Manager"),
        ("Enum DocumentJournal FilterCriterion SettingsStorage","Manager"),
        ("CommonModule WebService HTTPService Bot IntegrationService WebSocketClient","-"),
        ("Constant","Manager ValueManager"),
        ("Sequence","RecordSet"),
        ("CommonCommand","Command"),
        ("CommonForm","Form/-"),
    ):
        for kind in kinds.split():
            name="МодульТест"+kind
            props=[dict(name="type",value="Boolean")] if kind=="Constant" else []
            c.call("create_metadata",fqn=kind+"."+name,properties=props)
            expected[kind]=[f"{plural(kind)}/{name}/Ext/{stem.replace('-','')}Module.bsl" for stem in stems.split()]
    files=set(c.call("list_modules",nameFilter="МодульТест",limit=1000)["objects"])
    assert files=={file for paths in expected.values() for file in paths},files
    for path in files:
        assert c.call("read_module_source",modulePath=path)["source"]==""
    form_module, = expected["CommonForm"]
    assert not (root/form_module).exists()
    slot = c.call("read_module_source", modulePath=form_module)
    c.call("write_module_source", modulePath=form_module, revision=slot["revision"], source="// строка\n// две")
    assert (root/form_module).read_bytes() == "// строка\r\n// две".encode("utf-8-sig")
    c.call("write_module_source", True, modulePath=form_module, revision=slot["revision"], source="// конфликт")
    assert c.call("list_modules", nameFilter="МодульТест", limit=1000)["objects"].count(form_module) == 1
    print(len(expected),"owner types,",len(files),"module files OK")
    path="Documents/АвансовыйОтчет/Ext/ManagerModule.bsl"
    doc=c.call("read_module_source",modulePath=path)
    assert doc["source"]=="" and not (root/path).exists()
    c.call("write_module_source",modulePath=path,revision=doc["revision"],source="// тест")
    c.call("write_module_source",True,modulePath=path,revision=doc["revision"],source="// конфликт")
    assert c.call("read_module_source",modulePath=path)["source"]=="// тест"
    edit=dict(modulePath=path,revision=c.call("read_module_source",modulePath=path)["revision"],name="Тест")
    method="Процедура Тест()\nКонецПроцедуры"
    added=c.call("edit_module_method",**edit,action="add",source=method)
    assert (added["startLine"],added["endLine"])==(3,4) and "source" not in added
    c.call("edit_module_method",True,**edit,action="delete")
    edit["revision"]=added["revision"]
    edit["revision"]=c.call("edit_module_method",**edit,action="replace",source=method.replace("()","(А)"))["revision"]
    assert "Процедура Тест(А)" in c.call("read_module_source",modulePath=path)["source"]
    c.call("edit_module_method",**edit,action="delete")
    assert c.call("read_module_source",modulePath=path)["source"].strip()=="// тест"
    c.call("read_module_source",True,modulePath=path.replace("ManagerModule","RecordSetModule"))
    c.call("read_module_source",True,modulePath=path.replace("АвансовыйОтчет","Несуществующий"))
    print("Missing module, first save, stale revision and invalid path OK")


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="bt-modules-") as tmp:
        root=Path(tmp)/"src"
        write(root, "Configuration.xml", descriptor("Configuration", "Пример", "<Document>АвансовыйОтчет</Document>"))
        write(root, "Documents/АвансовыйОтчет.xml", descriptor("Document", "АвансовыйОтчет"))
        with reader(root) as url,subprocess.Popen(["node",APP/"mcp.mjs",url],stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,encoding="utf8") as proc:
            try:check(MCP(proc),root)
            finally:proc.terminate()
