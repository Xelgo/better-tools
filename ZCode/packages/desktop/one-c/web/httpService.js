window.httpServicePage = function httpServicePage(t, host, left, right) {
  const node = t.byId.get(t.ref);
  objectFields(t, left, kindNames[node.kind], "Name Synonym Comment", node);
  const settings = objectFields(t, right, tr("Настройки"), "RootURL Template HTTPMethod Handler ReuseSessions SessionMaxAge", node);
  if (!node.parent && settings) {
    const mod = t.n.children.find(c => c.kind === "bsl" && /\/Module\.bsl$/i.test(c.path));
    if (mod) objectLink(settings, tr("Модуль"), tr("Открыть"), () => choose(mod), mod);
  }
  const routes = objectGroup(host, tr("Маршруты"));
  routes.id = "httpRoutes";
  const heading = routes.querySelector("h3");
  function action(glyph, label, run, disabled, kind) {
    const button = document.createElement("button");
    button.innerHTML = icon(glyph) + (kind ? esc(label) : "");
    button.title = label;
    button.setAttribute("aria-label", label);
    if (kind) button.dataset.add = kind;
    button.disabled = disabled;
    button.onclick = run;
    heading.append(button);
  }
  const root = t.doc.nodes[0];
  const template = node.kind === "Method" ? t.byId.get(node.parent) : node;
  action("plus", tr("Шаблон URL"), () => metadataTools.add(t, "URLTemplate"), !root.support, "URLTemplate");
  action("plus", tr("Метод"), () => {
    if (template !== node) selectItem(t, template.id);
    metadataTools.add(t, "Method");
  }, template === root || !template.support, "Method");
  const siblings = ordered(t, t.doc.nodes.filter(n => n.parent === node.parent), "id");
  const index = siblings.indexOf(node);
  for (const step of [-1, 1]) {
    const up = step < 0;
    action(up ? "arrow-up" : "arrow-down", up ? tr("Переместить вверх") : tr("Переместить вниз"),
      () => moveAdjacent(step), !node.support || !siblings[index + step]?.support);
  }
  const list = document.createElement("div");
  list.className = "httpList";
  routes.append(list);
  const methods = new Map();
  const nodes = ordered(t, t.doc.nodes, "id");
  for (const n of nodes) {
    if (n.kind !== "Method") continue;
    if (!methods.has(n.parent)) methods.set(n.parent, []);
    methods.get(n.parent).push(n);
  }
  function row(n) {
    const button = document.createElement("button");
    button.dataset.ref = n.id;
    button.setAttribute("aria-pressed", String(n === node));
    button.className = n.kind;
    button.innerHTML = nodeIcon(n) + "<span>" + esc(n.name) + "</span><code></code><span></span>";
    button.onclick = () => selectItem(t, n.id);
    list.append(button);
  }
  row(root);
  for (const n of nodes) {
    if (n.kind !== "URLTemplate") continue;
    row(n);
    for (const method of methods.get(n.id) || []) row(method);
  }
  if (nodes.length === 1) objectNote(routes, tr("Добавьте шаблон URL, затем выберите его и добавьте метод."));
  updateHttpRoutes(t);
};

window.updateHttpRoutes = function updateHttpRoutes(t) {
  function value(node, key) {
    const prop = node.props.find(p => p.key === key);
    return prop ? valueOfProp(t, prop) : "";
  }
  const base = "/hs/" + value(t.doc.nodes[0], "RootURL").replace(/^\/+|\/+$/g, "");
  for (const row of document.querySelectorAll("#httpRoutes [data-ref]")) {
    const n = t.byId.get(row.dataset.ref);
    const method = n.kind === "Method";
    const verb = value(n, "HTTPMethod");
    row.querySelector("code").textContent = verb === "Any" ? tr("Любой") : verb;
    row.lastElementChild.textContent = method ? value(n, "Handler") || tr("Не задан обработчик")
      : n.parent ? base + "/" + value(n, "Template").replace(/^\/+/, "") : base;
    row.title = [n.name, verb, row.lastElementChild.textContent].filter(Boolean).join(" · ");
    row.classList.toggle("modified", n.props.some(p => p.id in t.changes));
  }
};
