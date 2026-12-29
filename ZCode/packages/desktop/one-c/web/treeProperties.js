window.treeProperties = (() => {
  const titles = {Characteristics:tr("Дополнительные характеристики объекта метаданных"),
    Indexes:tr("Дополнительные индексы"), Help:tr("Справочная информация")};
  const tool = (id, glyph, label) => '<button type="button" id="' + id + '" title="' + esc(label) +
    '" aria-label="' + esc(label) + '">' + icon(glyph) + '</button>';
  const editTools = id => tool(id+"Add","circle-plus",tr("Добавить")) + tool(id+"Copy","copy-plus",tr("Скопировать")) +
    (id === "characteristic" ? tool(id+"Edit","pencil",tr("Изменить")) : "") + tool(id+"Delete","x",tr("Удалить"));
  const arrows = id => tool(id+"Up","arrow-up",tr("Переместить вверх")) + tool(id+"Down","arrow-down",tr("Переместить вниз"));
  const option = (value, text, selected) => '<option value="' + esc(value) + '"' +
    (selected === value ? " selected" : "") + ">" + esc(text) + "</option>";
  function move(list, index, delta) {
    const dest = index + delta;
    if (dest < 0 || dest >= list.length || index < 0) return index;
    [list[index], list[dest]] = [list[dest], list[index]];
    return dest;
  }
  function indices(host, data) {
    const rows = data.rows, tables = Object.keys(data.tables);
    let index = rows.length ? 0 : -1, field, group = "indexed", position = -1;
    host.innerHTML = '<div class="indexLayout"><section><header>' + editTools("index") + arrows("index") +
      `</header><b>${esc(tr("Индекс"))}</b><div id="indexList"></div></section>` +
      `<section><header><select id="indexTable" aria-label="${esc(tr("Таблица"))}">` +
      tables.map(path => option(path, path.split(".").slice(1).filter(s=>s!=="TabularSection").join(" › "))).join("") +
      `</select></header><b>${esc(tr("Доступные поля"))}</b><div id="indexAvailable"></div></section>` +
      '<aside>' + tool("takeField","chevron-right",tr("Добавить поле")) + tool("takeAll","chevrons-right",tr("Добавить все поля")) +
      tool("dropField","chevron-left",tr("Убрать поле")) + tool("dropAll","chevrons-left",tr("Убрать все поля")) +
      '</aside><section><header>' + arrows("field") + tool("fieldDelete","x",tr("Удалить поле")) +
      `</header><b>${esc(tr("Выбранные поля"))}</b><div id="indexPicked"></div></section></div>`;
    function select(i) {
      index = i;
      field = null;
      group = "indexed";
      position = -1;
      $("indexList").replaceChildren(...rows.map((r,j) => {
        const item = document.createElement("button");
        item.type = "button";
        item.innerHTML = icon("minus") + esc(r.name);
        item.onclick = () => { if (index !== j) select(j); };
        item.ondblclick = rename;
        item.classList.toggle("picked", i === j);
        return item;
      }));
      $("indexCopy").disabled = $("indexDelete").disabled = i < 0;
      $("indexUp").disabled = i <= 0;
      $("indexDown").disabled = i < 0 || i === rows.length-1;
      $("indexTable").value = rows[i]?.table || tables[0];
      $("indexList").children[i]?.focus();
      render();
    }
    function rename() {
      const row = rows[index], item = $("indexList").children[index];
      if (!data.support || !row || !item || item.querySelector("input")) return;
      const input = document.createElement("input");
      input.defaultValue = row.name;
      input.maxLength = 80;
      input.setAttribute("aria-label", tr("Имя индекса"));
      item.replaceChildren(input);
      input.onclick = e => e.stopPropagation();
      input.onblur = () => {
        row.name = input.value.trim() || row.name;
        item.innerHTML = icon("minus") + esc(row.name);
      };
      input.onkeydown = e => {
        if (!["Escape","Enter"].includes(e.key)) return;
        e.preventDefault();
        e.stopPropagation();
        if (e.key === "Escape") input.value = row.name;
        item.focus();
      };
      input.select();
    }
    function add(copy) {
      const row = copy ? structuredClone(rows[index]) : {table:tables[0], indexed:[], additional:[]};
      let i = 1;
      while (rows.some(r => r.name === "Индекс" + i)) i++;
      delete row.id;
      row.name = "Индекс" + i;
      rows.push(row);
      select(rows.length-1);
      rename();
    }
    function render() {
      const row = rows[index];
      const fields = data.tables[row?.table || tables[0]] || {};
      const taken = new Set(row ? [...row.indexed, ...row.additional] : []);
      const available = $("indexAvailable"), picked = $("indexPicked");
      $("indexTable").disabled = !row || taken.size > 0;
      available.innerHTML = Object.entries(fields).map(([key, f]) =>
        '<button type="button" data-available="' + esc(key) + '" class="' + (key === field ? "picked" : "") +
        '"' + (!row || taken.has(key) ? " disabled" : "") + '>' + icon({kind:"Attribute"}) + esc(f.label) + '</button>').join("");
      picked.innerHTML = ["indexed","additional"].map(key =>
        '<button type="button" class="indexGroup' + (key === group && position < 0 ? " picked" : "") +
        '" data-fields="' + key + '">' + icon("chevron-down") +
        (key === "indexed" ? tr("Индексируемые поля") : tr("Дополнительные поля")) + '</button>' +
        (row?.[key] || []).map((k,i) => '<button type="button" data-picked="' + i + '" data-group="' + key +
          '" class="' + (key === group && position === i ? "picked" : "") + '">' + esc(fields[k]?.label || k) + '</button>').join("")
      ).join("");
      $("takeField").disabled = !field;
      $("takeAll").disabled = !row || taken.size === Object.keys(fields).length;
      $("dropAll").disabled = !taken.size;
      $("dropField").disabled = $("fieldDelete").disabled = position < 0;
      $("fieldUp").disabled = position <= 0;
      $("fieldDown").disabled = position < 0 || position >= row[group].length-1;
    }
    function take(all) {
      const row = rows[index];
      if (!row || !data.support) return;
      const keys = all ? Object.keys(data.tables[row.table]) : [field];
      for (const key of keys)
        if (key && !row.indexed.includes(key) && !row.additional.includes(key)) row[group].push(key);
      position = row[group].length - 1;
      field = null;
      render();
    }
    function drop() {
      if (position < 0) return;
      field = rows[index][group].splice(position, 1)[0];
      position = -1;
      render();
    }
    $("indexAvailable").onclick = e => {
      const b = e.target.closest("button:enabled");
      if (!b) return;
      field = b.dataset.available;
      for (const item of $("indexAvailable").children) item.classList.toggle("picked",item === b);
      $("takeField").disabled = false;
      if (e.detail === 2) take(false);
    };
    $("indexPicked").onclick = e => {
      const b = e.target.closest("button");
      if (!b) return;
      group = b.dataset.fields || b.dataset.group;
      position = Number(b.dataset.picked ?? -1);
      render();
      $("indexPicked").querySelector(".picked")?.focus();
    };
    $("takeField").onclick = () => take(false);
    $("takeAll").onclick = () => take(true);
    $("dropField").onclick = $("fieldDelete").onclick = drop;
    $("dropAll").onclick = () => {
      rows[index].indexed = [];
      rows[index].additional = [];
      position = -1;
      render();
    };
    $("indexAdd").onclick = () => add(false);
    $("indexCopy").onclick = () => add(true);
    $("indexDelete").onclick = () => { rows.splice(index,1); select(Math.min(index,rows.length-1)); };
    $("indexTable").onchange = e => { rows[index].table = e.target.value; field = null; render(); };
    for (const [id, step] of [["Up",-1],["Down",1]]) {
      $("index"+id).onclick = () => select(move(rows,index,step));
      $("field"+id).onclick = () => { position = move(rows[index][group],position,step); render(); };
    }
    select(index);
    return rename;
  }
  const fieldNames = {
    KeyField:tr("Поле ключа"), TypesFilterField:tr("Поле отбора видов"), TypesFilterValue:tr("Значение отбора видов"),
    DataPathField:tr("Поле пути к данным"), MultipleValuesUseField:tr("Поле использования множественных значений"),
    ObjectField:tr("Поле объекта"), TypeField:tr("Поле вида"), ValueField:tr("Поле значения"),
    MultipleValuesKeyField:tr("Поле ключа множественных значений"), MultipleValuesOrderField:tr("Поле порядка множественных значений"),
  };
  const groups = ["types","values"];
  function characteristics(host, data, n) {
    const rows = data.rows;
    const project = projects.forPath(n.path);
    const paths = new Map(), loaded = new Map();
    for (const kind of Object.keys(project.schema.kinds)) {
      if (!(project.schema.children[kind] || []).includes("Attribute")) continue;
      for (const item of projects.objects(kind, project)) paths.set(kind+"."+item.label, item);
    }
    const localized = path => path.split(".").map((part,i) => i === 0 ? queryModel.types[part] || part :
      i === 2 ? "ТабличнаяЧасть" : part).join(".");
    const sources = new Map([...paths.keys()].map(key => [localized(key), key]));
    let index = rows.length ? 0 : -1;
    host.innerHTML = '<header>' + editTools("characteristic") + '</header><div class="charScroll"><table><thead>' +
      `<tr><th colspan="5">${esc(tr("Виды характеристик"))}</th><th colspan="5">${esc(tr("Значения характеристик"))}</th></tr><tr>` +
      Object.values(fieldNames).map(label => '<th title="'+esc(label)+'">'+esc(label)+'</th>').join("") +
      '</tr></thead><tbody id="charList"></tbody></table></div><datalist id="charSources"></datalist>';
    columnWidths.table(host);
    const options = $("charSources");
    function suggestions() {
      options.replaceChildren(...[...sources.keys()].map(k => new Option(k,k)));
    }
    suggestions();
    function select(i) {
      index = i;
      $("characteristicCopy").disabled = $("characteristicDelete").disabled = $("characteristicEdit").disabled = i < 0;
      for (const line of $("charList").rows) line.classList.toggle("picked", +line.dataset.i === index);
    }
    async function load(row, key, input, fields) {
      const path = row[key] || "";
      const root = path.split(".").slice(0,2).join(".");
      const source = paths.get(root);
      try {
        if (!source) return;
        if (!loaded.has(root)) loaded.set(root, api("tree-fields",source.path));
        const tables = await loaded.get(root);
        if (!input.isConnected || row[key] !== path) return;
        let changed = false;
        for (const table of Object.keys(tables)) if (!sources.has(localized(table))) {
          sources.set(localized(table), table);
          changed = true;
        }
        if (changed) suggestions();
        for (const select of fields) {
          const name = select.dataset.field;
          select.replaceChildren(new Option("",""));
          for (const [id, f] of Object.entries(tables[path] || {})) {
            const value = path+"."+f.kind+"."+id;
            select.add(new Option(f.label,value));
          }
          if (row[name] && ![...select.options].some(o => o.value === row[name]))
            select.add(new Option(row[name].split(".").at(-1),row[name]));
          select.value = row[name] || "";
        }
      } catch (err) {
        loaded.delete(root);
        if (input.isConnected) $("wsError").textContent = err.message;
      }
    }
    function render() {
      const list = $("charList");
      list.replaceChildren();
      rows.forEach((row,i) => {
        const from = list.insertRow(), detail = list.insertRow();
        for (const line of [from,detail]) {
          line.dataset.i = i;
          line.onfocusin = line.onclick = () => select(i);
        }
        groups.forEach((key,j) => {
          const cell = from.insertCell();
          cell.colSpan = 5;
          const input = document.createElement("input");
          input.dataset.source = key;
          input.setAttribute("aria-label", j ? tr("Значения характеристик") : tr("Виды характеристик"));
          input.setAttribute("list","charSources");
          input.placeholder = tr("Выберите источник или введите путь к табличной части");
          input.defaultValue = localized(row[key] || "");
          cell.append(input);
          const fields = [];
          for (const [name,label] of Object.entries(fieldNames).slice(5*j,5*j+5)) {
            const filter = name === "TypesFilterValue";
            const control = document.createElement(filter ? "input" : "select");
            control.dataset.field = name;
            control.setAttribute("aria-label", label);
            control.title = label;
            const td = detail.insertCell();
            td.append(control);
            if (filter) {
              td.className = "charValue";
              control.value = row[name] || "";
              const type = document.createElement("select");
              type.setAttribute("aria-label",tr("Тип значения отбора"));
              for (const [k,title] of [["xs:string",tr("Строка")],["xr:DesignTimeRef",tr("Предопределённое значение")],
                ["xs:boolean",tr("Булево")],["xs:decimal",tr("Число")]]) type.add(new Option(title,k));
              if (row.valueType && ![...type.options].some(o=>o.value === row.valueType))
                type.add(new Option(row.valueType,row.valueType));
              type.value = row.valueType || "xs:string";
              type.title = type.selectedOptions[0].text;
              type.onchange = () => {
                row.valueType = type.value;
                type.title = type.selectedOptions[0].text;
              };
              td.append(type);
            } else fields.push(control);
            control.oninput = () => { row[name] = control.value; };
          }
          input.onchange = () => {
            const value = input.value.trim();
            const parts = value.split(".");
            const source = sources.get(value) || (parts.length === 4 && sources.has(parts.slice(0,2).join(".")) ?
              sources.get(parts.slice(0,2).join(".")) + ".TabularSection." + parts[3] : value);
            if (source === row[key]) return;
            row[key] = source;
            for (const field of fields) {
              field.replaceChildren();
              row[field.dataset.field] = "";
            }
            input.value = localized(source);
            void load(row,key,input,fields);
          };
          void load(row,key,input,fields);
        });
      });
      select(index);
    }
    function add(row) {
      index = rows.push(row)-1;
      render();
      $("charList").rows[index*2].querySelector("input").focus();
    }
    function edit() {
      $("charList").rows[index*2]?.querySelector("input").select();
    }
    $("characteristicEdit").onclick = edit;
    $("characteristicAdd").onclick = () => add({});
    $("characteristicCopy").onclick = () => add({...rows[index]});
    $("characteristicDelete").onclick = () => { rows.splice(index,1); index = Math.min(index,rows.length-1); render(); };
    render();
    return edit;
  }
  function help(host, data) {
    host.innerHTML = '<header>HTML · ' + esc(data.language) + '</header>' +
      `<textarea id="helpSource" spellcheck="false" aria-label="${esc(tr("Текст справки"))}"></textarea>`;
    const text = $("helpSource");
    text.value = data.text;
    const source = data.text, shown = text.value;
    text.oninput = () => { data.text = text.value === shown ? source : text.value; };
  }
  function dirty() {
    return $("wsDialog").open && !!$("propertyEditor")?.dirty?.();
  }
  function warning() {
    const save = ideSettings.hint("save") || tr('"ОК"');
    return tr("Изменения не записаны. {save} сохранит, ещё раз Esc закроет без записи.", { save });
  }
  document.addEventListener("keydown", e => {
    if (e.key !== "Escape" || e.isComposing || e.defaultPrevented || !dirty()) return;
    // A second dialog cancel after a failed save may no longer be cancelable.
    if ($("wsForm").inert) return e.preventDefault();
    const error = $("wsError"), message = warning();
    if (!e.repeat && error.textContent === message) return;
    e.preventDefault();
    error.textContent = message;
    const host = $("propertyEditor");
    if (!host.contains(e.target)) host.querySelector("textarea,button:enabled")?.focus();
  });
  async function open(n, kind) {
    const project = projects.forPath(n.path), request = treeRequest;
    const data = await api("tree-property/"+kind,n.path);
    if (request !== treeRequest || projects.forPath(n.path) !== project) return;
    const title = titles[kind] + " · " + n.label;
    const original = JSON.stringify(data);
    projects.modal(title, '<div class="treeProperty" id="propertyEditor"></div>', data.support ? tr("ОК") : "",
      async () => {
        if (!data.support || original === JSON.stringify(data)) return;
        if (projects.forPath(n.path) !== project || tabs.some(t => t.path === n.path && (t.saving || t.dirty || t.previewing)))
          throw Error(tr("Сначала сохраните изменения объекта."));
        await metadataTools.post("save", {path:n.path, treeProperty:kind, revision:data.revision, rows:data.rows, text:data.text});
        await window.refreshBorrowedMetadata(project,[n.path]);
        status(tr("Сохранено · {title}", { title: (title) + "" }));
      });
    const host = $("propertyEditor");
    const edit = ({Indexes:indices, Characteristics:characteristics, Help:help})[kind](host,data,n);
    if (!data.support) {
      for (const el of host.querySelectorAll("header,aside,#indexAvailable")) el.inert = true;
      for (const el of host.querySelectorAll("input,select,textarea,header button,aside button")) el.disabled = true;
      $("wsError").textContent = tr("Только просмотр. Изменение запрещено правилами поддержки.");
      return;
    }
    host.dirty = () => {
      // 索引名和特征来源在失焦后才写入 data。
      const input = host.querySelector("#indexList input:focus, input[data-source]:focus");
      return input?.value !== input?.defaultValue || original !== JSON.stringify(data);
    };
    const prefix = kind === "Indexes" ? "index" : "characteristic";
    if (!host.contains(document.activeElement)) (edit ? $(prefix+"Add") : $("helpSource")).focus();
    host.onkeydown = e => {
      if (e.isComposing || e.defaultPrevented) return;
      const matches = id => ideSettings.matches(e,id);
      let run;
      if (matches("save")) run = () => { e.target.blur(); $("wsApply").click(); };
      else if (edit && matches("treeAdd")) run = () => $(prefix+"Add").click();
      else if (edit && matches("treeEdit")) run = edit;
      else if (edit && !e.target.matches("input,select")) {
        if (matches("treeCopy")) run = () => $(prefix+"Copy").click();
        if (matches("treeDelete") && e.target.closest("#indexPicked")) run = () => $("fieldDelete").click();
        else if (matches("treeDelete") && e.target.closest("#indexList,.treeProperty > header"))
          run = () => $(prefix+"Delete").click();
      }
      if (!run) return;
      e.preventDefault();
      if (!e.repeat) run();
    };
    host.onclick = host.onchange = host.oninput = () => {
      if ($("wsError").textContent === warning()) $("wsError").textContent = "";
      $("wsTitle").textContent = title + (original === JSON.stringify(data) ? "" : " *");
    };
  }
  return {open, dirty};
})();
