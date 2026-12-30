// Данные в редакторе — фрагменты строки 1С. HTML из буфера или из XML не используется.
window.editFormTitle = (() => {
  const tools = [
    ["font", "type", tr("Шрифт")], ["sizeUp", "a-arrow-up", tr("Увеличить размер шрифта")],
    ["sizeDown", "a-arrow-down", tr("Уменьшить размер шрифта")], ["b", "bold", tr("Полужирный")],
    ["i", "italic", tr("Курсив")], ["u", "underline", tr("Подчёркнутый")],
    ["bgcolor", "paint-bucket", tr("Цвет фона")], ["color", "baseline", tr("Цвет текста")],
    ["link", "link", tr("Гиперссылка")], ["img", "image", tr("Картинка")], ["symbol", "omega", tr("Символ")],
  ];
  const toggles = ["b", "i", "u"];

  // Не объединяем соседние ссылки с одинаковым адресом. Каждому исходному тегу
  // соответствует отдельный объект в стеке, в том числе при вложенных стилях.
  function runs(root) {
    const result = [];
    function visit(node, marks) {
      const data = node.dataset;
      if (node.nodeType === Node.TEXT_NODE) {
        if (node.length) result.push({ text: node.data, marks, node });
      } else if (data?.tag === "img") result.push({ image: data.value, marks, node });
      else if (node.nodeName === "BR") {
        if (node.nextSibling) result.push({ text: "\n", marks, node });
      } else {
        const inner = data?.tag ? [...marks, data] : marks;
        for (const child of node.childNodes) visit(child, inner);
      }
    }
    visit(root, []);
    return result;
  }
  function serialize(parts) {
    let stack = [], value = "";
    for (const part of parts) {
      let same = 0;
      while (same < stack.length && stack[same] === part.marks[same]) same++;
      value += "</>".repeat(stack.length - same);
      for (const { tag, value: arg } of part.marks.slice(same))
        value += "<" + tag + (arg ? " " + arg : "") + ">";
      value += part.image !== undefined ? "<img " + part.image + "/>" : part.text;
      stack = part.marks;
    }
    return value + "</>".repeat(stack.length);
  }
  const length = part => part.text?.length ?? 1;
  function offset(box, node, index) {
    const range = document.createRange();
    range.selectNodeContents(box);
    range.setEnd(node, index);
    return runs(range.cloneContents()).reduce((n, part) => n + length(part), 0);
  }
  function select(box, start, end) {
    box.focus();
    const parts = runs(box);
    function point(n) {
      for (const part of parts) {
        if (n <= length(part)) {
          if (part.node.nodeType === Node.TEXT_NODE) return [part.node, n];
          const parent = part.node.parentNode;
          return [parent, Array.prototype.indexOf.call(parent.childNodes, part.node) + n];
        }
        n -= length(part);
      }
      return [box, box.childNodes.length];
    }
    document.getSelection().setBaseAndExtent(...point(start), ...point(end));
  }
  function split(parts, start, end) {
    const before = [], selected = [], after = [];
    let at = 0;
    for (const part of parts) {
      const size = length(part);
      const slice = (bucket, left, right) => {
        if (right > left) bucket.push(part.text ? { ...part, text: part.text.slice(left, right) } : part);
      };
      const from = Math.max(0, Math.min(start - at, size));
      const to = Math.max(0, Math.min(end - at, size));
      slice(before, 0, from);
      slice(selected, from, to);
      slice(after, to, size);
      at += size;
    }
    return { before, selected, after };
  }

  function choose(tag, title, current, selected, done) {
    const dialog = document.createElement("dialog");
    dialog.className = "preModal titleToolDialog";
    dialog.setAttribute("aria-label", title);
    dialog.innerHTML = '<form><strong></strong><label><span></span><input required></label>' +
      '<div class="wsFoot"><button></button><button type="button"></button></div></form>';
    const form = dialog.firstChild, input = form.querySelector("input"), footer = form.lastChild;
    form.firstChild.textContent = title;
    input.previousSibling.textContent = tag === "link" ? tr("Значение") : title;
    footer.firstChild.textContent = tr("ОК");
    footer.lastChild.textContent = tr("Отмена");
    footer.lastChild.onclick = () => dialog.close();
    input.value = current;
    let caption;
    if (tag === "color" || tag === "bgcolor") {
      input.type = "color";
      input.value = oneCColors.css(current) || (tag === "color" ? "#000000" : "#ffffff");
      const code = document.createElement("output");
      input.oninput = () => { code.textContent = input.value.toUpperCase(); };
      input.oninput();
      input.after(code);
    } else if (tag === "link") {
      input.pattern = "[^<>]+";
      input.value ||= "1";
      if (!selected) {
        const label = document.createElement("label");
        caption = document.createElement("input");
        caption.required = true;
        label.append(tr("Текст"), caption);
        footer.before(label);
      }
    } else if (tag === "font") {
      input.pattern = "[^<>]+";
      input.value ||= "Arial";
      const list = document.createElement("datalist");
      list.id = "formTitleFonts";
      for (const family of ["Arial", "Calibri", "Courier New", "Georgia", "Segoe UI", "Tahoma", "Times New Roman", "Verdana"])
        list.append(new Option(family, family));
      input.setAttribute("list", list.id);
      form.append(list);
    } else {
      const symbols = document.createElement("div");
      symbols.className = "titleSymbols";
      for (const symbol of "©®™№§°±×÷≈≠≤≥∞µπΩ₽€£¥•…–—«»→←↑↓✓★") {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = symbol;
        b.onclick = () => { input.value = symbol; form.requestSubmit(); };
        symbols.append(b);
      }
      footer.before(symbols);
    }
    form.onsubmit = e => {
      e.preventDefault();
      const value = input.value.trim();
      if (!value) return input.focus();
      dialog.close();
      done(value, caption?.value);
    };
    dialog.onclose = () => dialog.remove();
    document.body.append(dialog);
    dialog.showModal();
    if (input.type === "text") input.select();
  }

  function toolbar(box, bar, render, choosePicture, signal) {
    let pending;
    const buttons = {};
    function selection() {
      const selection = document.getSelection();
      const range = selection.rangeCount && selection.getRangeAt(0);
      if (!range || !box.contains(range.commonAncestorContainer)) return;
      return range;
    }
    function activeMarks(range) {
      const marks = [];
      if (!range) return marks;
      for (let node = range.startContainer; node !== box; node = node.parentNode)
        if (node.dataset?.tag) marks.unshift(node.dataset);
      return marks;
    }
    function update() {
      const range = selection();
      if (!range || !range.collapsed || pending?.node !== range.startContainer || pending.index !== range.startOffset)
        pending = undefined;
      const marks = pending?.marks || activeMarks(range);
      for (const tag of toggles)
        buttons[tag].setAttribute("aria-pressed", String(marks.some(mark => mark.tag === tag)));
    }
    function apply(tag, title, text) {
      if (!selection()) select(box, 0, 0);
      const range = selection();
      const start = offset(box, range.startContainer, range.startOffset);
      const end = offset(box, range.endContainer, range.endOffset);
      const { before, selected, after } = split(runs(box), start, end);
      const marks = pending?.marks || selected[0]?.marks || activeMarks(range);
      const current = key => marks.findLast(mark => mark.tag === key)?.value || "";
      function replace(parts, from, to) {
        if (!box.isConnected) return;
        pending = undefined;
        render(serialize([...before, ...parts, ...after]));
        select(box, from, to);
        update();
      }
      function insert(part) { replace([part], start + length(part), start + length(part)); }
      function style(key, value = "", caption) {
        const remove = toggles.includes(key) && (selected.length ? selected.every(part =>
          part.marks.some(mark => mark.tag === key)) : marks.some(mark => mark.tag === key));
        const mark = { tag: key, value };
        const modified = original => {
          const filtered = original.filter(m => m.tag !== key && m.tag !== key + "style");
          return remove ? filtered : [...filtered, mark];
        };
        if (caption) insert({ text: caption, marks: modified(marks) });
        else if (selected.length)
          replace(selected.map(part => ({ ...part, marks: modified(part.marks) })), start, end);
        else {
          box.focus();
          document.getSelection().setBaseAndExtent(range.startContainer, range.startOffset, range.startContainer, range.startOffset);
          pending = { node: range.startContainer, index: range.startOffset, marks: modified(marks), insert };
          update();
        }
      }
      if (tag === "text") insert({ text, marks });
      else if (toggles.includes(tag)) style(tag);
      else if (tag === "sizeUp" || tag === "sizeDown") {
        const size = Number(current("fontsize")) || Math.round(parseFloat(getComputedStyle(box).fontSize) * .75);
        style("fontsize", String(Math.max(1, Math.min(999, size + (tag === "sizeUp" ? 1 : -1)))));
      } else if (tag === "img") choosePicture(image => insert({ image, marks }));
      else choose(tag, title, current(tag), selected.length, (value, caption) => {
        if (tag === "symbol") insert({ text: value, marks });
        else style(tag, value, caption);
      });
    }
    for (const [tag, glyph, title] of tools) {
      const button = document.createElement("button");
      buttons[tag] = button;
      button.type = "button";
      button.dataset.tag = tag;
      button.title = title;
      button.setAttribute("aria-label", title);
      button.innerHTML = icon(glyph);
      button.onmousedown = e => e.preventDefault();
      button.onclick = () => apply(tag, title);
      bar.append(button);
    }
    document.addEventListener("selectionchange", update, { signal });
    box.onkeydown = e => {
      const key = e.code.replace(/^Key/, "").toLowerCase();
      if ((e.ctrlKey || e.metaKey) && toggles.includes(key)) {
        e.preventDefault();
        buttons[key].click();
      }
    };
    box.onbeforeinput = e => {
      if (e.inputType.startsWith("format")) e.preventDefault();
      if (e.inputType === "insertParagraph" || e.inputType === "insertLineBreak") {
        e.preventDefault();
        apply("text", "", "\n");
      } else if (pending && e.inputType === "insertText" && e.data && !e.isComposing) {
        e.preventDefault();
        pending.insert({ text: e.data, marks: pending.marks });
      }
    };
    box.onpaste = e => {
      e.preventDefault();
      const text = e.clipboardData.getData("text/plain");
      if (text) apply("text", "", text.replace(/\r\n?/g, "\n"));
    };
    box.ondrop = e => e.preventDefault();
  }

  return function editFormTitle({ formatted, translations, cssColor, pictures, choosePicture, accept }) {
    const controller = new AbortController();
    const editors = [];
    projects.modal(tr("Строки на разных языках"),
      '<div class="formTitleEditor"><div class="titleModes"></div></div>', tr("ОК"), () =>
        accept({ formatted, translations: editors.map(read => read()) }));
    $("wsDialog").addEventListener("close", () => controller.abort(), { once: true });
    const root = $("wsFields").firstChild;
    for (const [mode, label] of [["plain", tr("Обычная строка")], ["formatted", tr("Форматированная строка")]]) {
      const choice = document.createElement("label"), radio = document.createElement("input");
      radio.type = "radio";
      radio.name = "titleMode";
      radio.value = mode;
      radio.checked = formatted === (mode === "formatted");
      radio.onchange = () => {
        formatted = mode === "formatted";
        root.classList.toggle("isRich", formatted);
        for (const read of editors) read.switchMode();
      };
      choice.append(radio, label);
      root.firstChild.append(choice);
    }
    root.classList.toggle("isRich", formatted);
    for (const item of translations) {
      const section = document.createElement("section");
      section.dataset.lang = item.lang;
      section.innerHTML = '<strong></strong><div class="titleTools" role="toolbar"></div>' +
        '<div class="titleText" role="textbox" aria-multiline="true" contenteditable="true" spellcheck="false"></div><textarea></textarea>';
      section.firstChild.textContent = item.label;
      const bar = section.children[1], box = section.children[2], plain = section.lastChild;
      for (const element of [bar, box, plain]) element.setAttribute("aria-label", item.label);
      root.append(section);
      const render = value => {
        box.replaceChildren();
        renderFormattedTitle(box, value, cssColor, pictures);
        // 浏览器会把末尾换行后的光标移到换行前，保留一个不写入 XML 的占位行。
        if (box.textContent.endsWith("\n")) box.append(document.createElement("br"));
      };
      toolbar(box, bar, render, choosePicture, controller.signal);
      let lastPlain, lastRich, original, baseline;
      function rich(value) {
        original = value;
        render(value);
        baseline = serialize(runs(box));
      }
      const read = () => {
        const text = formatted ? serialize(runs(box)) : plain.value;
        return { ...item, value: formatted && text === baseline ? original : text };
      };
      read.switchMode = () => {
        if (!formatted) {
          const text = serialize(runs(box));
          if (text !== lastRich) plain.value = box.textContent;
          lastPlain = plain.value;
        } else {
          if (plain.value !== lastPlain) rich(plain.value);
          lastRich = serialize(runs(box));
        }
      };
      if (formatted) rich(item.value);
      else plain.value = item.value;
      editors.push(read);
    }
    root.querySelector(formatted ? ".titleText" : "textarea")?.focus();
  };
})();
