// The Git preview owns its two read-only models. Neither is the editable document.
window.gitFileDiff = (() => {
  const host = $("gitPreview"), count = $("gitPreviewCount");
  let view, changes = [], current = 0;

  function navigate(step) {
    const length = changes.length;
    $("gitPreviewPrev").disabled = $("gitPreviewNext").disabled = length < 2;
    if (!length) {
      count.textContent = tr("Нет различий");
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
    host.hidden = true;
    changes = [];
    const models = view?.getModel();
    if (!models) return;
    view.setModel(null);
    models.original.dispose();
    models.modified.dispose();
  }

  function languageFor(path) {
    if (/\.bsl$/i.test(path)) return "bsl";
    if (/\.(?:xml|mdo)$/i.test(path)) return "xml";
  }

  function show({ left, right }, source, other, language) {
    const staged = source === ":staged";
    const base = staged ? "HEAD" : source === ":index" ? tr("Индекс") : source === "file" ? other : source;
    function label(id, name, text) {
      $(id).textContent = $(id).title = text === null ? tr("{name} · нет файла", { name }) : name;
    }
    label("gitPreviewLeft", staged ? tr("Индекс") : tr("Рабочая копия"), left);
    label("gitPreviewRight", base, right);
    host.hidden = false;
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
    view.setModel({
      original: monaco.editor.createModel(left ?? "", language),
      modified: monaco.editor.createModel(right ?? "", language),
    });
  }
  return { clear, show, languageFor };
})();
