// Main configuration actions use the same reader for desktop and stdio.
window.mainProjectActions = ({ modal, post, note, select, val }) => {
  function validateConfiguration(n, installed) {
    const versions = [["", "Автоматически"], ...installed.map((v) => [v, v])];
    modal(
      "Проверить загрузку",
      note(
        "Платформа загрузит сохранённые файлы проекта «" +
          n.label +
          "» во временную базу, применит их и выгрузит обратно. Подключённые базы останутся без изменений.",
      ) + select("Платформа", "Version", versions, n.project.version),
      "Проверить",
      async () => {
        if (tabs.some((t) => t.n.workspaceId === n.workspaceId && (t.dirty || t.saving)))
          throw Error("Сначала сохраните изменения проекта.");
        $("wsApply").textContent = "Идёт проверка…";
        try {
          const result = await post({ version: val("Version") }, "validate");
          modal(
            "Загрузка проверена",
            note(
              "Платформа " +
                result.platform +
                " успешно загрузила, применила и выгрузила конфигурацию. Объектов верхнего уровня — " +
                result.objects +
                ". С учётом вложенных объектов сверено имён и UUID — " +
                result.total +
                ".",
            ) + result.warnings.map(note).join(""),
            "Готово",
            () => {},
          );
        } catch (e) {
          $("wsApply").textContent = "Проверить";
          throw e;
        }
      },
    );
  }
  return (n, installed, busy) => [
    ["Найти в модулях…", "search", () => moduleSearch.open(n), !!n.error],
    [
      "Проверить загрузку…",
      "database",
      () => validateConfiguration(n, installed),
      !!n.error || busy,
    ],
  ];
};
