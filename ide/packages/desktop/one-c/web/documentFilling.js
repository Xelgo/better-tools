(() => {
  const { fields, picker, mapping } = documentWizard;
  const tables = doc => fields(doc, doc.nodes[0], ["TabularSection"]);
  const sources = (doc, owner) => fields(doc, owner).map(node => ({ node, label: node.name }));

  function section(form, section, linked) {
    const choices = tables(linked);
    const same = choices.findIndex(node => node.name.toLowerCase() === section.name.toLowerCase());
    const select = picker(form, tr("Табличная часть «{name}»", { name: section.name }),
      [tr("Не заполнять"), ...choices.map(n => n.name)], same + 1);
    const box = document.createElement("div");
    form.append(box);
    let read;
    function populate() {
      box.replaceChildren();
      const source = choices[select.selectedIndex - 1];
      if (source) read = mapping(box, section.columns, sources(linked, source));
    }
    select.onchange = populate;
    populate();
    return () => {
      if (!select.selectedIndex) return [];
      const columns = read();
      if (!columns.length)
        throw Error(tr("Выберите хотя бы одну колонку или отключите заполнение «{name}».", {name: section.name}));
      return [{ from: select.value, to: section.name, columns }];
    };
  }

  function build({ doc, linked, target, form, local }) {
    const base = linked.nodes[0].name;
    const argument = target.args[0];
    const row = local("СтрокаИсточника"), added = local("НоваяСтрока");
    const header = fields(doc);
    if (header.length) objectNote(form, tr("Реквизиты шапки"));
    const read = mapping(form, header, sources(linked));
    const sections = tables(doc).map(node =>
      section(form, {name:node.name, columns:fields(doc, node)}, linked));
    if (sections.length) objectNote(form, tr("Новые строки будут добавлены после существующих. Проверьте соответствия перед вставкой."));
    function generate() {
      const body = read().map(({name, source}) =>
        "\tЭтотОбъект." + name + " = " + argument + "." + source.node.name + ";");
      for (const { from, to, columns } of sections.flatMap(get => get())) {
        body.push(
          "\tДля Каждого " + row + " Из " + argument + "." + from + " Цикл",
          "\t\t" + added + " = ЭтотОбъект." + to + ".Добавить();",
          ...columns.map(({name, source}) =>
            "\t\t" + added + "." + name + " = " + row + "." + source.node.name + ";"),
          "\tКонецЦикла;",
        );
      }
      if (!body.length) throw Error(tr("Выберите реквизиты или колонки для заполнения."));
      return [
        'Если ТипЗнч(' + argument + ') = Тип("ДокументСсылка.' + base + '") Тогда',
        ...body,
        "КонецЕсли;",
      ];
    }
    const current = target.current.toLowerCase();
    const duplicate = ["документссылка", "documentref"].some(type =>
      current.includes(type + "." + base.toLowerCase() + '"'));
    return { generate, duplicate };
  }

  documentWizard.commands.set("BasedOn", {
    kind: "Document", event: "ОбработкаЗаполнения",
    title: tr("Документы · Конструктор ввода на основании"), label: tr("Документ-основание"),
    hint: tr("Добавьте документ в список оснований."), build,
  });
})();
