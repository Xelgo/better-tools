// The Git preview owns its two read-only models. Neither is the editable document.
window.gitFileDiff = (() => {
  const host = $("gitPreview"), count = $("gitPreviewCount");
  let view, comparison, note, changes = [], current = 0;
  const files = createModes($("gitDiff"), host, true);
  const history = createModes($("gitPair"), $("gitPairEditor"), false);

  function navigate(step) {
    const length = changes.length;
    $("gitPreviewPrev").disabled = $("gitPreviewNext").disabled = length < 2;
    if (!length) {
      count.textContent = note || tr("Нет различий");
      return;
    }
    current = (current + step + length) % length;
    count.textContent = tr("Различие {active} из {length}", { active: current + 1, length });
    const change = changes[current];
    const left = change.originalEndLineNumber !== 0;
    const pane = left ? view.getOriginalEditor() : view.getModifiedEditor();
    const lineNumber = left ? change.originalStartLineNumber : change.modifiedStartLineNumber;
    pane.setPosition({ lineNumber, column: 1 });
    pane.revealLineInCenter(lineNumber);
  }
  $("gitPreviewPrev").onclick = () => navigate(-1);
  $("gitPreviewNext").onclick = () => navigate(1);

  function clear() {
    files.clear();
    changes = [];
    const before = comparison;
    if (!before) return;
    comparison = null;
    view.setModel(null);
    void release(before);
  }

  async function release(before) {
    // The worker needs both URIs until it finishes. A failed worker can leave
    // waitForDiff pending forever, so bound the lifetime of detached models.
    let timer;
    try {
      await Promise.race([before.waitForDiff(), new Promise(resolve => { timer = setTimeout(resolve, 10000); })]);
    } catch {
      // A rejected comparison no longer owns a visible editor either.
    } finally {
      clearTimeout(timer);
      before.dispose();
      before.model.original.dispose();
      before.model.modified.dispose();
    }
  }

  function languageFor(path) {
    if (/\.bsl$/i.test(path)) return "bsl";
    if (/\.(?:xml|mdo)$/i.test(path)) return "xml";
  }

  function showPatch({ text }, patch = $("gitPatch")) {
    const output = text?.replace(/\r\n/g, "\n") || tr("Нет различий");
    const colors = { "+": "added", "-": "removed", "@": "hunk" };
    patch.innerHTML = output.length > 500000 ? esc(output) : output.split("\n").map(line => {
      const color = colors[line[0]];
      return color ? '<span class="' + color + '">' + esc(line) + "</span>" : esc(line);
    }).join("\n");
    patch.scrollTo(0, 0);
  }

  function createModes(container, texts, currentFirst) {
    const modes = container.querySelector(".gitDiffModes"), patch = container.querySelector(".gitPatch");
    const objects = container.querySelector(".gitObjects"), target = objects.querySelector(".gitObjectView");
    const renderer = gitObjectDiff.create(target, currentFirst);
    if (!currentFirst) {
      for (const button of $("gitDiffModes").children) modes.append(button.cloneNode(true));
      objects.prepend($("gitObjects").firstElementChild.cloneNode(true));
    }
    let preferred = "text", selection;

    function clear() {
      selection = null;
      texts.hidden = objects.hidden = modes.hidden = true;
      patch.hidden = false;
      patch.textContent = "";
      renderer.clear();
    }

    function switchTo(mode) {
      const item = selection;
      for (const button of modes.children) button.setAttribute("aria-pressed", button.value === mode);
      patch.hidden = mode !== "git";
      texts.hidden = mode !== "text";
      objects.hidden = mode !== "object";
      if (mode === "git" && !patch.textContent) {
        patch.textContent = tr("Сравнение…");
        item.patch().then(result => {
          if (selection === item) showPatch(result, patch);
        }, error => {
          if (selection === item) patch.textContent = error.message;
        });
      }
      if (mode === "text" && item.showText) {
        item.showText();
        item.showText = null;
      }
      if (mode === "object" && !target.firstChild)
        renderer.show(item.kind, item.pair, item.current, item.base);
    }

    for (const button of modes.children) button.onclick = () => {
      preferred = button.value;
      switchTo(preferred);
    };

    // A pair always describes the change from right (base) to left (current).
    function show({ pair, current, base, patch, showText }) {
      const kind = gitObjectDiff.kindOf(pair);
      const button = modes.querySelector('[value="object"]');
      button.disabled = !kind;
      button.title = kind ? tr("Сравнение объектов") :
        tr("Сравнение объектов доступно для табличных документов и управляемых форм 1С");
      selection = { pair, current, base, patch, showText, kind };
      modes.hidden = false;
      switchTo(preferred === "object" && !kind ? "text" : preferred);
    }
    return { show, clear };
  }

  function show(pair, source, other, language, patch) {
    const { left, right } = pair;
    const staged = source === ":staged";
    const base = staged ? "HEAD" : source === ":index" ? tr("Индекс") : source === "file" ? other : source;
    function label(id, name, text) {
      $(id).textContent = $(id).title = text === null ? tr("{name} · нет файла", { name }) : name;
    }
    label("gitPreviewLeft", staged ? tr("Индекс") : tr("Рабочая копия"), left);
    label("gitPreviewRight", base, right);
    files.show({
      pair, current: $("gitPreviewLeft").textContent, base: $("gitPreviewRight").textContent,
      patch, showText: () => showTexts(pair, language),
    });
  }

  function showTexts({ left, right, note: message }, language) {
    note = message;
    count.textContent = tr("Сравнение…");
    $("gitPreviewPrev").disabled = $("gitPreviewNext").disabled = true;
    if (!view) {
      view = window.createReadOnlyDiff($("gitPreviewEditor"));
      view.updateOptions({
        renderSideBySideInlineBreakpoint: 0, renderMarginRevertIcon: false, renderOverviewRuler: false,
        lineNumbersMinChars: 3, glyphMargin: false, folding: false, lineDecorationsWidth: 14, renderLineHighlight: "none",
      });
      view.getOriginalEditor().onDidLayoutChange(({ width }) => {
        if (width) host.style.setProperty("--split", width + "px");
      });
      view.onDidUpdateDiff(() => {
        if (!view.getModel()) return;
        changes = view.getLineChanges() || [];
        current = 0;
        navigate(0);
      });
    }
    const { fontFamily, fontSize, lineHeight } = editor.getRawOptions();
    view.updateOptions({ fontFamily, fontSize, lineHeight });
    comparison = view.createViewModel({
      original: monaco.editor.createModel(left ?? "", language),
      modified: monaco.editor.createModel(right ?? "", language),
    });
    view.setModel(comparison);
  }
  return { clear, release, show, showPatch, languageFor, history };
})();
