// Saving of tabs: the command, the automatic save of modules and the save of drafts before an update.
// The tabs and the editor belong to ide.js.
function borrowWarningText({formWarning, listWarning, languageWarning}) {
  return [formWarning, listWarning, languageWarning?.message].filter(Boolean).join(" ");
}

function tabWarningText(t) {
  const owner = ownerTab(t);
  const skipped = owner.skippedWarning;
  const borrowed = t.borrowWarning || (skipped && owner.borrowWarning);
  return [skipped, borrowed && borrowWarningText(borrowed)].filter(Boolean).join(". ");
}

/** A build started by saving must not replace the list of skipped references. */
const showsSkipped = () => !!active && !!ownerTab(active).skippedWarning;

function borrowStatus(t, {formWarning, listWarning, languageWarning}, message, error = false) {
  const warning = borrowWarningText({formWarning, listWarning, languageWarning});
  if (t) {
    if (warning) t.borrowWarning = {formWarning, listWarning, languageWarning};
    else delete t.borrowWarning;
  }
  if (warning) message = message ? message + ". " + warning : tr("Форма сохранена. {message}", { message: warning });
  if (!message) return false;
  if (t && (warning || error) && ownerTab(t) !== ownerTab(active)) {
    window.eventLog?.report("warning", message);
    return false;
  }
  status(message, error || !!warning);
  return true;
}

function rememberPanelFocus(t, field, {keepName = false} = {}) {
  if (!field.matches("input,textarea,select,[contenteditable]")) return;
  const doc = field.ownerDocument, ref = t.ref;
  const {selectionStart, selectionEnd, selectionDirection} = field;
  const name = keepName && field.commitName && !field.readOnly ? field.value : null;
  // При первой записи свойства вместо временного адреса появляется путь к узлу XML.
  const panel = field.closest("#inspector, #structure");
  const key = field.closest("[data-key]")?.dataset.key;
  const selector = key && `[data-key="${CSS.escape(key)}"] ${field.localName}`;
  const index = selector && [...panel.querySelectorAll(selector)].indexOf(field);
  return function restore() {
    if (active !== t || t.ref !== ref || !panel.isConnected || panel.ownerDocument !== doc ||
        doc.activeElement !== doc.body) return;
    const current = field.isConnected ? field :
      selector ? panel.querySelectorAll(selector)[index] : doc.getElementById(field.id);
    if (!current || current.disabled || current.type !== field.type || !panel.contains(current)) return;
    if (name !== null && current.commitName) current.value = name;
    current.focus({preventScroll: true});
    if (selectionStart != null) current.setSelectionRange(selectionStart, selectionEnd, selectionDirection);
  };
}

window.rememberPaletteFocus = function rememberPaletteFocus(t) {
  const palette = $("palette"), field = palette.ownerDocument.activeElement;
  if (palette.contains(field)) return rememberPanelFocus(t, field, {keepName: true});
};

window.saveFromPanel = function saveFromPanel(field) {
  const t = active;
  if (!t || t.saving || !$("gitDiff").hidden) return;
  const restore = rememberPanelFocus(t, field);
  if (!restore) return $("save").click();
  async function save() {
    if (active !== t) return;
    await saveActive();
    const dialog = $("wsDialog");
    if (dialog.open && $("formItemUses")) dialog.addEventListener("close", restore, {once: true});
    else restore();
  }
  if (field.commitName) return field.commitName(save);
  // Обработчики change должны передать значение до проверки черновика.
  field.blur();
  restore();
  return save();
};

