window.pictureEditor = (() => {
  const scales = { bldpi: 85, ldpi: 100, aldpi: 125, mdpi: 150, amdpi: 175, hdpi: 200, xdpi: 300, udpi: 400 };
  const types = { png: "png", jpg: "jpeg", jpeg: "jpeg", gif: "gif", bmp: "bmp", ico: "x-icon", svg: "svg+xml" };
  const accept = Object.keys(types).map(ext => "." + ext).join(",");
  const format = v => Object.keys(types).find(ext => v.data.startsWith("data:image/" + types[ext] + ";")) || "png";
  const label = v => [scales[v.density] + " %", v.interface, v.theme].filter(Boolean).join(" · ");

  async function load(file) {
    const ext = file.name.split(".").pop().toLowerCase();
    if (!Object.hasOwn(types, ext)) throw Error(tr("Выберите PNG, JPG, GIF, BMP, ICO или SVG"));
    if (file.size > 16 * 1024 * 1024) throw Error(tr("Размер картинки превышает 16 МБ"));
    const data = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(Error(tr("Не удалось прочитать файл")));
      reader.onload = () => resolve(reader.result);
      reader.readAsDataURL(file.slice(0, file.size, "image/" + types[ext]));
    });
    const img = new Image();
    img.src = data;
    try { await img.decode(); }
    catch { throw Error(tr("Не удалось прочитать изображение. Проверьте формат файла.")); }
    return data;
  }

  // Apply the Designer color key only to the preview and rendered PNG export.
  function transparent(img, [x, y]) {
    const canvas = document.createElement("canvas");
    canvas.width = img.naturalWidth;
    canvas.height = img.naturalHeight;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(img, 0, 0);
    const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height);
    const colors = pixels.data, pos = (y * canvas.width + x) * 4;
    for (let i = 0; i < colors.length; i += 4) {
      if (colors[i] === colors[pos] && colors[i + 1] === colors[pos + 1] && colors[i + 2] === colors[pos + 2])
        colors[i + 3] = 0;
    }
    ctx.putImageData(pixels, 0, 0);
    return canvas;
  }

  function history(t, h, redo) {
    t.pictureDraft = redo ? h.after : h.before;
    t.pictureIndex = redo ? h.index : h.previous;
  }

  function availability(t) {
    const root = t.doc.nodes[0];
    const choice = root.props.find(p => p.key === "AvailabilityForChoice");
    for (const el of document.querySelectorAll('.property[data-key="AvailabilityForAppearance"] input'))
      el.disabled = t.support === 0 || root.support === 0 || (choice && valueOfProp(t, choice) !== "true");
  }

  function render(t, parent) {
    const root = t.doc.nodes[0], picture = t.pictureDraft || t.doc.picture;
    const locked = t.support === 0 || root.support === 0;
    const page = document.createElement("div");
    page.className = "picturePage";
    parent.append(page);
    const props = objectGroup(page, tr("Общая картинка"));
    for (const key of ["Name", "Synonym", "Comment", "AvailabilityForChoice", "AvailabilityForAppearance"]) {
      const p = root.props.find(item => item.key === key);
      if (p) props.append(propertyRow(t, root, p, true));
    }
    objectLink(props, tr("Подсистемы"), "", () => {
      t.objectPage = "Подсистемы";
      selectItem(t, root.id, false, false);
    }, "boxes");
    const group = objectGroup(page, tr("Картинка"));
    if (picture.error) return objectNote(group, picture.error);
    const { variants, pixel } = picture;
    const normal = variants.findIndex(v => v.density === "ldpi" && !v.interface);
    const index = variants[t.pictureIndex] ? t.pictureIndex : Math.max(0, normal);
    const item = variants[index];
    const box = document.createElement("div");
    box.className = "pictureBox";
    box.innerHTML =
      '<div class="pictureDisplay"><div class="pictureStage"></div><div id="pictureInfo" role="status"></div></div>' +
      '<div class="pictureActions"></div><div class="pictureSet"></div>';
    group.append(box);
    const stage = box.querySelector(".pictureStage"), actions = box.querySelector(".pictureActions");
    const info = $("pictureInfo"), set = box.querySelector(".pictureSet");
    const mounted = () => active === t && box.isConnected && !t.saving;
    function change(patch, next = index) {
      if (!mounted() || locked) return;
      const after = { ...picture, ...patch };
      if (after.variants.reduce((n, v) => n + v.data.length - v.data.indexOf(",") - 1, 0) > 4 * Math.ceil(16 * 1024 * 1024 / 3))
        return status(tr("Размер набора картинок превышает 16 МБ"), true);
      t.history.push({ picture: true, ref: root.id, page: "Основные", before: t.pictureDraft, after, previous: index, index: next });
      t.pictureDraft = after;
      t.pictureIndex = next;
      t.redo = [];
      mark(t);
      renderObjectEditor(t);
      availability(t);
    }
    function button(host, id, glyph, text, action, disabled = false) {
      const b = document.createElement("button");
      b.id = id;
      b.innerHTML = icon(glyph) + esc(text);
      b.disabled = disabled;
      b.onclick = action;
      host.append(b);
      return b;
    }
    function picker(host, id, apply) {
      const input = document.createElement("input");
      input.type = "file";
      input.accept = accept;
      input.id = id;
      input.hidden = true;
      input.disabled = locked;
      input.onchange = () => {
        const file = input.files[0];
        input.value = "";
        if (file) return chooseFile(file, apply);
      };
      host.append(input);
      return input;
    }
    let request = 0;
    async function chooseFile(file, apply) {
      if (locked || !mounted()) return;
      const token = ++request;
      try {
        const data = await load(file);
        if (token === request && mounted()) apply(data);
      } catch (err) {
        if (token === request && mounted()) status(err.message, true);
      }
    }
    function replace(data) {
      const next = variants.slice();
      next[index] = { density: "ldpi", ...item, data };
      change({ variants: next, pixel: null });
    }
    const input = picker(actions, "pictureFile", replace);
    const choose = button(actions, "pictureChoose", "folder-open", tr("Выбрать из файла"), () => input.click(), locked);
    if (variants.length > 1) choose.title = tr("Заменить выбранный вариант");
    let preview, picking = false, dimensions = "";
    const download = button(actions, "pictureExport", "download", tr("Сохранить в файл"), () => {
      const a = document.createElement("a");
      const rendered = preview instanceof HTMLCanvasElement;
      a.href = rendered ? preview.toDataURL() : item.data;
      a.download = t.n.label + (picture.archive ? "-" + scales[item.density] : "") + "." + (rendered ? "png" : format(item));
      a.click();
    }, !item);
    button(actions, "pictureClear", "trash-2", tr("Очистить"), () =>
      change({ variants: [], pixel: null, archive: false }, 0), locked || !item);
    function pick(value) {
      picking = value;
      stage.classList.toggle("picking", value);
      key.setAttribute("aria-pressed", String(value));
      info.textContent = value ? tr("Щёлкните по цвету фона · Esc") : dimensions;
      if (value) {
        stage.focus();
        const factor = Math.min((stage.clientWidth - 2) / width, (stage.clientHeight - 2) / height);
        preview.style.width = width * factor + "px";
      } else preview.style.removeProperty("width");
    }
    const key = button(actions, "pictureTransparent", "pipette", tr("Установить прозрачный фон"), () => pick(!picking), true);
    button(actions, "pictureOpaque", "eraser", tr("Убрать прозрачность"), () => change({ pixel: null }), locked || !pixel);
    const toggle = button(actions, "pictureVariants", "layers", tr("Набор вариантов"), () => {
      t.pictureExpanded = set.hidden;
      set.hidden = !t.pictureExpanded;
      toggle.setAttribute("aria-expanded", String(!set.hidden));
      if (!set.hidden) set.scrollIntoView({ block: "nearest" });
    });
    stage.tabIndex = 0;
    stage.onkeydown = e => {
      if (e.key === "Escape" && picking) pick(false);
      if (e.key === "Enter" && !locked && !picking) input.click();
    };
    stage.onclick = e => {
      if (!picking) {
        if (!locked) input.click();
        return;
      }
      if (e.target !== preview) return;
      const rect = preview.getBoundingClientRect();
      const x = Math.floor((e.clientX - rect.left) * width / rect.width);
      const y = Math.floor((e.clientY - rect.top) * height / rect.height);
      if (x >= 0 && y >= 0 && x < width && y < height) change({ pixel: [x, y] });
    };
    stage.ondragover = e => {
      e.preventDefault();
      e.dataTransfer.dropEffect = locked ? "none" : "copy";
      if (!locked) stage.classList.add("over");
    };
    stage.ondragleave = () => stage.classList.remove("over");
    stage.ondrop = e => {
      e.preventDefault();
      stage.classList.remove("over");
      const file = e.dataTransfer.files[0];
      if (file) return chooseFile(file, replace);
    };
    let width, height;
    if (item) {
      const img = new Image();
      img.alt = t.n.label;
      img.draggable = false;
      img.onload = () => {
        if (!box.isConnected) return;
        width = img.naturalWidth;
        height = img.naturalHeight;
        const raster = format(item) !== "svg" && width > 0 && height > 0 && width * height <= 16000000;
        key.disabled = locked || !raster;
        if (!raster) key.title = tr("Выбор цвета доступен для растровых картинок до 16 Мп");
        preview = img;
        if (pixel && raster && pixel[0] >= 0 && pixel[1] >= 0 && pixel[0] < width && pixel[1] < height) {
          preview = transparent(img, pixel);
          download.title = tr("Сохранить с прозрачным фоном в PNG");
        }
        preview.id = "picturePreview";
        preview.style.aspectRatio = width + "/" + height;
        stage.replaceChildren(preview);
        dimensions = [format(item).toUpperCase(), width + " × " + height, picture.archive && label(item)].filter(Boolean).join(" · ");
        info.textContent = dimensions;
      };
      img.onerror = () => { info.textContent = tr("Не удалось показать картинку"); };
      img.src = item.data;
    } else {
      stage.innerHTML = icon("image") + "<span>" + (locked ? tr("Нет картинки") : tr("Перетащите файл сюда")) + "</span>";
      info.textContent = tr("Картинка не задана");
    }

    set.hidden = !(t.pictureExpanded ?? picture.archive);
    toggle.setAttribute("aria-expanded", String(!set.hidden));
    const list = document.createElement("div");
    list.className = "pictureList";
    set.append(list);
    variants.forEach((v, i) => {
      const b = document.createElement("button");
      b.className = "pictureVariant";
      b.setAttribute("aria-pressed", String(i === index));
      const thumb = new Image();
      thumb.src = v.data;
      thumb.alt = "";
      b.append(thumb, label(v));
      b.onclick = () => {
        t.pictureIndex = i;
        renderObjectEditor(t);
        availability(t);
      };
      list.append(b);
    });
    const tools = document.createElement("div");
    tools.className = "pictureTools";
    set.append(tools);
    const select = document.createElement("select");
    select.id = "pictureScale";
    select.setAttribute("aria-label", tr("Масштаб нового варианта"));
    for (const [density, percent] of Object.entries(scales)) {
      if (!variants.some(v => v.density === density && !v.interface && !v.theme))
        select.add(new Option(percent + " %", density));
    }
    if (select.querySelector('[value="ldpi"]')) select.value = "ldpi";
    select.disabled = locked || !select.options.length;
    tools.append(select);
    const add = picker(tools, "pictureAddFile", data => {
      change({ variants: [...variants, { data, density: select.value }], archive: true, pixel: null }, variants.length);
    });
    button(tools, "pictureAdd", "plus", tr("Добавить вариант"), () => add.click(), select.disabled);
    button(tools, "pictureRemove", "minus", tr("Удалить вариант"), () => {
      const next = variants.filter(v => v !== item);
      change({ variants: next, archive: !!next.length, pixel: null }, 0);
    }, locked || !item);
  }
  function reference(t, p, field) {
    const box = document.createElement("div");
    box.className = "formatProperty pictureRef";
    field.readOnly = true;
    box.classList.toggle("mixed", !!p.mixed);
    if (!p.mixed) field.placeholder = tr("Не задана");
    if (!field.disabled) field.onpointerenter = () => { field.title = field.value || field.placeholder; };
    box.append(field);
    function action(title, glyph, run) {
      const button = document.createElement("button");
      button.innerHTML = icon(glyph);
      button.disabled = field.disabled;
      button.title = field.disabled && field.title || title;
      button.setAttribute("aria-label", title);
      button.onclick = run;
      box.append(button);
    }
    let choice = 0;
    async function set(value, path, src) {
      const request = ++choice;
      // A picture may be chosen before its thumbnail is shown. The form preview accepts only a data URL.
      if (path && !src && t.mode === "form") src = await thumbnails.source(path);
      if (request !== choice || active !== t || t.saving || field.disabled || !field.isConnected ||
          (!p.ids && t.props.get(p.id) !== p) ||
          (p.ids || [p.id]).every(id => valueOfProp(t, t.props.get(id)) === value)) return;
      if (src && t.mode === "form") t.doc.layout.pictures[value] = src;
      field.value = value;
      field.dispatchEvent(new Event("input"));
      box.classList.remove("mixed");
      field.placeholder = tr("Не задана");
    }
    field.onclick = () => chooseReference(t, field.value, set);
    action(tr("Выбрать картинку"), "ellipsis", field.onclick);
    action(tr("Очистить картинку"), "x", () => set(""));
    return box;
  }

  function chooseReference(t, current, set, inline = false) {
    const dialog = document.createElement("dialog");
    dialog.className = "preModal picturePicker";
    dialog.setAttribute("aria-label", tr("Выбор картинки"));
    dialog.innerHTML = `<header><strong>${esc(tr("Выбор картинки"))}</strong><button aria-label="${esc(tr("Закрыть"))}">` + icon("x") +
      '</button></header><div class="subSearchBar">' + icon("search") +
      `<input type="search" placeholder="${esc(tr("Поиск по имени или синониму"))}" aria-label="${esc(tr("Поиск по имени или синониму"))}"></div>` +
      '<div class="pictureOptions"></div>';
    const search = dialog.querySelector("input"), list = dialog.lastElementChild;
    dialog.querySelector("button").onclick = () => dialog.close();
    dialog.onclose = () => {
      dialog.remove();
      thumbnails.prune();
    };
    document.body.append(dialog);
    dialog.showModal();
    search.focus();

    // 1С теряет ссылку расширения на картинку основной конфигурации, которой нет в расширении.
    const project = projects.forPath(t.n.path);
    const common = inline ? projects.group("CommonPicture", t.n) : projects.objects("CommonPicture", project);
    const options = [];
    const standard = [];
    function group(title, kind, items) {
      const section = objectGroup(list, title);
      for (const { label, path } of items) {
        const ref = kind + "." + label;
        const option = document.createElement("button");
        option.title = ref;
        option.setAttribute("aria-pressed", String(ref === current));
        if (kind === "StdPicture") {
          const ru = standardPictures.russian(label);
          option.innerHTML = standardPictures.svg(label) + "<span>" + esc(label) + "</span><small>" + esc(ru) + "</small>";
          standard.push({ option, keys: [label, ru, ref].map(value => normalized(value)) });
        } else option.innerHTML = nodeIcon("CommonPicture") + esc(label);
        option.onclick = () => {
          dialog.close();
          set(ref, path, option.querySelector("img")?.src);
        };
        section.append(option);
        options.push(option);
        if (path) thumbnails.observe(option, path);
      }
    }
    group(tr("Общие картинки"), "CommonPicture", common);
    if (!inline) group(tr("Стандартные картинки"), "StdPicture", standardPictures.names.map(label => ({ label })));
    const empty = objectNote(list, tr("Ничего не найдено"));
    search.oninput = () => {
      const q = normalized(search.value);
      for (let i = 0; i < common.length; i++) options[i].hidden = !normalized(options[i].textContent).includes(q);
      // Keep prefix matches (e.g. SaveFile for "sa") ahead of incidental substrings.
      const matches = [[], [], []];
      for (const { option, keys } of standard) {
        option.hidden = !keys.some(key => key.includes(q));
        if (!option.hidden) matches[keys.includes(q) ? 0 : keys.some(key => key.startsWith(q)) ? 1 : 2].push(option);
      }
      if (standard.length) standard[0].option.parentNode.append(...matches.flat());
      for (const section of list.querySelectorAll(".objectGroup"))
        section.hidden = !section.querySelector("button:not([hidden])");
      empty.hidden = options.some(option => !option.hidden);
      list.scrollTop = 0;
    };
    search.onkeydown = e => {
      if (e.key === "Escape") {
        e.preventDefault();
        dialog.close();
      } else if (e.key === "Enter") list.querySelector("button:not([hidden])")?.click();
    };
    search.oninput();
    if (!common.length) return;
    api("picture-synonyms", project.cfg.path).then(data => {
      if (!dialog.open) return;
      common.forEach((n, i) => {
        const title = data[options[i].title];
        if (title) options[i].insertAdjacentHTML("beforeend", "<small>" + esc(title) + "</small>");
      });
      if (search.value) search.oninput();
    }).catch(() => { search.placeholder = tr("Поиск по имени"); });
  }

  return { render, history, availability, reference, chooseReference };
})();
