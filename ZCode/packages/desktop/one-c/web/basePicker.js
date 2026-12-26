// The search field of the import assistant with the list of known infobases.
window.createBasePicker = (bases, onSelect) => {
  const input = $("wsBase"), list = $("wsBaseOptions");
  const caption = (b) => b.name + " · " + (b.folder || b.server + "\\" + b.ref);
  let selected, active;
  function close() {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }
  function choose(entry) {
    input.value = caption(entry);
    input.setSelectionRange(0, 0);
    close();
    if (selected !== entry) onSelect(entry);
    selected = entry;
  }
  function highlight(index) {
    list.children[active]?.setAttribute("aria-selected", "false");
    active = index;
    const item = list.children[index];
    if (!item) return;
    item.setAttribute("aria-selected", "true");
    input.setAttribute("aria-activedescendant", item.id);
    item.scrollIntoView({ block: "nearest" });
  }
  function show() {
    const query = selected ? "" : input.value.trim().toLowerCase();
    list.replaceChildren();
    input.removeAttribute("aria-activedescendant");
    for (const entry of bases) {
      const text = caption(entry);
      if (!text.toLowerCase().includes(query)) continue;
      const item = document.createElement("div");
      item.setAttribute("role", "option");
      item.id = "wsBaseOption" + list.childElementCount;
      item.textContent = text;
      item.onclick = () => choose(entry);
      list.append(item);
    }
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    if (!list.childElementCount) list.textContent = tr("База не найдена");
    highlight(selected ? bases.indexOf(selected) : 0);
  }
  list.onmousedown = (e) => e.preventDefault();
  input.onblur = close;
  input.onclick = () => {
    if (selected) input.select();
    show();
  };
  input.onfocus = () => input.select();
  input.oninput = () => {
    if (selected) onSelect(null);
    selected = null;
    show();
  };
  input.onkeydown = (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const count = list.childElementCount;
      if (list.hidden) show();
      else if (count) highlight((active + (e.key === "ArrowDown" ? 1 : -1) + count) % count);
    } else if (!list.hidden && (e.key === "Enter" || e.key === "Escape")) {
      e.preventDefault();
      if (e.key === "Enter") list.children[active]?.click();
      else close();
    }
  };
  $("wsShowBases").onmousedown = (e) => e.preventDefault();
  $("wsShowBases").onclick = () => {
    input.focus();
    if (list.hidden) show();
    else close();
  };
  return choose;
};