async function saveActive() {
  const t = active;
  const targets = saveTargets(t);
  for (const tab of targets) {
    if (tab.quiet) await tab.saving;
    if (tab.previewing) {
      try { await tab.previewing; } catch { return; }
      if (active !== t) return;
    }
    if (tab.saving) return;
  }
  for (const tab of targets) {
    if (!tabs.includes(tab)) return;
    if (await saveTab(tab) || tab.dirty) return;
  }
}
/** Save one tab and return the reason of a failure. A quiet save leaves the editor alone and reports nothing. */
async function saveTab(t, quiet = false) {
  if (t.mode === "dcs" && !dcsEditor.flush(t)) return;
  if (!t.ready || !t.dirty || t.saving || t.support === 0) return;
  const conflict = !projects.forPath(t.path) ? tr("Проект отключён") : subsystemEditor.saveError(t) || linkedSaveError(t);
  if (conflict) {
    status(conflict, true);
    return conflict;
  }
  const body = { path: t.path, revision: t.revision };
  const renamed = t.structure?.formSteps?.some(step => step.renameItem);
  if (renamed && (t.moduleTab?.dirty || t.moduleTab?.saving || t.moduleTab?.loading)) {
    const reason = tr("Сначала сохраните модуль формы.");
    status(reason, true);
    return reason;
  }
  if (t.pictureDraft) body.picture = t.pictureDraft;
  if (t.doc?.pictureStamps) body.pictureStamps = t.doc.pictureStamps;
  if (t.scheduleDraft) body.schedule = {revision: t.doc.schedule.revision, value: t.scheduleDraft};
  if (t.subsystemMemberships)
    body.subsystemMemberships = [...t.subsystemMemberships.values()].map(({name, revision, include}) =>
      ({name, revision, include}));
  if (t.model) body.text = t.model.getValue();
  else Object.assign(body, { changes: t.changes, orders: t.orders, structure: t.structure, removeFormItems: t.removed?.length ? t.removed : undefined });
  const version = t.model?.getAlternativeVersionId();
  const saving = Promise.withResolvers();
  t.saving = saving.promise;
  t.quiet = quiet;
  if (t.dcsFrame) t.dcsFrame.inert = true;
  refreshActions();
  if (t === active && dataEditors[t.mode]) $(t.mode).inert = true;
  if (t === active && t.mode === "sheet") sheetEditor.sync(t);
  if (t === active && t.mode === "predefined") predefinedEditor.sync(t);
  if (t === active && t.model && !quiet) editor.updateOptions({ readOnly: true, domReadOnly: true });
  if (!quiet) status(tr("Сохранение…"));
  try {
    const data = await metadataTools.post("save", body);
    window.objectCheck?.changed(new Set([t.path]));
    usageSearch.changed(t.path);
    if (t.mode === "object") {
      t.n.stamp = data.stamp;
      subsystemEditor.saved(t);
    }
    if (t.model) {
      t.revision = data.revision;
      // An automatic save does not lock the editor: the text may have changed since it was sent.
      t.saved = version;
      if (t.mode === "bsl") {
        const createdRoot = t.n.rootModule && t.n.exists === false;
        if (t.n.exists === false) t.n.exists = true;
        t.savedText = body.text;
        window.bslDiagnostics?.saved(t.path);
        if (createdRoot) {
          const project = projects.forPath(t.path);
          if (project?.cfg) {
            await window.refreshBorrowedMetadata(project, [project.cfg.path])
              .catch(error => console.warn("Could not refresh the project after creating a module", error));
            t.n = project.byPath.get(t.path) || t.n;
          }
        }
      }
      delete t.mcpNotice;
      delete t.replacedDraft;
      moduleSearch.changed(t.path);
      debugTools.saved(t, body.text, version);
    } else {
      const moved = Object.keys(t.orders).length > 0;
      // The rows of the members are rebuilt with the answer: the row under the keyboard is kept.
      const focusedMember = t.mode === "object" && t === active ? memberClipboard.memberFocus(t) : null;
      if (dataEditors[t.mode]) {
        dataEditors[t.mode].prepare(t,data);
        if (t.mode === "xdto") await xdtoEditor.saved(t);
        paint();
      } else if (t.mode === "dcs") {
        dcsEditor.prepare(t, data);
      } else if (t.mode === "sheet") {
        if (active === t) sheetEditor.remember(t);
        sheetEditor.prepare(t,data);
      } else window.prepareDocument(t, data, true);
      if (t.mode === "object" && t.n.kind !== "Configuration") {
        const refreshed = data.children;
        delete data.children;
        refreshChildren(t, refreshed);
        const related = tabs.find(s => dataEditors[s.mode] && s.n.parent === t.n);
        if (related?.mode === "xdto" && related.dirty) xdtoEditor.cardSaved(related, body.revision, data.revision);
        if (related && !related.dirty && !related.loading && !related.saving) {
          related.ready = false;
          if (active === related) await activate(related);
        }
        paint();
      }
      const project = projects.forPath(t.path);
      if (t.n === project?.cfg) window.refreshProjectTitle(project, data);
      if (t === active) {
        refreshDocumentAccess(t);
        if (moved) reveal();
        memberClipboard.focusMember(t, focusedMember);
      }
      mark(t);
      if (renamed && t.moduleTab?.ready) await formBindings.syncModule(t);
      await refreshSourceTabs(t.path);
      if (data.paths) await window.refreshBorrowedMetadata(project, data.paths.filter(path => path !== t.path));
      if (body.schedule) await refreshSourceTabs(t.path.slice(0, -4) + "/Ext/Schedule.xml");
      if (data.subsystemsChanged?.length) {
        await Promise.all([
          window.refreshSubsystems(project.cfg.path, true),
          window.refreshSubsystemCards(data.subsystemsChanged),
        ]);
      }
    }
    delete t.autosaveError;
    mark(t);
    if (data.build) projects.progress(data.build);
    // Окно здесь остановило бы обновление базы и запуск отладки, которые идут сразу после сохранения.
    const skipped = data.skippedReferences?.length
      ? tr("Форма сохранена. Проверьте пропущенные замены в модуле · {value}", { value: (data.skippedReferences.join(", ")) + "" }) : "";
    if (skipped) t.skippedWarning = skipped;
    else delete t.skippedWarning;
    if (!borrowStatus(t, data, skipped, !!skipped) && !quiet && !data.build)
      status(tr("Сохранено · {title}{value}", { title: tabCaption(t), value: (moduleEvents.serviceSaveNote(t)) + "" }));
  } catch (e) {
    if (!quiet) status(e.message, true);
    return e.message;
  } finally {
    t.saving = t.quiet = false;
    saving.resolve();
    if (t.dcsFrame) t.dcsFrame.inert = false;
    if (t === active && dataEditors[t.mode]) $(t.mode).inert = false;
    if (t === active && t.mode === "sheet") sheetEditor.sync(t);
    if (t === active && t.mode === "predefined") predefinedEditor.sync(t);
    if (t === active && t.model) updateEditorAccess(t);
    refreshActions();
  }
}
$("save").onclick = saveActive;

