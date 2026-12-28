// Вызывается из check_preview_speed.py на настоящей странице редактора.
() => {
  const frame = () => $("preview").firstElementChild;
  const root = () => frame()?.root || frame();
  const tick = () => new Promise(done => requestAnimationFrame(done));
  const core = Boolean(window.formCoreBridge);
  let times, paints = 0;
  for (const [fn, key] of Object.entries({
    paintOutline: "tree", paintPalette: "palette", highlightControl: "highlight",
    paintForm: "paint", renderForm: "legacyDom",
  })) {
    const original = window[fn];
    if (!original) continue;
    window[fn] = function (...args) {
      const start = performance.now();
      const result = original.apply(this, args);
      if (fn === "paintForm") paints++;
      if (times) times[key] = (times[key] || 0) + performance.now() - start;
      return result;
    };
  }
  async function ready(check) {
    const start = performance.now();
    while (!check() || active?.loadingAttributeSources || frame()?.request || (core && !frame()?.drawn)) {
      if (core && frame()?.classList.contains("paper")) throw Error("Резервный предпросмотр");
      if (performance.now() - start > 45000) throw Error("Предпросмотр не готов");
      await tick();
    }
  }
  const row = (host, key, id) => $(host).querySelector('[data-' + key + '="' + CSS.escape(id) + '"]');
  const pages = () => [...root().querySelectorAll(core ? ".fp-pages-tab" : ".pagebar button")]
    .filter(el => el.offsetWidth && el.offsetHeight);
  const fields = () => [...$("formData").querySelectorAll("[data-field]")];
  const input = () => [...root().querySelectorAll("[data-control]")].filter(el =>
    el.offsetWidth && el.offsetHeight && active.byId.get(el.dataset.control)?.kind === "InputField" &&
    row("outline", "ref", el.dataset.control));
  let refs, attrs;
  function pick() {
    refs = [...new Set(input().map(el => el.dataset.control))].slice(0, 2);
    attrs = fields().slice(0, 2).map(el => el.dataset.field);
    if (refs.length < 2 || attrs.length < 2 || pages().length < 2) {
      throw Error("Нет пары полей, реквизитов или страниц " + [refs.length, attrs.length, pages().length]);
    }
  }
  async function prepare(op) {
    if (op === "open") {
      if (tabs.length) closeOwners(tabs.slice());
      await tick();
      if (tabs.length) throw Error("Вкладка осталась открытой");
    } else if (op === "arrow" || op === "step") {
      row("formData", "field", attrs[0]).click();
    } else if (op === "width" || op === "title" || op === "same") {
      row("outline", "ref", refs[0]).click();
    }
    await tick();
    await tick();
  }
  async function run({op, path, look}) {
    const ref = refs?.[Number(active?.ref === refs?.[0])];
    const attr = attrs?.[Number(active?.ref === attrs?.[0])];
    let action, check = () => true;
    const before = paints;
    if (op === "open") {
      $("formLook").value = look;
      action = () => window.openReference(path);
      check = () => active?.ready && !!root();
    } else if (op === "same") {
      const target = root().querySelector('[data-control="' + CSS.escape(refs[0]) + '"]');
      action = () => target.click();
      check = () => active.ref === refs[0];
    } else if (op === "preview" || op === "tree") {
      const target = op === "tree" ? row("outline", "ref", ref) :
        root().querySelector('[data-control="' + CSS.escape(ref) + '"]');
      action = () => target.click();
    } else if (op === "arrow" || op === "step") {
      const target = row("formData", "field", active.ref);
      const key = attr === attrs[0] ? "ArrowUp" : "ArrowDown";
      const event = new KeyboardEvent("keydown", { key, code: key, bubbles: true, cancelable: true, shiftKey: op === "arrow" });
      action = () => { target.dispatchEvent(event); };
    } else if (op === "width" || op === "title") {
      const key = op === "width" ? "Width" : "Title";
      const prop = active.byId.get(active.ref).props.find(p => p.key === key);
      const el = $("prop-" + prop.id);
      const values = op === "width" ? [el.value === "27" ? "23" : "27"] : ["Т", "Те", "Тес", "Тест"];
      action = () => {
        for (const value of values) {
          el.value = value;
          el.dispatchEvent(new Event("input"));
        }
        if (active.changes[prop.id] !== values.at(-1)) throw Error("Свойство не изменилось");
      };
      check = () => paints > before;
    } else if (op === "undo") {
      action = () => $("undoDraft").click();
      check = () => paints > before && !active.dirty;
    } else if (op === "look") {
      const next = $("formLook").value === look ? (look === "dark" ? "taxi" : "dark") : look;
      action = () => {
        $("formLook").value = next;
        $("formLook").dispatchEvent(new Event("change"));
      };
      check = () => paints > before && (!core || frame()?.drawn?.look === next);
    } else if (op === "page") {
      const target = pages().find(el => core ? el.getAttribute("aria-selected") !== "true" :
        !el.classList.contains("current"));
      action = () => target.click();
      check = () => core ? pages().some(el => el.dataset.pageSourceName === target.dataset.pageSourceName &&
        el.getAttribute("aria-selected") === "true") : target.classList.contains("current");
    } else if (op === "resize") {
      const pane = $("preview"), width = pane.clientWidth;
      action = () => { pane.style.marginRight = pane.style.marginRight ? "" : "100px"; };
      check = () => pane.clientWidth !== width;
    } else throw Error(op);
    performance.clearResourceTimings();
    const previous = window.formCoreBridge?.traces().at(-1);
    times = {};
    const start = performance.now();
    await action();
    await ready(check);
    await tick();
    await tick();
    times.ms = performance.now() - start;
    if (["tree", "preview"].includes(op) && active.ref !== ref) throw Error("Элемент не выбран");
    if (["arrow", "step"].includes(op) && active.ref !== attr) throw Error("Реквизит не выбран");
    const trace = window.formCoreBridge?.traces().at(-1);
    if (trace && previous !== trace && trace.path !== "reuse") {
      for (const key of ["parseMs", "layoutMs", "workerMs", "contextMs", "domMs", "applyMs", "picturesMs"])
        times[key] = trace[key] || 0;
    }
    for (const entry of performance.getEntriesByType("resource")) {
      if (!/\/api\/(document|preview)(\?|$)/.test(entry.name)) continue;
      times.http = (times.http || 0) + entry.duration;
      times.kb = (times.kb || 0) + entry.decodedBodySize / 1024;
      for (const {name, duration} of entry.serverTiming)
        times[name] = (times[name] || 0) + duration;
    }
    times.passes = paints - before;
    return times;
  }
  window.measureForm = { prepare, run, pick, pages, root, tick };
}
