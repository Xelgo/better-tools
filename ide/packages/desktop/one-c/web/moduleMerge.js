(() => {
  // At EOF the newline preceding the block belongs to the edit.
  window.moduleLineEdit = (model, start, end, part) => {
    const last = model.getLineCount(), eof = end === last, before = eof && start > 0;
    const range = new monaco.Range(
      before ? start : start + 1,
      before ? model.getLineMaxColumn(start) : 1,
      eof ? last : end + 1,
      eof ? model.getLineMaxColumn(last) : 1,
    );
    const text = part.length ? (before ? "\n" : "") + part.join("\n") + (eof ? "" : "\n") : "";
    return { range, text };
  };

  const lineHeight = 20;
  const labels = {
    preferLeft: tr("Приоритет слева"),
    preferRight: tr("Приоритет справа"),
    manual: tr("Ручное"),
  };
  const guarded =
    /^\s*#\s*(?:Если|If|Иначе|Else|КонецЕсли|EndIf|Вставка|Удаление|Insert|Delete)(?=\s|$)/i;
  const endMethod =
    /^\s*(?:КонецПроцедуры|EndProcedure|КонецФункции|EndFunction)\s*;?\s*(?:\/\/.*)?$/i;
  const inlineVariable = /^&\s*[\p{L}_][\p{L}\d_]*\s+(?:Перем|Var)\s/iu;

  // An annotation left outside a recognised method may hide a whole declaration.
  // Only directives on module variables are safe to leave behind.
  function detached(lines, from, to) {
    let variable = false;
    for (let i = to - 1; i >= from; i--) {
      const line = lines[i].trimStart();
      if (!line || line.startsWith("//")) continue;
      if (line.startsWith("&")) {
        if (inlineVariable.test(line)) continue;
        if (!variable || !bslDirective.test(line)) return true;
      } else variable = bslVarStart.test(line);
    }
    return false;
  }

  // A routine moves with its annotations. Never detach it from a conditional
  // compilation branch or insert it after executable module initialization.
  function routines(model) {
    const lines = model.getLinesContent(),
      methods = [],
      names = new Set();
    let insert = 0,
      cursor = 0;
    const unsafe = () => {
      throw new Error(
        tr("Есть условные, повторяющиеся или неполные методы. Используйте ручное объединение."),
      );
    };
    for (const method of bslOutline(model).methods) {
      if (method.kind === "Область") continue;
      const key = method.name.toLowerCase();
      let start = method.line - 1,
        end = start;
      if (names.has(key) || start < cursor) unsafe();
      for (let i = start - 1; i >= cursor; i--) {
        const line = lines[i].trimStart();
        if (!line) continue;
        if (line.startsWith("&")) {
          if (inlineVariable.test(line)) break;
          if (/(?:Процедура|Функция|Procedure|Function)\s/i.test(bslCodeLine(line))) unsafe();
        } else if (!line.startsWith("//")) break;
        // Only a directive binds the intervening blank lines to the method.
        if (i === start - 1 || line.startsWith("&")) start = i;
      }
      if (detached(lines, cursor, start) || lines.slice(cursor, start).some((line) => guarded.test(line)))
        unsafe();
      while (end < lines.length && !endMethod.test(lines[end])) end++;
      if (end === lines.length) unsafe();
      names.add(key);
      methods.push({ key, text: lines.slice(start, end + 1).join("\n") });
      cursor = insert = end + 1;
    }
    if (detached(lines, cursor, lines.length)) unsafe();
    if (!methods.length) {
      for (; insert < lines.length; insert++) {
        const line = lines[insert].trimStart();
        if (!line || line.startsWith("//") || bslDirective.test(line)) continue;
        if (/^#\s*(?:Область|КонецОбласти|Region|EndRegion)(?=[\s/]|$)/i.test(line)) continue;
        if (guarded.test(line)) unsafe();
        if (!bslVarStart.test(line) && !inlineVariable.test(line)) break;
        if (!/^[^;]*;\s*$/.test(bslCodeLine(line))) unsafe();
      }
    }
    return { lines, methods, names, insert };
  }

  function prefer(main, secondary) {
    const { lines, names, insert } = routines(main);
    const extra = routines(secondary).methods.filter((m) => !names.has(m.key));
    if (!extra.length) return lines.join("\n");
    const before = lines.slice(0, insert).join("\n");
    const after = lines.slice(insert).join("\n");
    return (
      (before ? before + "\n\n" : "") +
      extra.map((m) => m.text).join("\n\n") +
      (after ? "\n" + (after.startsWith("\n") ? "" : "\n") + after : "\n")
    );
  }

  const dialog = document.createElement("dialog");
  dialog.id = "moduleMerge";
  dialog.setAttribute("aria-labelledby", "moduleTitle");
  dialog.innerHTML =
    '<div class="mergeBar">' +
    icon("git-merge") +
    `<b id="moduleTitle">${esc(tr("Объединение модуля"))}</b><span id="modulePath"></span><div class="fill"></div>` +
    `<button id="moduleClose" title="${esc(tr("Закрыть без изменений"))}">` +
    icon("x") +
    "</button></div>" +
    `<div class="mergeBar moduleTools"><select id="moduleMode" aria-label="${esc(tr("Способ объединения"))}">` +
    `<option value="skip">${esc(tr("Не объединять"))}</option><option value="right">${esc(tr("Взять справа"))}</option>` +
    `<option value="preferLeft">${esc(tr("Объединить с приоритетом главного источника"))}</option>` +
    `<option value="preferRight">${esc(tr("Объединить с приоритетом второго источника"))}</option>` +
    `<option value="manual">${esc(tr("Ручное объединение"))}</option></select><div class="fill"></div>` +
    `<button id="modulePrev" title="${esc(tr("Предыдущее различие"))}">` +
    icon("chevron-up") +
    "</button>" +
    '<span id="moduleCounter" role="status"></span>' +
    `<button id="moduleNext" title="${esc(tr("Следующее различие"))}">` +
    icon("chevron-down") +
    "</button>" +
    `<button id="moduleTakeLeft" title="${esc(tr("Перенести выделенный блок слева в результат"))}">${esc(tr("Взять слева"))} ` +
    icon("arrow-right") +
    "</button>" +
    `<button id="moduleTakeRight" title="${esc(tr("Перенести выделенный блок справа в результат"))}">` +
    icon("arrow-left") +
    ` ${esc(tr("Взять справа"))}</button></div>` +
    `<div class="moduleColumns"><div><b>${esc(tr("Рабочий каталог"))}</b><div id="moduleLeft"></div></div>` +
    '<div class="moduleMiddle"><b>' +
    nodeIcon("bsl") +
    ` ${esc(tr("Результат объединения"))}</b>` +
    '<aside id="moduleLeftArrows"></aside><div id="moduleResult"></div><aside id="moduleRightArrows"></aside></div>' +
    '<div><b id="moduleSource"></b><div id="moduleRight"></div></div></div>' +
    '<div class="mergeBar"><span id="moduleHint"></span><div class="fill"></div>' +
    '<input type="file" id="moduleAncestor" accept=".bsl,.txt" hidden>' +
    '<button id="moduleChooseBase">' + esc(tr("Выбрать общего предка…")) + '</button>' +
    `<button id="moduleCancel">${esc(tr("Отмена"))}</button><button id="moduleOK">${esc(tr("ОК"))}</button></div>`;
  document.body.append(dialog);

  // Monaco 0.52's global hover factory keeps the last diff editor's services.
  // Reuse the view as in merge.js. Only the comparison belongs to the dialog.
  const ancestorHost = document.createElement("div");
  ancestorHost.className = "ancestorDiff";
  let ancestorDiff;
  function compareAncestor(file, versions, apply) {
    if (ancestorHost.isConnected) return;
    const panel = document.createElement("dialog");
    panel.id = "moduleThreeWay";
    const labels = [tr("Рабочий каталог"), tr("Общий предок"), tr("Второй источник")];
    panel.innerHTML = '<div class="mergeBar"><strong></strong><span role="status"></span>' +
      '<button data-go="-1">' + esc(tr("Предыдущее различие")) + '</button>' +
      '<button data-go="1">' + esc(tr("Следующее различие")) + '</button>' +
      '<button data-go="conflict">' + esc(tr("Следующий нерешённый конфликт")) + '</button></div>' +
      '<div class="ancestorParts">' + labels.map((label, i) =>
        '<section><button data-choice="' + i + '">' + esc(label) + '</button><pre></pre></section>').join("") + '</div>' +
      '<div class="mergeBar"><button data-choice="3">' + esc(tr("Обе вставки")) + '</button>' +
      '<label>' + esc(tr("Сравнить результат с")) + ' <select>' + labels.map((label, i) =>
        '<option value="' + i + '">' + esc(label) + '</option>').join("") + '</select></label>' +
      '<span class="fill"></span><button data-close>' + esc(tr("Отмена")) + '</button>' +
      '<button data-apply disabled>' + esc(tr("Перенести результат в черновик")) + '</button></div>';
    panel.append(ancestorHost);
    document.body.append(panel);
    panel.showModal();
    const worker = new Worker("moduleDiff.js");
    const find = selector => panel.querySelector(selector);
    find("strong").textContent = file.name;
    const status = find('[role="status"]');
    status.textContent = tr("Сравнение…");
    const select = find("select");
    select.value = "1";
    const diff = ancestorDiff ??= createReadOnlyDiff(ancestorHost, {revealFirst: false});
    let comparison;
    const result = monaco.editor.createModel("", "bsl");
    const blocksOf = (b, i) => versions[i].slice(b.starts[i], b.starts[i] + b.counts[i]);
    let active = 0, blocks, unresolved;
    function compose() {
      let end = 0;
      const output = [];
      unresolved = 0;
      for (const b of blocks) {
        for (; end < b.starts[1]; end++) output.push(versions[1][end]);
        b.resultLine = output.length + 1;
        if (b.choice === null) unresolved++;
        for (const col of b.choice === 3 ? [0, 2] : [b.choice ?? 0])
          for (const line of blocksOf(b, col)) output.push(line);
        end += b.counts[1];
      }
      for (; end < versions[1].length; end++) output.push(versions[1][end]);
      result.setValue(output.join("\n"));
      find("[data-apply]").disabled = !!unresolved || !blocks.length;
      find('[data-go="conflict"]').disabled = !unresolved;
    }
    function update() {
      if (!blocks) return;
      const b = blocks[active];
      if (b) diff.getModifiedEditor().revealLineInCenter(Math.min(b.resultLine, result.getLineCount()));
      const kind = !b ? tr("Нет различий") : b.conflict ? tr("Конфликт") :
        b.changed[0] && b.changed[2] ? tr("Одинаковые изменения") : labels[b.changed[0] ? 0 : 2];
      status.textContent = kind + (b ? " · " + (active + 1) + "/" + blocks.length + " · " +
        tr("Не решено: {count}", {count: String(unresolved)}) : "");
      for (const button of panel.querySelectorAll("[data-choice]")) {
        const col = Number(button.dataset.choice);
        button.disabled = !b;
        button.setAttribute("aria-pressed", String(b?.choice === col));
        if (col === 3) button.hidden = !b?.conflict || b.counts[1] !== 0;
        else button.nextElementSibling.textContent = b ? blocksOf(b, col).join("\n") : "";
      }
    }
    const selectedText = () => versions[+select.value].join("\n");
    select.onchange = () => {
      if (!comparison) return;
      comparison.model.original.setValue(selectedText());
      update();
    };
    panel.onclick = e => {
      const d = e.target.closest("button")?.dataset;
      if (!d) return;
      if (d.close != null) return panel.close();
      if (!blocks?.length) return;
      if (d.apply != null && !unresolved) {
        apply(result.getValue(monaco.editor.EndOfLinePreference.LF));
        panel.close();
        return;
      }
      if (d.go === "conflict" && unresolved) {
        do { active = (active + 1) % blocks.length; } while (blocks[active].choice !== null);
      } else if (d.go && d.go !== "conflict") active = (active + +d.go + blocks.length) % blocks.length;
      else if (d.choice != null) {
        blocks[active].choice = Number(d.choice);
        compose();
      } else return;
      update();
    };
    worker.onmessage = ({data}) => {
      if (!panel.open) return;
      blocks = data.blocks;
      active = Math.max(0, blocks.findIndex(b => b.conflict));
      compose();
      comparison = diff.createViewModel({
        original: monaco.editor.createModel(selectedText(), "bsl"), modified: result,
      });
      diff.setModel(comparison);
      update();
    };
    worker.onerror = () => { status.textContent = tr("Ошибка сравнения"); };
    worker.postMessage({left: versions[0], base: versions[1], right: versions[2]});
    panel.onclose = () => {
      worker.terminate();
      if (comparison) {
        diff.setModel(null);
        void gitFileDiff.release(comparison);
      } else result.dispose();
      ancestorHost.remove();
      panel.remove();
    };
  }

  window.openModuleMerge = ({ pair, row, source, mode, draft, accept }) => {
    const select = $("moduleMode"),
      hint = $("moduleHint"),
      ok = $("moduleOK");
    const locked = row.locked,
      removing = row.kind === "remove",
      writable = !locked && !removing && !row.exact;
    $("modulePath").textContent = $("modulePath").title = row.path.join(" › ");
    $("moduleSource").textContent = $("moduleSource").title = source;
    select.disabled = locked;
    for (const opt of select.options) opt.disabled = !writable && !!labels[opt.value];
    select.value = mode;
    ok.hidden = locked;
    $("moduleCancel").textContent = locked ? tr("Закрыть") : tr("Отмена");
    const left = pair.left.replace(/\r\n?/g, "\n"),
      right = pair.right.replace(/\r\n?/g, "\n");
    const initial = mode === "skip" ? left : (draft?.text ?? right);
    dialog.showModal();
    const editors = ["moduleLeft", "moduleResult", "moduleRight"].map((id, i) =>
      monaco.editor.create($(id), {
        value: [left, initial, right][i],
        language: "bsl",
        readOnly: i !== 1 || !writable,
        ariaLabel: $(id).parentElement.firstElementChild.textContent,
        automaticLayout: true,
        fixedOverflowWidgets: true,
        minimap: { enabled: false },
        folding: false,
        lineNumbersMinChars: 3,
        fontSize: 13,
        lineHeight,
        scrollBeyondLastLine: false,
        smoothScrolling: false,
        stickyScroll: { enabled: false },
        renderLineHighlight: i === 1 ? "gutter" : "none",
        wordWrap: "off",
        renderWhitespace: "none",
        overviewRulerLanes: 0,
        scrollbar: {
          alwaysConsumeMouseWheel: true,
          verticalScrollbarSize: 10,
          horizontalScrollbarSize: 10,
        },
      }),
    );
    const [project, result, incoming] = editors,
      models = editors.map((e) => e.getModel());
    const center = models[1],
      worker = new Worker("moduleDiff.js");
    const marks = editors.map((e) => e.createDecorationsCollection());
    const zones = [[], [], []];
    let blocks = [],
      active = 0,
      syncing = false,
      switching = false,
      ready = false;
    let manual = draft?.mode === "manual" ? draft.text : undefined;
    let first = true,
      timer,
      anchor = 0;
    function explain() {
      hint.textContent = locked
        ? tr("Только просмотр. Изменение модуля запрещено правилами поддержки.")
        : row.exact && !removing
          ? tr("Модуль на поддержке можно принять из базы целиком или оставить версию проекта.")
          : removing
            ? mode === "right"
              ? tr("Файл будет удалён при применении изменений.")
              : tr("В правом источнике модуля нет. Файл останется в проекте.")
            : mode.startsWith("prefer")
              ? mode === "preferLeft"
                ? tr("Одноимённые методы и код вне методов берутся слева. Уникальные методы сохраняются с обеих сторон.")
                : tr("Одноимённые методы и код вне методов берутся справа. Уникальные методы сохраняются с обеих сторон.")
              : mode === "right"
                ? tr("Весь модуль будет взят из правого источника.")
                : mode === "manual"
                  ? tr("ОК сохранит результат для применения к проекту.")
                  : tr("Измените текст в центре или перенесите выделенный блок стрелками.");
    }
    function controls() {
      const block = blocks[active];
      $("moduleCounter").textContent = !ready
        ? tr("Сравнение…")
        : block
          ? tr("Различие {active} из {length}", { active: (active + 1) + "", length: (blocks.length) + "" })
          : tr("Нет различий");
      $("moduleNext").disabled = $("modulePrev").disabled = !ready || blocks.length < 2;
      $("moduleTakeLeft").disabled = !ready || !writable || !block?.changed[0];
      $("moduleTakeRight").disabled = !ready || !writable || !block?.changed[2];
    }
    const gutters = [$("moduleLeftArrows"), $("moduleRightArrows")];
    function positionArrows() {
      if (!writable || !ready) return;
      const top = result.getScrollTop(),
        bottom = top + result.getLayoutInfo().height;
      let lo = 0,
        hi = blocks.length;
      while (lo < hi) {
        const mid = (lo + hi) >>> 1;
        if ((blocks[mid].visual + blocks[mid].height) * lineHeight <= top) lo = mid + 1;
        else hi = mid;
      }
      for (const [n, gutter] of gutters.entries()) {
        const col = n * 2;
        let count = 0;
        for (let i = lo; i < blocks.length && blocks[i].visual * lineHeight < bottom; i++) {
          const b = blocks[i];
          if (!b.changed[col]) continue;
          let button = gutter.children[count++];
          if (!button) {
            button = document.createElement("button");
            button.innerHTML = icon(col ? "arrow-left" : "arrow-right");
            button.onclick = () => {
              navigate(Number(button.dataset.index), false);
              transfer(col);
            };
            gutter.append(button);
          }
          button.dataset.index = String(i);
          button.title = tr("{value} · Различие {i}", { value: (col ? tr("Взять справа") : tr("Взять слева")) + "", i: (i + 1) + "" });
          button.classList.toggle("picked", i === active);
          button.style.top = Math.max(0, b.visual * lineHeight - top) + "px";
        }
        while (gutter.children.length > count) gutter.lastChild.remove();
      }
    }
    function highlight() {
      for (const [col, mark] of marks.entries()) {
        const decorations = [];
        for (const [i, b] of blocks.entries()) {
          const start = b.starts[col],
            count = b.counts[col];
          if (count && (b.changed[col] || active === i))
            decorations.push({
              range: new monaco.Range(start + 1, 1, start + count, 1),
              options: {
                isWholeLine: true,
                className:
                  (b.changed[col] ? "moduleChanged " : "") + (active === i ? "moduleCurrent" : ""),
              },
            });
        }
        mark.set(decorations);
        for (const { node, i } of zones[col]) node.classList.toggle("moduleCurrent", i === active);
      }
      positionArrows();
      controls();
    }
    function navigate(index, scroll = true) {
      if (!ready || !blocks.length) return;
      active = (index + blocks.length) % blocks.length;
      highlight();
      if (scroll) {
        const top = Math.max(
          0,
          blocks[active].visual * lineHeight - Math.floor(result.getLayoutInfo().height / 3),
        );
        for (const ed of editors) ed.setScrollTop(top);
      }
    }
    for (const [col, ed] of editors.entries()) {
      // Unlike a command, an action belongs to its editor only: Escape of other editors stays theirs.
      ed.addAction({
        id: "moduleMergeClose",
        label: tr("Закрыть объединение модуля"),
        keybindings: [monaco.KeyCode.Escape],
        keybindingContext:
          "!findWidgetVisible && !suggestWidgetVisible && !inSnippetMode && !renameInputVisible && !parameterHintsVisible && !editorHasMultipleSelections",
        run: dispose,
      });
      ed.onDidScrollChange((e) => {
        if (syncing) return;
        syncing = true;
        for (const other of editors)
          if (ed !== other) {
            if (e.scrollTopChanged) other.setScrollTop(e.scrollTop);
            if (e.scrollLeftChanged) other.setScrollLeft(e.scrollLeft);
          }
        syncing = false;
        if (e.scrollTopChanged) positionArrows();
      });
      ed.onMouseDown((e) => {
        const line = e.target.position?.lineNumber;
        const index = blocks.findIndex(
          (b) => line > b.starts[col] && line <= b.starts[col] + b.counts[col],
        );
        if (index >= 0) navigate(index, false);
      });
    }
    result.onDidLayoutChange(() => positionArrows());
    function compute() {
      const data = { version: center.getVersionId(), center: center.getLinesContent() };
      if (first) {
        data.left = models[0].getLinesContent();
        data.right = models[2].getLinesContent();
      }
      worker.postMessage(data);
    }
    worker.onmessage = ({ data }) => {
      if (data.version !== center.getVersionId() || !dialog.open) return;
      blocks = data.blocks;
      active = 0;
      syncing = true;
      for (const [col, ed] of editors.entries())
        ed.changeViewZones((access) => {
          for (const z of zones[col]) access.removeZone(z.id);
          zones[col] = [];
          for (const [i, b] of blocks.entries()) {
            if (b.starts[1] <= anchor) active = i;
            const gap = b.height - b.counts[col];
            if (!gap) continue;
            const node = document.createElement("div");
            node.className = "moduleGap";
            const id = access.addZone({
              afterLineNumber: b.starts[col] + b.counts[col],
              heightInLines: gap,
              domNode: node,
            });
            zones[col].push({ id, node, i });
          }
        });
      for (const ed of editors) ed.setScrollTop(result.getScrollTop());
      syncing = false;
      ready = true;
      if (first && blocks.length) navigate(0);
      else highlight();
      first = false;
    };
    worker.onerror = () => {
      $("moduleCounter").textContent = tr("Ошибка сравнения");
    };
    result.onDidChangeModelContent(() => {
      if (!switching) {
        select.value = mode = "manual";
        explain();
      }
      ready = false;
      for (const gutter of gutters) gutter.replaceChildren();
      controls();
      anchor = blocks[active]?.starts[1] || 0;
      clearTimeout(timer);
      timer = setTimeout(compute, 100);
    });
    function replace(value, range = center.getFullModelRange()) {
      result.pushUndoStop();
      result.executeEdits("module-merge", [{ range, text: value }]);
      result.pushUndoStop();
    }
    function transfer(col) {
      const block = blocks[active];
      if (!ready || !writable || !block?.changed[col]) return;
      const start = block.starts[1],
        end = start + block.counts[1],
        from = block.starts[col];
      const part = models[col].getLinesContent().slice(from, from + block.counts[col]);
      const { text, range } = window.moduleLineEdit(center, start, end, part);
      replace(text, range);
      result.setPosition({ lineNumber: Math.min(start + 1, center.getLineCount()), column: 1 });
      result.focus();
    }
    select.onchange = () => {
      const choice = select.value;
      try {
        if (mode === "manual") manual = center.getValue(monaco.editor.EndOfLinePreference.LF);
        const value =
          choice === "right"
            ? right
            : choice === "skip"
              ? left
              : choice === "preferLeft"
                ? prefer(project.getModel(), incoming.getModel())
                : choice === "preferRight"
                  ? prefer(incoming.getModel(), project.getModel())
                  : (manual ?? center.getValue());
        switching = true;
        if (!writable) center.setValue(value);
        else replace(value);
        mode = choice;
        explain();
        if (mode === "manual") result.focus();
      } catch (e) {
        select.value = mode;
        hint.textContent = e.message;
      } finally {
        switching = false;
      }
    };
    const picker = $("moduleAncestor");
    $("moduleChooseBase").hidden = !writable || row.kind === "add";
    $("moduleChooseBase").onclick = () => { picker.value = ""; picker.click(); };
    picker.onchange = async () => {
      const file = picker.files[0];
      if (!file || !writable) return;
      const version = center.getVersionId();
      try {
        if (file.size > 4 * 1024 * 1024) throw Error(tr("Файл общего предка превышает 4 МБ."));
        const base = new TextDecoder("utf-8", {fatal:true}).decode(await file.arrayBuffer());
        if (center.isDisposed() || center.getVersionId() !== version) return;
        if (base.includes("\0")) throw Error();
        compareAncestor(file, [left, base, right].map(s => s.split(/\r\n?|\n/)), text => {
          if (!center.isDisposed() && center.getVersionId() === version) replace(text);
        });
      } catch (e) {
        if (!center.isDisposed()) hint.textContent = e.message || tr("Ошибка сравнения");
      }
    };
    $("moduleNext").onclick = () => navigate(active + 1);
    $("modulePrev").onclick = () => navigate(active - 1);
    $("moduleTakeLeft").onclick = () => transfer(0);
    $("moduleTakeRight").onclick = () => transfer(2);
    ok.onclick = () => {
      if (locked) return;
      accept({
        mode,
        label: labels[mode],
        text: labels[mode] ? center.getValue(monaco.editor.EndOfLinePreference.LF) : undefined,
      });
      dispose();
    };
    $("moduleClose").onclick = $("moduleCancel").onclick = dispose;
    dialog.onkeydown = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.code === "KeyS") {
        e.preventDefault();
        if (!locked) ok.click();
      }
    };
    function dispose() {
      ready = false;
      clearTimeout(timer);
      worker.terminate();
      for (const gutter of gutters) gutter.replaceChildren();
      for (const ed of editors) ed.dispose();
      for (const model of models) model.dispose();
      for (const button of dialog.querySelectorAll("button")) button.onclick = null;
      select.onchange = dialog.onkeydown = dialog.oncancel = null;
      picker.onchange = null;
      dialog.close();
    }
    dialog.oncancel = (event) => {
      event.preventDefault();
      dispose();
    };
    explain();
    controls();
    compute();
  };
})();