// Changed modules are saved every few seconds when the setting asks for it. At 0 nothing is scheduled.
let autosaveSeconds = 0, autosaveTimer;
function setAutosave(seconds) {
  if (seconds === autosaveSeconds) return;
  autosaveSeconds = seconds;
  clearInterval(autosaveTimer);
  for (const t of tabs) delete t.autosaveError;
  if (seconds) autosaveTimer = setInterval(autosave, seconds * 1000);
}
async function autosave() {
  const failures = [];
  for (const t of tabs.filter(t => t.mode === "bsl" && t.dirty)) {
    // A window may be about this module, the platform may be reading the files, another save may be running.
    if (document.querySelector("dialog[open]") || projects.busy() || tabs.some(other => other.saving)) break;
    if (!tabs.includes(t)) continue;
    // A text that has failed is not sent again until it changes, and its reason is not repeated.
    const version = t.model.getAlternativeVersionId(), known = t.autosaveError;
    if (known?.version === version) continue;
    const reason = await saveTab(t, true);
    if (!reason) continue;
    t.autosaveError = { version, reason };
    if (reason !== known?.reason) failures.push(draftName(t) + ": " + reason);
  }
  if (failures.length) status(tr("Не удалось сохранить автоматически. {value}", { value: (failures.join(" ")) + "" }), true);
}

