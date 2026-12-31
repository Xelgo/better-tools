// The module draft is the only edit target. Load linked metadata only on request.
window.documentWizard = (() => {
  const commands = new Map();
  const prop = (node, key) => node.props.find(p => p.key === key);
  const fields = (doc, owner = doc.nodes[0], kinds = ["Attribute"]) =>
    doc.nodes.filter(n => n.parent === owner.id && kinds.includes(n.kind));

  function compatible(from, to) {
    if (from.type !== to.type || from.reference !== to.reference) return false;
    if (from.type === "decimal")
      return to.fraction >= from.fraction && to.digits - to.fraction >= from.digits - from.fraction &&
        (to.sign === "Any" || from.sign === to.sign);
    if (from.type === "string")
      return to.allowedLength === from.allowedLength && (!to.length || from.length && from.length <= to.length);
    return from.fractions === to.fractions;
  }

  function picker(host, label, options, initial = 0) {
    const row = document.createElement("label");
    row.className = "wsField";
    const caption = document.createElement("span");
    caption.textContent = label;
    const select = document.createElement("select");
    select.setAttribute("aria-label", label);
    for (const text of options) select.add(new Option(text, text));
    select.selectedIndex = initial;
    row.append(caption, select);
    host.append(row);
    return select;
  }

  function mapping(host, targets, sources, required = () => false) {
    const rows = targets.map(field => {
      const type = prop(field, "Type");
      const choices = sources.filter(({ node }) => {
        const types = prop(node, "Type")?.types;
        return types?.length && types.every(a => type?.types?.some(b => compatible(a, b)));
      });
      const sameName = ({ node }) => node.name.toLowerCase() === field.name.toLowerCase();
      const names = choices.map(item => item.label);
      const skip = choices.length ? tr("Не заполнять") : tr("Нет совместимых полей");
      const select = picker(host, field.name, [skip, ...names], choices.findIndex(sameName) + 1);
      select.title = type?.value || "";
      select.disabled = !names.length;
      if (sources.some(sameName) && !choices.some(sameName)) {
        const hint = document.createElement("small");
        hint.textContent = tr("Поле «{name}» имеет несовместимый тип.", { name: field.name });
        host.append(hint);
      }
      return {field, select, choices};
    });
    return () => rows.flatMap(({field, select, choices}) => {
      const choice = choices[select.selectedIndex - 1];
      if (!choice && required(field))
        throw Error(tr("Выберите совместимый источник для поля «{name}».", { name: field.name }));
      return choice ? [{ name: field.name, source: choice }] : [];
    });
  }

  function handler(tab, name) {
    const event = tab.moduleEvents?.find(e => e.name === name);
    if (!event) throw Error(tr("Обработчик недоступен для этого модуля."));
    const { model } = tab;
    const matches = bslOutline(model).routines.filter(r =>
      [event.name, event.alias].some(alias => r.name.toLowerCase() === alias.toLowerCase()));
    const args = event.args.split(", ");
    const routine = matches[0];
    if (!routine) return { event, args, current: "" };
    const lines = model.getLinesContent().slice(routine.line - 1, routine.end);
    const params = [...routine.variables.values()].filter(v => v.kind === "Параметр").map(v => v.name);
    if (matches.length !== 1 || params.length !== args.length || routine.end > model.getLineCount() ||
        !/^\s*(?:Процедура|Procedure)\s/iu.test(lines[0]) ||
        !/^\s*(?:КонецПроцедуры|EndProcedure)(?=[\s;/]|$)/iu.test(lines.at(-1)))
      throw Error(tr("Проверьте сигнатуру и границы процедуры «{name}».", { name }));
    return { event, args: params, current: lines.join("\n"), end: routine.end };
  }

  function insert(tab, target, code) {
    const { model } = tab;
    let line;
    if (target.end) {
      line = target.end;
      const range = new monaco.Range(line, 1, line, 1);
      editor.pushUndoStop();
      if (!editor.executeEdits("documentWizard", [{ range, text: code + "\n", forceMoveMarkers: true }]))
        throw Error(tr("Не удалось вставить обработчик"));
      editor.pushUndoStop();
    } else {
      line = moduleEvents.insertMethod(editor, model, code.split("\n"));
    }
    updateMethods(tab);
    window.jumpLine(line, 1);
  }

  function checkNames(doc) {
    for (const node of doc.nodes) {
      if (["Document", "AccumulationRegister", "Attribute", "Dimension", "Resource", "TabularSection"].includes(node.kind) &&
          !/^[\p{L}_][\p{L}\d_]*$/u.test(node.name)) throw Error(tr("Проверьте имя поля или объекта «{name}».", {name:node.name}));
    }
  }

  async function open(t, link, command) {
    const node = t.n.children.find(n => n.kind === "bsl" && n.path.endsWith("/ObjectModule.bsl"));
    if (!node) throw Error(tr("Для этого объекта модуль отсутствует"));
    const tab = getDraft(node, "bsl");
    if (!tab) return;
    const doc = t.doc;
    const [linked] = await Promise.all([api("document", link.target), ensureLoaded(tab)]);
    if (active !== t || t.doc !== doc || !tabs.includes(tab)) return;
    if (linked.nodes[0].kind !== command.kind || linked.nodes[0].name !== link.name.split(".")[1])
      throw Error(tr("Указанный в связи объект не найден."));
    const model = tab.model, version = model.getVersionId();
    const changed = () => t.doc !== doc || t.saving || t.previewing || !t.support ||
      !tabs.includes(tab) || !tab.support || tab.saving || tab.model !== model || model.getVersionId() !== version ||
      tabs.some(o => o.path === link.target && o.dirty);
    const stale = tr("Модуль или метаданные изменились либо недоступны для записи. Сохраните изменения и откройте конструктор заново.");
    if (changed()) throw Error(stale);
    checkNames(doc);
    checkNames(linked);
    const target = handler(tab, command.event);
    const names = new Set((tab.model.getValue().match(/[\p{L}_][\p{L}\d_]*/gu) || []).map(s => s.toLowerCase()));
    for (const n of doc.nodes) names.add(n.name.toLowerCase());
    const local = base => {
      let name = base;
      for (let i = 2; names.has(name.toLowerCase()); i++) name = base + i;
      names.add(name.toLowerCase());
      return name;
    };
    const form = document.createElement("div");
    const { generate, duplicate } = command.build({ doc, linked, target, form, local });
    const warning = tr("Код для этого объекта уже есть в процедуре. Сравните фрагменты вручную, повторная вставка отключена.");
    const preview = document.createElement("pre");
    function refresh() {
      try {
        const lines = generate().map(line => "\t" + line);
        if (!target.end) {
          lines.unshift("Процедура " + command.event + "(" + target.event.args + ")");
          lines.push("КонецПроцедуры");
        }
        preview.textContent = lines.join("\n");
        $("wsError").textContent = duplicate ? warning : "";
        $("wsApply").disabled = duplicate;
      } catch (e) {
        preview.textContent = "";
        $("wsError").textContent = e.message;
        $("wsApply").disabled = true;
      }
    }
    projects.modal(command.title + " · " + linked.nodes[0].name, '<div id="documentWizard"></div>',
      tr("Добавить код в модуль"), async () => {
        if (duplicate || !preview.textContent) return false;
        const latest = await api("document", link.target);
        if (active !== t || !form.isConnected || !$("wsDialog").open || changed() || latest.revision !== linked.revision)
          throw Error(stale);
        await activate(tab);
        if (active !== tab || !$("wsDialog").open || !form.isConnected || editor.getModel() !== tab.model || changed() ||
            editor.getOption(monaco.editor.EditorOption.readOnly)) throw Error(stale);
        insert(tab, target, preview.textContent);
      });
    const host = $("documentWizard");
    host.append(form);
    if (target.end) {
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = tr("Текущая процедура «{name}»", {name:command.event});
      const before = document.createElement("pre");
      before.textContent = target.current;
      details.append(summary, before);
      details.open = duplicate;
      host.append(details);
    }
    objectNote(host, target.end ? tr("Вставка перед концом процедуры") : tr("Новая процедура"));
    host.append(preview);
    form.onchange = refresh;
    refresh();
  }

  function render(t, group, links) {
    const command = commands.get(links?.key);
    if (!command || !t.support) return;
    const options = links.items?.filter(item => item.target && item.name.startsWith(command.kind + "."));
    const box = document.createElement("div");
    box.className = "documentWizardLauncher";
    const select = document.createElement("select");
    select.setAttribute("aria-label", command.label);
    for (const link of options || []) select.add(new Option(link.name.split(".")[1]));
    const button = document.createElement("button");
    button.textContent = command.title + "…";
    if (!options?.length) {
      button.disabled = true;
      button.title = command.hint;
    } else box.append(select);
    button.onclick = () => open(t, options[select.selectedIndex], command).catch(e => status(e.message, true));
    box.append(button);
    group.append(box);
  }
  return { commands, render, prop, fields, picker, mapping };
})();
