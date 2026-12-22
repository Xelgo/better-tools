// Shared by the desktop and stdio. References are valid only at the supplied form revision.
globalThis.commonFormProperties = (nodes, changes = {}) => {
  if (!nodes.length || nodes.some((n) => !n?.orderGroup || n.support === 0)) return [];
  const value = (p) => changes[p.id] ?? p.value;
  const indexes = nodes.map((n) => new Map(n.props.map((p) => [p.key, p])));
  const result = [];
  for (const first of nodes[0].props) {
    if (
      !["bool", "number", "text", "multiline", "choice"].includes(first.kind) ||
      ["Name", "DataPath", "CommandName", "Action", "ID", "UUID", "Handler", "Event"].includes(
        first.key,
      )
    )
      continue;
    const group = indexes.map((index) => index.get(first.key));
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