/** The module of a form shares the tab of the form, so its own title does not name the owner. */
const draftName = t => t.formTab ? tr("Модуль · {title}", { title: (t.formTab.title) + "" }) : tabCaption(t);
/** The documents of these projects with unsaved changes. */
const unsavedTabs = ids => tabs.filter(t => (t.dirty || t.saving) && ids.includes(t.n.workspaceId));
// Only a window knows its drafts. The windows of one workspace have the same address and ask each other.
const draftChannel = new BroadcastChannel("better-tools-drafts");
const draftPaths = () => tabs.filter(t => t.dirty || t.saving).map(t => t.path);
draftChannel.onmessage = ({ data }) => data.ask && draftChannel.postMessage({ answer: data.ask, paths: draftPaths() });
async function allDrafts() {
  const ask = crypto.randomUUID(), paths = draftPaths();
  const listen = ({ data }) => data.answer === ask && paths.push(...data.paths);
  draftChannel.addEventListener("message", listen);
  draftChannel.postMessage({ ask });
  await new Promise(resolve => setTimeout(resolve, 300));
  draftChannel.removeEventListener("message", listen);
  return paths;
}
/** Their list for a window, with the project when several projects are updated. */
function unsavedList(list, ids) {
  if (!list.length) return "";
  const project = t => ids.length > 1 ? " <small>" + esc(projects.forPath(t.path).project.label) + "</small>" : "";
  return `<p>${esc(tr("Не сохранены изменения:"))}</p><ul class="wsUnsaved">` +
    list.map(t => "<li>" + esc(draftName(t)) + project(t) + "</li>").join("") + "</ul>";
}
/** Save the listed documents one after another before an update. The first failure stops. */
async function saveTabs(list) {
  const left = [...list];
  while (left.length) {
    // A role goes after its rights and a package after its card: the order that the save command accepts.
    const [t] = left.splice(Math.max(0, left.findIndex(t => !linkedSaveError(t))), 1);
    await t.saving;
    await t.previewing;
    const reason = await saveTab(t);
    if (t.dirty) throw Error(tr("База не обновлялась, не удалось сохранить {value}. {reason}",
      { value: (draftName(t)) + "", reason: (reason || tr("Проверьте эту вкладку.")) + "" }));
  }
}

/** A late answer must never take over another question or the settings form. */
let unfinishedRequest = 0;
async function offerUnfinished() {
  const request = ++unfinishedRequest, dialog = $("wsDialog");
  const next = () => dialog.addEventListener("close", () => {
    if (request === unfinishedRequest) void offerUnfinished().catch((error) => status(error.message, true));
  }, { once: true });
  const { writes: [row] } = await projects.post({ op: "unfinishedWrites" });
  if (!row || request !== unfinishedRequest) return;
  if (dialog.open) return next();
  const known = row.total > 0;
  let keep = !known;
  const finish = async () => {
    const leave = keep;
    if (!row.retry) {
      await projects.post({ op: "finishWrite", project: row.project, token: row.token, keep: leave });
      if (!leave) $("reload").click();
      status(leave ? tr("Файлы проекта оставлены как есть.") : tr("Прежние файлы возвращены."));
    }
    next();
  };
  const text = known ? tr("Записано файлов {done} из {total}. Вернуть прежние файлы?", { done: (row.done) + "", total: (row.total) + "" })
    : row.retry ? tr("Не удалось прочитать или переименовать файл. Закройте программы, которые могут его использовать, и повторите проверку.")
      : tr("Нельзя безопасно вернуть все файлы. Проверьте проект и копии.");
  projects.modal(tr("Проверка записи файлов"), "<p>" + esc(tr("Проект \"{label}\"{value}. {text}",
    { label: (row.label) + "", value: (row.title ? tr(", операция \"{title}\"", { title: (row.title) + "" }) : "") + "", text: (text) + "" })) +
    `</p><p>${esc(tr("Копии прежних файлов:"))} ` + esc(row.folder) + "</p>" +
    (known ? `<button type="button" id="wsKeep">${esc(tr("Оставить как есть"))}</button>` : ""),
    known ? tr("Вернуть прежние файлы") : row.retry ? tr("Повторить") : tr("Больше не показывать"), finish);
  if (known) $("wsKeep").onclick = () => {
    keep = true;
    $("wsApply").click();
    keep = false;
  };
}
