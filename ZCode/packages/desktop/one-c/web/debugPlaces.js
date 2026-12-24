// The place of a breakpoint in one line: the path in the metadata tree, the line and the method.
window.createDebugPlaces = (tracker) => {
  const types = {
    ObjectModule: "Модуль объекта",
    ManagerModule: "Модуль менеджера",
    RecordSetModule: "Модуль набора записей",
    ValueManagerModule: "Модуль менеджера значения",
    CommandModule: "Модуль команды",
    "Form/Module": "Модуль формы",
    SessionModule: "Модуль сеанса",
    ManagedApplicationModule: "Модуль управляемого приложения",
    OrdinaryApplicationModule: "Модуль обычного приложения",
    ExternalConnectionModule: "Модуль внешнего соединения",
  };

  function place(path) {
    const node = projects.forPath(path);
    if (!node) return path;
    const { prefix } = node.project;
    const [, owner = "", slot] = /^(?:(.+)\/)?Ext\/(.+)\.bsl$/.exec(path.slice(prefix.length)) || [];
    if (!slot) return path.slice(prefix.length);
    // Folders and names take turns: Documents/Заказ/Forms/ФормаДокумента. An external file starts with its name.
    const parts = owner.split("/"), external = parts.length % 2;
    const names = parts.filter((name, i) => name && i % 2 !== external);
    if (!external) {
      const group = walkTree(node.children, (n) =>
        n.kind === "group" && n.children?.[0]?.path?.startsWith(prefix + parts[0] + "/"));
      names.unshift(group?.label || parts[0]);
    }
    // A common module or a service has only one module. Its type adds nothing.
    return [...names, types[slot]].filter(Boolean).join(" → ");
  }

  function row(p, i) {
    const known = tracker.available(p), path = place(p.path), line = `[строка ${p.line}]`;
    const method = !known ? "Исходник недоступен" : p.lost ? "" : tracker.method(p) || "Код модуля";
    const project = projects.nodes.length > 1 && projects.forPath(p.path)?.project.label;
    const title = [project, path + " " + line, method].filter(Boolean).join(" · ");
    const text = `<span class="dbgModule">${esc(path)}</span><span class="dbgWhere"> ${line}${method && " · " + esc(method)}</span>`;
    return `<tr data-point="${p.line}"><td><input type="checkbox" data-enable="${i}" aria-label="Включена"${p.enabled ? " checked" : ""}></td>
      <td><div class="dbgPlace"><i class="dbgDot ${p.condition ? "blue" : ""} ${p.lost ? "dbgOff" : ""}"${p.lost ? ' title="Этого кода в модуле сейчас нет"' : ""}></i>${known
        ? `<button class="dbgLink" data-go="${i}" title="${esc(title)}">${text}</button>`
        : `<span class="dbgLink dbgMissing" title="${esc(title)}">${text}</span>`}</div></td>
      <td><input data-condition="${i}" aria-label="Условие срабатывания" value="${esc(p.condition.replace(/\r?\n/g, " "))}" placeholder="Без условия"></td>
      <td><button data-remove="${i}" title="Удалить" aria-label="Удалить">×</button></td></tr>`;
  }

  return { row };
};
