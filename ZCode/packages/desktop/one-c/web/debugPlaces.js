// The place of a breakpoint in one line: the path in the metadata tree, the line and the method.
window.createDebugPlaces = (tracker) => {
  const types = {
    ObjectModule: tr("Модуль объекта"),
    ManagerModule: tr("Модуль менеджера"),
    RecordSetModule: tr("Модуль набора записей"),
    ValueManagerModule: tr("Модуль менеджера значения"),
    CommandModule: tr("Модуль команды"),
    "Form/Module": tr("Модуль формы"),
    SessionModule: tr("Модуль сеанса"),
    ManagedApplicationModule: tr("Модуль управляемого приложения"),
    OrdinaryApplicationModule: tr("Модуль обычного приложения"),
    ExternalConnectionModule: tr("Модуль внешнего соединения"),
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
      const object = walkTree(node.children, (n) => n.top && n.path?.startsWith(prefix + parts[0] + "/"));
      names.unshift(object?.parent.label || parts[0]);
    }
    // A common module or a service has only one module. Its type adds nothing.
    return [...names, types[slot]].filter(Boolean).join(" → ");
  }

  function row(p, i) {
    const known = tracker.available(p), path = place(p.path), line = tr("[строка {line}]", { line: `${p.line}` });
    const method = !known ? tr("Исходник недоступен") : p.lost ? "" : tracker.method(p) || tr("Код модуля");
    const project = projects.nodes.length > 1 && projects.forPath(p.path)?.project.label;
    const title = [project, path + " " + line, method].filter(Boolean).join(" · ");
    const text = `<span class="dbgModule">${esc(path)}</span><span class="dbgWhere"> ${line}${method && " · " + esc(method)}</span>`;
    return `<tr data-point="${p.line}"><td><input type="checkbox" data-enable="${i}" aria-label="${esc(tr("Включена"))}"${p.enabled ? " checked" : ""}></td>
      <td><div class="dbgPlace"><i class="dbgDot ${p.condition ? "blue" : ""} ${p.lost ? "dbgOff" : ""}"${p.lost ? ` title="${esc(tr("Этого кода в модуле сейчас нет"))}"` : ""}></i>${known
        ? `<button class="dbgLink" data-go="${i}" title="${esc(title)}">${text}</button>`
        : `<span class="dbgLink dbgMissing" title="${esc(title)}">${text}</span>`}</div></td>
      <td><input data-condition="${i}" aria-label="${esc(tr("Условие срабатывания"))}" value="${esc(p.condition.replace(/\r?\n/g, " "))}" placeholder="${esc(tr("Без условия"))}"></td>
      <td><button data-remove="${i}" title="${esc(tr("Удалить", {}, "remove"))}" aria-label="${esc(tr("Удалить", {}, "remove"))}">×</button></td></tr>`;
  }

  return { row, place };
};
