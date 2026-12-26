// Shared by the desktop and stdio. References are valid only at the supplied form revision.
globalThis.commonFormProperties = (nodes, changes = {}) => {
  if (!nodes.length || nodes.some((n) => !n?.orderGroup || n.support === 0)) return [];
  const value = (p) => changes[p.id] ?? p.value;
  const groupKey = (p) => p.key + ":" + (p.language ?? "ru");
  const indexes = nodes.map((n) => new Map(n.props.map((p) => [groupKey(p), p])));
  const result = [];
  for (const first of nodes[0].props) {
    if (
      !["bool", "number", "text", "multiline", "choice", "picture"].includes(first.kind) ||
      ["Name", "DataPath", "CommandName", "Action", "ID", "UUID", "Handler", "Event"].includes(
        first.key,
      )
    )
      continue;
    const group = indexes.map((index) => index.get(groupKey(first)));
    if (group.some((p) => !p || p.kind !== first.kind)) continue;
    const prop = {
      ...first,
      ids: group.map((p) => p.id),
      mixed: group.some((p) => value(p) !== value(first)),
      value: value(first),
    };
    if (group.some((p) => p.default !== first.default)) delete prop.default;
    if (prop.kind === "number") prop.max = Math.min(...group.map((p) => p.max ?? 9999));
    if (prop.kind === "choice") {
      prop.choices = Object.fromEntries(
        Object.entries(first.choices).filter(([key, label]) =>
          group.every((p) => p.choices[key] === label),
        ),
      );
      if (!Object.keys(prop.choices).length) continue;
    }
    result.push(prop);
  }
  return result;
};

globalThis.formSourceHint = 'Разметка не заимствована. Элементы из основной конфигурации доступны только для чтения. ' +
  'Нажмите "Добавить разметку" или вызовите borrow_metadata с fqn формы и mainAttribute=Form.';

// The editor and MCP may refer to a control by its XML position or by its name.
globalThis.checkFormSource = (doc, { refs = [], controls = [], command, attribute }) => {
  if (!doc.extensionForm?.minimal) return;
  if (refs.some(id => id?.startsWith("source-"))) throw Error(globalThis.formSourceHint);
  const selected = new Set(refs);
  const same = (a, b) => b && a.toLowerCase() === b.trim().toLowerCase();
  if (doc.baseFormAttributes.some(n => same(n.name, attribute)) ||
      doc.baseFormMembers.some(n => n.kind === "Command" && same(n.name, command)) ||
      doc.nodes.some(n => n.extensionOrigin === "source" &&
        (selected.has(n.id) || controls.some(name => same(n.name, name)))))
    throw Error(globalThis.formSourceHint);
};

// The same suggested procedure name in the editor and MCP. The reader supplies the target and its events.
globalThis.formHandler = (() => {
  const calls = {before:"Перед", after:"После", instead:"Вместо"};
  const contexts = {client:"НаКлиенте", serverNoContext:"НаСервереБезКонтекста", server:"НаСервере"};
  function generated(info, { elementRef = "0", event, generation = "client", callType }) {
    const target = info.eventTargets[elementRef];
    const rows = elementRef === "0" ? info.events : info.eventTypes[target?.type];
    const row = rows?.find((e) => e.event === event);
    if (!row) throw Error("Событие недоступно для этой формы");
    const borrowed = elementRef === "0" ? info.borrowed : target.borrowed;
    const suffix = row.name + (borrowed ? calls[callType ?? "after"] : "");
    const prefix = (borrowed ? info.extensionPrefix || "" : "") + (target?.name || "");
    const reserve = row.context === contexts.client && generation !== "client" ? contexts[generation].length : 0;
    return prefix.slice(0, Math.max(0, 80 - reserve - suffix.length)) + suffix;
  }
  return { calls, contexts, generated };
})();
