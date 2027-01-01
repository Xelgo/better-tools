// Only the selected root variant crosses the file boundary. Schema edits use the normal draft and undo stack.
window.dcsVariants = (() => {
  const ns = "http://v8.1c.ru/8.1/data-composition-system/";
  const settings = ns + "settings";
  const xsi = "http://www.w3.org/2001/XMLSchema-instance";
  const xmlns = "http://www.w3.org/2000/xmlns/";
  const invalid = () => Error(tr("Ожидался файл XML с одним вариантом настроек СКД."));
  const serialize = node => new XMLSerializer().serializeToString(node);
  const key = name => name.trim().normalize("NFC").toLowerCase();

  function read(text) {
    if (text.includes("<!DOCTYPE") || text.includes("\0")) throw invalid();
    const doc = new DOMParser().parseFromString(text, "application/xml");
    const root = doc.documentElement;
    if (doc.querySelector("parsererror") || root.localName !== "settingsVariant" ||
        root.namespaceURI !== ns + "schema") throw invalid();
    // Reject a whole schema or a second variant even if wrapped in a valid settingsVariant.
    const children = [...root.children];
    const fields = children.map(child => child.localName).join(",");
    if (!["name,settings", "name,presentation,settings"].includes(fields) ||
        children.some(child => child.namespaceURI !== settings) ||
        root.getElementsByTagNameNS("*", "settingsVariant").length ||
        root.getElementsByTagNameNS("*", "DataCompositionSchema").length ||
        root.getElementsByTagNameNS("*", "dataSet").length ||
        root.getElementsByTagNameNS("*", "query").length) throw invalid();
    const name = children[0];
    if (name.children.length || !name.textContent.trim()) throw invalid();
    return { root, name };
  }

  function download(model, id) {
    const variant = model.variants.find(item => item.id === id);
    if (!variant) throw Error(tr("Выберите вариант отчёта."));
    const original = model.source.owners[id].el;
    const node = original.cloneNode(true);
    // QName values such as xsi:type="dcscor:Field" also require the declarations of the schema.
    for (const attr of original.parentElement.attributes)
      if (attr.namespaceURI === xmlns && !node.hasAttribute(attr.name))
        node.setAttributeNS(xmlns, attr.name, attr.value);
    const xml = serialize(node);
    read(xml);
    const link = document.createElement("a");
    const file = new Blob(['<?xml version="1.0" encoding="UTF-8"?>\n', xml], {type: "application/xml"});
    link.href = URL.createObjectURL(file);
    link.download = variant.name.replace(/[\\/:*?"<>|\p{Cc}]/gu, "_") + ".xml";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  function checkFields(core, model, root) {
    const known = new Set();
    function collect(fields) {
      for (const field of fields) {
        known.add(key(field.path));
        collect(field.children);
      }
    }
    collect(core.availableFields(model));
    for (const field of root.getElementsByTagNameNS(settings, "dataPath"))
      if (field.parentElement.localName === "item") known.add(key(field.textContent));
    const missing = new Set();
    let longest = 0;
    for (const field of known) longest = Math.max(longest, field.length);
    for (const el of root.getElementsByTagName("*")) {
      if (el.children.length) continue;
      const type = el.getAttributeNS(xsi, "type")?.split(":").at(-1);
      const path = el.textContent.trim();
      if (!path || !(el.localName === "field" && el.namespaceURI === settings || type === "Field")) continue;
      const name = key(path);
      if (known.has(name) || /^(параметрыданных|dataparameters|системныеполя|systemfields)\./u.test(name)) continue;
      let dot = name.lastIndexOf(".", longest);
      while (dot > 0 && !known.has(name.slice(0, dot))) dot = name.lastIndexOf(".", dot - 1);
      if (dot <= 0) missing.add(path);
      if (missing.size === 20) break;
    }
    return !missing.size || ask(tr("В схеме не найдены поля варианта: {fields}. Загрузить вариант?", {
      fields: [...missing].join(", "),
    }), {title: tr("Загрузка варианта"), yes: tr("Загрузить")});
  }

  function change(model, root, existing) {
    const { owners, pos, eol } = model.source;
    const schema = Object.values(owners).find(entry => entry.kind === "schema").el;
    const node = existing ? owners[existing.id].el : schema.lastElementChild;
    const range = pos.rec(node || schema);
    if (!range || (existing && node.parentElement !== schema) || (!node && range.selfClosing)) throw invalid();
    const end = (node ? range.close : range.contentStart) + model.bom;
    const text = serialize(root).replace(/\r?\n/g, eol);
    return existing ? { start: range.start + model.bom, end, text } : { start: end, end, text: eol + "\t" + text };
  }

  async function importFile(file, core, before) {
    if (file.size > 16 * 1024 * 1024) throw Error(tr("Размер варианта превышает 16 МБ."));
    const { root, name } = read(new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer()));
    const model = core.parse(before).model;
    if (!await checkFields(core, model, root)) return;
    const original = name.textContent;
    const matches = model.variants.filter(item => key(item.name) === key(original));
    if (matches.length > 1) throw Error(tr("В схеме несколько вариантов с этим именем. Уточните имена перед загрузкой."));
    let existing = matches[0];
    if (existing) {
      const names = new Set(model.variants.map(item => key(item.name)));
      const base = original + "Копия";
      let copy = base;
      for (let i = 2; names.has(key(copy)); i++) copy = base + i;
      const answer = await ask(tr("Вариант «{name}» уже есть в схеме.", {name: original}), {
        title: tr("Загрузка варианта"), yes: tr("Загрузить"),
        choice: {label: tr("Действие"), options: [
          tr("Создать копию «{name}»", {name: copy}), tr("Заменить вариант «{name}»", {name: existing.name}),
        ]},
      });
      if (!answer) return;
      if (answer === "0") {
        name.textContent = copy;
        existing = null;
      }
    }
    const edit = change(model, root, existing);
    const after = before.slice(0, edit.start) + edit.text + before.slice(edit.end);
    const result = core.parse(after).model;
    const target = result?.variants.find(item => item.name === name.textContent);
    if (!target?.root || result.variants.length !== model.variants.length + (existing ? 0 : 1)) throw invalid();
    return { ...edit, id: target.id };
  }

  function install(t, source, apply) {
    const frame = t.dcsFrame;
    const doc = frame.contentDocument;
    const host = doc.getElementById("form-preview");
    const core = frame.contentWindow.DcsPreview;
    doc.getElementById("variantTools")?.remove();
    const tools = doc.createElement("div");
    tools.id = "variantTools";
    const style = doc.createElement("style");
    style.textContent = [
      "#variantTools{display:none}",
      "body:has(.dcs-variants):not(:has(.dcs-crumb)) #variantTools{display:flex;align-items:center;gap:6px;padding:0 6px;height:30px;background:#fcfaeb}",
      "body:has(.dcs-variants):not(:has(.dcs-crumb)) #form-preview{height:calc(100% - 30px)!important}",
    ].join("\n");
    tools.append(style);
    host.before(tools);
    const button = (text, run) => {
      const action = doc.createElement("button");
      action.type = "button";
      action.className = "dcs-button dcs-pick-button";
      action.textContent = text;
      action.onclick = run;
      tools.append(action);
    };
    button(tr("Сохранить вариант в файл…"), () => {
      try {
        const id = host.querySelector(".dcs-variant-list .dcs-current")?.dataset.id;
        download(core.parse(source(t)).model, id);
      } catch (error) {
        status(error.message, true);
      }
    });
    if (!t.support) return;
    const input = doc.createElement("input");
    input.type = "file";
    input.accept = ".xml";
    input.hidden = true;
    tools.append(input);
    button(tr("Загрузить вариант из файла…"), () => input.click());
    input.onchange = async () => {
      const file = input.files[0];
      input.value = "";
      if (!file) return;
      const before = source(t);
      try {
        const edit = await importFile(file, core, before);
        if (!edit) return;
        if (!tools.isConnected || t !== active || !t.support || t.saving || source(t) !== before)
          throw Error(tr("Схема изменилась. Повторите загрузку варианта."));
        apply(edit);
        core.highlight(host, edit.id);
      } catch (error) {
        status(error.message, true);
      }
    };
  }
  return { install };
})();
