// A missing translation offered by the dialog must not mask a saved title.
window.formPrimaryTitle = (t, node) =>
  node.props.find(p => p.key === "Title" && (!p.newTranslation || valueOfProp(t, p))) ||
  node.props.find(p => p.key === "Title");

// A title shares its mode across all languages. Commit the dialog as a single history entry.
window.formTitleProperty = function formTitleProperty(t, node, p, row, field) {
  const layout = t.doc.layout || {};
  const mode = p.titleMode;
  const titles = node.props.filter(item => item.key === "Title");
  const value = item => valueOfProp(t, item);
  const formatted = value(mode) === "true";
  const modern = previewLook(layout) !== "taxi";
  const cssColor = ref => oneCColors.css(ref, layout.styleColors, modern);
  const pictures = layout.pictures ??= {};
  const box = document.createElement("div");
  box.className = "decorationTitle";
  const choose = document.createElement("button");
  choose.className = "chooseTitle";
  choose.title = tr("Строки на разных языках");
  choose.setAttribute("aria-label", choose.title);
  choose.innerHTML = icon("search");
  choose.disabled = field.disabled || mode.disabled || mode.kind === "readonly";
  if (formatted) {
    const indicator = document.createElement("span");
    indicator.className = "formattedIndicator";
    indicator.title = tr("Форматированная строка");
    indicator.setAttribute("aria-label", indicator.title);
    indicator.innerHTML = "a<i>b</i><sub>c</sub>";
    const preview = document.createElement("button");
    preview.id = field.id;
    preview.title = indicator.title;
    preview.disabled = choose.disabled;
    preview.onclick = () => choose.click();
    renderFormattedTitle(preview, value(p), cssColor, pictures);
    box.append(indicator, preview);
  } else box.append(field);
  box.append(choose);
  if ([mode, ...titles].some(item => item.id in t.changes)) row.classList.add("modified");

  function choosePicture(insert) {
    pictureEditor.chooseReference(t, "", async (_ref, path, src) => {
      try {
        // A picture may be chosen before its thumbnail is shown. The form preview accepts only a data URL.
        const [doc, data] = await Promise.all([api("document", path), src || thumbnails.source(path)]);
        const uid = doc.nodes[0].props.find(item => item.key === "UUID")?.value;
        if (!uid) throw Error(tr("Картинка не найдена"));
        const key = "0:" + uid;
        if (data) pictures[key] = data;
        insert(key);
      } catch (error) {
        $("wsError").textContent = error.message;
      }
    }, true);
  }
  choose.onclick = () => {
    if (t.saving) return;
    const languages = new Intl.DisplayNames([document.documentElement.lang || "ru"], {type: "language"});
    const translations = titles.map(item => {
      const lang = item.language || "ru";
      let label = t.doc.titleLanguages?.[lang];
      if (!label) {
        try { label = languages.of(lang); } catch { label = lang; }
      }
      return {lang, label: label.charAt(0).toUpperCase() + label.slice(1), value: value(item)};
    });
    editFormTitle({
      formatted, translations, cssColor, pictures, choosePicture,
      accept(result) {
        if (active !== t || t.saving || !box.isConnected || t.byId.get(node.id) !== node)
          throw Error(tr("Откройте редактор заголовка заново"));
        const values = [];
        function update(item, after) {
          const before = value(item);
          if (after !== before) values.push({id: item.id, before, after});
        }
        update(mode, String(result.formatted));
        for (const entry of result.translations) {
          const item = titles.find(prop => (prop.language || "ru") === entry.lang);
          if (item) update(item, entry.value);
        }
        if (!values.length) return;
        t.history.push({ref: node.id, values});
        t.redo = [];
        for (const item of values) applyValue(t, t.props.get(item.id), item.after);
        mark(t);
        paintDocument(t);
      },
    });
  };
  return box;
};
