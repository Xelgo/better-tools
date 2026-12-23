"""Execute a real query against a new, explicitly provisioned disposable 1C file base."""
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from uuid import uuid4

from check_incremental import installed, prepare_catalog, process_env, program, runtime, standalone, temporary_directory, workspace_scope
from creation import create, catalog
from metadata import Dump


def exercise(folder, scratch):
    base = dict(kind="file", folder=str(scratch / "db"))
    standalone.run(folder, base, "infobase", "create", timeout=90)
    main = scratch / "main"
    standalone.export(folder, base, main)
    table = "BB_" + uuid4().hex[:10]
    query = "ВЫБРАТЬ КОЛИЧЕСТВО(*) КАК Всего ИЗ Справочник." + table
    dump = Dump(main)
    create(dump, dict(kind="CommonModule", name="QueryProbe", revision=catalog(dump)["revision"]), ValueError)
    descriptor = main / "CommonModules/QueryProbe.xml"
    descriptor.write_text(descriptor.read_text("utf-8-sig").replace(
        "<ServerCall>false", "<ServerCall>true"), "utf-8-sig")
    module = main / "Ext/ManagedApplicationModule.bsl"
    module.parent.mkdir(exist_ok=True)
    module.write_text("""Процедура ПриНачалеРаботыСистемы()
    QueryProbe.Проверить(ПараметрЗапуска);
    ЗавершитьРаботуСистемы(Ложь);
КонецПроцедуры
""", "utf-8-sig")
    (main / "CommonModules/QueryProbe/Ext/Module.bsl").write_text(f"""Процедура Проверить(Путь) Экспорт
    Запись = Новый ЗаписьТекста(Путь, КодировкаТекста.UTF8);
    Попытка
        Запрос = Новый Запрос("{query}");
        Выборка = Запрос.Выполнить().Выбрать();
        Выборка.Следующий();
        Запись.ЗаписатьСтроку("OK " + Формат(Выборка.Всего, "ЧН=0"));
    Исключение
        Запись.ЗаписатьСтроку(ОписаниеОшибки());
        Для Каждого Спр Из Метаданные.Справочники Цикл
            Запись.ЗаписатьСтроку(Спр.Имя);
        КонецЦикла;
    КонецПопытки;
    Запись.Закрыть();
КонецПроцедуры
""", "utf-8-sig")
    standalone.run(folder, base, "config", "import", main, timeout=90)
    standalone.run(folder, base, "config", "apply", "--force", timeout=90)
    for name, prefix in [("First", "AA_"), ("Second", "BB_")]:
        option = "--extension=" + name
        standalone.run(folder, base, "config", "extension", "create", "--name=" + name, "--name-prefix=" + prefix, "--purpose=add-on")
        export = scratch / name
        standalone.export(folder, base, export, extension=name)
        # ibcmd creates the same default role in both extensions. 1C rejects
        # the second extension at session start even after a successful apply.
        for role in list((export / "Roles").glob("*.xml")):
            target = prefix + role.stem
            for path in [export / "Configuration.xml", role]:
                path.write_text(path.read_text("utf-8-sig").replace(role.stem, target), "utf-8-sig")
            if role.with_suffix("").is_dir():
                role.with_suffix("").rename(role.parent / target)
            role.rename(role.with_name(target + ".xml"))
        prepare_catalog(export, table if name == "Second" else "AA_First")
        standalone.run(folder, base, "config", "import", option, export, timeout=90)
        standalone.run(folder, base, "config", "apply", option, "--force", timeout=90)
        standalone.run(folder, base, "config", "extension", "update", "--name=" + name,
                       "--active=yes", "--scope=infobase")
    assert standalone.run(folder, base, "config", "extension", "list") == ["First", "Second"]
    log, marker = scratch / "client.log", scratch / "result.txt"
    subprocess.run([folder / program("1cv8"), "ENTERPRISE", "/F", base["folder"], "/RunModeManagedApplication",
                    "/DisableStartupDialogs", "/DisableStartupMessages", "/Out", log, "/C", marker],
                   env=process_env(), cwd=scratch, timeout=60, check=False)
    assert marker.exists(), log.read_text("utf-8-sig") if log.exists() else "Missing query result"
    result = marker.read_text("utf-8-sig").strip()
    if result != "OK 0":
        events = scratch / "events.xml"
        print(result)
        subprocess.run([folder / program("ibcmd"), "eventlog", "export", "--out=" + str(events),
                        scratch / "db/1Cv8Log"], env=process_env(), cwd=scratch, check=True)
        print([s for s in events.read_text("utf-8-sig").splitlines() if "comment" in s.lower()][-20:])
    assert result == "OK 0", (result, log.read_text("utf-8-sig") if log.exists() else "")
    print(query, result)


if __name__ == "__main__":
    version = sys.argv[1] if len(sys.argv) > 1 else "8.3.27.2214"
    with TemporaryDirectory() as ws, workspace_scope(SimpleNamespace(runtime=runtime(Path(ws).resolve()))):
        with temporary_directory(prefix="query-") as tmp:
            exercise(installed()[version], Path(tmp))
