// Specialized documents share the editor's tab, save and keyboard lifecycle.
window.dataEditors = { rights: roleEditor, predefined: predefinedEditor, exchange: exchangeEditor, xdto: xdtoEditor };
window.visualFiles = ["sheet", "dcs", ...Object.keys(window.dataEditors)];
window.documentKinds = ["bsl", "xml", ...templateModes, ...visualFiles];

window.relatedDocuments = function relatedDocuments(t, query) {
  if (t.mode !== "object" || t.objectPage === "Команды") return { html: "" };
  const links = (t.n.children || []).flatMap(c => {
    if (documentKinds.includes(c.kind)) return [c];
    return c.kind === "group" ? c.children.filter(f => !f.owner && f.path) : [];
  });
  const rows = links.map((c, i) => {
    const kind = templateModes.includes(c.kind) ? c.path.split(".").pop().toUpperCase()
      : kindNames[c.kind] || c.kind.toUpperCase();
    if (query && !normalized(c.label + " " + kind).includes(query)) return "";
    return `<button class="part linkPart" data-link="${i}">${nodeIcon(c)}<span>${esc(projects.metadataLabel(c))}</span>` +
      `<small>${esc(tr(kind))}</small>${icon("arrow-up-right")}</button>`;
  }).join("");
  const open = !t.collapsed.has("related") || query;
  return {
    html: rows && `<details ${open ? "open" : ""} data-group="related">` +
      `<summary>${esc(tr("Модули и связанные файлы"))}</summary>${rows}</details>`,
    open(index) {
      return showInTree(links[index], true);
    },
  };
};

window.linkedSaveError = function linkedSaveError(t) {
  const busy = tab => tab.dirty || tab.saving;
  const related = mode => tabs.some(tab => tab.mode === mode && tab.n.parent === t.n && busy(tab));
  if (t.n.kind === "Role" && related("rights")) return tr("Сначала сохраните изменения прав роли");
  if (t.n.kind === "ExchangePlan" && related("exchange")) return tr("Сначала сохраните состав плана обмена");
  if (t.n.kind === "XDTOPackage" && tabs.some(tab => tab.mode === "xdto" && tab.n.parent === t.n && tab.saving))
    return tr("Дождитесь окончания сохранения пакета XDTO");
  if (t.structure?.formSteps?.some(step => step.borrowMain) && tabs.some(tab =>
    ["object", "xml"].includes(tab.mode) && tab.n.workspaceId === t.n.workspaceId && busy(tab)))
    return tr("Сначала сохраните изменения объекта и расширения.");
  if (t.mode === "xdto" && tabs.some(tab => tab.n === t.n.parent && busy(tab)))
    return tr("Сохраните или отмените изменения описания перед изменением пакета XDTO");
};

window.visualShortcut = function visualShortcut(t, event) {
  if (t?.model) return;
  const search = { rights:"roleSearch", predefined:"preSearch", exchange:"exchangeSearch", xdto:"xdtoSearch", sheet:"sheetSearch" };
  const input = $(search[t?.mode] || "subsystemSearch");
  if (event.code === "KeyF" && input) return () => { input.focus(); input.select(); };
  if (!["KeyZ","KeyY"].includes(event.code)) return;
  // Ввод в ячейке, поиск и поля вне редактора хранят свою историю. Панели свойств и структуры можно отсоединить.
  const field = event.target.closest?.("input:not([type=checkbox], [type=radio]), textarea, [contenteditable]");
  if (field && (field.matches("input[type=search], #filter, .mxInput") || !field.closest("#work, #inspector, #structure"))) return;
  const undoable = t?.mode === "rights" ? !event.target.matches("textarea") :
    t?.doc || t?.mode === "dcs" || (search[t?.mode] && event.target !== input);
  if (undoable)
    return () => window.historyStep(event.shiftKey || event.code === "KeyY");
};

window.refreshSourceTabs = async function refreshSourceTabs(path) {
  for (const source of tabs.filter(tab => tab.mode === "xml" && tab.path === path)) {
    if (source.loading) await source.loading.catch(() => {});
    if (source.model && !source.model.isDisposed()) {
      const xml = await api("text", path);
      if (tabs.includes(source)) source.model.setValue(xml);
    }
  }
};
