// SDBL vocabulary shared by the text editor and expression controls.
window.querySyntax = (() => {
  const { aggregates, joinTypes } = window.queryModel;
  const functions = {
    [tr("Функции работы со строками")]: [
      "СТРОКА(Значение)",
      "ДЛИНАСТРОКИ(Строка)",
      "ЛЕВ(Строка, Длина)",
      "ПРАВ(Строка, Длина)",
      "ВРЕГ(Строка)",
      "НРЕГ(Строка)",
      "ПОДСТРОКА(Строка, Начало, Длина)",
      "СОКРЛ(Строка)",
      "СОКРП(Строка)",
      "СОКРЛП(Строка)",
      "СТРНАЙТИ(Строка, Подстрока)",
      "СТРЗАМЕНИТЬ(Строка, ЧтоЗаменить, НаЧтоЗаменить)",
    ],
    [tr("Функции работы с датами")]: [
      ..."ГОД КВАРТАЛ МЕСЯЦ ДЕНЬГОДА ДЕНЬ НЕДЕЛЯ ДЕНЬНЕДЕЛИ ЧАС МИНУТА СЕКУНДА"
        .split(" ")
        .map((n) => n + "(Дата)"),
      "НАЧАЛОПЕРИОДА(Дата, Период)",
      "КОНЕЦПЕРИОДА(Дата, Период)",
      "ДОБАВИТЬКДАТЕ(Дата, Период, Количество)",
      "РАЗНОСТЬДАТ(Дата1, Дата2, Период)",
    ],
    [tr("Функции работы с числами")]: [
      ..."ACOS ASIN ATAN COS TAN SIN EXP LOG LOG10 SQRT ЦЕЛ".split(" ").map((n) => n + "(Число)"),
      "POW(Основание, Степень)",
      "ОКР(Число, Разрядность)",
    ],
    [tr("Агрегатные функции")]: [
      ...aggregates.map((n) => n + "(Выражение)"),
      "КОЛИЧЕСТВО(РАЗЛИЧНЫЕ Выражение)",
    ],
    [tr("Прочие функции")]: [
      "ЕСТЬNULL(Выражение, Замена)",
      "ПРЕДСТАВЛЕНИЕ(Значение)",
      "ПРЕДСТАВЛЕНИЕССЫЛКИ(Ссылка)",
      "ТИПЗНАЧЕНИЯ(Выражение)",
      "АВТОНОМЕРЗАПИСИ()",
      "РАЗМЕРХРАНИМЫХДАННЫХ(Значение)",
      "УНИКАЛЬНЫЙИДЕНТИФИКАТОР(Ссылка)",
    ],
    [tr("Прочее")]: [
      "ДАТАВРЕМЯ(Год, Месяц, День, Час, Минута, Секунда)",
      "ЗНАЧЕНИЕ(Значение)",
      "ТИП(ИмяТипа)",
      "СГРУППИРОВАНОПО(Поле)",
    ],
  };
  const groups = Object.entries(functions).map(([title, signatures]) => ({
    title,
    category: tr.mark("Функции"),
    items: signatures.map((detail) => {
      const distinct = detail.includes("РАЗЛИЧНЫЕ");
      const name = detail.split("(")[0];
      return {
        label: distinct ? "КОЛИЧЕСТВО(РАЗЛИЧНЫЕ)" : name,
        detail,
        template: detail.endsWith("()") ? detail : name + (distinct ? "(РАЗЛИЧНЫЕ |)" : "(|)"),
      };
    }),
  }));
  const words = (title, list) => ({ title, items: list.map((label) => ({ label })) });
  const arithmetic = words(tr("Арифметические операторы"), ["+", "-", "*", "/"]);
  const logical = words(tr("Логические операторы"), [
    "=",
    "<>",
    "<",
    "<=",
    ">",
    ">=",
    "И",
    "ИЛИ",
    "НЕ",
    "ПОДОБНО",
    "В",
    "В ИЕРАРХИИ",
    "МЕЖДУ",
    "ЕСТЬ NULL",
    "ЕСТЬ НЕ NULL",
    "ССЫЛКА",
  ]);
  const patterns = {
    В: "В (|)",
    "В ИЕРАРХИИ": "В ИЕРАРХИИ (|)",
    МЕЖДУ: "МЕЖДУ | И ",
  };
  for (const item of logical.items) {
    item.template = patterns[item.label];
    item.detail =
      item.label === "МЕЖДУ"
        ? "Выражение МЕЖДУ Начало И Конец"
        : item.label === "ССЫЛКА"
          ? "Выражение ССЫЛКА ВидМетаданных.Имя"
          : item.label === "ПОДОБНО"
            ? "Строка ПОДОБНО Шаблон"
            : undefined;
  }
  const other = {
    title: tr("Прочие операторы"),
    items: [
      {
        label: "ВЫБОР",
        template: "ВЫБОР КОГДА | ТОГДА  ИНАЧЕ  КОНЕЦ",
        detail: "ВЫБОР КОГДА Условие ТОГДА Значение ИНАЧЕ Замена КОНЕЦ",
      },
      { label: "ВЫРАЗИТЬ", template: "ВЫРАЗИТЬ(| КАК )", detail: "ВЫРАЗИТЬ(Выражение КАК Тип)" },
    ],
  };
  const literals = words(tr("Значения"), ["ИСТИНА", "ЛОЖЬ", "NULL", "НЕОПРЕДЕЛЕНО"]);
  for (const group of [arithmetic, logical, other]) group.category = tr.mark("Операторы");
  const clauses = words(tr("Конструкции запроса"), [
    "ВЫБРАТЬ",
    "РАЗРЕШЕННЫЕ",
    "РАЗЛИЧНЫЕ",
    "ПЕРВЫЕ",
    "КАК",
    "ИЗ",
    ...joinTypes,
    "ПО",
    "ГДЕ",
    "СГРУППИРОВАТЬ ПО",
    "ИМЕЮЩИЕ",
    "УПОРЯДОЧИТЬ ПО",
    "ВОЗР",
    "УБЫВ",
    "АВТОУПОРЯДОЧИВАНИЕ",
    "ИТОГИ",
    "ОБЩИЕ",
    "ОБЪЕДИНИТЬ",
    "ОБЪЕДИНИТЬ ВСЕ",
    "ПОМЕСТИТЬ",
    "ДОБАВИТЬ",
    "ИНДЕКСИРОВАТЬ ПО",
    "УНИЧТОЖИТЬ",
    "ДЛЯ ИЗМЕНЕНИЯ",
  ]);
  clauses.category = tr.mark("Запрос");
  const periods = words(tr("Период"), [
    "ГОД",
    "КВАРТАЛ",
    "МЕСЯЦ",
    "НЕДЕЛЯ",
    "ДЕНЬ",
    "ЧАС",
    "МИНУТА",
    "СЕКУНДА",
    "ДЕКАДА",
    "ПОЛУГОДИЕ",
  ]);
  function expressions(kind) {
    return [
      ...(kind === "condition" || kind === "join" ? [logical] : []),
      ...groups,
      arithmetic,
      other,
      literals,
      ...(kind === "condition" || kind === "join" ? [] : [logical]),
    ];
  }
  const signatures = new Map(
    groups.flatMap((g) => g.items.map((item) => [item.label, item.detail])),
  );
  return { words, expressions, clauses, periods, signatures };
})();
