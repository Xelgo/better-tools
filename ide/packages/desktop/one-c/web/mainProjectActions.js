// Main configuration actions use the same reader for desktop and stdio.
window.mainProjectActions = ({ modal, post, note, select, val }) => {
  function validateConfiguration(n, installed) {
    const versions = [["", tr("Автоматически")], ...installed.map((v) => [v, v])];
    modal(
      tr("Проверить загрузку"),
      note(
        tr(
          "Платформа загрузит сохранённые файлы проекта «{label}» во временную базу, применит их и выгрузит обратно. Подключённые базы останутся без изменений.", { label: (n.label) + "" }
        ),
      ) + select(tr("Платформа"), "Version", versions, n.project.version),
      tr("Проверить"),
      async () => {
        if (tabs.some((t) => t.n.workspaceId === n.workspaceId && (t.dirty || t.saving)))
          throw Error(tr("Сначала сохраните изменения проекта."));
        $("wsApply").textContent = tr("Идёт проверка…");
        try {
          const result = await post({ version: val("Version") }, "validate");
          modal(
            tr("Загрузка проверена"),
            note(
              tr(
                "Платформа {platform} успешно загрузила, применила и выгрузила конфигурацию. Объектов верхнего уровня — {objects}. С учётом вложенных объектов сверено имён и UUID — {total}. Модули не компилировались.",
                {
                  platform: (result.platform) + "",
                  objects: (result.objects) + "", total: (result.total) + ""
                }
              ),
            ) + result.warnings.map(note).join(""),
            tr("Готово"),
            () => {},
          );
        } catch (e) {
          $("wsApply").textContent = tr("Проверить");
          throw e;
        }
      },
    );
  }
  return (n, installed, busy) => [
    [
      tr("Проверить загрузку…"),
      "database",
      () => validateConfiguration(n, installed),
      !!n.error || busy,
    ],
  ];
};

/** The root modules of a configuration or an extension, also those that have no file yet. */
window.openConfigurationModule = (n, { modal, select, val }) => {
  const modules = n.data.rootModules.map(({ path, label }) => [path, label]);
  modal(tr("Открыть модуль…"), select(tr("Модуль"), "ConfigurationModule", modules, modules[0][0]),
    tr("Открыть"), async () => {
      const module = await resolveFileNode(val("ConfigurationModule"));
      if (!module) throw Error(tr("Файл не найден."));
      await show(module, "bsl");
    });
};
