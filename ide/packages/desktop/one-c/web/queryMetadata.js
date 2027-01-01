// Adapted from BSLEdit query-builder-metadata.js (9e3cac1b). Use only projects
// visible to this editor and read each branch through the IDE's metadata cache.
window.queryMetadata = (() => {
  const { getStandardAttributes, getVirtualTables } = window.BslQueryBuilderCore;
  const { types } = window.queryModel;
  const order = [
    "ExchangePlan", "Constant", "Catalog", "Document", "DocumentJournal", "Enum",
    "ChartOfCharacteristicTypes", "ChartOfAccounts", "ChartOfCalculationTypes",
    "InformationRegister", "AccumulationRegister", "AccountingRegister", "CalculationRegister",
    "BusinessProcess", "Task",
  ];
  const platform = {
    Catalog: "ВерсияДанных ИмяПредопределенныхДанных Представление",
    Document: "ВерсияДанных МоментВремени Представление",
    ChartOfCharacteristicTypes: "ВерсияДанных ИмяПредопределенныхДанных ТипЗначения Представление",
    ChartOfAccounts: "ВерсияДанных Предопределенный ИмяПредопределенныхДанных Порядок Забалансовый Представление",
    ChartOfCalculationTypes: "Ссылка ВерсияДанных ПометкаУдаления Предопределенный ИмяПредопределенныхДанных Код Наименование ПериодДействияБазовый Представление",
    ExchangePlan: "Ссылка ВерсияДанных ПометкаУдаления Код Наименование НомерОтправленного НомерПринятого ЭтотУзел Предопределенный Представление",
    BusinessProcess: "Ссылка ВерсияДанных ПометкаУдаления Дата Номер ВедущаяЗадача Стартован Завершен Представление",
    Task: "Ссылка ВерсияДанных ПометкаУдаления Дата Номер Наименование БизнесПроцесс ТочкаМаршрута Выполнена Представление",
    Enum: "Представление",
    AccumulationRegister: "МоментВремени",
    AccountingRegister: "МоментВремени",
    CalculationRegister: "Регистратор НомерСтроки Активность ПериодРегистрации ВидРасчета Сторно ПериодДействия ПериодДействияНачало ПериодДействияКонец БазовыйПериодНачало БазовыйПериодКонец",
    DocumentJournal: "Ссылка Тип Дата Номер ПометкаУдаления Проведен Представление",
    Constant: "Значение",
  };
  const indexes = new WeakMap();
  function inventory(source) {
    const current = projects.forPath(source.path);
    const base = projects.nodes.find((p) => p.workspaceId === current?.project.owner);
    const extensions = projects.contextProjects(source);
    if (current?.project.kind === "extension") extensions.unshift(current);
    return order.flatMap((kind) => {
      const byName = new Map();
      for (const node of bslContext.group(kind, source)) {
        const name = types[kind] + "." + node.label;
        byName.set(node.label.toLowerCase(), { name, node });
      }
      if (!extensions.length) return [...byName.values()];
      // Base fields take precedence over stubs in an adopted descriptor.
      if (base) for (const node of projects.objects(kind, base)) {
        const table = byName.get(node.label.toLowerCase());
        if (table?.node.extensionOrigin === "borrowed") table.node = node;
      }
      for (const project of extensions) {
        const tip = tr("Из расширения «{value}» · наличие в ИБ не проверено", { value: project.label });
        for (const node of projects.objects(kind, project)) {
          const table = byName.get(node.label.toLowerCase());
          if (!table) continue;
          if (table.node === node) table.tip = tip;
          else if (node.extensionOrigin === "borrowed") (table.additions ??= []).push({ node, tip });
        }
      }
      return [...byName.values()];
    });
  }

  // Merge every section separately: identical column names in different
  // sections are independent. Never attach extension children to a base node.
  async function members(table) {
    const parts = [table, ...(table.additions || [])];
    const groups = await Promise.all(parts.map(({ node }) => bslContext.expandMetadata(node)));
    const fields = new Map();
    const childrenOf = list => list.filter(g => ["Attribute", "Resource", "Dimension", "Column", "AddressingAttribute",
      "TabularSection", "EnumValue"].includes(g.type)).flatMap(g => g.children || []);
    function merge(list, children, origin) {
      for (const n of children) {
        const key = n.label.toLowerCase();
        if (!list.has(key)) {
          const tip = [n.dataType || n.tip, origin].filter(Boolean).join("\n");
          list.set(key, { name: n.label, type: n.dataType, kind: n.kind, tip, origin });
        }
        if (n.kind === "TabularSection") merge(list.get(key).columns ??= new Map(), childrenOf(n.children || []), origin);
      }
    }
    groups.forEach((children, i) => merge(fields, childrenOf(children), parts[i].tip));
    return { fields: [...fields.values()], options: groups[0].find(g => g.queryOptions)?.queryOptions || {} };
  }
  const standard = (name) => ({ name, kind: "StandardAttribute" });
  function virtualTables(node, fields, options) {
    const ofKind = (kind) => fields.filter(f => f.kind === kind);
    const resources = ofKind("Resource");
    const longestFirst = [...resources].sort((a, b) => b.name.length - a.name.length);
    const resourceRank = new Map(resources.map((r, i) => [r.name, i + 3]));
    const virtual = getVirtualTables(node.kind, node.label, ofKind("Dimension"), resources, ofKind("Attribute"), options);
    const byName = new Map(fields.map(f => [f.name, f]));
    for (const v of virtual) {
      const names = new Set(v.children.map(f => f.name));
      if (v.params.some(p => p.name === "Периодичность"))
        for (const level of "Секунда Минута Час День Неделя Декада Месяц Квартал Полугодие Год".split(" "))
          names.add("Период" + level);
      if (options.recorder) names.add("Регистратор");
      if (node.kind === "AccumulationRegister" && v.label === "Обороты" && options.registerTypeKind !== "Turnovers")
        for (const f of resources) {
          names.add(f.name + "Приход");
          names.add(f.name + "Расход");
        }
      const rank = (f) => {
        if (f.name.startsWith("Период")) return node.kind === "InformationRegister" ? -1 : 1;
        if (f.kind === "Dimension") return 0;
        if (f.kind === "Resource") return resourceRank.get(f.resource || f.name);
        return f.kind === "Attribute" ? Infinity : 2;
      };
      v.fields = Array.from(names, name => {
        if (byName.has(name)) return byName.get(name);
        const source = longestFirst.find(r => name.startsWith(r.name) &&
          /^(?:(?:Начальный|Конечный)?Остаток|Оборот|Приход|Расход)(?:Дт|Кт)?$/.test(name.slice(r.name.length)));
        return source ? { ...source, resource: source.name, name } : standard(name);
      });
      if (node.kind !== "AccountingRegister") v.fields.sort((a, b) => rank(a) - rank(b));
    }
    return virtual;
  }
  async function fetchTable(t) {
    const { fields, options } = await members(t);
    const [prefix, owner, part] = t.name.split(".");
    const link = prefix + "Ссылка." + owner;
    const sections = fields.filter(f => f.columns).map(({ columns, ...field }) => {
      const head = getStandardAttributes("TabularSection").map(({ name }) => standard(name));
      head.find(f => f.name === "Ссылка").type = link;
      const sub = { name: prefix + "." + owner + "." + field.name, node: t.node, additions: t.additions,
        fields: [...head, ...columns.values()] };
      return { ...field, tip: [tr("Поля вложенной таблицы"), field.origin].filter(Boolean).join("\n"), sub };
    });
    const kind = t.node.kind;
    const virtual = kind.endsWith("Register") ? virtualTables(t.node, fields, options) : [];
    if (part) {
      const section = sections.find(s => normalized(s.name) === normalized(part));
      const v = virtual.find(v => normalized(v.label) === normalized(part));
      if (section || v) {
        t.fields = section ? section.sub.fields : v.fields;
        if (v) {
          t.parameters = v.params;
          t.conditions = fields.filter(f => !f.columns);
        }
        return;
      }
      if (t.params == null) throw Error(tr("Неизвестная табличная часть"));
    }
    const names = new Set(getStandardAttributes(kind, options).map(f => f.name));
    for (const name of platform[kind]?.split(" ") || []) names.add(name);
    if (kind === "InformationRegister") {
      for (const name of ["Регистратор", "НомерСтроки", "Активность", "МоментВремени"])
        if (options.recorder) names.add(name);
        else names.delete(name);
    }
    if (options.registerTypeKind === "Turnovers") names.delete("ВидДвижения");
    const custom = fields.filter(f => !f.columns && f.kind !== "EnumValue" && !names.has(f.name));
    const rank = { Dimension: 0, Resource: 1, Attribute: 2 };
    custom.sort((a, b) => rank[a.kind] - rank[b.kind]);
    t.fields = Array.from(names, standard).concat(custom, sections);
    for (const f of t.fields)
      if (f.kind === "StandardAttribute" && kind !== "DocumentJournal" && ["Родитель", "Ссылка"].includes(f.name))
        f.type = link;
    for (const v of virtual)
      t.fields.push({ name: v.label, kind: "VirtualTable", tip: tr("Виртуальная таблица"), virtual: true,
        fields: v.fields, parameters: v.params, conditions: fields.filter(f => !f.columns) });
  }
  function references(item, catalog) {
    if (!item.type?.includes("Ссылка.")) return [];
    if (!indexes.has(catalog)) indexes.set(catalog, new Map(catalog.map(t => [t.name.toLowerCase(), t])));
    return item.type.split(/,\s*/).filter(name => name.includes("Ссылка.")).map(name => {
      const target = name.replace("Ссылка.", ".").toLowerCase();
      return indexes.get(catalog).get(target);
    }).filter(Boolean);
  }
  async function referenceFields(sources) {
    const fields = new Map();
    const tables = await Promise.all(sources.map(async source => {
      const copy = { ...source };
      await fetchTable(copy);
      return copy.fields;
    }));
    for (const list of tables) for (const f of list) {
      const key = f.name.toLowerCase();
      if (!f.sub && !f.virtual && !fields.has(key)) fields.set(key, f);
    }
    return [...fields.values()];
  }
  return { inventory, fetchTable, members, order, references, referenceFields };
})();
