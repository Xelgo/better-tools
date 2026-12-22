// Main configuration actions use the same reader for desktop and stdio.
window.mainProjectActions = ({ modal, post, note, select, field, val, dialog, alertError }) => {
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
  function searchModules() {
    modal(
      "Найти в модулях",
      field("Текст", "Query") +
        '<label><input type="checkbox" id="wsCase"> Учитывать регистр</label>' +
        '<div id="wsHits" aria-live="polite"></div>',
      "Найти",
      async () => {
        const output = $("wsHits");
        output.textContent = "Поиск в сохранённых модулях…";
        try {
          const { results, truncated } = await post(
            {
              query: $("wsQuery").value,
              caseSensitive: $("wsCase").checked,
              limit: 1000,
            },
            "search",
          );
          output.textContent = truncated
            ? "Показаны первые 1000 строк"
            : "Найдено строк — " + results.length;
          for (const hit of results) {
            const b = document.createElement("button");
            b.type = "button";
            b.textContent = hit.modulePath + " · " + hit.line + " · " + hit.text.trim();
            b.onclick = async () => {
              dialog.close();
              try {
                const node = await resolveFileNode(hit.modulePath);
                const tab = await show(
                  node || {
                    kind: "bsl",
                    label: hit.modulePath,
                    path: hit.modulePath,
                    workspaceId: "main",
                  },
                  "bsl",
                );
                if (tab?.ready && active === tab) jumpLine(hit.line, 1);
              } catch (e) {
                alertError(e);
              }
            };
            output.append(b);
          }
          return false;
        } catch (e) {
          output.replaceChildren();
          throw e;
        }
      },
    );
    $("wsQuery").focus();
  }
  return (n, installed, busy) => [
    ["Найти в модулях…", "search", searchModules, !!n.error],
    [
      "Проверить загрузку…",
      "database",
      () => validateConfiguration(n, installed),
      !!n.error || busy,
    ],
  ];
};
