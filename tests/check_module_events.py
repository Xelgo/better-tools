"""BSL Analyzer and MCP regression, using only a disposable Designer export."""
from pathlib import Path
import os
import subprocess
import tempfile
import time
from check_metadata_scenarios import APP, MCP, reader
from check_forms import descriptor, write
from bsl_service import LanguageServer
from metadata import Dump
from module_slots import filter_diagnostics


def check(root,client):
    os.environ.pop("ONEC_NO_LSP",None)
    ls=LanguageServer(Dump(root))
    try:
        for _ in range(180):
            if ls.status()["state"]!="starting":
                break
            time.sleep(0.25)
        assert ls.state=="ready",ls.status()
        report=lambda path,text: ls.assist(dict(action="diagnostic",path=path,text=text))["items"]
        template="Процедура ПередЗаписью(Отказ)\nТест =1;\nКонецПроцедуры\n"
        doc="Documents/АвансовыйОтчет/Ext/ObjectModule.bsl"
        report(doc,template.replace("(Отказ)","(Отказ, РежимЗаписи, РежимПроведения)"))
        client.call("create_metadata",fqn="Catalog.ММ_ПослеЗапуска")
        rel="Catalogs/ММ_ПослеЗапуска/Ext/ObjectModule.bsl"
        result=report(rel,template)
        codes={d["code"] for d in result}
        assert "UnusedLocalMethod" not in codes and "MissingSpace" in codes and "UnusedLocalVariable" in codes,codes
        ordinary=report(rel,template.replace("ПередЗаписью","ДругаяПроцедура"))
        finding=next(d for d in ordinary if d["code"]=="UnusedLocalMethod")
        # Rust recognizes event names before checking arity. Independently verify
        # that the IDE preserves a supplied finding for a different signature or owner.
        assert not filter_diagnostics(rel,template,[finding],ls.dump)
        assert filter_diagnostics(rel,template.replace("(Отказ)","()"),[finding],ls.dump)==[finding]
        manager=rel.replace("ObjectModule","ManagerModule")
        assert filter_diagnostics(manager,template,[finding],ls.dump)==[finding]
        assert any(d["code"]=="UnusedLocalMethod" for d in report(manager,template.replace("ПередЗаписью","ДругаяПроцедура")))
        print("BSL Analyzer",ls.version,"hot catalog callback, normal method, arity, owner and legitimate diagnostics OK",flush=True)
    finally:
        ls.close()


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="bt-ls-events-") as tmp:
        root=Path(tmp)/"src"
        write(root, "Configuration.xml", descriptor("Configuration", "Пример", "<Document>АвансовыйОтчет</Document>"))
        write(root, "Documents/АвансовыйОтчет.xml", descriptor("Document", "АвансовыйОтчет"))
        write(root, "Documents/АвансовыйОтчет/Ext/ObjectModule.bsl", "// Пример")
        (root/"bsl-analyzer.toml").write_text(
            "[diagnostics.parameters.UnusedLocalMethod]\ncheckObjectModule = true\n",encoding="utf8")
        with reader(root) as url,subprocess.Popen(["node",APP/"mcp.mjs",url],stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE,encoding="utf8") as proc:
            try:
                check(root,MCP(proc))
            finally:
                proc.terminate()

