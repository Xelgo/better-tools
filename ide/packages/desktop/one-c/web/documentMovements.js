(() => {
  const { fields, prop, picker, mapping } = documentWizard;

  function build({ doc, linked, target, form, local }) {
    const register = linked.nodes[0];
    const kind = prop(register, "RegisterType")?.value;
    if (!["Balance", "Turnovers"].includes(kind))
      throw Error(tr("Не удалось определить вид регистра накопления."));
    const tables = fields(doc, doc.nodes[0], ["TabularSection"]);
    if (!tables.length) throw Error(tr("Для формирования движений нужна табличная часть документа."));
    const source = picker(form, tr("Табличная часть"), tables.map(n => n.name));
    const direction = kind === "Balance" &&
      picker(form, tr("Вид движения"), [tr("Выберите вид движения"), tr("Приход"), tr("Расход")]);
    const destinations = fields(linked, register, ["Dimension", "Resource", "Attribute"]);
    const header = fields(doc);
    const row = local("СтрокаТовара"), entry = local("Движение");
    const box = document.createElement("div");
    form.append(box);
    let read;
    function populate() {
      box.replaceChildren();
      const section = tables[source.selectedIndex];
      const choices = [
        ...fields(doc, section).map(node => ({ node, label: section.name + "." + node.name, owner: row })),
        ...header.map(node => ({ node, label: doc.nodes[0].name + "." + node.name, owner: "ЭтотОбъект" })),
      ];
      read = mapping(box, destinations, choices, n => n.kind !== "Attribute");
    }
    source.onchange = populate;
    populate();
    const records = "Движения." + register.name;
    function generate() {
      if (direction && !direction.selectedIndex) throw Error(tr("Выберите вид движения"));
      const type = direction?.selectedIndex === 1 ? "Приход" : "Расход";
      const assignments = read().map(({ name, source: field }) =>
        "\t" + entry + "." + name + " = " + field.owner + "." + field.node.name + ";");
      return [
        records + ".Записывать = Истина;",
        "Для Каждого " + row + " Из ЭтотОбъект." + source.value + " Цикл",
        "\t" + entry + " = " + records + ".Добавить();",
        ...(direction ? ["\t" + entry + ".ВидДвижения = ВидДвиженияНакопления." + type + ";"] : []),
        "\t" + entry + ".Период = ЭтотОбъект.Дата;",
        ...assignments,
        "КонецЦикла;",
      ];
    }
    // A reference can span lines and can use a collection index instead of a dot.
    const normalized = target.current.replace(/\s+/g, "").toLowerCase();
    const key = register.name.toLowerCase();
    const duplicate = ["движения", "registerrecords"].some(root =>
      normalized.includes(root + "." + key) || normalized.includes(root + '["' + key + '"]'));
    return { generate, duplicate };
  }

  documentWizard.commands.set("RegisterRecords", {
    kind: "AccumulationRegister", event: "ОбработкаПроведения",
    title: tr("Конструктор движений"), label: tr("Регистр для движений"),
    hint: tr("Сначала добавьте регистр накопления."), build,
  });
})();
