// A form uses the DCS rule dialog and its regular filter page (the rule dialog alone
// only handles flat conditions). Only the individual sections go back to the form draft.
window.formAppearance = (() => {
  const prefix = "http://v8.1c.ru/8.1/data-composition-system/";
  const mxl = "http://v8.1c.ru/8.2/data/spreadsheet";
  const ns = ' xmlns:dcsset="' + prefix + 'settings" xmlns:dcscor="' + prefix + 'core"' +
    ' xmlns:v8="http://v8.1c.ru/8.1/data/core" xmlns:v8ui="http://v8.1c.ru/8.1/data/ui"' +
    ' xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"' +
    ' xmlns:lf="http://v8.1c.ru/8.2/managed-application/logform" xmlns:xr="http://v8.1c.ru/8.3/xcf/readable"';
  const children = (el, key) => Array.from(el?.children || []).filter(c => c.localName === key);
  const child = (el, key) => children(el, key)[0];
  const value = (el, key) => child(el, key)?.textContent || "";
  const parse = xml => new DOMParser().parseFromString("<root" + ns + ">" + xml + "</root>", "application/xml")
    .documentElement.firstElementChild;
  const labels = {
    ЦветТекста: tr("Цвет текста"), ЦветФона: tr("Цвет фона"), Шрифт: tr("Шрифт"),
    Текст: tr("Текст"), Формат: tr("Формат"), ГоризонтальноеПоложение: tr("Горизонтальное положение"),
    ОтметкаНезаполненного: tr("Отметка незаполненного"), ВыделятьОтрицательные: tr("Выделять отрицательные"),
    Видимость: tr("Видимость"), Доступность: tr("Доступность"), ТолькоПросмотр: tr("Только просмотр"),
    Отображать: tr("Отображать"), ЦветОтметки: tr("Цвет отметки"), ТипОтметки: tr("Тип отметки"),
    ВыводитьКартинку: tr("Выводить картинку"), РазмерКартинки: tr("Размер картинки"),
    РежимПодсветки: tr("Режим подсветки"), НаправлениеСортировки: tr("Направление сортировки"),
    Картинка: tr("Картинка"),
  };
  const comparisons = {
    Equal: tr("Равно"), NotEqual: tr("Не равно"), Less: tr("Меньше"), LessOrEqual: tr("Меньше или равно"),
    Greater: tr("Больше"), GreaterOrEqual: tr("Больше или равно"), InHierarchy: tr("В группе"),
    NotInHierarchy: tr("Не в группе"), Contains: tr("Содержит"), NotContains: tr("Не содержит"),
    BeginsWith: tr("Начинается с"), NotBeginsWith: tr("Не начинается с"), Like: tr("Соответствует шаблону"),
    NotLike: tr("Не соответствует шаблону"), Filled: tr("Заполнено"), NotFilled: tr("Не заполнено"),
    InList: tr("В списке"), NotInList: tr("Не в списке"), InListByHierarchy: tr("В группе из списка"),
    NotInListByHierarchy: tr("Не в группе из списка"),
  };
  function condition(left) {
    const item = left.parentElement, type = value(item, "comparisonType");
    return [left.textContent, Object.hasOwn(comparisons, type) ? comparisons[type] : type, value(item, "right")].join(" ").trim();
  }
  const label = key => Object.hasOwn(labels, key) ? labels[key] : key;
  const readonly = () => tr("Только для чтения");
  const partsText = keys => {
    const captions = { filter: tr("Отбор"), selection: tr("Оформляемые поля"), use: tr("Вкл."),
      presentation: tr("Представление"), appearance: tr("Оформление") };
    return keys.map(k => Object.hasOwn(captions, k) ? captions[k] : k).join(", ");
  };
  const empty = key => "<dcsset:" + key + "/>";
  const hint = () => tr("Форма изменилась. Откройте настройки заново.");
  const buttons = {
    add: tr("Добавить"), edit: tr("Изменить"), copy: tr("Скопировать"), remove: tr("Удалить"),
    up: tr("Вверх"), down: tr("Вниз"),
  };

  function open(t) {
    if (t.saving || t.previewing || active !== t || $("wsDialog").open) return;
    let doc = t.doc, index = 0, pending = false;
    const locked = () => !t.support || !t.byId.get("0")?.support;
    const rows = () => doc.appearanceRules;
    const own = i => rows()[i] && !rows()[i].inherited && !locked();
    const title = tr("Условное оформление");
    projects.modal(title, '<div id="appearance"></div>', "", () => false);
    const box = $("appearance");
    $("wsCancel").textContent = tr("Закрыть");

    function select(i, initial = false) {
      index = i;
      for (const [j, row] of box.querySelectorAll("tbody tr").entries())
        row.classList.toggle("selected", i === j);
      for (const b of box.querySelectorAll("[data-op]")) {
        const op = b.dataset.op;
        b.disabled = op === "add" ? locked() : !own(i) ||
          (op === "up" && !own(i - 1)) || (op === "down" && !own(i + 1));
      }
      const item = rows()[i];
      const details = box.querySelector("details");
      details.hidden = !item;
      if (initial) details.open = !!item && (!own(i) || !!item.locked.length);
      details.querySelector("pre").textContent = item?.xml || "";
    }
    async function change(op, parts, next) {
      if (pending || doc !== t.doc || active !== t || !box.isConnected || !$("wsDialog").open)
        throw Error(hint());
      pending = box.inert = true;
      try {
        await formElementsDraft.changeAppearance(t, { op, index, parts });
        doc = t.doc;
        if (box.isConnected && $("wsDialog").open) list(next);
      } finally {
        pending = box.inert = false;
      }
    }
    function report(e) {
      $("wsError").textContent = e.message;
    }
    function list(next) {
      $("wsTitle").textContent = title;
      $("wsError").textContent = "";
      box.innerHTML = '<div class="apTools"></div><div class="apList"><table><thead><tr></tr></thead>' +
        '<tbody></tbody></table></div><details><summary></summary><pre></pre></details>';
      box.querySelector("summary").textContent = tr("XML правила") + " · " + readonly();
      const bar = box.firstChild;
      for (const [op, text] of Object.entries(buttons)) {
        const b = document.createElement("button");
        b.type = "button";
        b.dataset.op = op;
        b.textContent = text;
        b.onclick = () => {
          if (op === "add" || op === "edit") edit(op);
          else change(op, undefined, index + ({ up: -1, down: 1, copy: 1 }[op] || 0)).catch(report);
        };
        bar.append(b);
      }
      for (const h of [tr("Вкл."), tr("Оформление"), tr("Отбор"), tr("Оформляемые поля"), tr("Представление")]) {
        const th = document.createElement("th");
        th.textContent = h;
        box.querySelector("thead tr").append(th);
      }
      if (!rows().length) {
        const msg = document.createElement("p");
        msg.textContent = locked() ? readonly() : tr("Правил пока нет. Нажмите \"Добавить\".");
        box.querySelector(".apList").append(msg);
      }
      for (const [i, item] of rows().entries()) {
        const el = parse(item.xml);
        const row = box.querySelector("tbody").insertRow();
        const check = document.createElement("input");
        check.type = "checkbox";
        check.setAttribute("aria-label", tr("Включить правило"));
        check.checked = value(el, "use") !== "false";
        check.disabled = !own(i) || item.locked.includes("use");
        check.onchange = () => {
          select(i);
          change("edit", { use: check.checked ? "" : "<dcsset:use>false</dcsset:use>" }, i)
            .catch(e => { check.checked = !check.checked; report(e); });
        };
        row.insertCell().append(check);
        const style = children(child(el, "appearance"), "item").map(p => label(value(p, "parameter")));
        const fields = children(child(el, "selection"), "item").map(p => value(p, "field"));
        const conditions = Array.from(el?.getElementsByTagNameNS("*", "left") || [], condition);
        const caption = child(el, "presentation");
        for (const text of [style.join(", "), conditions.join(", "), fields.join(", ") || tr("Все поля"),
          value(child(caption, "item"), "content") || caption?.textContent || ""]) row.insertCell().textContent = text;
        if (!own(i) || item.locked.length) {
          const note = document.createElement("small");
          note.textContent = item.inherited ? tr("Основная форма · только для чтения") :
            item.locked.length ? tr("Только для чтения · {parts}", { parts: partsText(item.locked) }) : readonly();
          row.cells[1].append(note);
        }
        row.onclick = () => select(i);
        row.ondblclick = e => { if (own(i) && e.target !== check) edit("edit"); };
      }
      select(Math.max(0, Math.min(next, rows().length - 1)), true);
    }
    function edit(op) {
      const current = op === "edit" ? rows()[index] : null;
      $("wsTitle").textContent = current ? tr("Изменить правило") : tr("Новое правило");
      $("wsError").textContent = "";
      const frame = document.createElement("iframe");
      frame.title = title;
      const back = document.createElement("button"), apply = document.createElement("button");
      back.type = apply.type = "button";
      back.textContent = tr("Назад");
      back.onclick = () => list(index);
      apply.className = "primary";
      apply.textContent = tr("Применить");
      apply.disabled = true;
      frame.onload = () => {
        if (!frame.isConnected) return;
        try {
          const read = editor(t, frame, current);
          apply.disabled = false;
          apply.onclick = async () => {
            try {
              const parts = read();
              if (Object.keys(parts).length) await change(op, parts, current ? index : rows().length);
              else list(index);
            } catch (e) { report(e); }
          };
        } catch (e) { report(e); }
      };
      frame.srcdoc = dcsEditor.frameSource();
      box.replaceChildren(frame, back, apply);
    }
    list(0);
  }

  // DOM serialization adds declarations inherited from the synthetic root.
  function sectionXml(node) {
    return node.outerHTML.replace(/ xmlns:(dcsset|dcscor|v8|xsi)="[^"]*"/g, "");
  }

  function editor(t, frame, current) {
    const win = frame.contentWindow, core = win.DcsPreview, doc = frame.contentDocument;
    const host = doc.getElementById("form-preview");
    const link = doc.createElement("link");
    link.rel = "stylesheet";
    link.href = "/formAppearance.css";
    doc.head.append(link);
    doc.body.className = "apEditor";
    for (const name of ["bg", "fg", "muted", "sidebg", "hover", "active", "line", "accent"])
      doc.body.style.setProperty("--" + name, getComputedStyle(document.body).getPropertyValue("--" + name));
    doc.body.style.colorScheme = document.body.classList.contains("dark") ? "dark" : "light";
    const paths = new Map([...Object.entries(t.doc.formPaths || {}), ...formElementsDraft.paths(t)]);
    const fields = [...paths.keys()].map(path => '<field xsi:type="DataSetFieldField"><dataPath>' +
      esc(path) + "</dataPath><field>" + esc(path) + "</field></field>").join("");
    const original = current && parse(current.xml);
    const locked = key => current?.locked.includes(key);
    const section = key => {
      if (locked(key)) return empty(key);
      const node = child(original, key)?.cloneNode(true);
      if (key === "appearance") {
        for (const row of children(node, "item")) if (!common.has(value(row, "parameter"))) row.remove();
      }
      return node ? sectionXml(node) : empty(key);
    };
    // The regular filter page owns the tree, including nested groups. The rule dialog
    // owns the fields, the presentation and the settings shared with a report.
    let source = '<DataCompositionSchema xmlns="' + prefix + 'schema"' + ns + '>' +
      '<dataSet xsi:type="DataSetQuery"><name>Form</name>' + fields + '</dataSet>' +
      '<settingsVariant><dcsset:name>Form</dcsset:name><dcsset:settings>\n\t\t\t\t' + section("filter") +
      '<dcsset:conditionalAppearance>' + "\n\t\t\t<dcsset:item>" + section("selection") +
      '<dcsset:filter/>' + section("appearance") +
      (child(original, "presentation") && !locked("presentation") ? section("presentation") : "") +
      '</dcsset:item></dcsset:conditionalAppearance></dcsset:settings></settingsVariant></DataCompositionSchema>';
    const model = () => {
      const parsed = core.parse(source);
      if (!parsed.model) throw Error(tr("Не удалось открыть правило"));
      return parsed.model;
    };
    const id = "variant:0/s|appearance:0";
    const filter = "variant:0/s|filter";
    let saving = false, result;
    function commit(edit) {
      if (edit?.error) return { error: tr("Проверьте поле, вид сравнения и значение.") };
      if (edit?.text?.includes('xsi:type="dcscor:Parameter"')) return { error: tr("Укажите значение или выберите поле.") };
      const input = host.querySelector(".dcs-add-form input");
      if (input && !paths.has(input.value.trim())) return { error: tr("Выберите реквизит формы.") };
      if (edit) source = source.slice(0, edit.start) + edit.text + source.slice(edit.end);
      return { source, id: edit?.id };
    }
    core.render(model(), host, {
      onSchemaEdit(compute) {
        const edit = compute(model());
        if (!saving) return commit(edit);
        result = edit;
        return edit?.error ? edit : null;
      },
      onPropertyEdit(key, prop, v) {
        return commit(core.schemaEdit(model(), { op: "set", id: key, prop, value: v }));
      },
    });
    core.showTab(host, "settings");
    const tab = name => [...host.querySelectorAll(".dcs-subtabs .dcs-tab")].find(el => el.textContent === name).click();
    tab("Условное оформление");
    host.querySelector('.dcs-settings-grid [data-id]').dispatchEvent(new win.MouseEvent("dblclick", { bubbles: true }));
    const dialog = host.querySelector(".dcs-ca");
    const ok = host.querySelector(".dcs-modal .dcs-button");
    const [style, flat, selection, areas] = dialog.querySelectorAll(".dcs-modal-section");
    flat.remove();
    areas.remove();
    tab("Отбор");
    host.append(dialog);
    dialog.firstChild.append(selection);
    const caption = dialog.querySelector(".dcs-form-grid");
    const extra = formStyles(t, doc, dialog, locked("appearance") ? null : child(original, "appearance"));
    const grid = host.querySelector(".dcs-window");
    grid.inert = !!locked("filter");
    style.inert = extra.inert = !!locked("appearance");
    selection.inert = !!locked("selection");
    caption.inert = !!locked("presentation");
    if (current?.locked.length) {
      const warning = doc.createElement("details");
      warning.innerHTML = "<summary>" + esc(readonly()) + " · " + esc(partsText(current.locked)) + "</summary><pre></pre>";
      warning.querySelector("pre").textContent = current.xml;
      host.prepend(warning);
    }
    const names = t.doc.nodes.filter(n => n.orderGroup && !t.removed.includes(n.id)).map(n => n.name);
    const choices = doc.createElement("datalist");
    choices.id = "targets";
    for (const name of names) choices.append(new win.Option(name));
    selection.append(choices);
    const attributes = doc.createElement("datalist");
    attributes.id = "attributes";
    for (const path of paths.keys()) attributes.append(new win.Option(path));
    host.append(attributes);
    dialog.addEventListener("focusin", e => {
      if (selection.contains(e.target)) e.target.setAttribute("list", choices.id);
    });
    const touched = new Set();
    for (const [key, control] of Object.entries({ selection, appearance: style, presentation: caption, extra })) {
      for (const type of ["input", "change", "click"])
        control.addEventListener(type, e => {
          if (type !== "click" || e.target.closest(".dcs-tool,.dcs-check")) touched.add(key);
        });
    }
    // The bundled tree opens its popup without an anchor on double-click.
    // Use the same Add command as the toolbar, prefilled with the attribute.
    grid.addEventListener("dblclick", event => {
      const path = event.target.closest(".dcs-available [data-path]")?.dataset.path;
      if (!path) return;
      event.stopPropagation();
      grid.querySelector(".dcs-settings-list .dcs-tool").click();
      const input = grid.querySelector(".dcs-add-form input");
      input.value = path;
      grid.querySelectorAll(".dcs-add-form input")[1].focus();
    }, true);
    const initial = source;
    const refresh = () => decorate(doc, host, style, paths, model, commit);
    const observer = new win.MutationObserver(refresh);
    refresh();
    observer.observe(host, { childList: true, subtree: true });

    function fragment(m, el) {
      const range = m.source.pos.rec(el);
      return m.source.xml.slice(range.start, range.close);
    }
    return () => {
      doc.activeElement?.blur();
      if (host.querySelector(".dcs-add-form")) throw Error(tr("Завершите добавление условия или группы."));
      const before = model();
      const tree = before.source.owners[filter]?.el;
      if ((!current || source !== initial) && !tree?.getElementsByTagNameNS("*", "left").length)
        throw Error(tr("Добавьте условие. Без отбора 1С пропустит правило."));
      const targets = [...selection.querySelectorAll("input")].map(input => input.value.trim());
      if (touched.has("selection") && targets.some(name => !names.includes(name)))
        throw Error(tr("Выберите оформляемое поле из списка элементов формы."));
      saving = true;
      try { ok.click(); } finally { saving = false; }
      if (result?.error) throw Error(tr("Проверьте параметры оформления и значения цветов."));
      const saved = result ? core.parse(source.slice(0, result.start) + result.text + source.slice(result.end)).model : before;
      const rule = saved.source.owners[id].el;
      const parts = {};
      if (!current || source !== initial) parts.filter = tree ? fragment(before, tree) : empty("filter");
      for (const key of ["appearance", "selection", "presentation"]) {
        if (locked(key) || current && !touched.has(key) && !(key === "appearance" && touched.has("extra"))) continue;
        const sectionNode = child(rule, key);
        if (key === "appearance") {
          const rows = children(sectionNode, "item").map(item => fragment(saved, item));
          parts.appearance = extra.combine(rows);
        } else if (sectionNode) parts[key] = fragment(saved, sectionNode);
        else if (current && key === "presentation") parts[key] = "";
      }
      return parts;
    };
  }

  const common = new Set(["ЦветТекста", "ЦветФона", "ГоризонтальноеПоложение", "Текст", "Формат",
    "ВыделятьОтрицательные", "ОтметкаНезаполненного", "ВыводитьКартинку"]);
  const bool = { true: tr("Да"), false: tr("Нет") };
  const options = {
    Видимость: ["xs:boolean", bool], Доступность: ["xs:boolean", bool],
    ТолькоПросмотр: ["xs:boolean", bool], Отображать: ["xs:boolean", bool],
    ТипОтметки: ["lf:TableCellMarkType", { None: tr("Нет"), IconCircle: tr("Значок круг"),
      ShapeUnderTextOval: tr("Овал под текстом") }],
    ЦветОтметки: ["v8ui:Color"],
    НаправлениеСортировки: ["dcscor:DataCompositionSortDirection", { Asc: tr("По возрастанию"), Desc: tr("По убыванию") }],
    РазмерКартинки: ["mxl:PictureSize", { RealSize: tr("Реальный размер"), Stretch: tr("Растянуть"),
      Proportionally: tr("Пропорционально"), Tile: tr("Черепица"), AutoSize: tr("Автоматический размер"),
      ByFontSize: tr("По размеру шрифта"), RealSizeIgnoreScale: tr("Реальный размер без учета масштаба"),
      AutoSizeIgnoreScale: tr("Автоматический размер без учета масштаба") }],
    РежимПодсветки: ["mxl:SpreadsheetDocumentCellHighlightMode", { Auto: tr("Авто") }],
    Картинка: ["xr:Picture"],
    Шрифт: ["v8ui:Font"],
  };
  function formStyles(t, doc, dialog, appearance) {
    const group = doc.createElement("div");
    group.className = "apExtra";
    const items = children(appearance, "item");
    const extras = new Map();
    function input(parent, type, name, initial) {
      const el = doc.createElement(type === "select" ? "select" : "input");
      if (type !== "select") el.type = type;
      el.setAttribute("aria-label", name);
      if (type === "checkbox") el.checked = initial;
      else el.value = initial || "";
      parent.append(el);
      return el;
    }
    for (const [key, [type, choices]] of Object.entries(options)) {
      const existing = items.find(el => value(el, "parameter") === key);
      const setting = child(existing, "value");
      const row = doc.createElement("div");
      const name = doc.createElement("label");
      const enabled = input(name, "checkbox", label(key), !!existing && value(existing, "use") !== "false");
      name.append(label(key));
      row.append(name);
      const picture = key === "Картинка";
      const field = input(row, choices || picture ? "select" : "text", label(key), setting?.textContent);
      if (picture) {
        const current = value(setting, "Ref");
        const commonPictures = projects.objects("CommonPicture", projects.forPath(t.n.path));
        const names = new Set([...commonPictures.map(n => "CommonPicture." + n.label),
          ...Object.keys(knownPictures).sort().map(k => "StdPicture." + k)]);
        if (current) names.add(current);
        field.append(new Option(tr("Без картинки"), ""));
        for (const ref of names) field.append(new Option(ref, ref));
        field.value = current;
      } else if (choices) {
        for (const [v, text] of Object.entries(choices)) field.append(new Option(text, v));
        field.value = setting?.textContent || (key === "ТолькоПросмотр" ? "false" : Object.keys(choices)[0]);
      } else if (key === "Шрифт") {
        field.value = setting ? setting.getAttribute("ref") || "" : "style:NormalTextFont";
        field.placeholder = tr("Авто");
        const font = doc.createElement("div");
        font.className = "apFont";
        const height = input(font, "number", tr("Размер шрифта"), setting?.getAttribute("height"));
        height.placeholder = tr("Размер");
        height.min = "1";
        for (const [prop, title] of Object.entries({ bold: tr("Полужирный"), italic: tr("Курсив"),
          underline: tr("Подчёркнутый"), strikeout: tr("Зачёркнутый") })) {
          const flag = doc.createElement("label");
          input(flag, "checkbox", title, setting?.getAttribute(prop) === "true").name = prop;
          flag.append(title);
          font.append(flag);
        }
        row.append(font);
      } else field.value ||= "#000000";
      let dirty = false;
      row.oninput = e => {
        dirty = true;
        if (e.target !== enabled) enabled.checked = true;
        if (key === "Шрифт" && e.target !== field && !field.value &&
            (row.querySelector("input[name]:checked") || row.querySelector("input[type=number]").value))
          field.value = "style:NormalTextFont";
      };
      extras.set(key, () => {
        if (!dirty) return existing && sectionXml(existing);
        if (!enabled.checked) return "";
        let content = esc(field.value);
        let attrs = type.startsWith("mxl:") ? ' xmlns:mxl="' + mxl + '"' : "";
        attrs += ' xsi:type="' + type + '"';
        if (picture && content) {
          content = "<xr:Ref>" + content + "</xr:Ref><xr:LoadTransparent>true</xr:LoadTransparent>";
        } else if (type === "v8ui:Font" && !content) {
          if (row.querySelector("input[name]:checked") || row.querySelector("input[type=number]").value)
            throw Error(tr("Укажите шрифт стиля или системный шрифт."));
          attrs += ' kind="AutoFont"';
        } else if (type === "v8ui:Font") {
          if (!/^(sys|style):[\wА-Яа-яЁё]+$/.test(field.value)) throw Error(tr("Укажите шрифт стиля или системный шрифт."));
          attrs += ' ref="' + content + '"';
          const height = row.querySelector("input[type=number]");
          if (!height.validity.valid) throw Error(tr("Проверьте размер шрифта."));
          if (height.value) attrs += ' height="' + height.value + '"';
          for (const flag of row.querySelectorAll("input[name]")) attrs += " " + flag.name + '="' + flag.checked + '"';
          attrs += ' kind="' + (field.value.startsWith("sys:") ? "WindowsFont" : "StyleItem") + '"';
          content = "";
        } else if (type === "v8ui:Color" && !/^(#[\da-f]{6}|(?:web|win|style):[\wА-Яа-яЁё]+|auto)$/i.test(field.value))
          throw Error(tr("Проверьте цвет отметки."));
        return '<dcscor:item xsi:type="dcsset:SettingsParameterValue"><dcscor:parameter>' + key +
          '</dcscor:parameter><dcscor:value' + attrs + (content ? ">" + content + "</dcscor:value>" : "/>") + "</dcscor:item>";
      });
      group.append(row);
    }
    group.combine = rows => {
      const all = [...rows];
      for (const read of extras.values()) {
        const xml = read();
        if (xml) all.push(xml);
      }
      if (!all.length) throw Error(tr("Выберите хотя бы один параметр оформления."));
      return "<dcsset:appearance>\n\t\t\t\t\t" + all.join("\n\t\t\t\t\t") + "\n\t\t\t\t</dcsset:appearance>";
    };
    dialog.append(group);
    return group;
  }

  // Keep the bundled core isolated. Localize its fixed captions only, never names or user data.
  function decorate(doc, host, style, paths, model, commit) {
    for (const el of host.querySelectorAll(".dcs-grid-empty")) {
      if (el.closest(".dcs-ca") && el.textContent !== tr("Нет строк")) el.textContent = tr("Нет строк");
    }
    for (const el of host.querySelectorAll(".dcs-available [data-path]")) {
      const text = el.querySelector(".dcs-cell-icon > span:last-child");
      const field = paths.get(el.dataset.path);
      const path = field?.alias || el.dataset.path;
      if (text && text.textContent !== path) text.textContent = path;
    }
    for (const select of style.querySelectorAll("select:not([data-ready])")) {
      select.dataset.ready = "1";
      if (!select.querySelector('option[value="ЦветТекста"]')) continue;
      const previous = select.value;
      for (const option of [...select.options]) {
        if (!common.has(option.value)) option.remove();
        else option.textContent = label(option.value);
      }
      // CDT adds the first unused report parameter, which may not exist in a form.
      if (!common.has(previous)) {
        const used = new Set([...style.querySelectorAll("select")].filter(el => el !== select).map(el => el.value));
        select.value = [...common].find(key => !used.has(key)) || "ЦветТекста";
        select.dispatchEvent(new Event("change", { bubbles: true }));
        return;
      }
    }
    for (const option of host.querySelectorAll('option[value^="InList"],option[value^="NotInList"]')) option.remove();
    for (const tool of host.querySelectorAll(".dcs-tool:not([data-ready])")) {
      tool.dataset.ready = "1";
      tool.title = tr(tool.title);
    }
    for (const el of host.querySelectorAll(".dcs-head th,.dcs-modal-caption,.dcs-add-title,.dcs-add-label," +
      ".dcs-add-buttons .dcs-button,.dcs-root-name span,.dcs-folder span,select option,.dcs-cell-text[data-prop=comparisonType]," +
      ".dcs-cell-text[data-prop=filterGroup]")) {
      const text = el.firstChild;
      if (text?.nodeType === 3 && text.data !== tr(text.data)) text.data = tr(text.data);
    }
    for (const el of host.querySelectorAll(".dcs-editable[title]")) {
      const name = el.classList.contains("dcs-check") ? tr("Щелчок — изменить") : tr("Двойной щелчок — изменить");
      el.title = el.textContent ? el.textContent + "\n" + name : name;
    }
    for (const el of host.querySelectorAll("[placeholder]")) {
      el.placeholder = el.placeholder.includes("&Параметр") ? tr("Текст, число, Да/Нет или ДД.ММ.ГГГГ") : tr(el.placeholder);
    }
    const rows = host.querySelectorAll(".dcs-settings-grid tr[data-id]:not([data-ready])");
    if (!rows.length) return;
    const current = model();
    for (const row of rows) {
      row.dataset.ready = "1";
      const key = row.dataset.id;
      const owner = current.source.owners[key]?.el;
      const left = child(owner, "left");
      if (!left) continue;
      const field = doc.createElement("input");
      field.value = left.textContent;
      field.className = "apLeft";
      field.setAttribute("list", "attributes");
      field.setAttribute("aria-label", tr("Поле отбора"));
      row.cells[1].replaceChildren(field);
      const right = child(owner, "right");
      if (!["Filled", "NotFilled"].includes(value(owner, "comparisonType"))) {
        const cell = row.cells[3];
        const kind = doc.createElement("select");
        kind.className = "apKind";
        kind.setAttribute("aria-label", tr("Тип значения"));
        const original = right?.getAttribute("xsi:type") || "xs:string";
        kind.append(new Option(tr("Строка"), "xs:string"), new Option(tr("Поле"), "dcscor:Field"));
        const types = { "xs:decimal": tr("Число"), "xs:dateTime": tr("Дата"), "xs:boolean": tr("Булево") };
        if (Object.hasOwn(types, original)) kind.append(new Option(types[original], original));
        kind.value = original;
        const literal = cell.firstChild;
        const ref = field.cloneNode();
        ref.setAttribute("aria-label", tr("Сравнить с полем"));
        ref.value = right?.textContent || "";
        cell.append(ref, kind);
        const show = () => {
          const byField = kind.value === "dcscor:Field";
          literal.hidden = byField || original === "dcscor:Field";
          ref.hidden = !literal.hidden;
          if (byField) ref.setAttribute("list", "attributes");
          else ref.removeAttribute("list");
        };
        show();
        kind.onchange = ref.onchange = () => {
          const m = model(), item = m.source.owners[key].el, node = child(item, "right");
          const { start, close } = m.source.pos.rec(node || child(item, "comparisonType"));
          show();
          if (kind.value === "dcscor:Field" && !paths.has(ref.value)) ref.value = field.value;
          const text = literal.hidden ? ref.value : (right && original === kind.value ? right : node)?.textContent || "";
          literal.textContent = text;
          commit({ start: node ? start : close, end: close,
            text: '<dcsset:right xsi:type="' + kind.value + '">' + esc(text) + "</dcsset:right>" });
        };
      }
      field.onchange = () => {
        const m = model(), node = child(m.source.owners[key].el, "left");
        if (!paths.has(field.value)) {
          field.value = node.textContent;
          $("wsError").textContent = tr("Выберите реквизит формы.");
          return;
        }
        const { start, close } = m.source.pos.rec(node);
        commit({ start, end: close, text: '<dcsset:left xsi:type="dcscor:Field">' + esc(field.value) + "</dcsset:left>" });
      };
    }
  }
  return { open };
})();
